/** @file
  J804 (T8152 / Apple M6) SMC GPIO / Transport Hub SSDT (ACPI\NTAS0052).

  T8152 iop,ascwrap-v8 3-window layout, strictly polled (no IRQ):
    0: ASC control/wrapper  0x30C600000..0x30C673FFF (0x74000)
    1: SMC SRAM             0x30DE00000..0x30DF1FFFF (0x120000)
    2: Post-office mailbox  0x30C710000..0x30C713FFF (0x4000; driver adds +0x80)

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#define APPLE_SMCG_OEM_ID        "AURORA"
#define APPLE_SMCG_OEM_TABLE_ID  "J804SMCG"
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
