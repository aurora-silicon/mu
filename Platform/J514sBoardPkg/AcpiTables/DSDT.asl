/** @file
  Differentiated System Description Table for J514s (MacBook Pro 14-inch,
  M3 Pro, Mac15,6 / T6030, Board-ID 0x04).

  All MMIO apertures and interrupt numbers below come directly from the live
  macOS 27.3 J514s ADT and match T6030FamilyPkg CSRT.aslc and Aura's
  hv_aic_aliases_t6030[].

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#include <IndustryStandard/Acpi65.h>

DefinitionBlock ("DSDT.aml", "DSDT", 0x02, "Apple", "J514s", 0x6030)
{
    Scope (\_SB)
    {
        //
        // AcpiPlatformDxe sets AUSD for Aura's explicit no-USB policy, and sets
        // X0EN/X1EN/X2EN from live guest ADT presence (proxy port stays hidden).
        //
        Name (AUSD, Zero)
        Name (X0EN, Zero)
        Name (X1EN, Zero)
        Name (X2EN, Zero)

        //
        // XHC0 -- /arm-io/usb-drd0 (Type-C port 1, left-rear).
        //   ADT reg[0] = 0x702280000, size = 0x11800
        //   ADT interrupts[0] = 1087 -> published GSIV 997 via CSRT ALI2 & Aura
        //
        Device (XHC0)
        {
            Name (_HID, "PNP0D15")
            Name (_UID, Zero)
            Name (_CCA, One)

            Method (_CRS, 0, Serialized)
            {
                Name (RBUF, ResourceTemplate ()
                {
                    QWordMemory (
                        ResourceConsumer,
                        PosDecode,
                        MinFixed,
                        MaxFixed,
                        NonCacheable,
                        ReadWrite,
                        0,
                        0x0000000702280000,
                        0x00000007022917FF,
                        0,
                        0x0000000000011800
                        )
                    Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive)
                    {
                        997
                    }
                })
                Return (RBUF)
            }

            Method (_STA)
            {
                If (AUSD)
                {
                    Return (Zero)
                }
                If (LNot (X0EN))
                {
                    Return (Zero)
                }
                Return (0x0F)
            }
        }

        //
        // XHC1 -- /arm-io/usb-drd1 (Type-C port 2, left-front).
        //   ADT reg[0] = 0xB02280000, size = 0x11800
        //   ADT interrupts[0] = 1145 -> published GSIV 995 via CSRT ALI2 & Aura
        //
        Device (XHC1)
        {
            Name (_HID, "PNP0D15")
            Name (_UID, One)
            Name (_CCA, One)

            Method (_CRS, 0, Serialized)
            {
                Name (RBUF, ResourceTemplate ()
                {
                    QWordMemory (
                        ResourceConsumer,
                        PosDecode,
                        MinFixed,
                        MaxFixed,
                        NonCacheable,
                        ReadWrite,
                        0,
                        0x0000000B02280000,
                        0x0000000B022917FF,
                        0,
                        0x0000000000011800
                        )
                    Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive)
                    {
                        995
                    }
                })
                Return (RBUF)
            }

            Method (_STA)
            {
                If (AUSD)
                {
                    Return (Zero)
                }
                If (LNot (X1EN))
                {
                    Return (Zero)
                }
                Return (0x0F)
            }
        }

        //
        // XHC2 -- /arm-io/usb-drd2 (Type-C port 3, right side).
        //   ADT reg[0] = 0xF02280000, size = 0x11800
        //   ADT interrupts[0] = 1203 -> published GSIV 994 via CSRT ALI2 & Aura
        //
        Device (XHC2)
        {
            Name (_HID, "PNP0D15")
            Name (_UID, 2)
            Name (_CCA, One)

            Method (_CRS, 0, Serialized)
            {
                Name (RBUF, ResourceTemplate ()
                {
                    QWordMemory (
                        ResourceConsumer,
                        PosDecode,
                        MinFixed,
                        MaxFixed,
                        NonCacheable,
                        ReadWrite,
                        0,
                        0x0000000F02280000,
                        0x0000000F022917FF,
                        0,
                        0x0000000000011800
                        )
                    Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive)
                    {
                        994
                    }
                })
                Return (RBUF)
            }

            Method (_STA)
            {
                If (AUSD)
                {
                    Return (Zero)
                }
                If (LNot (X2EN))
                {
                    Return (Zero)
                }
                Return (0x0F)
            }
        }

        //
        // COM0 -- /arm-io/uart0 (Samsung S5L UART, trapped by Aura as VUART).
        //   ADT reg[0] = 0x289200000, size = 0x4000
        //   Polled TX/RX: no interrupt descriptor required by AppleSerial.
        //
        Device (COM0)
        {
            Name (_HID, "APPL8900")
            Name (_UID, Zero)

            Name (_CRS, ResourceTemplate ()
            {
                QWordMemory (
                    ResourceConsumer,
                    PosDecode,
                    MinFixed,
                    MaxFixed,
                    NonCacheable,
                    ReadWrite,
                    0,
                    0x0000000289200000,
                    0x0000000289203FFF,
                    0,
                    0x0000000000004000
                    )
            })

            Method (_STA)
            {
                Return (0x0F)
            }
        }
    }
}
