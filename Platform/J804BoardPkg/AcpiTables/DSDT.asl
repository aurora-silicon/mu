/** @file
  Unified Differentiated System Description Table (DSDT) for the
  MacBook Pro (14-inch, M6, 2026 / J804 / T8152 / Mac18,1).

  Follows the 4-tier unified layout (J813BoardPkg / J516cBoardPkg):
    - 12 CPUs across 3 asymmetric clusters (6E + 2P + 4M), matching
      T8152FamilyPkg/AcpiTables/{MADT_Static,PPTT}.aslc.
    - No inline _CPC by default: CPU DVFS is owned by boot-start PEP
      AppleCpuFreqPep.sys (ADT-driven; no ACPI device required).
    - XHC1 (usb-drd1) and XHC3 (usb-drd3) use unified _HID "PNP0D15" and are
      dynamically gated by AcpiPlatformDxe via AUSD / X1EN / X3EN from live ADT
      presence (keeping usb-drd0 proxy hidden).
    - BAT0 (NTAS0053) is published dynamically by AcpiMediaBatteryPublisher.
    - ANS0 (NTAS2004), TYPC (AURA8158), USB4 (AURA8159) are published
      dynamically by AcpiPlatformDxe from the live ADT.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#include <Acpi/AppleDsdtCommon.asi>

DefinitionBlock ("DSDT.aml", "DSDT", 0x02, "Apple", "J804", 0x8152)
{
    Scope (\_SB)
    {
        // AcpiPlatformDxe sets AUSD for Aura's explicit no-USB policy, and sets
        // X1EN/X3EN from live guest ADT presence (usb-drd0 proxy stays hidden).
        Name (AUSD, Zero)
        Name (X1EN, One)
        Name (X3EN, One)

        // Per-processor low power states (PSCI 1.1 FFixedHW).
#include <Acpi/AppleLpiStates.asi>

        // Cluster 0: 6 E-cores (ADT cpu0..cpu5, MPIDR 0x00000..0x00005).
        Device (CLU0)
        {
            Name (_HID, "ACPI0010")
            Name (_UID, 0x100)
            Name (_STA, 0x0F)

            Device (CPU0) { Name (_HID, "ACPI0007") Name (_UID, 0) Method (_LPI, 0, NotSerialized) { Return (PLPI) } Name (_STA, 0x0F) }
            Device (CPU1) { Name (_HID, "ACPI0007") Name (_UID, 1) Method (_LPI, 0, NotSerialized) { Return (PLPI) } Name (_STA, 0x0F) }
            Device (CPU2) { Name (_HID, "ACPI0007") Name (_UID, 2) Method (_LPI, 0, NotSerialized) { Return (PLPI) } Name (_STA, 0x0F) }
            Device (CPU3) { Name (_HID, "ACPI0007") Name (_UID, 3) Method (_LPI, 0, NotSerialized) { Return (PLPI) } Name (_STA, 0x0F) }
            Device (CPU4) { Name (_HID, "ACPI0007") Name (_UID, 4) Method (_LPI, 0, NotSerialized) { Return (PLPI) } Name (_STA, 0x0F) }
            Device (CPU5) { Name (_HID, "ACPI0007") Name (_UID, 5) Method (_LPI, 0, NotSerialized) { Return (PLPI) } Name (_STA, 0x0F) }
        }

        // Cluster 1: 2 P-cores (ADT cpu6..cpu7, MPIDR 0x10100..0x10101; cpu6 = boot CPU).
        Device (CLU1)
        {
            Name (_HID, "ACPI0010")
            Name (_UID, 0x101)
            Name (_STA, 0x0F)

            Device (CPU6) { Name (_HID, "ACPI0007") Name (_UID, 6) Method (_LPI, 0, NotSerialized) { Return (PLPI) } Name (_STA, 0x0F) }
            Device (CPU7) { Name (_HID, "ACPI0007") Name (_UID, 7) Method (_LPI, 0, NotSerialized) { Return (PLPI) } Name (_STA, 0x0F) }
        }

        // Cluster 2: 4 M-cores (ADT cpu8..cpu11, MPIDR 0x40102..0x40105).
        Device (CLU2)
        {
            Name (_HID, "ACPI0010")
            Name (_UID, 0x102)
            Name (_STA, 0x0F)

            Device (CPU8) { Name (_HID, "ACPI0007") Name (_UID, 8)  Method (_LPI, 0, NotSerialized) { Return (PLPI) } Name (_STA, 0x0F) }
            Device (CPU9) { Name (_HID, "ACPI0007") Name (_UID, 9)  Method (_LPI, 0, NotSerialized) { Return (PLPI) } Name (_STA, 0x0F) }
            Device (CP10) { Name (_HID, "ACPI0007") Name (_UID, 10) Method (_LPI, 0, NotSerialized) { Return (PLPI) } Name (_STA, 0x0F) }
            Device (CP11) { Name (_HID, "ACPI0007") Name (_UID, 11) Method (_LPI, 0, NotSerialized) { Return (PLPI) } Name (_STA, 0x0F) }
        }

        // XHC1 (usb-drd1, GSIV 995) and XHC3 (usb-drd3, GSIV 997).
        APPLE_DSDT_XHC_GATED_DEVICE (XHC1, One, 0x000000040A430000, 0x000000040A4417FF, 0x0000000000011800, 995, X1EN)
        APPLE_DSDT_XHC_GATED_DEVICE (XHC3, 3,   0x0000000412430000, 0x00000004124417FF, 0x0000000000011800, 997, X3EN)

        // COM0 -- T8152 uart0 (0x331200000, GSIV 993 -> AIC 1397; trapped as vUART).
        APPLE_DSDT_COM0_IRQ_DEVICE (0x0000000331200000, 0x0000000331200FFF, 0x0000000000001000, 993)
    }
}
