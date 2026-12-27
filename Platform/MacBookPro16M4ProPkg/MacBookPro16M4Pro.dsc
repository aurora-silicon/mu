#
# MacBook Pro 16-inch (M4 Pro, 2024 / J616s / Mac16,7) UEFI Platform DSC.
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[Defines]
  PLATFORM_NAME                          = MacBookPro16M4Pro
  PLATFORM_GUID                          = FD09919D-6D55-40E3-8DC6-C2D512EA931A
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
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"M4 Pro MacBook Pro (16-inch)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac16,7"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (Mac16,7)"

[Components.common]
  $(T6040_BOARD_PKG)/AcpiTables/DeviceAcpiTables.inf

!include J616sBoardPkg/J616sBoardPkg.dsc.inc
!include MacBookProFamilyPkg/MacBookProFamilyPkg.dsc.inc
!include T6040FamilyPkg/T6040FamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdConsoleScaleDivisor|2
