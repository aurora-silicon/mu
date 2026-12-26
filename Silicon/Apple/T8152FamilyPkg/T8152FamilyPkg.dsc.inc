#
# T8152 (Apple M6) SoC configuration.
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[PcdsPatchableInModule.common]
  gArmTokenSpaceGuid.PcdSystemMemoryBase|0x10000000000
  gArmTokenSpaceGuid.PcdSystemMemorySize|$(T8152_SYSTEM_MEMORY_SIZE)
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

  # The launcher must reserve and verify these destinations before entry.
  gAppleSiliconPkgTokenSpaceGuid.PcdBootArgsPointer|0x10220000000
  gAppleSiliconPkgTokenSpaceGuid.PcdAdtPointer|0x10220004000
  gAppleSiliconPkgTokenSpaceGuid.PcdSecPhaseStackBase|0x10300000000
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleSocIdentifier|0x8152
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosCpuIdentifier|"T8152"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosCpuModel|"Apple M6"
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosPCoreMaxFreqMhz|4788
  gAppleSiliconPkgTokenSpaceGuid.PcdSmbiosBootFreqMhz|4788
  gAppleSiliconPkgTokenSpaceGuid.PcdCoreCount|12
  gAppleSiliconPkgTokenSpaceGuid.PcdClusterCount|3
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleUartBase|0x331200000
  gArmTokenSpaceGuid.PcdGicDistributorBase|0xF00000000
  gArmTokenSpaceGuid.PcdGicRedistributorsBase|0xF10000000
  gEfiMdeModulePkgTokenSpaceGuid.PcdAcpiDefaultOemRevision|0x00008152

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

[LibraryClasses.common]
  MemoryInitPeiLib|T8152FamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.inf
  MsPlatformDevicesLib|AppleSiliconPkg/Library/MsPlatformDevicesLib/MsPlatformDevicesLib.inf

[Components.common]
  T8152FamilyPkg/AcpiTables/CPUAcpiTables.inf
