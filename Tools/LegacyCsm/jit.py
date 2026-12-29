"""Opt-in software-MMU JIT for user-mode code in a single-surface lab session."""
from pathlib import Path
import argparse


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"unexpected CSM profile near {old!r}")
    return text.replace(old, new)


def graphics_jit(source):
    """Measure completed translated instructions, including chained blocks."""
    # Keep real-mode, ring 0 and unowned surfaces on the interpreter.
    # Check eligibility at block boundaries, including interpreter bailouts.
    text = replace(source, "    CSM_BOOL Eligible = Is64 || JitIsFlat32Mode(Cpu);",
                   """    CSM_U32 SlowSlot = (CSM_U32)(Cpu->Rip ^ (Cpu->Rip >> 13)) & 8191u;
    CSM_BOOL Eligible = M->G9.width && M->NumVcpus == 1u && !Ctx->HwMmuActive &&
                        Cpu->Cpl == 3u && Cpu->Rip < 0x80000000ULL && !Is64 &&
                        Ctx->SlowRip[SlowSlot] != Cpu->Rip + 1 && JitIsFlat32Mode(Cpu);""")
    # Cache only a hint to interpret. In particular, an x87 opcode can occur
    # millions of times per scene. A stale hint after a mapping or code change
    # still executes the current bytes with the normal fault/IRQ handling.
    anchor = "      if (!Blk) {\n        CSM_BOOL WasIf"
    text = replace(text, anchor, """      if (!Blk) {
        Ctx->SlowRip[SlowSlot] = (CSM_U32)LinearRip + 1u;
        CSM_BOOL WasIf""")
    # Win9x uses zero-based 32-bit expand-down data/stack descriptors.
    # Win95 guards through 0xffff and 98 SE can stop earlier (0xe880).
    # Interpret the whole first 64 KiB, including any valid tail. Check
    # *all* generated memory accesses, including those from flat descriptors,
    # so the block cache never needs to distinguish the two descriptor sets.
    anchor = "    if (S->Base != 0ULL || S->Limit != 0xFFFFFFFFu) {"
    text = replace(text, anchor, """    if (CheckSegs[i] != X86_SEG_CS && S->Base == 0 && S->Limit <= 0xffffu &&
        (S->Attr & 0x40feu) == 0x40f6u) {
      continue; // present, DPL3 writable expand-down, D/B=1
    }
""" + anchor)
    anchor = "  // X1 = (AddrReg >> 12) & 0x3FF  (CSM_TLB_BITS == 10)"
    text = replace(text, anchor, """  if (!E->Is64) {
    // CBZ does not clobber live guest flags. Same-page address reuse is
    // safe because the segment boundary is also a page boundary.
    EmitLsrImm(E, CSM_FALSE, A64_X1, AddrReg, 16u);
    EmitBailIfZero(E, CSM_FALSE, A64_X1);
  }
""" + anchor)
    text = replace(text, "  CSM_U32       ExCap;\n#endif\n};",
                   "  CSM_U32       ExCap;\n  CSM_U32       SlowRip[8192];\n"
                   "  CSM_U64       Translated;\n#endif\n};")
    anchor = "    Cpu->InsnCount += (CSM_U64)Done;"
    text = replace(text, anchor, anchor + r"""
    CSM_U64 Prior = Ctx->Translated;
    Ctx->Translated += Done;
    if (Done && (!Prior || (Prior >> 28) != (Ctx->Translated >> 28))) {
      CSM_U64 Midr = 0, Mpidr = 0;
#ifndef AURORA_CSM_HOST
      __asm__ volatile ("mrs %0, midr_el1" : "=r"(Midr));
      __asm__ volatile ("mrs %0, mpidr_el1" : "=r"(Mpidr));
#endif
      CsmLogMsg(M, "[G9JIT] midr=%lx mpidr=%lx native=%llu total=%llu\n",
                Midr, Mpidr, (unsigned long long)Ctx->Translated,
                (unsigned long long)Cpu->InsnCount);
    }""")
    return text


def enable_x87(source):
    """Extend the guarded lab translator after ordinary Win9x checks are in place."""
    # A direct branch hint must not survive a trip through ineligible code.
    anchor = ("    if (!Eligible) {\n"
              "      CSM_BOOL WasIf = (Cpu->Rflags & X86_FLAG_IF) != 0ULL;\n"
              "      PrevBlk = NULL;")
    text = replace(source, anchor, anchor + "\n      Ctx->LastPatchPtr = 0ULL;")
    # Add FpuReady to JIT_EMIT and FpuTwDirty / LastChainKeyFlags to CSM_JIT_CTX.
    text = replace(text, "  CSM_BOOL        SseReady;\n",
                   "  CSM_BOOL        SseReady;\n  CSM_BOOL        FpuReady;\n")
    text = replace(text, "  CSM_U64            PadPatchLine[5];",
                   "  CSM_U16            FpuTwDirty;\n"
                   "  CSM_U16            PadFpuTw[3];\n"
                   "  CSM_U64            PadPatchLine[4];")
    text = replace(text, "  CSM_U32       LastChainLocalGen;\n",
                   "  CSM_U32       LastChainLocalGen;\n  CSM_U32       LastChainKeyFlags;\n")

    # Insert native AArch64 x87 FPU helpers immediately before JitTranslateOne.
    text = replace(text, "static JIT_INSN_STATUS JitTranslateOne(",
                   Path(__file__).with_name("jit_x87.inc").read_text() + "\nstatic JIT_INSN_STATUS JitTranslateOne(")

    # Translate FWAIT (0x9B), SAHF (0x9E), LAHF (0x9F), and x87 FPU (0xD8..0xDF).
    # All reject LOCK and REP prefixes; x87 & FWAIT require E->FpuReady (exact #NM).
    x87_dispatch = r"""  // 0x9B : WAIT / FWAIT (NOP when CR0.TS == 0; falls back for exact #NM otherwise)
  if (Op == 0x9Bu && !HasLock && RepPrefix == 0u && E->FpuReady) {
    *InsnLenOut = Pos;
    return JIT_INSN_CONT;
  }

  // 0x9E : SAHF (updates SF, ZF, AF, PF, CF from AH; preserves OF!)
  if (Op == 0x9Eu && !HasLock && RepPrefix == 0u) {
    EmitEnsureFlagsClean(E);
    EmitMovz(E, CSM_FALSE, A64_X4, 0xD5u, 0);
    EmitBicReg(E, CSM_TRUE, A64_X23, A64_X23, A64_X4);
    EmitUbfx(E, CSM_FALSE, A64_X2, A64_X24, 8u, 8u);
    EmitAndReg(E, CSM_FALSE, CSM_FALSE, A64_X2, A64_X2, A64_X4);
    EmitOrrReg(E, CSM_TRUE, A64_X23, A64_X23, A64_X2);
    EmitLogicImmRaw(E, CSM_TRUE, 1u, 1u, 63u, 0u, A64_X23, A64_X23);
    *InsnLenOut = Pos;
    return JIT_INSN_CONT;
  }

  // 0x9F : LAHF (loads SF, ZF, AF, PF, CF into AH with bit 1 = 1)
  if (Op == 0x9Fu && !HasLock && RepPrefix == 0u) {
    EmitEnsureFlagsClean(E);
    JitBeforeWriteA64Reg(E, A64_X24);
    EmitMovz(E, CSM_FALSE, A64_X4, 0xD5u, 0);
    EmitAndReg(E, CSM_FALSE, CSM_FALSE, A64_X2, A64_X23, A64_X4);
    EmitLogicImmRaw(E, CSM_FALSE, 1u, 0u, 31u, 0u, A64_X2, A64_X2);
    EmitBfi(E, CSM_TRUE, A64_X24, A64_X2, 8u, 8u);
    *InsnLenOut = Pos;
    return JIT_INSN_CONT;
  }

  // 0xD8..0xDF : Native AArch64 x87 FPU (gated on E->FpuReady for exact #NM)
  if (Op >= 0xD8u && Op <= 0xDFu && !HasLock && RepPrefix == 0u && E->FpuReady) {
    return JitTranslateX87(E, Op, Code, MaxLen, Pos, CurRip, AddrSize, SegPrefix, Rex, InsnLenOut);
  }

"""
    text = replace(text, "  // 0xFA : CLI", x87_dispatch + "  // 0xFA : CLI")

    # Teach JitPrescanFlagLiveness about FWAIT, SAHF, LAHF, and supported x87 ops
    # so these instructions participate in flag liveness analysis.
    prescan_x87 = r"""    } else if (Op == 0x9Bu && E != NULL && E->FpuReady) {
      Ok = CSM_TRUE;
    } else if (Op == 0x9Eu) {
      Wr = X86_FLAG_SF | X86_FLAG_ZF | X86_FLAG_AF | X86_FLAG_PF | X86_FLAG_CF;
      Ok = CSM_TRUE;
    } else if (Op == 0x9Fu) {
      Rd = X86_FLAG_SF | X86_FLAG_ZF | X86_FLAG_AF | X86_FLAG_PF | X86_FLAG_CF;
      Ok = CSM_TRUE;
    } else if (Op >= 0xD8u && Op <= 0xDFu && E != NULL && E->FpuReady) {
      if (DecodeModRm(C, MaxLen, &Pos, Is64, Rex, &Mod)) {
        CSM_U8 XReg = (CSM_U8)(Mod.Reg & 7u);
        CSM_U8 XRm  = (CSM_U8)(Mod.Rm & 7u);
        if (JitX87IsSupported(Op, Mod.Mod, XReg, XRm)) {
          if (Mod.Mod != 3u) Rd = X86_FLAGS_OSZAPC;
          else if ((Op == 0xDBu || Op == 0xDFu) && (XReg == 5u || XReg == 6u)) Wr = X86_FLAGS_OSZAPC;
          Ok = CSM_TRUE;
        }
      }
"""
    text = replace(text, "    } else if (Op == 0xF8u || Op == 0xF9u) {",
                   prescan_x87 + "    } else if (Op == 0xF8u || Op == 0xF9u) {")

    # Initialize Em->FpuReady from KeyFlags bit 0x200u in JitTranslateBlock.
    text = replace(text, "  Em->SseReady        = SseReady;\n",
                   "  Em->SseReady        = SseReady;\n  Em->FpuReady        = ((KeyFlags & 0x200u) != 0u);\n")

    # Enable compile-time and runtime local cross-page direct chaining for paged
    # user-mode code (unpatched on any SmcGen, TlbGlobalGen, TlbGen, or KeyFlags change).
    text = replace(
        text,
        "      if ((Fe->KeyGen == E->Ctx->GlobalKeyGen || (IsFlatNoPg && Fe->KeyGen == E->Ctx->ActiveKeyGen)) &&\n"
        "          (E->Ctx->GlobalCrossCount + E->DirectExitCount + 1u < JIT_MAX_CROSS_CHAINS)) {\n"
        "        DirectTarget        = Fe->NativeCode;\n"
        "        PreChainCrossGlobal = CSM_TRUE;\n"
        "      }",
        "      if ((Fe->KeyGen == E->Ctx->GlobalKeyGen || (IsFlatNoPg && Fe->KeyGen == E->Ctx->ActiveKeyGen)) &&\n"
        "          (E->Ctx->GlobalCrossCount + E->DirectExitCount + 1u < JIT_MAX_CROSS_CHAINS)) {\n"
        "        DirectTarget        = Fe->NativeCode;\n"
        "        PreChainCrossGlobal = CSM_TRUE;\n"
        "      } else if (!IsFlatNoPg && Fe->KeyGen == E->Ctx->ActiveKeyGen &&\n"
        "                 (E->Ctx->LocalCrossCount + E->DirectExitCount + 1u < JIT_MAX_CROSS_CHAINS)) {\n"
        "        DirectTarget       = Fe->NativeCode;\n"
        "        PreChainCrossLocal = CSM_TRUE;\n"
        "      }"
    )

    # Bake FpuReady into KeyFlags (exact lazy #NM handling on CR0.EM / CR0.TS).
    text = replace(text,
                   "    CSM_U32 KeyFlags = (Cpu->ModeFlags & 0x3Fu) |\n"
                   "                       (Cpl3 ? 0x40u : 0u) |\n"
                   "                       (TsoActive ? 0x80u : 0u) |\n"
                   "                       (SseReady ? 0x100u : 0u);",
                   "    CSM_BOOL FpuReady = ((Cpu->Cr0 & (X86_CR0_EM | X86_CR0_TS)) == 0ULL);\n"
                   "    CSM_U32 KeyFlags = (Cpu->ModeFlags & 0x3Fu) |\n"
                   "                       (Cpl3 ? 0x40u : 0u) |\n"
                   "                       (TsoActive ? 0x80u : 0u) |\n"
                   "                       (SseReady ? 0x100u : 0u) |\n"
                   "                       (FpuReady ? 0x200u : 0u);")

    # Keep LocalCrossChains coherent across KeyFlags changes (e.g. CR0.TS/FpuReady)
    # as well as SmcGen, TlbGlobalGen, and TlbGen.
    text = replace(text,
                   "      Ctx->LastChainLocalGen  = Cpu->TlbGen;\n"
                   "      Ctx->LastPatchPtr       = 0ULL;\n"
                   "    } else if (Cpu->TlbGen != Ctx->LastChainLocalGen) {\n"
                   "      // MOV CR3: unpatch ONLY local chains; PTE_G=1 global kernel chains stay 100% hot!\n"
                   "      JitUnpatchCrossChains(M, Ctx->LocalCrossChains, &Ctx->LocalCrossCount);\n"
                   "      Ctx->LastChainLocalGen = Cpu->TlbGen;\n"
                   "      Ctx->LastPatchPtr      = 0ULL;\n"
                   "    }",
                   "      Ctx->LastChainLocalGen  = Cpu->TlbGen;\n"
                   "      Ctx->LastChainKeyFlags  = KeyFlags;\n"
                   "      Ctx->LastPatchPtr       = 0ULL;\n"
                   "    } else if (Cpu->TlbGen != Ctx->LastChainLocalGen || KeyFlags != Ctx->LastChainKeyFlags) {\n"
                   "      // MOV CR3 / KeyFlags change: unpatch local cross-page chains!\n"
                   "      JitUnpatchCrossChains(M, Ctx->LocalCrossChains, &Ctx->LocalCrossCount);\n"
                   "      Ctx->LastChainLocalGen = Cpu->TlbGen;\n"
                   "      Ctx->LastChainKeyFlags = KeyFlags;\n"
                   "      Ctx->LastPatchPtr      = 0ULL;\n"
                   "    }")

    # Runtime hot-patch local cross-page direct exits into LocalCrossChains.
    text = replace(text,
                   "      } else if (IsGlobalPage || ((KeyFlags & CSM_MODE_PG) == 0u)) {\n"
                   "        // Persistent Global (PTE_G=1) or flat non-paged cross-page direct chain!\n"
                   "        JitPatchCrossChainSite(M, Ctx, PatchPtr, Blk->NativeCode, CSM_TRUE);\n"
                   "      }",
                   "      } else if (IsGlobalPage || ((KeyFlags & CSM_MODE_PG) == 0u)) {\n"
                   "        // Persistent Global (PTE_G=1) or flat non-paged cross-page direct chain!\n"
                   "        JitPatchCrossChainSite(M, Ctx, PatchPtr, Blk->NativeCode, CSM_TRUE);\n"
                   "      } else {\n"
                   "        // Local (per-CR3/KeyFlags) cross-page direct chain, unpatched on CR3/INVLPG/SMC/KeyFlags!\n"
                   "        JitPatchCrossChainSite(M, Ctx, PatchPtr, Blk->NativeCode, CSM_FALSE);\n"
                   "      }")

    # A temporary device-not-available trap must not mark a site unsupported.
    anchor = "        Ctx->SlowRip[SlowSlot] = (CSM_U32)LinearRip + 1u;"
    text = replace(text, anchor, "        if (FpuReady) " + anchor.lstrip())
    # Normalize exact FpuTw tags (00/01/10 for non-empty slots) on trampoline exit
    # whenever JIT x87 wrote a register, before any interpreter op, fault, or IRQ.
    anchor = "    Cpu->InsnCount += (CSM_U64)Done;"
    text = replace(text, anchor, """    if (Ctx->FpuTwDirty) {
      Ctx->FpuTwDirty = 0u;
      CSM_U16 Tw = Cpu->FpuTw;
      for (CSM_U32 p = 0u; p < 8u; p++) {
        CSM_U32 sh = p * 2u;
        if (((Tw >> sh) & 3u) != 3u) {
          CSM_U64 u = 0ULL;
          CsmCopyMem(&u, &Cpu->FpuRegs[p], 8u);
          CSM_U64 a = u & 0x7FFFFFFFFFFFFFFFULL;
          CSM_U32 tag = (a >= 0x7FF0000000000000ULL) ? 2u : (a == 0ULL ? 1u : 0u);
          Tw = (CSM_U16)((Tw & ~(3u << sh)) | (tag << sh));
        }
      }
      Cpu->FpuTw = Tw;
    }
""" + anchor)
    return text


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--x87", action="store_true", help="experimental Win9x x87 translation and local chaining")
    args = parser.parse_args()
    content = graphics_jit(args.source.read_text())
    if args.x87:
        content = enable_x87(content)
    with args.target.open("x") as f:
        f.write(content)
