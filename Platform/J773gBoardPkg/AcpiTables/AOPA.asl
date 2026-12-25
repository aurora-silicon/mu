/** @file
  J773g (Mac16,10 / T8132 / M4 Mac mini) AOP Audio & Sensor Broker ACPI Table.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

DefinitionBlock ("AOPA.aml", "SSDT", 2, "AURORA", "J773AOPA", 0x00000001)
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
