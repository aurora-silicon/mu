## @file
#  MacBookPro14M3 UEFI Platform DSC.
#
#  Copyright (c) 2011-2015, ARM Limited. All rights reserved.
#  Copyright (c) 2026 Aurora Silicon.
#  SPDX-License-Identifier: BSD-2-Clause-Patent
##

[Defines]
  PLATFORM_NAME                  = MacBookPro14M3
  PLATFORM_GUID                  = d70b31ca-2cbc-433b-885f-b8bbda409959
!include ApplePlatformDefaults.pre.dsc.inc
  DEFINE T8122_SYSTEM_MEMORY_SIZE = 0x200000000

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=8122

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x8122
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"MacBook Pro (14-inch, M3, 2023)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"J504"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (14-inch, M3, 2023) (J504)"

[Components.common]
  GenericBoardPkg/AcpiTables/DeviceAcpiTables.inf

!include GenericBoardPkg/GenericBoardPkg.dsc.inc
!include MacBookProFamilyPkg/MacBookProFamilyPkg.dsc.inc
!include T8122FamilyPkg/T8122FamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc
