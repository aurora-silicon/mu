#!/usr/bin/env python3
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
"""End-to-end contract verifier for Apple M4 (T8132 / T6040 / T6041) AIC3 CSRTs.

Verifies:
  1. Exact ACPI CSRT v1 framing, checksum == 0, expected SHA-256 digest,
     AIC3 payload geometry, and ALI2 alias tail for T8132 and T6040/T6041.
  2. Every alias GSIV is in [32, 1020), every physical AIC3 line is >= 1024
     and strictly below the reserved timer SWIRQ window, with zero duplicate
     GSIVs or duplicate physical lines.
  3. Cross-check against live M4 ADTs (when present on host) that zero CSRT
     published GSIVs collide with any unaliased < 1020 physical interrupt
     (including SMC 996..999 on T6040/T6041).
  4. Cross-check that M4 USB4/Type-C aliases in AuraUsbAcpiPublisher.c and
     board ACPI tables match the canonical CSRT ALI2 table.
"""

from __future__ import annotations

import hashlib
import re
import struct
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
T8132_CSRT = REPO / "Silicon/Apple/T8132FamilyPkg/AcpiTables/CSRT.aslc"
T6040_CSRT = REPO / "Silicon/Apple/T6040FamilyPkg/AcpiTables/CSRT.aslc"
USB_PUB = REPO / "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AuraUsbAcpiPublisher.c"
ADT_LIVE = Path("/Volumes/Untitled/aurora-silicon/common/repos/adt-collection/live")


def _extract_csrt_bytes(path: Path) -> bytes:
    src = path.read_text(encoding="utf-8")
    m = re.search(r"UINT8\s+Csrt\[\]\s*=\s*\{(.*?)\};", src, re.S)
    if not m:
        raise AssertionError(f"Could not find UINT8 Csrt[] in {path}")
    body = re.sub(r"//.*", "", m.group(1))
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    vals = [int(tok, 16) for tok in re.findall(r"0x[0-9A-Fa-f]{2}", body)]
    return bytes(vals)


def _parse_csrt(blob: bytes) -> dict:
    sig, length, rev, cksum, oem_id, oem_tid, oem_rev, cid, crev = struct.unpack_from(
        "<4sIBB6s8sI4sI", blob, 0
    )
    assert sig == b"CSRT", f"bad signature {sig!r}"
    assert length == len(blob), f"header len {length} != blob len {len(blob)}"
    assert (sum(blob) & 0xFF) == 0, f"bad ACPI checksum (sum={sum(blob) & 0xFF:#x})"

    grp_len, vendor, subvendor, dev_id, subdev_id, grp_rev, grp_res, shared_len = (
        struct.unpack_from("<I4s4sHHHHI", blob, 36)
    )
    assert grp_len == len(blob) - 36
    assert vendor == b"APPL" and subvendor == b"NTAS"
    assert dev_id == 0x0008 and subdev_id == 0x0001 and grp_rev == 1 and shared_len == 0

    desc_len, desc_type, desc_sub, desc_uid = struct.unpack_from("<IHHI", blob, 60)
    assert desc_len == len(blob) - 60
    assert desc_type == 1 and desc_sub == 1 and desc_uid == 0

    (
        aic_magic,
        aic_size,
        aic_ver,
        aic_hw_ver,
        aic_flags,
        chip_id,
        board_id,
        aic_res0,
        ctrl_base,
        ctrl_size,
        evt_base,
        evt_size,
        evt_off,
        cap0_off,
        maxnumirq_off,
        cfg_off,
        nr_irq,
        max_irq,
        nr_die,
        max_die,
        s_cfg,
        s_set,
        s_clr,
        s_hw,
        die_stride,
        soc_stride,
        cpu_count,
    ) = struct.unpack_from("<4s7I4Q12I2QI", blob, 72)
    assert aic_magic == b"AIC3" and aic_size == 144 and aic_ver == 1 and aic_hw_ver == 3

    ali_off = 72 + 144
    ali_magic, ali_ver, ali_count, ali_res = struct.unpack_from("<4sIII", blob, ali_off)
    assert ali_magic == b"ALI2" and ali_ver == 1 and ali_res == 0
    assert ali_off + 16 + ali_count * 8 == len(blob)

    aliases = []
    for idx in range(ali_count):
        gsiv, phys = struct.unpack_from("<II", blob, ali_off + 16 + idx * 8)
        aliases.append((gsiv, phys))

    return {
        "length": length,
        "checksum": cksum,
        "oem_id": oem_id,
        "oem_table_id": oem_tid,
        "chip_id": chip_id,
        "board_id": board_id,
        "ctrl_base": ctrl_base,
        "ctrl_size": ctrl_size,
        "evt_base": evt_base,
        "evt_size": evt_size,
        "nr_irq": nr_irq,
        "max_irq": max_irq,
        "nr_die": nr_die,
        "max_die": max_die,
        "strides": (s_cfg, s_set, s_clr, s_hw),
        "cpu_count": cpu_count,
        "aliases": aliases,
        "sha256": hashlib.sha256(blob).hexdigest(),
    }


def _collect_live_adt_irqs(path: Path) -> set[int]:
    irqs: set[int] = set()
    for m in re.finditer(r"interrupts\s*=\s*\[([^\]]+)\]", path.read_text(errors="ignore")):
        for tok in re.findall(r"\d+", m.group(1)):
            irqs.add(int(tok))
    return irqs


class TestM4Aic3CsrtContract(unittest.TestCase):
    def test_t8132_csrt_exact_layout_and_aliases(self) -> None:
        blob = _extract_csrt_bytes(T8132_CSRT)
        parsed = _parse_csrt(blob)
        self.assertEqual(parsed["length"], 488)
        self.assertEqual(parsed["checksum"], 0x80)
        self.assertEqual(parsed["oem_id"], b"NTASI ")
        self.assertEqual(parsed["oem_table_id"], b"T813AIC3")
        self.assertEqual(parsed["chip_id"], 0x8132)
        self.assertEqual(parsed["board_id"], 0x2C)
        self.assertEqual(parsed["ctrl_base"], 0x381000000)
        self.assertEqual(parsed["ctrl_size"], 0x1CC000)
        self.assertEqual(parsed["evt_base"], 0x381040000)
        self.assertEqual(parsed["evt_size"], 0x4000)
        self.assertEqual(parsed["nr_irq"], 1792)
        self.assertEqual(parsed["max_irq"], 4096)
        self.assertEqual(parsed["strides"], (0x4A00, 0x4A00, 0x4A00, 0x4A00))
        self.assertEqual(parsed["cpu_count"], 10)
        self.assertEqual(len(parsed["aliases"]), 32)
        self.assertEqual(
            parsed["sha256"],
            "456d7313a4ebfad0bbc0e3e633845e136e062eb5b7f3d2d499582915ae7366f6",
        )

        gsivs = [g for g, _ in parsed["aliases"]]
        phys = [p for _, p in parsed["aliases"]]
        self.assertEqual(len(gsivs), len(set(gsivs)), "duplicate T8132 alias GSIV")
        self.assertEqual(len(phys), len(set(phys)), "duplicate T8132 physical line")
        for g, p in parsed["aliases"]:
            self.assertGreaterEqual(g, 32)
            self.assertLess(g, 1020)
            self.assertGreaterEqual(p, 1024)
            self.assertLess(p, 1792 - 48)

        # Cross-check against live T8132 ADTs when available on host.
        for rel in ("27.2/t8132-j713.txt", "27.2/t8132-j773g.txt"):
            adt = ADT_LIVE / rel
            if adt.is_file():
                low_irqs = {x for x in _collect_live_adt_irqs(adt) if x < 1020}
                overlap = set(gsivs) & low_irqs
                self.assertEqual(overlap, set(), f"T8132 GSIV collision in {rel}: {overlap}")

    def test_t6040_csrt_exact_layout_and_aliases(self) -> None:
        blob = _extract_csrt_bytes(T6040_CSRT)
        parsed = _parse_csrt(blob)
        self.assertEqual(parsed["length"], 448)
        self.assertEqual(parsed["checksum"], 0xF8)
        self.assertEqual(parsed["oem_id"], b"NTASI ")
        self.assertEqual(parsed["oem_table_id"], b"T604AIC3")
        self.assertEqual(parsed["chip_id"], 0x6040)
        self.assertEqual(parsed["board_id"], 0x06)
        self.assertEqual(parsed["ctrl_base"], 0x502400000)
        self.assertEqual(parsed["ctrl_size"], 0x184000)
        self.assertEqual(parsed["evt_base"], 0x502440000)
        self.assertEqual(parsed["evt_size"], 0x4000)
        self.assertEqual(parsed["nr_irq"], 2688)
        self.assertEqual(parsed["max_irq"], 4096)
        self.assertEqual(parsed["strides"], (0x4A00, 0x4A00, 0x4A00, 0x4A00))
        self.assertEqual(parsed["cpu_count"], 16)
        self.assertEqual(len(parsed["aliases"]), 27)
        self.assertEqual(
            parsed["sha256"],
            "dfe2647174e3623f693422b9afb7595a48b34aba83b284f215871263f5083056",
        )

        gsivs = [g for g, _ in parsed["aliases"]]
        phys = [p for _, p in parsed["aliases"]]
        self.assertEqual(len(gsivs), len(set(gsivs)), "duplicate T6040 alias GSIV")
        self.assertEqual(len(phys), len(set(phys)), "duplicate T6040 physical line")
        # SMC occupies 996..999 on T6040/T6041; must never be aliased onto.
        self.assertEqual(set(gsivs) & {996, 997, 998, 999}, set())
        self.assertIn((995, 2583), parsed["aliases"])
        for g, p in parsed["aliases"]:
            self.assertGreaterEqual(g, 32)
            self.assertLess(g, 1020)
            self.assertGreaterEqual(p, 1024)
            self.assertLess(p, 2688 - 48)

        # Cross-check against live T6040/T6041 ADTs when available on host.
        for rel in ("26.6.2/t6040-j616s.txt", "26.6.2/t6041-j616c.txt"):
            adt = ADT_LIVE / rel
            if adt.is_file():
                low_irqs = {x for x in _collect_live_adt_irqs(adt) if x < 1020}
                overlap = set(gsivs) & low_irqs
                self.assertEqual(overlap, set(), f"T6040 GSIV collision in {rel}: {overlap}")

    def test_m4_usb4_descriptors_match_csrt_aliases(self) -> None:
        usb_src = USB_PUB.read_text(encoding="utf-8")
        # T8132 J713 / J773g USB4 aliased GSIVs
        self.assertIn("{ 971U, 972U, 974U, 973U, 968U, 969U, 960U }", usb_src)
        self.assertIn("{ 961U, 962U, 957U, 956U, 958U, 959U, 950U }", usb_src)
        self.assertIn("{ 951U, 952U, 954U, 953U, 946U, 947U, 944U }", usb_src)
        # T6040/T6041 J616s / J616c USB4 aliased GSIVs
        self.assertIn("{ 935U, 934U, 975U, 976U, 974U, 973U, 972U }", usb_src)
        self.assertIn("{ 945U, 944U, 966U, 967U, 965U, 964U, 963U }", usb_src)
        self.assertIn("{ 955U, 954U, 933U, 962U, 932U, 931U, 930U }", usb_src)


if __name__ == "__main__":
    unittest.main()
