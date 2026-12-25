#
# Board values measured on J773g (Mac16,10 / T8132 / Mac mini M4, Board-ID 0x2A).
# Provenance: live macOS 27.2 J773g ADT (adt-collection live/27.2/t8132-j773g.txt).
# Desktop platform: no internal keyboard/trackpad (MTP/KBL), no battery, no lid.
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[PcdsFixedAtBuild.common]
  # Four Type-C DWC3 controllers (usb-drd0..3: 3 rear TB4 + front USB-C) behind eight DARTs.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleNumDwc3Controllers|4
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleNumDwc3Darts|8

  # /arm-io/ans interrupts[4] = 1018 (< 1020, identity-mapped without ALI2 alias).
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPublishedInterrupt|0
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsExpectedPhysicalInterrupt|0

  # PMGR power-state registers resolved from live J773g ADT & t8132-pmgr.dtsi.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrResetBase|0x380700538
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieStBase|0x380700540
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieStSysBase|0x380700548
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieSt1SysBase|0

  # J773g DSDT (AUSD/X*EN/PCEN) participates in Aura runtime policies.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleUsbDisabledAcpiPolicy|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdApplePcieHandoffAcpiPolicy|TRUE
