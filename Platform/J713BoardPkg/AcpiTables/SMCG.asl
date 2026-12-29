/** @file
  J713 (Mac16,12 / T8132) SMC GPIO controller (NTAS0052).

  Addresses from live J713 ADT and t8132.dtsi:
    /arm-io/smc  ASC + mailbox 0x38C600000/+0xC000
                 SRAM          0x38DE00000/+0x100000
    /arm-io/dockchannel-mtp/mtp-transport/multi-touch
                 function-afe-reset pKW4('gP1c', 0x10000) -> pin 28
    /arm-io/dockchannel-mtp/mtp-transport/stm
                 function-stm-reset pKW4('gP1d', 0x10000) -> pin 29

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

DefinitionBlock ("SMCG.aml", "SSDT", 2, "NTASI ", "SMCGPIO ", 0x00000001)
{
  Scope (\_SB)
  {
    Device (SMCG)
    {
      Name (_HID, "NTAS0052")
      Name (_UID, Zero)
      Name (_CCA, Zero)

      Method (_STA, 0, NotSerialized)
      {
        Return (0x0F)
      }

      Name (_CRS, ResourceTemplate ()
      {
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite,
          0x0000000000000000,
          0x000000038C600000,
          0x000000038C60BFFF,
          0x0000000000000000,
          0x000000000000C000
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite,
          0x0000000000000000,
          0x000000038DE00000,
          0x000000038DEFFFFF,
          0x0000000000000000,
          0x0000000000100000
          )
      })

      Name (_DSD, Package ()
      {
        ToUUID ("daffd814-6eba-4d8c-8a91-bc9bbf4aa301"),
        Package ()
        {
          Package () { "ntasp,smc-asc-base", 0x000000038C600000 },
          Package () { "ntasp,smc-asc-size", 0x4000 },
          Package () { "ntasp,smc-mailbox-base", 0x000000038C608000 },
          Package () { "ntasp,smc-mailbox-size", 0x4000 },
          Package () { "ntasp,smc-sram-base", 0x000000038DE00000 },
          Package () { "ntasp,smc-sram-size", 0x00100000 },
          Package () { "ntasp,smc-rtkit-endpoint", 0x20 },
          Package () { "ntasp,smc-gpio-key-format", "gP%02x" },
          Package () { "ntasp,smc-gpio-cmd-output", 0x01000000 },
          Package () { "ntasp,smc-gpio-pin-afe-reset", 28 },
          Package () { "ntasp,smc-gpio-pin-stm-reset", 29 },
          Package () { "ntasp,preboot-owner", "iBoot" }
        }
      })
    }
  }
}
