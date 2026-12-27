/** @file
  Shared Apple Silicon ACPI 6.4 Fixed ACPI Description Table (FADT).

  Board and family packages include this header from their AcpiTables/FADT.aslc,
  optionally overriding APPLE_FADT_PM_PROFILE, APPLE_FADT_FLAGS,
  APPLE_FADT_MINOR_REVISION, and APPLE_FADT_SLEEP_GAS before inclusion.

  Copyright (c) 2025 AppleWOA authors.
  Copyright (c) 2026 Aurora Silicon.
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#ifndef APPLE_FADT_TABLE_H_
#define APPLE_FADT_TABLE_H_

#include <Library/AcpiLib.h>
#include <IndustryStandard/Acpi64.h>
#include <Acpi/AcpiHeader.h>

#ifndef APPLE_FADT_PM_PROFILE
#define APPLE_FADT_PM_PROFILE  EFI_ACPI_6_4_PM_PROFILE_MOBILE
#endif

#ifndef APPLE_FADT_FLAGS
#define APPLE_FADT_FLAGS  (EFI_ACPI_6_4_HW_REDUCED_ACPI | EFI_ACPI_6_4_LOW_POWER_S0_IDLE_CAPABLE | EFI_ACPI_6_3_PWR_BUTTON)
#endif

#ifndef APPLE_FADT_MINOR_REVISION
#define APPLE_FADT_MINOR_REVISION  EFI_ACPI_6_4_FIXED_ACPI_DESCRIPTION_TABLE_REVISION
#endif

#ifndef APPLE_FADT_SLEEP_GAS
#define APPLE_FADT_SLEEP_GAS  ARM_GASN (0)
#endif

EFI_ACPI_6_4_FIXED_ACPI_DESCRIPTION_TABLE  Fadt = {
  __ACPI_HEADER (
    EFI_ACPI_6_4_FIXED_ACPI_DESCRIPTION_TABLE_SIGNATURE,
    EFI_ACPI_6_4_FIXED_ACPI_DESCRIPTION_TABLE,
    EFI_ACPI_6_4_FIXED_ACPI_DESCRIPTION_TABLE_REVISION
    ),
  0,                         // FIRMWARE_CTRL
  0,                         // DSDT
  EFI_ACPI_RESERVED_BYTE,    // Reserved0
  APPLE_FADT_PM_PROFILE,     // Preferred_PM_Profile
  0,                         // SCI_INT
  0,                         // SMI_CMD
  0,                         // ACPI_ENABLE
  0,                         // ACPI_DISABLE
  0,                         // S4BIOS_REQ
  0,                         // PSTATE_CNT
  0,                         // PM1a_EVT_BLK
  0,                         // PM1b_EVT_BLK
  0,                         // PM1a_CNT_BLK
  0,                         // PM1b_CNT_BLK
  0,                         // PM2_CNT_BLK
  0,                         // PM_TMR_BLK
  0,                         // GPE0_BLK
  0,                         // GPE1_BLK
  0,                         // PM1_EVT_LEN
  0,                         // PM1_CNT_LEN
  0,                         // PM2_CNT_LEN
  0,                         // PM_TMR_LEN
  0,                         // GPE0_BLK_LEN
  0,                         // GPE1_BLK_LEN
  0,                         // GPE1_BASE
  0,                         // CST_CNT
  0,                         // P_LVL2_LAT
  0,                         // P_LVL3_LAT
  0,                         // FLUSH_SIZE
  0,                         // FLUSH_STRIDE
  0,                         // DUTY_OFFSET
  0,                         // DUTY_WIDTH
  0,                         // DAY_ALRM
  0,                         // MON_ALRM
  0,                         // CENTURY
  0,                         // IAPC_BOOT_ARCH
  0,                         // Reserved1
  APPLE_FADT_FLAGS,          // Flags
  NULL_GAS,                  // RESET_REG
  0,                         // RESET_VALUE
  EFI_ACPI_6_4_ARM_PSCI_COMPLIANT,
  APPLE_FADT_MINOR_REVISION, // MinorVersion
  0,                         // X_FIRMWARE_CTRL
  0,                         // X_DSDT
  NULL_GAS,                  // X_PM1a_EVT_BLK
  NULL_GAS,                  // X_PM1b_EVT_BLK
  NULL_GAS,                  // X_PM1a_CNT_BLK
  NULL_GAS,                  // X_PM1b_CNT_BLK
  NULL_GAS,                  // X_PM2_CNT_BLK
  NULL_GAS,                  // X_PM_TMR_BLK
  NULL_GAS,                  // X_GPE0_BLK
  NULL_GAS,                  // X_GPE1_BLK
  APPLE_FADT_SLEEP_GAS,      // SLEEP_CONTROL_REG
  APPLE_FADT_SLEEP_GAS,      // SLEEP_STATUS_REG
  0                          // HypervisorVendorIdentity
};

VOID *CONST  ReferenceAcpiTable = &Fadt;

#endif /* APPLE_FADT_TABLE_H_ */
