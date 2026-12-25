/** @file
  Differentiated System Description Table for J713 (MacBook Air 13-inch, M4,
  Mac16,12 / T8132).

  Note:
    * Processor containers (\_SB.DIE0.CL00..CL01.C000..C009) and \_SB.PLPI are
      emitted by T8132FamilyPkg/AcpiTables/Cpus.asl; do not duplicate them here.
    * PCI0 / MCFG are gated by \_SB.PCEN (PcdApplePcieHandoffAcpiPolicy).
    * Internal NVMe (ANS0), Display (NTAS0070), DRT0 (NTAS0011), Battery (BAT0),
      and Type-C / USB4 (TYPC/USB4) SSDTs are installed dynamically by
      AcpiPlatformDxe.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#include <IndustryStandard/Acpi65.h>

DefinitionBlock ("DSDT.aml", "DSDT", 0x02, "Apple", "J713", 0x8132)
{
    Scope (\_SB)
    {
        // AcpiPlatformDxe sets AUSD for Aura's explicit no-USB policy, and sets
        // X0EN/X1EN from live guest ADT presence (proxy port stays hidden).
        Name (AUSD, Zero)
        Name (X0EN, Zero)
        Name (X1EN, Zero)

        // AcpiPlatformDxe sets PCEN once Aura has powered apcie and handed its
        // DART over (PcdApplePcieHandoffAcpiPolicy).
        Name (PCEN, Zero)

        Device (PWRB)
        {
            Name (_HID, EisaId ("PNP0C0C"))
            Name (_UID, Zero)
            Name (_STA, 0x0F)
        }

        //
        // PCI0 -- /arm-io/apcie (T8132 internal PCIe root complex).
        //   ADT reg[0]: ECAM 0x1CB0000000 (size 0x10000000)
        //   ADT ranges:
        //     0x02000000 bus 0x80000000 -> CPU 0xB80000000 size 0x40000000 (_TRA 0xB00000000)
        //     0x43000000 bus 0xBC0000000 -> CPU 0xBC0000000 size 0x20000000 (_TRA 0)
        //
        Device (PCI0)
        {
            Name (_HID, EISAID ("PNP0A08"))
            Name (_CID, EISAID ("PNP0A03"))
            Name (_SEG, Zero)
            Name (_BBN, Zero)
            Name (_UID, "PCI0")
            Name (_CCA, One)

            Method (_CBA, 0, NotSerialized)
            {
                Return (FixedPcdGet64 (PcdPciExpressBaseAddress))
            }

            Name (_CRS, ResourceTemplate ()
            {
                WordBusNumber (ResourceProducer, MinFixed, MaxFixed, PosDecode,
                    0, 0, 4, 0, 5)
                QWordMemory (ResourceProducer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x80000000, 0xBFFFFFFF, 0xB00000000, 0x40000000)
                QWordMemory (ResourceProducer, PosDecode, MinFixed, MaxFixed,
                    Prefetchable, ReadWrite, 0,
                    0x0000000BC0000000, 0x0000000BDFFFFFFF, 0, 0x20000000)
            })

            Method (_STA)
            {
                If (PCEN)
                {
                    Return (0x0F)
                }
                Return (Zero)
            }
        }

        // XHC0 -- /arm-io/usb-drd0 (0x402280000+0x11800, AIC 1279 -> GSIV 983)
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
                        ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                        NonCacheable, ReadWrite, 0,
                        0x0000000402280000, 0x00000004022917FF, 0, 0x0000000000011800
                        )
                    Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive)
                    {
                        983
                    }
                })
                Return (RBUF)
            }

            Method (_STA)
            {
                If (AUSD) { Return (Zero) }
                If (LNot (X0EN)) { Return (Zero) }
                Return (0x0F)
            }
        }

        // XHC1 -- /arm-io/usb-drd1 (0x40A280000+0x11800, AIC 1341 -> GSIV 984)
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
                        ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                        NonCacheable, ReadWrite, 0,
                        0x000000040A280000, 0x000000040A2917FF, 0, 0x0000000000011800
                        )
                    Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive)
                    {
                        984
                    }
                })
                Return (RBUF)
            }

            Method (_STA)
            {
                If (AUSD) { Return (Zero) }
                If (LNot (X1EN)) { Return (Zero) }
                Return (0x0F)
            }
        }

        // COM0 -- /arm-io/uart0 (0x3AD200000+0x1000, polled vUART under Aura HV).
        Device (COM0)
        {
            Name (_HID, "APPL8900")
            Name (_UID, Zero)

            Name (_CRS, ResourceTemplate ()
            {
                QWordMemory (
                    ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x00000003AD200000, 0x00000003AD200FFF, 0, 0x0000000000001000
                    )
            })

            Method (_STA)
            {
                Return (0x0F)
            }
        }
    }
}
