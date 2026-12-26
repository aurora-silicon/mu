/** @file
  Differentiated System Description Table for J773g (Mac mini M4, Mac16,10 / T8132).

  Desktop board: no MTP/KBL/BAT0/LID0; exposes all four USB-DRD controllers
  (XHC0..XHC3, gated by AUSD and X0EN..X3EN) and PCEN-gated PCI0.
  Processor containers and \_SB.PLPI come from T8132FamilyPkg/AcpiTables/Cpus.asl.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#include <IndustryStandard/Acpi65.h>

DefinitionBlock ("DSDT.aml", "DSDT", 0x02, "Apple", "J773g", 0x8132)
{
    Scope (\_SB)
    {
        Name (AUSD, Zero)
        Name (X0EN, Zero)
        Name (X1EN, Zero)
        Name (X2EN, Zero)
        Name (X3EN, Zero)

        Name (PCEN, Zero)

        Device (PWRB)
        {
            Name (_HID, EisaId ("PNP0C0C"))
            Name (_UID, Zero)
            Name (_STA, 0x0F)
        }

        // PCI0 -- /arm-io/apcie (ECAM 0x1CB0000000, MMIO32 0xB80000000, MMIO64 0xBC0000000)
        Device (PCI0)
        {
            Name (_HID, EISAID ("PNP0A08"))
            Name (_CID, EISAID ("PNP0A03"))
            Name (_SEG, Zero)
            Name (_BBN, Zero)
            Name (_UID, "PCI0")
            Name (_CCA, One)

            Method (_CBA, 0, NotSerialized)
            {
                Return (FixedPcdGet64 (PcdPciExpressBaseAddress))
            }

            Name (_CRS, ResourceTemplate ()
            {
                WordBusNumber (ResourceProducer, MinFixed, MaxFixed, PosDecode,
                    0, 0, 4, 0, 5)
                QWordMemory (ResourceProducer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x80000000, 0xBFFFFFFF, 0xB00000000, 0x40000000)
                QWordMemory (ResourceProducer, PosDecode, MinFixed, MaxFixed,
                    Prefetchable, ReadWrite, 0,
                    0x0000000BC0000000, 0x0000000BDFFFFFFF, 0, 0x20000000)
            })

            Method (_STA)
            {
                If (PCEN)
                {
                    Return (0x0F)
                }
                Return (Zero)
            }
        }

        // XHC0 -- /arm-io/usb-drd0 (0x402280000+0x11800, AIC 1279 -> GSIV 983)
        Device (XHC0)
        {
            Name (_HID, "PNP0D15")
            Name (_UID, Zero)
            Name (_CCA, One)

            Method (_CRS, 0, Serialized)
            {
                Name (RBUF, ResourceTemplate ()
                {
                    QWordMemory (
                        ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                        NonCacheable, ReadWrite, 0,
                        0x0000000402280000, 0x00000004022917FF, 0, 0x0000000000011800
                        )
                    Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 983 }
                })
                Return (RBUF)
            }

            Method (_STA)
            {
                If (AUSD) { Return (Zero) }
                If (LNot (X0EN)) { Return (Zero) }
                Return (0x0F)
            }
        }

        // XHC1 -- /arm-io/usb-drd1 (0x40A280000+0x11800, AIC 1341 -> GSIV 984)
        Device (XHC1)
        {
            Name (_HID, "PNP0D15")
            Name (_UID, One)
            Name (_CCA, One)

            Method (_CRS, 0, Serialized)
            {
                Name (RBUF, ResourceTemplate ()
                {
                    QWordMemory (
                        ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                        NonCacheable, ReadWrite, 0,
                        0x000000040A280000, 0x000000040A2917FF, 0, 0x0000000000011800
                        )
                    Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 984 }
                })
                Return (RBUF)
            }

            Method (_STA)
            {
                If (AUSD) { Return (Zero) }
                If (LNot (X1EN)) { Return (Zero) }
                Return (0x0F)
            }
        }

        // XHC2 -- /arm-io/usb-drd2 (0x412280000+0x11800, AIC 1403 -> GSIV 985)
        Device (XHC2)
        {
            Name (_HID, "PNP0D15")
            Name (_UID, 2)
            Name (_CCA, One)

            Method (_CRS, 0, Serialized)
            {
                Name (RBUF, ResourceTemplate ()
                {
                    QWordMemory (
                        ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                        NonCacheable, ReadWrite, 0,
                        0x0000000412280000, 0x00000004122917FF, 0, 0x0000000000011800
                        )
                    Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 985 }
                })
                Return (RBUF)
            }

            Method (_STA)
            {
                If (AUSD) { Return (Zero) }
                If (LNot (X2EN)) { Return (Zero) }
                Return (0x0F)
            }
        }

        // XHC3 -- /arm-io/usb-drd3 (0x41A280000+0x11800, AIC 1465 -> GSIV 986)
        Device (XHC3)
        {
            Name (_HID, "PNP0D15")
            Name (_UID, 3)
            Name (_CCA, One)

            Method (_CRS, 0, Serialized)
            {
                Name (RBUF, ResourceTemplate ()
                {
                    QWordMemory (
                        ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                        NonCacheable, ReadWrite, 0,
                        0x000000041A280000, 0x000000041A2917FF, 0, 0x0000000000011800
                        )
                    Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 986 }
                })
                Return (RBUF)
            }

            Method (_STA)
            {
                If (AUSD) { Return (Zero) }
                If (LNot (X3EN)) { Return (Zero) }
                Return (0x0F)
            }
        }

        // COM0 -- /arm-io/uart0 (0x3AD200000+0x1000, polled vUART under Aura HV).
        Device (COM0)
        {
            Name (_HID, "APPL8900")
            Name (_UID, Zero)

            Name (_CRS, ResourceTemplate ()
            {
                QWordMemory (
                    ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x00000003AD200000, 0x00000003AD200FFF, 0, 0x0000000000001000
                    )
            })

            Method (_STA)
            {
                Return (0x0F)
            }
        }
    }
}
