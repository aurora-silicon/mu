#
# MacBook Pro 16-inch (M4 Max, 2024 / J616c / Mac16,5) UEFI Platform DSC.
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[Defines]
  PLATFORM_NAME                          = MacBookPro16M4Max
  PLATFORM_GUID                          = CF874F2F-1959-402E-A0B5-41462C542E3B
!include ApplePlatformDefaults.pre.dsc.inc
  DEFINE T6040_SYSTEM_MEMORY_SIZE        = 0x800000000
  DEFINE T6040_BOARD_PKG                 = J616cBoardPkg
  SECURE_BOOT_ENABLE                     = TRUE
  DEFINE NTASI_ENABLE_DISPLAY_ACPI_PUBLICATION = 0
  DEFINE NTASI_AURA_WINDOWS              = TRUE
  DEFINE MTP_HID_BUILD                   = TRUE

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=6041

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"M4 Max MacBook Pro (16-inch)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac16,5"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (Mac16,5)"

[Components.common]
  $(T6040_BOARD_PKG)/AcpiTables/DeviceAcpiTables.inf

!include J616cBoardPkg/J616cBoardPkg.dsc.inc
!include MacBookProFamilyPkg/MacBookProFamilyPkg.dsc.inc
!include T6040FamilyPkg/T6040FamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc

[PcdsFixedAtBuild.common]
  # Override T6040FamilyPkg defaults for T6041 (M4 Max) silicon identity.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x6041
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosCpuIdentifier|"T6041"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosCpuModel|"Apple M4 Max"
  gEfiMdeModulePkgTokenSpaceGuid.PcdAcpiDefaultOemRevision|0x00006041
  gAppleSiliconPkgTokenSpaceGuid.PcdConsoleScaleDivisor|2
