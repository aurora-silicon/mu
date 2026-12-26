/** @file
  Differentiated System Description Table for J704 (MacBook Pro 14-inch, M5,
  2025 / Mac17,2 / T8142).

  10-core Apple M5 (6 E-cores UID 0..5 + 4 P-cores UID 6..9), 3 Type-C/USB4
  ports (XHC0/XHC1/XHC3, no port 2), PCEN-gated internal PCIe root complex
  (Broadcom BCM4388 + GL9755 SDXC), polled UART COM0, PSCI 1.1 FFixedHW _LPI,
  and ACPI control-method power button PWRB.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/
#include <IndustryStandard/Acpi65.h>

DefinitionBlock ("DSDT.aml", "DSDT", 0x02, "Apple", "J704", 0x8142) {
    Scope (\_SB) {
        // AcpiPlatformDxe sets AUSD for Aura's explicit no-USB policy, sets
        // X0EN/X1EN/X3EN from live guest ADT presence, and sets PCEN only once
        // PEI authenticated Aura's apcie/DART handoff.
        Name (AUSD, Zero)
        Name (X0EN, One)
        Name (X1EN, Zero)
        Name (X3EN, Zero)
        Name (PCEN, Zero)

        // ACPI Control-Method Power Button matching FADT EFI_ACPI_6_3_PWR_BUTTON
        Device (PWRB) {
            Name (_HID, EisaId ("PNP0C0C"))
            Name (_UID, 0)
            Name (_STA, 0x0F)
        }

        //
        // Cluster low power states (PSCI 1.1 CPU_SUSPEND).
        //
        Name (CLPI, Package () {
            0, // Version
            0, // Level Index
            1, // Count
            Package () { // Retention state for Cluster (PSCI CPU_SUSPEND)
                100, // Min residency (uS)
                50,  // Wake latency (uS)
                1,   // Flags (Enabled)
                0,   // Arch Context Flags (retention)
                0,   // Residency Counter Frequency
                0,   // No Parent State
                ResourceTemplate () {
                    Register (FFixedHW,
                        32,                  // Bit Width
                        0,                   // Bit Offset
                        0x0000000001010000,  // PSCI cluster retention state
                        4                    // Access Size (QWord)
                    )
                },
                ResourceTemplate () { // Null Residency Counter
                    Register (SystemMemory, 0, 0, 0, 0)
                },
                ResourceTemplate () { // Null Usage Counter
                    Register (SystemMemory, 0, 0, 0, 0)
                },
                "ClusterRetention"
            }
        })

        //
        // Per-processor low power states (PSCI 1.1 FFixedHW).
        //
        Name (PLPI, Package () {
            0, // Version
            0, // Level Index
            2, // Count
            Package () { // Architectural WFI
                1, // Min residency (uS)
                1, // Wake latency (uS)
                1, // Flags (Enabled)
                0, // Arch Context Flags (retention)
                0, // Residency Counter Frequency
                0, // No parent state
                ResourceTemplate () {
                    Register (FFixedHW,
                        32,                  // Bit Width
                        0,                   // Bit Offset
                        0x00000000FFFFFFFF,  // Architectural WFI
                        4                    // Access Size (QWord)
                    )
                },
                ResourceTemplate () { // Null Residency Counter
                    Register (SystemMemory, 0, 0, 0, 0)
                },
                ResourceTemplate () { // Null Usage Counter
                    Register (SystemMemory, 0, 0, 0, 0)
                },
                "WFI"
            },
            Package () { // PSCI 1.1 CPU_SUSPEND CorePowerDown
                100, // Min residency (uS)
                30,  // Wake latency (uS)
                1,   // Flags (Enabled)
                0,   // Arch Context Flags (retention)
                0,   // Residency Counter Frequency
                0,   // No parent state
                ResourceTemplate () {
                    Register (FFixedHW,
                        32,                  // Bit Width
                        0,                   // Bit Offset
                        0x0000000000010000,  // PSCI CPU_SUSPEND power_state
                        4                    // Access Size (QWord)
                    )
                },
                ResourceTemplate () { // Null Residency Counter
                    Register (SystemMemory, 0, 0, 0, 0)
                },
                ResourceTemplate () { // Null Usage Counter
                    Register (SystemMemory, 0, 0, 0, 0)
                },
                "CorePowerDown"
            }
        })

        //
        // Internal PCIe root complex (apcie: BCM4388 Wi-Fi/BT + GL9755 SDXC).
        // Exposed only when PCEN == 1 (Aura handed off powered apcie + DART).
        //
        Device (PCI0) {
            Name (_HID, EisaId ("PNP0A08"))
            Name (_CID, EisaId ("PNP0A03"))
            Name (_SEG, Zero)
            Name (_BBN, Zero)
            Name (_UID, "PCI0")
            Name (_CCA, One)

            Method (_CBA, 0, NotSerialized) {
                Return (FixedPcdGet64 (PcdPciExpressBaseAddress))
            }

            Name (_CRS, ResourceTemplate () {
                WordBusNumber (ResourceProducer, MinFixed, MaxFixed, PosDecode,
                    0, 0, 0xFF, 0, 0x100)
                QWordMemory (ResourceProducer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x80000000, 0xBFFFFFFF, 0xB00000000, 0x40000000)
                QWordMemory (ResourceProducer, PosDecode, MinFixed, MaxFixed,
                    Prefetchable, ReadWrite, 0,
                    0x0000000BC0000000, 0x0000000BDFFFFFFF, 0, 0x20000000)
            })

            Method (_STA) {
                If (PCEN) {
                    Return (0x0F)
                }
                Return (Zero)
            }
        }

        // XHC0 -- Left-front Type-C port (usb-drd0, 0x402280000, GSIV 997 -> AIC 1511).
        Device (XHC0) {
            Name (_HID, "PNP0D15")
            Name (_UID, Zero)
            Name (_CCA, One)

            Method (_CRS, 0, Serialized) {
                Name (RBUF, ResourceTemplate () {
                    QWordMemory (
                        ResourceConsumer,
                        PosDecode,
                        MinFixed,
                        MaxFixed,
                        NonCacheable,
                        ReadWrite,
                        0,
                        0x402280000,
                        0x4022917FF,
                        0,
                        0x11800
                        )
                    Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) {
                        997
                    }
                })
                Return (RBUF)
            }

            Method (_STA) {
                If (AUSD) {
                    Return (Zero)
                }
                If (LNot (X0EN)) {
                    Return (Zero)
                }
                Return (0xF)
            }
        }

        // XHC1 -- Left-rear Type-C port (usb-drd1, 0x40A280000, GSIV 994 -> AIC 1574).
        Device (XHC1) {
            Name (_HID, "PNP0D15")
            Name (_UID, One)
            Name (_CCA, One)

            Method (_CRS, 0, Serialized) {
                Name (RBUF, ResourceTemplate () {
                    QWordMemory (
                        ResourceConsumer,
                        PosDecode,
                        MinFixed,
                        MaxFixed,
                        NonCacheable,
                        ReadWrite,
                        0,
                        0x40A280000,
                        0x40A2917FF,
                        0,
                        0x11800
                        )
                    Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) {
                        994
                    }
                })
                Return (RBUF)
            }

            Method (_STA) {
                If (AUSD) {
                    Return (Zero)
                }
                If (LNot (X1EN)) {
                    Return (Zero)
                }
                Return (0xF)
            }
        }

        // XHC3 -- Right-side Type-C port (usb-drd3, 0x41A280000, GSIV 974 -> AIC 1700).
        Device (XHC3) {
            Name (_HID, "PNP0D15")
            Name (_UID, 0x03)
            Name (_CCA, One)

            Method (_CRS, 0, Serialized) {
                Name (RBUF, ResourceTemplate () {
                    QWordMemory (
                        ResourceConsumer,
                        PosDecode,
                        MinFixed,
                        MaxFixed,
                        NonCacheable,
                        ReadWrite,
                        0,
                        0x41A280000,
                        0x41A2917FF,
                        0,
                        0x11800
                        )
                    Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) {
                        974
                    }
                })
                Return (RBUF)
            }

            Method (_STA) {
                If (AUSD) {
                    Return (Zero)
                }
                If (LNot (X3EN)) {
                    Return (Zero)
                }
                Return (0xF)
            }
        }

        // T8142 uart0 (polled; no Interrupt descriptor because AIC line 1231 > 1019).
        Device (COM0) {
            Name (_HID, "APPL8900")
            Name (_UID, Zero)
            Name (_CRS, ResourceTemplate () {
                QWordMemory (
                    ResourceConsumer,
                    PosDecode,
                    MinFixed,
                    MaxFixed,
                    NonCacheable,
                    ReadWrite,
                    0x0000000000000000,
                    0x3A5200000,
                    0x3A5200FFF,
                    0x0000000000000000,
                    0x0000000000001000
                )
            })
            Method (_STA) {
                Return (0xF)
            }
        }

        //
        // T8142 / Apple M5: 10 cores -- 6 E-cores (UID 0..5) + 4 P-cores (UID 6..9).
        // Matches T8142FamilyPkg MADT_Static.aslc and PPTT.aslc.
        //
        Device (SOC) {
            Name (_HID, "ACPI0010")
            Name (_UID, Zero)

            Device (CLU0) {
                Name (_HID, "ACPI0010")
                Name (_UID, 0x1)

                Device (CPU0) {
                    Name (_HID, "ACPI0007")
                    Name (_UID, 0)
                    Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                    Method (_STA) { Return (0xF) }
                }
                Device (CPU1) {
                    Name (_HID, "ACPI0007")
                    Name (_UID, 1)
                    Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                    Method (_STA) { Return (0xF) }
                }
                Device (CPU2) {
                    Name (_HID, "ACPI0007")
                    Name (_UID, 2)
                    Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                    Method (_STA) { Return (0xF) }
                }
                Device (CPU3) {
                    Name (_HID, "ACPI0007")
                    Name (_UID, 3)
                    Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                    Method (_STA) { Return (0xF) }
                }
                Device (CPU4) {
                    Name (_HID, "ACPI0007")
                    Name (_UID, 4)
                    Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                    Method (_STA) { Return (0xF) }
                }
                Device (CPU5) {
                    Name (_HID, "ACPI0007")
                    Name (_UID, 5)
                    Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                    Method (_STA) { Return (0xF) }
                }
            }

            Device (CLU1) {
                Name (_HID, "ACPI0010")
                Name (_UID, 0x2)

                Device (CPU6) {
                    Name (_HID, "ACPI0007")
                    Name (_UID, 6)
                    Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                    Method (_STA) { Return (0xF) }
                }
                Device (CPU7) {
                    Name (_HID, "ACPI0007")
                    Name (_UID, 7)
                    Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                    Method (_STA) { Return (0xF) }
                }
                Device (CPU8) {
                    Name (_HID, "ACPI0007")
                    Name (_UID, 8)
                    Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                    Method (_STA) { Return (0xF) }
                }
                Device (CPU9) {
                    Name (_HID, "ACPI0007")
                    Name (_UID, 9)
                    Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                    Method (_STA) { Return (0xF) }
                }
            }
        }
    }
}
