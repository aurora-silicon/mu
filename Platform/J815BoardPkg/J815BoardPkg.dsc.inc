#
# J815 (T8142 / MacBook Air 15-inch M5, board-id 0x26) shares its exact
# T8142 MacBook Air board PCDs (DWC3/DART counts, ANS GSIV/PMGR contract,
# runtime ACPI policy hooks) with J813.
#
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent
#

!include J813BoardPkg/J813BoardPkg.dsc.inc

[PcdsFixedAtBuild.common]
  # J815 trackpad firmware requires SMC GPIO 28 (gP1c) AFE reset around FW load.
  gAppleSiliconPkgTokenSpaceGuid.PcdAppleMtpRequireSmcGpioReset|TRUE
