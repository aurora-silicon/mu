/** @file
  Processor containers for the Apple T810X (Apple M1 / T8103) family.

  8 cores (4 Icestorm E-cores + 4 Firestorm P-cores) in 2 clusters across 1 die.
  \_SB.DIE0.CMAS is patched by AcpiPlatformDxe from the live ADT /cpus so
  subset boots never expose phantom ACPI0007 processors.

  Emitted as a SoC-level SSDT rather than in board DSDTs so every T810X board
  (including GenericBoardPkg consumers such as iMac24Late2021 / J456 and
  iMac24Late2021TwoPort / J457) ships valid ACPI0007 processor objects with
  matching MADT/PPTT UIDs (0..7) and FFixedHW PSCI 1.1 _LPI states.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

DefinitionBlock ("Cpus.aml", "SSDT", 0x02, "Apple", "T810XCPU", 0x8103) {
    Scope (\_SB) {
    // Per-processor low power states (PSCI 1.1 FFixedHW).
#include <Acpi/AppleLpiStates.asi>

    Device (DIE0) {
        Name (_HID, "ACPI0010")
        Name (_UID, 0)
        // Bitmask of ADT-present processor UIDs (0..7), patched by AcpiPlatformDxe.
        Name (CMAS, 0x00FF)

        // 4 efficiency cores (Icestorm), cluster 0.
        Device (CL00) {
            Name (_HID, "ACPI0010")
            Name (_UID, 1)

            Device (C000) {
                Name (_HID, "ACPI0007")
                Name (_UID, 0)
                Name (_STR, Unicode ("Apple M1 Efficiency Core 0"))
                Name (_DDN, "Apple M1 Efficiency Core 0")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0001)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C001) {
                Name (_HID, "ACPI0007")
                Name (_UID, 1)
                Name (_STR, Unicode ("Apple M1 Efficiency Core 1"))
                Name (_DDN, "Apple M1 Efficiency Core 1")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0002)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C002) {
                Name (_HID, "ACPI0007")
                Name (_UID, 2)
                Name (_STR, Unicode ("Apple M1 Efficiency Core 2"))
                Name (_DDN, "Apple M1 Efficiency Core 2")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0004)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C003) {
                Name (_HID, "ACPI0007")
                Name (_UID, 3)
                Name (_STR, Unicode ("Apple M1 Efficiency Core 3"))
                Name (_DDN, "Apple M1 Efficiency Core 3")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0008)) { Return (0xF) } Else { Return (0x0) } }
            }
        }

        // 4 performance cores (Firestorm), cluster 1.
        Device (CL01) {
            Name (_HID, "ACPI0010")
            Name (_UID, 2)

            Device (C004) {
                Name (_HID, "ACPI0007")
                Name (_UID, 4)
                Name (_STR, Unicode ("Apple M1 Performance Core 0"))
                Name (_DDN, "Apple M1 Performance Core 0")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0010)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C005) {
                Name (_HID, "ACPI0007")
                Name (_UID, 5)
                Name (_STR, Unicode ("Apple M1 Performance Core 1"))
                Name (_DDN, "Apple M1 Performance Core 1")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0020)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C006) {
                Name (_HID, "ACPI0007")
                Name (_UID, 6)
                Name (_STR, Unicode ("Apple M1 Performance Core 2"))
                Name (_DDN, "Apple M1 Performance Core 2")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0040)) { Return (0xF) } Else { Return (0x0) } }
            }

            Device (C007) {
                Name (_HID, "ACPI0007")
                Name (_UID, 7)
                Name (_STR, Unicode ("Apple M1 Performance Core 3"))
                Name (_DDN, "Apple M1 Performance Core 3")
                Method (_LPI, 0, NotSerialized) { Return (PLPI) }
                Method (_STA) { If (And (\_SB.DIE0.CMAS, 0x0080)) { Return (0xF) } Else { Return (0x0) } }
            }
        }
    }
    }
}
