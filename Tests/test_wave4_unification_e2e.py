#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""
End-to-end host verification for Wave 4 unification & cross-Mac parity:

1. T811XFamilyPkg 8 GiB RAM bounds & MTP staging lockstep (0x900000000):
   Compiles real Silicon/Apple/T811XFamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.c
   under ASan/UBSan and exercises ReserveBootHandoff() + ReserveMtpHandoff().
2. Dead/buggy static MESA.asl retirement (J815 / J514s) while preserving J804 contracts.
3. AcpiDisplayGpuPublisher.c cross-Mac MMIO collision fix:
   Compiles real Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AcpiDisplayGpuPublisher.c
   under ASan/UBSan and verifies NtasiSelectLegacyDisplayWindows() live-ADT gating (which guards
   legacy WDDM NTAS0024) + retirement of standalone NtasiInstallDisplayTable() (NTAS0070).
4. AppleSiliconPciPlatformDxe unified multi-SoC PCIe fix:
   Compiles real Silicon/Apple/AppleSiliconPkg/Drivers/AppleSiliconPciPlatformDxe/AppleSiliconPciPlatformDxe.c
   and AppleSiliconPciPlatformDxe.h under ASan/UBSan and verifies apcie/apcie0 probing,
   all M1-M6 compatible layouts (up to 8 ports), T8142/T8152 clean skip, PHY reg[shared+i*per_port+2]
   with legacy fallback on T8103/T6000/T8112, scoped dt_find(), sparse port continuation,
   function-perst validation, IsT602xOrNewer() including 0x8140/0x6051, and non-asserting
   per-port timeout handling.

Failure modes enumerated before implementation:
  T1-T8:  T811X 8 GiB OOB PCDs, MTP collision/missing reservation, unsafe handoff/policy
          admission, phantom desktop MTP reservation, partial RAM overlap.
  M1-M3:  Stale J815/J514s MESA.asl or J815MESA check left behind, or J804 contract broken.
  D1-D6:  Cross-Mac 0x388000000 MMIO publication, unified-marker collision, missing disp0/dcp,
          mismatched disp0 reg[0] base, over-rejection on valid T6020/T6021 (dcp0 or dcp),
          EFI_NOT_FOUND aborting AcpiPlatformEntryPoint().
  P1-P12: Missing apcie/apcie0 crash, apcie0 missed, wrong (shared, per_port) stride,
          wrong PHY offset on T6020+, touching T8142/T8152, unscoped child lookup, sparse port
          truncation, NULL/short function-perst UB, UINTN* cast UB on UINT32 EcamCfgRegionSize,
          missing 0x8140/0x6051 in T602x+ check, ASSERT_EFI_ERROR on port failure, malformed
          #ports/reg geometry.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

MU_ROOT = Path(__file__).resolve().parents[1]


def parse_dsc_pcds(path: Path) -> dict[str, str]:
    pcds: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or "|" not in line or line.startswith("[") or line.startswith("!"):
            continue
        key, rest = line.split("|", 1)
        val = rest.split("|", 1)[0].strip()
        pcds[key.strip()] = val
    return pcds


def inf_sources(path: Path) -> list[str]:
    entries: list[str] = []
    inside = False
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line.startswith("["):
            inside = line.lower().startswith("[sources")
        elif inside and line:
            entries.append(line)
    return entries


# ---------------------------------------------------------------------------
# Host harness 1: T811X MemoryInitPeiLib.c (ASan + UBSan)
# ---------------------------------------------------------------------------
T811X_MEMORY_PEIM_HOST_H = r'''
#ifndef T811X_MEMORY_PEIM_HOST_H_
#define T811X_MEMORY_PEIM_HOST_H_
#include <assert.h>
#include <stdbool.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t  UINT8;
typedef uint16_t UINT16;
typedef uint32_t UINT32;
typedef uint64_t UINT64;
typedef int32_t  INT32;
typedef int64_t  INT64;
typedef size_t   UINTN;
typedef ptrdiff_t INTN;
typedef char     CHAR8;
typedef bool     BOOLEAN;
typedef void     VOID;
typedef uint64_t EFI_PHYSICAL_ADDRESS;
typedef uint64_t EFI_RESOURCE_ATTRIBUTE_TYPE;
typedef uint64_t EFI_STATUS;
typedef uint64_t RETURN_STATUS;

typedef struct {
  UINT32 Data1;
  UINT16 Data2;
  UINT16 Data3;
  UINT8  Data4[8];
} EFI_GUID;

typedef struct {
  UINT64 PhysicalBase;
  UINT64 VirtualBase;
  UINT64 Length;
  UINT32 Attributes;
} ARM_MEMORY_REGION_DESCRIPTOR;
typedef UINT32 ARM_MEMORY_REGION_ATTRIBUTES;

typedef struct {
  int    ResourceType;
  UINT64 ResourceAttribute;
  UINT64 PhysicalStart;
  UINT64 ResourceLength;
} EFI_HOB_RESOURCE_DESCRIPTOR;

typedef union {
  EFI_HOB_RESOURCE_DESCRIPTOR *ResourceDescriptor;
  void                        *Raw;
} EFI_PEI_HOB_POINTERS;

#define IN
#define OUT
#define OPTIONAL
#define CONST const
#define STATIC static
#define EFIAPI
#define TRUE true
#define FALSE false
#define SIZE_16KB 0x4000ULL
#define SIZE_1GB 0x40000000ULL
#define SIZE_2GB 0x80000000ULL
#define SIZE_4GB 0x100000000ULL
#define BIT0 (1U << 0)
#define EFI_PAGE_SIZE 0x1000ULL
#define EFI_PAGE_MASK 0xFFFULL
#define MAX_UINT32 0xFFFFFFFFU
#define MAX_UINT64 0xFFFFFFFFFFFFFFFFULL
#define EFI_SUCCESS 0ULL
#define EFI_OUT_OF_RESOURCES 0x8000000000000009ULL
#define EFI_COMPROMISED_DATA 0x8000000000000021ULL
#define EFI_ERROR(s) (((int64_t)(s)) < 0)
#define DEBUG_INFO 0
#define DEBUG_WARN 1
#define DEBUG_ERROR 2
#define DEBUG(x) ((void)0)
#define ASSERT(x) assert(x)
#define STATIC_ASSERT _Static_assert
#define OFFSET_OF(t, f) offsetof(t, f)
#define SIGNATURE_16(a, b) ((UINT16)(a) | ((UINT16)(b) << 8))
#define SIGNATURE_32(a, b, c, d) ((UINT32)SIGNATURE_16(a, b) | ((UINT32)SIGNATURE_16(c, d) << 16))
#define SIGNATURE_64(a, b, c, d, e, f, g, h) \
  ((UINT64)SIGNATURE_32(a, b, c, d) | ((UINT64)SIGNATURE_32(e, f, g, h) << 32))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define ALIGN_VALUE(v, a) (((v) + ((a) - 1)) & ~((a) - 1))
#define EFI_SIZE_TO_PAGES(s) (((s) + EFI_PAGE_SIZE - 1) / EFI_PAGE_SIZE)
#define ARM_MEMORY_REGION_ATTRIBUTE_WRITE_BACK 1
#define ARM_MEMORY_REGION_ATTRIBUTE_UNCACHED_UNBUFFERED 2
#define ARM_MEMORY_REGION_ATTRIBUTE_DEVICE 3
#define EFI_HOB_TYPE_RESOURCE_DESCRIPTOR 1
#define EFI_RESOURCE_SYSTEM_MEMORY 0
#define EFI_RESOURCE_MEMORY_RESERVED 5
#define EFI_RESOURCE_ATTRIBUTE_PRESENT 1
#define EFI_RESOURCE_ATTRIBUTE_INITIALIZED 2
#define EFI_RESOURCE_ATTRIBUTE_WRITE_COMBINEABLE 4
#define EFI_RESOURCE_ATTRIBUTE_WRITE_THROUGH_CACHEABLE 8
#define EFI_RESOURCE_ATTRIBUTE_WRITE_BACK_CACHEABLE 16
#define EFI_RESOURCE_ATTRIBUTE_TESTED 32
#define EfiReservedMemoryType 0
#define EfiBootServicesData 4
#define GET_NEXT_HOB(h) ((void *)((h).ResourceDescriptor + 1))

extern UINT64 Host_PcdSystemMemoryBase;
extern UINT64 Host_PcdSystemMemorySize;
extern UINT64 Host_PcdFdBaseAddress;
extern UINT32 Host_PcdFdSize;
extern UINT64 Host_PcdBootArgsPointer;
extern UINT64 Host_PcdAdtPointer;
extern UINT64 Host_PcdAppleMtpStagingBase;
extern UINT64 Host_PcdFrameBufferAddress;
extern UINT64 Host_PcdFrameBufferSize;
extern UINT64 Host_PcdAppleWirelessDartPageTableBase;
extern UINT32 Host_PcdAppleWirelessDartPageTableSize;
extern UINT32 Host_PcdCoreCount;
extern UINT32 Host_PcdAppleSocIdentifier;

#define PcdGet64(x)        (Host_##x)
#define FixedPcdGet64(x)   (Host_##x)
#define PcdGet32(x)        (Host_##x)
#define FixedPcdGet32(x)   (Host_##x)
#define PatchPcdSet64(x,v) ((Host_##x) = (UINT64)(v))
#define PatchPcdSet32(x,v) ((Host_##x) = (UINT32)(v))
#define FeaturePcdGet(x)   FALSE

void *GetHobList(void);
void *GetNextHob(int type, void *hob);
void BuildResourceDescriptorHob(int type, UINT64 attr, UINT64 base, UINT64 size);
void BuildMemoryAllocationHob(UINT64 base, UINT64 size, int type);
void *BuildGuidDataHob(const EFI_GUID *guid, const void *data, UINTN size);
void *AllocatePages(UINTN pages);
RETURN_STATUS ArmConfigureMmu(ARM_MEMORY_REGION_DESCRIPTOR *table, void **base, UINTN *size);
UINTN AsciiSPrint(char *str, UINTN size, const char *format, ...);
void BuildMemoryTypeInformationHob(void);
EFI_STATUS MemoryPeim(EFI_PHYSICAL_ADDRESS base, UINT64 size);
#endif
'''

T811X_MEMORY_PEIM_HOST_C = r'''
#include "t811x_host.h"
#include <Library/AppleDTLib.h>
#include <AppendedRamdisk.h>
#include <IndustryStandard/AuraMtpHandoff.h>

UINT64 Host_PcdSystemMemoryBase, Host_PcdSystemMemorySize, Host_PcdFdBaseAddress;
UINT32 Host_PcdFdSize;
UINT64 Host_PcdBootArgsPointer, Host_PcdAdtPointer, Host_PcdAppleMtpStagingBase;
UINT64 Host_PcdFrameBufferAddress, Host_PcdFrameBufferSize;
UINT64 Host_PcdAppleWirelessDartPageTableBase;
UINT32 Host_PcdAppleWirelessDartPageTableSize;
UINT32 Host_PcdCoreCount;
UINT32 Host_PcdAppleSocIdentifier = 0x8112U;

static dt_node_t g_chosen, g_mtp;
static bool g_has_chosen, g_has_mtp, g_has_mtp_prop;
static UINT8 g_mtp_prop[4];
static size_t g_mtp_prop_len;

static EFI_HOB_RESOURCE_DESCRIPTOR g_hobs[64];
static size_t g_hob_count;
static bool g_mmu_installed;
static unsigned g_alloc_count;
static UINT64 g_alloc_base, g_alloc_size;
static ARM_MEMORY_REGION_DESCRIPTOR g_vmap[128];

void *GetHobList(void) { return g_hobs; }
void *GetNextHob(int type, void *hob) {
  assert(type == EFI_HOB_TYPE_RESOURCE_DESCRIPTOR);
  return (EFI_HOB_RESOURCE_DESCRIPTOR *)hob < g_hobs + g_hob_count ? hob : NULL;
}
void BuildResourceDescriptorHob(int type, UINT64 attr, UINT64 base, UINT64 size) {
  assert(g_hob_count < ARRAY_SIZE(g_hobs));
  g_hobs[g_hob_count++] = (EFI_HOB_RESOURCE_DESCRIPTOR){type, attr, base, size};
}
void BuildMemoryAllocationHob(UINT64 base, UINT64 size, int type) {
  assert(type == EfiBootServicesData);
  g_alloc_count++;
  g_alloc_base = base;
  g_alloc_size = size;
}
void *BuildGuidDataHob(const EFI_GUID *guid, const void *data, UINTN size) {
  (void)guid; (void)size; return (void *)data;
}
void *AllocatePages(UINTN pages) {
  assert(pages * EFI_PAGE_SIZE <= sizeof(g_vmap));
  return g_vmap;
}
RETURN_STATUS ArmConfigureMmu(ARM_MEMORY_REGION_DESCRIPTOR *table, void **base, UINTN *size) {
  assert(table == g_vmap);
  g_mmu_installed = true;
  *base = table;
  *size = 4096;
  return 0;
}
UINTN AsciiSPrint(char *str, UINTN size, const char *format, ...) {
  va_list ap; va_start(ap, format);
  int n = vsnprintf(str, size, format, ap);
  va_end(ap);
  return n < 0 ? 0 : (UINTN)n;
}
dt_node_t *dt_get(const char *name) {
  if (!strcmp(name, "/chosen")) return g_has_chosen ? &g_chosen : NULL;
  if (!strcmp(name, "/arm-io/mtp")) return g_has_mtp ? &g_mtp : NULL;
  return NULL;
}
void *dt_node_prop(dt_node_t *node, const char *name, size_t *length) {
  if (node == &g_chosen && !strcmp(name, AURA_MTP_DISABLED_PROPERTY) && g_has_mtp_prop) {
    *length = g_mtp_prop_len;
    return g_mtp_prop;
  }
  return NULL;
}
void *dt_prop(dt_node_t *node, const char *key, UINTN *length) {
  (void)node; (void)key; (void)length;
  return NULL;
}
int dt_node_reg(dt_node_t *node, UINT32 idx, UINT64 *paddr, UINT64 *psize) {
  (void)node; (void)idx; (void)paddr; (void)psize;
  return -1;
}
int dt_parse(dt_node_t *node, int depth, UINTN *offp,
             int (*cb_node)(void*, dt_node_t*, int), void *cbn_arg,
             int (*cb_prop)(void*, dt_node_t*, int, const char*, void*, UINTN), void *cbp_arg) {
  (void)node; (void)depth; (void)offp; (void)cb_node; (void)cbn_arg; (void)cb_prop; (void)cbp_arg;
  return 0;
}
void BuildMemoryTypeInformationHob(void) { abort(); }

static void reset_state(void) {
  g_hob_count = 0;
  g_mmu_installed = false;
  g_alloc_count = 0;
  g_alloc_base = g_alloc_size = 0;
  g_has_chosen = true;
  g_has_mtp = true;
  g_has_mtp_prop = false;
  memset(g_mtp_prop, 0, sizeof(g_mtp_prop));
  g_mtp_prop_len = 4;
  Host_PcdCoreCount = 0;
  Host_PcdFrameBufferAddress = 0;
  Host_PcdFrameBufferSize = 0;
}

static bool run_case(const char *name) {
  reset_state();
  const UINT64 arena_sz = 64ULL * 1024 * 1024;
  void *arena = aligned_alloc(4096, arena_sz);
  assert(arena != NULL);
  memset(arena, 0, arena_sz);
  UINT64 base = (UINT64)(UINTN)arena;

  Host_PcdSystemMemoryBase = base;
  Host_PcdSystemMemorySize = arena_sz;
  Host_PcdFdBaseAddress    = base + 2ULL * 1024 * 1024;
  Host_PcdFdSize           = 1024 * 1024;
  Host_PcdAppleMtpStagingBase = base + 16ULL * 1024 * 1024;
  Host_PcdBootArgsPointer  = base + 32ULL * 1024 * 1024;
  Host_PcdAdtPointer       = Host_PcdBootArgsPointer + 0x4000;
  UINT64 uefi_base = base + 48ULL * 1024 * 1024;
  UINT64 uefi_size = 16ULL * 1024 * 1024;

  struct boot_args *ba = (struct boot_args *)(UINTN)Host_PcdBootArgsPointer;
  ba->devtree_size = 0x80000;

  bool expect_ok = false;
  bool expect_mtp_reserved = false;

  if (!strcmp(name, "mtp-laptop-active")) {
    expect_ok = true; expect_mtp_reserved = true;
  } else if (!strcmp(name, "mtp-laptop-enabled0")) {
    g_has_mtp_prop = true; g_mtp_prop[0] = 0;
    expect_ok = true; expect_mtp_reserved = true;
  } else if (!strcmp(name, "mtp-laptop-disabled1")) {
    g_has_mtp_prop = true; g_mtp_prop[0] = 1;
    expect_ok = true; expect_mtp_reserved = false;
  } else if (!strcmp(name, "mtp-desktop-no-node")) {
    g_has_mtp = false;
    expect_ok = true; expect_mtp_reserved = false;
  } else if (!strcmp(name, "mtp-no-chosen")) {
    g_has_chosen = false;
    expect_ok = true; expect_mtp_reserved = true;
  } else if (!strcmp(name, "mtp-invalid-length")) {
    g_has_mtp_prop = true; g_mtp_prop_len = 3;
    expect_ok = false;
  } else if (!strcmp(name, "mtp-invalid-value")) {
    g_has_mtp_prop = true; g_mtp_prop[0] = 2;
    expect_ok = false;
  } else if (!strcmp(name, "mtp-outside-below")) {
    Host_PcdAppleMtpStagingBase = base - AURA_J813_MTP_RESERVED_SIZE;
    expect_ok = true; expect_mtp_reserved = false;
  } else if (!strcmp(name, "mtp-outside-above")) {
    Host_PcdAppleMtpStagingBase = base + arena_sz;
    expect_ok = true; expect_mtp_reserved = false;
  } else if (!strcmp(name, "mtp-partial-start")) {
    Host_PcdAppleMtpStagingBase = base - 0x100000ULL;
    expect_ok = false;
  } else if (!strcmp(name, "mtp-partial-end")) {
    Host_PcdAppleMtpStagingBase = base + arena_sz - 0x100000ULL;
    expect_ok = false;
  } else if (!strcmp(name, "mtp-overlap-fd")) {
    Host_PcdAppleMtpStagingBase = Host_PcdFdBaseAddress;
    expect_ok = false;
  } else if (!strcmp(name, "mtp-overlap-uefi")) {
    Host_PcdAppleMtpStagingBase = uefi_base;
    expect_ok = false;
  } else if (!strcmp(name, "mtp-overlap-boot")) {
    Host_PcdAppleMtpStagingBase = Host_PcdBootArgsPointer;
    expect_ok = false;
  } else if (!strcmp(name, "mtp-overlap-hole")) {
    BuildResourceDescriptorHob(EFI_RESOURCE_SYSTEM_MEMORY, 63, base, Host_PcdAppleMtpStagingBase - base);
    BuildResourceDescriptorHob(EFI_RESOURCE_MEMORY_RESERVED, 0, Host_PcdAppleMtpStagingBase, 0x1000);
    BuildResourceDescriptorHob(EFI_RESOURCE_SYSTEM_MEMORY, 63, Host_PcdAppleMtpStagingBase + 0x1000,
                               base + arena_sz - Host_PcdAppleMtpStagingBase - 0x1000);
    expect_ok = false;
  } else if (!strcmp(name, "boot-zero-adt")) {
    ba->devtree_size = 0; expect_ok = false;
  } else if (!strcmp(name, "boot-oversize-adt")) {
    ba->devtree_size = 0x400001; expect_ok = false;
  } else if (!strcmp(name, "boot-unaligned")) {
    Host_PcdAdtPointer++; expect_ok = false;
  } else if (!strcmp(name, "boot-outside-ram")) {
    Host_PcdSystemMemorySize = 16ULL * 1024 * 1024; expect_ok = false;
  } else if (!strcmp(name, "boot-overlap-fd")) {
    Host_PcdFdBaseAddress = Host_PcdBootArgsPointer; expect_ok = false;
  } else if (!strcmp(name, "boot-overlap-uefi")) {
    uefi_base = Host_PcdBootArgsPointer; uefi_size = 8ULL * 1024 * 1024; expect_ok = false;
  } else if (!strcmp(name, "boot-overlap-appended")) {
    NTASI_APPENDED_RAMDISK_HEADER *h = (void *)(UINTN)(Host_PcdFdBaseAddress + Host_PcdFdSize);
    h->Signature = NTASI_APPENDED_RAMDISK_SIGNATURE;
    h->Version = NTASI_APPENDED_RAMDISK_VERSION;
    h->HeaderSize = 4096;
    h->ImageSize = 32ULL * 1024 * 1024;
    h->HeaderCrc32 = NtasiAppendedRamdiskCrc32(h, offsetof(NTASI_APPENDED_RAMDISK_HEADER, HeaderCrc32));
    expect_ok = false;
  } else {
    fprintf(stderr, "unknown case %s\n", name);
    free(arena);
    return false;
  }

  UINT64 boot_start = Host_PcdBootArgsPointer;
  UINT64 boot_end   = Host_PcdAdtPointer + 0x400000ULL;
  UINT64 mtp_start  = Host_PcdAppleMtpStagingBase;
  UINT64 mtp_end    = mtp_start + AURA_J813_MTP_RESERVED_SIZE;

  EFI_STATUS st = MemoryPeim(uefi_base, uefi_size);
  bool ok = true;

  if (expect_ok) {
    if (st != EFI_SUCCESS || !g_mmu_installed) {
      fprintf(stderr, "[FAIL] %s: expected EFI_SUCCESS+MMU, got 0x%llx mmu=%d\n",
              name, (unsigned long long)st, (int)g_mmu_installed);
      ok = false;
    } else {
      bool boot_res = false, boot_alloc = false;
      bool mtp_res = false, mtp_alloc = false;
      UINT64 total = 0;
      for (size_t i = 0; i < g_hob_count; i++) {
        UINT64 s = g_hobs[i].PhysicalStart;
        UINT64 e = s + g_hobs[i].ResourceLength;
        total += g_hobs[i].ResourceLength;
        if (g_hobs[i].ResourceType == EFI_RESOURCE_SYSTEM_MEMORY) {
          if (s < boot_end && boot_start < e) boot_alloc = true;
          if (s < mtp_end && mtp_start < e) mtp_alloc = true;
        } else if (g_hobs[i].ResourceType == EFI_RESOURCE_MEMORY_RESERVED) {
          if (s == boot_start && e == boot_end) boot_res = true;
          if (s == mtp_start && e == mtp_end) mtp_res = true;
        }
      }
      if (!boot_res || boot_alloc) {
        fprintf(stderr, "[FAIL] %s: boot handoff not cleanly reserved (res=%d alloc=%d)\n",
                name, (int)boot_res, (int)boot_alloc);
        ok = false;
      }
      if (expect_mtp_reserved && (!mtp_res || mtp_alloc)) {
        fprintf(stderr, "[FAIL] %s: MTP staging not cleanly reserved (res=%d alloc=%d)\n",
                name, (int)mtp_res, (int)mtp_alloc);
        ok = false;
      }
      if (!expect_mtp_reserved && mtp_res) {
        fprintf(stderr, "[FAIL] %s: unexpected MTP reservation\n", name);
        ok = false;
      }
      if (total != Host_PcdSystemMemorySize || g_alloc_count != 1 ||
          g_alloc_base != Host_PcdFdBaseAddress || g_alloc_size != Host_PcdFdSize) {
        fprintf(stderr, "[FAIL] %s: HOB accounting mismatch\n", name);
        ok = false;
      }
    }
  } else {
    if (st == EFI_SUCCESS || g_mmu_installed) {
      fprintf(stderr, "[FAIL] %s: unsafe configuration accepted (status=0x%llx mmu=%d)\n",
              name, (unsigned long long)st, (int)g_mmu_installed);
      ok = false;
    }
  }

  free(arena);
  return ok;
}

int main(void) {
  static const char *cases[] = {
    "mtp-laptop-active", "mtp-laptop-enabled0", "mtp-laptop-disabled1",
    "mtp-desktop-no-node", "mtp-no-chosen", "mtp-invalid-length", "mtp-invalid-value",
    "mtp-outside-below", "mtp-outside-above", "mtp-partial-start", "mtp-partial-end",
    "mtp-overlap-fd", "mtp-overlap-uefi", "mtp-overlap-boot", "mtp-overlap-hole",
    "boot-zero-adt", "boot-oversize-adt", "boot-unaligned", "boot-outside-ram",
    "boot-overlap-fd", "boot-overlap-uefi", "boot-overlap-appended",
  };
  for (size_t i = 0; i < ARRAY_SIZE(cases); i++) {
    if (!run_case(cases[i])) return 1;
  }
  printf("{\"suite\":\"t811x-memory-peim\",\"cases\":%zu,\"result\":\"passed\"}\n", ARRAY_SIZE(cases));
  return 0;
}
'''


# ---------------------------------------------------------------------------
# Host harness 2: AcpiDisplayGpuPublisher.c NtasiSelectLegacyDisplayWindows()
# ---------------------------------------------------------------------------
DISPLAY_PUBLISHER_HARNESS_C = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "acpi-table-loop-host.h"
#define BIT0  (1U << 0)
#define BIT1  (1U << 1)
#define BIT2  (1U << 2)
#define BIT3  (1U << 3)
#define BIT4  (1U << 4)
#define BIT5  (1U << 5)
#define BIT6  (1U << 6)
#define BIT7  (1U << 7)
#define SIZE_16KB  0x4000ULL
#define SIZE_4GB   0x100000000ULL
#define MAX_UINT32 UINT32_MAX
#define EFI_PAGE_SIZE 0x1000ULL
#define EFI_SIZE_TO_PAGES(s) (((s) + EFI_PAGE_SIZE - 1ULL) / EFI_PAGE_SIZE)
#define RUNTIME_PAGE_ALLOCATION_GRANULARITY 0x10000ULL
#define ALIGN_VALUE(Value, Alignment) (((Value) + ((Alignment) - 1ULL)) & ~((Alignment) - 1ULL))
#include "gpu_backing_pool.inc"

struct boot_video {
  UINT64 base;
  UINT64 display;
  UINT64 stride;
  UINT64 width;
  UINT64 height;
  UINT64 depth;
};

struct boot_args {
  UINT16 revision;
  UINT16 version;
  UINT64 virt_base;
  UINT64 phys_base;
  UINT64 mem_size;
  UINT64 top_of_kernel_data;
  struct boot_video video;
  UINT32 machine_type;
  VOID *devtree;
  UINT32 devtree_size;
  union {
    struct { char cmdline[256];  UINT64 boot_flags; UINT64 mem_size_actual; } rv1;
    struct { char cmdline[608];  UINT64 boot_flags; UINT64 mem_size_actual; } rv2;
    struct { char cmdline[1024]; UINT64 boot_flags; UINT64 mem_size_actual; } rv3;
  };
};

struct HOST_DT_NODE { const char *path; };

static struct boot_args g_boot_args;
static UINT64 g_boot_args_ptr;
#undef FixedPcdGet64
#define FixedPcdGet64(x) (g_boot_args_ptr)
#define PcdGet64(x) (0ULL)
#undef FixedPcdGet32
#define FixedPcdGet32(x) (0x6020U)

CONST EFI_GUID gAppleAnsDsdPropertiesGuid = {
  0xdaffd814, 0x6eba, 0x4d8c, {0x8a, 0x91, 0xbc, 0x9b, 0xbf, 0x4a, 0xa3, 0x01}
};

void HostDebugPrint(UINTN Level, const char *Format, ...) { (void)Level; (void)Format; }
VOID FreePool(VOID *Buffer) { free(Buffer); }
VOID *AllocateReservedPages(UINTN Pages) { (void)Pages; return NULL; }
VOID *GetFirstGuidHob(CONST EFI_GUID *Guid) { (void)Guid; return NULL; }
UINTN AsciiSPrint(CHAR8 *StartOfBuffer, UINTN BufferSize, CONST CHAR8 *FormatString, ...) {
  (void)StartOfBuffer; (void)BufferSize; (void)FormatString; return 0;
}

EFI_STATUS AppleAnsAddMemoryResource(AML_OBJECT_NODE_HANDLE CrsNode, UINT64 Base, UINT64 Length) {
  (void)CrsNode; (void)Base; (void)Length; return EFI_SUCCESS;
}

static EFI_STATUS EFIAPI MockGetMemorySpaceMap(UINTN *Count, EFI_GCD_MEMORY_SPACE_DESCRIPTOR **Map) {
  *Count = 0; *Map = NULL; return EFI_SUCCESS;
}
static EFI_STATUS EFIAPI MockAddMemorySpace(EFI_GCD_MEMORY_TYPE T, EFI_PHYSICAL_ADDRESS B, UINT64 L, UINT64 C) {
  (void)T; (void)B; (void)L; (void)C; return EFI_SUCCESS;
}
typedef struct {
  EFI_STATUS (EFIAPI *GetMemorySpaceMap)(UINTN *, EFI_GCD_MEMORY_SPACE_DESCRIPTOR **);
  EFI_STATUS (EFIAPI *AddMemorySpace)(EFI_GCD_MEMORY_TYPE, EFI_PHYSICAL_ADDRESS, UINT64, UINT64);
} EXT_DXE_SERVICES;
static EXT_DXE_SERVICES g_mock_ds = { MockGetMemorySpaceMap, MockAddMemorySpace };
#define gDS (&g_mock_ds)

EFI_STATUS AmlCodeGenDefinitionBlock(CONST CHAR8 *a, CONST CHAR8 *b, CONST CHAR8 *c, UINT32 d, AML_ROOT_NODE_HANDLE *e)
{ (void)a; (void)b; (void)c; (void)d; *e = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenScope(CONST CHAR8 *a, AML_ROOT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenDevice(CONST CHAR8 *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenNameString(CONST CHAR8 *a, CONST CHAR8 *b, AML_OBJECT_NODE_HANDLE c, AML_OBJECT_NODE_HANDLE *d)
{ (void)a; (void)b; (void)c; if (d) *d = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenNameInteger(CONST CHAR8 *a, UINT64 b, AML_OBJECT_NODE_HANDLE c, AML_OBJECT_NODE_HANDLE *d)
{ (void)a; (void)b; (void)c; if (d) *d = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenNameResourceTemplate(CONST CHAR8 *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenRdQWordMemory(BOOLEAN a, BOOLEAN b, BOOLEAN c, BOOLEAN d, AML_MEMORY_ATTRIBUTES_MEM e, BOOLEAN f,
                                   UINT64 g, UINT64 h, UINT64 i, UINT64 j, UINT64 k, UINT8 l, CONST CHAR8 *m,
                                   AML_MEMORY_ATTRIBUTES_MTP n, BOOLEAN o, AML_OBJECT_NODE_HANDLE p, AML_OBJECT_NODE_HANDLE *q)
{ (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)h;(void)i;(void)j;(void)k;(void)l;(void)m;(void)n;(void)o;(void)p; if (q) *q = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenRdInterrupt(BOOLEAN a, BOOLEAN b, BOOLEAN c, BOOLEAN d, UINT32 *e, UINT8 f, AML_OBJECT_NODE_HANDLE g, AML_OBJECT_NODE_HANDLE *h)
{ (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g; if (h) *h = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenNamePackage(CONST CHAR8 *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlAddDeviceDataDescriptorPackage(CONST EFI_GUID *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlAddNameIntegerPackage(CONST CHAR8 *a, UINT64 b, AML_OBJECT_NODE_HANDLE c)
{ (void)a; (void)b; (void)c; return EFI_SUCCESS; }
EFI_STATUS AmlSerializeDefinitionBlock(AML_ROOT_NODE_HANDLE a, EFI_ACPI_DESCRIPTION_HEADER **b)
{ (void)a; *b = calloc(1, sizeof(EFI_ACPI_DESCRIPTION_HEADER)); (*b)->Length = sizeof(EFI_ACPI_DESCRIPTION_HEADER); return EFI_SUCCESS; }
EFI_STATUS AmlDeleteTree(AML_ROOT_NODE_HANDLE a) { (void)a; return EFI_SUCCESS; }

static struct HOST_DT_NODE g_n_chosen = {"/chosen"}, g_n_disp0 = {"/arm-io/disp0"},
                           g_n_dcp = {"/arm-io/dcp"}, g_n_dcp0 = {"/arm-io/dcp0"};

typedef struct {
  bool   has_chip;
  UINT32 chip_id;
  bool   has_disp0;
  bool   has_dcp;
  bool   has_dcp0;
  bool   disp0_reg_ok;
  UINT64 disp0_base;
  bool   has_unified;
  UINT32 unified_val;
} DISP_MOCK;
static DISP_MOCK M;

dt_node_t *dt_get(const char *Name) {
  if (!strcmp(Name, "/chosen")) return &g_n_chosen;
  if (!strcmp(Name, "/arm-io/disp0")) return M.has_disp0 ? &g_n_disp0 : NULL;
  if (!strcmp(Name, "/arm-io/dcp"))   return M.has_dcp   ? &g_n_dcp   : NULL;
  if (!strcmp(Name, "/arm-io/dcp0"))  return M.has_dcp0  ? &g_n_dcp0  : NULL;
  return NULL;
}
void *dt_prop(dt_node_t *Node, const char *Key, UINTN *Length) {
  if (Node == &g_n_chosen) {
    if (!strcmp(Key, "chip-id") && M.has_chip) {
      *Length = sizeof(M.chip_id); return &M.chip_id;
    }
    if (!strcmp(Key, "aura,windows-unified-display-v1") && M.has_unified) {
      *Length = sizeof(M.unified_val); return &M.unified_val;
    }
  }
  return NULL;
}
void *dt_node_prop(dt_node_t *Node, const char *Key, UINTN *Length) { return dt_prop(Node, Key, Length); }
void *dt_get_prop(const char *Device, const char *Prop, UINTN *Size) {
  dt_node_t *n = dt_get(Device);
  return n ? dt_prop(n, Prop, Size) : NULL;
}
int dt_node_reg(dt_node_t *Node, int Index, UINT64 *Base, UINT64 *Size) {
  if (Node == &g_n_disp0 && Index == 0 && M.disp0_reg_ok) {
    if (Base) *Base = M.disp0_base;
    if (Size) *Size = 0x4000000ULL;
    return 0;
  }
  return -1;
}

#include "display_pub_unit.inc"

static void reset_mock(void) {
  memset(&M, 0, sizeof(M));
  memset(&g_boot_args, 0, sizeof(g_boot_args));
  g_boot_args.revision = 2;
  g_boot_args.phys_base = 0x10001000000ULL;
  g_boot_args.mem_size  = 0x3D0000000ULL;
  g_boot_args.rv2.mem_size_actual = 0x400000000ULL;
  g_boot_args.video.base   = 0x103E0000000ULL;
  g_boot_args.video.width  = 3024;
  g_boot_args.video.height = 1964;
  g_boot_args.video.stride = 3024 * 4;
  g_boot_args.video.depth  = 30;
  g_boot_args_ptr = (UINT64)(UINTN)&g_boot_args;

  M.has_chip = true;
  M.chip_id = 0x6020;
  M.has_disp0 = true;
  M.has_dcp0 = true;
  M.has_dcp = false;
  M.disp0_reg_ok = true;
  M.disp0_base = 0x388000000ULL;
  M.has_unified = false;
  M.unified_val = 0;
}

int main(void) {
  CONST NTASI_DISPLAY_WINDOW *wins = NULL;
  UINTN count = 0;
  UINT64 fb_base = 0, fb_len = 0;

  /* 1. Valid T6020 with real hardware /arm-io/dcp0 */
  reset_mock();
  assert(NtasiSelectLegacyDisplayWindows("AppleAgxWddm", "NTAS0024", M.chip_id, &wins, &count) == EFI_SUCCESS);
  assert(wins != NULL && count == 6 && wins[0].Base == 0x388000000ULL);
  assert(NtasiResolveBootFramebuffer(NULL, &fb_base, &fb_len) == EFI_SUCCESS && fb_base == g_boot_args.video.base);

  /* 2. Valid T6021 with /arm-io/dcp and unified marker == 0 */
  reset_mock();
  M.chip_id = 0x6021; M.has_dcp0 = false; M.has_dcp = true;
  M.has_unified = true; M.unified_val = 0;
  assert(NtasiSelectLegacyDisplayWindows("AppleAgxWddm", "NTAS0024", M.chip_id, &wins, &count) == EFI_SUCCESS);
  assert(wins != NULL && count == 6 && wins[0].Base == 0x388000000ULL);

  /* 3. Valid T6000 with /arm-io/dcp and T6000 disp0 base 0x38A000000 */
  reset_mock();
  M.chip_id = 0x6000; M.has_dcp0 = false; M.has_dcp = true; M.disp0_base = 0x38A000000ULL;
  assert(NtasiSelectLegacyDisplayWindows("AppleAgxWddm", "NTAS0024", M.chip_id, &wins, &count) == EFI_SUCCESS);
  assert(wins != NULL && count == 6 && wins[0].Base == 0x38A000000ULL);

  /* 4. Non-legacy-display chips must return EFI_NOT_FOUND */
  static const UINT32 other_chips[] = { 0x8103, 0x8112, 0x8122, 0x6030, 0x6031, 0x8132, 0x6040, 0x8140, 0x8142, 0x6050, 0x8152 };
  for (size_t i = 0; i < sizeof(other_chips) / sizeof(other_chips[0]); i++) {
    reset_mock();
    M.chip_id = other_chips[i];
    assert(NtasiSelectLegacyDisplayWindows("AppleAgxWddm", "NTAS0024", M.chip_id, &wins, &count) == EFI_NOT_FOUND);
    assert(wins == NULL && count == 0);
  }

  /* 5. Unified display marker == 1 -> EFI_NOT_FOUND */
  reset_mock();
  M.has_unified = true; M.unified_val = 1;
  assert(NtasiSelectLegacyDisplayWindows("AppleAgxWddm", "NTAS0024", M.chip_id, &wins, &count) == EFI_NOT_FOUND);

  /* 6. Missing /arm-io/disp0 -> EFI_NOT_FOUND */
  reset_mock();
  M.has_disp0 = false;
  assert(NtasiSelectLegacyDisplayWindows("AppleAgxWddm", "NTAS0024", M.chip_id, &wins, &count) == EFI_NOT_FOUND);

  /* 7. Missing both /arm-io/dcp0 and /arm-io/dcp -> EFI_NOT_FOUND */
  reset_mock();
  M.has_dcp0 = false; M.has_dcp = false;
  assert(NtasiSelectLegacyDisplayWindows("AppleAgxWddm", "NTAS0024", M.chip_id, &wins, &count) == EFI_NOT_FOUND);

  /* 8. Mismatched disp0 reg[0] base -> EFI_NOT_FOUND */
  reset_mock();
  M.disp0_base = 0x230000000ULL;
  assert(NtasiSelectLegacyDisplayWindows("AppleAgxWddm", "NTAS0024", M.chip_id, &wins, &count) == EFI_NOT_FOUND);

  /* 9. Failed dt_node_reg on disp0 -> EFI_NOT_FOUND */
  reset_mock();
  M.disp0_reg_ok = false;
  assert(NtasiSelectLegacyDisplayWindows("AppleAgxWddm", "NTAS0024", M.chip_id, &wins, &count) == EFI_NOT_FOUND);

  printf("{\"suite\":\"display-publisher\",\"result\":\"passed\"}\n");
  return 0;
}
'''


# ---------------------------------------------------------------------------
# Host harness 3: AppleSiliconPciPlatformDxe.{c,h} (ASan + UBSan)
# ---------------------------------------------------------------------------
PCIE_HOST_H = r'''
#ifndef PCIE_HOST_H_
#define PCIE_HOST_H_
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t  UINT8;
typedef uint16_t UINT16;
typedef uint32_t UINT32;
typedef uint64_t UINT64;
typedef int32_t  INT32;
typedef size_t   UINTN;
typedef ptrdiff_t INTN;
typedef char     CHAR8;
typedef bool     BOOLEAN;
typedef void     VOID;
typedef void    *EFI_HANDLE;
typedef void    *EFI_SYSTEM_TABLE;
typedef uint64_t EFI_STATUS;

typedef struct {
  UINT32 Data1; UINT16 Data2; UINT16 Data3; UINT8 Data4[8];
} EFI_GUID;

#define IN
#define OUT
#define OPTIONAL
#define CONST const
#define STATIC static
#define EFIAPI
#define TRUE true
#define FALSE false
#define EFI_SUCCESS 0ULL
#define EFI_INVALID_PARAMETER 0x8000000000000002ULL
#define EFI_OUT_OF_RESOURCES  0x8000000000000009ULL
#define EFI_NOT_FOUND         0x800000000000000EULL
#define EFI_TIMEOUT           0x8000000000000012ULL
#define EFI_ERROR(s) (((int64_t)(s)) < 0)
#define DEBUG_INFO 0
#define DEBUG_WARN 1
#define DEBUG_ERROR 2
#define DEBUG(x) ((void)0)
#define ASSERT(x) assert(x)
#define ASSERT_EFI_ERROR(s) do { g_assert_fired++; assert(!EFI_ERROR(s)); } while (0)
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define BIT(n) (1U << (n))
#define GENMASK(h, l) (((~0U) - (1U << (l)) + 1U) & (~0U >> (31U - (h))))
#define GPIO_MODE_OUTPUT_0 0
#define GPIO_MODE_OUTPUT_1 1

extern int g_assert_fired;
extern UINT32 Host_PcdAppleSocIdentifier;
#define PcdGet32(x) (Host_##x)

typedef struct _EMBEDDED_GPIO EMBEDDED_GPIO;
struct _EMBEDDED_GPIO {
  EFI_STATUS (EFIAPI *Get)(EMBEDDED_GPIO *This, UINT32 Gpio, UINTN *Value);
  EFI_STATUS (EFIAPI *Set)(EMBEDDED_GPIO *This, UINT32 Gpio, UINT32 Mode);
};

typedef struct {
  EFI_STATUS (EFIAPI *LocateProtocol)(const EFI_GUID *Protocol, VOID *Reg, VOID **Interface);
} HOST_BS;

extern HOST_BS *gBS;
extern EFI_GUID gEmbeddedGpioProtocolGuid;

VOID *AllocateZeroPool(UINTN Size);
VOID  FreePool(VOID *Buffer);
UINT32 MmioRead32(UINTN Address);
UINT32 MmioWrite32(UINTN Address, UINT32 Value);
UINTN MicroSecondDelay(UINTN MicroSeconds);
UINTN AsciiSPrint(CHAR8 *Buffer, UINTN Size, CONST CHAR8 *Format, ...);
UINTN AsciiStrLen(CONST CHAR8 *String);
INTN  AsciiStrnCmp(CONST CHAR8 *First, CONST CHAR8 *Second, UINTN Length);
#endif
'''

PCIE_HARNESS_C = r'''
#include "pcie_host.h"
#include <Drivers/AppleSiliconPciPlatformDxe.h>

int g_assert_fired = 0;
UINT32 Host_PcdAppleSocIdentifier = 0x8103;
EFI_GUID gEmbeddedGpioProtocolGuid = { 0 };

/* --- MMIO & GPIO capture --- */
typedef struct {
  UINTN  addr;
  UINT32 val;
  bool   is_write;
} MMIO_OP;

typedef struct {
  UINT32 gpio;
  UINT32 mode;
} GPIO_OP;

static MMIO_OP g_mmio[4096];
static size_t  g_mmio_cnt;
static GPIO_OP g_gpio[256];
static size_t  g_gpio_cnt;
static UINTN   g_timeout_phy_addr;

/* Minimal shadow register store so read-modify-write reflects writes + ACK bits. */
typedef struct { UINTN addr; UINT32 val; } REG_SLOT;
static REG_SLOT g_reg_mem[256];
static size_t   g_reg_mem_cnt;

static UINT32 *reg_slot(UINTN addr) {
  for (size_t i = 0; i < g_reg_mem_cnt; i++) {
    if (g_reg_mem[i].addr == addr) return &g_reg_mem[i].val;
  }
  assert(g_reg_mem_cnt < ARRAY_SIZE(g_reg_mem));
  g_reg_mem[g_reg_mem_cnt].addr = addr;
  g_reg_mem[g_reg_mem_cnt].val  = 0;
  return &g_reg_mem[g_reg_mem_cnt++].val;
}

UINT32 MmioRead32(UINTN Address) {
  UINT32 v = *reg_slot(Address);
  /* Auto-acknowledge REFCLK, PORT_STATUS_READY, PORT_LINKSTS_UP unless timed out. */
  if (Address != g_timeout_phy_addr) {
    if (v & PHY_LANE_CFG_REFCLK0REQ) v |= PHY_LANE_CFG_REFCLK0ACK;
    if (v & PHY_LANE_CFG_REFCLK1REQ) v |= PHY_LANE_CFG_REFCLK1ACK;
  }
  if ((Address & 0xFFF) == PORT_STATUS)  v |= PORT_STATUS_READY;
  if ((Address & 0xFFF) == PORT_LINKSTS) v |= PORT_LINKSTS_UP;
  if (g_mmio_cnt < ARRAY_SIZE(g_mmio)) {
    g_mmio[g_mmio_cnt++] = (MMIO_OP){ Address, v, false };
  }
  return v;
}

UINT32 MmioWrite32(UINTN Address, UINT32 Value) {
  *reg_slot(Address) = Value;
  if (g_mmio_cnt < ARRAY_SIZE(g_mmio)) {
    g_mmio[g_mmio_cnt++] = (MMIO_OP){ Address, Value, true };
  }
  return Value;
}

UINTN MicroSecondDelay(UINTN MicroSeconds) { return MicroSeconds; }
VOID *AllocateZeroPool(UINTN Size) { return calloc(1, Size ? Size : 1); }
VOID  FreePool(VOID *Buffer) { free(Buffer); }

UINTN AsciiSPrint(CHAR8 *Buffer, UINTN Size, CONST CHAR8 *Format, ...) {
  va_list ap; va_start(ap, Format);
  int n = vsnprintf(Buffer, Size, Format, ap);
  va_end(ap);
  return n < 0 ? 0 : (UINTN)n;
}
UINTN AsciiStrLen(CONST CHAR8 *String) { return strlen(String); }
INTN  AsciiStrnCmp(CONST CHAR8 *First, CONST CHAR8 *Second, UINTN Length) {
  return strncmp(First, Second, Length);
}

static EFI_STATUS EFIAPI MockGpioGet(EMBEDDED_GPIO *This, UINT32 Gpio, UINTN *Value) {
  (void)This; (void)Gpio; *Value = 0; return EFI_SUCCESS;
}
static EFI_STATUS EFIAPI MockGpioSet(EMBEDDED_GPIO *This, UINT32 Gpio, UINT32 Mode) {
  (void)This;
  if (g_gpio_cnt < ARRAY_SIZE(g_gpio)) {
    g_gpio[g_gpio_cnt++] = (GPIO_OP){ Gpio, Mode };
  }
  return EFI_SUCCESS;
}
static EMBEDDED_GPIO g_mock_gpio = { MockGpioGet, MockGpioSet };

static EFI_STATUS EFIAPI MockLocateProtocol(const EFI_GUID *Protocol, VOID *Reg, VOID **Interface) {
  (void)Protocol; (void)Reg;
  *Interface = &g_mock_gpio;
  return EFI_SUCCESS;
}
static HOST_BS g_mock_bs = { MockLocateProtocol };
HOST_BS *gBS = &g_mock_bs;

/* --- Synthetic ADT model --- */
typedef struct {
  bool   present;
  bool   has_perst;
  size_t perst_len;
  UINT32 perst[4];
} MOCK_BRIDGE;

typedef struct {
  const char  *apcie_path; /* NULL = none, "/arm-io/apcie", or "/arm-io/apcie0" */
  const char  *compat;     /* NUL-terminated; len = compat_len */
  size_t       compat_len;
  bool         has_ports_prop;
  UINT32       ports_prop;
  UINT64       regs[64][2];
  size_t       reg_count;
  size_t       reg_byte_len; /* if non-zero, overrides reg_count * 16 */
  MOCK_BRIDGE  bridges[8];
  bool         foreign_bridge1; /* global "pci-bridge1" outside ApcieNode */
} MOCK_DT;

static MOCK_DT D;
static dt_node_t g_apcie_node;
static dt_node_t g_bridge_nodes[8];
static dt_node_t g_foreign_bridge1;
static UINT8     g_dummy_reg_buf[64 * 16];

dt_node_t *dt_get(const char *Name) {
  if (D.apcie_path != NULL && !strcmp(Name, D.apcie_path)) {
    return &g_apcie_node;
  }
  /* Legacy global lookup trap: must NOT be used by fixed code! */
  if (D.foreign_bridge1 && !strcmp(Name, "pci-bridge1")) {
    return &g_foreign_bridge1;
  }
  return NULL;
}

dt_node_t *dt_find(dt_node_t *Node, const char *Name) {
  if (Node != &g_apcie_node || Name == NULL) return NULL;
  const char *p = (Name[0] == '/') ? Name + 1 : Name;
  for (unsigned i = 0; i < 8; i++) {
    char expected[24];
    snprintf(expected, sizeof(expected), "pci-bridge%u", i);
    if (!strcmp(p, expected)) {
      return D.bridges[i].present ? &g_bridge_nodes[i] : NULL;
    }
  }
  return NULL;
}

void *dt_prop(dt_node_t *Node, const char *Key, UINTN *Len) {
  if (Node == &g_apcie_node) {
    if (!strcmp(Key, "compatible") && D.compat != NULL) {
      if (Len) *Len = D.compat_len;
      return (void *)D.compat;
    }
    if (!strcmp(Key, "#ports") && D.has_ports_prop) {
      if (Len) *Len = sizeof(UINT32);
      return &D.ports_prop;
    }
    if (!strcmp(Key, "reg")) {
      size_t bytes = D.reg_byte_len ? D.reg_byte_len : D.reg_count * 16;
      if (bytes == 0) return NULL;
      if (Len) *Len = bytes;
      return g_dummy_reg_buf;
    }
    return NULL;
  }
  if (Node == &g_foreign_bridge1 && !strcmp(Key, "function-perst")) {
    static UINT32 foreign_perst[4] = { 0, 0, 0xDEAD, 0 };
    if (Len) *Len = sizeof(foreign_perst);
    return foreign_perst;
  }
  for (unsigned i = 0; i < 8; i++) {
    if (Node == &g_bridge_nodes[i] && !strcmp(Key, "function-perst")) {
      if (!D.bridges[i].has_perst) return NULL;
      if (Len) *Len = D.bridges[i].perst_len;
      return D.bridges[i].perst;
    }
  }
  return NULL;
}
void *dt_node_prop(dt_node_t *Node, const char *Key, UINTN *Len) { return dt_prop(Node, Key, Len); }

int dt_node_reg(dt_node_t *Node, UINT32 Idx, UINT64 *PAddr, UINT64 *PSize) {
  if (Node != &g_apcie_node || Idx >= D.reg_count) return 1;
  if (PAddr) *PAddr = D.regs[Idx][0];
  if (PSize) *PSize = D.regs[Idx][1];
  return 0;
}

EFI_STATUS EFIAPI AppleSiliconPciPlatformDxeInitialize(EFI_HANDLE ImageHandle, EFI_SYSTEM_TABLE *SystemTable);

static void reset_dt(void) {
  memset(&D, 0, sizeof(D));
  g_mmio_cnt = 0;
  g_gpio_cnt = 0;
  g_reg_mem_cnt = 0;
  g_timeout_phy_addr = 0;
  g_assert_fired = 0;
}

static bool wrote_addr(UINTN addr) {
  for (size_t i = 0; i < g_mmio_cnt; i++) {
    if (g_mmio[i].is_write && g_mmio[i].addr == addr) return true;
  }
  return false;
}

static bool wrote_addr_bits(UINTN addr, UINT32 mask) {
  for (size_t i = 0; i < g_mmio_cnt; i++) {
    if (g_mmio[i].is_write && g_mmio[i].addr == addr && (g_mmio[i].val & mask) == mask) return true;
  }
  return false;
}

static bool gpio_touched(UINT32 pin) {
  for (size_t i = 0; i < g_gpio_cnt; i++) {
    if (g_gpio[i].gpio == pin) return true;
  }
  return false;
}

static void add_bridge(unsigned idx, UINT32 gpio_pin) {
  D.bridges[idx].present = true;
  D.bridges[idx].has_perst = true;
  D.bridges[idx].perst_len = 16;
  D.bridges[idx].perst[2] = gpio_pin;
  D.bridges[idx].perst[3] = 0;
}

static void setup_soc(const char *path, const char *compat, UINT32 soc_id,
                      UINT32 shared, UINT32 per_port, UINT32 nports,
                      UINT64 rc_base, UINT64 port0_base, UINT64 phy0_base) {
  reset_dt();
  Host_PcdAppleSocIdentifier = soc_id;
  D.apcie_path = path;
  D.compat = compat;
  D.compat_len = strlen(compat) + 1;
  D.has_ports_prop = true;
  D.ports_prop = nports;
  D.reg_count = shared + nports * per_port;
  assert(D.reg_count <= 64);
  D.regs[0][0] = 0x580000000ULL; D.regs[0][1] = 0x10000000ULL;
  D.regs[1][0] = rc_base;        D.regs[1][1] = 0x4000ULL;
  for (UINT32 p = 0; p < nports; p++) {
    UINT32 base_idx = shared + p * per_port;
    D.regs[base_idx][0] = port0_base + (UINT64)p * 0x1000000ULL;
    D.regs[base_idx][1] = 0x8000ULL;
    if (per_port >= 3) {
      D.regs[base_idx + 2][0] = phy0_base + (UINT64)p * 0x4000ULL;
      D.regs[base_idx + 2][1] = 0x4000ULL;
    }
  }
}

int main(void) {
  /* 1. No /arm-io/apcie or /arm-io/apcie0 -> EFI_SUCCESS, 0 ops */
  reset_dt();
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(g_mmio_cnt == 0 && g_gpio_cnt == 0);

  /* 2. apcie,t8142 and apcie,t8152 -> cleanly skipped, 0 ops */
  setup_soc("/arm-io/apcie", "apcie,t8142", 0x8142, 8, 6, 3, 0x27c000000ULL, 0x278028000ULL, 0x27f010000ULL);
  add_bridge(0, 0x10);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(g_mmio_cnt == 0 && g_gpio_cnt == 0);

  setup_soc("/arm-io/apcie", "apcie,t8152", 0x8152, 10, 6, 3, 0x18c000000ULL, 0x188028000ULL, 0x18f010000ULL);
  add_bridge(0, 0x10); add_bridge(2, 0x12);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(g_mmio_cnt == 0 && g_gpio_cnt == 0);

  /* 3. Legacy T8103 (6+5, 3 ports): uses reg[6+i*5+2], pre-T602X registers */
  setup_soc("/arm-io/apcie", "apcie,t8103", 0x8103, 6, 5, 3, 0x680000000ULL, 0x681000000ULL, 0x680084000ULL);
  add_bridge(0, 0x20); add_bridge(2, 0x22); /* sparse: bridge1 missing */
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(wrote_addr(0x681000000ULL + PORT_PERST));
  assert(wrote_addr(0x680084000ULL + PHY_LANE_CTL));
  assert(wrote_addr(0x683000000ULL + PORT_PERST)); /* port 2 reached via continue! */
  assert(wrote_addr(0x68008c000ULL + PHY_LANE_CTL));
  assert(!wrote_addr(0x682000000ULL + PORT_APPCLK)); /* port 1 untouched */

  /* 3b. macOS 11 T8103 (6+4 = 18 regs, 3 ports -> PerPortRegs == 4) */
  setup_soc("/arm-io/apcie", "apcie,t8103", 0x8103, 6, 4, 3, 0x680000000ULL, 0x681000000ULL, 0x680084000ULL);
  add_bridge(0, 0x20); add_bridge(2, 0x22);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(wrote_addr(0x681000000ULL + PORT_PERST));
  assert(wrote_addr(0x68008c000ULL + PHY_LANE_CTL));

  /* 3c. Legacy T8112 fallback when reg[shared+i*per_port+2] == 0 */
  setup_soc("/arm-io/apcie", "apcie,t8112", 0x8112, 6, 5, 4, 0x680000000ULL, 0x681000000ULL, 0);
  D.regs[6 + 2][0] = 0;
  add_bridge(0, 0x20);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(wrote_addr(0x680000000ULL + CORE_PHY_DEFAULT_BASE(0) + PHY_LANE_CFG));

  /* 3d. PerPortRegs < 4 rejected cleanly (e.g., 6 + 3*3 = 15 regs) */
  setup_soc("/arm-io/apcie", "apcie,t8103", 0x8103, 6, 3, 3, 0x680000000ULL, 0x681000000ULL, 0x680084000ULL);
  add_bridge(0, 0x20);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(g_mmio_cnt == 0);

  /* 3e. Pre-release 26.6.2 apcie,t6050 (38 regs, 4 ports -> (38-16)%4 != 0) rejected cleanly */
  setup_soc("/arm-io/apcie0", "apcie,t6050", 0x6050, 14, 6, 4, 0x214000000ULL, 0x210028000ULL, 0x217010000ULL);
  add_bridge(0, 0x80);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(g_mmio_cnt == 0);

  /* 4. T6020 (8+5, sparse 0,2,3 like J474s) + foreign global bridge1 trap */
  setup_soc("/arm-io/apcie", "apcie,t6020", 0x6020, 8, 5, 4, 0x591000000ULL, 0x594008000ULL, 0x59e00c000ULL);
  add_bridge(0, 0x30); add_bridge(2, 0x32); add_bridge(3, 0x33);
  D.foreign_bridge1 = true;
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(!gpio_touched(0xDEAD)); /* scoped dt_find ignored foreign pci-bridge1 */
  assert(wrote_addr(0x594008000ULL + PORT_T602X_PERST));
  assert(wrote_addr(0x596008000ULL + PORT_T602X_PERST)); /* port 2 */
  assert(wrote_addr(0x597008000ULL + PORT_T602X_PERST)); /* port 3 */
  assert(wrote_addr_bits(0x59e00c000ULL + PHY_LANE_CFG, PHY_LANE_CFG_REFCLKCGEN));
  assert(wrote_addr_bits(0x59e014000ULL + PHY_LANE_CFG, PHY_LANE_CFG_REFCLKCGEN)); /* reg[20] */
  assert(wrote_addr_bits(0x59e018000ULL + PHY_LANE_CFG, PHY_LANE_CFG_REFCLKCGEN)); /* reg[25] */
  assert(!wrote_addr(0x59e00c000ULL + PHY_LANE_CTL)); /* no PHY_LANE_CTL on T6020+ */
  assert(!wrote_addr(0x594008000ULL + PORT_REFCLK));  /* no PORT_REFCLK on T6020+ */
  assert(!wrote_addr(0x591000000ULL + CORE_PHY_DEFAULT_BASE(0) + PHY_LANE_CFG)); /* never legacy offset! */

  /* 5. T6030 (7+4, /arm-io/apcie) */
  setup_soc("/arm-io/apcie", "apcie,t6030", 0x6030, 7, 4, 4, 0x591000000ULL, 0x594008000ULL, 0x59e020000ULL);
  add_bridge(0, 0x40); add_bridge(1, 0x41);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(wrote_addr(0x59e020000ULL + PHY_LANE_CFG));
  assert(wrote_addr(0x59e024000ULL + PHY_LANE_CFG));

  /* 6. T6031 (8+5, /arm-io/apcie0) */
  setup_soc("/arm-io/apcie0", "apcie,t6031", 0x6031, 8, 5, 4, 0x591000000ULL, 0x594008000ULL, 0x59e020000ULL);
  add_bridge(0, 0x42); add_bridge(1, 0x43);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(wrote_addr(0x594008000ULL + PORT_T602X_PERST));
  assert(wrote_addr(0x59e024000ULL + PHY_LANE_CFG));

  /* 7. T8132 (7+8, /arm-io/apcie, sparse 0, 2) */
  setup_soc("/arm-io/apcie", "apcie,t8132", 0x8132, 7, 8, 3, 0x494000000ULL, 0x490028000ULL, 0x497020000ULL);
  add_bridge(0, 0x50); add_bridge(2, 0x52);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(wrote_addr(0x492028000ULL + PORT_T602X_PERST));
  assert(wrote_addr(0x497028000ULL + PHY_LANE_CFG));

  /* 8. T6040 (7+7, /arm-io/apcie0, sparse 0, 2) */
  setup_soc("/arm-io/apcie0", "apcie,t6040", 0x6040, 7, 7, 4, 0x214000000ULL, 0x210028000ULL, 0x217020000ULL);
  add_bridge(0, 0x60); add_bridge(2, 0x62);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(wrote_addr(0x212028000ULL + PORT_T602X_PERST));
  assert(wrote_addr(0x217028000ULL + PHY_LANE_CFG));

  /* 9. T8140 (7+6, /arm-io/apcie, SocId 0x8140 -> T602X+ register layout!) */
  setup_soc("/arm-io/apcie", "apcie,t8140", 0x8140, 7, 6, 3, 0x394000000ULL, 0x390028000ULL, 0x397020000ULL);
  add_bridge(0, 0x70);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(wrote_addr(0x390028000ULL + PORT_T602X_PERST));
  assert(!wrote_addr(0x390028000ULL + PORT_PERST));
  assert(!wrote_addr(0x397020000ULL + PHY_LANE_CTL));

  /* 10. T6050 & T6051 (16+6, /arm-io/apcie0, 4 ports, SocId 0x6050 & 0x6051!) */
  setup_soc("/arm-io/apcie0", "apcie,t6050", 0x6050, 16, 6, 4, 0x214000000ULL, 0x210028000ULL, 0x217010000ULL);
  add_bridge(0, 0x80); add_bridge(2, 0x82); add_bridge(3, 0x83);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(wrote_addr(0x210028000ULL + PORT_T602X_PERST));
  assert(wrote_addr(0x212028000ULL + PORT_T602X_PERST));
  assert(wrote_addr(0x213028000ULL + PORT_T602X_PERST));
  assert(wrote_addr(0x21701c000ULL + PHY_LANE_CFG));

  setup_soc("/arm-io/apcie0", "apcie,t6051", 0x6051, 16, 6, 4, 0x214000000ULL, 0x210028000ULL, 0x217010000ULL);
  add_bridge(0, 0x81);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(wrote_addr(0x210028000ULL + PORT_T602X_PERST));
  assert(!wrote_addr(0x210028000ULL + PORT_PERST));
  assert(!wrote_addr(0x217010000ULL + PHY_LANE_CTL));

  /* 11. 8-port complex (up to APPLE_PCIE_MAX_PORTS = 8) */
  setup_soc("/arm-io/apcie0", "apcie,t6031", 0x6031, 8, 5, 8, 0x591000000ULL, 0x594008000ULL, 0x59e020000ULL);
  add_bridge(0, 0x90); add_bridge(7, 0x97);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(wrote_addr(0x59b008000ULL + PORT_T602X_PERST)); /* port 7 = 0x594008000 + 7*0x1000000 */
  assert(wrote_addr(0x59e03c000ULL + PHY_LANE_CFG));     /* phy 7  = 0x59e020000 + 7*0x4000 */

  /* 12. Missing/short function-perst on port 0, valid port 2 -> no crash, port 2 succeeds */
  setup_soc("/arm-io/apcie", "apcie,t6020", 0x6020, 8, 5, 4, 0x591000000ULL, 0x594008000ULL, 0x59e00c000ULL);
  D.bridges[0].present = true; D.bridges[0].has_perst = false;
  D.bridges[1].present = true; D.bridges[1].has_perst = true; D.bridges[1].perst_len = 4; /* short! */
  add_bridge(2, 0xa2);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(g_assert_fired == 0);
  assert(!wrote_addr(0x594008000ULL + PORT_APPCLK));
  assert(!wrote_addr(0x595008000ULL + PORT_APPCLK));
  assert(wrote_addr(0x596008000ULL + PORT_T602X_PERST));

  /* 13. Port 0 REFCLK timeout -> log-and-continue (no ASSERT_EFI_ERROR), port 2 succeeds */
  setup_soc("/arm-io/apcie", "apcie,t6020", 0x6020, 8, 5, 4, 0x591000000ULL, 0x594008000ULL, 0x59e00c000ULL);
  add_bridge(0, 0xb0); add_bridge(2, 0xb2);
  g_timeout_phy_addr = 0x59e00c000ULL + PHY_LANE_CFG;
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(g_assert_fired == 0);
  assert(wrote_addr(0x596008000ULL + PORT_T602X_PERST));

  /* 14. Malformed #ports (0, 9) and bad reg length -> clean skip, 0 ops */
  setup_soc("/arm-io/apcie", "apcie,t6020", 0x6020, 8, 5, 4, 0x591000000ULL, 0x594008000ULL, 0x59e00c000ULL);
  D.ports_prop = 0; add_bridge(0, 0xc0);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(g_mmio_cnt == 0);

  setup_soc("/arm-io/apcie", "apcie,t6020", 0x6020, 8, 5, 4, 0x591000000ULL, 0x594008000ULL, 0x59e00c000ULL);
  D.ports_prop = 9; add_bridge(0, 0xc0);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(g_mmio_cnt == 0);

  setup_soc("/arm-io/apcie", "apcie,t6020", 0x6020, 8, 5, 4, 0x591000000ULL, 0x594008000ULL, 0x59e00c000ULL);
  D.reg_byte_len = 16 * 10; /* (10-8) not divisible by 4 */
  add_bridge(0, 0xc0);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(g_mmio_cnt == 0);

  printf("{\"suite\":\"apple-silicon-pcie-platform\",\"result\":\"passed\"}\n");
  return 0;
}
'''


def _flatten_local_headers(src_path: Path) -> str:
    """Inline #include "..." from the same directory, drop #include <...>."""
    out_lines: list[str] = []
    for line in src_path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("#include <"):
            continue
        if s.startswith('#include "') and s.endswith('"'):
            hdr = s.split('"')[1]
            out_lines.append(_flatten_local_headers(src_path.parent / hdr))
            continue
        out_lines.append(line)
    return "\n".join(out_lines) + "\n"


class Wave4UnificationE2ETests(unittest.TestCase):
    def test_1_t811x_8gib_ram_bounds_and_mtp_dsc_inf_contract(self) -> None:
        dsc = MU_ROOT / "Silicon/Apple/T811XFamilyPkg/T811XFamilyPkg.dsc.inc"
        pcds = parse_dsc_pcds(dsc)

        dram_base = int(pcds["gArmTokenSpaceGuid.PcdSystemMemoryBase"], 0)
        self.assertEqual(dram_base, 0x800000000)
        dram_8g_top = dram_base + 0x200000000  # 0xA00000000

        boot_args = int(pcds["gAppleSiliconPkgTokenSpaceGuid.PcdBootArgsPointer"], 0)
        adt_ptr = int(pcds["gAppleSiliconPkgTokenSpaceGuid.PcdAdtPointer"], 0)
        sec_stack = int(pcds["gAppleSiliconPkgTokenSpaceGuid.PcdSecPhaseStackBase"], 0)
        mtp_base = int(pcds["gAppleSiliconPkgTokenSpaceGuid.PcdAppleMtpStagingBase"], 0)

        self.assertEqual(boot_args, 0x920000000)
        self.assertEqual(adt_ptr, 0x920004000)
        self.assertEqual(sec_stack, 0x940000000)
        self.assertEqual(mtp_base, 0x900000000)

        # Every fixed region must lie strictly inside 8 GiB RAM [0x800000000, 0xA00000000)
        # and be pairwise disjoint.
        regions = [
            ("mtp", mtp_base, mtp_base + 0x200000),
            ("boot_handoff", boot_args, adt_ptr + 0x400000),
            ("sec_stack", sec_stack, sec_stack + 0x20000),
        ]
        for label, lo, hi in regions:
            self.assertGreaterEqual(lo, dram_base, f"{label} below DRAM base")
            self.assertLessEqual(hi, dram_8g_top, f"{label} exceeds 8 GiB DRAM top")
        for i, (la, a0, a1) in enumerate(regions):
            for lb, b0, b1 in regions[i + 1 :]:
                self.assertFalse(a0 < b1 and b0 < a1, f"{la} overlaps {lb}")

        # INF must declare the three FixedPcds consumed by ReserveBootHandoff/ReserveMtpHandoff.
        inf_text = (
            MU_ROOT / "Silicon/Apple/T811XFamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.inf"
        ).read_text(encoding="utf-8")
        for pcd in (
            "gAppleSiliconPkgTokenSpaceGuid.PcdBootArgsPointer",
            "gAppleSiliconPkgTokenSpaceGuid.PcdAdtPointer",
            "gAppleSiliconPkgTokenSpaceGuid.PcdAppleMtpStagingBase",
        ):
            self.assertIn(pcd, inf_text)

    def test_1b_t811x_memory_peim_runtime_e2e(self) -> None:
        src = MU_ROOT / "Silicon/Apple/T811XFamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.c"
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            inc = tdp / "include"
            inc.mkdir()
            (tdp / "t811x_host.h").write_text(T811X_MEMORY_PEIM_HOST_H, encoding="utf-8")
            for hdr in (
                "PiPei.h",
                "Base.h",
                "Uefi/UefiBaseType.h",
                "Library/ArmMmuLib.h",
                "Library/ArmPlatformLib.h",
                "Library/DebugLib.h",
                "Library/HobLib.h",
                "Library/MemoryAllocationLib.h",
                "Library/PcdLib.h",
                "Library/IoLib.h",
                "Library/PrintLib.h",
            ):
                p = inc / hdr
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('#include "t811x_host.h"\n', encoding="utf-8")

            host_c = tdp / "host.c"
            host_c.write_text(T811X_MEMORY_PEIM_HOST_C, encoding="utf-8")
            exe = tdp / "t811x_mem_peim"
            subprocess.run(
                [
                    "clang", "-std=c17", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-parameter", "-Wno-unused-function",
                    "-fsanitize=address,undefined",
                    f"-I{inc}", f"-I{tdp}",
                    f"-I{MU_ROOT / 'Silicon/Apple/AppleSiliconPkg/Include'}",
                    f"-I{MU_ROOT / 'Silicon/Apple/T811XFamilyPkg/Include'}",
                    "-include", str(tdp / "t811x_host.h"),
                    str(src),
                    str(MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Library/NtasiWirelessReservationLib/NtasiWirelessReservationLib.c"),
                    str(host_c), "-o", str(exe),
                ],
                check=True,
            )
            res = subprocess.run([str(exe)], check=True, text=True, capture_output=True)
            data = json.loads(res.stdout.strip())
            self.assertEqual(data["result"], "passed")

    def test_2_dead_static_mesa_retired_across_all_boards(self) -> None:
        # All static board MESA tables are retired in favor of universal AuraMesaPublisher.c
        for board in ("J815BoardPkg", "J514sBoardPkg", "J804BoardPkg"):
            self.assertFalse((MU_ROOT / f"Platform/{board}/AcpiTables/MESA.asl").exists())
            self.assertNotIn(
                "MESA.asl",
                inf_sources(MU_ROOT / f"Platform/{board}/AcpiTables/DeviceAcpiTables.inf"),
            )

        # Static MESA branches fully retired from AcpiPlatform.c; AuraInstallMesaTable called unconditionally
        acpi_c = (
            MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AcpiPlatform.c"
        ).read_text(encoding="utf-8")
        self.assertNotIn("J815MESA", acpi_c)
        self.assertNotIn("IsStaticMesaSsdt", acpi_c)
        self.assertNotIn("StaticMesaTableInstalled", acpi_c)
        self.assertNotIn("J804_MEDIA_CAP_MESA", acpi_c)
        self.assertNotIn('"J804MES0"', acpi_c)
        self.assertIn("AuraInstallMesaTable (AcpiTable)", acpi_c)

        # Legacy MacBookPro2026Pkg static MESA carrier files retired
        self.assertFalse((MU_ROOT / "Platform/MacBookPro2026Pkg/AcpiTables/SsdtMesa.asl").exists())
        self.assertFalse((MU_ROOT / "Platform/MacBookPro2026Pkg/AcpiTables/J804MesaSsdt.inf").exists())

    def test_3_display_publisher_live_adt_gating_e2e(self) -> None:
        pub_c = (
            MU_ROOT
            / "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AcpiDisplayGpuPublisher.c"
        )
        acpi_c = (
            MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AcpiPlatform.c"
        ).read_text(encoding="utf-8")

        # Standalone NTAS0070 display table publisher has been retired; legacy WDDM NTAS0024
        # (NtasiPublishGpuIfEnabled) owns display windows via NtasiSelectLegacyDisplayWindows().
        self.assertNotIn("NtasiInstallDisplayTable", acpi_c)

        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            inc = tdp / "include"
            inc.mkdir()
            (inc / "Base.h").write_text('#include "acpi-table-loop-host.h"\n', encoding="utf-8")
            agbp_h = (
                MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Include/IndustryStandard/GpuBackingPool.h"
            ).read_text(encoding="utf-8")
            (tdp / "gpu_backing_pool.inc").write_text(
                "\n".join(l for l in agbp_h.splitlines() if not l.strip().startswith("#include <")) + "\n",
                encoding="utf-8",
            )
            (tdp / "display_pub_unit.inc").write_text(_flatten_local_headers(pub_c), encoding="utf-8")
            harness = tdp / "harness.c"
            harness.write_text(DISPLAY_PUBLISHER_HARNESS_C, encoding="utf-8")
            exe = tdp / "disp_pub_e2e"
            subprocess.run(
                [
                    "clang", "-std=c17", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-parameter", "-Wno-unused-function",
                    "-fsanitize=address,undefined",
                    "-DNTASI_ENABLE_DISPLAY_ACPI_PUBLICATION=0",
                    "-DNTASI_GPU_ACPI_HID=24",
                    "-DNTASI_GPU_RESOURCE_PROFILE=1",
                    "-DNTASI_ENABLE_GPU_ACPI_PUBLICATION=1",
                    "-DNTASI_ENABLE_DISPLAY_INTERRUPTS=0",
                    f"-I{inc}", f"-I{tdp}",
                    f"-I{MU_ROOT / 'Tests/e2e'}",
                    f"-I{MU_ROOT / 'Silicon/Apple/AppleSiliconPkg/Include'}",
                    str(harness), "-o", str(exe),
                ],
                check=True,
            )
            res = subprocess.run([str(exe)], check=True, text=True, capture_output=True)
            data = json.loads(res.stdout.strip())
            self.assertEqual(data["result"], "passed")

    def test_4_pcie_platform_dxe_unified_multisoc_e2e(self) -> None:
        pcie_c = (
            MU_ROOT
            / "Silicon/Apple/AppleSiliconPkg/Drivers/AppleSiliconPciPlatformDxe/AppleSiliconPciPlatformDxe.c"
        )
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            inc = tdp / "include"
            inc.mkdir()
            (tdp / "pcie_host.h").write_text(PCIE_HOST_H, encoding="utf-8")
            for hdr in (
                "PiDxe.h",
                "Uefi.h",
                "Base.h",
                "Library/BaseLib.h",
                "Library/DebugLib.h",
                "Library/IoLib.h",
                "Library/MemoryAllocationLib.h",
                "Library/UefiBootServicesTableLib.h",
                "Library/UefiLib.h",
                "Library/ArmLib.h",
                "Library/PrintLib.h",
                "Library/PcdLib.h",
                "Library/DxeServicesLib.h",
                "Library/PciLib.h",
                "Library/PciSegmentLib.h",
                "Library/PciExpressLib.h",
                "IndustryStandard/Pci.h",
                "Library/TimerLib.h",
                "Library/ConvenienceMacros.h",
                "Protocol/EmbeddedGpio.h",
            ):
                p = inc / hdr
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('#include "pcie_host.h"\n', encoding="utf-8")

            harness = tdp / "harness.c"
            harness.write_text(PCIE_HARNESS_C, encoding="utf-8")
            exe = tdp / "pcie_e2e"
            subprocess.run(
                [
                    "clang", "-std=c17", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-parameter", "-Wno-unused-function",
                    "-fsanitize=address,undefined",
                    f"-I{inc}", f"-I{tdp}",
                    f"-I{MU_ROOT / 'Silicon/Apple/AppleSiliconPkg/Include'}",
                    "-include", str(tdp / "pcie_host.h"),
                    str(pcie_c), str(harness), "-o", str(exe),
                ],
                check=True,
            )
            res = subprocess.run([str(exe)], check=True, text=True, capture_output=True)
            data = json.loads(res.stdout.strip())
            self.assertEqual(data["result"], "passed")


def write_receipt(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Wave4UnificationE2ETests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    files = [
        "Silicon/Apple/T811XFamilyPkg/T811XFamilyPkg.dsc.inc",
        "Silicon/Apple/T811XFamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.c",
        "Silicon/Apple/T811XFamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.inf",
        "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AcpiPlatform.c",
        "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AcpiDisplayGpuPublisher.c",
        "Silicon/Apple/AppleSiliconPkg/Drivers/AppleSiliconPciPlatformDxe/AppleSiliconPciPlatformDxe.c",
        "Silicon/Apple/AppleSiliconPkg/Include/Drivers/AppleSiliconPciPlatformDxe.h",
        "Tests/test_wave4_unification_e2e.py",
    ]
    hashes = {
        f: hashlib.sha256((MU_ROOT / f).read_bytes()).hexdigest()
        for f in files
        if (MU_ROOT / f).is_file()
    }
    receipt = {
        "schema": "mu.wave4-unification.e2e.v1",
        "result": "passed" if result.wasSuccessful() else "failed",
        "tests_run": result.testsRun,
        "failures": len(result.failures),
        "errors": len(result.errors),
        "source_sha256": hashes,
    }
    (out_dir / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    if not result.wasSuccessful():
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-dir", type=Path, default=None)
    args, remaining = parser.parse_known_args()
    if args.artifact_dir is not None:
        write_receipt(args.artifact_dir)
    else:
        unittest.main(argv=[__file__, *remaining])
