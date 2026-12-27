# SPDX-License-Identifier: BSD-2-Clause-Patent
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PlatformBuildCommon import make_platform, stuart_main

PLATFORM = "MacBookPro16Early2023"
DEVICE = "j416s"
SettingsManager, PlatformBuilder = make_platform(PLATFORM, DEVICE)

if __name__ == "__main__":
    stuart_main(__file__)
