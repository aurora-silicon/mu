/** @file
  T8152 (Apple M6) PEI memory initialization wrapper.

  Keeps T8152's 8 MiB MTP carveout size, /chosen/carveout-memory-map
  reservation scanner (ReserveAdtCarveouts), and verified pairwise-disjoint
  T8152 MMIO map while delegating shared PEI memory initialization to
  AppleMemoryInitPeiCommon.c.inc.

  Copyright (c) 2026 Aurora Silicon.
  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#include <PiPei.h>

#include <Library/AppleDTLib.h>
#include <Library/BaseLib.h>
#include <Library/DebugLib.h>
#include <Library/HobLib.h>
#include <Library/PcdLib.h>

// 12 T8152 core MMIO ranges + DRAM + framebuffer + terminator = 15 descriptors.
#define MAX_VIRTUAL_MEMORY_MAP_DESCRIPTORS  28
#define APPLE_MEMINIT_SOC_NAME              "T8152"

// T8152 laptop MTP SCM-over-RTKit carveout: 8 MiB at PcdAppleMtpStagingBase
// (TX ring, RX ring, wake ring, and 1 MiB staging/telemetry window; matches
// Platform/J804BoardPkg/AcpiTables/MTP.asl).
#define APPLE_MEMINIT_MTP_SIZE  0x800000ULL

STATIC BOOLEAN
ReserveMemoryRegion (
  IN EFI_PHYSICAL_ADDRESS  ReservedRegionBase,
  IN UINT64                ReservedRegionSize
  );

typedef struct {
  UINT64  RamBase;
  UINT64  RamTop;
  UINT64  FdBase;
  UINT64  FdTop;
  UINT64  UefiBase;
  UINT64  UefiTop;
} T8152_CARVEOUT_CTX;

STATIC UINT64
ReadLe64 (
  IN CONST UINT8  *Bytes
  )
{
  return ((UINT64)Bytes[0]) |
         ((UINT64)Bytes[1] << 8) |
         ((UINT64)Bytes[2] << 16) |
         ((UINT64)Bytes[3] << 24) |
         ((UINT64)Bytes[4] << 32) |
         ((UINT64)Bytes[5] << 40) |
         ((UINT64)Bytes[6] << 48) |
         ((UINT64)Bytes[7] << 56);
}

STATIC VOID
ReserveSystemMemoryOverlap (
  IN EFI_PHYSICAL_ADDRESS  RangeBase,
  IN EFI_PHYSICAL_ADDRESS  RangeTop
  )
{
  EFI_PEI_HOB_POINTERS  NextHob;

  if (RangeBase >= RangeTop) {
    return;
  }

  //
  // Punch out every intersection of [RangeBase, RangeTop) with current
  // EFI_RESOURCE_SYSTEM_MEMORY HOBs. Re-scan after any split because
  // BuildResourceDescriptorHob() appends to the HOB list.
  //
  for ( ; ; ) {
    BOOLEAN  Punched = FALSE;

    for (NextHob.Raw = GetHobList ();
         NextHob.Raw != NULL;
         NextHob.Raw = GetNextHob (EFI_HOB_TYPE_RESOURCE_DESCRIPTOR, NextHob.Raw))
    {
      if (NextHob.ResourceDescriptor->ResourceType == EFI_RESOURCE_SYSTEM_MEMORY) {
        UINT64  HobStart = NextHob.ResourceDescriptor->PhysicalStart;
        UINT64  HobTop   = HobStart + NextHob.ResourceDescriptor->ResourceLength;
        UINT64  OvStart  = (RangeBase > HobStart) ? RangeBase : HobStart;
        UINT64  OvTop    = (RangeTop < HobTop) ? RangeTop : HobTop;

        if ((OvStart < OvTop) && ReserveMemoryRegion (OvStart, OvTop - OvStart)) {
          Punched = TRUE;
          break;
        }
      }

      NextHob.Raw = GET_NEXT_HOB (NextHob);
    }

    if (!Punched) {
      break;
    }
  }
}

STATIC VOID
ReserveRangeExcludingProtected (
  IN CONST T8152_CARVEOUT_CTX  *Ctx,
  IN UINT64                    Base,
  IN UINT64                    Top
  )
{
  if (Base >= Top) {
    return;
  }

  if ((Base < Ctx->FdTop) && (Ctx->FdBase < Top)) {
    DEBUG ((DEBUG_WARN, "MemoryInitPeiLib: carveout [0x%lx, 0x%lx) overlaps FD; skipping FD\n", Base, Top));
    if (Base < Ctx->FdBase) {
      ReserveRangeExcludingProtected (Ctx, Base, Ctx->FdBase);
    }

    if (Top > Ctx->FdTop) {
      ReserveRangeExcludingProtected (Ctx, Ctx->FdTop, Top);
    }

    return;
  }

  if ((Base < Ctx->UefiTop) && (Ctx->UefiBase < Top)) {
    DEBUG ((DEBUG_WARN, "MemoryInitPeiLib: carveout [0x%lx, 0x%lx) overlaps UEFI region; skipping UEFI\n", Base, Top));
    if (Base < Ctx->UefiBase) {
      ReserveRangeExcludingProtected (Ctx, Base, Ctx->UefiBase);
    }

    if (Top > Ctx->UefiTop) {
      ReserveRangeExcludingProtected (Ctx, Ctx->UefiTop, Top);
    }

    return;
  }

  ReserveSystemMemoryOverlap (Base, Top);
}

STATIC int
ReserveCarveoutCallback (
  IN VOID          *Context,
  IN dt_node_t     *Node,
  IN int           Depth,
  IN CONST CHAR8   *Key,
  IN VOID          *Value,
  IN UINTN         Length
  )
{
  CONST T8152_CARVEOUT_CTX  *Ctx = Context;
  UINT64                    Base;
  UINT64                    Size;
  UINT64                    Top;

  if ((AsciiStrnCmp (Key, "region-id-", 10) != 0) || (Length < 2 * sizeof (UINT64))) {
    return 0;
  }

  // region-id-24 describes usable DRAM itself, not a firmware carveout.
  if (AsciiStrnCmp (Key, "region-id-24", 13) == 0) {
    return 0;
  }

  Base = ReadLe64 ((CONST UINT8 *)Value);
  Size = ReadLe64 ((CONST UINT8 *)Value + sizeof (UINT64));
  if ((Size == 0) || (Base > MAX_UINT64 - Size)) {
    return 0;
  }

  Top = Base + Size;
  if ((Base <= Ctx->RamBase) && (Top >= Ctx->RamTop)) {
    return 0;
  }

  if ((Top <= Ctx->RamBase) || (Base >= Ctx->RamTop)) {
    return 0;
  }

  if (Base < Ctx->RamBase) {
    Base = Ctx->RamBase;
  }

  if (Top > Ctx->RamTop) {
    Top = Ctx->RamTop;
  }

  Base &= ~(UINT64)EFI_PAGE_MASK;
  if (Top <= MAX_UINT64 - EFI_PAGE_MASK) {
    Top = ALIGN_VALUE (Top, EFI_PAGE_SIZE);
  }

  if (Top > Ctx->RamTop) {
    Top = Ctx->RamTop & ~(UINT64)EFI_PAGE_MASK;
  }

  ReserveRangeExcludingProtected (Ctx, Base, Top);
  DEBUG ((DEBUG_INFO, "MemoryInitPeiLib: reserved ADT carveout %a [0x%lx, 0x%lx)\n", Key, Base, Top));
  return 0;
}

STATIC VOID
ReserveAdtCarveouts (
  IN EFI_PHYSICAL_ADDRESS  SystemMemoryBase,
  IN EFI_PHYSICAL_ADDRESS  SystemMemoryTop,
  IN EFI_PHYSICAL_ADDRESS  FdBase,
  IN EFI_PHYSICAL_ADDRESS  FdTop,
  IN EFI_PHYSICAL_ADDRESS  UefiMemoryBase,
  IN UINT64                UefiMemorySize
  )
{
  dt_node_t           *Carveouts;
  T8152_CARVEOUT_CTX  Ctx;

  Carveouts = dt_get ("/chosen/carveout-memory-map");
  if (Carveouts == NULL) {
    return;
  }

  Ctx.RamBase  = SystemMemoryBase;
  Ctx.RamTop   = SystemMemoryTop;
  Ctx.FdBase   = FdBase;
  Ctx.FdTop    = FdTop;
  Ctx.UefiBase = UefiMemoryBase;
  Ctx.UefiTop  = (UefiMemorySize <= MAX_UINT64 - UefiMemoryBase) ?
                 (UefiMemoryBase + UefiMemorySize) : MAX_UINT64;

  dt_parse (Carveouts, -1, NULL, NULL, NULL, ReserveCarveoutCallback, &Ctx);
}

#define APPLE_MEMINIT_POST_MTP_HOOK(SystemMemoryTop, FdTop, UefiMemoryBase, UefiMemorySize) \
  ReserveAdtCarveouts ( \
    PcdGet64 (PcdSystemMemoryBase), \
    (SystemMemoryTop), \
    PcdGet64 (PcdFdBaseAddress), \
    (FdTop), \
    (UefiMemoryBase), \
    (UefiMemorySize) \
    )

#define APPLE_MEMINIT_MAP_MMIO_RANGES() \
  do { \
    /* Unconditional T8152 MMIO map (pairwise-disjoint, verified against J804/J873 ADT). */ \
    MAP_DEVICE_RANGE (0x300700000ULL, 0xD0000);   /* pmgr-child reg[0] */ \
    MAP_DEVICE_RANGE (0x301000000ULL, 0x1cc000);  /* AIC3 */ \
    MAP_DEVICE_RANGE (0x308128000ULL, 0x8000);    /* DockChannel */ \
    MAP_DEVICE_RANGE (0x308280000ULL, 0x80000);   /* pmgr-child reg[1] (NUB, incl. WD1 at 0x3082b0000) */ \
    MAP_DEVICE_RANGE (0x308900000ULL, 0x110000);  /* nub-spmi-a0 + nub-spmi-a1 */ \
    MAP_DEVICE_RANGE (0x314700000ULL, 0x20000);   /* mtp ASCWrap-v8 post-office */ \
    MAP_DEVICE_RANGE (0x316000000ULL, 0x30000);   /* ans ASCWrap-v8 post-office */ \
    MAP_DEVICE_RANGE (0x321600000ULL, 0x74000);   /* ans ASC wrapper */ \
    MAP_DEVICE_RANGE (0x325C50000ULL, 0xC000);    /* sart-ans v4 */ \
    MAP_DEVICE_RANGE (0x325CC0000ULL, 0x60000);   /* ans NVMe + NVMMU */ \
    MAP_DEVICE_RANGE (0x331200000ULL, 0x4000);    /* uart0 / carrier vUART */ \
    MAP_DEVICE_RANGE (0x408000000ULL, 0xC000000); /* ATC1 + ATC3 USB-C/USB4 blocks */ \
  } while (FALSE)

#include <Library/AppleMemoryInitPeiCommon.c.inc>
