/** @file
  J516c (MacBook Pro 16-inch, M3 Max, T6031) media device tables: MCA0 audio.

  Addresses and GPIOs verified against the unredacted J516c ADT
  (DeviceTree.j516cap.adt) and DeviceTree/t603x-j514-j516.dtsi.

  Copyright (c) Aurora Silicon.
  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#ifndef NTASI_MEDIA_J516C_H_
#define NTASI_MEDIA_J516C_H_

#if (NTASI_ENABLE_AOP_PUBLICATION || NTASI_ENABLE_ISP_PUBLICATION)
#error "NtasiMediaJ516c.h defines MCA0 only; AOP (AOPA.asl) and ISP (ISP.asl) are static board ASL tables on J516c"
#endif

#if NTASI_ENABLE_MCA_PUBLICATION
STATIC_ASSERT (
  (FixedPcdGet32 (PcdAppleSocIdentifier) == 0x6031) ||
  (FixedPcdGet32 (PcdAppleSocIdentifier) == 0x6034),
  "media publication carries J516c (T6031/T6034) addresses; see Include/Platform/NtasiMediaJ516c.h"
  );
#endif

#if NTASI_ENABLE_MCA_PUBLICATION
//
// MCA0 -- NTAS0080, speakers (6x SN012776 / TAS2764 on i2c1/i2c3) and headset
// jack (CS42L84 on i2c2). All 12 windows (NTASI_MCA_RES_CAPTURE_SET) published
// so AppleMcaAudio can arm SIO DART (SID 2) + ADMAC I/V sense capture + jack.
//
// PMGR (base 0x292280000) is sliced to [0x292280238, 0x292280507] (len 0x2D0),
// covering I2C1 (+0x238) through MCA3 (+0x500) with zero overlap against J516c
// KBL0 (ps_sio @ +0x1F8, ps_fpwm0 @ +0x218), ISP0 (ps_ispsens0 @ +0x100,
// ps_isp_sys @ +0x208, sub-domains @ +0x4008), ANE0 (+0x520, +0x5A0), or ANS0
// (+0x118, +0x550..+0x570).  ps_sio is permanently active via KBL0/UART/iBoot.
//
STATIC CONST NTASI_MEDIA_WINDOW  mNtasiMcaWindows[] = {
  { 0x393400000ULL, 0x10000ULL },   // 0: mca clusters (mca0..3)
  { 0x393300000ULL, 0x20000ULL },   // 1: mca-switch / DMA glue
  { 0x393200000ULL, 0x34000ULL },   // 2: admac-sio
  { 0x29003C000ULL, 0x14000ULL },   // 3: nco (900 MHz ref clock)
  { 0x292280238ULL, 0x2D0ULL   },   // 4: pmgr PS slice (disjoint from KBL0/ISP0/ANE0/ANS0)
  { 0x391014000ULL, 0x4000ULL  },   // 5: i2c1 (left 3x SN012776 @ 0x38..0x3A)
  { 0x39101C000ULL, 0x4000ULL  },   // 6: i2c3 (right 3x SN012776 @ 0x3B..0x3D)
  { 0x2B3000000ULL, 0x4000ULL  },   // 7: pinctrl_ap (gpio0; speaker SDZ = pin 28)
  { 0x290038118ULL, 0x10ULL    },   // 8: mca-switch clock mux
  { 0x391018000ULL, 0x4000ULL  },   // 9: i2c2 (CS42L84 jack codec @ 0x4B)
  { 0x2A01F0000ULL, 0x4000ULL  },   // 10: pinctrl_nub (nub-gpio0; jack reset = pin 58)
  { 0x391004000ULL, 0x4000ULL  },   // 11: dart-sio (dart,t8110, ADMAC SID 2)
};

//
// T6031 MCA/SIO AIC lines (1318 mca0, 1320 mca2, 1325 admac-sio, 1328 i2c2,
// 1338 dart-sio) are all >= 1024, exceeding Windows' 1020 GICv3 SPI arbiter
// ceiling.  AppleMcaAudio is 100% polled (consumes zero CmResourceTypeInterrupt
// descriptors), so _CRS interrupts are omitted (no CSRT/Aura alias changes).
//
#define NTASI_MEDIA_MCA_NO_INTERRUPTS  1

STATIC CONST NTASI_MEDIA_PROPERTY  mNtasiMcaProperties[] = {
  { "ntasp,mca-soc",                        0x6031     },
  { "ntasp,mca-cluster-count",              4          },
  { "ntasp,mca-speaker-cluster-left",       0          },
  { "ntasp,mca-speaker-cluster-right",      1          },
  { "ntasp,mca-jack-cluster",               2          },
  { "ntasp,nco-ref-hz",                     900000000  },
  { "ntasp,mca-slot-width",                 32         },
  { "ntasp,mca-bclk-ratio-speakers",        256        },
  { "ntasp,mca-bclk-ratio-jack",            64         },
  { "ntasp,admac-irq-output-index",         1          },
  { "ntasp,speaker-amp-count",              6          },
  { "ntasp,speaker-sdz-gpio",               28         },
  { "ntasp,speaker-irq-gpio",               29         },
  { "ntasp,jack-irq-gpio",                  30         },
  { "ntasp,jack-reset-nub-gpio",            58         },
  { "ntasp,speaker-safe-dvc-floor",         40         },
  { "ntasp,speaker-resting-dvc",            200        },
  { "ntasp,speaker-amp-gain-ceiling",       15         },
  { "ntasp,preboot-handoff-required",       0          },
  { "ntasp,clk-mux-window-published",       1          },
  { "ntasp,clk-mux-register-count",         4          },
  { "ntasp,mca-interrupts-published",       0          },
  { "ntasp,mca-csrt-ali2-required",         0          },
  { "ntasp,mca-capture-windows-published",  1          },
  { "ntasp,mca-clusters-instantiated",      3          },
  { "ntasp,adt-speaker-cluster",            0          },
  { "ntasp,adt-loopback-cluster",           1          },
  { "ntasp,admac-channel-jack-capture",     11         },
  { "ntasp,admac-channel-speaker-play",     0          },
  { "ntasp,pmgr-window-offset",             0x238      },
  //
  // Phase 1 DRY_RUN opt-in: lets AppleMcaAudio publish the speaker endpoint,
  // arm I/V sense + thermal supervisor, and stream into TX SERDES while
  // PORT_ENABLES_TX_DATA stays 0 and amps stay muted (NTASI_MCA_RENDER_PHASE
  // == DRY_RUN and NTASI_SPKSAFE_OUTPUT_AUTHORISED == 0).
  //
  { "ntasp,mca-allow-render",               1          },
};

#endif // NTASI_ENABLE_MCA_PUBLICATION

#endif // NTASI_MEDIA_J516C_H_
