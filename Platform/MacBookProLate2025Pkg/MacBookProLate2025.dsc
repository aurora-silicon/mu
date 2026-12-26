#
# MacBook Pro 14-inch (M5, 2025 / J704 / Mac17,2) UEFI Platform DSC.
#
# Uses T8142FamilyPkg (10-core Apple M5) with Broadcom BCM4388 + GL9755 SDXC
# on apcie (NO N1 wireless bus) and 3 Type-C/USB4 ports (0, 1, 3).
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[Defines]
  PLATFORM_NAME                  = MacBookProLate2025
  DEFINE NTASI_SOC_HAS_PCIE      = 1
  PLATFORM_GUID                  = 28e8d1bb-24c7-41ca-95ca-756a4a1e26a8
  PLATFORM_VERSION               = 1.0
  DSC_SPECIFICATION              = 0x00010005
  OUTPUT_DIRECTORY               = Build/MacBookProLate2025-$(ARCH)
  SUPPORTED_ARCHITECTURES        = AARCH64
  BUILD_TARGETS                  = DEBUG|RELEASE
  SKUID_IDENTIFIER               = DEFAULT
  FLASH_DEFINITION               = MacBookProLate2025Pkg/MacBookProLate2025.fdf
  SECURE_BOOT_ENABLE             = TRUE
  DEFINE T8142_SYSTEM_MEMORY_SIZE = 0x600000000

  DEFINE NTASI_ENABLE_ANS                  = FALSE
  DEFINE NTASI_ANS_DXE_BRINGUP             = FALSE
  DEFINE NTASI_ANS_PUBLISH_BLOCK_IO        = FALSE
  DEFINE NTASI_ANS_PRESERVE_FOR_OS         = FALSE
  DEFINE NTASI_ANS_PUBLISH_ACPI            = FALSE
  DEFINE NTASI_ENABLE_WIRELESS_DART_HANDOFF = 0
  DEFINE NTASI_ENABLE_XHC2                 = 0
  DEFINE NTASI_USB3_PIPE_SWITCH_PORT_MASK  = 0x2
  DEFINE NTASI_GPU_RESOURCE_PROFILE        = 0
  DEFINE NTASI_ENABLE_GPU_ACPI_PUBLICATION = 0
  DEFINE NTASI_GPU_ACPI_HID                = 23
  DEFINE NTASI_ENABLE_MCA_PUBLICATION      = 0
  DEFINE NTASI_ENABLE_AOP_PUBLICATION      = 0
  DEFINE NTASI_ENABLE_ISP_PUBLICATION      = 0
  DEFINE NTASI_ENABLE_BATTERY_PUBLICATION  = 1
  DEFINE NTASI_ENABLE_DISPLAY_ACPI_PUBLICATION = 0
  DEFINE NTASI_ENABLE_DISPLAY_INTERRUPTS   = 0
  DEFINE NTASI_DEPLOY_EVIDENCE_ECHO        = 0
  DEFINE NTASI_AURA_WINDOWS                = TRUE
  DEFINE MTP_HID_BUILD                     = TRUE
  DEFINE NTASI_PLATFORM_BOOT_TIMEOUT       = 0
  DEFINE NTASI_DEBUG_PRINT_ERROR_LEVEL     = 0xFFFFEF4F

  AIC_BUILD                      = TRUE
  NETWORK_TLS_ENABLE             = TRUE

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=8142 -DNTASI_J813_EL2_SYSREG_ASSIST=1
  GCC:*_*_AARCH64_PP_FLAGS = -DNTASI_J813_EL2_SYSREG_ASSIST=1
  *_*_*_CC_FLAGS = -D DISABLE_NEW_DEPRECATED_INTERFACES -D HAS_MEMCPY_INTRINSICS -DNTASI_ENABLE_WIRELESS_DART_HANDOFF=$(NTASI_ENABLE_WIRELESS_DART_HANDOFF) -DNTASI_GPU_RESOURCE_PROFILE=$(NTASI_GPU_RESOURCE_PROFILE) -DNTASI_ENABLE_GPU_ACPI_PUBLICATION=$(NTASI_ENABLE_GPU_ACPI_PUBLICATION) -DNTASI_GPU_ACPI_HID=$(NTASI_GPU_ACPI_HID) -DNTASI_ENABLE_MCA_PUBLICATION=$(NTASI_ENABLE_MCA_PUBLICATION) -DNTASI_ENABLE_AOP_PUBLICATION=$(NTASI_ENABLE_AOP_PUBLICATION) -DNTASI_ENABLE_ISP_PUBLICATION=$(NTASI_ENABLE_ISP_PUBLICATION) -DNTASI_ENABLE_BATTERY_PUBLICATION=$(NTASI_ENABLE_BATTERY_PUBLICATION) -DNTASI_ENABLE_DISPLAY_ACPI_PUBLICATION=$(NTASI_ENABLE_DISPLAY_ACPI_PUBLICATION) -DNTASI_ENABLE_DISPLAY_INTERRUPTS=$(NTASI_ENABLE_DISPLAY_INTERRUPTS) -DNTASI_DEPLOY_EVIDENCE_ECHO=$(NTASI_DEPLOY_EVIDENCE_ECHO)

[PcdsFixedAtBuild.common]
  gEfiMdeModulePkgTokenSpaceGuid.PcdResetOnMemoryTypeInformationChange|FALSE
  gAppleSiliconPkgTokenSpaceGuid.PcdForceWindowsBootManager|TRUE

  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"M5 MacBook Pro (14-inch)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac17,2"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (Mac17,2)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosLiftAdtIdentity|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosDisplayProductName|TRUE

  # J704 exposes usb-drd0, usb-drd1 and usb-drd3 (no usb-drd2).
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleNumDwc3Controllers|4
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleNumDwc3Darts|8

  # T8142 ANS interrupt & PMGR domains (identical to J813).
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPublishedInterrupt|996
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsExpectedPhysicalInterrupt|1155
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrResetBase|0x380700300
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieStBase|0x380700410
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieStSysBase|0x380700520
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieSt1SysBase|0

  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPublishAcpiDevice|$(NTASI_ANS_PUBLISH_ACPI)
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPerformDxeBringUp|$(NTASI_ANS_DXE_BRINGUP)
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPublishBlockIo|$(NTASI_ANS_PUBLISH_BLOCK_IO)
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPreserveForOs|$(NTASI_ANS_PRESERVE_FOR_OS)

  # DSDT (AUSD/X*EN/PCEN), MCFG, CPUF, and MTP participate in Aura runtime policies.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleUsbDisabledAcpiPolicy|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleCpuFreqAcpiPolicy|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleMtpAcpiPolicy|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdApplePcieHandoffAcpiPolicy|TRUE

  gAppleSiliconPkgTokenSpaceGuid.PcdAppleConnectUsbKeyboardConsole|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleConnectAllForInternalShell|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleUartMmioEnabled|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdInitializeRamdisk|TRUE

[Components.common]
  MacBookProLate2025Pkg/AcpiTables/DeviceAcpiTables.inf

!include MacBookProFamilyPkg/MacBookProFamilyPkg.dsc.inc
!include T8142FamilyPkg/T8142FamilyPkg.dsc.inc
!include AppleSiliconPkg/AppleSiliconPkg.dsc.inc
!include AppleSiliconPkg/FrontpageDsc.inc

  MdeModulePkg/Application/HelloWorld/HelloWorld.inf

[PcdsFixedAtBuild.common]
  # Deliberately after !includes so Retina 2x console scaling wins over family defaults.
  gAppleSiliconPkgTokenSpaceGuid.PcdConsoleScaleDivisor|2

!if $(NTASI_AURA_WINDOWS) == TRUE
[LibraryClasses.AARCH64]
  CpuExceptionHandlerLib|AppleSiliconPkg/Library/AuraArmExceptionLib/AuraArmExceptionLib.inf
!endif
