#
# MacBook Pro 14-inch (M4 Max, 2024 / J614c / Mac16,6) UEFI Platform DSC.
#
# Reuses J616cBoardPkg (identical T6041 silicon/MMIO/IRQ/DART/PMGR layout).
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[Defines]
  PLATFORM_NAME                          = MacBookPro14M4Max
  PLATFORM_GUID                          = C53D8782-5355-4C33-96B4-934046D47D93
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
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"M4 Max MacBook Pro (14-inch)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac16,6"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (Mac16,6)"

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
