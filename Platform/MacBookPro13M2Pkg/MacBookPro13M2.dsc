## @file
#  MacBookPro13M2 UEFI Platform DSC.
#
#  Copyright (c) 2011-2015, ARM Limited. All rights reserved.
#  Copyright (c) 2026 Aurora Silicon.
#  SPDX-License-Identifier: BSD-2-Clause-Patent
##

[Defines]
  PLATFORM_NAME                  = MacBookPro13M2
  PLATFORM_GUID                  = d70b31ca-2cbc-433b-885f-b8bbda409959
!include ApplePlatformDefaults.pre.dsc.inc
  DEFINE T811X_SYSTEM_MEMORY_SIZE = 0x200000000

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=8112

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x8112
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"MacBook Pro (13-inch, M2, 2022)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"J493"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (13-inch, M2, 2022) (J493)"

[Components.common]
  GenericBoardPkg/AcpiTables/DeviceAcpiTables.inf

!include GenericBoardPkg/GenericBoardPkg.dsc.inc
!include MacBookProFamilyPkg/MacBookProFamilyPkg.dsc.inc
!include T811XFamilyPkg/T811XFamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc
