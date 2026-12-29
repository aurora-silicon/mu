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
  CSM_U64 LastTick = 0, LocalWindow = 0, StartNs = 0;
  CSM_BOOL Demand = CSM_FALSE;
  CSM_U64 Physical, Virtual;
  __asm__ volatile ("mrs %0, cntvct_el0" : "=r"(Virtual));
  __asm__ volatile ("mrs %0, cntpct_el0" : "=r"(Physical));
  Ap->GxpCounterOffset = Physical - Virtual;
  __atomic_store_n(&Ap->HostOnline, 1u, __ATOMIC_RELEASE);
  while (__atomic_load_n(&M->Running, __ATOMIC_ACQUIRE)) {
    CSM_BOOL Busy = CSM_FALSE, Scheduled = CSM_FALSE;
    for (CSM_U32 I = VcpuId; I < M->NumVcpus; I += Stride) {
#if defined(__aarch64__) || defined(_M_ARM64)
      while (__atomic_load_n(&M->GxpCooling, __ATOMIC_ACQUIRE) &&
             __atomic_load_n(&M->Running, __ATOMIC_ACQUIRE))
        __asm__ volatile ("wfe" : : : "memory");
#endif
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
        __atomic_store_n(&Peer->GxpShort, 0u, __ATOMIC_RELEASE);
        SeenSipi[I] = Sipi;
      }
      CSM_CPU_STATE *Cpu = &Peer->Cpu;
      CSM_U64 Window = __atomic_load_n(&M->GxpWindow, __ATOMIC_ACQUIRE);
      if (LocalWindow != Window) {
        Demand = CSM_FALSE;
        LocalWindow = Window;
        StartNs = CoreNowNs(M);
      }
      CSM_U32 Duration = (Window & (1ULL << (I + 24u))) ?
                         (CSM_U32)(Window & 0xFFFFFFu) : 500000u / M->GxpWorkers;
      // Only wait outside emulated instructions and all device locks.
      // A halted AP can still poll LAPIC/NMI/IPI without a work grant.
      if (Cpu->Halted && LastTick == Window &&
          !__atomic_load_n(&Peer->PendingNmi, __ATOMIC_ACQUIRE) &&
          !__atomic_load_n(&Cpu->IrqCheckPending, __ATOMIC_ACQUIRE)) {
        ++Peer->GxpHaltWaits;
        Scheduled = CSM_FALSE;
        continue;
      }
      CSM_BOOL Expired = CoreNowNs(M) - StartNs >= Duration;
      if (!Cpu->Halted && Expired && LastTick == Window &&
          !__atomic_load_n(&Peer->PendingNmi, __ATOMIC_ACQUIRE) &&
          !(Cpu->Rflags & X86_FLAG_IF && !Cpu->InhibitIrq &&
            __atomic_load_n(&Cpu->IrqCheckPending, __ATOMIC_ACQUIRE))) {
        ++Peer->GxpBudgetWaits;
        Scheduled = CSM_FALSE;
        continue;
      }
      LastTick = Window;
      if (!Cpu->Halted && !Expired) {
        CSM_U32 Active = __atomic_add_fetch(&M->GxpInBurst, 1u, __ATOMIC_RELAXED);
        CSM_U32 Peak = __atomic_load_n(&M->GxpPeakBurst, __ATOMIC_RELAXED);
        while (Active > Peak && !__atomic_compare_exchange_n(&M->GxpPeakBurst, &Peak,
               Active, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {}
        Busy = CSM_TRUE;
        for (CSM_U32 N = 0; N < 2048u && !Cpu->Halted && M->Running &&
             __atomic_load_n(&Peer->State, __ATOMIC_ACQUIRE) == CSM_AP_RUNNING &&
             __atomic_load_n(&Peer->SipiVector, __ATOMIC_ACQUIRE) == Sipi; N++) {
          if (!CsmCpuStepOne(M)) break;
          if (N >= 127u || Cpu->Cpl == 3u) Demand = CSM_TRUE;
          if ((N & 63u) == 63u &&
              (__atomic_load_n(&M->GxpCooling, __ATOMIC_ACQUIRE) ||
               CoreNowNs(M) - StartNs >= Duration)) break;
          if (__atomic_load_n(&Peer->PendingNmi, __ATOMIC_ACQUIRE)) break;
          if (!Cpu->InhibitIrq && (Cpu->Rflags & X86_FLAG_IF) &&
              __atomic_load_n(&Cpu->IrqCheckPending, __ATOMIC_ACQUIRE)) break;
        }
        __atomic_sub_fetch(&M->GxpInBurst, 1u, __ATOMIC_RELAXED);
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
      __atomic_store_n(&Peer->GxpShort, Cpu->Halted || !Demand, __ATOMIC_RELEASE);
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
