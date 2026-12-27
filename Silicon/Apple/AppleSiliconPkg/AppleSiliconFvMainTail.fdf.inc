## @file
#  Shared [FV.FvMain] tail: regulatory graphic and Frontpage/AuroraBios/PXE stack.
#
#  Copyright (c) 2026 Aurora Silicon.
#  SPDX-License-Identifier: BSD-2-Clause-Patent
##

  FILE FREEFORM = PCD(gMsCorePkgTokenSpaceGuid.PcdRegulatoryGraphicFileGuid) {
    SECTION RAW = MacBookAirMid2020Pkg/Resources/RegulatoryLogos.png
  }

!include AppleSiliconPkg/FrontpageFdf.inc
