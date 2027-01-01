/** @file
  T6050 / J714s (M5 Pro 14-inch) topology and native AIC3 geometry.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#ifndef T6050_TOPOLOGY_H_
#define T6050_TOPOLOGY_H_

//
// Die-sized maximum: 18 cores in 3 clusters of 6 (2 M-core clusters + 1 P-core cluster).
// Binned SKUs (such as J714s 15-core with gaps at slots 5, 11, 17) are trimmed at runtime
// by NtasiMadtTrim() using the live ADT /cpus population.
//
#define T6050_DIE_CPU_COUNT             18
#define T6050_CLUSTER_COUNT              3
#define T6050_CORES_PER_CLUSTER          6
#define T6050_BOOT_CPU_UID               0

// ACPI 6.5 Table 5.36: lower Processor Power Efficiency Class = more efficient.
#define T6050_M_EFFICIENCY_CLASS         0
#define T6050_P_EFFICIENCY_CLASS         1

// Architected timer GSIVs matching T6050FamilyPkg.dsc.inc and aura hv_platform.c.
#define T6050_GTDT_SECURE_EL1_GSIV      19
#define T6050_GTDT_NONSECURE_EL1_GSIV   17
#define T6050_GTDT_VIRTUAL_EL1_GSIV     18
#define T6050_GTDT_NONSECURE_EL2_GSIV   26
#define T6050_GTDT_VIRTUAL_EL2_GSIV     28

// Native AIC3 geometry (verified from live J714s ADT).
#define T6050_AIC3_CHIP_ID              0x6050U
#define T6050_J714S_BOARD_ID            0x08U

#define T6050_AIC3_CONTROLLER_BASE      0x0000000280400000ULL
#define T6050_AIC3_CONTROLLER_SIZE      0x00000000001CC000ULL
#define T6050_AIC3_EVENT_OFFSET         0x00040000U
#define T6050_AIC3_EVENT_BASE           0x0000000280440000ULL
#define T6050_AIC3_EVENT_SIZE           0x0000000000004000ULL

#define T6050_AIC3_NR_IRQ               3104U
#define T6050_AIC3_MAX_IRQ              4096U
#define T6050_AIC3_NR_DIE               1U
#define T6050_AIC3_MAX_DIE              4U
#define T6050_AIC3_M1N1_SWIRQ_BASE      3056U
#define T6050_AIC3_M1N1_SWIRQ_LIMIT     3104U

#define T6050_J714S_GSIV_ANS            996U
#define T6050_J714S_AIC_LINE_ANS        2338U
#define T6050_J714S_GSIV_USB0           997U
#define T6050_J714S_AIC_LINE_USB0       1419U
#define T6050_J714S_GSIV_USB1           998U
#define T6050_J714S_AIC_LINE_USB1       1451U
#define T6050_J714S_GSIV_USB2           999U
#define T6050_J714S_AIC_LINE_USB2       1483U

// Synthetic GICv2m MSI frame emulated by Aura (hv_vgic.c) for T6050 PCIe
// MSI delivery under FEAT_NV2 GICv3. Live J714s 27.2 ADT walk confirms
// [205..255] has zero AIC3 hardware lines (stockholm-spmi 224..230 belong to
// aop-spmi0, not aic); 208..239 is 16-aligned, strictly < 256 (PORT_MSIMAP),
// disjoint from SDXC _PRT 148..151 and TBT1 _PRT 162..165, and maps 1:1 onto
// all 32 hardware MSI vectors per T6050 PCIe domain (apcie0/apciec0..2).
#define T6050_GIC_V2M_BASE              0x00000000FFFFF000ULL
#define T6050_GIC_V2M_SPI_BASE          208U
#define T6050_GIC_V2M_SPI_COUNT         32U

#endif // T6050_TOPOLOGY_H_
