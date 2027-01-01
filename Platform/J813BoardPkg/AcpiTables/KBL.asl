/** @file
  J813 (Mac17,3 / T8142 / M5) internal keyboard backlight (FPWM0) ACPI device.

    0: fpwm0 register block    0x3A5040000 + 0x4000
    1: PMGR exact PS_FPWM0     0x380700330 + 0x0004

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

#ifndef J81X_KBL_OEM_TABLE_ID
#define J81X_KBL_OEM_TABLE_ID  "J813KBL"
#endif

#define APPLE_KBL_OEM_TABLE_ID  J81X_KBL_OEM_TABLE_ID
#define APPLE_KBL_PWM_BASE      0x00000003A5040000
#define APPLE_KBL_PWM_LIMIT     0x00000003A5043FFF
#define APPLE_KBL_PMGR0_BASE    0x0000000380700330
#define APPLE_KBL_PMGR0_LIMIT   0x0000000380700333

#include <Acpi/AppleKblSsdt.asi>
