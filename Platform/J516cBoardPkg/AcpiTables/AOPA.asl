/** @file
  J516c (Mac15,9 / T6031 / M3 Max) AOP Internal Microphone Array ACPI Table.

  Publishes \_SB.AOPA (ACPI\NTAS0081) -> AppleAopAudio.sys, which owns the
  T6031 AOP coprocessor (HFDC-2400000 3-mic PDM array + admac-aop-audio ch 1)
  and brokers AOP sensors (las, accel, gyro, devmotion6, als, als-temp) to
  the resource-less \_SB.AOPS (ACPI\AURA8156 / AppleAopSensors.sys).

  Provenance: unredacted J516c macOS 27.2 (26B123) ADT (/arm-io/aop,
  /arm-io/dart-aop, /arm-io/admac-aop-audio).

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

DefinitionBlock ("AOPA.aml", "SSDT", 2, "AURORA", "J516AOPA", 0x00000001)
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
                // 0: AOP ASC + RTKit Mailbox (+0x8000)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x00000002A8400000, 0x00000002A846BFFF, 0, 0x0006C000)
                // 1: AOP SRAM (2.625 MiB)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x00000002A8C00000, 0x00000002A8E9FFFF, 0, 0x002A0000)
                // 2: DART-AOP (dart,t8110, 0x4000)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x00000002A8818000, 0x00000002A881BFFF, 0, 0x00004000)
                // 3: admac-aop-audio (admac,t6031, 0x34000)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x00000002A8980000, 0x00000002A89B3FFF, 0, 0x00034000)
            })

            Method (_STA, 0, NotSerialized)
            {
                Return (0x0F)
            }
        }
    }
}
