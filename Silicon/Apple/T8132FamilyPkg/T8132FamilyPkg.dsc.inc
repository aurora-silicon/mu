#
# Apple T8132 (Apple M4) SoC configuration.
#
# Verified against live macOS 27.2 ADTs (t8132-j713.txt, t8132-j773g.txt)
# and Linux t8132.dtsi.
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[PcdsPatchableInModule.common]
  gArmTokenSpaceGuid.PcdSystemMemoryBase|0x10000000000
  gArmTokenSpaceGuid.PcdSystemMemorySize|$(T8132_SYSTEM_MEMORY_SIZE)
  gArmTokenSpaceGuid.PcdFdBaseAddress|0x0
  gArmTokenSpaceGuid.PcdFvBaseAddress|0x0
  gAppleSiliconPkgTokenSpaceGuid.PcdFrameBufferAddress|0x0
  gAppleSiliconPkgTokenSpaceGuid.PcdFrameBufferSize|0x0

[PcdsFixedAtBuild.common]
  #
  # Architected timer GSIVs matching GTDT and Aura hv_platform.c.
  #
  gArmTokenSpaceGuid.PcdArmArchTimerSecIntrNum|19
  gArmTokenSpaceGuid.PcdArmArchTimerIntrNum|17
  gArmTokenSpaceGuid.PcdArmArchTimerHypIntrNum|26
  gArmTokenSpaceGuid.PcdArmArchTimerVirtIntrNum|18
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSartVersion|4

  #
  # Fixed boot-handoff copies inside 42-bit DRAM (0x10000000000+).
  #
  gAppleSiliconPkgTokenSpaceGuid.PcdBootArgsPointer|0x10220000000
  gAppleSiliconPkgTokenSpaceGuid.PcdAdtPointer|0x10220004000
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosCpuIdentifier|"T8132"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosCpuModel|"Apple M4"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosECoreMaxFreqMhz|2890
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosPCoreMaxFreqMhz|4400
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosBootFreqMhz|3500

  #
  # UART0 (/arm-io/uart0, live ADT & t8132.dtsi serial0).
  #
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleUartBase|0x3AD200000

  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x8132
  gAppleSiliconPkgTokenSpaceGuid.PcdInitializeRamdisk|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdSecPhaseStackBase|0x10300000000

  # Die-sized maximum: 10 cores (6E + 4P); NtasiMadtTrim prunes fused-off cores.
  gAppleSiliconPkgTokenSpaceGuid.PcdCoreCount|10|UINT32|0x00004406
  gAppleSiliconPkgTokenSpaceGuid.PcdClusterCount|2|UINT32|0x00004407
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleMtpStagingBase|0x10100000000

  # Matches Aura hv_vgic.c 42-bit vGICv3 carrier (DIST_BASE_42_BIT / REDIST_BASE_42_BIT).
  gArmTokenSpaceGuid.PcdGicDistributorBase|0x5000000000
  gArmTokenSpaceGuid.PcdGicRedistributorsBase|0x5100000000
  gEfiMdeModulePkgTokenSpaceGuid.PcdAcpiDefaultOemRevision|0x00008132

!if $(SECURE_BOOT_ENABLE) == TRUE
  gEmbeddedTokenSpaceGuid.PcdMemoryTypeEfiRuntimeServicesData|600
  gEmbeddedTokenSpaceGuid.PcdMemoryTypeEfiRuntimeServicesCode|400
  gEmbeddedTokenSpaceGuid.PcdMemoryTypeEfiBootServicesCode|1500
!else
  gEmbeddedTokenSpaceGuid.PcdMemoryTypeEfiRuntimeServicesData|300
  gEmbeddedTokenSpaceGuid.PcdMemoryTypeEfiRuntimeServicesCode|150
  gEmbeddedTokenSpaceGuid.PcdMemoryTypeEfiBootServicesCode|1000
!endif
  gEmbeddedTokenSpaceGuid.PcdMemoryTypeEfiBootServicesData|800
  gEmbeddedTokenSpaceGuid.PcdMemoryTypeEfiLoaderCode|10
  gEmbeddedTokenSpaceGuid.PcdMemoryTypeEfiLoaderData|0
  gEmbeddedTokenSpaceGuid.PcdPrePiCpuIoSize|42

  #
  # PCIe settings (internal root complex /arm-io/apcie, verified from t8132.dtsi
  # and live J713/J773g ADTs: ECAM 0x1cb0000000, MMIO32 bus 0x80000000 -> CPU
  # 0xb80000000 size 0x40000000, MMIO64 0xbc0000000 size 0x20000000).
  #
  gEfiMdeModulePkgTokenSpaceGuid.PcdSrIovSupport|FALSE
  gEfiMdeModulePkgTokenSpaceGuid.PcdAriSupport|FALSE
  gEfiMdeModulePkgTokenSpaceGuid.PcdMrIovSupport|FALSE
  gArmTokenSpaceGuid.PcdPciBusMin|0x0
  gArmTokenSpaceGuid.PcdPciBusMax|0xFF
  gArmTokenSpaceGuid.PcdPciIoBase|0x0
  gArmTokenSpaceGuid.PcdPciIoSize|0x00010000

  gArmTokenSpaceGuid.PcdPciMmio32Base|0x80000000
  gArmTokenSpaceGuid.PcdPciMmio32Size|0x40000000
  gEfiMdePkgTokenSpaceGuid.PcdPciMmio32Translation|0xb00000000
  gEfiMdePkgTokenSpaceGuid.PcdPciMmio64Translation|0x0
  gArmTokenSpaceGuid.PcdPciMmio64Base|0xbc0000000
  gArmTokenSpaceGuid.PcdPciMmio64Size|0x20000000
  gEfiMdePkgTokenSpaceGuid.PcdPciExpressBaseAddress|0x1cb0000000

  gAppleSiliconPkgTokenSpaceGuid.PcdPciBusCount|0x100
  gAppleSiliconPkgTokenSpaceGuid.PcdPciMmio32Limit|0xBFFFFFFF
  gAppleSiliconPkgTokenSpaceGuid.PcdPciMmio64Limit|0xBDFFFFFFF
  gAppleSiliconPkgTokenSpaceGuid.PcdPciExpressBarSize|0x10000000
  gAppleSiliconPkgTokenSpaceGuid.PcdPciExpressBarLimit|0x1cbfffffff

  gEmbeddedTokenSpaceGuid.PcdDmaDeviceOffset|0xFFFFFFFB00000000
  gEfiMdePkgTokenSpaceGuid.PcdPciIoTranslation|0x0

[LibraryClasses.common]
  MemoryInitPeiLib|T8132FamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.inf
  MsPlatformDevicesLib|AppleSiliconPkg/Library/MsPlatformDevicesLib/MsPlatformDevicesLib.inf

[Components.common]
  T8132FamilyPkg/AcpiTables/CPUAcpiTables.inf
