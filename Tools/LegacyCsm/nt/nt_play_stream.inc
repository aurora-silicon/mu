    // Only G9R1's sequential payload has no per-word side effects. Leave
    // command arguments, packet boundaries and all other ports to normal I/O.
    if (Rep == 0xF3u && Step == 4 && AddrSize == 8 && M->NumVcpus == GXP_NCPU &&
        (Op == 0x6Du || Op == 0x6Fu) && (CSM_U16)Cpu->Regs[X86_RDX] == G9_DATA &&
        (Cpu->ModeFlags & CSM_MODE_CS64) && Cpu->Cpl == 0 && Budget - DoneTotal > 1u) {
      if (!CsmCheckIoPerm(M, G9_DATA, 4u)) goto FaultCommit;
      // Only bulk-copy the validated data plane. Acquire before sampling
      // the surface and release before any slow path or fault delivery.
      CsmDevLock(M);
      G9Surface *Surface = &M->G9;
      CSM_BOOL Input = Op == 0x6Du;
      X86_SEG_ID Seg = Input ? X86_SEG_ES : SrcSeg;
      CSM_U64 Offset = Input ? Di : Si;
      CSM_U32 *Index = Input ? &Surface->cursor : &Surface->received;
      CSM_U32 Limit = Input ? Surface->width * Surface->height
                            : Surface->incoming_words;
      CSM_U8 *Host;
      CSM_U64 Phys;
      CSM_U32 MaxElems;
      // G9_OPEN and the upload commands validated the word counts. A cold or protected
      // page takes the ordinary fault-aware path below (including I/O checks).
      if (Surface->planes && *Index < Limit && !(Offset & 3u) &&
          Limit <= (Input ? G9_MAX_W * G9_MAX_H : G9_MAX_TEXELS) &&
          (Seg == X86_SEG_ES || Seg == X86_SEG_DS) &&
          TryFastTlbPage(M, Seg, Offset, Input, 4u, &Host, &Phys, &MaxElems)) {
        CSM_U32 N = Limit - *Index;
        if (N > MaxElems) N = MaxElems;
        if (N > Budget - DoneTotal) N = (CSM_U32)(Budget - DoneTotal);
        if (Input) {
          M->GxpStreamIn += N;
          CsmMoveMem(Host, Surface->pixels + *Index, N * 4u);
          Di = (Di + N * 4u) & AddrMask;
        } else {
          M->GxpStreamOut += N;
          CsmMoveMem(Surface->planes->upload + *Index, Host, N * 4u);
          Si = (Si + N * 4u) & AddrMask;
        }
        *Index += N;
        DoneTotal += N;
        if (Input && *Index == Limit && Surface->width == 320 && Surface->height == 240) {
          extern void GxpFrameRead(unsigned);
          GxpFrameRead(1);
        }
        Count -= N;
        CsmDevUnlock(M);
        continue;
      }
      CsmDevUnlock(M);
    }
