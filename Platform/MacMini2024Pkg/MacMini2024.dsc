#
# Mac mini (M4, 2024 / J773g / Mac16,10) UEFI Platform DSC.
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[Defines]
  PLATFORM_NAME                          = MacMini2024
  PLATFORM_GUID                          = 144078CA-6343-4421-A679-8A4E96657A4D
!include ApplePlatformDefaults.pre.dsc.inc
  DEFINE T8132_SYSTEM_MEMORY_SIZE        = 0x400000000
  DEFINE T8132_BOARD_PKG                 = J773gBoardPkg
  SECURE_BOOT_ENABLE                     = TRUE
  DEFINE NTASI_ENABLE_BATTERY_PUBLICATION = 0
  DEFINE NTASI_ENABLE_DISPLAY_ACPI_PUBLICATION = 0
  DEFINE NTASI_AURA_WINDOWS              = TRUE

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=8132

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x8132
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"M4 Mac mini"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac16,10"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"Mac mini (Mac16,10)"

[Components.common]
  $(T8132_BOARD_PKG)/AcpiTables/DeviceAcpiTables.inf

!include J773gBoardPkg/J773gBoardPkg.dsc.inc
!include MacMiniFamilyPkg/MacMiniFamilyPkg.dsc.inc
!include T8132FamilyPkg/T8132FamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc
