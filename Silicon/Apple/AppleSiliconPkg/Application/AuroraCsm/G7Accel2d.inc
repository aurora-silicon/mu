/* SPDX-License-Identifier: MIT
 * BAR2 +0x610..+0x63C register interface for Glass7 2D/Quad/Blur8 GPU offload.
 *
 * Included from AuroraCsmDevices.c under #ifdef G7_ACCEL2D.
 * Accessed strictly under CsmDevLock(M). Never executes GPU work under lock
 * or on an AP: doorbells snapshot request state, set Status = PENDING, and
 * signal the caller to kick BSP service (or wake BSP from an AP) AFTER
 * CsmDevUnlock(M).
 */
#ifndef G7_2D_NO_FLOAT
#define G7_2D_NO_FLOAT 1
#endif
#include "accel2d_abi.h"

static inline CSM_U8 *
G7Accel2dRamPage (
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
G7Accel2dDescPageValid (
  const CSM_MACHINE  *M,
  CSM_U64            DescGpa
  )
{
  CSM_U8   *Base;
  CSM_U32  Pg;

  if (DescGpa == 0ULL || (DescGpa & 0xFFFULL) != 0ULL) {
    return CSM_FALSE;
  }
  Base = G7Accel2dRamPage (M, DescGpa);
  if (!Base) {
    return CSM_FALSE;
  }
  for (Pg = 1u; Pg < (G7_2D_DESC_PAGE_BYTES / 4096u); ++Pg) {
    CSM_U64  Gpa = DescGpa + (CSM_U64)Pg * 4096ULL;
    CSM_U8   *Ptr;
    if (Gpa < DescGpa) {
      return CSM_FALSE;
    }
    Ptr = G7Accel2dRamPage (M, Gpa);
    if (Ptr != Base + (CSM_SIZE)Pg * 4096u) {
      return CSM_FALSE;
    }
  }
  return CSM_TRUE;
}

static CSM_U32
G7Accel2dRegister (
  CSM_MACHINE  *M,
  CSM_U32      Off,
  CSM_BOOL     Write,
  CSM_U32      Value,
  CSM_BOOL     *KickOut
  )
{
  G7_ACCEL2D_STATE  *A = &M->Vga.G7Accel2d;
  CSM_U32           Status = __atomic_load_n (&A->Status, __ATOMIC_ACQUIRE);

  if (KickOut) {
    *KickOut = CSM_FALSE;
  }
  if (Status == G7_2D_STATUS_DISABLED) {
    return 0u;
  }

  if (!Write) {
    switch (Off) {
      case G7_2D_REG_BASE:
        return G7_2D_ID;
      case G7_2D_REG_CAPS:
        return A->Caps;
      case G7_2D_REG_STATUS:
        return Status;
      case G7_2D_REG_DESC_LO:
        return (Status == G7_2D_STATUS_FAULT) ? 0u : A->DescLo;
      case G7_2D_REG_DESC_HI:
        return (Status == G7_2D_STATUS_FAULT) ? 0u : A->DescHi;
      case G7_2D_REG_SUBMIT_SEQ:
        return A->SubmittedSeq;
      case G7_2D_REG_DONE_SEQ:
        return __atomic_load_n (&A->DoneSeq, __ATOMIC_ACQUIRE);
      case G7_2D_REG_LAST_ERR:
        return __atomic_load_n (&A->LastErr, __ATOMIC_ACQUIRE);
      case G7_2D_REG_SYNC_OP:
        return A->LastSyncOp;
      case G7_2D_REG_SYNC_ARG:
        return A->SyncArg;
      case G7_2D_REG_POOL_MB:
        return G7_2D_POOL_MB;
      case G7_2D_REG_RESERVED:
      default:
        return 0u;
    }
  }

  if (Status == G7_2D_STATUS_FAULT) {
    return 0u;
  }

  if (Status == G7_2D_STATUS_PENDING || Status == G7_2D_STATUS_BUSY) {
    if (Off == G7_2D_REG_SUBMIT_SEQ || Off == G7_2D_REG_SYNC_OP) {
      __atomic_store_n (&A->LastErr, G7_2D_ERR_BUSY, __ATOMIC_RELEASE);
    }
    return 0u;
  }

  switch (Off) {
    case G7_2D_REG_DESC_LO:
      if ((Value & 0xFFFu) != 0u) {
        __atomic_store_n (&A->LastErr, G7_2D_ERR_ARGUMENT, __ATOMIC_RELEASE);
      } else {
        A->DescLo  = Value;
        A->DescGpa = ((CSM_U64)A->DescHi << 32) | (CSM_U64)Value;
      }
      break;

    case G7_2D_REG_DESC_HI:
    {
      CSM_U64  Gpa = ((CSM_U64)Value << 32) | (CSM_U64)A->DescLo;
      if (Gpa == 0ULL || G7Accel2dDescPageValid (M, Gpa)) {
        A->DescHi  = Value;
        A->DescGpa = Gpa;
        __atomic_store_n (&A->LastErr, G7_2D_OK, __ATOMIC_RELEASE);
      } else {
        A->DescLo  = 0u;
        A->DescHi  = 0u;
        A->DescGpa = 0ULL;
        __atomic_store_n (&A->LastErr, G7_2D_ERR_GUEST_MEM, __ATOMIC_RELEASE);
      }
      break;
    }

    case G7_2D_REG_SYNC_ARG:
      A->SyncArg = Value;
      break;

    case G7_2D_REG_SYNC_OP:
      A->LastSyncOp = Value;
      if (Value == G7_2D_SYNC_NOP) {
        __atomic_store_n (&A->LastErr, G7_2D_OK, __ATOMIC_RELEASE);
      } else if (Value >= G7_2D_SYNC_TO_CPU && Value <= G7_2D_SYNC_REGISTER) {
        A->PendingKind    = 2u;
        A->PendingSyncOp  = Value;
        A->PendingSyncArg = A->SyncArg;
        A->PendingDescGpa = A->DescGpa;
        __atomic_store_n (&A->Status, G7_2D_STATUS_PENDING, __ATOMIC_RELEASE);
        if (KickOut) {
          *KickOut = CSM_TRUE;
        }
      } else {
        __atomic_store_n (&A->LastErr, G7_2D_ERR_ARGUMENT, __ATOMIC_RELEASE);
      }
      break;

    case G7_2D_REG_SUBMIT_SEQ:
    {
      CSM_U32  Expected = A->DoneSeq + 1u;
      if (Expected == 0u) {
        Expected = 1u;
      }
      if (A->DescGpa == 0ULL) {
        __atomic_store_n (&A->LastErr, G7_2D_ERR_STATE, __ATOMIC_RELEASE);
      } else if (Value != Expected) {
        __atomic_store_n (&A->LastErr, G7_2D_ERR_ARGUMENT, __ATOMIC_RELEASE);
      } else if (!G7Accel2dDescPageValid (M, A->DescGpa)) {
        __atomic_store_n (&A->LastErr, G7_2D_ERR_GUEST_MEM, __ATOMIC_RELEASE);
      } else {
        A->SubmittedSeq   = Value;
        A->PendingKind    = 1u;
        A->PendingSeq     = Value;
        A->PendingDescGpa = A->DescGpa;
        __atomic_store_n (&A->Status, G7_2D_STATUS_PENDING, __ATOMIC_RELEASE);
        if (KickOut) {
          *KickOut = CSM_TRUE;
        }
      }
      break;
    }

    default:
      break;
  }

  return 0u;
}
