#
# MacBook Pro 14-inch (M6, 2026 / J804 / Mac18,1) UEFI Platform DSC.
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[Defines]
  PLATFORM_NAME                  = MacBookPro2026
  PLATFORM_GUID                  = 06C8FF88-D4B4-4DE1-9F1E-6839C04DA9ED
!include ApplePlatformDefaults.pre.dsc.inc
  DEFINE T8152_BOARD_PKG         = J804BoardPkg
  SECURE_BOOT_ENABLE             = TRUE
  DEFINE T8152_SYSTEM_MEMORY_SIZE = 0x600000000
  DEFINE NTASI_AURA_WINDOWS           = TRUE
  DEFINE MTP_HID_BUILD                = TRUE
  DEFINE APPLE_PLATFORM_LEGACY_FEATURE_FLAGS = FALSE

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=8152 -DNTASI_J813_EL2_SYSREG_ASSIST=1
  GCC:*_*_AARCH64_PP_FLAGS = -DNTASI_J813_EL2_SYSREG_ASSIST=1

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"M6 MacBook Pro (14-inch)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac18,1"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (Mac18,1)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosDisplayProductName|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdForceWindowsBootManager|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleConnectUsbKeyboardConsole|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleConnectAllForInternalShell|TRUE

[Components.common]
  $(T8152_BOARD_PKG)/AcpiTables/DeviceAcpiTables.inf

!include J804BoardPkg/J804BoardPkg.dsc.inc
!include MacBookProFamilyPkg/MacBookProFamilyPkg.dsc.inc
!include T8152FamilyPkg/T8152FamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc

[PcdsFixedAtBuild.common]
  # Deliberately after the !includes so machine console scaling wins over family defaults.
  gAppleSiliconPkgTokenSpaceGuid.PcdConsoleScaleDivisor|2
