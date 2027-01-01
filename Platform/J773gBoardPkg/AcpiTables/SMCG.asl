/** @file
  J773g (Mac16,10 / T8132) SMC GPIO controller (NTAS0052).

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

#define APPLE_SMCG_ASC_BASE     0x000000038C600000
#define APPLE_SMCG_ASC_LIMIT    0x000000038C60BFFF
#define APPLE_SMCG_SRAM_BASE    0x000000038DE00000
#define APPLE_SMCG_SRAM_LIMIT   0x000000038DEFFFFF
#define APPLE_SMCG_DSD_MINIMAL  1

#include <Acpi/AppleSmcgSsdt.asi>
