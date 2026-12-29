# SPDX-License-Identifier: MIT
"""NT 5 SMP, IDE geometry/subsystem, physical scheduler and ordered stream on an offline desktop overlay."""

from __future__ import annotations

from pathlib import Path

if __package__:
    from . import _overlay, nt_physical, nt_play, nt_topology
else:
    import _overlay
    import nt_physical
    import nt_play
    import nt_topology

HERE = Path(__file__).resolve().parent
CSM_REL = Path("Silicon/Apple/AppleSiliconPkg/Application/AuroraCsm")

SUPPORTED_COUNTS = (2, 4, 8, 12, 16, 32, 64)
PHYSICAL_COUNTS = (4, 8, 12, 16)

REQUIRED_HOST_SIGNATURES = (
    "ScratchBytes, BootMode, WantTso, FALSE))",
    "  ReqVcpus = 1u;",
    "WantHwMmu = FALSE;",
    "GxpDesktopCheck (InBuf, Len);",
    "GxpSeedRamDiskFromXfer",
    "GlassXP offline: suppress",
    "H->CsmNicEnable = H->CsmPxeEnable = H->CsmAudioEnable = FALSE;",
    "(VOID)G9Startup;",
    "(VOID)G9BootJoin;",
)

ATOMIC_START = (
    "static CSM_BOOL AtomicResolveRam(CSM_MACHINE *M, X86_SEG_ID Seg, CSM_U64 Offset, CSM_U32 Size,\n"
    "                                 CSM_U8 **HostOut, CSM_U64 *PhysOut, CSM_BOOL *FaultedOut) {\n"
)
ATOMIC_END = "  CSM_U64 Phys = 0ULL;\n"
ATOMIC_PREIMAGE_SHA256 = (
    "89ece6b714f0065026364b72ae27e638fdd077d32ed591ef508911916131cf26"
)

CORE_AP_START = (
    "static void\n"
    "CoreInitApForSipi(CSM_MACHINE *M, CSM_AP_VCPU *Ap, CSM_U8 Vec)\n"
    "{"
)
CORE_AP_PREIMAGE_SHA256 = (
    "a4b71e4a2a0b9118d8bb718b05bbe75bb40136bddaf2bfef931516d52fe8708c"
)

APIC_START = (
    "// ---------------------------------------------------------------------------\n"
    "// I/O APIC (0xFEC00000: IOREGSEL 0x00, IOWIN 0x10)\n"
    "// ---------------------------------------------------------------------------\n"
)
APIC_END = (
    "// ---------------------------------------------------------------------------\n"
    "// Unified IRQ Routing & Interrupt Polling\n"
    "// ---------------------------------------------------------------------------\n"
)
APIC_PREIMAGE_SHA256 = (
    "45e6ec16d83b18e32a6123c002856f194ae8384f1e387269efe3342e27d17635"
)


class NtSmpError(ValueError):
    """Fail-closed error raised when an offline desktop overlay cannot be transformed."""


def _transform_ide_in_memory(
    files: dict[str, str],
    originals: dict[str, str],
    overlay: Path,
    source: Path,
    *,
    amd64: bool,
) -> None:
    """Retain the installer's controller identity and exact 3 GiB NT disk capacity."""
    # The 3 GiB NT volume ends in the last partial 16x63 cylinder.
    # Report exact ATA geometry (12288x16x32) so NT can read the tail,
    # including fragmented SysWOW64 directory clusters. Leave the MBR,
    # BIOS translation, LBA capacity and storage bounds unchanged.
    storage_dst = overlay / "AuroraCsmStorage.c"
    if storage_dst.is_symlink():
        raise NtSmpError("refusing symlink AuroraCsmStorage.c in overlay")
    if "AuroraCsmStorage.c" not in files:
        storage_src = storage_dst if storage_dst.exists() else (source / "AuroraCsmStorage.c")
        _, storage_text = _overlay.read_regular_utf8(
            storage_src, "AuroraCsmStorage.c", NtSmpError
        )
        originals["AuroraCsmStorage.c"] = storage_text
        files["AuroraCsmStorage.c"] = storage_text

    if "Sectors == 6291456ULL ? 32ULL : 63ULL" in files["AuroraCsmStorage.c"]:
        raise NtSmpError("AuroraCsmStorage.c already has the NT 3 GiB IDE geometry transform")
    files["AuroraCsmStorage.c"] = _overlay.replace_exact(
        files["AuroraCsmStorage.c"],
        "CSM_MIN (Sectors, 63ULL);",
        "CSM_MIN (Sectors, Sectors == 6291456ULL ? 32ULL : 63ULL);",
        "AuroraCsmStorage.c ATA geometry",
        NtSmpError,
    )

    if amd64:
        # Preserve the virtual PIIX3 IDE subsystem used by the installer.
        # NT 5.2 otherwise creates a new PCI instance before mounting C:.
        if "AuroraCsmDevices.c" not in files:
            _, dev_text = _overlay.read_regular_utf8(
                overlay / "AuroraCsmDevices.c", "AuroraCsmDevices.c in overlay", NtSmpError
            )
            originals["AuroraCsmDevices.c"] = dev_text
            files["AuroraCsmDevices.c"] = dev_text
        marker = "    // Enable Primary & Secondary IDE decode in PIIX3 IDETIM registers"
        subsys = (
            "    CsmWriteLe16 (D->Cfg + 0x2C, 0x1AF4u);\n"
            "    CsmWriteLe16 (D->Cfg + 0x2E, 0x1100u);\n"
        )
        if subsys + marker in files["AuroraCsmDevices.c"]:
            raise NtSmpError("AuroraCsmDevices.c already has the XP x64 PIIX3 IDE subsystem")
        files["AuroraCsmDevices.c"] = _overlay.replace_exact(
            files["AuroraCsmDevices.c"],
            marker,
            subsys + marker,
            "AuroraCsmDevices.c PIIX3 IDE subsystem",
            NtSmpError,
        )


def configure_ide(overlay: Path, source: Path, *, amd64: bool) -> None:
    """Retain the installer's controller identity and exact NT disk capacity."""
    overlay = _overlay.check_dir(overlay, "overlay", NtSmpError)
    source = _overlay.check_dir(source, "source", NtSmpError)

    files: dict[str, str] = {}
    originals: dict[str, str] = {}
    _transform_ide_in_memory(files, originals, overlay, source, amd64=amd64)

    updates: dict[Path, bytes] = {}
    for name, text in files.items():
        _overlay.check_postconditions(name, originals[name], text, NtSmpError)
        updates[overlay / name] = text.encode("utf-8")
    _overlay.write_batch(updates, NtSmpError)


def _apply_smp_machine(text: str, count: int) -> str:
    rep = lambda s, old, new, lbl: _overlay.replace_exact(s, old, new, lbl, NtSmpError)
    if "#define GXP_NCPU " in text:
        raise NtSmpError("AuroraCsmMachine.h already has the NT SMP transform")
    text = rep(
        text,
        "#define AURORA_CSM_MACHINE_H_",
        f"#define AURORA_CSM_MACHINE_H_\n#define GXP_NCPU {count}u",
        "AuroraCsmMachine.h GXP_NCPU",
    )
    text = rep(
        text,
        "  void     *HwMmuArena[4];             // Per-vCPU Normal WBWA shadow PT + ExTable arenas",
        "  void     *HwMmuArena[GXP_NCPU];             // Per-vCPU Normal WBWA shadow PT + ExTable arenas",
        "AuroraCsmMachine.h HwMmuArena",
    )
    text = rep(
        text,
        "#define CSM_MAX_VCPUS 4u",
        "#define CSM_MAX_VCPUS GXP_NCPU",
        "AuroraCsmMachine.h CSM_MAX_VCPUS",
    )
    text = rep(
        text,
        '  __asm__ volatile ("sev" : : : "memory");',
        '  __asm__ volatile ("dsb ish; sev" : : : "memory");',
        "AuroraCsmMachine.h CsmWakeEvent barrier",
    )
    text = rep(
        text,
        "  // Multi-vCPU SMP state (vCPU 0 = embedded Cpu/Lapic/Jit; APs 1..N-1 in ApVcpus)\n"
        "  CSM_U32           NumVcpus;",
        "  // Multi-vCPU SMP state (vCPU 0 = embedded Cpu/Lapic/Jit; APs 1..N-1 in ApVcpus)\n"
        "  CSM_U32           GxpWorkers;  // PSCI workers, excluding BSP\n"
        "  CSM_U32           GxpCooling;\n"
        "  CSM_U32           NumVcpus;",
        "AuroraCsmMachine.h GxpWorkers/GxpCooling",
    )
    return text


def _apply_smp_cpu(text: str, atomic_inc: str) -> str:
    return _overlay.replace_span(
        text,
        ATOMIC_START,
        ATOMIC_END,
        ATOMIC_PREIMAGE_SHA256,
        atomic_inc.rstrip("\n") + "\n",
        "AuroraCsmCpu.c AtomicResolveRam",
        NtSmpError,
    )


def _apply_smp_core(text: str, core_inc: str) -> str:
    text = _overlay.replace_exact(
        text,
        "        if (!CsmCpuStepOne(M)) {\n"
        "          break;\n"
        "        }\n"
        "        if (!M->Cpu.InhibitIrq && (M->Cpu.Rflags & X86_FLAG_IF) != 0ULL) {\n"
        "          CSM_BOOL Chk = (__atomic_load_n(&M->Cpu.IrqCheckPending, __ATOMIC_ACQUIRE) != 0u);\n"
        "          if (WasInhibit || !WasIf || Chk) {\n"
        "            if (Chk) __atomic_store_n(&M->Cpu.IrqCheckPending, 0u, __ATOMIC_RELEASE);\n"
        "            if (__atomic_load_n(&M->Cpu.LapicIrrMaxVec, __ATOMIC_RELAXED) != 0u ||",
        "        if (!CsmCpuStepOne(M)) {\n"
        "          break;\n"
        "        }\n"
        "        if (__atomic_load_n(&M->BspPendingNmi, __ATOMIC_ACQUIRE) != 0u) {\n"
        "          break;\n"
        "        }\n"
        "        if (!M->Cpu.InhibitIrq && (M->Cpu.Rflags & X86_FLAG_IF) != 0ULL) {\n"
        "          CSM_BOOL Chk = (__atomic_exchange_n(&M->Cpu.IrqCheckPending, 0u, __ATOMIC_SEQ_CST) != 0u);\n"
        "          if (WasInhibit || !WasIf || Chk) {\n"
        "            if (__atomic_load_n(&M->Cpu.LapicIrrMaxVec, __ATOMIC_ACQUIRE) != 0u ||",
        "AuroraCsmCore.c BSP NMI/IRQ check",
        NtSmpError,
    )
    return _overlay.replace_span(
        text,
        CORE_AP_START,
        None,
        CORE_AP_PREIMAGE_SHA256,
        core_inc,
        "AuroraCsmCore.c CoreInitApForSipi/CsmRunApWorker",
        NtSmpError,
    )


def _apply_smp_devices(text: str, apic_inc: str, port_inc: str) -> str:
    rep = lambda s, old, new, lbl: _overlay.replace_exact(s, old, new, lbl, NtSmpError)
    if "GXP_APIC_SMP_STATE" in text or "GxpBspPort" in text:
        raise NtSmpError("AuroraCsmDevices.c already has the NT SMP transform")

    text = rep(
        text,
        "static CSM_U32  sVgaFallbackFb[CSM_VGA_FALLBACK_PIXELS];\n"
        "static CSM_U64  sSimNowNs = 0;\n",
        "static CSM_U32  sVgaFallbackFb[CSM_VGA_FALLBACK_PIXELS];\n"
        "static CSM_U64  sSimNowNs = 0;\n"
        "\n"
        "// GlassXP NT5 HALMPS APIC/IOAPIC/INIT/SIPI transform v1\n"
        "typedef struct {\n"
        "  const CSM_MACHINE  *Owner;\n"
        "  CSM_U32            LowPriRr;\n"
        "  CSM_U8             ImcrIndex;\n"
        "  CSM_U8             ImcrVal;\n"
        "} GXP_APIC_SMP_STATE;\n"
        "\n"
        "static GXP_APIC_SMP_STATE  sGxpApic;\n"
        "\n"
        "static void\n"
        "GxpApicStateReset (\n"
        "  const CSM_MACHINE  *M\n"
        "  )\n"
        "{\n"
        "  CsmZeroMem (&sGxpApic, sizeof (sGxpApic));\n"
        "  sGxpApic.Owner = M;\n"
        "}\n",
        "AuroraCsmDevices.c GXP_APIC_SMP_STATE",
    )

    text = rep(
        text,
        "static void IoApicEoiBroadcast (CSM_MACHINE *M, CSM_U8 Vec);\n"
        "static void IoApicSetLine (CSM_MACHINE *M, CSM_U8 Gsi, CSM_BOOL Level);\n"
        "static void PicSetIrq (CSM_MACHINE *M, CSM_U8 Irq, CSM_BOOL Level);\n",
        "static void IoApicEoiBroadcast (CSM_MACHINE *M, CSM_U8 Vec);\n"
        "static void IoApicSetLine (CSM_MACHINE *M, CSM_U8 Gsi, CSM_BOOL Level);\n"
        "static void PicSetIrq (CSM_MACHINE *M, CSM_U8 Irq, CSM_BOOL Level);\n"
        "static CSM_BOOL LapicIsSwEnabled (CSM_MACHINE *M, CSM_U32 VcpuId);\n"
        "static CSM_BOOL LapicLogicalMatch (const CSM_LAPIC_STATE *L, CSM_U8 Dest);\n"
        "static CSM_U32  LapicComputePprVcpu (CSM_MACHINE *M, CSM_U32 VcpuId);\n"
        "static void     LapicDeliverNmiVcpu (CSM_MACHINE *M, CSM_U32 VcpuId);\n"
        "static void     IoApicServicePendingLevel (CSM_MACHINE *M);\n",
        "AuroraCsmDevices.c APIC forward decls",
    )

    text = _overlay.replace_span(
        text,
        APIC_START,
        APIC_END,
        APIC_PREIMAGE_SHA256,
        apic_inc,
        "AuroraCsmDevices.c IOAPIC/LAPIC replacement",
        NtSmpError,
    )

    text = rep(
        text,
        "  if (Irq == 0u) {\n"
        "    // ACPI MADT ISO maps ISA IRQ 0 -> GSI 2. Always drive GSI 2;\n"
        "    // also drive GSI 0 only if GSI 2 is masked and GSI 0 is unmasked Fixed mode.\n"
        "    IoApicSetLine (M, 2u, Combined);\n"
        "    if ((M->IoApic.Redir[2] & (1ULL << 16)) != 0 &&\n"
        "        (M->IoApic.Redir[0] & (1ULL << 16)) == 0 &&\n"
        "        ((M->IoApic.Redir[0] >> 8) & 7ULL) <= 1ULL)\n"
        "    {\n"
        "      IoApicSetLine (M, 0u, Combined);\n"
        "    }",
        "  if (Irq == 0u) {\n"
        "    // ACPI MADT / MP ISO maps ISA IRQ 0 -> GSI 2. Always drive GSI 2;\n"
        "    // also drive GSI 0 if GSI 2 is masked and GSI 0 is unmasked Fixed/LowPri,\n"
        "    // and always deassert GSI 0 when low so LineState bit 0 cannot wedge high.\n"
        "    IoApicSetLine (M, 2u, Combined);\n"
        "    if (!Combined) {\n"
        "      if ((M->IoApic.LineState & 1u) != 0u) {\n"
        "        IoApicSetLine (M, 0u, CSM_FALSE);\n"
        "      }\n"
        "    } else if ((__atomic_load_n (&M->IoApic.Redir[2], __ATOMIC_ACQUIRE) & (1ULL << 16)) != 0ULL &&\n"
        "               (__atomic_load_n (&M->IoApic.Redir[0], __ATOMIC_ACQUIRE) & (1ULL << 16)) == 0ULL &&\n"
        "               ((__atomic_load_n (&M->IoApic.Redir[0], __ATOMIC_ACQUIRE) >> 8) & 7ULL) <= 1ULL)\n"
        "    {\n"
        "      IoApicSetLine (M, 0u, CSM_TRUE);\n"
        "    }",
        "AuroraCsmDevices.c IRQ0 GSI2/GSI0 routing",
    )

    text = rep(
        text,
        "  CSM_CPU_STATE    *Cpu;\n"
        "  CSM_LAPIC_STATE  *L;\n"
        "  CSM_BOOL         LapicHwEn;\n"
        "  CSM_BOOL         LapicSwEn;\n"
        "  CSM_BOOL         ExtIntAllowed;\n"
        "\n"
        "  if (!M || VcpuId >= M->NumVcpus) {\n"
        "    return -1;\n"
        "  }\n"
        "\n"
        "  Cpu       = CsmVcpuCpu (M, VcpuId);\n"
        "  L         = CsmVcpuLapic (M, VcpuId);\n"
        "  LapicHwEn = (Cpu->MsrApicBase == 0) || ((Cpu->MsrApicBase & (1ULL << 11)) != 0);\n"
        "  LapicSwEn = LapicHwEn && ((L->Svr & 0x100u) != 0);\n"
        "\n"
        "  if (LapicSwEn) {\n"
        "    CSM_S32  Vec = LapicHighestBit256 (L->Irr);\n"
        "    if (Vec >= 0x10) {\n"
        "      CSM_U32  Ppr      = LapicComputePprVcpu (M, VcpuId);\n"
        "      CSM_U32  VecClass = (CSM_U32)Vec >> 4;\n"
        "      if (VecClass > (Ppr >> 4)) {\n"
        "        CSM_U32  W   = (CSM_U32)Vec >> 5;\n"
        "        CSM_U32  Bit = 1u << ((CSM_U32)Vec & 31u);\n"
        "        __atomic_fetch_and (&L->Irr[W], ~Bit, __ATOMIC_ACQ_REL);\n"
        "        L->Isr[W] |= Bit;\n"
        "        LapicSyncIrrMaxVcpu (M, VcpuId);\n"
        "        return Vec;\n"
        "      }\n"
        "    }\n"
        "  }\n"
        "\n"
        "  if (VcpuId == 0u) {\n"
        "    ExtIntAllowed = (!LapicSwEn) ||\n"
        "                    ((L->LvtLint0 & 0x00010700u) == 0x00000700u) ||\n"
        "                    ((M->IoApic.Redir[0] & 0x00010700ULL) == 0x00000700ULL);",
        "  CSM_LAPIC_STATE  *L;\n"
        "  CSM_BOOL         LapicSwEn;\n"
        "  CSM_BOOL         ExtIntAllowed;\n"
        "\n"
        "  if (!M || VcpuId >= M->NumVcpus) {\n"
        "    return -1;\n"
        "  }\n"
        "\n"
        "  L         = CsmVcpuLapic (M, VcpuId);\n"
        "  LapicSwEn = LapicIsSwEnabled (M, VcpuId);\n"
        "\n"
        "  if (LapicSwEn) {\n"
        "    CSM_S32  Vec = LapicHighestBit256 (L->Irr);\n"
        "    if (Vec >= 0x10) {\n"
        "      CSM_U32  Ppr      = LapicComputePprVcpu (M, VcpuId);\n"
        "      CSM_U32  VecClass = (CSM_U32)Vec >> 4;\n"
        "      if (VecClass > (Ppr >> 4)) {\n"
        "        CSM_U32  W   = (CSM_U32)Vec >> 5;\n"
        "        CSM_U32  Bit = 1u << ((CSM_U32)Vec & 31u);\n"
        "        __atomic_fetch_and (&L->Irr[W], ~Bit, __ATOMIC_SEQ_CST);\n"
        "        __atomic_fetch_or (&L->Isr[W], Bit, __ATOMIC_RELEASE);\n"
        "        LapicSyncIrrMaxVcpu (M, VcpuId);\n"
        "        return Vec;\n"
        "      }\n"
        "    }\n"
        "  }\n"
        "\n"
        "  if (VcpuId == 0u) {\n"
        "    CSM_BOOL  ImcrSym = (sGxpApic.Owner == M) &&\n"
        "                        ((__atomic_load_n (&sGxpApic.ImcrVal, __ATOMIC_ACQUIRE) & 1u) != 0u);\n"
        "    CSM_U64   Redir0  = __atomic_load_n (&M->IoApic.Redir[0], __ATOMIC_ACQUIRE);\n"
        "    ExtIntAllowed = (!ImcrSym) &&\n"
        "                    ((!LapicSwEn) ||\n"
        "                     ((L->LvtLint0 & 0x00010700u) == 0x00000700u) ||\n"
        "                     ((Redir0 & 0x00010700ULL) == 0x00000700ULL));",
        "AuroraCsmDevices.c CsmInterruptPollVcpu",
    )

    text = rep(
        text,
        "  if (Idx == 0x0Au) {\n"
        "    M->Rtc.Cmos[0x0A] = Val & 0x7Fu;  // Bit 7 (UIP) is RO\n"
        "    return;\n"
        "  }\n"
        "  M->Rtc.Cmos[Idx] = Val;\n"
        "  if (Idx == 0x0Bu) {\n"
        "    if ((Val & 0x40u) != 0) {\n"
        "      M->Rtc.LastPeriodicNs = GetNowNs (M);\n"
        "    }\n"
        "  }",
        "  if (Idx == 0x0Au) {\n"
        "    CSM_U8  OldRs = (CSM_U8)(M->Rtc.Cmos[0x0A] & 0x0Fu);\n"
        "    M->Rtc.Cmos[0x0A] = Val & 0x7Fu;  // Bit 7 (UIP) is RO\n"
        "    if (OldRs == 0u && (M->Rtc.Cmos[0x0A] & 0x0Fu) != 0u) {\n"
        "      M->Rtc.LastPeriodicNs = GetNowNs (M);\n"
        "    }\n"
        "    return;\n"
        "  }\n"
        "  M->Rtc.Cmos[Idx] = Val;\n"
        "  if (Idx == 0x0Bu) {\n"
        "    CSM_U8  Active = (CSM_U8)((M->Rtc.Cmos[0x0C] & M->Rtc.Cmos[0x0B]) & 0x70u);\n"
        "    if ((Val & 0x40u) != 0u) {\n"
        "      M->Rtc.LastPeriodicNs = GetNowNs (M);\n"
        "    }\n"
        "    if (Active != 0u) {\n"
        "      M->Rtc.Cmos[0x0C] |= 0x80u;\n"
        "      CsmIrqSet (M, 8u, CSM_TRUE);\n"
        "    } else {\n"
        "      M->Rtc.Cmos[0x0C] &= 0x7Fu;\n"
        "      CsmIrqSet (M, 8u, CSM_FALSE);\n"
        "    }\n"
        "  }",
        "AuroraCsmDevices.c RTC CMOS 0x0A/0x0B",
    )

    text = rep(
        text,
        "void\n"
        "CsmDevicesProcessInput (\n"
        "  CSM_MACHINE            *M,\n"
        "  const CSM_INPUT_EVENT  *Ev\n"
        "  )\n"
        "{\n"
        "  if (!M || !Ev) {\n"
        "    return;\n"
        "  }\n"
        "\n"
        "  switch (Ev->Kind) {",
        "static void\n"
        "CsmDevicesProcessInputUnlocked (\n"
        "  CSM_MACHINE            *M,\n"
        "  const CSM_INPUT_EVENT  *Ev\n"
        "  )\n"
        "{\n"
        "\n"
        "  switch (Ev->Kind) {",
        "AuroraCsmDevices.c CsmDevicesProcessInput header",
    )

    text = rep(
        text,
        "    default:\n"
        "      return;\n"
        "  }\n"
        "}\n"
        "\n"
        "// ---------------------------------------------------------------------------\n"
        "// 16550A UART",
        "    default:\n"
        "      return;\n"
        "  }\n"
        "}\n"
        "\n"
        "void\n"
        "CsmDevicesProcessInput (\n"
        "  CSM_MACHINE            *M,\n"
        "  const CSM_INPUT_EVENT  *Ev\n"
        "  )\n"
        "{\n"
        "  if (!M || !Ev) {\n"
        "    return;\n"
        "  }\n"
        "  CsmDevLock (M);\n"
        "  CsmDevicesProcessInputUnlocked (M, Ev);\n"
        "  CsmDevUnlock (M);\n"
        "}\n"
        "\n"
        "// ---------------------------------------------------------------------------\n"
        "// 16550A UART",
        "AuroraCsmDevices.c CsmDevicesProcessInput lock wrapper",
    )

    text = rep(
        text,
        "    // Mode 12h: 640x480x16 planar (80 bytes/row x 480 rows across 4 planes)\n"
        "    if (DstCap >= 640u * 480u) {\n"
        "      CSM_U32  Pal16[16];\n"
        "      CSM_BOOL DacSet = CSM_FALSE;\n"
        "      for (CSM_U32 c = 0; c < 16u; c++) {\n"
        "        CSM_U32  DacIdx = (CSM_U32)(M->Vga.Attr[c] & 0x3Fu);\n"
        "        if (M->Vga.Attr[0x10] & 0x80u) {\n"
        "          DacIdx = (DacIdx & 0x0Fu) | ((CSM_U32)(M->Vga.Attr[0x14] & 0x0Fu) << 4);\n"
        "        } else {\n"
        "          DacIdx = (DacIdx & 0x3Fu) | ((CSM_U32)(M->Vga.Attr[0x14] & 0x0Cu) << 4);\n"
        "        }\n"
        "        CSM_U32  R = M->Vga.Dac[DacIdx * 3u + 0u] & 0x3Fu;\n"
        "        CSM_U32  G = M->Vga.Dac[DacIdx * 3u + 1u] & 0x3Fu;\n"
        "        CSM_U32  B = M->Vga.Dac[DacIdx * 3u + 2u] & 0x3Fu;\n"
        "        if (R != 0 || G != 0 || B != 0) DacSet = CSM_TRUE;\n"
        "        Pal16[c] = ((R << 2) << 16) | ((G << 2) << 8) | (B << 2);\n"
        "      }\n"
        "      if (!DacSet) {\n"
        "        for (CSM_U32 c = 0; c < 16u; c++) {\n"
        "          Pal16[c] = sVgaTextPalette[c];\n"
        "        }\n"
        "      }\n"
        "      for (CSM_U32 Y = 0; Y < 480u; Y++) {\n"
        "        CSM_U32  *OutRow = Dst + Y * 640u;\n"
        "        CSM_U32  RowOff  = Y * 80u;\n"
        "        for (CSM_U32 Bx = 0; Bx < 80u; Bx++) {\n"
        "          CSM_U8  B0 = M->Vram[0x00000u + RowOff + Bx];\n"
        "          CSM_U8  B1 = M->Vram[0x10000u + RowOff + Bx];\n"
        "          CSM_U8  B2 = M->Vram[0x20000u + RowOff + Bx];\n"
        "          CSM_U8  B3 = M->Vram[0x30000u + RowOff + Bx];\n"
        "          for (CSM_U32 Bit = 0; Bit < 8u; Bit++) {\n"
        "            CSM_U32  Sh  = 7u - Bit;\n"
        "            CSM_U32  Col = ((B0 >> Sh) & 1u) |\n"
        "                           (((B1 >> Sh) & 1u) << 1) |\n"
        "                           (((B2 >> Sh) & 1u) << 2) |\n"
        "                           (((B3 >> Sh) & 1u) << 3);\n"
        "            OutRow[Bx * 8u + Bit] = Pal16[Col];\n"
        "          }\n"
        "        }\n"
        "      }\n"
        "      extern int g9_hw_desktop(const unsigned char *, const unsigned *, unsigned *, int);\n"
        "      g9_hw_desktop(M->Vram, Pal16, Dst, 1);",
        "    // Mode 12h: 640x480x16 planar (80 bytes/row x 480 rows across 4 planes)\n"
        "    if (DstCap >= 640u * 480u) {\n"
        "      // Capture one set of four planes for both the CPU reference and AGX.\n"
        "      // Keep GPU execution and presentation outside the short device lock.\n"
        "      static CSM_U32 Planes[0x40000u / sizeof (CSM_U32)];\n"
        "      const CSM_U8 *Snapshot = (const CSM_U8 *)Planes;\n"
        "      CsmDevLock (M);\n"
        "      CsmMoveMem (Planes, M->Vram, sizeof (Planes));\n"
        "      CSM_U32  Pal16[16];\n"
        "      CSM_BOOL DacSet = CSM_FALSE;\n"
        "      for (CSM_U32 c = 0; c < 16u; c++) {\n"
        "        CSM_U32  DacIdx = (CSM_U32)(M->Vga.Attr[c] & 0x3Fu);\n"
        "        if (M->Vga.Attr[0x10] & 0x80u) {\n"
        "          DacIdx = (DacIdx & 0x0Fu) | ((CSM_U32)(M->Vga.Attr[0x14] & 0x0Fu) << 4);\n"
        "        } else {\n"
        "          DacIdx = (DacIdx & 0x3Fu) | ((CSM_U32)(M->Vga.Attr[0x14] & 0x0Cu) << 4);\n"
        "        }\n"
        "        CSM_U32  R = M->Vga.Dac[DacIdx * 3u + 0u] & 0x3Fu;\n"
        "        CSM_U32  G = M->Vga.Dac[DacIdx * 3u + 1u] & 0x3Fu;\n"
        "        CSM_U32  B = M->Vga.Dac[DacIdx * 3u + 2u] & 0x3Fu;\n"
        "        if (R != 0 || G != 0 || B != 0) DacSet = CSM_TRUE;\n"
        "        Pal16[c] = ((R << 2) << 16) | ((G << 2) << 8) | (B << 2);\n"
        "      }\n"
        "      CsmDevUnlock (M);\n"
        "      if (!DacSet) {\n"
        "        for (CSM_U32 c = 0; c < 16u; c++) {\n"
        "          Pal16[c] = sVgaTextPalette[c];\n"
        "        }\n"
        "      }\n"
        "      for (CSM_U32 Y = 0; Y < 480u; Y++) {\n"
        "        CSM_U32  *OutRow = Dst + Y * 640u;\n"
        "        CSM_U32  RowOff  = Y * 80u;\n"
        "        for (CSM_U32 Bx = 0; Bx < 80u; Bx++) {\n"
        "          CSM_U8  B0 = Snapshot[0x00000u + RowOff + Bx];\n"
        "          CSM_U8  B1 = Snapshot[0x10000u + RowOff + Bx];\n"
        "          CSM_U8  B2 = Snapshot[0x20000u + RowOff + Bx];\n"
        "          CSM_U8  B3 = Snapshot[0x30000u + RowOff + Bx];\n"
        "          for (CSM_U32 Bit = 0; Bit < 8u; Bit++) {\n"
        "            CSM_U32  Sh  = 7u - Bit;\n"
        "            CSM_U32  Col = ((B0 >> Sh) & 1u) |\n"
        "                           (((B1 >> Sh) & 1u) << 1) |\n"
        "                           (((B2 >> Sh) & 1u) << 2) |\n"
        "                           (((B3 >> Sh) & 1u) << 3);\n"
        "            OutRow[Bx * 8u + Bit] = Pal16[Col];\n"
        "          }\n"
        "        }\n"
        "      }\n"
        "      extern int g9_hw_desktop(const unsigned char *, const unsigned *, unsigned *, int);\n"
        "      g9_hw_desktop(Snapshot, Pal16, Dst, 1);",
        "AuroraCsmDevices.c Mode 12h locked snapshot",
    )

    text = rep(
        text,
        "  // Dual 8259A PIC\n"
        "  if (Port == 0x0020u || Port == 0x0021u) {\n"
        "    return PicIoRead (M, CSM_FALSE, Port == 0x0021u);\n"
        "  }",
        "  // Dual 8259A PIC & MP IMCR (0x22/0x23, index 0x70)\n"
        "  if (Port == 0x0020u || Port == 0x0021u) {\n"
        "    return PicIoRead (M, CSM_FALSE, Port == 0x0021u);\n"
        "  }\n"
        "  if (Port == 0x0022u) {\n"
        "    return (sGxpApic.Owner == M) ? (CSM_U32)sGxpApic.ImcrIndex : 0xFFu;\n"
        "  }\n"
        "  if (Port == 0x0023u) {\n"
        "    return (sGxpApic.Owner == M && sGxpApic.ImcrIndex == 0x70u)\n"
        "           ? (CSM_U32)__atomic_load_n (&sGxpApic.ImcrVal, __ATOMIC_ACQUIRE)\n"
        "           : 0xFFu;\n"
        "  }",
        "AuroraCsmDevices.c IMCR read",
    )

    text = rep(
        text,
        "  CsmDevLock (M);\n"
        "  Val = CsmIoReadUnlocked (M, Port, Size);\n"
        "  CsmDevUnlock (M);",
        "  CsmDevLock (M);\n"
        "  if (CsmGetVcpuId () && Port >= G9_BASE && Port <= 0x50dc) {\n"
        "    extern CSM_U32 GxpBspPort (CSM_MACHINE *, CSM_U16, CSM_U32, CSM_U32, CSM_BOOL);\n"
        "    Val = GxpBspPort (M, Port, Size, 0, CSM_FALSE);\n"
        "  } else {\n"
        "    Val = CsmIoReadUnlocked (M, Port, Size);\n"
        "  }\n"
        "  CsmDevUnlock (M);",
        "AuroraCsmDevices.c CsmIoRead BSP proxy",
    )

    text = rep(
        text,
        "  // Dual 8259A PIC\n"
        "  if (Port == 0x0020u || Port == 0x0021u) {\n"
        "    PicIoWrite (M, CSM_FALSE, Port == 0x0021u, (CSM_U8)Val);\n"
        "    return;\n"
        "  }",
        "  // Dual 8259A PIC & MP IMCR (0x22/0x23, index 0x70)\n"
        "  if (Port == 0x0020u || Port == 0x0021u) {\n"
        "    PicIoWrite (M, CSM_FALSE, Port == 0x0021u, (CSM_U8)Val);\n"
        "    return;\n"
        "  }\n"
        "  if (Port == 0x0022u) {\n"
        "    if (sGxpApic.Owner != M) {\n"
        "      GxpApicStateReset (M);\n"
        "    }\n"
        "    sGxpApic.ImcrIndex = (CSM_U8)Val;\n"
        "    return;\n"
        "  }\n"
        "  if (Port == 0x0023u) {\n"
        "    if (sGxpApic.Owner != M) {\n"
        "      GxpApicStateReset (M);\n"
        "    }\n"
        "    if (sGxpApic.ImcrIndex == 0x70u) {\n"
        "      __atomic_store_n (&sGxpApic.ImcrVal, (CSM_U8)(Val & 0x01u), __ATOMIC_RELEASE);\n"
        "    }\n"
        "    return;\n"
        "  }",
        "AuroraCsmDevices.c IMCR write",
    )

    text = rep(
        text,
        "  CsmDevLock (M);\n"
        "  CsmIoWriteUnlocked (M, Port, Size, Val);\n"
        "  CsmDevUnlock (M);",
        "  CsmDevLock (M);\n"
        "  if (CsmGetVcpuId () && Port >= G9_BASE && Port <= 0x50dc) {\n"
        "    extern CSM_U32 GxpBspPort (CSM_MACHINE *, CSM_U16, CSM_U32, CSM_U32, CSM_BOOL);\n"
        "    GxpBspPort (M, Port, Size, Val, CSM_TRUE);\n"
        "  } else {\n"
        "    CsmIoWriteUnlocked (M, Port, Size, Val);\n"
        "  }\n"
        "  CsmDevUnlock (M);",
        "AuroraCsmDevices.c CsmIoWrite BSP proxy",
    )

    text = rep(
        text,
        "  // --- I/O APIC ---\n"
        "  M->IoApic.Id = 0x00000000u;",
        "  // --- I/O APIC ---\n"
        "  M->IoApic.Id = GXP_NCPU << 24;",
        "AuroraCsmDevices.c IOAPIC ID",
    )

    text = rep(
        text,
        "  M->Lapic.TimerDcr   = 0x0000000Bu;    // Divide by 1\n"
        "\n"
        "  // --- 8254 PIT ---",
        "  M->Lapic.TimerDcr   = 0x0000000Bu;    // Divide by 1\n"
        "  GxpApicStateReset (M);\n"
        "\n"
        "  // --- 8254 PIT ---",
        "AuroraCsmDevices.c GxpApicStateReset call",
    )

    text = text.rstrip("\n") + "\n\n" + port_inc.rstrip("\n") + "\n"
    return text


def _apply_smp_host(text: str) -> str:
    rep = lambda s, old, new, lbl: _overlay.replace_exact(s, old, new, lbl, NtSmpError)
    if "GxpAffinity" in text or "GxpPortService" in text:
        raise NtSmpError("AuroraCsmUefiHost.c already has the NT SMP transform")

    text = rep(
        text,
        "#if defined(__aarch64__) || defined(_M_ARM64)\n"
        "// Platform-agnostic ARMv8-A Stage-1 page-table filter for secondary AP cores.",
        "#if defined(__aarch64__) || defined(_M_ARM64)\n"
        "STATIC BOOLEAN GxpCloneFailed;\n"
        "STATIC INT64 GxpAffinity (UINT64 Cpu) {\n"
        '  register UINT64 X0 __asm__ ("x0") = 0xc4000004ULL;\n'
        '  register UINT64 X1 __asm__ ("x1") = Cpu;\n'
        '  register UINT64 X2 __asm__ ("x2") = 0;\n'
        '  __asm__ volatile ("smc #0" : "+r"(X0), "+r"(X1), "+r"(X2)\n'
        '                    : : "x3", "x4", "x5", "x6", "x7", "memory");\n'
        "  return (INT64)X0;\n"
        "}\n"
        "\n"
        "// Platform-agnostic ARMv8-A Stage-1 page-table filter for secondary AP cores.",
        "AuroraCsmUefiHost.c GxpAffinity helper",
    )

    text = rep(
        text,
        "  if (H->ApPtPageCount >= 256u) {\n"
        "    return SrcPa;\n"
        "  }",
        "  if (H->ApPtPageCount >= 256u) {\n"
        "    GxpCloneFailed = TRUE;\n"
        "    return SrcPa;\n"
        "  }",
        "AuroraCsmUefiHost.c ApPtPageCount guard",
    )

    text = rep(
        text,
        "  if (EFI_ERROR (gBS->AllocatePages (AllocateAnyPages, EfiBootServicesData, AllocPages + ExtraPages, &RawPa))) {\n"
        "    return SrcPa;\n"
        "  }",
        "  if (EFI_ERROR (gBS->AllocatePages (AllocateAnyPages, EfiBootServicesData, AllocPages + ExtraPages, &RawPa))) {\n"
        "    GxpCloneFailed = TRUE;\n"
        "    return SrcPa;\n"
        "  }",
        "AuroraCsmUefiHost.c AP page alloc guard",
    )

    text = rep(
        text,
        "  WriteBackDataCacheRange (Dst, TblBytes);\n"
        "  H->ApPtPages[H->ApPtPageCount]      = RawPa;",
        "  WriteBackDataCacheRange (Dst, TblBytes);\n"
        "  if (H->ApPtPageCount >= ARRAY_SIZE (H->ApPtPages)) {\n"
        "    GxpCloneFailed = TRUE;\n"
        "    gBS->FreePages (RawPa, AllocPages + ExtraPages);\n"
        "    return SrcPa;\n"
        "  }\n"
        "  H->ApPtPages[H->ApPtPageCount]      = RawPa;",
        "AuroraCsmUefiHost.c ApPtPages bounds guard",
    )

    text = rep(
        text,
        '    "qpchi", "qpcmid", "qpclo", "tickhi", "tickmid", "ticklo"\n#endif',
        '    "qpchi", "qpcmid", "qpclo", "tickhi", "tickmid", "ticklo",\n'
        '    "smpcount", "smpwork", "smpids", "smp"\n#endif',
        "AuroraCsmUefiHost.c SMP desktop check names",
    )

    text = rep(
        text,
        "  if (H == NULL || CsmGetVcpuId () != 0u) {\n"
        "    return;\n"
        "  }\n"
        "  if (__atomic_load_n (&H->BspDiskReq.State, __ATOMIC_ACQUIRE) == 1u) {",
        "  if (H == NULL || CsmGetVcpuId () != 0u) {\n"
        "    return;\n"
        "  }\n"
        "  extern void GxpPortService (CSM_MACHINE *);\n"
        "  GxpPortService (H->Machine);\n"
        "  UINT32 Pending = 1u;\n"
        "  if (__atomic_compare_exchange_n (&H->BspDiskReq.State, &Pending, 3u, FALSE,\n"
        "                                  __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {",
        "AuroraCsmUefiHost.c UefiBspService CAS and GxpPortService",
    )

    text = rep(
        text,
        "    if (H->Machine != NULL && !__atomic_load_n (&H->Machine->Running, __ATOMIC_ACQUIRE)) {\n"
        "      __atomic_store_n (&H->BspDiskReq.State, 0u, __ATOMIC_RELEASE);\n"
        "      return CSM_FALSE;\n"
        "    }",
        "    if (H->Machine != NULL && !__atomic_load_n (&H->Machine->Running, __ATOMIC_ACQUIRE)) {\n"
        "      UINT32 Pending = 1u;\n"
        "      if (__atomic_compare_exchange_n (&H->BspDiskReq.State, &Pending, 0u, FALSE,\n"
        "                                       __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return CSM_FALSE;\n"
        "    }",
        "AuroraCsmUefiHost.c UefiProxyDiskToBsp CAS",
    )

    text = rep(
        text,
        "  if (CsmGetVcpuId () != 0u && DriveId == CSM_DRIVE_HDD && H->UsbHddBlk != NULL) {\n"
        "    return UefiProxyDiskToBsp (H, DriveId, Off, Len, (void *)InBuf, TRUE);\n"
        "  }",
        "  if (CsmGetVcpuId () != 0u && DriveId == CSM_DRIVE_HDD) {\n"
        "    return UefiProxyDiskToBsp (H, DriveId, Off, Len, (void *)InBuf, TRUE);\n"
        "  }",
        "AuroraCsmUefiHost.c UefiWriteDisk proxy",
    )

    text = rep(
        text,
        "  if (!G9GpuAdmitted || H->NumVcpus!=1 || !H->RamDiskHdd || H->UsbHddBlk ||",
        "  if (!G9GpuAdmitted || H->NumVcpus<2 || !H->RamDiskHdd || H->UsbHddBlk ||",
        "AuroraCsmUefiHost.c G9PanelStart NumVcpus",
    )

    text = rep(
        text,
        "  if (H->NumVcpus != 1 || !H->RamDiskHdd || H->UsbHddBlk ||",
        "  if (H->NumVcpus < 2 || !H->RamDiskHdd || H->UsbHddBlk ||",
        "AuroraCsmUefiHost.c G9GpuStart NumVcpus",
    )

    text = rep(
        text,
        "  if (((GXP_BUILD_CAPS & GXP_CAP_SMC) != 0u) &&\n"
        "      ((H->AuraCaps & AURORA_CSM_CTL_CAP_POWER) != 0ULL) &&\n"
        "      (M->NumVcpus == 1u)) {",
        "  if (((GXP_BUILD_CAPS & GXP_CAP_SMC) != 0u) &&\n"
        "      ((H->AuraCaps & AURORA_CSM_CTL_CAP_POWER) != 0ULL) &&\n"
        "      (M->NumVcpus == GXP_NCPU)) {",
        "AuroraCsmUefiHost.c GxpPublishBiosIdentity SMC cap",
    )

    text = rep(
        text,
        "  if (((H->AuraCaps & AURORA_CSM_CTL_CAP_POWER) == 0ULL) || (H->Machine == NULL) ||\n"
        "      (H->Machine->ActiveBootMode != CSM_BOOT_LEGACY_BIOS) ||\n"
        "      (H->Machine->NumVcpus != 1) || (H->Machine->BiosRom == NULL)) {",
        "  if (((H->AuraCaps & AURORA_CSM_CTL_CAP_POWER) == 0ULL) || (H->Machine == NULL) ||\n"
        "      (H->Machine->ActiveBootMode != CSM_BOOT_LEGACY_BIOS) ||\n"
        "      (H->Machine->BiosRom == NULL)) {",
        "AuroraCsmUefiHost.c PollLegacyPower SMP enable",
    )

    text = rep(
        text,
        "      UINT64 StartNs = UefiNowNs (H);\n"
        "      while (GetInterruptState () &&\n"
        "             (UefiNowNs (H) - StartNs < H->PowerDelay * 100ULL) &&\n"
        "             EFI_ERROR (gBS->CheckEvent (H->PowerTimer))) {\n"
        "        CpuSleep ();\n"
        "      }\n"
        "      NowNs = UefiNowNs (H);\n"
        "      H->Machine->LastPollNs = NowNs;",
        "      __atomic_store_n (&H->Machine->GxpCooling, 1u, __ATOMIC_RELEASE);\n"
        "      UINT64 StartNs = UefiNowNs (H);\n"
        "      while (GetInterruptState () &&\n"
        "             (UefiNowNs (H) - StartNs < H->PowerDelay * 100ULL) &&\n"
        "             EFI_ERROR (gBS->CheckEvent (H->PowerTimer))) {\n"
        "        CpuSleep ();\n"
        "      }\n"
        "      NowNs = UefiNowNs (H);\n"
        "      __atomic_store_n (&H->Machine->GxpCooling, 0u, __ATOMIC_RELEASE);\n"
        "      CsmWakeEvent ();\n"
        "      H->Machine->LastPollNs = NowNs;",
        "AuroraCsmUefiHost.c GxpCooling sleep gate",
    )

    text = rep(
        text,
        "  UINTN                  ScratchBytes = 16u * 1024u * 1024u;",
        "  UINTN                  ScratchBytes = 16u * 1024u * 1024u +\n"
        "                                          GXP_NCPU * ALIGN_VALUE (sizeof (CSM_AP_VCPU), EFI_PAGE_SIZE);",
        "AuroraCsmUefiHost.c ScratchBytes AP sizing",
    )

    text = rep(
        text,
        "  ReqVcpus = 1u;\n"
        "  WantHwMmu = FALSE;",
        "  // One trampoline slot per physical owner. Guest contexts can outnumber slots.\n"
        "  ReqVcpus = MIN (GXP_NCPU, EFI_PAGE_SIZE / sizeof (UEFI_AP_BOOT_BLOCK));\n"
        "  WantHwMmu = FALSE;",
        "AuroraCsmUefiHost.c ReqVcpus",
    )

    text = rep(
        text,
        "        if ((Mpidr & 0x000000FF00FFFFFFULL) == BspMpidr) {\n"
        "          continue;\n"
        "        }\n"
        "        if ((Meta & AURORA_CSM_CPU_META_PCORE) != 0ULL) {",
        "        if ((Mpidr & 0x000000FF00FFFFFFULL) == BspMpidr) {\n"
        "          continue;\n"
        "        }\n"
        "        Mpidr &= 0x000000FF00FFFFFFULL;\n"
        "        if (GxpAffinity (Mpidr) != 1) continue;\n"
        "        UINT32 Seen = 0;\n"
        "        for (UINT32 K = 0; K < PCount; ++K) Seen |= PCands[K] == Mpidr;\n"
        "        for (UINT32 K = 0; K < ECount; ++K) Seen |= ECands[K] == Mpidr;\n"
        "        if (Seen) continue;\n"
        "        if ((Meta & AURORA_CSM_CPU_META_PCORE) != 0ULL) {",
        "AuroraCsmUefiHost.c AP affinity and dedup",
    )

    text = rep(
        text,
        "  if (H->NumVcpus > 1u) {\n"
        "    BOOLEAN               ApAllocOk = TRUE;",
        "  if (H->NumVcpus > 1u) {\n"
        '    STATIC_ASSERT (sizeof (UEFI_AP_BOOT_BLOCK) * 2u <= EFI_PAGE_SIZE, "AP boot blocks");\n'
        "    BOOLEAN               ApAllocOk = TRUE;",
        "AuroraCsmUefiHost.c UEFI_AP_BOOT_BLOCK static assert",
    )

    text = rep(
        text,
        "      ZeroMem ((VOID *)(UINTN)H->ApStackBase[v], UEFI_AP_STACK_SIZE);\n"
        "      H->ApJitBuf[v] = UefiAllocJitDirect (UEFI_AP_JIT_CACHE_SIZE);\n"
        "      if (H->ApJitBuf[v] == NULL) {\n"
        "        ApAllocOk = FALSE;\n"
        "        break;\n"
        "      }\n"
        "    }",
        "      ZeroMem ((VOID *)(UINTN)H->ApStackBase[v], UEFI_AP_STACK_SIZE);\n"
        "    }",
        "AuroraCsmUefiHost.c skip AP JIT allocation",
    )

    text = rep(
        text,
        "  Ops.BspService      = UefiBspService;\n"
        "  Ops.NumVcpus        = H->NumVcpus;",
        "  Ops.BspService      = UefiBspService;\n"
        "  // Physical workers and NT-visible x86 contexts are distinct.\n"
        "  Ops.NumVcpus        = GXP_NCPU;",
        "AuroraCsmUefiHost.c Ops.NumVcpus",
    )

    text = rep(
        text,
        "    H->Machine = M;\n"
        "    __atomic_store_n (&M->Running, CSM_TRUE, __ATOMIC_RELEASE);",
        "    H->Machine = M;\n"
        "    M->GxpWorkers = H->NumVcpus - 1u;\n"
        "    __atomic_store_n (&M->Running, CSM_TRUE, __ATOMIC_RELEASE);",
        "AuroraCsmUefiHost.c M->GxpWorkers",
    )

    text = rep(
        text,
        "    // Launch secondary P-cores via standard ARM PSCI CPU_ON (0xC4000003)\n"
        "    if (M->NumVcpus > 1u && H->ApTrampolinePage != NULL && H->ApBootBlocks != NULL) {",
        "    // Launch secondary P-cores via standard ARM PSCI CPU_ON (0xC4000003)\n"
        "    UINT32 Started = 0;\n"
        "    if (M->NumVcpus == GXP_NCPU && H->NumVcpus > 1 && H->TsoActive && !M->HwMmuEnabled &&\n"
        "        !M->JitEnabled && H->ApTrampolinePage != NULL && H->ApBootBlocks != NULL) {",
        "AuroraCsmUefiHost.c AP launch precondition",
    )

    text = rep(
        text,
        "      for (UINT32 v = 1u; v < M->NumVcpus; v++) {\n"
        "        UEFI_AP_BOOT_BLOCK  *Blk = &H->ApBootBlocks[v];",
        "      BOOLEAN MappingOk = !GxpCloneFailed && ApTtbr0El1 != Ttbr0El1 &&\n"
        "                          H->ApPtPageCount && (ApBootTcrEl1 & (1ULL << 23));\n"
        "      for (UINT32 v = 1u; MappingOk && v < H->NumVcpus; v++) {\n"
        "        UEFI_AP_BOOT_BLOCK  *Blk = &H->ApBootBlocks[v];",
        "AuroraCsmUefiHost.c AP mapping verification",
    )

    text = rep(
        text,
        "        INT64  PsciRet = PsciCpuOn (H->ApMpidrs[v], (UINT64)(UINTN)H->ApTrampolinePage, (UINT64)(UINTN)Blk);\n"
        "        if (PsciRet == 0) {\n"
        "          CSM_AP_VCPU  *Ap = CsmGetApVcpu (M, v);\n"
        "          UINT64       DeadNs = UefiNowNs (H) + 500000000ULL; // 500 ms startup timeout\n"
        "          while (Ap != NULL && __atomic_load_n (&Ap->HostOnline, __ATOMIC_ACQUIRE) == 0u &&\n"
        "                 UefiNowNs (H) < DeadNs) {\n"
        "            __asm__ volatile (\"yield\");\n"
        "          }\n"
        "          if (Ap != NULL && __atomic_load_n (&Ap->HostOnline, __ATOMIC_ACQUIRE) != 0u) {\n"
        "            H->LaunchedAps++;\n"
        '            DEBUG ((DEBUG_ERROR, "[CSM] SMP: vCPU%u online on MPIDR=0x%lx (JIT ready)\\r\\n", v, H->ApMpidrs[v]));\n'
        "          } else {\n"
        '            DEBUG ((DEBUG_ERROR, "[CSM] SMP: vCPU%u timed out waiting for HostOnline (MPIDR=0x%lx)\\r\\n", v, H->ApMpidrs[v]));\n'
        "          }\n"
        "        } else {\n"
        '          DEBUG ((DEBUG_ERROR, "[CSM] SMP: PSCI CPU_ON failed for vCPU%u MPIDR=0x%lx (ret=%ld)\\r\\n",\n'
        "                  v, H->ApMpidrs[v], PsciRet));\n"
        "        }",
        "        INT64  PsciRet = PsciCpuOn (H->ApMpidrs[v], (UINT64)(UINTN)H->ApTrampolinePage, (UINT64)(UINTN)Blk);\n"
        "        if (PsciRet == 0) {\n"
        "          Started = v;\n"
        "          CSM_AP_VCPU  *Ap = CsmGetApVcpu (M, v);\n"
        "          UINT64       DeadNs = UefiNowNs (H) + 500000000ULL; // 500 ms startup timeout\n"
        "          while (Ap != NULL && __atomic_load_n (&Ap->HostOnline, __ATOMIC_ACQUIRE) == 0u &&\n"
        "                 UefiNowNs (H) < DeadNs) {\n"
        "            __asm__ volatile (\"yield\");\n"
        "          }\n"
        "          if (Ap != NULL && __atomic_load_n (&Ap->HostOnline, __ATOMIC_ACQUIRE) != 0u) {\n"
        "            H->LaunchedAps++;\n"
        '            DEBUG ((DEBUG_ERROR, "[CSM] SMP: vCPU%u online on MPIDR=0x%lx (NT worker)\\r\\n", v, H->ApMpidrs[v]));\n'
        "          } else {\n"
        '            DEBUG ((DEBUG_ERROR, "[CSM] SMP: vCPU%u timed out waiting for HostOnline (MPIDR=0x%lx)\\r\\n", v, H->ApMpidrs[v]));\n'
        "            break;\n"
        "          }\n"
        "        } else {\n"
        '          DEBUG ((DEBUG_ERROR, "[CSM] SMP: PSCI CPU_ON failed for vCPU%u MPIDR=0x%lx (ret=%ld)\\r\\n",\n'
        "                  v, H->ApMpidrs[v], PsciRet));\n"
        "          break;\n"
        "        }",
        "AuroraCsmUefiHost.c AP launch error break",
    )

    text = rep(
        text,
        "    ExitReason = CsmMachineRun (M);\n"
        "    if (ExitReason != CSM_EXIT_REBOOT || H->NumVcpus != 1 || H->RamDiskHdd == NULL ||",
        '    DEBUG ((DEBUG_ERROR, "[GXPSMP] threads=%u workers=%u online=%u\\r\\n",\n'
        "            M->NumVcpus, M->GxpWorkers, H->LaunchedAps));\n"
        "    if (H->LaunchedAps && H->LaunchedAps == M->GxpWorkers && M->NumVcpus == GXP_NCPU) {\n"
        "      ExitReason = CsmMachineRun (M);\n"
        "    } else {\n"
        "      ExitReason = CSM_EXIT_BOOT_ERROR;\n"
        "    }\n"
        "    __atomic_store_n (&M->Running, CSM_FALSE, __ATOMIC_RELEASE);\n"
        '    __asm__ volatile ("dsb ish\\n\\tsev" : : : "memory");\n'
        "    // Join every accepted CPU_ON, including a startup timeout, before\n"
        "    // touching shared state or allowing the guest's RAM to be reclaimed.\n"
        "    for (UINT32 V = 1; V <= Started; ++V) {\n"
        "      UINT64 Deadline = UefiNowNs (H) + 2000000000ULL;\n"
        "      while (GxpAffinity (H->ApMpidrs[V]) != 1) {\n"
        "        if (UefiNowNs (H) >= Deadline) {\n"
        "          CloseLegacyPower (H);\n"
        '          DEBUG ((DEBUG_ERROR, "[GXPSMP] park failure\\r\\n"));\n'
        "          gRT->ResetSystem (EfiResetShutdown, EFI_DEVICE_ERROR, 0, NULL);\n"
        "          CpuDeadLoop ();\n"
        "        }\n"
        "        gBS->Stall (50);\n"
        "      }\n"
        '      DEBUG ((DEBUG_ERROR, "[GXPSMP] parked=%u\\r\\n", V));\n'
        "    }\n"
        "    for (UINT32 V = 0; V < M->NumVcpus; ++V) {\n"
        '      DEBUG ((DEBUG_ERROR, "[GXPSMP] cpu=%u insns=%Lu\\r\\n", V, CsmVcpuCpu (M, V)->InsnCount));\n'
        "    }\n"
        "    if (ExitReason != CSM_EXIT_REBOOT || H->NumVcpus != 1 || H->RamDiskHdd == NULL ||",
        "AuroraCsmUefiHost.c SMP run gate and PSCI parking join",
    )

    text = rep(
        text,
        "    CsmVgaPresentIfDirty (M);\n"
        "\n"
        "    // Ensure all AP cores have stopped and parked via PSCI CPU_OFF before freeing memory\n"
        "    if (H->LaunchedAps > 0u) {\n"
        "      UINT64  WaitDead = UefiNowNs (H) + 2000000000ULL;\n"
        "      for (UINT32 v = 1u; v < M->NumVcpus; v++) {\n"
        "        CSM_AP_VCPU  *Ap = CsmGetApVcpu (M, v);\n"
        "        while (Ap != NULL && __atomic_load_n (&Ap->HostOnline, __ATOMIC_ACQUIRE) != 0u &&\n"
        "               UefiNowNs (H) < WaitDead) {\n"
        "#if defined(__aarch64__) || defined(_M_ARM64)\n"
        '          __asm__ volatile ("yield");\n'
        "#endif\n"
        "        }\n"
        "      }\n"
        "      gBS->Stall (5000); // Allow APs to finish PSCI CPU_OFF SMC cleanly\n"
        "    }\n",
        "    CsmVgaPresentIfDirty (M);\n",
        "AuroraCsmUefiHost.c remove legacy AP wait loop",
    )

    return text


def _apply_yield_on_pause(files: dict[str, str]) -> None:
    # On oversubscribed MPS boots, an idle processor can otherwise keep
    # the worker for 2,048 instructions while another CPU needs disk I/O.
    # F3 90 is a hint. Retire it normally, then rotate through the usual
    # timer and interrupt checks. No change to guest time or HLT state.
    rep = lambda s, old, new, lbl: _overlay.replace_exact(s, old, new, lbl, NtSmpError)
    irq = "  CSM_U32        IrqCheckPending;"
    files["AuroraCsmMachine.h"] = rep(
        files["AuroraCsmMachine.h"], irq, "  CSM_U32        GxpPause;\n" + irq, "GxpPause field"
    )
    nop = "        // 0x90 without REX.B"
    files["AuroraCsmCpu.c"] = rep(
        files["AuroraCsmCpu.c"],
        nop,
        "        if (Rep == 0xF3u) Cpu->GxpPause = 1u;\n" + nop,
        "GxpPause PAUSE detect",
    )
    step = "          if (!CsmCpuStepOne(M)) break;"
    files["AuroraCsmCore.c"] = rep(
        files["AuroraCsmCore.c"],
        step,
        step + """
          if (Cpu->GxpPause) {
            Cpu->GxpPause = 0u;
            if (N >= 32u && Stride < M->NumVcpus - 1u) break;
          }""",
        "GxpPause worker rotation",
    )


def apply(
    overlay: Path,
    count: int,
    base: Path,
    *,
    amd64: bool = False,
    physical: bool = False,
    stream: bool = False,
) -> dict:
    """Apply NT5 SMP, IDE, optional physical scheduler/stream, and topology fail-closed."""
    if isinstance(count, bool) or not isinstance(count, int) or count not in SUPPORTED_COUNTS:
        raise NtSmpError("unsupported processor count")
    if count > 32 and not amd64:
        raise NtSmpError("an i386 processor mask cannot address more than 32 CPUs")
    if physical and (not amd64 or count not in PHYSICAL_COUNTS):
        raise NtSmpError("unsupported physical processor profile")
    if stream and not physical:
        raise NtSmpError("SMP graphics streaming requires the physical XP x64 profile")

    overlay = _overlay.check_dir(overlay, "overlay", NtSmpError)
    base = _overlay.check_dir(base, "base", NtSmpError)
    source = _overlay.check_dir(base / CSM_REL, "base AuroraCsm source", NtSmpError)

    # Read native C includes before touching any overlay state.
    _, apic_inc = _overlay.read_inc(HERE / "nt_smp_apic.inc", NtSmpError)
    apic_inc += "\n"
    _, atomic_inc = _overlay.read_inc(HERE / "nt_smp_atomic.inc", NtSmpError)
    _, core_inc = _overlay.read_inc(HERE / "nt_smp_core.inc", NtSmpError)
    _, port_inc = _overlay.read_inc(HERE / "nt_smp_port.inc", NtSmpError)

    # Load all existing overlay inputs completely in memory.
    files: dict[str, str] = {}
    originals: dict[str, str] = {}
    for name in (
        "AuroraCsmMachine.h",
        "AuroraCsmCpu.c",
        "AuroraCsmCore.c",
        "AuroraCsmDevices.c",
        "AuroraCsmUefiHost.c",
    ):
        _, text = _overlay.read_regular_utf8(overlay / name, f"{name} in overlay", NtSmpError)
        originals[name] = text
        files[name] = text

    if not all(sig in files["AuroraCsmUefiHost.c"] for sig in REQUIRED_HOST_SIGNATURES):
        raise NtSmpError("expected the offline interpreter desktop profile")

    # Apply base SMP transforms in memory.
    files["AuroraCsmMachine.h"] = _apply_smp_machine(files["AuroraCsmMachine.h"], count)
    files["AuroraCsmCpu.c"] = _apply_smp_cpu(files["AuroraCsmCpu.c"], atomic_inc)
    files["AuroraCsmCore.c"] = _apply_smp_core(files["AuroraCsmCore.c"], core_inc)
    files["AuroraCsmDevices.c"] = _apply_smp_devices(files["AuroraCsmDevices.c"], apic_inc, port_inc)
    files["AuroraCsmUefiHost.c"] = _apply_smp_host(files["AuroraCsmUefiHost.c"])

    # No translated blocks are dispatched in this profile. Do not reserve
    # a full code cache or static translation tables per virtual processor.
    jit_name = "AuroraCsmJitA64.c"
    if (overlay / jit_name).is_symlink():
        raise NtSmpError("refusing symlink AuroraCsmJitA64.c in overlay")
    _, jit_orig = _overlay.read_regular_utf8(source / jit_name, f"{jit_name} in base", NtSmpError)
    originals[jit_name] = jit_orig
    jit_text = _overlay.replace_exact(
        jit_orig,
        "#if defined(__aarch64__) || defined(_M_ARM64)\n#define CSM_JIT_AARCH64 1",
        "#if !defined(GXP_NCPU) && (defined(__aarch64__) || defined(_M_ARM64))\n#define CSM_JIT_AARCH64 1",
        "AuroraCsmJitA64.c GXP_NCPU gate",
        NtSmpError,
    )
    native = (
        "  Ctx->ExCount          = 0u;\n"
        "  Ctx->GlobalCrossCount = 0u;\n"
        "  Ctx->LocalCrossCount  = 0u;\n"
    )
    jit_text = _overlay.replace_exact(
        jit_text,
        native,
        "#if CSM_JIT_AARCH64\n" + native + "#endif\n",
        "AuroraCsmJitA64.c native counters guard",
        NtSmpError,
    )
    files[jit_name] = jit_text

    # Configure ATA geometry and (on AMD64) PIIX3 IDE subsystem.
    _transform_ide_in_memory(files, originals, overlay, source, amd64=amd64)

    # Large NT guests bring many CPUs online between SMC samples. Limit
    # the burst before the first hot sample, retaining all higher delays.
    if not physical:
        files["AuroraCsmUefiHost.c"] = _overlay.replace_exact(
            files["AuroraCsmUefiHost.c"],
            "MIN (GXP_NCPU, EFI_PAGE_SIZE / sizeof (UEFI_AP_BOOT_BLOCK))",
            "MIN (MIN (GXP_NCPU, 4u), EFI_PAGE_SIZE / sizeof (UEFI_AP_BOOT_BLOCK))",
            "AuroraCsmUefiHost.c default worker cap",
            NtSmpError,
        )
    if count > 2:
        timer = "  if ((H->PowerDelay != 0ULL) && (H->PowerTimer == NULL)) {"
        files["AuroraCsmUefiHost.c"] = _overlay.replace_exact(
            files["AuroraCsmUefiHost.c"],
            timer,
            "  H->PowerDelay = MAX (H->PowerDelay, 20000ULL);\n" + timer,
            "AuroraCsmUefiHost.c >2 vCPU cooling floor",
            NtSmpError,
        )
        # Observe cooling requests after each context, even if the worker
        # owns many vCPUs. Resume the same rotation to prevent starvation.
        next_cpu = "      CSM_AP_VCPU *Peer = CsmGetApVcpu(M, I);"
        files["AuroraCsmCore.c"] = _overlay.replace_exact(
            files["AuroraCsmCore.c"],
            next_cpu,
            """#if defined(__aarch64__) || defined(_M_ARM64)
      while (__atomic_load_n(&M->GxpCooling, __ATOMIC_ACQUIRE) &&
             __atomic_load_n(&M->Running, __ATOMIC_ACQUIRE))
        __asm__ volatile ("wfe" : : : "memory");
#endif
""" + next_cpu,
            "AuroraCsmCore.c per-context cooling wait",
            NtSmpError,
        )

    # The ACPI HAL reads the MADT instead of the MPS table. Both must
    # advertise the same I/O APIC, distinct from all processor IDs.
    acpi_name = "AuroraCsmAcpi.c"
    acpi_dst = overlay / acpi_name
    if acpi_dst.is_symlink():
        raise NtSmpError("refusing symlink AuroraCsmAcpi.c in overlay")
    acpi_src = acpi_dst if acpi_dst.exists() else (source / acpi_name)
    _, acpi_orig = _overlay.read_regular_utf8(acpi_src, acpi_name, NtSmpError)
    originals[acpi_name] = acpi_orig
    files[acpi_name] = _overlay.replace_exact(
        acpi_orig,
        "Madt[MadtLen + 2] = 0;                            // I/O APIC ID",
        "Madt[MadtLen + 2] = GXP_NCPU;                     // I/O APIC ID",
        "AuroraCsmAcpi.c MADT IOAPIC ID",
        NtSmpError,
    )

    rotate_on_pause = not amd64 and count > 4
    if rotate_on_pause:
        _apply_yield_on_pause(files)

    if physical:
        nt_physical.apply_in_memory(files, NtSmpError)
        if stream:
            nt_play.apply_in_memory(files, NtSmpError)

    # Validate brace/paren balance and SMC safety on every modified file before touching disk.
    updates: dict[Path, bytes] = {}
    for name, text in files.items():
        _overlay.check_postconditions(name, originals[name], text, NtSmpError)
        updates[overlay / name] = text.encode("utf-8")

    # Commit atomically with rollback if topology publication fails.
    snapshot = _overlay.write_batch(updates, NtSmpError)
    try:
        topology = nt_topology.apply(overlay, count)
    except Exception:
        _overlay.restore_snapshot(snapshot)
        raise

    return {
        "vcpus": count,
        "interpreter": True,
        "hal": "acpi" if amd64 else "mps",
        "worker_limit": count if physical else min(4, count),
        "rotate_on_pause": rotate_on_pause,
        "physical_cores": physical,
        "graphics_stream": stream,
        "ioapic_id": count,
        "topology": topology,
    }
