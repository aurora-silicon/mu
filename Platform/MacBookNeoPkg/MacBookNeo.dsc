## @file
#  MacBookNeo UEFI Platform DSC.
#
#  Copyright (c) 2011-2015, ARM Limited. All rights reserved.
#  Copyright (c) 2026 Aurora Silicon.
#  SPDX-License-Identifier: BSD-2-Clause-Patent
##

[Defines]
  PLATFORM_NAME                  = MacBookNeo
  PLATFORM_GUID                  = d70b31ca-2cbc-433b-885f-b8bbda409959
!include ApplePlatformDefaults.pre.dsc.inc
  DEFINE T8140_SYSTEM_MEMORY_SIZE = 0x200000000
  DEFINE NTASI_SOC_HAS_PCIE = 0

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=8140

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x8140
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"MacBook Neo"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"J700"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Neo (J700)"

[Components.common]
  GenericBoardPkg/AcpiTables/DeviceAcpiTables.inf

!include GenericBoardPkg/GenericBoardPkg.dsc.inc
!include MacBookNeoFamilyPkg/MacBookNeoFamilyPkg.dsc.inc
!include T8140FamilyPkg/T8140FamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc
