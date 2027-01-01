/** @file
  T8152 (Apple M6) PEI memory initialization wrapper.

  Keeps T8152's 8 MiB MTP carveout size and verified pairwise-disjoint T8152
  MMIO map while delegating shared PEI memory initialization (including
  /chosen/carveout-memory-map reservation via ReserveAdtCarveouts) to
  AppleMemoryInitPeiCommon.c.inc.

  Copyright (c) 2026 Aurora Silicon.
  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

// 12 T8152 core MMIO ranges + DRAM + framebuffer + terminator = 15 descriptors.
#define MAX_VIRTUAL_MEMORY_MAP_DESCRIPTORS  28
#define APPLE_MEMINIT_SOC_NAME              "T8152"

// T8152 laptop MTP SCM-over-RTKit carveout: 8 MiB at PcdAppleMtpStagingBase
// (TX ring, RX ring, wake ring, and 1 MiB staging/telemetry window; matches
// Platform/J804BoardPkg/AcpiTables/MTP.asl).
#define APPLE_MEMINIT_MTP_SIZE  0x800000ULL

#define APPLE_MEMINIT_MAP_MMIO_RANGES() \
  do { \
    /* Unconditional T8152 MMIO map (pairwise-disjoint, verified against J804/J873 ADT). */ \
    MAP_DEVICE_RANGE (0x300700000ULL, 0xD0000);   /* pmgr-child reg[0] */ \
    MAP_DEVICE_RANGE (0x301000000ULL, 0x1cc000);  /* AIC3 */ \
    MAP_DEVICE_RANGE (0x308128000ULL, 0x8000);    /* DockChannel */ \
    MAP_DEVICE_RANGE (0x308280000ULL, 0x80000);   /* pmgr-child reg[1] (NUB, incl. WD1 at 0x3082b0000) */ \
    MAP_DEVICE_RANGE (0x308900000ULL, 0x110000);  /* nub-spmi-a0 + nub-spmi-a1 */ \
    MAP_DEVICE_RANGE (0x314700000ULL, 0x20000);   /* mtp ASCWrap-v8 post-office */ \
    MAP_DEVICE_RANGE (0x316000000ULL, 0x30000);   /* ans ASCWrap-v8 post-office */ \
    MAP_DEVICE_RANGE (0x321600000ULL, 0x74000);   /* ans ASC wrapper */ \
    MAP_DEVICE_RANGE (0x325C50000ULL, 0xC000);    /* sart-ans v4 */ \
    MAP_DEVICE_RANGE (0x325CC0000ULL, 0x60000);   /* ans NVMe + NVMMU */ \
    MAP_DEVICE_RANGE (0x331200000ULL, 0x4000);    /* uart0 / carrier vUART */ \
    MAP_DEVICE_RANGE (0x408000000ULL, 0xC000000); /* ATC1 + ATC3 USB-C/USB4 blocks */ \
  } while (FALSE)

#include <Library/AppleMemoryInitPeiCommon.c.inc>
