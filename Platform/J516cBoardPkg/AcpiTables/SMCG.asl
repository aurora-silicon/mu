/** @file
  J516c SMC GPIO controller (NTAS0052).

  Addresses from live macOS 27.2 J516c ADT (arm-io +0x200000000):
    /arm-io/smc              0x2A4400000/+0x6C000 (mailbox at +0x8000 -> 0x2A4408000)
    /arm-io/smc/iop-smc-nub  SRAM 0x2A5E00000/+0x100000

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

#define APPLE_SMCG_ASC_BASE         0x00000002A4400000
#define APPLE_SMCG_ASC_LIMIT        0x00000002A440BFFF
#define APPLE_SMCG_MAILBOX_BASE     0x00000002A4408000
#define APPLE_SMCG_SRAM_BASE        0x00000002A5E00000
#define APPLE_SMCG_SRAM_LIMIT       0x00000002A5EFFFFF
#define APPLE_SMCG_GPIO_KEY_FORMAT  "gp%02x"
#define APPLE_SMCG_PIN_AFE_RESET    25
#define APPLE_SMCG_PIN_STM_RESET    26

#include <Acpi/AppleSmcgSsdt.asi>
