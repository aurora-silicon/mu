/** @file
  J613 SMC GPIO controller (NTAS0052).

  Addresses from live macOS 27.3 J613 ADT:
    /arm-io/smc              0x2EC400000/+0x6C000 (mailbox at +0x8000 -> 0x2EC408000)
    /arm-io/smc/iop-smc-nub  SRAM 0x2EDE00000/+0x100000
    AFE/STM reset pins: 8 (gP08) / 24 (gP18)

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#define APPLE_SMCG_ASC_BASE       0x00000002EC400000
#define APPLE_SMCG_ASC_LIMIT      0x00000002EC40BFFF
#define APPLE_SMCG_MAILBOX_BASE   0x00000002EC408000
#define APPLE_SMCG_SRAM_BASE      0x00000002EDE00000
#define APPLE_SMCG_SRAM_LIMIT     0x00000002EDEFFFFF
#define APPLE_SMCG_PIN_AFE_RESET  8
#define APPLE_SMCG_PIN_STM_RESET  24

#include <Acpi/AppleSmcgSsdt.asi>
