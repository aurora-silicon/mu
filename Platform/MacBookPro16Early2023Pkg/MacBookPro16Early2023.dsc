## @file
#  MacBookPro16Early2023 UEFI Platform DSC.
#
#  Copyright (c) 2011-2015, ARM Limited. All rights reserved.
#  Copyright (c) 2026 Aurora Silicon.
#  SPDX-License-Identifier: BSD-2-Clause-Patent
##

[Defines]
  PLATFORM_NAME                  = MacBookPro16Early2023
  PLATFORM_GUID                  = d70b31ca-2cbc-433b-885f-b8bbda409959
!include ApplePlatformDefaults.pre.dsc.inc
  DEFINE NTASI_ENABLE_MCA_PUBLICATION = 1

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=6020
  # CSRT.aslc picks its interrupt aliases from these two and never sees CC_FLAGS.
  *_*_*_ASLCC_FLAGS = -DNTASI_ENABLE_MCA_PUBLICATION=$(NTASI_ENABLE_MCA_PUBLICATION) -DNTASI_GPU_RESOURCE_PROFILE=$(NTASI_GPU_RESOURCE_PROFILE)

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"MacBook Pro (16-inch, Early 2023)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac14,10"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (16-inch, Early 2023) (Mac14,10)"

[Components.common]
  J414sBoardPkg/AcpiTables/DeviceAcpiTables.inf

!include J414sBoardPkg/J414sBoardPkg.dsc.inc
!include MacBookProFamilyPkg/MacBookProFamilyPkg.dsc.inc
!include T602XFamilyPkg/T602XFamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc
