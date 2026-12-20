// SPDX-License-Identifier: BSD-2-Clause-Patent
//
// J714s (MacBook Pro 14-inch, M5 Pro, T6050) PCIe Root Bridge (\_SB.PCI0)
// for the Genesys Logic GL9755 SDXC card reader (apcie0 port 1).
//
// Backed by Aura EL2's synthetic bus-0 ECAM hook at 0xF90000000 (00:00.0 ->
// physical 02:00.0) and a 1 MiB BAR window above N1's reservation
// (bus 0x81000000..0x810FFFFF, CPU 0xB81000000..0xB810FFFFF).
// Gated in AcpiPlatformDxe by Aura EL2 J8MEDCAP bit 3.
//
// _PRT GSIVs 148..151 are verified free in the live J714s ADT.
//
DefinitionBlock ("SDXC.aml", "SSDT", 2, "AURORA", "J714SDXC", 1)
{
    External (\_SB, DeviceObj)

    Scope (\_SB)
    {
        Device (PCI0)
        {
            Name (_HID, EISAID ("PNP0A08"))
            Name (_CID, EISAID ("PNP0A03"))
            Name (_SEG, Zero)
            Name (_BBN, Zero)
            Name (_UID, Zero)
            Name (_CCA, One)

            Method (_CBA, 0, NotSerialized)
            {
                Return (0x0000000F90000000)
            }

            Name (_CRS, ResourceTemplate ()
            {
                WordBusNumber (ResourceProducer, MinFixed, MaxFixed, PosDecode,
                    0, 0, 0, 0, 1)
                QWordMemory (ResourceProducer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000081000000, 0x00000000810FFFFF,
                    0x0000000B00000000, 0x0000000000100000)
            })

            Name (_PRT, Package ()
            {
                Package () { 0x0000FFFF, 0, 0, 148 },
                Package () { 0x0000FFFF, 1, 0, 149 },
                Package () { 0x0000FFFF, 2, 0, 150 },
                Package () { 0x0000FFFF, 3, 0, 151 }
            })

            Method (_STA, 0, NotSerialized)
            {
                Return (0x0F)
            }
        }
    }
}
