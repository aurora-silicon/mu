# Copyright (c) 2026 Aurora Silicon

"""Host-side contract tests for how J514s (Mac15,6 / T6030) is packaged.

None of these show up at build time: the image builds either way, and the
first evidence is Windows taking the wrong FADT, enumerating ECAM on an
unpowered root complex, or J516s reporting J514s's interrupt aliases.

- One FADT: MacBookProFamilyPkg's. A board FADT next to it makes the
  family one (S0ix) depend on install order.
- The CSRT is T6030 SoC data (identical AIC3 MMIO and USB + USB4 aliases across
  J514s and J516s), so it lives in T6030FamilyPkg, not J514sBoardPkg.
- PCI0 is gated on \\_SB.PCEN, which AcpiPlatformDxe sets only after PEI
  authenticated Aura's PCIe/DART handoff; that needs the wireless handoff
  built in.
- The eUSB2 host settings come from board PCDs, never a SoC-ID check.
- The FAT32 data-partition write label fits BS_VolLab (11 bytes).
"""

from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "Platform/J514sBoardPkg"
BOARD_DSC_INC = BOARD / "J514sBoardPkg.dsc.inc"
BOARD_TABLES_INF = BOARD / "AcpiTables/DeviceAcpiTables.inf"
BOARD_DSDT = BOARD / "AcpiTables/DSDT.asl"
PLATFORM_DSC = ROOT / "Platform/MacBookPro14M3ProPkg/MacBookPro14M3Pro.dsc"
T6030_DSC_INC = ROOT / "Silicon/Apple/T6030FamilyPkg/T6030FamilyPkg.dsc.inc"
T6030_TABLES_INF = ROOT / "Silicon/Apple/T6030FamilyPkg/AcpiTables/CPUAcpiTables.inf"
TYPEC_DRIVER = ROOT / (
    "Silicon/Apple/AppleSiliconPkg/Drivers/AppleUsbTypeCBringupDxe/AppleUsbTypeCBringupDxe.c"
)
PCIE_PCD = "gAppleSiliconPkgTokenSpaceGuid.PcdApplePcieHandoffAcpiPolicy"
LABEL_PCD = "gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsFat32DataWriteVolumeLabel"


def sources(inf: Path) -> list[str]:
    """The [Sources] entries of an INF, comments dropped."""
    entries, inside = [], False
    for line in inf.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line.startswith("["):
            inside = line.lower().startswith("[sources")
        elif inside and line:
            entries.append(line)
    return entries


def pcd_value(dsc: Path, pcd: str) -> str | None:
    """The last value a .dsc/.dsc.inc assigns to pcd, comments dropped."""
    value = None
    for line in dsc.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line.startswith(pcd + "|"):
            value = line.split("|", 1)[1].strip()
    return value


def preprocess_dsdt(dsdt: Path) -> str:
    inc = ROOT / "Silicon/Apple/AppleSiliconPkg/Include"
    with tempfile.TemporaryDirectory() as td:
        fake_inc = Path(td)
        (fake_inc / "IndustryStandard").mkdir(parents=True, exist_ok=True)
        (fake_inc / "IndustryStandard/Acpi65.h").write_text("", encoding="utf-8")
        return subprocess.run(
            ["clang", "-E", "-P", "-x", "c", f"-I{inc}", f"-I{fake_inc}", f"-I{dsdt.parent}",
             "-DNTASI_SOC_HAS_PCIE=1", str(dsdt)],
            capture_output=True, text=True, check=True,
        ).stdout


class J514sPackagingContract(unittest.TestCase):
    def test_board_carries_no_fadt(self) -> None:
        self.assertNotIn("FADT.aslc", sources(BOARD_TABLES_INF))
        self.assertFalse((BOARD / "AcpiTables/FADT.aslc").exists())
        fdf = PLATFORM_DSC.with_suffix(".fdf").read_text()
        self.assertRegex(fdf, r"DEFINE PLATFORM_FAMILY_PKG = MacBookProFamilyPkg\b")

    def test_csrt_is_soc_data(self) -> None:
        self.assertIn("CSRT.aslc", sources(T6030_TABLES_INF))
        self.assertTrue((T6030_TABLES_INF.parent / "CSRT.aslc").exists())
        self.assertNotIn("CSRT.aslc", sources(BOARD_TABLES_INF))
        self.assertFalse((BOARD / "AcpiTables/CSRT.aslc").exists())

    def test_pci0_waits_for_aura_pcie_handoff(self) -> None:
        self.assertEqual(pcd_value(BOARD_DSC_INC, PCIE_PCD), "TRUE")
        self.assertRegex(PLATFORM_DSC.read_text(),
                         r"DEFINE NTASI_ENABLE_WIRELESS_DART_HANDOFF = 1\b")
        dsdt = preprocess_dsdt(BOARD_DSDT)
        self.assertRegex(dsdt, r"Name \(PCEN, Zero\)")
        pci0 = dsdt[dsdt.index("Device (PCI0)"):]
        pci0 = pci0[:pci0.index("Device (", len("Device (PCI0)"))]
        sta = pci0[pci0.index("Method (_STA)"):]
        self.assertRegex(sta, r"If \(PCEN\)\s*\{\s*Return \(0x0F\)\s*\}\s*Return \(Zero\)")

    def test_pcie_policy_boards_define_pcen(self) -> None:
        for dsc_inc in sorted((ROOT / "Platform").glob("*BoardPkg/*.dsc.inc")):
            if pcd_value(dsc_inc, PCIE_PCD) != "TRUE":
                continue
            with self.subTest(board=dsc_inc.parent.name):
                dsdt = dsc_inc.parent / "AcpiTables/DSDT.asl"
                text = preprocess_dsdt(dsdt)
                self.assertRegex(text, r"Name \(PCEN, Zero\)")

    def test_typec_quirks_are_board_pcds(self) -> None:
        driver = TYPEC_DRIVER.read_text()
        self.assertNotRegex(driver, r"PcdAppleSocIdentifier\)\s*==")
        self.assertIn("PcdAppleUsb2HostVbusForce", driver)
        self.assertIn("PcdApplePowerOffUsb2WhenIdle", driver)
        self.assertEqual(
            pcd_value(BOARD_DSC_INC, "gAppleSiliconPkgTokenSpaceGuid.PcdAppleUsb2HostVbusForce"),
            "0x03")
        self.assertEqual(
            pcd_value(BOARD_DSC_INC, "gAppleSiliconPkgTokenSpaceGuid.PcdApplePowerOffUsb2WhenIdle"),
            "FALSE")

    def test_data_write_label_fits_bs_vollab(self) -> None:
        value = pcd_value(BOARD_DSC_INC, LABEL_PCD)
        self.assertIsNotNone(value)
        match = re.fullmatch(r'"([ -~]*)"', value)
        self.assertIsNotNone(match, value)
        self.assertTrue(0 < len(match.group(1)) <= 11, value)

    def test_t6030_s4_memory_type_bins_hardened(self) -> None:
        expected_min = {
            "gEmbeddedTokenSpaceGuid.PcdMemoryTypeEfiRuntimeServicesData": 600,
            "gEmbeddedTokenSpaceGuid.PcdMemoryTypeEfiRuntimeServicesCode": 300,
            "gEmbeddedTokenSpaceGuid.PcdMemoryTypeEfiACPIReclaimMemory": 512,
            "gEmbeddedTokenSpaceGuid.PcdMemoryTypeEfiACPIMemoryNVS": 256,
            "gEmbeddedTokenSpaceGuid.PcdMemoryTypeEfiReservedMemoryType": 2048,
        }
        for pcd, minimum in expected_min.items():
            with self.subTest(pcd=pcd):
                raw = pcd_value(T6030_DSC_INC, pcd)
                self.assertIsNotNone(raw, f"{pcd} missing from {T6030_DSC_INC}")
                self.assertGreaterEqual(int(raw, 0), minimum)


if __name__ == "__main__":
    unittest.main()
