## @file
#  MacBook Pro 16-inch (M3 Pro, Nov 2023 / J516s / Mac15,7) UEFI Platform DSC.
#
#  Reuses J514sBoardPkg (identical T6030 silicon/MMIO/IRQ/DART/PMGR layout).
#
#  Copyright (c) 2026 Aurora Silicon
#  SPDX-License-Identifier: BSD-2-Clause-Patent
##

[Defines]
  PLATFORM_NAME                  = MacBookPro16M3Pro
  PLATFORM_GUID                  = d70b31ca-2cbc-433b-885f-b8bbda409959
!include ApplePlatformDefaults.pre.dsc.inc
  DEFINE T6030_SYSTEM_MEMORY_SIZE = 0x200000000
  DEFINE NTASI_ENABLE_WIRELESS_DART_HANDOFF = 1
  DEFINE NTASI_PLATFORM_BOOT_TIMEOUT = 0
  DEFINE NTASI_DEBUG_PRINT_ERROR_LEVEL = 0xFFFFEF4F
  DEFINE NTASI_ENABLE_MCA_PUBLICATION = 1
  DEFINE NTASI_ENABLE_DISPLAY_ACPI_PUBLICATION = 0
  SECURE_BOOT_ENABLE             = TRUE

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=6030

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x6030
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"M3 Pro MacBook Pro (16-inch)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac15,7"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (Mac15,7)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosLiftAdtIdentity|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosDisplayProductName|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleJ516cUnifiedDisplay|TRUE

[Components.common]
  J514sBoardPkg/AcpiTables/DeviceAcpiTables.inf

!include J514sBoardPkg/J514sBoardPkg.dsc.inc
!include MacBookProFamilyPkg/MacBookProFamilyPkg.dsc.inc
!include T6030FamilyPkg/T6030FamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdConsoleScaleDivisor|2
