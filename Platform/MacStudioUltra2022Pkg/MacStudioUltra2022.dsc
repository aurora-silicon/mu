## @file
#  MacStudioUltra2022 UEFI Platform DSC.
#
#  Copyright (c) 2011-2015, ARM Limited. All rights reserved.
#  Copyright (c) 2026 Aurora Silicon.
#  SPDX-License-Identifier: BSD-2-Clause-Patent
##

[Defines]
  PLATFORM_NAME                  = MacStudioUltra2022
  PLATFORM_GUID                  = d70b31ca-2cbc-433b-885f-b8bbda409959
!include ApplePlatformDefaults.pre.dsc.inc
  DEFINE T6002_SYSTEM_MEMORY_SIZE = 0x200000000

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=6002

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x6002
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"Mac Studio (M1 Ultra, 2022)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"J375d"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"Mac Studio (M1 Ultra, 2022) (J375d)"

[Components.common]
  GenericBoardPkg/AcpiTables/DeviceAcpiTables.inf

!include GenericBoardPkg/GenericBoardPkg.dsc.inc
!include MacStudioFamilyPkg/MacStudioFamilyPkg.dsc.inc
!include T6002FamilyPkg/T6002FamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc
