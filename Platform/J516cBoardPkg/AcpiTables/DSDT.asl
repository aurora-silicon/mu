/** @file
  Differentiated System Description Table for J516c (MacBook Pro 16-inch,
  M3 Max, 16 CPU cores, Mac15,9 / T6031).

  All MMIO apertures and interrupt numbers below come directly from the live
  macOS 27.2 J516c ADT and match T6031FamilyPkg CSRT.aslc and Aura's
  hv_aic_aliases_t6031[].

  Note:
    * Processor containers (\_SB.DIE0.CL00..CL02.C000..C015) are emitted by
      T6031FamilyPkg/AcpiTables/Cpus.asl; do not duplicate them here.
    * PCI0 / MCFG describe /arm-io/apcie0 (port 0: BCM4388 Wi-Fi + Bluetooth;
      port 1: GL9755 SDXC), powered and routed by Aura's j516c-v1 PCIe handoff.
    * Internal NVMe (ANS0 / NTAS2003), DRT0 (NTAS0011), and Battery (BAT0 /
      NTAS0053) SSDTs are installed dynamically by AcpiPlatformDxe.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#include <IndustryStandard/Acpi65.h>
#include <Acpi/AppleDsdtCommon.asi>

DefinitionBlock ("DSDT.aml", "DSDT", 0x02, "Apple", "J516c", 0x6031)
{
    Scope (\_SB)
    {
        // AcpiPlatformDxe sets AUSD for Aura's explicit no-USB policy, and sets
        // X0EN/X1EN/X2EN from live guest ADT presence (proxy port stays hidden).
        Name (AUSD, Zero)
        Name (X0EN, Zero)
        Name (X1EN, Zero)
        Name (X2EN, Zero)

        // PCI0 -- /arm-io/apcie0 (T6031 PCIe root complex, ECAM 0x580000000).
        APPLE_DSDT_PCI0_FIXED_DEVICE (
            0, 4, 5,
            0xC0000000, 0xFFFFFFFF, 0x500000000, 0x40000000,
            0x00000005A0000000, 0x00000005BFFFFFFF, 0, 0x20000000,
            Return (0x0F)
            )

        // XHC0..XHC2 -- /arm-io/usb-drd0..2 (GSIV 997/995/994 via CSRT ALI2 & Aura).
        APPLE_DSDT_XHC_GATED_DEVICE (XHC0, Zero, 0x0000000702280000, 0x00000007022917FF, 0x0000000000011800, 997, X0EN)
        APPLE_DSDT_XHC_GATED_DEVICE (XHC1, One,  0x0000000B02280000, 0x0000000B022917FF, 0x0000000000011800, 995, X1EN)
        APPLE_DSDT_XHC_GATED_DEVICE (XHC2, 2,    0x0000000F02280000, 0x0000000F022917FF, 0x0000000000011800, 994, X2EN)

        // COM0 -- /arm-io/uart0 (0x391200000+0x1000, polled vUART under Aura HV).
        APPLE_DSDT_COM0_DEVICE (0x0000000391200000, 0x0000000391200FFF, 0x0000000000001000)
    }
}
