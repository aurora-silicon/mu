/** @file
  Differentiated System Description Table for J616c (MacBook Pro 16-inch,
  M4 Max, Mac16,5 / T6041).

  Note:
    * Processor containers (\_SB.DIE0.CL00..CL02.C000..C015) and \_SB.PLPI are
      emitted by T6040FamilyPkg/AcpiTables/Cpus.asl; do not duplicate them here.
    * PCI0 / MCFG are gated by \_SB.PCEN (PcdApplePcieHandoffAcpiPolicy).

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#include <IndustryStandard/Acpi65.h>
#include <Acpi/AppleDsdtCommon.asi>

#ifndef J616X_DSDT_OEM_TABLE_ID
#define J616X_DSDT_OEM_TABLE_ID  "J616c"
#endif
#ifndef J616X_DSDT_OEM_REVISION
#define J616X_DSDT_OEM_REVISION  0x6041
#endif

DefinitionBlock ("DSDT.aml", "DSDT", 0x02, "Apple", J616X_DSDT_OEM_TABLE_ID, J616X_DSDT_OEM_REVISION)
{
    Scope (\_SB)
    {
        Name (AUSD, Zero)
        Name (X0EN, Zero)
        Name (X1EN, Zero)
        Name (X2EN, Zero)
        Name (PCEN, Zero)

        APPLE_DSDT_PWRB_DEVICE (Zero)

        // PCI0 -- /arm-io/apcie0 (ECAM 0x1CB0000000, MMIO32 0xB80000000, MMIO64 0xBC0000000)
        APPLE_DSDT_PCI0_FIXED_DEVICE (
            0, 4, 5,
            0x80000000, 0xBFFFFFFF, 0xB00000000, 0x40000000,
            0x0000000BC0000000, 0x0000000BDFFFFFFF, 0, 0x20000000,
            If (PCEN) { Return (0x0F) } Return (Zero)
            )

        // XHC0..XHC2 -- /arm-io/usb-drd0..2 (GSIV 994/993/992).
        APPLE_DSDT_XHC_GATED_DEVICE (XHC0, Zero, 0x0000000382280000, 0x00000003822917FF, 0x0000000000011800, 994, X0EN)
        APPLE_DSDT_XHC_GATED_DEVICE (XHC1, One,  0x000000038A280000, 0x000000038A2917FF, 0x0000000000011800, 993, X1EN)
        APPLE_DSDT_XHC_GATED_DEVICE (XHC2, 2,    0x0000000392280000, 0x00000003922917FF, 0x0000000000011800, 992, X2EN)

        // COM0 -- /arm-io/uart0 (0x429200000+0x1000, polled vUART under Aura HV).
        APPLE_DSDT_COM0_DEVICE (0x0000000429200000, 0x0000000429200FFF, 0x0000000000001000)
    }
}
