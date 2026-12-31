# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The reserved boot handoff must not move when the device tree grows by a page.

Windows refuses to resume from hibernation when the firmware memory map changed.
The reservation ended at the page after the device tree, so a tree that was one
page longer at the next cold boot moved the end of a reserved range. A family
that sets APPLE_MEMINIT_FIXED_ADT_WINDOW_SIZE reserves the whole window that
devtree_size may use, and falls back to the exact end when the window does not
fit.
"""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

SILICON = Path(__file__).resolve().parents[1] / "Silicon/Apple"
COMMON = SILICON / "AppleSiliconPkg/Include/Library/AppleMemoryInitPeiCommon.c.inc"
T8142 = SILICON / "T8142FamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.c"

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
static BOOLEAN ReserveMemoryRegion(UINT64 Base, UINT64 Size) { gBase = Base; gSize = Size; return TRUE; }
"""

MAIN = r"""
#define MB 0x100000ULL
/* The end of the reservation, as an offset from the device tree; 0 = refused. */
static UINT64 End(uint32_t Tree, UINT64 Memory, UINT64 Uefi, UINT64 Fd, UINT64 FdSize) {
  UINT64 Adt = Pcd(1);
  ((struct boot_args *)gRam)->devtree_size = Tree;
  gFd = Adt + Fd; gSize = 0;
  if (ReserveBootHandoff(Adt + Memory, gFd + FdSize, Adt + Uefi, MB) != EFI_SUCCESS) return 0;
  assert(gBase == Pcd(0));
  return gBase + gSize - Adt;
}
int main(void) {
  /* One page more or less in the tree does not move the end. */
  assert(End(0x7c290, 64 * MB, 32 * MB, 16 * MB, MB) == WINDOW);
  assert(End(0x7d290, 64 * MB, 32 * MB, 16 * MB, MB) == WINDOW);
  assert(End(0x400000, 64 * MB, 32 * MB, 16 * MB, MB) == WINDOW);
  /* The window may touch its neighbours but not enter them. */
  assert(End(0x7c290, 64 * MB, 32 * MB, 4 * MB, MB) == WINDOW);
  assert(End(0x7c290, 64 * MB, 32 * MB, 3 * MB, MB) == 0x7d000);
  assert(End(0x7c290, 64 * MB, 4 * MB, 16 * MB, MB) == WINDOW);
  assert(End(0x7c290, 64 * MB, 3 * MB, 16 * MB, MB) == 0x7d000);
  assert(End(0x7c290, 4 * MB, 32 * MB, 16 * MB, MB) == WINDOW);
  assert(End(0x7c290, 3 * MB, 32 * MB, 16 * MB, MB) == 0x7d000);
  /* A tree that is too long, or that itself collides, is still refused. */
  assert(End(0x400001, 64 * MB, 32 * MB, 16 * MB, MB) == 0);
  assert(End(0x200000, 64 * MB, 1 * MB, 16 * MB, MB) == 0);
  return 0;
}
"""


class FixedAdtWindow(unittest.TestCase):
    def test_reservation(self):
        body = re.search(r"^STATIC EFI_STATUS\nReserveBootHandoff \(.*?^\}\n", COMMON.read_text(), re.M | re.S)
        size = re.search(r"^#define APPLE_MEMINIT_FIXED_ADT_WINDOW_SIZE\s+(\w+)", T8142.read_text(), re.M)
        self.assertIsNotNone(body)
        self.assertIsNotNone(size)
        define = f"#define APPLE_MEMINIT_FIXED_ADT_WINDOW_SIZE {size.group(1)}\n#define WINDOW {size.group(1)}\n"
        with tempfile.TemporaryDirectory() as tmp:
            src, exe = Path(tmp, "window.c"), Path(tmp, "window")
            src.write_text(define + FAKE + body.group(0) + MAIN)
            subprocess.run(["clang", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            str(src), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    unittest.main()
