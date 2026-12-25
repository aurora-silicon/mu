/** @file
  T6040 / T6041 (Apple M4 Pro / M4 Max) topology and native AIC3 geometry.

  Verified against live macOS 26.6.2 J616s (Mac16,7) and J616c (Mac16,5) ADTs,
  aura/docs/j616s-bringup.md, and m4-canonical-contract.md.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#ifndef T6040_TOPOLOGY_H_
#define T6040_TOPOLOGY_H_

//
// Die-sized maximum: 16 cores in 3 clusters (4E + 6P + 6P).
// Binned SKUs (such as 14-core J616s/J616c with slots 9 and 15 absent) are
// trimmed at runtime by NtasiMadtTrim() and AppleAcpiPatchCpuSsdtMask().
//
#define T6040_CPU_COUNT                  16
#define T6040_DIE_CPU_COUNT              16
#define T6040_CLUSTER_COUNT              3

#define T6040_CLUSTER0_CORE_COUNT        4   // E-cores (UIDs 0..3)
#define T6040_CLUSTER0_UID_BASE          0
#define T6040_CLUSTER1_CORE_COUNT        6   // P0-cores (UIDs 4..9)
#define T6040_CLUSTER1_UID_BASE          4
#define T6040_CLUSTER2_CORE_COUNT        6   // P1-cores (UIDs 10..15)
#define T6040_CLUSTER2_UID_BASE          10

// Live J616s Aura bring-up confirmed CPU 4 (cluster 1 P-core 0) is the boot CPU.
#define T6040_BOOT_CPU_UID               4

// ACPI 6.5 Table 5.36: lower Processor Power Efficiency Class = more efficient.
#define T6040_E_EFFICIENCY_CLASS         0
#define T6040_P_EFFICIENCY_CLASS         1

// Architected timer GSIVs matching T6040FamilyPkg.dsc.inc and Aura.
#define T6040_GTDT_SECURE_EL1_GSIV       19
#define T6040_GTDT_NONSECURE_EL1_GSIV    17
#define T6040_GTDT_VIRTUAL_EL1_GSIV      18
#define T6040_GTDT_NONSECURE_EL2_GSIV    26

// Native AIC3 geometry (verified from live J616s / J616c ADTs).
#define T6040_AIC3_CHIP_ID               0x6040U
#define T6040_J616S_BOARD_ID             0x06U

#define T6040_AIC3_CONTROLLER_BASE       0x0000000502400000ULL
#define T6040_AIC3_CONTROLLER_SIZE       0x0000000000184000ULL
#define T6040_AIC3_EVENT_OFFSET          0x00040000U
#define T6040_AIC3_EVENT_BASE            0x0000000502440000ULL
#define T6040_AIC3_EVENT_SIZE            0x0000000000004000ULL

#define T6040_AIC3_NR_IRQ                2688U
#define T6040_AIC3_MAX_IRQ               4096U
#define T6040_AIC3_NR_DIE                1U
#define T6040_AIC3_MAX_DIE               2U
#define T6040_AIC3_M1N1_SWIRQ_BASE       2640U
#define T6040_AIC3_M1N1_SWIRQ_LIMIT      2688U

// Canonical AIC3 ALI2 aliases (27 entries, matching CSRT.aslc & Aura).
#define T6040_GSIV_ANS                   995U
#define T6040_AIC_LINE_ANS               2583U
#define T6040_GSIV_USB0                  994U
#define T6040_AIC_LINE_USB0              1619U
#define T6040_GSIV_USB1                  993U
#define T6040_AIC_LINE_USB1              1651U
#define T6040_GSIV_USB2                  992U
#define T6040_AIC_LINE_USB2              1683U
#define T6040_GSIV_ANE                   978U
#define T6040_AIC_LINE_ANE               1054U
#define T6040_GSIV_ANE_DART              977U
#define T6040_AIC_LINE_ANE_DART          1055U

#endif /* T6040_TOPOLOGY_H_ */
