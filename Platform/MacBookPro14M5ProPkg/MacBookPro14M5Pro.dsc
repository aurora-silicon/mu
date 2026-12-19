#
# MacBook Pro 14-inch (M5 Pro, 2026 / J714s / Mac17,9) UEFI Platform DSC.
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[Defines]
  PLATFORM_NAME                  = MacBookPro14M5Pro
  DEFINE NTASI_SOC_HAS_PCIE      = 1
  DEFINE T6050_BOARD_PKG         = J714sBoardPkg

  PLATFORM_GUID                  = 20A4692B-79D4-446E-B1DA-163AE4233242
  PLATFORM_VERSION               = 1.0
  DSC_SPECIFICATION              = 0x00010005
  OUTPUT_DIRECTORY               = Build/MacBookPro14M5Pro-$(ARCH)
  SUPPORTED_ARCHITECTURES        = AARCH64
  BUILD_TARGETS                  = DEBUG|RELEASE
  SKUID_IDENTIFIER               = DEFAULT
  FLASH_DEFINITION               = MacBookPro14M5ProPkg/MacBookPro14M5Pro.fdf
  SECURE_BOOT_ENABLE             = TRUE
  DEFINE T6050_SYSTEM_MEMORY_SIZE = 0x600000000

  DEFINE NTASI_ENABLE_ANS             = FALSE
  DEFINE NTASI_ANS_DXE_BRINGUP        = FALSE
  DEFINE NTASI_ANS_PUBLISH_BLOCK_IO   = FALSE
  DEFINE NTASI_ANS_PRESERVE_FOR_OS    = FALSE
  DEFINE NTASI_ANS_PUBLISH_ACPI       = FALSE
  DEFINE NTASI_AURA_WINDOWS           = TRUE
  DEFINE MTP_HID_BUILD                = TRUE
  DEFINE NTASI_PLATFORM_BOOT_TIMEOUT  = 0
  DEFINE NTASI_DEBUG_PRINT_ERROR_LEVEL = 0xFFFFEF4F

  AIC_BUILD                      = TRUE
  NETWORK_TLS_ENABLE             = TRUE

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=6050 -DNTASI_J813_EL2_SYSREG_ASSIST=1
  GCC:*_*_AARCH64_PP_FLAGS = -DNTASI_J813_EL2_SYSREG_ASSIST=1

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"M5 Pro MacBook Pro (14-inch)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac17,9"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (Mac17,9)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosLiftAdtIdentity|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosDisplayProductName|TRUE

  gEfiMdeModulePkgTokenSpaceGuid.PcdResetOnMemoryTypeInformationChange|FALSE
  gAppleSiliconPkgTokenSpaceGuid.PcdForceWindowsBootManager|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPublishAcpiDevice|$(NTASI_ANS_PUBLISH_ACPI)
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPerformDxeBringUp|$(NTASI_ANS_DXE_BRINGUP)
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPublishBlockIo|$(NTASI_ANS_PUBLISH_BLOCK_IO)
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPreserveForOs|$(NTASI_ANS_PRESERVE_FOR_OS)
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleConnectUsbKeyboardConsole|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleConnectAllForInternalShell|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleUartMmioEnabled|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdInitializeRamdisk|TRUE

[Components.common]
  $(T6050_BOARD_PKG)/AcpiTables/DeviceAcpiTables.inf

!include J714sBoardPkg/J714sBoardPkg.dsc.inc
!include MacBookProFamilyPkg/MacBookProFamilyPkg.dsc.inc
!include T6050FamilyPkg/T6050FamilyPkg.dsc.inc
!include AppleSiliconPkg/AppleSiliconPkg.dsc.inc
!include AppleSiliconPkg/FrontpageDsc.inc

[PcdsFixedAtBuild.common]
  # Deliberately after the !includes so machine console scaling wins over family defaults.
  gAppleSiliconPkgTokenSpaceGuid.PcdConsoleScaleDivisor|2

!if $(NTASI_AURA_WINDOWS) == TRUE
[LibraryClasses.AARCH64]
  CpuExceptionHandlerLib|AppleSiliconPkg/Library/AuraArmExceptionLib/AuraArmExceptionLib.inf
!endif
