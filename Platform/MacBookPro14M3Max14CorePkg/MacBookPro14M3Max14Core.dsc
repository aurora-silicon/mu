## @file
#  MacBook Pro 14-inch (M3 Max, 14-core, Nov 2023 / J514m / Mac15,10) UEFI Platform DSC.
#
#  Reuses J516cBoardPkg and T6031FamilyPkg (binned 14-core T6034 trimmed at runtime via
#  NtasiMadtTrim + PPTT trim + \_SB.DIE0.CMAS).
#
#  Copyright (c) 2026 Aurora Silicon
#  SPDX-License-Identifier: BSD-2-Clause-Patent
##

[Defines]
  DEFINE T6031_SYSTEM_MEMORY_SIZE = 0x200000000
  PLATFORM_NAME                  = MacBookPro14M3Max14Core
  DEFINE NTASI_ENABLE_WIRELESS_DART_HANDOFF = 1
  DEFINE NTASI_ENABLE_XHC2 = 1
  DEFINE NTASI_USB3_PIPE_SWITCH_PORT_MASK = 0x4
  DEFINE NTASI_GPU_RESOURCE_PROFILE = 0
  DEFINE NTASI_ENABLE_GPU_ACPI_PUBLICATION = 0
  DEFINE NTASI_GPU_ACPI_HID = 23
  DEFINE NTASI_ENABLE_ANS = FALSE
  DEFINE NTASI_ANS_DXE_BRINGUP = FALSE
  DEFINE NTASI_ANS_PUBLISH_BLOCK_IO = FALSE
  DEFINE NTASI_ANS_PRESERVE_FOR_OS = FALSE
  DEFINE NTASI_ANS_PUBLISH_ACPI = FALSE
  DEFINE MTP_HID_BUILD = FALSE
  DEFINE NTASI_PLATFORM_BOOT_TIMEOUT = 0
  DEFINE NTASI_DEBUG_PRINT_ERROR_LEVEL = 0xFFFFEF4F
  DEFINE NTASI_ENABLE_MCA_PUBLICATION = 1
  DEFINE NTASI_ENABLE_AOP_PUBLICATION = 0
  DEFINE NTASI_ENABLE_ISP_PUBLICATION = 0
  DEFINE NTASI_ENABLE_BATTERY_PUBLICATION = 1
  DEFINE NTASI_ENABLE_DISPLAY_INTERRUPTS = 0
  DEFINE NTASI_ENABLE_DISPLAY_ACPI_PUBLICATION = 0
  DEFINE NTASI_DEPLOY_EVIDENCE_ECHO = 0
  DEFINE NTASI_SOC_HAS_PCIE = 1

  PLATFORM_GUID                  = d70b31ca-2cbc-433b-885f-b8bbda409959
  PLATFORM_VERSION               = 1.0
  DSC_SPECIFICATION              = 0x00010005
  OUTPUT_DIRECTORY               = Build/MacBookPro14M3Max14Core-$(ARCH)
  SUPPORTED_ARCHITECTURES        = AARCH64
  BUILD_TARGETS                  = DEBUG|RELEASE
  SKUID_IDENTIFIER               = DEFAULT
  FLASH_DEFINITION               = MacBookPro14M3Max14CorePkg/MacBookPro14M3Max14Core.fdf
  SECURE_BOOT_ENABLE             = TRUE
  AIC_BUILD                      = TRUE
  NETWORK_TLS_ENABLE             = TRUE

[BuildOptions.common]
  GCC:*_*_AARCH64_CC_FLAGS = -DSILICON_PLATFORM=6034
  *_*_*_CC_FLAGS = -D DISABLE_NEW_DEPRECATED_INTERFACES -D HAS_MEMCPY_INTRINSICS -DNTASI_T6020_J514M_HOMOGENEOUS_EFFICIENCY=$(NTASI_T6020_J514M_HOMOGENEOUS_EFFICIENCY) -DNTASI_ENABLE_WIRELESS_DART_HANDOFF=$(NTASI_ENABLE_WIRELESS_DART_HANDOFF) -DNTASI_GPU_RESOURCE_PROFILE=$(NTASI_GPU_RESOURCE_PROFILE) -DNTASI_ENABLE_GPU_ACPI_PUBLICATION=$(NTASI_ENABLE_GPU_ACPI_PUBLICATION) -DNTASI_GPU_ACPI_HID=$(NTASI_GPU_ACPI_HID) -DNTASI_ENABLE_MCA_PUBLICATION=$(NTASI_ENABLE_MCA_PUBLICATION) -DNTASI_ENABLE_AOP_PUBLICATION=$(NTASI_ENABLE_AOP_PUBLICATION) -DNTASI_ENABLE_ISP_PUBLICATION=$(NTASI_ENABLE_ISP_PUBLICATION) -DNTASI_ENABLE_BATTERY_PUBLICATION=$(NTASI_ENABLE_BATTERY_PUBLICATION) -DNTASI_ENABLE_DISPLAY_ACPI_PUBLICATION=$(NTASI_ENABLE_DISPLAY_ACPI_PUBLICATION) -DNTASI_ENABLE_DISPLAY_INTERRUPTS=$(NTASI_ENABLE_DISPLAY_INTERRUPTS) -DNTASI_DEPLOY_EVIDENCE_ECHO=$(NTASI_DEPLOY_EVIDENCE_ECHO)
  *_*_*_ASLPP_FLAGS = -DNTASI_SOC_HAS_PCIE=$(NTASI_SOC_HAS_PCIE) -DNTASI_ENABLE_XHC2=$(NTASI_ENABLE_XHC2) -DNTASI_ENABLE_DISPLAY_INTERRUPTS=$(NTASI_ENABLE_DISPLAY_INTERRUPTS)

[PcdsFixedAtBuild.common]
  gEfiMdeModulePkgTokenSpaceGuid.PcdResetOnMemoryTypeInformationChange|FALSE
  gAppleSiliconPkgTokenSpaceGuid.PcdForceWindowsBootManager|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModel|"M3 Max MacBook Pro (14-inch)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemModelNumber|"Mac15,10"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosSystemSku|"MacBook Pro (Mac15,10)"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosLiftAdtIdentity|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosDisplayProductName|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPublishAcpiDevice|$(NTASI_ANS_PUBLISH_ACPI)
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPerformDxeBringUp|$(NTASI_ANS_DXE_BRINGUP)
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPublishBlockIo|$(NTASI_ANS_PUBLISH_BLOCK_IO)
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPreserveForOs|$(NTASI_ANS_PRESERVE_FOR_OS)
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleConnectUsbKeyboardConsole|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleConnectAllForInternalShell|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleUartMmioEnabled|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleJ516cUnifiedDisplay|TRUE

[Components.common]
  J516cBoardPkg/AcpiTables/DeviceAcpiTables.inf

!include J516cBoardPkg/J516cBoardPkg.dsc.inc
!include MacBookProFamilyPkg/MacBookProFamilyPkg.dsc.inc
!include T6031FamilyPkg/T6031FamilyPkg.dsc.inc
!include AppleSiliconPkg/AppleSiliconPkg.dsc.inc
!include AppleSiliconPkg/FrontpageDsc.inc

[PcdsFixedAtBuild.common]
  # Deliberately after !include T6031FamilyPkg.dsc.inc so 0x6034 wins over T6031 default.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x6034
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosCpuIdentifier|"T6034"
  gEfiMdeModulePkgTokenSpaceGuid.PcdAcpiDefaultOemRevision|0x00006034
  gAppleSiliconPkgTokenSpaceGuid.PcdConsoleScaleDivisor|2
