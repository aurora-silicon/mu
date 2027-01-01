#!/usr/bin/env python3
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent

"""Compile and run host regression tests for ESP bios.cfg -> NVRAM sync.

DeviceBootManagerLib reads \\EFI\\Aurora\\bios.cfg before UEFI NVRAM, while
GraphicsConsoleDxe, MsBootPolicy, and MsBootPolicyLib read only UEFI NVRAM via
AuroraReadBiosConfigFromNvram(). When bios.cfg is edited offline (for example
setting BootSplashLogo=0 from Windows) or nvram_{a,b}.bin lacks
AuroraBiosConfig, those NVRAM-only readers fall back to defaults or stale data.

This suite checks both:
1. The exact sync helper in AuroraBiosConfigRead.h under ASan/UBSan.
2. DeviceBootManagerLib.c wiring: internal ESP preference over removable media,
   one-shot mirroring into NVRAM via AuroraSyncEspBiosConfigToNvramWithOps(),
   and boot ordering after AuroraLoadPersistentNvramFromEsp().
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SOURCE = REPO / "Tests" / "test_bios_config_nvram_sync.c"
HEADER = REPO / "Silicon/Apple/AppleSiliconPkg/Include/AuroraBiosConfigRead.h"
BDS_LIB = (
    REPO
    / "Silicon/Apple/AppleSiliconPkg/Library/DeviceBootManagerLib/DeviceBootManagerLib.c"
)


def _find_host_cc() -> str:
    for candidate in ("clang", "cc", "gcc"):
        path = shutil.which(candidate)
        if path:
            return path
    raise unittest.SkipTest("no host C compiler (clang/cc/gcc) found on PATH")


class TestBiosConfigNvramSync(unittest.TestCase):
    def test_bds_wires_internal_esp_mirror_helper(self) -> None:
        bds = BDS_LIB.read_text(encoding="utf-8")
        inf = BDS_LIB.with_name("DeviceBootManagerLib.inf").read_text(encoding="utf-8")
        self.assertIn("#include <AuroraBiosConfigRead.h>", bds)
        self.assertIn("#include <Guid/Gpt.h>", bds)
        self.assertIn("#include <Protocol/PartitionInfo.h>", bds)
        self.assertIn("gEfiPartTypeSystemPartGuid", inf)
        self.assertIn("gEfiPartitionInfoProtocolGuid", inf)
        self.assertIn("AuroraSyncEspBiosConfigToNvramWithOps (EspCfg, &Ops)", bds)
        self.assertIn("AuroraIsHandleInternalGptEsp (Handles[I]) != InternalGptEspOnly", bds)
        self.assertIn("AuroraLoadBiosConfigWithOps (Cfg, &Ops, &mEspBiosConfigSyncedToNvram)", bds)
        # Enforce AppleEspNvramDxe InspectVolumeCandidate exclusions (RAM-disk, CDROM, FV, USB, SD, eMMC, GPT ESP).
        for token in (
            "gEfiPartitionInfoProtocolGuid",
            "gEfiPartTypeSystemPartGuid",
            "MEDIA_RAM_DISK_DP",
            "MEDIA_CDROM_DP",
            "MEDIA_PIWG_FW_VOL_DP",
            "MSG_SD_DP",
            "MSG_EMMC_DP",
            "MSG_USB_DP",
            "AuroraIsInternalGptEspCandidate",
        ):
            self.assertIn(token, bds, token)

        before_console = bds.split("\nDeviceBootManagerBeforeConsole (", 1)[1].split("\n}", 1)[0]
        self.assertLess(
            before_console.index("AuroraLoadPersistentNvramFromEsp ();"),
            before_console.index("HaveBiosCfg = AuroraLoadBiosConfig (&BiosCfg);"),
        )

        # Regression guard: Banner must be zero-initialized before FastBoot / BootSplashLogo=0
        # skips AuroraDrawBootCornerBanner() and later calls AuroraClearBootCornerBanner(&Banner).
        check_boot_req = bds.split("\nAuroraCheckBiosBootRequest (", 1)[1].split("\nSTATIC\n", 1)[0]
        self.assertLess(
            check_boot_req.index("ZeroMem (&Banner, sizeof (Banner));"),
            check_boot_req.index("AuroraClearBootCornerBanner (&Banner);"),
        )

    def test_host_build_and_run_passes(self) -> None:
        self.assertTrue(SOURCE.is_file(), f"missing {SOURCE}")
        self.assertTrue(HEADER.is_file(), f"missing {HEADER}")

        compiler = _find_host_cc()
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "test_bios_config_nvram_sync"
            flags = [
                compiler,
                "-std=c11",
                "-O1",
                "-g",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-fsanitize=address,undefined",
                "-o",
                str(binary),
                str(SOURCE),
            ]
            compiled = subprocess.run(flags, cwd=REPO, capture_output=True, text=True)
            if compiled.returncode != 0 and "fsanitize" in compiled.stderr:
                flags.remove("-fsanitize=address,undefined")
                compiled = subprocess.run(flags, cwd=REPO, capture_output=True, text=True)

            self.assertEqual(
                compiled.returncode,
                0,
                f"host compile failed:\nstdout={compiled.stdout}\nstderr={compiled.stderr}",
            )

            run = subprocess.run([str(binary)], capture_output=True, text=True)
            self.assertEqual(
                run.returncode,
                0,
                f"bios.cfg NVRAM sync test failed:\n{run.stdout}\n{run.stderr}",
            )
            self.assertIn("PASS: AuroraBiosConfig ESP->NVRAM sync host tests (9/9)", run.stdout)


if __name__ == "__main__":
    unittest.main()
