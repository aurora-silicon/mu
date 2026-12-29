static CSM_BOOL AtomicResolveRam(CSM_MACHINE *M, X86_SEG_ID Seg, CSM_U64 Offset, CSM_U32 Size,
                                 CSM_U8 **HostOut, CSM_U64 *PhysOut, CSM_BOOL *FaultedOut) {
  // GlassXP NT5 HALMPS SMP FS:/GS: segment-safe atomic RMW resolution v1
  *HostOut    = NULL;
  *PhysOut    = 0ULL;
  *FaultedOut = CSM_FALSE;
  if (!M || M->NumVcpus <= 1u || !M->Ram || Size == 0u || (Size & (Size - 1u)) != 0u) {
    return CSM_FALSE;
  }
  CSM_CPU_STATE *Cpu = CsmCurCpu(M);
  if (Cpu->ModeFlags & CSM_MODE_VM) {
    return CSM_FALSE;
  }
  CSM_U64 Lin;
  if (Cpu->ModeFlags & CSM_MODE_CS64) {
    CSM_U64 Base = (Seg == X86_SEG_FS || Seg == X86_SEG_GS) ? Cpu->Seg[Seg].Base : 0ULL;
    Lin = Base + Offset;
    if ((CSM_U64)((CSM_S64)(Lin << 16) >> 16) != Lin) {
      return CSM_FALSE;
    }
  } else if (Cpu->ModeFlags & CSM_MODE_PE) {
    const CSM_SEG *S = &Cpu->Seg[Seg];
    CSM_U64 Off32 = Offset & 0xFFFFFFFFULL;
    // Require present, expand-up, writable data segment within limit (supports flat DS/SS and NT5 FS: KPCR)
    if ((S->Attr & (X86_SEG_ATTR_P | X86_SEG_ATTR_S)) != (X86_SEG_ATTR_P | X86_SEG_ATTR_S) ||
        (S->Attr & 0x0Eu) != 0x02u) {
      return CSM_FALSE;
    }
    if (Off32 > (CSM_U64)S->Limit || (CSM_U64)(Size - 1u) > ((CSM_U64)S->Limit - Off32)) {
      return CSM_FALSE;
    }
    Lin = (S->Base + Off32) & 0xFFFFFFFFULL;
  } else {
    CSM_U64 Mask = Cpu->A20Enabled ? 0xFFFFFFFFULL : 0xFFFFFULL;
    Lin = (Cpu->Seg[Seg].Base + (Offset & 0xFFFFULL)) & Mask;
  }
  if ((Lin & (CSM_U64)(Size - 1u)) != 0ULL || ((Lin & 0xFFFULL) + (CSM_U64)Size) > 4096ULL) {
    return CSM_FALSE;
  }
