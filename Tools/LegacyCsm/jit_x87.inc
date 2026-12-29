
// ---------------------------------------------------------------------------
// Native AArch64 x87 FPU Helpers (Double-Backed Stack, Exact Tags & Fault Atomicity)
// ---------------------------------------------------------------------------
_Static_assert(CSM_OFFSETOF(CSM_CPU_STATE, FpuRegs) <= 4095u,
               "FpuRegs offset must fit ADD imm12");
_Static_assert(CSM_OFFSETOF(CSM_CPU_STATE, FpuCw) < 8190u &&
               CSM_OFFSETOF(CSM_CPU_STATE, FpuSw) < 8190u &&
               CSM_OFFSETOF(CSM_CPU_STATE, FpuTw) < 8190u,
               "FpuCw/Sw/Tw must fit LDRH/STRH scaled offset");
_Static_assert(CSM_OFFSETOF(CSM_JIT_CTX, FpuTwDirty) < 8190u,
               "FpuTwDirty must fit STRH scaled offset");

static inline void EmitLdrDIdx(JIT_EMIT *E, CSM_U32 Vt, CSM_U32 Rn, CSM_U32 Rm) {
  EmitWord(E, 0xFC607800u | ((Rm & 31u) << 16) | ((Rn & 31u) << 5) | (Vt & 31u));
}

static inline void EmitStrDIdx(JIT_EMIT *E, CSM_U32 Vt, CSM_U32 Rn, CSM_U32 Rm) {
  EmitWord(E, 0xFC207800u | ((Rm & 31u) << 16) | ((Rn & 31u) << 5) | (Vt & 31u));
}

static inline void EmitFcvtStoD(JIT_EMIT *E, CSM_U32 Vd, CSM_U32 Vn) {
  EmitWord(E, 0x1E22C000u | ((Vn & 31u) << 5) | (Vd & 31u));
}

static inline void EmitFcvtDtoS(JIT_EMIT *E, CSM_U32 Vd, CSM_U32 Vn) {
  EmitWord(E, 0x1E624000u | ((Vn & 31u) << 5) | (Vd & 31u));
}

static inline void EmitFnegD(JIT_EMIT *E, CSM_U32 Vd, CSM_U32 Vn) {
  EmitWord(E, 0x1E614000u | ((Vn & 31u) << 5) | (Vd & 31u));
}

static inline void EmitFabsD(JIT_EMIT *E, CSM_U32 Vd, CSM_U32 Vn) {
  EmitWord(E, 0x1E60C000u | ((Vn & 31u) << 5) | (Vd & 31u));
}

static inline void EmitFsqrtD(JIT_EMIT *E, CSM_U32 Vd, CSM_U32 Vn) {
  EmitWord(E, 0x1E61C000u | ((Vn & 31u) << 5) | (Vd & 31u));
}

static inline void EmitFcmpDZero(JIT_EMIT *E, CSM_U32 Vn) {
  E->NzcvKind = NZCV_NONE;
  EmitWord(E, 0x1E602008u | ((Vn & 31u) << 5));
}

static inline void EmitFcvtDtoIntRm(JIT_EMIT *E, CSM_BOOL Is64Int, CSM_U32 Rc, CSM_U32 Rd, CSM_U32 Vn) {
  // Rc: 0=FCVTNS (even), 1=FCVTMS (-inf), 2=FCVTPS (+inf), 3=FCVTZS (trunc)
  CSM_U32 Base = (Rc == 0u) ? 0x1E600000u :
                 (Rc == 1u) ? 0x1E700000u :
                 (Rc == 2u) ? 0x1E680000u :
                              0x1E780000u;
  EmitWord(E, (Is64Int ? (1u << 31) : 0u) | Base | ((Vn & 31u) << 5) | (Rd & 31u));
}

// Mark physical x87 slot PhysReg (0..7) empty (11) or valid (00, setting FpuTwDirty
// so CsmJitRunBurst computes exact 00/01/10 tags before any interpreter step or IRQ).
// Clobbers X0, X1, X4 only (preserves X2, X3, X5, NZCV).
static void EmitX87TagMark(JIT_EMIT *E, CSM_U32 PhysReg, CSM_BOOL Empty) {
  EmitLdrH(E, A64_X4, A64_X19, (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuTw));
  EmitLslImm(E, CSM_FALSE, A64_X1, PhysReg, 1u);
  EmitMovz(E, CSM_FALSE, A64_X0, 3u, 0);
  EmitShiftVar(E, CSM_FALSE, 0u, A64_X0, A64_X0, A64_X1);
  if (Empty) {
    EmitOrrReg(E, CSM_FALSE, A64_X4, A64_X4, A64_X0);
  } else {
    EmitBicReg(E, CSM_FALSE, A64_X4, A64_X4, A64_X0);
    EmitStrH(E, A64_X0, A64_X20, (CSM_U32)CSM_OFFSETOF(CSM_JIT_CTX, FpuTwDirty));
  }
  EmitStrH(E, A64_X4, A64_X19, (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuTw));
}

// Load ST(StIdx) into D(DstV). Clobbers X2, X3, X4 only (preserves X0, X1, X5, NZCV).
static void EmitX87LoadSt(JIT_EMIT *E, CSM_U32 DstV, CSM_U32 StIdx) {
  EmitLdrH(E, A64_X2, A64_X19, (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuSw));
  EmitUbfx(E, CSM_FALSE, A64_X3, A64_X2, 11u, 3u);
  if (StIdx != 0u) {
    EmitAddImm12(E, CSM_FALSE, CSM_FALSE, A64_X3, A64_X3, StIdx, CSM_FALSE);
    EmitLogicImmRaw(E, CSM_FALSE, 0u, 0u, 0u, 2u, A64_X3, A64_X3);
  }
  EmitAddImm12(E, CSM_TRUE, CSM_FALSE, A64_X4, A64_X19,
               (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuRegs), CSM_FALSE);
  EmitLdrDIdx(E, DstV, A64_X4, A64_X3);
}

// Store D(SrcV) into ST(StIdx) and mark slot valid. Clobbers X0..X4 (preserves X5, NZCV).
static void EmitX87StoreSt(JIT_EMIT *E, CSM_U32 SrcV, CSM_U32 StIdx) {
  EmitLdrH(E, A64_X2, A64_X19, (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuSw));
  EmitUbfx(E, CSM_FALSE, A64_X3, A64_X2, 11u, 3u);
  if (StIdx != 0u) {
    EmitAddImm12(E, CSM_FALSE, CSM_FALSE, A64_X3, A64_X3, StIdx, CSM_FALSE);
    EmitLogicImmRaw(E, CSM_FALSE, 0u, 0u, 0u, 2u, A64_X3, A64_X3);
  }
  EmitAddImm12(E, CSM_TRUE, CSM_FALSE, A64_X4, A64_X19,
               (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuRegs), CSM_FALSE);
  EmitStrDIdx(E, SrcV, A64_X4, A64_X3);
  EmitX87TagMark(E, A64_X3, CSM_FALSE);
}

// Push D(SrcV) onto x87 stack. Clobbers X0..X4 (preserves X5, NZCV).
static void EmitX87Push(JIT_EMIT *E, CSM_U32 SrcV) {
  EmitLdrH(E, A64_X2, A64_X19, (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuSw));
  EmitUbfx(E, CSM_FALSE, A64_X3, A64_X2, 11u, 3u);
  EmitSubImm12(E, CSM_FALSE, CSM_FALSE, A64_X3, A64_X3, 1u, CSM_FALSE);
  EmitLogicImmRaw(E, CSM_FALSE, 0u, 0u, 0u, 2u, A64_X3, A64_X3);
  EmitBfi(E, CSM_FALSE, A64_X2, A64_X3, 11u, 3u);
  EmitStrH(E, A64_X2, A64_X19, (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuSw));
  EmitAddImm12(E, CSM_TRUE, CSM_FALSE, A64_X4, A64_X19,
               (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuRegs), CSM_FALSE);
  EmitStrDIdx(E, SrcV, A64_X4, A64_X3);
  EmitX87TagMark(E, A64_X3, CSM_FALSE);
}

// Pop 1 or 2 slots off x87 stack. Clobbers X0..X4 (preserves X5, NZCV).
static void EmitX87Pop(JIT_EMIT *E, CSM_U32 Count) {
  EmitLdrH(E, A64_X2, A64_X19, (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuSw));
  EmitUbfx(E, CSM_FALSE, A64_X3, A64_X2, 11u, 3u);
  EmitX87TagMark(E, A64_X3, CSM_TRUE);
  EmitAddImm12(E, CSM_FALSE, CSM_FALSE, A64_X3, A64_X3, 1u, CSM_FALSE);
  EmitLogicImmRaw(E, CSM_FALSE, 0u, 0u, 0u, 2u, A64_X3, A64_X3);
  if (Count == 2u) {
    EmitX87TagMark(E, A64_X3, CSM_TRUE);
    EmitAddImm12(E, CSM_FALSE, CSM_FALSE, A64_X3, A64_X3, 1u, CSM_FALSE);
    EmitLogicImmRaw(E, CSM_FALSE, 0u, 0u, 0u, 2u, A64_X3, A64_X3);
  }
  EmitBfi(E, CSM_FALSE, A64_X2, A64_X3, 11u, 3u);
  EmitStrH(E, A64_X2, A64_X19, (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuSw));
}

// Compare D(Va) vs D(Vb) (or 0.0 if VsZero) -> update FpuSw C3(14), C2(10), C1(9)=0, C0(8).
// Clobbers X1, X2, X4, NZCV (preserves X5).
static void EmitX87CompareToSw(JIT_EMIT *E, CSM_U32 Va, CSM_U32 Vb, CSM_BOOL VsZero) {
  if (VsZero) EmitFcmpDZero(E, Va);
  else        EmitFcmpReg(E, CSM_TRUE, Va, Vb);
  EmitMrsNzcv(E, A64_X2);
  EmitLsrImm(E, CSM_FALSE, A64_X2, A64_X2, 28u); // W2: [3]=N, [2]=Z, [1]=C, [0]=V
  EmitLdrH(E, A64_X1, A64_X19, (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuSw));
  EmitMovz(E, CSM_FALSE, A64_X4, 0x4700u, 0);
  EmitBicReg(E, CSM_FALSE, A64_X1, A64_X1, A64_X4);
  EmitBfi(E, CSM_FALSE, A64_X1, A64_X2, 10u, 1u); // C2 = V
  EmitLogicReg(E, CSM_FALSE, 1u, CSM_FALSE, A64_X4, A64_X2, A64_X2, A64_SH_LSR, 3u);
  EmitBfi(E, CSM_FALSE, A64_X1, A64_X4, 8u, 1u);  // C0 = N | V
  EmitLogicReg(E, CSM_FALSE, 1u, CSM_FALSE, A64_X4, A64_X2, A64_X2, A64_SH_LSR, 2u);
  EmitBfi(E, CSM_FALSE, A64_X1, A64_X4, 14u, 1u); // C3 = Z | V
  EmitStrH(E, A64_X1, A64_X19, (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuSw));
}

// Compare D(Va) vs D(Vb) -> update RFLAGS ZF=Z|V, PF=V, CF=N|V, OF=SF=AF=0 (FCOMI/FUCOMI).
static void EmitX87CompareToFlags(JIT_EMIT *E, CSM_U32 Va, CSM_U32 Vb) {
  EmitFcmpReg(E, CSM_TRUE, Va, Vb);
  if ((E->LiveFlags & X86_FLAGS_OSZAPC) != 0u) {
    EmitMrsNzcv(E, A64_X2);
    EmitMovz(E, CSM_FALSE, A64_X4, (CSM_U16)X86_FLAGS_OSZAPC, 0);
    EmitBicReg(E, CSM_TRUE, A64_X23, A64_X23, A64_X4);
    EmitLsrImm(E, CSM_FALSE, A64_X2, A64_X2, 28u);
    EmitBfi(E, CSM_TRUE, A64_X23, A64_X2, 2u, 1u); // PF = V
    EmitLogicReg(E, CSM_FALSE, 1u, CSM_FALSE, A64_X4, A64_X2, A64_X2, A64_SH_LSR, 3u);
    EmitBfi(E, CSM_TRUE, A64_X23, A64_X4, 0u, 1u); // CF = N | V
    EmitLogicReg(E, CSM_FALSE, 1u, CSM_FALSE, A64_X4, A64_X2, A64_X2, A64_SH_LSR, 2u);
    EmitBfi(E, CSM_TRUE, A64_X23, A64_X4, 6u, 1u); // ZF = Z | V
    EmitMarkFlagsClean(E);
  } else {
    JitDiscardVirtCc(E);
  }
}

// Fault-atomic FIST/FISTP/FISTTP to m16int/m32int/m64int with exact FpuCw RC & overflow bail.
static void EmitX87Fist(JIT_EMIT *E, CSM_U32 Size, CSM_BOOL Trunc, CSM_BOOL DoPop,
                        const X86_MODRM *M, CSM_U32 AddrSize, CSM_U64 NextRip, CSM_U8 SegPrefix) {
  CSM_BOOL Is64Int = (Size == 8u);
  EmitCalcEaTlb(E, M, AddrSize, NextRip, SegPrefix, Size, CSM_TRUE);
  EmitX87LoadSt(E, 0u, 0u);
  // Bail cleanly before memory write or stack pop on NaN (interpreter emits exact indefinite)
  EmitFcmpReg(E, CSM_TRUE, 0u, 0u);
  EmitBailIfCond(E, A64_CC_VS);
  if (Trunc) {
    EmitFcvtDtoIntRm(E, Is64Int, 3u, A64_X3, 0u);
  } else {
    EmitLdrH(E, A64_X2, A64_X19, (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuCw));
    EmitUbfx(E, CSM_FALSE, A64_X2, A64_X2, 10u, 2u);
    EmitCmpImm12(E, CSM_FALSE, A64_X2, 3u);
    CSM_U32 BrNot3 = E->Pos; EmitBCondRel(E, A64_CC_NE, 0);
    EmitFcvtDtoIntRm(E, Is64Int, 3u, A64_X3, 0u);
    CSM_U32 BrDone3 = E->Pos; EmitBRel(E, 0);
    PatchBranchTo(E, BrNot3, FIX_BCOND, E->Pos);
    CSM_U32 BrNot0 = E->Pos; EmitCbzRel(E, CSM_FALSE, CSM_TRUE, A64_X2, 0);
    EmitFcvtDtoIntRm(E, Is64Int, 0u, A64_X3, 0u);
    CSM_U32 BrDone0 = E->Pos; EmitBRel(E, 0);
    PatchBranchTo(E, BrNot0, FIX_CBZ, E->Pos);
    EmitCmpImm12(E, CSM_FALSE, A64_X2, 1u);
    CSM_U32 BrNot1 = E->Pos; EmitBCondRel(E, A64_CC_NE, 0);
    EmitFcvtDtoIntRm(E, Is64Int, 1u, A64_X3, 0u);
    CSM_U32 BrDone1 = E->Pos; EmitBRel(E, 0);
    PatchBranchTo(E, BrNot1, FIX_BCOND, E->Pos);
    EmitFcvtDtoIntRm(E, Is64Int, 2u, A64_X3, 0u);
    CSM_U32 CvtDone = E->Pos;
    PatchBranchTo(E, BrDone3, FIX_B, CvtDone);
    PatchBranchTo(E, BrDone0, FIX_B, CvtDone);
    PatchBranchTo(E, BrDone1, FIX_B, CvtDone);
  }
  // Bail on INT_MAX saturation (>= 2^31 or >= 2^63) so interpreter writes exact x86 indefinite!
  EmitAddImm12(E, Is64Int, CSM_TRUE, A64_XZR, A64_X3, 1u, CSM_FALSE);
  EmitBailIfCond(E, A64_CC_VS);
  if (Size == 2u) {
    EmitSxt(E, CSM_FALSE, A64_X2, A64_X3, 16u);
    EmitCmpReg(E, CSM_FALSE, A64_X2, A64_X3);
    EmitBailIfCond(E, A64_CC_NE);
  }
  EmitHostStore(E, A64_X3, Size);
  if (DoPop) {
    EmitX87Pop(E, 1u);
  }
}

// Fault-atomic FLD m80fp (DB /5) matching CsmLoadF80 bit-for-bit (bails on subnormal/Inf/NaN/unnormal).
static void EmitX87LoadF80(JIT_EMIT *E, const X86_MODRM *M, CSM_U32 AddrSize,
                           CSM_U64 NextRip, CSM_U8 SegPrefix) {
  EmitCalcEaTlb(E, M, AddrSize, NextRip, SegPrefix, 10u, CSM_FALSE);
  EmitLdrX(E, A64_X0, A64_X5, 0u);
  EmitLdrH(E, A64_X1, A64_X5, 8u);
  if (!E->TsoActive) EmitDmbIshLd(E);
  EmitUbfx(E, CSM_FALSE, A64_X2, A64_X1, 0u, 15u);
  CSM_U32 BrZero = E->Pos;
  EmitCbzRel(E, CSM_FALSE, CSM_FALSE, A64_X2, 0);
  EmitBailIfBitZero(E, A64_X0, 63u);
  EmitSubImm12(E, CSM_FALSE, CSM_FALSE, A64_X3, A64_X2, 3u, CSM_TRUE);
  EmitSubImm12(E, CSM_FALSE, CSM_FALSE, A64_X3, A64_X3, 0xC00u, CSM_FALSE);
  EmitSubImm12(E, CSM_FALSE, CSM_FALSE, A64_X4, A64_X3, 1u, CSM_FALSE);
  EmitCmpImm12(E, CSM_FALSE, A64_X4, 2044u);
  EmitBailIfCond(E, A64_CC_HI);
  EmitUbfx(E, CSM_TRUE, A64_X2, A64_X0, 0u, 11u);
  EmitUbfx(E, CSM_TRUE, A64_X4, A64_X0, 11u, 1u);
  EmitAddImm12(E, CSM_TRUE, CSM_FALSE, A64_X2, A64_X2, 0x3FFu, CSM_FALSE);
  EmitAddReg(E, CSM_TRUE, CSM_FALSE, A64_X2, A64_X2, A64_X4, A64_SH_LSL, 0u);
  EmitLsrImm(E, CSM_TRUE, A64_X2, A64_X2, 11u);
  EmitUbfx(E, CSM_TRUE, A64_X4, A64_X0, 11u, 52u);
  EmitBfi(E, CSM_TRUE, A64_X4, A64_X3, 52u, 11u);
  EmitAddReg(E, CSM_TRUE, CSM_FALSE, A64_X4, A64_X4, A64_X2, A64_SH_LSL, 0u);
  CSM_U32 BrDone = E->Pos;
  EmitBRel(E, 0);
  PatchBranchTo(E, BrZero, FIX_CBZ, E->Pos);
  EmitMovz(E, CSM_TRUE, A64_X4, 0u, 0);
  PatchBranchTo(E, BrDone, FIX_B, E->Pos);
  EmitUbfx(E, CSM_TRUE, A64_X2, A64_X1, 15u, 1u);
  EmitBfi(E, CSM_TRUE, A64_X4, A64_X2, 63u, 1u);
  EmitFmovFpFromGpr(E, CSM_TRUE, 0u, A64_X4);
  EmitX87Push(E, 0u);
}

// Fault-atomic FSTP m80fp (DB /7) matching CsmStoreF80 bit-for-bit (bails on subnormal/Inf/NaN).
static void EmitX87StoreF80(JIT_EMIT *E, const X86_MODRM *M, CSM_U32 AddrSize,
                            CSM_U64 NextRip, CSM_U8 SegPrefix) {
  EmitCalcEaTlb(E, M, AddrSize, NextRip, SegPrefix, 10u, CSM_TRUE);
  EmitX87LoadSt(E, 0u, 0u);
  EmitFmovGprFromFp(E, CSM_TRUE, A64_X0, 0u);
  EmitUbfx(E, CSM_TRUE, A64_X1, A64_X0, 52u, 11u);
  EmitCmpImm12(E, CSM_FALSE, A64_X1, 0x7FFu);
  EmitBailIfCond(E, A64_CC_EQ);
  CSM_U32 BrZero = E->Pos;
  EmitCbzRel(E, CSM_FALSE, CSM_FALSE, A64_X1, 0);
  EmitAddImm12(E, CSM_FALSE, CSM_FALSE, A64_X1, A64_X1, 3u, CSM_TRUE);
  EmitAddImm12(E, CSM_FALSE, CSM_FALSE, A64_X1, A64_X1, 0xC00u, CSM_FALSE);
  EmitLslImm(E, CSM_TRUE, A64_X2, A64_X0, 11u);
  EmitLogicImmRaw(E, CSM_TRUE, 1u, 1u, 1u, 0u, A64_X2, A64_X2);
  CSM_U32 BrStore = E->Pos;
  EmitBRel(E, 0);
  PatchBranchTo(E, BrZero, FIX_CBZ, E->Pos);
  EmitLslImm(E, CSM_TRUE, A64_X2, A64_X0, 1u);
  EmitBailIfNonZero(E, CSM_TRUE, A64_X2);
  PatchBranchTo(E, BrStore, FIX_B, E->Pos);
  EmitUbfx(E, CSM_TRUE, A64_X3, A64_X0, 63u, 1u);
  EmitBfi(E, CSM_FALSE, A64_X1, A64_X3, 15u, 1u);
  E->MemCache.HasStoreVal = CSM_FALSE;
  if (!E->TsoActive) EmitDmbIshSt(E);
  EmitStrX(E, A64_X2, A64_X5, 0u);
  EmitStrH(E, A64_X1, A64_X5, 8u);
  EmitX87Pop(E, 1u);
}

// Check whether an x87 instruction at (Op, Mod, Reg, Rm) is handled natively by JitTranslateX87.
static CSM_BOOL JitX87IsSupported(CSM_U8 Op, CSM_U8 Mod, CSM_U8 Reg, CSM_U8 Rm) {
  if (Mod != 3u) {
    switch (Op) {
      case 0xD8u: case 0xDAu: case 0xDCu: case 0xDEu: return CSM_TRUE;
      case 0xD9u: return (Reg == 0u || Reg == 2u || Reg == 3u || Reg == 5u || Reg == 7u);
      case 0xDBu: return (Reg <= 3u || Reg == 5u || Reg == 7u);
      case 0xDDu: return (Reg <= 3u || Reg == 7u);
      case 0xDFu: return (Reg <= 3u || Reg == 5u || Reg == 7u);
      default:    return CSM_FALSE;
    }
  }
  CSM_U8 Mb = (CSM_U8)((3u << 6) | ((Reg & 7u) << 3) | (Rm & 7u));
  switch (Op) {
    case 0xD8u: case 0xDCu: return CSM_TRUE;
    case 0xDEu: return (Reg != 3u || Rm == 1u);
    case 0xD9u:
      return (Reg == 0u || Reg == 1u || Reg == 3u || Mb == 0xD0u ||
              Mb == 0xE0u || Mb == 0xE1u || Mb == 0xE4u ||
              (Mb >= 0xE8u && Mb <= 0xEEu) || Mb == 0xF6u || Mb == 0xF7u || Mb == 0xFAu);
    case 0xDAu: return (Mb == 0xE9u);
    case 0xDBu: return (Reg == 5u || Reg == 6u);
    case 0xDDu: return (Reg <= 5u);
    case 0xDFu: return (Reg == 0u || Mb == 0xE0u || Reg == 5u || Reg == 6u);
    default:    return CSM_FALSE;
  }
}

// Translate x87 opcode 0xD8..0xDF (already validated FpuReady && !HasLock && RepPrefix == 0).
static JIT_INSN_STATUS JitTranslateX87(JIT_EMIT *E, CSM_U8 Op, const CSM_U8 *Code, CSM_U32 MaxLen,
                                       CSM_U32 Pos, CSM_U64 CurRip, CSM_U32 AddrSize,
                                       CSM_U8 SegPrefix, CSM_U8 Rex, CSM_U32 *InsnLenOut) {
  X86_MODRM M;
  if (!DecodeModRm(Code, MaxLen, &Pos, E->Is64, Rex, &M)) {
    return JIT_INSN_UNSUP;
  }
  CSM_U8 Reg = (CSM_U8)(M.Reg & 7u);
  CSM_U8 Rm  = (CSM_U8)(M.Rm & 7u);
  if (!JitX87IsSupported(Op, M.Mod, Reg, Rm)) {
    return JIT_INSN_UNSUP;
  }
  CSM_U64 NextRip = MaskRip(E->Is64, CurRip + Pos);

  if (M.Mod != 3u) {
    if (Op == 0xD8u || Op == 0xDAu || Op == 0xDCu || Op == 0xDEu) {
      CSM_U32 Sz = (Op == 0xDCu) ? 8u : (Op == 0xDEu) ? 2u : 4u;
      EmitCalcEaTlb(E, &M, AddrSize, NextRip, SegPrefix, Sz, CSM_FALSE);
      if (Op == 0xD8u) {
        EmitLdrS(E, 1u, A64_X5, 0u);
        if (!E->TsoActive) EmitDmbIshLd(E);
        EmitFcvtStoD(E, 1u, 1u);
      } else if (Op == 0xDCu) {
        EmitLdrD(E, 1u, A64_X5, 0u);
        if (!E->TsoActive) EmitDmbIshLd(E);
      } else {
        EmitHostLoad(E, A64_X3, Sz);
        if (Sz == 2u) EmitSxt(E, CSM_FALSE, A64_X3, A64_X3, 16u);
        EmitScvtfGpr(E, CSM_FALSE, CSM_TRUE, 1u, A64_X3);
      }
      EmitX87LoadSt(E, 0u, 0u);
      switch (Reg) {
        case 0u: EmitFpScalarOp(E, CSM_TRUE, 0x1E202800u, 0u, 0u, 1u); EmitX87StoreSt(E, 0u, 0u); break;
        case 1u: EmitFpScalarOp(E, CSM_TRUE, 0x1E200800u, 0u, 0u, 1u); EmitX87StoreSt(E, 0u, 0u); break;
        case 2u: EmitX87CompareToSw(E, 0u, 1u, CSM_FALSE); break;
        case 3u: EmitX87CompareToSw(E, 0u, 1u, CSM_FALSE); EmitX87Pop(E, 1u); break;
        case 4u: EmitFpScalarOp(E, CSM_TRUE, 0x1E203800u, 0u, 0u, 1u); EmitX87StoreSt(E, 0u, 0u); break;
        case 5u: EmitFpScalarOp(E, CSM_TRUE, 0x1E203800u, 0u, 1u, 0u); EmitX87StoreSt(E, 0u, 0u); break;
        case 6u: EmitFpScalarOp(E, CSM_TRUE, 0x1E201800u, 0u, 0u, 1u); EmitX87StoreSt(E, 0u, 0u); break;
        case 7u: EmitFpScalarOp(E, CSM_TRUE, 0x1E201800u, 0u, 1u, 0u); EmitX87StoreSt(E, 0u, 0u); break;
      }
      *InsnLenOut = Pos;
      return JIT_INSN_CONT;
    }

    if (Op == 0xD9u) {
      if (Reg == 0u) {
        EmitCalcEaTlb(E, &M, AddrSize, NextRip, SegPrefix, 4u, CSM_FALSE);
        EmitLdrS(E, 0u, A64_X5, 0u);
        if (!E->TsoActive) EmitDmbIshLd(E);
        EmitFcvtStoD(E, 0u, 0u);
        EmitX87Push(E, 0u);
      } else if (Reg == 2u || Reg == 3u) {
        EmitCalcEaTlb(E, &M, AddrSize, NextRip, SegPrefix, 4u, CSM_TRUE);
        EmitX87LoadSt(E, 0u, 0u);
        EmitFcvtDtoS(E, 0u, 0u);
        if (!E->TsoActive) EmitDmbIshSt(E);
        EmitStrS(E, 0u, A64_X5, 0u);
        if (Reg == 3u) EmitX87Pop(E, 1u);
      } else if (Reg == 5u) {
        EmitCalcEaTlb(E, &M, AddrSize, NextRip, SegPrefix, 2u, CSM_FALSE);
        EmitHostLoad(E, A64_X3, 2u);
        EmitStrH(E, A64_X3, A64_X19, (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuCw));
      } else { // Reg == 7u: FNSTCW m16
        EmitCalcEaTlb(E, &M, AddrSize, NextRip, SegPrefix, 2u, CSM_TRUE);
        EmitLdrH(E, A64_X3, A64_X19, (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuCw));
        EmitHostStore(E, A64_X3, 2u);
      }
      *InsnLenOut = Pos;
      return JIT_INSN_CONT;
    }

    if (Op == 0xDBu) {
      if (Reg == 0u) {
        EmitCalcEaTlb(E, &M, AddrSize, NextRip, SegPrefix, 4u, CSM_FALSE);
        EmitHostLoad(E, A64_X3, 4u);
        EmitScvtfGpr(E, CSM_FALSE, CSM_TRUE, 0u, A64_X3);
        EmitX87Push(E, 0u);
      } else if (Reg <= 3u) {
        EmitX87Fist(E, 4u, Reg == 1u, Reg != 2u, &M, AddrSize, NextRip, SegPrefix);
      } else if (Reg == 5u) {
        EmitX87LoadF80(E, &M, AddrSize, NextRip, SegPrefix);
      } else { // Reg == 7u: FSTP m80fp
        EmitX87StoreF80(E, &M, AddrSize, NextRip, SegPrefix);
      }
      *InsnLenOut = Pos;
      return JIT_INSN_CONT;
    }

    if (Op == 0xDDu) {
      if (Reg == 0u) {
        EmitCalcEaTlb(E, &M, AddrSize, NextRip, SegPrefix, 8u, CSM_FALSE);
        EmitLdrD(E, 0u, A64_X5, 0u);
        if (!E->TsoActive) EmitDmbIshLd(E);
        EmitX87Push(E, 0u);
      } else if (Reg == 1u) {
        EmitX87Fist(E, 8u, CSM_TRUE, CSM_TRUE, &M, AddrSize, NextRip, SegPrefix);
      } else if (Reg == 2u || Reg == 3u) {
        EmitCalcEaTlb(E, &M, AddrSize, NextRip, SegPrefix, 8u, CSM_TRUE);
        EmitX87LoadSt(E, 0u, 0u);
        if (!E->TsoActive) EmitDmbIshSt(E);
        EmitStrD(E, 0u, A64_X5, 0u);
        if (Reg == 3u) EmitX87Pop(E, 1u);
      } else { // Reg == 7u: FNSTSW m16
        EmitCalcEaTlb(E, &M, AddrSize, NextRip, SegPrefix, 2u, CSM_TRUE);
        EmitLdrH(E, A64_X3, A64_X19, (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuSw));
        EmitHostStore(E, A64_X3, 2u);
      }
      *InsnLenOut = Pos;
      return JIT_INSN_CONT;
    }

    // Op == 0xDFu mem
    if (Reg == 0u) {
      EmitCalcEaTlb(E, &M, AddrSize, NextRip, SegPrefix, 2u, CSM_FALSE);
      EmitHostLoad(E, A64_X3, 2u);
      EmitSxt(E, CSM_FALSE, A64_X3, A64_X3, 16u);
      EmitScvtfGpr(E, CSM_FALSE, CSM_TRUE, 0u, A64_X3);
      EmitX87Push(E, 0u);
    } else if (Reg <= 3u) {
      EmitX87Fist(E, 2u, Reg == 1u, Reg != 2u, &M, AddrSize, NextRip, SegPrefix);
    } else if (Reg == 5u) {
      EmitCalcEaTlb(E, &M, AddrSize, NextRip, SegPrefix, 8u, CSM_FALSE);
      EmitHostLoad(E, A64_X3, 8u);
      EmitScvtfGpr(E, CSM_TRUE, CSM_TRUE, 0u, A64_X3);
      EmitX87Push(E, 0u);
    } else { // Reg == 7u: FISTP m64int
      EmitX87Fist(E, 8u, CSM_FALSE, CSM_TRUE, &M, AddrSize, NextRip, SegPrefix);
    }
    *InsnLenOut = Pos;
    return JIT_INSN_CONT;
  }

  // Register-form x87 (Mod == 3)
  CSM_U8 Mb = (CSM_U8)((3u << 6) | (Reg << 3) | Rm);

  if (Op == 0xD8u) {
    EmitX87LoadSt(E, 0u, 0u);
    EmitX87LoadSt(E, 1u, Rm);
    switch (Reg) {
      case 0u: EmitFpScalarOp(E, CSM_TRUE, 0x1E202800u, 0u, 0u, 1u); EmitX87StoreSt(E, 0u, 0u); break;
      case 1u: EmitFpScalarOp(E, CSM_TRUE, 0x1E200800u, 0u, 0u, 1u); EmitX87StoreSt(E, 0u, 0u); break;
      case 2u: EmitX87CompareToSw(E, 0u, 1u, CSM_FALSE); break;
      case 3u: EmitX87CompareToSw(E, 0u, 1u, CSM_FALSE); EmitX87Pop(E, 1u); break;
      case 4u: EmitFpScalarOp(E, CSM_TRUE, 0x1E203800u, 0u, 0u, 1u); EmitX87StoreSt(E, 0u, 0u); break;
      case 5u: EmitFpScalarOp(E, CSM_TRUE, 0x1E203800u, 0u, 1u, 0u); EmitX87StoreSt(E, 0u, 0u); break;
      case 6u: EmitFpScalarOp(E, CSM_TRUE, 0x1E201800u, 0u, 0u, 1u); EmitX87StoreSt(E, 0u, 0u); break;
      case 7u: EmitFpScalarOp(E, CSM_TRUE, 0x1E201800u, 0u, 1u, 0u); EmitX87StoreSt(E, 0u, 0u); break;
    }
    *InsnLenOut = Pos;
    return JIT_INSN_CONT;
  }

  if (Op == 0xDCu || Op == 0xDEu) {
    CSM_BOOL DoPop = (Op == 0xDEu);
    if (DoPop && Reg == 3u) { // FCOMPP (DE D9)
      EmitX87LoadSt(E, 0u, 0u);
      EmitX87LoadSt(E, 1u, 1u);
      EmitX87CompareToSw(E, 0u, 1u, CSM_FALSE);
      EmitX87Pop(E, 2u);
      *InsnLenOut = Pos;
      return JIT_INSN_CONT;
    }
    EmitX87LoadSt(E, 0u, 0u);
    EmitX87LoadSt(E, 1u, Rm);
    switch (Reg) {
      case 0u: EmitFpScalarOp(E, CSM_TRUE, 0x1E202800u, 1u, 1u, 0u); EmitX87StoreSt(E, 1u, Rm); break;
      case 1u: EmitFpScalarOp(E, CSM_TRUE, 0x1E200800u, 1u, 1u, 0u); EmitX87StoreSt(E, 1u, Rm); break;
      case 2u: EmitX87CompareToSw(E, 0u, 1u, CSM_FALSE); break;
      case 3u: EmitX87CompareToSw(E, 0u, 1u, CSM_FALSE); EmitX87Pop(E, 1u); break;
      case 4u: EmitFpScalarOp(E, CSM_TRUE, 0x1E203800u, 1u, 0u, 1u); EmitX87StoreSt(E, 1u, Rm); break; // FSUBR/P: ST0 - STi
      case 5u: EmitFpScalarOp(E, CSM_TRUE, 0x1E203800u, 1u, 1u, 0u); EmitX87StoreSt(E, 1u, Rm); break; // FSUB/P:  STi - ST0
      case 6u: EmitFpScalarOp(E, CSM_TRUE, 0x1E201800u, 1u, 0u, 1u); EmitX87StoreSt(E, 1u, Rm); break; // FDIVR/P: ST0 / STi
      case 7u: EmitFpScalarOp(E, CSM_TRUE, 0x1E201800u, 1u, 1u, 0u); EmitX87StoreSt(E, 1u, Rm); break; // FDIV/P:  STi / ST0
    }
    if (DoPop) {
      EmitX87Pop(E, 1u);
    }
    *InsnLenOut = Pos;
    return JIT_INSN_CONT;
  }

  if (Op == 0xD9u) {
    if (Reg == 0u) { // FLD ST(i)
      EmitX87LoadSt(E, 0u, Rm);
      EmitX87Push(E, 0u);
    } else if (Reg == 1u) { // FXCH ST(i)
      EmitX87LoadSt(E, 0u, 0u);
      EmitX87LoadSt(E, 1u, Rm);
      EmitX87StoreSt(E, 1u, 0u);
      EmitX87StoreSt(E, 0u, Rm);
    } else if (Reg == 3u) { // FSTP ST(i) alias
      if (Rm != 0u) {
        EmitX87LoadSt(E, 0u, 0u);
        EmitX87StoreSt(E, 0u, Rm);
      }
      EmitX87Pop(E, 1u);
    } else if (Mb == 0xD0u) {
      // FNOP
    } else if (Mb == 0xE0u) { // FCHS
      EmitX87LoadSt(E, 0u, 0u);
      EmitFnegD(E, 0u, 0u);
      EmitX87StoreSt(E, 0u, 0u);
    } else if (Mb == 0xE1u) { // FABS
      EmitX87LoadSt(E, 0u, 0u);
      EmitFabsD(E, 0u, 0u);
      EmitX87StoreSt(E, 0u, 0u);
    } else if (Mb == 0xE4u) { // FTST
      EmitX87LoadSt(E, 0u, 0u);
      EmitX87CompareToSw(E, 0u, 0u, CSM_TRUE);
    } else if (Mb >= 0xE8u && Mb <= 0xEEu) {
      static const CSM_U64 kFpuConst[7] = {
        0x3FF0000000000000ULL, // FLD1
        0x400A934F0979A371ULL, // FLDL2T
        0x3FF71547652B82FEULL, // FLDL2E
        0x400921FB54442D18ULL, // FLDPI
        0x3FD34413509F79FFULL, // FLDLG2
        0x3FE62E42FEFA39EFULL, // FLDLN2
        0x0000000000000000ULL  // FLDZ
      };
      CSM_U64 Bits = kFpuConst[Mb - 0xE8u];
      if (Bits == 0ULL) {
        EmitFmovFpFromGpr(E, CSM_TRUE, 0u, A64_XZR);
      } else {
        EmitMovImm64(E, A64_X0, Bits);
        EmitFmovFpFromGpr(E, CSM_TRUE, 0u, A64_X0);
      }
      EmitX87Push(E, 0u);
    } else if (Mb == 0xF6u || Mb == 0xF7u) { // FDECSTP / FINCSTP
      EmitLdrH(E, A64_X2, A64_X19, (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuSw));
      EmitUbfx(E, CSM_FALSE, A64_X3, A64_X2, 11u, 3u);
      if (Mb == 0xF6u) EmitSubImm12(E, CSM_FALSE, CSM_FALSE, A64_X3, A64_X3, 1u, CSM_FALSE);
      else             EmitAddImm12(E, CSM_FALSE, CSM_FALSE, A64_X3, A64_X3, 1u, CSM_FALSE);
      EmitLogicImmRaw(E, CSM_FALSE, 0u, 0u, 0u, 2u, A64_X3, A64_X3);
      EmitBfi(E, CSM_FALSE, A64_X2, A64_X3, 11u, 3u);
      EmitBfi(E, CSM_FALSE, A64_X2, A64_XZR, 9u, 1u); // C1 = 0
      EmitStrH(E, A64_X2, A64_X19, (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuSw));
    } else { // 0xFA: FSQRT
      EmitX87LoadSt(E, 0u, 0u);
      EmitFsqrtD(E, 0u, 0u);
      EmitX87StoreSt(E, 0u, 0u);
    }
    *InsnLenOut = Pos;
    return JIT_INSN_CONT;
  }

  if (Op == 0xDAu) { // FUCOMPP (DA E9)
    EmitX87LoadSt(E, 0u, 0u);
    EmitX87LoadSt(E, 1u, 1u);
    EmitX87CompareToSw(E, 0u, 1u, CSM_FALSE);
    EmitX87Pop(E, 2u);
    *InsnLenOut = Pos;
    return JIT_INSN_CONT;
  }

  if (Op == 0xDBu) { // FUCOMI / FCOMI
    EmitX87LoadSt(E, 0u, 0u);
    EmitX87LoadSt(E, 1u, Rm);
    EmitX87CompareToFlags(E, 0u, 1u);
    *InsnLenOut = Pos;
    return JIT_INSN_CONT;
  }

  if (Op == 0xDDu) {
    if (Reg == 0u) { // FFREE ST(i)
      EmitLdrH(E, A64_X2, A64_X19, (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuSw));
      EmitUbfx(E, CSM_FALSE, A64_X3, A64_X2, 11u, 3u);
      if (Rm != 0u) {
        EmitAddImm12(E, CSM_FALSE, CSM_FALSE, A64_X3, A64_X3, Rm, CSM_FALSE);
        EmitLogicImmRaw(E, CSM_FALSE, 0u, 0u, 0u, 2u, A64_X3, A64_X3);
      }
      EmitX87TagMark(E, A64_X3, CSM_TRUE);
    } else if (Reg == 1u) { // FXCH ST(i) alias
      EmitX87LoadSt(E, 0u, 0u);
      EmitX87LoadSt(E, 1u, Rm);
      EmitX87StoreSt(E, 1u, 0u);
      EmitX87StoreSt(E, 0u, Rm);
    } else if (Reg == 2u) { // FST ST(i)
      EmitX87LoadSt(E, 0u, 0u);
      EmitX87StoreSt(E, 0u, Rm);
    } else if (Reg == 3u) { // FSTP ST(i)
      if (Rm != 0u) {
        EmitX87LoadSt(E, 0u, 0u);
        EmitX87StoreSt(E, 0u, Rm);
      }
      EmitX87Pop(E, 1u);
    } else { // Reg 4=FUCOM, 5=FUCOMP
      EmitX87LoadSt(E, 0u, 0u);
      EmitX87LoadSt(E, 1u, Rm);
      EmitX87CompareToSw(E, 0u, 1u, CSM_FALSE);
      if (Reg == 5u) EmitX87Pop(E, 1u);
    }
    *InsnLenOut = Pos;
    return JIT_INSN_CONT;
  }

  // Op == 0xDFu reg
  if (Reg == 0u) { // FFREEP ST(i)
    EmitLdrH(E, A64_X2, A64_X19, (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuSw));
    EmitUbfx(E, CSM_FALSE, A64_X3, A64_X2, 11u, 3u);
    if (Rm != 0u) {
      EmitAddImm12(E, CSM_FALSE, CSM_FALSE, A64_X3, A64_X3, Rm, CSM_FALSE);
      EmitLogicImmRaw(E, CSM_FALSE, 0u, 0u, 0u, 2u, A64_X3, A64_X3);
    }
    EmitX87TagMark(E, A64_X3, CSM_TRUE);
    EmitX87Pop(E, 1u);
  } else if (Mb == 0xE0u) { // FNSTSW AX
    JitBeforeWriteA64Reg(E, A64_X24);
    EmitLdrH(E, A64_X2, A64_X19, (CSM_U32)CSM_OFFSETOF(CSM_CPU_STATE, FpuSw));
    EmitBfi(E, CSM_TRUE, A64_X24, A64_X2, 0u, 16u);
  } else { // Reg 5=FUCOMIP, 6=FCOMIP
    EmitX87LoadSt(E, 0u, 0u);
    EmitX87LoadSt(E, 1u, Rm);
    EmitX87CompareToFlags(E, 0u, 1u);
    EmitX87Pop(E, 1u);
  }
  *InsnLenOut = Pos;
  return JIT_INSN_CONT;
}
