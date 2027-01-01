## @file
#  MacBookPro16MaxLate2021 UEFI Platform DSC.
#
#  Copyright (c) 2011-2015, ARM Limited. All rights reserved.
#  Copyright (c) 2026 Aurora Silicon.
#  SPDX-License-Identifier: BSD-2-Clause-Patent
##

[Defines]
  PLATFORM_NAME                  = MacBookPro16MaxLate2021
  PLATFORM_GUID                  = d70b31ca-2cbc-433b-885f-b8bbda409959
!include ApplePlatformDefaults.pre.dsc.inc
  DEFINE T600X_SYSTEM_MEMORY_SIZE = 0x200000000
  # AppleDisplay's T6000 attach reads the dart-dcp and dart-disp0 page tables
  # iBoot leaves above the guest's RAM. Aura's standalone boot does not map
  # them, so the attach faults. Windows uses the boot framebuffer instead.
  DEFINE NTASI_ENABLE_DISPLAY_ACPI_PUBLICATION = 0

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=6001

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x6001
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"MacBook Pro (16-inch, M1 Max, 2021)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"J316c"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (16-inch, M1 Max, 2021) (J316c)"

[Components.common]
  MacBookPro16MaxLate2021Pkg/AcpiTables/DeviceAcpiTables.inf

!include GenericBoardPkg/GenericBoardPkg.dsc.inc
!include MacBookProFamilyPkg/MacBookProFamilyPkg.dsc.inc
!include T600XFamilyPkg/T600XFamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleNumDwc3Controllers|3
  # ANS: AIC line 1613, published as GSIV 38 (CSRT 38 -> 1613).
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPublishedInterrupt|38
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsExpectedPhysicalInterrupt|1613
  # Power-state words of ANS2, APCIE_ST, APCIE_ST_SYS and APCIE_ST1_SYS, from
  # this Mac's ADT (/arm-io/pmgr).
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrResetBase|0x28E5803B8
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieStBase|0x28E080148
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieStSysBase|0x28E0802E8
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieSt1SysBase|0x28E0802F0
  # Aura presents the GIC at the 42-bit bases on T6001: atc-phy2 has a register
  # window at 0xF00000000, the base the T600X family package uses.
  gArmTokenSpaceGuid.PcdGicDistributorBase|0x5000000000
  gArmTokenSpaceGuid.PcdGicRedistributorsBase|0x5100000000
