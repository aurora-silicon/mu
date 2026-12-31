#!/usr/bin/env python3
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent

"""Compile parts of AuraDcpExtAcpiPublisher.c on the host against a small device tree.

Wanted: every window and the interrupt come from the tree, and a port that lacks any node, register, power domain or
interrupt has no audio instead of a guessed address. Devices only for the display engine the drivers know, and an
error of a table reaches the caller.
"""

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SOURCE = REPO / "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AuraDcpExtAcpiPublisher.c"

STUB = r"""
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define STATIC static
#define CONST const
#define IN
#define OUT
#define TRUE 1
#define FALSE 0
#define MAX_UINT64 UINT64_MAX
#define EFI_ERROR(s) ((s) != 0)
typedef unsigned char BOOLEAN; typedef char CHAR8; typedef uint32_t UINT32; typedef uint64_t UINT64; typedef size_t UINTN; typedef int EFI_STATUS;
typedef struct { const char *name; UINT64 reg[2][2]; UINT32 irq; } dt_node_t;
static dt_node_t Tree[6]; static const char *Drop = "";
static void AsciiSPrint(char *b, size_t n, const char *f, ...) { va_list a; va_start(a, f); vsnprintf(b, n, f, a); va_end(a); }
static dt_node_t *dt_get(const char *n) { for (int i = 0; i < 6; i++) if (Tree[i].name && !strcmp(Tree[i].name, n) && strcmp(Drop, n)) return &Tree[i]; return NULL; }
static int dt_node_reg(dt_node_t *n, UINT32 i, UINT64 *a, UINT64 *s) { if (!n || i > 1 || !n->reg[i][1]) return 1; *a = n->reg[i][0]; *s = n->reg[i][1]; return 0; }
static void *dt_node_prop(dt_node_t *n, const char *p, UINTN *l) { if (strcmp(p, "interrupts") || !n->irq) return NULL; *l = 4; return &n->irq; }
static EFI_STATUS AppleAnsPmgrResolveDomain(const char *t, const char *n, UINT64 *a) { (void)t; if (!strcmp(Drop, n)) return 1;
  if (!strcmp(n, "DISPEXT0_ADMA")) { *a = 0x700420; return 0; } if (!strcmp(n, "DISPEXT1_ADMA")) { *a = 0x7003b0; return 0; } return 1; }
"""

MAIN = r"""
static void Fill(void) {
  dt_node_t t[6] = {
    { "admac-dispext0", { { 0x140000, 0x24000 } }, 894 }, { "dart-dispext0-isoc", { { 0x180000, 0x20000 } }, 895 },
    { "admac-dispext0-ced-ssw", { { 0x2f4000, 0x4000 }, { 0x1a0000, 0x4000 } }, 896 },
    { "admac-dispext1", { { 0x9140000, 0x24000 } }, 969 }, { "dart-dispext1-isoc", { { 0x9180000, 0x20000 } }, 970 },
    { "admac-dispext1-ced-ssw", { { 0x92f4000, 0x4000 }, { 0x91a0000, 0x4000 } }, 971 } };
  memcpy(Tree, t, sizeof t); Drop = "";
}
#define WANT(c) do { if (!(c)) { printf("line %d: %s\n", __LINE__, #c); return 1; } } while (0)
int main(void) {
  static const UINT64 want[2][5][2] = {
    { { 0x140000, 0x24000 }, { 0x180000, 0x20000 }, { 0x2f4000, 0x4000 }, { 0x1a0000, 0x4000 }, { 0x700420, 4 } },
    { { 0x9140000, 0x24000 }, { 0x9180000, 0x20000 }, { 0x92f4000, 0x4000 }, { 0x91a0000, 0x4000 }, { 0x7003b0, 4 } } };
  static const char *gone[] = { "admac-dispext0", "dart-dispext0-isoc", "admac-dispext0-ced-ssw", "DISPEXT0_ADMA" };
  DPE_AUDIO_PORT a;
  for (int p = 0; p < 2; p++) {
    Fill(); memset(&a, 0, sizeof a); WANT(ReadDpAudioPort(p, &a)); WANT(a.Gsiv == (p ? 969 : 894));
    for (int i = 0; i < 5; i++) { WANT(a.Wins[i].Base == want[p][i][0]); WANT(a.Wins[i].Size == want[p][i][1]); }
  }
  for (int i = 0; i < 4; i++) { Fill(); Drop = gone[i]; memset(&a, 0, sizeof a); WANT(!ReadDpAudioPort(0, &a)); WANT(ReadDpAudioPort(1, &a)); }
  Fill(); Tree[2].reg[1][1] = 0; WANT(!ReadDpAudioPort(0, &a)); /* no switch window */
  Fill(); Tree[0].irq = 0; WANT(!ReadDpAudioPort(0, &a));
  Fill(); Tree[1].reg[0][0] = 0; WANT(!ReadDpAudioPort(0, &a)); /* an address of 0 */
  Fill(); Tree[1].reg[0][0] = MAX_UINT64 - 0xffff; WANT(!ReadDpAudioPort(0, &a)); /* a window past the end of the address space */
  Fill(); WANT(!ReadDpAudioPort(2, &a)); /* no such port */
  puts("ok"); return 0;
}
"""


INSTALL_STUB = r"""
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define STATIC static
#define CONST const
#define IN
#define TRUE 1
#define FALSE 0
#define EFI_ERROR(s) ((s) != 0)
#define EFI_SUCCESS 0
#define EFI_NOT_FOUND 14
#define EFI_OUT_OF_RESOURCES 9
#define EFI_SIZE_TO_PAGES(s) ((s) >> 12)
#define AURA_DPAU_HANDOFF_SIZE 0x10000
#define DEBUG(x)
#define ZeroMem(b, n) memset(b, 0, n)
#define CompareMem memcmp
#define AsciiStrSize(s) (strlen(s) + 1)
typedef unsigned char BOOLEAN; typedef char CHAR8; typedef uint32_t UINT32; typedef uint64_t UINT64; typedef size_t UINTN; typedef int EFI_STATUS;
typedef int EFI_ACPI_TABLE_PROTOCOL; typedef int DPE_AUDIO_PORT;
typedef struct { const char *name, *compat; size_t len; } dt_node_t;
static dt_node_t Tree[4]; static int NoAudio, NoPage, BadDisplay, BadAudio; static UINT32 Display, Audible; static int Pages;
static void AsciiSPrint(char *b, size_t n, const char *f, ...) { va_list a; va_start(a, f); vsnprintf(b, n, f, a); va_end(a); }
static dt_node_t *dt_get(const char *n) { for (int i = 0; i < 4; i++) if (Tree[i].name && !strcmp(Tree[i].name, n)) return &Tree[i]; return NULL; }
static const void *dt_node_prop(dt_node_t *n, const char *p, UINTN *l) { if (strcmp(p, "compatible") || !n->compat) return NULL; *l = n->len; return n->compat; }
static BOOLEAN ReadDpAudioPort(UINT32 p, DPE_AUDIO_PORT *a) { (void)a; return !(NoAudio & (1 << p)); }
static UINT64 BuildDpAudioHandoff(UINT32 m) { (void)m; if (NoPage) return 0; Pages += 16; return 0x1000; }
static EFI_STATUS InstallDcpExtSsdt(EFI_ACPI_TABLE_PROTOCOL *t, UINT32 m) { (void)t; if (BadDisplay) return BadDisplay; Display = m; return 0; }
static EFI_STATUS InstallDpAudioSsdt(EFI_ACPI_TABLE_PROTOCOL *t, UINT32 m, const DPE_AUDIO_PORT *a, UINT64 h) { (void)t; (void)a; (void)h; if (BadAudio) return BadAudio; Audible = m; return 0; }
static EFI_STATUS Free(UINT64 a, UINTN n) { (void)a; Pages -= (int)n; return 0; }
static struct { EFI_STATUS (*FreePages)(UINT64, UINTN); } Services = { Free }, *gBS = &Services;
"""

INSTALL_MAIN = r"""
#define LIST(s) s, sizeof(s)
static EFI_STATUS Run(const char *c0, size_t l0, const char *c1, size_t l1) {
  dt_node_t t[4] = { { "dcpext0", 0, 0 }, { "dispext0", c0, l0 }, { "dcpext1", 0, 0 }, { "dispext1", c1, l1 } };
  memcpy(Tree, t, sizeof t); Display = Audible = 0; Pages = 0;
  return AuraInstallDcpExtTables(NULL);
}
#define T8142 LIST("dispext0,t8142"), LIST("dispext1,t8142")
#define WANT(c) do { if (!(c)) { printf("line %d: %s\n", __LINE__, #c); return 1; } } while (0)
int main(void) {
  WANT(Run(T8142) == 0 && Display == 3 && Audible == 3 && Pages == 16);
  /* other chips have the same names, and one of them the same coprocessor */
  WANT(Run(LIST("dispext0,t8132"), LIST("dispext1,t8132")) == EFI_NOT_FOUND && !Display && !Audible);
  WANT(Run(LIST("dispext0,t81420"), LIST("xdispext1,t8142")) == EFI_NOT_FOUND);
  WANT(Run("dispext0,t8142", 14, NULL, 0) == EFI_NOT_FOUND); /* not terminated */
  WANT(Run(LIST("dispext0,t9999\0dispext0,t8142"), NULL, 0) == 0 && Display == 1 && Audible == 1);
  NoAudio = 1; WANT(Run(T8142) == 0 && Display == 3 && Audible == 2);
  NoAudio = 3; WANT(Run(T8142) == 0 && Display == 3 && !Audible && !Pages); NoAudio = 0;
  /* errors reach the caller, and nothing stays reserved for a table that is not there */
  BadDisplay = 7; WANT(Run(T8142) == 7 && !Audible && !Pages); BadDisplay = 0;
  NoPage = 1; WANT(Run(T8142) == EFI_OUT_OF_RESOURCES && Display == 3 && !Audible); NoPage = 0;
  BadAudio = 5; WANT(Run(T8142) == 5 && Display == 3 && !Audible && !Pages);
  puts("ok"); return 0;
}
"""


def run(test, code):
    compiler = shutil.which("clang") or shutil.which("cc")
    test.assertIsNotNone(compiler, "no C compiler")
    with tempfile.TemporaryDirectory() as folder:
        source, program = Path(folder, "t.c"), Path(folder, "t")
        source.write_text(code)
        subprocess.run([compiler, "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined", "-g", "-o", str(program), str(source)], check=True)
        done = subprocess.run([str(program)], capture_output=True, text=True)
    test.assertEqual((done.returncode, done.stdout), (0, "ok\n"), done.stdout + done.stderr)


class ExternalDisplayAudio(unittest.TestCase):
    def test_every_address_comes_from_the_tree(self):
        text = SOURCE.read_text()
        types = re.search(r"typedef struct _DPE_MMIO_WIN \{.*?\} DPE_MMIO_WIN;", text, re.S).group(0)
        body = text[text.index("#define DPE_AUDIO_WINDOWS"):text.index("STATIC\nEFI_STATUS\nAddDpeMmioRes (")]
        run(self, STUB + types + "\n" + body + MAIN)

    def test_devices_only_for_the_known_display_engine(self):
        text = SOURCE.read_text()
        run(self, INSTALL_STUB + text[text.index("STATIC\nBOOLEAN\nDcpExtPortPresent ("):] + INSTALL_MAIN)

    def test_no_fixed_hardware_address(self):
        self.assertIsNone(re.search(r"0x0*[0-9A-Fa-f]{9,}U?L?L?\b", SOURCE.read_text()))


if __name__ == "__main__":
    unittest.main()
