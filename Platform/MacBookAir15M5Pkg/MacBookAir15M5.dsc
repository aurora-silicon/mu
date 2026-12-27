#
# MacBook Air 15-inch (M5, 2026 / J815 / Mac17,4) UEFI Platform DSC.
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[Defines]
  PLATFORM_NAME                  = MacBookAir15M5
  DEFINE NTASI_SOC_HAS_PCIE      = 1
  DEFINE T8142_BOARD_PKG         = J815BoardPkg

  PLATFORM_GUID                  = 8151C834-FE1C-4656-BBDB-E5C6B6B3D815
  PLATFORM_VERSION               = 1.0
  DSC_SPECIFICATION              = 0x00010005
  OUTPUT_DIRECTORY               = Build/MacBookAir15M5-$(ARCH)
  SUPPORTED_ARCHITECTURES        = AARCH64
  BUILD_TARGETS                  = DEBUG|RELEASE
  SKUID_IDENTIFIER               = DEFAULT
  FLASH_DEFINITION               = MacBookAir15M5Pkg/MacBookAir15M5.fdf
  SECURE_BOOT_ENABLE             = TRUE
  DEFINE T8142_SYSTEM_MEMORY_SIZE = 0x800000000

  # Platform/Features.py (Tools/mu-build j815) enables the Windows feature set
  # (storage, battery, t8142-windows) while keeping NTASI_J813_DISPLAY_DEVICE=FALSE.
  DEFINE NTASI_ENABLE_ANS             = FALSE
  DEFINE NTASI_ENABLE_CARRIER_AHCI    = FALSE
  DEFINE NTASI_ANS_DXE_BRINGUP        = FALSE
  DEFINE NTASI_ANS_PUBLISH_BLOCK_IO   = FALSE
  DEFINE NTASI_ANS_PRESERVE_FOR_OS    = FALSE
  DEFINE NTASI_ANS_PUBLISH_ACPI       = FALSE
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

  AIC_BUILD                      = TRUE
  NETWORK_TLS_ENABLE             = TRUE

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"MacBook Air (15-inch, M5, 2026)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac17,4"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Air (Mac17,4)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosDisplayProductName|TRUE
  # Boot Windows deterministically. The J815's internal ESP is shared with Linux,
  # whose \EFI\BOOT\BOOTAA64.EFI (GRUB) MsBootPolicy otherwise reaches first.
  # With this TRUE, the HDD boot element boots \EFI\Microsoft\Boot\bootmgfw.efi
  # only and skips every filesystem that lacks it, as on the M4 Airs.
  gAppleSiliconPkgTokenSpaceGuid.PcdForceWindowsBootManager|TRUE

!include MacBookAirFamilyPkg/T8142MacBookAir.dsc.inc

[PcdsFixedAtBuild.common]
  # Deliberately after the !includes so machine console scaling wins over family defaults.
  gAppleSiliconPkgTokenSpaceGuid.PcdConsoleScaleDivisor|2

!if $(NTASI_ENABLE_CARRIER_AHCI) == TRUE
[Components.common]
  AppleSiliconPkg/Drivers/CarrierAhciDxe/CarrierAhciDxe.inf
  MdeModulePkg/Bus/Pci/SataControllerDxe/SataControllerDxe.inf
  MdeModulePkg/Bus/Ata/AtaAtapiPassThru/AtaAtapiPassThru.inf
  MdeModulePkg/Bus/Ata/AtaBusDxe/AtaBusDxe.inf
!endif

[BuildOptions.common]
  #
  # J815 ASL feature switches reach the ASL preprocessor through this one ASLPP_FLAGS line;
  # a second ASLPP_FLAGS line would replace it rather than append.
  #
  DEFINE J815_ASL_BASE = -DNTASI_J815_ASL=1
  DEFINE J815_ASL_AUDIO = -DNTASI_J815_ASL=1
!if $(NTASI_J813_AUDIO) == TRUE
  DEFINE J815_ASL_AUDIO = -DNTASI_J813_AUDIO=1
!endif
  DEFINE J815_ASL_AHCI = -DNTASI_J815_ASL=1
!if $(NTASI_ENABLE_CARRIER_AHCI) == TRUE
  DEFINE J815_ASL_AHCI = -DNTASI_J815_CARRIER_AHCI=1
!endif
  GCC:*_*_AARCH64_ASLPP_FLAGS = $(J815_ASL_BASE) $(J815_ASL_AUDIO) $(J815_ASL_AHCI)
