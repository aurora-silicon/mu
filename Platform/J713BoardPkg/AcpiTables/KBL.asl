/** @file
  J713 (Mac16,12 / T8132 / M4) internal keyboard backlight (FPWM1) ACPI device.

  Windows consumes two non-overlapping windows:
    0: /arm-io/fpwm1 register block (0x3AD044000 + 0x4000).
    1: PMGR leaf power-state register ps_fpwm1 (0x380700278 + 0x4).

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

DefinitionBlock ("KBL.aml", "SSDT", 0x02, "Apple", "J713KBL", 0x00000001)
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
          0x00000003AD044000,
          0x00000003AD047FFF,
          0x0000000000000000,
          0x0000000000004000
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite,
          0x0000000000000000,
          0x0000000380700278,
          0x000000038070027B,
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
