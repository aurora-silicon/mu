/** @file
  J316s (MacBook Pro 16" M1 Pro / T6000) internal keyboard backlight (FPWM0).

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

#define APPLE_KBL_OEM_TABLE_ID  "J316KBL"
#define APPLE_KBL_PWM_BASE      0x000000039B030000
#define APPLE_KBL_PWM_LIMIT     0x000000039B033FFF
#define APPLE_KBL_PMGR0_BASE    0x000000028E580190
#define APPLE_KBL_PMGR0_LIMIT   0x000000028E580193
#define APPLE_KBL_PMGR1_BASE    0x000000028E580180
#define APPLE_KBL_PMGR1_LIMIT   0x000000028E580183

#include <Acpi/AppleKblSsdt.asi>
