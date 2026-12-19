#
# Board values measured on J714s (Mac17,9 / T6050 M5 Pro 14-inch).
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

[PcdsFixedAtBuild.common]
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleNumDwc3Controllers|3
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleNumDwc3Darts|6

  # /arm-io/ans interrupts[4] = 2338; published GSIV alias = 996.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPublishedInterrupt|996
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsExpectedPhysicalInterrupt|2338

  # PMGR power-state registers resolved from live J714s ADT ps-groups.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrResetBase|0x280900140
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieStBase|0x280900128
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieStSysBase|0x280900168
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieSt1SysBase|0

  # J714s DSDT (AUSD/X*EN) and MTP SSDT participate in Aura runtime policies.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleUsbDisabledAcpiPolicy|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleMtpAcpiPolicy|TRUE
