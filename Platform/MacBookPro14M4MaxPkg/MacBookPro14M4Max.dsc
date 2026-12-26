#
# MacBook Pro 14-inch (M4 Max, 2024 / J614c / Mac16,6) UEFI Platform DSC.
#
# Reuses J616cBoardPkg (identical T6041 silicon/MMIO/IRQ/DART/PMGR layout).
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[Defines]
  PLATFORM_NAME                          = MacBookPro14M4Max
  DEFINE T6040_SYSTEM_MEMORY_SIZE        = 0x800000000
  DEFINE NTASI_SOC_HAS_PCIE              = 1
  DEFINE T6040_BOARD_PKG                 = J616cBoardPkg

  PLATFORM_GUID                          = C53D8782-5355-4C33-96B4-934046D47D93
  PLATFORM_VERSION                       = 1.0
  DSC_SPECIFICATION                      = 0x00010005
  OUTPUT_DIRECTORY                       = Build/MacBookPro14M4Max-$(ARCH)
  SUPPORTED_ARCHITECTURES                = AARCH64
  BUILD_TARGETS                          = DEBUG|RELEASE
  SKUID_IDENTIFIER                       = DEFAULT
  FLASH_DEFINITION                       = MacBookPro14M4MaxPkg/MacBookPro14M4Max.fdf
  SECURE_BOOT_ENABLE                     = TRUE

  DEFINE NTASI_ENABLE_ANS                = FALSE
  DEFINE NTASI_ANS_DXE_BRINGUP           = FALSE
  DEFINE NTASI_ANS_PUBLISH_BLOCK_IO      = FALSE
  DEFINE NTASI_ANS_PRESERVE_FOR_OS       = FALSE
  DEFINE NTASI_ANS_PUBLISH_ACPI          = FALSE
  DEFINE NTASI_ENABLE_WIRELESS_DART_HANDOFF = 0
  DEFINE NTASI_ENABLE_XHC2               = 1
  DEFINE NTASI_USB3_PIPE_SWITCH_PORT_MASK = 0x4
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
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=6041
  *_*_*_CC_FLAGS = -D DISABLE_NEW_DEPRECATED_INTERFACES -D HAS_MEMCPY_INTRINSICS -DNTASI_ENABLE_WIRELESS_DART_HANDOFF=$(NTASI_ENABLE_WIRELESS_DART_HANDOFF) -DNTASI_GPU_RESOURCE_PROFILE=$(NTASI_GPU_RESOURCE_PROFILE) -DNTASI_ENABLE_GPU_ACPI_PUBLICATION=$(NTASI_ENABLE_GPU_ACPI_PUBLICATION) -DNTASI_GPU_ACPI_HID=$(NTASI_GPU_ACPI_HID) -DNTASI_ENABLE_MCA_PUBLICATION=$(NTASI_ENABLE_MCA_PUBLICATION) -DNTASI_ENABLE_AOP_PUBLICATION=$(NTASI_ENABLE_AOP_PUBLICATION) -DNTASI_ENABLE_ISP_PUBLICATION=$(NTASI_ENABLE_ISP_PUBLICATION) -DNTASI_ENABLE_BATTERY_PUBLICATION=$(NTASI_ENABLE_BATTERY_PUBLICATION) -DNTASI_ENABLE_DISPLAY_ACPI_PUBLICATION=$(NTASI_ENABLE_DISPLAY_ACPI_PUBLICATION) -DNTASI_ENABLE_DISPLAY_INTERRUPTS=$(NTASI_ENABLE_DISPLAY_INTERRUPTS) -DNTASI_DEPLOY_EVIDENCE_ECHO=$(NTASI_DEPLOY_EVIDENCE_ECHO)
  *_*_*_ASLPP_FLAGS = -DNTASI_SOC_HAS_PCIE=$(NTASI_SOC_HAS_PCIE) -DNTASI_ENABLE_XHC2=$(NTASI_ENABLE_XHC2) -DNTASI_ENABLE_DISPLAY_INTERRUPTS=$(NTASI_ENABLE_DISPLAY_INTERRUPTS)

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"M4 Max MacBook Pro (14-inch)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac16,6"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (Mac16,6)"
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
  $(T6040_BOARD_PKG)/AcpiTables/DeviceAcpiTables.inf

!include J616cBoardPkg/J616cBoardPkg.dsc.inc
!include MacBookProFamilyPkg/MacBookProFamilyPkg.dsc.inc
!include T6040FamilyPkg/T6040FamilyPkg.dsc.inc
!include AppleSiliconPkg/AppleSiliconPkg.dsc.inc
!include AppleSiliconPkg/FrontpageDsc.inc

[PcdsFixedAtBuild.common]
  # Override T6040FamilyPkg defaults for T6041 (M4 Max) silicon identity.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x6041
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosCpuIdentifier|"T6041"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosCpuModel|"Apple M4 Max"
  gEfiMdeModulePkgTokenSpaceGuid.PcdAcpiDefaultOemRevision|0x00006041
  gAppleSiliconPkgTokenSpaceGuid.PcdConsoleScaleDivisor|2

!if $(NTASI_AURA_WINDOWS) == TRUE
[LibraryClasses.AARCH64]
  CpuExceptionHandlerLib|AppleSiliconPkg/Library/AuraArmExceptionLib/AuraArmExceptionLib.inf
!endif
