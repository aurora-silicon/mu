/** @file
  J616c (Mac16,5 / T6041 / M4 Max) Apple Neural Engine (ANE0) ACPI device.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

#ifndef J616X_ANE_SOC_ID
#define J616X_ANE_SOC_ID  0x6041
#endif

DefinitionBlock ("ANE.aml", "SSDT", 2, "AURORA", "J616ANE0", 0x00000001)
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
          0x0000000484000000, 0x0000000485FFFFFF, 0, 0x02000000
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x00000005022803C0, 0x00000005022803C3, 0, 0x00000004
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x000000050228C000, 0x000000050228C01F, 0, 0x00000020
          )
        Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive, , , )
        {
          978
        }
      })

      Name (_DSD, Package ()
      {
        ToUUID ("daffd814-6eba-4d8c-8a91-bc9bbf4aa301"),
        Package ()
        {
          Package () { "ntasp,ane-soc-id", J616X_ANE_SOC_ID },
          Package () { "ntasp,ane-pmgr-base", 0x502280000 },
          Package () { "ntasp,ane-dart-fault-gsiv", 977 }
        }
      })

      Method (_STA, 0, NotSerialized)
      {
        Return (0x0F)
      }
    }
  }
}
