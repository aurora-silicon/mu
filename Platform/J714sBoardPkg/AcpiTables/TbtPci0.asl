// SPDX-License-Identifier: BSD-2-Clause-Patent
//
// J714s (MacBook Pro 14-inch, M5 Pro, T6050) PCIe Root Bridge (\_SB.PCI3)
// for Thunderbolt / USB4 Port 0 tunneled PCIe-C (/arm-io/apciec0).
//
// Uses _SEG=3 / _UID=3 (\_SB.PCI3) because _SEG=0 / _UID=0 (\_SB.PCI0) is
// occupied by the internal GL9755 SDXC card reader bridge.
// Backed by Aura EL2's guarded ECAM hook at 0x1C50000000 (buses 0..15) so
// early Windows pci.sys scans safely observe 0xFFFFFFFF before AppleUsb4.sys
// powers ATC0_PCIE, trains the tunneled link, and configures dart-apciec0.
// Gated in AcpiPlatformDxe by Aura EL2 J8MEDCAP bit 9.
//
// _PRT GSIVs 194..197 are verified free in the live J714s ADT.
//
DefinitionBlock ("TbtPci0.aml", "SSDT", 2, "AURORA", "J714TBT0", 1)
{
    External (\_SB, DeviceObj)

    Scope (\_SB)
    {
        Device (PCI3)
        {
            Name (_HID, EISAID ("PNP0A08"))
            Name (_CID, EISAID ("PNP0A03"))
            Name (_SEG, 0x03)
            Name (_BBN, Zero)
            Name (_UID, 0x03)
            Name (_CCA, One)

            Method (_CBA, 0, NotSerialized)
            {
                Return (0x0000001C50000000)
            }

            Name (_CRS, ResourceTemplate ()
            {
                WordBusNumber (ResourceProducer, MinFixed, MaxFixed, PosDecode,
                    0, 0, 15, 0, 16)
                QWordMemory (ResourceProducer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000000100000, 0x000000003FFFFFFF,
                    0x0000000A00000000, 0x000000003FF00000)
                QWordMemory (ResourceProducer, PosDecode, MinFixed, MaxFixed,
                    Prefetchable, ReadWrite, 0,
                    0x0000000800000000, 0x00000009FFFFFFFF,
                    0x0000000000000000, 0x0000000200000000)
            })

            Name (_PRT, Package ()
            {
                Package () { 0x0000FFFF, 0, 0, 194 },
                Package () { 0x0000FFFF, 1, 0, 195 },
                Package () { 0x0000FFFF, 2, 0, 196 },
                Package () { 0x0000FFFF, 3, 0, 197 }
            })

            Method (_STA, 0, NotSerialized)
            {
                Return (0x0F)
            }
        }
    }
}
