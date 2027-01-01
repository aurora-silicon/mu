// SPDX-License-Identifier: BSD-2-Clause-Patent
//
// J714s (MacBook Pro 14-inch, M5 Pro, T6050) PCIe Root Bridge (\_SB.PCI1)
// for Thunderbolt / USB4 Port 1 tunneled PCIe-C (/arm-io/apciec1).
//
// Backed by Aura EL2's guarded ECAM hook at 0x1C60000000 (buses 0..15) so
// early Windows pci.sys scans safely observe 0xFFFFFFFF before AppleUsb4.sys
// powers ATC1_PCIE, trains the tunneled link, and configures dart-apciec1.
// Gated in AcpiPlatformDxe by Aura EL2 J8MEDCAP bit 7.
//
// _PRT GSIVs 162..165 are verified free in the live J714s ADT.
//
DefinitionBlock ("TbtPci1.aml", "SSDT", 2, "AURORA", "J714TBT1", 1)
{
    External (\_SB, DeviceObj)

    Scope (\_SB)
    {
        Device (PCI1)
        {
            Name (_HID, EISAID ("PNP0A08"))
            Name (_CID, EISAID ("PNP0A03"))
            Name (_SEG, One)
            Name (_BBN, Zero)
            Name (_UID, One)
            Name (_CCA, One)

            Method (_CBA, 0, NotSerialized)
            {
                Return (0x0000001C60000000)
            }

            Name (_CRS, ResourceTemplate ()
            {
                WordBusNumber (ResourceProducer, MinFixed, MaxFixed, PosDecode,
                    0, 0, 15, 0, 16)
                QWordMemory (ResourceProducer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000000100000, 0x000000003FFFFFFF,
                    0x0000000E00000000, 0x000000003FF00000)
                QWordMemory (ResourceProducer, PosDecode, MinFixed, MaxFixed,
                    Prefetchable, ReadWrite, 0,
                    0x0000000C00000000, 0x0000000DFFFFFFFF,
                    0x0000000000000000, 0x0000000200000000)
            })

            Name (_PRT, Package ()
            {
                Package () { 0x0000FFFF, 0, 0, 162 },
                Package () { 0x0000FFFF, 1, 0, 163 },
                Package () { 0x0000FFFF, 2, 0, 164 },
                Package () { 0x0000FFFF, 3, 0, 165 }
            })

            Method (_STA, 0, NotSerialized)
            {
                Return (0x0F)
            }
        }
    }
}
