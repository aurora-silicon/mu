# SPDX-License-Identifier: BSD-2-Clause-Patent
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PlatformBuildCommon import make_platform, stuart_main

PLATFORM = "MacBookProEarly2023"
DEVICE = "j414s"
SettingsManager, PlatformBuilder = make_platform(
    PLATFORM, DEVICE,
    extra_env=(("BLD_*_NTASI_T6020_J414S_HOMOGENEOUS_EFFICIENCY", "0", "Default"),),
)

if __name__ == "__main__":
    stuart_main(__file__)
