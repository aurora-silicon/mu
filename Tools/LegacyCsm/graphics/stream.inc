    // Only G9R1's sequential payload has no per-word side effects. Leave
    // command arguments, packet boundaries and all other ports to normal I/O.
    if (Rep == 0xF3u && Step == 4 && AddrSize == 4 && M->NumVcpus == 1u &&
        (Op == 0x6Du || Op == 0x6Fu) && (CSM_U16)Cpu->Regs[X86_RDX] == G9_DATA &&
        !(Cpu->ModeFlags & CSM_MODE_CS64) && Budget - DoneTotal > 1u) {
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
      if (!CsmCheckIoPerm(M, G9_DATA, 4u)) goto FaultCommit;
      if (Surface->planes && *Index < Limit && !(Offset & 3u) &&
          Limit <= (Input ? G9_MAX_W * G9_MAX_H : G9_MAX_TEXELS) &&
          Cpu->Seg[Seg].Base == 0 && Cpu->Seg[Seg].Limit == 0xFFFFFFFFu &&
          TryFastTlbPage(M, Seg, Offset, Input, 4u, &Host, &Phys, &MaxElems)) {
        CSM_U32 N = Limit - *Index;
        if (N > MaxElems) N = MaxElems;
        if (N > Budget - DoneTotal) N = (CSM_U32)(Budget - DoneTotal);
        if (Input) {
          CsmMoveMem(Host, Surface->pixels + *Index, N * 4u);
          Di = (Di + N * 4u) & AddrMask;
        } else {
          CsmMoveMem(Surface->planes->upload + *Index, Host, N * 4u);
          Si = (Si + N * 4u) & AddrMask;
        }
        *Index += N;
        DoneTotal += N;
        Count -= N;
        continue;
      }
    }
