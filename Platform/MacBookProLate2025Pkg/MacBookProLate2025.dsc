#
# MacBook Pro 14-inch (M5, 2025 / J704 / Mac17,2) UEFI Platform DSC.
#
# Uses T8142FamilyPkg (10-core Apple M5) with Broadcom BCM4388 + GL9755 SDXC
# on apcie (NO N1 wireless bus) and 3 Type-C/USB4 ports (0, 1, 3).
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[Defines]
  PLATFORM_NAME                  = MacBookProLate2025
  PLATFORM_GUID                  = 28e8d1bb-24c7-41ca-95ca-756a4a1e26a8
!include ApplePlatformDefaults.pre.dsc.inc
  SECURE_BOOT_ENABLE             = TRUE
  DEFINE T8142_SYSTEM_MEMORY_SIZE = 0x600000000
  DEFINE NTASI_ENABLE_XHC2                 = 0
  DEFINE NTASI_USB3_PIPE_SWITCH_PORT_MASK  = 0x2
  DEFINE NTASI_ENABLE_DISPLAY_ACPI_PUBLICATION = 0
  DEFINE NTASI_AURA_WINDOWS                = TRUE
  DEFINE MTP_HID_BUILD                     = TRUE

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=8142 -DNTASI_J813_EL2_SYSREG_ASSIST=1
  GCC:*_*_AARCH64_PP_FLAGS = -DNTASI_J813_EL2_SYSREG_ASSIST=1

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"M5 MacBook Pro (14-inch)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac17,2"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (Mac17,2)"
  # J704 exposes usb-drd0, usb-drd1 and usb-drd3 (no usb-drd2).
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleNumDwc3Controllers|4
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleNumDwc3Darts|8
  # T8142 ANS interrupt & PMGR domains (identical to J813).
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPublishedInterrupt|996
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsExpectedPhysicalInterrupt|1155
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrResetBase|0x380700300
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieStBase|0x380700410
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieStSysBase|0x380700520
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieSt1SysBase|0
  # DSDT (AUSD/X*EN/PCEN), MCFG, CPUF, and MTP participate in Aura runtime policies.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleUsbDisabledAcpiPolicy|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleCpuFreqAcpiPolicy|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleMtpAcpiPolicy|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdApplePcieHandoffAcpiPolicy|TRUE

[Components.common]
  MacBookProLate2025Pkg/AcpiTables/DeviceAcpiTables.inf
  MdeModulePkg/Application/HelloWorld/HelloWorld.inf

!include MacBookProFamilyPkg/MacBookProFamilyPkg.dsc.inc
!include T8142FamilyPkg/T8142FamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc

[PcdsFixedAtBuild.common]
  # Deliberately after !includes so Retina 2x console scaling wins over family defaults.
  gAppleSiliconPkgTokenSpaceGuid.PcdConsoleScaleDivisor|2
