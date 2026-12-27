#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""End-to-end ASan/UBSan host contract tests for dynamic live-ADT DXE unification.

Failure modes pinned BEFORE modifying production DXE code (per AGENTS.md):
  P1  AppleSiliconPciPlatformDxe omits apcie,t6041 (shared=7) from
      ResolveApcieLayout(), drifting from Aura's verified hv_apcie_msi_params().
  P2  AppleSiliconPciPlatformDxe still depends on build-time PcdAppleSocIdentifier
      and a hardcoded IsT602xOrNewer() switch table instead of deriving
      T602x+ register offsets directly from the live ADT compatible string.
  P3  AppleSiliconPciPlatformDxe touches APCIE/PHY MMIO on an unpowered
      controller (clock-gates whose PMGR PS_ACTUAL != 0xF or DEV_DISABLE set,
      unresolvable/malformed clock-gates, or missing PMGR when clock-gates are
      declared), risking a fatal SError during DXE dispatch. Must handle u8 id1
      (M1/M2), u16 id2 (M2 Pro..M6), ps-regs, ps-groups, virtual gates,
      multi-die die-stride, and /arm-io/pmgr-child.
  P4  AppleSiliconPciPlatformDxe dereferences zero ECAM/RC/port bases or
      undersized port (< 0x900) / PHY (< 0x10) reg apertures instead of failing
      closed cleanly while preserving T8103 legacy PHY fallback and J516c bring-up.
  P5  AppleSiliconPciPlatformDxe regresses T8103/J516c bring-up or fails to
      skip apcie,t8142, apcie,t8152, and unrecognized compatibles with 0 writes.

  N1  AuraN1Handoff.c hardcodes J804's single T8152 PERST pad (0x31a00000c)
      instead of accepting the board-dynamic T8152 GPIO range
      [0x31a000000, 0x31a044000) matching Aura n1_gen3_discover() and Glass
      AppleCentauriBus.c (while rejecting out-of-range/misaligned/wrong-size
      pads with zero hardware reads).
  N2  AuraN1Handoff.c restricts T6050/T6051 root port DID to exact 0x100c106b
      instead of Apple's 0x1000..0x10ff root port DID range (while keeping
      T8142 strict and rejecting non-Apple VIDs or out-of-range DIDs).
  N3  AuraN1Handoff.c breaks freestanding C17 compilation or admits unsupported
      chip IDs / missing T8152 TLBI / invalid T6050/T6051 DART or PERST pads.

  M1  AppleMtpHidDxe.c contains a hardcoded "J815" board string check for
      SMC GPIO reset instead of using PCD + live ADT properties.
  M2  AppleMtpHidDxe.c misses function-ipd-pwr-seq-control on /arm-io/mtp or
      /arm-io/mtp/iop-mtp-nub/multi-touch, misses /chosen/aura,mtp-require-smc-gpio-reset,
      misfires on empty (0-byte) function-ipd-pwr-seq-control, or falsely
      matches plain function-afe-reset (breaking J813/J516c UEFI SimplePointer).

  B1  AcpiMediaBatteryPublisher.c contains a #if SILICON_PLATFORM J414s media
      fallback, fails to return EFI_NOT_FOUND from NtasiSelectMediaDevices() on
      unsupported chip IDs or desktop Macs sharing T6020/T6021 silicon (Mac
      mini / Mac Studio), falls back to build-time PcdAppleSocIdentifier when
      live ADT /chosen exists with missing/zero chip-id, or breaks J414s/J514s/
      J516c media publication.
  B2  AcpiMediaBatteryPublisher.c NtasiInstallWirelessDartTable() fallback
      ignores live ADT /chosen/chip-id when /arm-io/dart-apcie0 is absent.
  B3  AcpiMediaBatteryPublisher.c NtasiPlatformHasBattery() regresses desktop
      omission or laptop BAT0 publication.

  U1  AppleUsbTypeCBringupDxe.c AtcPhyResolveProfile() only checks atc-phyN
      compatible and misses usb-drdN compatible fallback (usb-drd,t6030/t6031/
      t6032/t6034/t6051/t8152/t8140) or /chosen/chip-id 0x8130 parity, or
      introduces a build-time PcdAppleSocIdentifier comparison.
  U2  AppleUsbTypeCBringupDxe.c programs wrong GUSB3PIPECTL.SUSPHY /
      GUSB2PHYCFG.SUSPHY / GUSB2PHYCFG.ENBLSLPM bits on t6030, t6031, t6032,
      t6034, t6051, t8152, t8140, or legacy t8103 under PcdApplePowerOffUsb2WhenIdle
      TRUE or FALSE, or mis-prioritizes multi-entry compatible strings.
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

PCIE_C = MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AppleSiliconPciPlatformDxe/AppleSiliconPciPlatformDxe.c"
PCIE_INF = MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AppleSiliconPciPlatformDxe/AppleSiliconPciPlatformDxe.inf"
N1_C = MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AuraN1Handoff.c"
MEDIA_C = MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AcpiMediaBatteryPublisher.c"
MTP_C = MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AppleMtpHidDxe/AppleMtpHidDxe.c"
TYPEC_C = MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AppleUsbTypeCBringupDxe/AppleUsbTypeCBringupDxe.c"


def _flatten_local_headers(src_path: Path) -> str:
    """Inline #include "..." from the same directory, drop #include <...>."""
    out_lines: list[str] = []
    for line in src_path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("#include <"):
            continue
        if s.startswith('#include "') and s.endswith('"'):
            hdr = s.split('"')[1]
            target = (src_path.parent / hdr).resolve()
            if target.is_file():
                out_lines.append(_flatten_local_headers(target))
            continue
        out_lines.append(line)
    return "\n".join(out_lines) + "\n"


# ---------------------------------------------------------------------------
# Harness 1: AppleSiliconPciPlatformDxe.c (P1-P5)
# ---------------------------------------------------------------------------
PCIE_HOST_H = r'''
#ifndef PCIE_DYNAMIC_HOST_H
#define PCIE_DYNAMIC_HOST_H
#include <assert.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define IN
#define OUT
#define OPTIONAL
#define CONST    const
#define STATIC   static
#define VOID     void
#define EFIAPI
#define TRUE     1
#define FALSE    0

typedef uint8_t   BOOLEAN;
typedef uint8_t   UINT8;
typedef uint16_t  UINT16;
typedef uint32_t  UINT32;
typedef uint64_t  UINT64;
typedef int64_t   INTN;
typedef uint64_t  UINTN;
typedef char      CHAR8;
typedef void     *EFI_HANDLE;
typedef void      EFI_SYSTEM_TABLE;
typedef UINT64    EFI_STATUS;

#define EFI_SUCCESS            0ULL
#define EFI_INVALID_PARAMETER  0x8000000000000002ULL
#define EFI_UNSUPPORTED        0x8000000000000003ULL
#define EFI_OUT_OF_RESOURCES   0x8000000000000009ULL
#define EFI_NOT_FOUND          0x800000000000000EULL
#define EFI_TIMEOUT            0x8000000000000012ULL
#define EFI_ERROR(s)           (((INTN)(s)) < 0)
#define ARRAY_SIZE(a)          (sizeof(a) / sizeof((a)[0]))
#define BIT(n)                 (1U << (n))
#define GENMASK(h, l)          (((~0U) - (1U << (l)) + 1) & (~0U >> (31 - (h))))
#define DEBUG_INFO             0x00000040
#define DEBUG_WARN             0x00000002
#define DEBUG_ERROR            0x80000000
#define DEBUG(x)               do { } while (0)
#define ASSERT_EFI_ERROR(s)    do { if (EFI_ERROR(s)) abort(); } while (0)

typedef struct { uint32_t Data1; uint16_t Data2, Data3; uint8_t Data4[8]; } EFI_GUID;
extern EFI_GUID gEmbeddedGpioProtocolGuid;

#define GPIO_MODE_OUTPUT_0 0
#define GPIO_MODE_OUTPUT_1 1

typedef struct _EMBEDDED_GPIO EMBEDDED_GPIO;
struct _EMBEDDED_GPIO {
  EFI_STATUS (EFIAPI *Get)(EMBEDDED_GPIO *This, UINT32 Gpio, UINTN *Value);
  EFI_STATUS (EFIAPI *Set)(EMBEDDED_GPIO *This, UINT32 Gpio, UINT32 Mode);
};

typedef struct {
  EFI_STATUS (EFIAPI *LocateProtocol)(const EFI_GUID *Protocol, VOID *Reg, VOID **Interface);
} HOST_BS;
extern HOST_BS *gBS;

typedef struct { int id; } dt_node_t;
dt_node_t *dt_get(const char *Name);
dt_node_t *dt_find(dt_node_t *Node, const char *Name);
void      *dt_prop(dt_node_t *Node, const char *Key, UINTN *Len);
void      *dt_node_prop(dt_node_t *Node, const char *Key, UINTN *Len);
int        dt_node_reg(dt_node_t *Node, UINT32 Idx, UINT64 *PAddr, UINT64 *PSize);

UINT32 MmioRead32(UINTN Address);
UINT32 MmioWrite32(UINTN Address, UINT32 Value);
VOID  *AllocateZeroPool(UINTN Size);
VOID   FreePool(VOID *Buffer);
UINTN  MicroSecondDelay(UINTN MicroSeconds);
UINTN  AsciiSPrint(CHAR8 *Buffer, UINTN Size, CONST CHAR8 *Format, ...);
UINTN  AsciiStrLen(CONST CHAR8 *String);
INTN   AsciiStrnCmp(CONST CHAR8 *First, CONST CHAR8 *Second, UINTN Length);
#endif
'''

PCIE_HARNESS_C = r'''
#include "pcie_host.h"
#include <Drivers/AppleSiliconPciPlatformDxe.h>

EFI_GUID gEmbeddedGpioProtocolGuid = { 0 };

typedef struct { UINTN addr; UINT32 val; bool is_write; } MMIO_OP;
typedef struct { UINT32 gpio; UINT32 mode; } GPIO_OP;
typedef struct { UINTN addr; UINT32 val; } REG_SLOT;

static MMIO_OP  g_mmio[4096];
static size_t   g_mmio_cnt;
static GPIO_OP  g_gpio[256];
static size_t   g_gpio_cnt;
static REG_SLOT g_reg_mem[256];
static size_t   g_reg_mem_cnt;

static UINT32 *reg_slot(UINTN addr) {
  for (size_t i = 0; i < g_reg_mem_cnt; i++) {
    if (g_reg_mem[i].addr == addr) return &g_reg_mem[i].val;
  }
  assert(g_reg_mem_cnt < ARRAY_SIZE(g_reg_mem));
  g_reg_mem[g_reg_mem_cnt].addr = addr;
  g_reg_mem[g_reg_mem_cnt].val  = 0;
  return &g_reg_mem[g_reg_mem_cnt++].val;
}

static void seed_mmio(UINTN addr, UINT32 val) {
  *reg_slot(addr) = val;
}

UINT32 MmioRead32(UINTN Address) {
  UINT32 v = *reg_slot(Address);
  if ((Address & 0xFFF) == PHY_LANE_CFG) {
    if (v & PHY_LANE_CFG_REFCLK0REQ) v |= PHY_LANE_CFG_REFCLK0ACK;
    if (v & PHY_LANE_CFG_REFCLK1REQ) v |= PHY_LANE_CFG_REFCLK1ACK;
  }
  if ((Address & 0xFFF) == PORT_STATUS)  v |= PORT_STATUS_READY;
  if ((Address & 0xFFF) == PORT_LINKSTS) v |= PORT_LINKSTS_UP;
  if (g_mmio_cnt < ARRAY_SIZE(g_mmio)) {
    g_mmio[g_mmio_cnt++] = (MMIO_OP){ Address, v, false };
  }
  return v;
}

UINT32 MmioWrite32(UINTN Address, UINT32 Value) {
  *reg_slot(Address) = Value;
  if (g_mmio_cnt < ARRAY_SIZE(g_mmio)) {
    g_mmio[g_mmio_cnt++] = (MMIO_OP){ Address, Value, true };
  }
  return Value;
}

UINTN MicroSecondDelay(UINTN MicroSeconds) { return MicroSeconds; }
VOID *AllocateZeroPool(UINTN Size) { return calloc(1, Size ? Size : 1); }
VOID  FreePool(VOID *Buffer) { free(Buffer); }
UINTN AsciiSPrint(CHAR8 *Buffer, UINTN Size, CONST CHAR8 *Format, ...) {
  va_list ap; va_start(ap, Format);
  int n = vsnprintf(Buffer, Size, Format, ap);
  va_end(ap);
  return n < 0 ? 0 : (UINTN)n;
}
UINTN AsciiStrLen(CONST CHAR8 *String) { return strlen(String); }
INTN  AsciiStrnCmp(CONST CHAR8 *First, CONST CHAR8 *Second, UINTN Length) {
  return strncmp(First, Second, Length);
}

static EFI_STATUS EFIAPI MockGpioGet(EMBEDDED_GPIO *This, UINT32 Gpio, UINTN *Value) {
  (void)This; (void)Gpio; *Value = 0; return EFI_SUCCESS;
}
static EFI_STATUS EFIAPI MockGpioSet(EMBEDDED_GPIO *This, UINT32 Gpio, UINT32 Mode) {
  (void)This;
  if (g_gpio_cnt < ARRAY_SIZE(g_gpio)) g_gpio[g_gpio_cnt++] = (GPIO_OP){ Gpio, Mode };
  return EFI_SUCCESS;
}
static EMBEDDED_GPIO g_mock_gpio = { MockGpioGet, MockGpioSet };
static EFI_STATUS EFIAPI MockLocateProtocol(const EFI_GUID *P, VOID *R, VOID **I) {
  (void)P; (void)R; *I = &g_mock_gpio; return EFI_SUCCESS;
}
static HOST_BS g_mock_bs = { MockLocateProtocol };
HOST_BS *gBS = &g_mock_bs;

typedef struct {
  bool   present;
  UINT32 perst[4];
} MOCK_BRIDGE;

typedef struct {
  const char  *apcie_path;
  const char  *compat;
  size_t       compat_len;
  UINT32       ports_prop;
  UINT64       regs[64][2];
  size_t       reg_count;
  MOCK_BRIDGE  bridges[8];

  bool         has_clock_gates;
  UINT32       clock_gates[8];
  size_t       clock_gates_bytes;

  bool         has_pmgr;
  bool         pmgr_on_child;
  bool         pmgr_use_groups;
  UINT8        pmgr_devices[16 * 48];
  size_t       pmgr_devices_len;
  UINT32       pmgr_ps_table[24];
  size_t       pmgr_ps_table_bytes;
  UINT64       pmgr_regs[8][2];
  size_t       pmgr_reg_count;
  bool         has_die_stride;
  UINT64       die_stride;
} MOCK_DT;

static MOCK_DT   D;
static dt_node_t g_apcie_node = {1};
static dt_node_t g_bridge_nodes[8];
static dt_node_t g_pmgr_node = {2};
static dt_node_t g_pmgr_child_node = {3};
static UINT8     g_dummy_reg_buf[64 * 16];

dt_node_t *dt_get(const char *Name) {
  if (D.apcie_path && !strcmp(Name, D.apcie_path)) return &g_apcie_node;
  if (D.has_pmgr && !strcmp(Name, "/arm-io/pmgr")) return &g_pmgr_node;
  if (D.has_pmgr && D.pmgr_on_child && !strcmp(Name, "/arm-io/pmgr-child")) return &g_pmgr_child_node;
  return NULL;
}

dt_node_t *dt_find(dt_node_t *Node, const char *Name) {
  if (Node != &g_apcie_node || !Name) return NULL;
  const char *p = (Name[0] == '/') ? Name + 1 : Name;
  for (unsigned i = 0; i < 8; i++) {
    char expected[24];
    snprintf(expected, sizeof(expected), "pci-bridge%u", i);
    if (!strcmp(p, expected)) return D.bridges[i].present ? &g_bridge_nodes[i] : NULL;
  }
  return NULL;
}

void *dt_prop(dt_node_t *Node, const char *Key, UINTN *Len) {
  if (Node == &g_apcie_node) {
    if (!strcmp(Key, "compatible") && D.compat) { if (Len) *Len = D.compat_len; return (void *)D.compat; }
    if (!strcmp(Key, "#ports")) { if (Len) *Len = sizeof(UINT32); return &D.ports_prop; }
    if (!strcmp(Key, "reg")) { if (Len) *Len = D.reg_count * 16; return D.reg_count ? g_dummy_reg_buf : NULL; }
    if (!strcmp(Key, "clock-gates") && D.has_clock_gates) {
      if (Len) *Len = D.clock_gates_bytes;
      return D.clock_gates;
    }
    return NULL;
  }
  if ((Node == &g_pmgr_node && !D.pmgr_on_child) || (Node == &g_pmgr_child_node && D.pmgr_on_child)) {
    if (!strcmp(Key, "devices") && D.pmgr_devices_len) {
      if (Len) *Len = D.pmgr_devices_len;
      return D.pmgr_devices;
    }
    if (!strcmp(Key, "ps-regs") && !D.pmgr_use_groups && D.pmgr_ps_table_bytes) {
      if (Len) *Len = D.pmgr_ps_table_bytes;
      return D.pmgr_ps_table;
    }
    if (!strcmp(Key, "ps-groups") && D.pmgr_use_groups && D.pmgr_ps_table_bytes) {
      if (Len) *Len = D.pmgr_ps_table_bytes;
      return D.pmgr_ps_table;
    }
    if (!strcmp(Key, "die-stride") && D.has_die_stride) {
      if (Len) *Len = sizeof(UINT64);
      return &D.die_stride;
    }
    return NULL;
  }
  for (unsigned i = 0; i < 8; i++) {
    if (Node == &g_bridge_nodes[i] && !strcmp(Key, "function-perst")) {
      if (Len) *Len = sizeof(D.bridges[i].perst);
      return D.bridges[i].perst;
    }
  }
  return NULL;
}
void *dt_node_prop(dt_node_t *Node, const char *Key, UINTN *Len) { return dt_prop(Node, Key, Len); }

int dt_node_reg(dt_node_t *Node, UINT32 Idx, UINT64 *PAddr, UINT64 *PSize) {
  if (Node == &g_apcie_node) {
    if (Idx >= D.reg_count) return 1;
    if (PAddr) *PAddr = D.regs[Idx][0];
    if (PSize) *PSize = D.regs[Idx][1];
    return 0;
  }
  if ((Node == &g_pmgr_node && !D.pmgr_on_child) || (Node == &g_pmgr_child_node && D.pmgr_on_child)) {
    if (Idx >= D.pmgr_reg_count) return 1;
    if (PAddr) *PAddr = D.pmgr_regs[Idx][0];
    if (PSize) *PSize = D.pmgr_regs[Idx][1];
    return 0;
  }
  return 1;
}

EFI_STATUS EFIAPI AppleSiliconPciPlatformDxeInitialize(EFI_HANDLE, EFI_SYSTEM_TABLE *);

static void reset_dt(void) {
  memset(&D, 0, sizeof(D));
  g_mmio_cnt = 0; g_gpio_cnt = 0; g_reg_mem_cnt = 0;
}

static bool wrote_addr(UINTN addr) {
  for (size_t i = 0; i < g_mmio_cnt; i++) {
    if (g_mmio[i].is_write && g_mmio[i].addr == addr) return true;
  }
  return false;
}

static size_t write_count(void) {
  size_t n = 0;
  for (size_t i = 0; i < g_mmio_cnt; i++) if (g_mmio[i].is_write) n++;
  return n;
}

static void add_bridge(unsigned idx, UINT32 pin) {
  D.bridges[idx].present = true;
  D.bridges[idx].perst[2] = pin;
  D.bridges[idx].perst[3] = 0;
}

static void setup_soc(const char *path, const char *compat, UINT32 shared,
                      UINT32 per_port, UINT32 nports, UINT64 rc_base,
                      UINT64 port0_base, UINT64 phy0_base) {
  reset_dt();
  D.apcie_path = path;
  D.compat = compat;
  D.compat_len = strlen(compat) + 1;
  D.ports_prop = nports;
  D.reg_count = shared + nports * per_port;
  D.regs[0][0] = 0x580000000ULL; D.regs[0][1] = 0x10000000ULL;
  D.regs[1][0] = rc_base;        D.regs[1][1] = 0x4000ULL;
  for (UINT32 p = 0; p < nports; p++) {
    UINT32 idx = shared + p * per_port;
    D.regs[idx][0] = port0_base + (UINT64)p * 0x1000000ULL;
    D.regs[idx][1] = 0x8000ULL;
    D.regs[idx + 2][0] = phy0_base + (UINT64)p * 0x4000ULL;
    D.regs[idx + 2][1] = 0x4000ULL;
  }
}

static void pmgr_add_dev_u8(unsigned slot, UINT8 id1, UINT8 flags, UINT8 psreg_idx, UINT8 addr_off_shr3) {
  UINT8 *e = D.pmgr_devices + slot * 48;
  memset(e, 0, 48);
  e[0] = flags;
  e[3] = id1;
  e[10] = addr_off_shr3;
  e[11] = psreg_idx;
  if ((slot + 1) * 48 > D.pmgr_devices_len) D.pmgr_devices_len = (slot + 1) * 48;
}

static void pmgr_add_dev_u16_psreg(unsigned slot, UINT16 id2, UINT8 flags, UINT8 psreg_idx, UINT8 addr_off_shr3) {
  UINT8 *e = D.pmgr_devices + slot * 48;
  memset(e, 0, 48);
  e[0] = flags;
  e[10] = addr_off_shr3;
  e[11] = psreg_idx;
  e[26] = (UINT8)(id2 & 0xFF);
  e[27] = (UINT8)((id2 >> 8) & 0xFF);
  if ((slot + 1) * 48 > D.pmgr_devices_len) D.pmgr_devices_len = (slot + 1) * 48;
}

static void pmgr_add_dev_u16_group(unsigned slot, UINT16 id2, UINT8 flags, UINT8 grp, UINT32 off) {
  UINT8 *e = D.pmgr_devices + slot * 48;
  UINT32 gw = ((UINT32)grp << 24) | (off & 0xFFFFFFu);
  memset(e, 0, 48);
  e[0] = flags;
  e[16] = (UINT8)(gw & 0xFF);
  e[17] = (UINT8)((gw >> 8) & 0xFF);
  e[18] = (UINT8)((gw >> 16) & 0xFF);
  e[19] = (UINT8)((gw >> 24) & 0xFF);
  e[26] = (UINT8)(id2 & 0xFF);
  e[27] = (UINT8)((id2 >> 8) & 0xFF);
  if ((slot + 1) * 48 > D.pmgr_devices_len) D.pmgr_devices_len = (slot + 1) * 48;
}

int main(void) {
  /* P1 + P2: apcie,t6041 (shared=7, /arm-io/apcie0) derives T602x+ layout from ADT alone */
  setup_soc("/arm-io/apcie0", "apcie,t6041", 7, 7, 4, 0x214000000ULL, 0x210028000ULL, 0x217020000ULL);
  add_bridge(0, 0x61); add_bridge(2, 0x63);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(wrote_addr(0x210028000ULL + PORT_T602X_PERST));
  assert(wrote_addr(0x212028000ULL + PORT_T602X_PERST));
  assert(!wrote_addr(0x210028000ULL + PORT_PERST));
  assert(!wrote_addr(0x217020000ULL + PHY_LANE_CTL));
  assert(!wrote_addr(0x210028000ULL + PORT_REFCLK));

  /* P3a: T8103 (u8 PMGR ID + ps-regs) powered ON -> succeeds with pre-T602x regs */
  setup_soc("/arm-io/apcie", "apcie,t8103", 6, 5, 3, 0x680000000ULL, 0x681000000ULL, 0x680084000ULL);
  add_bridge(0, 0x20);
  D.has_clock_gates = true; D.clock_gates[0] = 0x22; D.clock_gates_bytes = 4;
  D.has_pmgr = true; D.pmgr_use_groups = false;
  D.pmgr_regs[0][0] = 0x23b700000ULL; D.pmgr_regs[0][1] = 0x10000ULL; D.pmgr_reg_count = 1;
  D.pmgr_ps_table[0] = 0; D.pmgr_ps_table[1] = 0x400; D.pmgr_ps_table[2] = 0; D.pmgr_ps_table_bytes = 12;
  pmgr_add_dev_u8(0, 0x01, 0, 0, 0x00);
  pmgr_add_dev_u8(1, 0x22, 0, 0, 0x10); /* PS addr = 0x23b700480 */
  seed_mmio(0x23b700480ULL, 0xFFu);     /* ACTUAL=0xF, TARGET=0xF */
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(wrote_addr(0x681000000ULL + PORT_PERST));
  assert(wrote_addr(0x680084000ULL + PHY_LANE_CTL));

  /* P3b: T8103 unpowered (PS_ACTUAL == 0, PS_TARGET == 0xF) -> fail closed, 0 writes */
  setup_soc("/arm-io/apcie", "apcie,t8103", 6, 5, 3, 0x680000000ULL, 0x681000000ULL, 0x680084000ULL);
  add_bridge(0, 0x20);
  D.has_clock_gates = true; D.clock_gates[0] = 0x22; D.clock_gates_bytes = 4;
  D.has_pmgr = true; D.pmgr_use_groups = false;
  D.pmgr_regs[0][0] = 0x23b700000ULL; D.pmgr_regs[0][1] = 0x10000ULL; D.pmgr_reg_count = 1;
  D.pmgr_ps_table[0] = 0; D.pmgr_ps_table[1] = 0x400; D.pmgr_ps_table[2] = 0; D.pmgr_ps_table_bytes = 12;
  pmgr_add_dev_u8(0, 0x01, 0, 0, 0x00);
  pmgr_add_dev_u8(1, 0x22, 0, 0, 0x10);
  seed_mmio(0x23b700480ULL, 0x0Fu); /* ACTUAL=0 (off!) */
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(write_count() == 0 && g_gpio_cnt == 0);

  /* P3c: J516c (apcie,t6031, u16 IDs + ps-regs + virtual gate) active -> succeeds; DEV_DISABLE -> blocked */
  setup_soc("/arm-io/apcie0", "apcie,t6031", 8, 5, 4, 0x591000000ULL, 0x594008000ULL, 0x59e020000ULL);
  add_bridge(0, 0x42);
  D.has_clock_gates = true; D.clock_gates[0] = 0x0101; D.clock_gates[1] = 0x0102; D.clock_gates_bytes = 8;
  D.has_pmgr = true; D.pmgr_use_groups = false;
  D.pmgr_regs[0][0] = 0x292280000ULL; D.pmgr_regs[0][1] = 0x10000ULL; D.pmgr_reg_count = 1;
  D.pmgr_ps_table[0] = 0; D.pmgr_ps_table[1] = 0x100; D.pmgr_ps_table[2] = 0; D.pmgr_ps_table_bytes = 12;
  pmgr_add_dev_u16_psreg(0, 0x0101, 0x10, 0, 0x00); /* virtual gate */
  pmgr_add_dev_u16_psreg(1, 0x0102, 0x00, 0, 0x04); /* real gate @ 0x292280120 */
  seed_mmio(0x292280120ULL, 0xFFu);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(wrote_addr(0x594008000ULL + PORT_T602X_PERST));

  /* Now set DEV_DISABLE (BIT10) -> must fail closed */
  g_mmio_cnt = 0; g_gpio_cnt = 0;
  seed_mmio(0x292280120ULL, 0x4FFu);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(write_count() == 0 && g_gpio_cnt == 0);

  /* P3d: T6050 ps-groups + multi-die die-stride + /arm-io/pmgr-child fallback */
  setup_soc("/arm-io/apcie0", "apcie,t6050", 16, 6, 4, 0x214000000ULL, 0x210028000ULL, 0x217010000ULL);
  add_bridge(0, 0x80);
  D.has_clock_gates = true;
  D.clock_gates[0] = (1U << 28) | 0x0205U; /* die 1, dev 0x205 */
  D.clock_gates_bytes = 4;
  D.has_pmgr = true; D.pmgr_on_child = true; D.pmgr_use_groups = true;
  D.has_die_stride = true; D.die_stride = 0x4000000000ULL;
  D.pmgr_regs[0][0] = 0x290000000ULL; D.pmgr_regs[0][1] = 0x10000ULL; D.pmgr_reg_count = 1;
  D.pmgr_ps_table[0] = 0; D.pmgr_ps_table[1] = 0; D.pmgr_ps_table[2] = 0; D.pmgr_ps_table_bytes = 12;
  pmgr_add_dev_u16_group(0, 0x0200, 0x00, 0, 0x100);
  pmgr_add_dev_u16_group(1, 0x0205, 0x00, 0, 0x520); /* die 1 -> 0x4290000520 */
  seed_mmio(0x4290000520ULL, 0x00u); /* off */
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(write_count() == 0 && g_gpio_cnt == 0);

  seed_mmio(0x4290000520ULL, 0xFFu); /* active */
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(wrote_addr(0x210028000ULL + PORT_T602X_PERST));

  /* P3e: clock-gates declared but PMGR absent / malformed length / unknown gate -> fail closed */
  setup_soc("/arm-io/apcie0", "apcie,t6041", 7, 7, 4, 0x214000000ULL, 0x210028000ULL, 0x217020000ULL);
  add_bridge(0, 0x61);
  D.has_clock_gates = true; D.clock_gates[0] = 0x0010; D.clock_gates_bytes = 4;
  D.has_pmgr = false;
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(write_count() == 0 && g_gpio_cnt == 0);

  D.has_pmgr = true; D.clock_gates_bytes = 6; /* malformed */
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(write_count() == 0 && g_gpio_cnt == 0);

  /* P4: Zero ECAM/RC base and undersized port/PHY reg windows fail closed */
  setup_soc("/arm-io/apcie0", "apcie,t6031", 8, 5, 4, 0x591000000ULL, 0x594008000ULL, 0x59e020000ULL);
  D.regs[0][0] = 0; add_bridge(0, 0x42);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(write_count() == 0 && g_gpio_cnt == 0);

  setup_soc("/arm-io/apcie0", "apcie,t6031", 8, 5, 4, 0x591000000ULL, 0x594008000ULL, 0x59e020000ULL);
  D.regs[8][1] = 0x200ULL;           /* port 0 undersized (< 0x900) -> skip port 0 */
  D.regs[8 + 5 + 2][1] = 0x08ULL;    /* port 1 PHY undersized (< 0x10) -> skip port 1 */
  add_bridge(0, 0x40); add_bridge(1, 0x41); add_bridge(2, 0x42);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(!wrote_addr(0x594008000ULL + PORT_APPCLK));
  assert(!wrote_addr(0x595008000ULL + PORT_APPCLK));
  assert(wrote_addr(0x596008000ULL + PORT_T602X_PERST));

  /* P5: Unrecognized compatible -> fail closed */
  setup_soc("/arm-io/apcie0", "apcie,t9999", 8, 5, 4, 0x591000000ULL, 0x594008000ULL, 0x59e020000ULL);
  add_bridge(0, 0x42);
  assert(AppleSiliconPciPlatformDxeInitialize(NULL, NULL) == EFI_SUCCESS);
  assert(write_count() == 0 && g_gpio_cnt == 0);

  printf("{\"suite\":\"pcie-dynamic-adt\",\"result\":\"passed\"}\n");
  return 0;
}
'''

# ---------------------------------------------------------------------------
# Harness 2: AuraN1Handoff.c (N1-N3)
# ---------------------------------------------------------------------------
N1_HARNESS_C = r'''
#include <IndustryStandard/AuraN1Handoff.h>
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

struct mock_n1 {
  unsigned reads;
  uint32_t chip;
  uint32_t rp_id;
  uint32_t caps;
  uint64_t dart_base;
  uint64_t port_base;
};

static void put16(unsigned char *p, uint16_t v) { p[0] = (unsigned char)v; p[1] = (unsigned char)(v >> 8); }
static void put32(unsigned char *p, uint32_t v) { for (unsigned i = 0; i < 4; i++) p[i] = (unsigned char)(v >> (i * 8)); }
static void put64(unsigned char *p, uint64_t v) { put32(p, (uint32_t)v); put32(p + 4, (uint32_t)(v >> 32)); }

static int mock_read32(void *ctx, uint64_t addr, uint32_t *out) {
  struct mock_n1 *m = ctx;
  m->reads++;
  if (addr == AURA_N1_CAPS_ADDRESS) { *out = m->caps; return 0; }
  if (addr == m->port_base + 0x208u) { *out = 1u; return 0; }
  if (addr == UINT64_C(0x1cb0000000)) { *out = m->rp_id; return 0; }
  if (addr == UINT64_C(0x1cb0100000)) { *out = 0x1900106bu; return 0; }
  if (addr == UINT64_C(0x1cb0101000) || addr == UINT64_C(0x1cb0102000)) { *out = UINT32_MAX; return 0; }
  if (addr == UINT64_C(0x1cb0100004)) { *out = 2u; return 0; }
  if (addr == UINT64_C(0x1cb0100010)) { *out = 0x8000000cu; return 0; }
  if (addr == UINT64_C(0x1cb0100014)) { *out = 0u; return 0; }
  if (addr == UINT64_C(0xb80008000))  { *out = 0u; return 0; }
  if (addr == m->dart_base + 0x0u)    { *out = 14u << 24; return 0; }
  if (addr == m->dart_base + 0x8u)    { *out = (m->chip == 0x8152u) ? 0x2a2a0300u : (42u << 24 | 40u << 16 | 0x203u); return 0; }
  if (addr == m->dart_base + 0xcu)    { *out = 19u; return 0; }
  if (addr == m->dart_base + 0x200u || addr == m->dart_base + 0x1000u || addr == m->dart_base + 0x1400u) { *out = 0u; return 0; }
  assert(0 && "unexpected read32 address");
  return -1;
}

static void build_record(unsigned char rec[128], uint32_t chip, uint32_t board, const uint64_t res[6][2]) {
  memset(rec, 0, 128);
  put32(rec + 0, 0x4831574eu);
  put16(rec + 4, 1);
  put16(rec + 6, 128);
  put32(rec + 8, 7);
  put32(rec + 12, chip);
  put32(rec + 16, board);
  put32(rec + 20, 0x32354776u);
  put16(rec + 24, 0x100);
  put16(rec + 26, 0x101);
  put16(rec + 28, 0x102);
  for (unsigned i = 0; i < 6; i++) {
    put64(rec + 32 + i * 16, res[i][0]);
    put64(rec + 40 + i * 16, res[i][1]);
  }
}

int main(void) {
  unsigned char rec[128];
  struct mock_n1 m;
  struct aura_n1_reader r = { &m, mock_read32 };

  /* N1: T8152 dynamic PERST GPIO range [0x31a000000, 0x31a044000) */
  uint64_t t8152_res[6][2] = {
    {UINT64_C(0x1cb0000000), 0x200000}, {UINT64_C(0x388000000), 0x20000},
    {UINT64_C(0x388028000), 0x4000},    {UINT64_C(0x38f010000), 0x1000},
    {UINT64_C(0x31a00000c), 4},         {UINT64_C(0xb80000000), 0x600000}
  };
  /* J804 exact pad 0x31a00000c -> pass */
  m = (struct mock_n1){ 0, 0x8152u, 0x100c106bu, AURA_N1_CAP_TLBI, 0x388000000ULL, 0x388028000ULL };
  build_record(rec, 0x8152u, 0x22u, t8152_res);
  assert(aura_n1_validate(rec, sizeof(rec), 0x8152u, 0x22u, &r) == 0);

  /* Sibling T8152 board pad 0x31a000300 and upper bound 0x31a043ffc -> pass! */
  t8152_res[4][0] = UINT64_C(0x31a000300);
  m = (struct mock_n1){ 0, 0x8152u, 0x100d106bu, AURA_N1_CAP_TLBI, 0x388000000ULL, 0x388028000ULL };
  build_record(rec, 0x8152u, 0x28u, t8152_res);
  assert(aura_n1_validate(rec, sizeof(rec), 0x8152u, 0x28u, &r) == 0);

  t8152_res[4][0] = UINT64_C(0x31a043ffc);
  m = (struct mock_n1){ 0, 0x8152u, 0x100c106bu, AURA_N1_CAP_TLBI, 0x388000000ULL, 0x388028000ULL };
  build_record(rec, 0x8152u, 0x28u, t8152_res);
  assert(aura_n1_validate(rec, sizeof(rec), 0x8152u, 0x28u, &r) == 0);

  /* T8152 out-of-range / misaligned / wrong-size PERST -> -1 with 0 hardware reads */
  const uint64_t bad_t8152_pads[3] = { UINT64_C(0x319fffffc), UINT64_C(0x31a044000), UINT64_C(0x31a00000e) };
  for (unsigned i = 0; i < 3; i++) {
    t8152_res[4][0] = bad_t8152_pads[i]; t8152_res[4][1] = 4;
    m = (struct mock_n1){ 0, 0x8152u, 0x100c106bu, AURA_N1_CAP_TLBI, 0x388000000ULL, 0x388028000ULL };
    build_record(rec, 0x8152u, 0x22u, t8152_res);
    assert(aura_n1_validate(rec, sizeof(rec), 0x8152u, 0x22u, &r) == -1);
    assert(m.reads == 0);
  }
  t8152_res[4][0] = UINT64_C(0x31a00000c); t8152_res[4][1] = 8;
  m = (struct mock_n1){ 0, 0x8152u, 0x100c106bu, AURA_N1_CAP_TLBI, 0x388000000ULL, 0x388028000ULL };
  build_record(rec, 0x8152u, 0x22u, t8152_res);
  assert(aura_n1_validate(rec, sizeof(rec), 0x8152u, 0x22u, &r) == -1 && m.reads == 0);

  /* T8152 missing N1CAPS TLBI -> -3 */
  t8152_res[4][1] = 4;
  m = (struct mock_n1){ 0, 0x8152u, 0x100c106bu, 0u, 0x388000000ULL, 0x388028000ULL };
  build_record(rec, 0x8152u, 0x22u, t8152_res);
  assert(aura_n1_validate(rec, sizeof(rec), 0x8152u, 0x22u, &r) == -3);

  /* N2: T6050 & T6051 accept Apple 0x1000..0x10ff root port DIDs and reject non-Apple / out-of-range */
  uint64_t t6050_res[6][2] = {
    {UINT64_C(0x1cb0000000), 0x200000}, {UINT64_C(0x410000000), 0x20000},
    {UINT64_C(0x410028000), 0x4000},    {UINT64_C(0x417010000), 0x1000},
    {UINT64_C(0x29c000300), 4},         {UINT64_C(0xb80000000), 0x600000}
  };
  const uint32_t t605x[2] = { 0x6050u, 0x6051u };
  for (unsigned c = 0; c < 2; c++) {
    m = (struct mock_n1){ 0, t605x[c], 0x100c106bu, 0u, 0x410000000ULL, 0x410028000ULL };
    build_record(rec, t605x[c], 0x08u, t6050_res);
    assert(aura_n1_validate(rec, sizeof(rec), t605x[c], 0x08u, &r) == 0);

    /* Alternate Apple root port DID in 0x1000..0x10ff */
    m = (struct mock_n1){ 0, t605x[c], 0x100e106bu, 0u, 0x410000000ULL, 0x410028000ULL };
    assert(aura_n1_validate(rec, sizeof(rec), t605x[c], 0x08u, &r) == 0);

    /* Non-Apple VID or out-of-range DID rejected */
    m = (struct mock_n1){ 0, t605x[c], 0x100c14e4u, 0u, 0x410000000ULL, 0x410028000ULL };
    assert(aura_n1_validate(rec, sizeof(rec), t605x[c], 0x08u, &r) == -3);
    m = (struct mock_n1){ 0, t605x[c], 0x1100106bu, 0u, 0x410000000ULL, 0x410028000ULL };
    assert(aura_n1_validate(rec, sizeof(rec), t605x[c], 0x08u, &r) == -3);
  }

  /* N3: Unsupported chips fail closed with 0 hardware reads */
  const uint32_t bad_chips[] = { 0x8103u, 0x6000u, 0x8112u, 0x6020u, 0x6031u, 0x8132u, 0x6040u, 0x6041u, 0u };
  for (unsigned i = 0; i < sizeof(bad_chips) / sizeof(bad_chips[0]); i++) {
    m = (struct mock_n1){ 0, bad_chips[i], 0x100c106bu, 0u, 0x488000000ULL, 0x488028000ULL };
    build_record(rec, bad_chips[i], 0x24u, t6050_res);
    assert(aura_n1_validate(rec, sizeof(rec), bad_chips[i], 0x24u, &r) == -1);
    assert(m.reads == 0);
  }

  printf("{\"suite\":\"n1-handoff-dynamic\",\"result\":\"passed\"}\n");
  return 0;
}
'''

# ---------------------------------------------------------------------------
# Harness 3: AppleMtpHidDxe.c MtpBoardRequiresSmcGpioReset() (M1-M2)
# ---------------------------------------------------------------------------
MTP_HARNESS_C = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define IN
#define OUT
#define CONST    const
#define STATIC   static
#define EFIAPI
#define TRUE     1
#define FALSE    0
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define STATIC_ASSERT _Static_assert
#define OFFSET_OF(t, f) offsetof(t, f)
#define SIGNATURE_32(a, b, c, d) ((UINT32)(a) | ((UINT32)(b) << 8) | ((UINT32)(c) << 16) | ((UINT32)(d) << 24))
#define BASE_CR(r, t, f) ((t *)((char *)(r) - offsetof(t, f)))
#define MAX_UINT64 UINT64_MAX

typedef void      VOID;
typedef uint8_t   BOOLEAN;
typedef uint8_t   UINT8;
typedef uint16_t  UINT16;
typedef int16_t   INT16;
typedef uint32_t  UINT32;
typedef int32_t   INT32;
typedef uint64_t  UINT64;
typedef int64_t   INTN;
typedef uint64_t  UINTN;
typedef char      CHAR8;
typedef uint16_t  CHAR16;
typedef void     *EFI_HANDLE;
typedef void     *EFI_EVENT;
typedef UINTN     EFI_TPL;
typedef void      EFI_SYSTEM_TABLE;
typedef UINT64    EFI_STATUS;

#define EFI_SUCCESS            0ULL
#define EFI_INVALID_PARAMETER  0x8000000000000002ULL
#define EFI_UNSUPPORTED        0x8000000000000003ULL
#define EFI_NOT_READY          0x8000000000000006ULL
#define EFI_DEVICE_ERROR       0x8000000000000007ULL
#define EFI_OUT_OF_RESOURCES   0x8000000000000009ULL
#define EFI_NOT_FOUND          0x800000000000000EULL
#define EFI_ACCESS_DENIED      0x800000000000000FULL
#define EFI_ABORTED            0x8000000000000015ULL
#define EFI_COMPROMISED_DATA   0x8000000000000021ULL
#define EFI_ERROR(s)           (((INTN)(s)) < 0)

#define DEBUG_INFO  0x40
#define DEBUG_WARN  0x02
#define DEBUG_ERROR 0x80000000
#define DEBUG(x)    do { } while (0)

#define TPL_CALLBACK 8
#define TPL_NOTIFY   16
#define TPL_HIGH_LEVEL 31
#define EVT_NOTIFY_WAIT 0x100
#define EVT_NOTIFY_SIGNAL 0x200
#define EVT_TIMER 0x80000000
#define TimerCancel 0
#define TimerPeriodic 1
#define ByProtocol 2
#define EFI_NATIVE_INTERFACE 0
#define EFI_FILE_MODE_READ 1
#define EFI_TOGGLE_STATE_VALID 0x80
#define SCAN_NULL 0
#define CHAR_NULL 0
#define HARDWARE_DEVICE_PATH 1
#define HW_VENDOR_DP 4
#define END_DEVICE_PATH_TYPE 0x7F
#define END_ENTIRE_DEVICE_PATH_SUBTYPE 0xFF
#define EFI_MEMORY_UC 0x1ULL
#define EFI_MEMORY_WC 0x2ULL
#define EFI_MEMORY_WT 0x4ULL
#define EFI_MEMORY_WB 0x8ULL
#define EFI_MEMORY_XP 0x4000ULL

typedef struct { uint32_t Data1; uint16_t Data2, Data3; uint8_t Data4[8]; } EFI_GUID;
typedef struct _LIST_ENTRY { struct _LIST_ENTRY *ForwardLink, *BackLink; } LIST_ENTRY;
typedef struct { UINT8 Type, SubType; UINT8 Length[2]; } EFI_DEVICE_PATH_PROTOCOL;
typedef struct { EFI_DEVICE_PATH_PROTOCOL Header; EFI_GUID Guid; } VENDOR_DEVICE_PATH;
typedef struct { UINT16 ScanCode; CHAR16 UnicodeChar; } EFI_INPUT_KEY;
typedef UINT8 EFI_KEY_TOGGLE_STATE;
typedef struct { UINT32 KeyShiftState; EFI_KEY_TOGGLE_STATE KeyToggleState; } EFI_KEY_STATE;
typedef struct { EFI_INPUT_KEY Key; EFI_KEY_STATE KeyState; } EFI_KEY_DATA;
typedef EFI_STATUS (EFIAPI *EFI_KEY_NOTIFY_FUNCTION)(EFI_KEY_DATA *);
typedef struct _EFI_SIMPLE_TEXT_INPUT_PROTOCOL {
  EFI_STATUS (EFIAPI *Reset)(struct _EFI_SIMPLE_TEXT_INPUT_PROTOCOL *, BOOLEAN);
  EFI_STATUS (EFIAPI *ReadKeyStroke)(struct _EFI_SIMPLE_TEXT_INPUT_PROTOCOL *, EFI_INPUT_KEY *);
  EFI_EVENT WaitForKey;
} EFI_SIMPLE_TEXT_INPUT_PROTOCOL;
typedef struct _EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL {
  EFI_STATUS (EFIAPI *Reset)(struct _EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL *, BOOLEAN);
  EFI_STATUS (EFIAPI *ReadKeyStrokeEx)(struct _EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL *, EFI_KEY_DATA *);
  EFI_EVENT WaitForKeyEx;
  EFI_STATUS (EFIAPI *SetState)(struct _EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL *, EFI_KEY_TOGGLE_STATE *);
  EFI_STATUS (EFIAPI *RegisterKeyNotify)(struct _EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL *, EFI_KEY_DATA *, EFI_KEY_NOTIFY_FUNCTION, VOID **);
  EFI_STATUS (EFIAPI *UnregisterKeyNotify)(struct _EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL *, VOID *);
} EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL;
typedef struct { UINT64 ResolutionX, ResolutionY, ResolutionZ; BOOLEAN LeftButton, RightButton; } EFI_SIMPLE_POINTER_MODE;
typedef struct { INT32 RelativeMovementX, RelativeMovementY, RelativeMovementZ; BOOLEAN LeftButton, RightButton; } EFI_SIMPLE_POINTER_STATE;
typedef struct _EFI_SIMPLE_POINTER_PROTOCOL {
  EFI_STATUS (EFIAPI *Reset)(struct _EFI_SIMPLE_POINTER_PROTOCOL *, BOOLEAN);
  EFI_STATUS (EFIAPI *GetState)(struct _EFI_SIMPLE_POINTER_PROTOCOL *, EFI_SIMPLE_POINTER_STATE *);
  EFI_EVENT WaitForInput;
  EFI_SIMPLE_POINTER_MODE *Mode;
} EFI_SIMPLE_POINTER_PROTOCOL;
typedef struct { UINT32 MediaId; BOOLEAN MediaPresent, LogicalPartition; UINT32 BlockSize; UINT64 LastBlock; } EFI_BLOCK_IO_MEDIA;
typedef struct _EFI_BLOCK_IO_PROTOCOL {
  EFI_BLOCK_IO_MEDIA *Media;
  EFI_STATUS (EFIAPI *ReadBlocks)(struct _EFI_BLOCK_IO_PROTOCOL *, UINT32, UINT64, UINTN, VOID *);
} EFI_BLOCK_IO_PROTOCOL;
typedef struct _EFI_FILE_PROTOCOL {
  EFI_STATUS (EFIAPI *Open)(struct _EFI_FILE_PROTOCOL *, struct _EFI_FILE_PROTOCOL **, CHAR16 *, UINT64, UINT64);
  EFI_STATUS (EFIAPI *Close)(struct _EFI_FILE_PROTOCOL *);
  EFI_STATUS (EFIAPI *Read)(struct _EFI_FILE_PROTOCOL *, UINTN *, VOID *);
} EFI_FILE_PROTOCOL;
typedef struct _EFI_SIMPLE_FILE_SYSTEM_PROTOCOL {
  EFI_STATUS (EFIAPI *OpenVolume)(struct _EFI_SIMPLE_FILE_SYSTEM_PROTOCOL *, EFI_FILE_PROTOCOL **);
} EFI_SIMPLE_FILE_SYSTEM_PROTOCOL;

typedef enum { EfiGcdMemoryTypeNonExistent = 0, EfiGcdMemoryTypeReserved = 1, EfiGcdMemoryTypeSystemMemory = 2, EfiGcdMemoryTypeMemoryMappedIo = 3 } EFI_GCD_MEMORY_TYPE;
typedef struct { UINT64 BaseAddress, Length; EFI_GCD_MEMORY_TYPE GcdMemoryType; } EFI_GCD_MEMORY_SPACE_DESCRIPTOR;

typedef struct {
  EFI_TPL (EFIAPI *RaiseTPL)(EFI_TPL);
  VOID (EFIAPI *RestoreTPL)(EFI_TPL);
  EFI_STATUS (EFIAPI *SignalEvent)(EFI_EVENT);
  EFI_STATUS (EFIAPI *SetTimer)(EFI_EVENT, int, UINT64);
  EFI_STATUS (EFIAPI *LocateHandleBuffer)(int, const EFI_GUID *, VOID *, UINTN *, EFI_HANDLE **);
  EFI_STATUS (EFIAPI *HandleProtocol)(EFI_HANDLE, const EFI_GUID *, VOID **);
  EFI_STATUS (EFIAPI *CreateEvent)(UINT32, EFI_TPL, VOID *, VOID *, EFI_EVENT *);
  EFI_STATUS (EFIAPI *CreateEventEx)(UINT32, EFI_TPL, VOID *, VOID *, const EFI_GUID *, EFI_EVENT *);
  EFI_STATUS (EFIAPI *CloseEvent)(EFI_EVENT);
  EFI_STATUS (EFIAPI *InstallMultipleProtocolInterfaces)(EFI_HANDLE *, ...);
  EFI_STATUS (EFIAPI *InstallProtocolInterface)(EFI_HANDLE *, const EFI_GUID *, int, VOID *);
} HOST_BS;
typedef struct {
  EFI_STATUS (EFIAPI *GetMemorySpaceMap)(UINTN *, EFI_GCD_MEMORY_SPACE_DESCRIPTOR **);
  EFI_STATUS (EFIAPI *GetMemorySpaceDescriptor)(UINT64, EFI_GCD_MEMORY_SPACE_DESCRIPTOR *);
  EFI_STATUS (EFIAPI *AddMemorySpace)(EFI_GCD_MEMORY_TYPE, UINT64, UINT64, UINT64);
  EFI_STATUS (EFIAPI *SetMemorySpaceAttributes)(UINT64, UINT64, UINT64);
} HOST_DS;

static HOST_BS *gBS = NULL;
static HOST_DS *gDS = NULL;
static EFI_GUID gAppleMtpConsoleDevicePathGuid, gEfiEventExitBootServicesGuid,
  gEfiSimpleFileSystemProtocolGuid, gEfiBlockIoProtocolGuid, gEfiDevicePathProtocolGuid,
  gEfiSimpleTextInProtocolGuid, gEfiSimpleTextInputExProtocolGuid,
  gAppleMtpConsoleControlProtocolGuid, gEfiSimplePointerProtocolGuid;

#include <IndustryStandard/AuraMtpHandoff.h>
#include <Protocol/AppleMtpConsoleControl.h>

static UINT64 GetPerformanceCounter(void) { return 0; }
static UINT64 GetTimeInNanoSecond(UINT64 t) { return t; }
static UINT32 MmioRead32(UINTN a) { (void)a; return 0; }
static UINT32 MmioWrite32(UINTN a, UINT32 v) { (void)a; return v; }
static VOID   MicroSecondDelay(UINTN us) { (void)us; }
static VOID  *AllocatePool(UINTN s) { return malloc(s ? s : 1); }
static VOID  *AllocateZeroPool(UINTN s) { return calloc(1, s ? s : 1); }
static VOID   FreePool(VOID *p) { free(p); }
static VOID  *CopyMem(VOID *d, CONST VOID *s, UINTN n) { return memcpy(d, s, n); }
static VOID  *ZeroMem(VOID *d, UINTN n) { return memset(d, 0, n); }
static VOID   CopyGuid(EFI_GUID *d, const EFI_GUID *s) { *d = *s; }
static VOID   WriteBackInvalidateDataCacheRange(VOID *a, UINTN s) { (void)a; (void)s; }
static VOID   InvalidateDataCacheRange(VOID *a, UINTN s) { (void)a; (void)s; }
static VOID   MemoryFence(void) {}
static VOID   AsciiStrCpyS(CHAR8 *d, UINTN cap, CONST CHAR8 *s) { strncpy(d, s, cap - 1); d[cap - 1] = 0; }
static VOID   InitializeListHead(LIST_ENTRY *h) { h->ForwardLink = h->BackLink = h; }
static BOOLEAN IsListEmpty(LIST_ENTRY *h) { return h->ForwardLink == h; }
static LIST_ENTRY *GetFirstNode(LIST_ENTRY *h) { return h->ForwardLink; }
static LIST_ENTRY *GetNextNode(LIST_ENTRY *h, LIST_ENTRY *n) { (void)h; return n->ForwardLink; }
static BOOLEAN IsNull(LIST_ENTRY *h, LIST_ENTRY *n) { return n == h; }
static VOID InsertTailList(LIST_ENTRY *h, LIST_ENTRY *e) { (void)h; (void)e; }
static VOID RemoveEntryList(LIST_ENTRY *e) { (void)e; }

static BOOLEAN AuroraNtfsReadFile(VOID *r, VOID *c, UINT64 p, const char *n, UINT8 *o, UINTN m, UINTN *f)
{ (void)r; (void)c; (void)p; (void)n; (void)o; (void)m; (void)f; return FALSE; }
static BOOLEAN AuroraNtfsFindMagicBinInDir(VOID *r, VOID *c, UINT64 p, const char *d, UINT32 m, UINT8 *o, UINTN mx, UINTN *f, CHAR8 *mn, UINTN mc)
{ (void)r; (void)c; (void)p; (void)d; (void)m; (void)o; (void)mx; (void)f; (void)mn; (void)mc; return FALSE; }
#include "AppleMtpConInCore.h"
#include "mtp_core.inc"

static BOOLEAN g_pcd_require_smc_gpio = FALSE;
static UINT64  g_pcd_staging_base = 0, g_pcd_staging_dva = 0;
static UINT32  g_pcd_staging_size = 0;
#define PcdGetBool(x) (g_pcd_require_smc_gpio)
#define PcdGet64(x)   (g_pcd_staging_base ? g_pcd_staging_base : g_pcd_staging_dva)
#define PcdGet32(x)   (g_pcd_staging_size)

typedef struct { const char *path; } dt_node_t;
static dt_node_t n_root = {"/"}, n_chosen = {"/chosen"}, n_dcmtp = {"/arm-io/dockchannel-mtp"},
  n_dcxport = {"/arm-io/dockchannel-mtp/mtp-transport"},
  n_dcmt = {"/arm-io/dockchannel-mtp/mtp-transport/multi-touch"},
  n_mtp = {"/arm-io/mtp"}, n_mtpnub_mt = {"/arm-io/mtp/iop-mtp-nub/multi-touch"};

static const char *g_target_type = NULL;
static const char *g_ipd_pwr_seq_node = NULL;
static size_t      g_ipd_pwr_seq_len = 0;
static bool        g_has_afe_reset = false;
static bool        g_has_chosen_override = false;
static UINT32      g_chosen_override_val = 0;
static size_t      g_chosen_override_len = 4;

static dt_node_t *dt_get(const char *Name) {
  if (!strcmp(Name, "/")) return &n_root;
  if (!strcmp(Name, "/chosen")) return &n_chosen;
  if (!strcmp(Name, "/arm-io/dockchannel-mtp")) return &n_dcmtp;
  return NULL;
}
static dt_node_t *dt_find(dt_node_t *Root, const char *Path) {
  if (!Root || !Path) return NULL;
  if (!strcmp(Path, "/chosen")) return &n_chosen;
  if (!strcmp(Path, "/arm-io/dockchannel-mtp")) return &n_dcmtp;
  if (!strcmp(Path, "/arm-io/dockchannel-mtp/mtp-transport")) return &n_dcxport;
  if (!strcmp(Path, "/arm-io/dockchannel-mtp/mtp-transport/multi-touch")) return &n_dcmt;
  if (!strcmp(Path, "/arm-io/mtp")) return &n_mtp;
  if (!strcmp(Path, "/arm-io/mtp/iop-mtp-nub/multi-touch")) return &n_mtpnub_mt;
  return NULL;
}
static void *dt_prop(dt_node_t *Node, const char *Key, UINTN *Len) {
  static UINT32 dummy_fn[4] = { 1, 0x4750494fU, 28, 0 };
  if (Node == &n_root && !strcmp(Key, "target-type") && g_target_type) {
    if (Len) *Len = strlen(g_target_type) + 1;
    return (void *)g_target_type;
  }
  if (Node == &n_chosen && !strcmp(Key, "aura,mtp-require-smc-gpio-reset") && g_has_chosen_override) {
    if (Len) *Len = g_chosen_override_len;
    return &g_chosen_override_val;
  }
  if (!strcmp(Key, "function-ipd-pwr-seq-control") && g_ipd_pwr_seq_node && !strcmp(Node->path, g_ipd_pwr_seq_node)) {
    if (Len) *Len = g_ipd_pwr_seq_len;
    return dummy_fn;
  }
  if (!strcmp(Key, "function-afe-reset") && g_has_afe_reset && Node == &n_dcmt) {
    if (Len) *Len = sizeof(dummy_fn);
    return dummy_fn;
  }
  return NULL;
}
static void *dt_node_prop(dt_node_t *N, const char *K, UINTN *L) { return dt_prop(N, K, L); }
static int dt_node_reg(dt_node_t *N, UINT32 I, UINT64 *B, UINT64 *S) { (void)N; (void)I; (void)B; (void)S; return 1; }

#include "mtp_unit.inc"

static void reset_mtp(void) {
  g_pcd_require_smc_gpio = FALSE;
  g_target_type = NULL;
  g_ipd_pwr_seq_node = NULL;
  g_ipd_pwr_seq_len = 0;
  g_has_afe_reset = false;
  g_has_chosen_override = false;
  g_chosen_override_val = 0;
  g_chosen_override_len = 4;
}

int main(void) {
  /* M1: target-type "J815" alone does NOT trigger hardcoded board match */
  reset_mtp();
  g_target_type = "J815";
  g_has_afe_reset = true;
  assert(!MtpBoardRequiresSmcGpioReset());

  /* PCD still authorizes SMC GPIO reset skip (J815 board DSC) */
  reset_mtp();
  g_pcd_require_smc_gpio = TRUE;
  assert(MtpBoardRequiresSmcGpioReset());

  /* M2a: J813 / J516c with plain function-afe-reset MUST return FALSE */
  reset_mtp();
  g_target_type = "J813";
  g_has_afe_reset = true;
  assert(!MtpBoardRequiresSmcGpioReset());

  /* M2b: function-ipd-pwr-seq-control across /arm-io/dockchannel-mtp and /arm-io/mtp subtrees */
  const char *paths[] = {
    "/arm-io/dockchannel-mtp/mtp-transport/multi-touch",
    "/arm-io/dockchannel-mtp/mtp-transport",
    "/arm-io/dockchannel-mtp",
    "/arm-io/mtp/iop-mtp-nub/multi-touch",
    "/arm-io/mtp",
  };
  for (size_t i = 0; i < ARRAY_SIZE(paths); i++) {
    reset_mtp();
    g_ipd_pwr_seq_node = paths[i];
    g_ipd_pwr_seq_len = 16;
    assert(MtpBoardRequiresSmcGpioReset());

    /* Empty (0-byte) property must NOT trigger */
    g_ipd_pwr_seq_len = 0;
    assert(!MtpBoardRequiresSmcGpioReset());
  }

  /* M2c: /chosen/aura,mtp-require-smc-gpio-reset live ADT policy */
  reset_mtp();
  g_has_chosen_override = true; g_chosen_override_val = 1; g_chosen_override_len = 4;
  assert(MtpBoardRequiresSmcGpioReset());

  g_chosen_override_val = 0; g_chosen_override_len = 4;
  assert(!MtpBoardRequiresSmcGpioReset());

  g_chosen_override_val = 0; g_chosen_override_len = 2; /* malformed fails closed */
  assert(MtpBoardRequiresSmcGpioReset());

  printf("{\"suite\":\"mtp-dynamic-adt\",\"result\":\"passed\"}\n");
  return 0;
}
'''

# ---------------------------------------------------------------------------
# Harness 4: AcpiMediaBatteryPublisher.c (B1-B3)
# ---------------------------------------------------------------------------
MEDIA_HARNESS_C = r'''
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

static UINT64 g_mem_bases[32];
static size_t g_mem_cnt;
EFI_STATUS AppleAnsAddMemoryResource(AML_OBJECT_NODE_HANDLE C, UINT64 B, UINT64 L) {
  (void)C; (void)L;
  if (g_mem_cnt < 32) g_mem_bases[g_mem_cnt++] = B;
  return EFI_SUCCESS;
}

static char   g_installed_ids[8][16];
static int    g_installed_cnt;
static char   g_cur_oem_id[16];

static EFI_STATUS EFIAPI MockInstallAcpi(EFI_ACPI_TABLE_PROTOCOL *T, VOID *B, UINTN S, UINTN *H) {
  (void)T; (void)B; (void)S;
  assert(g_installed_cnt < 8);
  strncpy(g_installed_ids[g_installed_cnt], g_cur_oem_id, 15);
  g_installed_ids[g_installed_cnt][15] = 0;
  *H = (UINTN)(++g_installed_cnt);
  return EFI_SUCCESS;
}

EFI_STATUS AmlCodeGenDefinitionBlock(CONST CHAR8 *a, CONST CHAR8 *b, CONST CHAR8 *c, UINT32 d, AML_ROOT_NODE_HANDLE *e) {
  (void)a; (void)b; (void)d;
  strncpy(g_cur_oem_id, c ? c : "", 15); g_cur_oem_id[15] = 0;
  *e = (VOID *)1;
  return EFI_SUCCESS;
}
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
EFI_STATUS AmlCodeGenRdInterrupt(BOOLEAN a, BOOLEAN b, BOOLEAN c, BOOLEAN d, UINT32 *e, UINT8 f, AML_OBJECT_NODE_HANDLE g, AML_OBJECT_NODE_HANDLE *h)
{ (void)a; (void)b; (void)c; (void)d; (void)e; (void)f; (void)g; if (h) *h = (VOID *)1; return EFI_SUCCESS; }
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
static struct HOST_DT_NODE n_root = {"/"}, n_chosen = {"/chosen"}, n_prod = {"/product"}, n_smc = {"/arm-io/smc"};

static UINT64 g_adt_ptr = 0;
static UINT32 g_pcd_soc = 0x6020u;
static bool   g_has_chosen = true;
static bool   g_has_chip_id = true;
static UINT32 g_chip_id = 0x6020u;
static size_t g_chip_id_len = 4;
static bool   g_has_prod = true;
static const char *g_prod_name = NULL;
static bool   g_has_builtin_bat = false;
static UINT32 g_builtin_bat = 0;

#define PcdGet64(x)       (g_adt_ptr)
#undef  FixedPcdGet32
#define FixedPcdGet32(x)  (g_pcd_soc)
static UINTN AsciiStrLen(CONST CHAR8 *s) { return strlen(s); }
static INTN  AsciiStrnCmp(CONST CHAR8 *a, CONST CHAR8 *b, UINTN n) { return strncmp(a, b, n); }

dt_node_t *dt_get(const char *Name) { return !strcmp(Name, "/") ? &n_root : NULL; }
dt_node_t *dt_find(dt_node_t *Root, const char *Path) {
  if (!Root || !Path) return NULL;
  if (!strcmp(Path, "/chosen")) return g_has_chosen ? &n_chosen : NULL;
  if (!strcmp(Path, "/product")) return g_has_prod ? &n_prod : NULL;
  if (!strcmp(Path, "/arm-io/smc")) return &n_smc;
  return NULL;
}
void *dt_prop(dt_node_t *Node, const char *Key, UINTN *Len) {
  if (Node == &n_chosen && !strcmp(Key, "chip-id") && g_has_chip_id) {
    if (Len) *Len = g_chip_id_len;
    return &g_chip_id;
  }
  if (Node == &n_prod) {
    if (!strcmp(Key, "product-name") && g_prod_name) { if (Len) *Len = strlen(g_prod_name) + 1; return (void *)g_prod_name; }
    if (!strcmp(Key, "builtin-battery") && g_has_builtin_bat) { if (Len) *Len = sizeof(UINT32); return &g_builtin_bat; }
  }
  return NULL;
}
void *dt_node_prop(dt_node_t *N, const char *K, UINTN *L) { return dt_prop(N, K, L); }
void *dt_get_prop(const char *D, const char *P, UINTN *L) { (void)D; (void)P; (void)L; return NULL; }
int   dt_node_reg(dt_node_t *N, int I, UINT64 *B, UINT64 *S) { (void)N; (void)I; (void)B; (void)S; return -1; }

#include "media_pub_unit.inc"

static void reset_media(UINT32 chip, const char *prod) {
  g_adt_ptr = (UINT64)(UINTN)&n_root;
  g_pcd_soc = 0x6020u; /* deliberately J414s to prove no silent fallback! */
  g_has_chosen = true; g_has_chip_id = true; g_chip_id = chip; g_chip_id_len = 4;
  g_has_prod = (prod != NULL); g_prod_name = prod;
  g_has_builtin_bat = false; g_builtin_bat = 0;
  g_installed_cnt = 0; g_mem_cnt = 0;
}

int main(void) {
  EFI_ACPI_TABLE_PROTOCOL acpi = { MockInstallAcpi };
  CONST NTASI_MEDIA_DEVICE *devs = NULL;
  UINTN cnt = 0;

  /* B1a: J414s (0x6020 / 0x6021 MacBook Pro) preserves all 3 tables */
  reset_media(0x6020u, "MacBook Pro");
  assert(NtasiSelectMediaDevices(&devs, &cnt) == EFI_SUCCESS && cnt == 3);
  NtasiInstallMediaTables(&acpi);
  assert(g_installed_cnt == 3);
  assert(!strcmp(g_installed_ids[0], "J414MCA"));
  assert(!strcmp(g_installed_ids[1], "J414AOPA"));
  assert(!strcmp(g_installed_ids[2], "J414ISP"));
  assert(g_mem_bases[0] == 0x39B600000ULL);

  reset_media(0x6021u, "MacBook Pro");
  assert(NtasiSelectMediaDevices(&devs, &cnt) == EFI_SUCCESS && cnt == 3);

  /* B1b: J514s (0x6030 MacBook Pro) preserves J514MCA */
  reset_media(0x6030u, "MacBook Pro");
  assert(NtasiSelectMediaDevices(&devs, &cnt) == EFI_SUCCESS && cnt == 1);
  NtasiInstallMediaTables(&acpi);
  assert(g_installed_cnt == 1 && !strcmp(g_installed_ids[0], "J514MCA"));
  assert(g_mem_bases[0] == 0x28B400000ULL);

  /* B1c: J516c (0x6031 & 0x6034 MacBook Pro) preserves J516MCA */
  reset_media(0x6031u, "MacBook Pro");
  assert(NtasiSelectMediaDevices(&devs, &cnt) == EFI_SUCCESS && cnt == 1);
  NtasiInstallMediaTables(&acpi);
  assert(g_installed_cnt == 1 && !strcmp(g_installed_ids[0], "J516MCA"));
  assert(g_mem_bases[0] == 0x393400000ULL);

  reset_media(0x6034u, "MacBook Pro");
  assert(NtasiSelectMediaDevices(&devs, &cnt) == EFI_SUCCESS && cnt == 1);

  /* B1d: Unverified SoCs NEVER fall back to J414s (even when PcdAppleSocIdentifier == 0x6020!) */
  const UINT32 unverified[] = {
    0x8103u, 0x6000u, 0x6001u, 0x6002u, 0x8112u, 0x6022u, 0x8122u, 0x6032u,
    0x8132u, 0x6040u, 0x6041u, 0x8140u, 0x8142u, 0x6050u, 0x6051u, 0x8152u
  };
  for (size_t i = 0; i < sizeof(unverified) / sizeof(unverified[0]); i++) {
    reset_media(unverified[i], "MacBook Pro");
    assert(NtasiSelectMediaDevices(&devs, &cnt) == EFI_NOT_FOUND && cnt == 0);
    NtasiInstallMediaTables(&acpi);
    assert(g_installed_cnt == 0);
  }

  /* B1e: Desktop Mac mini (T6020) and Mac Studio (T6021) MUST fail closed with EFI_NOT_FOUND */
  reset_media(0x6020u, "Mac mini");
  assert(NtasiSelectMediaDevices(&devs, &cnt) == EFI_NOT_FOUND);
  NtasiInstallMediaTables(&acpi);
  assert(g_installed_cnt == 0);

  reset_media(0x6021u, "Mac Studio");
  assert(NtasiSelectMediaDevices(&devs, &cnt) == EFI_NOT_FOUND);
  NtasiInstallMediaTables(&acpi);
  assert(g_installed_cnt == 0);

  /* Desktop indicated via /product/builtin-battery == 0 with redacted product-name */
  reset_media(0x6020u, "REDACTED");
  g_has_builtin_bat = true; g_builtin_bat = 0;
  assert(NtasiSelectMediaDevices(&devs, &cnt) == EFI_NOT_FOUND);

  /* B1f: Live ADT /chosen exists with missing or zero chip-id -> fail closed (no J414s PCD fallback!) */
  reset_media(0x6020u, "MacBook Pro");
  g_has_chip_id = false;
  assert(NtasiSelectMediaDevices(&devs, &cnt) == EFI_NOT_FOUND);
  NtasiInstallMediaTables(&acpi);
  assert(g_installed_cnt == 0);

  reset_media(0u, "MacBook Pro");
  assert(NtasiSelectMediaDevices(&devs, &cnt) == EFI_NOT_FOUND);

  /* NULL AcpiTable is safe */
  reset_media(0x6020u, "MacBook Pro");
  NtasiInstallMediaTables(NULL);

  /* B3: Battery desktop vs laptop still works */
  reset_media(0x6020u, "Mac mini");
  assert(NtasiInstallBatteryTable(&acpi) == EFI_NOT_FOUND && g_installed_cnt == 0);
  reset_media(0x6020u, "MacBook Pro");
  assert(NtasiInstallBatteryTable(&acpi) == EFI_SUCCESS && g_installed_cnt == 1);

  printf("{\"suite\":\"media-battery-dynamic-adt\",\"result\":\"passed\"}\n");
  return 0;
}
'''

# ---------------------------------------------------------------------------
# Harness 5: AppleUsbTypeCBringupDxe.c (U1-U2)
# ---------------------------------------------------------------------------
TYPEC_HARNESS_C = r'''
#include <assert.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define IN
#define OUT
#define CONST    const
#define STATIC   static
#define VOID     void
#define EFIAPI
#define TRUE     1
#define FALSE    0
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define BIT0  (1U << 0)
#define BIT1  (1U << 1)
#define BIT2  (1U << 2)
#define BIT3  (1U << 3)
#define BIT4  (1U << 4)
#define BIT6  (1U << 6)
#define BIT7  (1U << 7)
#define BIT8  (1U << 8)
#define BIT12 (1U << 12)
#define BIT13 (1U << 13)
#define BIT15 (1U << 15)
#define BIT16 (1U << 16)
#define BIT17 (1U << 17)
#define BIT23 (1U << 23)
#define BIT25 (1U << 25)
#define BIT27 (1U << 27)
#define BIT28 (1U << 28)
#define BIT29 (1U << 29)
#define BIT30 (1U << 30)
#define BIT31 (1U << 31)

typedef uint8_t   BOOLEAN;
typedef uint8_t   UINT8;
typedef uint16_t  UINT16;
typedef uint32_t  UINT32;
typedef uint64_t  UINT64;
typedef int64_t   INTN;
typedef uint64_t  UINTN;
typedef char      CHAR8;
typedef void     *EFI_HANDLE;
typedef void     *EFI_EVENT;
typedef void      EFI_SYSTEM_TABLE;
typedef UINT64    EFI_STATUS;

#define EFI_SUCCESS          0ULL
#define EFI_UNSUPPORTED      0x8000000000000003ULL
#define EFI_NOT_READY        0x8000000000000006ULL
#define EFI_DEVICE_ERROR     0x8000000000000007ULL
#define EFI_NOT_FOUND        0x800000000000000EULL
#define EFI_TIMEOUT          0x8000000000000012ULL
#define EFI_COMPROMISED_DATA 0x8000000000000021ULL
#define EFI_ERROR(s)         (((INTN)(s)) < 0)
#define DEBUG_INFO           0x40
#define DEBUG_WARN           0x02
#define DEBUG_ERROR          0x80000000
#define DEBUG(x)             do { } while (0)
#define TPL_CALLBACK         8
#define TPL_NOTIFY           16
#define EVT_NOTIFY_SIGNAL    0x200
#define NonDiscoverableDeviceTypeXhci 0
#define NonDiscoverableDeviceDmaTypeCoherent 0

typedef struct { uint32_t Data1; uint16_t Data2, Data3; uint8_t Data4[8]; } EFI_GUID;
static EFI_GUID gEfiEndOfDxeEventGroupGuid, gEfiEventExitBootServicesGuid;

typedef struct {
  EFI_STATUS (EFIAPI *CloseEvent)(EFI_EVENT);
  EFI_STATUS (EFIAPI *CreateEventEx)(UINT32, UINTN, VOID *, VOID *, const EFI_GUID *, EFI_EVENT *);
} HOST_BS;
static HOST_BS *gBS = NULL;

/* DWC3 register layout matching Drivers/AppleUsbTypeCBringupDxe.h */
#define DWC3_REG_OFFSET 0xC100
#define DWC3_GSNPSID_MASK 0xFFFF0000U
#define DWC3_SYNOPSYS_ALT_ID 0x33310000U
#define DWC3_RELEASE_MASK 0xFFFFU
#define DWC3_RELEASE_190a 0x190AU
#define DWC3_GCTL_SCALEDOWN_MASK (3U << 4)
#define DWC3_GCTL_DISSCRAMBLE BIT3
#define DWC3_GCTL_DSBLCLKGTNG BIT0
#define DWC3_GCTL_U2RSTECN BIT16
#define DWC3_GCTL_PRTCAP_HOST 1U
#define DWC3_GCTL_PRTCAP_OTG  3U
#define DWC3_GCTL_PRTCAPDIR(x) ((x) << 12)
#define DWC3_GHWPARAMS1_EN_PWROPT(x) (((x) >> 24) & 3U)
#define DWC3_GHWPARAMS1_EN_PWROPT_CLK 1U
#define USB3_ENABLE_BEAT_BURST_MASK 0xFFU
#define USB3_ENABLE_BEAT_BURST 0x0EU
#define USB3_SET_BEAT_BURST_LIMIT 0x0300U
#define GFLADJ_30MHZ_REG_SEL BIT7
#define GFLADJ_30MHZ(x) ((x) & 0x3FU)
#define GFLADJ_30MHZ_DEFAULT 0x20U

typedef struct {
  UINT32 GSBusCfg0;          /* 0x000 -> C100 */
  UINT32 GSBusCfg1;          /* 0x004 -> C104 */
  UINT32 Pad0[2];
  UINT32 GCtl;               /* 0x010 -> C110 */
  UINT32 Pad1[3];
  UINT32 GSnpsId;            /* 0x020 -> C120 */
  UINT32 Pad2[8];
  UINT32 GHwParams1;         /* 0x044 -> C144 */
  UINT32 Pad3[46];
  UINT32 GUsb2PhyCfg[16];    /* 0x100 -> C200 */
  UINT32 Pad4[32];
  UINT32 GUsb3PipeCtl[16];   /* 0x1C0 -> C2C0 */
  UINT32 Pad5[128];
  UINT32 GFLAdj;             /* 0x400 -> C500 */
  UINT32 Pad6[129];
  UINT32 DCtl;               /* 0x604 -> C704 */
} DWC3_CONTROLLER;

/* Shadow MMIO store */
typedef struct { UINTN addr; UINT32 val; } REG_SLOT;
static REG_SLOT g_regs[512];
static size_t   g_reg_cnt;

static UINT32 *slot_for(UINTN addr) {
  for (size_t i = 0; i < g_reg_cnt; i++) {
    if (g_regs[i].addr == addr) return &g_regs[i].val;
  }
  assert(g_reg_cnt < ARRAY_SIZE(g_regs));
  g_regs[g_reg_cnt].addr = addr;
  g_regs[g_reg_cnt].val = 0;
  return &g_regs[g_reg_cnt++].val;
}

static UINT32 MmioRead32(UINTN addr) { return *slot_for(addr); }
static UINT32 MmioWrite32(UINTN addr, UINT32 val) {
  if ((addr & 0xFFFFU) == (DWC3_REG_OFFSET + offsetof(DWC3_CONTROLLER, DCtl))) {
    val &= ~BIT30; /* CSFTRST auto-clears */
  }
  *slot_for(addr) = val;
  return val;
}
static UINT32 MmioOr32(UINTN addr, UINT32 or_v) { return MmioWrite32(addr, MmioRead32(addr) | or_v); }
static UINT32 MmioAnd32(UINTN addr, UINT32 and_v) { return MmioWrite32(addr, MmioRead32(addr) & and_v); }
static UINT32 MmioAndThenOr32(UINTN addr, UINT32 and_v, UINT32 or_v) {
  return MmioWrite32(addr, (MmioRead32(addr) & and_v) | or_v);
}
static VOID MemoryFence(void) {}
static VOID MicroSecondDelay(UINTN us) { (void)us; }
static VOID *CopyMem(VOID *d, CONST VOID *s, UINTN n) { return memcpy(d, s, n); }
static UINTN AsciiStrLen(CONST CHAR8 *s) { return strlen(s); }
static INTN AsciiStrnCmp(CONST CHAR8 *a, CONST CHAR8 *b, UINTN n) { return strncmp(a, b, n); }
static UINTN AsciiSPrint(CHAR8 *buf, UINTN sz, CONST CHAR8 *fmt, ...) {
  char f[128]; size_t j = 0;
  for (size_t i = 0; fmt[i] && j + 2 < sizeof(f); i++) {
    if (fmt[i] == '%' && fmt[i + 1] == 'a') { f[j++] = '%'; f[j++] = 's'; i++; }
    else f[j++] = fmt[i];
  }
  f[j] = 0;
  va_list ap; va_start(ap, fmt);
  int n = vsnprintf(buf, sz, f, ap);
  va_end(ap);
  return n < 0 ? 0 : (UINTN)n;
}
static EFI_STATUS RegisterNonDiscoverableMmioDevice(UINTN a, int b, int c, VOID *d, VOID *e, UINTN f, UINT64 g, UINT64 h)
{ (void)a; (void)b; (void)c; (void)d; (void)e; (void)f; (void)g; (void)h; return EFI_SUCCESS; }

static BOOLEAN g_pcd_power_off_usb2 = TRUE;
static UINT32  g_pcd_vbus_force = 0x0FU;
static UINT32  g_pcd_num_dwc3 = 1U;
static UINT32  g_pcd_usb3_mask = 0U;
static UINT32  g_pcd_usb4_mask = 0U;
#define PcdGetBool(x) (g_pcd_power_off_usb2)
#define PcdGet32(x)   ( \
  !strcmp(#x, "PcdAppleUsb2HostVbusForce") ? g_pcd_vbus_force : \
  !strcmp(#x, "PcdAppleNumDwc3Controllers") ? g_pcd_num_dwc3 : \
  !strcmp(#x, "PcdAppleUsb3PipeSwitchPortMask") ? g_pcd_usb3_mask : \
  !strcmp(#x, "PcdAppleUsb4RoutedPipeSwitchPortMask") ? g_pcd_usb4_mask : 0U)

typedef struct { const char *name; } dt_node_t;
static dt_node_t n_root = {"/"}, n_chosen = {"/chosen"}, n_drd0 = {"usb-drd0"},
                 n_phy0 = {"atc-phy0"}, n_dart0 = {"dart-usb0"};

static const char *g_phy_compat = NULL;  static size_t g_phy_compat_len = 0;
static const char *g_drd_compat = NULL;  static size_t g_drd_compat_len = 0;
static const char *g_dart_compat = "dart,t8110";
static bool        g_has_chip_id = false;
static UINT32      g_chip_id = 0;

static dt_node_t *dt_get(const char *Name) {
  if (!strcmp(Name, "/")) return &n_root;
  if (!strcmp(Name, "usb-drd0")) return &n_drd0;
  if (!strcmp(Name, "atc-phy0")) return &n_phy0;
  if (!strcmp(Name, "dart-usb0")) return &n_dart0;
  return NULL;
}
static dt_node_t *dt_find(dt_node_t *Root, const char *Path) {
  if (!Root || !Path) return NULL;
  if (!strcmp(Path, "/chosen")) return &n_chosen;
  return NULL;
}
static void *dt_prop(dt_node_t *Node, const char *Key, UINTN *Len) {
  if (Node == &n_phy0 && !strcmp(Key, "compatible") && g_phy_compat) {
    if (Len) *Len = g_phy_compat_len;
    return (void *)g_phy_compat;
  }
  if (Node == &n_drd0 && !strcmp(Key, "compatible") && g_drd_compat) {
    if (Len) *Len = g_drd_compat_len;
    return (void *)g_drd_compat;
  }
  if (Node == &n_dart0 && !strcmp(Key, "compatible") && g_dart_compat) {
    if (Len) *Len = strlen(g_dart_compat) + 1;
    return (void *)g_dart_compat;
  }
  if (Node == &n_chosen && !strcmp(Key, "chip-id") && g_has_chip_id) {
    if (Len) *Len = sizeof(UINT32);
    return &g_chip_id;
  }
  return NULL;
}
static void *dt_node_prop(dt_node_t *N, const char *K, UINTN *L) { return dt_prop(N, K, L); }

#define BASE_DWC3 0x10000000ULL
#define BASE_PIPE 0x20000000ULL
#define BASE_PHY0 0x30000000ULL
#define BASE_EVT0 0x30010000ULL
#define BASE_DRT0 0x40000000ULL
#define BASE_DRT1 0x40010000ULL

static int dt_node_reg(dt_node_t *Node, UINT32 Idx, UINT64 *Addr, UINT64 *Size) {
  UINT64 b = 0, s = 0x10000ULL;
  if (Node == &n_drd0 && Idx == 0) b = BASE_DWC3;
  else if (Node == &n_drd0 && Idx == 3) b = BASE_PIPE;
  else if (Node == &n_phy0 && Idx == 0) b = BASE_PHY0;
  else if (Node == &n_phy0 && Idx == 1) b = BASE_EVT0;
  else if (Node == &n_dart0 && Idx == 0) b = BASE_DRT0;
  else if (Node == &n_dart0 && Idx == 1) b = BASE_DRT1;
  else return 1;
  if (Addr) *Addr = b;
  if (Size) *Size = s;
  return 0;
}

#include "typec_unit.inc"

static void prepare_hw(const char *phy_c, size_t phy_len, const char *drd_c, size_t drd_len,
                       const char *dart_c, UINT32 mux_val, BOOLEAN power_off_u2) {
  g_reg_cnt = 0;
  g_phy_compat = phy_c; g_phy_compat_len = phy_len;
  g_drd_compat = drd_c; g_drd_compat_len = drd_len;
  g_dart_compat = dart_c;
  g_has_chip_id = false; g_chip_id = 0;
  g_pcd_power_off_usb2 = power_off_u2;
  g_pcd_vbus_force = power_off_u2 ? 0x0FU : 0x03U;

  /* DART bypass state (1 SID in bypass) */
  *slot_for(BASE_DRT0 + USB_DART_T8110_PARAMS4) = 1U;
  *slot_for(BASE_DRT0 + USB_DART_T8110_TCR_BASE) = USB_DART_T8110_TCR_BYPASS;
  *slot_for(BASE_DRT1 + USB_DART_T8110_PARAMS4) = 1U;
  *slot_for(BASE_DRT1 + USB_DART_T8110_TCR_BASE) = USB_DART_T8110_TCR_BYPASS;

  /* Pipehandler reset+clamped + dummy mux */
  *slot_for(BASE_PIPE + ATCPHY_PIPEHANDLER_AON_GEN) = ATCPHY_PIPEHANDLER_AON_DWC3_FORCE_CLAMP_EN;
  *slot_for(BASE_PIPE + ATCPHY_PIPEHANDLER_MUX_CTRL) = mux_val;

  /* DWC3 core ID + initial SUSPHY/ENBLSLPM bits */
  *slot_for(BASE_DWC3 + DWC3_REG_OFFSET + offsetof(DWC3_CONTROLLER, GSnpsId)) = DWC3_SYNOPSYS_ALT_ID | 0x200AU;
  *slot_for(BASE_DWC3 + DWC3_REG_OFFSET + offsetof(DWC3_CONTROLLER, GUsb2PhyCfg[0])) = DWC3_GUSB2PHYCFG_ENBLSLPM;
  *slot_for(BASE_DWC3 + DWC3_REG_OFFSET + offsetof(DWC3_CONTROLLER, GUsb3PipeCtl[0])) = 0U;
}

static UINT32 u3_ctl(void) { return MmioRead32(BASE_DWC3 + DWC3_REG_OFFSET + offsetof(DWC3_CONTROLLER, GUsb3PipeCtl[0])); }
static UINT32 u2_cfg(void) { return MmioRead32(BASE_DWC3 + DWC3_REG_OFFSET + offsetof(DWC3_CONTROLLER, GUsb2PhyCfg[0])); }
static UINT32 gctl(void)   { return MmioRead32(BASE_DWC3 + DWC3_REG_OFFSET + offsetof(DWC3_CONTROLLER, GCtl)); }

int main(void) {
  /* U1a: Multi-entry compatible precedence: t6050 before t6040 */
  const char multi[] = "atc-phy,t6050\0atc-phy,t6040";
  prepare_hw(multi, sizeof(multi), NULL, 0, "dart,t8110", ATCPHY_PIPEHANDLER_MUX_VALUE_DUMMY_T8142, FALSE);
  const APPLE_ATCPHY_PROFILE *p = AtcPhyResolveProfile(&n_phy0, &n_drd0);
  assert(p == &mAtcPhyProfileT6050);

  /* U1b: usb-drdN compatible fallback when atc-phyN has no compatible! */
  struct { const char *drd; const APPLE_ATCPHY_PROFILE *want; } drd_cases[] = {
    { "usb-drd,t6030", &mAtcPhyProfileT8122 },
    { "usb-drd,t6031", &mAtcPhyProfileT8122 },
    { "usb-drd,t6034", &mAtcPhyProfileT8122 },
    { "usb-drd,t6032", &mAtcPhyProfileT6040 },
    { "usb-drd,t6041", &mAtcPhyProfileT6040 },
    { "usb-drd,t6051", &mAtcPhyProfileT6050 },
    { "usb-drd,t8140", &mAtcPhyProfileT8140 },
    { "usb-drd,t8152", &mAtcPhyProfileT8152 },
  };
  for (size_t i = 0; i < ARRAY_SIZE(drd_cases); i++) {
    prepare_hw(NULL, 0, drd_cases[i].drd, strlen(drd_cases[i].drd) + 1, "dart,t8110", 0x22, TRUE);
    assert(AtcPhyResolveProfile(&n_phy0, &n_drd0) == drd_cases[i].want);
  }

  /* U1c: /chosen/chip-id 0x8130 fallback matches t8140/t8130 profile */
  prepare_hw(NULL, 0, NULL, 0, "dart,t8110", 0x22, TRUE);
  g_has_chip_id = true; g_chip_id = 0x8130u;
  assert(AtcPhyResolveProfile(&n_phy0, &n_drd0) == &mAtcPhyProfileT8140);

  /* U2a: t6030 (eUSB2 PowerOffUsb2=FALSE) clears U3+U2 SUSPHY & ENBLSLPM */
  prepare_hw("atc-phy,t6030", 14, "usb-drd,t6030", 14, "dart,t8110", 0x22, FALSE);
  assert(AppleUsbTypeCBringupDxeInitializeUsbController(0, BASE_DWC3) == EFI_SUCCESS);
  assert((u3_ctl() & DWC3_GUSB3PIPECTL_SUSPHY) == 0);
  assert((u2_cfg() & (DWC3_GUSB2PHYCFG_SUSPHY | DWC3_GUSB2PHYCFG_ENBLSLPM)) == 0);

  /* U2b: t6031 / t6034 (J516c PowerOffUsb2=TRUE) enables both U3 & U2 SUSPHY */
  prepare_hw("atc-phy,t6031", 14, "usb-drd,t6031", 14, "dart,t8110", 0x22, TRUE);
  assert(AppleUsbTypeCBringupDxeInitializeUsbController(0, BASE_DWC3) == EFI_SUCCESS);
  assert((u3_ctl() & DWC3_GUSB3PIPECTL_SUSPHY) != 0);
  assert((u2_cfg() & DWC3_GUSB2PHYCFG_SUSPHY) != 0);

  prepare_hw("atc-phy,t6034", 14, "usb-drd,t6034", 14, "dart,t8110", 0x22, TRUE);
  assert(AppleUsbTypeCBringupDxeInitializeUsbController(0, BASE_DWC3) == EFI_SUCCESS);
  assert((u3_ctl() & DWC3_GUSB3PIPECTL_SUSPHY) != 0);
  assert((u2_cfg() & DWC3_GUSB2PHYCFG_SUSPHY) != 0);

  /* U2c: t6032 & t6051 combo-PHY (PowerOffUsb2=FALSE) keeps U3 SUSPHY set, clears U2 SUSPHY+ENBLSLPM */
  prepare_hw("atc-phy,t6032", 14, "usb-drd,t6032", 14, "dart,t8110", 0x02, FALSE);
  assert(AppleUsbTypeCBringupDxeInitializeUsbController(0, BASE_DWC3) == EFI_SUCCESS);
  assert((u3_ctl() & DWC3_GUSB3PIPECTL_SUSPHY) != 0);
  assert((u2_cfg() & (DWC3_GUSB2PHYCFG_SUSPHY | DWC3_GUSB2PHYCFG_ENBLSLPM)) == 0);

  prepare_hw("atc-phy,t6051", 14, "usb-drd,t6051", 14, "dart,t8110", 0x42, FALSE);
  assert(AppleUsbTypeCBringupDxeInitializeUsbController(0, BASE_DWC3) == EFI_SUCCESS);
  assert((u3_ctl() & DWC3_GUSB3PIPECTL_SUSPHY) != 0);
  assert((u2_cfg() & (DWC3_GUSB2PHYCFG_SUSPHY | DWC3_GUSB2PHYCFG_ENBLSLPM)) == 0);
  assert((gctl() & 0xFFF80000U) == 0x00680000U); /* PWRDNSCALE=0xD */

  /* U2d: t8152 (dart,gen3 + PowerOffUsb2=TRUE) clears U3 SUSPHY, sets U2 SUSPHY */
  prepare_hw("atc-phy,t8152", 14, "usb-drd,t8152", 14, "dart,gen3", 0x42, TRUE);
  assert(AppleUsbTypeCBringupDxeInitializeUsbController(0, BASE_DWC3) == EFI_SUCCESS);
  assert((u3_ctl() & DWC3_GUSB3PIPECTL_SUSPHY) == 0);
  assert((u2_cfg() & DWC3_GUSB2PHYCFG_SUSPHY) != 0);

  /* U2e: t8140 (PowerOffUsb2=TRUE) sets both SUSPHY bits; (FALSE) clears both */
  prepare_hw("atc-phy,t8140", 14, "usb-drd,t8140", 14, "dart,t8110", 0x22, TRUE);
  assert(AppleUsbTypeCBringupDxeInitializeUsbController(0, BASE_DWC3) == EFI_SUCCESS);
  assert((u3_ctl() & DWC3_GUSB3PIPECTL_SUSPHY) != 0);
  assert((u2_cfg() & DWC3_GUSB2PHYCFG_SUSPHY) != 0);

  /* U2f: legacy t8103 leaves SUSPHY cleared after core init */
  prepare_hw("atc-phy,t8103", 14, "usb-drd,t8103", 14, "dart,t8110", 0x22, TRUE);
  assert(AppleUsbTypeCBringupDxeInitializeUsbController(0, BASE_DWC3) == EFI_SUCCESS);
  assert((u3_ctl() & DWC3_GUSB3PIPECTL_SUSPHY) == 0);
  assert((u2_cfg() & DWC3_GUSB2PHYCFG_SUSPHY) == 0);

  printf("{\"suite\":\"typec-susphy-dynamic-adt\",\"result\":\"passed\"}\n");
  return 0;
}
'''


class MuDynamicAdtUnificationTests(unittest.TestCase):
    def test_1_pcie_platform_dxe_t6041_pmgr_power_and_zero_pcd_e2e(self) -> None:
        pcie_text = PCIE_C.read_text(encoding="utf-8")
        inf_text = PCIE_INF.read_text(encoding="utf-8")
        self.assertIn('"apcie,t6041"', pcie_text)
        self.assertNotIn("PcdAppleSocIdentifier", pcie_text)
        self.assertNotIn("PcdAppleSocIdentifier", inf_text)
        self.assertNotIn("SILICON_PLATFORM", pcie_text)

        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            inc = tdp / "include"
            inc.mkdir()
            (tdp / "pcie_host.h").write_text(PCIE_HOST_H, encoding="utf-8")
            for hdr in (
                "PiDxe.h", "Uefi.h", "Base.h",
                "Library/BaseLib.h", "Library/DebugLib.h", "Library/IoLib.h",
                "Library/MemoryAllocationLib.h", "Library/UefiBootServicesTableLib.h",
                "Library/UefiLib.h", "Library/ArmLib.h", "Library/PrintLib.h",
                "Library/PcdLib.h", "Library/DxeServicesLib.h", "Library/PciLib.h",
                "Library/PciSegmentLib.h", "Library/PciExpressLib.h",
                "IndustryStandard/Pci.h", "Library/TimerLib.h",
                "Library/AppleDTLib.h", "Library/ConvenienceMacros.h",
                "Protocol/EmbeddedGpio.h",
            ):
                p = inc / hdr
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('#include "pcie_host.h"\n', encoding="utf-8")

            harness = tdp / "harness.c"
            harness.write_text(PCIE_HARNESS_C, encoding="utf-8")
            exe = tdp / "pcie_dyn_e2e"
            subprocess.run(
                [
                    "clang", "-std=c17", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-parameter", "-Wno-unused-function",
                    "-fsanitize=address,undefined",
                    f"-I{inc}", f"-I{tdp}",
                    f"-I{MU_ROOT / 'Silicon/Apple/AppleSiliconPkg/Include'}",
                    "-include", str(tdp / "pcie_host.h"),
                    str(PCIE_C), str(harness), "-o", str(exe),
                ],
                check=True,
            )
            res = subprocess.run([str(exe)], check=True, text=True, capture_output=True)
            self.assertEqual(json.loads(res.stdout.strip())["result"], "passed")

    def test_2_n1_handoff_t605x_and_t8152_dynamic_pad_freestanding_e2e(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            harness = tdp / "n1_harness.c"
            harness.write_text(N1_HARNESS_C, encoding="utf-8")
            exe = tdp / "n1_dyn_e2e"
            subprocess.run(
                [
                    "clang", "-std=c17", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-pedantic",
                    "-fsanitize=address,undefined",
                    f"-I{MU_ROOT / 'Silicon/Apple/AppleSiliconPkg/Include'}",
                    str(N1_C), str(harness), "-o", str(exe),
                ],
                check=True,
            )
            res = subprocess.run([str(exe)], check=True, text=True, capture_output=True)
            self.assertEqual(json.loads(res.stdout.strip())["result"], "passed")

    def test_3_mtp_hid_dxe_no_j815_hardcode_and_adt_reset_e2e(self) -> None:
        mtp_text = MTP_C.read_text(encoding="utf-8")
        self.assertNotIn('"J815"', mtp_text)
        self.assertNotIn("SILICON_PLATFORM", mtp_text)
        self.assertNotIn("PcdAppleSocIdentifier", mtp_text)

        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            inc = tdp / "include"
            inc.mkdir()
            (inc / "Uefi.h").write_text("/* host stub */\n", encoding="utf-8")
            (inc / "Base.h").write_text("/* host stub */\n", encoding="utf-8")
            (inc / "Library").mkdir()
            (inc / "Library/BaseMemoryLib.h").write_text("/* host stub */\n", encoding="utf-8")
            mtp_lines = [
                l for l in MTP_C.read_text(encoding="utf-8").splitlines()
                if not l.strip().startswith("#include ")
            ]
            (tdp / "mtp_unit.inc").write_text("\n".join(mtp_lines) + "\n", encoding="utf-8")
            core_lines = [
                l for l in (MTP_C.parent / "AppleMtpConInCore.c").read_text(encoding="utf-8").splitlines()
                if not l.strip().startswith("#include ")
            ]
            (tdp / "mtp_core.inc").write_text("\n".join(core_lines) + "\n", encoding="utf-8")
            harness = tdp / "mtp_harness.c"
            harness.write_text(MTP_HARNESS_C, encoding="utf-8")
            exe = tdp / "mtp_dyn_e2e"
            subprocess.run(
                [
                    "clang", "-std=c17", "-fshort-wchar", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-parameter", "-Wno-unused-function", "-Wno-unused-variable",
                    "-Wno-unused-but-set-variable",
                    "-fsanitize=address,undefined",
                    f"-I{inc}", f"-I{tdp}",
                    f"-I{MU_ROOT / 'Silicon/Apple/AppleSiliconPkg/Drivers/AppleMtpHidDxe'}",
                    f"-I{MU_ROOT / 'Silicon/Apple/AppleSiliconPkg/Include'}",
                    str(harness),
                    "-o", str(exe),
                ],
                check=True,
            )
            res = subprocess.run([str(exe)], check=True, text=True, capture_output=True)
            self.assertEqual(json.loads(res.stdout.strip())["result"], "passed")

    def test_4_media_battery_publisher_fail_closed_and_desktop_guard_e2e(self) -> None:
        media_text = MEDIA_C.read_text(encoding="utf-8")
        self.assertNotIn("SILICON_PLATFORM", media_text)
        self.assertIn("NtasiSelectMediaDevices", media_text)

        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            # Keep <Platform/NtasiMedia*.h> includes intact while stripping EDK2 headers.
            out_lines: list[str] = []
            for line in media_text.splitlines():
                s = line.strip()
                if s.startswith("#include <Platform/"):
                    out_lines.append(line)
                elif s.startswith("#include <") or s.startswith('#include "'):
                    continue
                else:
                    out_lines.append(line)
            (tdp / "media_pub_unit.inc").write_text("\n".join(out_lines) + "\n", encoding="utf-8")
            harness = tdp / "media_harness.c"
            harness.write_text(MEDIA_HARNESS_C, encoding="utf-8")
            exe = tdp / "media_dyn_e2e"
            subprocess.run(
                [
                    "clang", "-std=c17", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-parameter", "-Wno-unused-function",
                    "-fsanitize=address,undefined",
                    "-DNTASI_ENABLE_MCA_PUBLICATION=1",
                    "-DNTASI_ENABLE_AOP_PUBLICATION=1",
                    "-DNTASI_ENABLE_ISP_PUBLICATION=1",
                    "-DNTASI_ENABLE_BATTERY_PUBLICATION=1",
                    f"-I{tdp}",
                    f"-I{MU_ROOT / 'Tests/e2e'}",
                    f"-I{MU_ROOT / 'Silicon/Apple/AppleSiliconPkg/Include'}",
                    str(harness), "-o", str(exe),
                ],
                check=True,
            )
            res = subprocess.run([str(exe)], check=True, text=True, capture_output=True)
            self.assertEqual(json.loads(res.stdout.strip())["result"], "passed")

    def test_5_typec_bringup_dxe_adt_drd_fallback_and_susphy_e2e(self) -> None:
        typec_text = TYPEC_C.read_text(encoding="utf-8")
        self.assertNotRegex(typec_text, r"PcdAppleSocIdentifier")
        self.assertNotIn("SILICON_PLATFORM", typec_text)

        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            (tdp / "typec_unit.inc").write_text(_flatten_local_headers(TYPEC_C), encoding="utf-8")
            harness = tdp / "typec_harness.c"
            harness.write_text(TYPEC_HARNESS_C, encoding="utf-8")
            exe = tdp / "typec_dyn_e2e"
            subprocess.run(
                [
                    "clang", "-std=c17", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-parameter", "-Wno-unused-function", "-Wno-unused-variable",
                    "-Wno-unused-but-set-variable",
                    "-fsanitize=address,undefined",
                    "-DAPPLE_USB_BOOT_HOST_TEST=1",
                    f"-I{tdp}",
                    str(harness),
                    str(MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AppleUsbTypeCBringupDxe/AppleXhciQuiesceCore.c"),
                    "-o", str(exe),
                ],
                check=True,
            )
            res = subprocess.run([str(exe)], check=True, text=True, capture_output=True)
            self.assertEqual(json.loads(res.stdout.strip())["result"], "passed")


def write_receipt(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(MuDynamicAdtUnificationTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    files = [
        PCIE_C, PCIE_INF, N1_C, MEDIA_C, MTP_C, TYPEC_C,
        MU_ROOT / "Tests/test_mu_dynamic_adt_unification.py",
    ]
    receipt = {
        "schema": "mu.dynamic-adt-unification.e2e.v1",
        "result": "passed" if result.wasSuccessful() else "failed",
        "tests_run": result.testsRun,
        "failures": len(result.failures),
        "errors": len(result.errors),
        "source_sha256": {
            str(p.relative_to(MU_ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in files if p.is_file()
        },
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
