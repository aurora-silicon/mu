/** @file
  J714s (Mac17,9 / T6050 / M5 Pro) internal keyboard backlight (FPWM0) ACPI device.

  Windows consumes two non-overlapping windows:
    0: /arm-io/pwm0 register block (0x505040000 + 0x4000).
    1: PMGR leaf power-state register FPWM0 (0x2809002A8 + 0x4).

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

DefinitionBlock ("KBL.aml", "SSDT", 0x02, "Apple", "J714sKBL", 0x00000001)
{
  Scope (\_SB)
  {
    Device (KBL0)
    {
      Name (_HID, "NTAS0051")
      Name (_UID, Zero)
      Name (_CCA, One)

      Name (_CRS, ResourceTemplate ()
      {
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite,
          0x0000000000000000,
          0x0000000505040000,
          0x0000000505043FFF,
          0x0000000000000000,
          0x0000000000004000
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite,
          0x0000000000000000,
          0x00000002809002A8,
          0x00000002809002AB,
          0x0000000000000000,
          0x0000000000000004
          )
      })

      Name (_DSD, Package ()
      {
        ToUUID ("daffd814-6eba-4d8c-8a91-bc9bbf4aa301"),
        Package ()
        {
          Package () { "ntasp,kbl-pwm-clock-hz", 24000000 },
          Package () { "ntasp,kbl-pwm-period-ns", 40000 },
          Package () { "ntasp,kbl-max-brightness", 255 },
          Package () { "ntasp,preboot-owner", "none" },
          Package () { "ntasp,preboot-handoff-required", Zero }
        }
      })

      Method (_STA, 0, NotSerialized)
      {
        Return (0x0F)
      }
    }
  }
}
