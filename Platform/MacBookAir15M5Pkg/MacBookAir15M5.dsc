#
# MacBook Air 15-inch (M5, 2026 / J815 / Mac17,4) UEFI Platform DSC.
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[Defines]
  PLATFORM_NAME                  = MacBookAir15M5
  PLATFORM_GUID                  = 8151C834-FE1C-4656-BBDB-E5C6B6B3D815
!include ApplePlatformDefaults.pre.dsc.inc
  DEFINE T8142_BOARD_PKG         = J815BoardPkg
  SECURE_BOOT_ENABLE             = TRUE
  DEFINE T8142_SYSTEM_MEMORY_SIZE = 0x800000000
  DEFINE APPLE_PLATFORM_LEGACY_FEATURE_FLAGS = FALSE
  # Platform/Features.py (Tools/mu-build j815) enables the Windows feature set
  # (storage, battery, t8142-windows) while keeping NTASI_J813_DISPLAY_DEVICE=FALSE
  # and NTASI_J813_GPU_LOCAL_POOL=FALSE (opt-in via --with j813-gpu-local-pool).
  DEFINE NTASI_ENABLE_N1_BUS          = FALSE
  DEFINE NTASI_AURA_WINDOWS           = TRUE
  DEFINE NTASI_G17_GPU_PROBE          = FALSE
  DEFINE NTASI_J813_DISPLAY_DEVICE    = FALSE
  DEFINE NTASI_J813_UNIFIED_DISPLAY   = FALSE
  DEFINE NTASI_J813_GPU_LOCAL_POOL    = FALSE
  # AOP audio (ACPI AURA8157, AppleAopAudio); needs an aura built with WINDOWS_AUDIO=1. Also
  # makes the AOP sensors device (AURA8156) resource-less: its sensors are brokered over audio.
  DEFINE NTASI_J813_AUDIO             = FALSE
  DEFINE MTP_HID_BUILD                = TRUE
  DEFINE NTASI_PLATFORM_BOOT_TIMEOUT  = 0
  DEFINE NTASI_DEBUG_PRINT_ERROR_LEVEL = 0xFFFFEF4F

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"MacBook Air (15-inch, M5, 2026)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac17,4"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Air (Mac17,4)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosDisplayProductName|TRUE
  # PcdForceWindowsBootManager|TRUE is inherited from ApplePlatformDefaults.post.dsc.inc
  # so the shared Linux/Windows ESP deterministically boots \EFI\Microsoft\Boot\bootmgfw.efi.
!include MacBookAirFamilyPkg/T8142MacBookAir.dsc.inc

[PcdsFixedAtBuild.common]
  # Deliberately after the !includes so machine console scaling wins over family defaults.
  gAppleSiliconPkgTokenSpaceGuid.PcdConsoleScaleDivisor|2
