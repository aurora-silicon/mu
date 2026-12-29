// GlassXP NT5 HALMPS x86 MP Specification 1.4 tables & CPUID topology v1
//
// Inlined into AuroraCsmBios.c by firmware/nt_topology.py.
// Publishes the Intel MPS 1.4 Floating Pointer Structure ("_MP_") at
// M->BiosRom + 0xC000 (GPA 0x000FC000) and MP Configuration Table ("PCMP") at
// M->BiosRom + 0xC010 (GPA 0x000FC010), strictly inside the read-only Legacy
// BIOS ROM region (0xF0000..0xFFFFF, E820 Reserved) and disjoint from G9SM
// (0xFD000), G9TP (0xFD040), G9WB (0xFD070), GXP1 (0xFD080), APM (0xFD100),
// and gAuroraCsmBiosRom (0xFE000..0xFFFFF).
//
// Also exports GxpApplyCpuidTopology() for AuroraCsmCpu.c's CPUID handler so
// Leaves 0x1, 0x4, and 0xB present at most 2 physical packages, power-of-2
// addressable cores per package (up to 16 on i386, 32 on AMD64),
// 1 thread per core, and unique contiguous APIC IDs matching LAPIC state.

#ifndef GXP_TOPOLOGY_CPUS
#error GXP_TOPOLOGY_CPUS must be defined before nt_topology.inc
#endif

#define GXP_MP_FP_OFFSET       0xC000u  /* GPA 0x000FC000, 16 B, 16-byte aligned */
#define GXP_MP_FP_LEN          16u
#define GXP_MP_CFG_OFFSET      0xC010u  /* GPA 0x000FC010, 16-byte aligned */
#define GXP_MP_CFG_MAX_LEN     0x0FF0u  /* 4080 B -> 0xC010..0xCFFF */
#define GXP_MP_BUS_PCI         0u
#define GXP_MP_BUS_ISA         1u
#define GXP_MP_LAPIC_VER       0x14u    /* Integrated Local APIC (matches LAPIC VER 0x00050014) */
#define GXP_MP_IOAPIC_VER      0x11u    /* 82093AA I/O APIC (matches IOAPIC VER 0x00170011) */
#define GXP_MP_PCI_IRQ_FLAGS   0x000Fu  /* Active-Low (11b) | Level-Triggered (11b) */
#define GXP_MP_ISA_IRQ_FLAGS   0x0000u  /* Conforms to ISA bus (Active-High, Edge-Triggered) */

#if GXP_TOPOLOGY_CPUS < 2u || GXP_TOPOLOGY_CPUS > 64u
#error GXP_TOPOLOGY_CPUS must be within 2..64
#endif
#if (GXP_MP_FP_OFFSET & 15u) != 0u || (GXP_MP_CFG_OFFSET & 15u) != 0u
#error MPS table offsets must be 16-byte aligned
#endif
#if GXP_MP_FP_OFFSET + GXP_MP_FP_LEN > GXP_MP_CFG_OFFSET || \
    GXP_MP_CFG_OFFSET + GXP_MP_CFG_MAX_LEN > CSM_BIOS_POWER_OFFSET
#error MPS table region overlaps adjacent BIOS ROM records
#endif

_Static_assert (GXP_TOPOLOGY_CPUS == CSM_MAX_VCPUS, "topology and worker capacity disagree");
_Static_assert ((GXP_MP_FP_OFFSET & 15u) == 0u && (GXP_MP_CFG_OFFSET & 15u) == 0u,
                "MPS table offsets must be 16-byte aligned");
_Static_assert (GXP_MP_FP_OFFSET + GXP_MP_FP_LEN <= GXP_MP_CFG_OFFSET &&
                GXP_MP_CFG_OFFSET + GXP_MP_CFG_MAX_LEN <= CSM_BIOS_POWER_OFFSET,
                "MPS table slot overlaps adjacent BIOS ROM structures");

static CSM_U8
GxpMpChecksum(const CSM_U8 *Data, CSM_SIZE Len)
{
  CSM_U8 Sum = 0u;
  for (CSM_SIZE i = 0u; i < Len; i++) {
    Sum = (CSM_U8)(Sum + Data[i]);
  }
  return (CSM_U8)(0u - Sum);
}

static void
GxpTopologyLayout(CSM_U32 Count, CSM_U32 *PkgShiftOut, CSM_U32 *AddrIdsOut, CSM_U32 *PkgCountOut)
{
  CSM_U32 PkgShift;
  CSM_U32 AddrIds;
  CSM_U32 PkgCount;

  if (Count <= 2u) {
    PkgShift = 1u;
    AddrIds  = 2u;
    PkgCount = 1u;
  } else if (Count <= 4u) {
    PkgShift = 2u;
    AddrIds  = 4u;
    PkgCount = 1u;
  } else if (Count <= 8u) {
    PkgShift = 3u;
    AddrIds  = 8u;
    PkgCount = 1u;
  } else if (Count <= 16u) {
    PkgShift = 4u;
    AddrIds  = 16u;
    PkgCount = 1u;
  } else if (Count <= 32u) {
    /* 17..32 CPUs: 2 packages x up to 16 addressable cores/package (avoids 1u << 32 wrap). */
    PkgShift = 4u;
    AddrIds  = 16u;
    PkgCount = 2u;
  } else {
    PkgShift = 5u;
    AddrIds  = 32u;
    PkgCount = 2u;
  }

  *PkgShiftOut = PkgShift;
  *AddrIdsOut  = AddrIds;
  *PkgCountOut = PkgCount;
}

void GxpApplyCpuidTopology(CSM_MACHINE *M, CSM_U32 Leaf, CSM_U32 SubLeaf,
                           CSM_U32 *Eax, CSM_U32 *Ebx, CSM_U32 *Ecx, CSM_U32 *Edx);

void
GxpApplyCpuidTopology(CSM_MACHINE *M, CSM_U32 Leaf, CSM_U32 SubLeaf,
                      CSM_U32 *Eax, CSM_U32 *Ebx, CSM_U32 *Ecx, CSM_U32 *Edx)
{
  if (!M || !Eax || !Ebx || !Ecx || !Edx) {
    return;
  }

  CSM_U32 N = M->NumVcpus;
  if (N < 2u) {
    return;
  }
  if (N > GXP_TOPOLOGY_CPUS) {
    N = GXP_TOPOLOGY_CPUS;
  }

  CSM_U32 PkgShift = 0u;
  CSM_U32 AddrIds  = 0u;
  CSM_U32 PkgCount = 0u;
  GxpTopologyLayout(N, &PkgShift, &AddrIds, &PkgCount);

  if (Leaf == 0x00000001u) {
    CSM_U32 ApicId = (CsmCurLapic(M)->Id >> 24) & 0xFFu;
    *Ebx = (ApicId << 24) | ((AddrIds & 0xFFu) << 16) | (*Ebx & 0x0000FFFFu);
    *Edx |= (1u << 28);  /* HTT: enables OS package/core decoding via EBX[23:16] */
    return;
  }

  if (Leaf == 0x00000004u) {
    if ((*Eax & 0x1Fu) == 0u) {
      return;
    }
    CSM_U32 CoreBits = ((AddrIds - 1u) & 0x3Fu) << 26;
    if (SubLeaf == 3u) {
      /* Shared L3 across all addressable cores in the package */
      *Eax = (*Eax & 0x00003FFFu) | CoreBits | (((AddrIds - 1u) & 0xFFFu) << 14);
    } else {
      /* Private L1D, L1I, L2 (1 logical processor per core) */
      *Eax = (*Eax & 0x00003FFFu) | CoreBits;
    }
    return;
  }

  if (Leaf == 0x0000000Bu) {
    CSM_U32 ApicId = (CsmCurLapic(M)->Id >> 24) & 0xFFu;
    CSM_U32 PkgId  = ApicId >> PkgShift;
    CSM_U32 PkgPop = 0u;
    for (CSM_U32 i = 0u; i < N; i++) {
      CSM_LAPIC_STATE *L = CsmVcpuLapic(M, i);
      if (L && ((((L->Id >> 24) & 0xFFu) >> PkgShift) == PkgId)) {
        PkgPop++;
      }
    }
    if (PkgPop == 0u) {
      PkgPop = 1u;
    }

    if (SubLeaf == 0u) {
      *Eax = 0u;              /* SMT shift = 0 (1 thread per core) */
      *Ebx = 1u;
      *Ecx = (1u << 8) | 0u;  /* Level type 1 = SMT, level 0 */
      *Edx = ApicId;
    } else if (SubLeaf == 1u) {
      *Eax = PkgShift;        /* Core/package shift: ApicId >> PkgShift = Package ID */
      *Ebx = PkgPop;
      *Ecx = (2u << 8) | 1u;  /* Level type 2 = Core, level 1 */
      *Edx = ApicId;
    } else {
      *Eax = 0u;
      *Ebx = 0u;
      *Ecx = SubLeaf & 0xFFu; /* Level type 0 = Invalid terminator */
      *Edx = ApicId;
    }
  }
}

static CSM_BOOL
GxpBuildMpTables(CSM_MACHINE *M)
{
  if (!M || !M->BiosRom) {
    return CSM_FALSE;
  }

  CsmZeroMem(M->BiosRom + GXP_MP_FP_OFFSET, GXP_MP_FP_LEN + GXP_MP_CFG_MAX_LEN);

  CSM_U32 N = M->NumVcpus;
  if (N < 2u) {
    /* Uniprocessor boot: publish no MPS table and leave region zeroed. */
    return CSM_TRUE;
  }
  if (N > GXP_TOPOLOGY_CPUS) {
    return CSM_FALSE;
  }

  CSM_U32 PkgShift = 0u;
  CSM_U32 AddrIds  = 0u;
  CSM_U32 PkgCount = 0u;
  GxpTopologyLayout(N, &PkgShift, &AddrIds, &PkgCount);

  /* Validate all vCPU APIC IDs before writing any table bytes. */
  CSM_U8  ApicIds[GXP_TOPOLOGY_CPUS];
  CSM_U64 SeenApic[4] = { 0ULL, 0ULL, 0ULL, 0ULL };
  for (CSM_U32 i = 0u; i < N; i++) {
    if (i > 0u && !CsmGetApVcpu(M, i)) {
      goto Fail;
    }
    CSM_LAPIC_STATE *Lapic = CsmVcpuLapic(M, i);
    if (!Lapic) {
      goto Fail;
    }
    CSM_U8 Id = (CSM_U8)((Lapic->Id >> 24) & 0xFFu);
    if (Id == 0xFFu || ((CSM_U32)Id >> PkgShift) >= PkgCount) {
      goto Fail;
    }
    CSM_U64 Bit = 1ULL << (Id & 63u);
    if ((SeenApic[Id >> 6] & Bit) != 0ULL) {
      goto Fail;  /* Duplicate Local APIC ID */
    }
    SeenApic[Id >> 6] |= Bit;
    ApicIds[i] = Id;
  }

  /* Collect live PCI bus 0 interrupt assignments from CsmDevicesInit state. */
  CSM_U32 PciCount = M->Pci.DevCount;
  if (PciCount > CSM_PCI_MAX_DEVS) {
    goto Fail;
  }

  CSM_U8  PciSrcIrq[CSM_PCI_MAX_DEVS];
  CSM_U8  PciDstPin[CSM_PCI_MAX_DEVS];
  CSM_U32 PciEntryCount = 0u;
  CSM_U32 PciPinMask    = 0u;
  const CSM_U32 kReservedIsaMask =
      (1u << 1) | (1u << 4) | (1u << 8) | (1u << 12) | (1u << 14) | (1u << 15);

  for (CSM_U32 i = 0u; i < PciCount; i++) {
    const CSM_PCI_DEV *D = &M->Pci.Devs[i];
    if (!D->Present) {
      continue;
    }
    CSM_U8 Pin = D->Cfg[0x3Du];
    if (Pin == 0u) {
      continue;
    }
    if (Pin > 4u) {
      goto Fail;
    }
    CSM_U8 Irq = D->Cfg[0x3Cu];
    if (Irq == 0u || Irq == 2u || Irq >= 24u || (kReservedIsaMask & (1u << Irq)) != 0u) {
      goto Fail;
    }
    CSM_U8 Dev    = (CSM_U8)((D->DevFn >> 3) & 0x1Fu);
    CSM_U8 SrcIrq = (CSM_U8)((Dev << 2) | (Pin - 1u));
    CSM_BOOL Dup  = CSM_FALSE;
    for (CSM_U32 j = 0u; j < PciEntryCount; j++) {
      if (PciSrcIrq[j] == SrcIrq) {
        if (PciDstPin[j] != Irq) {
          goto Fail;  /* Conflicting PCI (Dev, Pin) IRQ routing */
        }
        Dup = CSM_TRUE;
        break;
      }
    }
    if (!Dup) {
      PciSrcIrq[PciEntryCount] = SrcIrq;
      PciDstPin[PciEntryCount] = Irq;
      PciEntryCount++;
    }
    PciPinMask |= (1u << Irq);
  }

  /* Derive CPUID Leaf 1 signature/features consistent with live guest CPUID. */
  CSM_U32 CpuSig = 0u, CpuEbx = 0u, CpuEcx = 0u, CpuFeat = 0u;
  CsmCpuid(M, 1u, 0u, &CpuSig, &CpuEbx, &CpuEcx, &CpuFeat);
  GxpApplyCpuidTopology(M, 1u, 0u, &CpuSig, &CpuEbx, &CpuEcx, &CpuFeat);

  CSM_U8 *Cfg = M->BiosRom + GXP_MP_CFG_OFFSET;
  CSM_U32 Pos = 44u;
  CSM_U16 Entries = 0u;

  /* --- Type 0: Processor Entries (20 bytes each) --- */
  for (CSM_U32 i = 0u; i < N; i++) {
    if (Pos + 20u > GXP_MP_CFG_MAX_LEN) {
      goto Fail;
    }
    CSM_U8 *E = Cfg + Pos;
    E[0] = 0u;                              /* Entry Type: Processor */
    E[1] = ApicIds[i];                      /* Unique Local APIC ID */
    E[2] = GXP_MP_LAPIC_VER;                /* Local APIC Version 0x14 */
    E[3] = (i == 0u) ? 0x03u : 0x01u;       /* EN | (BP on CPU 0) */
    CsmWriteLe32(E + 4, CpuSig);            /* CPU Signature */
    CsmWriteLe32(E + 8, CpuFeat);           /* Feature Flags */
    Pos += 20u;
    Entries++;
  }

  /* --- Type 1: Bus Entries (8 bytes each; PCI = Bus 0, ISA = Bus 1) --- */
  if (Pos + 16u > GXP_MP_CFG_MAX_LEN) {
    goto Fail;
  }
  {
    CSM_U8 *B0 = Cfg + Pos;
    B0[0] = 1u;                             /* Entry Type: Bus */
    B0[1] = GXP_MP_BUS_PCI;                 /* Bus ID 0 = PCI bus 0 */
    CsmCopyMem(B0 + 2, "PCI   ", 6u);
    Pos += 8u;
    Entries++;

    CSM_U8 *B1 = Cfg + Pos;
    B1[0] = 1u;                             /* Entry Type: Bus */
    B1[1] = GXP_MP_BUS_ISA;                 /* Bus ID 1 = ISA */
    CsmCopyMem(B1 + 2, "ISA   ", 6u);
    Pos += 8u;
    Entries++;
  }

  /* --- Type 2: I/O APIC Entry (8 bytes; matches M->IoApic.Id & 0xFEC00000) --- */
  CSM_U8 IoApicId = (CSM_U8)((M->IoApic.Id >> 24) & 0xFFu);
  if (IoApicId == 0xFFu) {
    goto Fail;
  }
  if (Pos + 8u > GXP_MP_CFG_MAX_LEN) {
    goto Fail;
  }
  {
    CSM_U8 *Io = Cfg + Pos;
    Io[0] = 2u;                             /* Entry Type: I/O APIC */
    Io[1] = IoApicId;                       /* Matches live IOAPIC ID reg */
    Io[2] = GXP_MP_IOAPIC_VER;              /* Version 0x11 (24 pins) */
    Io[3] = 0x01u;                          /* Flags: EN */
    CsmWriteLe32(Io + 4, (CSM_U32)CSM_GPA_IOAPIC_BASE);
    Pos += 8u;
    Entries++;
  }

  /* --- Type 3: I/O Interrupt Assignment Entries (8 bytes each) --- */
  /* 3a. 8259A PIC ExtINT routed to IOAPIC INTIN 0 (Virtual Wire compatibility) */
  if (Pos + 8u > GXP_MP_CFG_MAX_LEN) {
    goto Fail;
  }
  {
    CSM_U8 *Ir = Cfg + Pos;
    Ir[0] = 3u;                             /* Entry Type: I/O Interrupt */
    Ir[1] = 3u;                             /* Interrupt Type: ExtINT */
    CsmWriteLe16(Ir + 2, GXP_MP_ISA_IRQ_FLAGS);
    Ir[4] = GXP_MP_BUS_ISA;
    Ir[5] = 0u;
    Ir[6] = IoApicId;
    Ir[7] = 0u;                             /* IOAPIC INTIN 0 */
    Pos += 8u;
    Entries++;
  }

  /* 3b. PCI Bus 0 device interrupt pins (explicit Active-Low, Level-Triggered) */
  for (CSM_U32 i = 0u; i < PciEntryCount; i++) {
    if (Pos + 8u > GXP_MP_CFG_MAX_LEN) {
      goto Fail;
    }
    CSM_U8 *Ir = Cfg + Pos;
    Ir[0] = 3u;                             /* Entry Type: I/O Interrupt */
    Ir[1] = 0u;                             /* Interrupt Type: INT */
    CsmWriteLe16(Ir + 2, GXP_MP_PCI_IRQ_FLAGS);
    Ir[4] = GXP_MP_BUS_PCI;
    Ir[5] = PciSrcIrq[i];                   /* (Dev << 2) | (Pin - 1) */
    Ir[6] = IoApicId;
    Ir[7] = PciDstPin[i];                   /* Exact GSI driven by device */
    Pos += 8u;
    Entries++;
  }

  /* 3c. ISA IRQs 0..15 (IRQ 0 -> INTIN 2; skip cascade IRQ 2 and PCI-owned pins) */
  for (CSM_U8 Irq = 0u; Irq < 16u; Irq++) {
    if (Irq == 2u) {
      continue;
    }
    if ((PciPinMask & (1u << Irq)) != 0u) {
      continue;
    }
    if (Pos + 8u > GXP_MP_CFG_MAX_LEN) {
      goto Fail;
    }
    CSM_U8 *Ir = Cfg + Pos;
    Ir[0] = 3u;                             /* Entry Type: I/O Interrupt */
    Ir[1] = 0u;                             /* Interrupt Type: INT */
    CsmWriteLe16(Ir + 2, GXP_MP_ISA_IRQ_FLAGS);
    Ir[4] = GXP_MP_BUS_ISA;
    Ir[5] = Irq;
    Ir[6] = IoApicId;
    Ir[7] = (Irq == 0u) ? 2u : Irq;         /* PIT IRQ 0 -> INTIN 2; others identity */
    Pos += 8u;
    Entries++;
  }

  /* --- Type 4: Local Interrupt Assignment Entries (8 bytes each) --- */
  if (Pos + 16u > GXP_MP_CFG_MAX_LEN) {
    goto Fail;
  }
  {
    /* LINTIN0: 8259A PIC ExtINT (Virtual Wire Mode, all LAPICs) */
    CSM_U8 *L0 = Cfg + Pos;
    L0[0] = 4u;                             /* Entry Type: Local Interrupt */
    L0[1] = 3u;                             /* Interrupt Type: ExtINT */
    CsmWriteLe16(L0 + 2, GXP_MP_ISA_IRQ_FLAGS);
    L0[4] = GXP_MP_BUS_ISA;
    L0[5] = 0u;
    L0[6] = 0xFFu;                          /* Destination LAPIC ID: All */
    L0[7] = 0u;                             /* LINTIN0 */
    Pos += 8u;
    Entries++;

    /* LINTIN1: NMI (all LAPICs) */
    CSM_U8 *L1 = Cfg + Pos;
    L1[0] = 4u;                             /* Entry Type: Local Interrupt */
    L1[1] = 1u;                             /* Interrupt Type: NMI */
    CsmWriteLe16(L1 + 2, GXP_MP_ISA_IRQ_FLAGS);
    L1[4] = GXP_MP_BUS_ISA;
    L1[5] = 0u;
    L1[6] = 0xFFu;                          /* Destination LAPIC ID: All */
    L1[7] = 1u;                             /* LINTIN1 */
    Pos += 8u;
    Entries++;
  }

  /* --- MP Configuration Table Header (44 bytes at GPA 0x000FC010) --- */
  CsmCopyMem(Cfg + 0, "PCMP", 4u);
  CsmWriteLe16(Cfg + 4, (CSM_U16)Pos);      /* Base Table Length */
  Cfg[6] = 4u;                              /* Spec Rev 1.4 */
  Cfg[7] = 0u;                              /* Checksum (filled below) */
  CsmCopyMem(Cfg + 8,  "AURORA  ", 8u);     /* OEM ID */
  CsmCopyMem(Cfg + 16, "AURORACSM   ", 12u);/* Product ID */
  CsmWriteLe32(Cfg + 28, 0u);               /* OEM Table Pointer */
  CsmWriteLe16(Cfg + 32, 0u);               /* OEM Table Size */
  CsmWriteLe16(Cfg + 34, Entries);          /* Entry Count */
  CsmWriteLe32(Cfg + 36, (CSM_U32)CSM_GPA_LAPIC_BASE);
  CsmWriteLe16(Cfg + 40, 0u);               /* Extended Table Length */
  Cfg[42] = 0u;                             /* Extended Table Checksum */
  Cfg[43] = 0u;                             /* Reserved */
  Cfg[7]  = GxpMpChecksum(Cfg, Pos);

  /* --- MP Floating Pointer Structure (16 bytes at GPA 0x000FC000) --- */
  /* Publish "_MP_" last after PCMP header and checksum are complete. */
  CSM_U8 *Fp = M->BiosRom + GXP_MP_FP_OFFSET;
  CsmWriteLe32(Fp + 4, (CSM_U32)(CSM_GPA_BIOS_BASE + GXP_MP_CFG_OFFSET));
  Fp[8]  = 1u;                              /* Length = 1 paragraph (16 B) */
  Fp[9]  = 4u;                              /* Spec Rev 1.4 */
  Fp[10] = 0u;                              /* Checksum (filled below) */
  Fp[11] = 0u;                              /* Feature 1: MP config table present */
  Fp[12] = 0u;                              /* Feature 2: IMCRP=0 (Virtual Wire Mode) */
  Fp[13] = 0u;                              /* Reserved */
  Fp[14] = 0u;                              /* Reserved */
  Fp[15] = 0u;                              /* Reserved */
  CsmCopyMem(Fp + 0, "_MP_", 4u);
  Fp[10] = GxpMpChecksum(Fp, GXP_MP_FP_LEN);

  CsmLogMsg(M, "[BIOS] MPS 1.4 published at 0x%08x (PCMP 0x%08x len=%u entries=%u cpus=%u pkgs=%u addr_ids=%u pci_irqs=%u)\n",
            (CSM_U32)(CSM_GPA_BIOS_BASE + GXP_MP_FP_OFFSET),
            (CSM_U32)(CSM_GPA_BIOS_BASE + GXP_MP_CFG_OFFSET),
            Pos, (CSM_U32)Entries, N, PkgCount, AddrIds, PciEntryCount);
  return CSM_TRUE;

Fail:
  CsmZeroMem(M->BiosRom + GXP_MP_FP_OFFSET, GXP_MP_FP_LEN + GXP_MP_CFG_MAX_LEN);
  CsmLogMsg(M, "[BIOS] ERROR: MPS 1.4 topology build failed closed (cpus=%u)\n", N);
  return CSM_FALSE;
}
