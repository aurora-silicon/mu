#
# MacBook Pro 14-inch (M4 Pro, 2024 / J614s / Mac16,8) UEFI Platform DSC.
#
# Reuses J616sBoardPkg (identical T6040 silicon/MMIO/IRQ/DART/PMGR layout).
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[Defines]
  PLATFORM_NAME                          = MacBookPro14M4Pro
  PLATFORM_GUID                          = 361F9208-ABBC-4F24-85F3-30C841079F1B
!include ApplePlatformDefaults.pre.dsc.inc
  DEFINE T6040_SYSTEM_MEMORY_SIZE        = 0x600000000
  DEFINE T6040_BOARD_PKG                 = J616sBoardPkg
  SECURE_BOOT_ENABLE                     = TRUE
  DEFINE NTASI_ENABLE_DISPLAY_ACPI_PUBLICATION = 0
  DEFINE NTASI_AURA_WINDOWS              = TRUE
  DEFINE MTP_HID_BUILD                   = TRUE

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=6040

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x6040
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"M4 Pro MacBook Pro (14-inch)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac16,8"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (Mac16,8)"

[Components.common]
  $(T6040_BOARD_PKG)/AcpiTables/DeviceAcpiTables.inf

!include J616sBoardPkg/J616sBoardPkg.dsc.inc
!include MacBookProFamilyPkg/MacBookProFamilyPkg.dsc.inc
!include T6040FamilyPkg/T6040FamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdConsoleScaleDivisor|2
