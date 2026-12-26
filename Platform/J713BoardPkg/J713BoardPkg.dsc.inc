#
# Board values measured on J713 (Mac16,12 / T8132 / MacBook Air 13-inch M4, Board-ID 0x2C).
# Provenance: live macOS 27.2 J713 ADT (adt-collection live/27.2/t8132-j713.txt).
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[PcdsFixedAtBuild.common]
  # Two Type-C / Thunderbolt DWC3 controllers (usb-drd0..1) behind four DARTs.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleNumDwc3Controllers|2
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleNumDwc3Darts|4

  # /arm-io/ans interrupts[4] = 1018 (< 1020, identity-mapped without ALI2 alias).
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPublishedInterrupt|0
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsExpectedPhysicalInterrupt|0

  # PMGR power-state registers resolved from live J713 ADT & t8132-pmgr.dtsi:
  #   ps_ans=0x538, ps_apcie_st=0x540, ps_apcie_sys_st=0x548 on pmgr@0x380700000.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrResetBase|0x380700538
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieStBase|0x380700540
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieStSysBase|0x380700548
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieSt1SysBase|0

  # J713 DSDT (AUSD/X*EN/PCEN) and MTP SSDT participate in Aura runtime policies.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleUsbDisabledAcpiPolicy|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleMtpAcpiPolicy|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdApplePcieHandoffAcpiPolicy|TRUE
