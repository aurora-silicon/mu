/** @file
  J713 (Mac16,12 / T8132) MTP/DockChannel input transport ACPI device (NTAS0050).

  Addresses from live macOS 27.2 J713 ADT:
    /arm-io/dockchannel-mtp  reg[1] 0x394B14000 (irq/status)
                             reg[2] 0x394B30000 (FIFO-1 config)
                             reg[3] 0x394B34000 (FIFO-1 data)
                             interrupts = <1093> -> GSIV 981 via T8132 CSRT ALI2
    /arm-io/mtp              reg[0] 0x394600000/+0x88000 (mailbox +0x8000)
    /arm-io/dart-mtp         reg[0] 0x394800000/+0xC000
                             interrupts = <1091> -> GSIV 982 via T8132 CSRT ALI2
    /arm-io/dart-mtp/mapper-mtp  reg = 0

  OemTableId "J713MTP" ends in "MTP\0" at offset +4 per AppleMtpTableAdmitted().

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

DefinitionBlock ("MTP.aml", "SSDT", 0x02, "Apple", "J713MTP", 0x00000001)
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
          0x0000000394B14000,
          0x0000000394B14FFF,
          0x0000000000000000,
          0x0000000000001000
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite,
          0x0000000000000000,
          0x0000000394B30000,
          0x0000000394B30FFF,
          0x0000000000000000,
          0x0000000000001000
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite,
          0x0000000000000000,
          0x0000000394B34000,
          0x0000000394B34FFF,
          0x0000000000000000,
          0x0000000000001000
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite,
          0x0000000000000000,
          0x0000000001800000,
          0x00000000018FFFFF,
          0x000001010E800000,
          0x0000000000100000
          )
        Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 981 }
        //
        // afe-reset (SMC GPIO 28 = gP1c in live J713 ADT), served by
        // AppleSmcGpio on \_SB.SMCG. Matches J613/J815 power-method-2 layout.
        //
        GpioIo (Exclusive, PullNone, 0, 0, IoRestrictionOutputOnly,
          "\\_SB.SMCG", 0, ResourceConsumer)
        { 28 }
      })

      Name (_DSD, Package ()
      {
        ToUUID ("daffd814-6eba-4d8c-8a91-bc9bbf4aa301"),
        Package ()
        {
          Package () { "ntasp,dockchannel-fifo-index", One },
          Package () { "ntasp,dockchannel-fifo-size", 0x800 },
          Package () { "ntasp,mtp-asc-base", 0x0000000394600000 },
          Package () { "ntasp,mtp-asc-size", 0x4000 },
          Package () { "ntasp,mtp-mailbox-base", 0x0000000394608000 },
          Package () { "ntasp,mtp-mailbox-size", 0x4000 },
          Package () { "ntasp,mtp-dart-base", 0x0000000394800000 },
          Package () { "ntasp,mtp-dart-size", 0xC000 },
          Package () { "ntasp,mtp-dart-stream-id", Zero },
          Package () { "ntasp,mtp-dart-fault-gsiv", 982 },
          Package () { "ntasp,mtp-afe-reset-gpio", 28 },
          Package () { "ntasp,mtp-stm-reset-gpio", 29 },
          Package () { "ntasp,mtp-firmware-name", "apple/tpmtfw-j713.bin" },
          Package () { "ntasp,mtp-fw-staging-dva", 0x0000000001800000 },
          Package () { "ntasp,mtp-fw-staging-phys", 0x0000010110000000 },
          Package () { "ntasp,mtp-fw-staging-size", 0x100000 },
          Package () { "ntasp,preboot-owner", "m1n1" },
          Package () { "ntasp,preboot-handoff-required", One }
        }
      })

      Method (_STA, 0, NotSerialized)
      {
        Return (0x0F)
      }
    }
  }
}
