/** @file
  J714s (Mac17,9 / T6050 / M5 Pro) AOP audio: internal 3-mic array,
  3.5 mm headphone jack (CS42L84 on I2C2), and six SN012776 speaker
  amplifiers (three left on I2C1, three right on I2C3; held muted by
  default until speakerguardd v2 holds an active protection lease).

  AppleAopAudio (ACPI\AURA8157) uses J813's thirteen windows (0..12)
  plus window 13 for I2C2 (CS42L84). Polled, no interrupt. The PMGR
  and GPIO windows are sliced around gpio0 pin 138 (Touch ID Mesa IRQ)
  and other peripherals so there are zero PnP resource overlaps.

  Gated dynamically on Aura J8MEDCAP bit 0 (J714AUD0) so non-audio Aura
  builds fail closed cleanly.

  Addresses verified from live J714s 27.2 ADT.

  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

DefinitionBlock ("AUDIO.aml", "SSDT", 0x02, "AURORA", "J714AUD0", 0x00000001)
{
    Scope (\_SB)
    {
        Device (AOPA)
        {
            Name (_HID, "AURA8157")
            Name (_UID, Zero)
            Name (_CCA, One)
            Name (_STA, 0x0F)

            Name (_CRS, ResourceTemplate ()
            {
                // 0: AOP ASC (CPU_CONTROL) -- the T6050 detector
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000290600000, 0x0000000290603FFF, 0, 0x00004000)
                // 1: AOP RTKit mailbox, ASC v6 (ASC + 0x8000)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000290608000, 0x000000029060BFFF, 0, 0x00004000)
                // 2: AOP setup port (aop-exclave-mailbox, untranslated PA)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x00000002D067C000, 0x00000002D067FFFF, 0, 0x00004000)
                // 3: admac-leap-s through its RX0 proxy (microphones, untranslated PA)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x00000002D3200000, 0x00000002D3233FFF, 0, 0x00034000)
                // 4: admac-base-ns (speakers TX0 + sense RX0, jack TX2/RX2)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000293800000, 0x0000000293833FFF, 0, 0x00034000)
                // 5: AOP PMGR (AUDIO_BASE_NS_A RO, LEAP_MCA, MCA0..5, LEAP_S_A, LEAP_RX0)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000288304000, 0x00000002883041FF, 0, 0x00000200)
                // 6: I2C1 (3x LEFT SN012776 @ 0x38, 0x39, 0x3A)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000505014000, 0x0000000505017FFF, 0, 0x00004000)
                // 7: I2C3 (3x RIGHT SN012776 @ 0x3B, 0x3C, 0x3D)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x000000050501C000, 0x000000050501FFFF, 0, 0x00004000)
                // 8: PMGR G0 ps_i2c1 (+0x2C8), ps_i2c2 (+0x2D0), ps_i2c3 (+0x2D8)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x00000002809002C8, 0x00000002809002DB, 0, 0x00000014)
                // 9: gpio0 pins 106..137 (Amp IRQ 106, Amp SDZ 107, Jack IRQ 134, Spkr ID 136..137)
                //    Deliberately stops before pin 138 (+0x228, Touch ID Mesa IRQ).
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x000000029C0001A8, 0x000000029C000227, 0, 0x00000080)
                // 10: RO audio handoff page (struct j804_audio_handoff + J813 extension)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadOnly, 0,
                    0x0000000F70008000, 0x0000000F7000BFFF, 0, 0x00004000)
                // 11: 16 MiB audio DMA arena (dart-aop SIDs 0/8/11 @ 0x110_0000_0000, SID 1 @ 0x200_0000_0000)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000F80000000, 0x0000000F80FFFFFF, 0, 0x01000000)
                // 12: gpio0 pin 139 (+0x22C, CS42L84 jack codec reset; isolated after pin 138)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x000000029C00022C, 0x000000029C00022F, 0, 0x00000004)
                // 13: I2C2 (CS42L84 3.5 mm jack codec @ 0x4B)
                QWordMemory (ResourceConsumer, PosDecode, MinFixed, MaxFixed,
                    NonCacheable, ReadWrite, 0,
                    0x0000000505018000, 0x000000050501BFFF, 0, 0x00004000)
            })

            Name (_DSD, Package ()
            {
                ToUUID ("daffd814-6eba-4d8c-8a91-bc9bbf4aa301"),
                Package ()
                {
                    Package () { "ntasp,soc", "t6050" },
                    Package () { "ntasp,board", "j714s" }
                }
            })
        }
    }
}
