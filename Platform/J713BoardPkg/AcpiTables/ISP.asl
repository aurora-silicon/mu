/** @file
  J713 (Mac16,12 / T8132 / M4) FaceTime HD camera ISP0 ACPI device.

  Addresses and interrupts from live macOS 27.2 J713 ADT & t8132-pmgr.dtsi:
    /arm-io/isp       0x48C000000/+0x1801000 (stops short of +0x1804000), irq 369
    /arm-io/dart-isp  reg[0..2] 0x48E8C0000/0x48E8E0000/0x48E900000 (+0xC000),
                      reg[5] DAPF 0x48E8D0000/+0x4000, fault irq 387
    pmgr              ps_isp_sys 0x380700530/+0x4

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

DefinitionBlock ("ISP.aml", "SSDT", 2, "AURORA", "J713ISP0", 0x00000001)
{
  Scope (\_SB)
  {
    Device (ISP0)
    {
      Name (_HID, "AURAISP0")
      Name (_CID, Package () { "AURA8190", "NTAS0090" })
      Name (_UID, Zero)
      Name (_CCA, One)

      Name (_CRS, ResourceTemplate ()
      {
        // 0: ISP coprocessor (stops short of +0x1804000)
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x000000048C000000, 0x000000048D800FFF, 0, 0x01801000
          )
        // 1: dart-isp reg[0]
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x000000048E8C0000, 0x000000048E8CBFFF, 0, 0x0000C000
          )
        // 2: dart-isp reg[1]
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x000000048E8E0000, 0x000000048E8EBFFF, 0, 0x0000C000
          )
        // 3: dart-isp reg[2]
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x000000048E900000, 0x000000048E90BFFF, 0, 0x0000C000
          )
        // 4: dart-isp DAPF (reg[5])
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x000000048E8D0000, 0x000000048E8D3FFF, 0, 0x00004000
          )
        // 5: PMGR ISP_SYS (exact 4-byte slot)
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x0000000380700530, 0x0000000380700533, 0, 0x00000004
          )
        Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive, , , )
        {
          369
        }
      })

      Name (_DSD, Package ()
      {
        ToUUID ("daffd814-6eba-4d8c-8a91-bc9bbf4aa301"),
        Package ()
        {
          Package () { "ntasp,isp-pmgr-base", 0x380700000 },
          Package () { "ntasp,isp-dart-fault-gsiv", 387 }
        }
      })

      Method (_STA, 0, NotSerialized)
      {
        Return (0x0F)
      }
    }
  }
}
