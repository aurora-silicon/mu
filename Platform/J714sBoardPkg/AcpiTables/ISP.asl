/** @file
  J714s (Mac17,9 / T6050 / M5 Pro) FaceTime HD camera ISP0 ACPI device.

  Addresses and interrupts from the live J714s ADT (/arm-io/isp0,
  /arm-io/dart-isp0, /arm-io/eic mmio-wd-isp, /arm-io/pmgr). Interrupt 513
  (IPC mailbox) and 531 (dart-isp0 fault) are below 1020 and identity-mapped
  in Aura's hv_aic_aliases_t6050[].

  Coprocessor window is 0x1604000 bytes (T6050 ISP17c), short of the secure
  route table at +0x1804000. PMGR group 1 windows avoid ANE_SYS (+0x3A8) and
  ANE_MPM/CPU/TDBASE (+0x3C0..+0x3D3) so AppleIsp and AppleAne bind without
  resource conflicts.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

DefinitionBlock ("ISP.aml", "SSDT", 2, "AURORA", "J714ISP0", 0x00000001)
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
        // 0: ISP0 coprocessor (T6050 ISP17c)
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x0000000580000000, 0x0000000581603FFF, 0, 0x01604000
          )
        // 1: ISP mailbox + scratch GPIO (+0x1d0) + mbox2 (+0x464)
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x0000000582924000, 0x0000000582924FFF, 0, 0x00001000
          )
        // 2: Capture watchdog (/arm-io/eic mmio-wd-isp)
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x00000005C3B50000, 0x00000005C3B57FFF, 0, 0x00008000
          )
        // 4: dart-isp0 reg[0]
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x00000005828C0000, 0x00000005828CBFFF, 0, 0x0000C000
          )
        // 5: dart-isp0 reg[1]
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x00000005828E0000, 0x00000005828EBFFF, 0, 0x0000C000
          )
        // 6: dart-isp0 reg[2]
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x0000000582900000, 0x000000058290BFFF, 0, 0x0000C000
          )
        // 7: dart-isp0 DAPF (reg[5])
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x00000005828D0000, 0x00000005828D3FFF, 0, 0x00004000
          )
        // 8: PMGR ISPSENS0 (exact 4-byte slot)
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x0000000280900100, 0x0000000280900103, 0, 0x00000004
          )
        // 9: PMGR ISP_SYS (exact 4-byte slot; avoids ANE_SYS at +0x3A8)
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x00000002809003A0, 0x00000002809003A3, 0, 0x00000004
          )
        // 10: PMGR ISP_CPU / ISP_FE (+0x3B0..+0x3BF; avoids ANE at +0x3C0..+0x3D3)
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x00000002809003B0, 0x00000002809003BF, 0, 0x00000010
          )
        // 11: PMGR DPRX / ISP_SECURE / ISP_BE / ISP_CLR (+0x3D8..+0x3F3)
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite, 0,
          0x00000002809003D8, 0x00000002809003F3, 0, 0x0000001C
          )
        Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive, , , )
        {
          513
        }
      })

      Name (_DSD, Package ()
      {
        ToUUID ("daffd814-6eba-4d8c-8a91-bc9bbf4aa301"),
        Package ()
        {
          Package () { "ntasp,isp-platform-id", 0x74 },
          Package () { "ntasp,isp-cam-connections-scheme", 0x10 },
          Package () { "ntasp,isp-dart-vm-size", 0xDE000000 },
          Package () { "ntasp,isp-pmgr-base", 0x280900000 },
          Package () { "ntasp,isp-dart-fault-gsiv", 531 }
        }
      })

      Method (_STA, 0, NotSerialized)
      {
        Return (0x0F)
      }
    }
  }
}
