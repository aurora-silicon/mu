# Recovering missed NT 5 timer interrupts

The offline J516c profile boots the Standard PC HAL with one x86 CPU.
On the previous Windows 2000 run, Windows measured 1,102 ms for 30 frames
while the firmware measured 1,891 ms between the first and last clear.
The discrepancy varied with workload. A fixed frequency adjustment would
bias short frames and idle periods.

Mu samples its PIT after an execution burst. If several periods elapsed
during a synchronous draw, the code advanced the timer by all of them but
pulsed IRQ0 only once. The PIC also has only one pending bit. An interrupt
while that bit is set cannot preserve another rollover.

Use `--nt-clock` with a freshly composed offline `--desktop-check` overlay.
[nt_clock.py](nt_clock.py) splices [nt_clock_state.inc](nt_clock_state.inc),
[nt_clock_tick.inc](nt_clock_tick.inc), and surgical PIC/PIT hooks into
`AuroraCsmDevices.c`. It uses the same PIT epoch for the live counter,
its latch and periodic interrupts. It queues missed periods and paces
delivery after the previous interrupt is serviced. Reads synchronize real
rollovers without replaying extra interrupts inside the HAL's clock query.
No Windows clock API, reported frequency or GPU completion time is replaced.

## Failure modes considered before implementation

Every failure mode below must be prevented by design and exercised in private
host-compiled C11 testing on a copied overlay before hardware integration:

- **FM-01 — Pre-boot / BIOS / NTLDR regression**:
  - *Failure*: Modifying PIT/PIC behavior in real mode, BIOS POST, or NTLDR
    could alter `INT 08h` / `INT 1Ah` timing or boot delays.
  - *Mitigation*: Gate all catch-up, latch-sync, and `IrqCheckPending` logic
    strictly behind `Pit0NtCatchupEligible`: requires `NumVcpus == 1`,
    protected mode + paging (`CSM_MODE_PE | CSM_MODE_PG`), LAPIC
    software-disabled (`(Lapic.Svr & 0x100) == 0`), Master PIC remapped out of
    BIOS default (`IcwStep == 0 && VectorOffset != 0x08`), explicit guest
    Channel 0 reload completed (`Programmed == 1`), periodic Mode 2 or 3,
    non-zero `Reload`, complete Lo/Hi write (`WriteLo == 1`), and
    `PeriodNs >= 500 us`. When ineligible, stock `PitTick` runs verbatim.
- **FM-02 — Phantom backlog dump at boot or gate activation**:
  - *Failure*: If the guest programs PIT Channel 0 before remapping the PIC or
    enabling paging, `CurPeriod` would already be large when the gate opens,
    synthesizing fake pre-boot ticks.
  - *Mitigation*: Track `sPit0Clock.Active`. On any `0 -> 1` transition inside
    `PitTick`, anchor `LastPeriod = CurPeriod`, `Pending = 0`, and
    `LastIrqNs = NowNs` without synthesizing backlog.
- **FM-03 — Interrupt storm / guest starvation after long stalls or high rates**:
  - *Failure*: Unbounded backlog or back-to-back catch-up injection after a
    multi-second pause or `1 ms` multimedia timer (`timeBeginPeriod(1)`) could
    livelock the CPU inside `HalpClockInterrupt`.
  - *Mitigation*:
    1. Cap backlog strictly to `min(32 ticks, max(1, 500 ms / PeriodNs))` using
       overflow-safe 64-bit clamping (`Pit0QueueBacklog`).
    2. Disable catch-up entirely for `PeriodNs < 500 us` (`> 2 kHz`).
    3. Deliver at most one catch-up tick per `CsmDevicesTick` call, and enforce
       minimum inter-IRQ spacing `clamp(PeriodNs / 8, 250 us, 2000 us)`
       measured from the last PIT IRQ 0 injection or Master PIC IRQ 0
       acknowledgment (`PicAcknowledge`).
    4. Never inject a catch-up tick unless Master PIC IRQ 0 is completely idle
       (`IRR.0 == 0`, `ISR.0 == 0`, `IMR.0 == 0`) and CPU accepts interrupts
       immediately (`IF == 1`, `InhibitIrq == 0`).
- **FM-04 — Spurious `IRR.0` observed by `KeQueryPerformanceCounter` during catch-up**:
  - *Failure*: Injecting a synthetic catch-up tick while `IF == 0` or inside a
    guest port read (`OUT 0x43, 0x00` / `IN 0x40`) would expose `IRR.0 == 1`
    mid-period and corrupt QPC by `+Rollover`.
  - *Mitigation*: Pass `AllowCatchup = CSM_FALSE` from `Pit0SyncForRead`
    (Counter Latch / Read-Back / unlatched Ch 0 read) so only genuine elapsed
    rollovers (`Delta > 0`) touch `IRR.0`. Inject catch-up ticks only from
    `CsmDevicesTick` (`AllowCatchup = CSM_TRUE`) with `IF == 1 && InhibitIrq == 0`,
    which `CsmMachineRun` immediately follows with `CoreServiceInterrupts`
    before any guest instruction runs.
- **FM-05 — Backwards QPC jump across a rollover boundary**:
  - *Failure*: `PitReadCounter` wrapping from `1 -> Rel` before `PitTick`
    latches `IRR.0 = 1` (or phase drift from truncated `PeriodNs`) causes QPC
    to step backwards by one full period.
  - *Mitigation*: Derive `CurPeriod = ScaleNsByHz (NowNs - StartNs, 1193182) / Rel`
    using the exact same `ScaleNsByHz` formula as `PitReadCounter`, and invoke
    `Pit0SyncForRead (M, NowNs)` before latching Channel 0 so counter wrap and
    `IRR.0` flip atomically at the same `NowNs`.
- **FM-06 — Stale backlog across PIT rate/mode reprogramming or torn Lo/Hi writes**:
  - *Failure*: Retaining `1 ms` backlog across a switch to `10 ms` (e.g.,
    `timeEndPeriod(1)` -> `HalSetTimeIncrement`) would advance guest time by
    `10x` the lost interval; ticking mid-Lo/Hi write uses a torn `Reload`;
    switching to one-shot Mode 0 could fire spurious periodic IRQs.
  - *Mitigation*: Clear `Programmed`, `Active`, `Pending`, and `LastPeriod` on
    any Channel 0 non-latch command write (`0x43`), clear `Active` and
    `Pending` on a partial Lo-byte data write (`0x40`), and reset `LastPeriod`,
    `Pending`, and `LastIrqNs` cleanly on complete reload write.
- **FM-07 — Stale backlog across PIC ICW1 reset, HPET takeover, APIC HAL, or SMP**:
  - *Failure*: PIC reinitialization (`ICW1`), HPET Legacy Replacement
    (`Hpet.Config & 3 == 3`), APIC HAL (`Lapic.Svr & 0x100`), or SMP
    (`NumVcpus > 1`) could receive stray PIC IRQ 0 pulses or stall.
  - *Mitigation*: Master PIC `ICW1` immediately clears `Active` and `Pending`;
    HPET Legacy Replacement clears `Active` and `Pending`; LAPIC enable or
    `NumVcpus != 1` immediately fails `Pit0NtCatchupEligible` and clears
    `Active` and `Pending`.
- **FM-08 — State leak across in-place guest restarts (`RestartGuest:`)**:
  - *Failure*: File-static clock state surviving `CsmMachineInit` /
    `CsmDevicesInit` would leak Boot 1 backlog or `Programmed=1` into Boot 2's
    pre-boot phase.
  - *Mitigation*: `CsmDevicesInit` unconditionally calls
    `Pit0ClockReset (M, NowNs)` (zeroing `sPit0Clock`, setting `Owner = M` and
    `LastIrqNs = NowNs`). `PitTickInternal` also checks `sPit0Clock.Owner != M`
    and resets defensively.
- **FM-09 — Unsigned underflow / 32-bit overflow / non-monotonic host clock**:
  - *Failure*: `NowNs < StartNs`, `CurPeriod < LastPeriod`, `NowNs < LastIrqNs`,
    or `Delta > UINT32_MAX` could wrap unsigned counters.
  - *Mitigation*: Guard every subtraction (`NowNs >= StartNs`,
    `CurPeriod >= LastPeriod`, `NowNs >= LastIrqNs`), re-anchor `LastIrqNs` if
    time ever steps back rather than bypassing spacing, and clamp `Delta` in
    64-bit arithmetic before adding to 32-bit `Pending`.
- **FM-10 — Corrupt or repeated overlay transformation**:
  - *Failure*: Applying `nt_clock.apply(overlay)` twice, onto symlinks, onto a
    tree with CRLF line endings, or onto drifted anchors could silently produce
    broken C source.
  - *Mitigation*: Fail closed (`NtClockError`, subclass of `ValueError`) on
    symlinks, missing `AuroraCsmDevices.c`, CRLF, existing transform marker,
    non-exact anchor counts (`count != 1`), drifted `PitTick` span preimage,
    brace/parenthesis imbalance, or forbidden SMC tokens.

## Limits and verification

The maximum backlog is 32 ticks or 500 ms, whichever is smaller. Spacing
is one eighth of a period bounded to 250–2,000 µs. Longer stalls can still
lose ticks. Timer changes, controller resets, other interrupt routes and
guest restarts invalidate the old backlog. The APIC and multiprocessor
HALs are outside this qualification.

Verify on J516c hardware using paired guest and firmware interval measurements
(checking `benchmark.clear_interval_ms` in the reduced GlassXP receipt). Report
both signed errors and the interval length. A short match does not bound
long-term drift, sleep or suspend/resume.
