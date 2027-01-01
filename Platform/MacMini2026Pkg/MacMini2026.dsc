#
# Mac mini (M6, 2026 / J873gAP / Mac18,5) UEFI Platform DSC.
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[Defines]
  PLATFORM_NAME                          = MacMini2026
  PLATFORM_GUID                          = 3099D880-F883-4EF3-8563-E3524E5F7B29
!include ApplePlatformDefaults.pre.dsc.inc
  SECURE_BOOT_ENABLE                     = TRUE
  DEFINE T8152_SYSTEM_MEMORY_SIZE        = 0x600000000
  DEFINE NTASI_AURA_WINDOWS              = TRUE
  DEFINE NTASI_ENABLE_BATTERY_PUBLICATION = 0
  DEFINE APPLE_PLATFORM_LEGACY_FEATURE_FLAGS = FALSE

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=8152

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"Mac mini (M6, 2026)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac18,5"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"Mac mini (J873gAP)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosDisplayProductName|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdForceWindowsBootManager|TRUE

  gAppleSiliconPkgTokenSpaceGuid.PcdAppleNumDwc3Controllers|4
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleNumDwc3Darts|8

  # 1349 is /arm-io/ans interrupts[3] on T8152; 996 is the published GSIV
  # aliased in T8152FamilyPkg/AcpiTables/CSRT.aslc and Aura hv_aic_alias.c.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPublishedInterrupt|996
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsExpectedPhysicalInterrupt|1349

  # Live T8152 /arm-io/pmgr-child storage domains (no APCIE_SYS_ST1 on T8152).
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrResetBase|0x3007008A0
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieStBase|0x300700EA0
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieStSysBase|0x300701280
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieSt1SysBase|0

  # J873 DSDT (AUSD/X1EN/X3EN) participates in Aura runtime USB ownership policy.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleUsbDisabledAcpiPolicy|TRUE

[Components.common]
  MacMini2026Pkg/AcpiTables/DeviceAcpiTables.inf

!include MacMiniFamilyPkg/MacMiniFamilyPkg.dsc.inc
!include T8152FamilyPkg/T8152FamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc

[PcdsFixedAtBuild.common]
  # Deliberately after the !includes so desktop console settings win over shared defaults.
  # Auto scale (0): 1x on 720p/1080p external monitors, 2x on 4K/5K displays.
  gAppleSiliconPkgTokenSpaceGuid.PcdConsoleScaleDivisor|0
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleConnectUsbKeyboardConsole|FALSE
