/** @file
  Differentiated System Description Table for J514s (MacBook Pro 14-inch,
  M3 Pro, Mac15,6 / T6030, Board-ID 0x04).

  All MMIO apertures and interrupt numbers below come directly from the live
  macOS 27.3 J514s ADT and match J514sBoardPkg CSRT.aslc and Aura's
  hv_aic_aliases_t6030[].

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#include <IndustryStandard/Acpi65.h>
#include <Acpi/AppleDsdtCommon.asi>

DefinitionBlock ("DSDT.aml", "DSDT", 0x02, "Apple", "J514s", 0x6030)
{
    Scope (\_SB)
    {
        // AcpiPlatformDxe sets AUSD for Aura's explicit no-USB policy, and sets
        // X0EN/X1EN/X2EN from live guest ADT presence (proxy port stays hidden).
        Name (AUSD, Zero)
        Name (X0EN, Zero)
        Name (X1EN, Zero)
        Name (X2EN, Zero)

        // AcpiPlatformDxe sets PCEN once Aura has powered apcie and handed its
        // DART over (PcdApplePcieHandoffAcpiPolicy).
        Name (PCEN, Zero)

        // PCI0 -- /arm-io/apcie (T6030 PCIe root complex, ECAM 0x580000000).
        APPLE_DSDT_PCI0_FIXED_DEVICE (
            0, 4, 5,
            0xC0000000, 0xFFFFFFFF, 0x500000000, 0x40000000,
            0x00000005A0000000, 0x00000005BFFFFFFF, 0, 0x20000000,
            If (PCEN) { Return (0x0F) } Return (Zero)
            )

        // XHC0..XHC2 -- /arm-io/usb-drd0..2 (GSIV 997/995/994 via CSRT ALI2 & Aura).
        APPLE_DSDT_XHC_GATED_DEVICE (XHC0, Zero, 0x0000000702280000, 0x00000007022917FF, 0x0000000000011800, 997, X0EN)
        APPLE_DSDT_XHC_GATED_DEVICE (XHC1, One,  0x0000000B02280000, 0x0000000B022917FF, 0x0000000000011800, 995, X1EN)
        APPLE_DSDT_XHC_GATED_DEVICE (XHC2, 2,    0x0000000F02280000, 0x0000000F022917FF, 0x0000000000011800, 994, X2EN)

        // COM0 -- /arm-io/uart0 (0x289200000+0x4000, polled vUART under Aura HV).
        APPLE_DSDT_COM0_DEVICE (0x0000000289200000, 0x0000000289203FFF, 0x0000000000004000)
    }
}
