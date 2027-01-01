#
# Board values measured on J616c (Mac16,5 / T6041 / MacBook Pro 16-inch M4 Max, Board-ID 0x06).
# Provenance: live macOS 26.6.2 J616c ADT (adt-collection live/26.6.2/t6041-j616c.txt).
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

!include GenericBoardPkg/GenericBoardPkg.dsc.inc

[PcdsFixedAtBuild.common]
  # Three Type-C / Thunderbolt 5 DWC3 controllers (usb-drd0..2) behind six DARTs.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleNumDwc3Controllers|3
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleNumDwc3Darts|6

  # /arm-io/ans interrupts[4] = 2583; published GSIV alias = 995 (T6040 CSRT ALI2 & Aura).
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPublishedInterrupt|995
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsExpectedPhysicalInterrupt|2583

  # PMGR power-state registers resolved from live J616c ADT & t604x-pmgr.dtsi.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrResetBase|0x502280370
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieStBase|0x502280108
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieStSysBase|0x502280380
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleAnsPmgrApcieSt1SysBase|0x502280388

  # USB2 on T6040/T6041 Type-C ports uses eUSB2 repeaters: force VBUSDET (0x03)
  # and keep the USB2 PHY awake when idle.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleUsb2HostVbusForce|0x03
  gAppleSiliconPkgTokenSpaceGuid.PcdApplePowerOffUsb2WhenIdle|FALSE

  # J616c DSDT (AUSD/X*EN/PCEN) and MTP SSDT participate in Aura runtime policies.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleUsbDisabledAcpiPolicy|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleMtpAcpiPolicy|TRUE
  gAppleSiliconPkgTokenSpaceGuid.PcdApplePcieHandoffAcpiPolicy|TRUE
