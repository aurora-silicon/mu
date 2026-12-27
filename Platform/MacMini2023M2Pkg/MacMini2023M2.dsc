## @file
#  MacMini2023M2 UEFI Platform DSC.
#
#  Copyright (c) 2011-2015, ARM Limited. All rights reserved.
#  Copyright (c) 2026 Aurora Silicon.
#  SPDX-License-Identifier: BSD-2-Clause-Patent
##

[Defines]
  PLATFORM_NAME                  = MacMini2023M2
  PLATFORM_GUID                  = d70b31ca-2cbc-433b-885f-b8bbda409959
!include ApplePlatformDefaults.pre.dsc.inc
  DEFINE T811X_SYSTEM_MEMORY_SIZE = 0x200000000

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=8112

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x8112
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"Mac mini (M2, 2023)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"J473"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"Mac mini (M2, 2023) (J473)"

[Components.common]
  GenericBoardPkg/AcpiTables/DeviceAcpiTables.inf

!include GenericBoardPkg/GenericBoardPkg.dsc.inc
!include MacMiniFamilyPkg/MacMiniFamilyPkg.dsc.inc
!include T811XFamilyPkg/T811XFamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc
