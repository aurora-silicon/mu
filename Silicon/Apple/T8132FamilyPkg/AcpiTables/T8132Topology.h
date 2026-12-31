/** @file
  CPU topology and native AIC3 geometry for the Apple T8132 (Apple M4) family.

  Verified against live macOS 27.2 J713 (Mac16,12) and J773g (Mac16,10) ADTs
  and the canonical M4 AIC3 CSRT / ALI2 contract.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#ifndef T8132_TOPOLOGY_H_
#define T8132_TOPOLOGY_H_

//
// Die-sized maximum: 10 cores (6E + 4P) in 2 clusters.
// Binned SKUs (e.g. 8-core or 9-core M4) are trimmed at runtime by
// NtasiMadtTrim() and AppleAcpiPatchCpuSsdtMask() from the live ADT /cpus.
//
#define T8132_CPU_COUNT                  10
#define T8132_DIE_CPU_COUNT              10
#define T8132_CLUSTER_COUNT              2

#define T8132_CLUSTER0_CORE_COUNT        6   // E-cores
#define T8132_CLUSTER0_UID_BASE          0
#define T8132_CLUSTER0_L2_SIZE           0x00400000
#define T8132_CLUSTER0_EFFICIENCY        0

#define T8132_CLUSTER1_CORE_COUNT        4   // P-cores
#define T8132_CLUSTER1_UID_BASE          6
#define T8132_CLUSTER1_L2_SIZE           0x01000000
#define T8132_CLUSTER1_EFFICIENCY        1

// Cluster 1 P-core 0 (cpu6, GET_MPIDR(0, 1, 1, 0)) is the bootstrap CPU
// on T8132/T8142/T8152 (matching M3/M4/M5/M6 iBoot).
#define T8132_BOOT_CPU_UID               6

// Architected timer GSIVs matching T8132FamilyPkg.dsc.inc and Aura.
#define T8132_GTDT_SECURE_EL1_GSIV       19
#define T8132_GTDT_NONSECURE_EL1_GSIV    17
#define T8132_GTDT_VIRTUAL_EL1_GSIV      18
#define T8132_GTDT_NONSECURE_EL2_GSIV    26

// Synthetic GICv2m MSI Frame for standalone and FEAT_NV2 GICv3 boots (bridged by Aura
// hv_vgic.c / hv_aic_alias.c to T8132 /arm-io/apcie AIC3 MSI lines 1506..1521).
#define T8132_GIC_V2M_BASE               0x00000000FFFFF000ULL
#define T8132_GIC_V2M_SPI_BASE           160U
#define T8132_GIC_V2M_SPI_COUNT          16U

// Native AIC3 geometry (verified from live J713 / J773g ADTs).
#define T8132_AIC3_CHIP_ID               0x8132U
#define T8132_J713_BOARD_ID              0x2CU

#define T8132_AIC_BASE                   0x0000000381000000ULL
#define T8132_AIC_SIZE                   0x00000000001CC000ULL
#define T8132_AIC3_CONTROLLER_BASE       0x0000000381000000ULL
#define T8132_AIC3_CONTROLLER_SIZE       0x00000000001CC000ULL
#define T8132_AIC3_EVENT_OFFSET          0x00040000U
#define T8132_AIC3_EVENT_BASE            0x0000000381040000ULL
#define T8132_AIC3_EVENT_SIZE            0x0000000000004000ULL

#define T8132_AIC3_NR_IRQ                2048U
#define T8132_AIC3_MAX_IRQ               4096U
#define T8132_AIC3_NR_DIE                1U
#define T8132_AIC3_MAX_DIE               2U
#define T8132_AIC3_M1N1_SWIRQ_BASE       2000U
#define T8132_AIC3_M1N1_SWIRQ_LIMIT      2048U

// Canonical AIC3 ALI2 aliases (32 entries, matching CSRT.aslc & Aura).
#define T8132_GSIV_MTP                   981U
#define T8132_AIC_LINE_MTP               1093U
#define T8132_GSIV_MTP_DART              982U
#define T8132_AIC_LINE_MTP_DART          1091U
#define T8132_GSIV_USB0                  983U
#define T8132_AIC_LINE_USB0              1279U
#define T8132_GSIV_USB1                  984U
#define T8132_AIC_LINE_USB1              1341U
#define T8132_GSIV_USB2                  985U
#define T8132_AIC_LINE_USB2              1403U
#define T8132_GSIV_USB3                  986U
#define T8132_AIC_LINE_USB3              1465U

#endif /* T8132_TOPOLOGY_H_ */
