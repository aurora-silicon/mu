#Mac Studio 2022 UEFI DSC file
#some parts borrowed from WOA-Project/SurfaceDuoPkg
#Disclaimer: probably not the best UEFI dev out there
#
#  Copyright (c) 2011-2015, ARM Limited. All rights reserved.
#  Copyright (c) 2014, Linaro Limited. All rights reserved.
#  Copyright (c) 2015 - 2016, Intel Corporation. All rights reserved.
#  Copyright (c) 2018, Bingxing Wang. All rights reserved.
#
#  This program and the accompanying materials
#  are licensed and made available under the terms and conditions of the BSD License
#  which accompanies this distribution.  The full text of the license may be found at
#  http://opensource.org/licenses/bsd-license.php
#
#  THE PROGRAM IS DISTRIBUTED UNDER THE BSD LICENSE ON AN "AS IS" BASIS,
#  WITHOUT WARRANTIES OR REPRESENTATIONS OF ANY KIND, EITHER EXPRESS OR IMPLIED.
#
#

#Copyright (c) 2026 Aurora Silicon
#SPDX-License-Identifier: BSD 2-Clause

#Basic Defines

[Defines]
  PLATFORM_NAME                  = MacStudio2022
  PLATFORM_GUID                  = d7d529ec-4827-494a-85e7-5900d9841a9e
!include ApplePlatformDefaults.pre.dsc.inc
  # T600XFamilyPkg takes its build-time memory size this way; the value is
  # patched from the FDT at runtime, so it only has to be plausible.
  DEFINE T600X_SYSTEM_MEMORY_SIZE = 0x1000000000
  DEFINE APPLE_PLATFORM_LEGACY_FEATURE_FLAGS = FALSE
  DEFINE APPLE_PLATFORM_COMMON_BOOT_PCDS     = FALSE

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=6000

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"Mac Studio (2022)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac13,1/Mac13,2"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"Mac Studio (Mac13,1/Mac13,2)"
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleNumDwc3Controllers|4 # M1 Max case is hardcoded for now.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleNumDwc3Darts|8 # M1 Max case is hardcoded for now.

[Components.common]
  MacStudio2022Pkg/AcpiTables/DeviceAcpiTables.inf
  #
  # PCIe support is disabled for now.
  #
  #AppleSiliconPkg/Drivers/AppleBootTimeEmbeddedFirmwareHelperDxe/AppleBootTimeEmbeddedFirmwareHelperDxe.inf

!include T600XFamilyPkg/T600XFamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc
