## @file
#  MacBookPro14Max2023 UEFI Platform DSC.
#
#  Copyright (c) 2011-2015, ARM Limited. All rights reserved.
#  Copyright (c) 2026 Aurora Silicon.
#  SPDX-License-Identifier: BSD-2-Clause-Patent
##

[Defines]
  PLATFORM_NAME                  = MacBookPro14Max2023
  PLATFORM_GUID                  = d70b31ca-2cbc-433b-885f-b8bbda409959
!include ApplePlatformDefaults.pre.dsc.inc

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=6020

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x6021
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"MacBook Pro (14-inch, M2 Max, 2023)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"J414c"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (14-inch, M2 Max, 2023) (J414c)"

[Components.common]
  J414sBoardPkg/AcpiTables/DeviceAcpiTables.inf

!include J414sBoardPkg/J414sBoardPkg.dsc.inc
!include MacBookProFamilyPkg/MacBookProFamilyPkg.dsc.inc
!include T602XFamilyPkg/T602XFamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc
