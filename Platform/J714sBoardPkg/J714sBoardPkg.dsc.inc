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
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieStSysBase|0x280900150
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieSt1SysBase|0

  # USB2 on Type-C ports goes through eUSB2 repeaters (live ADT tunable_USB2PHY_HOST=0x7003):
  # force VBUSDET (0x03) only and keep the USB2 PHY out of suspend and L1.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleUsb2HostVbusForce|0x03
  gAppleSiliconPkgTokenSpaceGuid.PcdApplePowerOffUsb2WhenIdle|FALSE

  # J714s DSDT (AUSD/X*EN), MTP, and N1 SSDTs participate in Aura runtime policies.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleUsbDisabledAcpiPolicy|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleMtpAcpiPolicy|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleN1BusHandoff|TRUE
