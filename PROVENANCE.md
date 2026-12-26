# Provenance: T8152 / J804 Support

This repository integrates T8152 (Apple M6) support — including J804
(`Platform/MacBookPro2026Pkg` + `Platform/J804BoardPkg`) and J873
(`Platform/MacMini2026Pkg`) — into the unified 4-tier Aurora Silicon Mu UEFI
architecture (`Silicon/Apple/T8152FamilyPkg`, `AppleSiliconFvMain.fdf.inc`, and
shared `AcpiPlatformDxe` dynamic publishers).

## Sources and rules

- No Apple code, decompiled Apple logic or copied Apple data, firmware or
  blobs. Hardware addresses and interrupt numbers come from public Linux
  bring-up work and live ADT inspection (register facts only; no ADT content is
  committed).
- No machine identifiers are committed. SMBIOS serial numbers, the board
  serial and the model are read from the ADT at run time
  (`PcdSmbiosLiftAdtIdentity`).
- No Windows WDK/SDK or other Microsoft files beyond the Mu submodules.
- Upstream code is used unmodified from the pinned submodules. Changes to it
  live in `Silicon/Apple/AppleSiliconPkg/Override`, which the build proves
  from the build report; the submodules stay clean.
- Every reused file keeps its original header and licence notice.

## What came from where

| Path | Origin | Licence |
|---|---|---|
| `Platform/MacMini2026Pkg`, `Silicon/Apple/T8152FamilyPkg` | T8152 SoC platform and unified `MemoryInitPeiLib` / `CPUAcpiTables` | BSD-2-Clause-Patent |
| `Platform/MacBookPro2026Pkg`, `Platform/J804BoardPkg` | Unified `shape-7` J804 platform and board-tier ACPI tables (`Tools/mu-build j804`) | BSD-2-Clause-Patent |
| `Platform/MacBookPro2026Pkg/PlatformBuild.py` | Shared `Platform/PlatformBuildCommon.py` wrapper (`DEVICE = "j804"`) | BSD-2-Clause-Patent |
| `Tests/test_j804_sysreg_forward_host.py`, `Tests/j804/*` | Host ASan/UBSan tests for universal `AuraExceptionForward.c` | BSD-2-Clause-Patent |
| `Tests/test_wave5_j804_unification_e2e.py` | Host ASan/UBSan E2E verification for unified T8152/J804 UART, USB, MemoryInitPeiLib, and battery publisher | BSD-2-Clause-Patent |
| `Tools/build-j873-native.sh` | Standalone J873 native build helper | MIT |
