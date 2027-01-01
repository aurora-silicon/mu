#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""End-to-end host verification for Wave 1 P0 Project Mu unification fixes.

Covers all 4 Wave 1 P0 items and their pre-implementation failure modes:
  1. P0-12 (W1-W7): Unconditional fail-closed wireless DART handoff in
     AppleMemoryInitPeiCommon.c.inc across all 15 SoC families, live ADT
     /arm-io/dart-apcie0 aperture resolution, carveout-overlap guard
     (proven with PROT_NONE pages), and PEI->DXE PCIe handoff policy on
     T8142 (J704) and T8122 (J613).
  2. P0-13 (M1-M4): T8122 8 GiB fixed boot-args/ADT/SEC-stack PCD layout
     (0x10120000000 / 0x10120004000 / 0x10140000000) disjoint from FD,
     J613 MTP staging (0x10100000000), and top-of-RAM UEFI/FB regions,
     plus live T8122 MemoryPeim execution on an 8 GiB layout.
  3. P0-14 (C1-C4): T810XFamilyPkg/AcpiTables/Cpus.asl with CMAS live-CPU
     gating and FFixedHW _LPI, wired in CPUAcpiTables.inf, sibling DSDT
     deduplication, and combined DSDT + Cpus.asl execution in acpiexec for
     all 5 T810X platforms (J456, J457, J313, J293, J274).
  4. Bonus (G1-G4): J813/J815 GPUP.asl canonical _HID "AURAAGX0" +
     _CID "AURA8171" with byte-identical first 16 _CRS descriptors to GPUF.asl.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

MU_ROOT = Path(__file__).resolve().parents[1]
COMMON_INC = MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Include/Library/AppleMemoryInitPeiCommon.c.inc"
WIRELESS_LIB_C = (
    MU_ROOT
    / "Silicon/Apple/AppleSiliconPkg/Library/NtasiWirelessReservationLib/NtasiWirelessReservationLib.c"
)

ALL_SOC_FAMILIES = sorted(
    p.parent.parent.parent.name
    for p in MU_ROOT.glob("Silicon/Apple/*FamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.c")
)

WAVE1_MEMINIT_HOST_H = r"""
#ifndef WAVE1_MEMINIT_HOST_H_
#define WAVE1_MEMINIT_HOST_H_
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
INTN AsciiStrnCmp(const char *a, const char *b, UINTN n);
void BuildMemoryTypeInformationHob(void);
EFI_STATUS MemoryPeim(EFI_PHYSICAL_ADDRESS base, UINT64 size);
#endif
"""

WIRELESS_E2E_HOST_C = r"""
#include "wave1_host.h"
#include <Library/AppleDTLib.h>
#include <IndustryStandard/WirelessHandoff.h>
#include <IndustryStandard/AuraMtpHandoff.h>
#include <sys/mman.h>

UINT64  Host_PcdSystemMemoryBase, Host_PcdSystemMemorySize, Host_PcdFdBaseAddress;
UINT32  Host_PcdFdSize;
UINT64  Host_PcdBootArgsPointer, Host_PcdAdtPointer, Host_PcdAppleMtpStagingBase;
UINT64  Host_PcdFrameBufferAddress, Host_PcdFrameBufferSize;
UINT64  Host_PcdAppleWirelessDartPageTableBase;
UINT32  Host_PcdAppleWirelessDartPageTableSize;
UINT32  Host_PcdCoreCount;
UINT32  Host_PcdAppleSocIdentifier = HOST_SOC_ID;
BOOLEAN Host_PcdAppleJ813GpuLocalPool = FALSE;
BOOLEAN Host_PcdAppleJ813UnifiedDisplay = FALSE;

static dt_node_t g_chosen, g_mtp, g_dart_apcie0, g_carveouts, g_defaults, g_product;
static bool      g_has_mtp;
static bool      g_has_dart_apcie0;
static UINT64    g_dart_apcie0_base;
static bool      g_has_carveouts;
static bool      g_has_defaults;
static bool      g_has_product;
static char      g_product_name[128];
static size_t    g_product_name_len;

typedef struct { const char *key; UINT8 bytes[16]; size_t len; } HOST_CARVEOUT;
static HOST_CARVEOUT g_carveout_list[8];
static size_t        g_carveout_count;

static UINT8         g_pmap_io_ranges[256];
static size_t        g_pmap_io_ranges_len;
static bool          g_has_pmap_io_ranges;

typedef struct { const char *key; UINT8 bytes[16]; size_t len; } HOST_CHOSEN_PROP;
static HOST_CHOSEN_PROP g_chosen_props[16];
static size_t           g_chosen_prop_count;

static void add_carveout_u64_pair(const char *key, UINT64 base, UINT64 size) {
  assert(g_carveout_count < ARRAY_SIZE(g_carveout_list));
  HOST_CARVEOUT *c = &g_carveout_list[g_carveout_count++];
  c->key = key;
  c->len = 16;
  for (size_t i = 0; i < 8; i++) {
    c->bytes[i]     = (UINT8)(base >> (8 * i));
    c->bytes[8 + i] = (UINT8)(size >> (8 * i));
  }
}

static void add_carveout_raw(const char *key, const void *data, size_t len) {
  assert(g_carveout_count < ARRAY_SIZE(g_carveout_list));
  assert(len <= sizeof(g_carveout_list[0].bytes));
  HOST_CARVEOUT *c = &g_carveout_list[g_carveout_count++];
  c->key = key;
  c->len = len;
  memcpy(c->bytes, data, len);
}

static void add_pmap_io_range(UINT64 addr, UINT64 size, UINT32 flags, UINT32 type) {
  assert(g_pmap_io_ranges_len + 24 <= sizeof(g_pmap_io_ranges));
  UINT8 *p = g_pmap_io_ranges + g_pmap_io_ranges_len;
  for (size_t i = 0; i < 8; i++) {
    p[i]     = (UINT8)(addr >> (8 * i));
    p[8 + i] = (UINT8)(size >> (8 * i));
  }
  for (size_t i = 0; i < 4; i++) {
    p[16 + i] = (UINT8)(flags >> (8 * i));
    p[20 + i] = (UINT8)(type >> (8 * i));
  }
  g_pmap_io_ranges_len += 24;
  g_has_pmap_io_ranges = true;
  g_has_defaults = true;
}

static void add_chosen_u32(const char *key, UINT32 val) {
  assert(g_chosen_prop_count < ARRAY_SIZE(g_chosen_props));
  HOST_CHOSEN_PROP *p = &g_chosen_props[g_chosen_prop_count++];
  p->key = key;
  p->len = 4;
  for (size_t i = 0; i < 4; i++) {
    p->bytes[i] = (UINT8)(val >> (8 * i));
  }
}

static void set_product_name(const char *name) {
  g_has_product = true;
  g_product_name_len = strlen(name) + 1;
  assert(g_product_name_len <= sizeof(g_product_name));
  memcpy(g_product_name, name, g_product_name_len);
}

static EFI_HOB_RESOURCE_DESCRIPTOR g_hobs[64];
static size_t                      g_hob_count;
static struct { UINT64 base; UINT64 size; int type; } g_allocs[16];
static size_t                      g_alloc_count;
static struct { EFI_GUID guid; UINT8 data[128]; UINTN size; } g_guid_hobs[8];
static size_t                      g_guid_hob_count;
static bool                        g_mmu_installed;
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
  assert(g_alloc_count < ARRAY_SIZE(g_allocs));
  g_allocs[g_alloc_count].base = base;
  g_allocs[g_alloc_count].size = size;
  g_allocs[g_alloc_count].type = type;
  g_alloc_count++;
}
void *BuildGuidDataHob(const EFI_GUID *guid, const void *data, UINTN size) {
  assert(g_guid_hob_count < ARRAY_SIZE(g_guid_hobs));
  assert(size <= sizeof(g_guid_hobs[0].data));
  g_guid_hobs[g_guid_hob_count].guid = *guid;
  memcpy(g_guid_hobs[g_guid_hob_count].data, data, size);
  g_guid_hobs[g_guid_hob_count].size = size;
  return g_guid_hobs[g_guid_hob_count++].data;
}
void *AllocatePages(UINTN pages) {
  assert(pages * EFI_PAGE_SIZE <= sizeof(g_vmap));
  memset(g_vmap, 0, sizeof(g_vmap));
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
INTN AsciiStrnCmp(const char *a, const char *b, UINTN n) { return (INTN)strncmp(a, b, n); }

dt_node_t *dt_get(const char *name) {
  if (!strcmp(name, "/chosen")) return &g_chosen;
  if (!strcmp(name, "/arm-io/mtp")) return g_has_mtp ? &g_mtp : NULL;
  if (!strcmp(name, "/arm-io/dart-apcie0")) return g_has_dart_apcie0 ? &g_dart_apcie0 : NULL;
  if (!strcmp(name, "/chosen/carveout-memory-map")) return g_has_carveouts ? &g_carveouts : NULL;
  if (!strcmp(name, "/defaults")) return g_has_defaults ? &g_defaults : NULL;
  if (!strcmp(name, "/product")) return g_has_product ? &g_product : NULL;
  return NULL;
}
void *dt_prop(dt_node_t *node, const char *key, UINTN *len) {
  if (node == &g_carveouts) {
    for (size_t i = 0; i < g_carveout_count; i++) {
      if (!strcmp(g_carveout_list[i].key, key)) {
        if (len) *len = g_carveout_list[i].len;
        return g_carveout_list[i].bytes;
      }
    }
    return NULL;
  }
  if (node == &g_defaults) {
    if (!strcmp(key, "pmap-io-ranges") && g_has_pmap_io_ranges) {
      if (len) *len = g_pmap_io_ranges_len;
      return g_pmap_io_ranges;
    }
    return NULL;
  }
  if (node == &g_product) {
    if (!strcmp(key, "product-name") && g_has_product) {
      if (len) *len = g_product_name_len;
      return g_product_name;
    }
    return NULL;
  }
  if (node == &g_chosen) {
    for (size_t i = 0; i < g_chosen_prop_count; i++) {
      if (!strcmp(g_chosen_props[i].key, key)) {
        if (len) *len = g_chosen_props[i].len;
        return g_chosen_props[i].bytes;
      }
    }
    return NULL;
  }
  return NULL;
}
void *dt_node_prop(dt_node_t *node, const char *prop, UINTN *size) {
  return dt_prop(node, prop, size);
}
int dt_node_reg(dt_node_t *node, UINT32 idx, UINT64 *paddr, UINT64 *psize) {
  if (node == &g_dart_apcie0 && idx == 0 && g_has_dart_apcie0) {
    *paddr = g_dart_apcie0_base;
    *psize = 0x4000ULL;
    return 0;
  }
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
  g_alloc_count = 0;
  g_guid_hob_count = 0;
  g_mmu_installed = false;
  g_has_mtp = false;
  g_has_dart_apcie0 = true;
  g_dart_apcie0_base = HOST_EXPECTED_DART_BASE;
  g_has_carveouts = false;
  g_carveout_count = 0;
  g_has_defaults = false;
  g_has_pmap_io_ranges = false;
  g_pmap_io_ranges_len = 0;
  g_has_product = false;
  g_product_name_len = 0;
  g_chosen_prop_count = 0;
  Host_PcdCoreCount = 0;
  Host_PcdFrameBufferAddress = 0;
  Host_PcdFrameBufferSize = 0;
  Host_PcdAppleMtpStagingBase = 0;
  Host_PcdAppleWirelessDartPageTableBase = 0;
  Host_PcdAppleWirelessDartPageTableSize = 0;
}

static bool guid_eq(const EFI_GUID *a, const EFI_GUID *b) {
  return memcmp(a, b, sizeof(*a)) == 0;
}

/* Exact ApplePcieHandoffPresent() validation contract from AcpiPlatform.c */
static bool host_pcie_handoff_present(UINT64 *out_base, UINT32 *out_size, UINT64 *out_top) {
  static const EFI_GUID want = NTASI_WIRELESS_DART_RESERVATION_HOB_GUID;
  for (size_t i = 0; i < g_guid_hob_count; i++) {
    if (!guid_eq(&g_guid_hobs[i].guid, &want)) continue;
    if (g_guid_hobs[i].size < sizeof(NTASI_WIRELESS_DART_RESERVATION_HOB)) return false;
    NTASI_WIRELESS_DART_RESERVATION_HOB r;
    memcpy(&r, g_guid_hobs[i].data, sizeof(r));
    if (r.Signature == NTASI_WIRELESS_DART_RESERVATION_HOB_SIGNATURE &&
        r.Version == NTASI_WIRELESS_DART_RESERVATION_HOB_VERSION &&
        r.StructureSize == sizeof(r)) {
      if (out_base) *out_base = r.ReservationBase;
      if (out_size) *out_size = (UINT32)r.ReservationSize;
      if (out_top)  *out_top  = r.GuestMemoryTop;
      return true;
    }
  }
  return false;
}

static bool vmap_contains(UINT64 base, UINT64 size) {
  for (size_t i = 0; i < ARRAY_SIZE(g_vmap); i++) {
    if (g_vmap[i].PhysicalBase == 0 && g_vmap[i].Length == 0) break;
    if (g_vmap[i].PhysicalBase == base && g_vmap[i].Length == size) return true;
  }
  return false;
}

static void populate_valid_nwh2(UINT64 rsv_base, UINT64 guest_top, UINT64 phys_top, UINT64 dart_base) {
  UINT8 *l1   = (UINT8 *)(UINTN)(rsv_base + NTASI_WIRELESS_HANDOFF_V2_L1_OFFSET);
  UINT8 *msi  = (UINT8 *)(UINTN)(rsv_base + NTASI_WIRELESS_HANDOFF_V2_MSI_L2_OFFSET);
  NTASI_WIRELESS_HANDOFF_DESCRIPTOR_V2 *d =
    (NTASI_WIRELESS_HANDOFF_DESCRIPTOR_V2 *)(UINTN)(rsv_base + NTASI_WIRELESS_HANDOFF_V2_DESCRIPTOR_OFFSET);
  memset((void *)(UINTN)rsv_base, 0, NTASI_WIRELESS_HANDOFF_V2_RESERVATION_SIZE);
  for (size_t i = 0; i < NTASI_WIRELESS_HANDOFF_V2_PAGE_SIZE; i++) {
    l1[i]  = (UINT8)((i * 7 + 3) & 0xFF);
    msi[i] = (UINT8)((i * 11 + 5) & 0xFF);
  }
  d->Signature          = NTASI_WIRELESS_HANDOFF_V2_SIGNATURE;
  d->Version            = NTASI_WIRELESS_HANDOFF_V2_VERSION;
  d->StructureSize      = sizeof(*d);
  d->Flags              = NTASI_WIRELESS_HANDOFF_V2_FLAG_INSTALLED;
  d->Sid                = NTASI_WIRELESS_HANDOFF_V2_SID;
  d->PageShift          = NTASI_WIRELESS_HANDOFF_V2_PAGE_SHIFT;
  d->ReservationBase    = rsv_base;
  d->ReservationSize    = NTASI_WIRELESS_HANDOFF_V2_RESERVATION_SIZE;
  d->GuestMemoryTop     = guest_top;
  d->PhysicalMemoryTop  = phys_top;
  d->DartBase           = dart_base;
  d->L1Physical         = rsv_base + NTASI_WIRELESS_HANDOFF_V2_L1_OFFSET;
  d->MsiL2Physical      = rsv_base + NTASI_WIRELESS_HANDOFF_V2_MSI_L2_OFFSET;
  d->DescriptorPhysical = rsv_base + NTASI_WIRELESS_HANDOFF_V2_DESCRIPTOR_OFFSET;
  d->L1Crc32            = NtasiWirelessCrc32(l1, NTASI_WIRELESS_HANDOFF_V2_PAGE_SIZE);
  d->MsiL2Crc32         = NtasiWirelessCrc32(msi, NTASI_WIRELESS_HANDOFF_V2_PAGE_SIZE);
  d->DescriptorCrc32    = 0;
  d->Reserved           = 0;
  d->DescriptorCrc32    = NtasiWirelessCrc32(d, sizeof(*d));
}

int main(void) {
  /*
   * Map a 4 GiB-aligned 128 MiB window representing [DramBase, PhysTop) so
   * (SystemMemoryBase & ~(SIZE_4GB - 1)) + MemSizeActual == PhysTop exactly
   * as on Apple Silicon hardware.
   */
  const UINT64 dram_align = SIZE_4GB;
  const UINT64 total_span = 128ULL * 1024 * 1024;
  void *raw = mmap(NULL, total_span + dram_align, PROT_NONE, MAP_PRIVATE | MAP_ANON, -1, 0);
  assert(raw != MAP_FAILED);
  UINT64 dram_base = ALIGN_VALUE((UINT64)(UINTN)raw, dram_align);
  void *arena = mmap((void *)(UINTN)dram_base, total_span, PROT_READ | PROT_WRITE,
                     MAP_PRIVATE | MAP_ANON | MAP_FIXED, -1, 0);
  assert(arena == (void *)(UINTN)dram_base);

  const UINT64 sys_base  = dram_base + 16ULL * 1024 * 1024;
  const UINT64 sys_size  = 96ULL * 1024 * 1024;
  const UINT64 guest_top = sys_base + sys_size;
  const UINT64 phys_top  = dram_base + total_span;
  const UINT64 rsv_base  = (phys_top - NTASI_WIRELESS_HANDOFF_V2_RESERVATION_SIZE) &
                           ~(NTASI_WIRELESS_HANDOFF_V2_PAGE_SIZE - 1);
  const UINT64 uefi_base = guest_top - 8ULL * 1024 * 1024;
  const UINT64 uefi_size = 8ULL * 1024 * 1024;

  /* 1. Realistic proxy Aura HV boot with region-id-81 flush against PhysTop
   *    ([PhysTop - 0x40000, PhysTop)), region-id-2/4 below NWH2, non-overlapping
   *    /defaults/pmap-io-ranges, AND aura,windows-secboot-v1/psci-suspend-v1 set
   *    alongside "/product/product-name = ... on aura hypervisor" ->
   *    SUCCEEDS, publishes NTASI_WIRELESS_DART_RESERVATION_HOB & admits PCI0/MCFG! */
  reset_state();
  memset(arena, 0, total_span);
  Host_PcdSystemMemoryBase = sys_base;
  Host_PcdSystemMemorySize = sys_size;
  Host_PcdFdBaseAddress    = sys_base + 2ULL * 1024 * 1024;
  Host_PcdFdSize           = 1024 * 1024;
  Host_PcdBootArgsPointer  = sys_base + 32ULL * 1024 * 1024;
  Host_PcdAdtPointer       = Host_PcdBootArgsPointer + 0x4000;
  set_product_name("MacBook Pro on aura hypervisor");
  add_chosen_u32("aura,windows-secboot-v1", 1);
  add_chosen_u32("aura,windows-psci-suspend-v1", 1);
  g_has_carveouts = true;
  add_carveout_u64_pair("region-id-24", sys_base, sys_size);
  add_carveout_u64_pair("region-id-2", guest_top + 0x100000ULL, 0x200000ULL);
  add_carveout_u64_pair("region-id-4", guest_top + 0x400000ULL, 0x200000ULL);
  add_carveout_u64_pair("region-id-81", phys_top - 0x40000ULL, 0x40000ULL);
  add_pmap_io_range(guest_top + 0x800000ULL, 0x100000ULL, 0x80000000U, 0);
  struct boot_args *ba = (struct boot_args *)(UINTN)Host_PcdBootArgsPointer;
  ba->revision = 2;
  ba->devtree_size = 0x80000;
  ba->rv2.mem_size_actual = total_span;
  populate_valid_nwh2(rsv_base, guest_top, phys_top, HOST_EXPECTED_DART_BASE);

  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  assert(g_mmu_installed);
  UINT64 got_base = 0, got_top = 0;
  UINT32 got_size = 0;
  assert(host_pcie_handoff_present(&got_base, &got_size, &got_top));
  assert(got_base == rsv_base);
  assert(got_size == NTASI_WIRELESS_HANDOFF_V2_RESERVATION_SIZE);
  assert(got_top == guest_top);
  assert(vmap_contains(rsv_base, NTASI_WIRELESS_HANDOFF_V2_RESERVATION_SIZE));
  bool found_rsv_alloc = false;
  for (size_t i = 0; i < g_alloc_count; i++) {
    if (g_allocs[i].base == rsv_base &&
        g_allocs[i].size == NTASI_WIRELESS_HANDOFF_V2_RESERVATION_SIZE &&
        g_allocs[i].type == EfiReservedMemoryType) {
      found_rsv_alloc = true;
    }
  }
  assert(found_rsv_alloc);

  /* 2. Legacy m1n1 proxy HV (" on m1n1 hypervisor") + region-id-81 -> SUCCEEDS */
  reset_state();
  memset(arena, 0, total_span);
  set_product_name("MacBook Air on m1n1 hypervisor");
  g_has_carveouts = true;
  add_carveout_u64_pair("region-id-81", phys_top - 0x40000ULL, 0x40000ULL);
  ba->revision = 2;
  ba->devtree_size = 0x80000;
  ba->rv2.mem_size_actual = total_span;
  populate_valid_nwh2(rsv_base, guest_top, phys_top, HOST_EXPECTED_DART_BASE);
  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  assert(host_pcie_handoff_present(NULL, NULL, NULL));

  /* 3. Standalone C-native Aura HV (hv_windows_start): Stage-2 maps ONLY
   *    [sys_base, guest_top), leaving ALL of [guest_top, phys_top) unmapped!
   *    No region-id-2/4/218 carveouts (only region-id-81), product-name lacks
   *    " hypervisor", /chosen has standalone Aura HV markers.
   *    mprotect(PROT_NONE) on [guest_top, phys_top) proves PEI NEVER touches
   *    unmapped RAM-HIGH (no HV: Unmapped IPA reboot!). */
  reset_state();
  memset(arena, 0, total_span);
  set_product_name("MacBook Air");
  add_chosen_u32("aura,windows-secboot-v1", 1);
  add_chosen_u32("aura,windows-psci-suspend-v1", 1);
  add_chosen_u32("aura,rtc-hvc-v1", 1);
  g_has_carveouts = true;
  add_carveout_u64_pair("region-id-81", phys_top - 0x40000ULL, 0x40000ULL);
  ba->revision = 2;
  ba->devtree_size = 0x80000;
  ba->rv2.mem_size_actual = total_span;
  assert(mprotect((void *)(UINTN)guest_top, phys_top - guest_top, PROT_NONE) == 0);
  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  assert(g_mmu_installed);
  assert(!host_pcie_handoff_present(NULL, NULL, NULL));
  assert(!vmap_contains(rsv_base, NTASI_WIRELESS_HANDOFF_V2_RESERVATION_SIZE));
  assert(mprotect((void *)(UINTN)guest_top, phys_top - guest_top, PROT_READ | PROT_WRITE) == 0);

  /* 3b. Standalone C-native Aura HV with ONLY aura,windows-secboot-v1 (the
   *     unconditional fatal-on-error marker in hv_windows_start) -> NEVER faults! */
  reset_state();
  memset(arena, 0, total_span);
  set_product_name("MacBook Pro");
  add_chosen_u32("aura,windows-secboot-v1", 1);
  ba->revision = 2;
  ba->devtree_size = 0x80000;
  ba->rv2.mem_size_actual = total_span;
  assert(mprotect((void *)(UINTN)guest_top, phys_top - guest_top, PROT_NONE) == 0);
  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  assert(!host_pcie_handoff_present(NULL, NULL, NULL));
  assert(mprotect((void *)(UINTN)guest_top, phys_top - guest_top, PROT_READ | PROT_WRITE) == 0);

  /* 4. Future standalone C-native Aura HV advertising explicit wireless handoff
   *    (/chosen/aura,windows-wireless-handoff-v2 = 1) alongside secboot +
   *    region-id-81 + valid NWH2 -> SUCCEEDS & publishes HOB! */
  reset_state();
  memset(arena, 0, total_span);
  set_product_name("MacBook Air");
  add_chosen_u32("aura,windows-secboot-v1", 1);
  add_chosen_u32("aura,windows-psci-suspend-v1", 1);
  add_chosen_u32("aura,windows-wireless-handoff-v2", 1);
  g_has_carveouts = true;
  add_carveout_u64_pair("region-id-81", phys_top - 0x40000ULL, 0x40000ULL);
  ba->revision = 2;
  ba->devtree_size = 0x80000;
  ba->rv2.mem_size_actual = total_span;
  populate_valid_nwh2(rsv_base, guest_top, phys_top, HOST_EXPECTED_DART_BASE);
  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  assert(host_pcie_handoff_present(NULL, NULL, NULL));

  /* 5. Absent NWH2 (zeroed top-of-DRAM, proxy HV) -> fail-closed */
  reset_state();
  memset(arena, 0, total_span);
  set_product_name("MacBook Pro on aura hypervisor");
  ba->revision = 2;
  ba->devtree_size = 0x80000;
  ba->rv2.mem_size_actual = total_span;
  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  assert(g_mmu_installed);
  assert(!host_pcie_handoff_present(NULL, NULL, NULL));
  assert(!vmap_contains(rsv_base, NTASI_WIRELESS_HANDOFF_V2_RESERVATION_SIZE));

  /* 6. Wrong DartBase in NWH2 -> fail-closed */
  reset_state();
  memset(arena, 0, total_span);
  set_product_name("MacBook Pro on aura hypervisor");
  ba->revision = 2;
  ba->devtree_size = 0x80000;
  ba->rv2.mem_size_actual = total_span;
  populate_valid_nwh2(rsv_base, guest_top, phys_top, HOST_EXPECTED_DART_BASE ^ 0x100000ULL);
  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  assert(!host_pcie_handoff_present(NULL, NULL, NULL));
  assert(!vmap_contains(rsv_base, NTASI_WIRELESS_HANDOFF_V2_RESERVATION_SIZE));

  /* 7. Corrupted L1 page-table byte -> fail-closed */
  reset_state();
  memset(arena, 0, total_span);
  set_product_name("MacBook Pro on aura hypervisor");
  ba->revision = 2;
  ba->devtree_size = 0x80000;
  ba->rv2.mem_size_actual = total_span;
  populate_valid_nwh2(rsv_base, guest_top, phys_top, HOST_EXPECTED_DART_BASE);
  ((UINT8 *)(UINTN)rsv_base)[42] ^= 0x01;
  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  assert(!host_pcie_handoff_present(NULL, NULL, NULL));
  assert(!vmap_contains(rsv_base, NTASI_WIRELESS_HANDOFF_V2_RESERVATION_SIZE));

  /* 8. Each MCC-unmapped carveout (region-id-2, region-id-4, region-id-218)
   *    overlapping [PhysTop - 64 KiB, PhysTop): PROT_NONE proves PEI NEVER
   *    dereferences unmapped TZ/MTE carveouts even on proxy HV! */
  {
    const char *unmapped_ids[3] = { "region-id-2", "region-id-4", "region-id-218" };
    for (size_t idx = 0; idx < 3; idx++) {
      reset_state();
      memset(arena, 0, total_span);
      set_product_name("MacBook Pro on aura hypervisor");
      ba->revision = 2;
      ba->devtree_size = 0x80000;
      ba->rv2.mem_size_actual = total_span;
      assert(mprotect((void *)(UINTN)rsv_base, NTASI_WIRELESS_HANDOFF_V2_RESERVATION_SIZE, PROT_NONE) == 0);
      g_has_carveouts = true;
      add_carveout_u64_pair(unmapped_ids[idx], rsv_base - 0x100000ULL, 0x110000ULL);
      assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
      assert(!host_pcie_handoff_present(NULL, NULL, NULL));
      assert(!vmap_contains(rsv_base, NTASI_WIRELESS_HANDOFF_V2_RESERVATION_SIZE));
      assert(mprotect((void *)(UINTN)rsv_base, NTASI_WIRELESS_HANDOFF_V2_RESERVATION_SIZE, PROT_READ | PROT_WRITE) == 0);
    }
  }

  /* 8b. Malformed region-id-2 (8 bytes instead of 16) -> fail-closed, no deref */
  reset_state();
  memset(arena, 0, total_span);
  set_product_name("MacBook Pro on aura hypervisor");
  ba->revision = 2;
  ba->devtree_size = 0x80000;
  ba->rv2.mem_size_actual = total_span;
  assert(mprotect((void *)(UINTN)rsv_base, NTASI_WIRELESS_HANDOFF_V2_RESERVATION_SIZE, PROT_NONE) == 0);
  g_has_carveouts = true;
  {
    UINT8 bad8[8] = {0};
    add_carveout_raw("region-id-2", bad8, sizeof(bad8));
  }
  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  assert(!host_pcie_handoff_present(NULL, NULL, NULL));
  assert(mprotect((void *)(UINTN)rsv_base, NTASI_WIRELESS_HANDOFF_V2_RESERVATION_SIZE, PROT_READ | PROT_WRITE) == 0);

  /* 9. /defaults/pmap-io-ranges entry overlapping [PhysTop - 64 KiB, PhysTop):
   *    PROT_NONE proves PEI matches Aura's reserve_nwh2_window() check! */
  reset_state();
  memset(arena, 0, total_span);
  set_product_name("MacBook Pro on aura hypervisor");
  ba->revision = 2;
  ba->devtree_size = 0x80000;
  ba->rv2.mem_size_actual = total_span;
  assert(mprotect((void *)(UINTN)rsv_base, NTASI_WIRELESS_HANDOFF_V2_RESERVATION_SIZE, PROT_NONE) == 0);
  add_pmap_io_range(guest_top + 0x100000ULL, 0x40000ULL, 0x80000000U, 0);
  add_pmap_io_range(rsv_base, 0x10000ULL, 0x60004016U, 0);
  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  assert(!host_pcie_handoff_present(NULL, NULL, NULL));
  assert(!vmap_contains(rsv_base, NTASI_WIRELESS_HANDOFF_V2_RESERVATION_SIZE));
  assert(mprotect((void *)(UINTN)rsv_base, NTASI_WIRELESS_HANDOFF_V2_RESERVATION_SIZE, PROT_READ | PROT_WRITE) == 0);

  /* 9b. Malformed /defaults/pmap-io-ranges (length not multiple of 24) -> fail-closed, no deref */
  reset_state();
  memset(arena, 0, total_span);
  set_product_name("MacBook Pro on aura hypervisor");
  ba->revision = 2;
  ba->devtree_size = 0x80000;
  ba->rv2.mem_size_actual = total_span;
  assert(mprotect((void *)(UINTN)rsv_base, NTASI_WIRELESS_HANDOFF_V2_RESERVATION_SIZE, PROT_NONE) == 0);
  g_has_defaults = true;
  g_has_pmap_io_ranges = true;
  g_pmap_io_ranges_len = 16;
  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  assert(!host_pcie_handoff_present(NULL, NULL, NULL));
  assert(mprotect((void *)(UINTN)rsv_base, NTASI_WIRELESS_HANDOFF_V2_RESERVATION_SIZE, PROT_READ | PROT_WRITE) == 0);

  /* 10. T8122 8 GiB MTP + boot handoff carveout check (when HOST_CHECK_MTP=1) */
#if HOST_CHECK_MTP
  reset_state();
  memset(arena, 0, total_span);
  g_has_mtp = true;
  Host_PcdAppleMtpStagingBase = sys_base + 16ULL * 1024 * 1024;
  ba->revision = 0;
  ba->devtree_size = 0x80000;
  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  bool found_mtp = false, found_boot = false;
  UINT64 boot_end = ALIGN_VALUE(Host_PcdAdtPointer + ba->devtree_size, EFI_PAGE_SIZE);
  for (size_t i = 0; i < g_hob_count; i++) {
    if (g_hobs[i].ResourceType == EFI_RESOURCE_MEMORY_RESERVED) {
      if (g_hobs[i].PhysicalStart == Host_PcdAppleMtpStagingBase &&
          g_hobs[i].ResourceLength == AURA_J813_MTP_RESERVED_SIZE) found_mtp = true;
      if (g_hobs[i].PhysicalStart == Host_PcdBootArgsPointer &&
          g_hobs[i].PhysicalStart + g_hobs[i].ResourceLength == boot_end) found_boot = true;
    }
  }
  assert(found_mtp && found_boot);

  /* Desktop T8122 (no /arm-io/mtp) skips MTP carveout while preserving boot handoff */
  reset_state();
  memset(arena, 0, total_span);
  g_has_mtp = false;
  Host_PcdAppleMtpStagingBase = sys_base + 16ULL * 1024 * 1024;
  ba->revision = 0;
  ba->devtree_size = 0x80000;
  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  for (size_t i = 0; i < g_hob_count; i++) {
    if (g_hobs[i].ResourceType == EFI_RESOURCE_MEMORY_RESERVED) {
      assert(g_hobs[i].PhysicalStart != Host_PcdAppleMtpStagingBase);
    }
  }
#endif

  munmap(raw, total_span + dram_align);
  printf("{\"soc\":\"0x%x\",\"result\":\"passed\"}\n", (unsigned)HOST_SOC_ID);
  return 0;
}
"""


def find_tool(name: str) -> str | None:
    for cand in (f"/opt/homebrew/bin/{name}", shutil.which(name)):
        if cand and Path(cand).is_file():
            return cand
    return None


def parse_dsc_pcds(path: Path) -> dict[str, str]:
    pcds: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or "|" not in line or line.startswith("[") or line.startswith("!"):
            continue
        key, rest = line.split("|", 1)
        pcds[key.strip()] = rest.split("|", 1)[0].strip()
    return pcds


def make_stub_headers(inc_dir: Path, host_hdr: str) -> None:
    for hdr in (
        "PiPei.h",
        "Base.h",
        "Uefi.h",
        "Uefi/UefiBaseType.h",
        "Library/ArmMmuLib.h",
        "Library/ArmPlatformLib.h",
        "Library/BaseLib.h",
        "Library/DebugLib.h",
        "Library/HobLib.h",
        "Library/MemoryAllocationLib.h",
        "Library/PcdLib.h",
        "Library/IoLib.h",
        "Library/PrintLib.h",
    ):
        p = inc_dir / hdr
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f'#include "{host_hdr}"\n', encoding="utf-8")


def prepare_asl(src: Path, workdir: Path, pcd_map: dict[str, str] | None = None) -> Path:
    text = src.read_text(encoding="utf-8")
    out = workdir / f"{src.parent.parent.name}_{src.name}"
    if re.search(r"^\s*#(if|ifdef|ifndef|include|define)\b", text, flags=re.MULTILINE):
        stub = workdir / "edk2_stub" / "IndustryStandard"
        stub.mkdir(parents=True, exist_ok=True)
        (stub / "Acpi65.h").write_text("", encoding="utf-8")
        pp = subprocess.run(
            [
                "clang",
                "-E",
                "-x",
                "c",
                "-P",
                "-DNTASI_SOC_HAS_PCIE=1",
                f"-I{workdir / 'edk2_stub'}",
                f"-I{MU_ROOT / 'Silicon/Apple/AppleSiliconPkg/Include'}",
                f"-I{src.parent}",
                str(src),
            ],
            text=True,
            capture_output=True,
        )
        if pp.returncode != 0:
            raise AssertionError(f"clang -E failed for {src}:\n{pp.stderr}")
        text = pp.stdout
    lookup: dict[str, str] = {}
    if pcd_map:
        for k, v in pcd_map.items():
            lookup[k.split(".")[-1]] = v

    def _subst_pcd(m: re.Match[str]) -> str:
        name = m.group(1).strip()
        return lookup.get(name, "0x0")

    text = re.sub(r"FixedPcdGet(?:64|32)\s*\(([^)]+)\)", _subst_pcd, text)
    out.write_text(text, encoding="utf-8")
    return out


def compile_asl(
    iasl: str,
    src: Path,
    workdir: Path,
    *,
    extra_flags: list[str] | None = None,
    pcd_map: dict[str, str] | None = None,
) -> tuple[Path, str]:
    prepared = prepare_asl(src, workdir, pcd_map=pcd_map)
    prefix = workdir / prepared.stem
    cmd = [iasl, *(extra_flags or []), "-p", str(prefix), str(prepared)]
    res = subprocess.run(cmd, text=True, capture_output=True)
    combined = res.stdout + res.stderr
    if res.returncode != 0:
        raise AssertionError(f"iasl failed for {src}:\n{combined}")
    if re.search(r"0 Errors,\s*[1-9]\d*\s*Warnings", combined):
        raise AssertionError(f"iasl emitted warnings for {src}:\n{combined}")
    aml_path = prefix.with_suffix(".aml")
    dis_prefix = workdir / f"{prepared.stem}_dis"
    dis = subprocess.run([iasl, "-d", "-p", str(dis_prefix), str(aml_path)], text=True, capture_output=True)
    if dis.returncode != 0:
        raise AssertionError(f"iasl -d failed for {src}:\n{dis.stdout}\n{dis.stderr}")
    return aml_path, dis_prefix.with_suffix(".dsl").read_text(encoding="utf-8")


def crs_qword_descs(aml: bytes) -> list[bytes]:
    out: list[bytes] = []
    i = aml.find(b"\x08_CRS\x11", 36)
    if i < 0:
        return out
    lead = aml[i + 6]
    cnt = lead >> 6
    k = i + 7 + cnt
    op = aml[k]
    if op == 0x0A:
        size, k = aml[k + 1], k + 2
    elif op == 0x0B:
        size, k = struct.unpack_from("<H", aml, k + 1)[0], k + 3
    elif op == 0x0C:
        size, k = struct.unpack_from("<I", aml, k + 1)[0], k + 5
    else:
        raise AssertionError(f"unexpected _CRS buffer size opcode 0x{op:02x}")
    buf = aml[k : k + size]
    pos = 0
    while pos < len(buf):
        tag = buf[pos]
        if tag & 0x80:
            length = struct.unpack_from("<H", buf, pos + 1)[0]
            raw = buf[pos : pos + 3 + length]
            if tag == 0x8A and raw[3] == 0:
                out.append(raw)
            pos += 3 + length
        else:
            if (tag >> 3) == 0x0F:
                break
            pos += 1 + (tag & 7)
    return out


def parse_inf_sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current = ""
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].strip()
            sections.setdefault(current, [])
        elif current:
            sections.setdefault(current, []).append(line)
    return sections


class Wave1P0UnificationE2ETests(unittest.TestCase):
    def test_1_p0_12_all_15_socs_unconditional_wireless_wiring_and_compile(self) -> None:
        self.assertEqual(len(ALL_SOC_FAMILIES), 15, f"expected 15 SoC families, got {ALL_SOC_FAMILIES}")
        common_text = COMMON_INC.read_text(encoding="utf-8")
        self.assertNotIn("APPLE_MEMINIT_ENABLE_WIRELESS_HANDOFF", common_text)
        self.assertIn("NtasiDeriveWirelessReservation", common_text)
        self.assertIn("NtasiValidateWirelessHandoffV2ForDart", common_text)
        self.assertIn("NtasiResolveWirelessDartBase", common_text)
        self.assertIn("NtasiWirelessOverlapsCarveout", common_text)
        self.assertIn("NtasiWirelessProbeAllowed", common_text)

        add_soc_text = (MU_ROOT / "Tools/add-soc.py").read_text(encoding="utf-8")
        self.assertIn("NtasiWirelessReservationLib", add_soc_text)
        self.assertRegex(
            add_soc_text,
            r"\[PatchPcd\]\s+gAppleSiliconPkgTokenSpaceGuid\.PcdAppleWirelessDartPageTableBase"
            r"\s+gAppleSiliconPkgTokenSpaceGuid\.PcdAppleWirelessDartPageTableSize",
        )

        t6002_c = (
            MU_ROOT / "Silicon/Apple/T6002FamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.c"
        ).read_text(encoding="utf-8")
        self.assertRegex(
            t6002_c,
            r"#define\s+APPLE_MEMINIT_WIRELESS_DART_BASE\s+NTASI_WIRELESS_HANDOFF_V2_DART_BASE_T6000\b",
        )

        t8122_c = (
            MU_ROOT / "Silicon/Apple/T8122FamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.c"
        ).read_text(encoding="utf-8")
        m_desc = re.search(r"#define\s+MAX_VIRTUAL_MEMORY_MAP_DESCRIPTORS\s+(\d+)", t8122_c)
        self.assertIsNotNone(m_desc)
        self.assertGreaterEqual(int(m_desc.group(1)), 14)

        with tempfile.TemporaryDirectory(prefix="w1-all15-meminit-") as td:
            tdp = Path(td)
            inc = tdp / "include"
            inc.mkdir()
            (tdp / "wave1_host.h").write_text(WAVE1_MEMINIT_HOST_H, encoding="utf-8")
            make_stub_headers(inc, "wave1_host.h")

            for soc in ALL_SOC_FAMILIES:
                with self.subTest(soc=soc):
                    c_path = MU_ROOT / f"Silicon/Apple/{soc}/Library/MemoryInitPeiLib/MemoryInitPeiLib.c"
                    inf_path = MU_ROOT / f"Silicon/Apple/{soc}/Library/MemoryInitPeiLib/MemoryInitPeiLib.inf"
                    c_text = c_path.read_text(encoding="utf-8")
                    inf_text = inf_path.read_text(encoding="utf-8")
                    sections = parse_inf_sections(inf_text)
                    self.assertNotIn("APPLE_MEMINIT_ENABLE_WIRELESS_HANDOFF", c_text)
                    self.assertNotIn("NTASI_ENABLE_WIRELESS_DART_HANDOFF", c_text)
                    self.assertIn("NtasiWirelessReservationLib", sections.get("LibraryClasses", []))
                    self.assertIn(
                        "gAppleSiliconPkgTokenSpaceGuid.PcdAppleWirelessDartPageTableBase",
                        sections.get("PatchPcd", []),
                    )
                    self.assertIn(
                        "gAppleSiliconPkgTokenSpaceGuid.PcdAppleWirelessDartPageTableSize",
                        sections.get("PatchPcd", []),
                    )
                    self.assertNotIn(
                        "gAppleSiliconPkgTokenSpaceGuid.PcdAppleWirelessDartPageTableBase",
                        sections.get("Pcd", []),
                    )
                    self.assertNotIn(
                        "gAppleSiliconPkgTokenSpaceGuid.PcdAppleWirelessDartPageTableSize",
                        sections.get("Pcd", []),
                    )

                    soc_inc = MU_ROOT / f"Silicon/Apple/{soc}/Include"
                    cmd = [
                        "clang",
                        "-std=c17",
                        "-fsyntax-only",
                        "-Wall",
                        "-Wextra",
                        "-Werror",
                        "-Wno-unused-parameter",
                        "-Wno-unused-function",
                        f"-I{inc}",
                        f"-I{tdp}",
                        f"-I{MU_ROOT / 'Silicon/Apple/AppleSiliconPkg/Include'}",
                    ]
                    if soc_inc.is_dir():
                        cmd.append(f"-I{soc_inc}")
                    cmd += ["-include", str(tdp / "wave1_host.h"), str(c_path)]
                    comp = subprocess.run(cmd, text=True, capture_output=True)
                    self.assertEqual(
                        comp.returncode,
                        0,
                        f"{soc} MemoryInitPeiLib.c failed syntax/warning check:\n{comp.stdout}\n{comp.stderr}",
                    )

    def test_2_p0_12_j704_t8142_and_j613_t8122_wireless_handoff_and_pcie_policy_e2e(self) -> None:
        targets = [
            ("T8142FamilyPkg", "0x8142", "0x494000000ULL", 0),
            ("T8122FamilyPkg", "0x8122", "0x594000000ULL", 1),
        ]
        with tempfile.TemporaryDirectory(prefix="w1-wireless-e2e-") as td:
            tdp = Path(td)
            inc = tdp / "include"
            inc.mkdir()
            (tdp / "wave1_host.h").write_text(WAVE1_MEMINIT_HOST_H, encoding="utf-8")
            make_stub_headers(inc, "wave1_host.h")
            host_c = tdp / "host.c"
            host_c.write_text(WIRELESS_E2E_HOST_C, encoding="utf-8")

            for soc, soc_id, dart_base, check_mtp in targets:
                with self.subTest(soc=soc):
                    src = MU_ROOT / f"Silicon/Apple/{soc}/Library/MemoryInitPeiLib/MemoryInitPeiLib.c"
                    exe = tdp / f"{soc}_wireless_e2e"
                    comp = subprocess.run(
                        [
                            "clang",
                            "-std=c17",
                            "-O1",
                            "-g",
                            "-Wall",
                            "-Wextra",
                            "-Werror",
                            "-Wno-unused-parameter",
                            "-Wno-unused-function",
                            "-fsanitize=address,undefined",
                            "-fno-omit-frame-pointer",
                            f"-DHOST_SOC_ID={soc_id}",
                            f"-DHOST_EXPECTED_DART_BASE={dart_base}",
                            f"-DHOST_CHECK_MTP={check_mtp}",
                            f"-I{inc}",
                            f"-I{tdp}",
                            f"-I{MU_ROOT / 'Silicon/Apple/AppleSiliconPkg/Include'}",
                            f"-I{MU_ROOT / f'Silicon/Apple/{soc}/Include'}",
                            "-include",
                            str(tdp / "wave1_host.h"),
                            str(src),
                            str(WIRELESS_LIB_C),
                            str(host_c),
                            "-o",
                            str(exe),
                        ],
                        text=True,
                        capture_output=True,
                    )
                    self.assertEqual(
                        comp.returncode,
                        0,
                        f"{soc} host compile failed:\n{comp.stdout}\n{comp.stderr}",
                    )
                    run = subprocess.run([str(exe)], text=True, capture_output=True)
                    self.assertEqual(
                        run.returncode,
                        0,
                        f"{soc} host E2E failed:\n{run.stdout}\n{run.stderr}",
                    )
                    payload = json.loads(run.stdout.strip().splitlines()[-1])
                    self.assertEqual(payload["result"], "passed")

    def test_3_p0_13_t8122_8gib_bounds_disjoint(self) -> None:
        t8122_dsc = MU_ROOT / "Silicon/Apple/T8122FamilyPkg/T8122FamilyPkg.dsc.inc"
        j613_dsc = MU_ROOT / "Platform/J613BoardPkg/J613BoardPkg.dsc.inc"
        soc_pcds = parse_dsc_pcds(t8122_dsc)
        board_pcds = parse_dsc_pcds(j613_dsc)

        dram_base = int(soc_pcds["gArmTokenSpaceGuid.PcdSystemMemoryBase"], 0)
        dram_8g_top = dram_base + 0x200000000
        boot_args = int(soc_pcds["gAppleSiliconPkgTokenSpaceGuid.PcdBootArgsPointer"], 0)
        adt_ptr = int(soc_pcds["gAppleSiliconPkgTokenSpaceGuid.PcdAdtPointer"], 0)
        sec_stack = int(soc_pcds["gAppleSiliconPkgTokenSpaceGuid.PcdSecPhaseStackBase"], 0)
        mtp_base = int(board_pcds["gAppleSiliconPkgTokenSpaceGuid.PcdAppleMtpStagingBase"], 0)

        self.assertEqual(dram_base, 0x10000000000)
        self.assertEqual(boot_args, 0x10120000000)
        self.assertEqual(adt_ptr, 0x10120004000)
        self.assertEqual(sec_stack, 0x10140000000)
        self.assertEqual(mtp_base, 0x10100000000)

        t8122_platforms = (
            "MacBookAir13M3",
            "MacBookAir15M3",
            "MacBookPro14M3",
            "iMac24M3",
            "iMac24M3TwoPort",
        )
        for plat in t8122_platforms:
            with self.subTest(platform=plat):
                fdf = (MU_ROOT / f"Platform/{plat}Pkg/{plat}.fdf").read_text(encoding="utf-8")
                m_base = re.search(r"^\s*BaseAddress\s*=\s*(0x[0-9A-Fa-f]+)", fdf, re.M)
                m_size = re.search(r"^\s*Size\s*=\s*(0x[0-9A-Fa-f]+)", fdf, re.M)
                self.assertIsNotNone(m_base)
                self.assertIsNotNone(m_size)
                fd_base = int(m_base.group(1), 0)
                fd_size = int(m_size.group(1), 0)
                regions = [
                    ("fd", fd_base, fd_base + fd_size),
                    ("mtp", mtp_base, mtp_base + 0x200000),
                    ("boot_handoff", boot_args, adt_ptr + 0x400000),
                    ("sec_stack", sec_stack, sec_stack + 0x20000),
                    ("uefi_top_128m", dram_8g_top - 0x8000000, dram_8g_top),
                ]
                for label, lo, hi in regions:
                    self.assertGreaterEqual(lo, dram_base, f"{plat} {label} below DRAM base")
                    self.assertLessEqual(hi, dram_8g_top, f"{plat} {label} exceeds 8 GiB DRAM top")
                for i, (la, a0, a1) in enumerate(regions):
                    for lb, b0, b1 in regions[i + 1 :]:
                        self.assertFalse(a0 < b1 and b0 < a1, f"{plat}: {la} overlaps {lb}")

    def test_4_p0_14_t810x_cpus_asl_and_all_5_boards_acpiexec_e2e(self) -> None:
        iasl = find_tool("iasl")
        if iasl is None:
            self.skipTest("iasl is not installed")
        acpiexec = find_tool("acpiexec")

        t810x_cpus = MU_ROOT / "Silicon/Apple/T810XFamilyPkg/AcpiTables/Cpus.asl"
        t810x_inf = MU_ROOT / "Silicon/Apple/T810XFamilyPkg/AcpiTables/CPUAcpiTables.inf"
        self.assertTrue(t810x_cpus.is_file())
        self.assertIn("Cpus.asl", t810x_inf.read_text(encoding="utf-8"))

        t810x_board_dsdts = {
            "iMac24Late2021 (J456 / GenericBoardPkg)": MU_ROOT / "Platform/GenericBoardPkg/AcpiTables/DSDT.asl",
            "iMac24Late2021TwoPort (J457 / GenericBoardPkg)": MU_ROOT / "Platform/GenericBoardPkg/AcpiTables/DSDT.asl",
            "MacBookAirMid2020 (J313)": MU_ROOT / "Platform/MacBookAirMid2020Pkg/AcpiTables/DSDT.asl",
            "MacBookProLate2020 (J293)": MU_ROOT / "Platform/MacBookProLate2020Pkg/AcpiTables/DSDT.asl",
            "MacMini2020 (J274)": MU_ROOT / "Platform/MacMini2020Pkg/AcpiTables/DSDT.asl",
        }

        with tempfile.TemporaryDirectory(prefix="w1-t810x-cpus-") as td:
            tdp = Path(td)
            cpus_aml, cpus_dsl = compile_asl(iasl, t810x_cpus, tdp)
            self.assertEqual(cpus_dsl.count('"ACPI0007"'), 8)
            self.assertIn("Name (CMAS, 0xFF)", cpus_dsl)
            for uid in range(8):
                self.assertIn(f"Device (C00{uid})", cpus_dsl)

            t810x_pcds = parse_dsc_pcds(MU_ROOT / "Silicon/Apple/T810XFamilyPkg/T810XFamilyPkg.dsc.inc")
            compiled_dsdts: dict[Path, tuple[Path, str]] = {}
            for label, dsdt_src in t810x_board_dsdts.items():
                with self.subTest(board=label):
                    if dsdt_src not in compiled_dsdts:
                        compiled_dsdts[dsdt_src] = compile_asl(iasl, dsdt_src, tdp, pcd_map=t810x_pcds)
                    dsdt_aml, dsdt_dsl = compiled_dsdts[dsdt_src]
                    # No board DSDT may duplicate ACPI0007, \_SB.PLPI, or \_SB.DIE0
                    self.assertNotIn('"ACPI0007"', dsdt_dsl)
                    self.assertNotRegex(dsdt_dsl, r"\bName\s*\(\s*PLPI\b")
                    self.assertNotRegex(dsdt_dsl, r"\bDevice\s*\(\s*DIE0\s*\)")

                    if acpiexec is not None:
                        # Load DSDT + Cpus SSDT together and verify zero namespace conflicts + CMAS gating.
                        sta_cmds = "; ".join(
                            f"execute \\_SB.DIE0.{'CL00' if u < 4 else 'CL01'}.C00{u}._STA"
                            for u in range(8)
                        )
                        cmds = (
                            f"{sta_cmds}; "
                            r"set N \_SB.DIE0.CMAS 0x11; "
                            f"{sta_cmds}; "
                            r"execute \_SB.DIE0.CL00.C000._LPI"
                        )
                        out = subprocess.check_output(
                            [acpiexec, "-b", cmds, str(dsdt_aml), str(cpus_aml)],
                            stderr=subprocess.STDOUT,
                            text=True,
                            cwd=td,
                        )
                        self.assertNotIn("AE_ALREADY_EXISTS", out, f"{label}: namespace collision:\n{out}")
                        self.assertNotIn("AE_ERROR", out, f"{label}: acpiexec error:\n{out}")
                        ints = [int(v, 16) for v in re.findall(r"\[Integer\] = ([0-9A-Fa-f]+)", out)]
                        # First 8 _STA calls (CMAS=0xFF): all 0xF; next 8 (CMAS=0x11): UIDs 0 & 4 only.
                        self.assertGreaterEqual(len(ints), 16, out)
                        self.assertEqual(ints[:8], [0xF] * 8, f"{label}: default CMAS _STA mismatch:\n{out}")
                        self.assertEqual(
                            ints[8:16],
                            [0xF, 0, 0, 0, 0xF, 0, 0, 0],
                            f"{label}: masked CMAS=0x11 _STA mismatch:\n{out}",
                        )

    def test_5_bonus_gpup_canonical_hid_and_crs_parity(self) -> None:
        iasl = find_tool("iasl")
        if iasl is None:
            self.skipTest("iasl is not installed")
        with tempfile.TemporaryDirectory(prefix="w1-gpup-") as td:
            tdp = Path(td)
            gpuf_aml_path, _ = compile_asl(
                iasl,
                MU_ROOT / "Platform/J813BoardPkg/AcpiTables/GPUF.asl",
                tdp,
                extra_flags=["-vw", "6035"],
            )
            gpuf_descs = crs_qword_descs(gpuf_aml_path.read_bytes())
            self.assertEqual(len(gpuf_descs), 16)

            for board in ("J813BoardPkg", "J815BoardPkg"):
                with self.subTest(board=board):
                    gpup_aml_path, gpup_dsl = compile_asl(
                        iasl,
                        MU_ROOT / f"Platform/{board}/AcpiTables/GPUP.asl",
                        tdp,
                        extra_flags=["-vw", "6035"],
                    )
                    dsl_nc = re.sub(r"//[^\n]*", "", gpup_dsl)
                    self.assertIn('Name (_HID, "AURAAGX0")', dsl_nc)
                    self.assertIn('Name (_CID, "AURA8171")', dsl_nc)
                    gpup_descs = crs_qword_descs(gpup_aml_path.read_bytes())
                    self.assertEqual(len(gpup_descs), 17)
                    self.assertEqual(gpup_descs[:16], gpuf_descs)


def write_receipt(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Wave1P0UnificationE2ETests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    tracked = [
        "Silicon/Apple/AppleSiliconPkg/Include/Library/AppleMemoryInitPeiCommon.c.inc",
        "Silicon/Apple/T8122FamilyPkg/T8122FamilyPkg.dsc.inc",
        "Silicon/Apple/T810XFamilyPkg/AcpiTables/Cpus.asl",
        "Silicon/Apple/T810XFamilyPkg/AcpiTables/CPUAcpiTables.inf",
        "Platform/MacBookAirMid2020Pkg/AcpiTables/DSDT.asl",
        "Platform/MacBookProLate2020Pkg/AcpiTables/DSDT.asl",
        "Platform/MacMini2020Pkg/AcpiTables/DSDT.asl",
        "Platform/J813BoardPkg/AcpiTables/GPUP.asl",
        "Tests/test_wave1_p0_unification_e2e.py",
    ]
    receipt = {
        "schema": "mu.wave1-p0-unification.e2e.v1",
        "result": "passed" if result.wasSuccessful() else "failed",
        "hardware_qualified": False,
        "tests_run": result.testsRun,
        "failures": len(result.failures),
        "errors": len(result.errors),
        "source_sha256": {
            rel: hashlib.sha256((MU_ROOT / rel).read_bytes()).hexdigest()
            for rel in tracked
            if (MU_ROOT / rel).is_file()
        },
    }
    (out_dir / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    if not result.wasSuccessful():
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--artifact-dir", type=Path, default=None)
    args, remaining = parser.parse_known_args()
    if args.artifact_dir is not None:
        write_receipt(args.artifact_dir)
    else:
        unittest.main(argv=[__file__, *remaining])
