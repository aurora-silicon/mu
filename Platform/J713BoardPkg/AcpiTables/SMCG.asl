/** @file
  J713 (Mac16,12 / T8132) SMC GPIO controller (NTAS0052).

  Addresses from live J713 ADT and t8132.dtsi:
    /arm-io/smc  ASC + mailbox 0x38C600000/+0xC000
                 SRAM          0x38DE00000/+0x100000
    /arm-io/dockchannel-mtp/mtp-transport/multi-touch
                 function-afe-reset pKW4('gP1c', 0x10000) -> pin 28
    /arm-io/dockchannel-mtp/mtp-transport/stm
                 function-stm-reset pKW4('gP1d', 0x10000) -> pin 29

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

#define APPLE_SMCG_ASC_BASE       0x000000038C600000
#define APPLE_SMCG_ASC_LIMIT      0x000000038C60BFFF
#define APPLE_SMCG_MAILBOX_BASE   0x000000038C608000
#define APPLE_SMCG_SRAM_BASE      0x000000038DE00000
#define APPLE_SMCG_SRAM_LIMIT     0x000000038DEFFFFF
#define APPLE_SMCG_PIN_AFE_RESET  28
#define APPLE_SMCG_PIN_STM_RESET  29

#include <Acpi/AppleSmcgSsdt.asi>
