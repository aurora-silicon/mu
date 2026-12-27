#
# MacBook Air 13-inch (M4, 2025 / J713 / Mac16,12) UEFI Platform DSC.
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[Defines]
  PLATFORM_NAME                          = MacBookAir13M4
  PLATFORM_GUID                          = B4C2193D-9A1A-4CAD-AB32-5F2E2B2FCE11
!include ApplePlatformDefaults.pre.dsc.inc
  DEFINE T8132_SYSTEM_MEMORY_SIZE        = 0x400000000
  DEFINE T8132_BOARD_PKG                 = J713BoardPkg
  SECURE_BOOT_ENABLE                     = TRUE
  DEFINE NTASI_ENABLE_XHC2               = 0
  DEFINE NTASI_USB3_PIPE_SWITCH_PORT_MASK = 0x2
  DEFINE NTASI_ENABLE_DISPLAY_ACPI_PUBLICATION = 0
  DEFINE NTASI_AURA_WINDOWS              = TRUE
  DEFINE MTP_HID_BUILD                   = TRUE

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=8132

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x8132
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"M4 MacBook Air (13-inch)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac16,12"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Air (Mac16,12)"

[Components.common]
  $(T8132_BOARD_PKG)/AcpiTables/DeviceAcpiTables.inf

!include J713BoardPkg/J713BoardPkg.dsc.inc
!include MacBookAirFamilyPkg/MacBookAirFamily.dsc.inc
!include T8132FamilyPkg/T8132FamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdConsoleScaleDivisor|2
