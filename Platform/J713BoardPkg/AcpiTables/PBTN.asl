/** @file
  J713 (Mac16,12 / T8132) SMC power button & lid switch devnode (NTAS0054).

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: MIT
**/

DefinitionBlock ("PBTN.aml", "SSDT", 0x02, "Apple", "J713PBTN", 0x00000001)
{
    Scope (\_SB)
    {
        Device (PBTN)
        {
            Name (_HID, "NTAS0054")
            Name (_UID, Zero)
            Name (_CRS, ResourceTemplate () { })
            Method (_STA, 0, NotSerialized)
            {
                Return (0x0F)
            }
        }
    }
}
