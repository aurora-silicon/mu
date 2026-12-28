/** @file
  Aurora CSM - Optional AMD PCnet-PCI (Am79C970, PCI 1022:2000) Ethernet NIC
  backed by CSM_NET_HOST_OPS Tx/Rx callbacks for Windows 95 in-box pcntn3.vxd.

  Compiled ONLY when AURORA_CSM_ENABLE_PCNET is defined.
  Freestanding dual-compiled module (UEFI CLANGPDB & AURORA_CSM_HOST);
  zero libc dependencies, fixed-size embeddable state, bounded rings & DMA.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#ifndef AURORA_CSM_PCNET_H_
#define AURORA_CSM_PCNET_H_

#ifdef AURORA_CSM_ENABLE_PCNET

#include "AuroraCsmNetPxe.h"

#ifndef AURORA_CSM_PCNET_DEFAULT
#define AURORA_CSM_PCNET_DEFAULT 0
#endif

// ---------------------------------------------------------------------------
// PCI / PIO / MMIO / IRQ Constants (AMD Am79C970 PCnet-PCI at 00:03.0)
// ---------------------------------------------------------------------------
#define CSM_PCI_DEV_PCNET          CSM_PCI_DEV_E1000       // 0x03u (replaces e1000 when enabled)
#define CSM_PCI_FN_PCNET           CSM_PCI_FN_E1000        // 0x00u
#define CSM_PCI_VEN_AMD            0x1022u
#define CSM_PCI_DID_PCNET_PCI      0x2000u
#define CSM_PCI_REV_PCNET_PCI      0x02u                   // Matches Win95 NETAMD.INF REV_02
#define CSM_PCI_SUBVEN_PCNET       0x1022u
#define CSM_PCI_SUBDID_PCNET       0x2000u

#define CSM_PIO_PCNET_BASE         CSM_PIO_E1000_BASE      // 0xC080u (32-byte I/O BAR0)
#define CSM_PIO_PCNET_SIZE         0x0020u
#define CSM_GPA_PCNET_MMIO_BASE    CSM_GPA_E1000_MMIO_BASE // 0xFEB80000ULL (32-byte MMIO BAR1)
#define CSM_GPA_PCNET_MMIO_SIZE    0x00000020ULL
#define CSM_IRQ_PCNET              CSM_IRQ_E1000           // 11u (shared INTA# -> LNKB / GSI 11)

// Safety bounds for frames, rings, and per-poll burst limits
#define CSM_PCNET_MAX_FRAME_SIZE   1536u
#define CSM_PCNET_ETH_MIN_PAYLOAD  60u
#define CSM_PCNET_ETH_MAX_PAYLOAD  1514u
#define CSM_PCNET_FCS_SIZE         4u
#define CSM_PCNET_MAX_RING_LEN     512u
#define CSM_PCNET_MAX_TX_BURST     64u
#define CSM_PCNET_MAX_RX_BURST     16u
#define CSM_PCNET_MAX_RX_CHAIN     8u
#define CSM_PCNET_RXQ_SLOTS        16u
#define CSM_PCNET_MAX_DMA_CHUNK    2048u

// ---------------------------------------------------------------------------
// AMD PCnet-PCI Controller State (Fixed-Size, Embeddable)
// ---------------------------------------------------------------------------
typedef struct {
  CSM_U8   Mac[6];
  CSM_U8   Aprom[16];
  CSM_U8   Irq;
  CSM_BOOL IrqAsserted;
  CSM_BOOL DwioMode;

  CSM_U16  Rap;
  CSM_U16  Csr[128];
  CSM_U16  Bcr[32];

  // Decoded active Init Block & ring pointers
  CSM_BOOL Initialized;
  CSM_U16  Mode;
  CSM_U8   Padr[6];
  CSM_U8   Ladrf[8];
  CSM_U32  RxRingBase;
  CSM_U32  TxRingBase;
  CSM_U32  RxRingLen;      // Power of 2, bounded 1..CSM_PCNET_MAX_RING_LEN
  CSM_U32  TxRingLen;      // Power of 2, bounded 1..CSM_PCNET_MAX_RING_LEN
  CSM_U32  RxCur;
  CSM_U32  TxCur;

  // Multi-descriptor TX frame accumulator
  CSM_U8   TxAccum[CSM_PCNET_MAX_FRAME_SIZE];
  CSM_U32  TxAccumLen;
  CSM_BOOL TxInPacket;

  // Internal RX frame FIFO (loopback & externally injected frames)
  CSM_U8   RxQData[CSM_PCNET_RXQ_SLOTS][CSM_PCNET_MAX_FRAME_SIZE];
  CSM_U16  RxQLen[CSM_PCNET_RXQ_SLOTS];
  CSM_U32  RxQHead;
  CSM_U32  RxQTail;
  CSM_U32  RxQCount;

  // Operational & diagnostic counters
  CSM_U32  StatTxPackets;
  CSM_U32  StatRxPackets;
  CSM_U32  StatTxDrops;
  CSM_U32  StatRxDrops;
  CSM_U32  StatDmaErrors;
  CSM_U32  StatIrqsRaised;
  CSM_U32  StatResets;
  CSM_U32  StatInits;
} CSM_PCNET_STATE;

// ---------------------------------------------------------------------------
// Public API: AMD PCnet-PCI (Am79C970)
// ---------------------------------------------------------------------------
void     CsmPcnetInit(CSM_PCNET_STATE *S, const CSM_NET_HOST_OPS *Net, CSM_U8 Irq);
void     CsmPcnetReset(CSM_PCNET_STATE *S, const CSM_NET_HOST_OPS *Net, const CSM_NET_BUS_OPS *Bus);
void     CsmPcnetSetIrqLine(CSM_PCNET_STATE *S, const CSM_NET_BUS_OPS *Bus, CSM_U8 NewIrq);

CSM_U32  CsmPcnetIoRead(CSM_PCNET_STATE *S, const CSM_NET_HOST_OPS *Net,
                        const CSM_NET_BUS_OPS *Bus, CSM_U16 Off, CSM_U32 Size);
void     CsmPcnetIoWrite(CSM_PCNET_STATE *S, const CSM_NET_HOST_OPS *Net,
                         const CSM_NET_BUS_OPS *Bus, CSM_U16 Off, CSM_U32 Size, CSM_U32 Val);

CSM_U32  CsmPcnetMmioRead(CSM_PCNET_STATE *S, const CSM_NET_HOST_OPS *Net,
                          const CSM_NET_BUS_OPS *Bus, CSM_U32 Off, CSM_U32 Size);
void     CsmPcnetMmioWrite(CSM_PCNET_STATE *S, const CSM_NET_HOST_OPS *Net,
                           const CSM_NET_BUS_OPS *Bus, CSM_U32 Off, CSM_U32 Size, CSM_U32 Val);

// Periodic device tick: polls TX (if TXDPOLL=0) and drains host NetRx / internal FIFO into guest RX ring.
// Returns number of RX frames delivered to guest RAM.
CSM_U32  CsmPcnetTick(CSM_PCNET_STATE *S, const CSM_NET_HOST_OPS *Net,
                      const CSM_NET_BUS_OPS *Bus);

// Directly injects a raw Ethernet II frame into the PCnet internal RX FIFO.
CSM_BOOL CsmPcnetInjectRx(CSM_PCNET_STATE *S, const CSM_U8 *Frame, CSM_U32 Len);

#endif  // AURORA_CSM_ENABLE_PCNET
#endif  // AURORA_CSM_PCNET_H_
