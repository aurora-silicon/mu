/** @file
  Aurora CSM - AMD PCnet-PCI (Am79C970, PCI 1022:2000) Implementation.

  Included by AuroraCsmNetPxe.c ONLY when AURORA_CSM_ENABLE_PCNET is defined.
  Supports:
    - 16-bit WIO (default after reset; used by Windows 95 in-box pcntn3.vxd)
      and 32-bit DWIO register access on BAR0 (I/O) and BAR1 (MMIO).
    - Validated APROM (MAC + 'WW' signature + exact 16-bit checksum).
    - Both SWSTYLE=0 (16-bit LANCE: 24-byte Init Block, 8-byte descriptors,
      24-bit addresses) and SWSTYLE=2/3 (32-bit PCI: 28-byte Init Block,
      16-byte descriptors, 32-bit addresses).
    - Strict ring and burst bounds, RAM-only DMA error reporting (MERR),
      IEEE 802.3 Ethernet CRC-32 FCS on RX, LADRF 64-bit multicast hash
      filtering, internal loopback, and level-triggered shared PCI IRQ.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#ifdef AURORA_CSM_ENABLE_PCNET

#include "AuroraCsmPcnet.h"

// ---------------------------------------------------------------------------
// PCnet CSR / Mode / Descriptor Bit Definitions
// ---------------------------------------------------------------------------
#define PCNET_CSR0_INIT    0x0001u
#define PCNET_CSR0_STRT    0x0002u
#define PCNET_CSR0_STOP    0x0004u
#define PCNET_CSR0_TDMD    0x0008u
#define PCNET_CSR0_TXON    0x0010u
#define PCNET_CSR0_RXON    0x0020u
#define PCNET_CSR0_INEA    0x0040u
#define PCNET_CSR0_INTR    0x0080u
#define PCNET_CSR0_IDON    0x0100u
#define PCNET_CSR0_TINT    0x0200u
#define PCNET_CSR0_RINT    0x0400u
#define PCNET_CSR0_MERR    0x0800u
#define PCNET_CSR0_MISS    0x1000u
#define PCNET_CSR0_CERR    0x2000u
#define PCNET_CSR0_BABL    0x4000u
#define PCNET_CSR0_ERR     0x8000u
#define PCNET_CSR0_W1C     0x7F00u

#define PCNET_CSR3_IDONM   0x0100u
#define PCNET_CSR3_TINTM   0x0200u
#define PCNET_CSR3_RINTM   0x0400u
#define PCNET_CSR3_MERRM   0x0800u
#define PCNET_CSR3_MISSM   0x1000u
#define PCNET_CSR3_BABLM   0x4000u

#define PCNET_CSR4_JAB     0x0002u
#define PCNET_CSR4_TXSTRT  0x0008u
#define PCNET_CSR4_RCVCCO  0x0020u
#define PCNET_CSR4_UINT    0x0040u
#define PCNET_CSR4_ASTRP   0x0400u
#define PCNET_CSR4_APAD    0x0800u
#define PCNET_CSR4_TXDPOLL 0x1000u
#define PCNET_CSR4_MFCO    0x1000u  // Note: bit 12 is TXDPOLL in Am79C970; W1C bits below
#define PCNET_CSR4_W1C     0x006Au  // JAB | TXSTRT | RCVCCO | UINT

#define PCNET_MODE_DRX     0x0001u
#define PCNET_MODE_DTX     0x0002u
#define PCNET_MODE_LOOP    0x0004u
#define PCNET_MODE_DRCVBC  0x4000u
#define PCNET_MODE_PROM    0x8000u

// Am79C970 PCnet-PCI Silicon ID (ManufID=0x001, PartID=0x0003, Bit0=1 -> 0x00003003)
#define PCNET_CHIP_ID_LO   0x3003u
#define PCNET_CHIP_ID_HI   0x0000u

// ---------------------------------------------------------------------------
// Internal Helpers: IEEE 802.3 FCS, LADRF Multicast Hash, APROM, IRQ
// ---------------------------------------------------------------------------

static CSM_BOOL
PcnetIs32Bit (
  const CSM_PCNET_STATE  *S
  )
{
  return (S->Bcr[20] & 0x0100u) != 0u;
}

static CSM_U32
PcnetEthFcs (
  const CSM_U8  *Data,
  CSM_U32       Len
  )
{
  CSM_U32  Crc = 0xFFFFFFFFu;
  CSM_U32  I;
  CSM_U32  B;

  for (I = 0u; I < Len; I++) {
    Crc ^= (CSM_U32)Data[I];
    for (B = 0u; B < 8u; B++) {
      Crc = (Crc & 1u) ? ((Crc >> 1) ^ 0xEDB88320u) : (Crc >> 1);
    }
  }
  return ~Crc;
}

static CSM_U32
PcnetLadrfHash (
  const CSM_U8  Addr[6]
  )
{
  CSM_U32  Crc = 0xFFFFFFFFu;
  CSM_U32  I;
  CSM_U32  B;

  for (I = 0u; I < 6u; I++) {
    CSM_U8  Byte = Addr[I];
    for (B = 0u; B < 8u; B++) {
      CSM_U32  Bit = ((Crc >> 31) ^ (CSM_U32)(Byte & 1u)) & 1u;
      Crc <<= 1;
      if (Bit) {
        Crc ^= 0x04C11DB7u;
      }
      Byte >>= 1;
    }
  }
  return (Crc >> 26) & 0x3Fu;
}

static void
PcnetBuildAprom (
  CSM_PCNET_STATE  *S
  )
{
  CSM_U16  Sum = 0u;
  CSM_U32  I;

  CsmZeroMem (S->Aprom, sizeof (S->Aprom));
  CsmCopyMem (S->Aprom, S->Mac, 6u);
  S->Aprom[14] = 0x57u;  // 'W'
  S->Aprom[15] = 0x57u;  // 'W'

  for (I = 0u; I < 12u; I++) {
    Sum = (CSM_U16)(Sum + S->Aprom[I]);
  }
  Sum = (CSM_U16)(Sum + S->Aprom[14] + S->Aprom[15]);
  CsmWriteLe16 (S->Aprom + 12, Sum);
}

static void
PcnetRefreshMac (
  CSM_PCNET_STATE         *S,
  const CSM_NET_HOST_OPS  *Net
  )
{
  CSM_U8    Mac[6];
  CSM_BOOL  Valid = CSM_FALSE;
  CSM_U32   I;

  CsmZeroMem (Mac, sizeof (Mac));
  if (Net && Net->NetGetMac) {
    Net->NetGetMac (Net->Ctx, Mac);
    if ((Mac[0] & 0x01u) == 0u) {
      for (I = 0u; I < 6u; I++) {
        if (Mac[I] != 0u) {
          Valid = CSM_TRUE;
          break;
        }
      }
    }
  }
  if (!Valid) {
    // Deterministic locally-administered unicast fallback MAC
    Mac[0] = 0x52u;
    Mac[1] = 0x54u;
    Mac[2] = 0x00u;
    Mac[3] = 0x12u;
    Mac[4] = 0x34u;
    Mac[5] = 0x56u;
  }

  CsmCopyMem (S->Mac, Mac, 6u);
  CsmCopyMem (S->Padr, Mac, 6u);
  PcnetBuildAprom (S);
}

static void
PcnetUpdateIrq (
  CSM_PCNET_STATE        *S,
  const CSM_NET_BUS_OPS  *Bus
  )
{
  CSM_U16   Csr0 = S->Csr[0];
  CSM_U16   Csr3 = S->Csr[3];
  CSM_BOOL  Err;
  CSM_BOOL  Intr = CSM_FALSE;
  CSM_BOOL  WantIrq;

  Err = (Csr0 & (PCNET_CSR0_BABL | PCNET_CSR0_CERR |
                 PCNET_CSR0_MISS | PCNET_CSR0_MERR)) != 0u;

  if ((Csr0 & PCNET_CSR0_BABL) && !(Csr3 & PCNET_CSR3_BABLM)) Intr = CSM_TRUE;
  if ((Csr0 & PCNET_CSR0_MISS) && !(Csr3 & PCNET_CSR3_MISSM)) Intr = CSM_TRUE;
  if ((Csr0 & PCNET_CSR0_MERR) && !(Csr3 & PCNET_CSR3_MERRM)) Intr = CSM_TRUE;
  if ((Csr0 & PCNET_CSR0_RINT) && !(Csr3 & PCNET_CSR3_RINTM)) Intr = CSM_TRUE;
  if ((Csr0 & PCNET_CSR0_TINT) && !(Csr3 & PCNET_CSR3_TINTM)) Intr = CSM_TRUE;
  if ((Csr0 & PCNET_CSR0_IDON) && !(Csr3 & PCNET_CSR3_IDONM)) Intr = CSM_TRUE;

  Csr0 &= (CSM_U16)~(PCNET_CSR0_ERR | PCNET_CSR0_INTR);
  if (Err) {
    Csr0 |= PCNET_CSR0_ERR;
  }
  if (Intr) {
    Csr0 |= PCNET_CSR0_INTR;
  }
  S->Csr[0] = Csr0;

  WantIrq = Intr && ((Csr0 & PCNET_CSR0_INEA) != 0u);
  if (WantIrq != S->IrqAsserted) {
    S->IrqAsserted = WantIrq;
    if (WantIrq) {
      S->StatIrqsRaised++;
    }
    if (Bus && Bus->SetIrq) {
      Bus->SetIrq (Bus->Ctx, S->Irq, WantIrq);
    }
  }
}

static CSM_U32
PcnetDecodeBcnt (
  CSM_U16  Field
  )
{
  CSM_U32  Low = (CSM_U32)(Field & 0x0FFFu);
  return (Low == 0u) ? 4096u : ((4096u - Low) & 0x0FFFu);
}

static CSM_BOOL
PcnetAcceptRxFrame (
  const CSM_PCNET_STATE  *S,
  const CSM_U8           *Frame,
  CSM_U32                Len
  )
{
  CSM_BOOL  IsBcast;

  if (!S || !Frame || Len < 14u) {
    return CSM_FALSE;
  }
  if ((S->Mode & PCNET_MODE_PROM) != 0u) {
    return CSM_TRUE;
  }

  IsBcast = (Frame[0] == 0xFFu && Frame[1] == 0xFFu && Frame[2] == 0xFFu &&
             Frame[3] == 0xFFu && Frame[4] == 0xFFu && Frame[5] == 0xFFu);
  if (IsBcast) {
    return (S->Mode & PCNET_MODE_DRCVBC) == 0u;
  }

  if ((Frame[0] & 0x01u) != 0u) {
    CSM_U32  Hash = PcnetLadrfHash (Frame);
    return ((S->Ladrf[Hash >> 3] >> (Hash & 7u)) & 1u) != 0u;
  }

  return CsmCmpMem (Frame, S->Padr, 6u) == 0;
}

static CSM_BOOL
PcnetPopRxFifo (
  CSM_PCNET_STATE  *S,
  CSM_U8           *OutFrame,
  CSM_U32          MaxLen,
  CSM_U32          *OutLen
  )
{
  CSM_U32  Len;

  if (!S || S->RxQCount == 0u) {
    return CSM_FALSE;
  }
  Len = S->RxQLen[S->RxQHead];
  if (Len > MaxLen) {
    Len = MaxLen;
  }
  CsmCopyMem (OutFrame, S->RxQData[S->RxQHead], Len);
  S->RxQHead = (S->RxQHead + 1u) % CSM_PCNET_RXQ_SLOTS;
  S->RxQCount--;
  *OutLen = Len;
  return CSM_TRUE;
}

// ---------------------------------------------------------------------------
// Init Block Loader (SWSTYLE=0 16-bit 24B & SWSTYLE=2/3 32-bit 28B)
// ---------------------------------------------------------------------------

static CSM_BOOL
PcnetLoadInitBlock (
  CSM_PCNET_STATE        *S,
  const CSM_NET_BUS_OPS  *Bus
  )
{
  CSM_U8    Buf[28];
  CSM_BOOL  Is32;
  CSM_U32   Iadr;
  CSM_U32   BlockSize;
  CSM_U32   RlenExp;
  CSM_U32   TlenExp;

  if (!S || !Bus || !Bus->DmaRead) {
    return CSM_FALSE;
  }

  Is32 = PcnetIs32Bit (S);
  if (Is32) {
    Iadr      = (((CSM_U32)S->Csr[2] << 16) | (CSM_U32)S->Csr[1]) & 0xFFFFFFFCu;
    BlockSize = 28u;
  } else {
    Iadr      = (((CSM_U32)(S->Csr[2] & 0x00FFu) << 16) | (CSM_U32)S->Csr[1]) & 0x00FFFFFEu;
    BlockSize = 24u;
  }

  if (!Bus->DmaRead (Bus->Ctx, (CSM_U64)Iadr, BlockSize, Buf)) {
    S->StatDmaErrors++;
    S->Csr[0] |= PCNET_CSR0_MERR;
    return CSM_FALSE;
  }

  if (Is32) {
    S->Mode = CsmReadLe16 (Buf + 0x00);
    RlenExp = (CSM_U32)((Buf[0x02] >> 4) & 0x0Fu);
    TlenExp = (CSM_U32)((Buf[0x03] >> 4) & 0x0Fu);
    if (RlenExp > 9u) RlenExp = 9u;
    if (TlenExp > 9u) TlenExp = 9u;
    CsmCopyMem (S->Padr,  Buf + 0x04, 6u);
    CsmCopyMem (S->Ladrf, Buf + 0x0C, 8u);
    S->RxRingBase = CsmReadLe32 (Buf + 0x14) & 0xFFFFFFF0u;
    S->TxRingBase = CsmReadLe32 (Buf + 0x18) & 0xFFFFFFF0u;
  } else {
    CSM_U16  RdraLo = CsmReadLe16 (Buf + 0x10);
    CSM_U16  RdraHi = CsmReadLe16 (Buf + 0x12);
    CSM_U16  TdraLo = CsmReadLe16 (Buf + 0x14);
    CSM_U16  TdraHi = CsmReadLe16 (Buf + 0x16);

    S->Mode = CsmReadLe16 (Buf + 0x00);
    CsmCopyMem (S->Padr,  Buf + 0x02, 6u);
    CsmCopyMem (S->Ladrf, Buf + 0x08, 8u);
    RlenExp       = (CSM_U32)((RdraHi >> 13) & 0x07u);
    TlenExp       = (CSM_U32)((TdraHi >> 13) & 0x07u);
    S->RxRingBase = (((CSM_U32)(RdraHi & 0x00FFu) << 16) | (CSM_U32)RdraLo) & 0x00FFFFF8u;
    S->TxRingBase = (((CSM_U32)(TdraHi & 0x00FFu) << 16) | (CSM_U32)TdraLo) & 0x00FFFFF8u;
  }

  S->RxRingLen = 1u << RlenExp;
  S->TxRingLen = 1u << TlenExp;
  if (S->RxRingLen > CSM_PCNET_MAX_RING_LEN) S->RxRingLen = CSM_PCNET_MAX_RING_LEN;
  if (S->TxRingLen > CSM_PCNET_MAX_RING_LEN) S->TxRingLen = CSM_PCNET_MAX_RING_LEN;

  // Mirror Init Block values into CSRs per Am79C970 datasheet
  S->Csr[8]  = CsmReadLe16 (S->Ladrf + 0);
  S->Csr[9]  = CsmReadLe16 (S->Ladrf + 2);
  S->Csr[10] = CsmReadLe16 (S->Ladrf + 4);
  S->Csr[11] = CsmReadLe16 (S->Ladrf + 6);
  S->Csr[12] = CsmReadLe16 (S->Padr + 0);
  S->Csr[13] = CsmReadLe16 (S->Padr + 2);
  S->Csr[14] = CsmReadLe16 (S->Padr + 4);
  S->Csr[15] = S->Mode;
  S->Csr[24] = (CSM_U16)(S->RxRingBase & 0xFFFFu);
  S->Csr[25] = (CSM_U16)(S->RxRingBase >> 16);
  S->Csr[30] = (CSM_U16)(S->TxRingBase & 0xFFFFu);
  S->Csr[31] = (CSM_U16)(S->TxRingBase >> 16);
  S->Csr[76] = (CSM_U16)(0u - S->RxRingLen);
  S->Csr[78] = (CSM_U16)(0u - S->TxRingLen);

  S->RxCur       = 0u;
  S->TxCur       = 0u;
  S->TxAccumLen  = 0u;
  S->TxInPacket  = CSM_FALSE;
  S->Initialized = CSM_TRUE;
  S->StatInits++;
  return CSM_TRUE;
}

// ---------------------------------------------------------------------------
// Bounded TX Descriptor Engine
// ---------------------------------------------------------------------------

static void
PcnetTransmit (
  CSM_PCNET_STATE         *S,
  const CSM_NET_HOST_OPS  *Net,
  const CSM_NET_BUS_OPS   *Bus
  )
{
  CSM_BOOL  Is32;
  CSM_U32   DescSz;
  CSM_U32   Limit;
  CSM_U32   Step;
  CSM_BOOL  AnyTx = CSM_FALSE;

  if (!S || (S->Csr[0] & PCNET_CSR0_TXON) == 0u ||
      S->TxRingLen == 0u || !Bus || !Bus->DmaRead || !Bus->DmaWrite)
  {
    return;
  }

  Is32   = PcnetIs32Bit (S);
  DescSz = Is32 ? 16u : 8u;
  Limit  = CSM_MIN (S->TxRingLen, CSM_PCNET_MAX_TX_BURST);

  for (Step = 0u; Step < Limit; Step++) {
    CSM_U8    Desc[16];
    CSM_U64   DescAddr = (CSM_U64)S->TxRingBase + (CSM_U64)S->TxCur * (CSM_U64)DescSz;
    CSM_BOOL  Own;
    CSM_BOOL  Stp;
    CSM_BOOL  Enp;
    CSM_U32   BufAddr;
    CSM_U32   BufLen;
    CSM_BOOL  DescErr = CSM_FALSE;

    if (!Bus->DmaRead (Bus->Ctx, DescAddr, DescSz, Desc)) {
      S->StatDmaErrors++;
      S->Csr[0] |= PCNET_CSR0_MERR;
      break;
    }

    if (Is32) {
      CSM_U32  St = CsmReadLe32 (Desc + 4);
      Own     = (St & 0x80000000u) != 0u;
      Stp     = (St & 0x02000000u) != 0u;
      Enp     = (St & 0x01000000u) != 0u;
      BufAddr = CsmReadLe32 (Desc + 0);
      BufLen  = PcnetDecodeBcnt ((CSM_U16)(St & 0x0FFFu));
    } else {
      CSM_U16  Tmd1 = CsmReadLe16 (Desc + 2);
      CSM_U16  Tmd2 = CsmReadLe16 (Desc + 4);
      Own     = (Tmd1 & 0x8000u) != 0u;
      Stp     = (Tmd1 & 0x0200u) != 0u;
      Enp     = (Tmd1 & 0x0100u) != 0u;
      BufAddr = (CSM_U32)CsmReadLe16 (Desc + 0) | ((CSM_U32)(Tmd1 & 0x00FFu) << 16);
      BufLen  = PcnetDecodeBcnt (Tmd2);
    }

    if (!Own) {
      break;
    }

    if (Stp) {
      S->TxAccumLen = 0u;
      S->TxInPacket = CSM_TRUE;
    }

    if (S->TxInPacket && BufLen > 0u) {
      if (BufLen > CSM_PCNET_MAX_FRAME_SIZE ||
          S->TxAccumLen + BufLen > CSM_PCNET_MAX_FRAME_SIZE)
      {
        DescErr       = CSM_TRUE;
        S->TxInPacket = CSM_FALSE;
        S->TxAccumLen = 0u;
        S->StatTxDrops++;
      } else if (!Bus->DmaRead (Bus->Ctx, (CSM_U64)BufAddr, BufLen,
                                S->TxAccum + S->TxAccumLen))
      {
        DescErr        = CSM_TRUE;
        S->TxInPacket  = CSM_FALSE;
        S->TxAccumLen  = 0u;
        S->StatDmaErrors++;
        S->Csr[0] |= PCNET_CSR0_MERR;
      } else {
        S->TxAccumLen += BufLen;
      }
    }

    if (Enp && S->TxInPacket && !DescErr) {
      CSM_U32  FrameLen = S->TxAccumLen;
      S->TxInPacket = CSM_FALSE;
      S->TxAccumLen = 0u;

      if (FrameLen >= 14u && FrameLen <= CSM_PCNET_ETH_MAX_PAYLOAD) {
        if (FrameLen < CSM_PCNET_ETH_MIN_PAYLOAD) {
          CsmZeroMem (S->TxAccum + FrameLen, CSM_PCNET_ETH_MIN_PAYLOAD - FrameLen);
          FrameLen = CSM_PCNET_ETH_MIN_PAYLOAD;
        }
        if ((S->Mode & PCNET_MODE_LOOP) != 0u) {
          if (CsmPcnetInjectRx (S, S->TxAccum, FrameLen)) {
            S->StatTxPackets++;
          } else {
            S->StatTxDrops++;
          }
        } else if (Net && Net->NetTx) {
          if (Net->NetTx (Net->Ctx, S->TxAccum, FrameLen)) {
            S->StatTxPackets++;
          } else {
            S->StatTxDrops++;
          }
        } else {
          S->StatTxDrops++;
        }
      } else {
        S->StatTxDrops++;
      }
    }

    // Complete descriptor: clear OWN and report clean status (or ERR|BUFF on error)
    if (Is32) {
      CSM_U32  St   = CsmReadLe32 (Desc + 4);
      CSM_U32  Misc = 0u;
      St &= ~0xDC000000u;  // Clear OWN, ERR, MORE, ONE, DEF
      if (DescErr) {
        St   |= 0x40000000u;  // ERR
        Misc |= 0x80000000u;  // BUFF
      }
      CsmWriteLe32 (Desc + 4, St);
      CsmWriteLe32 (Desc + 8, Misc);
      if (!Bus->DmaWrite (Bus->Ctx, DescAddr + 4ULL, 8u, Desc + 4)) {
        S->StatDmaErrors++;
        S->Csr[0] |= PCNET_CSR0_MERR;
        break;
      }
    } else {
      CSM_U16  Tmd1 = CsmReadLe16 (Desc + 2);
      CSM_U16  Tmd3 = 0u;
      Tmd1 &= (CSM_U16)~0xDC00u;  // Clear OWN, ERR, MORE, ONE, DEF
      if (DescErr) {
        Tmd1 |= 0x4000u;  // ERR
        Tmd3 |= 0x8000u;  // BUFF
      }
      CsmWriteLe16 (Desc + 2, Tmd1);
      CsmWriteLe16 (Desc + 6, Tmd3);
      if (!Bus->DmaWrite (Bus->Ctx, DescAddr + 2ULL, 2u, Desc + 2) ||
          !Bus->DmaWrite (Bus->Ctx, DescAddr + 6ULL, 2u, Desc + 6))
      {
        S->StatDmaErrors++;
        S->Csr[0] |= PCNET_CSR0_MERR;
        break;
      }
    }

    S->TxCur = (S->TxCur + 1u) % S->TxRingLen;
    AnyTx    = CSM_TRUE;
  }

  if (AnyTx) {
    S->Csr[0] |= PCNET_CSR0_TINT;
    S->Csr[4] |= PCNET_CSR4_TXSTRT;
  }
}

// ---------------------------------------------------------------------------
// Bounded RX Descriptor Engine (with 4-byte Ethernet FCS & Address Filtering)
// ---------------------------------------------------------------------------

static CSM_BOOL
PcnetRxDescOwned (
  const CSM_PCNET_STATE  *S,
  const CSM_NET_BUS_OPS  *Bus,
  CSM_U32                Idx,
  CSM_U8                 DescOut[16],
  CSM_U32                *BufAddrOut,
  CSM_U32                *BufCapOut
  )
{
  CSM_BOOL  Is32     = PcnetIs32Bit (S);
  CSM_U32   DescSz   = Is32 ? 16u : 8u;
  CSM_U64   DescAddr = (CSM_U64)S->RxRingBase + (CSM_U64)Idx * (CSM_U64)DescSz;

  if (!Bus->DmaRead (Bus->Ctx, DescAddr, DescSz, DescOut)) {
    return CSM_FALSE;
  }

  if (Is32) {
    CSM_U32  St = CsmReadLe32 (DescOut + 4);
    if ((St & 0x80000000u) == 0u) {
      return CSM_FALSE;
    }
    *BufAddrOut = CsmReadLe32 (DescOut + 0);
    *BufCapOut  = PcnetDecodeBcnt ((CSM_U16)(St & 0x0FFFu));
    return CSM_TRUE;
  } else {
    CSM_U16  Rmd1 = CsmReadLe16 (DescOut + 2);
    CSM_U16  Rmd2 = CsmReadLe16 (DescOut + 4);
    if ((Rmd1 & 0x8000u) == 0u) {
      return CSM_FALSE;
    }
    *BufAddrOut = (CSM_U32)CsmReadLe16 (DescOut + 0) | ((CSM_U32)(Rmd1 & 0x00FFu) << 16);
    *BufCapOut  = PcnetDecodeBcnt (Rmd2);
    return CSM_TRUE;
  }
}

static CSM_BOOL
PcnetDeliverOneRx (
  CSM_PCNET_STATE        *S,
  const CSM_NET_BUS_OPS  *Bus,
  const CSM_U8           *Frame,
  CSM_U32                Len
  )
{
  CSM_U8    WireBuf[CSM_PCNET_MAX_FRAME_SIZE];
  CSM_U32   PadLen;
  CSM_U32   TotalLen;
  CSM_U32   Fcs;
  CSM_BOOL  Is32;
  CSM_U32   DescSz;
  CSM_U32   ChainMax;
  CSM_U32   Need;
  CSM_U32   CapSum;
  CSM_U32   Off;
  CSM_U32   I;
  CSM_U8    Descs[CSM_PCNET_MAX_RX_CHAIN][16];
  CSM_U32   BufAddrs[CSM_PCNET_MAX_RX_CHAIN];
  CSM_U32   BufCaps[CSM_PCNET_MAX_RX_CHAIN];

  if (Len < 14u || Len > CSM_PCNET_ETH_MAX_PAYLOAD) {
    S->StatRxDrops++;
    return CSM_FALSE;
  }

  PadLen = Len;
  CsmCopyMem (WireBuf, Frame, Len);
  if (PadLen < CSM_PCNET_ETH_MIN_PAYLOAD) {
    CsmZeroMem (WireBuf + PadLen, CSM_PCNET_ETH_MIN_PAYLOAD - PadLen);
    PadLen = CSM_PCNET_ETH_MIN_PAYLOAD;
  }

  // Append genuine IEEE 802.3 4-byte FCS; pcntn3.vxd subtracts 4 from MCNT!
  Fcs = PcnetEthFcs (WireBuf, PadLen);
  CsmWriteLe32 (WireBuf + PadLen, Fcs);
  TotalLen = PadLen + CSM_PCNET_FCS_SIZE;  // 64..1518 bytes

  Is32     = PcnetIs32Bit (S);
  DescSz   = Is32 ? 16u : 8u;
  ChainMax = CSM_MIN (S->RxRingLen, CSM_PCNET_MAX_RX_CHAIN);

  // Verify enough contiguous hardware-owned descriptors exist before writing guest RAM
  Need   = 0u;
  CapSum = 0u;
  while (CapSum < TotalLen && Need < ChainMax) {
    CSM_U32  Idx = (S->RxCur + Need) % S->RxRingLen;
    if (!PcnetRxDescOwned (S, Bus, Idx, Descs[Need], &BufAddrs[Need], &BufCaps[Need])) {
      S->StatRxDrops++;
      S->Csr[0] |= PCNET_CSR0_MISS;
      S->Csr[112]++;
      return CSM_FALSE;
    }
    if (BufCaps[Need] == 0u) {
      S->StatRxDrops++;
      return CSM_FALSE;
    }
    CapSum += BufCaps[Need];
    Need++;
  }
  if (CapSum < TotalLen || Need == 0u) {
    S->StatRxDrops++;
    S->Csr[0] |= PCNET_CSR0_MISS;
    S->Csr[112]++;
    return CSM_FALSE;
  }

  Off = 0u;
  for (I = 0u; I < Need; I++) {
    CSM_U32   Idx      = (S->RxCur + I) % S->RxRingLen;
    CSM_U64   DescAddr = (CSM_U64)S->RxRingBase + (CSM_U64)Idx * (CSM_U64)DescSz;
    CSM_U32   Chunk    = CSM_MIN (TotalLen - Off, BufCaps[I]);
    CSM_BOOL  IsFirst  = (I == 0u);
    CSM_BOOL  IsLast   = (I + 1u == Need);

    if (Chunk > 0u && !Bus->DmaWrite (Bus->Ctx, (CSM_U64)BufAddrs[I], Chunk, WireBuf + Off)) {
      S->StatDmaErrors++;
      S->Csr[0] |= PCNET_CSR0_MERR;
      return CSM_FALSE;
    }
    Off += Chunk;

    if (Is32) {
      CSM_U32  St   = CsmReadLe32 (Descs[I] + 4);
      CSM_U32  Misc = IsLast ? (TotalLen & 0x0FFFu) : 0u;
      St &= ~0xFF000000u;  // Clear OWN, ERR, FRAM, OFLO, CRC, BUFF, STP, ENP
      if (IsFirst) St |= 0x02000000u;  // STP
      if (IsLast)  St |= 0x01000000u;  // ENP
      CsmWriteLe32 (Descs[I] + 4, St);
      CsmWriteLe32 (Descs[I] + 8, Misc);
      if (!Bus->DmaWrite (Bus->Ctx, DescAddr + 4ULL, 8u, Descs[I] + 4)) {
        S->StatDmaErrors++;
        S->Csr[0] |= PCNET_CSR0_MERR;
        return CSM_FALSE;
      }
    } else {
      CSM_U16  Rmd1 = CsmReadLe16 (Descs[I] + 2);
      CSM_U16  Rmd3 = IsLast ? (CSM_U16)(TotalLen & 0x0FFFu) : 0u;
      Rmd1 &= 0x00FFu;  // Preserve RBADR[23:16], clear OWN/ERR/FRAM/OFLO/CRC/BUFF/STP/ENP
      if (IsFirst) Rmd1 |= 0x0200u;  // STP
      if (IsLast)  Rmd1 |= 0x0100u;  // ENP
      CsmWriteLe16 (Descs[I] + 2, Rmd1);
      CsmWriteLe16 (Descs[I] + 6, Rmd3);
      if (!Bus->DmaWrite (Bus->Ctx, DescAddr + 2ULL, 2u, Descs[I] + 2) ||
          !Bus->DmaWrite (Bus->Ctx, DescAddr + 6ULL, 2u, Descs[I] + 6))
      {
        S->StatDmaErrors++;
        S->Csr[0] |= PCNET_CSR0_MERR;
        return CSM_FALSE;
      }
    }
  }

  S->RxCur = (S->RxCur + Need) % S->RxRingLen;
  S->Csr[0] |= PCNET_CSR0_RINT;
  S->StatRxPackets++;
  return CSM_TRUE;
}

// ---------------------------------------------------------------------------
// CSR & BCR Accessors
// ---------------------------------------------------------------------------

static CSM_U16
PcnetReadCsr (
  CSM_PCNET_STATE  *S,
  CSM_U16          Idx
  )
{
  Idx &= 0x7Fu;
  switch (Idx) {
    case 58u:
      return S->Bcr[20];
    case 88u:
      return PCNET_CHIP_ID_LO;
    case 89u:
      return PCNET_CHIP_ID_HI;
    default:
      return S->Csr[Idx];
  }
}

static void
PcnetWriteCsr (
  CSM_PCNET_STATE         *S,
  const CSM_NET_HOST_OPS  *Net,
  const CSM_NET_BUS_OPS   *Bus,
  CSM_U16                 Idx,
  CSM_U16                 Val
  )
{
  Idx &= 0x7Fu;
  switch (Idx) {
    case 0u:
      // STOP takes precedence over INIT/STRT and resets operational/status state
      if ((Val & PCNET_CSR0_STOP) != 0u) {
        S->Csr[0]     = PCNET_CSR0_STOP;
        S->TxAccumLen = 0u;
        S->TxInPacket = CSM_FALSE;
        PcnetUpdateIrq (S, Bus);
        return;
      }

      // W1C acknowledge latched status/interrupt bits
      S->Csr[0] &= (CSM_U16)~(Val & PCNET_CSR0_W1C);

      // R/W Interrupt Enable (INEA)
      if ((Val & PCNET_CSR0_INEA) != 0u) {
        S->Csr[0] |= PCNET_CSR0_INEA;
      } else {
        S->Csr[0] &= (CSM_U16)~PCNET_CSR0_INEA;
      }

      // INIT: load Init Block from CSR2:CSR1, keep INIT=1 per Am79C970 & pcntn3.vxd
      /* Windows 95 writes the saved status back to acknowledge RINT.
         INIT remains set through START. Acknowledge without rewinding
         both DMA rings. STOP clears INIT for a subsequent fresh start. */
      if ((Val & PCNET_CSR0_INIT) != 0u && (S->Csr[0] & PCNET_CSR0_INIT) == 0u) {
        // A failed reload must not leave the previous DMA rings usable.
        S->Initialized = CSM_FALSE;
        S->RxRingBase = S->TxRingBase = 0u;
        S->RxRingLen = S->TxRingLen = 0u;
        S->Csr[0] &= (CSM_U16)~(PCNET_CSR0_IDON | PCNET_CSR0_STRT |
                                PCNET_CSR0_TXON | PCNET_CSR0_RXON);
        if (PcnetLoadInitBlock (S, Bus)) {
          S->Csr[0] &= (CSM_U16)~PCNET_CSR0_STOP;
          S->Csr[0] |= PCNET_CSR0_INIT | PCNET_CSR0_IDON;
        } else {
          S->Csr[0] |= PCNET_CSR0_STOP | PCNET_CSR0_MERR;
        }
      }

      // STRT: enable TXON/RXON (may be combined with INIT in a single CSR0=0x43 write!)
      if ((Val & PCNET_CSR0_STRT) != 0u && S->Initialized) {
        S->Csr[0] &= (CSM_U16)~PCNET_CSR0_STOP;
        S->Csr[0] |= PCNET_CSR0_STRT;
        if ((S->Mode & PCNET_MODE_DTX) == 0u) {
          S->Csr[0] |= PCNET_CSR0_TXON;
        }
        if ((S->Mode & PCNET_MODE_DRX) == 0u) {
          S->Csr[0] |= PCNET_CSR0_RXON;
        }
      }

      // TDMD: immediate TX ring drain
      if ((Val & PCNET_CSR0_TDMD) != 0u && (S->Csr[0] & PCNET_CSR0_TXON) != 0u) {
        PcnetTransmit (S, Net, Bus);
      }

      PcnetUpdateIrq (S, Bus);
      return;

    case 3u:
      S->Csr[3] = (CSM_U16)(Val & 0x5F7Cu);
      PcnetUpdateIrq (S, Bus);
      return;

    case 4u:
      // W1C status bits, preserve/update control & mask bits
      S->Csr[4] &= (CSM_U16)~(Val & PCNET_CSR4_W1C);
      S->Csr[4]  = (CSM_U16)((S->Csr[4] & PCNET_CSR4_W1C) | (Val & (CSM_U16)~PCNET_CSR4_W1C));
      PcnetUpdateIrq (S, Bus);
      return;

    case 5u:
      S->Csr[5] = Val;
      return;

    case 8u:  S->Csr[8]  = Val; CsmWriteLe16 (S->Ladrf + 0, Val); return;
    case 9u:  S->Csr[9]  = Val; CsmWriteLe16 (S->Ladrf + 2, Val); return;
    case 10u: S->Csr[10] = Val; CsmWriteLe16 (S->Ladrf + 4, Val); return;
    case 11u: S->Csr[11] = Val; CsmWriteLe16 (S->Ladrf + 6, Val); return;
    case 12u: S->Csr[12] = Val; CsmWriteLe16 (S->Padr + 0,  Val); return;
    case 13u: S->Csr[13] = Val; CsmWriteLe16 (S->Padr + 2,  Val); return;
    case 14u: S->Csr[14] = Val; CsmWriteLe16 (S->Padr + 4,  Val); return;
    case 15u: S->Csr[15] = Val; S->Mode = Val; return;

    case 58u:
    {
      // SWSTYLE (aliased with BCR20): SSIZE32 (bit 8) = 1 iff SWSTYLE is 2 or 3
      CSM_U16  Sw  = (CSM_U16)(Val & 0x00FFu);
      CSM_U16  Res = (CSM_U16)((Val & 0x02FFu) | ((Sw == 2u || Sw == 3u) ? 0x0100u : 0x0000u));
      S->Bcr[20] = Res;
      S->Csr[58] = Res;
      return;
    }

    case 88u:
    case 89u:
      // Chip ID registers are read-only
      return;

    default:
      S->Csr[Idx] = Val;
      return;
  }
}

static CSM_U16
PcnetReadBcr (
  CSM_PCNET_STATE         *S,
  const CSM_NET_HOST_OPS  *Net,
  CSM_U16                 Idx
  )
{
  Idx &= 0x1Fu;
  switch (Idx) {
    case 4u:
    {
      CSM_U16   Val    = (CSM_U16)(S->Bcr[4] & 0x7FFFu);
      CSM_BOOL  LinkUp = (Net && Net->NetLinkUp) ? Net->NetLinkUp (Net->Ctx) : CSM_TRUE;
      if (LinkUp && ((Val & 0x0040u) != 0u)) {
        Val |= 0x8000u;  // LEDOUT reflects active link status
      }
      return Val;
    }
    case 18u:
      return (CSM_U16)((S->Bcr[18] & (CSM_U16)~0x0080u) | (S->DwioMode ? 0x0080u : 0x0000u));
    case 20u:
      return S->Bcr[20];
    default:
      return S->Bcr[Idx];
  }
}

static void
PcnetWriteBcr (
  CSM_PCNET_STATE  *S,
  CSM_U16          Idx,
  CSM_U16          Val
  )
{
  Idx &= 0x1Fu;
  switch (Idx) {
    case 18u:
      // DWIO bit 7 is read-only
      S->Bcr[18] = (CSM_U16)(Val & (CSM_U16)~0x0080u);
      return;
    case 20u:
    {
      CSM_U16  Sw  = (CSM_U16)(Val & 0x00FFu);
      CSM_U16  Res = (CSM_U16)((Val & 0x02FFu) | ((Sw == 2u || Sw == 3u) ? 0x0100u : 0x0000u));
      S->Bcr[20] = Res;
      S->Csr[58] = Res;
      return;
    }
    default:
      S->Bcr[Idx] = Val;
      return;
  }
}

static void
PcnetSoftReset (
  CSM_PCNET_STATE         *S,
  const CSM_NET_HOST_OPS  *Net,
  const CSM_NET_BUS_OPS   *Bus,
  CSM_BOOL                PreserveDwio
  )
{
  CSM_U8    SavedIrq   = S->Irq;
  CSM_BOOL  SavedDwio  = PreserveDwio ? S->DwioMode : CSM_FALSE;
  CSM_U32   SavedReset = S->StatResets + 1u;
  CSM_U32   SavedTx    = S->StatTxPackets;
  CSM_U32   SavedRx    = S->StatRxPackets;
  CSM_U32   SavedInits = S->StatInits;
  CSM_U32   SavedIrqs  = S->StatIrqsRaised;

  if (S->IrqAsserted && Bus && Bus->SetIrq) {
    Bus->SetIrq (Bus->Ctx, S->Irq, CSM_FALSE);
  }

  CsmZeroMem (S, sizeof (*S));
  S->Irq            = SavedIrq;
  S->DwioMode       = SavedDwio;
  S->StatResets     = SavedReset;
  S->StatTxPackets  = SavedTx;
  S->StatRxPackets  = SavedRx;
  S->StatInits      = SavedInits;
  S->StatIrqsRaised = SavedIrqs;

  PcnetRefreshMac (S, Net);

  S->Csr[0]  = PCNET_CSR0_STOP;
  S->Csr[4]  = 0x0115u;
  S->Csr[12] = CsmReadLe16 (S->Mac + 0);
  S->Csr[13] = CsmReadLe16 (S->Mac + 2);
  S->Csr[14] = CsmReadLe16 (S->Mac + 4);
  S->Csr[58] = 0x0000u;
  S->Csr[80] = 0x1410u;
  S->Csr[88] = PCNET_CHIP_ID_LO;
  S->Csr[89] = PCNET_CHIP_ID_HI;

  S->Bcr[2]  = 0x0002u;  // ASEL
  S->Bcr[4]  = 0x00C0u;  // LED0 (LNKSE | PSE)
  S->Bcr[5]  = 0x0084u;  // LED1
  S->Bcr[6]  = 0x0088u;  // LED2
  S->Bcr[7]  = 0x0090u;  // LED3
  S->Bcr[20] = 0x0000u;  // SWSTYLE = 0 (16-bit LANCE default)
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

void
CsmPcnetInit (
  CSM_PCNET_STATE         *S,
  const CSM_NET_HOST_OPS  *Net,
  CSM_U8                  Irq
  )
{
  if (!S) {
    return;
  }
  CsmZeroMem (S, sizeof (*S));
  S->Irq = Irq;
  PcnetSoftReset (S, Net, NULL, CSM_FALSE);
  S->StatResets = 0u;
}

void
CsmPcnetReset (
  CSM_PCNET_STATE         *S,
  const CSM_NET_HOST_OPS  *Net,
  const CSM_NET_BUS_OPS   *Bus
  )
{
  if (!S) {
    return;
  }
  PcnetSoftReset (S, Net, Bus, CSM_FALSE);
}

void
CsmPcnetSetIrqLine (
  CSM_PCNET_STATE        *S,
  const CSM_NET_BUS_OPS  *Bus,
  CSM_U8                 NewIrq
  )
{
  if (!S || NewIrq == 0u || NewIrq > 15u || NewIrq == S->Irq) {
    return;
  }
  if (S->IrqAsserted && Bus && Bus->SetIrq) {
    Bus->SetIrq (Bus->Ctx, S->Irq, CSM_FALSE);
    S->Irq = NewIrq;
    Bus->SetIrq (Bus->Ctx, S->Irq, CSM_TRUE);
  } else {
    S->Irq = NewIrq;
  }
}

CSM_U32
CsmPcnetIoRead (
  CSM_PCNET_STATE         *S,
  const CSM_NET_HOST_OPS  *Net,
  const CSM_NET_BUS_OPS   *Bus,
  CSM_U16                 Off,
  CSM_U32                 Size
  )
{
  if (!S) {
    return 0xFFFFFFFFu;
  }
  Off &= 0x1Fu;

  // APROM bytes 0x00..0x0F (supports 8-, 16-, and 32-bit reads)
  if (Off < 0x10u) {
    CSM_U32  Val = 0u;
    CSM_U32  I;
    for (I = 0u; I < Size && I < 4u && (CSM_U32)Off + I < 0x10u; I++) {
      Val |= ((CSM_U32)S->Aprom[Off + I] << (I * 8u));
    }
    return Val;
  }

  if (!S->DwioMode) {
    // 16-bit WIO mode (default after reset; used by Windows 95 pcntn3.vxd)
    switch (Off) {
      case 0x10u:
        return (CSM_U32)PcnetReadCsr (S, S->Rap);
      case 0x12u:
        return (CSM_U32)S->Rap;
      case 0x14u:
        PcnetSoftReset (S, Net, Bus, CSM_FALSE);
        return 0u;
      case 0x16u:
        return (CSM_U32)PcnetReadBcr (S, Net, S->Rap);
      default:
        return 0xFFFFFFFFu;
    }
  } else {
    // 32-bit DWIO mode
    switch (Off) {
      case 0x10u:
        return (CSM_U32)PcnetReadCsr (S, S->Rap);
      case 0x14u:
        return (CSM_U32)S->Rap;
      case 0x18u:
        PcnetSoftReset (S, Net, Bus, CSM_TRUE);
        return 0u;
      case 0x1Cu:
        return (CSM_U32)PcnetReadBcr (S, Net, S->Rap);
      default:
        return 0xFFFFFFFFu;
    }
  }
}

void
CsmPcnetIoWrite (
  CSM_PCNET_STATE         *S,
  const CSM_NET_HOST_OPS  *Net,
  const CSM_NET_BUS_OPS   *Bus,
  CSM_U16                 Off,
  CSM_U32                 Size,
  CSM_U32                 Val
  )
{
  if (!S) {
    return;
  }
  Off &= 0x1Fu;

  // APROM is read-only
  if (Off < 0x10u) {
    return;
  }

  // Per Am79C970 spec: a 32-bit write to RDP (0x10) switches permanently into DWIO mode
  if (!S->DwioMode && Off == 0x10u && Size == 4u) {
    S->DwioMode = CSM_TRUE;
  }

  if (!S->DwioMode) {
    switch (Off) {
      case 0x10u:
        PcnetWriteCsr (S, Net, Bus, S->Rap, (CSM_U16)(Val & 0xFFFFu));
        return;
      case 0x12u:
        S->Rap = (CSM_U16)(Val & 0x7Fu);
        return;
      case 0x14u:
        return;  // Write to WIO RESET is a no-op
      case 0x16u:
        PcnetWriteBcr (S, S->Rap, (CSM_U16)(Val & 0xFFFFu));
        return;
      default:
        return;
    }
  } else {
    switch (Off) {
      case 0x10u:
        PcnetWriteCsr (S, Net, Bus, S->Rap, (CSM_U16)(Val & 0xFFFFu));
        return;
      case 0x14u:
        S->Rap = (CSM_U16)(Val & 0x7Fu);
        return;
      case 0x18u:
        return;  // Write to DWIO RESET is a no-op
      case 0x1Cu:
        PcnetWriteBcr (S, S->Rap, (CSM_U16)(Val & 0xFFFFu));
        return;
      default:
        return;
    }
  }
}

CSM_U32
CsmPcnetMmioRead (
  CSM_PCNET_STATE         *S,
  const CSM_NET_HOST_OPS  *Net,
  const CSM_NET_BUS_OPS   *Bus,
  CSM_U32                 Off,
  CSM_U32                 Size
  )
{
  return CsmPcnetIoRead (S, Net, Bus, (CSM_U16)(Off & 0x1Fu), Size);
}

void
CsmPcnetMmioWrite (
  CSM_PCNET_STATE         *S,
  const CSM_NET_HOST_OPS  *Net,
  const CSM_NET_BUS_OPS   *Bus,
  CSM_U32                 Off,
  CSM_U32                 Size,
  CSM_U32                 Val
  )
{
  CsmPcnetIoWrite (S, Net, Bus, (CSM_U16)(Off & 0x1Fu), Size, Val);
}

CSM_BOOL
CsmPcnetInjectRx (
  CSM_PCNET_STATE  *S,
  const CSM_U8     *Frame,
  CSM_U32          Len
  )
{
  if (!S || !Frame || Len < 14u || Len > CSM_PCNET_ETH_MAX_PAYLOAD ||
      S->RxQCount >= CSM_PCNET_RXQ_SLOTS)
  {
    return CSM_FALSE;
  }
  CsmCopyMem (S->RxQData[S->RxQTail], Frame, Len);
  S->RxQLen[S->RxQTail] = (CSM_U16)Len;
  S->RxQTail            = (S->RxQTail + 1u) % CSM_PCNET_RXQ_SLOTS;
  S->RxQCount++;
  return CSM_TRUE;
}

CSM_U32
CsmPcnetTick (
  CSM_PCNET_STATE         *S,
  const CSM_NET_HOST_OPS  *Net,
  const CSM_NET_BUS_OPS   *Bus
  )
{
  CSM_U32  Delivered = 0u;
  CSM_U32  Step;

  if (!S || !Bus || !Bus->DmaRead || !Bus->DmaWrite) {
    return 0u;
  }

  // Poll TX ring periodically unless driver disabled auto-poll via CSR4.TXDPOLL
  if ((S->Csr[0] & PCNET_CSR0_TXON) != 0u &&
      (S->Csr[4] & PCNET_CSR4_TXDPOLL) == 0u)
  {
    PcnetTransmit (S, Net, Bus);
  }

  // Drain internal RX FIFO and host NetRx into guest RX ring (bounded burst)
  if ((S->Csr[0] & PCNET_CSR0_RXON) != 0u && S->RxRingLen > 0u) {
    for (Step = 0u; Step < CSM_PCNET_MAX_RX_BURST; Step++) {
      CSM_U8   PeekDesc[16];
      CSM_U32  PeekAddr = 0u;
      CSM_U32  PeekCap  = 0u;
      CSM_U8   Frame[CSM_PCNET_MAX_FRAME_SIZE];
      CSM_U32  Len      = 0u;

      // Peek current RX descriptor OWN before consuming from host NetRx
      if (!PcnetRxDescOwned (S, Bus, S->RxCur, PeekDesc, &PeekAddr, &PeekCap)) {
        break;
      }

      if (!PcnetPopRxFifo (S, Frame, CSM_PCNET_ETH_MAX_PAYLOAD, &Len)) {
        if (!Net || !Net->NetRx) {
          break;
        }
        Len = Net->NetRx (Net->Ctx, Frame, CSM_PCNET_ETH_MAX_PAYLOAD);
        if (Len == 0u) {
          break;
        }
      }

      if (Len < 14u || Len > CSM_PCNET_ETH_MAX_PAYLOAD) {
        S->StatRxDrops++;
        continue;
      }
      if (!PcnetAcceptRxFrame (S, Frame, Len)) {
        continue;
      }
      if (PcnetDeliverOneRx (S, Bus, Frame, Len)) {
        Delivered++;
      } else {
        break;
      }
    }
  }

  PcnetUpdateIrq (S, Bus);
  return Delivered;
}

#endif  // AURORA_CSM_ENABLE_PCNET
