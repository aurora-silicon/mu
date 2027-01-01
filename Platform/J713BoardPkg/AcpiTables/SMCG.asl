/** @file
  J713 (Mac16,12 / T8132) SMC GPIO controller (NTAS0052).

  Addresses from live J713 ADT and t8132.dtsi:
    /arm-io/smc  ASC + mailbox 0x38C600000/+0xC000
                 SRAM          0x38DE00000/+0x100000

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

#define APPLE_SMCG_ASC_BASE     0x000000038C600000
#define APPLE_SMCG_ASC_LIMIT    0x000000038C60BFFF
#define APPLE_SMCG_SRAM_BASE    0x000000038DE00000
#define APPLE_SMCG_SRAM_LIMIT   0x000000038DEFFFFF
#define APPLE_SMCG_DSD_MINIMAL  1

#include <Acpi/AppleSmcgSsdt.asi>
