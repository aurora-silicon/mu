## @file
#  Shared default [Defines] for Apple Silicon platform DSCs.
#
#  Include this file inside [Defines] immediately after PLATFORM_NAME and
#  PLATFORM_GUID, and place any machine-specific overrides (such as
#  SECURE_BOOT_ENABLE = TRUE, DEFINE Txxxx_SYSTEM_MEMORY_SIZE, or non-default
#  NTASI_* feature defines) after the !include so that per-board overrides win
#  in both edk2toollib and EDK2 BaseTools while command-line BLD_*_* defines
#  from Platform/Features.py continue to take highest precedence.
#
#  Opt-out switches (override after !include if a machine does not want a block
#  emitted by ApplePlatformDefaults.post.dsc.inc):
#    DEFINE APPLE_PLATFORM_LEGACY_FEATURE_FLAGS = FALSE
#    DEFINE APPLE_PLATFORM_COMMON_BOOT_PCDS     = FALSE
#
#  Copyright (c) 2026 Aurora Silicon
#  SPDX-License-Identifier: BSD-2-Clause-Patent
##

  PLATFORM_VERSION               = 1.0
  DSC_SPECIFICATION              = 0x00010005
  OUTPUT_DIRECTORY               = Build/$(PLATFORM_NAME)-$(ARCH)
  SUPPORTED_ARCHITECTURES        = AARCH64
  BUILD_TARGETS                  = DEBUG|RELEASE
  SKUID_IDENTIFIER               = DEFAULT
  FLASH_DEFINITION               = $(PLATFORM_NAME)Pkg/$(PLATFORM_NAME).fdf
  SECURE_BOOT_ENABLE             = FALSE
  AIC_BUILD                      = TRUE
  NETWORK_TLS_ENABLE             = TRUE

  DEFINE NTASI_SOC_HAS_PCIE                    = 1
  DEFINE NTASI_ENABLE_ANS                      = FALSE
  DEFINE NTASI_ANS_DXE_BRINGUP                 = FALSE
  DEFINE NTASI_ANS_PUBLISH_BLOCK_IO            = FALSE
  DEFINE NTASI_ANS_PRESERVE_FOR_OS             = FALSE
  DEFINE NTASI_ANS_PUBLISH_ACPI                = FALSE
  DEFINE NTASI_ENABLE_WIRELESS_DART_HANDOFF    = 0
  DEFINE NTASI_ENABLE_XHC2                     = 1
  DEFINE NTASI_USB3_PIPE_SWITCH_PORT_MASK      = 0x4
  DEFINE NTASI_GPU_RESOURCE_PROFILE            = 0
  DEFINE NTASI_ENABLE_GPU_ACPI_PUBLICATION     = 0
  DEFINE NTASI_GPU_ACPI_HID                    = 23
  DEFINE NTASI_ENABLE_MCA_PUBLICATION          = 0
  DEFINE NTASI_ENABLE_AOP_PUBLICATION          = 0
  DEFINE NTASI_ENABLE_ISP_PUBLICATION          = 0
  DEFINE NTASI_ENABLE_BATTERY_PUBLICATION      = 1
  DEFINE NTASI_ENABLE_DISPLAY_INTERRUPTS       = 0
  DEFINE NTASI_ENABLE_DISPLAY_ACPI_PUBLICATION = 1
  DEFINE NTASI_DEPLOY_EVIDENCE_ECHO            = 0
  DEFINE MTP_HID_BUILD                         = FALSE

  DEFINE APPLE_PLATFORM_LEGACY_FEATURE_FLAGS   = TRUE
  DEFINE APPLE_PLATFORM_COMMON_BOOT_PCDS       = TRUE
