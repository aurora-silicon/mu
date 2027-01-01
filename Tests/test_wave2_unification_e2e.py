#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""End-to-end host verification for Wave 2 Project Mu unification.

Covers all 5 Wave 2 deliverables and their pre-implementation failure modes:
  1. ReserveAdtCarveouts() promoted into AppleMemoryInitPeiCommon.c.inc across
     all 15 SoC families (compiled verbatim with ASan/UBSan), reserving only
     known hardware-off-limits carveouts (MCC TZ region-id-2/4 and MTE2 tag
     storage region-id-218), verifying real-Mac multi-GiB Region-24 layouts
     (J700 T8140 8 GiB, J813 T8142 16 GiB / T6040 / T8132, J873g T8152 24 GiB)
     preserve >95% of usable RAM, and verifying T602X appended ramdisk
     reservation inside Region-24 sub-regions vs hardware TZ conflicts.
  2. Shared DXE/BIOS/Storage/IOMMU unification:
     - DeviceBootManagerLib.c: *SENS OEM table ID matching for _PSV patching
       across all Mac boards (J813, J815, J514s, J516c, J714s, J804, J773g...).
     - AuroraMtpInput.c: dynamic tpmtfw-<target-type>.bin ESP path formatting
       from live ADT / target-type with sanitization and fallback to tpmtfw.bin.
     - AppleNANDStorageDxe.c: runtime hardware-profile read batching (including
       T6050) and generalized RTKit cold-recovery flags across M1-M6.
     - AppleDartIoMmuDxe.c: explicit Gen3 DART (dart,t8152 / dart,gen3) and
       unrecognized-compatible fail-closed handling (0 MMIO accesses) while
       preserving T8110/T6000/T8020 programming.
  3. Standardized MADT (PMU_IRQ = 23) and GTDT (APPLE_GTDT_VIRTUAL_EL2_GSIV = 28)
     compiled & executed across all 15 SoC families + T8142/T6050 topology
     parity + Tools/add-soc.py.
  4. MacMini2026Pkg (J873) unified onto 4-tier architecture (AppleSiliconFvMain,
     ApplePlatformDefaults.post, MacMiniFamilyPkg, T8152FamilyPkg, AcpiPlatformDxe),
     NTAS2032 typo replaced by NTAS0052/SMCG, ASL compiled with iasl, and
     verified via Tools/check-acpi-storage-files.py.
  5. AuraMediaPublisher.c dynamic AURAJPG0 / AURAPRS0 / AURASCL0 publication
     (cross-checked alongside Tests/test_media_pnp_and_canonical_hids.py).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

MU_ROOT = Path(__file__).resolve().parents[1]
ALL_SOC_FAMILIES = sorted(
    p.parent.parent.parent.name
    for p in MU_ROOT.glob("Silicon/Apple/*FamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.c")
)


def find_tool(name: str) -> str | None:
    for cand in (f"/opt/homebrew/bin/{name}", shutil.which(name)):
        if cand and Path(cand).is_file():
            return cand
    return None


def extract_c_function(source: str, name: str) -> str:
    match = re.search(rf"(?:STATIC\s+)?(?:VOID|BOOLEAN|EFI_STATUS)\s+(?:EFIAPI\s+)?{name}\s*\(", source)
    if match is None:
        raise AssertionError(f"function {name} not found")
    # Walk back to start of line to include return type / STATIC qualifier
    line_start = source.rfind("\n", 0, match.start()) + 1
    brace_start = source.index("{", match.end())
    depth = 0
    for idx in range(brace_start, len(source)):
        ch = source[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return source[line_start : idx + 1]
    raise AssertionError(f"unterminated function {name}")


# ---------------------------------------------------------------------------
# Harness 1: All 15 SoC MemoryInitPeiLib.c ReserveAdtCarveouts() E2E
# ---------------------------------------------------------------------------
CARVEOUT_HOST_H = r"""
#ifndef WAVE2_CARVEOUT_HOST_H_
#define WAVE2_CARVEOUT_HOST_H_
#include <assert.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t   UINT8;
typedef uint16_t  UINT16;
typedef uint32_t  UINT32;
typedef uint64_t  UINT64;
typedef int32_t   INT32;
typedef int64_t   INT64;
typedef size_t    UINTN;
typedef ptrdiff_t INTN;
typedef char      CHAR8;
typedef bool      BOOLEAN;
typedef void      VOID;
typedef uint64_t  EFI_PHYSICAL_ADDRESS;
typedef uint64_t  EFI_RESOURCE_ATTRIBUTE_TYPE;
typedef uint64_t  EFI_STATUS;
typedef uint64_t  RETURN_STATUS;

typedef struct {
  UINT32 Data1; UINT16 Data2; UINT16 Data3; UINT8 Data4[8];
} EFI_GUID;

typedef struct {
  UINT64 PhysicalBase; UINT64 VirtualBase; UINT64 Length; UINT32 Attributes;
} ARM_MEMORY_REGION_DESCRIPTOR;
typedef UINT32 ARM_MEMORY_REGION_ATTRIBUTES;

typedef struct {
  int ResourceType; UINT64 ResourceAttribute; UINT64 PhysicalStart; UINT64 ResourceLength;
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
#define BIT0 (1U << 0)
#define BIT1 (1U << 1)
#define BIT2 (1U << 2)
#define BIT3 (1U << 3)
#define BIT4 (1U << 4)
#define BIT5 (1U << 5)
#define BIT6 (1U << 6)
#define BIT7 (1U << 7)
#define SIZE_16KB  0x4000ULL
#define SIZE_64KB  0x10000ULL
#define SIZE_2MB   0x200000ULL
#define SIZE_32MB  0x2000000ULL
#define SIZE_64MB  0x4000000ULL
#define SIZE_128MB 0x8000000ULL
#define SIZE_256MB 0x10000000ULL
#define SIZE_512MB 0x20000000ULL
#define SIZE_1GB   0x40000000ULL
#define SIZE_2GB   0x80000000ULL
#define SIZE_4GB   0x100000000ULL
#define SIZE_8GB   0x200000000ULL
#define SIZE_16GB  0x400000000ULL
#define EFI_PAGE_SIZE 0x1000ULL
#define EFI_PAGE_MASK 0xFFFULL
#define MAX_UINT32 0xFFFFFFFFU
#define MAX_UINT64 0xFFFFFFFFFFFFFFFFULL
#define EFI_SUCCESS          0ULL
#define EFI_OUT_OF_RESOURCES 0x8000000000000009ULL
#define EFI_COMPROMISED_DATA 0x8000000000000021ULL
#define EFI_ERROR(s) (((int64_t)(s)) < 0)
#define DEBUG_INFO  0
#define DEBUG_WARN  1
#define DEBUG_ERROR 2
#define DEBUG(x) ((void)0)
#define ASSERT(x) assert(x)
#define STATIC_ASSERT _Static_assert
#define OFFSET_OF(t, f) offsetof(t, f)
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define SIGNATURE_16(a, b) ((UINT16)(a) | ((UINT16)(b) << 8))
#define SIGNATURE_32(a, b, c, d) ((UINT32)SIGNATURE_16(a, b) | ((UINT32)SIGNATURE_16(c, d) << 16))
#define SIGNATURE_64(a, b, c, d, e, f, g, h) \
  ((UINT64)SIGNATURE_32(a, b, c, d) | ((UINT64)SIGNATURE_32(e, f, g, h) << 32))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define ALIGN_VALUE(v, a) (((v) + ((a) - 1)) & ~((a) - 1))
#define EFI_SIZE_TO_PAGES(s) (((s) + EFI_PAGE_SIZE - 1) / EFI_PAGE_SIZE)
#define ARM_MEMORY_REGION_ATTRIBUTE_WRITE_BACK          1
#define ARM_MEMORY_REGION_ATTRIBUTE_UNCACHED_UNBUFFERED 2
#define ARM_MEMORY_REGION_ATTRIBUTE_DEVICE              3
#define EFI_HOB_TYPE_RESOURCE_DESCRIPTOR 1
#define EFI_RESOURCE_SYSTEM_MEMORY       0
#define EFI_RESOURCE_MEMORY_RESERVED     5
#define EFI_RESOURCE_ATTRIBUTE_PRESENT                 1
#define EFI_RESOURCE_ATTRIBUTE_INITIALIZED             2
#define EFI_RESOURCE_ATTRIBUTE_WRITE_COMBINEABLE       4
#define EFI_RESOURCE_ATTRIBUTE_WRITE_THROUGH_CACHEABLE 8
#define EFI_RESOURCE_ATTRIBUTE_WRITE_BACK_CACHEABLE    16
#define EFI_RESOURCE_ATTRIBUTE_TESTED                  32
#define EfiReservedMemoryType  0
#define EfiBootServicesData    4
#define EfiRuntimeServicesData 6
#define GET_NEXT_HOB(h) ((void *)((h).ResourceDescriptor + 1))

extern UINT64  Host_PcdSystemMemoryBase;
extern UINT64  Host_PcdSystemMemorySize;
extern UINT64  Host_PcdFdBaseAddress;
extern UINT32  Host_PcdFdSize;
extern UINT64  Host_PcdBootArgsPointer;
extern UINT64  Host_PcdAdtPointer;
extern UINT64  Host_PcdAppleMtpStagingBase;
extern UINT64  Host_PcdFrameBufferAddress;
extern UINT64  Host_PcdFrameBufferSize;
extern UINT64  Host_PcdAppleWirelessDartPageTableBase;
extern UINT32  Host_PcdAppleWirelessDartPageTableSize;
extern UINT32  Host_PcdCoreCount;
extern UINT32  Host_PcdAppleSocIdentifier;
extern BOOLEAN Host_PcdAppleJ813GpuLocalPool;
extern BOOLEAN Host_PcdAppleJ813UnifiedDisplay;

#define PcdGet64(x)        (Host_##x)
#define FixedPcdGet64(x)   (Host_##x)
#define PcdGet32(x)        (Host_##x)
#define FixedPcdGet32(x)   (Host_##x)
#define FixedPcdGetBool(x) (Host_##x)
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
"""

CARVEOUT_HOST_C = r"""
#include "carveout_host.h"
#include <Library/AppleDTLib.h>
#ifdef HOST_SOC_T602X
#include <AppendedRamdisk.h>
#endif

UINT64  Host_PcdSystemMemoryBase, Host_PcdSystemMemorySize, Host_PcdFdBaseAddress;
UINT32  Host_PcdFdSize;
UINT64  Host_PcdBootArgsPointer, Host_PcdAdtPointer, Host_PcdAppleMtpStagingBase;
UINT64  Host_PcdFrameBufferAddress, Host_PcdFrameBufferSize;
UINT64  Host_PcdAppleWirelessDartPageTableBase;
UINT32  Host_PcdAppleWirelessDartPageTableSize;
UINT32  Host_PcdCoreCount;
UINT32  Host_PcdAppleSocIdentifier = 0x8142U;
BOOLEAN Host_PcdAppleJ813GpuLocalPool = FALSE;
BOOLEAN Host_PcdAppleJ813UnifiedDisplay = FALSE;

static dt_node_t g_chosen, g_carveouts;
typedef struct { const char *key; UINT8 data[24]; size_t len; } MOCK_PROP;
static MOCK_PROP g_props[64];
static size_t    g_prop_count;
static bool      g_has_carveouts;
static UINT8     g_mtp_disabled[4] = { 1, 0, 0, 0 };

static EFI_HOB_RESOURCE_DESCRIPTOR g_hobs[128];
static size_t                      g_hob_count;
static bool                        g_mmu_installed;
static ARM_MEMORY_REGION_DESCRIPTOR g_vmap[128];
static unsigned                    g_alloc_count;
static UINT64                      g_last_alloc_base, g_last_alloc_size;
static int                         g_last_alloc_type;

static void reset_case(void) {
  g_prop_count = 0;
  g_has_carveouts = true;
  g_hob_count = 0;
  g_mmu_installed = false;
  g_alloc_count = 0;
  g_last_alloc_base = 0;
  g_last_alloc_size = 0;
  g_last_alloc_type = -1;
}

static void add_pair(const char *key, UINT64 base, UINT64 size) {
  assert(g_prop_count < ARRAY_SIZE(g_props));
  MOCK_PROP *p = &g_props[g_prop_count++];
  p->key = key;
  p->len = 16;
  for (size_t i = 0; i < 8; i++) {
    p->data[i]     = (UINT8)(base >> (8 * i));
    p->data[8 + i] = (UINT8)(size >> (8 * i));
  }
}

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
  g_alloc_count++;
  g_last_alloc_base = base;
  g_last_alloc_size = size;
  g_last_alloc_type = type;
}
void *BuildGuidDataHob(const EFI_GUID *guid, const void *data, UINTN size) {
  (void)guid; (void)size; return (void *)data;
}
void *AllocatePages(UINTN pages) {
  assert(pages * EFI_PAGE_SIZE <= sizeof(g_vmap));
  memset(g_vmap, 0, sizeof(g_vmap));
  return g_vmap;
}
RETURN_STATUS ArmConfigureMmu(ARM_MEMORY_REGION_DESCRIPTOR *table, void **base, UINTN *size) {
  assert(table == g_vmap);
  g_mmu_installed = true;
  *base = table; *size = 4096;
  return 0;
}
UINTN AsciiSPrint(char *str, UINTN size, const char *format, ...) {
  va_list ap; va_start(ap, format);
  int n = vsnprintf(str, size, format, ap);
  va_end(ap);
  return n < 0 ? 0 : (UINTN)n;
}
void BuildMemoryTypeInformationHob(void) { abort(); }

dt_node_t *dt_get(const char *name) {
  if (!strcmp(name, "/chosen")) return &g_chosen;
  if (!strcmp(name, "/chosen/carveout-memory-map")) return g_has_carveouts ? &g_carveouts : NULL;
  return NULL;
}
void *dt_prop(dt_node_t *node, const char *key, UINTN *len) {
  if (node == &g_chosen && !strcmp(key, "aura,windows-mtp-disabled")) {
    *len = sizeof(g_mtp_disabled);
    return g_mtp_disabled;
  }
  return NULL;
}
void *dt_node_prop(dt_node_t *node, const char *key, UINTN *len) {
  return dt_prop(node, key, len);
}
int dt_node_reg(dt_node_t *node, UINT32 idx, UINT64 *paddr, UINT64 *psize) {
  (void)node; (void)idx; (void)paddr; (void)psize; return -1;
}
int dt_parse(dt_node_t *node, int depth, UINTN *offp,
             int (*cb_node)(void*, dt_node_t*, int), void *cbn_arg,
             int (*cb_prop)(void*, dt_node_t*, int, const char*, void*, UINTN), void *cbp_arg) {
  (void)depth; (void)offp; (void)cb_node; (void)cbn_arg;
  if (node == &g_carveouts && cb_prop != NULL) {
    for (size_t i = 0; i < g_prop_count; i++) {
      int r = cb_prop(cbp_arg, node, -1, g_props[i].key, g_props[i].data, g_props[i].len);
      if (r != 0) return r;
    }
  }
  return 0;
}

static bool range_reserved_exclusively(UINT64 s, UINT64 e) {
  bool saw_res = false;
  for (size_t i = 0; i < g_hob_count; i++) {
    UINT64 hs = g_hobs[i].PhysicalStart;
    UINT64 he = hs + g_hobs[i].ResourceLength;
    if (g_hobs[i].ResourceType == EFI_RESOURCE_SYSTEM_MEMORY && hs < e && s < he) {
      return false;
    }
    if (g_hobs[i].ResourceType == EFI_RESOURCE_MEMORY_RESERVED && hs == s && he == e) {
      saw_res = true;
    }
  }
  return saw_res;
}

static bool range_in_system_memory(UINT64 s, UINT64 e) {
  for (size_t i = 0; i < g_hob_count; i++) {
    UINT64 hs = g_hobs[i].PhysicalStart;
    UINT64 he = hs + g_hobs[i].ResourceLength;
    if (g_hobs[i].ResourceType == EFI_RESOURCE_SYSTEM_MEMORY && hs <= s && he >= e) {
      return true;
    }
  }
  return false;
}

static UINT64 sum_hobs_of_type(int type) {
  UINT64 total = 0;
  for (size_t i = 0; i < g_hob_count; i++) {
    if (g_hobs[i].ResourceType == type) {
      total += g_hobs[i].ResourceLength;
    }
  }
  return total;
}

static void assert_exact_hob_accounting(UINT64 expected_total) {
  UINT64 total = 0;
  for (size_t i = 0; i < g_hob_count; i++) {
    UINT64 s0 = g_hobs[i].PhysicalStart;
    UINT64 e0 = s0 + g_hobs[i].ResourceLength;
    total += g_hobs[i].ResourceLength;
    for (size_t j = 0; j < i; j++) {
      UINT64 s1 = g_hobs[j].PhysicalStart;
      UINT64 e1 = s1 + g_hobs[j].ResourceLength;
      if (g_hobs[i].ResourceLength > 0 && g_hobs[j].ResourceLength > 0) {
        assert(!(s0 < e1 && s1 < e0));
      }
    }
  }
  assert(total == expected_total);
}

static void setup_boot_arena(void *arena, UINT64 arena_sz, UINT64 virtual_ram_sz,
                             UINT64 fd_off, UINT32 fd_sz, UINT64 ba_off) {
  memset(arena, 0, arena_sz);
  UINT64 base = (UINT64)(UINTN)arena;
  Host_PcdSystemMemoryBase    = base;
  Host_PcdSystemMemorySize    = virtual_ram_sz;
  Host_PcdFdBaseAddress       = base + fd_off;
  Host_PcdFdSize              = fd_sz;
  Host_PcdAppleMtpStagingBase = 0;
  Host_PcdBootArgsPointer     = base + ba_off;
  Host_PcdAdtPointer          = Host_PcdBootArgsPointer + 0x4000;
  struct boot_args *ba = (struct boot_args *)(UINTN)Host_PcdBootArgsPointer;
  ba->revision = 0;
  ba->devtree_size = 0x80000;
}

/* Case 1: Allowlist exact matching, FD/UEFI exclusion, and malformed entries. */
static void test_allowlist_and_guards(void *arena, UINT64 arena_sz) {
  reset_case();
  UINT64 base = (UINT64)(UINTN)arena;
  setup_boot_arena(arena, arena_sz, arena_sz,
                   2ULL * 1024 * 1024, 1024 * 1024, 32ULL * 1024 * 1024);
  UINT64 uefi_base = base + 48ULL * 1024 * 1024;
  UINT64 uefi_size = 16ULL * 1024 * 1024;

  /* Hardware-off-limits carveouts: MUST be reserved (excluding FD/UEFI) */
  add_pair("region-id-218", base + 10ULL * 1024 * 1024, 0x200000ULL);
  add_pair("region-id-4",   uefi_base - 0x100000ULL, 0x200000ULL);
  add_pair("region-id-2",   Host_PcdFdBaseAddress - 0x100000ULL, 0x300000ULL);

  /* Prefix-colliding and interior Region-24 software regions: MUST NOT be reserved */
  add_pair("region-id-24",   base, arena_sz);
  add_pair("region-id-240",  base + 14ULL * 1024 * 1024, 0x100000ULL);
  add_pair("region-id-248",  base + 15ULL * 1024 * 1024, 0x100000ULL);
  add_pair("region-id-45",   base + 16ULL * 1024 * 1024, 0x100000ULL);
  add_pair("region-id-46",   base + 17ULL * 1024 * 1024, 0x100000ULL);
  add_pair("region-id-48",   base + 18ULL * 1024 * 1024, 0x100000ULL);
  add_pair("region-id-167",  base + 19ULL * 1024 * 1024, 0x100000ULL);
  add_pair("region-id-186",  base + 20ULL * 1024 * 1024, 0x100000ULL);
  add_pair("region-id-2180", base + 21ULL * 1024 * 1024, 0x100000ULL);
  add_pair("region-id-353",  base + 22ULL * 1024 * 1024, 0x100000ULL);
  add_pair("region-id-81",   base + 23ULL * 1024 * 1024, 0x100000ULL);
  add_pair("unrelated-prop", base + 24ULL * 1024 * 1024, 0x100000ULL);

  /* Malformed / out-of-range allowlisted entries: MUST be safely ignored */
  add_pair("region-id-2",   base - 0x10000ULL, arena_sz + 0x20000ULL); /* whole-RAM superset */
  add_pair("region-id-4",   base + arena_sz, 0x100000ULL);             /* outside RAM */
  add_pair("region-id-218", MAX_UINT64 - 0x100ULL, 0x1000ULL);         /* overflow */
  g_props[g_prop_count++] = (MOCK_PROP){ "region-id-2", {0}, 8 };      /* short len */
  add_pair("region-id-4",   base + 25ULL * 1024 * 1024, 0x100000ULL);  /* overlong len */
  g_props[g_prop_count - 1].len = 24;

  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  assert(g_mmu_installed);
  assert_exact_hob_accounting(arena_sz);

  /* Verify region-id-218, region-id-4 head, and region-id-2 head+tail are reserved */
  assert(range_reserved_exclusively(base + 10ULL * 1024 * 1024, base + 12ULL * 1024 * 1024));
  assert(range_reserved_exclusively(uefi_base - 0x100000ULL, uefi_base));
  assert(range_in_system_memory(uefi_base, uefi_base + uefi_size));
  assert(range_reserved_exclusively(Host_PcdFdBaseAddress - 0x100000ULL, Host_PcdFdBaseAddress));
  assert(range_reserved_exclusively(Host_PcdFdBaseAddress + Host_PcdFdSize,
                                    Host_PcdFdBaseAddress + Host_PcdFdSize + 0x100000ULL));
  assert(range_in_system_memory(Host_PcdFdBaseAddress, Host_PcdFdBaseAddress + Host_PcdFdSize));

  /* Verify every prefix-colliding, interior Region-24, and overlong entry stays allocatable */
  assert(range_in_system_memory(base + 14ULL * 1024 * 1024, base + 26ULL * 1024 * 1024));
}

/* Case 2: Real J700 (T8140 8 GiB MacBook Neo) carveout-memory-map layout.
 * Before the fix, ReserveAdtCarveouts() stole ~2,078 MiB (~2.1 GB) of ordinary
 * Region-24 RAM; after the fix, 0 bytes are stolen and >99.9% of guest RAM remains usable. */
static void test_real_mac_j700_t8140_8gib(void *arena, UINT64 arena_sz) {
  reset_case();
  const UINT64 MiB = 1024ULL * 1024ULL;
  /* Real J700 region-id-24 = 7,738 MiB; Aura guest window starts at r24 + 140 MiB. */
  const UINT64 r24_sz   = 7738ULL * MiB;
  const UINT64 aura_off = 140ULL * MiB;
  const UINT64 guest_sz = r24_sz - aura_off; /* 7,598 MiB */
  const UINT64 base     = (UINT64)(UINTN)arena;
  const UINT64 r24_base = base - aura_off;
  const UINT64 boot_handoff_sz = 0x404000ULL;

  setup_boot_arena(arena, arena_sz, guest_sz, 2ULL * MiB, (UINT32)(1ULL * MiB), 8ULL * MiB);
  UINT64 uefi_base = base + guest_sz - 128ULL * MiB;
  UINT64 uefi_size = 128ULL * MiB;

  /* Exact J700 live-ADT region-id-24 + interior XNU/Exclave sub-regions (~2,078 MiB) */
  add_pair("region-id-24",  r24_base, r24_sz);
  add_pair("region-id-45",  r24_base + 0x00bd4000ULL,  512ULL * MiB);
  add_pair("region-id-46",  r24_base + 0x20bd4000ULL,  480ULL * MiB);
  add_pair("region-id-47",  r24_base + 0x3ebd4000ULL,    1ULL * MiB);
  add_pair("region-id-48",  r24_base + 0x3ecd4000ULL,  512ULL * MiB);
  add_pair("region-id-184", r24_base + 0x5ecd4000ULL,    2ULL * MiB);
  add_pair("region-id-185", r24_base + 0x5eed4000ULL,    1ULL * MiB);
  add_pair("region-id-186", r24_base + 0x5efd4000ULL,  256ULL * MiB);
  add_pair("region-id-167", r24_base + 0x70bd8000ULL,  124ULL * MiB);
  add_pair("region-id-77",  r24_base + 0x78c58000ULL,   16ULL * MiB);
  add_pair("region-id-78",  r24_base + 0x79c58000ULL,   16ULL * MiB);
  add_pair("region-id-79",  r24_base + 0x7ac58000ULL,   10ULL * MiB);
  add_pair("region-id-159", r24_base + 0x7b658000ULL,   16ULL * MiB);
  add_pair("region-id-168", r24_base + 0x7c658000ULL,    8ULL * MiB);
  add_pair("region-id-195", r24_base + 0xfd540000ULL,   60ULL * MiB);
  add_pair("region-id-19",  r24_base + 0x10154c000ULL,  0xde4000ULL);
  add_pair("region-id-180", r24_base + 0x102330000ULL,  32ULL * MiB);
  /* High firmware carveouts above region-id-24 */
  add_pair("region-id-4",   r24_base + r24_sz,               0x02098000ULL);
  add_pair("region-id-14",  r24_base + r24_sz + 0x04688000ULL, 0x05758000ULL);
  add_pair("region-id-2",   r24_base + r24_sz + 0x0ac2c000ULL, 226ULL * MiB);
  add_pair("region-id-81",  r24_base + r24_sz + 0x19190000ULL, 0x40000ULL);

  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  assert(g_mmu_installed);
  assert_exact_hob_accounting(guest_sz);

  UINT64 sys_mem = sum_hobs_of_type(EFI_RESOURCE_SYSTEM_MEMORY);
  UINT64 res_mem = sum_hobs_of_type(EFI_RESOURCE_MEMORY_RESERVED);
  /* Only boot_args + fixed 4 MiB ADT window (0x404000) is reserved; ZERO Region-24 sub-regions stolen! */
  assert(res_mem == boot_handoff_sz);
  assert(sys_mem == guest_sz - boot_handoff_sz);
  assert(sys_mem * 100ULL >= guest_sz * 99ULL);
}

/* Case 3: Real J813 (T8142 16 GiB M5) / J616s (T6040) / J713 (T8132) layout,
 * both with Aura-trimmed top and with untrimmed 512 MiB MTE2 region-id-218. */
static void test_real_mac_j813_16gib(void *arena, UINT64 arena_sz, bool mte_inside_guest) {
  reset_case();
  const UINT64 MiB = 1024ULL * 1024ULL;
  const UINT64 r24_sz   = 15814ULL * MiB;
  const UINT64 mte_sz   = 512ULL * MiB;
  const UINT64 aura_off = 192ULL * MiB;
  const UINT64 guest_sz = mte_inside_guest ? (r24_sz - aura_off) : (r24_sz - mte_sz - aura_off);
  const UINT64 base     = (UINT64)(UINTN)arena;
  const UINT64 r24_base = base - aura_off;
  const UINT64 boot_handoff_sz = 0x404000ULL;

  setup_boot_arena(arena, arena_sz, guest_sz, 2ULL * MiB, (UINT32)(1ULL * MiB), 8ULL * MiB);
  UINT64 uefi_size = 128ULL * MiB;
  UINT64 uefi_base = base + guest_sz - uefi_size;

  add_pair("region-id-24",  r24_base, r24_sz);
  add_pair("region-id-353", r24_base, 518ULL * MiB);
  add_pair("region-id-45",  r24_base + 6ULL * MiB,    512ULL * MiB);
  add_pair("region-id-46",  r24_base + 518ULL * MiB,  480ULL * MiB);
  add_pair("region-id-47",  r24_base + 998ULL * MiB,    1ULL * MiB);
  add_pair("region-id-48",  r24_base + 999ULL * MiB,  512ULL * MiB);
  add_pair("region-id-186", r24_base + 1516ULL * MiB, 256ULL * MiB);
  add_pair("region-id-167", r24_base + 1798ULL * MiB, 156ULL * MiB);
  add_pair("region-id-77",  r24_base + 1958ULL * MiB,  16ULL * MiB);
  add_pair("region-id-78",  r24_base + 1974ULL * MiB,  16ULL * MiB);
  add_pair("region-id-79",  r24_base + 1990ULL * MiB,  10ULL * MiB);
  add_pair("region-id-159", r24_base + 2000ULL * MiB,  16ULL * MiB);
  add_pair("region-id-168", r24_base + 2016ULL * MiB,   8ULL * MiB);
  add_pair("region-id-195", r24_base + 4096ULL * MiB,  60ULL * MiB);
  add_pair("region-id-180", r24_base + 4160ULL * MiB,  32ULL * MiB);
  add_pair("region-id-218", r24_base + r24_sz - mte_sz, mte_sz);
  add_pair("region-id-4",   r24_base + r24_sz, 32ULL * MiB);
  add_pair("region-id-2",   r24_base + r24_sz + 128ULL * MiB, 256ULL * MiB);
  add_pair("region-id-81",  r24_base + r24_sz + 512ULL * MiB, 0x40000ULL);

  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  assert(g_mmu_installed);
  assert_exact_hob_accounting(guest_sz);

  UINT64 sys_mem = sum_hobs_of_type(EFI_RESOURCE_SYSTEM_MEMORY);
  UINT64 res_mem = sum_hobs_of_type(EFI_RESOURCE_MEMORY_RESERVED);
  if (mte_inside_guest) {
    /* Only region-id-218 below UEFI (384 MiB) + boot handoff reserved; ~1.95 GiB stays free! */
    assert(res_mem == boot_handoff_sz + (mte_sz - uefi_size));
    assert(range_reserved_exclusively(r24_base + r24_sz - mte_sz, uefi_base));
    assert(range_in_system_memory(uefi_base, uefi_base + uefi_size));
    assert(sys_mem * 100ULL >= guest_sz * 96ULL);
  } else {
    /* Aura trimmed mem_top below region-id-218: 0 carveout bytes stolen! */
    assert(res_mem == boot_handoff_sz);
    assert(sys_mem == guest_sz - boot_handoff_sz);
    assert(sys_mem * 100ULL >= guest_sz * 99ULL);
  }
  /* Spot-check large Region-24 sub-regions remain ordinary allocatable RAM */
  assert(range_in_system_memory(r24_base + 518ULL * MiB, r24_base + 998ULL * MiB));   /* region-id-46 */
  assert(range_in_system_memory(r24_base + 999ULL * MiB, r24_base + 1511ULL * MiB));  /* region-id-48 */
  assert(range_in_system_memory(r24_base + 1516ULL * MiB, r24_base + 1772ULL * MiB)); /* region-id-186 */
  assert(range_in_system_memory(r24_base + 1798ULL * MiB, r24_base + 1954ULL * MiB)); /* region-id-167 */
}

/* Case 4: Real J873g (T8152 24 GiB Mac mini M6) layout including 768 MiB region-id-248
 * and 768 MiB MTE2 tag storage region-id-218. Proves T8152 also recovers ~2.85 GiB of
 * ordinary Region-24 RAM while strictly reserving region-id-218 when untrimmed. */
static void test_real_mac_j873g_t8152_24gib(void *arena, UINT64 arena_sz) {
  reset_case();
  const UINT64 MiB = 1024ULL * 1024ULL;
  const UINT64 r24_sz   = 0x5db5f0000ULL; /* exact J873g live-ADT region-id-24: 23,989.94 MiB */
  const UINT64 mte_sz   = 768ULL * MiB;   /* exact J873g region-id-218: 24 GiB / 32 */
  const UINT64 aura_off = 192ULL * MiB;
  const UINT64 guest_sz = r24_sz - aura_off; /* untrimmed top (proxy HV path) */
  const UINT64 base     = (UINT64)(UINTN)arena;
  const UINT64 r24_base = base - aura_off;
  const UINT64 boot_handoff_sz = 0x404000ULL;

  setup_boot_arena(arena, arena_sz, guest_sz, 2ULL * MiB, (UINT32)(1ULL * MiB), 8ULL * MiB);
  UINT64 uefi_size = 128ULL * MiB;
  UINT64 uefi_base = base + guest_sz - uefi_size;

  add_pair("region-id-24",  r24_base, r24_sz);
  add_pair("region-id-353", r24_base,                 0x205f0000ULL); /* 517.94 MiB */
  add_pair("region-id-45",  r24_base + 0x005f0000ULL,  512ULL * MiB);
  add_pair("region-id-46",  r24_base + 0x205f0000ULL,  480ULL * MiB);
  add_pair("region-id-47",  r24_base + 0x3e5f0000ULL,    1ULL * MiB);
  add_pair("region-id-48",  r24_base + 0x3e6f0000ULL,  512ULL * MiB);
  add_pair("region-id-184", r24_base + 0x5e6f0000ULL,    4ULL * MiB);
  add_pair("region-id-185", r24_base + 0x5eaf0000ULL,    1ULL * MiB);
  add_pair("region-id-186", r24_base + 0x5ebf0000ULL,  256ULL * MiB);
  add_pair("region-id-167", r24_base + 0x705f4000ULL,  156ULL * MiB);
  add_pair("region-id-248", r24_base + 0xfc5f0000ULL,  768ULL * MiB);
  add_pair("region-id-195", r24_base + 0x12cf98000ULL,  60ULL * MiB);
  add_pair("region-id-191", r24_base + 0x130fa8000ULL,  48ULL * MiB);
  add_pair("region-id-180", r24_base + 0x133fa8000ULL,  32ULL * MiB);
  add_pair("region-id-218", r24_base + r24_sz - mte_sz, mte_sz);
  add_pair("region-id-4",   r24_base + r24_sz + 0xd0000ULL, 0x02038000ULL);
  add_pair("region-id-2",   r24_base + r24_sz + 0x0725c000ULL, 400ULL * MiB);
  add_pair("region-id-81",  r24_base + r24_sz + 0x20fc0000ULL, 0x40000ULL);

  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  assert(g_mmu_installed);
  assert_exact_hob_accounting(guest_sz);

  UINT64 sys_mem = sum_hobs_of_type(EFI_RESOURCE_SYSTEM_MEMORY);
  UINT64 res_mem = sum_hobs_of_type(EFI_RESOURCE_MEMORY_RESERVED);
  assert(res_mem == boot_handoff_sz + (mte_sz - uefi_size));
  assert(range_reserved_exclusively(r24_base + r24_sz - mte_sz, uefi_base));
  assert(range_in_system_memory(r24_base + 0xfc5f0000ULL, r24_base + 0xfc5f0000ULL + 768ULL * MiB));
  assert(sys_mem * 100ULL >= guest_sz * 96ULL);
}

#ifdef HOST_SOC_T602X
/* Case 5: T602X appended ramdisk placed at FdTop inside Region-24 sub-regions
 * (region-id-45 / region-id-46) MUST succeed, while a genuine hardware TZ
 * conflict (region-id-2) overlapping the ramdisk MUST fail closed. */
static void test_t602x_appended_ramdisk_with_carveouts(void *arena, UINT64 arena_sz) {
  const UINT64 MiB = 1024ULL * 1024ULL;
  const UINT64 base = (UINT64)(UINTN)arena;
  const UINT64 guest_sz = 15800ULL * MiB;
  const UINT64 fd_off = 2ULL * MiB;
  const UINT32 fd_sz  = (UINT32)(1ULL * MiB);
  const UINT64 ramdisk_img_sz = 4ULL * MiB;
  const UINT64 ramdisk_res_sz = 4096ULL + ramdisk_img_sz;

  /* 5a. Ramdisk sits inside region-id-45 (512 MiB) & below region-id-46/48/186/167 -> SUCCEEDS */
  (void)NtasiValidateAppendedRamdisk;
  reset_case();
  setup_boot_arena(arena, arena_sz, guest_sz, fd_off, fd_sz, 10ULL * MiB);
  UINT64 fd_top = Host_PcdFdBaseAddress + Host_PcdFdSize;
  NTASI_APPENDED_RAMDISK_HEADER *hdr = (NTASI_APPENDED_RAMDISK_HEADER *)(UINTN)fd_top;
  hdr->Signature  = NTASI_APPENDED_RAMDISK_SIGNATURE;
  hdr->Version    = NTASI_APPENDED_RAMDISK_VERSION;
  hdr->HeaderSize = 4096U;
  hdr->ImageSize  = (UINT32)ramdisk_img_sz;
  hdr->HeaderCrc32 = NtasiAppendedRamdiskCrc32(
      hdr, offsetof(NTASI_APPENDED_RAMDISK_HEADER, HeaderCrc32));

  add_pair("region-id-24",  base - 128ULL * MiB, guest_sz + 128ULL * MiB);
  add_pair("region-id-45",  base - 128ULL * MiB, 512ULL * MiB); /* covers FD + appended ramdisk! */
  add_pair("region-id-46",  base + 384ULL * MiB, 480ULL * MiB);
  add_pair("region-id-48",  base + 865ULL * MiB, 512ULL * MiB);
  add_pair("region-id-186", base + 1380ULL * MiB, 256ULL * MiB);
  add_pair("region-id-167", base + 1664ULL * MiB, 156ULL * MiB);
  add_pair("region-id-4",   base + guest_sz, 32ULL * MiB);
  add_pair("region-id-2",   base + guest_sz + 64ULL * MiB, 256ULL * MiB);

  UINT64 uefi_size = 128ULL * MiB;
  UINT64 uefi_base = base + guest_sz - uefi_size;
  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  assert(g_mmu_installed);
  assert_exact_hob_accounting(guest_sz);
  assert(g_alloc_count == 2);
  assert(g_last_alloc_base == fd_top);
  assert(g_last_alloc_size == ramdisk_res_sz);
  assert(g_last_alloc_type == EfiReservedMemoryType);
  assert(range_in_system_memory(fd_top, fd_top + ramdisk_res_sz));
  assert(sum_hobs_of_type(EFI_RESOURCE_SYSTEM_MEMORY) * 100ULL >= guest_sz * 99ULL);

  /* 5b. Genuine hardware TZ carveout (region-id-2) overlapping the appended ramdisk -> FAIL CLOSED */
  reset_case();
  setup_boot_arena(arena, arena_sz, guest_sz, fd_off, fd_sz, 10ULL * MiB);
  hdr = (NTASI_APPENDED_RAMDISK_HEADER *)(UINTN)fd_top;
  hdr->Signature  = NTASI_APPENDED_RAMDISK_SIGNATURE;
  hdr->Version    = NTASI_APPENDED_RAMDISK_VERSION;
  hdr->HeaderSize = 4096U;
  hdr->ImageSize  = (UINT32)ramdisk_img_sz;
  hdr->HeaderCrc32 = NtasiAppendedRamdiskCrc32(
      hdr, offsetof(NTASI_APPENDED_RAMDISK_HEADER, HeaderCrc32));

  add_pair("region-id-2", fd_top + 0x100000ULL, 0x200000ULL);
  assert(MemoryPeim(uefi_base, uefi_size) == EFI_OUT_OF_RESOURCES);
  assert(!g_mmu_installed);
}
#endif

int main(void) {
  const UINT64 arena_sz = 64ULL * 1024 * 1024;
  void *arena = aligned_alloc(4096, arena_sz);
  assert(arena != NULL);

  test_allowlist_and_guards(arena, arena_sz);
  test_real_mac_j700_t8140_8gib(arena, arena_sz);
  test_real_mac_j813_16gib(arena, arena_sz, false);
  test_real_mac_j813_16gib(arena, arena_sz, true);
  test_real_mac_j873g_t8152_24gib(arena, arena_sz);
#ifdef HOST_SOC_T602X
  test_t602x_appended_ramdisk_with_carveouts(arena, arena_sz);
#endif

  free(arena);
  printf("{\"result\":\"passed\"}\n");
  return 0;
}
"""


# ---------------------------------------------------------------------------
# Harness 2: AppleDartIoMmuDxe.c Gen3 & Unknown Fail-Closed E2E
# ---------------------------------------------------------------------------
DART_HOST_H = r"""
#ifndef WAVE2_DART_HOST_H_
#define WAVE2_DART_HOST_H_
#include <assert.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t   UINT8;
typedef uint16_t  UINT16;
typedef uint32_t  UINT32;
typedef uint64_t  UINT64;
typedef int32_t   INT32;
typedef int64_t   INT64;
typedef size_t    UINTN;
typedef ptrdiff_t INTN;
typedef char      CHAR8;
typedef bool      BOOLEAN;
typedef void      VOID;
typedef void     *EFI_HANDLE;
typedef void     *EFI_SYSTEM_TABLE;
typedef uint64_t  EFI_PHYSICAL_ADDRESS;
typedef uint64_t  PHYSICAL_ADDRESS;
typedef uint64_t  EFI_STATUS;

typedef struct { UINT32 a; UINT16 b, c; UINT8 d[8]; } EFI_GUID;
typedef int EDKII_IOMMU_OPERATION;
typedef struct _EDKII_IOMMU_PROTOCOL EDKII_IOMMU_PROTOCOL;
struct _EDKII_IOMMU_PROTOCOL {
  UINT64 Revision;
  EFI_STATUS (*SetAttribute)(EDKII_IOMMU_PROTOCOL *, EFI_HANDLE, VOID *, UINT64);
  EFI_STATUS (*Map)(EDKII_IOMMU_PROTOCOL *, EDKII_IOMMU_OPERATION, VOID *, UINTN *, EFI_PHYSICAL_ADDRESS *, VOID **);
  EFI_STATUS (*Unmap)(EDKII_IOMMU_PROTOCOL *, VOID *);
  EFI_STATUS (*AllocateBuffer)(EDKII_IOMMU_PROTOCOL *, int, int, UINTN, VOID **, UINT64);
  EFI_STATUS (*FreeBuffer)(EDKII_IOMMU_PROTOCOL *, UINTN, VOID *);
};
typedef int EFI_ALLOCATE_TYPE;
typedef int EFI_MEMORY_TYPE;

#define IN
#define OUT
#define OPTIONAL
#define CONST const
#define STATIC static
#define EFIAPI
#define TRUE true
#define FALSE false
#define BIT(n) (1U << (n))
#define SIZE_16KB 0x4000ULL
#define SIZE_4GB  0x100000000ULL
#define EFI_PAGE_SIZE 4096ULL
#define EFI_SIZE_TO_PAGES(s) (((s) + 4095ULL) / 4096ULL)
#define ALIGN_VALUE(v, a) (((v) + ((a) - 1)) & ~((a) - 1))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define EFI_SUCCESS          0ULL
#define EFI_NOT_FOUND        0x800000000000000EULL
#define EFI_OUT_OF_RESOURCES 0x8000000000000009ULL
#define EFI_ERROR(s) (((int64_t)(s)) < 0)
#define EfiReservedMemoryType 0
#define AllocateAnyPages      0
#define EDKII_IOMMU_PROTOCOL_REVISION 0x00010000ULL
#define DEBUG_INFO  0
#define DEBUG_WARN  1
#define DEBUG_ERROR 2
void HostDebugLog(UINTN Level, CONST CHAR8 *Fmt, ...);
#define DEBUG(x) HostDebugLog x
#define ASSERT(x) assert(x)

#define FixedPcdGet32(x) 1U

UINT64 ArmReadMidr(void);
UINT32 MmioRead32(UINTN Addr);
UINT32 MmioWrite32(UINTN Addr, UINT32 Val);
VOID MicroSecondDelay(UINTN Us);
VOID WriteBackDataCacheRange(VOID *Addr, UINTN Len);
VOID MemoryFence(void);
VOID *ZeroMem(VOID *Buf, UINTN Len);
INTN CompareMem(CONST VOID *a, CONST VOID *b, UINTN Len);
UINTN AsciiStrLen(CONST CHAR8 *s);
INTN AsciiStrCmp(CONST CHAR8 *a, CONST CHAR8 *b);
UINTN AsciiSPrint(CHAR8 *Str, UINTN Size, CONST CHAR8 *Fmt, ...);

typedef struct {
  EFI_STATUS (*AllocatePages)(int, int, UINTN, EFI_PHYSICAL_ADDRESS *);
} HOST_BS;
extern HOST_BS *gBS;

EFI_STATUS AppleDartIoMmuDxeInitialize(EFI_HANDLE ImageHandle, EFI_SYSTEM_TABLE *SystemTable);
#endif
"""

DART_HOST_C = r"""
#include "dart_host.h"
#include <Library/AppleDTLib.h>
#include <Drivers/AppleDartIoMmuDxe.h>

static uint64_t g_mmio_reads, g_mmio_writes;
static uint32_t g_tcr_val;
static bool     g_allow_bypass;
static uint8_t *g_pool_mem;
static char     g_debug_log[4096];
static size_t   g_debug_log_len;

void HostDebugLog(UINTN Level, CONST CHAR8 *Fmt, ...) {
  (void)Level;
  va_list ap;
  va_start(ap, Fmt);
  /* Translate EDK2 %a -> %s so vsnprintf actually reads every %a string under ASan. */
  char cfmt[256];
  size_t di = 0;
  for (size_t si = 0; Fmt[si] != '\0' && di + 2 < sizeof(cfmt); si++) {
    if (Fmt[si] == '%' && Fmt[si + 1] == 'a') {
      cfmt[di++] = '%';
      cfmt[di++] = 's';
      si++;
    } else if (Fmt[si] == '%' && Fmt[si + 1] == 'r') {
      cfmt[di++] = '%';
      cfmt[di++] = 'l';
      cfmt[di++] = 'x';
      si++;
    } else {
      cfmt[di++] = Fmt[si];
    }
  }
  cfmt[di] = '\0';
  if (g_debug_log_len + 1 < sizeof(g_debug_log)) {
    int n = vsnprintf(g_debug_log + g_debug_log_len,
                      sizeof(g_debug_log) - g_debug_log_len, cfmt, ap);
    if (n > 0) {
      size_t added = (size_t)n;
      if (g_debug_log_len + added >= sizeof(g_debug_log)) {
        g_debug_log_len = sizeof(g_debug_log) - 1;
      } else {
        g_debug_log_len += added;
      }
    }
  }
  va_end(ap);
}

static EFI_STATUS MockAllocatePages(int Type, int MemType, UINTN Pages, EFI_PHYSICAL_ADDRESS *Mem) {
  (void)Type; (void)MemType;
  void *p = aligned_alloc(4096, Pages * 4096);
  if (!p) return EFI_OUT_OF_RESOURCES;
  g_pool_mem = p;
  *Mem = (EFI_PHYSICAL_ADDRESS)(UINTN)p;
  return EFI_SUCCESS;
}
static HOST_BS g_bs_impl = { MockAllocatePages };
HOST_BS *gBS = &g_bs_impl;

UINT64 ArmReadMidr(void) { return 0x612f0630ULL; }
VOID MicroSecondDelay(UINTN Us) { (void)Us; }
VOID WriteBackDataCacheRange(VOID *Addr, UINTN Len) { (void)Addr; (void)Len; }
VOID MemoryFence(void) {}
VOID *ZeroMem(VOID *Buf, UINTN Len) { return memset(Buf, 0, Len); }
INTN CompareMem(CONST VOID *a, CONST VOID *b, UINTN Len) { return memcmp(a, b, Len); }
UINTN AsciiStrLen(CONST CHAR8 *s) { return strlen(s); }
INTN AsciiStrCmp(CONST CHAR8 *a, CONST CHAR8 *b) { return strcmp(a, b); }
UINTN AsciiSPrint(CHAR8 *Str, UINTN Size, CONST CHAR8 *Fmt, ...) {
  va_list ap; va_start(ap, Fmt);
  int n = vsnprintf(Str, Size, Fmt, ap);
  va_end(ap);
  return n < 0 ? 0 : (UINTN)n;
}

UINT32 MmioRead32(UINTN Addr) {
  g_mmio_reads++;
  UINT32 Off = (UINT32)(Addr & 0xFFFFU);
  if (Off == DART_PARAMS2) return DART_PARAMS2_BYPASS_SUPPORT;
  if (Off == DART_T8110_PARAMS3) return (42U << 24) | (42U << 16);
  if (Off == DART_T8110_PARAMS4) return 16U;
  if (Off == DART_T8110_TLB_CMD || Off == DART_T8020_TLB_CMD) return 0U;
  if (Off == DART_T8110_TCR_BASE || Off == DART_T8020_TCR_BASE) return g_tcr_val;
  return 0U;
}

UINT32 MmioWrite32(UINTN Addr, UINT32 Val) {
  g_mmio_writes++;
  UINT32 Off = (UINT32)(Addr & 0xFFFFU);
  if (Off == DART_T8110_TCR_BASE || Off == DART_T8020_TCR_BASE) {
    if (!g_allow_bypass && (Val == (DART_T8110_TCR_BYPASS_DAPF | DART_T8110_TCR_BYPASS_DART))) {
      g_tcr_val = 0U; /* T8142-style hardwired-zero bypass bits */
    } else {
      g_tcr_val = Val;
    }
  }
  return Val;
}

static dt_node_t g_chosen, g_dart0;
static const char *g_compat_bytes;
static size_t      g_compat_len;
static UINT64      g_dram_base = 0x10000000000ULL;
static UINT64      g_dram_size = 0x00001000000ULL; /* 16 MiB for fast identity map */

UINT64 dt_get_u64(const char *Device, const char *Prop, UINT32 Idx) {
  (void)Idx;
  if (!strcmp(Device, "chosen") || !strcmp(Device, "/chosen")) {
    if (!strcmp(Prop, "dram-base")) return g_dram_base;
    if (!strcmp(Prop, "dram-size")) return g_dram_size;
  }
  return 0ULL;
}
dt_node_t *dt_get(const char *Name) {
  if (!strcmp(Name, "/chosen")) return &g_chosen;
  if (!strcmp(Name, "dart-usb0")) return &g_dart0;
  return NULL;
}
void *dt_node_prop(dt_node_t *Node, const char *Prop, UINTN *Size) {
  if (Node == &g_chosen) {
    if (!strcmp(Prop, "dram-base")) { *Size = sizeof(g_dram_base); return &g_dram_base; }
    if (!strcmp(Prop, "dram-size")) { *Size = sizeof(g_dram_size); return &g_dram_size; }
  }
  if (Node == &g_dart0 && !strcmp(Prop, "compatible")) {
    *Size = g_compat_len;
    return (void *)g_compat_bytes;
  }
  return NULL;
}
void *dt_prop(dt_node_t *N, const char *P, UINTN *S) { return dt_node_prop(N, P, S); }
int dt_node_reg(dt_node_t *Node, UINT32 Idx, UINT64 *PAddr, UINT64 *PSize) {
  if (Node == &g_dart0 && Idx < 2) {
    if (PAddr) *PAddr = 0x300000000ULL + Idx * 0x10000ULL;
    if (PSize) *PSize = 0x4000ULL;
    return 0;
  }
  return -1;
}

extern APPLE_DART_INFO DartInfo[];

static void run_case(const char *compat, size_t len, bool allow_bypass) {
  memset(DartInfo, 0, sizeof(APPLE_DART_INFO) * 2);
  g_mmio_reads = 0;
  g_mmio_writes = 0;
  g_tcr_val = 0;
  g_allow_bypass = allow_bypass;
  g_compat_bytes = compat;
  g_compat_len = len;
  g_debug_log_len = 0;
  g_debug_log[0] = '\0';
  assert(AppleDartIoMmuDxeInitialize(NULL, NULL) == EFI_SUCCESS);
}

int main(void) {
  /* 1. Gen3 DART ("dart,gen3") -> FAIL CLOSED, 0 MMIO reads/writes! */
  run_case("dart,gen3", sizeof("dart,gen3"), true);
  assert(g_mmio_reads == 0 && g_mmio_writes == 0);
  assert(!DartInfo[0].BypassMode && !DartInfo[0].IdentityMapped);

  /* 2. Gen3 DART ("dart,t8152") -> FAIL CLOSED, 0 MMIO reads/writes! */
  run_case("dart,t8152", sizeof("dart,t8152"), true);
  assert(g_mmio_reads == 0 && g_mmio_writes == 0);

  /* 3. Multi-string compatible ("dart,t8152\0dart,gen3\0") -> FAIL CLOSED! */
  static const char multi_gen3[] = "dart,t8152\0dart,gen3";
  run_case(multi_gen3, sizeof(multi_gen3), true);
  assert(g_mmio_reads == 0 && g_mmio_writes == 0);

  /* 4. Unrecognized DART ("dart,future-v9") -> FAIL CLOSED, NEVER poke T8020! */
  run_case("dart,future-v9", sizeof("dart,future-v9"), true);
  assert(g_mmio_reads == 0 && g_mmio_writes == 0);

  /* 4b. Non-NUL-terminated exact-sized heap buffers under ASan: bounded %a logging must not overread! */
  {
    const char *raw_gen3 = "dart,t8152";
    char *exact = malloc(10);
    assert(exact != NULL);
    memcpy(exact, raw_gen3, 10);
    run_case(exact, 10, true);
    free(exact);
    assert(g_mmio_reads == 0 && g_mmio_writes == 0);
    assert(strstr(g_debug_log, "dart,t8152") != NULL);
  }
  {
    const char raw_multi[] = { 'd','a','r','t',',','t','8','1','5','2','\0','d','a','r','t',',','g','e','n','3' };
    char *exact = malloc(sizeof(raw_multi));
    assert(exact != NULL);
    memcpy(exact, raw_multi, sizeof(raw_multi));
    run_case(exact, sizeof(raw_multi), true);
    free(exact);
    assert(g_mmio_reads == 0 && g_mmio_writes == 0);
    assert(strstr(g_debug_log, "dart,t8152,dart,gen3") != NULL);
  }
  {
    char *long_unk = malloc(128);
    assert(long_unk != NULL);
    memset(long_unk, 'z', 128);
    memcpy(long_unk, "dart,future-", 12);
    run_case(long_unk, 128, true);
    free(long_unk);
    assert(g_mmio_reads == 0 && g_mmio_writes == 0);
    assert(strstr(g_debug_log, "dart,future-") != NULL);
  }

  /* 5. NULL / empty compatible -> FAIL CLOSED without NULL deref! */
  run_case(NULL, 0, true);
  assert(g_mmio_reads == 0 && g_mmio_writes == 0);

  /* 6. T8110 with bypass supported -> BypassMode == TRUE, Shift == 4 */
  run_case("dart,t8110", sizeof("dart,t8110"), true);
  assert(g_mmio_reads > 0 && g_mmio_writes > 0);
  assert(DartInfo[0].BypassMode && DartInfo[0].Shift == 4);

  /* 7. T8110 with bypass hardwired zero -> 4-level identity map */
  run_case("dart,t8110", sizeof("dart,t8110"), false);
  assert(DartInfo[0].IdentityMapped && DartInfo[0].IdentityMapRoot != 0);
  if (g_pool_mem) { free(g_pool_mem); g_pool_mem = NULL; }

  /* 8. T6000 -> T8020 register path with Shift == 4 */
  run_case("dart,t6000", sizeof("dart,t6000"), true);
  assert(DartInfo[0].BypassMode && DartInfo[0].Shift == 4);

  /* 9. T8020 -> T8020 register path with Shift == 0 */
  run_case("dart,t8020", sizeof("dart,t8020"), true);
  assert(DartInfo[0].BypassMode && DartInfo[0].Shift == 0);

  printf("{\"suite\":\"dart-gen3-fail-closed\",\"result\":\"passed\"}\n");
  return 0;
}
"""


class Wave2UnificationE2ETests(unittest.TestCase):
    def test_1_reserve_adt_carveouts_all_15_socs_e2e(self) -> None:
        self.assertEqual(len(ALL_SOC_FAMILIES), 15, f"expected 15 SoC families, got {ALL_SOC_FAMILIES}")
        t8152_c = (MU_ROOT / "Silicon/Apple/T8152FamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.c").read_text(encoding="utf-8")
        self.assertNotIn("T8152_CARVEOUT_CTX", t8152_c, "T8152 should reuse shared ReserveAdtCarveouts()")
        self.assertNotIn("APPLE_MEMINIT_POST_MTP_HOOK", t8152_c)
        t8152_inf = (MU_ROOT / "Silicon/Apple/T8152FamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.inf").read_text(encoding="utf-8")
        self.assertNotIn("BaseLib", t8152_inf, "Unused BaseLib should be dropped from T8152 MemoryInitPeiLib.inf")

        with tempfile.TemporaryDirectory(prefix="mu-w2-carveout-") as td:
            tdp = Path(td)
            inc = tdp / "include"
            inc.mkdir()
            (tdp / "carveout_host.h").write_text(CARVEOUT_HOST_H, encoding="utf-8")
            for hdr in (
                "Uefi.h", "PiPei.h", "Base.h", "Uefi/UefiBaseType.h", "Library/ArmMmuLib.h",
                "Library/ArmPlatformLib.h", "Library/BaseLib.h", "Library/DebugLib.h",
                "Library/HobLib.h", "Library/MemoryAllocationLib.h", "Library/PcdLib.h",
                "Library/IoLib.h", "Library/PrintLib.h",
            ):
                p = inc / hdr
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('#include "carveout_host.h"\n', encoding="utf-8")
            host_c = tdp / "host.c"
            host_c.write_text(CARVEOUT_HOST_C, encoding="utf-8")

            for soc in ALL_SOC_FAMILIES:
                with self.subTest(soc=soc):
                    src = MU_ROOT / f"Silicon/Apple/{soc}/Library/MemoryInitPeiLib/MemoryInitPeiLib.c"
                    exe = tdp / f"mem_{soc}"
                    cmd = [
                        "clang", "-std=c17", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-parameter",
                        "-fsanitize=address,undefined",
                        *(["-DHOST_SOC_T602X"] if soc == "T602XFamilyPkg" else []),
                        f"-I{inc}", f"-I{tdp}",
                        f"-I{MU_ROOT / 'Silicon/Apple/AppleSiliconPkg/Include'}",
                        f"-I{MU_ROOT / f'Silicon/Apple/{soc}/Include'}",
                        "-include", str(tdp / "carveout_host.h"),
                        str(src),
                        str(MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Library/NtasiWirelessReservationLib/NtasiWirelessReservationLib.c"),
                        str(host_c), "-o", str(exe),
                    ]
                    comp = subprocess.run(cmd, text=True, capture_output=True)
                    self.assertEqual(comp.returncode, 0, f"{soc} compile failed:\n{comp.stderr}")
                    run = subprocess.run([str(exe)], text=True, capture_output=True)
                    self.assertEqual(run.returncode, 0, f"{soc} run failed:\n{run.stderr}")
                    self.assertEqual(json.loads(run.stdout.strip())["result"], "passed")

    def test_2_sens_psv_and_mtp_dynamic_target_e2e(self) -> None:
        bds_src = (MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Library/DeviceBootManagerLib/DeviceBootManagerLib.c").read_text(encoding="utf-8")
        self.assertNotIn('"J813SENS"', bds_src)
        perf_fn = extract_c_function(bds_src, "AuroraApplyPerformanceProfileAcpi")

        mtp_src = (MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Application/AuroraBios/AuroraMtpInput.c").read_text(encoding="utf-8")
        self.assertNotIn("tpmtfw-j514s.bin", mtp_src)
        self.assertNotIn("tpmtfw-j516c.bin", mtp_src)
        fmt_fn = extract_c_function(mtp_src, "AuroraFormatEspBoardMtpPath")

        harness = (
            r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#define IN
#define OUT
#define CONST const
#define STATIC static
#define VOID void
#define TRUE true
#define FALSE false
typedef uint8_t UINT8; typedef uint16_t UINT16; typedef uint32_t UINT32; typedef uint64_t UINT64;
typedef size_t UINTN; typedef ptrdiff_t INTN; typedef char CHAR8; typedef uint16_t CHAR16; typedef bool BOOLEAN;
typedef uint64_t EFI_STATUS; typedef uint32_t EFI_ACPI_TABLE_VERSION;
#define EFI_SUCCESS 0ULL
#define EFI_NOT_FOUND 0x800000000000000EULL
#define EFI_ERROR(s) (((int64_t)(s)) < 0)
#define DEBUG_ERROR 0
#define DEBUG(x) ((void)0)
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define AURORA_PROFILE_PERFORMANCE 1u
#define AURORA_PROFILE_QUIET       2u
#define EFI_ACPI_6_3_DIFFERENTIATED_SYSTEM_DESCRIPTION_TABLE_SIGNATURE 0x54445344U
#define EFI_ACPI_6_3_SECONDARY_SYSTEM_DESCRIPTION_TABLE_SIGNATURE      0x54445353U
typedef struct {
  UINT32 Signature; UINT32 Length; UINT8 Revision; UINT8 Checksum;
  CHAR8 OemId[6]; CHAR8 OemTableId[8]; UINT32 OemRevision; UINT32 CreatorId; UINT32 CreatorRevision;
} EFI_ACPI_SDT_HEADER;
typedef struct EFI_ACPI_TABLE_PROTOCOL EFI_ACPI_TABLE_PROTOCOL;
typedef struct {
  EFI_STATUS (*GetAcpiTable)(UINTN Index, EFI_ACPI_SDT_HEADER **Table, EFI_ACPI_TABLE_VERSION *Ver, UINTN *Key);
} EFI_ACPI_SDT_PROTOCOL;
static INTN CompareMem(CONST VOID *a, CONST VOID *b, UINTN n) { return memcmp(a, b, n); }
static VOID CopyMem(VOID *d, CONST VOID *s, UINTN n) { memcpy(d, s, n); }
static UINT8 CalculateCheckSum8(CONST UINT8 *buf, UINTN len) {
  UINT8 sum = 0; for (UINTN i = 0; i < len; i++) sum = (UINT8)(sum + buf[i]);
  return (UINT8)(0x100u - sum);
}
"""
            + perf_fn
            + "\n"
            + fmt_fn
            + r"""
typedef struct {
  EFI_ACPI_SDT_HEADER Hdr;
  UINT8 Body[16];
} MOCK_SENS_TABLE;

static MOCK_SENS_TABLE g_tables[10];
static size_t g_table_count;

static EFI_STATUS MockGetAcpiTable(UINTN Index, EFI_ACPI_SDT_HEADER **Table, EFI_ACPI_TABLE_VERSION *Ver, UINTN *Key) {
  if (Index >= g_table_count) return EFI_NOT_FOUND;
  *Table = &g_tables[Index].Hdr;
  *Ver = 1;
  *Key = Index + 1;
  return EFI_SUCCESS;
}

static void init_table(MOCK_SENS_TABLE *t, const char oem[8], UINT16 psv) {
  memset(t, 0, sizeof(*t));
  t->Hdr.Signature = EFI_ACPI_6_3_SECONDARY_SYSTEM_DESCRIPTION_TABLE_SIGNATURE;
  t->Hdr.Length = sizeof(*t);
  memcpy(t->Hdr.OemTableId, oem, 8);
  /* AML: NameOp(0x08) "_PSV" WordPrefix(0x0B) <lo> <hi> */
  t->Body[0] = 0x08u; t->Body[1] = '_'; t->Body[2] = 'P'; t->Body[3] = 'S'; t->Body[4] = 'V';
  t->Body[5] = 0x0Bu; t->Body[6] = (UINT8)(psv & 0xFFu); t->Body[7] = (UINT8)(psv >> 8);
  t->Hdr.Checksum = CalculateCheckSum8((const UINT8 *)t, sizeof(*t));
}

static bool eq_ascii_u16(const CHAR16 *u16, const char *ascii) {
  size_t i = 0;
  for (; ascii[i] != '\0'; i++) {
    if (u16[i] != (CHAR16)(uint8_t)ascii[i]) return false;
  }
  return u16[i] == 0;
}

int main(void) {
  /* 1. Verify _PSV patching works across ALL Mac *SENS OEM IDs and skips non-SENS */
  const char *sens_ids[] = {
    "J813SENS", "J815SENS", "J514SENS", "J516SENS",
    "J714SENS", "J804SENS", "J773SENS", "J313SENS", "J316SENS"
  };
  g_table_count = 10;
  for (size_t i = 0; i < 9; i++) init_table(&g_tables[i], sens_ids[i], 3582u);
  init_table(&g_tables[9], "J813SMCG", 3582u);

  EFI_ACPI_SDT_PROTOCOL sdt = { MockGetAcpiTable };
  AuroraApplyPerformanceProfileAcpi(AURORA_PROFILE_PERFORMANCE, NULL, &sdt);

  for (size_t i = 0; i < 9; i++) {
    UINT16 psv = (UINT16)g_tables[i].Body[6] | ((UINT16)g_tables[i].Body[7] << 8);
    assert(psv == 3682u);
    UINT8 sum = 0;
    for (size_t b = 0; b < sizeof(g_tables[i]); b++) sum = (UINT8)(sum + ((const UINT8 *)&g_tables[i])[b]);
    assert(sum == 0);
  }
  /* Non-SENS SSDT must remain untouched */
  UINT16 non_sens_psv = (UINT16)g_tables[9].Body[6] | ((UINT16)g_tables[9].Body[7] << 8);
  assert(non_sens_psv == 3582u);

  /* 2. Verify AuroraFormatEspBoardMtpPath dynamic lowercase + sanitization */
  CHAR16 out[64];
  assert(AuroraFormatEspBoardMtpPath(out, ARRAY_SIZE(out), "J813", 5));
  assert(eq_ascii_u16(out, "\\EFI\\Aurora\\tpmtfw-j813.bin"));
  assert(AuroraFormatEspBoardMtpPath(out, ARRAY_SIZE(out), "J514s", 5));
  assert(eq_ascii_u16(out, "\\EFI\\Aurora\\tpmtfw-j514s.bin"));
  assert(AuroraFormatEspBoardMtpPath(out, ARRAY_SIZE(out), "J804", 4));
  assert(eq_ascii_u16(out, "\\EFI\\Aurora\\tpmtfw-j804.bin"));
  assert(AuroraFormatEspBoardMtpPath(out, ARRAY_SIZE(out), "J714s", 6));
  assert(eq_ascii_u16(out, "\\EFI\\Aurora\\tpmtfw-j714s.bin"));

  /* Fail closed on invalid / traversal / overlong / empty target-type AND clear OutPath[0] */
  const struct {
    const char *target;
    size_t len;
    size_t cap;
  } bad_cases[] = {
    { NULL, 4, ARRAY_SIZE(out) },
    { "", 1, ARRAY_SIZE(out) },
    { "../evil", 8, ARRAY_SIZE(out) },
    { "j813\\bad", 9, ARRAY_SIZE(out) },
    { "j813 bad", 9, ARRAY_SIZE(out) },
    { "abcdefghijklmnopqrstuvwxy", 26, ARRAY_SIZE(out) },
    { "J813", 5, 16 },
    { "J813", 5, 1 },
  };
  for (size_t i = 0; i < ARRAY_SIZE(bad_cases); i++) {
    out[0] = (CHAR16)'X';
    out[1] = (CHAR16)'Y';
    assert(!AuroraFormatEspBoardMtpPath(out, bad_cases[i].cap, bad_cases[i].target, bad_cases[i].len));
    assert(out[0] == 0);
  }
  assert(!AuroraFormatEspBoardMtpPath(NULL, ARRAY_SIZE(out), "J813", 5));
  out[0] = (CHAR16)'Z';
  assert(!AuroraFormatEspBoardMtpPath(out, 0, "J813", 5));
  assert(out[0] == (CHAR16)'Z');

  printf("{\"suite\":\"sens-and-mtp-path\",\"result\":\"passed\"}\n");
  return 0;
}
"""
        )
        with tempfile.TemporaryDirectory(prefix="mu-w2-sens-mtp-") as td:
            tdp = Path(td)
            src_c = tdp / "harness.c"
            src_c.write_text(harness, encoding="utf-8")
            exe = tdp / "sens_mtp"
            comp = subprocess.run(
                ["clang", "-std=c17", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                 "-fshort-wchar", "-fsanitize=address,undefined", str(src_c), "-o", str(exe)],
                text=True, capture_output=True,
            )
            self.assertEqual(comp.returncode, 0, comp.stderr)
            run = subprocess.run([str(exe)], text=True, capture_output=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(json.loads(run.stdout.strip())["result"], "passed")

            # Also verify AuroraMtpInput.c still compiles cleanly in AURORA_BIOS_HOST_TEST mode
            mtp_obj = tdp / "mtp_host.o"
            c_host = subprocess.run(
                ["clang", "-std=c17", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
                 "-Wno-unused-function", "-DAURORA_BIOS_HOST_TEST", "-c",
                 str(MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Application/AuroraBios/AuroraMtpInput.c"),
                 "-o", str(mtp_obj)],
                text=True, capture_output=True,
            )
            self.assertEqual(c_host.returncode, 0, f"AuroraMtpInput host compile failed:\n{c_host.stderr}")

    def test_3_ans_read_batching_and_rtkit_cold_recovery_e2e(self) -> None:
        ans_src = (MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AppleNANDStorageDxe/AppleNANDStorageDxe.c").read_text(encoding="utf-8")
        batch_fn = extract_c_function(ans_src, "AnsSupportsReadBatching")
        cold_fn = extract_c_function(ans_src, "AnsUseColdRtkitRecovery")
        i2a_fn = extract_c_function(ans_src, "AnsUseRtkitI2aEnable")
        self.assertIn("AnsSupportsReadBatching (Device->NvmeHw)", ans_src)
        self.assertIn("AnsUseColdRtkitRecovery (Device->NvmeHw)", ans_src)
        self.assertIn("AnsUseRtkitI2aEnable (Device->NvmeHw, Device->Asc.hw)", ans_src)
        # Ensure SILICON_PLATFORM no longer gates NTASI_ANS_READ_BATCH_MAX_BYTES or set_read_batch
        idx_bounce = ans_src.index("NTASI_ANS_READ_BATCH_MAX_BYTES")
        self.assertNotIn("SILICON_PLATFORM", ans_src[max(0, idx_bounce - 200) : idx_bounce + 120])
        idx_set = ans_src.index("ntasi_ans_block_set_read_batch")
        self.assertNotIn("SILICON_PLATFORM", ans_src[max(0, idx_set - 200) : idx_set + 120])

        harness = (
            r"""
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include "AppleAscCore.h"
#include "AppleNvmeCore.h"
#include "AppleRtkitRuntimeCore.h"
#define STATIC static
#define BOOLEAN bool
#define IN
#define CONST const
#define VOID void
#define TRUE true
#define FALSE false
"""
            + batch_fn
            + "\n"
            + cold_fn
            + "\n"
            + i2a_fn
            + r"""
typedef struct {
  uint32_t mbox_reads;
  uint32_t mbox_writes;
  uint32_t last_write_off;
  uint32_t last_write_val;
  uint32_t i2a_ctl_val;
} MOCK_ASC_STATE;

static uint32_t mock_cpu_r32(void *o, uint32_t off) { (void)o; (void)off; return 0; }
static void mock_cpu_w32(void *o, uint32_t off, uint32_t v) { (void)o; (void)off; (void)v; }
static uint32_t mock_mb_r32(void *o, uint32_t off) {
  MOCK_ASC_STATE *s = (MOCK_ASC_STATE *)o;
  s->mbox_reads++;
  if (off == NTASI_ASC_MBOX_I2A_CONTROL || off == NTASI_ASC_V8_MBOX_I2A_CONTROL) {
    return s->i2a_ctl_val;
  }
  return 0;
}
static void mock_mb_w32(void *o, uint32_t off, uint32_t v) {
  MOCK_ASC_STATE *s = (MOCK_ASC_STATE *)o;
  s->mbox_writes++;
  s->last_write_off = off;
  s->last_write_val = v;
  s->i2a_ctl_val = v;
}
static uint64_t mock_mb_r64(void *o, uint32_t off) { (void)o; (void)off; return 0; }
static void mock_mb_w64(void *o, uint32_t off, uint64_t v) { (void)o; (void)off; (void)v; }

int main(void) {
#if defined(APPLE_ANS_QEMU_TEST)
  assert(!AnsSupportsReadBatching(&ntasi_ans_hw_t8103));
  assert(!AnsUseColdRtkitRecovery(&ntasi_ans_hw_t8103));
  assert(!AnsUseRtkitI2aEnable(&ntasi_ans_hw_t8103, &ntasi_asc_hw_v4));
#else
  assert(!AnsSupportsReadBatching(NULL));
  assert(!AnsSupportsReadBatching(&ntasi_ans_hw_t8015));
  assert(!AnsUseColdRtkitRecovery(NULL));
  assert(!AnsUseColdRtkitRecovery(&ntasi_ans_hw_t8015));
  assert(!AnsUseRtkitI2aEnable(&ntasi_ans_hw_t8015, &ntasi_asc_hw_t8015));
  assert(!AnsUseRtkitI2aEnable(&ntasi_ans_hw_t8142, NULL));

  /* All Apple Silicon linear-NVMMU profiles (incl. T6050 -> t8142) enable read batching & cold recovery */
  const struct ntasi_ans_hw *linear[] = {
    &ntasi_ans_hw_t8103, &ntasi_ans_hw_t603x, &ntasi_ans_hw_t604x,
    &ntasi_ans_hw_t8142, &ntasi_ans_hw_t8152
  };
  for (size_t i = 0; i < sizeof(linear) / sizeof(linear[0]); i++) {
    assert(AnsSupportsReadBatching(linear[i]));
    assert(AnsUseColdRtkitRecovery(linear[i]));
  }

  /* ASCWrap-v4 (T8103/T603x/T604x/T8142/T6050): enable_i2a is TRUE */
  assert(AnsUseRtkitI2aEnable(&ntasi_ans_hw_t8103, &ntasi_asc_hw_v4));
  assert(AnsUseRtkitI2aEnable(&ntasi_ans_hw_t603x, &ntasi_asc_hw_v4));
  assert(AnsUseRtkitI2aEnable(&ntasi_ans_hw_t604x, &ntasi_asc_hw_v4));
  assert(AnsUseRtkitI2aEnable(&ntasi_ans_hw_t8142, &ntasi_asc_hw_v4));

  /* ASCWrap-v8 (T8152, paired_128bit): enable_i2a MUST be FALSE to avoid RX FIFO +0x004 hazard */
  assert(!AnsUseRtkitI2aEnable(&ntasi_ans_hw_t8152, &ntasi_asc_hw_v8));
  assert(!AnsUseRtkitI2aEnable(&ntasi_ans_hw_t8142, &ntasi_asc_hw_v8));
#endif

  /* Direct defensive guard in ntasi_asc_i2a_enable() for ASCWrap-v8 vs v4 (all build modes) */
  struct ntasi_asc_ops ops = {
    .cpu_read32 = mock_cpu_r32,
    .cpu_write32 = mock_cpu_w32,
    .mailbox_read32 = mock_mb_r32,
    .mailbox_write32 = mock_mb_w32,
    .mailbox_read64 = mock_mb_r64,
    .mailbox_write64 = mock_mb_w64,
  };
  MOCK_ASC_STATE st = {0};
  struct ntasi_asc_transport asc;

  assert(ntasi_asc_init_variant(&asc, &ops, &ntasi_asc_hw_v8, &st, 16) == NTASI_ASC_OK);
  assert(!ntasi_asc_i2a_enable(&asc));
  assert(st.mbox_reads == 0 && st.mbox_writes == 0);

  /* Even if a caller forcefully sets runtime.enable_i2a = true on v8, runtime_boot must not touch +0x004 */
  struct ntasi_rtkit_runtime rt;
  struct ntasi_rtkit_runtime_ops rtops = {0};
  assert(ntasi_rtkit_runtime_init(&rt, &asc, &rtops, NULL, 2) == NTASI_RTKIT_RUNTIME_OK);
  st.i2a_ctl_val = NTASI_ASC_MBOX_CONTROL_EMPTY;
  rt.boot_mode = NTASI_RTKIT_BOOT_MODE_COLD;
  rt.enable_i2a = true;
  (void)ntasi_rtkit_runtime_boot(&rt);
  assert(!rt.i2a_enabled);
  assert(st.mbox_writes == 0);

  /* On ASCWrap-v4 (T8142/T604x/T6050), ntasi_asc_i2a_enable() sets BIT0 at 0x114 */
  st = (MOCK_ASC_STATE){0};
  assert(ntasi_asc_init_variant(&asc, &ops, &ntasi_asc_hw_v4, &st, 16) == NTASI_ASC_OK);
  assert(ntasi_asc_i2a_enable(&asc));
  assert(st.mbox_writes == 1);
  assert(st.last_write_off == NTASI_ASC_MBOX_I2A_CONTROL);
  assert((st.last_write_val & NTASI_ASC_MBOX_CONTROL_ENABLE) != 0);
  printf("{\"suite\":\"ans-runtime-batching\",\"result\":\"passed\"}\n");
  return 0;
}
"""
        )
        shared_dir = MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AppleNANDStorageDxe/Shared"
        with tempfile.TemporaryDirectory(prefix="mu-w2-ans-") as td:
            tdp = Path(td)
            src_c = tdp / "ans_test.c"
            src_c.write_text(harness, encoding="utf-8")
            for extra_flags in (
                ["-DSILICON_PLATFORM=6050"],
                ["-DSILICON_PLATFORM=8142"],
                ["-DSILICON_PLATFORM=8152"],
                [],
                ["-DAPPLE_ANS_QEMU_TEST"],
            ):
                exe = tdp / ("ans_" + ("_".join(extra_flags) or "none").replace("-", "").replace("=", "_"))
                comp = subprocess.run(
                    ["clang", "-std=c11", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                     "-fsanitize=address,undefined", f"-I{shared_dir}",
                     *extra_flags, str(src_c),
                     str(shared_dir / "AppleAscCore.c"),
                     str(shared_dir / "AppleRtkitCore.c"),
                     str(shared_dir / "AppleRtkitRuntimeCore.c"),
                     str(shared_dir / "AppleNvmeCore.c"),
                     "-o", str(exe)],
                    text=True, capture_output=True,
                )
                self.assertEqual(comp.returncode, 0, f"ANS compile failed ({extra_flags}):\n{comp.stderr}")
                run = subprocess.run([str(exe)], text=True, capture_output=True)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(json.loads(run.stdout.strip())["result"], "passed")

    def test_4_dart_gen3_and_unknown_fail_closed_e2e(self) -> None:
        dart_c = MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AppleDartIoMmuDxe/AppleDartIoMmuDxe.c"
        with tempfile.TemporaryDirectory(prefix="mu-w2-dart-") as td:
            tdp = Path(td)
            inc = tdp / "include"
            inc.mkdir()
            (tdp / "dart_host.h").write_text(DART_HOST_H, encoding="utf-8")
            for hdr in (
                "Base.h", "PiDxe.h", "Uefi.h", "Library/BaseLib.h", "Library/BaseMemoryLib.h",
                "Library/CacheMaintenanceLib.h", "Library/DebugLib.h", "Library/IoLib.h",
                "Library/MemoryAllocationLib.h", "Library/UefiBootServicesTableLib.h",
                "Library/UefiLib.h", "Library/ArmLib.h", "Library/PrintLib.h",
                "Library/PcdLib.h", "Library/DxeServicesLib.h", "Library/TimerLib.h",
                "Library/ConvenienceMacros.h", "Protocol/IoMmu.h",
            ):
                p = inc / hdr
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('#include "dart_host.h"\n', encoding="utf-8")
            host_c = tdp / "host.c"
            host_c.write_text(DART_HOST_C, encoding="utf-8")
            exe = tdp / "dart_e2e"
            comp = subprocess.run(
                ["clang", "-std=c17", "-O1", "-g", "-Wall", "-Wextra",
                 "-Wno-unused-parameter", "-Wno-unused-variable", "-Wno-unused-function",
                 "-fsanitize=address,undefined",
                 f"-I{inc}", f"-I{tdp}",
                 f"-I{MU_ROOT / 'Silicon/Apple/AppleSiliconPkg/Include'}",
                 "-include", str(tdp / "dart_host.h"),
                 str(dart_c), str(host_c), "-o", str(exe)],
                text=True, capture_output=True,
            )
            self.assertEqual(comp.returncode, 0, f"DART compile failed:\n{comp.stderr}")
            run = subprocess.run([str(exe)], text=True, capture_output=True)
            self.assertEqual(run.returncode, 0, f"DART run failed:\n{run.stderr}")
            self.assertEqual(json.loads(run.stdout.strip())["result"], "passed")

    def test_5_all_15_socs_madt_pmu23_gtdt_el2_28_and_add_soc_e2e(self) -> None:
        # Tools/add-soc.py syntax & template verification
        subprocess.run(["python3", "-m", "py_compile", str(MU_ROOT / "Tools/add-soc.py")], check=True)
        add_soc = (MU_ROOT / "Tools/add-soc.py").read_text(encoding="utf-8")
        self.assertIn("#define {p}_PMU_IRQ 23", add_soc)
        self.assertNotIn("PMU_IRQ_UNKNOWN 0", add_soc)
        self.assertIn("PcdArmArchTimerHypIntrNum|26", add_soc)
        self.assertIn("#define {p}_GTDT_NONSECURE_EL2_GSIV 26", add_soc)
        self.assertIn("#define {p}_GTDT_VIRTUAL_EL2_GSIV   28", add_soc)

        # Verify T8142 & T6050 topology headers match DSC HypIntrNum = 26
        t8142_top = (MU_ROOT / "Silicon/Apple/T8142FamilyPkg/AcpiTables/T8142J813Topology.h").read_text(encoding="utf-8")
        self.assertRegex(t8142_top, r"#define\s+T8142_J813_GTDT_NONSECURE_EL2_GSIV\s+26\b")
        self.assertRegex(t8142_top, r"#define\s+T8142_J813_GTDT_VIRTUAL_EL2_GSIV\s+28\b")
        t6050_top = (MU_ROOT / "Silicon/Apple/T6050FamilyPkg/AcpiTables/T6050Topology.h").read_text(encoding="utf-8")
        self.assertRegex(t6050_top, r"#define\s+T6050_GTDT_NONSECURE_EL2_GSIV\s+26\b")
        self.assertRegex(t6050_top, r"#define\s+T6050_GTDT_VIRTUAL_EL2_GSIV\s+28\b")

        with tempfile.TemporaryDirectory(prefix="mu-w2-madt-gtdt-") as td:
            tdp = Path(td)
            inc = tdp / "inc"
            inc.mkdir()
            (inc / "acpi_stub_common.h").write_text(
                r"""
#ifndef ACPI_STUB_COMMON_H_
#define ACPI_STUB_COMMON_H_
#include <stdint.h>
#include <stddef.h>
typedef uint8_t UINT8; typedef uint16_t UINT16; typedef uint32_t UINT32; typedef uint64_t UINT64;
typedef void VOID;
#define CONST const
#define STATIC static
#define STATIC_ASSERT _Static_assert
#define EFI_ACPI_RESERVED_WORD 0
#define EFI_ACPI_RESERVED_DWORD 0
#define EFI_ACPI_6_3_GIC_ENABLED 1
#define EFI_ACPI_6_0_GIC_V3      3
#define EFI_ACPI_6_3_GIC_MSI_FRAME 0x0D
#define EFI_ACPI_6_3_SPI_COUNT_BASE_SELECT 1
#define EFI_ACPI_6_3_MULTIPLE_APIC_DESCRIPTION_TABLE_SIGNATURE 0x43495041U
#define EFI_ACPI_6_3_MULTIPLE_APIC_DESCRIPTION_TABLE_REVISION 5
#define EFI_ACPI_6_4_GICR 0x0E
#define EFI_ACPI_6_4_GIC_ITS 0x0F
#define EFI_ACPI_6_4_GTDT_TIMER_FLAG_TIMER_INTERRUPT_MODE 1
#define EFI_ACPI_6_4_GTDT_TIMER_FLAG_TIMER_INTERRUPT_POLARITY 2
#define EFI_ACPI_6_4_GTDT_TIMER_FLAG_ALWAYS_ON_CAPABILITY 4
#define EFI_ACPI_6_4_GENERIC_TIMER_DESCRIPTION_TABLE_SIGNATURE 0x54445447U
#define EFI_ACPI_6_4_GENERIC_TIMER_DESCRIPTION_TABLE_REVISION 3
#define PcdGicDistributorBase   0xF00000000ULL
#define PcdGicRedistributorsBase 0xF10000000ULL
#ifndef HOST_CORE_COUNT
#define HOST_CORE_COUNT         16U
#endif
#define PcdCoreCount            HOST_CORE_COUNT
#define PcdArmArchTimerSecIntrNum  19U
#define PcdArmArchTimerIntrNum     17U
#define PcdArmArchTimerVirtIntrNum 18U
#define PcdArmArchTimerHypIntrNum  26U
#define FixedPcdGet32(x) ((UINT32)(x))
#define FixedPcdGet64(x) ((UINT64)(x))
#define GET_MPIDR(a3,a2,a1,a0) (((uint64_t)(a3)<<32)|((uint64_t)(a2)<<16)|((uint64_t)(a1)<<8)|(uint64_t)(a0))
#define __ACPI_HEADER(s,t,r) { (s), sizeof(t), (r), 0, {0}, 0, 0, 0, 0 }
#pragma pack(1)
typedef struct { uint32_t s,l; uint8_t r,c,o[6]; uint64_t tid; uint32_t orv,ci,cr; } EFI_ACPI_DESCRIPTION_HEADER;
typedef struct { EFI_ACPI_DESCRIPTION_HEADER h; uint32_t a,f; } EFI_ACPI_6_3_MULTIPLE_APIC_DESCRIPTION_TABLE_HEADER;
typedef struct { uint32_t GicId, AcpiCpuUid; uint64_t Mpidr; uint32_t Flags, PmuIrq; uint64_t a,b,c; uint32_t GsivId; uint64_t GicRBase; uint8_t Efficiency; uint16_t SpeOvflIrq; } EFI_ACPI_6_3_GIC_STRUCTURE;
typedef struct { uint32_t id; uint64_t base; uint32_t sv, ver; } EFI_ACPI_6_0_GIC_DISTRIBUTOR_STRUCTURE;
typedef struct { uint8_t t,l; uint16_t r; uint64_t base; uint32_t len; } EFI_ACPI_6_4_GICR_STRUCTURE;
typedef struct { uint8_t t,l; uint16_t r; uint32_t id; uint64_t base; uint32_t res2; } EFI_ACPI_6_4_GIC_ITS_STRUCTURE;
typedef struct { uint8_t t,l; uint16_t r; uint32_t id; uint64_t base; uint32_t fl; uint16_t cnt, sb; } EFI_ACPI_6_3_GIC_MSI_FRAME_STRUCTURE;
typedef struct {
  EFI_ACPI_DESCRIPTION_HEADER Header;
  uint64_t CntControlBasePhysicalAddress;
  uint32_t Reserved;
  uint32_t SecurePL1TimerGSIV; uint32_t SecurePL1TimerFlags;
  uint32_t NonSecurePL1TimerGSIV; uint32_t NonSecurePL1TimerFlags;
  uint32_t VirtualTimerGSIV; uint32_t VirtualTimerFlags;
  uint32_t NonSecurePL2TimerGSIV; uint32_t NonSecurePL2TimerFlags;
  uint64_t CntReadBasePhysicalAddress;
  uint32_t PlatformTimerCount; uint32_t PlatformTimerOffset;
  uint32_t VirtualPL2TimerGSIV; uint32_t VirtualPL2TimerFlags;
} EFI_ACPI_6_4_GENERIC_TIMER_DESCRIPTION_TABLE;
#pragma pack()
#define EFI_ACPI_6_3_GICC_STRUCTURE_INIT(a,b,c,d,e,f,g,h,i,j,k,l) { a,b,c,d,e,f,g,h,i,j,k,l }
#define EFI_ACPI_6_0_GIC_DISTRIBUTOR_INIT(a,b,c,d) { a,b,c,d }
#define EFI_ACPI_6_3_GIC_DISTRIBUTOR_STRUCTURE EFI_ACPI_6_0_GIC_DISTRIBUTOR_STRUCTURE
#define EFI_ACPI_6_3_GIC_DISTRIBUTOR_INIT EFI_ACPI_6_0_GIC_DISTRIBUTOR_INIT
#endif
""",
                encoding="utf-8",
            )
            for h in (
                "Library/AcpiLib.h", "Library/ArmLib.h", "Library/PcdLib.h",
                "IndustryStandard/Acpi63.h", "IndustryStandard/Acpi64.h", "Acpi/AcpiHeader.h",
            ):
                p = inc / h
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('#include "acpi_stub_common.h"\n', encoding="utf-8")

            madt_files = sorted(MU_ROOT.glob("Silicon/Apple/*FamilyPkg/AcpiTables/MADT_Static.aslc"))
            self.assertEqual(len(madt_files), 15)
            for f in madt_files:
                soc = f.parent.parent.name
                with self.subTest(madt_soc=soc):
                    driver = tdp / f"madt_{soc}.c"
                    driver.write_text(
                        f'#include <assert.h>\n#include "{f}"\n'
                        f'int main(void) {{\n'
                        f'  size_t n = sizeof(Madt.GicInterfaces) / sizeof(Madt.GicInterfaces[0]);\n'
                        f'  assert(n > 0);\n'
                        f'  for (size_t i = 0; i < n; i++) assert(Madt.GicInterfaces[i].PmuIrq == 23U);\n'
                        f'  return 0;\n}}\n',
                        encoding="utf-8",
                    )
                    dsc_inc = MU_ROOT / f"Silicon/Apple/{soc}/{soc}.dsc.inc"
                    m_core = re.search(r"PcdCoreCount\s*\|\s*(\d+)", dsc_inc.read_text(encoding="utf-8"))
                    core_count = int(m_core.group(1)) if m_core else 16
                    exe = tdp / f"madt_{soc}"
                    comp = subprocess.run(
                        ["clang", "-std=c11", "-Wall", "-Wextra",
                         f"-DHOST_CORE_COUNT={core_count}U",
                         f"-I{inc}", f"-I{f.parent}",
                         f"-I{MU_ROOT / 'Silicon/Apple/AppleSiliconPkg/Include'}",
                         str(driver), "-o", str(exe)],
                        text=True, capture_output=True,
                    )
                    self.assertEqual(comp.returncode, 0, f"{soc} MADT compile failed:\n{comp.stderr}")
                    run = subprocess.run([str(exe)], text=True, capture_output=True)
                    self.assertEqual(run.returncode, 0, f"{soc} MADT PMU_IRQ check failed:\n{run.stderr}")

            gtdt_files = sorted(MU_ROOT.glob("Silicon/Apple/*FamilyPkg/AcpiTables/GTDT.aslc"))
            self.assertEqual(len(gtdt_files), 15)
            for f in gtdt_files:
                soc = f.parent.parent.name
                with self.subTest(gtdt_soc=soc):
                    driver = tdp / f"gtdt_{soc}.c"
                    driver.write_text(
                        f'#include <assert.h>\n#include "{f}"\n'
                        f'int main(void) {{\n'
                        f'  assert(Gtdt.Gtdt.VirtualPL2TimerGSIV == 28U);\n'
                        f'  assert(Gtdt.Gtdt.VirtualPL2TimerFlags == GTDT_GTIMER_FLAGS);\n'
                        f'  return 0;\n}}\n',
                        encoding="utf-8",
                    )
                    exe = tdp / f"gtdt_{soc}"
                    comp = subprocess.run(
                        ["clang", "-std=c11", "-Wall", "-Wextra",
                         f"-I{inc}", f"-I{f.parent}",
                         f"-I{MU_ROOT / 'Silicon/Apple/AppleSiliconPkg/Include'}",
                         str(driver), "-o", str(exe)],
                        text=True, capture_output=True,
                    )
                    self.assertEqual(comp.returncode, 0, f"{soc} GTDT compile failed:\n{comp.stderr}")
                    run = subprocess.run([str(exe)], text=True, capture_output=True)
                    self.assertEqual(run.returncode, 0, f"{soc} GTDT EL2-28 check failed:\n{run.stderr}")

    def test_6_macmini2026_j873_4tier_unification_and_smcg_e2e(self) -> None:
        iasl = find_tool("iasl")
        if iasl is None:
            self.skipTest("iasl is not installed")

        retired = [
            "Platform/MacMini2026Pkg/Drivers/J873AcpiDxe",
            "Platform/MacMini2026Pkg/Applications/J873BootProbe",
            "Platform/MacMini2026Pkg/DXEApriori.fdf.inc",
            "Platform/MacMini2026Pkg/AcpiTables/J873AcpiTables.inf",
            "Platform/MacMini2026Pkg/AcpiTables/FADT.aslc",
            "Platform/MacMini2026Pkg/AcpiTables/GTDT.aslc",
            "Platform/MacMini2026Pkg/AcpiTables/MADT.aslc",
        ]
        for rel in retired:
            self.assertFalse((MU_ROOT / rel).exists(), f"Retired J873 path still exists: {rel}")

        dsc = (MU_ROOT / "Platform/MacMini2026Pkg/MacMini2026.dsc").read_text(encoding="utf-8")
        for must_have in (
            "!include ApplePlatformDefaults.pre.dsc.inc",
            "!include MacMiniFamilyPkg/MacMiniFamilyPkg.dsc.inc",
            "!include T8152FamilyPkg/T8152FamilyPkg.dsc.inc",
            "!include ApplePlatformDefaults.post.dsc.inc",
            "MacMini2026Pkg/AcpiTables/DeviceAcpiTables.inf",
            "-DNTASI_ENABLE_BATTERY_PUBLICATION=0",
            "PcdConsoleScaleDivisor|0",
            "PcdAppleConnectUsbKeyboardConsole|FALSE",
        ):
            self.assertIn(must_have, dsc, f"MacMini2026.dsc missing {must_have}")
        for forbidden in (
            "J873_WINDOWS",
            "NTASI_J813_PMCCNTR_EMULATION",
            "J873AcpiDxe",
            "J873BootProbe",
            "DEFINE NTASI_ENABLE_BATTERY_PUBLICATION",
        ):
            self.assertNotIn(forbidden, dsc, f"MacMini2026.dsc still contains {forbidden}")

        fdf = (MU_ROOT / "Platform/MacMini2026Pkg/MacMini2026.fdf").read_text(encoding="utf-8")
        for must_have in (
            "!include AppleSiliconPkg/AppleSiliconFvMainAttrs.fdf.inc",
            "!include AppleSiliconPkg/AppleSiliconFvMain.fdf.inc",
            "!include AppleSiliconPkg/AppleSiliconFvMainTail.fdf.inc",
            "!include AppleSiliconPkg/AppleSiliconFvMainCompact.fdf.inc",
            "DEFINE PLATFORM_BOARD_PKG = MacMini2026Pkg",
            "DEFINE PLATFORM_FAMILY_PKG = MacMiniFamilyPkg",
            "DEFINE PLATFORM_SOC_PKG = T8152FamilyPkg",
        ):
            self.assertIn(must_have, fdf, f"MacMini2026.fdf missing {must_have}")

        with tempfile.TemporaryDirectory(prefix="mu-w2-j873-") as td:
            tdp = Path(td)
            # Compile & disassemble DSDT.asl and SMCG.asl
            for asl_name in ("DSDT.asl", "SMCG.asl"):
                src = MU_ROOT / "Platform/MacMini2026Pkg/AcpiTables" / asl_name
                pp = subprocess.run(
                    ["clang", "-E", "-x", "c", "-P",
                     f"-I{MU_ROOT / 'Silicon/Apple/AppleSiliconPkg/Include'}", str(src)],
                    check=True, text=True, capture_output=True,
                )
                prep = tdp / asl_name
                prep.write_text(pp.stdout, encoding="utf-8")
                prefix = tdp / src.stem
                comp = subprocess.run(
                    [iasl, "-vw", "6035", "-p", str(prefix), str(prep)],
                    text=True, capture_output=True,
                )
                combined = comp.stdout + comp.stderr
                self.assertEqual(comp.returncode, 0, f"iasl failed for {asl_name}:\n{combined}")
                self.assertNotRegex(combined, r"0 Errors,\s*[1-9]\d*\s*Warnings", combined)
                aml = prefix.with_suffix(".aml").read_bytes()
                self.assertEqual(sum(aml) & 0xFF, 0)
                dis_prefix = tdp / f"{src.stem}_dis"
                subprocess.run([iasl, "-d", "-p", str(dis_prefix), str(prefix.with_suffix(".aml"))],
                               check=True, text=True, capture_output=True)
                dsl = dis_prefix.with_suffix(".dsl").read_text(encoding="utf-8")
                self.assertNotIn("NTAS2032", dsl)
                if asl_name == "SMCG.asl":
                    self.assertIn("Device (SMCG)", dsl)
                    self.assertIn('Name (_HID, "NTAS0052")', dsl)
                    for addr in (0x30C600000, 0x30DE00000, 0x30C710000):
                        self.assertIn(addr.to_bytes(8, "little"), aml, f"missing 0x{addr:x} in SMCG.aml")
                else:
                    self.assertIn("Device (PWRB)", dsl)
                    self.assertIn("Device (XHC1)", dsl)
                    self.assertIn("Device (XHC3)", dsl)
                    self.assertIn("Device (COM0)", dsl)
                    self.assertNotIn("Device (ANS0)", dsl)
                    self.assertNotIn("Device (SMC0)", dsl)

            # Verify Tools/check-acpi-storage-files.py on MacMini2026's 3-tier ACPI GUIDs
            def file_guid(inf_path: Path) -> str:
                m = re.search(r"^\s*FILE_GUID\s*=\s*([0-9a-fA-F-]+)", inf_path.read_text(encoding="utf-8"), re.M)
                assert m is not None, inf_path
                return m.group(1)

            fv_txt = tdp / "FVMAIN.Fv.txt"
            guids = [
                file_guid(MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AcpiPlatformDxe.inf"),
                file_guid(MU_ROOT / "Platform/MacMini2026Pkg/AcpiTables/DeviceAcpiTables.inf"),
                file_guid(MU_ROOT / "Platform/MacMiniFamilyPkg/AcpiTables/DeviceFamilyAcpiTables.inf"),
                file_guid(MU_ROOT / "Silicon/Apple/T8152FamilyPkg/AcpiTables/CPUAcpiTables.inf"),
            ]
            fv_txt.write_text("\n".join(f"0x{i * 0x1000:08x} {g}" for i, g in enumerate(guids)) + "\n", encoding="utf-8")
            chk = subprocess.run(
                ["python3", str(MU_ROOT / "Tools/check-acpi-storage-files.py"), "--fv-listing", str(fv_txt)],
                text=True, capture_output=True,
            )
            self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)
            self.assertIn("board, SoC and family tables present", chk.stdout)


def write_receipt(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Wave2UnificationE2ETests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    files = [
        "Silicon/Apple/AppleSiliconPkg/Include/Library/AppleMemoryInitPeiCommon.c.inc",
        "Silicon/Apple/T8152FamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.c",
        "Silicon/Apple/AppleSiliconPkg/Library/DeviceBootManagerLib/DeviceBootManagerLib.c",
        "Silicon/Apple/AppleSiliconPkg/Application/AuroraBios/AuroraMtpInput.c",
        "Silicon/Apple/AppleSiliconPkg/Drivers/AppleNANDStorageDxe/AppleNANDStorageDxe.c",
        "Silicon/Apple/AppleSiliconPkg/Drivers/AppleNANDStorageDxe/Shared/AppleAscCore.c",
        "Silicon/Apple/AppleSiliconPkg/Drivers/AppleDartIoMmuDxe/AppleDartIoMmuDxe.c",
        "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AuraMediaPublisher.c",
        "Silicon/Apple/AppleSiliconPkg/Include/Acpi/AppleGtdtTable.h",
        "Platform/MacMini2026Pkg/MacMini2026.dsc",
        "Platform/MacMini2026Pkg/MacMini2026.fdf",
        "Platform/MacMini2026Pkg/AcpiTables/DSDT.asl",
        "Platform/MacMini2026Pkg/AcpiTables/SMCG.asl",
        "Tests/test_wave2_unification_e2e.py",
    ]
    receipt = {
        "schema": "mu.wave2-unification.e2e.v1",
        "result": "passed" if result.wasSuccessful() else "failed",
        "tests_run": result.testsRun,
        "failures": len(result.failures),
        "errors": len(result.errors),
        "source_sha256": {
            f: hashlib.sha256((MU_ROOT / f).read_bytes()).hexdigest()
            for f in files
            if (MU_ROOT / f).is_file()
        },
    }
    (out_dir / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    if not result.wasSuccessful():
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, help="Write verifiable JSON receipt to directory")
    args, remaining = parser.parse_known_args()
    if args.output:
        write_receipt(args.output)
    else:
        unittest.main(argv=[__file__, *remaining])
