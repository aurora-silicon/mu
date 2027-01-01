/** @file
  J316s (MacBook Pro 16" M1 Pro / T6000) SMC GPIO controller (NTAS0052).

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#define APPLE_SMCG_ASC_BASE      0x0000000290400000
#define APPLE_SMCG_ASC_LIMIT     0x000000029040BFFF
#define APPLE_SMCG_MAILBOX_BASE  0x0000000290408000
#define APPLE_SMCG_SRAM_BASE     0x0000000291E00000
#define APPLE_SMCG_SRAM_LIMIT    0x0000000291EFFFFF

#include <Acpi/AppleSmcgSsdt.asi>
