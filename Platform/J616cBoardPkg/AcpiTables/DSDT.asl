/** @file
  Differentiated System Description Table for J616c (MacBook Pro 16-inch,
  M4 Max, Mac16,5 / T6041).

  Note:
    * Processor containers (\_SB.DIE0.CL00..CL02.C000..C015) and \_SB.PLPI are
      emitted by T6040FamilyPkg/AcpiTables/Cpus.asl; do not duplicate them here.
    * PCI0 / MCFG are gated by \_SB.PCEN (PcdApplePcieHandoffAcpiPolicy).

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#include <IndustryStandard/Acpi65.h>

#ifndef J616X_DSDT_OEM_TABLE_ID
#define J616X_DSDT_OEM_TABLE_ID  "J616c"
#endif
#ifndef J616X_DSDT_OEM_REVISION
#define J616X_DSDT_OEM_REVISION  0x6041
#endif

DefinitionBlock ("DSDT.aml", "DSDT", 0x02, "Apple", J616X_DSDT_OEM_TABLE_ID, J616X_DSDT_OEM_REVISION)
{
    Scope (\_SB)
    {
        Name (AUSD, Zero)
        Name (X0EN, Zero)
        Name (X1EN, Zero)
        Name (X2EN, Zero)
        Name (PCEN, Zero)

        Device (PWRB)
        {
            Name (_HID, EisaId ("PNP0C0C"))
            Name (_UID, Zero)
            Name (_STA, 0x0F)
        }

        // PCI0 -- /arm-io/apcie0 (ECAM 0x1CB0000000, MMIO32 0xB80000000, MMIO64 0xBC0000000)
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

        // XHC0 -- /arm-io/usb-drd0 (0x382280000+0x11800, AIC 1619 -> GSIV 994)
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
                        0x0000000382280000, 0x00000003822917FF, 0, 0x0000000000011800
                        )
                    Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 994 }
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

        // XHC1 -- /arm-io/usb-drd1 (0x38A280000+0x11800, AIC 1651 -> GSIV 993)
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
                        0x000000038A280000, 0x000000038A2917FF, 0, 0x0000000000011800
                        )
                    Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 993 }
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

        // XHC2 -- /arm-io/usb-drd2 (0x392280000+0x11800, AIC 1683 -> GSIV 992)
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
                        ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                        NonCacheable, ReadWrite, 0,
                        0x0000000392280000, 0x00000003922917FF, 0, 0x0000000000011800
                        )
                    Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) { 992 }
                })
                Return (RBUF)
            }

            Method (_STA)
            {
                If (AUSD) { Return (Zero) }
                If (LNot (X2EN)) { Return (Zero) }
                Return (0x0F)
            }
        }

        // COM0 -- /arm-io/uart0 (0x429200000+0x1000, polled vUART under Aura HV).
        Device (COM0)
        {
            Name (_HID, "APPL8900")
            Name (_UID, Zero)

            Name (_CRS, ResourceTemplate ()
            {
                QWordMemory (
                    ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000429200000, 0x0000000429200FFF, 0, 0x0000000000001000
                    )
            })

            Method (_STA)
            {
                Return (0x0F)
            }
        }
    }
}
