/** @file
  Processor containers for the Apple T8132 (Apple M4) family.

  10 cores (6 E-cores + 4 P-cores) in 2 clusters across 1 die.
  \_SB.DIE0.CMAS is patched by AcpiPlatformDxe from the live ADT /cpus so
  binned dies (e.g. 8-core or 9-core M4) never expose phantom processors.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

DefinitionBlock ("Cpus.aml", "SSDT", 0x02, "Apple", "T8132CPU", 0x8132) {
    Scope (\_SB) {
    // Per-processor low power states (PSCI 1.1 FFixedHW).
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

    Device (DIE0) {
        Name (_HID, "ACPI0010")
        Name (_UID, 0)
        // Bitmask of ADT-present processor UIDs (0..9), patched by AcpiPlatformDxe.
        Name (CMAS, 0x03FF)

        // 6 efficiency cores, cluster 0.
        Device (CL00) {
            Name (_HID, "ACPI0010")
            Name (_UID, 1)

            Device (C000) {
                Name (_HID, "ACPI0007")
                Name (_UID, 0)
                Name (_STR, Unicode ("Apple M4 Efficiency Core 0"))
                Name (_DDN, "Apple M4 Efficiency Core 0")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0001)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C001) {
                Name (_HID, "ACPI0007")
                Name (_UID, 1)
                Name (_STR, Unicode ("Apple M4 Efficiency Core 1"))
                Name (_DDN, "Apple M4 Efficiency Core 1")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0002)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C002) {
                Name (_HID, "ACPI0007")
                Name (_UID, 2)
                Name (_STR, Unicode ("Apple M4 Efficiency Core 2"))
                Name (_DDN, "Apple M4 Efficiency Core 2")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0004)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C003) {
                Name (_HID, "ACPI0007")
                Name (_UID, 3)
                Name (_STR, Unicode ("Apple M4 Efficiency Core 3"))
                Name (_DDN, "Apple M4 Efficiency Core 3")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0008)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C004) {
                Name (_HID, "ACPI0007")
                Name (_UID, 4)
                Name (_STR, Unicode ("Apple M4 Efficiency Core 4"))
                Name (_DDN, "Apple M4 Efficiency Core 4")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0010)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C005) {
                Name (_HID, "ACPI0007")
                Name (_UID, 5)
                Name (_STR, Unicode ("Apple M4 Efficiency Core 5"))
                Name (_DDN, "Apple M4 Efficiency Core 5")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0020)) { Return (0xF) } Else { Return (0x0) } }
            }
        }

        // 4 performance cores, cluster 1.
        Device (CL01) {
            Name (_HID, "ACPI0010")
            Name (_UID, 2)

            Device (C006) {
                Name (_HID, "ACPI0007")
                Name (_UID, 6)
                Name (_STR, Unicode ("Apple M4 Performance Core 0"))
                Name (_DDN, "Apple M4 Performance Core 0")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0040)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C007) {
                Name (_HID, "ACPI0007")
                Name (_UID, 7)
                Name (_STR, Unicode ("Apple M4 Performance Core 1"))
                Name (_DDN, "Apple M4 Performance Core 1")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0080)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C008) {
                Name (_HID, "ACPI0007")
                Name (_UID, 8)
                Name (_STR, Unicode ("Apple M4 Performance Core 2"))
                Name (_DDN, "Apple M4 Performance Core 2")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0100)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C009) {
                Name (_HID, "ACPI0007")
                Name (_UID, 9)
                Name (_STR, Unicode ("Apple M4 Performance Core 3"))
                Name (_DDN, "Apple M4 Performance Core 3")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0200)) { Return (0xF) } Else { Return (0x0) } }
            }
        }
    }
    }
}
