#!/usr/bin/env python3
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
"""End-to-end host contract tests for canonical GPU (AURAAGX0) and USB-C/USB4
(AURAUSBC / AURAUSB4) ACPI HIDs with legacy _CID backward compatibility.

Failure modes pinned before modifying implementation code:
  G1  Any Platform/*/AcpiTables/GPUF.asl (including #include wrappers such as
      J815BoardPkg) fails iasl -vw 6035 compilation, emits warnings, fails
      iasl -d disassembly, carries an invalid ACPI checksum, fails to declare
      Name (_HID, "AURAAGX0"), omits its board-specific legacy HID in
      Name (_CID, "<legacy-hid>"), alters its SSDT OEM table ID used by
      IsStaticGpuSsdt()/AuraBoardGpuTableAdmitted()/AppleG17GpuTableAdmitted(),
      or drops its _CRS QWordMemory / Interrupt descriptors.
  G2  AppleSiliconPkg.dsc.inc omits *_*_*_ASL_FLAGS = -vw 6035 required for
      canonical mnemonic 8-character HIDs (AURAAGX0) in static ASL tables.
  U1  Any entry in AuraUsbAcpiPublisher.c mUsbBoards[] publishes a legacy
      _HID instead of canonical "AURAUSBC" / "AURAUSB4", omits its backward-
      compatible legacy _CID ("AURA6038"/"AURA8158" for TYPC, "AURA6039"/
      "AURA8159" for USB4), or drops _CID when AuraUsb4UpdatePolicy reinstalls
      the USB4 SSDT.
  U2  Runtime execution of compiled AuraUsbAcpiPublisher.c (under ASan/UBSan)
      across J813, J815, J704, J516c, J514s, J804, J713, J714s, J616s, and
      the dynamic live-ADT SPMI fallback fails to emit canonical _HID plus
      exact board legacy _CID, breaks Type-C IRQ counts (AURA6038 -> 2 IRQs,
      AURA8158 -> 1 IRQ for single-SPMI boards), or corrupts AUCT handoff CRC.
  U3  M1/M2 CD3217 I2C Type-C Macs (T8103/T8112/T600x/T602x with
      /arm-io/i2cN/hpmBusManager and usbc,cd3217 children, lacking
      /arm-io/nub-spmi-a0) fail CD3217 ADT discovery or unsafely publish an
      SPMI-shaped TYPC SSDT that would misdrive an I2C controller in
      AppleTypeC.sys.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


MU_ROOT = Path(__file__).resolve().parents[1]
ACPI_DIR = MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe"
USB_PUB_C = ACPI_DIR / "AuraUsbAcpiPublisher.c"
USB_PUB_H = ACPI_DIR / "AuraUsbAcpiPublisher.h"
USB4_PROTO_H = MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Include/Protocol/AuroraUsb4Policy.h"
APPLE_SILICON_DSC_INC = MU_ROOT / "Silicon/Apple/AppleSiliconPkg/AppleSiliconPkg.dsc.inc"

# board -> (expected legacy _CID, expected SSDT OEM table ID, min QWordMemory count)
EXPECTED_GPUF_BOARDS = {
    "J514sBoardPkg": ("AURA6030", b"AURA603F", 16),
    "J516cBoardPkg": ("AURA6031", b"AURA603F", 16),
    "J804BoardPkg": ("AURA8151", b"AURA815F", 22),
    "J813BoardPkg": ("AURA8171", b"AURA817F", 16),
    "J815BoardPkg": ("AURA8171", b"AURA817F", 16),
    "MacBookAirMid2020Pkg": ("AURA8101", b"AURA810F", 16),
}

EXPECTED_GPUP_BOARDS = {
    "J813BoardPkg": ("AURA8171", b"AURA817P", 17),
    "J815BoardPkg": ("AURA8171", b"AURA817P", 17),
}


USB_CANONICAL_HOST_H = r"""
#ifndef USB_CANONICAL_HOST_H_
#define USB_CANONICAL_HOST_H_

#include <assert.h>
#include <ctype.h>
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
typedef int64_t   INT64;
typedef size_t    UINTN;
typedef ptrdiff_t INTN;
typedef char      CHAR8;
typedef bool      BOOLEAN;
typedef void      VOID;
typedef void      *EFI_HANDLE;
typedef uint64_t  EFI_STATUS;

typedef struct {
  UINT32  Data1;
  UINT16  Data2;
  UINT16  Data3;
  UINT8   Data4[8];
} EFI_GUID;

#define IN
#define OUT
#define OPTIONAL
#define CONST    const
#define STATIC   static
#define EFIAPI
#define TRUE     true
#define FALSE    false
#define MAX_UINT64 0xFFFFFFFFFFFFFFFFULL
#define EFI_PAGE_SIZE 0x1000ULL
#define EFI_SIZE_TO_PAGES(s) (((s) + EFI_PAGE_SIZE - 1ULL) / EFI_PAGE_SIZE)
#define ARRAY_SIZE(a) (sizeof (a) / sizeof ((a)[0]))
#define STATIC_ASSERT _Static_assert

#define EFI_SUCCESS            0ULL
#define EFI_INVALID_PARAMETER  0x8000000000000002ULL
#define EFI_NOT_READY          0x8000000000000006ULL
#define EFI_OUT_OF_RESOURCES   0x8000000000000009ULL
#define EFI_NOT_FOUND          0x800000000000000EULL
#define EFI_ERROR(s)           (((int64_t)(s)) < 0)

#define DEBUG_INIT  0x00000001U
#define DEBUG_WARN  0x00000002U
#define DEBUG_INFO  0x00000040U
#define DEBUG_ERROR 0x80000000U

static char g_debug_log[16384];
static size_t g_debug_log_len = 0;

static void HostDebugLog (UINT32 Level, const char *Fmt, ...) {
  (void)Level;
  char fixed[256];
  size_t j = 0;
  for (size_t i = 0; Fmt[i] && j + 2 < sizeof (fixed); i++) {
    if (Fmt[i] == '%' && Fmt[i + 1] == 'a') {
      fixed[j++] = '%'; fixed[j++] = 's'; i++;
    } else if (Fmt[i] == '%' && Fmt[i + 1] == 'r') {
      fixed[j++] = '%'; fixed[j++] = 'l'; fixed[j++] = 'x'; i++;
    } else {
      fixed[j++] = Fmt[i];
    }
  }
  fixed[j] = '\0';
  va_list ap;
  va_start (ap, Fmt);
  if (g_debug_log_len + 1 < sizeof (g_debug_log)) {
    int n = vsnprintf (g_debug_log + g_debug_log_len, sizeof (g_debug_log) - g_debug_log_len, fixed, ap);
    if (n > 0) {
      size_t add = (size_t)n;
      if (g_debug_log_len + add >= sizeof (g_debug_log)) {
        g_debug_log_len = sizeof (g_debug_log) - 1;
      } else {
        g_debug_log_len += add;
      }
    }
  }
  va_end (ap);
}
#define DEBUG(x) HostDebugLog x

#pragma pack(push, 1)
typedef struct {
  UINT32  Signature;
  UINT32  Length;
  UINT8   Revision;
  UINT8   Checksum;
  UINT8   OemId[6];
  UINT64  OemTableId;
  UINT32  OemRevision;
  UINT32  CreatorId;
  UINT32  CreatorRevision;
} EFI_ACPI_DESCRIPTION_HEADER;
#pragma pack(pop)

typedef struct _EFI_ACPI_TABLE_PROTOCOL EFI_ACPI_TABLE_PROTOCOL;
struct _EFI_ACPI_TABLE_PROTOCOL {
  EFI_STATUS (EFIAPI *InstallAcpiTable)(EFI_ACPI_TABLE_PROTOCOL *, VOID *, UINTN, UINTN *);
  EFI_STATUS (EFIAPI *UninstallAcpiTable)(EFI_ACPI_TABLE_PROTOCOL *, UINTN);
};

typedef struct {
  EFI_STATUS (EFIAPI *InstallMultipleProtocolInterfaces)(EFI_HANDLE *, ...);
} EFI_BOOT_SERVICES;
extern EFI_BOOT_SERVICES *gBS;
extern EFI_GUID gAuroraUsb4PolicyProtocolGuid;

typedef void *AML_ROOT_NODE_HANDLE;
typedef void *AML_OBJECT_NODE_HANDLE;
typedef enum { AmlMemoryNonCacheable = 0, AmlMemoryCacheable = 1 } AML_MEMORY_ATTRIBUTES_MEM;
typedef enum { AmlAddressRangeMemory = 0 } AML_MEMORY_ATTRIBUTES_MTP;

typedef struct HOST_DT_NODE dt_node_t;
dt_node_t *dt_get (const char *Name);
void *dt_prop (dt_node_t *Node, const char *Key, UINTN *Len);
void *dt_node_prop (dt_node_t *Node, const char *Key, UINTN *Len);
void *dt_get_prop (const char *Dev, const char *Prop, UINTN *Len);
int dt_node_reg (dt_node_t *Node, UINT32 Index, UINT64 *Base, UINT64 *Size);
UINT32 dt_get_u32 (const char *Dev, const char *Prop, UINT32 Def);
UINT64 dt_get_u64 (const char *Dev, const char *Prop, UINT64 Def);
EFI_STATUS AppleAnsPmgrResolveDomainEx (CONST CHAR8 *Tag, CONST CHAR8 *Dom, BOOLEAN Quiet, UINT64 *Out);

static inline VOID ZeroMem (VOID *p, UINTN n) { memset (p, 0, n); }
static inline VOID CopyMem (VOID *d, CONST VOID *s, UINTN n) { memcpy (d, s, n); }
static inline INTN AsciiStrCmp (CONST CHAR8 *a, CONST CHAR8 *b) { return strcmp (a, b); }
static inline INTN AsciiStriCmp (CONST CHAR8 *a, CONST CHAR8 *b) {
  while (*a && *b) {
    int d = tolower ((unsigned char)*a) - tolower ((unsigned char)*b);
    if (d != 0) return d;
    a++; b++;
  }
  return tolower ((unsigned char)*a) - tolower ((unsigned char)*b);
}
static inline VOID WriteBackInvalidateDataCacheRange (VOID *p, UINTN n) { (void)p; (void)n; }
static inline VOID FreePool (VOID *p) { free (p); }
VOID *AllocateReservedPages (UINTN Pages);
UINTN AsciiSPrint (CHAR8 *Buf, UINTN Sz, CONST CHAR8 *Fmt, ...);

EFI_STATUS AmlCodeGenDefinitionBlock (CONST CHAR8 *, CONST CHAR8 *, CONST CHAR8 *, UINT32, AML_ROOT_NODE_HANDLE *);
EFI_STATUS AmlCodeGenScope (CONST CHAR8 *, AML_ROOT_NODE_HANDLE, AML_OBJECT_NODE_HANDLE *);
EFI_STATUS AmlCodeGenDevice (CONST CHAR8 *, AML_OBJECT_NODE_HANDLE, AML_OBJECT_NODE_HANDLE *);
EFI_STATUS AmlCodeGenNameString (CONST CHAR8 *, CONST CHAR8 *, AML_OBJECT_NODE_HANDLE, AML_OBJECT_NODE_HANDLE *);
EFI_STATUS AmlCodeGenNameInteger (CONST CHAR8 *, UINT64, AML_OBJECT_NODE_HANDLE, AML_OBJECT_NODE_HANDLE *);
EFI_STATUS AmlCodeGenNameResourceTemplate (CONST CHAR8 *, AML_OBJECT_NODE_HANDLE, AML_OBJECT_NODE_HANDLE *);
EFI_STATUS AmlCodeGenRdQWordMemory (BOOLEAN, BOOLEAN, BOOLEAN, BOOLEAN, AML_MEMORY_ATTRIBUTES_MEM, BOOLEAN, UINT64, UINT64, UINT64, UINT64, UINT64, UINT8, CONST CHAR8 *, AML_MEMORY_ATTRIBUTES_MTP, BOOLEAN, AML_OBJECT_NODE_HANDLE, AML_OBJECT_NODE_HANDLE *);
EFI_STATUS AmlCodeGenRdInterrupt (BOOLEAN, BOOLEAN, BOOLEAN, BOOLEAN, UINT32 *, UINT8, AML_OBJECT_NODE_HANDLE, AML_OBJECT_NODE_HANDLE *);
EFI_STATUS AmlCodeGenNamePackage (CONST CHAR8 *, AML_OBJECT_NODE_HANDLE, AML_OBJECT_NODE_HANDLE *);
EFI_STATUS AmlAddDeviceDataDescriptorPackage (CONST EFI_GUID *, AML_OBJECT_NODE_HANDLE, AML_OBJECT_NODE_HANDLE *);
EFI_STATUS AmlAddNameIntegerPackage (CONST CHAR8 *, UINT64, AML_OBJECT_NODE_HANDLE);
EFI_STATUS AmlSerializeDefinitionBlock (AML_ROOT_NODE_HANDLE, EFI_ACPI_DESCRIPTION_HEADER **);
EFI_STATUS AmlDeleteTree (AML_ROOT_NODE_HANDLE);

#endif /* USB_CANONICAL_HOST_H_ */
"""


USB_CANONICAL_HARNESS_C = r"""
#include "usb_canonical_host.h"

#include "usb_pub_unit.inc"

struct HOST_DT_NODE {
  const char *name;
};

static struct HOST_DT_NODE n_root = {"/"};
static struct HOST_DT_NODE n_chosen = {"/chosen"};
static struct HOST_DT_NODE n_spmi0 = {"/arm-io/nub-spmi-a0"};
static struct HOST_DT_NODE n_spmi1 = {"/arm-io/nub-spmi-a1"};
static struct HOST_DT_NODE n_i2c0 = {"/arm-io/i2c0"};
static struct HOST_DT_NODE n_hpm_mgr = {"/arm-io/i2c0/hpmBusManager"};
static struct HOST_DT_NODE n_cd_hpm0 = {"/arm-io/i2c0/hpmBusManager/hpm0"};
static struct HOST_DT_NODE n_cd_hpm1 = {"/arm-io/i2c0/hpmBusManager/hpm1"};
static struct HOST_DT_NODE n_aop = {"/arm-io/aop-gpio0"};
static struct HOST_DT_NODE n_cio_reset = {"/arm-io/cio-reset"};
static struct HOST_DT_NODE n_phy[4] = {{"atc-phy0"}, {"atc-phy1"}, {"atc-phy2"}, {"atc-phy3"}};
static struct HOST_DT_NODE n_drd[4] = {{"usb-drd0"}, {"usb-drd1"}, {"usb-drd2"}, {"usb-drd3"}};
static struct HOST_DT_NODE n_acio[4] = {{"acio0"}, {"acio1"}, {"acio2"}, {"acio3"}};
static struct HOST_DT_NODE n_acio_cpu[4] = {{"acio-cpu0"}, {"acio-cpu1"}, {"acio-cpu2"}, {"acio-cpu3"}};
static struct HOST_DT_NODE n_dart_acio[4] = {{"dart-acio0"}, {"dart-acio1"}, {"dart-acio2"}, {"dart-acio3"}};
static struct HOST_DT_NODE n_apciec[4] = {{"apciec0"}, {"apciec1"}, {"apciec2"}, {"apciec3"}};
static struct HOST_DT_NODE n_dart_apciec[4] = {{"dart-apciec0"}, {"dart-apciec1"}, {"dart-apciec2"}, {"dart-apciec3"}};

typedef struct {
  UINT32 chip_id;
  UINT32 board_id;
  const char *target_type;
  const char *policy_prop;
  UINT32 policy_val;
  UINT32 port_mask;
  bool has_spmi0;
  bool has_spmi1;
  bool has_cd3217;
  UINT64 i2c0_base;
  UINT32 i2c0_irq;
  bool dyn_acio_v1;
  bool dyn_has_lioa;
} MOCK_USB;

static MOCK_USB M;

static UINT32 g_spmi0_irqs[2] = { 590U, 591U };
static UINT32 g_spmi1_irqs[2] = { 592U, 593U };
static UINT32 g_acio_irqs[16] = {
  700U, 701U, 702U, 703U, 704U, 705U, 706U, 707U,
  708U, 709U, 710U, 711U, 712U, 713U, 714U, 715U
};
static UINT32 g_acio_cpu_irqs[4] = { 720U, 721U, 722U, 723U };
static UINT32 g_dart_acio_irqs[1] = { 724U };
static UINT32 g_dart_apciec_irqs[1] = { 725U };
static UINT32 g_apciec_irqs[2] = { 726U, 727U };
static UINT32 g_dummy_tun[3] = { 0x20000000U, 0x1U, 0x1U };
static UINT8  g_cd_addr0[4] = { 0x38U, 0U, 0U, 0U };
static UINT8  g_cd_addr1[4] = { 0x3FU, 0U, 0U, 0U };
static const char g_cd_compat[] = "usbc,cd3217";

typedef struct {
  char   oem_tid[16];
  char   dev_name[16];
  char   hid[16];
  char   cid[16];
  bool   has_cid;
  UINT32 irqs[32];
  size_t irq_cnt;
  size_t mem_cnt;
  UINTN  handle;
} CAPTURED_SSDT;

static CAPTURED_SSDT g_cur;
static CAPTURED_SSDT g_installed[16];
static size_t g_installed_cnt = 0;
static UINTN g_next_handle = 1;
static VOID *g_res_allocs[128];
static size_t g_res_alloc_cnt = 0;
static AURORA_USB4_POLICY_PROTOCOL *g_last_policy_proto = NULL;

static void reset_capture (void) {
  memset (&g_cur, 0, sizeof (g_cur));
  memset (g_installed, 0, sizeof (g_installed));
  g_installed_cnt = 0;
  g_last_policy_proto = NULL;
  g_debug_log_len = 0;
  g_debug_log[0] = '\0';
}

VOID *AllocateReservedPages (UINTN Pages) {
  VOID *p = calloc (Pages, EFI_PAGE_SIZE);
  assert (p != NULL && g_res_alloc_cnt < ARRAY_SIZE (g_res_allocs));
  g_res_allocs[g_res_alloc_cnt++] = p;
  return p;
}

UINTN AsciiSPrint (CHAR8 *Buf, UINTN Sz, CONST CHAR8 *Fmt, ...) {
  char fixed[128];
  size_t j = 0;
  for (size_t i = 0; Fmt[i] && j + 2 < sizeof (fixed); i++) {
    if (Fmt[i] == '%' && Fmt[i + 1] == 'a') {
      fixed[j++] = '%'; fixed[j++] = 's'; i++;
    } else {
      fixed[j++] = Fmt[i];
    }
  }
  fixed[j] = '\0';
  va_list ap;
  va_start (ap, Fmt);
  int n = vsnprintf (Buf, Sz, fixed, ap);
  va_end (ap);
  return n < 0 ? 0 : (UINTN)n;
}

static EFI_STATUS EFIAPI MockInstallProt (EFI_HANDLE *H, ...) {
  va_list ap;
  va_start (ap, H);
  EFI_GUID *guid = va_arg (ap, EFI_GUID *);
  void *iface = va_arg (ap, void *);
  va_end (ap);
  (void)guid;
  g_last_policy_proto = (AURORA_USB4_POLICY_PROTOCOL *)iface;
  if (H) *H = (EFI_HANDLE)0x1;
  return EFI_SUCCESS;
}
static EFI_BOOT_SERVICES g_mock_bs = { MockInstallProt };
EFI_BOOT_SERVICES *gBS = &g_mock_bs;
EFI_GUID gAuroraUsb4PolicyProtocolGuid = { 0 };

EFI_STATUS AmlCodeGenDefinitionBlock (CONST CHAR8 *s, CONST CHAR8 *o, CONST CHAR8 *tid, UINT32 r, AML_ROOT_NODE_HANDLE *out) {
  (void)s; (void)o; (void)r;
  memset (&g_cur, 0, sizeof (g_cur));
  snprintf (g_cur.oem_tid, sizeof (g_cur.oem_tid), "%s", tid);
  *out = (VOID *)1;
  return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenScope (CONST CHAR8 *a, AML_ROOT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c) { (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenDevice (CONST CHAR8 *name, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c) {
  (void)b;
  snprintf (g_cur.dev_name, sizeof (g_cur.dev_name), "%s", name);
  *c = (VOID *)1;
  return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenNameString (CONST CHAR8 *n, CONST CHAR8 *v, AML_OBJECT_NODE_HANDLE p, AML_OBJECT_NODE_HANDLE *o) {
  (void)p; if (o) *o = (VOID *)1;
  if (!strcmp (n, "_HID")) snprintf (g_cur.hid, sizeof (g_cur.hid), "%s", v);
  if (!strcmp (n, "_CID")) {
    snprintf (g_cur.cid, sizeof (g_cur.cid), "%s", v);
    g_cur.has_cid = true;
  }
  return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenNameInteger (CONST CHAR8 *n, UINT64 v, AML_OBJECT_NODE_HANDLE p, AML_OBJECT_NODE_HANDLE *o) { (void)n; (void)v; (void)p; if (o) *o = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenNameResourceTemplate (CONST CHAR8 *n, AML_OBJECT_NODE_HANDLE p, AML_OBJECT_NODE_HANDLE *o) { (void)n; (void)p; *o = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenRdQWordMemory (BOOLEAN a, BOOLEAN b, BOOLEAN c, BOOLEAN d, AML_MEMORY_ATTRIBUTES_MEM e, BOOLEAN f, UINT64 g, UINT64 mn, UINT64 mx, UINT64 tr, UINT64 ln, UINT8 l, CONST CHAR8 *m, AML_MEMORY_ATTRIBUTES_MTP n, BOOLEAN o, AML_OBJECT_NODE_HANDLE p, AML_OBJECT_NODE_HANDLE *q) {
  (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)mn;(void)mx;(void)tr;(void)ln;(void)l;(void)m;(void)n;(void)o;(void)p;
  if (q) *q = (VOID *)1;
  g_cur.mem_cnt++;
  return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenRdInterrupt (BOOLEAN a, BOOLEAN b, BOOLEAN c, BOOLEAN d, UINT32 *v, UINT8 cnt, AML_OBJECT_NODE_HANDLE p, AML_OBJECT_NODE_HANDLE *o) {
  (void)a;(void)b;(void)c;(void)d;(void)p; if (o) *o = (VOID *)1;
  for (UINT8 i = 0; i < cnt && g_cur.irq_cnt < ARRAY_SIZE (g_cur.irqs); i++) {
    g_cur.irqs[g_cur.irq_cnt++] = v[i];
  }
  return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenNamePackage (CONST CHAR8 *n, AML_OBJECT_NODE_HANDLE p, AML_OBJECT_NODE_HANDLE *o) { (void)n; (void)p; *o = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlAddDeviceDataDescriptorPackage (CONST EFI_GUID *g, AML_OBJECT_NODE_HANDLE p, AML_OBJECT_NODE_HANDLE *o) { (void)g; (void)p; *o = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlAddNameIntegerPackage (CONST CHAR8 *n, UINT64 v, AML_OBJECT_NODE_HANDLE p) { (void)n; (void)v; (void)p; return EFI_SUCCESS; }
EFI_STATUS AmlSerializeDefinitionBlock (AML_ROOT_NODE_HANDLE r, EFI_ACPI_DESCRIPTION_HEADER **out) {
  (void)r;
  EFI_ACPI_DESCRIPTION_HEADER *h = calloc (1, sizeof (*h));
  h->Length = sizeof (*h);
  *out = h;
  return EFI_SUCCESS;
}
EFI_STATUS AmlDeleteTree (AML_ROOT_NODE_HANDLE r) { (void)r; return EFI_SUCCESS; }

static EFI_STATUS EFIAPI MockInstallAcpi (EFI_ACPI_TABLE_PROTOCOL *T, VOID *Buf, UINTN Sz, UINTN *H) {
  (void)T; (void)Buf; (void)Sz;
  assert (g_installed_cnt < ARRAY_SIZE (g_installed));
  g_cur.handle = g_next_handle++;
  g_installed[g_installed_cnt++] = g_cur;
  if (H) *H = g_cur.handle;
  return EFI_SUCCESS;
}
static EFI_STATUS EFIAPI MockUninstallAcpi (EFI_ACPI_TABLE_PROTOCOL *T, UINTN H) {
  (void)T; (void)H;
  return EFI_SUCCESS;
}

dt_node_t *dt_get (const char *Name) {
  if (!strcmp (Name, "/")) return &n_root;
  if (!strcmp (Name, "/chosen") || !strcmp (Name, "chosen")) return &n_chosen;
  if (!strcmp (Name, "/arm-io/nub-spmi-a0")) return M.has_spmi0 ? &n_spmi0 : NULL;
  if (!strcmp (Name, "/arm-io/nub-spmi-a1")) return M.has_spmi1 ? &n_spmi1 : NULL;
  if (!strcmp (Name, "/arm-io/i2c0")) return M.has_cd3217 ? &n_i2c0 : NULL;
  if (!strcmp (Name, "/arm-io/i2c0/hpmBusManager")) return M.has_cd3217 ? &n_hpm_mgr : NULL;
  if (!strcmp (Name, "/arm-io/i2c0/hpmBusManager/hpm0")) return M.has_cd3217 ? &n_cd_hpm0 : NULL;
  if (!strcmp (Name, "/arm-io/i2c0/hpmBusManager/hpm1")) return M.has_cd3217 ? &n_cd_hpm1 : NULL;
  if (!strcmp (Name, "/arm-io/aop-gpio0")) return &n_aop;
  if (!strcmp (Name, "/arm-io/cio-reset")) return &n_cio_reset;
  for (UINT32 p = 0; p < 4U; p++) {
    char buf[24];
    if ((M.port_mask & (1U << p)) == 0U) continue;
    snprintf (buf, sizeof (buf), "atc-phy%u", p);     if (!strcmp (Name, buf)) return &n_phy[p];
    snprintf (buf, sizeof (buf), "usb-drd%u", p);     if (!strcmp (Name, buf)) return &n_drd[p];
    snprintf (buf, sizeof (buf), "acio%u", p);        if (!strcmp (Name, buf)) return &n_acio[p];
    snprintf (buf, sizeof (buf), "acio-cpu%u", p);    if (!strcmp (Name, buf)) return &n_acio_cpu[p];
    snprintf (buf, sizeof (buf), "dart-acio%u", p);   if (!strcmp (Name, buf)) return &n_dart_acio[p];
    snprintf (buf, sizeof (buf), "apciec%u", p);      if (!strcmp (Name, buf)) return &n_apciec[p];
    snprintf (buf, sizeof (buf), "dart-apciec%u", p); if (!strcmp (Name, buf)) return &n_dart_apciec[p];
  }
  return NULL;
}

void *dt_prop (dt_node_t *Node, const char *Key, UINTN *Len) {
  if (Node == &n_root && !strcmp (Key, "target-type") && M.target_type != NULL) {
    *Len = strlen (M.target_type) + 1;
    return (void *)M.target_type;
  }
  if (Node == &n_chosen) {
    if (!strcmp (Key, "chip-id"))  { *Len = 4; return &M.chip_id; }
    if (!strcmp (Key, "board-id")) { *Len = 4; return &M.board_id; }
    if (M.policy_prop != NULL && !strcmp (Key, M.policy_prop)) {
      *Len = 4; return &M.policy_val;
    }
    return NULL;
  }
  if (Node == &n_spmi0 && !strcmp (Key, "interrupts")) { *Len = sizeof (g_spmi0_irqs); return g_spmi0_irqs; }
  if (Node == &n_spmi1 && !strcmp (Key, "interrupts")) { *Len = sizeof (g_spmi1_irqs); return g_spmi1_irqs; }
  if (Node == &n_i2c0 && !strcmp (Key, "interrupts"))  { *Len = sizeof (M.i2c0_irq); return &M.i2c0_irq; }
  if (Node == &n_cd_hpm0) {
    if (!strcmp (Key, "compatible"))   { *Len = sizeof (g_cd_compat); return (void *)g_cd_compat; }
    if (!strcmp (Key, "hpm-iic-addr")) { *Len = sizeof (g_cd_addr0);  return g_cd_addr0; }
  }
  if (Node == &n_cd_hpm1) {
    if (!strcmp (Key, "compatible"))   { *Len = sizeof (g_cd_compat); return (void *)g_cd_compat; }
    if (!strcmp (Key, "hpm-iic-addr")) { *Len = sizeof (g_cd_addr1);  return g_cd_addr1; }
  }
  for (UINT32 p = 0; p < 4U; p++) {
    if (Node == &n_phy[p] && M.dyn_has_lioa && !strcmp (Key, "tunable_ATCAXI2AF_LIOA_IOA")) {
      *Len = sizeof (g_dummy_tun); return g_dummy_tun;
    }
    if (Node == &n_acio[p]) {
      if (!strcmp (Key, "interrupts")) { *Len = sizeof (g_acio_irqs); return g_acio_irqs; }
      if (!M.dyn_acio_v1 && !strcmp (Key, "pcie_router_ap_fw")) {
        *Len = sizeof (g_dummy_tun); return g_dummy_tun;
      }
    }
    if (Node == &n_acio_cpu[p] && !strcmp (Key, "interrupts"))    { *Len = sizeof (g_acio_cpu_irqs); return g_acio_cpu_irqs; }
    if (Node == &n_dart_acio[p] && !strcmp (Key, "interrupts"))   { *Len = sizeof (g_dart_acio_irqs); return g_dart_acio_irqs; }
    if (Node == &n_apciec[p] && !strcmp (Key, "interrupts"))      { *Len = sizeof (g_apciec_irqs); return g_apciec_irqs; }
    if (Node == &n_dart_apciec[p] && !strcmp (Key, "interrupts")) { *Len = sizeof (g_dart_apciec_irqs); return g_dart_apciec_irqs; }
  }
  return NULL;
}
void *dt_node_prop (dt_node_t *N, const char *K, UINTN *L) { return dt_prop (N, K, L); }
void *dt_get_prop (const char *Dev, const char *Prop, UINTN *Len) {
  dt_node_t *n = dt_get (Dev);
  return n ? dt_prop (n, Prop, Len) : NULL;
}
UINT32 dt_get_u32 (const char *D, const char *P, UINT32 Def) { (void)D; (void)P; return Def; }
UINT64 dt_get_u64 (const char *D, const char *P, UINT64 Def) { (void)D; (void)P; return Def; }

int dt_node_reg (dt_node_t *Node, UINT32 Index, UINT64 *Base, UINT64 *Size) {
  if (Node == &n_spmi0 && Index == 0)     { *Base = 0x388908000ULL; *Size = 0x4000; return 0; }
  if (Node == &n_spmi1 && Index == 0)     { *Base = 0x388A08000ULL; *Size = 0x4000; return 0; }
  if (Node == &n_i2c0 && Index == 0)      { *Base = M.i2c0_base;    *Size = 0x4000; return 0; }
  if (Node == &n_aop && Index == 0)       { *Base = 0x390824000ULL; *Size = 0x4000; return 0; }
  if (Node == &n_cio_reset && Index == 0) { *Base = 0x380780000ULL; *Size = 0x4000; return 0; }
  for (UINT32 p = 0; p < 4U; p++) {
    UINT64 atc = 0x400000000ULL + (UINT64)p * 0x08000000ULL;
    if (Node == &n_phy[p]) {
      if (Index == 0) { *Base = atc + 0x02A90000ULL; *Size = 0x4000;  return 0; }
      if (Index == 1) { *Base = atc + 0x02800000ULL; *Size = 0x4000;  return 0; }
      if (Index == 2) { *Base = atc + 0x03000000ULL; *Size = 0x58000; return 0; }
      if (Index == 3) { *Base = atc + 0x00000000ULL; *Size = 0x8000;  return 0; }
      return -1;
    }
    if (Node == &n_drd[p]) {
      if (Index == 1) { *Base = atc + 0x02200000ULL; *Size = 0x4000; return 0; }
      if (Index == 3) { *Base = atc + 0x02A84000ULL; *Size = 0x4000; return 0; }
      if (Index == 4) { *Base = atc + 0x02800000ULL; *Size = 0x4000; return 0; }
      return -1;
    }
    if (Node == &n_acio[p]) {
      if (M.dyn_acio_v1) {
        if (Index == 0) { *Base = atc + 0x01F00000ULL; *Size = 0x100000; return 0; }
        if (Index == 1) { *Base = atc + 0x01DB0000ULL; *Size = 0x30004;  return 0; }
        if (Index == 2) { *Base = atc + 0x01AC0000ULL; *Size = 0xC000;   return 0; }
        if (Index == 5) { *Base = atc + 0x01E44000ULL; *Size = 0x4000;   return 0; }
      } else {
        if (Index == 0) { *Base = atc + 0x01F00000ULL; *Size = 0x100000; return 0; }
        if (Index == 1) { *Base = atc + 0x01AC0000ULL; *Size = 0xC000;   return 0; }
        if (Index == 4) { *Base = atc + 0x01E44000ULL; *Size = 0x4000;   return 0; }
        if (Index == 5) { *Base = atc + 0x01C80000ULL; *Size = 0x4000;   return 0; }
      }
      return -1;
    }
    if (Node == &n_acio_cpu[p]) {
      if (Index == 0) { *Base = atc + 0x01108000ULL; *Size = 0x4000; return 0; }
      if (Index == 1) { *Base = atc + 0x01100000ULL; *Size = 0x4000; return 0; }
      return -1;
    }
    if (Node == &n_dart_acio[p] && Index == 0) {
      *Base = atc + 0x01A80000ULL; *Size = 0xC000; return 0;
    }
    if (Node == &n_apciec[p]) {
      if (Index == 0) { *Base = 0x1C50000000ULL + (UINT64)p * 0x10000000ULL; *Size = 0x1000000; return 0; }
      if (Index == 1) { *Base = atc + 0x04034000ULL; *Size = 0x4000; return 0; }
      if (Index == 2) { *Base = atc + 0x04020000ULL; *Size = 0x8000; return 0; }
      if (Index == 3) { *Base = atc + 0x04038000ULL; *Size = 0x4000; return 0; }
      if (Index == 4) { *Base = atc + 0x0402C000ULL; *Size = 0x4000; return 0; }
      if (Index == 5) { *Base = atc + 0x04060000ULL; *Size = 0x4000; return 0; }
      if (Index == 6) { *Base = atc + 0x04028000ULL; *Size = 0x4000; return 0; }
      return -1;
    }
    if (Node == &n_dart_apciec[p] && Index == 0) {
      *Base = atc + 0x04000000ULL; *Size = 0xC000; return 0;
    }
  }
  return -1;
}

EFI_STATUS AppleAnsPmgrResolveDomainEx (CONST CHAR8 *Tag, CONST CHAR8 *Dom, BOOLEAN Quiet, UINT64 *Out) {
  (void)Tag; (void)Quiet;
  for (UINT32 p = 0; p < 4U; p++) {
    char buf[32];
    snprintf (buf, sizeof (buf), "ATC%u_USB_AON", p);  if (!strcmp (Dom, buf)) { *Out = 0x388280070ULL + p * 0x10ULL; return EFI_SUCCESS; }
    snprintf (buf, sizeof (buf), "ATC%u_USB", p);      if (!strcmp (Dom, buf)) { *Out = 0x388280078ULL + p * 0x10ULL; return EFI_SUCCESS; }
    snprintf (buf, sizeof (buf), "ATC%u_COMMON", p);   if (!strcmp (Dom, buf)) { *Out = 0x3807002C8ULL + p * 0x08ULL; return EFI_SUCCESS; }
    snprintf (buf, sizeof (buf), "ATC%u_PCIE", p);     if (!strcmp (Dom, buf)) { *Out = 0x3807003C8ULL + p * 0x10ULL; return EFI_SUCCESS; }
    snprintf (buf, sizeof (buf), "ATC%u_CIO", p);      if (!strcmp (Dom, buf)) { *Out = 0x3807003D0ULL + p * 0x10ULL; return EFI_SUCCESS; }
    snprintf (buf, sizeof (buf), "ATC%u_CIO_PCIE", p); if (!strcmp (Dom, buf)) { *Out = 0x3807004D8ULL + p * 0x10ULL; return EFI_SUCCESS; }
    snprintf (buf, sizeof (buf), "ATC%u_CIO_USB", p);  if (!strcmp (Dom, buf)) { *Out = 0x3807004E0ULL + p * 0x10ULL; return EFI_SUCCESS; }
  }
  return EFI_NOT_FOUND;
}

static void assert_pair (
  EFI_ACPI_TABLE_PROTOCOL *acpi,
  const char *label,
  const char *want_typec_tid,
  const char *want_typec_cid,
  size_t want_typec_irqs,
  const char *want_usb4_tid,
  const char *want_usb4_cid
  )
{
  reset_capture ();
  EFI_STATUS st = AuraInstallUsbTables (acpi);
  if (st != EFI_SUCCESS) {
    fprintf (stderr, "FAIL [%s]: AuraInstallUsbTables returned 0x%llx\n", label, (unsigned long long)st);
    exit (1);
  }
  assert (g_installed_cnt == 2);

  /* TYPC checks */
  assert (!strcmp (g_installed[0].oem_tid, want_typec_tid));
  assert (!strcmp (g_installed[0].dev_name, "TYPC"));
  assert (!strcmp (g_installed[0].hid, "AURAUSBC"));
  assert (g_installed[0].has_cid);
  assert (!strcmp (g_installed[0].cid, want_typec_cid));
  assert (g_installed[0].irq_cnt == want_typec_irqs);

  /* USB4 checks */
  assert (!strcmp (g_installed[1].oem_tid, want_usb4_tid));
  assert (!strcmp (g_installed[1].dev_name, "USB4"));
  assert (!strcmp (g_installed[1].hid, "AURAUSB4"));
  assert (g_installed[1].has_cid);
  assert (!strcmp (g_installed[1].cid, want_usb4_cid));
}

int main (void) {
  EFI_ACPI_TABLE_PROTOCOL acpi = { MockInstallAcpi, MockUninstallAcpi };

  /* U1: Exhaustive audit of EVERY static descriptor in mUsbBoards[]. */
  assert (ARRAY_SIZE (mUsbBoards) >= 15);
  for (size_t i = 0; i < ARRAY_SIZE (mUsbBoards); i++) {
    const AURA_USB_BOARD_DESC *b = &mUsbBoards[i];
    if (b->TypecHid == NULL || strcmp (b->TypecHid, "AURAUSBC") != 0) {
      fprintf (stderr, "FAIL [U1]: board %s TypecHid=%s != AURAUSBC\n",
               b->BoardName, b->TypecHid ? b->TypecHid : "(null)");
      return 1;
    }
    if (b->TypecCid == NULL ||
        (strcmp (b->TypecCid, "AURA8158") != 0 && strcmp (b->TypecCid, "AURA6038") != 0)) {
      fprintf (stderr, "FAIL [U1]: board %s TypecCid=%s not legacy AURA8158/AURA6038\n",
               b->BoardName, b->TypecCid ? b->TypecCid : "(null)");
      return 1;
    }
    if (b->Usb4OemTableId != NULL) {
      if (b->Usb4Hid == NULL || strcmp (b->Usb4Hid, "AURAUSB4") != 0) {
        fprintf (stderr, "FAIL [U1]: board %s Usb4Hid=%s != AURAUSB4\n",
                 b->BoardName, b->Usb4Hid ? b->Usb4Hid : "(null)");
        return 1;
      }
      if (b->Usb4Cid == NULL ||
          (strcmp (b->Usb4Cid, "AURA8159") != 0 && strcmp (b->Usb4Cid, "AURA6039") != 0)) {
        fprintf (stderr, "FAIL [U1]: board %s Usb4Cid=%s not legacy AURA8159/AURA6039\n",
                 b->BoardName, b->Usb4Cid ? b->Usb4Cid : "(null)");
        return 1;
      }
    }
  }

  /* U2: Runtime E2E publication tests across every board family. */
  /* 1. J813 (T8142 / 0x24) */
  memset (&M, 0, sizeof (M));
  M.chip_id = 0x8142U; M.board_id = 0x24U; M.port_mask = 0x3U; M.has_spmi0 = true;
  assert_pair (&acpi, "J813", "J813TYPC", "AURA8158", 1, "J813USB4", "AURA8159");

  /* 2. J815 (T8142 / 0x26) */
  memset (&M, 0, sizeof (M));
  M.chip_id = 0x8142U; M.board_id = 0x26U; M.port_mask = 0x3U; M.has_spmi0 = true;
  assert_pair (&acpi, "J815", "J815TYPC", "AURA8158", 1, "J815USB4", "AURA8159");

  /* 3. J704 (T8142 / target-type J704) */
  memset (&M, 0, sizeof (M));
  M.chip_id = 0x8142U; M.board_id = 0x22U; M.target_type = "J704"; M.port_mask = 0x3U; M.has_spmi0 = true; M.has_spmi1 = true;
  assert_pair (&acpi, "J704", "J704TYPC", "AURA8158", 2, "J704USB4", "AURA8159");

  /* 4. J516c (T6031 / 0x46 + policy) + UpdatePolicy reinstall preserves _HID/_CID */
  memset (&M, 0, sizeof (M));
  M.chip_id = 0x6031U; M.board_id = 0x46U; M.policy_prop = "aura,windows-usb-j516c-v1"; M.policy_val = 1U;
  M.port_mask = 0x7U; M.has_spmi0 = true; M.has_spmi1 = true;
  assert_pair (&acpi, "J516c", "J516TYPC", "AURA6038", 2, "J516USB4", "AURA6039");
  assert (g_last_policy_proto != NULL);
  assert (g_last_policy_proto->UpdatePolicy (g_last_policy_proto, AURA_USB4_IOMMU_STRICT, 0U) == EFI_SUCCESS);
  assert (g_installed_cnt == 3);
  assert (!strcmp (g_installed[2].oem_tid, "J516USB4"));
  assert (!strcmp (g_installed[2].hid, "AURAUSB4"));
  assert (g_installed[2].has_cid && !strcmp (g_installed[2].cid, "AURA6039"));

  /* 5. J514s (T6030 / 0x04 + policy) */
  memset (&M, 0, sizeof (M));
  M.chip_id = 0x6030U; M.board_id = 0x04U; M.policy_prop = "aura,windows-usb-j514s-v1"; M.policy_val = 1U;
  M.port_mask = 0x7U; M.has_spmi0 = true; M.has_spmi1 = true;
  assert_pair (&acpi, "J514s", "J514TYPC", "AURA6038", 2, "J514USB4", "AURA6039");

  /* 6. J804 (T8152 / 0x22) */
  memset (&M, 0, sizeof (M));
  M.chip_id = 0x8152U; M.board_id = 0x22U; M.port_mask = (1U << 1) | (1U << 3); M.has_spmi0 = true; M.has_spmi1 = true;
  assert_pair (&acpi, "J804", "J804TYPC", "AURA6038", 2, "J804USB4", "AURA8159");

  /* 7. J713 (T8132 / 0x2C) */
  memset (&M, 0, sizeof (M));
  M.chip_id = 0x8132U; M.board_id = 0x2CU; M.port_mask = 0x3U; M.has_spmi0 = true; M.has_spmi1 = true;
  assert_pair (&acpi, "J713", "J713TYPC", "AURA8158", 2, "J713USB4", "AURA6039");

  /* 8. J714s (T6050 / 0x08) */
  memset (&M, 0, sizeof (M));
  M.chip_id = 0x6050U; M.board_id = 0x08U; M.port_mask = 0x6U; M.has_spmi0 = true; M.has_spmi1 = true;
  assert_pair (&acpi, "J714s", "J714TYPC", "AURA6038", 2, "J714USB4", "AURA8159");

  /* 9. J616s (T6040 / 0x06) */
  memset (&M, 0, sizeof (M));
  M.chip_id = 0x6040U; M.board_id = 0x06U; M.port_mask = 0x7U; M.has_spmi0 = true; M.has_spmi1 = true;
  assert_pair (&acpi, "J616s", "J616TYPC", "AURA6038", 2, "J616USB4", "AURA8159");

  /* 10. Dynamic SPMI live-ADT fallback (unlisted ChipId 0x8199): ACIO v2 + LIOA + 1 SPMI */
  memset (&M, 0, sizeof (M));
  M.chip_id = 0x8199U; M.board_id = 0x01U; M.port_mask = 0x3U;
  M.has_spmi0 = true; M.has_spmi1 = false; M.dyn_acio_v1 = false; M.dyn_has_lioa = true;
  assert_pair (&acpi, "Dyn-ACIOv2", "ADTTYPC0", "AURA8158", 1, "ADTUSB40", "AURA8159");

  /* 11. Dynamic SPMI live-ADT fallback (unlisted ChipId 0x6099): ACIO v1 + 2 SPMI */
  memset (&M, 0, sizeof (M));
  M.chip_id = 0x6099U; M.board_id = 0x02U; M.port_mask = 0x3U;
  M.has_spmi0 = true; M.has_spmi1 = true; M.dyn_acio_v1 = true; M.dyn_has_lioa = false;
  assert_pair (&acpi, "Dyn-ACIOv1", "ADTTYPC0", "AURA6038", 2, "ADTUSB40", "AURA6039");

  /* U3: M1 (T8103) and M2 (T6020) CD3217 I2C Macs:
   *     Must discover /arm-io/i2c0/hpmBusManager + CD3217 ports cleanly, log discovery,
   *     and fail closed (EFI_NOT_FOUND, 0 tables installed) until AppleTypeC.sys adds I2C. */
  memset (&M, 0, sizeof (M));
  M.chip_id = 0x8103U; M.board_id = 0x26U; M.port_mask = 0x3U;
  M.has_spmi0 = false; M.has_spmi1 = false; M.has_cd3217 = true;
  M.i2c0_base = 0x235010000ULL; M.i2c0_irq = 627U;
  reset_capture ();
  {
    AURA_CD3217_DISCOVERY cd;
    assert (DiscoverCd3217HpmController (&cd));
    assert (cd.I2cBusIndex == 0U);
    assert (cd.I2cBase == 0x235010000ULL);
    assert (cd.I2cSize == 0x4000ULL);
    assert (cd.I2cIrq == 627U);
    assert (cd.PortMask == 0x3U);
    assert (cd.HpmI2cAddr[0] == 0x38U);
    assert (cd.HpmI2cAddr[1] == 0x3FU);
  }
  assert (AuraInstallUsbTables (&acpi) == EFI_NOT_FOUND);
  assert (g_installed_cnt == 0);
  assert (strstr (g_debug_log, "CD3217") != NULL);

  /* Negative CD3217 check: absent both nub-spmi-a0 and i2cN/hpmBusManager */
  memset (&M, 0, sizeof (M));
  M.chip_id = 0x8103U; M.board_id = 0x26U; M.port_mask = 0x3U;
  reset_capture ();
  {
    AURA_CD3217_DISCOVERY cd;
    assert (!DiscoverCd3217HpmController (&cd));
  }
  assert (AuraInstallUsbTables (&acpi) == EFI_NOT_FOUND);
  assert (g_installed_cnt == 0);

  for (size_t i = 0; i < g_res_alloc_cnt; i++) {
    free (g_res_allocs[i]);
  }
  printf ("{\"suite\":\"canonical-usb-hids\",\"boards_audited\":%zu,\"result\":\"passed\"}\n",
          ARRAY_SIZE (mUsbBoards));
  return 0;
}
"""


def find_iasl() -> str | None:
    for candidate in ("/opt/homebrew/bin/iasl", shutil.which("iasl")):
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def compile_and_disassemble_gpuf(iasl: str, src: Path, workdir: Path) -> tuple[bytes, str]:
    board = src.parent.parent.name
    text = src.read_text(encoding="utf-8")
    if re.search(r"^\s*#\s*(include|if|ifdef|ifndef)\b", text, flags=re.MULTILINE):
        prepared = workdir / f"{board}_{src.name}"
        pp = subprocess.run(
            ["clang", "-E", "-x", "c", "-P", str(src)],
            text=True,
            capture_output=True,
        )
        if pp.returncode != 0:
            raise AssertionError(f"clang -E failed for {src}:\n{pp.stderr}")
        prepared.write_text(pp.stdout, encoding="utf-8")
    else:
        prepared = src

    prefix = workdir / f"{board}_{src.stem}"
    comp = subprocess.run(
        [iasl, "-vw", "6035", "-p", str(prefix), str(prepared)],
        text=True,
        capture_output=True,
    )
    combined = comp.stdout + comp.stderr
    if comp.returncode != 0:
        raise AssertionError(f"iasl failed for {src}:\n{combined}")
    if re.search(r"0 Errors,\s*[1-9]\d*\s*Warnings", combined):
        raise AssertionError(f"iasl emitted warnings for {src}:\n{combined}")

    aml_path = prefix.with_suffix(".aml")
    aml = aml_path.read_bytes()
    dis_prefix = workdir / f"{board}_{src.stem}_dis"
    dis = subprocess.run(
        [iasl, "-d", "-p", str(dis_prefix), str(aml_path)],
        text=True,
        capture_output=True,
    )
    if dis.returncode != 0:
        raise AssertionError(f"iasl -d failed for {src}:\n{dis.stdout}\n{dis.stderr}")
    return aml, dis_prefix.with_suffix(".dsl").read_text(encoding="utf-8")


def _flatten_usb_publisher() -> str:
    proto_clean = "\n".join(
        ln for ln in USB4_PROTO_H.read_text(encoding="utf-8").splitlines()
        if not ln.strip().startswith("#include <")
    )
    h_clean = "\n".join(
        ln for ln in USB_PUB_H.read_text(encoding="utf-8").splitlines()
        if not ln.strip().startswith("#include <")
    )
    out = [proto_clean]
    for ln in USB_PUB_C.read_text(encoding="utf-8").splitlines():
        s = ln.strip()
        if s.startswith("#include <"):
            continue
        if s == '#include "AuraUsbAcpiPublisher.h"':
            out.append(h_clean)
            continue
        out.append(ln)
    return "\n".join(out) + "\n"


class TestCanonicalGpuUsbHids(unittest.TestCase):
    def test_g1_g2_all_board_gpuf_asl_canonical_hid_and_compat_cid(self) -> None:
        iasl = find_iasl()
        if iasl is None:
            self.skipTest("iasl is not installed")

        dsc_inc = APPLE_SILICON_DSC_INC.read_text(encoding="utf-8")
        self.assertRegex(
            dsc_inc,
            r"(?m)^\s*\*_\*_\*_ASL_FLAGS\s*=.*-vw\s+6035\b",
            "AppleSiliconPkg.dsc.inc must pass -vw 6035 in *_*_*_ASL_FLAGS for AURAAGX0",
        )

        discovered = sorted((MU_ROOT / "Platform").glob("*/AcpiTables/GPUF.asl"))
        discovered_boards = {p.parent.parent.name: p for p in discovered}
        self.assertEqual(
            set(discovered_boards.keys()),
            set(EXPECTED_GPUF_BOARDS.keys()),
            "GPUF.asl board set drifted from EXPECTED_GPUF_BOARDS",
        )

        with tempfile.TemporaryDirectory(prefix="aura-gpuf-canonical-") as tmp:
            td = Path(tmp)
            for board, src in sorted(discovered_boards.items()):
                legacy_hid, oem_tid, min_qwords = EXPECTED_GPUF_BOARDS[board]
                with self.subTest(board=board):
                    aml, dsl = compile_and_disassemble_gpuf(iasl, src, td)
                    dsl_nc = re.sub(r"//[^\n]*", "", dsl)
                    self.assertEqual(aml[:4], b"SSDT")
                    self.assertEqual(aml[16:24], oem_tid)
                    self.assertEqual(sum(aml) & 0xFF, 0, f"{board}/GPUF.asl bad checksum")
                    self.assertIn("Device (GPU0)", dsl_nc)
                    self.assertIn('Name (_HID, "AURAAGX0")', dsl_nc)
                    self.assertIn(f'Name (_CID, "{legacy_hid}")', dsl_nc)
                    self.assertIn("Name (_UID, Zero)", dsl_nc)
                    self.assertIn("Name (_CCA, One)", dsl_nc)
                    self.assertIn("Name (_STA, 0x0F)", dsl_nc)
                    qword_cnt = aml[36:].count(b"\x8a\x2b\x00\x00")
                    self.assertGreaterEqual(
                        qword_cnt,
                        min_qwords,
                        f"{board}/GPUF.asl AML has {qword_cnt} QWordMemory descriptors (< {min_qwords})",
                    )
                    self.assertIn(b"\x89", aml[36:], f"{board}/GPUF.asl AML missing Interrupt descriptor")

            discovered_gpup = sorted((MU_ROOT / "Platform").glob("*/AcpiTables/GPUP.asl"))
            discovered_gpup_boards = {p.parent.parent.name: p for p in discovered_gpup}
            self.assertEqual(
                set(discovered_gpup_boards.keys()),
                set(EXPECTED_GPUP_BOARDS.keys()),
                "GPUP.asl board set drifted from EXPECTED_GPUP_BOARDS",
            )
            for board, src in sorted(discovered_gpup_boards.items()):
                legacy_hid, oem_tid, min_qwords = EXPECTED_GPUP_BOARDS[board]
                with self.subTest(board=f"{board}/GPUP"):
                    aml, dsl = compile_and_disassemble_gpuf(iasl, src, td)
                    dsl_nc = re.sub(r"//[^\n]*", "", dsl)
                    self.assertEqual(aml[:4], b"SSDT")
                    self.assertEqual(aml[16:24], oem_tid)
                    self.assertEqual(sum(aml) & 0xFF, 0, f"{board}/GPUP.asl bad checksum")
                    self.assertIn("Device (GPU0)", dsl_nc)
                    self.assertIn('Name (_HID, "AURAAGX0")', dsl_nc)
                    self.assertIn(f'Name (_CID, "{legacy_hid}")', dsl_nc)
                    self.assertIn("Name (_UID, Zero)", dsl_nc)
                    self.assertIn("Name (_CCA, One)", dsl_nc)
                    self.assertIn("Name (_STA, 0x0F)", dsl_nc)
                    qword_cnt = aml[36:].count(b"\x8a\x2b\x00\x00")
                    self.assertGreaterEqual(
                        qword_cnt,
                        min_qwords,
                        f"{board}/GPUP.asl AML has {qword_cnt} QWordMemory descriptors (< {min_qwords})",
                    )
                    self.assertIn(b"\x89", aml[36:], f"{board}/GPUP.asl AML missing Interrupt descriptor")

    def test_u1_u2_u3_usb_publisher_canonical_hids_and_cd3217_e2e(self) -> None:
        unit_src = _flatten_usb_publisher()
        with tempfile.TemporaryDirectory(prefix="aura-usb-canonical-") as tmp:
            td = Path(tmp)
            (td / "usb_canonical_host.h").write_text(USB_CANONICAL_HOST_H, encoding="utf-8")
            (td / "usb_pub_unit.inc").write_text(unit_src, encoding="utf-8")
            harness = td / "harness.c"
            harness.write_text(USB_CANONICAL_HARNESS_C, encoding="utf-8")
            exe = td / "usb_canonical_e2e"
            comp = subprocess.run(
                [
                    "clang",
                    "-std=c17",
                    "-O1",
                    "-g",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-Wno-unused-parameter",
                    "-Wno-unused-function",
                    "-fsanitize=address,undefined",
                    "-fno-omit-frame-pointer",
                    f"-I{td}",
                    str(harness),
                    "-o",
                    str(exe),
                ],
                text=True,
                capture_output=True,
            )
            self.assertEqual(
                comp.returncode,
                0,
                f"host compile failed:\n{comp.stdout}\n{comp.stderr}",
            )
            run = subprocess.run([str(exe)], text=True, capture_output=True)
            self.assertEqual(
                run.returncode,
                0,
                f"host E2E run failed:\n{run.stdout}\n{run.stderr}",
            )
            payload = json.loads(run.stdout.strip().splitlines()[-1])
            self.assertEqual(payload["result"], "passed")
            self.assertGreaterEqual(payload["boards_audited"], 15)


def write_receipt(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestCanonicalGpuUsbHids)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    tracked = [
        "Platform/J514sBoardPkg/AcpiTables/GPUF.asl",
        "Platform/J516cBoardPkg/AcpiTables/GPUF.asl",
        "Platform/J804BoardPkg/AcpiTables/GPUF.asl",
        "Platform/J813BoardPkg/AcpiTables/GPUF.asl",
        "Platform/J813BoardPkg/AcpiTables/GPUP.asl",
        "Platform/J815BoardPkg/AcpiTables/GPUF.asl",
        "Platform/J815BoardPkg/AcpiTables/GPUP.asl",
        "Platform/MacBookAirMid2020Pkg/AcpiTables/GPUF.asl",
        "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe/AuraUsbAcpiPublisher.c",
        "Tests/test_canonical_gpu_usb_hids.py",
    ]
    receipt = {
        "schema": "mu.canonical-gpu-usb-hids.e2e.v1",
        "result": "passed" if result.wasSuccessful() else "failed",
        "tests_run": result.testsRun,
        "failures": len(result.failures),
        "errors": len(result.errors),
        "source_sha256": {
            rel: hashlib.sha256((MU_ROOT / rel).read_bytes()).hexdigest()
            for rel in tracked
            if (MU_ROOT / rel).is_file()
        },
    }
    (out_dir / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    if not result.wasSuccessful():
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--artifact-dir", type=Path, default=None)
    args, remaining = parser.parse_known_args()
    if args.artifact_dir is not None:
        write_receipt(args.artifact_dir)
    else:
        unittest.main(argv=[__file__, *remaining])
