/** @file
  Processor containers for the Apple T6040 / T6041 (M4 Pro / M4 Max) family.

  16 cores (4 E-cores + 6 P0-cores + 6 P1-cores) in 3 clusters across 1 die.
  \_SB.DIE0.CMAS is patched by AcpiPlatformDxe from the live ADT /cpus so
  binned dies (e.g. 14-core J616s/J616c without UIDs 9 and 15) never expose
  phantom ACPI0007 processors.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

DefinitionBlock ("Cpus.aml", "SSDT", 0x02, "Apple", "T6040CPU", 0x6040) {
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
        // Bitmask of ADT-present processor UIDs (0..15), patched by AcpiPlatformDxe.
        Name (CMAS, 0xFFFF)

        // 4 efficiency cores, cluster 0.
        Device (CL00) {
            Name (_HID, "ACPI0010")
            Name (_UID, 1)

            Device (C000) {
                Name (_HID, "ACPI0007")
                Name (_UID, 0)
                Name (_STR, Unicode ("Apple M4 Pro/Max Efficiency Core 0"))
                Name (_DDN, "Apple M4 Pro/Max Efficiency Core 0")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0001)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C001) {
                Name (_HID, "ACPI0007")
                Name (_UID, 1)
                Name (_STR, Unicode ("Apple M4 Pro/Max Efficiency Core 1"))
                Name (_DDN, "Apple M4 Pro/Max Efficiency Core 1")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0002)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C002) {
                Name (_HID, "ACPI0007")
                Name (_UID, 2)
                Name (_STR, Unicode ("Apple M4 Pro/Max Efficiency Core 2"))
                Name (_DDN, "Apple M4 Pro/Max Efficiency Core 2")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0004)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C003) {
                Name (_HID, "ACPI0007")
                Name (_UID, 3)
                Name (_STR, Unicode ("Apple M4 Pro/Max Efficiency Core 3"))
                Name (_DDN, "Apple M4 Pro/Max Efficiency Core 3")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0008)) { Return (0xF) } Else { Return (0x0) } }
            }
        }

        // 6 performance cores, cluster 1 (UIDs 4..9).
        Device (CL01) {
            Name (_HID, "ACPI0010")
            Name (_UID, 2)

            Device (C004) {
                Name (_HID, "ACPI0007")
                Name (_UID, 4)
                Name (_STR, Unicode ("Apple M4 Pro/Max Performance Core 0"))
                Name (_DDN, "Apple M4 Pro/Max Performance Core 0")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0010)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C005) {
                Name (_HID, "ACPI0007")
                Name (_UID, 5)
                Name (_STR, Unicode ("Apple M4 Pro/Max Performance Core 1"))
                Name (_DDN, "Apple M4 Pro/Max Performance Core 1")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0020)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C006) {
                Name (_HID, "ACPI0007")
                Name (_UID, 6)
                Name (_STR, Unicode ("Apple M4 Pro/Max Performance Core 2"))
                Name (_DDN, "Apple M4 Pro/Max Performance Core 2")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0040)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C007) {
                Name (_HID, "ACPI0007")
                Name (_UID, 7)
                Name (_STR, Unicode ("Apple M4 Pro/Max Performance Core 3"))
                Name (_DDN, "Apple M4 Pro/Max Performance Core 3")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0080)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C008) {
                Name (_HID, "ACPI0007")
                Name (_UID, 8)
                Name (_STR, Unicode ("Apple M4 Pro/Max Performance Core 4"))
                Name (_DDN, "Apple M4 Pro/Max Performance Core 4")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0100)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C009) {
                Name (_HID, "ACPI0007")
                Name (_UID, 9)
                Name (_STR, Unicode ("Apple M4 Pro/Max Performance Core 5"))
                Name (_DDN, "Apple M4 Pro/Max Performance Core 5")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0200)) { Return (0xF) } Else { Return (0x0) } }
            }
        }

        // 6 performance cores, cluster 2 (UIDs 10..15).
        Device (CL02) {
            Name (_HID, "ACPI0010")
            Name (_UID, 3)

            Device (C010) {
                Name (_HID, "ACPI0007")
                Name (_UID, 10)
                Name (_STR, Unicode ("Apple M4 Pro/Max Performance Core 6"))
                Name (_DDN, "Apple M4 Pro/Max Performance Core 6")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0400)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C011) {
                Name (_HID, "ACPI0007")
                Name (_UID, 11)
                Name (_STR, Unicode ("Apple M4 Pro/Max Performance Core 7"))
                Name (_DDN, "Apple M4 Pro/Max Performance Core 7")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0800)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C012) {
                Name (_HID, "ACPI0007")
                Name (_UID, 12)
                Name (_STR, Unicode ("Apple M4 Pro/Max Performance Core 8"))
                Name (_DDN, "Apple M4 Pro/Max Performance Core 8")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x1000)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C013) {
                Name (_HID, "ACPI0007")
                Name (_UID, 13)
                Name (_STR, Unicode ("Apple M4 Pro/Max Performance Core 9"))
                Name (_DDN, "Apple M4 Pro/Max Performance Core 9")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x2000)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C014) {
                Name (_HID, "ACPI0007")
                Name (_UID, 14)
                Name (_STR, Unicode ("Apple M4 Pro/Max Performance Core 10"))
                Name (_DDN, "Apple M4 Pro/Max Performance Core 10")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x4000)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C015) {
                Name (_HID, "ACPI0007")
                Name (_UID, 15)
                Name (_STR, Unicode ("Apple M4 Pro/Max Performance Core 11"))
                Name (_DDN, "Apple M4 Pro/Max Performance Core 11")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x8000)) { Return (0xF) } Else { Return (0x0) } }
            }
        }
    }
    }
}
