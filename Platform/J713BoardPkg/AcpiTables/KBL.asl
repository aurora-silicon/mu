/** @file
  J713 (Mac16,12 / T8132 / M4) internal keyboard backlight (FPWM1).

    0: /arm-io/fpwm1        0x3AD044000 + 0x4000
    1: PMGR leaf ps_fpwm1   0x380700278 + 0x4

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

#define APPLE_KBL_OEM_TABLE_ID  "J713KBL"
#define APPLE_KBL_PWM_BASE      0x00000003AD044000
#define APPLE_KBL_PWM_LIMIT     0x00000003AD047FFF
#define APPLE_KBL_PMGR0_BASE    0x0000000380700278
#define APPLE_KBL_PMGR0_LIMIT   0x000000038070027B

#include <Acpi/AppleKblSsdt.asi>
