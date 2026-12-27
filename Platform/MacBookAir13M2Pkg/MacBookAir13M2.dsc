## @file
#  MacBookAir13M2 UEFI Platform DSC.
#
#  Copyright (c) 2011-2015, ARM Limited. All rights reserved.
#  Copyright (c) 2026 Aurora Silicon.
#  SPDX-License-Identifier: BSD-2-Clause-Patent
##

[Defines]
  PLATFORM_NAME                  = MacBookAir13M2
  PLATFORM_GUID                  = 35B1C834-FE1C-4656-BBDB-E5C6B6B3D48B
!include ApplePlatformDefaults.pre.dsc.inc
  DEFINE T811X_SYSTEM_MEMORY_SIZE = 0x400000000
  DEFINE MTP_HID_BUILD = TRUE
  DEFINE NTASI_PLATFORM_BOOT_TIMEOUT = 0
  DEFINE NTASI_DEBUG_PRINT_ERROR_LEVEL = 0xFFFFEF4F
  DEFINE APPLE_PLATFORM_LEGACY_FEATURE_FLAGS = FALSE
  DEFINE APPLE_PLATFORM_COMMON_BOOT_PCDS     = FALSE

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=8112
  GCC:*_*_AARCH64_PP_FLAGS =

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x8112
  gEfiMdeModulePkgTokenSpaceGuid.PcdResetOnMemoryTypeInformationChange|FALSE
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"MacBook Air (13-inch, M2, 2022)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"J413"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Air (13-inch, M2, 2022) (J413)"
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPublishAcpiDevice|$(NTASI_ANS_PUBLISH_ACPI)
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPerformDxeBringUp|$(NTASI_ANS_DXE_BRINGUP)
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPublishBlockIo|$(NTASI_ANS_PUBLISH_BLOCK_IO)
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPreserveForOs|$(NTASI_ANS_PRESERVE_FOR_OS)
  gAppleSiliconPkgTokenSpaceGuid.PcdInitializeRamdisk|TRUE

[Components.common]
  GenericBoardPkg/AcpiTables/DeviceAcpiTables.inf
  MdeModulePkg/Application/HelloWorld/HelloWorld.inf

!include GenericBoardPkg/GenericBoardPkg.dsc.inc
!include MacBookAirFamilyPkg/MacBookAirFamily.dsc.inc
!include T811XFamilyPkg/T811XFamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdConsoleScaleDivisor|2
