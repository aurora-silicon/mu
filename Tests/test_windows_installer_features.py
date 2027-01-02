# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Contract tests for Platform/Features.py Windows installer build defaults.

Failure modes verified:
  1. T8142 MacBook Air (j813/j815) defaults missing any Windows capability
     (aura-windows, n1-bus, g17-gpu, j813-unified-display, j813-audio,
     storage, battery), unexpectedly enabling static j813-gpu-local-pool
     (which carves 1 GiB out of guest RAM), or emitting wrong BLD_*_ define
     spellings.
  2. Dual-display conflict on j813/j815 (NTASI_J813_DISPLAY_DEVICE must stay
     FALSE by default when NTASI_J813_UNIFIED_DISPLAY is TRUE).
  3. Silent NTASI_AURA_WINDOWS=FALSE regression on any board whose DSC sets
     DEFINE NTASI_AURA_WINDOWS = TRUE (j704, j804, j714s..j716c, j713, j715,
     j773g, j614s..j616c, j813, j815).
  4. --without / --with overrides (including explicit opt-in
     --with j813-gpu-local-pool) or Tools/features.py CLI failing to toggle
     individual T8142 features or the t8142-windows shorthand group.
  5. J813/J815 AUDIO.asl (AURA8157) vs SENS.asl (AURA8156) AOP ownership
     conflict when NTASI_J813_AUDIO is enabled.
  6. Base M4 (j604, j623, j624) and active Windows boards missing storage,
     wireless (where SoC MemoryInitPeiLib supports it), or laptop battery, or
     publishing phantom battery on any desktop (iMac / Mac mini / Mac Studio /
     Mac Pro).
  7. Any board with storage or wireless enabled lacking the underlying DSC/FDF
     or SoC MemoryInitPeiLib wiring.
"""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
import sys
import unittest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "Platform"))

import Features  # noqa: E402


def _read_with_includes(path: Path, seen: set[Path] | None = None) -> str:
    if seen is None:
        seen = set()
    if path in seen or not path.is_file():
        return ""
    seen.add(path)
    text = path.read_text(encoding="utf-8")
    parts = [text]
    for line in text.splitlines():
        m = re.match(r"^\s*!include\s+(\S+)", line)
        if not m:
            continue
        inc = m.group(1)
        if "$" in inc:
            continue
        for root in (REPO / "Platform", REPO / "Silicon" / "Apple", REPO):
            cand = root / inc
            if cand.is_file():
                parts.append(_read_with_includes(cand, seen))
                break
    return "\n".join(parts)


def _defines_map(device: str, with_=(), without=()) -> dict[str, str]:
    return dict(Features.defines(device, with_, without))


class WindowsInstallerFeaturesContractTest(unittest.TestCase):
    def test_t8142_feature_definitions_and_group(self):
        expected_features = {
            "aura-windows": ("BLD_*_NTASI_AURA_WINDOWS", "bool"),
            "n1-bus": ("BLD_*_NTASI_ENABLE_N1_BUS", "bool"),
            "g17-gpu": ("BLD_*_NTASI_G17_GPU_PROBE", "bool"),
            "j813-display-device": ("BLD_*_NTASI_J813_DISPLAY_DEVICE", "bool"),
            "j813-unified-display": ("BLD_*_NTASI_J813_UNIFIED_DISPLAY", "bool"),
            "j813-gpu-local-pool": ("BLD_*_NTASI_J813_GPU_LOCAL_POOL", "bool"),
            "j813-audio": ("BLD_*_NTASI_J813_AUDIO", "bool"),
        }
        for name, spec in expected_features.items():
            self.assertIn(name, Features.FEATURES, f"missing feature {name!r}")
            self.assertEqual(Features.FEATURES[name], spec)

        self.assertIn("t8142-windows", Features.GROUPS)
        group_members = set(Features.GROUPS["t8142-windows"])
        self.assertEqual(
            group_members,
            {
                "aura-windows",
                "n1-bus",
                "g17-gpu",
                "j813-unified-display",
                "j813-audio",
            },
        )
        self.assertNotIn("j813-display-device", group_members)
        self.assertNotIn("j813-gpu-local-pool", group_members)

    def test_m5_air_defaults_and_no_dual_display_conflict(self):
        for dev in ("j813", "j815"):
            on = Features.resolve(dev)
            defs = _defines_map(dev)
            for feat in (
                "ans",
                "ans-acpi",
                "ans-dxe",
                "ans-block-io",
                "ans-preserve",
                "battery",
                "aura-windows",
                "n1-bus",
                "g17-gpu",
                "j813-unified-display",
                "j813-audio",
            ):
                self.assertIn(feat, on, f"{dev}: expected default feature {feat!r}")

            self.assertNotIn("j813-display-device", on, f"{dev}: split display must stay off")
            self.assertNotIn("j813-gpu-local-pool", on, f"{dev}: static GPU local pool must stay opt-in")
            self.assertEqual(defs["BLD_*_NTASI_ENABLE_ANS"], "TRUE")
            self.assertEqual(defs["BLD_*_NTASI_ANS_PUBLISH_ACPI"], "TRUE")
            self.assertEqual(defs["BLD_*_NTASI_ANS_DXE_BRINGUP"], "TRUE")
            self.assertEqual(defs["BLD_*_NTASI_ANS_PUBLISH_BLOCK_IO"], "TRUE")
            self.assertEqual(defs["BLD_*_NTASI_ANS_PRESERVE_FOR_OS"], "TRUE")
            self.assertEqual(defs["BLD_*_NTASI_ENABLE_BATTERY_PUBLICATION"], "1")
            self.assertEqual(defs["BLD_*_NTASI_AURA_WINDOWS"], "TRUE")
            self.assertEqual(defs["BLD_*_NTASI_ENABLE_N1_BUS"], "TRUE")
            self.assertEqual(defs["BLD_*_NTASI_G17_GPU_PROBE"], "TRUE")
            self.assertEqual(defs["BLD_*_NTASI_J813_UNIFIED_DISPLAY"], "TRUE")
            self.assertEqual(defs["BLD_*_NTASI_J813_GPU_LOCAL_POOL"], "FALSE")
            self.assertEqual(defs["BLD_*_NTASI_J813_AUDIO"], "TRUE")
            self.assertEqual(defs["BLD_*_NTASI_J813_DISPLAY_DEVICE"], "FALSE")

    def test_m5_air_without_and_with_overrides(self):
        for dev in ("j813", "j815"):
            defs_pool = _defines_map(dev, with_=("j813-gpu-local-pool",))
            self.assertEqual(defs_pool["BLD_*_NTASI_J813_GPU_LOCAL_POOL"], "TRUE")
            self.assertEqual(defs_pool["BLD_*_NTASI_J813_UNIFIED_DISPLAY"], "TRUE")
            self.assertEqual(defs_pool["BLD_*_NTASI_AURA_WINDOWS"], "TRUE")
            self.assertEqual(defs_pool["BLD_*_NTASI_J813_DISPLAY_DEVICE"], "FALSE")

            defs = _defines_map(dev, without=("j813-audio", "j813-gpu-local-pool"))
            self.assertEqual(defs["BLD_*_NTASI_J813_AUDIO"], "FALSE")
            self.assertEqual(defs["BLD_*_NTASI_J813_GPU_LOCAL_POOL"], "FALSE")
            self.assertEqual(defs["BLD_*_NTASI_AURA_WINDOWS"], "TRUE")
            self.assertEqual(defs["BLD_*_NTASI_J813_UNIFIED_DISPLAY"], "TRUE")
            self.assertEqual(defs["BLD_*_NTASI_ENABLE_ANS"], "TRUE")

            defs_no_t8142 = _defines_map(dev, without=("t8142-windows",))
            self.assertEqual(defs_no_t8142["BLD_*_NTASI_AURA_WINDOWS"], "FALSE")
            self.assertEqual(defs_no_t8142["BLD_*_NTASI_ENABLE_N1_BUS"], "FALSE")
            self.assertEqual(defs_no_t8142["BLD_*_NTASI_G17_GPU_PROBE"], "FALSE")
            self.assertEqual(defs_no_t8142["BLD_*_NTASI_J813_UNIFIED_DISPLAY"], "FALSE")
            self.assertEqual(defs_no_t8142["BLD_*_NTASI_J813_GPU_LOCAL_POOL"], "FALSE")
            self.assertEqual(defs_no_t8142["BLD_*_NTASI_J813_AUDIO"], "FALSE")
            self.assertEqual(defs_no_t8142["BLD_*_NTASI_ENABLE_ANS"], "TRUE")
            self.assertEqual(defs_no_t8142["BLD_*_NTASI_ENABLE_BATTERY_PUBLICATION"], "1")

            defs_split = _defines_map(
                dev,
                with_=("j813-display-device",),
                without=("j813-unified-display",),
            )
            self.assertEqual(defs_split["BLD_*_NTASI_J813_DISPLAY_DEVICE"], "TRUE")
            self.assertEqual(defs_split["BLD_*_NTASI_J813_UNIFIED_DISPLAY"], "FALSE")
            self.assertEqual(defs_split["BLD_*_NTASI_J813_GPU_LOCAL_POOL"], "FALSE")

    def test_m5_air_dsc_and_aop_audio_sensor_broker_wiring(self):
        for rel, board in (
            ("Platform/MacBookAir2026Pkg/MacBookAir2026.dsc", "J813BoardPkg"),
            ("Platform/MacBookAir15M5Pkg/MacBookAir15M5.dsc", "J815BoardPkg"),
        ):
            dsc = (REPO / rel).read_text(encoding="utf-8")
            dsc_all = _read_with_includes(REPO / rel)
            self.assertRegex(
                dsc,
                r"(?m)^\s*DEFINE\s+NTASI_AURA_WINDOWS\s*=\s*TRUE\s*$",
                f"{rel}: expected DEFINE NTASI_AURA_WINDOWS = TRUE",
            )
            self.assertRegex(
                dsc,
                r"(?m)^\s*DEFINE\s+NTASI_J813_DISPLAY_DEVICE\s*=\s*FALSE\s*$",
                f"{rel}: expected DEFINE NTASI_J813_DISPLAY_DEVICE = FALSE",
            )
            self.assertRegex(
                dsc,
                r"(?m)^\s*DEFINE\s+NTASI_J813_GPU_LOCAL_POOL\s*=\s*FALSE\s*$",
                f"{rel}: expected DEFINE NTASI_J813_GPU_LOCAL_POOL = FALSE",
            )
            self.assertIn("-DNTASI_J813_AUDIO=1", dsc_all, f"{rel}: missing ASLPP NTASI_J813_AUDIO forwarding")
            self.assertIn("AuraArmExceptionLib/AuraArmExceptionLib.inf", dsc_all, f"{rel}: missing AuraArmExceptionLib")

            audio_asl = (REPO / "Platform" / board / "AcpiTables" / "AUDIO.asl").read_text(encoding="utf-8")
            sens_asl = (REPO / "Platform" / board / "AcpiTables" / "SENS.asl").read_text(encoding="utf-8")
            self.assertIn("#ifdef NTASI_J813_AUDIO", audio_asl)
            self.assertIn('"AURA8157"', audio_asl)
            self.assertIn("#ifdef NTASI_J813_AUDIO", sens_asl)
            self.assertIn('"AURA8156"', sens_asl)

        inc = (REPO / "Platform/MacBookAirFamilyPkg/T8142MacBookAir.dsc.inc").read_text(encoding="utf-8")
        for line in (
            "PcdAppleN1BusHandoff|$(NTASI_ENABLE_N1_BUS)",
            "PcdAppleG17GpuProbe|$(NTASI_G17_GPU_PROBE)",
            "PcdAppleJ813DisplayDevice|$(NTASI_J813_DISPLAY_DEVICE)",
            "PcdAppleJ813UnifiedDisplay|$(NTASI_J813_UNIFIED_DISPLAY)",
            "PcdAppleJ813GpuLocalPool|$(NTASI_J813_GPU_LOCAL_POOL)",
            "-DNTASI_J813_AUDIO=1",
            "!include ApplePlatformDefaults.post.dsc.inc",
        ):
            self.assertIn(line, inc, f"T8142MacBookAir.dsc.inc missing {line}")

    def test_aura_windows_never_regresses_dsc_enabled_boards(self):
        # Any board whose DSC sets DEFINE NTASI_AURA_WINDOWS = TRUE MUST resolve
        # BLD_*_NTASI_AURA_WINDOWS=TRUE in Features.py; otherwise PlatformBuildCommon
        # passes BLD_*_NTASI_AURA_WINDOWS=FALSE and silently drops AuraArmExceptionLib
        # and AuraVarPolicyFoundationDxe.
        for dev, spec in Features.DEVICES.items():
            plat = spec["platform"]
            dsc = (REPO / "Platform" / f"{plat}Pkg" / f"{plat}.dsc").read_text(encoding="utf-8")
            defs = _defines_map(dev)
            if re.search(r"(?m)^\s*DEFINE\s+NTASI_AURA_WINDOWS\s*=\s*TRUE\s*$", dsc):
                self.assertEqual(
                    defs["BLD_*_NTASI_AURA_WINDOWS"],
                    "TRUE",
                    f"{dev} ({plat}.dsc) defines NTASI_AURA_WINDOWS=TRUE but Features.py overrides it to FALSE",
                )
            elif not re.search(r"(?m)^\s*DEFINE\s+NTASI_AURA_WINDOWS\b", dsc):
                self.assertEqual(
                    defs["BLD_*_NTASI_AURA_WINDOWS"],
                    "FALSE",
                    f"{dev} ({plat}.dsc) does not define NTASI_AURA_WINDOWS; expected FALSE",
                )

    def test_m5_mbp_m6_and_m5_pro_max_defaults(self):
        for dev in ("j704", "j804", "j714s", "j716s", "j714c", "j716c"):
            on = Features.resolve(dev)
            defs = _defines_map(dev)
            self.assertTrue({"ans", "ans-acpi", "ans-dxe", "ans-block-io", "ans-preserve", "battery", "aura-windows"} <= on, f"{dev}: missing defaults: {on}")
            self.assertEqual(defs["BLD_*_NTASI_AURA_WINDOWS"], "TRUE")
            self.assertEqual(defs["BLD_*_NTASI_ANS_PUBLISH_ACPI"], "TRUE")
            self.assertEqual(defs["BLD_*_NTASI_ENABLE_BATTERY_PUBLICATION"], "1")
            self.assertEqual(defs["BLD_*_NTASI_J813_DISPLAY_DEVICE"], "FALSE")

    def test_base_m4_and_existing_windows_boards_storage_wireless_battery(self):
        # Laptops: storage + battery (+ wireless where T8132/T6040/T603x supports it)
        for dev in ("j604", "j713", "j715", "j614s", "j616s", "j614c", "j616c", "j516c"):
            on = Features.resolve(dev)
            defs = _defines_map(dev)
            self.assertIn("ans-acpi", on, f"{dev}: storage must be enabled")
            self.assertIn("wireless", on, f"{dev}: wireless must be enabled")
            self.assertIn("battery", on, f"{dev}: laptop must enable battery")
            self.assertEqual(defs["BLD_*_NTASI_ANS_PUBLISH_ACPI"], "TRUE")
            self.assertEqual(defs["BLD_*_NTASI_ENABLE_WIRELESS_DART_HANDOFF"], "1")
            self.assertEqual(defs["BLD_*_NTASI_ENABLE_BATTERY_PUBLICATION"], "1")

        # Desktops: storage + wireless, NEVER battery
        for dev in ("j623", "j624", "j773g"):
            on = Features.resolve(dev)
            defs = _defines_map(dev)
            self.assertIn("ans-acpi", on, f"{dev}: storage must be enabled")
            self.assertIn("wireless", on, f"{dev}: wireless must be enabled")
            self.assertNotIn("battery", on, f"{dev}: desktop must NEVER enable battery")
            self.assertEqual(defs["BLD_*_NTASI_ANS_PUBLISH_ACPI"], "TRUE")
            self.assertEqual(defs["BLD_*_NTASI_ENABLE_WIRELESS_DART_HANDOFF"], "1")
            self.assertEqual(defs["BLD_*_NTASI_ENABLE_BATTERY_PUBLICATION"], "0")

    def test_no_desktop_device_ever_enables_battery_by_default(self):
        desktop_markers = ("iMac", "Mac mini", "Mac Studio", "Mac Pro")
        for dev, spec in Features.DEVICES.items():
            if any(marker in spec["description"] for marker in desktop_markers):
                on = Features.resolve(dev)
                self.assertNotIn("battery", on, f"desktop {dev} ({spec['description']}) must not enable battery")
                self.assertEqual(
                    _defines_map(dev)["BLD_*_NTASI_ENABLE_BATTERY_PUBLICATION"],
                    "0",
                    f"desktop {dev} must emit NTASI_ENABLE_BATTERY_PUBLICATION=0",
                )

    def test_every_device_with_storage_or_wireless_has_board_and_soc_wiring(self):
        ans_pcds = (
            "PcdAppleAnsPublishAcpiDevice|$(NTASI_ANS_PUBLISH_ACPI)",
            "PcdAppleAnsPerformDxeBringUp|$(NTASI_ANS_DXE_BRINGUP)",
            "PcdAppleAnsPublishBlockIo|$(NTASI_ANS_PUBLISH_BLOCK_IO)",
            "PcdAppleAnsPreserveForOs|$(NTASI_ANS_PRESERVE_FOR_OS)",
        )
        for dev, spec in Features.DEVICES.items():
            on = Features.resolve(dev)
            plat = spec["platform"]
            dsc_path = REPO / "Platform" / f"{plat}Pkg" / f"{plat}.dsc"
            fdf_path = REPO / "Platform" / f"{plat}Pkg" / f"{plat}.fdf"
            dsc_all = _read_with_includes(dsc_path)
            fdf_text = fdf_path.read_text(encoding="utf-8")

            if "ans" in on or "ans-acpi" in on:
                for pcd in ans_pcds:
                    self.assertIn(pcd, dsc_all, f"{dev}: missing {pcd} in DSC closure")
                self.assertRegex(
                    fdf_text,
                    r"(?m)^\s*DEFINE\s+PLATFORM_NAND_SLOT\s*=\s*LATE\s*$",
                    f"{dev}: storage-enabled FDF must use PLATFORM_NAND_SLOT = LATE",
                )

            if "wireless" in on:
                m_soc = re.search(r"(?m)^\s*DEFINE\s+PLATFORM_SOC_PKG\s*=\s*(\S+)", fdf_text)
                self.assertIsNotNone(m_soc, f"{dev}: missing PLATFORM_SOC_PKG in FDF")
                soc_mem_dir = REPO / "Silicon" / "Apple" / m_soc.group(1) / "Library" / "MemoryInitPeiLib"
                memlib = soc_mem_dir / "MemoryInitPeiLib.c"
                meminf = soc_mem_dir / "MemoryInitPeiLib.inf"
                common_inc = REPO / "Silicon/Apple/AppleSiliconPkg/Include/Library/AppleMemoryInitPeiCommon.c.inc"
                self.assertTrue(memlib.is_file(), f"{dev}: missing {memlib}")
                self.assertTrue(meminf.is_file(), f"{dev}: missing {meminf}")
                self.assertIn(
                    "#include <Library/AppleMemoryInitPeiCommon.c.inc>",
                    memlib.read_text(encoding="utf-8"),
                    f"{dev}: SoC {m_soc.group(1)} MemoryInitPeiLib does not include AppleMemoryInitPeiCommon.c.inc",
                )
                common_text = common_inc.read_text(encoding="utf-8")
                self.assertIn("NtasiDeriveWirelessReservation", common_text)
                self.assertIn("NtasiValidateWirelessHandoffV2ForDart", common_text)
                self.assertNotIn("APPLE_MEMINIT_ENABLE_WIRELESS_HANDOFF", common_text)
                inf_text = meminf.read_text(encoding="utf-8")
                self.assertIn("NtasiWirelessReservationLib", inf_text, f"{dev}: {meminf} lacks NtasiWirelessReservationLib")
                self.assertIn("PcdAppleWirelessDartPageTableBase", inf_text, f"{dev}: {meminf} lacks PcdAppleWirelessDartPageTableBase")
                self.assertIn("PcdAppleWirelessDartPageTableSize", inf_text, f"{dev}: {meminf} lacks PcdAppleWirelessDartPageTableSize")

    def test_features_cli_lists_and_resolves_t8142_windows(self):
        proc = subprocess.run(
            [sys.executable, str(REPO / "Tools/features.py"), "--list"],
            check=True,
            capture_output=True,
            text=True,
        )
        for token in (
            "aura-windows",
            "n1-bus",
            "g17-gpu",
            "j813-display-device",
            "j813-unified-display",
            "j813-gpu-local-pool",
            "j813-audio",
            "t8142-windows",
        ):
            self.assertIn(token, proc.stdout)

        show = subprocess.run(
            [sys.executable, str(REPO / "Tools/features.py"), "--show", "j813", "", "j813-audio"],
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertIn("j813-unified-display", show.stdout)
        self.assertIn("off:", show.stdout)
        off_line = [ln for ln in show.stdout.splitlines() if ln.strip().startswith("off:")][0]
        self.assertIn("j813-audio", off_line)
        self.assertIn("j813-display-device", off_line)
        self.assertIn("j813-gpu-local-pool", off_line)

        show_pool = subprocess.run(
            [sys.executable, str(REPO / "Tools/features.py"), "--show", "j813", "j813-gpu-local-pool", ""],
            check=True,
            capture_output=True,
            text=True,
        )
        on_line = [ln for ln in show_pool.stdout.splitlines() if ln.strip().startswith("on:")][0]
        self.assertIn("j813-gpu-local-pool", on_line)
        self.assertIn("j813-unified-display", on_line)


if __name__ == "__main__":
    unittest.main()
