/** @file
  J616c (Mac16,5 / T6041 / M4 Max) FaceTime HD camera ISP0 ACPI device.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

DefinitionBlock ("ISP.aml", "SSDT", 2, "AURORA", "J616ISP0", 0x00000001)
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
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x0000000580000000, 0x0000000581800FFF, 0, 0x01801000
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x00000005828C0000, 0x00000005828CBFFF, 0, 0x0000C000
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x00000005828E0000, 0x00000005828EBFFF, 0, 0x0000C000
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x0000000582900000, 0x000000058290BFFF, 0, 0x0000C000
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x00000005828D0000, 0x00000005828D3FFF, 0, 0x00004000
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x0000000502280378, 0x000000050228037B, 0, 0x00000004
          )
        Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive, , , )
        {
          646
        }
      })

      Name (_DSD, Package ()
      {
        ToUUID ("daffd814-6eba-4d8c-8a91-bc9bbf4aa301"),
        Package ()
        {
          Package () { "ntasp,isp-pmgr-base", 0x502280000 },
          Package () { "ntasp,isp-dart-fault-gsiv", 664 }
        }
      })

      Method (_STA, 0, NotSerialized)
      {
        Return (0x0F)
      }
    }
  }
}
