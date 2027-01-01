/** @file
  J516c (MacBook Pro 16" M3 Max / T6031) internal keyboard backlight (FPWM0).

    0: /arm-io/pwm0         0x391040000 + 0x4000
    1: PMGR leaf ps_fpwm0   0x292280218 + 0x4
    2: PMGR parent ps_sio   0x2922801F8 + 0x4

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

#define APPLE_KBL_OEM_TABLE_ID  "J516KBL"
#define APPLE_KBL_PWM_BASE      0x0000000391040000
#define APPLE_KBL_PWM_LIMIT     0x0000000391043FFF
#define APPLE_KBL_PMGR0_BASE    0x0000000292280218
#define APPLE_KBL_PMGR0_LIMIT   0x000000029228021B
#define APPLE_KBL_PMGR1_BASE    0x00000002922801F8
#define APPLE_KBL_PMGR1_LIMIT   0x00000002922801FB

#include <Acpi/AppleKblSsdt.asi>
