/** @file
  J616s (Mac16,7 / T6040 / M4 Pro) AOP Audio & Sensor Broker ACPI Table.

  Addresses from live macOS 26.6.2 J616s ADT and t604x.dtsi:
    0: /arm-io/aop            0x510600000/+0x6C000 (ASC + mailbox +0x8000)
    1: /arm-io/aop SRAM       0x510C00000/+0x2F0000
    2: /arm-io/dart-aop       0x510F00000/+0xC000
    3: /arm-io/admac-leap-ns  0x513300000/+0x34000

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

DefinitionBlock ("AOPA.aml", "SSDT", 2, "AURORA", "J616AOPA", 0x00000001)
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
                    0x0000000510600000, 0x000000051066BFFF, 0, 0x0006C000)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000510C00000, 0x0000000510EEFFFF, 0, 0x002F0000)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000510F00000, 0x0000000510F0BFFF, 0, 0x0000C000)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000513300000, 0x0000000513333FFF, 0, 0x00034000)
            })

            Method (_STA, 0, NotSerialized)
            {
                Return (0x0F)
            }
        }
    }
}
