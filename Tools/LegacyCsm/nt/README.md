# Mu LegacyCsm Opt-In NT5 Profile (`Tools/LegacyCsm/nt`)

Mu-owned implementation of the explicitly offline, opt-in NT5 profile transforms
applied on top of a freshly composed GlassXP desktop AuroraCsm overlay.

This package never mutates core `Silicon/` sources or general-purpose firmware
builds. Every transform operates fail-closed on a private, disposable overlay
directory, validates exact upstream preimages and safety postconditions in
memory before writing, and rolls back on error so a failed transform leaves the
caller's overlay intact.

## Public Interface

The directory is an importable Python package (`__init__.py` exports `nt_clock`,
`nt_smp`, `nt_topology`, and `configure_ide`) and supports both package-relative
imports (`from . import nt_topology`) and standalone/CLI execution:

- `nt_clock.apply(overlay: Path) -> dict`
  - Adds bounded, paced PIT Channel 0 / IRQ 0 missed-tick catch-up for the
    offline uniprocessor Standard PC HAL (`AuroraCsmDevices.c` only).
  - Raises `NtClockError(ValueError)` fail-closed on invalid overlay, symlinks,
    CRLF, double-apply, preimage drift, brace/paren imbalance, or introduced SMC
    write tokens.
  - CLI: `python3 -B nt_clock.py <fresh-overlay-dir>`
- `nt_smp.configure_ide(overlay: Path, source: Path, *, amd64: bool) -> None`
  - Reports exact `12288x16x32` ATA geometry for the 3 GiB (`6291456`-sector)
    NT volume (`AuroraCsmStorage.c`) so NT can read the tail clusters without
    altering MBR, BIOS translation, LBA capacity, or bounds.
  - When `amd64=True`, preserves the installer's virtual PIIX3 IDE subsystem IDs
    (`0x1AF4:0x1100`) in `AuroraCsmDevices.c` for XP x64.
- `nt_smp.apply(overlay: Path, count: int, base: Path, *, amd64: bool = False, physical: bool = False, stream: bool = False) -> dict`
  - Requires a freshly composed offline interpreter desktop overlay (verified
    against 9 required host signatures).
  - Supported `count`: `(2, 4, 8, 12, 16, 32, 64)`. Rejects `count > 32` when
    `amd64=False`.
  - Applies SMP APIC/IOAPIC/INIT/SIPI/IMCR/RMW/BSP-port-proxy/PSCI-parking
    transforms, disables per-AP JIT, configures IDE (`configure_ide`), sets
    MADT and live IOAPIC ID to `GXP_NCPU`, applies per-context cooling waits for
    `count > 2`, enables `PAUSE` rotation when `not amd64 and count > 4`, and
    publishes MPS 1.4 + CPUID topology via `nt_topology.apply(overlay, count)`.
  - `physical=True`: opt-in J516c physical-core scheduler (requires `amd64=True`
    and `count in (4, 8, 12, 16)`): switches interpreter/timers to `CNTPCT_EL0`,
    admits APs in 500 us atomic windows (`GxpAdmitWorkers`), bounds execution
    with thermal-gated `GxpBudget` (1..5), verifies BSP P-core and P-core count,
    and places P cores on the highest APIC IDs in mixed 16-core runs.
  - `stream=True`: opt-in ordered SMP graphics streaming (requires
    `physical=True` and a `--compare-groups` overlay): BSP-admitted
    `G9_ENABLE_GROUPS`/`G9_QUERY_STREAM`, `DevLock`-protected direct 32-bit
    `G9_DATA`/`G9_STATUS` access, AMD64 CPL0 `REP INS/OUTS` bulk copy, locked
    scalar `INS` cursor replay, and cross-core `CNTPCT_EL0` `[GXPPLAY]` /
    `[GXPSTREAM]` telemetry.
  - Raises `NtSmpError(ValueError)` (or `NtTopologyError(ValueError)`)
    fail-closed without leaving partial mutations in `overlay`.
- `nt_topology.apply(overlay: Path, count: int) -> dict`
  - Publishes Intel MPS 1.4 `_MP_` (`0x000FC000`) and `PCMP` (`0x000FC010`, max
    `0x0FF0` bytes, disjoint from `G9SM`/`G9TP`/`G9WB`/`GXP1`/`APM`/`BiosRom`)
    in `AuroraCsmBios.c` and hooks CPUID Leaves `0x1`, `0x4`, `0xB` in
    `AuroraCsmCpu.c` for `count in 2..64` (<= 2 virtual packages, power-of-2
    addressable cores per package <= 32, 1 thread/core, Virtual Wire Mode).
  - CLI: `python3 -B nt_topology.py <fresh-overlay-dir> <cpu-count:2..64>`

## File Layout

| File | Role |
| --- | --- |
| `__init__.py` | Package entry point exporting `nt_clock`, `nt_smp`, `nt_topology`, `configure_ide` |
| `_overlay.py` | Shared fail-closed file, anchor, SHA-256 preimage span, balance, SMC token, and atomic-batch helpers |
| `nt_clock.py` | Uniprocessor NT5 Standard PC HAL PIT/IRQ0 catch-up transform and CLI |
| `nt_clock_state.inc` | Native C state, reset, and bounded backlog queueing helpers for `AuroraCsmDevices.c` |
| `nt_clock_tick.inc` | Native C eligibility gate, phase-locked `PitTickInternal`, `Pit0SyncForRead`, and `PitTick` |
| `nt_clock.md` | PIT/IRQ0 missed-tick root cause, failure modes (`FM-01`..`FM-10`), and limits |
| `nt_smp.py` | NT5 SMP orchestrator, IDE geometry/subsystem (`configure_ide`), and profile validation |
| `nt_smp_apic.inc` | Native C SMP IOAPIC + LAPIC implementation (flat/cluster logical, lowest-priority, NMI, INIT/SIPI) |
| `nt_smp_atomic.inc` | Native C `FS:`/`GS:` segment-safe `AtomicResolveRam` prefix for `AuroraCsmCpu.c` |
| `nt_smp_core.inc` | Native C `CoreInitApForSipi` and base SMP `CsmRunApWorker` for `AuroraCsmCore.c` |
| `nt_smp_port.inc` | Native C `GxpBspPort` / `GxpPortService` BSP I/O proxy for `AuroraCsmDevices.c` |
| `nt_physical.py` | Opt-in J516c physical-core scheduler overlay transform (invoked by `nt_smp.apply`) |
| `nt_physical_admit.inc` | Native C `GxpAdmitWorkers` 500 us atomic window publisher for `AuroraCsmCore.c` |
| `nt_physical_worker.inc` | Native C physical-core `CsmRunApWorker` with `CNTPCT_EL0`, local window budgets, and wait counters |
| `nt_play.py` | Opt-in ordered SMP graphics stream overlay transform (invoked by `nt_smp.apply`) |
| `nt_play_stream.inc` | Native C AMD64 CPL0 `CsmDevLock`-protected `REP INS/OUTS` `G9_DATA` bulk transfer fast path |
| `nt_topology.py` | MPS 1.4 `_MP_`/`PCMP` and CPUID topology transform and CLI |
| `nt_topology.inc` | Native C `GxpApplyCpuidTopology` and `GxpBuildMpTables` (with compile-time `_Static_assert` guards) |

## Failure Modes Prevented by Design

- **Package & API compatibility**: Supports package-relative (`from . import nt_topology`)
  and direct module imports, preserves all function signatures, exception base
  types (`ValueError`), and manifest JSON schemas, and keeps generated C/H
  output byte-for-byte identical for verified configurations.
- **Input hygiene & drift protection**: Rejects symlinks, non-regular files,
  CR/CRLF endings, invalid UTF-8, double application, non-unique anchors
  (`count != 1`), and upstream drift inside replaced contiguous C blocks (each
  replaced span is verified against its pinned SHA-256 preimage before splicing
  the native `.inc` file).
- **Atomic rollback & safety postconditions**: Stages all transforms in memory,
  checks brace/parenthesis balance and zero newly introduced forbidden SMC write
  tokens (`Ftst`, `F0Md`, `F1Md`, `F0Tg`, `F1Tg`, `smc_write`) before writing,
  and restores the pre-write snapshot if a subsequent step fails.
- **Offline & profile gating**: `nt_smp.apply` refuses non-offline, JIT-enabled,
  hardware-MMU, or non-desktop-check overlays, rejects i386 `count > 32`,
  rejects `physical` outside AMD64 `(4, 8, 12, 16)`, and rejects `stream`
  without `physical` or without `--compare-groups` hooks.
- **Runtime invariants**: See [nt_clock.md](nt_clock.md) for PIT/IRQ0 catch-up
  failure modes (`FM-01`..`FM-10`). SMP preserves 2-package APIC IDs across
  SIPI, synchronizes IRR/ISR/Redir atomically, requires PSCI `AFFINITY_INFO`
  parking before memory teardown, keeps GPU/SMC/panel ownership on the BSP,
  uses `CNTPCT_EL0` across physical cores to avoid `CNTVOFF_EL2` skew, and gates
  ordered streaming behind `CsmDevLock` and CPL 0 checks.

## Verification & Qualification

Host verification checks byte-for-byte parity of generated overlays and manifest
metadata across all verified configurations (`nt_clock`, `configure_ide`, i386
MPS 2..32, AMD64 ACPI 2..64, AMD64 physical 4/8/12/16, AMD64 physical + stream
4/8/12/16, standalone `nt_topology`), exercises every fail-closed rejection path,
and compiles extracted generated C logic on the host. Per repository policy,
firmware changes must be tested on the target J516c hardware before merge.
