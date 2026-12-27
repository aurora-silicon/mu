/** @file
  J773g (Mac16,10 / T8132 / M4 Mac mini) Apple Neural Engine (ANE0) ACPI device.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

DefinitionBlock ("ANE.aml", "SSDT", 2, "AURORA", "J773ANE0", 0x00000001)
{
  Scope (\_SB)
  {
    Device (ANE0)
    {
      Name (_HID, "AURAANE0")
      Name (_CID, "AURA8145")
      Name (_UID, Zero)
      Name (_CCA, One)

      Name (_CRS, ResourceTemplate ()
      {
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x0000000500000000, 0x0000000501FFFFFF, 0, 0x02000000
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x0000000380700570, 0x0000000380700573, 0, 0x00000004
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x000000038070C000, 0x000000038070C01F, 0, 0x00000020
          )
        Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive, , , )
        {
          629
        }
      })

      Name (_DSD, Package ()
      {
        ToUUID ("daffd814-6eba-4d8c-8a91-bc9bbf4aa301"),
        Package ()
        {
          Package () { "ntasp,ane-soc-id", 0x8132 },
          Package () { "ntasp,ane-pmgr-base", 0x380700000 },
          Package () { "ntasp,ane-secondary-gsiv", 642 },
          Package () { "ntasp,ane-dart-fault-gsiv", 630 }
        }
      })

      Method (_STA, 0, NotSerialized)
      {
        Return (0x0F)
      }
    }
  }
}
