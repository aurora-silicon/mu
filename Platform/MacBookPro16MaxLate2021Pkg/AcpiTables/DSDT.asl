/** @file
  Differentiated System Description Table for the MacBook Pro (16-inch,
  M1 Max, 2021), J316c.

  T6001 has these blocks at the same addresses as T6000. From this Mac's ADT
  and Asahi's t600x device tree:

    SPI3 controller   0x39b10c000, length 0x4000
    AP GPIO           0x39b028000, length 0x4000
    NUB GPIO          0x2921f0000, length 0x4000
    keyboard ready    NUB GPIO 6, IRQ group 0 -> AIC 623 (published as GSIV 623)
    SPI3 interrupt    AIC 1109    -> published as GSIV 40 (CSRT 40 -> 1109)
    usb-drd2 xHCI     0xf02280000, length 0xff00
                      AIC 1224    -> published as GSIV 39 (CSRT 39 -> 1224)
    UART0             0x39b200000, length 0x1000
                      AIC 1097    -> published as GSIV 47 (CSRT 47 -> 1097)

  NTAS0001 is the AppleSpi3Diag/AppleSpiHid devnode. The driver matches the
  three windows by physical address and requires exactly two interrupts. Aura
  powers SPI3 and both GPIO blocks before Mu runs.

  XHC2 is the right-hand USB-C port. The left-hand ports (usb-drd0 and
  usb-drd1) are not described: the T600X CSRT has no alias for their interrupts.

  There is no PCIe root bridge. Aura powers the apcie complex down before Mu
  runs, and reading its config space unpowered faults.

  ANS/NVMe and the battery are published by AcpiPlatformDxe from the live ADT.
  The processor containers come from the SoC family package (Cpus.asl).

 * Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

DefinitionBlock ("DSDT.aml", "DSDT", 0x02, "Apple", "J316C", 0x00000001) {
    Scope (\_SB) {
        Device (SPI3) {
            Name (_HID, "NTAS0001")
            Name (_UID, Zero)
            Name (_CCA, One)
            Name (_STA, 0x0F)

            Name (_CRS, ResourceTemplate () {
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x000000039B10C000, 0x000000039B10FFFF, 0,
                    0x0000000000004000)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x000000039B028000, 0x000000039B02BFFF, 0,
                    0x0000000000004000)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x00000002921F0000, 0x00000002921F3FFF, 0,
                    0x0000000000004000)
                Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive, , , ) { 623 }
                Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive, , , ) { 40 }
            })
        }

#if NTASI_ENABLE_XHC2
        Device (XHC2) {
            Name (_HID, "PNP0D15")
            Name (_UID, 0x02)
            Name (_CCA, One)
            Name (_STA, 0x0F)

            Name (_CRS, ResourceTemplate () {
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000F02280000, 0x0000000F0228FEFF, 0,
                    0x000000000000FF00)
                Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 39 }
            })
        }
#endif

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
                    0x000000039B200000,
                    0x000000039B200FFF,
                    0x0000000000000000,
                    0x0000000000001000
                )
                Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 47 }
            })
            Method (_STA) {
                Return (0x0F)
            }
        }
    }
}
