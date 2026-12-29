static CSM_BOOL
Pit0NtCatchupEligible (
  const CSM_MACHINE   *M,
  const CSM_PIT_CHAN  *C0,
  CSM_U64             PeriodNs
  )
{
  // Active strictly after NT Standard PC HAL enables protected mode + paging,
  // remaps Master 8259A PIC away from BIOS 0x08, leaves LAPIC software-disabled,
  // and completes a periodic Mode 2/3 Channel 0 reload in [0.5 ms .. <54.9 ms].
  if (!M || !C0) {
    return CSM_FALSE;
  }
  if (M->NumVcpus != 1u) {
    return CSM_FALSE;
  }
  if ((M->Cpu.ModeFlags & (CSM_MODE_PE | CSM_MODE_PG)) != (CSM_MODE_PE | CSM_MODE_PG)) {
    return CSM_FALSE;
  }
  if ((M->Lapic.Svr & 0x100u) != 0u) {
    return CSM_FALSE;
  }
  if (M->Pic.Master.IcwStep != 0u || M->Pic.Master.VectorOffset == 0x08u) {
    return CSM_FALSE;
  }
  if (!sPit0Clock.Programmed) {
    return CSM_FALSE;
  }
  if (C0->Mode != 2u && C0->Mode != 3u) {
    return CSM_FALSE;
  }
  if (C0->Reload == 0u) {
    return CSM_FALSE;
  }
  if (C0->AccessMode == 3u && C0->WriteLo == 0u) {
    return CSM_FALSE;
  }
  if (PeriodNs < GXP_PIT0_MIN_PERIOD_NS) {
    return CSM_FALSE;
  }
  return CSM_TRUE;
}

static void
PitTickInternal (
  CSM_MACHINE  *M,
  CSM_U64      NowNs,
  CSM_BOOL     AllowCatchup
  )
{
  CSM_PIT_CHAN  *C0 = &M->Pit.Chan[0];
  CSM_U32       Rel;
  CSM_U64       PeriodNs;
  CSM_U64       ElapsedNs;
  CSM_U64       TotalTicks;
  CSM_U64       CurPeriod;
  CSM_U64       Delta;
  CSM_U64       HorizonTicks;
  CSM_U32       MaxPending;

  if (sPit0Clock.Owner != M) {
    Pit0ClockReset (M, NowNs);
  }

  // Keep Channel 2 Out fresh
  (void)PitChan2LiveOut (M, NowNs);

  // If HPET Legacy Replacement Route is active, HPET Timer 0 owns IRQ 0
  if ((M->Hpet.Config & 0x03ULL) == 0x03ULL) {
    C0->LastTickNs     = NowNs;
    sPit0Clock.Active  = 0u;
    sPit0Clock.Pending = 0u;
    return;
  }

  Rel      = PitReloadVal (C0);
  PeriodNs = ((CSM_U64)Rel * 1000000000ULL) / CSM_PIT_FREQ_HZ;
  if (PeriodNs < 1000ULL) {
    PeriodNs = 1000ULL;
  }

  if (!Pit0NtCatchupEligible (M, C0, PeriodNs)) {
    sPit0Clock.Active  = 0u;
    sPit0Clock.Pending = 0u;

    if (C0->Mode == 0u || C0->Mode == 1u) {
      if (!C0->Out && NowNs >= C0->StartNs + PeriodNs) {
        C0->Out = 1;
        CsmIrqPulse (M, 0);
      }
    } else {
      if (NowNs >= C0->LastTickNs + PeriodNs) {
        CSM_U64  Periods = (NowNs - C0->LastTickNs) / PeriodNs;
        C0->LastTickNs += Periods * PeriodNs;
        CsmIrqPulse (M, 0);
      }
    }
    return;
  }

  // Phase-locked period index using the exact ScaleNsByHz math of PitReadCounter.
  ElapsedNs  = (NowNs >= C0->StartNs) ? (NowNs - C0->StartNs) : 0ULL;
  TotalTicks = ScaleNsByHz (ElapsedNs, CSM_PIT_FREQ_HZ);
  CurPeriod  = TotalTicks / (CSM_U64)Rel;

  if (!sPit0Clock.Active) {
    // Entering NT mode: anchor cleanly without synthesizing pre-boot backlog.
    sPit0Clock.Active     = 1u;
    sPit0Clock.LastPeriod = CurPeriod;
    sPit0Clock.Pending    = 0u;
    sPit0Clock.LastIrqNs  = NowNs;
    C0->LastTickNs        = NowNs;
    return;
  }

  if (CurPeriod < sPit0Clock.LastPeriod) {
    // Defensive resync if StartNs moved forward or host clock stepped back.
    sPit0Clock.LastPeriod = CurPeriod;
    sPit0Clock.Pending    = 0u;
    sPit0Clock.LastIrqNs  = NowNs;
    C0->LastTickNs        = NowNs;
    return;
  }

  Delta        = CurPeriod - sPit0Clock.LastPeriod;
  HorizonTicks = GXP_PIT0_MAX_BACKLOG_NS / PeriodNs;
  if (HorizonTicks < 1ULL) {
    HorizonTicks = 1ULL;
  }
  MaxPending = (HorizonTicks > (CSM_U64)GXP_PIT0_MAX_BACKLOG_TICKS)
               ? GXP_PIT0_MAX_BACKLOG_TICKS
               : (CSM_U32)HorizonTicks;

  if (Delta > 0ULL) {
    sPit0Clock.LastPeriod = CurPeriod;
    C0->LastTickNs        = NowNs;

    // Real-time rollover latches IRR.0 if clear and queues excess periods.
    // If IRR.0 is already set, queue all Delta ticks so none are lost in the
    // 1-bit IRR latch.
    if ((M->Pic.Master.Irr & 1u) == 0u) {
      CsmIrqPulse (M, 0);
      sPit0Clock.LastIrqNs = NowNs;
      if (Delta > 1ULL) {
        Pit0QueueBacklog (Delta - 1ULL, MaxPending);
      }
    } else {
      Pit0QueueBacklog (Delta, MaxPending);
    }
    return;
  }

  // Drain at most one bounded, paced catch-up tick when called from
  // CsmDevicesTick (never from guest port I/O) and Master PIC IRQ 0 + CPU
  // can accept it immediately in CoreServiceInterrupts.
  if (AllowCatchup && sPit0Clock.Pending > 0u) {
    if ((M->Pic.Master.Irr & 1u) == 0u &&
        (M->Pic.Master.Isr & 1u) == 0u &&
        (M->Pic.Master.Imr & 1u) == 0u &&
        (M->Cpu.Rflags & X86_FLAG_IF) != 0ULL &&
        M->Cpu.InhibitIrq == 0u)
    {
      CSM_U64  SpacingNs = PeriodNs >> 3;
      if (SpacingNs < GXP_PIT0_MIN_SPACING_NS) {
        SpacingNs = GXP_PIT0_MIN_SPACING_NS;
      } else if (SpacingNs > GXP_PIT0_MAX_SPACING_NS) {
        SpacingNs = GXP_PIT0_MAX_SPACING_NS;
      }
      if (NowNs < sPit0Clock.LastIrqNs) {
        sPit0Clock.LastIrqNs = NowNs;
      } else if ((NowNs - sPit0Clock.LastIrqNs) >= SpacingNs) {
        sPit0Clock.Pending--;
        sPit0Clock.LastIrqNs = NowNs;
        CsmIrqPulse (M, 0);
      }
    }
  }
}

static void
Pit0SyncForRead (
  CSM_MACHINE  *M,
  CSM_U64      NowNs
  )
{
  if (sPit0Clock.Owner == M && sPit0Clock.Active) {
    PitTickInternal (M, NowNs, CSM_FALSE);
  }
}

static void
PitTick (
  CSM_MACHINE  *M,
  CSM_U64      NowNs
  )
{
  PitTickInternal (M, NowNs, CSM_TRUE);
}
