#
# Apple T6040 / T6041 (Apple M4 Pro / M4 Max) SoC configuration.
#
# Shared by T6040 (M4 Pro, up to 14 cores) and T6041 (M4 Max, up to 16 cores);
# NtasiMadtTrim() and AppleAcpiPatchCpuSsdtMask() prune fused-off cores at boot.
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[PcdsPatchableInModule.common]
  gArmTokenSpaceGuid.PcdSystemMemoryBase|0x10000000000
  gArmTokenSpaceGuid.PcdSystemMemorySize|$(T6040_SYSTEM_MEMORY_SIZE)
  gArmTokenSpaceGuid.PcdFdBaseAddress|0x0
  gArmTokenSpaceGuid.PcdFvBaseAddress|0x0
  gAppleSiliconPkgTokenSpaceGuid.PcdFrameBufferAddress|0x0
  gAppleSiliconPkgTokenSpaceGuid.PcdFrameBufferSize|0x0

[PcdsFixedAtBuild.common]
  gArmTokenSpaceGuid.PcdArmArchTimerSecIntrNum|19
  gArmTokenSpaceGuid.PcdArmArchTimerIntrNum|17
  gArmTokenSpaceGuid.PcdArmArchTimerHypIntrNum|26
  gArmTokenSpaceGuid.PcdArmArchTimerVirtIntrNum|18
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSartVersion|4

  gAppleSiliconPkgTokenSpaceGuid.PcdBootArgsPointer|0x10220000000
  gAppleSiliconPkgTokenSpaceGuid.PcdAdtPointer|0x10220004000
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosCpuIdentifier|"T6040"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosCpuModel|"Apple M4 Pro"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosECoreMaxFreqMhz|2890
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosPCoreMaxFreqMhz|4512
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosBootFreqMhz|3500

  # /arm-io/uart0 (verified from live J616s / J616c ADTs & t604x.dtsi).
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleUartBase|0x429200000
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x6040
  gAppleSiliconPkgTokenSpaceGuid.PcdInitializeRamdisk|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdSecPhaseStackBase|0x10300000000

  # Die-sized maximum: 16 cores (4E + 6P + 6P); NtasiMadtTrim prunes fused-off cores.
  gAppleSiliconPkgTokenSpaceGuid.PcdCoreCount|16|UINT32|0x00004406
  gAppleSiliconPkgTokenSpaceGuid.PcdClusterCount|3|UINT32|0x00004407
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleMtpStagingBase|0x10100000000

  # Matches Aura hv_vgic.c 42-bit vGICv3 carrier (DIST_BASE_42_BIT / REDIST_BASE_42_BIT).
  gArmTokenSpaceGuid.PcdGicDistributorBase|0x5000000000
  gArmTokenSpaceGuid.PcdGicRedistributorsBase|0x5100000000
  gEfiMdeModulePkgTokenSpaceGuid.PcdAcpiDefaultOemRevision|0x00006040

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
  # PCIe settings (internal root complex /arm-io/apcie0, verified from live
  # J616s / J616c ADTs: ECAM 0x1cb0000000, MMIO32 bus 0x80000000 -> CPU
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
  MemoryInitPeiLib|T6040FamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.inf
  MsPlatformDevicesLib|AppleSiliconPkg/Library/MsPlatformDevicesLib/MsPlatformDevicesLib.inf

[Components.common]
  T6040FamilyPkg/AcpiTables/CPUAcpiTables.inf
