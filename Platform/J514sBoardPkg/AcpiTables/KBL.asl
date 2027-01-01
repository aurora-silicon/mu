/** @file
  J514s (MacBook Pro 14" M3 Pro / T6030) internal keyboard backlight (FPWM0).

    0: /arm-io/pwm0         0x289040000 + 0x4000
    1: PMGR leaf ps_fpwm0   0x3507001D8 + 0x4
    2: PMGR parent ps_sio   0x3507001B8 + 0x4

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

#define APPLE_KBL_OEM_TABLE_ID  "J514KBL"
#define APPLE_KBL_PWM_BASE      0x0000000289040000
#define APPLE_KBL_PWM_LIMIT     0x0000000289043FFF
#define APPLE_KBL_PMGR0_BASE    0x00000003507001D8
#define APPLE_KBL_PMGR0_LIMIT   0x00000003507001DB
#define APPLE_KBL_PMGR1_BASE    0x00000003507001B8
#define APPLE_KBL_PMGR1_LIMIT   0x00000003507001BB

#include <Acpi/AppleKblSsdt.asi>
