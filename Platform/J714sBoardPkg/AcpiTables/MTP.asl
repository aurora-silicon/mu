/** @file
  J714s (Mac17,9 / T6050) MTP/DockChannel input transport ACPI device (NTAS0050).

  Addresses from live J714s ADT:
    /arm-io/dockchannel-mtp   reg[1] 0x294b14000 (irq/status)
                              reg[2] 0x294b30000 (FIFO-1 config)
                              reg[3] 0x294b34000 (FIFO-1 data)
                              interrupts = <660> (below 1024; no alias needed)
    /arm-io/mtp               reg[0] 0x294600000/+0x88000 (ASC wrap)
    /arm-io/dart-mtp/mapper-mtp  reg = 0

  Staging window: bus/guest IPA 0x1800000 -> CPU PA 0x10100000000 (1 MiB).

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

DefinitionBlock ("MTP.aml", "SSDT", 0x02, "Apple", "J714sMTP", 0x00000001)
{
  Scope (\_SB)
  {
    Device (MTP0)
    {
      Name (_HID, "NTAS0050")
      Name (_UID, Zero)
      Name (_CCA, One)

      Name (_CRS, ResourceTemplate ()
      {
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite,
          0x0000000000000000,
          0x0000000294B14000,
          0x0000000294B14FFF,
          0x0000000000000000,
          0x0000000000001000
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite,
          0x0000000000000000,
          0x0000000294B30000,
          0x0000000294B30FFF,
          0x0000000000000000,
          0x0000000000001000
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite,
          0x0000000000000000,
          0x0000000294B34000,
          0x0000000294B34FFF,
          0x0000000000000000,
          0x0000000000001000
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite,
          0x0000000000000000,
          0x0000000001800000,
          0x00000000018FFFFF,
          0x00000100FE800000,
          0x0000000000100000
          )
        Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 660 }
        //
        // J714s trackpad AFE reset (SMC pKW8('pcIO', 0x10000, 0x11c0000),
        // logical pin 28, active-low). On macOS 27.x MTP firmware (power
        // method 2), host-driven AFE reset via \_SB.SMCG is required around
        // firmware load and WillChange/HasChanged transitions.
        //
        GpioIo (Exclusive, PullNone, 0, 0, IoRestrictionOutputOnly,
          "\\_SB.SMCG", 0, ResourceConsumer, ,) { 28 }
      })

      Name (_STA, 0x0F)
    }
  }
}
