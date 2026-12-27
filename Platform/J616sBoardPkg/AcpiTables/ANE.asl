/** @file
  J616s (Mac16,7 / T6040 / M4 Pro) Apple Neural Engine (ANE0) ACPI device.

  Addresses and interrupts from live macOS 26.6.2 J616s ADT & t604x-pmgr.dtsi:
    /arm-io/ane0       0x484000000/+0x2000000, irq 1054 -> GSIV 978 (CSRT ALI2)
    /arm-io/dart-ane0  fault irq 1055 -> GSIV 977 (CSRT ALI2)
    pmgr               ps_ane_sys 0x5022803C0/+0x4
    pmgr_ane           ps_ane_mpm..base 0x50228C000/+0x20

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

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
          Package () { "ntasp,ane-soc-id", 0x6040 },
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
