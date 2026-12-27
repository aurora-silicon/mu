## @file
#  MacBook Pro 16-inch (M3 Max, 14-core, Nov 2023 / J516m / Mac15,11) UEFI Platform DSC.
#
#  Reuses J516cBoardPkg and T6031FamilyPkg (binned 14-core T6034 trimmed at runtime via
#  NtasiMadtTrim + PPTT trim + \_SB.DIE0.CMAS).
#
#  Copyright (c) 2026 Aurora Silicon
#  SPDX-License-Identifier: BSD-2-Clause-Patent
##

[Defines]
  PLATFORM_NAME                  = MacBookPro16M3Max14Core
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
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=6034

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"M3 Max MacBook Pro (16-inch)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac15,11"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (Mac15,11)"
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
  # Deliberately after !include T6031FamilyPkg.dsc.inc so 0x6034 wins over T6031 default.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x6034
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosCpuIdentifier|"T6034"
  gEfiMdeModulePkgTokenSpaceGuid.PcdAcpiDefaultOemRevision|0x00006034
  gAppleSiliconPkgTokenSpaceGuid.PcdConsoleScaleDivisor|2
