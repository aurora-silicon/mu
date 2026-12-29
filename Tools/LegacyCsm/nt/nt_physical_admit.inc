// One physical owner per CPU. The BSP keeps device service on a P core.
// All APs can execute together. Limit the wall time of their work rather
// than delaying the one CPU holding a guest spin lock for an entire rotation.
// Publish a generation and duration in one store. Each AP measures locally:
// counter offsets during USB boot can differ, so never send absolute times.
// Missed windows never accumulate. New epochs also service HLT timers.
static void
GxpAdmitWorkers(CSM_MACHINE *M, CSM_U64 NowNs)
{
  const CSM_U64 WindowNs = 500000ULL;
  if (!M->GxpWorkers || NowNs - M->GxpEpochNs < WindowNs) return;
  M->GxpEpochNs = NowNs;
  // Give every AP a minimum share, including newly woken cores. Lend
  // spare time to CPUs that used a full burst or entered user mode.
  // Interrupt-heavy idle loops do not predict sustained demand.
  CSM_U32 Mask = 0, Ready = 0;
  for (CSM_U32 I = 1; I <= M->GxpWorkers; ++I) {
    CSM_AP_VCPU *Ap = CsmGetApVcpu(M, I);
    if (__atomic_load_n(&Ap->State, __ATOMIC_ACQUIRE) == CSM_AP_RUNNING &&
        !__atomic_load_n(&Ap->GxpShort, __ATOMIC_ACQUIRE)) {
      Mask |= 1u << I;
      ++Ready;
    }
  }
  CSM_U64 Floor = WindowNs / M->GxpWorkers;
  CSM_U64 Duration = Ready ? Floor + WindowNs * (M->GxpBudget - 1u) / Ready : Floor;
  if (Duration > WindowNs) Duration = WindowNs;
  CSM_U64 Epoch = (__atomic_load_n(&M->GxpWindow, __ATOMIC_RELAXED) >> 40) + 1u;
  // One coherent snapshot: 24-bit generation, 16-bit mask, 24-bit duration.
  CSM_U64 Window = (Epoch << 40) | ((CSM_U64)Mask << 24) | Duration;
  __atomic_store_n(&M->GxpWindow, Window, __ATOMIC_RELEASE);
  CsmWakeEvent();
}
