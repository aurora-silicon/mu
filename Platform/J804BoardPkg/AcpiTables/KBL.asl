/** @file
  J804 (T8152 / Apple M6) Keyboard Backlight SSDT (ACPI\NTAS0051).

    0: fpwm0 register block  0x331040000..0x331043FFF (0x4000)
    1: PMGR PS_FPWM0         0x300700C40..0x300700C43 (0x4, exact 4-byte slot)

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#define APPLE_KBL_OEM_ID        "AURORA"
#define APPLE_KBL_OEM_TABLE_ID  "J804KBL0"
#define APPLE_KBL_STATIC_STA    1
#define APPLE_KBL_PWM_BASE      0x0000000331040000
#define APPLE_KBL_PWM_LIMIT     0x0000000331043FFF
#define APPLE_KBL_PMGR0_BASE    0x0000000300700C40
#define APPLE_KBL_PMGR0_LIMIT   0x0000000300700C43

#include <Acpi/AppleKblSsdt.asi>
