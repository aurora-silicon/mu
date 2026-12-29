# SPDX-License-Identifier: MIT
"""Opt-in ordered SMP graphics stream overlay for physical XP x64 profiles.

Applies on top of the physical-core NT5 SMP transform (in memory) when
``physical=True`` and ``stream=True``. Enables BSP-admitted ordered AGX group
streaming, allows 32-bit ``G9_DATA``/``G9_STATUS`` access under ``CsmDevLock``,
updates the AMD64 CPL0 ``REP INS/OUTS`` data-plane fast path
(``nt_play_stream.inc``), protects scalar ``INS`` replay, and adds cross-core
``CNTPCT_EL0`` ``[GXPPLAY]``/``[GXPSTREAM]`` telemetry.
"""

from __future__ import annotations

from pathlib import Path

if __package__:
    from . import _overlay
else:
    import _overlay

HERE = Path(__file__).resolve().parent

STREAM_FAST_START = (
    "    // Only G9R1's sequential payload has no per-word side effects. Leave\n"
)
STREAM_FAST_END = (
    "    // Fast bulk path for DF==0 REP STOS & REP MOVS when TLB is warm\n"
)
STREAM_FAST_PREIMAGE_SHA256 = (
    "a94e2cff4c0803e9a5fcc904c04422425307394ac80c834c8c4c0b36f06c7383"
)


def apply_in_memory(files: dict[str, str], err_cls: type[ValueError] = ValueError) -> None:
    """Apply ordered SMP graphics stream transforms to in-memory physical SMP texts."""
    _, stream_inc = _overlay.read_inc(HERE / "nt_play_stream.inc", err_cls)
    rep = lambda s, old, new, lbl: _overlay.replace_exact(s, old, new, lbl, err_cls)

    # 1. AuroraCsmMachine.h
    mach = files["AuroraCsmMachine.h"]
    mach = rep(
        mach,
        "  CSM_U32           GxpInBurst;\n"
        "  CSM_U32           GxpPeakBurst;\n"
        "  CSM_U32           GxpBudget;",
        "  CSM_U32           GxpInBurst;\n"
        "  CSM_U32           GxpPeakBurst;\n"
        "  CSM_U64           GxpStreamIn;\n"
        "  CSM_U64           GxpStreamOut;\n"
        "  CSM_U32           GxpGroups;\n"
        "  CSM_U32           GxpBudget;",
        "play stream machine counters",
    )
    files["AuroraCsmMachine.h"] = mach

    # 2. AuroraCsmDevices.c
    dev = files["AuroraCsmDevices.c"]
    dev = rep(
        dev,
        "    case G9_ENABLE_GROUPS:\n"
        "        if (!n && m->NumVcpus == 1u) {\n"
        "            s->grouping = 1;\n"
        "            s->status = G9_GROUP_V1;\n"
        "        }",
        "    case G9_ENABLE_GROUPS:\n"
        "        // Only the boot CPU processes commands, including proxied AP writes.\n"
        "        if (!n && !CsmGetVcpuId() && m->NumVcpus == GXP_NCPU) {\n"
        "            ++m->GxpGroups;\n"
        "            s->grouping = 1;\n"
        "            s->status = G9_GROUP_V1;\n"
        "        }",
        "play G9_ENABLE_GROUPS admission",
    )
    dev = rep(
        dev,
        "    case G9_QUERY_STREAM:\n"
        "        if (!n && m->NumVcpus == 1u) s->status = G9_STREAM_V1;\n"
        "        return;",
        "    case G9_QUERY_STREAM:\n"
        "        if (!n && !CsmGetVcpuId() && m->NumVcpus == GXP_NCPU) s->status = G9_STREAM_V1;\n"
        "        return;",
        "play G9_QUERY_STREAM admission",
    )
    dev = rep(
        dev,
        "  CsmDevLock (M);\n"
        "  if (CsmGetVcpuId () && Port >= G9_BASE && Port <= 0x50dc) {\n"
        "    extern CSM_U32 GxpBspPort (CSM_MACHINE *, CSM_U16, CSM_U32, CSM_U32, CSM_BOOL);\n"
        "    Val = GxpBspPort (M, Port, Size, 0, CSM_FALSE);",
        "  CsmDevLock (M);\n"
        "  // The data cursor and status are plain RAM protected by DevLock.\n"
        "  // Keep doorbells, firmware services and physical GPU access on the BSP.\n"
        "  if (CsmGetVcpuId () && Port >= G9_BASE && Port <= 0x50dc &&\n"
        "      !(Size == 4u && (Port == G9_DATA || Port == G9_STATUS))) {\n"
        "    extern CSM_U32 GxpBspPort (CSM_MACHINE *, CSM_U16, CSM_U32, CSM_U32, CSM_BOOL);\n"
        "    Val = GxpBspPort (M, Port, Size, 0, CSM_FALSE);",
        "play CsmIoRead G9_DATA/G9_STATUS direct",
    )
    dev = rep(
        dev,
        "  CsmDevLock (M);\n"
        "  if (CsmGetVcpuId () && Port >= G9_BASE && Port <= 0x50dc) {\n"
        "    extern CSM_U32 GxpBspPort (CSM_MACHINE *, CSM_U16, CSM_U32, CSM_U32, CSM_BOOL);\n"
        "    GxpBspPort (M, Port, Size, Val, CSM_TRUE);",
        "  CsmDevLock (M);\n"
        "  // The data cursor and status are plain RAM protected by DevLock.\n"
        "  // Keep doorbells, firmware services and physical GPU access on the BSP.\n"
        "  if (CsmGetVcpuId () && Port >= G9_BASE && Port <= 0x50dc &&\n"
        "      !(Size == 4u && (Port == G9_DATA || Port == G9_STATUS))) {\n"
        "    extern CSM_U32 GxpBspPort (CSM_MACHINE *, CSM_U16, CSM_U32, CSM_U32, CSM_BOOL);\n"
        "    GxpBspPort (M, Port, Size, Val, CSM_TRUE);",
        "play CsmIoWrite G9_DATA/G9_STATUS direct",
    )
    files["AuroraCsmDevices.c"] = dev

    # 3. AuroraCsmCpu.c
    cpu = files["AuroraCsmCpu.c"]
    cpu = _overlay.replace_span(
        cpu,
        STREAM_FAST_START,
        STREAM_FAST_END,
        STREAM_FAST_PREIMAGE_SHA256,
        stream_inc.rstrip("\n") + "\n",
        "play REP INS/OUTS stream fast path",
        err_cls,
    )
    cpu = rep(
        cpu,
        "        // An INS page fault restarts at the same EDI and ECX. Undo only\n"
        "        // the G9R1 data cursor, never an unrelated device's read.\n"
        "        CSM_BOOL Replay = Port == G9_DATA && ElemSize == 4u && M->NumVcpus == 1u;\n"
        "        CSM_U32 SavedCursor = Replay ? M->G9.cursor : 0u;\n"
        "        CSM_U32 Val = CsmIoRead(M, Port, ElemSize);\n"
        "        if (!MemWriteVal(M, X86_SEG_ES, Di, ElemSize, (CSM_U64)Val)) {\n"
        "          if (Replay) M->G9.cursor = SavedCursor;\n"
        "          goto FaultCommit;\n"
        "        }",
        "        // An INS page fault restarts at the same EDI and ECX. Undo only\n"
        "        // the G9R1 data cursor, never an unrelated device's read.\n"
        "        CSM_BOOL Replay = Port == G9_DATA && ElemSize == 4u;\n"
        "        if (Replay) CsmDevLock(M);\n"
        "        CSM_U32 SavedCursor = Replay ? M->G9.cursor : 0u;\n"
        "        CSM_U32 Val = CsmIoRead(M, Port, ElemSize);\n"
        "        if (!MemWriteVal(M, X86_SEG_ES, Di, ElemSize, (CSM_U64)Val)) {\n"
        "          if (Replay) {\n"
        "            M->G9.cursor = SavedCursor;\n"
        "            CsmDevUnlock(M);\n"
        "          }\n"
        "          goto FaultCommit;\n"
        "        }\n"
        "        if (Replay) CsmDevUnlock(M);",
        "play scalar INS DevLock replay",
    )
    files["AuroraCsmCpu.c"] = cpu

    # 4. AuroraCsmUefiHost.c
    host = files["AuroraCsmUefiHost.c"]
    host = rep(
        host,
        "// No filename, disk data, guest pointer or guest string leaves the machine.\n"
        "#ifndef GXP_PICKER_CHECK\n"
        "// The benchmark clears the color target once per frame. Sample on the\n"
        "// single firmware CPU, without serial writes inside the timed interval.",
        "// No filename, disk data, guest pointer or guest string leaves the machine.\n"
        "// APs can finish readback while the BSP timestamps marker writes.\n"
        "// Use the same physical counter across all workers, independent of CNTVOFF.\n"
        "STATIC UINT64 GxpStampNs (VOID) {\n"
        "  UINT64 Ticks;\n"
        '  __asm__ volatile ("isb; mrs %0, cntpct_el0" : "=r" (Ticks) : : "memory");\n'
        "  return GetTimeInNanoSecond (Ticks);\n"
        "}\n"
        "\n"
        "#ifndef GXP_PICKER_CHECK\n"
        "// Record one clear per frame without serial writes in the measured interval.",
        "play GxpStampNs helper",
    )
    host = rep(
        host,
        "  UINT64 *Stamp = (Last ? GxpReadEnd : GxpReadStart) + GxpFrameCount - 1;\n"
        "  if (!*Stamp) *Stamp = GetTimeInNanoSecond (GetPerformanceCounter ());",
        "  UINT64 *Stamp = (Last ? GxpReadEnd : GxpReadStart) + GxpFrameCount - 1;\n"
        "  if (!*Stamp) *Stamp = GxpStampNs ();",
        "play GxpFrameRead stamp",
    )
    host = rep(
        host,
        "  if (GxpFrameCount < ARRAY_SIZE (GxpFrames)) {\n"
        "    GxpFrames[GxpFrameCount++] = GetTimeInNanoSecond (GetPerformanceCounter ());",
        "  if (GxpFrameCount < ARRAY_SIZE (GxpFrames)) {\n"
        "    GxpFrames[GxpFrameCount++] = GxpStampNs ();",
        "play GxpRecordFrame stamp",
    )
    host = rep(
        host,
        '    if (Data[0] != \'G\' || CompareMem (Data, "GXPN5V1 ", 8)) continue;\n'
        "    for (UINTN I=0; I<ARRAY_SIZE (Names); ++I) {",
        '    if (Data[0] != \'G\' || CompareMem (Data, "GXPN5V1 ", 8)) continue;\n'
        "    // Only four ordered notifications: level ready, then the first three\n"
        "    // visible swaps. Stamp the disk boundary independently of guest time.\n"
        '    if (!CompareMem (Data+8, "play=", 5)) {\n'
        "      STATIC UINT32 NextSwap;\n"
        "      if (NextSwap <= 3 && Data[13] == '0' + NextSwap && Data[14] == '\\r' && Data[15] == '\\n') {\n"
        '        DEBUG ((DEBUG_ERROR, "[GXPPLAY] %u %Lu\\r\\n", NextSwap, GxpStampNs ()));\n'
        "        ++NextSwap;\n"
        "      }\n"
        "      continue;\n"
        "    }\n"
        "    for (UINTN I=0; I<ARRAY_SIZE (Names); ++I) {",
        "play ordered GXPPLAY markers",
    )
    host = rep(
        host,
        "      Reported |= 1ULL << I;\n"
        '      if (!Code && (!AsciiStrCmp (Names[I], "workstart") || !AsciiStrCmp (Names[I], "workend") ||\n'
        '                    !AsciiStrCmp (Names[I], "loadstart") || !AsciiStrCmp (Names[I], "loadend"))) {\n'
        "        UINT64 Stamp = GetTimeInNanoSecond (GetPerformanceCounter ());\n"
        '        DEBUG ((DEBUG_ERROR, "[GXPCLOCK] %a %Lu\\r\\n", Names[I], Stamp));\n'
        "      }\n"
        "#ifndef GXP_PICKER_CHECK\n"
        "      // Check guest timing against an independent firmware interval.\n"
        "      // Neither the timestamp nor its arithmetic comes from guest bytes.\n"
        '      if (Code == 0 && (!AsciiStrCmp (Names[I], "fpsbegin") ||\n'
        '                        !AsciiStrCmp (Names[I], "fpsend"))) {\n'
        "        UINT64 Ns = GetTimeInNanoSecond (GetPerformanceCounter ());",
        "      Reported |= 1ULL << I;\n"
        '      if (!AsciiStrCmp (Names[I], "bench")) {\n'
        '        DEBUG ((DEBUG_ERROR, "[GXPPLAY] launch %Lu\\r\\n", GxpStampNs ()));\n'
        "      }\n"
        '      if (!Code && (!AsciiStrCmp (Names[I], "workstart") || !AsciiStrCmp (Names[I], "workend") ||\n'
        '                    !AsciiStrCmp (Names[I], "loadstart") || !AsciiStrCmp (Names[I], "loadend"))) {\n'
        "        UINT64 Stamp = GxpStampNs ();\n"
        '        DEBUG ((DEBUG_ERROR, "[GXPCLOCK] %a %Lu\\r\\n", Names[I], Stamp));\n'
        "      }\n"
        "#ifndef GXP_PICKER_CHECK\n"
        "      // Check guest timing against an independent firmware interval.\n"
        "      // Neither the timestamp nor its arithmetic comes from guest bytes.\n"
        '      if (Code == 0 && (!AsciiStrCmp (Names[I], "fpsbegin") ||\n'
        '                        !AsciiStrCmp (Names[I], "fpsend"))) {\n'
        "        UINT64 Ns = GxpStampNs ();",
        "play launch and physical stamps",
    )
    host = rep(
        host,
        '    DEBUG ((DEBUG_ERROR, "[GXPCORE] peak_aps=%u\\r\\n", M->GxpPeakBurst));\n'
        "    for (UINT32 V = 0; V < M->NumVcpus; ++V) {",
        '    DEBUG ((DEBUG_ERROR, "[GXPCORE] peak_aps=%u\\r\\n", M->GxpPeakBurst));\n'
        '    DEBUG ((DEBUG_ERROR, "[GXPSTREAM] groups=%u in=%Lu out=%Lu\\r\\n",\n'
        "            M->GxpGroups, M->GxpStreamIn, M->GxpStreamOut));\n"
        "    for (UINT32 V = 0; V < M->NumVcpus; ++V) {",
        "play GXPSTREAM exit log",
    )
    files["AuroraCsmUefiHost.c"] = host
