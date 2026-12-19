// SPDX-License-Identifier: BSD-2-Clause-Patent
//
// J514s (MacBook Pro 14-inch, M3 Pro, T6030) Touch ID biometric SSDT
// (\_SB.MESA, ACPI\NTAS00B0). Gated in AcpiPlatformDxe by J8MEDCAP bit 2.
//
// Windows:
//   0: SEP post-office mailbox alias (Aura emulates on T6030 ASC v6 @ 0x29E408000)
//   1: SPI2 controller (spi-1,spimc @ 0x289108000)
//   2: Mesa GPIO/PMGR alias (+0x00 NUB pin 33, +0x04 AP pin 200, +0x08 ps_spi_p, +0x0C ps_spi2)
//   3: 64 KiB RO handoff region (struct j804_mesa_handoff + lpol + ibot + XARTWIN1)
//   4: 4 MiB NC SEP DMA arena (mapped in dart-sep SID 0 at DVA 0x10000004000)
//
DefinitionBlock ("MESA.aml", "SSDT", 2, "AURORA", "J804MES0", 1)
{
    Scope (\_SB)
    {
        Device (MESA)
        {
            Name (_HID, "NTAS00B0")
            Name (_UID, Zero)
            Name (_CCA, One)
            Name (_STA, 0x0F)

            Name (_CRS, ResourceTemplate ()
            {
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000F70024000, 0x0000000F70027FFF, 0, 0x00004000)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000289108000, 0x000000028910BFFF, 0, 0x00004000)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000F70028000, 0x0000000F7002BFFF, 0, 0x00004000)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadOnly, 0,
                    0x0000000F70014000, 0x0000000F70023FFF, 0, 0x00010000)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000F81000000, 0x0000000F813FFFFF, 0, 0x00400000)
            })

            Name (_DSD, Package ()
            {
                ToUUID ("daffd814-6eba-4d8c-8a91-bc9bbf4aa301"),
                Package ()
                {
                    Package () { "ntasp,soc", "t6030" },
                    Package () { "ntasp,board", "j514s" }
                }
            })
        }
    }
}
