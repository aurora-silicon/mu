#!/usr/bin/env python3
# Copyright (c) 2026 Aurora Silicon

"""The generated MMIO windows match the device tree, and the tables match them.

Tools/dtwindows.py reads Asahi's vendored device trees and emits
Include/Platform/Ntasi<Machine>Windows.h. Two things can go wrong and both are
silent, so both are checked here:

  1. Someone edits the vendored .dtsi (or bumps it) and forgets to regenerate.
  2. Someone edits the generated header by hand.

Either shows up as `dtwindows.py check` reporting a stale file.

The third test is the one that mattered when this was written: the twelve windows
in mNtasiMcaWindows must stay in _CRS order, because AppleMcaAudio indexes them.
Ten come from the tree and two are sub-page slices no node describes, so the
order is a mix of macro references and literals and is easy to get wrong.

The last test keeps MCA0 and the keyboard backlight apart: both need words from
the pmgr_east page, and Windows refuses to start one of them if they overlap.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TOOL = REPO / "Tools/dtwindows.py"
GENERATED = REPO / "Silicon/Apple/AppleSiliconPkg/Include/Platform/NtasiJ414sWindows.h"
TABLE = REPO / "Silicon/Apple/AppleSiliconPkg/Include/Platform/NtasiMediaJ414s.h"
KBL = REPO / "Platform/J414sBoardPkg/AcpiTables/KBL.asl"

# _CRS order, as AppleMcaAudio indexes it. Recorded when the windows moved from
# hand-transcribed literals to generated macros; every one was byte-identical.
EXPECTED_MCA = [
    (0x39B600000, 0x10000),   # 0 MCA cluster registers
    (0x39B500000, 0x20000),   # 1 MCA switch / DMA glue
    (0x39B400000, 0x34000),   # 2 ADMAC
    (0x28E03C000, 0x14000),   # 3 NCO
    (0x290280208, 0x001A4),   # 4 pmgr_east PS slice     (authored, sub-page)
    (0x39B044000, 0x04000),   # 5 i2c1
    (0x39B04C000, 0x04000),   # 6 i2c3
    (0x39B028000, 0x04000),   # 7 pinctrl_ap
    (0x28E03807C, 0x00018),   # 8 mca-switch clock mux   (authored, sub-page)
    (0x39B048000, 0x04000),   # 9 i2c2
    (0x29E1F0000, 0x04000),   # 10 pinctrl_nub
    (0x39B008000, 0x04000),   # 11 sio_dart
]


def load_tool():
    spec = importlib.util.spec_from_file_location("dtwindows", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def macros() -> dict[str, tuple[int, int]]:
    text = GENERATED.read_text(encoding="utf-8")
    return {
        name: (int(base, 16), int(size, 16))
        for name, base, size in re.findall(
            r'#define\s+(NTASI_J414S_W_\w+)\s+\{\s*0x([0-9A-Fa-f]+)ULL,'
            r'\s*0x([0-9A-Fa-f]+)ULL\s*\}', text)
    }


def table_windows() -> list[tuple[int, int]]:
    text = TABLE.read_text(encoding="utf-8")
    body = text[text.index("mNtasiMcaWindows[] = {"):]
    body = body[: body.index("};")]
    known, out = macros(), []
    for line in body.splitlines():
        literal = re.search(r'\{\s*0x([0-9A-Fa-f]+)ULL,\s*0x([0-9A-Fa-f]+)ULL\s*\}', line)
        if literal:
            out.append((int(literal.group(1), 16), int(literal.group(2), 16)))
            continue
        reference = re.search(r'(NTASI_J414S_W_\w+)\s*,', line)
        if reference:
            out.append(known[reference.group(1)])
    return out


def keyboard_windows() -> list[tuple[int, int]]:
    """KBL0's windows as (base, size), read from its preprocessed five-QWORD descriptors."""
    inc = REPO / "Silicon/Apple/AppleSiliconPkg/Include"
    pp = subprocess.run(
        ["clang", "-E", "-P", "-x", "c", f"-I{inc}", f"-I{KBL.parent}", str(KBL)],
        capture_output=True, text=True, check=True,
    )
    text = pp.stdout
    text = text[text.index("DefinitionBlock"):]
    out = []
    for body in re.findall(r'QWordMemory\s*\((.*?)\)', text, re.S):
        values = [int(value, 16) for value in re.findall(r'0x([0-9A-Fa-f]+)', body)]
        _, first, last, _, size = values
        assert last - first + 1 == size, f"KBL0 window {first:#x} disagrees with its length"
        out.append((first, size))
    return out


class DeviceTreeWindowTests(unittest.TestCase):
    def test_generated_headers_are_not_stale(self):
        done = subprocess.run([sys.executable, str(TOOL), "check"],
                              capture_output=True, text=True, cwd=REPO)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_every_generated_window_comes_from_a_device_tree_node(self):
        resolved = {(base, size) for _, _, _, base, size in load_tool().resolve("j414s")["Mca"]}
        for name, window in macros().items():
            with self.subTest(macro=name):
                self.assertIn(window, resolved)

    def test_the_crs_table_keeps_its_order(self):
        self.assertEqual(table_windows(), EXPECTED_MCA)

    def test_the_two_authored_windows_are_not_device_tree_nodes(self):
        """If a node ever describes them, they should stop being literals."""
        resolved = {base for _, _, _, base, _ in load_tool().resolve("j414s")["Mca"]}
        for base in (0x290280208, 0x28E03807C):
            with self.subTest(window=hex(base)):
                self.assertNotIn(base, resolved)

    def test_audio_and_keyboard_backlight_windows_do_not_overlap(self):
        keyboard = keyboard_windows()
        self.assertEqual(len(keyboard), 2)
        for base, size in table_windows():
            for kbl_base, kbl_size in keyboard:
                with self.subTest(mca=hex(base), kbl=hex(kbl_base)):
                    self.assertTrue(base + size <= kbl_base or kbl_base + kbl_size <= base)


if __name__ == "__main__":
    unittest.main()
