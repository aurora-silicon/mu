// ---------------------------------------------------------------------------
// I/O APIC (0xFEC00000: IOREGSEL 0x00, IOWIN 0x10)
// ---------------------------------------------------------------------------

static CSM_BOOL
LapicVcpuRunning (
  CSM_MACHINE  *M,
  CSM_U32      VcpuId
  )
{
  if (VcpuId == 0u) {
    return CSM_TRUE;
  }
  {
    CSM_AP_VCPU  *Ap = CsmGetApVcpu (M, VcpuId);
    return (Ap != NULL) &&
           (__atomic_load_n (&Ap->State, __ATOMIC_ACQUIRE) == CSM_AP_RUNNING);
  }
}

static CSM_BOOL
LapicIsSwEnabled (
  CSM_MACHINE  *M,
  CSM_U32      VcpuId
  )
{
  CSM_CPU_STATE    *Cpu = CsmVcpuCpu (M, VcpuId);
  CSM_LAPIC_STATE  *L   = CsmVcpuLapic (M, VcpuId);
  CSM_U64          Base = __atomic_load_n (&Cpu->MsrApicBase, __ATOMIC_ACQUIRE);
  CSM_U32          Svr  = __atomic_load_n (&L->Svr, __ATOMIC_ACQUIRE);

  if (Base != 0ULL && (Base & (1ULL << 11)) == 0ULL) {
    return CSM_FALSE;
  }
  return (Svr & 0x100u) != 0u;
}

static CSM_BOOL
LapicLogicalMatch (
  const CSM_LAPIC_STATE  *L,
  CSM_U8                 Dest
  )
{
  CSM_U32  Dfr = __atomic_load_n (&L->Dfr, __ATOMIC_ACQUIRE) >> 28;
  CSM_U8   Ldr = (CSM_U8)((__atomic_load_n (&L->Ldr, __ATOMIC_ACQUIRE) >> 24) & 0xFFu);

  if (Dfr == 0x0Fu) {
    // Flat logical destination model (up to 8 CPUs); LDR==0 never matches
    return (Dest & Ldr) != 0u;
  }
  if (Dfr == 0x00u) {
    // Hierarchical cluster logical destination model (>8 CPUs, up to 60 CPUs)
    CSM_U8  DestCluster = (CSM_U8)(Dest >> 4);
    CSM_U8  DestMask    = (CSM_U8)(Dest & 0x0Fu);
    CSM_U8  LdrCluster  = (CSM_U8)(Ldr >> 4);
    CSM_U8  LdrMask     = (CSM_U8)(Ldr & 0x0Fu);
    if (DestCluster == 0x0Fu) {
      return (DestMask & LdrMask) != 0u;
    }
    return (DestCluster == LdrCluster) && ((DestMask & LdrMask) != 0u);
  }
  return CSM_FALSE;
}

static void
LapicDeliverNmiVcpu (
  CSM_MACHINE  *M,
  CSM_U32      VcpuId
  )
{
  if (!LapicVcpuRunning (M, VcpuId)) {
    return;
  }
  if (VcpuId == 0u) {
    __atomic_store_n (&M->BspPendingNmi, 1u, __ATOMIC_RELEASE);
  } else {
    CSM_AP_VCPU  *Ap = CsmGetApVcpu (M, VcpuId);
    if (Ap != NULL) {
      __atomic_store_n (&Ap->PendingNmi, 1u, __ATOMIC_RELEASE);
    }
  }
  CsmWakeEvent ();
}

static CSM_U32
LapicLowPriScore (
  CSM_MACHINE  *M,
  CSM_U32      VcpuId
  )
{
  CSM_CPU_STATE  *Cpu       = CsmVcpuCpu (M, VcpuId);
  CSM_U32        PprClass   = LapicComputePprVcpu (M, VcpuId) >> 4;
  CSM_U64        Flags      = __atomic_load_n (&Cpu->Rflags, __ATOMIC_RELAXED);
  CSM_U32        Halted     = __atomic_load_n (&Cpu->Halted, __ATOMIC_RELAXED);
  CSM_U32        IfOff      = ((Flags & X86_FLAG_IF) == 0ULL) ? 1u : 0u;
  CSM_U32        NotHalted  = (Halted == 0u) ? 1u : 0u;

  return (PprClass << 2) | (IfOff << 1) | NotHalted;
}

static CSM_BOOL
IoApicDeliverToTargets (
  CSM_MACHINE  *M,
  CSM_U64      Ent,
  CSM_U8       Vec,
  CSM_BOOL     IsLevel
  )
{
  CSM_U32   N         = (M->NumVcpus >= 1u && M->NumVcpus <= CSM_MAX_VCPUS) ? M->NumVcpus : 1u;
  CSM_BOOL  Logical   = ((Ent >> 11) & 1ULL) != 0ULL;
  CSM_U32   DelivMode = (CSM_U32)((Ent >> 8) & 0x07u);
  CSM_U8    Dest      = (CSM_U8)((Ent >> 56) & 0xFFu);
  CSM_BOOL  Delivered = CSM_FALSE;
  CSM_U32   BestId    = N;
  CSM_U32   BestScore = 0xFFFFFFFFu;
  CSM_U32   StartIdx;

  if (N == 1u) {
    if (DelivMode == 4u) {
      LapicDeliverNmiVcpu (M, 0u);
      return CSM_TRUE;
    }
    if (!LapicIsSwEnabled (M, 0u)) {
      return CSM_FALSE;
    }
    LapicSetIrrVcpu (M, 0u, Vec, IsLevel);
    return CSM_TRUE;
  }

  StartIdx = (DelivMode == 1u)
             ? (__atomic_fetch_add (&sGxpApic.LowPriRr, 1u, __ATOMIC_RELAXED) % N)
             : 0u;

  for (CSM_U32 Step = 0u; Step < N; Step++) {
    CSM_U32          Id = (StartIdx + Step) % N;
    CSM_LAPIC_STATE  *L = CsmVcpuLapic (M, Id);
    CSM_BOOL         Match;

    if (!LapicVcpuRunning (M, Id)) {
      continue;
    }
    if (DelivMode != 4u && !LapicIsSwEnabled (M, Id)) {
      continue;
    }

    if (!Logical) {
      CSM_U8  ApicId = (CSM_U8)((__atomic_load_n (&L->Id, __ATOMIC_ACQUIRE) >> 24) & 0xFFu);
      Match = (Dest == ApicId || Dest == 0xFFu);
    } else {
      Match = LapicLogicalMatch (L, Dest);
    }

    if (!Match) {
      continue;
    }

    if (DelivMode == 4u) {
      LapicDeliverNmiVcpu (M, Id);
      Delivered = CSM_TRUE;
    } else if (DelivMode == 1u) {
      CSM_U32  Score = LapicLowPriScore (M, Id);
      if (Score < BestScore) {
        BestScore = Score;
        BestId    = Id;
      }
    } else {
      LapicSetIrrVcpu (M, Id, Vec, IsLevel);
      Delivered = CSM_TRUE;
    }
  }

  if (DelivMode == 1u && BestId < N) {
    LapicSetIrrVcpu (M, BestId, Vec, IsLevel);
    Delivered = CSM_TRUE;
  }

  return Delivered;
}

static void
IoApicServiceGsi (
  CSM_MACHINE  *M,
  CSM_U8       Gsi,
  CSM_BOOL     RisingEdge
  )
{
  CSM_U64   Ent;
  CSM_U8    Vec;
  CSM_U32   DelivMode;
  CSM_BOOL  IsLevel;
  CSM_BOOL  LineHigh;

  if (Gsi >= 24u) {
    return;
  }

  Ent = __atomic_load_n (&M->IoApic.Redir[Gsi], __ATOMIC_ACQUIRE);
  if (Ent & (1ULL << 16)) {
    return;  // Masked
  }

  DelivMode = (CSM_U32)((Ent >> 8) & 0x07u);
  if (DelivMode != 0u && DelivMode != 1u && DelivMode != 4u) {
    return;  // Fixed (0), Lowest Priority (1), and NMI (4)
  }

  Vec = (CSM_U8)(Ent & 0xFFu);
  if (DelivMode != 4u && Vec < 0x10u) {
    return;
  }

  IsLevel  = (Ent & (1ULL << 15)) != 0ULL;
  LineHigh = (M->IoApic.LineState & (1u << Gsi)) != 0u;

  if (DelivMode == 4u) {
    if (IsLevel ? LineHigh : RisingEdge) {
      (void)IoApicDeliverToTargets (M, Ent, 2u, CSM_FALSE);
    }
    return;
  }

  if (IsLevel) {
    if (LineHigh && (M->IoApic.RemoteIrr & (1u << Gsi)) == 0u) {
      if (IoApicDeliverToTargets (M, Ent, Vec, CSM_TRUE)) {
        M->IoApic.RemoteIrr |= (1u << Gsi);
        __atomic_store_n (&M->IoApic.Redir[Gsi], Ent | (1ULL << 14), __ATOMIC_RELEASE);
      }
    }
  } else {
    if (RisingEdge) {
      (void)IoApicDeliverToTargets (M, Ent, Vec, CSM_FALSE);
    }
  }
}

static void
IoApicServicePendingLevel (
  CSM_MACHINE  *M
  )
{
  CSM_U8  Gsi;

  if (!M) {
    return;
  }
  for (Gsi = 0u; Gsi < 24u; Gsi++) {
    CSM_U64  Ent = __atomic_load_n (&M->IoApic.Redir[Gsi], __ATOMIC_ACQUIRE);
    if ((Ent & (1ULL << 16)) == 0ULL &&
        (Ent & (1ULL << 15)) != 0ULL &&
        (M->IoApic.LineState & (1u << Gsi)) != 0u &&
        (M->IoApic.RemoteIrr & (1u << Gsi)) == 0u)
    {
      IoApicServiceGsi (M, Gsi, CSM_FALSE);
    }
  }
}

static void
IoApicSetLine (
  CSM_MACHINE  *M,
  CSM_U8       Gsi,
  CSM_BOOL     Level
  )
{
  CSM_BOOL  Prev;

  if (Gsi >= 24u) {
    return;
  }

  Prev = (M->IoApic.LineState & (1u << Gsi)) != 0u;
  if (Level) {
    M->IoApic.LineState |= (1u << Gsi);
  } else {
    M->IoApic.LineState &= ~(1u << Gsi);
  }

  IoApicServiceGsi (M, Gsi, (Level && !Prev));
}

static void
IoApicEoiBroadcast (
  CSM_MACHINE  *M,
  CSM_U8       Vec
  )
{
  CSM_U8  Gsi;

  for (Gsi = 0u; Gsi < 24u; Gsi++) {
    CSM_U64  Ent = __atomic_load_n (&M->IoApic.Redir[Gsi], __ATOMIC_ACQUIRE);
    if ((Ent & 0xFFu) == Vec &&
        (Ent & (1ULL << 15)) != 0ULL &&
        (M->IoApic.RemoteIrr & (1u << Gsi)) != 0u)
    {
      M->IoApic.RemoteIrr &= ~(1u << Gsi);
      __atomic_store_n (&M->IoApic.Redir[Gsi], Ent & ~(1ULL << 14), __ATOMIC_RELEASE);
      IoApicServiceGsi (M, Gsi, CSM_FALSE);
    }
  }
}

CSM_U32
CsmIoApicRead (
  CSM_MACHINE  *M,
  CSM_U32      Off
  )
{
  CSM_U32  Sel;

  if (!M) {
    return 0;
  }

  if (Off == 0x00u) {
    return M->IoApic.RegSel;
  }
  if (Off != 0x10u) {
    return 0;
  }

  Sel = M->IoApic.RegSel;
  if (Sel == 0x00u) {
    return M->IoApic.Id;
  }
  if (Sel == 0x01u) {
    return 0x00170011u;  // 24 entries (max redir 23 = 0x17), version 0x11
  }
  if (Sel == 0x02u) {
    return M->IoApic.Id;  // Arbitration ID tracks IOAPIC ID
  }
  if (Sel >= 0x10u && Sel < 0x40u) {
    CSM_U32  Idx = (Sel - 0x10u) >> 1;
    CSM_U64  Ent = __atomic_load_n (&M->IoApic.Redir[Idx], __ATOMIC_ACQUIRE);
    if (Sel & 1u) {
      return (CSM_U32)(Ent >> 32);
    }
    return (CSM_U32)(Ent & 0xFFFFFFFFULL);
  }
  return 0;
}

void
CsmIoApicWrite (
  CSM_MACHINE  *M,
  CSM_U32      Off,
  CSM_U32      Val
  )
{
  CSM_U32  Sel;

  if (!M) {
    return;
  }

  if (Off == 0x00u) {
    M->IoApic.RegSel = Val & 0xFFu;
    return;
  }
  if (Off == 0x40u) {
    // IOAPIC EOI register
    IoApicEoiBroadcast (M, (CSM_U8)(Val & 0xFFu));
    return;
  }
  if (Off != 0x10u) {
    return;
  }

  Sel = M->IoApic.RegSel;
  if (Sel == 0x00u) {
    // Allow full 8-bit xAPIC IOAPIC IDs (required when 16..32 CPUs occupy IDs 0..31)
    M->IoApic.Id = Val & 0xFF000000u;
    return;
  }
  if (Sel >= 0x10u && Sel < 0x40u) {
    CSM_U32  Idx = (Sel - 0x10u) >> 1;
    CSM_U64  Cur = __atomic_load_n (&M->IoApic.Redir[Idx], __ATOMIC_ACQUIRE);
    if (Sel & 1u) {
      CSM_U64  Next = (Cur & 0x00000000FFFFFFFFULL) | ((CSM_U64)(Val & 0xFF000000u) << 32);
      __atomic_store_n (&M->IoApic.Redir[Idx], Next, __ATOMIC_RELEASE);
      IoApicServiceGsi (M, (CSM_U8)Idx, CSM_FALSE);
    } else {
      CSM_U32  RoRemoteIrr;
      CSM_U64  Next;
      // Preserve read-only RemoteIRR bit (14) if still level-triggered; clear if switched to edge
      if ((Val & (1u << 15)) == 0u) {
        M->IoApic.RemoteIrr &= ~(1u << Idx);
        RoRemoteIrr          = 0u;
      } else {
        RoRemoteIrr = (CSM_U32)(Cur & (1ULL << 14));
      }
      // Mask off RO bits 12 (DeliveryStatus), 14 (RemoteIRR), and reserved bits [31:17]
      Val &= 0x0001AFFFu;
      Next = (Cur & 0xFFFFFFFF00000000ULL) | (CSM_U64)(Val | RoRemoteIrr);
      __atomic_store_n (&M->IoApic.Redir[Idx], Next, __ATOMIC_RELEASE);
      // If unmasked & level-triggered & line is currently asserted, deliver immediately
      IoApicServiceGsi (M, (CSM_U8)Idx, CSM_FALSE);
      if (Idx == 0u && ((Val & 0x00010700u) == 0x00000700u) && PicChipPendingIrq (&M->Pic.Master) >= 0) {
        __atomic_store_n (&M->Cpu.IrqCheckPending, 1u, __ATOMIC_SEQ_CST);
      }
    }
  }
}

// ---------------------------------------------------------------------------
// Local APIC (0xFEE00000)
// ---------------------------------------------------------------------------

static CSM_U32
LapicTimerDivisor (
  CSM_U32  Dcr
  )
{
  CSM_U32  Code = ((Dcr & 0x08u) >> 1) | (Dcr & 0x03u);
  switch (Code) {
    case 0: return 2u;
    case 1: return 4u;
    case 2: return 8u;
    case 3: return 16u;
    case 4: return 32u;
    case 5: return 64u;
    case 6: return 128u;
    case 7: return 1u;
    default: return 1u;
  }
}

static CSM_S32
LapicHighestBit256 (
  const CSM_U32  Bits[8]
  )
{
  CSM_S32  W;
  CSM_S32  B;

  for (W = 7; W >= 0; W--) {
    CSM_U32 Word = __atomic_load_n (&Bits[W], __ATOMIC_ACQUIRE);
    if (Word != 0) {
      for (B = 31; B >= 0; B--) {
        if (Word & (1u << (CSM_U32)B)) {
          return W * 32 + B;
        }
      }
    }
  }
  return -1;
}

static inline void
LapicSyncIrrMaxVcpu (
  CSM_MACHINE  *M,
  CSM_U32      VcpuId
  )
{
  CSM_CPU_STATE    *Cpu = CsmVcpuCpu (M, VcpuId);
  CSM_LAPIC_STATE  *L   = CsmVcpuLapic (M, VcpuId);

  for (;;) {
    CSM_S32  Top = LapicHighestBit256 (L->Irr);
    CSM_U32  Val = (Top > 0) ? (CSM_U32)Top : 0u;
    __atomic_store_n (&Cpu->LapicIrrMaxVec, Val, __ATOMIC_SEQ_CST);
    {
      CSM_S32  Verify = LapicHighestBit256 (L->Irr);
      CSM_U32  VVal   = (Verify > 0) ? (CSM_U32)Verify : 0u;
      if (VVal == Val) {
        break;
      }
    }
  }
}

static void
LapicSetIrrVcpu (
  CSM_MACHINE  *M,
  CSM_U32      VcpuId,
  CSM_U8       Vec,
  CSM_BOOL     IsLevel
  )
{
  CSM_U32          W   = (CSM_U32)Vec >> 5;
  CSM_U32          Bit = 1u << ((CSM_U32)Vec & 31u);
  CSM_LAPIC_STATE  *L  = CsmVcpuLapic (M, VcpuId);

  if (Vec < 0x10u) {
    return;
  }

  if (IsLevel) {
    __atomic_fetch_or (&L->Tmr[W], Bit, __ATOMIC_RELEASE);
  } else {
    __atomic_fetch_and (&L->Tmr[W], ~Bit, __ATOMIC_RELEASE);
  }
  __atomic_fetch_or (&L->Irr[W], Bit, __ATOMIC_SEQ_CST);
  LapicSyncIrrMaxVcpu (M, VcpuId);
  __atomic_store_n (&CsmVcpuCpu (M, VcpuId)->IrqCheckPending, 1u, __ATOMIC_SEQ_CST);
  CsmWakeEvent ();
}

static CSM_U32
LapicEffectiveTprVcpu (
  CSM_MACHINE  *M,
  CSM_U32      VcpuId
  )
{
  CSM_CPU_STATE    *Cpu = CsmVcpuCpu (M, VcpuId);
  CSM_LAPIC_STATE  *L   = CsmVcpuLapic (M, VcpuId);
  CSM_U64          Cr8  = __atomic_load_n (&Cpu->Cr8, __ATOMIC_ACQUIRE);
  CSM_U32          Tpr  = __atomic_load_n (&L->Tpr, __ATOMIC_ACQUIRE);
  return (CSM_U32)(((Cr8 & 0x0Fu) << 4) | (Tpr & 0x0Fu));
}

static CSM_U32
LapicComputePprVcpu (
  CSM_MACHINE  *M,
  CSM_U32      VcpuId
  )
{
  CSM_LAPIC_STATE  *L      = CsmVcpuLapic (M, VcpuId);
  CSM_U32          Tpr     = LapicEffectiveTprVcpu (M, VcpuId);
  CSM_S32          TopIsr  = LapicHighestBit256 (L->Isr);
  CSM_U32          IsrCls  = (TopIsr >= 0) ? ((CSM_U32)TopIsr & 0xF0u) : 0u;

  if ((Tpr & 0xF0u) >= IsrCls) {
    return Tpr;
  }
  return IsrCls;
}

static CSM_U32
LapicTimerCurrentCountVcpu (
  CSM_MACHINE  *M,
  CSM_U32      VcpuId,
  CSM_U64      NowNs
  )
{
  CSM_LAPIC_STATE  *L = CsmVcpuLapic (M, VcpuId);
  CSM_U64          ElapsedNs;
  CSM_U64          StepNs;
  CSM_U64          RemNs;
  CSM_U32          Mode;

  if (L->TimerInit == 0 || L->TimerPeriodNs == 0) {
    return 0;
  }

  StepNs    = (CSM_U64)LapicTimerDivisor (L->TimerDcr) * 10ULL;
  ElapsedNs = (NowNs >= L->TimerStartNs) ? (NowNs - L->TimerStartNs) : 0ULL;
  Mode      = (L->LvtTimer >> 17) & 0x03u;

  if (Mode == 0u) {
    if (ElapsedNs >= L->TimerPeriodNs) {
      return 0;
    }
    RemNs = L->TimerPeriodNs - ElapsedNs;
    return (CSM_U32)(RemNs / StepNs);
  }
  if (Mode == 1u) {
    RemNs = L->TimerPeriodNs - (ElapsedNs % L->TimerPeriodNs);
    return (CSM_U32)(RemNs / StepNs);
  }
  return 0;
}

void
CsmLapicTickVcpu (
  CSM_MACHINE  *M,
  CSM_U32      VcpuId,
  CSM_U64      NowNs
  )
{
  CSM_LAPIC_STATE  *L = CsmVcpuLapic (M, VcpuId);
  CSM_U32          Mode;
  CSM_U8           Vec;
  CSM_BOOL         Masked;

  if (!M || L->TimerInit == 0u || L->TimerPeriodNs == 0ULL) {
    return;
  }

  if (NowNs < L->TimerStartNs || (NowNs - L->TimerStartNs) < L->TimerPeriodNs) {
    return;
  }

  Mode   = (L->LvtTimer >> 17) & 0x03u;
  Masked = (L->LvtTimer & (1u << 16)) != 0u;
  Vec    = (CSM_U8)(L->LvtTimer & 0xFFu);

  if (Mode == 0u) {
    L->TimerPeriodNs = 0ULL;
  } else if (Mode == 1u) {
    CSM_U64  Periods = (NowNs - L->TimerStartNs) / L->TimerPeriodNs;
    L->TimerStartNs += Periods * L->TimerPeriodNs;
  } else {
    return;
  }

  if (!Masked && LapicIsSwEnabled (M, VcpuId) && Vec >= 0x10u) {
    LapicSetIrrVcpu (M, VcpuId, Vec, CSM_FALSE);
  }
}

CSM_U64
CsmLapicRead (
  CSM_MACHINE  *M,
  CSM_U32      Off
  )
{
  CSM_U32          VcpuId;
  CSM_LAPIC_STATE  *L;

  if (!M) {
    return 0;
  }

  VcpuId = CsmGetVcpuId ();
  L      = CsmVcpuLapic (M, VcpuId);
  Off   &= 0xFF0u;

  if (Off >= 0x100u && Off <= 0x170u) {
    return __atomic_load_n (&L->Isr[(Off - 0x100u) >> 4], __ATOMIC_ACQUIRE);
  }
  if (Off >= 0x180u && Off <= 0x1F0u) {
    return __atomic_load_n (&L->Tmr[(Off - 0x180u) >> 4], __ATOMIC_ACQUIRE);
  }
  if (Off >= 0x200u && Off <= 0x270u) {
    return __atomic_load_n (&L->Irr[(Off - 0x200u) >> 4], __ATOMIC_ACQUIRE);
  }

  switch (Off) {
    case 0x020: return __atomic_load_n (&L->Id, __ATOMIC_ACQUIRE);
    case 0x030: return 0x00050014u;
    case 0x080: return LapicEffectiveTprVcpu (M, VcpuId);
    case 0x090: return 0;
    case 0x0A0: return LapicComputePprVcpu (M, VcpuId);
    case 0x0D0: return __atomic_load_n (&L->Ldr, __ATOMIC_ACQUIRE);
    case 0x0E0: return __atomic_load_n (&L->Dfr, __ATOMIC_ACQUIRE);
    case 0x0F0: return __atomic_load_n (&L->Svr, __ATOMIC_ACQUIRE);
    case 0x280: return L->Esr;
    case 0x300: return L->IcrLo & ~(1u << 12);
    case 0x310: return L->IcrHi;
    case 0x320: return L->LvtTimer;
    case 0x330: return L->LvtThermal;
    case 0x340: return L->LvtPerf;
    case 0x350: return L->LvtLint0;
    case 0x360: return L->LvtLint1;
    case 0x370: return L->LvtError;
    case 0x380: return L->TimerInit;
    case 0x390: return LapicTimerCurrentCountVcpu (M, VcpuId, GetNowNs (M));
    case 0x3E0: return L->TimerDcr;
    default:    return 0;
  }
}

void
CsmLapicWrite (
  CSM_MACHINE  *M,
  CSM_U32      Off,
  CSM_U32      Val
  )
{
  CSM_U32          VcpuId;
  CSM_CPU_STATE    *Cpu;
  CSM_LAPIC_STATE  *L;

  if (!M) {
    return;
  }

  VcpuId = CsmGetVcpuId ();
  Cpu    = CsmVcpuCpu (M, VcpuId);
  L      = CsmVcpuLapic (M, VcpuId);
  Off   &= 0xFF0u;

  switch (Off) {
    case 0x020:  // ID
      __atomic_store_n (&L->Id, Val & 0xFF000000u, __ATOMIC_RELEASE);
      break;

    case 0x080:  // TPR (sync with Cpu->Cr8!)
      __atomic_store_n (&L->Tpr, Val & 0xFFu, __ATOMIC_RELEASE);
      __atomic_store_n (&Cpu->Cr8, (CSM_U64)((Val >> 4) & 0x0Fu), __ATOMIC_RELEASE);
      __atomic_store_n (&Cpu->IrqCheckPending, 1u, __ATOMIC_SEQ_CST);
      break;

    case 0x0B0:  // EOI
    {
      CSM_S32  Top = LapicHighestBit256 (L->Isr);
      if (Top >= 0) {
        CSM_U32  W   = (CSM_U32)Top >> 5;
        CSM_U32  Bit = 1u << ((CSM_U32)Top & 31u);
        __atomic_fetch_and (&L->Isr[W], ~Bit, __ATOMIC_ACQ_REL);
        if (__atomic_load_n (&L->Tmr[W], __ATOMIC_ACQUIRE) & Bit) {
          CsmDevLock (M);
          IoApicEoiBroadcast (M, (CSM_U8)Top);
          CsmDevUnlock (M);
        }
      }
      __atomic_store_n (&Cpu->IrqCheckPending, 1u, __ATOMIC_SEQ_CST);
      break;
    }

    case 0x0D0:  // LDR
    {
      CSM_U32  NewLdr = Val & 0xFF000000u;
      __atomic_store_n (&L->Ldr, NewLdr, __ATOMIC_RELEASE);
      if (NewLdr != 0u && LapicIsSwEnabled (M, VcpuId)) {
        CsmDevLock (M);
        IoApicServicePendingLevel (M);
        CsmDevUnlock (M);
      }
      break;
    }

    case 0x0E0:  // DFR
      __atomic_store_n (&L->Dfr, (Val & 0xF0000000u) | 0x0FFFFFFFu, __ATOMIC_RELEASE);
      break;

    case 0x0F0:  // SVR
    {
      CSM_U32   OldSvr = __atomic_load_n (&L->Svr, __ATOMIC_ACQUIRE);
      CSM_BOOL  WasEn  = (OldSvr & 0x100u) != 0u;
      CSM_U32   NewSvr = Val & 0x000003FFu;
      __atomic_store_n (&L->Svr, NewSvr, __ATOMIC_RELEASE);
      if (WasEn && (NewSvr & 0x100u) == 0u) {
        L->LvtTimer   |= (1u << 16);
        L->LvtThermal |= (1u << 16);
        L->LvtPerf    |= (1u << 16);
        L->LvtLint0   |= (1u << 16);
        L->LvtLint1   |= (1u << 16);
        L->LvtError   |= (1u << 16);
      } else if ((NewSvr & 0x100u) != 0u) {
        __atomic_store_n (&Cpu->IrqCheckPending, 1u, __ATOMIC_SEQ_CST);
        if (!WasEn) {
          CsmDevLock (M);
          IoApicServicePendingLevel (M);
          CsmDevUnlock (M);
        }
      }
      break;
    }

    case 0x280:  // ESR
      L->Esr = 0u;
      break;

    case 0x300:  // ICR_LO (SMP IPI: Self, Broadcast, Physical, Flat/Cluster Logical, LowPri, INIT, SIPI, NMI)
    {
      CSM_U32   Shorthand      = (Val >> 18) & 0x03u;
      CSM_U32   DelivMode      = (Val >> 8) & 0x07u;
      CSM_BOOL  Logical        = (Val & (1u << 11)) != 0u;
      CSM_BOOL  LevelAsrt      = (Val & (1u << 14)) != 0u;
      CSM_BOOL  TriggerLevel   = (Val & (1u << 15)) != 0u;
      CSM_BOOL  IsInitDeassert = (DelivMode == 5u) && TriggerLevel && !LevelAsrt;
      CSM_U8    Dest           = (CSM_U8)((L->IcrHi >> 24) & 0xFFu);
      CSM_U8    Vec            = (CSM_U8)(Val & 0xFFu);
      CSM_U32   N              = (M->NumVcpus >= 1u && M->NumVcpus <= CSM_MAX_VCPUS) ? M->NumVcpus : 1u;
      CSM_U32   BestId         = N;
      CSM_U32   BestScore      = 0xFFFFFFFFu;
      CSM_U32   StartIdx       = (DelivMode == 1u && N > 1u)
                                 ? (__atomic_fetch_add (&sGxpApic.LowPriRr, 1u, __ATOMIC_RELAXED) % N)
                                 : 0u;

      L->IcrLo = Val & ~(1u << 12);

      if (IsInitDeassert) {
        break;
      }

      for (CSM_U32 Step = 0u; Step < N; Step++) {
        CSM_U32   TId   = (StartIdx + Step) % N;
        CSM_BOOL  Match = CSM_FALSE;
        if (Shorthand == 1u) {
          Match = (TId == VcpuId);
        } else if (Shorthand == 2u) {
          Match = CSM_TRUE;
        } else if (Shorthand == 3u) {
          Match = (TId != VcpuId);
        } else {
          CSM_LAPIC_STATE  *TL = CsmVcpuLapic (M, TId);
          if (!Logical) {
            CSM_U8  TApic = (CSM_U8)((__atomic_load_n (&TL->Id, __ATOMIC_ACQUIRE) >> 24) & 0xFFu);
            Match = (Dest == TApic || Dest == 0xFFu);
          } else {
            Match = LapicLogicalMatch (TL, Dest);
          }
        }
        if (!Match) {
          continue;
        }

        if ((DelivMode == 0u || DelivMode == 1u) && Vec >= 0x10u) {
          if (!LapicVcpuRunning (M, TId) || !LapicIsSwEnabled (M, TId)) {
            continue;
          }
          if (DelivMode == 1u) {
            CSM_U32  Score = LapicLowPriScore (M, TId);
            if (Score < BestScore) {
              BestScore = Score;
              BestId    = TId;
            }
          } else {
            LapicSetIrrVcpu (M, TId, Vec, CSM_FALSE);
          }
        } else if (DelivMode == 4u) {
          LapicDeliverNmiVcpu (M, TId);
        } else if (DelivMode == 5u && TId > 0u) {
          CSM_AP_VCPU  *Ap = CsmGetApVcpu (M, TId);
          if (Ap != NULL) {
            __atomic_store_n (&Ap->PendingNmi, 0u, __ATOMIC_RELEASE);
            __atomic_store_n (&Ap->State, CSM_AP_WAIT_SIPI, __ATOMIC_RELEASE);
            CsmWakeEvent ();
          }
        } else if (DelivMode == 6u && TId > 0u) {
          CSM_AP_VCPU  *Ap = CsmGetApVcpu (M, TId);
          if (Ap != NULL) {
            CSM_U32  St = __atomic_load_n (&Ap->State, __ATOMIC_ACQUIRE);
            if ((St == CSM_AP_WAIT_SIPI || St == CSM_AP_WAIT_INIT) &&
                __atomic_compare_exchange_n (&Ap->State, &St, CSM_AP_OFF, CSM_FALSE,
                                             __ATOMIC_ACQ_REL, __ATOMIC_RELAXED))
            {
              CSM_U32  OldSipi = __atomic_load_n (&Ap->SipiVector, __ATOMIC_RELAXED);
              CSM_U32  NextSeq = ((OldSipi >> 8) + 1u) & 0x00FFFFFFu;
              if (NextSeq == 0u) {
                NextSeq = 1u;
              }
              __atomic_store_n (&Ap->Lapic.Svr, 0x000000FFu, __ATOMIC_RELEASE);
              __atomic_store_n (&Ap->Lapic.Ldr, 0u, __ATOMIC_RELEASE);
              __atomic_store_n (&Ap->PendingNmi, 0u, __ATOMIC_RELEASE);
              __atomic_store_n (&Ap->SipiVector, (NextSeq << 8) | (CSM_U32)Vec, __ATOMIC_RELEASE);
              __atomic_store_n (&Ap->State, CSM_AP_RUNNING, __ATOMIC_RELEASE);
              CsmWakeEvent ();
            }
          }
        }
      }

      if (DelivMode == 1u && Vec >= 0x10u && BestId < N) {
        LapicSetIrrVcpu (M, BestId, Vec, CSM_FALSE);
      }
      break;
    }

    case 0x310:  // ICR_HI
      L->IcrHi = Val & 0xFF000000u;
      break;

    case 0x320: L->LvtTimer   = Val & ~(1u << 12); break;
    case 0x330: L->LvtThermal = Val & ~(1u << 12); break;
    case 0x340: L->LvtPerf    = Val & ~(1u << 12); break;
    case 0x350:
      L->LvtLint0 = Val & ~(1u << 12);
      if (VcpuId == 0u && ((L->LvtLint0 & 0x00010700u) == 0x00000700u)) {
        __atomic_store_n (&Cpu->IrqCheckPending, 1u, __ATOMIC_SEQ_CST);
      }
      break;
    case 0x360: L->LvtLint1   = Val & ~(1u << 12); break;
    case 0x370: L->LvtError   = Val & ~(1u << 12); break;

    case 0x380:  // Timer Initial Count
      L->TimerInit    = Val;
      L->TimerStartNs = GetNowNs (M);
      if (Val == 0) {
        L->TimerPeriodNs = 0;
      } else {
        CSM_U64  StepNs = (CSM_U64)LapicTimerDivisor (L->TimerDcr) * 10ULL;
        L->TimerPeriodNs = (CSM_U64)Val * StepNs;
        if (L->TimerPeriodNs == 0) {
          L->TimerPeriodNs = 1;
        }
      }
      break;

    case 0x3E0:  // Timer Divide Configuration
      L->TimerDcr = Val & 0x0Bu;
      if (L->TimerInit != 0 && L->TimerPeriodNs != 0) {
        CSM_U64  StepNs = (CSM_U64)LapicTimerDivisor (L->TimerDcr) * 10ULL;
        L->TimerPeriodNs = (CSM_U64)L->TimerInit * StepNs;
      }
      break;

    default:
      break;
  }
}
