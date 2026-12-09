#!/usr/bin/env python3
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: MIT

"""Compile and run the host-side test of the ANS SART handoff.

Tests/test_ans_sart_handoff.c runs the production functions of
AppleNANDStorageDxe.c, copied verbatim into a temporary include file, with the
real Shared/AppleSart*Core.c. It checks that iBoot's DMA grants survive
ExitBootServices only over memory nothing in the OS uses. A grant that is too
wide does not stop a boot, so a hardware run alone does not cover this.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
SOURCE = REPO / "Tests" / "test_ans_sart_handoff.c"
DRIVER = REPO / "Silicon/Apple/AppleSiliconPkg/Drivers/AppleNANDStorageDxe"
FIRST = "#if !defined (APPLE_ANS_QEMU_TEST)\nSTATIC BOOLEAN\nAnsMemoryTypePersistsIntoOs ("
LAST = "STATIC int\nAnsCloseSartForOs ("
CASES = 9


def _find_host_cc() -> str:
    for candidate in ("cc", "clang", "gcc"):
        path = shutil.which(candidate)
        if path:
            return path
    raise unittest.SkipTest("no host C compiler (cc/clang/gcc) found on PATH")


class TestAnsSartHandoff(unittest.TestCase):
    def test_iboot_grants_only_survive_over_memory_the_os_does_not_use(self) -> None:
        compiler = _find_host_cc()
        driver = (DRIVER / "AppleNANDStorageDxe.c").read_text(encoding="utf-8")
        start = driver.index(FIRST)
        end = driver.index("\n}\n", driver.index(LAST, start)) + 3
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "ans_sart_handoff.inc").write_text(driver[start:end], encoding="utf-8")
            binary = Path(tmp) / "test_ans_sart_handoff"
            build = subprocess.run(
                [
                    compiler, "-std=c11", "-Wall", "-Wextra", "-Werror",
                    "-I", tmp, "-I", str(DRIVER / "Shared"), str(SOURCE),
                    str(DRIVER / "Shared/AppleSartCore.c"),
                    str(DRIVER / "Shared/AppleSartRuntimeCore.c"),
                    "-o", str(binary),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            run = subprocess.run([str(binary)], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(run.stdout.count("PASS: "), CASES, run.stdout)

    def test_the_driver_goes_through_the_tested_functions(self) -> None:
        driver = (DRIVER / "AppleNANDStorageDxe.c").read_text(encoding="utf-8")
        start = driver.index("\nAnsExitBootServices (\n  IN EFI_EVENT")
        handler = driver[start:driver.index("\n}\n", start)]
        self.assertEqual(handler.count("AnsCloseSartForOs ("), 1)
        self.assertNotIn("ntasi_sart_runtime_", handler)
        self.assertEqual(len(re.findall(r"InheritedSartMemoryReserved\s*=[^=]", driver)), 1)
        self.assertRegex(
            driver,
            r"Status = AnsReserveInheritedSartMemory \(Device\);\s*"
            r"Device->InheritedSartMemoryReserved = EFI_ERROR \(Status\) \? FALSE : TRUE;",
        )


if __name__ == "__main__":
    unittest.main()
