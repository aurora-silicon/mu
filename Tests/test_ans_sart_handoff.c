/*
 * Host-side test of the SART part of the ANS ExitBootServices handoff.
 *
 * Tests/test_ans_sart_handoff.py copies the production functions, from
 * AnsMemoryTypePersistsIntoOs() to AnsCloseSartForOs(), out of
 * AppleNANDStorageDxe.c into ans_sart_handoff.inc and links this file with the
 * real Shared/AppleSart*Core.c. The SART registers and the UEFI memory map are
 * modeled.
 *
 * What it pins: with PcdAppleAnsKeepIbootSart, iBoot's DMA grants survive
 * ExitBootServices only when every range they name is outside the UEFI memory
 * map or was reserved. In every other case all 16 entries are closed.
 *
 * Copyright (c) 2026 Aurora Silicon
 * SPDX-License-Identifier: MIT
 */

#include "e2e/memory-peim-host.h"
#include "AppleSartRuntimeCore.h"

#define EFI_BUFFER_TOO_SMALL   5
#define EFI_DEVICE_ERROR       7
#define EFI_ACCESS_DENIED      15
#define EFI_PAGE_SHIFT         12
#define RShiftU64(x, n)        ((x) >> (n))
#define ANS_DEBUG(x)           do { } while (0)
#define AllocatePool(n)        malloc (n)
#define FreePool(p)            free (p)
#define AllocateAddress        2
#define RUNTIME_PAGE_ALLOCATION_GRANULARITY  0x10000ULL
#define APPLE_ANS_MAX_SART_RESERVATIONS      64u

typedef int EFI_MEMORY_TYPE;
enum {
  EfiRuntimeServicesCode = 5, EfiRuntimeServicesData = 6,
  EfiConventionalMemory = 7, EfiUnusableMemory = 8, EfiACPIMemoryNVS = 10,
  EfiPalCode = 13
};

typedef struct {
  UINT32  Type;
  UINT64  PhysicalStart;
  UINT64  VirtualStart;
  UINT64  NumberOfPages;
  UINT64  Attribute;
} EFI_MEMORY_DESCRIPTOR;

typedef struct { UINT64 Base, End; } APPLE_ANS_PHYSICAL_RANGE;

typedef struct {
  struct ntasi_sart_runtime  Sart;
  BOOLEAN                    InheritedSartMemoryReserved;
} APPLE_ANS_DEVICE;

static BOOLEAN                HostPcd_PcdAppleAnsKeepIbootSart;
static BOOLEAN                HostPcd_PcdAppleAnsPreserveForOs;
static uint32_t               Regs[0x100 / 4];
static int                    StuckEntry;
static EFI_MEMORY_DESCRIPTOR  Map[4];
static UINTN                  MapCount;
static bool                   AllocationFails;
static UINT64                 Reserved[4][2];
static unsigned               ReservedCount;
static int                    gFailures;

static EFI_STATUS GetMemoryMap (UINTN *Size, EFI_MEMORY_DESCRIPTOR *Out, UINTN *Key,
                                UINTN *DescriptorSize, UINT32 *Version)
{
  UINTN  Need = MapCount * sizeof (Map[0]);

  *Key = 0;
  *Version = 1;
  *DescriptorSize = sizeof (Map[0]);
  if (*Size < Need) {
    *Size = Need;
    return EFI_BUFFER_TOO_SMALL;
  }

  memcpy (Out, Map, Need);
  *Size = Need;
  return EFI_SUCCESS;
}

static EFI_STATUS HostAllocatePages (int How, int Type, UINTN Pages, UINT64 *Base)
{
  assert (How == AllocateAddress && Type == EfiReservedMemoryType);
  if (AllocationFails) {
    return EFI_OUT_OF_RESOURCES;
  }

  assert (ReservedCount < ARRAY_SIZE (Reserved));
  Reserved[ReservedCount][0] = *Base;
  Reserved[ReservedCount++][1] = *Base + EFI_PAGES_TO_SIZE (Pages);
  return EFI_SUCCESS;
}

static const struct {
  EFI_STATUS (*GetMemoryMap)(UINTN *, EFI_MEMORY_DESCRIPTOR *, UINTN *, UINTN *, UINT32 *);
  EFI_STATUS (*AllocatePages)(int, int, UINTN, UINT64 *);
} HostBs = { GetMemoryMap, HostAllocatePages }, *gBS = &HostBs;

#include "ans_sart_handoff.inc"

static uint32_t RegRead (void *Opaque, uint32_t Offset)
{
  (void)Opaque;
  return Regs[Offset / 4];
}

static void RegWrite (void *Opaque, uint32_t Offset, uint32_t Value)
{
  (void)Opaque;
  if (Value == 0 && StuckEntry >= 0 && Offset == NTASI_SART_CONFIG_OFFSET (StuckEntry)) {
    return;
  }

  Regs[Offset / 4] = Value;
}

static void Grant (unsigned Entry, uint32_t Flags, UINT64 Base, UINT64 Size)
{
  Regs[NTASI_SART_CONFIG_OFFSET (Entry) / 4] = Flags;
  Regs[NTASI_SART_PADDR_OFFSET (Entry) / 4]  = (uint32_t)(Base >> 12);
  Regs[NTASI_SART_SIZE_OFFSET (Entry) / 4]   = (uint32_t)(Size >> 12);
}

static void Ram (UINT32 Type, UINT64 Base, UINT64 End)
{
  Map[MapCount++] = (EFI_MEMORY_DESCRIPTOR){
    .Type = Type, .PhysicalStart = Base, .NumberOfPages = (End - Base) >> 12
  };
}

/* The iBoot grants and the system RAM measured on a 24 GB J704 (T8142, SARTv3). */
#define IBOOT_ENTRIES  0x2fu

static void J704 (void)
{
  memset (Regs, 0, sizeof (Regs));
  Grant (0, 0xff, 0x38C614000ULL, 0x3000);
  Grant (1, 0xff, 0x38C634000ULL, 0x33000);
  Grant (2, 0xea, 0x3882C8000ULL, 0x1000);
  Grant (3, 0xff, 0x105FFC04000ULL, 0x33000);
  Grant (5, 0xea, 0x1000001C000ULL, 0x243000);
  MapCount = ReservedCount = 0;
  AllocationFails = false;
  StuckEntry = -1;
  Ram (EfiConventionalMemory, 0x10017820000ULL, 0x105C0000000ULL);
  Ram (EfiBootServicesData, 0x105C0000000ULL, 0x105CE1F0000ULL);
}

/* Init, two grants added by Mu, ExitBootServices. Returns the entries armed. */
static unsigned Handoff (bool Keep, bool Preserve, EFI_STATUS *Status, int *Result, BOOLEAN *Kept)
{
  static const struct ntasi_sart_runtime_ops  Ops = { RegRead, RegWrite, NULL };
  APPLE_ANS_DEVICE                            Device;
  unsigned                                    StillArmed, Entry, Armed = 0;

  memset (&Device, 0, sizeof (Device));
  HostPcd_PcdAppleAnsKeepIbootSart = Keep;
  HostPcd_PcdAppleAnsPreserveForOs = Preserve;
  assert (ntasi_sart_runtime_init (&Device.Sart, &ntasi_sart_params_v3, &Ops, NULL) == 0);
  *Status = AnsReserveInheritedSartMemory (&Device);
  Device.InheritedSartMemoryReserved = !EFI_ERROR (*Status);
  assert (ntasi_sart_runtime_add (&Device.Sart, 0x105B0000000ULL, 0x4000, NULL) == 0);
  assert (ntasi_sart_runtime_add (&Device.Sart, 0x105B0010000ULL, 0x4000, NULL) == 0);
  *Result = AnsCloseSartForOs (&Device, &StillArmed, Kept);
  assert ((*Result == 0) == (StillArmed == 0));
  for (Entry = 0; Entry < NTASI_SART_MAX_ENTRIES; Entry++) {
    Armed |= (unsigned)(Regs[NTASI_SART_CONFIG_OFFSET (Entry) / 4] != 0) << Entry;
  }

  return Armed;
}

static void Check (const char *Name, bool Ok)
{
  printf ("%s: %s\n", Ok ? "PASS" : "FAIL", Name);
  gFailures += !Ok;
}

int main (void)
{
  static const UINT32  InUse[] = {
    EfiReservedMemoryType, EfiRuntimeServicesData, EfiACPIMemoryNVS
  };
  EFI_STATUS           Status;
  int                  Result;
  BOOLEAN              Kept;
  unsigned             Armed, Index;
  bool                 Ok = true;

  J704 ();
  Armed = Handoff (true, false, &Status, &Result, &Kept);
  Check ("J704: no reservation needed, only iBoot's five entries stay armed",
    !Status && !ReservedCount && !Result && Kept && Armed == IBOOT_ENTRIES);

  J704 ();
  Ram (EfiConventionalMemory, 0x10000000000ULL, 0x10000100000ULL);
  Armed = Handoff (true, false, &Status, &Result, &Kept);
  Check ("a grant over free RAM is reserved, then kept",
    !Status && !Result && Kept && Armed == IBOOT_ENTRIES && ReservedCount == 1 &&
    Reserved[0][0] == 0x10000010000ULL && Reserved[0][1] == 0x10000100000ULL);

  J704 ();
  Ram (EfiBootServicesData, 0x10000000000ULL, 0x10000100000ULL);
  Armed = Handoff (true, false, &Status, &Result, &Kept);
  Check ("a grant over RAM in use that the OS reclaims closes every entry",
    Status && !Result && !Kept && Armed == 0);

  for (Index = 0; Index < ARRAY_SIZE (InUse); Index++) {
    J704 ();
    Ram (InUse[Index], 0x10000000000ULL, 0x10000100000ULL);
    Armed = Handoff (true, false, &Status, &Result, &Kept);
    Ok    = Ok && Status && !Result && !Kept && Armed == 0;
  }

  Check ("a grant over memory that stays in use in the OS closes every entry", Ok);

  J704 ();
  Ram (EfiRuntimeServicesData, 0x10000000000ULL, 0x10000100000ULL);
  Handoff (false, true, &Status, &Result, &Kept);
  Check ("PcdAppleAnsPreserveForOs still accepts such a grant", !Status && !ReservedCount);

  J704 ();
  Ram (EfiConventionalMemory, 0x10000000000ULL, 0x10000100000ULL);
  AllocationFails = true;
  Armed = Handoff (true, false, &Status, &Result, &Kept);
  Check ("a failed reservation closes every entry",
    Status && !Result && !Kept && Armed == 0);

  J704 ();
  StuckEntry = 4;
  Armed = Handoff (true, false, &Status, &Result, &Kept);
  Check ("a Mu grant that does not clear is reported and closes iBoot's too",
    Result && !Kept && Armed == 1u << 4);

  J704 ();
  Armed = Handoff (false, false, &Status, &Result, &Kept);
  Check ("without PcdAppleAnsKeepIbootSart every entry is closed",
    !Result && !Kept && Armed == 0);

  J704 ();
  Armed = Handoff (true, true, &Status, &Result, &Kept);
  Check ("the cold fallback of PcdAppleAnsPreserveForOs closes every entry",
    !Result && !Kept && Armed == 0);

  return gFailures != 0;
}
