#
# MacBook Air 15-inch (M4, 2025 / J715 / Mac16,13) UEFI Platform DSC.
#
# Reuses J713BoardPkg (identical T8132 silicon/MMIO/IRQ/DART/PMGR layout).
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[Defines]
  PLATFORM_NAME                          = MacBookAir15M4
  DEFINE T8132_SYSTEM_MEMORY_SIZE        = 0x400000000
  DEFINE NTASI_SOC_HAS_PCIE              = 1
  DEFINE T8132_BOARD_PKG                 = J713BoardPkg

  PLATFORM_GUID                          = d70b31ca-2cbc-433b-885f-b8bbda409959
  PLATFORM_VERSION                       = 1.0
  DSC_SPECIFICATION                      = 0x00010005
  OUTPUT_DIRECTORY                       = Build/MacBookAir15M4-$(ARCH)
  SUPPORTED_ARCHITECTURES                = AARCH64
  BUILD_TARGETS                          = DEBUG|RELEASE
  SKUID_IDENTIFIER                       = DEFAULT
  FLASH_DEFINITION                       = MacBookAir15M4Pkg/MacBookAir15M4.fdf
  SECURE_BOOT_ENABLE                     = TRUE

  DEFINE NTASI_ENABLE_ANS                = FALSE
  DEFINE NTASI_ANS_DXE_BRINGUP           = FALSE
  DEFINE NTASI_ANS_PUBLISH_BLOCK_IO      = FALSE
  DEFINE NTASI_ANS_PRESERVE_FOR_OS       = FALSE
  DEFINE NTASI_ANS_PUBLISH_ACPI          = FALSE
  DEFINE NTASI_ENABLE_WIRELESS_DART_HANDOFF = 0
  DEFINE NTASI_ENABLE_XHC2               = 0
  DEFINE NTASI_USB3_PIPE_SWITCH_PORT_MASK = 0x2
  DEFINE NTASI_GPU_RESOURCE_PROFILE      = 0
  DEFINE NTASI_ENABLE_GPU_ACPI_PUBLICATION = 0
  DEFINE NTASI_GPU_ACPI_HID              = 23
  DEFINE NTASI_ENABLE_MCA_PUBLICATION    = 0
  DEFINE NTASI_ENABLE_AOP_PUBLICATION    = 0
  DEFINE NTASI_ENABLE_ISP_PUBLICATION    = 0
  DEFINE NTASI_ENABLE_BATTERY_PUBLICATION = 1
  DEFINE NTASI_ENABLE_DISPLAY_ACPI_PUBLICATION = 0
  DEFINE NTASI_ENABLE_DISPLAY_INTERRUPTS = 0
  DEFINE NTASI_DEPLOY_EVIDENCE_ECHO      = 0
  DEFINE NTASI_AURA_WINDOWS              = TRUE
  DEFINE MTP_HID_BUILD                   = TRUE
  DEFINE NTASI_PLATFORM_BOOT_TIMEOUT     = 0
  DEFINE NTASI_DEBUG_PRINT_ERROR_LEVEL   = 0xFFFFEF4F

  AIC_BUILD                              = TRUE
  NETWORK_TLS_ENABLE                     = TRUE

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=8132
  *_*_*_CC_FLAGS = -D DISABLE_NEW_DEPRECATED_INTERFACES -D HAS_MEMCPY_INTRINSICS -DNTASI_ENABLE_WIRELESS_DART_HANDOFF=$(NTASI_ENABLE_WIRELESS_DART_HANDOFF) -DNTASI_GPU_RESOURCE_PROFILE=$(NTASI_GPU_RESOURCE_PROFILE) -DNTASI_ENABLE_GPU_ACPI_PUBLICATION=$(NTASI_ENABLE_GPU_ACPI_PUBLICATION) -DNTASI_GPU_ACPI_HID=$(NTASI_GPU_ACPI_HID) -DNTASI_ENABLE_MCA_PUBLICATION=$(NTASI_ENABLE_MCA_PUBLICATION) -DNTASI_ENABLE_AOP_PUBLICATION=$(NTASI_ENABLE_AOP_PUBLICATION) -DNTASI_ENABLE_ISP_PUBLICATION=$(NTASI_ENABLE_ISP_PUBLICATION) -DNTASI_ENABLE_BATTERY_PUBLICATION=$(NTASI_ENABLE_BATTERY_PUBLICATION) -DNTASI_ENABLE_DISPLAY_ACPI_PUBLICATION=$(NTASI_ENABLE_DISPLAY_ACPI_PUBLICATION) -DNTASI_ENABLE_DISPLAY_INTERRUPTS=$(NTASI_ENABLE_DISPLAY_INTERRUPTS) -DNTASI_DEPLOY_EVIDENCE_ECHO=$(NTASI_DEPLOY_EVIDENCE_ECHO)
  *_*_*_ASLPP_FLAGS = -DNTASI_SOC_HAS_PCIE=$(NTASI_SOC_HAS_PCIE) -DNTASI_ENABLE_XHC2=$(NTASI_ENABLE_XHC2) -DNTASI_ENABLE_DISPLAY_INTERRUPTS=$(NTASI_ENABLE_DISPLAY_INTERRUPTS)

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x8132
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"M4 MacBook Air (15-inch)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac16,13"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Air (Mac16,13)"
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
  $(T8132_BOARD_PKG)/AcpiTables/DeviceAcpiTables.inf

!include J713BoardPkg/J713BoardPkg.dsc.inc
!include MacBookAirFamilyPkg/MacBookAirFamily.dsc.inc
!include T8132FamilyPkg/T8132FamilyPkg.dsc.inc
!include AppleSiliconPkg/AppleSiliconPkg.dsc.inc
!include AppleSiliconPkg/FrontpageDsc.inc

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdConsoleScaleDivisor|2

!if $(NTASI_AURA_WINDOWS) == TRUE
[LibraryClasses.AARCH64]
  CpuExceptionHandlerLib|AppleSiliconPkg/Library/AuraArmExceptionLib/AuraArmExceptionLib.inf
!endif
