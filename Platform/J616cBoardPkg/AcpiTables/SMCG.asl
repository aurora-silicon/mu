/** @file
  J616c (Mac16,5 / T6041) SMC GPIO controller (NTAS0052).

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

#define APPLE_SMCG_ASC_BASE     0x000000050C600000
#define APPLE_SMCG_ASC_LIMIT    0x000000050C60BFFF
#define APPLE_SMCG_SRAM_BASE    0x000000050DE70000
#define APPLE_SMCG_SRAM_LIMIT   0x000000050DF6FFFF
#define APPLE_SMCG_DSD_MINIMAL  1

#include <Acpi/AppleSmcgSsdt.asi>
