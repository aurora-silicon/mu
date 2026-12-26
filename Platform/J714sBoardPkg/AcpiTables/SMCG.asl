/** @file
  J714s (Mac17,9 / T6050) SMC GPIO controller (NTAS0052).

  Addresses from live J714s ADT:
    /arm-io/smc               reg[0] 0x28c600000/+0x88000 (ASC + mailbox at +0x8000)
    /arm-io/smc/iop-smc-nub   region-base 0x28de00000 region-size 0x140000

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
          0x000000028C600000,
          0x000000028C60BFFF,
          0x0000000000000000,
          0x000000000000C000
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite,
          0x0000000000000000,
          0x000000028DE00000,
          0x000000028DF3FFFF,
          0x0000000000000000,
          0x0000000000140000
          )
      })

      Name (_DSD, Package ()
      {
        ToUUID ("daffd814-6eba-4d8c-8a91-bc9bbf4aa301"),
        Package ()
        {
          Package () { "ntasp,smc-asc-base", 0x000000028C600000 },
          Package () { "ntasp,smc-sram-base", 0x000000028DE00000 },
          Package () { "ntasp,smc-sram-size", 0x00140000 },
          Package () { "ntasp,smc-gpio-pin-afe-reset", 28 },
          Package () { "ntasp,smc-gpio-pin-stm-reset", 29 }
        }
      })
    }
  }
}
