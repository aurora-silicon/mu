/** @file
  J414s internal keyboard backlight (FPWM0) ACPI device (NTAS0051).

  Windows consumes two memory windows:
    0: fpwm0 register block, 0x39B030000 + 0x4000
    1: pmgr_east power-state words, 0x290280000 + 0x1EC (ps_sio +0x1C0, ps_fpwm0 +0x1E8)

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

#define APPLE_KBL_OEM_TABLE_ID     "J414KBL"
#define APPLE_KBL_PWM_BASE         0x000000039B030000
#define APPLE_KBL_PWM_LIMIT        0x000000039B033FFF
#define APPLE_KBL_PMGR0_BASE       0x0000000290280000
#define APPLE_KBL_PMGR0_LIMIT      0x00000002902801EB
#define APPLE_KBL_PMGR0_SIZE       0x00000000000001EC
#define APPLE_KBL_PS_SIO_OFFSET    0x1C0
#define APPLE_KBL_PS_FPWM0_OFFSET  0x1E8

#include <Acpi/AppleKblSsdt.asi>
