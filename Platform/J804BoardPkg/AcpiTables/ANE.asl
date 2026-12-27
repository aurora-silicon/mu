// SPDX-License-Identifier: BSD-2-Clause-Patent
//
// J804 (MacBook Pro 14-inch, M6, T8152) Apple Neural Engine (H18, \_SB.ANE0,
// ACPI\AURAANE0, _CID AURA815A) SSDT. AppleAne discovers DART/PMGR/mailbox windows directly
// from the ADT; no Aura handoff page is required.
//
DefinitionBlock ("ANE.aml", "SSDT", 2, "AURORA", "J804ANE0", 1)
{
    Scope (\_SB)
    {
        Device (ANE0)
        {
            Name (_HID, "AURAANE0")
            Name (_CID, "AURA815A")
            Name (_UID, Zero)
            Name (_CCA, One)

            Name (_CRS, ResourceTemplate ()
            {
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000418000000, 0x000000041996FFFF, 0, 0x01970000)
                Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive, , , )
                {
                    788
                }
            })

            Name (_DSD, Package ()
            {
                ToUUID ("daffd814-6eba-4d8c-8a91-bc9bbf4aa301"),
                Package ()
                {
                    Package () { "ntasp,ane-soc-id", 0x8152 },
                    Package () { "ntasp,ane-type", 0x310 },
                    Package () { "ntasp,ane-hwx-subtype", 10 }
                }
            })

            Method (_STA, 0, NotSerialized)
            {
                Return (0x0F)
            }
        }
    }
}
