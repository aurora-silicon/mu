/** @file
  J714s (Mac17,9 / T6050) SMC GPIO controller (NTAS0052).

  Addresses from live J714s ADT:
    /arm-io/smc               reg[0] 0x28c600000/+0x88000 (ASC + mailbox at +0x8000)
    /arm-io/smc/iop-smc-nub   region-base 0x28de00000 region-size 0x140000
    AFE/STM reset pins: 28 (gP1c) / 29 (gP1d)

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

#define APPLE_SMCG_ASC_BASE       0x000000028C600000
#define APPLE_SMCG_ASC_LIMIT      0x000000028C60BFFF
#define APPLE_SMCG_SRAM_BASE      0x000000028DE00000
#define APPLE_SMCG_SRAM_LIMIT     0x000000028DF3FFFF
#define APPLE_SMCG_SRAM_SIZE      0x0000000000140000
#define APPLE_SMCG_DSD_MINIMAL    1
#define APPLE_SMCG_PIN_AFE_RESET  28
#define APPLE_SMCG_PIN_STM_RESET  29

#include <Acpi/AppleSmcgSsdt.asi>
