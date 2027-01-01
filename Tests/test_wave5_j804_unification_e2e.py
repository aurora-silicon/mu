#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""
End-to-end host verification for Wave 5: Full J804/M6 De-Hardcoding & Unification.

Failure modes enumerated before implementation:
  M1-M4:  Static J804 MESA.asl / IsStaticMesaSsdt() / StaticMesaTableInstalled /
          J804_MEDIA_CAP_MESA remnants, or AuraInstallMesaTable() still conditional.
  G1-G5:  Legacy split GPU.asl (AURA815G/AURA8152) or PcdAppleJ804UnifiedDisplay
          remnants, accidental removal of unified GPUF.asl (AURA815F/AURA8151),
          or AuraBoardGpuTableAdmitted() rejecting valid J804 GPUF.asl.
  P1-P6:  Legacy MacBookPro2026Pkg carrier fork / T8152 J804_* / J804_M1 /
          J804_WINDOWS_* / FD marker remnants, MacBookPro2026 not unified to
          shape-7, or MacBookPro2026Pkg.dec referencing deleted Include/.
  U1-U5:  AppleUartSerialPortLib routing T8152 Samsung vUART (0x331200000) to
          DockChannel offsets, breaking native DockChannel (0x30812c000 or
          J873_NATIVE), regressing non-T8152 SoCs, wrong write return count,
          or unmasking previously masked interrupts in SerialPortWrite().
  B1-B5:  AuraUsbAcpiPublisher J804 row missing _HID AURAUSBC / _CID AURA6038 or
          still requiring legacy aura,windows-usb-j804-v1; BuildDynamicUsbBoardFromAdt()
          missing T8152 axi2af at reg[3] (RegIdx >= 4 bug) or confusing reg[3]
          CoreBase with axi2af.
  R1-R8:  T8152FamilyPkg/MemoryInitPeiLib rejecting >24 GiB RAM (>0x1059d600000),
          missing/undersizing 8 MiB MTP carveout, reserving phantom desktop MTP,
          accepting malformed policy or overlapping boot/MTP handoff, missing or
          overlapping unconditional T8152 MMIO ranges, or breaking cpm-impl-reg /
          appended ramdisk reservations.
  C1-C5:  AcpiMediaBatteryPublisher failing to detect T8152 laptop battery via
          /arm-io/mtp with redacted product-name or false-positiving on desktop;
          stale 0x8152/J804 bypasses remaining in DeviceBootManagerLib.c,
          AuroraBios.c, AuroraMtpInput.{c,h}, or AppleAicV2Dxe.c.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

MU_ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# Host harness 1: AppleUartSerialPortLib.c (ASan + UBSan)
# ---------------------------------------------------------------------------
UART_HOST_H = r'''
#ifndef UART_HOST_H_
#define UART_HOST_H_
#define APPLE_UART_HOST_TEST 1
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint8_t  UINT8;
typedef uint16_t UINT16;
typedef uint32_t UINT32;
typedef uint64_t UINT64;
typedef size_t   UINTN;
typedef int64_t  INTN;
typedef bool     BOOLEAN;
typedef void     VOID;
typedef uint64_t EFI_STATUS;
typedef uint64_t RETURN_STATUS;
typedef int      EFI_PARITY_TYPE;
typedef int      EFI_STOP_BITS_TYPE;

#define IN
#define OUT
#define OPTIONAL
#define CONST const
#define STATIC static
#define EFIAPI
#define TRUE true
#define FALSE false
#define EFI_SUCCESS 0ULL
#define RETURN_SUCCESS 0ULL
#define RETURN_INVALID_PARAMETER 0x8000000000000002ULL
#define EFI_SERIAL_OUTPUT_BUFFER_EMPTY 0x00004000U
#define EFI_SERIAL_INPUT_BUFFER_EMPTY  0x00008000U

extern UINT64  HostPcd_PcdAppleUartBase;
extern BOOLEAN HostPcd_PcdAppleUartMmioEnabled;
extern UINT64  HostPcd_PcdUartDefaultBaudRate;
extern UINT8   HostPcd_PcdUartDefaultDataBits;
extern UINT8   HostPcd_PcdUartDefaultParity;
extern UINT8   HostPcd_PcdUartDefaultStopBits;

#define FixedPcdGet64(x)   (HostPcd_##x)
#define FixedPcdGet8(x)    (HostPcd_##x)
#define FixedPcdGetBool(x) (HostPcd_##x)

UINT32 MmioRead32(UINTN Address);
UINT32 MmioWrite32(UINTN Address, UINT32 Value);
BOOLEAN ArmGetInterruptState(VOID);
VOID ArmDisableInterrupts(VOID);
VOID ArmEnableInterrupts(VOID);

EFI_STATUS EFIAPI SerialPortInitialize(VOID);
UINTN EFIAPI SerialPortWrite(IN UINT8 *Buffer, IN UINTN NumberOfBytes);
UINTN EFIAPI SerialPortRead(OUT UINT8 *Buffer, IN UINTN NumberOfBytes);
BOOLEAN EFIAPI SerialPortPoll(VOID);
#endif
'''

UART_HARNESS_C = r'''
#include "uart_host.h"
#include <Library/AppleUartSerialPortLib.h>

UINT64  HostPcd_PcdAppleUartBase        = 0x331200000ULL;
BOOLEAN HostPcd_PcdAppleUartMmioEnabled = TRUE;
UINT64  HostPcd_PcdUartDefaultBaudRate  = 115200ULL;
UINT8   HostPcd_PcdUartDefaultDataBits  = 8;
UINT8   HostPcd_PcdUartDefaultParity    = 1;
UINT8   HostPcd_PcdUartDefaultStopBits  = 1;

typedef struct {
  UINTN  addr;
  UINT32 val;
  bool   is_write;
} MMIO_OP;

static MMIO_OP g_ops[512];
static size_t  g_op_cnt;
static bool    g_irq_enabled;
static bool    g_samsung_rx_ready;
static UINT8   g_samsung_rx_byte;
static bool    g_dc_rx_ready;
static UINT8   g_dc_rx_byte;

static void reset_log(void) {
  g_op_cnt = 0;
  g_samsung_rx_ready = false;
  g_dc_rx_ready = false;
}

BOOLEAN ArmGetInterruptState(VOID) { return g_irq_enabled; }
VOID ArmDisableInterrupts(VOID) { g_irq_enabled = false; }
VOID ArmEnableInterrupts(VOID) { g_irq_enabled = true; }

UINT32 MmioRead32(UINTN Address) {
  UINT32 v = 0;
  UINT64 off = Address - HostPcd_PcdAppleUartBase;
  if (off == UART_TRANSFER_STATUS) {
    v = UART_TRANSFER_STATUS_TXE | UART_TRANSFER_STATUS_TXBE;
    if (g_samsung_rx_ready) v |= UART_TRANSFER_STATUS_RXD;
  } else if (off == UART_RX_BYTE) {
    v = g_samsung_rx_byte;
    g_samsung_rx_ready = false;
  } else if (off == 0x14ULL) {
    v = 16; /* DockChannel TX free slots */
  } else if (off == 0x2cULL) {
    v = g_dc_rx_ready ? 1 : 0;
  } else if (off == 0x1cULL) {
    v = ((UINT32)g_dc_rx_byte) << 8;
    g_dc_rx_ready = false;
  }
  if (g_op_cnt < 512) {
    g_ops[g_op_cnt++] = (MMIO_OP){ Address, v, false };
  }
  return v;
}

UINT32 MmioWrite32(UINTN Address, UINT32 Value) {
  if (g_op_cnt < 512) {
    g_ops[g_op_cnt++] = (MMIO_OP){ Address, Value, true };
  }
  return Value;
}

static bool saw_op(UINT64 off, bool is_write, UINT32 val, bool check_val) {
  UINTN target = (UINTN)(HostPcd_PcdAppleUartBase + off);
  for (size_t i = 0; i < g_op_cnt; i++) {
    if (g_ops[i].addr == target && g_ops[i].is_write == is_write &&
        (!check_val || g_ops[i].val == val)) {
      return true;
    }
  }
  return false;
}

int main(void) {
  UINT8 msg[2] = { 'O', 'K' };
  UINT8 rx = 0;

#if defined(EXPECT_DOCKCHANNEL_FORCED)
  /* Explicit -DJ873_NATIVE=1 forces DockChannel even on non-0x30812c000 base */
  HostPcd_PcdAppleUartBase = 0x331200000ULL;
  reset_log();
  assert(SerialPortInitialize() == EFI_SUCCESS);
  assert(g_op_cnt == 0); /* preserves DockChannel setup */
  assert(SerialPortWrite(msg, 2) == 2);
  assert(saw_op(0x14ULL, false, 0, false));
  assert(saw_op(0x04ULL, true, 'O', true));
  assert(!saw_op(UART_TX_BYTE, true, 'O', true));
  g_dc_rx_ready = true; g_dc_rx_byte = 'Z';
  assert(SerialPortPoll() == TRUE);
  assert(SerialPortRead(&rx, 1) == 1 && rx == 'Z');
#else
  /* 1. T8152 unified Samsung vUART (0x331200000): must use Samsung offsets! */
  HostPcd_PcdAppleUartBase = 0x331200000ULL;
  HostPcd_PcdAppleUartMmioEnabled = TRUE;
  g_irq_enabled = false;
  reset_log();
  assert(SerialPortInitialize() == EFI_SUCCESS);
  assert(saw_op(UART_BAUD_RATE_CONFIG, true, 0, false));
  assert(SerialPortWrite(msg, 2) == 2);
  assert(saw_op(UART_TRANSFER_STATUS, false, 0, false));
  assert(saw_op(UART_TX_BYTE, true, 'O', true));
  assert(saw_op(UART_TX_BYTE, true, 'K', true));
  assert(!saw_op(0x14ULL, false, 0, false));
  assert(!saw_op(0x04ULL, true, 'O', true));
  /* Must preserve masked interrupt state across SerialPortWrite() */
  assert(g_irq_enabled == false);
  g_samsung_rx_ready = true; g_samsung_rx_byte = 'A';
  assert(SerialPortPoll() == TRUE);
  assert(saw_op(UART_TRANSFER_STATUS, false, 0, false));
  assert(!saw_op(0x2cULL, false, 0, false));
  assert(SerialPortRead(&rx, 1) == 1 && rx == 'A');
  assert(saw_op(UART_RX_BYTE, false, 0, false));

  /* Interrupts enabled before SerialPortWrite() must stay enabled afterwards */
  g_irq_enabled = true;
  reset_log();
  assert(SerialPortWrite(msg, 1) == 1);
  assert(g_irq_enabled == true);

  /* 2. Native DockChannel base (0x30812c000): must use DockChannel offsets! */
  HostPcd_PcdAppleUartBase = 0x30812c000ULL;
  reset_log();
  assert(SerialPortInitialize() == EFI_SUCCESS);
  assert(g_op_cnt == 0);
  assert(SerialPortWrite(msg, 2) == 2);
  assert(saw_op(0x14ULL, false, 0, false));
  assert(saw_op(0x04ULL, true, 'O', true));
  assert(saw_op(0x04ULL, true, 'K', true));
  assert(!saw_op(UART_TX_BYTE, true, 'O', true));
  g_dc_rx_ready = true; g_dc_rx_byte = 'Q';
  assert(SerialPortPoll() == TRUE);
  assert(saw_op(0x2cULL, false, 0, false));
  assert(SerialPortRead(&rx, 1) == 1 && rx == 'Q');
  assert(saw_op(0x1cULL, false, 0, false));

  /* 3. MMIO disabled: zero MMIO ops, full byte count returned */
  HostPcd_PcdAppleUartMmioEnabled = FALSE;
  reset_log();
  assert(SerialPortInitialize() == EFI_SUCCESS);
  assert(SerialPortWrite(msg, 2) == 2);
  assert(SerialPortPoll() == FALSE);
  assert(SerialPortRead(&rx, 1) == 0);
  assert(g_op_cnt == 0);
#endif

  printf("{\"suite\":\"apple-uart-serial-port\",\"result\":\"passed\"}\n");
  return 0;
}
'''


# ---------------------------------------------------------------------------
# Host harness 2: AuraUsbAcpiPublisher.c (J804 static + dynamic RegIdx >= 3)
# ---------------------------------------------------------------------------
USB_HOST_H = r'''
#ifndef USB_HOST_H_
#define USB_HOST_H_
#include <assert.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t   UINT8;
typedef uint16_t  UINT16;
typedef uint32_t  UINT32;
typedef uint64_t  UINT64;
typedef int32_t   INT32;
typedef uintptr_t UINTN;
typedef intptr_t  INTN;
typedef char      CHAR8;
typedef bool      BOOLEAN;
typedef void      VOID;
typedef void     *EFI_HANDLE;
typedef uint64_t  EFI_PHYSICAL_ADDRESS;
typedef UINTN     EFI_STATUS;
typedef struct { UINT32 Data1; UINT16 Data2; UINT16 Data3; UINT8 Data4[8]; } EFI_GUID;

#define IN
#define OUT
#define OPTIONAL
#define CONST const
#define STATIC static
#define EFIAPI
#define TRUE true
#define FALSE false
#define ENCODE_ERROR(x) ((EFI_STATUS)(((UINTN)1 << 63) | (x)))
#define EFI_SUCCESS 0
#define EFI_INVALID_PARAMETER ENCODE_ERROR(2)
#define EFI_UNSUPPORTED       ENCODE_ERROR(3)
#define EFI_NOT_READY         ENCODE_ERROR(6)
#define EFI_OUT_OF_RESOURCES  ENCODE_ERROR(9)
#define EFI_NOT_FOUND         ENCODE_ERROR(14)
#define EFI_ERROR(s)          ((INTN)(s) < 0)
#define MAX_UINT64            UINT64_MAX
#define EFI_PAGE_SIZE         0x1000ULL
#define EFI_SIZE_TO_PAGES(s)  (((s) + EFI_PAGE_SIZE - 1ULL) / EFI_PAGE_SIZE)
#define ARRAY_SIZE(a)         (sizeof(a) / sizeof((a)[0]))
#define STATIC_ASSERT(x, m)   _Static_assert(x, m)
#define CompareMem(a, b, n)   memcmp((a), (b), (n))
#define CopyMem(d, s, n)      memcpy((d), (s), (n))
#define ZeroMem(d, n)         memset((d), 0, (n))
#define DEBUG_INIT 1
#define DEBUG_WARN 2
#define DEBUG_INFO 4
#define DEBUG_ERROR 8
#define DEBUG(x) ((void)0)

typedef enum { AllocateAnyPages } EFI_ALLOCATE_TYPE;
typedef enum { EfiReservedMemoryType } EFI_MEMORY_TYPE;

typedef struct {
  UINT32 Signature;
  UINT32 Length;
  UINT8  Revision;
  UINT8  Checksum;
  UINT8  OemId[6];
  UINT64 OemTableId;
  UINT32 OemRevision;
  UINT32 CreatorId;
  UINT32 CreatorRevision;
} EFI_ACPI_DESCRIPTION_HEADER;

typedef struct EFI_ACPI_TABLE_PROTOCOL EFI_ACPI_TABLE_PROTOCOL;
struct EFI_ACPI_TABLE_PROTOCOL {
  EFI_STATUS (EFIAPI *InstallAcpiTable)(EFI_ACPI_TABLE_PROTOCOL *, VOID *, UINTN, UINTN *);
  EFI_STATUS (EFIAPI *UninstallAcpiTable)(EFI_ACPI_TABLE_PROTOCOL *, UINTN);
};

typedef struct {
  EFI_STATUS (EFIAPI *AllocatePages)(EFI_ALLOCATE_TYPE, EFI_MEMORY_TYPE, UINTN, EFI_PHYSICAL_ADDRESS *);
  EFI_STATUS (EFIAPI *FreePages)(EFI_PHYSICAL_ADDRESS, UINTN);
  EFI_STATUS (EFIAPI *InstallMultipleProtocolInterfaces)(EFI_HANDLE *, ...);
} HOST_BS;
extern HOST_BS *gBS;
extern EFI_GUID gAuroraUsb4PolicyProtocolGuid;

typedef struct HOST_DT_NODE dt_node_t;
dt_node_t *dt_get(const char *Name);
dt_node_t *dt_find(dt_node_t *Node, const char *Name);
void      *dt_prop(dt_node_t *Node, const char *Key, UINTN *Len);
void      *dt_node_prop(dt_node_t *Node, const char *Key, UINTN *Len);
void      *dt_get_prop(const char *Device, const char *Prop, UINTN *Len);
UINT32     dt_get_u32(const char *Device, const char *Prop, UINT32 Def);
UINT64     dt_get_u64(const char *Device, const char *Prop, UINT64 Def);
int        dt_node_reg(dt_node_t *Node, UINT32 Index, UINT64 *Base, UINT64 *Size);

EFI_STATUS AppleAnsPmgrResolveDomainEx(CONST CHAR8 *Tag, CONST CHAR8 *Domain, BOOLEAN Quiet, UINT64 *OutAddr);
UINT32 CalculateCrc32(VOID *Data, UINTN DataSize);
VOID *AllocateReservedPages(UINTN Pages);
VOID *WriteBackDataCacheRange(VOID *Address, UINTN Length);
VOID *WriteBackInvalidateDataCacheRange(VOID *Address, UINTN Length);
UINTN AsciiSPrint(CHAR8 *Buf, UINTN Size, CONST CHAR8 *Fmt, ...);
UINTN AsciiStrLen(CONST CHAR8 *S);
INTN  AsciiStrCmp(CONST CHAR8 *A, CONST CHAR8 *B);
INTN  AsciiStriCmp(CONST CHAR8 *A, CONST CHAR8 *B);
INTN  AsciiStrnCmp(CONST CHAR8 *A, CONST CHAR8 *B, UINTN N);
VOID *AllocatePool(UINTN Size);
VOID  FreePool(VOID *Buf);

typedef VOID *AML_ROOT_NODE_HANDLE;
typedef VOID *AML_OBJECT_NODE_HANDLE;
typedef enum { AmlMemoryNonCacheable, AmlMemoryCacheable } AML_MEMORY_ATTRIBUTES_MEM;
typedef enum { AmlAddressRangeMemory } AML_MEMORY_ATTRIBUTES_MTP;
EFI_STATUS AmlCodeGenDefinitionBlock(CONST CHAR8 *, CONST CHAR8 *, CONST CHAR8 *, UINT32, AML_ROOT_NODE_HANDLE *);
EFI_STATUS AmlCodeGenScope(CONST CHAR8 *, AML_ROOT_NODE_HANDLE, AML_OBJECT_NODE_HANDLE *);
EFI_STATUS AmlCodeGenDevice(CONST CHAR8 *, AML_OBJECT_NODE_HANDLE, AML_OBJECT_NODE_HANDLE *);
EFI_STATUS AmlCodeGenNameString(CONST CHAR8 *, CONST CHAR8 *, AML_OBJECT_NODE_HANDLE, AML_OBJECT_NODE_HANDLE *);
EFI_STATUS AmlCodeGenNameInteger(CONST CHAR8 *, UINT64, AML_OBJECT_NODE_HANDLE, AML_OBJECT_NODE_HANDLE *);
EFI_STATUS AmlCodeGenNameResourceTemplate(CONST CHAR8 *, AML_OBJECT_NODE_HANDLE, AML_OBJECT_NODE_HANDLE *);
EFI_STATUS AmlCodeGenRdQWordMemory(BOOLEAN, BOOLEAN, BOOLEAN, BOOLEAN, AML_MEMORY_ATTRIBUTES_MEM, BOOLEAN, UINT64, UINT64, UINT64, UINT64, UINT64, UINT8, CONST CHAR8 *, AML_MEMORY_ATTRIBUTES_MTP, BOOLEAN, AML_OBJECT_NODE_HANDLE, AML_OBJECT_NODE_HANDLE *);
EFI_STATUS AmlCodeGenRdInterrupt(BOOLEAN, BOOLEAN, BOOLEAN, BOOLEAN, UINT32 *, UINT8, AML_OBJECT_NODE_HANDLE, AML_OBJECT_NODE_HANDLE *);
EFI_STATUS AmlCodeGenNamePackage(CONST CHAR8 *, AML_OBJECT_NODE_HANDLE, AML_OBJECT_NODE_HANDLE *);
EFI_STATUS AmlAddDeviceDataDescriptorPackage(CONST EFI_GUID *, AML_OBJECT_NODE_HANDLE, AML_OBJECT_NODE_HANDLE *);
EFI_STATUS AmlAddNameIntegerPackage(CONST CHAR8 *, UINT64, AML_OBJECT_NODE_HANDLE);
EFI_STATUS AmlSerializeDefinitionBlock(AML_ROOT_NODE_HANDLE, EFI_ACPI_DESCRIPTION_HEADER **);
EFI_STATUS AmlDeleteTree(AML_ROOT_NODE_HANDLE);
#endif
'''

USB_HARNESS_C = r'''
#include <strings.h>
#include "usb_host.h"
#include "usb_pub_unit.inc"

EFI_GUID gAuroraUsb4PolicyProtocolGuid = { 0 };

static void  *g_res_allocs[16];
static size_t g_res_alloc_cnt;

VOID *AllocateReservedPages(UINTN Pages) {
  void *p = aligned_alloc(4096, Pages * 4096);
  assert(p != NULL);
  memset(p, 0, Pages * 4096);
  if (g_res_alloc_cnt < 16) g_res_allocs[g_res_alloc_cnt++] = p;
  return p;
}
VOID *WriteBackInvalidateDataCacheRange(VOID *Addr, UINTN Len) { (void)Len; return Addr; }
INTN  AsciiStriCmp(CONST CHAR8 *A, CONST CHAR8 *B) { return strcasecmp(A, B); }

static EFI_STATUS EFIAPI MockAllocPages(EFI_ALLOCATE_TYPE T, EFI_MEMORY_TYPE M, UINTN Pages, EFI_PHYSICAL_ADDRESS *Addr) {
  (void)T; (void)M;
  void *p = aligned_alloc(4096, Pages * 4096);
  assert(p != NULL);
  memset(p, 0, Pages * 4096);
  *Addr = (EFI_PHYSICAL_ADDRESS)(UINTN)p;
  return EFI_SUCCESS;
}
static EFI_STATUS EFIAPI MockFreePages(EFI_PHYSICAL_ADDRESS Addr, UINTN Pages) {
  (void)Pages; free((void *)(UINTN)Addr); return EFI_SUCCESS;
}
static EFI_STATUS EFIAPI MockInstallProt(EFI_HANDLE *H, ...) { (void)H; return EFI_SUCCESS; }
static HOST_BS g_bs = { MockAllocPages, MockFreePages, MockInstallProt };
HOST_BS *gBS = &g_bs;

UINT32 CalculateCrc32(VOID *Data, UINTN Len) { (void)Data; (void)Len; return 0x12345678U; }
VOID *WriteBackDataCacheRange(VOID *Addr, UINTN Len) { (void)Len; return Addr; }
VOID *AllocatePool(UINTN Sz) { return calloc(1, Sz ? Sz : 1); }
VOID  FreePool(VOID *Buf) { free(Buf); }
UINTN AsciiStrLen(CONST CHAR8 *S) { return strlen(S); }
INTN  AsciiStrCmp(CONST CHAR8 *A, CONST CHAR8 *B) { return strcmp(A, B); }
INTN  AsciiStrnCmp(CONST CHAR8 *A, CONST CHAR8 *B, UINTN N) { return strncmp(A, B, N); }
UINTN AsciiSPrint(CHAR8 *Buf, UINTN Size, CONST CHAR8 *Fmt, ...) {
  char fixed[256];
  size_t j = 0;
  for (size_t i = 0; Fmt[i] && j + 2 < sizeof(fixed); i++) {
    if (Fmt[i] == '%' && Fmt[i + 1] == 'a') { fixed[j++] = '%'; fixed[j++] = 's'; i++; }
    else fixed[j++] = Fmt[i];
  }
  fixed[j] = 0;
  va_list ap; va_start(ap, Fmt);
  int n = vsnprintf(Buf, Size, fixed, ap);
  va_end(ap);
  return n < 0 ? 0 : (UINTN)n;
}

/* Capture emitted AML names, memory windows, and installed SSDTs */
typedef struct {
  char   oem_tid[16];
  char   dev_name[16];
  char   hid[16];
  char   cid[16];
  UINT64 mem_base[64];
  UINT64 mem_len[64];
  size_t mem_cnt;
} CAPTURED_SSDT;

static CAPTURED_SSDT g_cur;
static CAPTURED_SSDT g_installed[8];
static size_t        g_installed_cnt;

static void reset_capture(void) {
  memset(&g_cur, 0, sizeof(g_cur));
  memset(g_installed, 0, sizeof(g_installed));
  g_installed_cnt = 0;
}

EFI_STATUS AmlCodeGenDefinitionBlock(CONST CHAR8 *Sig, CONST CHAR8 *Oem, CONST CHAR8 *Tid, UINT32 Rev, AML_ROOT_NODE_HANDLE *Root) {
  (void)Sig; (void)Oem; (void)Rev;
  memset(&g_cur, 0, sizeof(g_cur));
  snprintf(g_cur.oem_tid, sizeof(g_cur.oem_tid), "%s", Tid);
  *Root = (VOID *)1;
  return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenScope(CONST CHAR8 *S, AML_ROOT_NODE_HANDLE R, AML_OBJECT_NODE_HANDLE *Out) {
  (void)S; (void)R; *Out = (VOID *)1; return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenDevice(CONST CHAR8 *Name, AML_OBJECT_NODE_HANDLE P, AML_OBJECT_NODE_HANDLE *Out) {
  (void)P;
  snprintf(g_cur.dev_name, sizeof(g_cur.dev_name), "%s", Name);
  *Out = (VOID *)1;
  return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenNameString(CONST CHAR8 *Name, CONST CHAR8 *Val, AML_OBJECT_NODE_HANDLE P, AML_OBJECT_NODE_HANDLE *Out) {
  (void)P;
  if (!strcmp(Name, "_HID")) snprintf(g_cur.hid, sizeof(g_cur.hid), "%s", Val);
  if (!strcmp(Name, "_CID")) snprintf(g_cur.cid, sizeof(g_cur.cid), "%s", Val);
  if (Out) *Out = (VOID *)1;
  return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenNameInteger(CONST CHAR8 *N, UINT64 V, AML_OBJECT_NODE_HANDLE P, AML_OBJECT_NODE_HANDLE *O) {
  (void)N; (void)V; (void)P; if (O) *O = (VOID *)1; return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenNameResourceTemplate(CONST CHAR8 *N, AML_OBJECT_NODE_HANDLE P, AML_OBJECT_NODE_HANDLE *O) {
  (void)N; (void)P; *O = (VOID *)1; return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenRdQWordMemory(BOOLEAN a, BOOLEAN b, BOOLEAN c, BOOLEAN d, AML_MEMORY_ATTRIBUTES_MEM e, BOOLEAN f,
                                   UINT64 g, UINT64 Min, UINT64 Max, UINT64 j, UINT64 Len, UINT8 l, CONST CHAR8 *m,
                                   AML_MEMORY_ATTRIBUTES_MTP n, BOOLEAN o, AML_OBJECT_NODE_HANDLE p, AML_OBJECT_NODE_HANDLE *q) {
  (void)a; (void)b; (void)c; (void)d; (void)e; (void)f; (void)g; (void)Max; (void)j; (void)l; (void)m; (void)n; (void)o; (void)p;
  if (q) *q = (VOID *)1;
  if (g_cur.mem_cnt < 64) {
    g_cur.mem_base[g_cur.mem_cnt] = Min;
    g_cur.mem_len[g_cur.mem_cnt]  = Len;
    g_cur.mem_cnt++;
  }
  return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenRdInterrupt(BOOLEAN a, BOOLEAN b, BOOLEAN c, BOOLEAN d, UINT32 *e, UINT8 f, AML_OBJECT_NODE_HANDLE g, AML_OBJECT_NODE_HANDLE *h) {
  (void)a; (void)b; (void)c; (void)d; (void)e; (void)f; (void)g; if (h) *h = (VOID *)1; return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenNamePackage(CONST CHAR8 *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c) {
  (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS;
}
EFI_STATUS AmlAddDeviceDataDescriptorPackage(CONST EFI_GUID *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c) {
  (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS;
}
EFI_STATUS AmlAddNameIntegerPackage(CONST CHAR8 *a, UINT64 b, AML_OBJECT_NODE_HANDLE c) {
  (void)a; (void)b; (void)c; return EFI_SUCCESS;
}
EFI_STATUS AmlSerializeDefinitionBlock(AML_ROOT_NODE_HANDLE R, EFI_ACPI_DESCRIPTION_HEADER **Out) {
  (void)R;
  *Out = calloc(1, sizeof(EFI_ACPI_DESCRIPTION_HEADER));
  (*Out)->Length = sizeof(EFI_ACPI_DESCRIPTION_HEADER);
  return EFI_SUCCESS;
}
EFI_STATUS AmlDeleteTree(AML_ROOT_NODE_HANDLE R) { (void)R; return EFI_SUCCESS; }

static EFI_STATUS EFIAPI MockInstallAcpi(EFI_ACPI_TABLE_PROTOCOL *T, VOID *Buf, UINTN Sz, UINTN *H) {
  (void)T; (void)Buf; (void)Sz;
  if (g_installed_cnt < 8) {
    g_installed[g_installed_cnt++] = g_cur;
  }
  *H = g_installed_cnt;
  return EFI_SUCCESS;
}
static EFI_STATUS EFIAPI MockUninstallAcpi(EFI_ACPI_TABLE_PROTOCOL *T, UINTN H) {
  (void)T; (void)H; return EFI_SUCCESS;
}

/* Synthetic ADT supporting both static J804 and dynamic T8152 (axi2af @ reg[3]) */
struct HOST_DT_NODE { const char *name; };
static struct HOST_DT_NODE n_chosen = {"/chosen"}, n_spmi0 = {"/arm-io/nub-spmi-a0"},
  n_spmi1 = {"/arm-io/nub-spmi-a1"}, n_phy1 = {"atc-phy1"}, n_drd1 = {"usb-drd1"},
  n_phy3 = {"atc-phy3"}, n_drd3 = {"usb-drd3"};

typedef struct {
  UINT32 chip_id;
  UINT32 board_id;
  bool   core_at_reg3; /* negative edge case: reg[2] unaligned, CoreBase at reg[3] */
} USB_MOCK;
static USB_MOCK U;

dt_node_t *dt_get(const char *Name) {
  if (!strcmp(Name, "/chosen")) return &n_chosen;
  if (!strcmp(Name, "/arm-io/nub-spmi-a0")) return &n_spmi0;
  if (!strcmp(Name, "/arm-io/nub-spmi-a1")) return &n_spmi1;
  if (!strcmp(Name, "atc-phy1") || !strcmp(Name, "/arm-io/atc-phy1")) return &n_phy1;
  if (!strcmp(Name, "usb-drd1") || !strcmp(Name, "/arm-io/usb-drd1")) return &n_drd1;
  if (!strcmp(Name, "atc-phy3") || !strcmp(Name, "/arm-io/atc-phy3")) return &n_phy3;
  if (!strcmp(Name, "usb-drd3") || !strcmp(Name, "/arm-io/usb-drd3")) return &n_drd3;
  return NULL;
}
dt_node_t *dt_find(dt_node_t *N, const char *Name) { (void)N; (void)Name; return NULL; }

static UINT32 g_spmi0_irqs[2] = { 681, 682 };
static UINT32 g_spmi1_irqs[2] = { 683, 684 };
static UINT32 g_dummy_tun[3]  = { 0, 0, 0 };

void *dt_prop(dt_node_t *Node, const char *Key, UINTN *Len) {
  if (Node == &n_chosen) {
    if (!strcmp(Key, "chip-id"))  { *Len = 4; return &U.chip_id; }
    if (!strcmp(Key, "board-id")) { *Len = 4; return &U.board_id; }
    /* Deliberately DO NOT expose aura,windows-usb-j804-v1! */
    return NULL;
  }
  if (Node == &n_spmi0 && !strcmp(Key, "interrupts")) { *Len = sizeof(g_spmi0_irqs); return g_spmi0_irqs; }
  if (Node == &n_spmi1 && !strcmp(Key, "interrupts")) { *Len = sizeof(g_spmi1_irqs); return g_spmi1_irqs; }
  if ((Node == &n_phy1 || Node == &n_phy3) && !strcmp(Key, "tunable_ATCAXI2AF_LIOA_IOA")) {
    *Len = sizeof(g_dummy_tun); return g_dummy_tun;
  }
  return NULL;
}
void *dt_node_prop(dt_node_t *N, const char *K, UINTN *L) { return dt_prop(N, K, L); }
void *dt_get_prop(const char *Dev, const char *Prop, UINTN *Len) {
  dt_node_t *n = dt_get(Dev);
  return n ? dt_prop(n, Prop, Len) : NULL;
}
UINT32 dt_get_u32(const char *D, const char *P, UINT32 Def) { (void)D; (void)P; return Def; }
UINT64 dt_get_u64(const char *D, const char *P, UINT64 Def) { (void)D; (void)P; return Def; }

int dt_node_reg(dt_node_t *Node, UINT32 Index, UINT64 *Base, UINT64 *Size) {
  if (Node == &n_spmi0 && Index == 0) { *Base = 0x308908000ULL; *Size = 0x4000; return 0; }
  if (Node == &n_spmi1 && Index == 0) { *Base = 0x308A08000ULL; *Size = 0x4000; return 0; }
  if (Node == &n_phy1 || Node == &n_phy3) {
    UINT64 atc = (Node == &n_phy1) ? 0x408000000ULL : 0x410000000ULL;
    if (Index == 0) { *Base = atc + 0x02418000ULL; *Size = 0x4000; return 0; } /* usb2phy */
    if (Index == 1) { *Base = atc + 0x02448000ULL; *Size = 0x4000; return 0; } /* pipehandler */
    if (!U.core_at_reg3) {
      /* Real T8152 layout: CoreBase @ reg[2], axi2af @ reg[3] (only 4 reg entries!) */
      if (Index == 2) { *Base = atc + 0x03000000ULL; *Size = 0x58000; return 0; }
      if (Index == 3) { *Base = atc + 0x00000000ULL; *Size = 0x8000;  return 0; }
    } else {
      /* Edge case: reg[2] unaligned, CoreBase @ reg[3], NO axi2af below CoreBase */
      if (Index == 2) { *Base = atc + 0x02404000ULL; *Size = 0x4000;  return 0; }
      if (Index == 3) { *Base = atc + 0x03000000ULL; *Size = 0x58000; return 0; }
    }
    return -1;
  }
  if (Node == &n_drd1 || Node == &n_drd3) {
    UINT64 atc = (Node == &n_drd1) ? 0x408000000ULL : 0x410000000ULL;
    if (Index == 1) { *Base = atc + 0x02440000ULL; *Size = 0x4000; return 0; } /* drd_cfg */
    if (Index == 5) { *Base = atc + 0x02410000ULL; *Size = 0x4000; return 0; } /* usb2_evt (T8152!) */
    return -1;
  }
  return -1;
}

EFI_STATUS AppleAnsPmgrResolveDomainEx(CONST CHAR8 *Tag, CONST CHAR8 *Dom, BOOLEAN Quiet, UINT64 *Out) {
  (void)Tag; (void)Quiet;
  if (!strcmp(Dom, "ATC1_USB_AON"))   { *Out = 0x308290120ULL; return EFI_SUCCESS; }
  if (!strcmp(Dom, "ATC1_USB"))       { *Out = 0x308290128ULL; return EFI_SUCCESS; }
  if (!strcmp(Dom, "ATC3_USB_AON"))   { *Out = 0x308290160ULL; return EFI_SUCCESS; }
  if (!strcmp(Dom, "ATC3_USB"))       { *Out = 0x308290168ULL; return EFI_SUCCESS; }
  if (!strcmp(Dom, "ATC1_COMMON"))    { *Out = 0x300700968ULL; return EFI_SUCCESS; }
  if (!strcmp(Dom, "ATC3_COMMON"))    { *Out = 0x300700988ULL; return EFI_SUCCESS; }
  return EFI_NOT_FOUND;
}

static bool has_mem(const CAPTURED_SSDT *s, UINT64 base) {
  for (size_t i = 0; i < s->mem_cnt; i++) {
    if (s->mem_base[i] == base) return true;
  }
  return false;
}

int main(void) {
  EFI_ACPI_TABLE_PROTOCOL acpi = { MockInstallAcpi, MockUninstallAcpi };

  /* 1. Static J804 (0x8152 / 0x22) without aura,windows-usb-j804-v1:
   *    must emit TYPC with _HID "AURAUSBC" and _CID "AURA6038"! */
  memset(&U, 0, sizeof(U));
  U.chip_id = 0x8152U; U.board_id = 0x22U;
  reset_capture();
  assert(AuraInstallUsbTables(&acpi) == EFI_SUCCESS);
  assert(g_installed_cnt >= 1);
  assert(!strcmp(g_installed[0].oem_tid, "J804TYPC"));
  assert(!strcmp(g_installed[0].hid, "AURAUSBC"));
  assert(!strcmp(g_installed[0].cid, "AURA6038"));

  /* 2. Dynamic M6-class SoC (unlisted ChipId 0x6060 / BoardId 0x99) with axi2af at reg[3]:
   *    must synthesize ADTTYPC0 with axi2af=0x408000000 and 0x410000000! */
  memset(&U, 0, sizeof(U));
  U.chip_id = 0x6060U; U.board_id = 0x99U; U.core_at_reg3 = false;
  reset_capture();
  assert(AuraInstallUsbTables(&acpi) == EFI_SUCCESS);
  assert(g_installed_cnt == 1);
  assert(!strcmp(g_installed[0].oem_tid, "ADTTYPC0"));
  assert(!strcmp(g_installed[0].hid, "AURAUSBC"));
  assert(!strcmp(g_installed[0].cid, "AURA6038"));
  assert(has_mem(&g_installed[0], 0x408000000ULL)); /* port 1 axi2af @ reg[3] */
  assert(has_mem(&g_installed[0], 0x410000000ULL)); /* port 3 axi2af @ reg[3] */
  assert(has_mem(&g_installed[0], 0x40A410000ULL)); /* port 1 usb2_evt @ drd reg[5] */
  assert(has_mem(&g_installed[0], 0x412410000ULL)); /* port 3 usb2_evt @ drd reg[5] */

  /* 3. Negative edge case: CoreBase at reg[3], no axi2af < CoreBase -> must not
   *    mis-select CoreBase as axi2af (Rb < CoreBase rejects it cleanly). */
  memset(&U, 0, sizeof(U));
  U.chip_id = 0x6060U; U.board_id = 0x99U; U.core_at_reg3 = true;
  reset_capture();
  assert(AuraInstallUsbTables(&acpi) == EFI_NOT_FOUND);
  assert(g_installed_cnt == 0);

  for (size_t i = 0; i < g_res_alloc_cnt; i++) free(g_res_allocs[i]);
  printf("{\"suite\":\"aura-usb-j804-and-reg3\",\"result\":\"passed\"}\n");
  return 0;
}
'''


# ---------------------------------------------------------------------------
# Host harness 3: T8152FamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.c
# ---------------------------------------------------------------------------
T8152_MEM_HOST_H = r'''
#ifndef T8152_MEM_HOST_H_
#define T8152_MEM_HOST_H_
#include <assert.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t  UINT8;
typedef uint16_t UINT16;
typedef uint32_t UINT32;
typedef uint64_t UINT64;
typedef int32_t  INT32;
typedef int64_t  INT64;
typedef size_t   UINTN;
typedef ptrdiff_t INTN;
typedef char     CHAR8;
typedef bool     BOOLEAN;
typedef void     VOID;
typedef uint64_t EFI_PHYSICAL_ADDRESS;
typedef uint64_t EFI_RESOURCE_ATTRIBUTE_TYPE;
typedef uint64_t EFI_STATUS;
typedef uint64_t RETURN_STATUS;

typedef struct { UINT32 Data1; UINT16 Data2; UINT16 Data3; UINT8 Data4[8]; } EFI_GUID;

typedef struct {
  UINT64 PhysicalBase;
  UINT64 VirtualBase;
  UINT64 Length;
  UINT32 Attributes;
} ARM_MEMORY_REGION_DESCRIPTOR;
typedef UINT32 ARM_MEMORY_REGION_ATTRIBUTES;

typedef struct {
  int    ResourceType;
  UINT64 ResourceAttribute;
  UINT64 PhysicalStart;
  UINT64 ResourceLength;
} EFI_HOB_RESOURCE_DESCRIPTOR;

typedef union {
  EFI_HOB_RESOURCE_DESCRIPTOR *ResourceDescriptor;
  void                        *Raw;
} EFI_PEI_HOB_POINTERS;

#define IN
#define OUT
#define OPTIONAL
#define CONST const
#define STATIC static
#define EFIAPI
#define TRUE true
#define FALSE false
#define SIZE_16KB 0x4000ULL
#define SIZE_1GB 0x40000000ULL
#define SIZE_2GB 0x80000000ULL
#define SIZE_4GB 0x100000000ULL
#define BIT0 (1U << 0)
#define EFI_PAGE_SIZE 0x1000ULL
#define EFI_PAGE_MASK 0xFFFULL
#define MAX_UINT32 0xFFFFFFFFU
#define MAX_UINT64 0xFFFFFFFFFFFFFFFFULL
#define EFI_SUCCESS 0ULL
#define EFI_OUT_OF_RESOURCES 0x8000000000000009ULL
#define EFI_COMPROMISED_DATA 0x8000000000000021ULL
#define EFI_ERROR(s) (((int64_t)(s)) < 0)
#define DEBUG_INFO 0
#define DEBUG_WARN 1
#define DEBUG_ERROR 2
#define DEBUG(x) ((void)0)
#define ASSERT(x) assert(x)
#define STATIC_ASSERT _Static_assert
#define OFFSET_OF(t, f) offsetof(t, f)
#define SIGNATURE_16(a, b) ((UINT16)(a) | ((UINT16)(b) << 8))
#define SIGNATURE_32(a, b, c, d) ((UINT32)SIGNATURE_16(a, b) | ((UINT32)SIGNATURE_16(c, d) << 16))
#define SIGNATURE_64(a, b, c, d, e, f, g, h) \
  ((UINT64)SIGNATURE_32(a, b, c, d) | ((UINT64)SIGNATURE_32(e, f, g, h) << 32))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define ALIGN_VALUE(v, a) (((v) + ((a) - 1)) & ~((a) - 1))
#define EFI_SIZE_TO_PAGES(s) (((s) + EFI_PAGE_SIZE - 1) / EFI_PAGE_SIZE)
#define ARM_MEMORY_REGION_ATTRIBUTE_WRITE_BACK 1
#define ARM_MEMORY_REGION_ATTRIBUTE_UNCACHED_UNBUFFERED 2
#define ARM_MEMORY_REGION_ATTRIBUTE_DEVICE 3
#define EFI_HOB_TYPE_RESOURCE_DESCRIPTOR 1
#define EFI_RESOURCE_SYSTEM_MEMORY 0
#define EFI_RESOURCE_MEMORY_RESERVED 5
#define EFI_RESOURCE_ATTRIBUTE_PRESENT 1
#define EFI_RESOURCE_ATTRIBUTE_INITIALIZED 2
#define EFI_RESOURCE_ATTRIBUTE_WRITE_COMBINEABLE 4
#define EFI_RESOURCE_ATTRIBUTE_WRITE_THROUGH_CACHEABLE 8
#define EFI_RESOURCE_ATTRIBUTE_WRITE_BACK_CACHEABLE 16
#define EFI_RESOURCE_ATTRIBUTE_TESTED 32
#define EfiReservedMemoryType 0
#define EfiBootServicesData 4
#define GET_NEXT_HOB(h) ((void *)((h).ResourceDescriptor + 1))

extern UINT64 Host_PcdSystemMemoryBase;
extern UINT64 Host_PcdSystemMemorySize;
extern UINT64 Host_PcdFdBaseAddress;
extern UINT32 Host_PcdFdSize;
extern UINT64 Host_PcdBootArgsPointer;
extern UINT64 Host_PcdAdtPointer;
extern UINT64 Host_PcdAppleMtpStagingBase;
extern UINT64 Host_PcdFrameBufferAddress;
extern UINT64 Host_PcdFrameBufferSize;
extern UINT64 Host_PcdAppleWirelessDartPageTableBase;
extern UINT32 Host_PcdAppleWirelessDartPageTableSize;
extern UINT32 Host_PcdCoreCount;
extern UINT32 Host_PcdAppleSocIdentifier;

#define PcdGet64(x)        (Host_##x)
#define FixedPcdGet64(x)   (Host_##x)
#define PcdGet32(x)        (Host_##x)
#define FixedPcdGet32(x)   (Host_##x)
#define PatchPcdSet64(x,v) ((Host_##x) = (UINT64)(v))
#define PatchPcdSet32(x,v) ((Host_##x) = (UINT32)(v))
#define FeaturePcdGet(x)   FALSE

void *GetHobList(void);
void *GetNextHob(int type, void *hob);
void BuildResourceDescriptorHob(int type, UINT64 attr, UINT64 base, UINT64 size);
void BuildMemoryAllocationHob(UINT64 base, UINT64 size, int type);
void *BuildGuidDataHob(const EFI_GUID *guid, const void *data, UINTN size);
void *AllocatePages(UINTN pages);
RETURN_STATUS ArmConfigureMmu(ARM_MEMORY_REGION_DESCRIPTOR *table, void **base, UINTN *size);
UINTN AsciiSPrint(char *str, UINTN size, const char *format, ...);
INTN AsciiStrnCmp(const char *a, const char *b, UINTN n);
void BuildMemoryTypeInformationHob(void);
EFI_STATUS MemoryPeim(EFI_PHYSICAL_ADDRESS base, UINT64 size);
VOID BuildVirtualMemoryMap(OUT ARM_MEMORY_REGION_DESCRIPTOR **VirtualMemoryMap);
#endif
'''

T8152_MEM_HOST_C = r'''
#include "t8152_host.h"
#include <Library/AppleDTLib.h>
#include <AppendedRamdisk.h>
#include <IndustryStandard/AuraMtpHandoff.h>

#define T8152_EXPECTED_MTP_SIZE 0x800000ULL

UINT64 Host_PcdSystemMemoryBase, Host_PcdSystemMemorySize, Host_PcdFdBaseAddress;
UINT32 Host_PcdFdSize;
UINT64 Host_PcdBootArgsPointer, Host_PcdAdtPointer, Host_PcdAppleMtpStagingBase;
UINT64 Host_PcdFrameBufferAddress, Host_PcdFrameBufferSize;
UINT64 Host_PcdAppleWirelessDartPageTableBase;
UINT32 Host_PcdAppleWirelessDartPageTableSize;
UINT32 Host_PcdCoreCount;
UINT32 Host_PcdAppleSocIdentifier = 0x8152U;

static dt_node_t g_chosen, g_mtp, g_cpu0, g_carveouts;
static bool g_has_chosen, g_has_mtp, g_has_mtp_prop, g_has_cpu0_cpm, g_has_carveouts;
static UINT8 g_mtp_prop[4];
static size_t g_mtp_prop_len;
static UINT32 g_cpm_reg[4];
typedef struct { const char *key; UINT64 base; UINT64 size; } HOST_CARVEOUT;
static HOST_CARVEOUT g_carveout_list[8];
static size_t g_carveout_count;

static EFI_HOB_RESOURCE_DESCRIPTOR g_hobs[64];
static size_t g_hob_count;
static bool g_mmu_installed;
static unsigned g_alloc_count;
static UINT64 g_alloc_base, g_alloc_size;
static ARM_MEMORY_REGION_DESCRIPTOR g_vmap[128];

void *GetHobList(void) { return g_hobs; }
void *GetNextHob(int type, void *hob) {
  assert(type == EFI_HOB_TYPE_RESOURCE_DESCRIPTOR);
  return (EFI_HOB_RESOURCE_DESCRIPTOR *)hob < g_hobs + g_hob_count ? hob : NULL;
}
void BuildResourceDescriptorHob(int type, UINT64 attr, UINT64 base, UINT64 size) {
  assert(g_hob_count < ARRAY_SIZE(g_hobs));
  g_hobs[g_hob_count++] = (EFI_HOB_RESOURCE_DESCRIPTOR){type, attr, base, size};
}
void BuildMemoryAllocationHob(UINT64 base, UINT64 size, int type) {
  assert(type == EfiBootServicesData);
  g_alloc_count++;
  g_alloc_base = base;
  g_alloc_size = size;
}
void *BuildGuidDataHob(const EFI_GUID *guid, const void *data, UINTN size) {
  (void)guid; (void)size; return (void *)data;
}
void *AllocatePages(UINTN pages) {
  assert(pages * EFI_PAGE_SIZE <= sizeof(g_vmap));
  memset(g_vmap, 0, sizeof(g_vmap));
  return g_vmap;
}
RETURN_STATUS ArmConfigureMmu(ARM_MEMORY_REGION_DESCRIPTOR *table, void **base, UINTN *size) {
  assert(table == g_vmap);
  g_mmu_installed = true;
  *base = table;
  *size = 4096;
  return 0;
}
UINTN AsciiSPrint(char *str, UINTN size, const char *format, ...) {
  va_list ap; va_start(ap, format);
  int n = vsnprintf(str, size, format, ap);
  va_end(ap);
  return n < 0 ? 0 : (UINTN)n;
}
INTN AsciiStrnCmp(const char *a, const char *b, UINTN n) { return (INTN)strncmp(a, b, n); }
dt_node_t *dt_get(const char *name) {
  if (!strcmp(name, "/chosen")) return g_has_chosen ? &g_chosen : NULL;
  if (!strcmp(name, "/arm-io/mtp")) return g_has_mtp ? &g_mtp : NULL;
  if (!strcmp(name, "/cpus/cpu0")) return g_has_cpu0_cpm ? &g_cpu0 : NULL;
  if (!strcmp(name, "/chosen/carveout-memory-map")) return g_has_carveouts ? &g_carveouts : NULL;
  return NULL;
}
int dt_parse(dt_node_t *node, int depth, UINTN *offp,
             int (*cb_node)(void*, dt_node_t*, int), void *cbn_arg,
             int (*cb_prop)(void*, dt_node_t*, int, const char*, void*, UINTN), void *cbp_arg) {
  (void)depth; (void)offp; (void)cb_node; (void)cbn_arg;
  if (node == &g_carveouts && cb_prop != NULL) {
    for (size_t i = 0; i < g_carveout_count; i++) {
      UINT64 pair[2] = { g_carveout_list[i].base, g_carveout_list[i].size };
      cb_prop(cbp_arg, node, 0, g_carveout_list[i].key, pair, sizeof(pair));
    }
  }
  return 0;
}
void *dt_node_prop(dt_node_t *node, const char *name, size_t *length) {
  if (node == &g_chosen && !strcmp(name, AURA_MTP_DISABLED_PROPERTY) && g_has_mtp_prop) {
    *length = g_mtp_prop_len;
    return g_mtp_prop;
  }
  if (node == &g_cpu0 && !strcmp(name, "cpm-impl-reg") && g_has_cpu0_cpm) {
    *length = sizeof(g_cpm_reg);
    return g_cpm_reg;
  }
  return NULL;
}
void *dt_prop(dt_node_t *node, const char *key, UINTN *length) {
  (void)node; (void)key; (void)length;
  return NULL;
}
int dt_node_reg(dt_node_t *node, UINT32 idx, UINT64 *paddr, UINT64 *psize) {
  (void)node; (void)idx; (void)paddr; (void)psize;
  return -1;
}
void BuildMemoryTypeInformationHob(void) { abort(); }

static void reset_state(void) {
  g_hob_count = 0;
  g_mmu_installed = false;
  g_alloc_count = 0;
  g_alloc_base = g_alloc_size = 0;
  g_has_chosen = true;
  g_has_mtp = true;
  g_has_mtp_prop = false;
  g_has_cpu0_cpm = false;
  g_has_carveouts = false;
  g_carveout_count = 0;
  memset(g_mtp_prop, 0, sizeof(g_mtp_prop));
  g_mtp_prop_len = 4;
  Host_PcdCoreCount = 12;
  Host_PcdFrameBufferAddress = 0x105F0000000ULL;
  Host_PcdFrameBufferSize    = 0x2000000ULL;
}

static bool has_device_range(ARM_MEMORY_REGION_DESCRIPTOR *map, UINT64 base, UINT64 size) {
  for (size_t i = 0; map[i].Length != 0; i++) {
    if (map[i].Attributes == ARM_MEMORY_REGION_ATTRIBUTE_DEVICE &&
        map[i].PhysicalBase <= base &&
        map[i].PhysicalBase + map[i].Length >= base + size) {
      return true;
    }
  }
  return false;
}

static void verify_mmio_map_and_high_ram(void) {
  reset_state();
  /* 48 GiB T8152 Mac: RamTop = 0x10C00000000 > legacy 24 GiB 0x1059d600000 ceiling! */
  Host_PcdSystemMemoryBase   = 0x10000000000ULL;
  Host_PcdSystemMemorySize   = 0xC00000000ULL; /* 48 GiB */
  Host_PcdFrameBufferAddress = 0x10C00000000ULL; /* Framebuffer above guest RAM */
  ARM_MEMORY_REGION_DESCRIPTOR *map = NULL;
  BuildVirtualMemoryMap(&map);
  assert(map != NULL);

  /* Must map all required T8152 MMIO blocks unconditionally */
  assert(has_device_range(map, 0x300700000ULL, 0xD0000));   /* pmgr-child reg[0] */
  assert(has_device_range(map, 0x301000000ULL, 0x1cc000));  /* AIC3 */
  assert(has_device_range(map, 0x308128000ULL, 0x8000));    /* DockChannel */
  assert(has_device_range(map, 0x308280000ULL, 0x80000));   /* pmgr-child reg[1] (incl WD1) */
  assert(has_device_range(map, 0x308900000ULL, 0x110000));  /* nub-spmi-a0 + a1 */
  assert(has_device_range(map, 0x314700000ULL, 0x20000));   /* mtp post-office */
  assert(has_device_range(map, 0x316000000ULL, 0x30000));   /* ans post-office */
  assert(has_device_range(map, 0x321600000ULL, 0x74000));   /* ans ASC */
  assert(has_device_range(map, 0x325C50000ULL, 0xC000));    /* sart-ans v4 */
  assert(has_device_range(map, 0x325CC0000ULL, 0x60000));   /* ans NVMe + NVMMU */
  assert(has_device_range(map, 0x331200000ULL, 0x4000));    /* uart0 / vUART */
  assert(has_device_range(map, 0x408000000ULL, 0xC000000)); /* ATC1 + ATC3 */

  /* Verify pairwise-disjoint device ranges (catches 0x3082b0000 inside 0x308280000+0x80000) */
  bool saw_dram = false;
  for (size_t i = 0; map[i].Length != 0; i++) {
    if (map[i].Attributes == ARM_MEMORY_REGION_ATTRIBUTE_WRITE_BACK) {
      assert(map[i].PhysicalBase == 0x10000000000ULL);
      assert(map[i].Length == 0xC00000000ULL);
      saw_dram = true;
    }
    for (size_t j = 0; j < i; j++) {
      UINT64 a0 = map[i].PhysicalBase, a1 = a0 + map[i].Length;
      UINT64 b0 = map[j].PhysicalBase, b1 = b0 + map[j].Length;
      assert(!(a0 < b1 && b0 < a1));
    }
  }
  assert(saw_dram);
}

static bool run_case(const char *name) {
  reset_state();
  const UINT64 arena_sz = 64ULL * 1024 * 1024;
  void *arena = aligned_alloc(4096, arena_sz);
  assert(arena != NULL);
  memset(arena, 0, arena_sz);
  UINT64 base = (UINT64)(UINTN)arena;

  Host_PcdSystemMemoryBase    = base;
  Host_PcdSystemMemorySize    = arena_sz;
  Host_PcdFdBaseAddress       = base + 2ULL * 1024 * 1024;
  Host_PcdFdSize              = 1024 * 1024;
  Host_PcdAppleMtpStagingBase = base + 16ULL * 1024 * 1024;
  Host_PcdBootArgsPointer     = base + 32ULL * 1024 * 1024;
  Host_PcdAdtPointer          = Host_PcdBootArgsPointer + 0x4000;
  UINT64 uefi_base            = base + 48ULL * 1024 * 1024;
  UINT64 uefi_size            = 16ULL * 1024 * 1024;

  struct boot_args *ba = (struct boot_args *)(UINTN)Host_PcdBootArgsPointer;
  ba->devtree_size = 0x80000;

  bool expect_ok = false;
  bool expect_mtp = false;

  if (!strcmp(name, "mtp-laptop-8m")) {
    expect_ok = true; expect_mtp = true;
  } else if (!strcmp(name, "mtp-laptop-enabled0")) {
    g_has_mtp_prop = true; g_mtp_prop[0] = 0;
    expect_ok = true; expect_mtp = true;
  } else if (!strcmp(name, "mtp-laptop-disabled1")) {
    g_has_mtp_prop = true; g_mtp_prop[0] = 1;
    expect_ok = true; expect_mtp = false;
  } else if (!strcmp(name, "mtp-desktop-no-node")) {
    g_has_mtp = false;
    expect_ok = true; expect_mtp = false;
  } else if (!strcmp(name, "mtp-zero-base")) {
    Host_PcdAppleMtpStagingBase = 0;
    expect_ok = true; expect_mtp = false;
  } else if (!strcmp(name, "mtp-invalid-len")) {
    g_has_mtp_prop = true; g_mtp_prop_len = 2;
    expect_ok = false;
  } else if (!strcmp(name, "mtp-invalid-val")) {
    g_has_mtp_prop = true; g_mtp_prop[0] = 7;
    expect_ok = false;
  } else if (!strcmp(name, "mtp-overlap-boot")) {
    Host_PcdAppleMtpStagingBase = Host_PcdBootArgsPointer - 0x400000ULL; /* 8 MiB overlaps boot_args! */
    expect_ok = false;
  } else if (!strcmp(name, "mtp-overlap-uefi")) {
    Host_PcdAppleMtpStagingBase = uefi_base - 0x400000ULL;
    expect_ok = false;
  } else if (!strcmp(name, "mtp-partial-end")) {
    Host_PcdAppleMtpStagingBase = base + arena_sz - 0x400000ULL;
    expect_ok = false;
  } else if (!strcmp(name, "ram-over-24gib-virtual")) {
    /* Simulate >24 GiB RAM top: SystemMemorySize = 36 GiB on top of arena base! */
    Host_PcdSystemMemorySize = 36ULL * 1024 * 1024 * 1024;
    expect_ok = true; expect_mtp = true;
  } else if (!strcmp(name, "cpm-impl-reg")) {
    UINT64 cpm_base = base + 8ULL * 1024 * 1024;
    UINT64 cpm_size = 0x10000ULL;
    g_has_cpu0_cpm = true;
    g_cpm_reg[0] = (UINT32)cpm_base; g_cpm_reg[1] = (UINT32)(cpm_base >> 32);
    g_cpm_reg[2] = (UINT32)cpm_size; g_cpm_reg[3] = (UINT32)(cpm_size >> 32);
    expect_ok = true; expect_mtp = true;
  } else if (!strcmp(name, "boot-zero-adt")) {
    ba->devtree_size = 0; expect_ok = false;
  } else if (!strcmp(name, "boot-overlap-fd")) {
    Host_PcdFdBaseAddress = Host_PcdBootArgsPointer; expect_ok = false;
  } else if (!strcmp(name, "carveout-mte-and-region24")) {
    g_has_carveouts = true;
    g_carveout_list[0] = (HOST_CARVEOUT){ "region-id-24", base, arena_sz };
    g_carveout_list[1] = (HOST_CARVEOUT){ "region-id-218", base + 40ULL * 1024 * 1024, 2ULL * 1024 * 1024 };
    g_carveout_count = 2;
    expect_ok = true; expect_mtp = true;
  } else if (!strcmp(name, "carveout-overlap-uefi")) {
    g_has_carveouts = true;
    g_carveout_list[0] = (HOST_CARVEOUT){ "region-id-218", uefi_base - 0x100000ULL, 0x200000ULL };
    g_carveout_count = 1;
    expect_ok = true; expect_mtp = true;
  } else {
    free(arena); return false;
  }

  UINT64 mtp_start = Host_PcdAppleMtpStagingBase;
  UINT64 mtp_end   = mtp_start + T8152_EXPECTED_MTP_SIZE;
  EFI_STATUS st    = MemoryPeim(uefi_base, uefi_size);
  bool ok = true;

  if (expect_ok) {
    if (st != EFI_SUCCESS || !g_mmu_installed) {
      fprintf(stderr, "[FAIL] %s: expected EFI_SUCCESS+MMU, got 0x%llx mmu=%d\n",
              name, (unsigned long long)st, (int)g_mmu_installed);
      ok = false;
    } else {
      bool mtp_res = false, mtp_in_sys = false;
      UINT64 total = 0;
      for (size_t i = 0; i < g_hob_count; i++) {
        UINT64 s = g_hobs[i].PhysicalStart;
        UINT64 e = s + g_hobs[i].ResourceLength;
        total += g_hobs[i].ResourceLength;
        if (g_hobs[i].ResourceType == EFI_RESOURCE_SYSTEM_MEMORY) {
          if (Host_PcdAppleMtpStagingBase != 0 && s < mtp_end && mtp_start < e) mtp_in_sys = true;
        } else if (g_hobs[i].ResourceType == EFI_RESOURCE_MEMORY_RESERVED) {
          if (Host_PcdAppleMtpStagingBase != 0 && s == mtp_start && e == mtp_end) mtp_res = true;
        }
      }
      if (expect_mtp && (!mtp_res || mtp_in_sys)) {
        fprintf(stderr, "[FAIL] %s: expected 8 MiB MTP reservation [0x%llx,0x%llx) (res=%d sys=%d)\n",
                name, (unsigned long long)mtp_start, (unsigned long long)mtp_end, (int)mtp_res, (int)mtp_in_sys);
        ok = false;
      }
      if (!expect_mtp && mtp_res) {
        fprintf(stderr, "[FAIL] %s: unexpected MTP reservation\n", name);
        ok = false;
      }
      if (total != Host_PcdSystemMemorySize) {
        fprintf(stderr, "[FAIL] %s: HOB total mismatch\n", name);
        ok = false;
      }
      if (!strcmp(name, "carveout-mte-and-region24")) {
        UINT64 mte_s = base + 40ULL * 1024 * 1024, mte_e = mte_s + 2ULL * 1024 * 1024;
        bool mte_res = false, mte_sys = false, has_free_sys = false;
        for (size_t i = 0; i < g_hob_count; i++) {
          UINT64 s = g_hobs[i].PhysicalStart, e = s + g_hobs[i].ResourceLength;
          if (g_hobs[i].ResourceType == EFI_RESOURCE_SYSTEM_MEMORY) {
            if (g_hobs[i].ResourceLength > 0) has_free_sys = true;
            if (s < mte_e && mte_s < e) mte_sys = true;
          } else if (g_hobs[i].ResourceType == EFI_RESOURCE_MEMORY_RESERVED) {
            if (s == mte_s && e == mte_e) mte_res = true;
          }
        }
        if (!mte_res || mte_sys || !has_free_sys) {
          fprintf(stderr, "[FAIL] %s: MTE carveout check failed (res=%d sys=%d free=%d)\n",
                  name, (int)mte_res, (int)mte_sys, (int)has_free_sys);
          ok = false;
        }
      }
      if (!strcmp(name, "carveout-overlap-uefi")) {
        UINT64 pre_s = uefi_base - 0x100000ULL, pre_e = uefi_base;
        bool pre_res = false, pre_sys = false, uefi_sys = false;
        for (size_t i = 0; i < g_hob_count; i++) {
          UINT64 s = g_hobs[i].PhysicalStart, e = s + g_hobs[i].ResourceLength;
          if (g_hobs[i].ResourceType == EFI_RESOURCE_SYSTEM_MEMORY) {
            if (s < pre_e && pre_s < e) pre_sys = true;
            if (s <= uefi_base && e >= uefi_base + uefi_size) uefi_sys = true;
          } else if (g_hobs[i].ResourceType == EFI_RESOURCE_MEMORY_RESERVED) {
            if (s == pre_s && e == pre_e) pre_res = true;
          }
        }
        if (!pre_res || pre_sys || !uefi_sys) {
          fprintf(stderr, "[FAIL] %s: UEFI overlap carveout check failed (pre_res=%d pre_sys=%d uefi_sys=%d)\n",
                  name, (int)pre_res, (int)pre_sys, (int)uefi_sys);
          ok = false;
        }
      }
    }
  } else {
    if (st == EFI_SUCCESS || g_mmu_installed) {
      fprintf(stderr, "[FAIL] %s: unsafe case accepted\n", name);
      ok = false;
    }
  }

  free(arena);
  return ok;
}

int main(void) {
  verify_mmio_map_and_high_ram();
  static const char *cases[] = {
    "mtp-laptop-8m", "mtp-laptop-enabled0", "mtp-laptop-disabled1",
    "mtp-desktop-no-node", "mtp-zero-base", "mtp-invalid-len", "mtp-invalid-val",
    "mtp-overlap-boot", "mtp-overlap-uefi", "mtp-partial-end",
    "ram-over-24gib-virtual", "cpm-impl-reg", "boot-zero-adt", "boot-overlap-fd",
    "carveout-mte-and-region24", "carveout-overlap-uefi",
  };
  for (size_t i = 0; i < ARRAY_SIZE(cases); i++) {
    if (!run_case(cases[i])) return 1;
  }
  printf("{\"suite\":\"t8152-memory-peim\",\"cases\":%zu,\"result\":\"passed\"}\n", ARRAY_SIZE(cases));
  return 0;
}
'''


# ---------------------------------------------------------------------------
# Host harness 4: AcpiMediaBatteryPublisher.c NtasiPlatformHasBattery()
# ---------------------------------------------------------------------------
BATTERY_HARNESS_C = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "acpi-table-loop-host.h"

CONST EFI_GUID gAppleAnsDsdPropertiesGuid = {
  0xdaffd814, 0x6eba, 0x4d8c, {0x8a, 0x91, 0xbc, 0x9b, 0xbf, 0x4a, 0xa3, 0x01}
};

void HostDebugPrint(UINTN Level, const char *Format, ...) { (void)Level; (void)Format; }
VOID FreePool(VOID *Buffer) { free(Buffer); }
EFI_STATUS AppleAnsAddMemoryResource(AML_OBJECT_NODE_HANDLE C, UINT64 B, UINT64 L) {
  (void)C; (void)B; (void)L; return EFI_SUCCESS;
}

static int g_bat_installed;
static EFI_STATUS EFIAPI MockInstallAcpi(EFI_ACPI_TABLE_PROTOCOL *T, VOID *B, UINTN S, UINTN *H) {
  (void)T; (void)B; (void)S; *H = (UINTN)(++g_bat_installed); return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenDefinitionBlock(CONST CHAR8 *a, CONST CHAR8 *b, CONST CHAR8 *c, UINT32 d, AML_ROOT_NODE_HANDLE *e)
{ (void)a; (void)b; (void)c; (void)d; *e = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenScope(CONST CHAR8 *a, AML_ROOT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenDevice(CONST CHAR8 *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenNameString(CONST CHAR8 *a, CONST CHAR8 *b, AML_OBJECT_NODE_HANDLE c, AML_OBJECT_NODE_HANDLE *d)
{ (void)a; (void)b; (void)c; if (d) *d = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenNameInteger(CONST CHAR8 *a, UINT64 b, AML_OBJECT_NODE_HANDLE c, AML_OBJECT_NODE_HANDLE *d)
{ (void)a; (void)b; (void)c; if (d) *d = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenNameResourceTemplate(CONST CHAR8 *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; if (c) *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenNamePackage(CONST CHAR8 *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlAddDeviceDataDescriptorPackage(CONST EFI_GUID *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlAddNameIntegerPackage(CONST CHAR8 *a, UINT64 b, AML_OBJECT_NODE_HANDLE c)
{ (void)a; (void)b; (void)c; return EFI_SUCCESS; }
EFI_STATUS AmlSerializeDefinitionBlock(AML_ROOT_NODE_HANDLE a, EFI_ACPI_DESCRIPTION_HEADER **b)
{ (void)a; *b = calloc(1, sizeof(EFI_ACPI_DESCRIPTION_HEADER)); (*b)->Length = sizeof(EFI_ACPI_DESCRIPTION_HEADER); return EFI_SUCCESS; }
EFI_STATUS AmlDeleteTree(AML_ROOT_NODE_HANDLE a) { (void)a; return EFI_SUCCESS; }

struct HOST_DT_NODE { const char *path; };
static struct HOST_DT_NODE n_root = {"/"}, n_prod = {"/product"}, n_smc = {"/arm-io/smc"},
                           n_mtp = {"/arm-io/mtp"}, n_dcmtp = {"/arm-io/dockchannel-mtp"};

static bool g_has_mtp, g_has_dcmtp, g_has_prod;
static const char *g_prod_name;

static UINT64 g_adt_ptr = 0;
#define PcdGet64(x) (g_adt_ptr)
static UINTN AsciiStrLen(CONST CHAR8 *s) { return strlen(s); }
static INTN AsciiStrnCmp(CONST CHAR8 *a, CONST CHAR8 *b, UINTN n) { return strncmp(a, b, n); }
dt_node_t *dt_get(const char *Name) { return !strcmp(Name, "/") ? &n_root : NULL; }
dt_node_t *dt_find(dt_node_t *Root, const char *Path) {
  (void)Root;
  if (!strcmp(Path, "/product")) return g_has_prod ? &n_prod : NULL;
  if (!strcmp(Path, "/arm-io/smc")) return &n_smc;
  if (!strcmp(Path, "/arm-io/mtp")) return g_has_mtp ? &n_mtp : NULL;
  if (!strcmp(Path, "/arm-io/dockchannel-mtp")) return g_has_dcmtp ? &n_dcmtp : NULL;
  return NULL;
}
void *dt_prop(dt_node_t *Node, const char *Key, UINTN *Len) {
  if (Node == &n_prod && !strcmp(Key, "product-name") && g_prod_name != NULL) {
    *Len = strlen(g_prod_name) + 1;
    return (void *)g_prod_name;
  }
  return NULL;
}
void *dt_node_prop(dt_node_t *N, const char *K, UINTN *L) { return dt_prop(N, K, L); }
void *dt_get_prop(const char *D, const char *P, UINTN *L) { (void)D; (void)P; (void)L; return NULL; }
int dt_node_reg(dt_node_t *N, int I, UINT64 *B, UINT64 *S) { (void)N; (void)I; (void)B; (void)S; return -1; }

#include "battery_pub_unit.inc"

int main(void) {
  EFI_ACPI_TABLE_PROTOCOL acpi = { MockInstallAcpi };
  g_adt_ptr = (UINT64)(UINTN)&n_root;

  /* 1. T8152 laptop with redacted /product/product-name and /arm-io/mtp (no dockchannel-mtp) -> BAT0 published! */
  g_has_prod = true; g_prod_name = "REDACTED"; g_has_mtp = true; g_has_dcmtp = false; g_bat_installed = 0;
  assert(NtasiInstallBatteryTable(&acpi) == EFI_SUCCESS);
  assert(g_bat_installed == 1);

  /* 2. T8152 desktop (e.g. J873 Mac mini) with redacted product-name, no mtp, no dockchannel-mtp -> BAT0 omitted! */
  g_has_prod = true; g_prod_name = "REDACTED"; g_has_mtp = false; g_has_dcmtp = false; g_bat_installed = 0;
  assert(NtasiInstallBatteryTable(&acpi) == EFI_NOT_FOUND);
  assert(g_bat_installed == 0);

  /* 3. Legacy dockchannel-mtp laptop still publishes BAT0 */
  g_has_prod = true; g_prod_name = "REDACTED"; g_has_mtp = false; g_has_dcmtp = true; g_bat_installed = 0;
  assert(NtasiInstallBatteryTable(&acpi) == EFI_SUCCESS);
  assert(g_bat_installed == 1);

  printf("{\"suite\":\"t8152-battery-mtp-detection\",\"result\":\"passed\"}\n");
  return 0;
}
'''


def _flatten_local_headers(src_path: Path) -> str:
    out_lines: list[str] = []
    for line in src_path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("#include <"):
            continue
        if s.startswith('#include "') and s.endswith('"'):
            hdr = s.split('"')[1]
            out_lines.append(_flatten_local_headers(src_path.parent / hdr))
            continue
        out_lines.append(line)
    return "\n".join(out_lines) + "\n"


class Wave5J804UnificationE2ETests(unittest.TestCase):
    def test_1_uart_t8152_samsung_vuart_vs_dockchannel_e2e(self) -> None:
        uart_c = MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Library/AppleUartSerialPortLib/AppleUartSerialPortLib.c"
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            inc = tdp / "include"
            inc.mkdir()
            (tdp / "uart_host.h").write_text(UART_HOST_H, encoding="utf-8")
            for hdr in (
                "PiDxe.h",
                "PiPei.h",
                "AArch64.h",
                "Library/ArmLib.h",
                "Library/CacheMaintenanceLib.h",
                "Library/HobLib.h",
                "Library/SerialPortLib.h",
                "Library/IoLib.h",
                "Library/PcdLib.h",
            ):
                p = inc / hdr
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('#include "uart_host.h"\n', encoding="utf-8")
            harness = tdp / "harness.c"
            harness.write_text(UART_HARNESS_C, encoding="utf-8")

            # Build 1: SILICON_PLATFORM=8152 (unified J804, NO J804_WINDOWS_VUART!)
            exe1 = tdp / "uart_t8152"
            subprocess.run(
                [
                    "clang", "-std=c17", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-parameter", "-fsanitize=address,undefined",
                    "-DSILICON_PLATFORM=8152",
                    f"-I{inc}", f"-I{tdp}",
                    f"-I{MU_ROOT / 'Silicon/Apple/AppleSiliconPkg/Include'}",
                    "-include", str(tdp / "uart_host.h"),
                    str(uart_c), str(harness), "-o", str(exe1),
                ],
                check=True,
            )
            res1 = subprocess.run([str(exe1)], check=True, text=True, capture_output=True)
            self.assertEqual(json.loads(res1.stdout.strip())["result"], "passed")

            # Build 2: explicit -DJ873_NATIVE=1
            exe2 = tdp / "uart_j873_native"
            subprocess.run(
                [
                    "clang", "-std=c17", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-parameter", "-fsanitize=address,undefined",
                    "-DSILICON_PLATFORM=8152", "-DJ873_NATIVE=1", "-DEXPECT_DOCKCHANNEL_FORCED=1",
                    f"-I{inc}", f"-I{tdp}",
                    f"-I{MU_ROOT / 'Silicon/Apple/AppleSiliconPkg/Include'}",
                    "-include", str(tdp / "uart_host.h"),
                    str(uart_c), str(harness), "-o", str(exe2),
                ],
                check=True,
            )
            res2 = subprocess.run([str(exe2)], check=True, text=True, capture_output=True)
            self.assertEqual(json.loads(res2.stdout.strip())["result"], "passed")
        self.assertNotIn("J804_WINDOWS_VUART", uart_c.read_text(encoding="utf-8"))

    def test_2_usb_j804_cid_and_dynamic_reg3_axi2af_e2e(self) -> None:
        usb_c = MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AuraUsbAcpiPublisher.c"
        usb_text = usb_c.read_text(encoding="utf-8")

        # Inline AuraUsbAcpiPublisher.h + Protocol/AuroraUsb4Policy.h cleanly
        proto_h = MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Include/Protocol/AuroraUsb4Policy.h"
        proto_clean = "\n".join(
            l for l in proto_h.read_text(encoding="utf-8").splitlines()
            if not l.strip().startswith("#include <")
        )
        unit_src = proto_clean + "\n" + _flatten_local_headers(usb_c)

        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            (tdp / "usb_host.h").write_text(USB_HOST_H, encoding="utf-8")
            (tdp / "usb_pub_unit.inc").write_text(unit_src, encoding="utf-8")
            harness = tdp / "harness.c"
            harness.write_text(USB_HARNESS_C, encoding="utf-8")
            exe = tdp / "usb_e2e"
            subprocess.run(
                [
                    "clang", "-std=c17", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-parameter", "-Wno-unused-function",
                    "-fsanitize=address,undefined",
                    f"-I{tdp}", str(harness), "-o", str(exe),
                ],
                check=True,
            )
            res = subprocess.run([str(exe)], check=True, text=True, capture_output=True)
            self.assertEqual(json.loads(res.stdout.strip())["result"], "passed")
        self.assertNotIn("aura,windows-usb-j804-v1", usb_text)

    def test_3_t8152_memory_peim_high_ram_and_mtp_e2e(self) -> None:
        src = MU_ROOT / "Silicon/Apple/T8152FamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.c"
        inf = MU_ROOT / "Silicon/Apple/T8152FamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.inf"
        src_text = src.read_text(encoding="utf-8")
        self.assertNotIn("J804_M1", src_text)
        self.assertNotIn("J804_WINDOWS", src_text)
        self.assertNotIn("J804_UNIFIED_ACPI", src_text)
        self.assertNotIn("0x1059d600000", src_text.lower())
        self.assertNotIn("PanelCheckpointLib", inf.read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            inc = tdp / "include"
            inc.mkdir()
            (tdp / "t8152_host.h").write_text(T8152_MEM_HOST_H, encoding="utf-8")
            for hdr in (
                "PiPei.h",
                "Base.h",
                "Uefi/UefiBaseType.h",
                "Library/ArmMmuLib.h",
                "Library/ArmPlatformLib.h",
                "Library/BaseLib.h",
                "Library/DebugLib.h",
                "Library/HobLib.h",
                "Library/MemoryAllocationLib.h",
                "Library/PcdLib.h",
                "Library/IoLib.h",
                "Library/PrintLib.h",
            ):
                p = inc / hdr
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('#include "t8152_host.h"\n', encoding="utf-8")
            host_c = tdp / "host.c"
            host_c.write_text(T8152_MEM_HOST_C, encoding="utf-8")
            exe = tdp / "t8152_mem_e2e"
            subprocess.run(
                [
                    "clang", "-std=c17", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-parameter", "-Wno-unused-function",
                    "-fsanitize=address,undefined",
                    f"-I{inc}", f"-I{tdp}",
                    f"-I{MU_ROOT / 'Silicon/Apple/AppleSiliconPkg/Include'}",
                    "-include", str(tdp / "t8152_host.h"),
                    str(src),
                    str(MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Library/NtasiWirelessReservationLib/NtasiWirelessReservationLib.c"),
                    str(host_c), "-o", str(exe),
                ],
                check=True,
            )
            res = subprocess.run([str(exe)], check=True, text=True, capture_output=True)
            self.assertEqual(json.loads(res.stdout.strip())["result"], "passed")

    def test_4_battery_publisher_t8152_mtp_detection_e2e(self) -> None:
        pub_c = MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AcpiMediaBatteryPublisher.c"
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            (tdp / "battery_pub_unit.inc").write_text(_flatten_local_headers(pub_c), encoding="utf-8")
            harness = tdp / "harness.c"
            harness.write_text(BATTERY_HARNESS_C, encoding="utf-8")
            exe = tdp / "bat_e2e"
            subprocess.run(
                [
                    "clang", "-std=c17", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-parameter", "-Wno-unused-function",
                    "-fsanitize=address,undefined",
                    "-DNTASI_ENABLE_BATTERY_PUBLICATION=1",
                    f"-I{tdp}", f"-I{MU_ROOT / 'Tests/e2e'}",
                    str(harness), "-o", str(exe),
                ],
                check=True,
            )
            res = subprocess.run([str(exe)], check=True, text=True, capture_output=True)
            self.assertEqual(json.loads(res.stdout.strip())["result"], "passed")

    def test_5_legacy_j804_retirement_and_shape7_unification(self) -> None:
        # 1. Retired paths must not exist
        retired_paths = [
            "Platform/J804BoardPkg/AcpiTables/MESA.asl",
            "Platform/J804BoardPkg/AcpiTables/GPU.asl",
            "Platform/MacBookPro2026Pkg/AcpiTables",
            "Platform/MacBookPro2026Pkg/Drivers",
            "Platform/MacBookPro2026Pkg/Include",
            "Platform/MacBookPro2026Pkg/Applications/J804BootProbe",
            "Platform/MacBookPro2026Pkg/Library/J804Wd1ResetSystemLib",
            "Platform/MacBookPro2026Pkg/DXEApriori.fdf.inc",
            "Silicon/Apple/T8152FamilyPkg/Drivers/J804CheckpointDxe",
            "Silicon/Apple/T8152FamilyPkg/Library/J804CpuLib",
            "Silicon/Apple/T8152FamilyPkg/Library/J804DxeCoreCheckpointLib",
            "Silicon/Apple/T8152FamilyPkg/Library/MsPlatformDevicesLib",
            "Platform/MacMini2026Pkg/Resources/startup-j804-m1.nsh",
            "Silicon/Apple/AppleSiliconPkg/Include/J804M1.h",
            "Silicon/Apple/AppleSiliconPkg/Include/J804GpuHandoff.h",
            "Tools/build-j804-windows.sh",
            "Tools/build-j804-m1.sh",
            "Tools/wm6-manifest.py",
            "Tools/wm6-env.sh",
            "Tools/check-j804-windows-inputs.py",
            "Tools/j804-winpe-ramdisk.py",
            "Tests/test_j804_windows_acpi_contract.py",
            "Tests/test_j804_efi_ramdisk.py",
            "Tools/HostTests/J804GpuHandoff",
            "Tools/HostTests/J804InputHandshake",
            "Tools/HostTests/J804ScanoutHandshake",
            "Tools/HostTests/J804UsbHandshake",
            "Tools/HostTests/J804M1Reservations",
            "Tools/HostTests/J804AppendedRamdisk",
        ]
        for rel in retired_paths:
            self.assertFalse((MU_ROOT / rel).exists(), f"Retired path still exists: {rel}")

        # 2. Unified GPUF.asl & universal sysreg forward test MUST be preserved
        self.assertTrue((MU_ROOT / "Platform/J804BoardPkg/AcpiTables/GPUF.asl").is_file())
        self.assertTrue((MU_ROOT / "Tests/test_j804_sysreg_forward_host.py").is_file())

        # 3. AcpiPlatform.c: no static MESA / IsStaticMesaSsdt / AURA815G
        acpi_c = (MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AcpiPlatform.c").read_text(encoding="utf-8")
        for forbidden in ("IsStaticMesaSsdt", "StaticMesaTableInstalled", "J804_MEDIA_CAP_MESA", '"J804MES0"', '"AURA815G"'):
            self.assertNotIn(forbidden, acpi_c, f"AcpiPlatform.c still contains {forbidden}")
        self.assertIn("AuraInstallMesaTable (AcpiTable)", acpi_c)

        # 4. PcdAppleJ804UnifiedDisplay completely retired
        for rel in (
            "Silicon/Apple/AppleSiliconPkg/AppleSiliconPkg.dec",
            "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AcpiPlatformDxe.inf",
            "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AuraGenericGpuDevice.c",
            "Platform/J804BoardPkg/J804BoardPkg.dsc.inc",
            "Tests/e2e/acpi-table-loop-host.h",
            "Tests/e2e/acpi-table-loop-host.c",
        ):
            self.assertNotIn("PcdAppleJ804UnifiedDisplay", (MU_ROOT / rel).read_text(encoding="utf-8"), rel)

        # 5. MacBookPro2026Pkg unified configuration matches shape-7
        pb = (MU_ROOT / "Platform/MacBookPro2026Pkg/PlatformBuild.py").read_text(encoding="utf-8")
        self.assertRegex(pb, r'(?m)^DEVICE\s*=\s*"j804"\s*$', "PlatformBuild.py must set DEVICE = 'j804' unconditionally")
        self.assertNotIn("J804_UNIFIED_ACPI", pb)

        dsc = (MU_ROOT / "Platform/MacBookPro2026Pkg/MacBookPro2026.dsc").read_text(encoding="utf-8")
        for must_have in (
            "SECURE_BOOT_ENABLE             = TRUE",
            "DEFINE NTASI_AURA_WINDOWS           = TRUE",
            "-DSILICON_PLATFORM=8152 -DNTASI_J813_EL2_SYSREG_ASSIST=1",
            "-DNTASI_J813_EL2_SYSREG_ASSIST=1",
            "PcdForceWindowsBootManager|TRUE",
            "PcdSmbiosDisplayProductName|TRUE",
            "PcdAppleConnectUsbKeyboardConsole|TRUE",
            "PcdAppleConnectAllForInternalShell|TRUE",
            "PcdConsoleScaleDivisor|2",
        ):
            self.assertIn(must_have, dsc, f"MacBookPro2026.dsc missing {must_have}")
        for forbidden in ("J804_UNIFIED_ACPI", "J804_WINDOWS", "J804_M1", "J804_ASL_", "APPLE_SERIAL_PORT_NULL"):
            self.assertNotIn(forbidden, dsc, f"MacBookPro2026.dsc still contains {forbidden}")

        fdf = (MU_ROOT / "Platform/MacBookPro2026Pkg/MacBookPro2026.fdf").read_text(encoding="utf-8")
        for forbidden in ("J804AHC1", "J804USB1", "J804INP1", "J804SCN1", "J804BootProbe", "J804CheckpointDxe", "J804_UNIFIED_ACPI"):
            self.assertNotIn(forbidden, fdf, f"MacBookPro2026.fdf still contains {forbidden}")

        # 6. AppleSiliconPkg bypasses cleaned
        bds = (MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Library/DeviceBootManagerLib/DeviceBootManagerLib.c").read_text(encoding="utf-8")
        for forbidden in ("0x8152u", "AuroraCheckJ804MailboxHotkey", "AuroraM6InBitmapRequestsBios", "AURORA_M6IN"):
            self.assertNotIn(forbidden, bds, f"DeviceBootManagerLib.c still contains {forbidden}")

        bios = (MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Application/AuroraBios/AuroraBios.c").read_text(encoding="utf-8")
        for forbidden in ("ProbeJ804GpuPool", 'BoardTag = "J804"', "UseCarrierMailbox", "Carrier AHCI"):
            self.assertNotIn(forbidden, bios, f"AuroraBios.c still contains {forbidden}")

        mtp_c = (MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Application/AuroraBios/AuroraMtpInput.c").read_text(encoding="utf-8")
        mtp_h = (MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Application/AuroraBios/AuroraMtpInput.h").read_text(encoding="utf-8")
        for forbidden in ("AURORA_M6IN", "M6In", "UseCarrierMailbox", "0x8152u"):
            self.assertNotIn(forbidden, mtp_c, f"AuroraMtpInput.c still contains {forbidden}")
            self.assertNotIn(forbidden, mtp_h, f"AuroraMtpInput.h still contains {forbidden}")

        aic = (MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AppleAicDxe/AicV2/AppleAicV2Dxe.c").read_text(encoding="utf-8")
        self.assertNotIn("SILICON_PLATFORM == 8152", aic)
        self.assertNotIn("!= 0x8152", aic)

        # 7. J804ANE0 is admitted without J8MEDCAP bit 4 (AppleAne reads ADT
        # directly since Glass#255) and ANE.asl has no legacy 0xF700* Aura windows;
        # J804AUD0 and J804ISP0 remain gated by J8MEDCAP bits 0 and 1.
        acpi_c = (MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AcpiPlatform.c").read_text(encoding="utf-8")
        self.assertIn("J804AUD0", acpi_c)
        self.assertIn("J804ISP0", acpi_c)
        self.assertNotIn("J804ANE0", acpi_c)
        self.assertNotIn("J804_MEDIA_CAP_ANE", acpi_c)

        ane_asl = (MU_ROOT / "Platform/J804BoardPkg/AcpiTables/ANE.asl").read_text(encoding="utf-8")
        self.assertIn("0x0000000418000000", ane_asl)
        self.assertIn("788", ane_asl)
        self.assertNotIn("0x0000000F7002C000", ane_asl)
        self.assertNotIn("0x0000000F70034000", ane_asl)

        # 8. Shared AppleMemoryInitPeiCommon.c.inc (included by T8152 and all
        # other SoCs) reserves /chosen/carveout-memory-map entries overlapping
        # RAM (e.g. MTE tag storage region-id-218) while skipping whole-DRAM
        # region-id-24.
        mem_c = (MU_ROOT / "Silicon/Apple/T8152FamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.c").read_text(encoding="utf-8")
        common_inc = (MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Include/Library/AppleMemoryInitPeiCommon.c.inc").read_text(encoding="utf-8")
        self.assertIn("#include <Library/AppleMemoryInitPeiCommon.c.inc>", mem_c)
        self.assertIn("/chosen/carveout-memory-map", common_inc)
        self.assertIn("region-id-24", common_inc)
        self.assertIn("ReserveAdtCarveouts", common_inc)


def write_receipt(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Wave5J804UnificationE2ETests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    files = [
        "Silicon/Apple/AppleSiliconPkg/Library/AppleUartSerialPortLib/AppleUartSerialPortLib.c",
        "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AuraUsbAcpiPublisher.c",
        "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AcpiPlatform.c",
        "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AuraGenericGpuDevice.c",
        "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AcpiMediaBatteryPublisher.c",
        "Silicon/Apple/T8152FamilyPkg/Library/MemoryInitPeiLib/MemoryInitPeiLib.c",
        "Platform/MacBookPro2026Pkg/MacBookPro2026.dsc",
        "Platform/MacBookPro2026Pkg/MacBookPro2026.fdf",
        "Tests/test_wave5_j804_unification_e2e.py",
    ]
    hashes = {
        f: hashlib.sha256((MU_ROOT / f).read_bytes()).hexdigest()
        for f in files
        if (MU_ROOT / f).is_file()
    }
    receipt = {
        "schema": "mu.wave5-j804-unification.e2e.v1",
        "result": "passed" if result.wasSuccessful() else "failed",
        "tests_run": result.testsRun,
        "failures": len(result.failures),
        "errors": len(result.errors),
        "source_sha256": hashes,
    }
    (out_dir / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    if not result.wasSuccessful():
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-dir", type=Path, default=None)
    args, remaining = parser.parse_known_args()
    if args.artifact_dir is not None:
        write_receipt(args.artifact_dir)
    else:
        unittest.main(argv=[__file__, *remaining])
