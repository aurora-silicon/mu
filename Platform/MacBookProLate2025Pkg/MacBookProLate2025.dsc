#MacBook Pro 14-inch (M5, 2025 / J704 / Mac17,2) UEFI DSC file
#some parts borrowed from WOA-Project/SurfaceDuoPkg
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

[Defines]
  PLATFORM_NAME                  = MacBookProLate2025
  DEFINE NTASI_SOC_HAS_PCIE      = 1
  DEFINE T8142_BOARD_PKG         = J704BoardPkg
  DEFINE T8142_FAMILY_DSC_INC    = MacBookProFamilyPkg/MacBookProFamilyPkg.dsc.inc

  PLATFORM_GUID                  = 28e8d1bb-24c7-41ca-95ca-756a4a1e26a8
  PLATFORM_VERSION               = 1.0
  DSC_SPECIFICATION              = 0x00010005
  OUTPUT_DIRECTORY               = Build/MacBookProLate2025-$(ARCH)
  SUPPORTED_ARCHITECTURES        = AARCH64
  BUILD_TARGETS                  = DEBUG|RELEASE
  SKUID_IDENTIFIER               = DEFAULT
  FLASH_DEFINITION               = MacBookProLate2025Pkg/MacBookProLate2025.fdf
  SECURE_BOOT_ENABLE             = FALSE
  DEFINE T8142_SYSTEM_MEMORY_SIZE = 0x600000000

  DEFINE NTASI_ENABLE_ANS             = FALSE
  DEFINE NTASI_ANS_DXE_BRINGUP        = FALSE
  DEFINE NTASI_ANS_PUBLISH_BLOCK_IO   = FALSE
  DEFINE NTASI_ANS_PRESERVE_FOR_OS    = FALSE
  DEFINE NTASI_ANS_PUBLISH_ACPI       = FALSE
  DEFINE NTASI_ENABLE_N1_BUS          = FALSE
  DEFINE NTASI_AURA_WINDOWS           = FALSE
  DEFINE NTASI_G17_GPU_PROBE          = FALSE
  DEFINE NTASI_J813_DISPLAY_DEVICE    = FALSE
  DEFINE NTASI_J813_UNIFIED_DISPLAY   = FALSE
  DEFINE NTASI_J813_GPU_LOCAL_POOL    = FALSE
  # AppleMtpHidDxe has not run on this machine, and it consumes the start-up
  # packets of the MTP coprocessor that a Windows driver may need. The UEFI
  # menus need a USB keyboard.
  DEFINE MTP_HID_BUILD                = FALSE
  DEFINE NTASI_PLATFORM_BOOT_TIMEOUT  = 0
  DEFINE NTASI_DEBUG_PRINT_ERROR_LEVEL = 0xFFFFEF4F

  AIC_BUILD                      = TRUE
  NETWORK_TLS_ENABLE             = TRUE

[BuildOptions.common]
  # Aura is chainloaded on this machine and leaves cpu0 parked. A refused
  # CPU_ON makes Windows bugcheck 0xA0, so neither the MADT (ASLCC) nor the
  # DSDT (ASLPP) offers it.
  GCC:*_*_AARCH64_ASLCC_FLAGS = -DT8142_CPU0_ENABLED=0
  GCC:*_*_AARCH64_ASLPP_FLAGS = -DT8142_CPU0_ENABLED=0

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"MacBook Pro (14-inch, M5, 2025)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac17,2"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (Mac17,2)"

  # The internal disk may hold another OS with its own ESP. Boot only
  # \EFI\Microsoft\Boot\bootmgfw.efi and skip every file system without it.
  gAppleSiliconPkgTokenSpaceGuid.PcdForceWindowsBootManager|TRUE

  # Same reason: the ESP-backed NVRAM takes the first ESP of the disk, whoever
  # owns it. Read-only Block I/O keeps the variables in memory instead.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsAllowEspWrite|FALSE

  # ans-preserve is off: the Windows driver restarts ANS cold, and the ANS
  # firmware must stay reachable for that. Mu keeps iBoot's entries armed only
  # over memory Windows cannot reclaim.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsKeepIbootSart|TRUE

!include T8142FamilyPkg/T8142MacBook.dsc.inc
