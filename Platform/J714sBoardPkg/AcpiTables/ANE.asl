/** @file
  J714s (Mac17,9 / T6050 / M5 Pro) Apple Neural Engine (ANE0) ACPI device.

  Addresses and interrupts from the live J714s ADT (/arm-io/ane0, /arm-io/pmgr).
  Interrupts 954/967 (engine) and 955 (dart-ane0) are below 1024 and
  identity-mapped in Aura's hv_aic_aliases_t6050[].

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

DefinitionBlock ("ANE.aml", "SSDT", 2, "AURORA", "J714ANE0", 0x00000001)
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
        // 0: ANE0 register aperture (/arm-io/ane0 reg[0])
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x0000000508000000, 0x0000000509FFFFFF, 0, 0x02000000
          )
        // 1: PMGR ANE_SYS (exact 4-byte slot)
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x00000002809003A8, 0x00000002809003AB, 0, 0x00000004
          )
        // 2: PMGR ANE_MPM / ANE_CPU / ANE_TDBASE block (stops before ISP DPRX at +0x3D8)
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x00000002809003C0, 0x00000002809003D3, 0, 0x00000014
          )
        Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive, , , )
        {
          954
        }
      })

      Name (_DSD, Package ()
      {
        ToUUID ("daffd814-6eba-4d8c-8a91-bc9bbf4aa301"),
        Package ()
        {
          Package () { "ntasp,ane-soc-id", 0x6050 },
          Package () { "ntasp,ane-pmgr-base", 0x280900000 },
          Package () { "ntasp,ane-secondary-gsiv", 967 },
          Package () { "ntasp,ane-dart-fault-gsiv", 955 }
        }
      })

      Method (_STA, 0, NotSerialized)
      {
        Return (0x0F)
      }
    }
  }
}
