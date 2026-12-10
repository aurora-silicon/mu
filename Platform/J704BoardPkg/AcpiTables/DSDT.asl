// J704 (MacBook Pro 14-inch, M5) ACPI table (canonical source: J813BoardPkg/AcpiTables/DSDT.asl).
// Copyright (c) 2026 Aurora Silicon
// SPDX-License-Identifier: BSD-2-Clause-Patent
//
// XHC1 is usb-drd3, the third Type-C port: ADT /arm-io/usb-drd3 reg[0] is
// 0x41A280000 + 0x11800 and interrupts[0] is 1700. This needs an Aura that
// aliases GSIV 974 to AIC line 1700 on T8142.
//
#define T8142_DSDT_OEM_TABLE_ID  "J704"
#define T8142_XHC1_ENABLE        X3EN
#define T8142_XHC1_BASE          0x41A280000
#define T8142_XHC1_LIMIT         0x41A2917FF
#define T8142_XHC1_GSIV          974
#include "../../J813BoardPkg/AcpiTables/DSDT.asl"
