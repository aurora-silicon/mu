/** @file
  J873 (Mac mini, M6 / T8152) SMC GPIO / Transport Hub SSDT (ACPI\NTAS0052).

  T8152 iop,ascwrap-v8 3-window layout, strictly polled (no IRQ), matching live
  J873 ADT and J804BoardPkg/AcpiTables/SMCG.asl.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#define APPLE_SMCG_OEM_ID        "AURORA"
#define APPLE_SMCG_OEM_TABLE_ID  "J873SMCG"
#define APPLE_SMCG_CCA           One
#define APPLE_SMCG_STATIC_STA    1
#define APPLE_SMCG_ASC_BASE      0x000000030C600000
#define APPLE_SMCG_ASC_LIMIT     0x000000030C673FFF
#define APPLE_SMCG_ASC_SIZE      0x0000000000074000
#define APPLE_SMCG_SRAM_BASE     0x000000030DE00000
#define APPLE_SMCG_SRAM_LIMIT    0x000000030DF1FFFF
#define APPLE_SMCG_SRAM_SIZE     0x0000000000120000
#define APPLE_SMCG_MBOX_BASE     0x000000030C710000
#define APPLE_SMCG_MBOX_LIMIT    0x000000030C713FFF
#define APPLE_SMCG_MBOX_SIZE     0x0000000000004000
#define APPLE_SMCG_DSD_NONE      1

#include <Acpi/AppleSmcgSsdt.asi>
