/** @file
  J813 (Mac17,3 / T8142 / M5) SMC GPIO controller (NTAS0052).

  Addresses from live J813 ADT (strictly polled, no IRQ):
    /arm-io/smc              0x38C600000/+0xC000 (ASC + mailbox +0x8000)
    /arm-io/smc/iop-smc-nub  0x38DE00000/+0x120000 (SRAM)
    AFE/STM reset pins: 28 (gP1c) / 29 (gP1d)

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

#define APPLE_SMCG_ASC_BASE       0x000000038C600000
#define APPLE_SMCG_ASC_LIMIT      0x000000038C60BFFF
#define APPLE_SMCG_MAILBOX_BASE   0x000000038C608000
#define APPLE_SMCG_SRAM_BASE      0x000000038DE00000
#define APPLE_SMCG_SRAM_LIMIT     0x000000038DF1FFFF
#define APPLE_SMCG_SRAM_SIZE      0x0000000000120000
#define APPLE_SMCG_PIN_AFE_RESET  28
#define APPLE_SMCG_PIN_STM_RESET  29

#include <Acpi/AppleSmcgSsdt.asi>
