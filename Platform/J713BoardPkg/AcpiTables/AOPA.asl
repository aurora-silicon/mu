/** @file
  J713 (Mac16,12 / T8132 / M4) AOP Audio & Sensor Broker ACPI Table (NTAS0081).

  Addresses from live macOS 27.2 J713 ADT and t8132.dtsi:
    0: /arm-io/aop            0x390600000/+0x6C000 (ASC + mailbox +0x8000)
    1: /arm-io/aop SRAM       0x390C00000/+0x1E0000
    2: /arm-io/dart-aop       0x390F00000/+0xC000
    3: /arm-io/admac-leap-ns  0x393300000/+0x34000

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

DefinitionBlock ("AOPA.aml", "SSDT", 2, "AURORA", "J713AOPA", 0x00000001)
{
    Scope (\_SB)
    {
        Device (AOPA)
        {
            Name (_HID, "NTAS0081")
            Name (_UID, Zero)
            Name (_CCA, One)

            Name (_CRS, ResourceTemplate ()
            {
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000390600000, 0x000000039066BFFF, 0, 0x0006C000)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000390C00000, 0x0000000390DDFFFF, 0, 0x001E0000)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000390F00000, 0x0000000390F0BFFF, 0, 0x0000C000)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000393300000, 0x0000000393333FFF, 0, 0x00034000)
            })

            Method (_STA, 0, NotSerialized)
            {
                Return (0x0F)
            }
        }
    }
}
