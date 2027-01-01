# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The reserved boot handoff must not move when the device tree grows by a page.

Windows refuses to resume from hibernation when the firmware memory map changed.
ReserveBootHandoff() reserves the full 4 MiB ADT contract window by default across
all 15 Apple Silicon SoC families (APPLE_MEMINIT_FIXED_ADT_WINDOW_SIZE in
AppleMemoryInitPeiCommon.c.inc), falling back cleanly to the exact page-aligned
end when the fixed window is disabled/misaligned, does not fit below
SystemMemoryTop, would overlap FD/UEFI, or collides with an already-carved HOB
(such as an appended ramdisk or carveout).
"""
from pathlib import Path
import json
import re
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
SILICON = REPO / "Silicon/Apple"
COMMON = SILICON / "AppleSiliconPkg/Include/Library/AppleMemoryInitPeiCommon.c.inc"
T8142 = SILICON / "T8142FamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.c"
ALL_SOC_FAMILIES = sorted(
    p.parent.parent.parent.name
    for p in SILICON.glob("*FamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.c")
)

FAKE = r"""
#include <assert.h>
#include <stdint.h>
#include <string.h>
#define STATIC static
#define IN
#define CONST const
#define VOID void
#define TRUE 1
#define FALSE 0
typedef uint64_t UINT64; typedef uint64_t EFI_PHYSICAL_ADDRESS;
typedef uintptr_t UINTN; typedef int BOOLEAN; typedef int EFI_STATUS;
#define EFI_SUCCESS 0
#define EFI_COMPROMISED_DATA 1
#define EFI_PAGE_SIZE 0x1000ULL
#define EFI_PAGE_MASK 0xfffULL
#define MAX_UINT32 0xffffffffULL
#define MAX_UINT64 0xffffffffffffffffULL
#define ALIGN_VALUE(V, A) (((V) + (A) - 1) & ~((A) - 1))
#define DEBUG(X)
struct boot_args { uint32_t devtree_size; };
static uint8_t gRam[0x4000] __attribute__((aligned(0x4000)));
static UINT64 gFd;
static UINT64 gHoleBase, gHoleTop;
static unsigned gReserveCalls;
#define PcdBootArgsPointer 0
#define PcdAdtPointer 1
#define PcdSystemMemoryBase 2
#define PcdFdBaseAddress 3
static UINT64 Pcd(int Id) {
  UINT64 Base = (UINT64)(uintptr_t)gRam;
  return Id == 0 ? Base : Id == 1 ? Base + 0x4000 : Id == 2 ? Base : gFd;
}
#define FixedPcdGet64(Id) Pcd(Id)
#define PcdGet64(Id) Pcd(Id)
static UINT64 gBase, gSize;
static BOOLEAN ReserveMemoryRegion(UINT64 Base, UINT64 Size) {
  gReserveCalls++;
  if (gHoleBase < gHoleTop && Base < gHoleTop && gHoleBase < Base + Size) {
    return FALSE;
  }
  gBase = Base; gSize = Size;
  return TRUE;
}
"""

MAIN_DEFAULT = r"""
#define MB 0x100000ULL
/* The end of the reservation, as an offset from the device tree; 0 = refused. */
static UINT64 End(uint32_t Tree, UINT64 Memory, UINT64 Uefi, UINT64 Fd, UINT64 FdSize,
                  UINT64 HoleOff, UINT64 HoleSize) {
  UINT64 Adt = Pcd(1);
  ((struct boot_args *)gRam)->devtree_size = Tree;
  gFd = Adt + Fd; gSize = 0; gReserveCalls = 0;
  gHoleBase = HoleSize ? (Adt + HoleOff) : 0;
  gHoleTop  = HoleSize ? (Adt + HoleOff + HoleSize) : 0;
  if (ReserveBootHandoff(Adt + Memory, gFd + FdSize, Adt + Uefi, MB) != EFI_SUCCESS) return 0;
  assert(gBase == Pcd(0));
  return gBase + gSize - Adt;
}
int main(void) {
  /* One page more or less in the tree does not move the end. */
  assert(End(0x7c290, 64 * MB, 32 * MB, 16 * MB, MB, 0, 0) == WINDOW);
  assert(End(0x7d290, 64 * MB, 32 * MB, 16 * MB, MB, 0, 0) == WINDOW);
  assert(End(0x400000, 64 * MB, 32 * MB, 16 * MB, MB, 0, 0) == WINDOW);
  /* The window may touch its neighbours but not enter them. */
  assert(End(0x7c290, 64 * MB, 32 * MB, 4 * MB, MB, 0, 0) == WINDOW);
  assert(End(0x7c290, 64 * MB, 32 * MB, 3 * MB, MB, 0, 0) == 0x7d000);
  assert(End(0x7c290, 64 * MB, 4 * MB, 16 * MB, MB, 0, 0) == WINDOW);
  assert(End(0x7c290, 64 * MB, 3 * MB, 16 * MB, MB, 0, 0) == 0x7d000);
  assert(End(0x7c290, 4 * MB, 32 * MB, 16 * MB, MB, 0, 0) == WINDOW);
  assert(End(0x7c290, 3 * MB, 32 * MB, 16 * MB, MB, 0, 0) == 0x7d000);
  /* Already-carved HOB collision in [ExactTop, FixedTop) falls back cleanly to ExactTop. */
  assert(End(0x7c290, 64 * MB, 32 * MB, 16 * MB, MB, 2 * MB, MB) == 0x7d000);
  assert(gReserveCalls == 2);
  /* Already-carved HOB touching FixedTop does not trigger fallback. */
  assert(End(0x7c290, 64 * MB, 32 * MB, 16 * MB, MB, 4 * MB, MB) == WINDOW);
  assert(gReserveCalls == 1);
  /* Already-carved HOB overlapping the exact tree still fails closed. */
  assert(End(0x7c290, 64 * MB, 32 * MB, 16 * MB, MB, 0x40000, 0x10000) == 0);
  /* A tree that is too long, or that itself collides, is still refused. */
  assert(End(0x400001, 64 * MB, 32 * MB, 16 * MB, MB, 0, 0) == 0);
  assert(End(0x200000, 64 * MB, 1 * MB, 16 * MB, MB, 0, 0) == 0);
  return 0;
}
"""

MAIN_INVALID_WINDOW = r"""
#define MB 0x100000ULL
int main(void) {
  UINT64 Adt = Pcd(1);
  ((struct boot_args *)gRam)->devtree_size = 0x7c290;
  gFd = Adt + 16 * MB; gSize = 0; gReserveCalls = 0; gHoleBase = gHoleTop = 0;
  assert(ReserveBootHandoff(Adt + 64 * MB, gFd + MB, Adt + 32 * MB, MB) == EFI_SUCCESS);
  assert(gBase == Pcd(0));
  assert(gBase + gSize - Adt == 0x7d000);
  assert(gReserveCalls == 1);
  return 0;
}
"""

SOC_HOST_H = r"""
#ifndef FIXED_ADT_SOC_HOST_H_
#define FIXED_ADT_SOC_HOST_H_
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

typedef struct { UINT32 Data1; UINT16 Data2; UINT16 Data3; UINT8 Data4[8]; } EFI_GUID;
typedef struct { UINT64 PhysicalBase; UINT64 VirtualBase; UINT64 Length; UINT32 Attributes; } ARM_MEMORY_REGION_DESCRIPTOR;
typedef UINT32 ARM_MEMORY_REGION_ATTRIBUTES;
typedef struct { int ResourceType; UINT64 ResourceAttribute; UINT64 PhysicalStart; UINT64 ResourceLength; } EFI_HOB_RESOURCE_DESCRIPTOR;
typedef union { EFI_HOB_RESOURCE_DESCRIPTOR *ResourceDescriptor; void *Raw; } EFI_PEI_HOB_POINTERS;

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

SOC_HOST_C = r"""
#include "soc_host.h"
#include <Library/AppleDTLib.h>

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

static dt_node_t g_chosen;
static UINT8 g_mtp_disabled[4] = { 1, 0, 0, 0 };
static EFI_HOB_RESOURCE_DESCRIPTOR g_hobs[64];
static size_t g_hob_count;
static bool g_mmu_installed;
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
  (void)base; (void)size; (void)type;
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

dt_node_t *dt_get(const char *name) { return !strcmp(name, "/chosen") ? &g_chosen : NULL; }
void *dt_prop(dt_node_t *node, const char *key, UINTN *len) {
  if (node == &g_chosen && !strcmp(key, "aura,windows-mtp-disabled")) {
    *len = sizeof(g_mtp_disabled);
    return g_mtp_disabled;
  }
  return NULL;
}
void *dt_node_prop(dt_node_t *node, const char *key, UINTN *len) { return dt_prop(node, key, len); }
int dt_node_reg(dt_node_t *node, UINT32 idx, UINT64 *paddr, UINT64 *psize) {
  (void)node; (void)idx; (void)paddr; (void)psize; return -1;
}
int dt_parse(dt_node_t *node, int depth, UINTN *offp,
             int (*cb_node)(void*, dt_node_t*, int), void *cbn_arg,
             int (*cb_prop)(void*, dt_node_t*, int, const char*, void*, UINTN), void *cbp_arg) {
  (void)node; (void)depth; (void)offp; (void)cb_node; (void)cbn_arg; (void)cb_prop; (void)cbp_arg;
  return 0;
}

static void init_arena(void *arena, UINT64 arena_sz, UINT32 dt_size) {
  g_hob_count = 0;
  g_mmu_installed = false;
  memset(arena, 0, arena_sz);
  UINT64 base = (UINT64)(UINTN)arena;
  Host_PcdSystemMemoryBase    = base;
  Host_PcdSystemMemorySize    = arena_sz;
  Host_PcdFdBaseAddress       = base + 2ULL * 1024 * 1024;
  Host_PcdFdSize              = 1024 * 1024;
  Host_PcdAppleMtpStagingBase = 0;
  Host_PcdBootArgsPointer     = base + 32ULL * 1024 * 1024;
  Host_PcdAdtPointer          = Host_PcdBootArgsPointer + 0x4000;
  struct boot_args *ba = (struct boot_args *)(UINTN)Host_PcdBootArgsPointer;
  ba->revision = 0;
  ba->devtree_size = dt_size;
}

static UINT64 find_boot_handoff_len(void) {
  for (size_t i = 0; i < g_hob_count; i++) {
    if (g_hobs[i].ResourceType == EFI_RESOURCE_MEMORY_RESERVED &&
        g_hobs[i].PhysicalStart == Host_PcdBootArgsPointer) {
      return g_hobs[i].ResourceLength;
    }
  }
  return 0;
}

int main(void) {
  const UINT64 arena_sz = 64ULL * 1024 * 1024;
  void *arena = aligned_alloc(4096, arena_sz);
  assert(arena != NULL);
  UINT64 base = (UINT64)(UINTN)arena;
  UINT64 uefi_base = base + 48ULL * 1024 * 1024;
  UINT64 uefi_size = 16ULL * 1024 * 1024;

  /* 1. Fixed 4 MiB ADT window invariance across 1-page devtree_size deltas. */
  init_arena(arena, arena_sz, 0x7c290U);
  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  assert(g_mmu_installed);
  assert(find_boot_handoff_len() == 0x404000ULL);

  init_arena(arena, arena_sz, 0x7d290U);
  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  assert(g_mmu_installed);
  assert(find_boot_handoff_len() == 0x404000ULL);

  /* 2. Already-carved HOB in [ExactTop, FixedTop) falls back cleanly to exact end. */
  init_arena(arena, arena_sz, 0x7c290U);
  UINT64 hole_base = Host_PcdAdtPointer + 0x200000ULL;
  UINT64 hole_size = 0x100000ULL;
  BuildResourceDescriptorHob(EFI_RESOURCE_SYSTEM_MEMORY, 63, base, hole_base - base);
  BuildResourceDescriptorHob(EFI_RESOURCE_MEMORY_RESERVED, 0, hole_base, hole_size);
  BuildResourceDescriptorHob(EFI_RESOURCE_SYSTEM_MEMORY, 63, hole_base + hole_size,
                             base + arena_sz - (hole_base + hole_size));
  assert(MemoryPeim(uefi_base, uefi_size) == EFI_SUCCESS);
  assert(g_mmu_installed);
  assert(find_boot_handoff_len() == 0x81000ULL);

  /* 3. Already-carved HOB overlapping [Base, ExactTop) still fails closed. */
  init_arena(arena, arena_sz, 0x7c290U);
  UINT64 bad_hole = Host_PcdAdtPointer + 0x40000ULL;
  BuildResourceDescriptorHob(EFI_RESOURCE_SYSTEM_MEMORY, 63, base, bad_hole - base);
  BuildResourceDescriptorHob(EFI_RESOURCE_MEMORY_RESERVED, 0, bad_hole, 0x10000ULL);
  BuildResourceDescriptorHob(EFI_RESOURCE_SYSTEM_MEMORY, 63, bad_hole + 0x10000ULL,
                             base + arena_sz - (bad_hole + 0x10000ULL));
  assert(MemoryPeim(uefi_base, uefi_size) == EFI_COMPROMISED_DATA);
  assert(!g_mmu_installed);

  free(arena);
  printf("{\"result\":\"passed\"}\n");
  return 0;
}
"""


class FixedAdtWindow(unittest.TestCase):
    def test_default_in_common_and_not_t8142_only(self):
        common_text = COMMON.read_text()
        t8142_text = T8142.read_text()
        self.assertRegex(common_text, r"#define APPLE_MEMINIT_FIXED_ADT_WINDOW_SIZE\s+0x400000ULL")
        self.assertNotIn("APPLE_MEMINIT_FIXED_ADT_WINDOW_SIZE", t8142_text)

    def test_reservation_and_hob_collision_fallback(self):
        common_text = COMMON.read_text()
        body = re.search(r"^STATIC EFI_STATUS\nReserveBootHandoff \(.*?^\}\n", common_text, re.M | re.S)
        size = re.search(r"^#define APPLE_MEMINIT_FIXED_ADT_WINDOW_SIZE\s+(\w+)", common_text, re.M)
        self.assertIsNotNone(body)
        self.assertIsNotNone(size)
        with tempfile.TemporaryDirectory() as tmp:
            # Default 4 MiB window + boundary + already-carved HOB fallback tests.
            define = f"#define APPLE_MEMINIT_FIXED_ADT_WINDOW_SIZE {size.group(1)}\n#define WINDOW {size.group(1)}\n"
            src, exe = Path(tmp, "window.c"), Path(tmp, "window")
            src.write_text(define + FAKE + body.group(0) + MAIN_DEFAULT)
            subprocess.run(
                ["clang", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                 "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                 str(src), "-o", str(exe)],
                check=True,
            )
            subprocess.run([str(exe)], check=True)

            # Disabled (0) and misaligned (0x400001) window values fall back cleanly to exact end.
            for label, bad_val in (("zero", "0ULL"), ("unaligned", "0x400001ULL")):
                src_b, exe_b = Path(tmp, f"bad_{label}.c"), Path(tmp, f"bad_{label}")
                src_b.write_text(
                    f"#define APPLE_MEMINIT_FIXED_ADT_WINDOW_SIZE {bad_val}\n"
                    + FAKE + body.group(0) + MAIN_INVALID_WINDOW
                )
                subprocess.run(
                    ["clang", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                     "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                     str(src_b), "-o", str(exe_b)],
                    check=True,
                )
                subprocess.run([str(exe_b)], check=True)

    def test_all_15_socs_compile_and_reserve_fixed_window(self):
        self.assertEqual(len(ALL_SOC_FAMILIES), 15, f"expected 15 SoC families, got {ALL_SOC_FAMILIES}")
        with tempfile.TemporaryDirectory(prefix="mu-136-15soc-") as tmp:
            tdp = Path(tmp)
            inc = tdp / "include"
            inc.mkdir()
            (tdp / "soc_host.h").write_text(SOC_HOST_H, encoding="utf-8")
            for hdr in (
                "Uefi.h", "PiPei.h", "Base.h", "Uefi/UefiBaseType.h", "Library/ArmMmuLib.h",
                "Library/ArmPlatformLib.h", "Library/BaseLib.h", "Library/DebugLib.h",
                "Library/HobLib.h", "Library/MemoryAllocationLib.h", "Library/PcdLib.h",
                "Library/IoLib.h", "Library/PrintLib.h",
            ):
                p = inc / hdr
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('#include "soc_host.h"\n', encoding="utf-8")
            host_c = tdp / "host.c"
            host_c.write_text(SOC_HOST_C, encoding="utf-8")

            for soc in ALL_SOC_FAMILIES:
                with self.subTest(soc=soc):
                    src = SILICON / f"{soc}/Library/MemoryInitPeiLib/MemoryInitPeiLib.c"
                    exe = tdp / f"mem_{soc}"
                    cmd = [
                        "clang", "-std=c17", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-parameter",
                        "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                        f"-I{inc}", f"-I{tdp}",
                        f"-I{SILICON / 'AppleSiliconPkg/Include'}",
                        f"-I{SILICON / f'{soc}/Include'}",
                        "-include", str(tdp / "soc_host.h"),
                        str(src),
                        str(SILICON / "AppleSiliconPkg/Library/NtasiWirelessReservationLib/NtasiWirelessReservationLib.c"),
                        str(host_c), "-o", str(exe),
                    ]
                    comp = subprocess.run(cmd, text=True, capture_output=True)
                    self.assertEqual(comp.returncode, 0, f"{soc} compile failed:\n{comp.stderr}")
                    run = subprocess.run([str(exe)], text=True, capture_output=True)
                    self.assertEqual(run.returncode, 0, f"{soc} run failed:\n{run.stderr}")
                    self.assertEqual(json.loads(run.stdout.strip())["result"], "passed")


if __name__ == "__main__":
    unittest.main()
