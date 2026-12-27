## @file
#  MacBookPro14M4 UEFI Platform DSC.
#
#  Copyright (c) 2011-2015, ARM Limited. All rights reserved.
#  Copyright (c) 2026 Aurora Silicon.
#  SPDX-License-Identifier: BSD-2-Clause-Patent
##

[Defines]
  PLATFORM_NAME                  = MacBookPro14M4
  PLATFORM_GUID                  = d70b31ca-2cbc-433b-885f-b8bbda409959
!include ApplePlatformDefaults.pre.dsc.inc
  DEFINE T8132_SYSTEM_MEMORY_SIZE = 0x200000000
  DEFINE NTASI_SOC_HAS_PCIE = 0

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=8132

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x8132
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"MacBook Pro (14-inch, M4, 2024)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"J604"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (14-inch, M4, 2024) (J604)"

[Components.common]
  GenericBoardPkg/AcpiTables/DeviceAcpiTables.inf

!include GenericBoardPkg/GenericBoardPkg.dsc.inc
!include MacBookProFamilyPkg/MacBookProFamilyPkg.dsc.inc
!include T8132FamilyPkg/T8132FamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc
