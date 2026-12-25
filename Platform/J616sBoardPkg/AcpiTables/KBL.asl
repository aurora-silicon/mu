/** @file
  J616s (Mac16,7 / T6040 / M4 Pro) internal keyboard backlight (FPWM0) ACPI device.

  3-resource exact-register contract:
    0: /arm-io/pwm0 (FPWM0)       0x429040000 + 0x4000
    1: PMGR leaf ps_fpwm0         0x502280138 + 0x4
    2: PMGR parent ps_sio         0x502280120 + 0x4

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

DefinitionBlock ("KBL.aml", "SSDT", 0x02, "Apple", "J616KBL", 0x00000001)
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
          0x0000000429040000,
          0x0000000429043FFF,
          0x0000000000000000,
          0x0000000000004000
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite,
          0x0000000000000000,
          0x0000000502280138,
          0x000000050228013B,
          0x0000000000000000,
          0x0000000000000004
          )
        QWordMemory (
          ResourceConsumer, PosDecode, MinFixed, MaxFixed, NonCacheable, ReadWrite,
          0x0000000000000000,
          0x0000000502280120,
          0x0000000502280123,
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
