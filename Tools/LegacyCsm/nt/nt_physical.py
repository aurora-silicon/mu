# SPDX-License-Identifier: MIT
"""Opt-in J516c physical-core scheduler overlay for offline XP x64 SMP.

Applies on top of the base NT5 SMP transform (in memory) when ``physical=True``
and ``count in (4, 8, 12, 16)`` on AMD64. Keeps the BSP on a P core, switches
the interpreter and timers to ``CNTPCT_EL0``, adds 500 us atomic work-window
admission (``nt_physical_admit.inc``) and bounded AP execution
(``nt_physical_worker.inc``), and gates ``GxpBudget`` on live SMC telemetry.
"""

from __future__ import annotations

from pathlib import Path

if __package__:
    from . import _overlay
else:
    import _overlay

HERE = Path(__file__).resolve().parent

SMP_WORKER_START = "void\nCsmRunApWorker(CSM_MACHINE *M, CSM_U32 VcpuId)\n{"
SMP_WORKER_WITH_COOLING_SHA256 = (
    "e2169611e2885d543394f3d0d13cc007330eb030519b6c2dd24bb85f4f5935bc"
)


def apply_in_memory(files: dict[str, str], err_cls: type[ValueError] = ValueError) -> None:
    """Apply physical-core scheduler transforms to in-memory SMP overlay texts."""
    _, admit_inc = _overlay.read_inc(HERE / "nt_physical_admit.inc", err_cls)
    admit_inc += "\n"
    _, worker_inc = _overlay.read_inc(HERE / "nt_physical_worker.inc", err_cls)
    rep = lambda s, old, new, lbl: _overlay.replace_exact(s, old, new, lbl, err_cls)

    # 1. AuroraCsmMachine.h
    mach = files["AuroraCsmMachine.h"]
    mach = rep(
        mach,
        "  CSM_U32           GxpWorkers;  // PSCI workers, excluding BSP\n"
        "  CSM_U32           GxpCooling;\n"
        "  CSM_U32           NumVcpus;",
        "  CSM_U32           GxpWorkers;  // PSCI workers, excluding BSP\n"
        "  CSM_U32           GxpCooling;\n"
        "  CSM_U64           GxpWindow;\n"
        "  CSM_U32           GxpInBurst;\n"
        "  CSM_U32           GxpPeakBurst;\n"
        "  CSM_U32           GxpBudget;\n"
        "  CSM_U64           GxpEpochNs;\n"
        "  CSM_U32           NumVcpus;",
        "physical machine fields",
    )
    mach = rep(
        mach,
        "  volatile CSM_U32 HostOnline;     // 1 while host AP thread / PSCI core is active\n"
        "} CSM_AP_VCPU;",
        "  volatile CSM_U32 HostOnline;     // 1 while host AP thread / PSCI core is active\n"
        "  CSM_U64          GxpCounterOffset;\n"
        "  CSM_U32          GxpShort;\n"
        "  CSM_U64          GxpHaltWaits;\n"
        "  CSM_U64          GxpBudgetWaits;\n"
        "} CSM_AP_VCPU;",
        "physical ap_vcpu fields",
    )
    files["AuroraCsmMachine.h"] = mach

    # 2. AuroraCsmCore.c
    core = files["AuroraCsmCore.c"]
    core = rep(
        core,
        "static void\nCorePollInputAndPresent(CSM_MACHINE *M, CSM_U64 NowNs, CSM_BOOL Force)\n{",
        admit_inc.rstrip("\n") + "\n\n"
        "static void\nCorePollInputAndPresent(CSM_MACHINE *M, CSM_U64 NowNs, CSM_BOOL Force)\n{\n"
        "  GxpAdmitWorkers(M, NowNs);",
        "physical GxpAdmitWorkers insertion",
    )
    core = rep(
        core,
        "    CSM_U32 Budget = (M->NumVcpus > 1u) ? 16384u : kBurstInsns;",
        "    // Poll the worker windows and BSP device requests before a slow\n"
        "    // interpreter burst can consume several whole scheduling windows.\n"
        "    CSM_U32 Budget = (M->NumVcpus > 1u) ? 2048u : kBurstInsns;",
        "physical BSP burst budget",
    )
    core = _overlay.replace_span(
        core,
        SMP_WORKER_START,
        None,
        SMP_WORKER_WITH_COOLING_SHA256,
        worker_inc,
        "physical CsmRunApWorker replacement",
        err_cls,
    )
    files["AuroraCsmCore.c"] = core

    # 3. AuroraCsmUefiHost.c
    host = files["AuroraCsmUefiHost.c"]
    host = rep(
        host,
        "  UINT32                             NumVcpus;\n"
        "  UINT32                             LaunchedAps;\n"
        "  UINT64                             ApMpidrs[CSM_MAX_VCPUS];",
        "  UINT32                             NumVcpus;\n"
        "  UINT32                             LaunchedAps;\n"
        "  UINT32                             GxpPCores;\n"
        "  BOOLEAN                            GxpBspP;\n"
        "  UINT64                             ApMpidrs[CSM_MAX_VCPUS];",
        "physical host ctx fields",
    )
    host = rep(
        host,
        "  UINT64                             TimerFreq;\n"
        "  BOOLEAN                            UseCntvct;",
        "  UINT64                             TimerFreq;\n"
        "  BOOLEAN                            UseCntpct;",
        "physical host UseCntpct field",
    )
    host = rep(
        host,
        "  // Prefer untrapped CNTVCT_EL0 when live so UefiNowNs (PM_TMR/HPET/PIT/RTC/WRMSR TSC)\n"
        "  // stays locked to the exact same virtual-counter epoch as inline JIT RDTSC even when\n"
        "  // Aura EL2 advances CNTVOFF_EL2 for stolen_time during HvXfer USB block streaming.\n"
        "  if (H != NULL && H->UseCntvct) {\n"
        "    UINT64  Vct = 0ULL;\n"
        "    __asm__ volatile (\"mrs %0, cntvct_el0\" : \"=r\"(Vct));",
        "  // This interpreter has no inline JIT clock. Read the physical system\n"
        "  // counter so a timer armed on an AP and polled on the BSP uses one epoch.\n"
        "  if (H != NULL && H->UseCntpct) {\n"
        "    UINT64  Vct = 0ULL;\n"
        "    __asm__ volatile (\"mrs %0, cntpct_el0\" : \"=r\"(Vct));",
        "physical UefiNowNs cntpct",
    )
    host = rep(
        host,
        '    "smpcount", "smpwork", "smpids", "smp"\n#endif',
        '    "smpcount", "smpwork", "smpids", "smp", "workstart", "workend", "workrc",\n'
        '    "loadstart", "loadend", "loadrc"\n#endif',
        "physical desktop check names",
    )
    host = rep(
        host,
        "      Reported |= 1ULL << I;\n"
        "#ifndef GXP_PICKER_CHECK\n"
        "      // Check guest timing against an independent firmware interval.",
        "      Reported |= 1ULL << I;\n"
        '      if (!Code && (!AsciiStrCmp (Names[I], "workstart") || !AsciiStrCmp (Names[I], "workend") ||\n'
        '                    !AsciiStrCmp (Names[I], "loadstart") || !AsciiStrCmp (Names[I], "loadend"))) {\n'
        "        UINT64 Stamp = GetTimeInNanoSecond (GetPerformanceCounter ());\n"
        '        DEBUG ((DEBUG_ERROR, "[GXPCLOCK] %a %Lu\\r\\n", Names[I], Stamp));\n'
        "      }\n"
        "#ifndef GXP_PICKER_CHECK\n"
        "      // Check guest timing against an independent firmware interval.",
        "physical workload clock markers",
    )
    host = rep(
        host,
        "  H->PowerDelay = MAX (H->PowerDelay, 20000ULL);\n"
        "  if ((H->PowerDelay != 0ULL) && (H->PowerTimer == NULL)) {",
        "  H->PowerDelay = MAX (H->PowerDelay, 20000ULL);\n"
        "  // Fan status and temperature must both be valid to admit extra work.\n"
        "  // Preserve the independent whole-machine cooling delay above.\n"
        "  H->Machine->GxpBudget = (!HotValid || Hot >= 850u ||\n"
        "      (Valid & (BIT6 | BIT7)) != (BIT6 | BIT7) || !Rpm0 || !Rpm1) ?\n"
        "      1u : (Hot >= 800u ? 2u : 3u);\n"
        "  if (HotValid && (Valid & (BIT6 | BIT7)) == (BIT6 | BIT7) &&\n"
        "      Rpm0 >= 4500u && Rpm1 >= 4500u && Hot < 770u) {\n"
        "    H->Machine->GxpBudget = Hot < 740u ? 5u : 4u;\n"
        "  }\n"
        "  if ((H->PowerDelay != 0ULL) && (H->PowerTimer == NULL)) {",
        "physical thermal GxpBudget",
    )
    host = rep(
        host,
        "    UINT64       ElapS    = (NowNs - H->StartNs) / 1000000000ULL;\n"
        "    UINT32       OnlineAps = 0u;\n"
        "    for (UINT32 v = 1u; v < M->NumVcpus; v++) {",
        "    UINT64       ElapS    = (NowNs - H->StartNs) / 1000000000ULL;\n"
        "    UINT32       OnlineAps = 0u;\n"
        "    if (ElapS >= 35u && ElapS % 15u < 5u) {\n"
        "      UINT64 Fastest = 0u, Slowest = MAX_UINT64;\n"
        "      for (UINT32 V = 1; V < M->NumVcpus; ++V) {\n"
        "        UINT64 Done = __atomic_load_n (&CsmVcpuCpu (M, V)->InsnCount, __ATOMIC_RELAXED);\n"
        "        Fastest = MAX (Fastest, Done);\n"
        "        Slowest = MIN (Slowest, Done);\n"
        "      }\n"
        '      DEBUG ((DEBUG_ERROR, "[GXPCORE] budget=%u peak=%u min=%Lu max=%Lu\\r\\n",\n'
        "              M->GxpBudget, __atomic_load_n (&M->GxpPeakBurst, __ATOMIC_RELAXED),\n"
        "              Slowest, Fastest));\n"
        "    }\n"
        "    for (UINT32 v = 1u; v < M->NumVcpus; v++) {",
        "physical periodic GXPCORE stats",
    )
    host = rep(
        host,
        "    UINT64  V0 = 0ULL, V1 = 0ULL;\n"
        '    __asm__ volatile ("mrs %0, cntvct_el0" : "=r"(V0));\n'
        "    if (gBS != NULL) {\n"
        "      gBS->Stall (5);\n"
        "    }\n"
        '    __asm__ volatile ("mrs %0, cntvct_el0" : "=r"(V1));\n'
        "    H->UseCntvct = (V1 > V0);",
        "    UINT64  V0 = 0ULL, V1 = 0ULL;\n"
        '    __asm__ volatile ("mrs %0, cntpct_el0" : "=r"(V0));\n'
        "    if (gBS != NULL) {\n"
        "      gBS->Stall (5);\n"
        "    }\n"
        '    __asm__ volatile ("mrs %0, cntpct_el0" : "=r"(V1));\n'
        "    H->UseCntpct = (V1 > V0);",
        "physical cntpct probe",
    )
    host = rep(
        host,
        "        if ((Meta & AURORA_CSM_CPU_META_ALIVE) == 0ULL) {\n"
        "          continue;\n"
        "        }\n"
        "        if ((Mpidr & 0x000000FF00FFFFFFULL) == BspMpidr) {\n"
        "          continue;\n"
        "        }",
        "        // ALIVE reflects the secondary spin table. Match the executing\n"
        "        // boot CPU first, without requiring it to be a PSCI target.\n"
        "        if ((Mpidr & 0x000000FF00FFFFFFULL) == BspMpidr) {\n"
        "          H->GxpBspP = (Meta & AURORA_CSM_CPU_META_PCORE) != 0ULL;\n"
        '          DEBUG ((DEBUG_ERROR, "[GXPCORE] bsp=0x%lx p=%u secondary=%u\\r\\n",\n'
        "                  BspMpidr, H->GxpBspP, (Meta & AURORA_CSM_CPU_META_ALIVE) != 0ULL));\n"
        "          continue;\n"
        "        }\n"
        "        if ((Meta & AURORA_CSM_CPU_META_ALIVE) == 0ULL) {\n"
        "          continue;\n"
        "        }",
        "physical BSP metadata check",
    )
    host = rep(
        host,
        "      if (TargetAps > 0u) {\n"
        "        H->NumVcpus = 1u + TargetAps;\n"
        '        DEBUG ((DEBUG_ERROR, "[CSM] SMP: discovered %u secondary cores (P=%u E=%u) -> %u vCPUs\\r\\n",',
        "      if (TargetAps > 0u) {\n"
        "        H->NumVcpus = 1u + TargetAps;\n"
        "        H->GxpPCores = MIN (PCount, TargetAps) + (H->GxpBspP ? 1u : 0u);\n"
        "        // Select P cores first. Within a mixed set reserve the highest\n"
        "        // APIC IDs for P cores, where XP placed most serial work in lab.\n"
        "        if (TargetAps > PCount) {\n"
        "          for (UINT32 Lo = 1, Hi = TargetAps; Lo < Hi; ++Lo, --Hi) {\n"
        "            UINT64 Tmp = H->ApMpidrs[Lo];\n"
        "            H->ApMpidrs[Lo] = H->ApMpidrs[Hi];\n"
        "            H->ApMpidrs[Hi] = Tmp;\n"
        "          }\n"
        "        }\n"
        '        DEBUG ((DEBUG_ERROR, "[GXPCORE] physical=%u p=%u e=%u bsp_p=%u\\r\\n",\n'
        "                H->NumVcpus, H->GxpPCores, H->NumVcpus - H->GxpPCores, H->GxpBspP));\n"
        '        DEBUG ((DEBUG_ERROR, "[CSM] SMP: discovered %u secondary cores (P=%u E=%u) -> %u vCPUs\\r\\n",',
        "physical mixed P/E placement",
    )
    host = rep(
        host,
        "    H->Machine = M;\n"
        "    M->GxpWorkers = H->NumVcpus - 1u;\n"
        "    __atomic_store_n (&M->Running, CSM_TRUE, __ATOMIC_RELEASE);",
        "    H->Machine = M;\n"
        "    M->GxpWorkers = H->NumVcpus - 1u;\n"
        "    // Limit work from the first SIPI, including time before the first sample.\n"
        "    M->GxpBudget = 2u;\n"
        "    UINT64 Physical, Virtual;\n"
        '    __asm__ volatile ("mrs %0, cntvct_el0" : "=r"(Virtual));\n'
        '    __asm__ volatile ("mrs %0, cntpct_el0" : "=r"(Physical));\n'
        '    DEBUG ((DEBUG_ERROR, "[GXPCORE] physical_clock=%u bsp_offset=%Lu\\r\\n",\n'
        "            H->UseCntpct, Physical - Virtual));\n"
        "    __atomic_store_n (&M->Running, CSM_TRUE, __ATOMIC_RELEASE);",
        "physical initial GxpBudget and clock log",
    )
    host = rep(
        host,
        "    if (H->LaunchedAps && H->LaunchedAps == M->GxpWorkers && M->NumVcpus == GXP_NCPU) {\n"
        "      ExitReason = CsmMachineRun (M);",
        "    if (H->UseCntpct && H->GxpBspP && H->GxpPCores == MIN (12u, GXP_NCPU) &&\n"
        "        H->NumVcpus == GXP_NCPU && M->NumVcpus == GXP_NCPU &&\n"
        "        H->LaunchedAps == M->GxpWorkers) {\n"
        "      ExitReason = CsmMachineRun (M);",
        "physical CsmMachineRun admission",
    )
    host = rep(
        host,
        "      while (GxpAffinity (H->ApMpidrs[V]) != 1) {\n"
        "        if (UefiNowNs (H) >= Deadline) {",
        "      while (GxpAffinity (H->ApMpidrs[V]) != 1) {\n"
        "        CsmWakeEvent ();\n"
        "        if (UefiNowNs (H) >= Deadline) {",
        "physical park loop wake",
    )
    host = rep(
        host,
        '      DEBUG ((DEBUG_ERROR, "[GXPSMP] parked=%u\\r\\n", V));\n'
        "    }\n"
        "    for (UINT32 V = 0; V < M->NumVcpus; ++V) {",
        '      DEBUG ((DEBUG_ERROR, "[GXPSMP] parked=%u\\r\\n", V));\n'
        "      CSM_AP_VCPU *Parked = CsmGetApVcpu (M, V);\n"
        '      DEBUG ((DEBUG_ERROR, "[GXPCORE] ap=%u offset=%Lu\\r\\n", V, Parked->GxpCounterOffset));\n'
        '      DEBUG ((DEBUG_ERROR, "[GXPCORE] cpu=%u idle=%Lu waits=%Lu\\r\\n",\n'
        "              V, Parked->GxpHaltWaits, Parked->GxpBudgetWaits));\n"
        "    }\n"
        '    DEBUG ((DEBUG_ERROR, "[GXPCORE] peak_aps=%u\\r\\n", M->GxpPeakBurst));\n'
        "    for (UINT32 V = 0; V < M->NumVcpus; ++V) {",
        "physical park stats",
    )
    files["AuroraCsmUefiHost.c"] = host
