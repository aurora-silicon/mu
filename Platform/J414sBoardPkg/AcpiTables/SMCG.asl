/** @file
  J414s SMC GPIO controller (NTAS0052).

  Addresses from t602x-die0.dtsi (strictly polled, no IRQ):
    /arm-io/smc              0x2A2400000/+0xC000 (ASC + mailbox +0x8000)
    /arm-io/smc/iop-smc-nub  0x2A3E00000/+0x100000 (SRAM)
    AFE/STM reset pins: 25 (gP19) / 26 (gP1a)

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

#define APPLE_SMCG_ASC_BASE       0x00000002A2400000
#define APPLE_SMCG_ASC_LIMIT      0x00000002A240BFFF
#define APPLE_SMCG_MAILBOX_BASE   0x00000002A2408000
#define APPLE_SMCG_SRAM_BASE      0x00000002A3E00000
#define APPLE_SMCG_SRAM_LIMIT     0x00000002A3EFFFFF
#define APPLE_SMCG_PIN_AFE_RESET  25
#define APPLE_SMCG_PIN_STM_RESET  26

#include <Acpi/AppleSmcgSsdt.asi>
