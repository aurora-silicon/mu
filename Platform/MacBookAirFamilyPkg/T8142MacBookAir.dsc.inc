#
# Shared T8142 MacBook Air (M5, 2026: J813 13-inch / J815 15-inch) DSC include.
#
# Machine DSCs set their platform identity ([Defines], T8142_SYSTEM_MEMORY_SIZE,
# SMBIOS model strings, board package include, and any machine-specific options)
# and include this file.
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=8142 -DNTASI_J813_EL2_SYSREG_ASSIST=1
  GCC:*_*_AARCH64_PP_FLAGS = -DNTASI_J813_EL2_SYSREG_ASSIST=1

  #
  # T8142 ASL feature switches (NTASI_J813_* DEFINEs) reach the ASL preprocessor through this
  # single ASLPP_FLAGS line, one macro per switch: a switch DEFINEs its T8142_ASL_<NAME> macro
  # as -DNTASI_J813_<NAME>=1 when on and as the harmless -DNTASI_T8142_ASL=1 when off, and
  # appends $(T8142_ASL_<NAME>) here. A second ASLPP_FLAGS line would replace this one rather
  # than append.
  #
  DEFINE T8142_ASL_BASE = -DNTASI_T8142_ASL=1
  DEFINE T8142_ASL_AUDIO = -DNTASI_T8142_ASL=1
!if $(NTASI_J813_AUDIO) == TRUE
  DEFINE T8142_ASL_AUDIO = -DNTASI_J813_AUDIO=1
!endif
  GCC:*_*_AARCH64_ASLPP_FLAGS = $(T8142_ASL_BASE) $(T8142_ASL_AUDIO)

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleN1BusHandoff|$(NTASI_ENABLE_N1_BUS)
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleG17GpuProbe|$(NTASI_G17_GPU_PROBE)
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleJ813DisplayDevice|$(NTASI_J813_DISPLAY_DEVICE)
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleJ813UnifiedDisplay|$(NTASI_J813_UNIFIED_DISPLAY)
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleJ813GpuLocalPool|$(NTASI_J813_GPU_LOCAL_POOL)

[Components.common]
  $(T8142_BOARD_PKG)/AcpiTables/DeviceAcpiTables.inf
  # Diagnostic/ramdisk test apps (built only; not placed in the FDF).
  MdeModulePkg/Application/HelloWorld/HelloWorld.inf

!include $(T8142_BOARD_PKG)/$(T8142_BOARD_PKG).dsc.inc
!include MacBookAirFamilyPkg/MacBookAirFamily.dsc.inc
!include T8142FamilyPkg/T8142FamilyPkg.dsc.inc
!include ApplePlatformDefaults.post.dsc.inc
