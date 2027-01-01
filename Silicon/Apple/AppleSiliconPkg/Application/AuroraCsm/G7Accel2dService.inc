/* SPDX-License-Identifier: MIT
 * BSP-only service loop and safe guest-page transfer bridge for Glass7
 * 2D/Quad/Blur8 GPU offload (shared by host Metal bench and J516c UEFI).
 *
 * Invariants:
 * - Strictly BSP-only (CsmGetVcpuId() == 0).
 * - Uses non-blocking trylock on CsmDevLock so recursive invocations from
 *   CsmDevLock's BspService spin-wait NEVER deadlock or recurse.
 * - Releases CsmDevLock BEFORE any GPU execution or guest RAM copy.
 * - Emits ARM64 dsb ish before reading guest pages and after writing back to
 *   guest RAM / VRAM before releasing DoneSeq and Status.
 * - Places the 64 KiB descriptor snapshot in static .bss (zero UEFI stack risk).
 */
#ifndef G7_2D_NO_FLOAT
#define G7_2D_NO_FLOAT 1
#endif
#include "accel2d_abi.h"

typedef int (*G7_ACCEL2D_GUEST_COPY_FN)(
  void            *Ctx,
  uint32_t        Seg,
  uint32_t        VramOrByteOff,
  const uint32_t  *Pfns,
  uint32_t        PfnCount,
  uint32_t        Width,
  uint32_t        Height,
  uint32_t        Pitch,
  void            *GpuCpuBuf,
  uint32_t        ToGpu
  );

#ifdef G7_HOST_ACCEL2D
extern uint32_t g7_metal_2d_init (void *GuestCtx, G7_ACCEL2D_GUEST_COPY_FN CopyFn);
extern uint32_t g7_metal_2d_submit_batch (const void *DescPage, uint32_t DescBytes);
extern uint32_t g7_metal_2d_sync (uint32_t SyncOp, uint32_t SyncArg,
                                  const void *DescPage, uint32_t DescBytes);
extern uint32_t g7_metal_2d_is_faulted (void);
#else
extern uint32_t g7_agx_2d_open (void *GuestCtx, G7_ACCEL2D_GUEST_COPY_FN CopyFn);
extern uint32_t g7_agx_2d_submit_batch (const void *DescPage, uint32_t DescBytes);
extern uint32_t g7_agx_2d_sync (uint32_t SyncOp, uint32_t SyncArg,
                                const void *DescPage, uint32_t DescBytes);
extern uint32_t g7_agx_2d_is_faulted (void);
extern void g7_agx_2d_get_telemetry (uint32_t *Batches, uint32_t *Ops,
                                     uint32_t *Blt, uint32_t *Quad, uint32_t *Blur,
                                     uint32_t *SyncOps, uint32_t *Faults,
                                     uint64_t *GpuUs, uint32_t *VerifiedPages);
#endif

static CSM_U8  gG7Accel2dDescSnap[G7_2D_DESC_PAGE_BYTES];

static inline void
G7Accel2dMemBarrier (
  void
  )
{
#if defined(__aarch64__) || defined(_M_ARM64)
  __asm__ volatile ("dsb ish" ::: "memory");
#else
  __atomic_thread_fence (__ATOMIC_SEQ_CST);
#endif
}

static inline CSM_U8 *
G7Accel2dSrvRamPage (
  const CSM_MACHINE  *M,
  CSM_U64            PhysPage
  )
{
  if (!M || !M->Ram || PhysPage == 0ULL || (PhysPage & 0xFFFULL) != 0ULL) {
    return NULL;
  }
  if (PhysPage < CSM_GPA_PCI_HOLE_BASE) {
    CSM_U64  LowLimit = M->FwReserveBase
                        ? M->FwReserveBase
                        : ((M->LowRamSize > CSM_FW_RESERVE_SIZE)
                           ? (M->LowRamSize - CSM_FW_RESERVE_SIZE)
                           : 0ULL);
    if (PhysPage >= LowLimit || (LowLimit - PhysPage) < 4096ULL) {
      return NULL;
    }
  }
  return CsmPhysGetRamPagePtr (M, PhysPage);
}

static CSM_BOOL
G7Accel2dSnapshotDescPage (
  const CSM_MACHINE  *M,
  CSM_U64            DescGpa,
  uint32_t           *TotalBytesOut
  )
{
  CSM_U8       *Base;
  CSM_U32      Pg;
  G7_2D_BATCH  Hdr;

  if (!TotalBytesOut || DescGpa == 0ULL || (DescGpa & 0xFFFULL) != 0ULL) {
    return CSM_FALSE;
  }
  Base = G7Accel2dSrvRamPage (M, DescGpa);
  if (!Base) {
    return CSM_FALSE;
  }
  for (Pg = 1u; Pg < (G7_2D_DESC_PAGE_BYTES / 4096u); ++Pg) {
    CSM_U64  Gpa = DescGpa + (CSM_U64)Pg * 4096ULL;
    if (Gpa < DescGpa || G7Accel2dSrvRamPage (M, Gpa) != Base + (CSM_SIZE)Pg * 4096u) {
      return CSM_FALSE;
    }
  }

  G7Accel2dMemBarrier ();
  CsmCopyMem (&Hdr, Base, sizeof (Hdr));
  if (Hdr.total_bytes < sizeof (G7_2D_BATCH) || Hdr.total_bytes > G7_2D_DESC_PAGE_BYTES) {
    return CSM_FALSE;
  }
  CsmCopyMem (gG7Accel2dDescSnap, Base, (CSM_SIZE)Hdr.total_bytes);
  *TotalBytesOut = Hdr.total_bytes;
  return CSM_TRUE;
}

static int
G7Accel2dGuestCopy (
  void            *Ctx,
  uint32_t        Seg,
  uint32_t        VramOrByteOff,
  const uint32_t  *Pfns,
  uint32_t        PfnCount,
  uint32_t        Width,
  uint32_t        Height,
  uint32_t        Pitch,
  void            *GpuCpuBuf,
  uint32_t        ToGpu
  )
{
  CSM_MACHINE  *M = (CSM_MACHINE *)Ctx;
  uint64_t     TotalBytes;

  if (!M || !GpuCpuBuf || Width == 0u || Height == 0u ||
      Pitch < Width * 4u || (Pitch & 3u) != 0u || Pitch > G7_2D_MAX_PITCH) {
    return -1;
  }
  TotalBytes = (uint64_t)Height * (uint64_t)Pitch;
  if (TotalBytes == 0u || TotalBytes > G7_2D_MAX_SURF_BYTES) {
    return -1;
  }

  if (Seg == G7_2D_SEG_VRAM) {
    if (!M->Vram || TotalBytes > CSM_GPA_LFB_SIZE ||
        (uint64_t)VramOrByteOff > CSM_GPA_LFB_SIZE - TotalBytes) {
      return -1;
    }
    if (ToGpu != 0u) {
      G7Accel2dMemBarrier ();
      CsmCopyMem (GpuCpuBuf, M->Vram + VramOrByteOff, (CSM_SIZE)TotalBytes);
    } else {
      CsmCopyMem (M->Vram + VramOrByteOff, GpuCpuBuf, (CSM_SIZE)TotalBytes);
      G7Accel2dMemBarrier ();
      M->Vga.Dirty = CSM_TRUE;
    }
    return 0;
  }

  if (Seg == G7_2D_SEG_APERTURE) {
    uint64_t  SpanBytes;
    uint32_t  NeedPfns;
    uint32_t  Idx;
    uint64_t  Remaining;
    uint32_t  PageOff;
    CSM_U8    *GpuPtr;

    if (!Pfns || VramOrByteOff >= 4096u || (VramOrByteOff & 3u) != 0u) {
      return -1;
    }
    SpanBytes = (uint64_t)VramOrByteOff + TotalBytes;
    NeedPfns  = (uint32_t)((SpanBytes + 4095u) >> 12);
    if (NeedPfns == 0u || NeedPfns > PfnCount || NeedPfns > G7_2D_MAX_SURF_PFNS) {
      return -1;
    }

    /* Pre-validate every guest PFN before touching guest RAM or GPU pool. */
    for (Idx = 0u; Idx < NeedPfns; ++Idx) {
      if (G7Accel2dSrvRamPage (M, (CSM_U64)Pfns[Idx] << 12) == NULL) {
        return -1;
      }
    }

    if (ToGpu != 0u) {
      G7Accel2dMemBarrier ();
    }

    Remaining = TotalBytes;
    Idx       = 0u;
    PageOff   = VramOrByteOff;
    GpuPtr    = (CSM_U8 *)GpuCpuBuf;

    while (Remaining > 0u) {
      CSM_U8    *Base = G7Accel2dSrvRamPage (M, (CSM_U64)Pfns[Idx] << 12);
      uint64_t  Chunk = 4096u - (uint64_t)PageOff;
      CSM_U8    *RunPtr;
      uint64_t  RunBytes;

      if (!Base) {
        return -1;
      }
      if (Chunk > Remaining) {
        Chunk = Remaining;
      }
      RunPtr   = Base + PageOff;
      RunBytes = Chunk;
      Idx++;
      PageOff  = 0u;

      /* Merge contiguous guest physical pages for faster bulk copy. */
      while (RunBytes < Remaining && Idx < NeedPfns) {
        CSM_U8  *Next = G7Accel2dSrvRamPage (M, (CSM_U64)Pfns[Idx] << 12);
        if (Next != RunPtr + RunBytes) {
          break;
        }
        uint64_t  Add = Remaining - RunBytes;
        if (Add > 4096u) {
          Add = 4096u;
        }
        RunBytes += Add;
        Idx++;
      }

      if (ToGpu != 0u) {
        CsmCopyMem (GpuPtr, RunPtr, (CSM_SIZE)RunBytes);
      } else {
        CsmCopyMem (RunPtr, GpuPtr, (CSM_SIZE)RunBytes);
      }
      GpuPtr    += RunBytes;
      Remaining -= RunBytes;
    }

    if (ToGpu == 0u) {
      G7Accel2dMemBarrier ();
    }
    return 0;
  }

  return -1;
}

static CSM_BOOL
G7Accel2dTryDevLock (
  CSM_MACHINE  *M
  )
{
  CSM_U32  Expected = 0u;

  if (!M || M->NumVcpus <= 1u) {
    return CSM_TRUE;
  }
  if (!__atomic_compare_exchange_n (&M->DevLockOwner, &Expected, 1u, CSM_FALSE,
                                    __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) {
    return CSM_FALSE;
  }
  M->DevLockDepth = 1u;
  return CSM_TRUE;
}

static void
G7Accel2dService (
  CSM_MACHINE  *M
  )
{
  G7_ACCEL2D_STATE  *A;
  CSM_U32           Kind;
  CSM_U32           Seq;
  CSM_U32           SyncOp;
  CSM_U32           SyncArg;
  CSM_U64           DescGpa;
  uint32_t          Err = G7_2D_OK;
  CSM_BOOL          Fatal = CSM_FALSE;

  if (!M || CsmGetVcpuId () != 0u) {
    return;
  }
  A = &M->Vga.G7Accel2d;
  if (__atomic_load_n (&A->Status, __ATOMIC_ACQUIRE) != G7_2D_STATUS_PENDING) {
    return;
  }
#ifndef G7_HOST_ACCEL2D
  if (!G7PresentReady ()) {
    return;
  }
#endif
  if (!G7Accel2dTryDevLock (M)) {
    return;
  }
  if (__atomic_load_n (&A->Status, __ATOMIC_RELAXED) != G7_2D_STATUS_PENDING) {
    CsmDevUnlock (M);
    return;
  }

  Kind    = A->PendingKind;
  Seq     = A->PendingSeq;
  SyncOp  = A->PendingSyncOp;
  SyncArg = A->PendingSyncArg;
  DescGpa = A->PendingDescGpa;
  __atomic_store_n (&A->Status, G7_2D_STATUS_BUSY, __ATOMIC_RELEASE);
  CsmDevUnlock (M);

  if (Kind == 1u) {
    uint32_t     TotalBytes = 0u;
    G7_2D_BATCH  BatchHdr;
    if (!G7Accel2dSnapshotDescPage (M, DescGpa, &TotalBytes)) {
      Err = G7_2D_ERR_GUEST_MEM;
    } else {
      CsmCopyMem (&BatchHdr, gG7Accel2dDescSnap, sizeof (BatchHdr));
      if (BatchHdr.seq != Seq) {
        Err = G7_2D_ERR_BATCH;
      } else {
#ifdef G7_HOST_ACCEL2D
        Err = g7_metal_2d_submit_batch (gG7Accel2dDescSnap, TotalBytes);
#else
        Err = g7_agx_2d_submit_batch (gG7Accel2dDescSnap, TotalBytes);
#endif
      }
    }
  } else if (Kind == 2u) {
    if (SyncOp == G7_2D_SYNC_REGISTER) {
      uint32_t  TotalBytes = 0u;
      if (!G7Accel2dSnapshotDescPage (M, DescGpa, &TotalBytes)) {
        Err = G7_2D_ERR_GUEST_MEM;
      } else {
#ifdef G7_HOST_ACCEL2D
        Err = g7_metal_2d_sync (SyncOp, SyncArg, gG7Accel2dDescSnap, TotalBytes);
#else
        Err = g7_agx_2d_sync (SyncOp, SyncArg, gG7Accel2dDescSnap, TotalBytes);
#endif
      }
    } else {
#ifdef G7_HOST_ACCEL2D
      Err = g7_metal_2d_sync (SyncOp, SyncArg, NULL, 0u);
#else
      Err = g7_agx_2d_sync (SyncOp, SyncArg, NULL, 0u);
#endif
    }
  } else {
    Err = G7_2D_ERR_STATE;
  }

  G7Accel2dMemBarrier ();

  if (Err == G7_2D_ERR_GPU_FAULT || Err == G7_2D_ERR_GPU_TIMEOUT ||
      Err == G7_2D_ERR_GPU_SUBMIT ||
#ifdef G7_HOST_ACCEL2D
      g7_metal_2d_is_faulted () != 0u
#else
      g7_agx_2d_is_faulted () != 0u
#endif
      ) {
    Fatal = CSM_TRUE;
  }

  CsmDevLock (M);
  __atomic_store_n (&A->LastErr, Err, __ATOMIC_RELEASE);
  if (Kind == 1u && Err == G7_2D_OK) {
    __atomic_store_n (&A->DoneSeq, Seq, __ATOMIC_RELEASE);
  }
  if (Fatal || __atomic_load_n (&A->Status, __ATOMIC_RELAXED) != G7_2D_STATUS_BUSY) {
    __atomic_store_n (&A->Status, G7_2D_STATUS_FAULT, __ATOMIC_RELEASE);
  } else {
    __atomic_store_n (&A->Status, G7_2D_STATUS_IDLE, __ATOMIC_RELEASE);
  }
  CsmDevUnlock (M);

#ifndef G7_HOST_ACCEL2D
  if (Fatal) {
    g7_agx_log ("accel2d-fault", Err, Kind, Seq);
    G7PresentAbort ();
  }
#endif
}

#ifdef G7_HOST_ACCEL2D
static void
G7Accel2dHostInit (
  CSM_MACHINE  *M
  )
{
  uint32_t  Rc;

  if (!M) {
    return;
  }
  CsmZeroMem (&M->Vga.G7Accel2d, sizeof (M->Vga.G7Accel2d));
  Rc = g7_metal_2d_init (M, G7Accel2dGuestCopy);
  if (Rc == G7_2D_OK) {
    M->Vga.G7Accel2d.Caps = G7_2D_CAPS_CORE | G7_2D_CAP_BACKEND_METAL;
    __atomic_store_n (&M->Vga.G7Accel2d.Status, G7_2D_STATUS_IDLE, __ATOMIC_RELEASE);
  } else {
    fprintf (stderr, "[G72D] init failed rc=%u (disabled)\n", Rc);
    __atomic_store_n (&M->Vga.G7Accel2d.Status, G7_2D_STATUS_DISABLED, __ATOMIC_RELEASE);
  }
}
#else
static uint32_t
G7Accel2dUefiInit (
  CSM_MACHINE  *M
  )
{
  uint32_t  Rc;

  if (!M) {
    return G7_2D_ERR_ARGUMENT;
  }
  CsmZeroMem (&M->Vga.G7Accel2d, sizeof (M->Vga.G7Accel2d));
  Rc = g7_agx_2d_open (M, G7Accel2dGuestCopy);
  if (Rc == G7_2D_OK) {
    M->Vga.G7Accel2d.Caps = G7_2D_CAPS_CORE | G7_2D_CAP_BACKEND_G15C;
    __atomic_store_n (&M->Vga.G7Accel2d.Status, G7_2D_STATUS_IDLE, __ATOMIC_RELEASE);
  } else {
    __atomic_store_n (&M->Vga.G7Accel2d.Status, G7_2D_STATUS_DISABLED, __ATOMIC_RELEASE);
  }
  return Rc;
}
#endif
