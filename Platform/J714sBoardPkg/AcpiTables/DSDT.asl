/** @file
  Differentiated System Description Table for J714s (MacBook Pro 14-inch, M5 Pro).

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/
#include <IndustryStandard/Acpi65.h>

DefinitionBlock ("DSDT.aml", "DSDT", 0x02, "Apple", "J714s", 0x6050) {
  Scope (\_SB) {
    // AcpiPlatformDxe sets AUSD for Aura's explicit no-USB policy, and sets
    // X0EN/X1EN/X2EN from live guest ADT presence (proxy port stays hidden).
    Name (AUSD, Zero)
    Name (X0EN, One)
    Name (X1EN, One)
    Name (X2EN, One)

    Device (PWRB) {
      Name (_HID, EisaId ("PNP0C0C"))
      Name (_UID, 0)
      Name (_STA, 0x0F)
    }

    Name (CLPI, Package () {
      0,
      0,
      1,
      Package () {
        100,
        50,
        1,
        0,
        0,
        0,
        ResourceTemplate () {
          Register (FFixedHW, 32, 0, 0x0000000001010000, 4)
        },
        ResourceTemplate () {
          Register (SystemMemory, 0, 0, 0, 0)
        },
        ResourceTemplate () {
          Register (SystemMemory, 0, 0, 0, 0)
        },
        "ClusterRetention"
      }
    })

    Name (PLPI, Package () {
      0,
      0,
      2,
      Package () {
        1,
        1,
        1,
        0,
        0,
        0,
        ResourceTemplate () {
          Register (FFixedHW, 32, 0, 0x00000000FFFFFFFF, 4)
        },
        ResourceTemplate () {
          Register (SystemMemory, 0, 0, 0, 0)
        },
        ResourceTemplate () {
          Register (SystemMemory, 0, 0, 0, 0)
        },
        "WFI"
      },
      Package () {
        100,
        30,
        1,
        0,
        0,
        0,
        ResourceTemplate () {
          Register (FFixedHW, 32, 0, 0x0000000000010000, 4)
        },
        ResourceTemplate () {
          Register (SystemMemory, 0, 0, 0, 0)
        },
        ResourceTemplate () {
          Register (SystemMemory, 0, 0, 0, 0)
        },
        "CorePowerDown"
      }
    })

    // usb-drd0 (0x2A2280000+0x11800, AIC 1419 -> GSIV 997)
    Device (XHC0) {
      Name (_HID, "PNP0D15")
      Name (_UID, Zero)
      Name (_CCA, One)
      Method (_CRS, 0, Serialized) {
        Name (RBUF, ResourceTemplate () {
          QWordMemory (
            ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite,
            0, 0x2A2280000, 0x2A22917FF, 0, 0x11800
            )
          Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 997 }
        })
        Return (RBUF)
      }
      Method (_STA) {
        If (AUSD) { Return (Zero) }
        If (LNot (X0EN)) { Return (Zero) }
        Return (0xF)
      }
    }

    // usb-drd1 (0x2AA280000+0x11800, AIC 1451 -> GSIV 998)
    Device (XHC1) {
      Name (_HID, "PNP0D15")
      Name (_UID, One)
      Name (_CCA, One)
      Method (_CRS, 0, Serialized) {
        Name (RBUF, ResourceTemplate () {
          QWordMemory (
            ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite,
            0, 0x2AA280000, 0x2AA2917FF, 0, 0x11800
            )
          Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 998 }
        })
        Return (RBUF)
      }
      Method (_STA) {
        If (AUSD) { Return (Zero) }
        If (LNot (X1EN)) { Return (Zero) }
        Return (0xF)
      }
    }

    // usb-drd2 (0x382280000+0x11800, AIC 1483 -> GSIV 999)
    Device (XHC2) {
      Name (_HID, "PNP0D15")
      Name (_UID, 2)
      Name (_CCA, One)
      Method (_CRS, 0, Serialized) {
        Name (RBUF, ResourceTemplate () {
          QWordMemory (
            ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite,
            0, 0x382280000, 0x3822917FF, 0, 0x11800
            )
          Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 999 }
        })
        Return (RBUF)
      }
      Method (_STA) {
        If (AUSD) { Return (Zero) }
        If (LNot (X2EN)) { Return (Zero) }
        Return (0xF)
      }
    }

    // Polled Samsung UART0 (vUART under Aura HV).
    Device (COM0) {
      Name (_HID, "APPL8900")
      Name (_UID, Zero)
      Name (_CRS, ResourceTemplate () {
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite,
          0, 0x505200000, 0x505200FFF, 0, 0x1000
          )
      })
      Method (_STA) {
        Return (0xF)
      }
    }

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
