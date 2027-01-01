#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Wave 6D E2E regression tests: legacy ACPI HID retirement & BoardPkg convergence.

Failure modes documented before code changes:
  H1  Retired CPUF.asl (AURA8142 on J813/J815/J704/J804, NTAS0031 on J414s) still
      exists in Platform/, is referenced in a DeviceAcpiTables.inf, or AcpiPlatform.c
      still admits a *CPUF SSDT instead of withholding fail-closed.
  H2  Retired J813/J815 split GPU.asl (AURA8170) or DISP.asl (AURA8180) still exists
      in Platform/ or DeviceAcpiTables.inf, AuraG17GpuDevice.c / AuraJ813DisplayDevice.c
      still admits AURA817G / AURA818D, or DeviceBootManagerLib.c swaps to deleted
      AURA817G when DirectScanout == 0 instead of cleanly uninstalling the unified SSDT.
  H3  Retired NTAS0023 (Vulkan-only AGX) or NTAS0070 (standalone AppleDisplay) is still
      emitted by AcpiDisplayGpuPublisher.c / AcpiPlatform.c, or ApplePlatformDefaults
      / Platform/Features.py still defaults NTASI_GPU_ACPI_HID to 23 or
      NTASI_ENABLE_DISPLAY_ACPI_PUBLICATION to 1.
  H4  Active legacy WDDM NTAS0024 (with NTAS6000..NTAS6022 _CIDs, 16 _CRS memory
      descriptors, AGX + DCP IRQs, and live-ADT gating) regresses when NTAS0023 /
      NTAS0070 are retired.
  H5  Retired LIDA.asl (NTAS0082) still exists in J414sBoardPkg or Tools/add-machine.py.
  H6  AuraGenericGpuDevice.c drifts from Glass Wave 6A (ACPI\\AURAAGX0 + _CID AURA6031
      for both T6031 0x6031 and T6034 0x6034 with live-ADT chip-id resolution).
  H7  J813 critical regressions: N1.asl loses GSIV 950, GPUF/GPUP loses canonical
      AURAAGX0/AURA8171 or pool placeholder, SMCG loses NTAS0052 / pins 28-29, or
      AppleMemoryInitPeiCommon.c.inc drops aura,windows-cpufreq-v1.
  B1  Shared ACPI templates (AppleSmcgSsdt.asi, AppleKblSsdt.asi, AppleAopaSsdt.asi,
      AppleDsdtCommon.asi) fail to compile under iasl or change any board's AML bytes.
  B2  Measured *BoardPkg.dsc.inc files fail to inherit GenericBoardPkg.dsc.inc defaults
      or alter any board's effective resolved PCD values.
  B3  T8142MacBookAir.dsc.inc fails to converge onto ApplePlatformDefaults.post.dsc.inc
      or regresses J813 PcdForceWindowsBootManager|FALSE, J815 TRUE, HiDPI scaling,
      AuraArmExceptionLib, or NTASI_J813_AUDIO ASLPP forwarding.
  B4  Any platform .dsc under Platform/*Pkg/ fails to include both
      ApplePlatformDefaults.pre.dsc.inc and ApplePlatformDefaults.post.dsc.inc.
  B5  GenericBoardPkg DSDT.asl breaks under NTASI_SOC_HAS_PCIE=0 or =1.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

MU_ROOT = Path(__file__).resolve().parents[1]
ACPI_DIR = MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe"
INC_DIR = MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Include"

sys.path.insert(0, str(MU_ROOT / "Platform"))
import Features  # noqa: E402


RETIRED_HIDS = (
    "AURA8142",
    "AURA8170",
    "AURA8180",
    "NTAS0023",
    "NTAS0031",
    "NTAS0070",
    "NTAS0082",
)

RETIRED_ASL_PATHS = (
    "Platform/J813BoardPkg/AcpiTables/CPUF.asl",
    "Platform/J813BoardPkg/AcpiTables/GPU.asl",
    "Platform/J813BoardPkg/AcpiTables/DISP.asl",
    "Platform/J815BoardPkg/AcpiTables/CPUF.asl",
    "Platform/J815BoardPkg/AcpiTables/GPU.asl",
    "Platform/J815BoardPkg/AcpiTables/DISP.asl",
    "Platform/J804BoardPkg/AcpiTables/CPUF.asl",
    "Platform/MacBookProLate2025Pkg/AcpiTables/CPUF.asl",
    "Platform/J414sBoardPkg/AcpiTables/CPUF.asl",
    "Platform/J414sBoardPkg/AcpiTables/LIDA.asl",
)

# Pre-refactor iasl-compiled AML SHA-256 baseline hashes captured before BoardPkg
# template convergence. Refactoring onto shared AppleSiliconPkg/Include/Acpi/*.asi
# templates MUST keep every single table byte-for-byte identical.
EXPECTED_SMCG_AML_SHA256 = {
    "Platform/J414sBoardPkg/AcpiTables/SMCG.asl": "d9f6ccc64d6e06910b32599f56e4e9d9438541d7ad6e7cbb0814118d386c2fb1",
    "Platform/J514sBoardPkg/AcpiTables/SMCG.asl": "fb1a1eded00bb38c448e971eeb9fc4bbabf6476c1739d0fd4b7ae40fb76991a6",
    "Platform/J516cBoardPkg/AcpiTables/SMCG.asl": "382f12105739e2154795e07c0ff85bdac26066f09eae7677fc9ad160a4996d7d",
    "Platform/J613BoardPkg/AcpiTables/SMCG.asl": "189fb3de70f55abc53a887bf2cb77107a2222c697c997538d6b0d2bc4c29640a",
    "Platform/J616cBoardPkg/AcpiTables/SMCG.asl": "31fc4da480934ee22d80a39a5d3e21454625ee0bc0f8a9ef03a84b79f0ba85ae",
    "Platform/J616sBoardPkg/AcpiTables/SMCG.asl": "31fc4da480934ee22d80a39a5d3e21454625ee0bc0f8a9ef03a84b79f0ba85ae",
    "Platform/J713BoardPkg/AcpiTables/SMCG.asl": "ee39ebe118ac97f4bf781590e4464c5b4a2551bb54cb07c2669e6a362fa62e31",
    "Platform/J714sBoardPkg/AcpiTables/SMCG.asl": "107bb1270bd9eb37dfef0a5c44371fab2219aa4094d4581e1a488362532fb50f",
    "Platform/J773gBoardPkg/AcpiTables/SMCG.asl": "ee39ebe118ac97f4bf781590e4464c5b4a2551bb54cb07c2669e6a362fa62e31",
    "Platform/J804BoardPkg/AcpiTables/SMCG.asl": "0c1e4a7c4f4f48eb36c7df242d142390f8f84f34f310a1d0c191e07f72fe0d43",
    "Platform/J813BoardPkg/AcpiTables/SMCG.asl": "88a5734b0653fbf26ac3f9fd74edbe178d04e137b5100a484cf2e1f2521729ca",
    "Platform/J815BoardPkg/AcpiTables/SMCG.asl": "88a5734b0653fbf26ac3f9fd74edbe178d04e137b5100a484cf2e1f2521729ca",
    "Platform/MacBookAirMid2020Pkg/AcpiTables/SMCG.asl": "be5177ae41726dcef2b513b305a7f64e95c01cea20681ab24806273df57a9c6f",
    "Platform/MacBookPro16Late2021Pkg/AcpiTables/SMCG.asl": "45fe1489bf039c0f46aed1a7a5a42b2722e1a5164694495a03b6b54761c46891",
    "Platform/MacBookProLate2025Pkg/AcpiTables/SMCG.asl": "88a5734b0653fbf26ac3f9fd74edbe178d04e137b5100a484cf2e1f2521729ca",
    "Platform/MacMini2026Pkg/AcpiTables/SMCG.asl": "771af390a2c0f7f2cfd80154d37b40e9881409d8a77e9ada46c63bb327d10bc0",
}

EXPECTED_KBL_AML_SHA256 = {
    "Platform/J414sBoardPkg/AcpiTables/KBL.asl": "dc79da979c77bfff35a6db293d9e23335f729b71bfd990da67369ddec5480e60",
    "Platform/J514sBoardPkg/AcpiTables/KBL.asl": "f675f0eb89a16e175325be3ec4953b12610085d69a8755ca192d873cb971ae13",
    "Platform/J516cBoardPkg/AcpiTables/KBL.asl": "10d7b1f83536388a9321eed9e1d0e31c1db380c913841a41713218a2c0025111",
    "Platform/J616cBoardPkg/AcpiTables/KBL.asl": "699ef0edae3af416eeb36cadc3a3ebeb290b64ddeef1ddd8d0d82d29745e603b",
    "Platform/J616sBoardPkg/AcpiTables/KBL.asl": "699ef0edae3af416eeb36cadc3a3ebeb290b64ddeef1ddd8d0d82d29745e603b",
    "Platform/J713BoardPkg/AcpiTables/KBL.asl": "cc324bed351eab3ecb5697763acd2954a759f5220a8419e4d77ba0877beafd3e",
    "Platform/J714sBoardPkg/AcpiTables/KBL.asl": "edd89174f0eeb4bb98bcc70c5e327737b7289d0773b45bf513a73819a6da206b",
    "Platform/J804BoardPkg/AcpiTables/KBL.asl": "bd1f188f891e80de055452dd69b729af48b804646c8f7716b83273b9ab7b21a7",
    "Platform/J813BoardPkg/AcpiTables/KBL.asl": "fd1aa312524b19a099695b10035aef47deb010c868e333a4b7e7d826e5395ccc",
    "Platform/J815BoardPkg/AcpiTables/KBL.asl": "9f7908edfaf9af9a6a5d92bd77e9048997178cd1931856249ea0d4911d6e95d8",
    "Platform/MacBookPro16Late2021Pkg/AcpiTables/KBL.asl": "556baa6faa77a31fad2ab41a775cff25f73c9a068528e451b3872339531e7d7d",
    "Platform/MacBookProLate2025Pkg/AcpiTables/KBL.asl": "fd1aa312524b19a099695b10035aef47deb010c868e333a4b7e7d826e5395ccc",
}

EXPECTED_AOPA_AML_SHA256 = {
    "Platform/J514sBoardPkg/AcpiTables/AOPA.asl": "587503c586941c0143df33262a30a6de66035bcd8738f3ba18c7e701d1854afc",
    "Platform/J516cBoardPkg/AcpiTables/AOPA.asl": "ad49c7b7cdfcd6370775f230a6bc6ad94e04f120de8bf75c42a043d470c36b5c",
    "Platform/J616cBoardPkg/AcpiTables/AOPA.asl": "5a63a8d129d627b3b012b11940ce16890b56d0810d01d1c51e12e9ab1dcfd0e0",
    "Platform/J616sBoardPkg/AcpiTables/AOPA.asl": "5a63a8d129d627b3b012b11940ce16890b56d0810d01d1c51e12e9ab1dcfd0e0",
    "Platform/J713BoardPkg/AcpiTables/AOPA.asl": "0488b3e82b82e603752e82f17843b19e91fc8919c427376f92f256be9d2f1f40",
    "Platform/J773gBoardPkg/AcpiTables/AOPA.asl": "7f9eeb84136490651112465e2728e428f085f98a1c76e971e368a76f17ff257c",
}

EXPECTED_DSDT_AML_SHA256 = {
    ("Platform/GenericBoardPkg/AcpiTables/DSDT.asl", 0): "622d0fd72bf1ce9b1953d3ae49390d6eaffd01eb161c9ac6ea89fd0560f3a591",
    ("Platform/GenericBoardPkg/AcpiTables/DSDT.asl", 1): "6c17c6838576ce801b17348d33d2aa9d0fded2376a29496e7787580daee78d70",
    ("Platform/J514sBoardPkg/AcpiTables/DSDT.asl", 1): "b055f81414ed3899e150b4f147127d2594577fd650187675bf2da10715162787",
    ("Platform/J516cBoardPkg/AcpiTables/DSDT.asl", 1): "180ea4f1876d1324a8a3d38a1484e7985b596d476796666865861c9b822466b4",
    ("Platform/J616cBoardPkg/AcpiTables/DSDT.asl", 1): "6986d56fce802c1d0a4d1060d7df1b3ee08fa56c12b46567dbd8f3871d27b6cf",
    ("Platform/J616sBoardPkg/AcpiTables/DSDT.asl", 1): "1cf03b007e81ad2a0739ee26825957fea7e1d20d889885e8a78ef488416235fe",
    ("Platform/J713BoardPkg/AcpiTables/DSDT.asl", 1): "c87d59bdb22dfbc04b1d71bde38049845b57487555200967afa6e10a92705a22",
    ("Platform/J714sBoardPkg/AcpiTables/DSDT.asl", 1): "9c755439bb4d904c4cbcd147f1f5727ae5770ec5005b6f61de9a9cba15f3aeec",
    ("Platform/J773gBoardPkg/AcpiTables/DSDT.asl", 1): "82fd2d6c921d071d10b966911d732dd1e8a2489234c0b4366d45ee7c8f2b8318",
    ("Platform/J804BoardPkg/AcpiTables/DSDT.asl", 1): "e2aeacaac20daf70b0ae1635181285b2fcedc00ae34c0379000fda8cf42f7be5",
    ("Platform/J813BoardPkg/AcpiTables/DSDT.asl", 1): "be79ae73321c057fdca4e2cd65924c1484124dfeab2707ca4f64714628e2d431",
    ("Platform/J815BoardPkg/AcpiTables/DSDT.asl", 1): "474fe654accc1367a60e74e91ece7d695178c9a775f6e571a30ae99214c0f542",
}

EXPECTED_BOARD_PCDS = {
    "GenericBoardPkg": {
        "PcdAppleNumDwc3Controllers": "0",
        "PcdAppleNumDwc3Darts": "0",
        "PcdAppleUsb3PipeSwitchPortMask": "0",
        "PcdAppleUsb4RoutedPipeSwitchPortMask": "0",
        "PcdAppleAnsPublishedInterrupt": "0",
        "PcdAppleAnsExpectedPhysicalInterrupt": "0",
        "PcdAppleAnsPmgrResetBase": "0",
        "PcdAppleAnsPmgrApcieStBase": "0",
        "PcdAppleAnsPmgrApcieStSysBase": "0",
        "PcdAppleAnsPmgrApcieSt1SysBase": "0",
    },
    "J414sBoardPkg": {
        "PcdAppleNumDwc3Controllers": "3",
        "PcdAppleNumDwc3Darts": "6",
        "PcdAppleUsbDisabledAcpiPolicy": "TRUE",
        "PcdAppleUsb3PipeSwitchPortMask": "$(NTASI_USB3_PIPE_SWITCH_PORT_MASK)",
        "PcdAppleUsb4RoutedPipeSwitchPortMask": "$(NTASI_USB4_ROUTED_PIPE_SWITCH_PORT_MASK)",
        "PcdAppleAnsPublishedInterrupt": "38",
        "PcdAppleAnsExpectedPhysicalInterrupt": "1832",
        "PcdAppleAnsPmgrResetBase": "0x2902801A8",
        "PcdAppleAnsPmgrApcieStBase": "0x2902801A0",
        "PcdAppleAnsPmgrApcieStSysBase": "0x290280408",
        "PcdAppleAnsPmgrApcieSt1SysBase": "0x290280410",
    },
    "J514sBoardPkg": {
        "PcdAppleNumDwc3Controllers": "3",
        "PcdAppleNumDwc3Darts": "6",
        "PcdAppleUsb3PipeSwitchPortMask": "0",
        "PcdAppleUsb4RoutedPipeSwitchPortMask": "0",
        "PcdAppleMtpStagingBase": "0x10100000000",
        "PcdAppleAnsFat32DataWriteVolumeLabel": '"WINESP"',
        "PcdAppleUsb2HostVbusForce": "0x03",
        "PcdApplePowerOffUsb2WhenIdle": "FALSE",
        "PcdAppleAnsPublishedInterrupt": "851",
        "PcdAppleAnsExpectedPhysicalInterrupt": "851",
        "PcdAppleAnsPmgrResetBase": "0x350700510",
        "PcdAppleAnsPmgrApcieStBase": "0x350700568",
        "PcdAppleAnsPmgrApcieStSysBase": "0x3507005b0",
        "PcdAppleAnsPmgrApcieSt1SysBase": "0",
        "PcdAppleUsbDisabledAcpiPolicy": "TRUE",
        "PcdAppleMtpAcpiPolicy": "TRUE",
        "PcdApplePcieHandoffAcpiPolicy": "TRUE",
    },
    "J516cBoardPkg": {
        "PcdAppleNumDwc3Controllers": "3",
        "PcdAppleNumDwc3Darts": "6",
        "PcdAppleUsb3PipeSwitchPortMask": "0",
        "PcdAppleUsb4RoutedPipeSwitchPortMask": "0",
        "PcdAppleAnsPublishedInterrupt": "996",
        "PcdAppleAnsExpectedPhysicalInterrupt": "2366",
        "PcdAppleAnsPmgrResetBase": "0x292280550",
        "PcdAppleAnsPmgrApcieStBase": "0x292280118",
        "PcdAppleAnsPmgrApcieStSysBase": "0x292280560",
        "PcdAppleAnsPmgrApcieSt1SysBase": "0x292280570",
        "PcdAppleUsbDisabledAcpiPolicy": "TRUE",
        "PcdAppleMtpAcpiPolicy": "TRUE",
    },
    "J613BoardPkg": {
        "PcdAppleNumDwc3Controllers": "2",
        "PcdAppleNumDwc3Darts": "4",
        "PcdAppleUsb3PipeSwitchPortMask": "0",
        "PcdAppleUsb4RoutedPipeSwitchPortMask": "0",
        "PcdAppleUsb2HostVbusForce": "0x03",
        "PcdApplePowerOffUsb2WhenIdle": "FALSE",
        "PcdAppleUsbDisabledAcpiPolicy": "TRUE",
        "PcdAppleAnsFat32DataWriteVolumeLabel": '"WINESP"',
        "PcdAppleAnsPublishedInterrupt": "0",
        "PcdAppleAnsExpectedPhysicalInterrupt": "0",
        "PcdAppleAnsPmgrResetBase": "0",
        "PcdAppleAnsPmgrApcieStBase": "0",
        "PcdAppleAnsPmgrApcieStSysBase": "0",
        "PcdAppleAnsPmgrApcieSt1SysBase": "0",
        "PcdApplePcieHandoffAcpiPolicy": "TRUE",
        "PcdAppleMtpStagingBase": "0x10100000000",
        "PcdAppleMtpAcpiPolicy": "TRUE",
    },
    "J616cBoardPkg": {
        "PcdAppleNumDwc3Controllers": "3",
        "PcdAppleNumDwc3Darts": "6",
        "PcdAppleUsb3PipeSwitchPortMask": "0",
        "PcdAppleUsb4RoutedPipeSwitchPortMask": "0",
        "PcdAppleAnsPublishedInterrupt": "995",
        "PcdAppleAnsExpectedPhysicalInterrupt": "2583",
        "PcdAppleAnsPmgrResetBase": "0x502280370",
        "PcdAppleAnsPmgrApcieStBase": "0x502280108",
        "PcdAppleAnsPmgrApcieStSysBase": "0x502280380",
        "PcdAppleAnsPmgrApcieSt1SysBase": "0x502280388",
        "PcdAppleUsb2HostVbusForce": "0x03",
        "PcdApplePowerOffUsb2WhenIdle": "FALSE",
        "PcdAppleUsbDisabledAcpiPolicy": "TRUE",
        "PcdAppleMtpAcpiPolicy": "TRUE",
        "PcdApplePcieHandoffAcpiPolicy": "TRUE",
    },
    "J616sBoardPkg": {
        "PcdAppleNumDwc3Controllers": "3",
        "PcdAppleNumDwc3Darts": "6",
        "PcdAppleUsb3PipeSwitchPortMask": "0",
        "PcdAppleUsb4RoutedPipeSwitchPortMask": "0",
        "PcdAppleAnsPublishedInterrupt": "995",
        "PcdAppleAnsExpectedPhysicalInterrupt": "2583",
        "PcdAppleAnsPmgrResetBase": "0x502280370",
        "PcdAppleAnsPmgrApcieStBase": "0x502280108",
        "PcdAppleAnsPmgrApcieStSysBase": "0x502280380",
        "PcdAppleAnsPmgrApcieSt1SysBase": "0x502280388",
        "PcdAppleUsb2HostVbusForce": "0x03",
        "PcdApplePowerOffUsb2WhenIdle": "FALSE",
        "PcdAppleUsbDisabledAcpiPolicy": "TRUE",
        "PcdAppleMtpAcpiPolicy": "TRUE",
        "PcdApplePcieHandoffAcpiPolicy": "TRUE",
    },
    "J713BoardPkg": {
        "PcdAppleNumDwc3Controllers": "2",
        "PcdAppleNumDwc3Darts": "4",
        "PcdAppleUsb3PipeSwitchPortMask": "0",
        "PcdAppleUsb4RoutedPipeSwitchPortMask": "0",
        "PcdAppleAnsPublishedInterrupt": "0",
        "PcdAppleAnsExpectedPhysicalInterrupt": "0",
        "PcdAppleAnsPmgrResetBase": "0x380700538",
        "PcdAppleAnsPmgrApcieStBase": "0x380700540",
        "PcdAppleAnsPmgrApcieStSysBase": "0x380700548",
        "PcdAppleAnsPmgrApcieSt1SysBase": "0",
        "PcdAppleUsbDisabledAcpiPolicy": "TRUE",
        "PcdAppleMtpAcpiPolicy": "TRUE",
        "PcdApplePcieHandoffAcpiPolicy": "TRUE",
    },
    "J714sBoardPkg": {
        "PcdAppleNumDwc3Controllers": "3",
        "PcdAppleNumDwc3Darts": "6",
        "PcdAppleUsb3PipeSwitchPortMask": "0",
        "PcdAppleUsb4RoutedPipeSwitchPortMask": "0",
        "PcdAppleAnsPublishedInterrupt": "996",
        "PcdAppleAnsExpectedPhysicalInterrupt": "2338",
        "PcdAppleAnsPmgrResetBase": "0x280900140",
        "PcdAppleAnsPmgrApcieStBase": "0x280900128",
        "PcdAppleAnsPmgrApcieStSysBase": "0x280900150",
        "PcdAppleAnsPmgrApcieSt1SysBase": "0",
        "PcdAppleUsb2HostVbusForce": "0x03",
        "PcdApplePowerOffUsb2WhenIdle": "FALSE",
        "PcdAppleUsbDisabledAcpiPolicy": "TRUE",
        "PcdAppleMtpAcpiPolicy": "TRUE",
        "PcdAppleN1BusHandoff": "TRUE",
    },
    "J773gBoardPkg": {
        "PcdAppleNumDwc3Controllers": "4",
        "PcdAppleNumDwc3Darts": "8",
        "PcdAppleUsb3PipeSwitchPortMask": "0",
        "PcdAppleUsb4RoutedPipeSwitchPortMask": "0",
        "PcdAppleAnsPublishedInterrupt": "0",
        "PcdAppleAnsExpectedPhysicalInterrupt": "0",
        "PcdAppleAnsPmgrResetBase": "0x380700538",
        "PcdAppleAnsPmgrApcieStBase": "0x380700540",
        "PcdAppleAnsPmgrApcieStSysBase": "0x380700548",
        "PcdAppleAnsPmgrApcieSt1SysBase": "0",
        "PcdAppleUsbDisabledAcpiPolicy": "TRUE",
        "PcdApplePcieHandoffAcpiPolicy": "TRUE",
    },
    "J804BoardPkg": {
        "PcdAppleNumDwc3Controllers": "4",
        "PcdAppleNumDwc3Darts": "8",
        "PcdAppleUsb3PipeSwitchPortMask": "0",
        "PcdAppleUsb4RoutedPipeSwitchPortMask": "0",
        "PcdAppleAnsPublishedInterrupt": "996",
        "PcdAppleAnsExpectedPhysicalInterrupt": "1349",
        "PcdAppleAnsPmgrResetBase": "0x3007008A0",
        "PcdAppleAnsPmgrApcieStBase": "0x300700EA0",
        "PcdAppleAnsPmgrApcieStSysBase": "0x300701280",
        "PcdAppleAnsPmgrApcieSt1SysBase": "0",
        "PcdAppleMtpStagingBase": "0x10020000000",
        "PcdAppleUsbDisabledAcpiPolicy": "TRUE",
        "PcdAppleMtpAcpiPolicy": "TRUE",
        "PcdAppleN1BusHandoff": "TRUE",
    },
    "J813BoardPkg": {
        "PcdAppleNumDwc3Controllers": "4",
        "PcdAppleNumDwc3Darts": "8",
        "PcdAppleUsb3PipeSwitchPortMask": "0",
        "PcdAppleUsb4RoutedPipeSwitchPortMask": "0",
        "PcdAppleAnsPublishedInterrupt": "996",
        "PcdAppleAnsExpectedPhysicalInterrupt": "1155",
        "PcdAppleAnsPmgrResetBase": "0x380700300",
        "PcdAppleAnsPmgrApcieStBase": "0x380700410",
        "PcdAppleAnsPmgrApcieStSysBase": "0x380700520",
        "PcdAppleAnsPmgrApcieSt1SysBase": "0",
        "PcdAppleUsbDisabledAcpiPolicy": "TRUE",
        "PcdAppleMtpAcpiPolicy": "TRUE",
    },
    "J815BoardPkg": {
        "PcdAppleNumDwc3Controllers": "4",
        "PcdAppleNumDwc3Darts": "8",
        "PcdAppleUsb3PipeSwitchPortMask": "0",
        "PcdAppleUsb4RoutedPipeSwitchPortMask": "0",
        "PcdAppleAnsPublishedInterrupt": "996",
        "PcdAppleAnsExpectedPhysicalInterrupt": "1155",
        "PcdAppleAnsPmgrResetBase": "0x380700300",
        "PcdAppleAnsPmgrApcieStBase": "0x380700410",
        "PcdAppleAnsPmgrApcieStSysBase": "0x380700520",
        "PcdAppleAnsPmgrApcieSt1SysBase": "0",
        "PcdAppleUsbDisabledAcpiPolicy": "TRUE",
        "PcdAppleMtpAcpiPolicy": "TRUE",
        "PcdAppleMtpRequireSmcGpioReset": "TRUE",
    },
}


def _strip_c_comments_only(text: str) -> str:
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if c == "/" and nxt == "*":
            end = text.find("*/", i + 2)
            span_end = n if end < 0 else end + 2
            out.append(" " + "\n" * text.count("\n", i, span_end))
            i = span_end
        elif c == "/" and nxt == "/":
            end = text.find("\n", i)
            i = n if end < 0 else end
            out.append(" ")
        elif c == '"':
            out.append(c)
            i += 1
            while i < n:
                ch = text[i]
                out.append(ch)
                i += 1
                if ch == "\\" and i < n:
                    out.append(text[i])
                    i += 1
                elif ch == '"':
                    break
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _compile_asl_bytes(asl_path: Path, extra_cpp_args: list[str] | None = None) -> bytes:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        fake_inc = tdp / "inc"
        (fake_inc / "IndustryStandard").mkdir(parents=True, exist_ok=True)
        (fake_inc / "IndustryStandard/Acpi65.h").write_text("", encoding="utf-8")
        pre = tdp / "out.i"
        out = tdp / "out"
        cmd = [
            "clang", "-E", "-P", "-x", "c",
            f"-I{INC_DIR}",
            f"-I{fake_inc}",
            f"-I{asl_path.parent}",
        ]
        if extra_cpp_args:
            cmd.extend(extra_cpp_args)
        cmd.extend([str(asl_path), "-o", str(pre)])
        pp = subprocess.run(cmd, capture_output=True, text=True)
        if pp.returncode != 0:
            raise AssertionError(f"clang -E failed for {asl_path}: {pp.stderr}")
        iasl = subprocess.run(
            ["iasl", "-vw", "6035", "-p", str(out), str(pre)],
            capture_output=True, text=True,
        )
        if iasl.returncode != 0:
            raise AssertionError(f"iasl failed for {asl_path}:\n{iasl.stdout}\n{iasl.stderr}")
        return out.with_suffix(".aml").read_bytes()


def _disassemble_aml(aml_bytes: bytes) -> str:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        aml = tdp / "t.aml"
        aml.write_bytes(aml_bytes)
        r = subprocess.run(
            ["iasl", "-d", "-p", str(tdp / "t"), str(aml)],
            capture_output=True, text=True,
        )
        if r.returncode != 0:
            raise AssertionError(f"iasl -d failed:\n{r.stdout}\n{r.stderr}")
        return (tdp / "t.dsl").read_text(encoding="utf-8")


def _resolve_dsc_inc_pcds(path: Path, seen: set[Path] | None = None) -> tuple[dict[str, str], set[str]]:
    if seen is None:
        seen = set()
    pcds: dict[str, str] = {}
    includes: set[str] = set()
    if path in seen:
        return pcds, includes
    seen.add(path)
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        m_inc = re.match(r"^!include\s+(\S+)$", line)
        if m_inc:
            inc_rel = m_inc.group(1)
            includes.add(inc_rel)
            inc_path = MU_ROOT / "Platform" / inc_rel
            if inc_path.is_file():
                sub_pcds, sub_incs = _resolve_dsc_inc_pcds(inc_path, seen)
                pcds.update(sub_pcds)
                includes.update(sub_incs)
            continue
        m_pcd = re.match(r"^[A-Za-z0-9_]+\.(Pcd[A-Za-z0-9_]+)\|(.+)$", line)
        if m_pcd:
            pcds[m_pcd.group(1)] = m_pcd.group(2).strip()
    return pcds, includes


def _flatten_local_headers(src: Path, seen: set[Path] | None = None) -> str:
    if seen is None:
        seen = set()
    if src in seen:
        return ""
    seen.add(src)
    out: list[str] = []
    for line in src.read_text(encoding="utf-8").splitlines():
        m = re.match(r'\s*#include\s+"([^"]+)"', line)
        if m:
            hdr = (src.parent / m.group(1)).resolve()
            if hdr.is_file():
                out.append(_flatten_local_headers(hdr, seen))
                continue
        if re.match(r"\s*#include\s+<", line):
            continue
        out.append(line)
    return "\n".join(out) + "\n"


def _extract_c_function(source: str, name: str) -> str:
    head = source.index(f"\n{name} (\n") + 1
    while True:
        prev = source.rindex("\n", 0, head - 1) + 1
        if not re.fullmatch(r"[A-Z_]+", source[prev : head - 1]):
            break
        head = prev
    tail = source.index("\n}\n", head) + 3
    return source[head:tail]


GATE_HARNESS_C = r"""
#include <assert.h>
#include "acpi-table-loop-host.h"
#define AURA_ACPI_PATCH_HELPERS_AML 1
#include "cpuf_fn.inc"

struct HOST_DT_NODE { int id; };

BOOLEAN HostPcd_PcdAppleCpuFreqAcpiPolicy  = TRUE;
BOOLEAN HostPcd_PcdAppleG17GpuProbe        = TRUE;
BOOLEAN HostPcd_PcdAppleJ813DisplayDevice  = TRUE;
BOOLEAN HostPcd_PcdAppleJ813UnifiedDisplay = FALSE;
BOOLEAN HostPcd_PcdAppleJ813GpuLocalPool   = FALSE;
BOOLEAN HostPcd_PcdAppleN1BusHandoff       = TRUE;
BOOLEAN HostPcd_PcdAppleJ516cUnifiedDisplay = TRUE;
BOOLEAN HostPcd_PcdAppleJ313UnifiedDisplay  = TRUE;
BOOLEAN HostPcd_PcdAppleUsbDisabledAcpiPolicy = TRUE;
BOOLEAN HostPcd_PcdAppleMtpAcpiPolicy      = TRUE;
UINT32  HostPcd_PcdAppleSocIdentifier      = 0x8142U;

static char g_last_hid[16];
static char g_last_cid[16];
static int  g_installed_cnt;
static UINT64 g_mem_bases[32];
static UINT64 g_mem_lens[32];
static int  g_mem_cnt;

typedef struct {
  UINT32 chip_id;
  UINT32 board_id;
  int    cpufreq_marker;
  int    unified_marker;
  int    has_dcp;
  int    has_disp0;
} TEST_ADT;

static TEST_ADT T;
static struct HOST_DT_NODE g_chosen = {1}, g_arm_io = {2}, g_sgx = {3}, g_gfx_asc = {4},
                           g_disp0 = {5}, g_dcp = {6}, g_dart_disp0 = {7}, g_dart_dcp = {8};

void Violation(const char *fmt, ...) { (void)fmt; abort(); }

dt_node_t *dt_get(const char *path) {
  if (!path) return NULL;
  if (!strcmp(path, "/chosen")) return &g_chosen;
  if (!strcmp(path, "/arm-io")) return &g_arm_io;
  if (!strcmp(path, "/arm-io/sgx")) return &g_sgx;
  if (!strcmp(path, "/arm-io/gfx-asc")) return &g_gfx_asc;
  if (!strcmp(path, "/arm-io/disp0")) return T.has_disp0 ? &g_disp0 : NULL;
  if (!strcmp(path, "/arm-io/dcp")) return T.has_dcp ? &g_dcp : NULL;
  if (!strcmp(path, "/arm-io/dart-disp0")) return &g_dart_disp0;
  if (!strcmp(path, "/arm-io/dart-dcp")) return &g_dart_dcp;
  return NULL;
}

typedef struct __attribute__((packed)) {
  UINT64 Phys;
  UINT64 Virt;
  UINT64 Remap;
  UINT32 Size;
  UINT32 Flags;
} SEG_RANGE;

static SEG_RANGE g_seg0 = { 0x10400800000ULL, 0x10400800000ULL, 0x10400800000ULL, 0x60000U, 0U };

static UINT64 g_sgx_bases[6] = {
  0x10400000000ULL, 0x10400100000ULL, 0x10400200000ULL,
  0x10400300000ULL, 0x10400400000ULL, 0x10400600000ULL
};
static UINT64 g_sgx_sizes[6] = {
  0x4000ULL, 0x4000ULL, 0x44000ULL, 0x4000ULL, 0x12C000ULL, 0x8000ULL
};

void *dt_node_prop(dt_node_t *node, const char *name, size_t *len) {
  static UINT32 u32_val;
  static char compat[] = "apple,dcp\0";
  if (len) *len = 0;
  if (!node || !name) return NULL;
  if (node == &g_chosen) {
    if (!strcmp(name, "chip-id")) { u32_val = T.chip_id; if (len) *len = 4; return &u32_val; }
    if (!strcmp(name, "board-id")) { u32_val = T.board_id; if (len) *len = 4; return &u32_val; }
    if (!strcmp(name, "aura,windows-cpufreq-v1")) {
      if (T.cpufreq_marker < 0) return NULL;
      u32_val = (UINT32)T.cpufreq_marker; if (len) *len = 4; return &u32_val;
    }
    if (!strcmp(name, "aura,windows-unified-display-v1")) {
      if (T.unified_marker < 0) return NULL;
      u32_val = (UINT32)T.unified_marker; if (len) *len = 4; return &u32_val;
    }
    return NULL;
  }
  if (node == &g_dcp || node == &g_disp0) {
    if (!strcmp(name, "compatible")) { if (len) *len = sizeof(compat); return compat; }
    return NULL;
  }
  if (node == &g_gfx_asc) {
    if (!strcmp(name, "segment-ranges")) { if (len) *len = sizeof(g_seg0); return &g_seg0; }
    return NULL;
  }
  if (node == &g_sgx) {
    static const char *names[6] = {
      "gfx-handoff", "gpu-region", "gfx-shared-region",
      "gfx-shared-l2-region", "gfx-data", "gfx-data-shared-ro"
    };
    for (int i = 0; i < 6; i++) {
      char nb[64], ns[64];
      snprintf(nb, sizeof(nb), "%s-base", names[i]);
      snprintf(ns, sizeof(ns), "%s-size", names[i]);
      if (!strcmp(name, nb)) { if (len) *len = 8; return &g_sgx_bases[i]; }
      if (!strcmp(name, ns)) { if (len) *len = 8; return &g_sgx_sizes[i]; }
    }
  }
  return NULL;
}

void *dt_prop(dt_node_t *node, const char *name, size_t *len) {
  return dt_node_prop(node, name, len);
}

void *dt_get_prop(const char *path, const char *name, size_t *len) {
  return dt_node_prop(dt_get(path), name, len);
}

int dt_node_reg(dt_node_t *node, int idx, UINT64 *base, UINT64 *size) {
  if (node == &g_sgx && idx == 0) { *base = 0x408000000ULL; *size = 0x2000000ULL; return 0; }
  if (node == &g_gfx_asc && idx == 0) { *base = 0x40A400000ULL; *size = 0x6C000ULL; return 0; }
  if (node == &g_disp0) {
    static const UINT64 db[5] = { 0x384000000ULL, 0x385320000ULL, 0x385344000ULL, 0x386800000ULL, 0x2903D0000ULL };
    static const UINT64 ds[5] = { 0x690000ULL, 0x4000ULL, 0x4000ULL, 0x800000ULL, 0x4000ULL };
    if (idx >= 0 && idx < 5) { *base = db[idx]; *size = ds[idx]; return 0; }
  }
  if (node == &g_dart_disp0 && idx == 0) { *base = 0x385304000ULL; *size = 0x4000ULL; return 0; }
  if (node == &g_dart_dcp && idx == 0) { *base = 0x38530C000ULL; *size = 0x4000ULL; return 0; }
  return -1;
}

static EFI_STATUS MockGetMemorySpaceMap(UINTN *Count, EFI_GCD_MEMORY_SPACE_DESCRIPTOR **Map) {
  *Count = 0; *Map = NULL; return EFI_SUCCESS;
}
static HOST_DXE_SERVICES g_ds_impl = { .GetMemorySpaceMap = MockGetMemorySpaceMap };
HOST_DXE_SERVICES *gDS = &g_ds_impl;

VOID *GetFirstGuidHob(CONST EFI_GUID *g) { (void)g; return NULL; }
VOID *GetNextGuidHob(CONST EFI_GUID *g, CONST VOID *h) { (void)g; (void)h; return NULL; }
VOID FreePool(VOID *p) { free(p); }
VOID *AllocatePool(UINTN sz) { return malloc(sz ? sz : 1); }
VOID *AllocateCopyPool(UINTN sz, CONST VOID *src) { void *p = malloc(sz ? sz : 1); if (p && sz) memcpy(p, src, sz); return p; }
UINT8 CalculateCheckSum8(CONST UINT8 *buf, UINTN sz) { UINT8 s = 0; for (UINTN i = 0; i < sz; i++) s += buf[i]; return s; }
UINTN AsciiSPrint(CHAR8 *buf, UINTN sz, CONST CHAR8 *fmt, ...) {
  va_list ap; va_start(ap, fmt); int n = vsnprintf(buf, sz, fmt, ap); va_end(ap); return n < 0 ? 0 : (UINTN)n;
}
void HostDebugPrint(UINTN lvl, const char *fmt, ...) { (void)lvl; (void)fmt; }

EFI_STATUS AmlCodeGenDefinitionBlock(CONST CHAR8 *s, CONST CHAR8 *o, CONST CHAR8 *t, UINT32 r, AML_ROOT_NODE_HANDLE *out) {
  (void)s; (void)o; (void)t; (void)r; *out = (VOID *)1; return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenScope(CONST CHAR8 *n, AML_ROOT_NODE_HANDLE p, AML_OBJECT_NODE_HANDLE *out) {
  (void)n; (void)p; *out = (VOID *)1; return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenDevice(CONST CHAR8 *n, AML_OBJECT_NODE_HANDLE p, AML_OBJECT_NODE_HANDLE *out) {
  (void)n; (void)p; *out = (VOID *)1; return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenNameString(CONST CHAR8 *n, CONST CHAR8 *v, AML_OBJECT_NODE_HANDLE p, AML_OBJECT_NODE_HANDLE *out) {
  (void)p; if (out) *out = NULL;
  if (!strcmp(n, "_HID")) snprintf(g_last_hid, sizeof(g_last_hid), "%s", v);
  if (!strcmp(n, "_CID")) snprintf(g_last_cid, sizeof(g_last_cid), "%s", v);
  return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenNameInteger(CONST CHAR8 *n, UINT64 v, AML_OBJECT_NODE_HANDLE p, AML_OBJECT_NODE_HANDLE *out) {
  (void)n; (void)v; (void)p; if (out) *out = NULL; return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenNameResourceTemplate(CONST CHAR8 *n, AML_OBJECT_NODE_HANDLE p, AML_OBJECT_NODE_HANDLE *out) {
  (void)n; (void)p; *out = (VOID *)1; return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenNamePackage(CONST CHAR8 *n, AML_OBJECT_NODE_HANDLE p, AML_OBJECT_NODE_HANDLE *out) {
  (void)n; (void)p; *out = (VOID *)1; return EFI_SUCCESS;
}
EFI_STATUS AmlAddDeviceDataDescriptorPackage(CONST EFI_GUID *g, AML_OBJECT_NODE_HANDLE d, AML_OBJECT_NODE_HANDLE *out) {
  (void)g; (void)d; *out = (VOID *)1; return EFI_SUCCESS;
}
EFI_STATUS AmlAddNameIntegerPackage(CONST CHAR8 *n, UINT64 v, AML_OBJECT_NODE_HANDLE p) {
  (void)n; (void)v; (void)p; return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenRdQWordMemory(BOOLEAN rc, BOOLEAN pd, BOOLEAN mn, BOOLEAN mx,
                                   AML_MEMORY_ATTRIBUTES_MEM c, BOOLEAN rw,
                                   UINT64 g, UINT64 lo, UINT64 hi, UINT64 tr, UINT64 len,
                                   UINT8 ri, CONST CHAR8 *rs, AML_MEMORY_ATTRIBUTES_MTP mtp,
                                   BOOLEAN trans, AML_OBJECT_NODE_HANDLE crs, AML_OBJECT_NODE_HANDLE *out) {
  (void)rc; (void)pd; (void)mn; (void)mx; (void)c; (void)rw; (void)g; (void)hi; (void)tr;
  (void)ri; (void)rs; (void)mtp; (void)trans; (void)crs;
  if (out) *out = NULL;
  if (g_mem_cnt < 32) { g_mem_bases[g_mem_cnt] = lo; g_mem_lens[g_mem_cnt] = len; g_mem_cnt++; }
  return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenRdInterrupt(BOOLEAN rc, BOOLEAN e, BOOLEAN p, BOOLEAN s, UINT32 *irqs, UINT8 cnt,
                                 AML_OBJECT_NODE_HANDLE crs, AML_OBJECT_NODE_HANDLE *out) {
  (void)rc; (void)e; (void)p; (void)s; (void)irqs; (void)cnt; (void)crs; if (out) *out = NULL; return EFI_SUCCESS;
}
EFI_STATUS AmlSerializeDefinitionBlock(AML_ROOT_NODE_HANDLE r, EFI_ACPI_DESCRIPTION_HEADER **out) {
  (void)r;
  EFI_ACPI_DESCRIPTION_HEADER *hdr = calloc(1, sizeof(*hdr));
  hdr->Signature = SIGNATURE_32('S','S','D','T');
  hdr->Length = sizeof(*hdr);
  *out = hdr;
  return EFI_SUCCESS;
}
EFI_STATUS AmlDeleteTree(AML_ROOT_NODE_HANDLE r) { (void)r; return EFI_SUCCESS; }

static EFI_STATUS MockInstallAcpiTable(EFI_ACPI_TABLE_PROTOCOL *this, void *buf, UINTN sz, UINTN *key) {
  (void)this; (void)buf; (void)sz; if (key) *key = 1; g_installed_cnt++; return EFI_SUCCESS;
}

#include "gpu_pool_hdr.inc"
#include "unified_unit.inc"
#include "g17_unit.inc"
#include "disp_unit.inc"
#include "generic_gpu_unit.inc"

int main(void) {
  EFI_ACPI_TABLE_PROTOCOL acpi = { MockInstallAcpiTable };
  EFI_ACPI_DESCRIPTION_HEADER hdr;

  /* H1: *CPUF SSDT must be withheld fail-closed even when cpufreq marker == 1 & chip matches */
  memset(&T, 0, sizeof(T));
  T.chip_id = 0x8142U;
  T.cpufreq_marker = 1;
  T.unified_marker = -1;
  T.has_dcp = 1;
  T.has_disp0 = 1;

  memset(&hdr, 0, sizeof(hdr));
  hdr.Signature = SIGNATURE_32('S','S','D','T');
  hdr.Length = sizeof(hdr);
  memcpy(&hdr.OemTableId, "J813CPUF", 8);
  assert(!AppleCpuFreqTableAdmitted(&hdr, sizeof(hdr)));
  memcpy(&hdr.OemTableId, "J804CPUF", 8);
  assert(!AppleCpuFreqTableAdmitted(&hdr, sizeof(hdr)));
  memcpy(&hdr.OemTableId, "J414CPUF", 8);
  assert(!AppleCpuFreqTableAdmitted(&hdr, sizeof(hdr)));
  /* Non-CPUF SSDTs must still pass through untouched */
  memcpy(&hdr.OemTableId, "AURA813N", 8);
  assert(AppleCpuFreqTableAdmitted(&hdr, sizeof(hdr)));

  /* H2: Legacy split AURA817G (AURA8170) and AURA818D (AURA8180) must be withheld fail-closed */
  memcpy(&hdr.OemTableId, "AURA817G", 8);
  assert(!AppleG17GpuTableAdmitted(&hdr, sizeof(hdr)));
  memcpy(&hdr.OemTableId, "AURA818D", 8);
  assert(!AppleJ813DisplayTableAdmitted(&hdr, sizeof(hdr)));

  /* H6: AuraGenericGpuDevice emits AURAAGX0 + _CID AURA6031 for both T6031 and T6034 */
  T.unified_marker = 1;
  T.chip_id = 0x6034U;
  T.board_id = 0x06U;
  g_installed_cnt = 0; g_mem_cnt = 0; g_last_hid[0] = 0; g_last_cid[0] = 0;
  assert(AuraInstallGenericGpuTable(&acpi) == EFI_SUCCESS);
  assert(g_installed_cnt == 1);
  assert(!strcmp(g_last_hid, "AURAAGX0"));
  assert(!strcmp(g_last_cid, "AURA6031"));
  assert(g_mem_cnt == 16);

  T.chip_id = 0x6031U;
  g_installed_cnt = 0; g_mem_cnt = 0; g_last_hid[0] = 0; g_last_cid[0] = 0;
  assert(AuraInstallGenericGpuTable(&acpi) == EFI_SUCCESS);
  assert(g_installed_cnt == 1);
  assert(!strcmp(g_last_hid, "AURAAGX0"));
  assert(!strcmp(g_last_cid, "AURA6031"));
  assert(g_mem_cnt == 16);

  printf("{\"suite\":\"wave6d-gates\",\"result\":\"passed\"}\n");
  return 0;
}
"""


class Wave6DBoardConvergenceAndAcpiHidsTest(unittest.TestCase):
    def test_h1_h2_h5_retired_legacy_asl_files_and_hids_eliminated(self) -> None:
        # 1. Retired ASL files must not exist
        for rel in RETIRED_ASL_PATHS:
            self.assertFalse((MU_ROOT / rel).exists(), f"Retired ASL still exists: {rel}")

        # 2. No DeviceAcpiTables.inf may reference retired CPUF.asl, GPU.asl, DISP.asl, LIDA.asl
        for inf in sorted((MU_ROOT / "Platform").rglob("DeviceAcpiTables.inf")):
            rel = inf.relative_to(MU_ROOT).as_posix()
            for lineno, raw in enumerate(inf.read_text(encoding="utf-8").splitlines(), 1):
                code = raw.split("#", 1)[0].strip()
                for retired in ("CPUF.asl", "GPU.asl", "DISP.asl", "LIDA.asl"):
                    self.assertNotEqual(
                        code, retired, f"{rel}:{lineno}: still lists retired {retired}"
                    )

        # 3. No ASL/ASI or AcpiPlatformDxe publisher may emit any of the 7 retired HIDs
        asl_hid_re = re.compile(
            r'Name\s*\(\s*_(?:HID|CID)\s*,\s*(?:Package\s*\([^)]*\)\s*\{([^}]+)\}|"([^"]+)")',
            re.S,
        )
        c_hid_pats = (
            re.compile(r'AmlCodeGenNameString\s*\(\s*"_(?:HID|CID)"\s*,\s*"([^"]+)"', re.S),
            re.compile(r'\.(?:[A-Za-z0-9_]*(?:Hid|Cid)|Hid|Cid)\s*=\s*"((?:NTAS|AURA|APPL)[0-9A-Z]{4})"'),
            re.compile(r'"(AURA8142|AURA8170|AURA8180|NTAS0023|NTAS0031|NTAS0070|NTAS0082)"'),
        )
        retired_set = set(RETIRED_HIDS)
        for root in (MU_ROOT / "Platform", MU_ROOT / "Silicon/Apple"):
            for path in sorted(root.rglob("*")):
                if not path.is_file():
                    continue
                suf = path.suffix.lower()
                rel = path.relative_to(MU_ROOT).as_posix()
                if suf in (".asl", ".asi"):
                    txt = _strip_c_comments_only(path.read_text(encoding="utf-8", errors="replace"))
                    for m in asl_hid_re.finditer(txt):
                        vals = [m.group(2)] if m.group(2) else re.findall(r'"([^"]+)"', m.group(1))
                        for v in vals:
                            self.assertNotIn(
                                v.upper(), retired_set, f"{rel}: still emits retired HID {v}"
                            )
                elif suf in (".c", ".h") and ("AcpiPlatformDxe" in rel or "Publisher" in path.name):
                    txt = _strip_c_comments_only(path.read_text(encoding="utf-8", errors="replace"))
                    for pat in c_hid_pats:
                        for m in pat.finditer(txt):
                            self.assertNotIn(
                                m.group(1).upper(),
                                retired_set,
                                f"{rel}: still emits retired HID {m.group(1)}",
                            )

        # 4. Tools/add-machine.py no longer lists retired LIDA.asl
        add_mach = (MU_ROOT / "Tools/add-machine.py").read_text(encoding="utf-8")
        self.assertNotIn("LIDA.asl", add_mach)

        # 5. Platform defaults no longer default to retired HID 23 or standalone display 1
        pre = (MU_ROOT / "Platform/ApplePlatformDefaults.pre.dsc.inc").read_text(encoding="utf-8")
        self.assertRegex(pre, r"(?m)^\s*DEFINE\s+NTASI_GPU_ACPI_HID\s*=\s*24\s*$")
        self.assertRegex(pre, r"(?m)^\s*DEFINE\s+NTASI_ENABLE_DISPLAY_ACPI_PUBLICATION\s*=\s*0\s*$")
        for dev in ("j414s", "j813", "j413"):
            defs = dict(Features.defines(dev))
            self.assertEqual(defs["BLD_*_NTASI_GPU_ACPI_HID"], "24", f"{dev}: expected HID 24")

        # 6. Aura /chosen/aura,windows-cpufreq-v1 marker remains consumed by Mu
        pei_common = (
            MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Include/Library/AppleMemoryInitPeiCommon.c.inc"
        ).read_text(encoding="utf-8")
        self.assertIn('"aura,windows-cpufreq-v1"', pei_common)

    def test_h2_h3_h4_h6_acpi_publishers_fail_closed_and_preserve_live_hids_e2e(self) -> None:
        acpi_c = (ACPI_DIR / "AcpiPlatform.c").read_text(encoding="utf-8")
        acpi_h = (ACPI_DIR / "AcpiPlatformInternal.h").read_text(encoding="utf-8")
        pub_c = (ACPI_DIR / "AcpiDisplayGpuPublisher.c").read_text(encoding="utf-8")
        bds_c = (
            MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Library/DeviceBootManagerLib/DeviceBootManagerLib.c"
        ).read_text(encoding="utf-8")

        # H3: NtasiInstallDisplayTable (NTAS0070) and NTAS0023 retired cleanly
        self.assertNotIn("NtasiInstallDisplayTable", acpi_c)
        self.assertNotIn("NtasiInstallDisplayTable", acpi_h)
        self.assertNotIn("NtasiInstallDisplayTable", pub_c)
        self.assertNotIn('"NTAS0023"', pub_c)
        self.assertNotIn('"NTAS0070"', pub_c)
        # H4: Active NTAS0024 WDDM publisher preserved
        self.assertIn('"NTAS0024"', pub_c)
        self.assertIn("NtasiSelectLegacyDisplayWindows", pub_c)
        # H2: AuroraBios DirectScanout=0 uninstalls unified SSDT instead of swapping to deleted AURA817G
        self.assertNotIn('"AURA817G"', bds_c)

        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            cpuf_fn = _extract_c_function(acpi_c, "AppleCpuFreqTableAdmitted")
            (tdp / "cpuf_fn.inc").write_text(cpuf_fn, encoding="utf-8")
            pool_h = (INC_DIR / "IndustryStandard/AuraJ813GpuPool.h").read_text(encoding="utf-8")
            (tdp / "gpu_pool_hdr.inc").write_text(
                "\n".join(l for l in pool_h.splitlines() if not l.strip().startswith("#include <")) + "\n",
                encoding="utf-8",
            )
            seen: set[Path] = set()
            (tdp / "unified_unit.inc").write_text(
                _flatten_local_headers(ACPI_DIR / "AuraJ813UnifiedDisplay.c", seen), encoding="utf-8"
            )
            (tdp / "g17_unit.inc").write_text(
                _flatten_local_headers(ACPI_DIR / "AuraG17GpuDevice.c", seen), encoding="utf-8"
            )
            (tdp / "disp_unit.inc").write_text(
                _flatten_local_headers(ACPI_DIR / "AuraJ813DisplayDevice.c", seen), encoding="utf-8"
            )
            (tdp / "generic_gpu_unit.inc").write_text(
                _flatten_local_headers(ACPI_DIR / "AuraGenericGpuDevice.c", seen), encoding="utf-8"
            )
            harness = tdp / "harness.c"
            harness.write_text(GATE_HARNESS_C, encoding="utf-8")
            exe = tdp / "wave6d_gates"
            subprocess.run(
                [
                    "clang", "-std=c17", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-parameter", "-Wno-unused-function",
                    "-fsanitize=address,undefined",
                    f"-I{tdp}",
                    f"-I{MU_ROOT / 'Tests/e2e'}",
                    f"-I{INC_DIR}",
                    str(harness), "-o", str(exe),
                ],
                check=True,
            )
            res = subprocess.run([str(exe)], check=True, text=True, capture_output=True)
            data = json.loads(res.stdout.strip())
            self.assertEqual(data["result"], "passed")

    def test_h7_j813_critical_contracts_preserved(self) -> None:
        if shutil.which("iasl") is None:
            self.skipTest("iasl not installed")

        j813 = MU_ROOT / "Platform/J813BoardPkg/AcpiTables"
        n1_aml = _compile_asl_bytes(j813 / "N1.asl")
        n1_dsl = _disassemble_aml(n1_aml)
        self.assertIn('"AURA8130"', n1_dsl)
        # Extended Interrupt descriptor: tag 0x89, len 0x0006, flags 0x03 (Consumer|Edge|ActiveHigh|Excl),
        # count 0x01, GSIV 950 (0x000003B6 LE = b6 03 00 00).
        self.assertIn(
            b"\x89\x06\x00\x03\x01\xb6\x03\x00\x00",
            n1_aml,
            "N1.asl must preserve GSIV 950 (0x3B6) Extended Interrupt descriptor",
        )

        gpuf_aml = _compile_asl_bytes(j813 / "GPUF.asl")
        gpuf_dsl = _disassemble_aml(gpuf_aml)
        self.assertIn('"AURAAGX0"', gpuf_dsl)
        self.assertIn('"AURA8171"', gpuf_dsl)
        # Extended Interrupt descriptor for IRQs 998, 999, 779 (0x3E6, 0x3E7, 0x30B)
        self.assertIn(
            b"\x89\x0e\x00\x01\x03" + struct.pack("<III", 998, 999, 779),
            gpuf_aml,
            "GPUF.asl must preserve AGX/DCP IRQs 998, 999, 779",
        )

        gpup_aml = _compile_asl_bytes(j813 / "GPUP.asl")
        gpup_dsl = _disassemble_aml(gpup_aml)
        self.assertIn('"AURAAGX0"', gpup_dsl)
        self.assertIn('"AURA8171"', gpup_dsl)
        self.assertIn(
            struct.pack("<Q", 0xA170006000000000),
            gpup_aml,
            "GPUP.asl must preserve GPU local-memory pool placeholder 0xA170006000000000",
        )

        smcg_dsl = _disassemble_aml(_compile_asl_bytes(j813 / "SMCG.asl"))
        self.assertIn('"NTAS0052"', smcg_dsl)
        self.assertIn("ntasp,smc-gpio-pin-afe-reset", smcg_dsl)
        self.assertIn("0x1C", smcg_dsl)  # pin 28
        self.assertIn("0x1D", smcg_dsl)  # pin 29

    def test_b1_shared_acpi_templates_byte_exact_aml_parity(self) -> None:
        if shutil.which("iasl") is None:
            self.skipTest("iasl not installed")

        # Shared templates must exist
        for tmpl in (
            "Silicon/Apple/AppleSiliconPkg/Include/Acpi/AppleSmcgSsdt.asi",
            "Silicon/Apple/AppleSiliconPkg/Include/Acpi/AppleKblSsdt.asi",
            "Silicon/Apple/AppleSiliconPkg/Include/Acpi/AppleAopaSsdt.asi",
            "Silicon/Apple/AppleSiliconPkg/Include/Acpi/AppleDsdtCommon.asi",
        ):
            self.assertTrue((MU_ROOT / tmpl).is_file(), f"Missing shared template: {tmpl}")

        # Verify every SMCG.asl, KBL.asl, AOPA.asl includes its shared template (or parent wrapper)
        # AND compiles to byte-for-byte identical AML.
        for mapping, tmpl_name in (
            (EXPECTED_SMCG_AML_SHA256, "Acpi/AppleSmcgSsdt.asi"),
            (EXPECTED_KBL_AML_SHA256, "Acpi/AppleKblSsdt.asi"),
            (EXPECTED_AOPA_AML_SHA256, "Acpi/AppleAopaSsdt.asi"),
        ):
            for rel, expected_sha in sorted(mapping.items()):
                path = MU_ROOT / rel
                txt = path.read_text(encoding="utf-8")
                with self.subTest(asl=rel):
                    self.assertTrue(
                        (tmpl_name in txt) or ("BoardPkg/AcpiTables/" in txt),
                        f"{rel}: must include <{tmpl_name}> or a parent BoardPkg wrapper",
                    )
                    aml = _compile_asl_bytes(path)
                    actual_sha = hashlib.sha256(aml).hexdigest()
                    self.assertEqual(
                        actual_sha,
                        expected_sha,
                        f"{rel}: AML SHA-256 drifted from pre-convergence baseline",
                    )

        # Verify DSDT.asl files (GenericBoardPkg PCIe=0/1 + converged measured BoardPkgs)
        # keep exact byte-for-byte AML parity.
        pcd_stubs = """
#define FixedPcdGet64(x) x
#define FixedPcdGet32(x) x
#define PcdPciExpressBaseAddress 0x1CB0000000
#define PcdPciBusMin 0
#define PcdPciBusMax 4
#define PcdPciBusCount 5
#define PcdPciMmio32Base 0x80000000
#define PcdPciMmio32Limit 0xBFFFFFFF
#define PcdPciMmio32Translation 0xB00000000
#define PcdPciMmio32Size 0x40000000
#define PcdPciMmio64Base 0xBC0000000
#define PcdPciMmio64Limit 0xBDFFFFFFF
#define PcdPciMmio64Translation 0
#define PcdPciMmio64Size 0x20000000
"""
        with tempfile.TemporaryDirectory() as td:
            hdr = Path(td) / "pcd_stubs.h"
            hdr.write_text(pcd_stubs, encoding="utf-8")
            for (rel, has_pcie), expected_sha in sorted(EXPECTED_DSDT_AML_SHA256.items()):
                path = MU_ROOT / rel
                with self.subTest(dsdt=rel, has_pcie=has_pcie):
                    aml = _compile_asl_bytes(
                        path,
                        extra_cpp_args=[
                            "-include", str(hdr),
                            f"-DNTASI_SOC_HAS_PCIE={has_pcie}",
                            "-DNTASI_ENABLE_XHC2=1",
                        ],
                    )
                    actual_sha = hashlib.sha256(aml).hexdigest()
                    self.assertEqual(
                        actual_sha,
                        expected_sha,
                        f"{rel} (PCIE={has_pcie}): DSDT AML SHA-256 drifted",
                    )

        # Verify GenericBoardPkg + measured boards actually use AppleDsdtCommon.asi
        for rel in (
            "Platform/GenericBoardPkg/AcpiTables/DSDT.asl",
            "Platform/J514sBoardPkg/AcpiTables/DSDT.asl",
            "Platform/J516cBoardPkg/AcpiTables/DSDT.asl",
            "Platform/J616cBoardPkg/AcpiTables/DSDT.asl",
            "Platform/J713BoardPkg/AcpiTables/DSDT.asl",
            "Platform/J714sBoardPkg/AcpiTables/DSDT.asl",
            "Platform/J773gBoardPkg/AcpiTables/DSDT.asl",
            "Platform/J804BoardPkg/AcpiTables/DSDT.asl",
            "Platform/J813BoardPkg/AcpiTables/DSDT.asl",
        ):
            txt = (MU_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("Acpi/AppleDsdtCommon.asi", txt, f"{rel}: should include <Acpi/AppleDsdtCommon.asi>")

    def test_b2_b3_b4_board_dsc_convergence_and_effective_pcd_parity(self) -> None:
        # B2: Every measured *BoardPkg.dsc.inc inherits GenericBoardPkg/GenericBoardPkg.dsc.inc
        # and resolves to the exact expected PCD set.
        for pkg_name, want_pcds in sorted(EXPECTED_BOARD_PCDS.items()):
            dsc_inc = MU_ROOT / "Platform" / pkg_name / f"{pkg_name}.dsc.inc"
            with self.subTest(board=pkg_name):
                pcds, incs = _resolve_dsc_inc_pcds(dsc_inc)
                if pkg_name != "GenericBoardPkg":
                    self.assertIn(
                        "GenericBoardPkg/GenericBoardPkg.dsc.inc",
                        incs,
                        f"{pkg_name}.dsc.inc must inherit GenericBoardPkg/GenericBoardPkg.dsc.inc",
                    )
                self.assertEqual(pcds, want_pcds, f"{pkg_name}: resolved PCDs drifted")

        # J616sBoardPkg.dsc.inc delegates cleanly to J616cBoardPkg.dsc.inc
        j616s_txt = (MU_ROOT / "Platform/J616sBoardPkg/J616sBoardPkg.dsc.inc").read_text(encoding="utf-8")
        self.assertIn("!include J616cBoardPkg/J616cBoardPkg.dsc.inc", j616s_txt)

        # B3: T8142MacBookAir.dsc.inc converges onto ApplePlatformDefaults.post.dsc.inc
        t8142_inc = (MU_ROOT / "Platform/MacBookAirFamilyPkg/T8142MacBookAir.dsc.inc").read_text(encoding="utf-8")
        self.assertIn("!include ApplePlatformDefaults.post.dsc.inc", t8142_inc)
        self.assertIn("-DNTASI_J813_AUDIO=1", t8142_inc)

        # J813 keeps PcdForceWindowsBootManager|FALSE parity; J815 gets TRUE from post.dsc.inc
        j813_dsc = (MU_ROOT / "Platform/MacBookAir2026Pkg/MacBookAir2026.dsc").read_text(encoding="utf-8")
        self.assertIn("PcdForceWindowsBootManager|FALSE", j813_dsc)
        self.assertIn("DEFINE APPLE_PLATFORM_LEGACY_FEATURE_FLAGS = FALSE", j813_dsc)
        j815_dsc = (MU_ROOT / "Platform/MacBookAir15M5Pkg/MacBookAir15M5.dsc").read_text(encoding="utf-8")
        self.assertIn("DEFINE APPLE_PLATFORM_LEGACY_FEATURE_FLAGS = FALSE", j815_dsc)

        # B4: Every single Platform/*Pkg/*.dsc includes pre and post defaults (directly or via family inc)
        all_dscs = sorted((MU_ROOT / "Platform").glob("*Pkg/*.dsc"))
        self.assertGreaterEqual(len(all_dscs), 55)
        for dsc in all_dscs:
            _, incs = _resolve_dsc_inc_pcds(dsc)
            rel = dsc.relative_to(MU_ROOT).as_posix()
            with self.subTest(dsc=rel):
                self.assertIn("ApplePlatformDefaults.pre.dsc.inc", incs, f"{rel} missing pre defaults")
                self.assertIn("ApplePlatformDefaults.post.dsc.inc", incs, f"{rel} missing post defaults")


if __name__ == "__main__":
    unittest.main()
