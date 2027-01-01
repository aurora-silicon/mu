/** @file
  Differentiated System Description Table for J773g (Mac mini M4, Mac16,10 / T8132).

  Desktop board: no MTP/KBL/BAT0/LID0; exposes all four USB-DRD controllers
  (XHC0..XHC3, gated by AUSD and X0EN..X3EN) and PCEN-gated PCI0.
  Processor containers and \_SB.PLPI come from T8132FamilyPkg/AcpiTables/Cpus.asl.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#include <IndustryStandard/Acpi65.h>
#include <Acpi/AppleDsdtCommon.asi>

DefinitionBlock ("DSDT.aml", "DSDT", 0x02, "Apple", "J773g", 0x8132)
{
    Scope (\_SB)
    {
        Name (AUSD, Zero)
        Name (X0EN, Zero)
        Name (X1EN, Zero)
        Name (X2EN, Zero)
        Name (X3EN, Zero)
        Name (PCEN, Zero)

        APPLE_DSDT_PWRB_DEVICE (Zero)

        // PCI0 -- /arm-io/apcie (ECAM 0x1CB0000000, MMIO32 0xB80000000, MMIO64 0xBC0000000)
        APPLE_DSDT_PCI0_FIXED_DEVICE (
            0, 4, 5,
            0x80000000, 0xBFFFFFFF, 0xB00000000, 0x40000000,
            0x0000000BC0000000, 0x0000000BDFFFFFFF, 0, 0x20000000,
            If (PCEN) { Return (0x0F) } Return (Zero)
            )

        // XHC0..XHC3 -- /arm-io/usb-drd0..3 (GSIV 983..986).
        APPLE_DSDT_XHC_GATED_DEVICE (XHC0, Zero, 0x0000000402280000, 0x00000004022917FF, 0x0000000000011800, 983, X0EN)
        APPLE_DSDT_XHC_GATED_DEVICE (XHC1, One,  0x000000040A280000, 0x000000040A2917FF, 0x0000000000011800, 984, X1EN)
        APPLE_DSDT_XHC_GATED_DEVICE (XHC2, 2,    0x0000000412280000, 0x00000004122917FF, 0x0000000000011800, 985, X2EN)
        APPLE_DSDT_XHC_GATED_DEVICE (XHC3, 3,    0x000000041A280000, 0x000000041A2917FF, 0x0000000000011800, 986, X3EN)

        // COM0 -- /arm-io/uart0 (0x3AD200000+0x1000, polled vUART under Aura HV).
        APPLE_DSDT_COM0_DEVICE (0x00000003AD200000, 0x00000003AD200FFF, 0x0000000000001000)
    }
}
