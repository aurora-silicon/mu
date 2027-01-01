// SPDX-License-Identifier: BSD-2-Clause-Patent
//
// J714s (MacBook Pro 14-inch, M5 Pro, T6050) PCIe Root Bridge (\_SB.PCI2)
// for Thunderbolt / USB4 Port 2 tunneled PCIe-C (/arm-io/apciec2).
//
// Backed by Aura EL2's guarded ECAM hook at 0x1C70000000 (buses 0..15) so
// early Windows pci.sys scans safely observe 0xFFFFFFFF before AppleUsb4.sys
// powers ATC2_PCIE, trains the tunneled link, and configures dart-apciec2.
// Gated in AcpiPlatformDxe by Aura EL2 J8MEDCAP bit 8.
//
// _PRT GSIVs 178..181 are verified free in the live J714s ADT.
//
DefinitionBlock ("TbtPci2.aml", "SSDT", 2, "AURORA", "J714TBT2", 1)
{
    External (\_SB, DeviceObj)

    Scope (\_SB)
    {
        Device (PCI2)
        {
            Name (_HID, EISAID ("PNP0A08"))
            Name (_CID, EISAID ("PNP0A03"))
            Name (_SEG, 0x02)
            Name (_BBN, Zero)
            Name (_UID, 0x02)
            Name (_CCA, One)

            Method (_CBA, 0, NotSerialized)
            {
                Return (0x0000001C70000000)
            }

            Name (_CRS, ResourceTemplate ()
            {
                WordBusNumber (ResourceProducer, MinFixed, MaxFixed, PosDecode,
                    0, 0, 15, 0, 16)
                QWordMemory (ResourceProducer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000000100000, 0x000000003FFFFFFF,
                    0x0000001200000000, 0x000000003FF00000)
                QWordMemory (ResourceProducer, PosDecode, MinFixed, MaxFixed,
                    Prefetchable, ReadWrite, 0,
                    0x0000001000000000, 0x00000011FFFFFFFF,
                    0x0000000000000000, 0x0000000200000000)
            })

            Name (_PRT, Package ()
            {
                Package () { 0x0000FFFF, 0, 0, 178 },
                Package () { 0x0000FFFF, 1, 0, 179 },
                Package () { 0x0000FFFF, 2, 0, 180 },
                Package () { 0x0000FFFF, 3, 0, 181 }
            })

            Method (_STA, 0, NotSerialized)
            {
                Return (0x0F)
            }
        }
    }
}
