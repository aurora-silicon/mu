/** @file
  J616c (Mac16,5 / T6041) SMC GPIO controller (NTAS0052).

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
          0x000000050C600000,
          0x000000050C60BFFF,
          0x0000000000000000,
          0x000000000000C000
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite,
          0x0000000000000000,
          0x000000050DE70000,
          0x000000050DF6FFFF,
          0x0000000000000000,
          0x0000000000100000
          )
      })

      Name (_DSD, Package ()
      {
        ToUUID ("daffd814-6eba-4d8c-8a91-bc9bbf4aa301"),
        Package ()
        {
          Package () { "ntasp,smc-asc-base", 0x000000050C600000 },
          Package () { "ntasp,smc-sram-base", 0x000000050DE70000 },
          Package () { "ntasp,smc-sram-size", 0x00100000 }
        }
      })
    }
  }
}
