/** @file
  Differentiated System Description Table for J713 (MacBook Air 13-inch, M4,
  Mac16,12 / T8132).

  Note:
    * Processor containers (\_SB.DIE0.CL00..CL01.C000..C009) and \_SB.PLPI are
      emitted by T8132FamilyPkg/AcpiTables/Cpus.asl; do not duplicate them here.
    * PCI0 / MCFG are gated by \_SB.PCEN (PcdApplePcieHandoffAcpiPolicy).
    * Internal NVMe (ANS0), DRT0 (NTAS0011), Battery (BAT0), and Type-C / USB4
      (TYPC/USB4) SSDTs are installed dynamically by AcpiPlatformDxe.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#include <IndustryStandard/Acpi65.h>
#include <Acpi/AppleDsdtCommon.asi>

DefinitionBlock ("DSDT.aml", "DSDT", 0x02, "Apple", "J713", 0x8132)
{
    Scope (\_SB)
    {
        // AcpiPlatformDxe sets AUSD for Aura's explicit no-USB policy, and sets
        // X0EN/X1EN from live guest ADT presence (proxy port stays hidden).
        Name (AUSD, Zero)
        Name (X0EN, Zero)
        Name (X1EN, Zero)

        // AcpiPlatformDxe sets PCEN once Aura has powered apcie and handed its
        // DART over (PcdApplePcieHandoffAcpiPolicy).
        Name (PCEN, Zero)

        APPLE_DSDT_PWRB_DEVICE (Zero)

        // PCI0 -- /arm-io/apcie (T8132 internal PCIe root complex).
        APPLE_DSDT_PCI0_FIXED_DEVICE (
            0, 4, 5,
            0x80000000, 0xBFFFFFFF, 0xB00000000, 0x40000000,
            0x0000000BC0000000, 0x0000000BDFFFFFFF, 0, 0x20000000,
            If (PCEN) { Return (0x0F) } Return (Zero)
            )

        // XHC0..XHC1 -- /arm-io/usb-drd0..1 (GSIV 983/984).
        APPLE_DSDT_XHC_GATED_DEVICE (XHC0, Zero, 0x0000000402280000, 0x00000004022917FF, 0x0000000000011800, 983, X0EN)
        APPLE_DSDT_XHC_GATED_DEVICE (XHC1, One,  0x000000040A280000, 0x000000040A2917FF, 0x0000000000011800, 984, X1EN)

        // COM0 -- /arm-io/uart0 (0x3AD200000+0x1000, polled vUART under Aura HV).
        APPLE_DSDT_COM0_DEVICE (0x00000003AD200000, 0x00000003AD200FFF, 0x0000000000001000)
    }
}
