# J804 Windows Profile (`Platform/MacBookPro2026Pkg` + `Platform/J804BoardPkg`)

Unified Mu UEFI firmware for the MacBook Pro 14-inch, M6 (`J804`, `T8152`,
`Mac18,1`, Board-ID `0x22`).

## Unified 4-Tier Architecture (`Tools/mu-build j804`)

`Platform/MacBookPro2026Pkg` is a standard `shape-7` unified platform matching
`Platform/MacBookPro14M5ProPkg` (`AppleSiliconFvMain.fdf.inc`,
`SECURE_BOOT_ENABLE = TRUE`, `NTASI_AURA_WINDOWS = TRUE`,
`AuraArmExceptionLib` with `NTASI_J813_EL2_SYSREG_ASSIST=1`,
`AuraVarPolicyFoundationDxe`, `PcdForceWindowsBootManager = TRUE`,
`PcdSmbiosLiftAdtIdentity = TRUE`, `PcdSmbiosDisplayProductName = TRUE`).

Build:

```sh
./Tools/mu-build j804
```

Produces `J804MACBOOKPRO2026_EFI.fd` (30 MiB sealed FD with `OVERRIDE_PROOF.txt`).

### ACPI & Firmware Tiers

- **Silicon tier** (`Silicon/Apple/T8152FamilyPkg/AcpiTables/CPUAcpiTables.inf`
  and `T8152FamilyPkg/Library/MemoryInitPeiLib`):
  - Native AIC3 `CSRT.aslc` (`T815AIC3`, 16 `ALI2` aliases), 12-core
    `MADT_Static.aslc` (trimmed to live ADT by `AcpiPlatformDxe`, GICv2m
    stripped on bare EL1 and kept under NV2), `GTDT.aslc` (EL2 virtual timer
    GSIV 28), and 3-cluster `PPTT.aslc` (6E + 2P + 4M).
  - Unified `MemoryInitPeiLib` (`ReserveBootHandoff`, appended ramdisk HOB,
    per-CPU `cpm-impl-reg`, 8 MiB MTP carveout gated on `/arm-io/mtp` and
    `/chosen/aura,windows-mtp-disabled`, unconditional disjoint 12-window
    T8152 MMIO map, and no hardcoded 24 GiB RAM ceiling).
  - Serial console (`PcdAppleUartBase = 0x331200000`) uses Samsung vUART
    register offsets via `AppleUartSerialPortLib` (DockChannel is selected only
    for `0x30812c000` or explicit `J873_NATIVE`).
- **Board tier** (`Platform/J804BoardPkg/AcpiTables/DeviceAcpiTables.inf`):
  - Unified `DSDT.asl` (`XHC1`/`XHC3` as `PNP0D15` with `AUSD`/`X1EN`/`X3EN`
    live ADT gating, no duplicate inline `BAT0`), `FADT.aslc`
    (`HW_REDUCED | PWR_BUTTON`), `DBG2.aslc`, `SMCG.asl` (`NTAS0052`), `KBL.asl`
    (`NTAS0051`), `SENS.asl` (`AURA8155` + `TZ00..07` + `LID0` + `PBTN`),
    `MTP.asl` (`NTAS0050` SCM-over-RTKit 5-window layout, GSIV 994 -> AIC 1500),
    `N1.asl` (`AURA8130` unified N1 bus HID, gated by `aura_n1_validate`),
    `CPUF.asl` (`AURA8142` manual DVFS via `AppleCpuFreqPep`), unified
    `GPUF.asl` (`AURA815F` / `ACPI\AURA8151`, 22 QWordMemory windows for
    `AppleAgxWddm` G18G + DCP), plus `J8MEDCAP`-gated `AUDIO.asl`
    (`NTAS0081` + resourceless `AURA8156`), `ISP.asl` (`AURAISP0`, `_CID`
    `AURA8190`/`NTAS0090`), and `ANE.asl` (`AURAANE0`, `_CID` `AURA815A`).
- **Dynamic publishers** (`AcpiPlatformDxe`):
  - `AcpiAnsPublisher.c` publishes `ANS0` (`ACPI\NTAS2004`, SART v4 +
    ASCWrap-v8 post-office mailbox + `/arm-io/pmgr-child` `_DSD`).
  - `AcpiMediaBatteryPublisher.c` publishes `BAT0` (`ACPI\NTAS0053`, detecting
    T8152 laptops via `/arm-io/mtp` even with redacted `/product/product-name`).
  - `AuraMesaPublisher.c` publishes `MESA` (`ACPI\NTAS00B0`) dynamically from
    the live ADT (no static `MESA.asl`).
  - `AuraMediaPublisher.c` publishes resourceless `AVD0` (`ACPI\AURAAVD0`) and
    `AVE0` (`ACPI\AURAAVE0`) SSDTs dynamically when `/arm-io/avd*` or
    `/arm-io/ave*` is present in the live ADT.
  - `AuraUsbAcpiPublisher.c` publishes `J804TYPC` (`_HID "AURAUSBC"`,
    `_CID "AURA6038"`) and `J804USB4` (`_HID "AURA8159"`) unconditionally, and
    resolves T8152 `atc-phy` `axi2af` at `reg[3]` dynamically for sibling
    T8152 boards.
