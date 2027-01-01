/** @file
  J313 (MacBook Air M1 / T8103) SMC GPIO controller (NTAS0052).

  Addresses from t8103.dtsi and live J313 ADT (strictly polled, no IRQ):
    /arm-io/smc               0x23E400000/+0xC000 (ASC + mailbox +0x8000)
    /arm-io/smc/iop-smc-nub   0x23FE00000/+0x100000 (SRAM)

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#define APPLE_SMCG_ASC_BASE      0x000000023E400000
#define APPLE_SMCG_ASC_LIMIT     0x000000023E40BFFF
#define APPLE_SMCG_MAILBOX_BASE  0x000000023E408000
#define APPLE_SMCG_SRAM_BASE     0x000000023FE00000
#define APPLE_SMCG_SRAM_LIMIT    0x000000023FEFFFFF

#include <Acpi/AppleSmcgSsdt.asi>
