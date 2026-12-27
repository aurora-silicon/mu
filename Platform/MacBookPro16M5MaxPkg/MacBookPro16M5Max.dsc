#
# MacBook Pro 16-inch (M5 Max, 2026 / J716c / Mac17,6) UEFI Platform DSC.
#
# Reuses J714sBoardPkg (identical T6050 silicon/MMIO/IRQ/DART/PMGR layout).
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[Defines]
  PLATFORM_NAME                  = MacBookPro16M5Max
  PLATFORM_GUID                  = 3E017EB2-48C4-4019-AF1B-32F81945A45E
!include ApplePlatformDefaults.pre.dsc.inc
  DEFINE T6050_BOARD_PKG         = J714sBoardPkg
  SECURE_BOOT_ENABLE             = TRUE
  DEFINE T6050_SYSTEM_MEMORY_SIZE = 0x600000000
  DEFINE NTASI_AURA_WINDOWS           = TRUE
  DEFINE MTP_HID_BUILD                = TRUE
  DEFINE APPLE_PLATFORM_LEGACY_FEATURE_FLAGS = FALSE

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=6050 -DNTASI_J813_EL2_SYSREG_ASSIST=1
  GCC:*_*_AARCH64_PP_FLAGS = -DNTASI_J813_EL2_SYSREG_ASSIST=1

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"M5 Max MacBook Pro (16-inch)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac17,6"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (Mac17,6)"

[Components.common]
  $(T6050_BOARD_PKG)/AcpiTables/DeviceAcpiTables.inf

!include J714sBoardPkg/J714sBoardPkg.dsc.inc
!include MacBookProFamilyPkg/MacBookProFamilyPkg.dsc.inc
!include T6050FamilyPkg/T6050FamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc

[PcdsFixedAtBuild.common]
  # Deliberately after !include T6050FamilyPkg.dsc.inc so M5 Max label and scaling win.
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosCpuModel|"Apple M5 Max"
  gAppleSiliconPkgTokenSpaceGuid.PcdConsoleScaleDivisor|2
