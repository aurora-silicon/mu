/**
 * Copyright (c) 2023, amarioguy (AppleWOA authors).
 * 
 * Module Name:
 *     DSDT.asl
 * 
 * Abstract:
 *     Differentiated System Description Table. This source file implements the DSDT table
 *     for the MacBook Pro (Late 2020) platform.
 * 
 * Environment:
 *     UEFI firmware/runtime services.
 * 
 * License:
 *     SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
 * 
 **/
#include <IndustryStandard/Acpi65.h>

 DefinitionBlock("DSDT.aml", "DSDT", 0x02, "Apple", "J293", 0x8103) {
    Scope(\_SB) {
        //
        // Processor containers (\_SB.DIE0.CL00..CL01.C000..C007) and \_SB.PLPI
        // are emitted by T810XFamilyPkg/AcpiTables/Cpus.asl; do not duplicate
        // them here.
        //

        /*
        Device (XHC0) {
            Name (_HID, "PNP0D15")
            Name (_UID, One)
            Name (_CCA, One)

            Method (_CRS, 0, Serialized) {
                Name (RBUF, ResourceTemplate () {
                    QWordMemory (
                        ResourceConsumer,     // ResourceUsage
                        PosDecode,            // Decode
                        MinFixed,             // IsMinFixed
                        MaxFixed,             // IsMaxFixed
                        NonCacheable,         // Cacheable
                        ReadWrite,            // ReadAndWrite
                        0,                    // AddressGranularity - GRA
                        0x382280000,          // AddressMinimum - MIN
                        0x38237FFFF,          // AddressMaximum - MAX
                        0,                    // AddressTranslation - TRA
                        0x100000              // RangeLength - LEN
                        )
                    Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) {
                        777
                    }
                })
                Return (RBUF)
            }

            Method (_STA) {
                Return (0xF)
            }
        }
        */

        Device (XHC1) {
            Name (_HID, "PNP0D15")
            Name (_UID, One)
            Name (_CCA, One)

            Method (_CRS, 0, Serialized) {
                Name (RBUF, ResourceTemplate () {
                    QWordMemory (
                        ResourceConsumer,     // ResourceUsage
                        PosDecode,            // Decode
                        MinFixed,             // IsMinFixed
                        MaxFixed,             // IsMaxFixed
                        NonCacheable,         // Cacheable
                        ReadWrite,            // ReadAndWrite
                        0,                    // AddressGranularity - GRA
                        0x502280000,          // AddressMinimum - MIN
                        0x50237FFFF,          // AddressMaximum - MAX
                        0,                    // AddressTranslation - TRA
                        0x100000              // RangeLength - LEN
                        )
                    Interrupt (ResourceConsumer, Level, ActiveHigh, Exclusive) {
                        857
                    }
                })
                Return (RBUF)
            }

            Method (_STA) {
                Return (0xF)
            }
        }

        Device(COM0) {
            Name(_HID, "APPL8900") // naming it APPL8900 since the Samsung based UART was used since the 8900
            Name(_UID, Zero)
            Name (_CRS, ResourceTemplate () {
                QWordMemory (
                ResourceProducer,     // ResourceUsage
                PosDecode,            // Decode
                MinFixed,             // IsMinFixed
                MaxFixed,             // IsMaxFixed
                NonCacheable,         // Cacheable
                ReadWrite,            // ReadAndWrite
                0x0000000000000000,   // AddressGranularity - GRA
                // FixedPcdGet64(PcdAppleUartBase),   // AddressMinimum - MIN
                // (FixedPcdGet64(PcdAppleUartBase) + 0xFFFF),   // AddressMaximum - MAX
                0x235200000,   // AddressMinimum - MIN
                0x235200fff,   // AddressMaximum - MAX
                0x0000000000000000,   // AddressTranslation - TRA
                0x0000000000001000    // RangeLength - LEN
                )
                Interrupt(ResourceConsumer, Level, ActiveHigh, Exclusive) { 1097 }            
            })
            Method (_STA) {
                Return (0xF)
            }
        }

    }
 }