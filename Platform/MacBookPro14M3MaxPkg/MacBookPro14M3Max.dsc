## @file
#  MacBook Pro 14-inch (M3 Max, 16-core, Nov 2023 / J514c / Mac15,8) UEFI Platform DSC.
#
#  Reuses J516cBoardPkg (identical T6031 silicon/MMIO/IRQ/DART/PMGR layout).
#
#  Copyright (c) 2026 Aurora Silicon
#  SPDX-License-Identifier: BSD-2-Clause-Patent
##

[Defines]
  PLATFORM_NAME                  = MacBookPro14M3Max
  PLATFORM_GUID                  = d70b31ca-2cbc-433b-885f-b8bbda409959
!include ApplePlatformDefaults.pre.dsc.inc
  DEFINE T6031_SYSTEM_MEMORY_SIZE = 0x200000000
  DEFINE NTASI_ENABLE_WIRELESS_DART_HANDOFF = 1
  DEFINE NTASI_PLATFORM_BOOT_TIMEOUT = 0
  DEFINE NTASI_DEBUG_PRINT_ERROR_LEVEL = 0xFFFFEF4F
  DEFINE NTASI_ENABLE_MCA_PUBLICATION = 1
  DEFINE NTASI_ENABLE_DISPLAY_ACPI_PUBLICATION = 0
  SECURE_BOOT_ENABLE             = TRUE

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=6031

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x6031
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"M3 Max MacBook Pro (14-inch)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac15,8"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (Mac15,8)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosLiftAdtIdentity|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosDisplayProductName|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleJ516cUnifiedDisplay|TRUE

[Components.common]
  J516cBoardPkg/AcpiTables/DeviceAcpiTables.inf

!include J516cBoardPkg/J516cBoardPkg.dsc.inc
!include MacBookProFamilyPkg/MacBookProFamilyPkg.dsc.inc
!include T6031FamilyPkg/T6031FamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdConsoleScaleDivisor|2
