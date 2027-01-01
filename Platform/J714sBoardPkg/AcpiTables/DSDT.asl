/** @file
  Differentiated System Description Table for J714s (MacBook Pro 14-inch, M5 Pro).

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/
#include <IndustryStandard/Acpi65.h>
#include <Acpi/AppleDsdtCommon.asi>

DefinitionBlock ("DSDT.aml", "DSDT", 0x02, "Apple", "J714s", 0x6050) {
  Scope (\_SB) {
    // AcpiPlatformDxe sets AUSD for Aura's explicit no-USB policy, and sets
    // X0EN/X1EN/X2EN from live guest ADT presence (proxy port stays hidden).
    Name (AUSD, Zero)
    Name (X0EN, One)
    Name (X1EN, One)
    Name (X2EN, One)

    APPLE_DSDT_PWRB_DEVICE (0)

#define APPLE_LPI_INCLUDE_CLPI_FFH  1
#include <Acpi/AppleLpiStates.asi>
#undef APPLE_LPI_INCLUDE_CLPI_FFH

    // usb-drd0..2 (GSIV 997/998/999)
    APPLE_DSDT_XHC_GATED_DEVICE (XHC0, Zero, 0x2A2280000, 0x2A22917FF, 0x11800, 997, X0EN)
    APPLE_DSDT_XHC_GATED_DEVICE (XHC1, One,  0x2AA280000, 0x2AA2917FF, 0x11800, 998, X1EN)
    APPLE_DSDT_XHC_GATED_DEVICE (XHC2, 2,    0x382280000, 0x3822917FF, 0x11800, 999, X2EN)

    // Polled Samsung UART0 (vUART under Aura HV).
    APPLE_DSDT_COM0_DEVICE (0x505200000, 0x505200FFF, 0x1000)

    // 18-slot T6050 die topology (3 clusters x 6 cores); matches MADT and PPTT.
    Device (SOC) {
      Name (_HID, "ACPI0010")
      Name (_UID, Zero)
      // Live CPU UID mask patched by AcpiPlatformDxe from ADT /cpus.
      Name (CMAS, 0x3FFFF)

      Device (CLU0) {
        Name (_HID, "ACPI0010")
        Name (_UID, 0x1)
        Method (_LPI, 0, NotSerialized) { Return (\_SB.CLPI) }

        Device (C000) { Name (_HID, "ACPI0007") Name (_UID, 0)  Method (_STA) { If (And (\_SB.SOC.CMAS, 0x00001)) { Return (0xF) } Else { Return (0x0) } } Method (_LPI) { Return (\_SB.PLPI) } }
        Device (C001) { Name (_HID, "ACPI0007") Name (_UID, 1)  Method (_STA) { If (And (\_SB.SOC.CMAS, 0x00002)) { Return (0xF) } Else { Return (0x0) } } Method (_LPI) { Return (\_SB.PLPI) } }
        Device (C002) { Name (_HID, "ACPI0007") Name (_UID, 2)  Method (_STA) { If (And (\_SB.SOC.CMAS, 0x00004)) { Return (0xF) } Else { Return (0x0) } } Method (_LPI) { Return (\_SB.PLPI) } }
        Device (C003) { Name (_HID, "ACPI0007") Name (_UID, 3)  Method (_STA) { If (And (\_SB.SOC.CMAS, 0x00008)) { Return (0xF) } Else { Return (0x0) } } Method (_LPI) { Return (\_SB.PLPI) } }
        Device (C004) { Name (_HID, "ACPI0007") Name (_UID, 4)  Method (_STA) { If (And (\_SB.SOC.CMAS, 0x00010)) { Return (0xF) } Else { Return (0x0) } } Method (_LPI) { Return (\_SB.PLPI) } }
        Device (C005) { Name (_HID, "ACPI0007") Name (_UID, 5)  Method (_STA) { If (And (\_SB.SOC.CMAS, 0x00020)) { Return (0xF) } Else { Return (0x0) } } Method (_LPI) { Return (\_SB.PLPI) } }
      }

      Device (CLU1) {
        Name (_HID, "ACPI0010")
        Name (_UID, 0x2)
        Method (_LPI, 0, NotSerialized) { Return (\_SB.CLPI) }

        Device (C006) { Name (_HID, "ACPI0007") Name (_UID, 6)  Method (_STA) { If (And (\_SB.SOC.CMAS, 0x00040)) { Return (0xF) } Else { Return (0x0) } } Method (_LPI) { Return (\_SB.PLPI) } }
        Device (C007) { Name (_HID, "ACPI0007") Name (_UID, 7)  Method (_STA) { If (And (\_SB.SOC.CMAS, 0x00080)) { Return (0xF) } Else { Return (0x0) } } Method (_LPI) { Return (\_SB.PLPI) } }
        Device (C008) { Name (_HID, "ACPI0007") Name (_UID, 8)  Method (_STA) { If (And (\_SB.SOC.CMAS, 0x00100)) { Return (0xF) } Else { Return (0x0) } } Method (_LPI) { Return (\_SB.PLPI) } }
        Device (C009) { Name (_HID, "ACPI0007") Name (_UID, 9)  Method (_STA) { If (And (\_SB.SOC.CMAS, 0x00200)) { Return (0xF) } Else { Return (0x0) } } Method (_LPI) { Return (\_SB.PLPI) } }
        Device (C010) { Name (_HID, "ACPI0007") Name (_UID, 10) Method (_STA) { If (And (\_SB.SOC.CMAS, 0x00400)) { Return (0xF) } Else { Return (0x0) } } Method (_LPI) { Return (\_SB.PLPI) } }
        Device (C011) { Name (_HID, "ACPI0007") Name (_UID, 11) Method (_STA) { If (And (\_SB.SOC.CMAS, 0x00800)) { Return (0xF) } Else { Return (0x0) } } Method (_LPI) { Return (\_SB.PLPI) } }
      }

      Device (CLU2) {
        Name (_HID, "ACPI0010")
        Name (_UID, 0x3)
        Method (_LPI, 0, NotSerialized) { Return (\_SB.CLPI) }

        Device (C012) { Name (_HID, "ACPI0007") Name (_UID, 12) Method (_STA) { If (And (\_SB.SOC.CMAS, 0x01000)) { Return (0xF) } Else { Return (0x0) } } Method (_LPI) { Return (\_SB.PLPI) } }
        Device (C013) { Name (_HID, "ACPI0007") Name (_UID, 13) Method (_STA) { If (And (\_SB.SOC.CMAS, 0x02000)) { Return (0xF) } Else { Return (0x0) } } Method (_LPI) { Return (\_SB.PLPI) } }
        Device (C014) { Name (_HID, "ACPI0007") Name (_UID, 14) Method (_STA) { If (And (\_SB.SOC.CMAS, 0x04000)) { Return (0xF) } Else { Return (0x0) } } Method (_LPI) { Return (\_SB.PLPI) } }
        Device (C015) { Name (_HID, "ACPI0007") Name (_UID, 15) Method (_STA) { If (And (\_SB.SOC.CMAS, 0x08000)) { Return (0xF) } Else { Return (0x0) } } Method (_LPI) { Return (\_SB.PLPI) } }
        Device (C016) { Name (_HID, "ACPI0007") Name (_UID, 16) Method (_STA) { If (And (\_SB.SOC.CMAS, 0x10000)) { Return (0xF) } Else { Return (0x0) } } Method (_LPI) { Return (\_SB.PLPI) } }
        Device (C017) { Name (_HID, "ACPI0007") Name (_UID, 17) Method (_STA) { If (And (\_SB.SOC.CMAS, 0x20000)) { Return (0xF) } Else { Return (0x0) } } Method (_LPI) { Return (\_SB.PLPI) } }
      }
    }
  }
}
