static void
CoreInitApForSipi(CSM_MACHINE *M, CSM_AP_VCPU *Ap, CSM_U8 Vec)
{
  // GlassXP NT5 HALMPS APIC/INIT/SIPI AP reset v1
  CSM_CPU_STATE *Cpu = &Ap->Cpu;
  CSM_LAPIC_STATE *L = &Ap->Lapic;

  void *SavedHwMmu = Cpu->HwMmu;
  CSM_U32 SavedApicId = __atomic_load_n(&L->Id, __ATOMIC_ACQUIRE);
  if (SavedApicId == 0u && Ap->VcpuId != 0u) {
    SavedApicId = Ap->VcpuId << 24;
  }

  // Reset LAPIC fields without transiently zeroing L->Id (preserves 2-package APIC IDs)
  __atomic_store_n(&L->Svr, 0x000000FFu, __ATOMIC_RELEASE); // Software-disabled at reset (SDM)
  __atomic_store_n(&L->Ldr, 0u, __ATOMIC_RELEASE);
  __atomic_store_n(&L->Dfr, 0xFFFFFFFFu, __ATOMIC_RELEASE);
  __atomic_store_n(&L->Tpr, 0u, __ATOMIC_RELEASE);
  __atomic_store_n(&L->Id, SavedApicId, __ATOMIC_RELEASE);
  L->Esr           = 0u;
  L->IcrLo         = 0u;
  L->IcrHi         = 0u;
  L->LvtTimer      = 0x00010000u;
  L->LvtThermal    = 0x00010000u;
  L->LvtPerf       = 0x00010000u;
  L->LvtLint0      = 0x00010000u;
  L->LvtLint1      = 0x00010000u;
  L->LvtError      = 0x00010000u;
  L->TimerInit     = 0u;
  L->TimerDcr      = 0u;
  L->TimerStartNs  = 0ULL;
  L->TimerPeriodNs = 0ULL;
  for (CSM_U32 i = 0u; i < 8u; i++) {
    __atomic_store_n(&L->Irr[i], 0u, __ATOMIC_RELEASE);
    __atomic_store_n(&L->Isr[i], 0u, __ATOMIC_RELEASE);
    __atomic_store_n(&L->Tmr[i], 0u, __ATOMIC_RELEASE);
  }
  __atomic_store_n(&Ap->PendingNmi, 0u, __ATOMIC_RELEASE);

  CsmZeroMem(Cpu, sizeof(*Cpu));
  Cpu->HwMmu = SavedHwMmu;
  CsmTlbFlushAll(Cpu);

  // Intel SDM Startup-IPI 16-bit Real Mode reset state (CS = Vec << 8, IP = 0)
  Cpu->Regs[X86_RDX]  = 0x000206A7u;
  Cpu->Rip            = 0ULL;
  Cpu->Rflags         = 0x2ULL;
  Cpu->Cr0            = 0x60000010ULL; // CD | NW | ET (Real Mode)
  Cpu->Dr[6]          = 0xFFFF0FF0ULL;
  Cpu->Dr[7]          = 0x00000400ULL;
  Cpu->FpuCw          = 0x037Fu;
  Cpu->FpuTw          = 0xFFFFu;
  Cpu->Mxcsr          = 0x1F80u;
  Cpu->A20Enabled     = (__atomic_load_n(&M->Cpu.A20Enabled, __ATOMIC_ACQUIRE) != 0u) ? 1u : 0u;
  Cpu->TsoActive      = M->TsoActive ? 1u : 0u;
  Cpu->MsrApicBase    = CSM_GPA_LAPIC_BASE | (1ULL << 11); // Global Enable, NOT BSP (bit 8 = 0)
  Cpu->MsrPat         = 0x0007040600070406ULL;
  Cpu->MsrMiscEnable  = 0x0000000000000001ULL;
  Cpu->MsrMtrrDefType = 0x0000000000000C06ULL;
  Cpu->Xcr0           = 1ULL;

  for (CSM_U32 i = 0; i < 6u; i++) {
    Cpu->Seg[i].Selector = 0u;
    Cpu->Seg[i].Base     = 0ULL;
    Cpu->Seg[i].Limit    = 0xFFFFu;
    Cpu->Seg[i].Attr     = 0x0093u;
  }
  Cpu->Seg[X86_SEG_CS].Selector = (CSM_U16)((CSM_U16)Vec << 8);
  Cpu->Seg[X86_SEG_CS].Base     = (CSM_U64)Vec << 12;
  Cpu->Seg[X86_SEG_CS].Limit    = 0xFFFFu;
  Cpu->Seg[X86_SEG_CS].Attr     = 0x009Bu;
  Cpu->Ldtr.Selector = 0u;
  Cpu->Ldtr.Base     = 0ULL;
  Cpu->Ldtr.Limit    = 0xFFFFu;
  Cpu->Ldtr.Attr     = 0x0082u;
  Cpu->Tr.Selector   = 0u;
  Cpu->Tr.Base       = 0ULL;
  Cpu->Tr.Limit      = 0xFFFFu;
  Cpu->Tr.Attr       = 0x008Bu;
  Cpu->GdtrLimit     = 0xFFFFu;
  Cpu->IdtrLimit     = 0xFFFFu;
  CsmCpuUpdateMode(Cpu);
}

void
CsmRunApWorker(CSM_MACHINE *M, CSM_U32 VcpuId)
{
  if (!M || VcpuId == 0u || VcpuId >= M->NumVcpus) {
    return;
  }
  CSM_AP_VCPU *Ap = CsmGetApVcpu(M, VcpuId);
  if (!Ap) {
    return;
  }

  // One owner per AP. Excess virtual CPUs rotate on the same hardware
  // worker, without sharing register, TLB, interrupt or timer state.
  CSM_U32 Stride = M->GxpWorkers ? M->GxpWorkers : M->NumVcpus - 1u;
  CSM_U32 SeenSipi[CSM_MAX_VCPUS] = {0};
  __atomic_store_n(&Ap->HostOnline, 1u, __ATOMIC_RELEASE);
  while (__atomic_load_n(&M->Running, __ATOMIC_ACQUIRE)) {
    CSM_BOOL Busy = CSM_FALSE, Scheduled = CSM_FALSE;
    for (CSM_U32 I = VcpuId; I < M->NumVcpus; I += Stride) {
      CSM_AP_VCPU *Peer = CsmGetApVcpu(M, I);
      if (__atomic_load_n(&Peer->State, __ATOMIC_ACQUIRE) != CSM_AP_RUNNING) {
        SeenSipi[I] = 0u;
        continue;
      }
      Scheduled = CSM_TRUE;
      CsmSetVcpuId(I);
      CSM_U32 Sipi = __atomic_load_n(&Peer->SipiVector, __ATOMIC_ACQUIRE);
      if (SeenSipi[I] != Sipi) {
        CoreInitApForSipi(M, Peer, (CSM_U8)Sipi);
        SeenSipi[I] = Sipi;
      }
      CSM_CPU_STATE *Cpu = &Peer->Cpu;
      if (!Cpu->Halted) {
        Busy = CSM_TRUE;
        for (CSM_U32 N = 0; N < 2048u && !Cpu->Halted && M->Running &&
             __atomic_load_n(&Peer->State, __ATOMIC_ACQUIRE) == CSM_AP_RUNNING &&
             __atomic_load_n(&Peer->SipiVector, __ATOMIC_ACQUIRE) == Sipi; N++) {
          if (!CsmCpuStepOne(M)) break;
          if (__atomic_load_n(&Peer->PendingNmi, __ATOMIC_ACQUIRE)) break;
          if (!Cpu->InhibitIrq && (Cpu->Rflags & X86_FLAG_IF) &&
              __atomic_load_n(&Cpu->IrqCheckPending, __ATOMIC_ACQUIRE)) break;
        }
      }
      if (__atomic_load_n(&Peer->State, __ATOMIC_ACQUIRE) != CSM_AP_RUNNING ||
          __atomic_load_n(&Peer->SipiVector, __ATOMIC_ACQUIRE) != Sipi) continue;
      CsmLapicTickVcpu(M, I, CoreNowNs(M));
      if (__atomic_exchange_n(&Peer->PendingNmi, 0u, __ATOMIC_ACQ_REL)) {
        Cpu->Halted = 0u;
        CsmDeliverExternalInterrupt(M, 2u);
      } else if ((Cpu->Rflags & X86_FLAG_IF) && !Cpu->InhibitIrq) {
        __atomic_store_n(&Cpu->IrqCheckPending, 0u, __ATOMIC_RELEASE);
        CSM_S32 Irq = CsmInterruptPollVcpu(M, I);
        if (Irq >= 0) {
          Cpu->Halted = 0u;
          CsmDeliverExternalInterrupt(M, (CSM_U8)Irq);
        }
      }
    }
    // A throttled BSP sleeps once per input interval, not once per IRQ.
    // Park APs on that same timer outside DevLock. The BSP releases them
    // with a barrier and SEV, also sent at SIPI and machine shutdown.
    if (!Scheduled || __atomic_load_n(&M->GxpCooling, __ATOMIC_ACQUIRE)) {
#if defined(__aarch64__) || defined(_M_ARM64)
      do {
        __asm__ volatile ("wfe" : : : "memory");
      } while (__atomic_load_n(&M->Running, __ATOMIC_ACQUIRE) &&
               __atomic_load_n(&M->GxpCooling, __ATOMIC_ACQUIRE));
#endif
    } else if (!Busy) {
#if defined(__aarch64__) || defined(_M_ARM64)
      for (CSM_U32 J = 0; J < 128; ++J) __asm__ volatile ("yield");
#endif
    }
  }
  CsmSetVcpuId(VcpuId);
  __atomic_store_n(&Ap->HostOnline, 0u, __ATOMIC_RELEASE);
}
