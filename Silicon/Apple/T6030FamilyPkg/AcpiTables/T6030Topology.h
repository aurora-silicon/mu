/** @file
  Measured CPU topology and native AIC3 geometry for the Apple T6030 / J514s
  (MacBook Pro 14-inch, M3 Pro, 12-core die / 11-core 6E+5P bin) platform.

  PROVENANCE
  ----------
  Measured live on J514s hardware (Mac15,6, Board-ID 0x04, Chip-ID 0x6030) via
  Aura boot log and macOS 27.3 ADT:
    CPU init (MIDR: 0x611f0451 smp_id:0x6) -- M3 Pro Everest (P-core 0)
    AIC: Version 3 @ 0x351000000
    AIC3 with 1/8 dies, 1920/4096 IRQs, reg_size:40004, config:10000,
    extintrcfg_stride:00000, intmaskset_stride:00000, intmaskclear_stride:00000

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#ifndef T6030_TOPOLOGY_H_
#define T6030_TOPOLOGY_H_

#define T6030_CPU_COUNT       12
#define T6030_CLUSTER_COUNT    2

#define T6030_CLUSTER0_CORE_COUNT    6   // E-cores (Sawtooth, UID 0..5)
#define T6030_CLUSTER0_UID_BASE      0
#define T6030_CLUSTER0_L2_SIZE    0x00400000
#define T6030_CLUSTER0_EFFICIENCY    0

#define T6030_CLUSTER1_CORE_COUNT    6   // P-cores (Everest, UID 6..11; 5 live on 11C bin)
#define T6030_CLUSTER1_UID_BASE      6
#define T6030_CLUSTER1_L2_SIZE    0x01000000
#define T6030_CLUSTER1_EFFICIENCY    1

//
// Live J514s Aura boot reports "CPU init (MIDR: 0x611f0451 smp_id:0x6)" --
// cluster 1 P-core 0 (GET_MPIDR(0, 1, 1, 0), UID 6). ACPI 6.3 section
// 5.2.12.14 requires the bootstrap CPU's GICC to be the first entry in MADT.
//
#define T6030_BOOT_CPU_UID           6

//
// Synthetic vGICv3 startup-carrier apertures emulated by Aura (hv_vgic.c).
//
#define T6030_GICD_CARRIER_BASE      0x0000000F00000000ULL
#define T6030_GICR_CARRIER_BASE      0x0000000F10000000ULL
#define T6030_GICR_FRAME_SIZE        0x0000000000020000ULL

//
// Architected GIC PPIs for the Windows GTDT / startup-carrier / native AIC3
// HAL extension contract (NTASI_GIC_GTDT_VIRTUAL_LINE == 27 in
// HalExtAppleInterruptController.c, matching T6031Topology.h).
// Firmware DXE keeps its private logical 17/18 sources in T6030FamilyPkg.dsc.inc.
//
#define T6030_GTDT_SECURE_EL1_GSIV    29
#define T6030_GTDT_NONSECURE_EL1_GSIV 30
#define T6030_GTDT_VIRTUAL_EL1_GSIV   27
#define T6030_GTDT_NONSECURE_EL2_GSIV 26

//
// Native AIC3 geometry (measured live on J514s / T6030).
//
#define T6030_AIC3_CHIP_ID           0x6030U
#define T6030_J514S_BOARD_ID         0x04U

#define T6030_AIC_BASE               0x0000000351000000ULL
#define T6030_AIC_SIZE               0x0000000000184000ULL
#define T6030_AIC3_CONTROLLER_BASE   T6030_AIC_BASE
#define T6030_AIC3_CONTROLLER_SIZE   T6030_AIC_SIZE

#define T6030_AIC3_EVENT_OFFSET      0x00040000U
#define T6030_AIC3_EVENT_BASE        0x0000000351040000ULL
#define T6030_AIC3_EVENT_SIZE        0x0000000000004000ULL

#define T6030_AIC3_CAP0_OFFSET       4U
#define T6030_AIC3_MAXNUMIRQ_OFFSET  12U
#define T6030_AIC3_CONFIG_OFFSET     0x00010000U

#define T6030_AIC3_NR_IRQ            1920U
#define T6030_AIC3_MAX_IRQ           4096U
#define T6030_AIC3_NR_DIE            1U
#define T6030_AIC3_MAX_DIE           8U

//
// Published-GSIV <-> physical-AIC-line aliases (the CSRT "ALI2" tail).
// Bit-identical to hv_aic_aliases_t6030[] in aura and ntasi_aic3_t6030_aliases() in Glass.
//
#define T6030_J514S_GSIV_USB0        997U
#define T6030_J514S_AIC_LINE_USB0   1087U
#define T6030_J514S_GSIV_USB1        995U
#define T6030_J514S_AIC_LINE_USB1   1145U
#define T6030_J514S_GSIV_USB2        994U
#define T6030_J514S_AIC_LINE_USB2   1203U
#define T6030_J514S_GSIV_DART_USB0   990U
#define T6030_J514S_AIC_LINE_DART_USB0 1091U
#define T6030_J514S_GSIV_DART_USB1   989U
#define T6030_J514S_AIC_LINE_DART_USB1 1149U
#define T6030_J514S_GSIV_DART_USB2   988U
#define T6030_J514S_AIC_LINE_DART_USB2 1207U

#define T6030_J514S_AIC_LINE_ANS     851U
#define T6030_J514S_AIC_LINE_UART0   866U
#define T6030_J514S_AIC_LINE_MTP     939U
#define T6030_J514S_AIC_LINE_DART_MTP 937U

#endif /* T6030_TOPOLOGY_H_ */
