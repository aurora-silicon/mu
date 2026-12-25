/** @file
  Virtual memory map defines for the Apple T8132 (Apple M4) family.

  Derived from live macOS 27.2 J713 / J773g ADTs (/arm-io MMIO apertures and
  apcie / apciec* PCIe ranges). Covers:
    - Core system MMIO 0x200000000..0x600000000 (MCC/SLC, PMGR, AIC3, SMC,
      AOP, MTP, UART0, ATC/USB/ACIO, ANS/NVMMU/NVMe secure BAR 0x4c5cc0000,
      SART, PCIe/DARTs, ISP, ANE, GPU/DCP).
    - PCIe ECAM (0x1c40000000..0x1cc0000000) and MMIO32/MMIO64 BAR windows
      for apcie, apciec0, apciec1, and apciec3.
    - Aura 42-bit vGICv3 carrier window (0x5000000000..0x5300000000).

  None of these ranges overlap system DRAM at 0x10000000000+.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#include <Base.h>

#ifndef T8132_FAMILY_VIRTUAL_MEMORY_MAP_DEFINES_H_
#define T8132_FAMILY_VIRTUAL_MEMORY_MAP_DEFINES_H_

//
// Core system MMIO (nGnRnE): 0x200000000..0x600000000 (16 GiB total).
//
#define APPLE_CORE_SYSTEM_MMIO_RANGE_COUNT   2

#define APPLE_CORE_SYSTEM_MMIO_RANGE_1_BASE  0x200000000
#define APPLE_CORE_SYSTEM_MMIO_RANGE_1_SIZE  SIZE_8GB

#define APPLE_CORE_SYSTEM_MMIO_RANGE_2_BASE  0x400000000
#define APPLE_CORE_SYSTEM_MMIO_RANGE_2_SIZE  SIZE_8GB

//
// PCIe MMIO (ECAM + internal apcie + Thunderbolt/USB4 apciec0/1/3 BAR windows).
//
#define APPLE_PCIE_MMIO_RANGE_COUNT          8

#define APPLE_PCIE_MMIO_RANGE_1_BASE         0x1C40000000
#define APPLE_PCIE_MMIO_RANGE_1_SIZE         SIZE_2GB

#define APPLE_PCIE_MMIO_RANGE_2_BASE         0x800000000
#define APPLE_PCIE_MMIO_RANGE_2_SIZE         SIZE_8GB

#define APPLE_PCIE_MMIO_RANGE_3_BASE         0xA00000000
#define APPLE_PCIE_MMIO_RANGE_3_SIZE         SIZE_2GB

#define APPLE_PCIE_MMIO_RANGE_4_BASE         0xB80000000
#define APPLE_PCIE_MMIO_RANGE_4_SIZE         SIZE_2GB

#define APPLE_PCIE_MMIO_RANGE_5_BASE         0xC00000000
#define APPLE_PCIE_MMIO_RANGE_5_SIZE         SIZE_8GB

#define APPLE_PCIE_MMIO_RANGE_6_BASE         0xE00000000
#define APPLE_PCIE_MMIO_RANGE_6_SIZE         SIZE_2GB

#define APPLE_PCIE_MMIO_RANGE_7_BASE         0x1400000000
#define APPLE_PCIE_MMIO_RANGE_7_SIZE         SIZE_8GB

#define APPLE_PCIE_MMIO_RANGE_8_BASE         0x1600000000
#define APPLE_PCIE_MMIO_RANGE_8_SIZE         SIZE_2GB

//
// 42-bit vGICv3 carrier window (0x5000000000..0x5300000000: GICD, GICR, tail).
//
#define APPLE_VGIC_MMIO_RANGE_COUNT          3

#define APPLE_VGIC_MMIO_RANGE_1_BASE         0x5000000000
#define APPLE_VGIC_MMIO_RANGE_1_SIZE         SIZE_4GB

#define APPLE_VGIC_MMIO_RANGE_2_BASE         0x5100000000
#define APPLE_VGIC_MMIO_RANGE_2_SIZE         SIZE_4GB

#define APPLE_VGIC_MMIO_RANGE_3_BASE         0x5200000000
#define APPLE_VGIC_MMIO_RANGE_3_SIZE         SIZE_4GB

#endif /* T8132_FAMILY_VIRTUAL_MEMORY_MAP_DEFINES_H_ */
