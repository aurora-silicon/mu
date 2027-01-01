/** @file
  J714s (Mac17,9 / T6050 / M5 Pro) internal keyboard backlight (FPWM0).

    0: /arm-io/pwm0         0x505040000 + 0x4000
    1: PMGR leaf FPWM0      0x2809002A8 + 0x4

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

#define APPLE_KBL_OEM_TABLE_ID  "J714sKBL"
#define APPLE_KBL_PWM_BASE      0x0000000505040000
#define APPLE_KBL_PWM_LIMIT     0x0000000505043FFF
#define APPLE_KBL_PMGR0_BASE    0x00000002809002A8
#define APPLE_KBL_PMGR0_LIMIT   0x00000002809002AB

#include <Acpi/AppleKblSsdt.asi>
