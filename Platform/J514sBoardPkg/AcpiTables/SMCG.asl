/** @file
  J514s SMC GPIO controller (NTAS0052).

  Addresses from live macOS 27.3 J514s ADT and t6030.dtsi:
    /arm-io/smc              0x36C400000/+0x6C000 (mailbox at +0x8000 -> 0x36C408000)
    /arm-io/smc/iop-smc-nub  SRAM 0x36DE00000/+0x100000

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#define APPLE_SMCG_ASC_BASE         0x000000036C400000
#define APPLE_SMCG_ASC_LIMIT        0x000000036C40BFFF
#define APPLE_SMCG_MAILBOX_BASE     0x000000036C408000
#define APPLE_SMCG_SRAM_BASE        0x000000036DE00000
#define APPLE_SMCG_SRAM_LIMIT       0x000000036DEFFFFF
#define APPLE_SMCG_GPIO_KEY_FORMAT  "gp%02x"
#define APPLE_SMCG_PIN_AFE_RESET    25
#define APPLE_SMCG_PIN_STM_RESET    26

#include <Acpi/AppleSmcgSsdt.asi>
