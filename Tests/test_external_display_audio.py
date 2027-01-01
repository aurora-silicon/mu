#!/usr/bin/env python3
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent

"""Compile AuraDcpExtAcpiPublisher.c verbatim under ASan/UBSan and verify:

- Zero size_t usage (GCC5/CLANGDWARF hygiene) and zero hardcoded MMIO addresses.
- 24-byte ADT -> 12-byte AppleDpAudio.sys tunable packing, zero-pad stop,
  SizeBytes!=4 / misaligned / OOB (>16 KiB) / >32-bit Mask/Value rejection,
  and 128-entry cap per section.
- GSIV bounds [32, 1020) (fail-closed for PhysIrq < 32 or >= 1020).
- Unified DPE0 (AURA8181) probing for unindexed /arm-io/dcpext (slot 0) and
  indexed /arm-io/dcpext0..3 gated by live dart,t8110 / dart,t6000 (rejecting
  dart,gen3 / dart,t8152 / dart,t8020 fail-closed), including 4-port DPE0 +
  4-port PMGR-handoff DPAU (4-slot _CRS + AURA_DPAU_SEC_PMGR_PA + aliased
  GSIVs 1015..1018) on T6050/T6051 while unaliased IRQs >= 1020 fail closed.
- Standard 5-slot _CRS DPAU (AURA8183) matching Glass AppleDpAudio.sys v1 on
  T8142 and other non-T605x SoCs, requiring dart,t8110 on dart-dispext{p}-isoc,
  PMGR resolution via named domain or power-gates, and gBS->FreePages()
  rollback on any SSDT install or AML failure.
"""

from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
PUBLISHER_DIR = REPO / "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe"
SOURCE_C = PUBLISHER_DIR / "AuraDcpExtAcpiPublisher.c"
SOURCE_H = PUBLISHER_DIR / "AuraDcpExtAcpiPublisher.h"

HOST_STUB_H = r"""
#ifndef DCPEXT_HOST_STUB_H_
#define DCPEXT_HOST_STUB_H_

#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t   UINT8;
typedef uint16_t  UINT16;
typedef uint32_t  UINT32;
typedef uint64_t  UINT64;
typedef uintptr_t UINTN;
typedef char      CHAR8;
typedef unsigned char BOOLEAN;
typedef void      VOID;
typedef uint64_t  EFI_PHYSICAL_ADDRESS;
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
#define CONST const
#define STATIC static
#define EFIAPI
#define TRUE  ((BOOLEAN)1)
#define FALSE ((BOOLEAN)0)

#define MAX_UINT64 UINT64_MAX
#define EFI_PAGE_SIZE 0x1000ULL
#define EFI_SIZE_TO_PAGES(s) (((UINTN)(s) + 0xFFFU) >> 12)

#define EFI_SUCCESS           0ULL
#define EFI_INVALID_PARAMETER 0x8000000000000002ULL
#define EFI_OUT_OF_RESOURCES  0x8000000000000009ULL
#define EFI_NOT_FOUND         0x800000000000000EULL
#define EFI_DEVICE_ERROR      0x8000000000000007ULL
#define EFI_ERROR(s)          (((int64_t)(s)) < 0)

#define DEBUG_INIT    0
#define DEBUG_INFO    0
#define DEBUG_WARN    0
#define DEBUG_ERROR   0
#define DEBUG_VERBOSE 0
#define DEBUG(x)      ((void)0)

typedef enum {
  AllocateAnyPages = 0,
  AllocateMaxAddress = 1
} EFI_ALLOCATE_TYPE;

typedef enum {
  EfiReservedMemoryType = 0
} EFI_MEMORY_TYPE;

typedef enum {
  AmlMemoryNonCacheable = 0,
  AmlMemoryCacheable    = 1
} AML_MEMORY_ATTRIBUTES_MEM;

typedef enum {
  AmlAddressRangeMemory = 0
} AML_ADDRESS_RANGE_TYPE;

typedef struct {
  UINT32  Signature;
  UINT32  Length;
  CHAR8   OemTableId[8];
} EFI_ACPI_DESCRIPTION_HEADER;

typedef struct _EFI_ACPI_TABLE_PROTOCOL EFI_ACPI_TABLE_PROTOCOL;
struct _EFI_ACPI_TABLE_PROTOCOL {
  EFI_STATUS (*InstallAcpiTable)(
    EFI_ACPI_TABLE_PROTOCOL  *This,
    VOID                     *AcpiTableBuffer,
    UINTN                    AcpiTableBufferSize,
    UINTN                    *TableKey
    );
};

typedef struct _AML_NODE *AML_ROOT_NODE_HANDLE;
typedef struct _AML_NODE *AML_OBJECT_NODE_HANDLE;

typedef struct {
  EFI_STATUS (*AllocatePages)(EFI_ALLOCATE_TYPE, EFI_MEMORY_TYPE, UINTN, EFI_PHYSICAL_ADDRESS *);
  EFI_STATUS (*FreePages)(EFI_PHYSICAL_ADDRESS, UINTN);
} EFI_BOOT_SERVICES;

extern EFI_BOOT_SERVICES  *gBS;
extern UINT32             HostPcdSocId;
#define FixedPcdGet32(x)  HostPcdSocId

typedef struct _DT_PROP {
  const char   *Key;
  const UINT8  *Data;
  UINTN        Len;
} DT_PROP;

typedef struct _dt_node_t {
  const char  *Path;
  UINT64      Reg[8][2];
  UINT32      RegCount;
  DT_PROP     Props[8];
  UINT32      PropCount;
} dt_node_t;

dt_node_t *dt_get(const char *Name);
void *dt_node_prop(dt_node_t *Node, const char *Prop, UINTN *Size);
int dt_node_reg(dt_node_t *Node, UINT32 Idx, UINT64 *PAddr, UINT64 *PSize);

EFI_STATUS AppleAnsPmgrResolveDomainEx(const CHAR8 *Tag, const CHAR8 *DomainName, BOOLEAN Quiet, UINT64 *Address);

UINTN AsciiStrSize(const CHAR8 *Str);
UINTN AsciiSPrint(CHAR8 *Buf, UINTN Size, const CHAR8 *Fmt, ...);
void *ZeroMem(void *Buf, UINTN Len);
void *CopyMem(void *Dst, const void *Src, UINTN Len);
int CompareMem(const void *A, const void *B, UINTN Len);
void *AllocateZeroPool(UINTN Size);
void FreePool(void *Buf);
void *WriteBackDataCacheRange(void *Addr, UINTN Len);

EFI_STATUS AmlCodeGenDefinitionBlock(const CHAR8 *Sig, const CHAR8 *OemId, const CHAR8 *OemTableId, UINT32 Rev, AML_ROOT_NODE_HANDLE *Root);
EFI_STATUS AmlCodeGenScope(const CHAR8 *Name, AML_ROOT_NODE_HANDLE Parent, AML_OBJECT_NODE_HANDLE *Out);
EFI_STATUS AmlCodeGenDevice(const CHAR8 *Name, AML_OBJECT_NODE_HANDLE Parent, AML_OBJECT_NODE_HANDLE *Out);
EFI_STATUS AmlCodeGenNameString(const CHAR8 *Name, const CHAR8 *Val, AML_OBJECT_NODE_HANDLE Parent, AML_OBJECT_NODE_HANDLE *Out);
EFI_STATUS AmlCodeGenNameInteger(const CHAR8 *Name, UINT64 Val, AML_OBJECT_NODE_HANDLE Parent, AML_OBJECT_NODE_HANDLE *Out);
EFI_STATUS AmlCodeGenNameResourceTemplate(const CHAR8 *Name, AML_OBJECT_NODE_HANDLE Parent, AML_OBJECT_NODE_HANDLE *Out);
EFI_STATUS AmlCodeGenNamePackage(const CHAR8 *Name, AML_OBJECT_NODE_HANDLE Parent, AML_OBJECT_NODE_HANDLE *Out);
EFI_STATUS AmlAddDeviceDataDescriptorPackage(const EFI_GUID *Guid, AML_OBJECT_NODE_HANDLE Dsd, AML_OBJECT_NODE_HANDLE *Out);
EFI_STATUS AmlAddNameIntegerPackage(const CHAR8 *Key, UINT64 Val, AML_OBJECT_NODE_HANDLE Pkg);
EFI_STATUS AmlCodeGenRdQWordMemory(
  BOOLEAN IsResourceConsumer, BOOLEAN IsPosDecode, BOOLEAN IsMinFixed, BOOLEAN IsMaxFixed,
  AML_MEMORY_ATTRIBUTES_MEM Cacheability, BOOLEAN IsReadWrite, UINT64 Granularity,
  UINT64 MinAddr, UINT64 MaxAddr, UINT64 Translation, UINT64 RangeLen,
  UINT8 ResSourceIdx, const CHAR8 *ResSource, AML_ADDRESS_RANGE_TYPE RangeType,
  BOOLEAN IsTypeStatic, AML_OBJECT_NODE_HANDLE Parent, AML_OBJECT_NODE_HANDLE *Out);
EFI_STATUS AmlCodeGenRdInterrupt(
  BOOLEAN ResourceConsumer, BOOLEAN EdgeTriggered, BOOLEAN ActiveLow, BOOLEAN Shared,
  UINT32 *IrqList, UINT8 IrqCount, AML_OBJECT_NODE_HANDLE Parent, AML_OBJECT_NODE_HANDLE *Out);
EFI_STATUS AmlSerializeDefinitionBlock(AML_ROOT_NODE_HANDLE Root, EFI_ACPI_DESCRIPTION_HEADER **OutTable);
EFI_STATUS AmlDeleteTree(AML_ROOT_NODE_HANDLE Root);

#endif
"""

HOST_HARNESS_C = r"""
#include "host_stub.h"
#include "AuraDcpExtAcpiPublisher.h"

/* ---- Mock state ---- */

UINT32 HostPcdSocId = 0x8142U;

#define MAX_MOCK_NODES 64
static dt_node_t gNodes[MAX_MOCK_NODES];
static UINT32    gNodeCount = 0;

typedef struct {
  const char *Name;
  UINT64     Addr;
} MOCK_PMGR_DOMAIN;

static MOCK_PMGR_DOMAIN gPmgrDomains[16];
static UINT32           gPmgrDomainCount = 0;

static UINT8  gHandoffStorage[AURA_DPAU_HANDOFF_SIZE] __attribute__((aligned(4096)));
static bool   gHandoffInUse = false;
static bool   gFailAllocPages = false;
static int    gLivePages = 0;
static int    gFreeCalls = 0;
static UINT64 gLastFreedAddr = 0;
static UINTN  gLastFreedPages = 0;
static bool   gCacheFlushed = false;

static int    gAmlAllocTrees = 0;
static int    gFailAmlAtCall = 0;
static int    gAmlCallCount = 0;

typedef struct {
  UINT64  Base;
  UINT64  Length;
  BOOLEAN ReadWrite;
  BOOLEAN Cacheable;
} REC_MMIO;

typedef struct {
  CHAR8    OemTableId[9];
  CHAR8    DevName[16];
  CHAR8    Hid[16];
  BOOLEAN  HasCrs;
  REC_MMIO Mmio[32];
  UINT32   MmioCount;
  UINT32   Irqs[8];
  UINT32   IrqCount;
  UINT64   DsdMask;
  BOOLEAN  HasDsdMask;
  UINT64   DsdHandoffBase;
  BOOLEAN  HasDsdHandoffBase;
  UINT64   DsdHandoffSize;
  BOOLEAN  HasDsdHandoffSize;
} REC_TABLE;

struct _AML_NODE {
  REC_TABLE Rec;
};

static REC_TABLE  gInstalled[4];
static UINT32     gInstalledCount = 0;
static EFI_STATUS gFailInstallDpe0 = EFI_SUCCESS;
static EFI_STATUS gFailInstallDpau = EFI_SUCCESS;

/* ---- Standard / EDK2 helpers ---- */

UINTN AsciiStrSize(const CHAR8 *Str) { return strlen(Str) + 1U; }
UINTN AsciiSPrint(CHAR8 *Buf, UINTN Size, const CHAR8 *Fmt, ...) {
  va_list ap;
  va_start(ap, Fmt);
  int n = vsnprintf(Buf, Size, Fmt, ap);
  va_end(ap);
  return n < 0 ? 0U : (UINTN)n;
}
void *ZeroMem(void *Buf, UINTN Len) { return memset(Buf, 0, Len); }
void *CopyMem(void *Dst, const void *Src, UINTN Len) { return memcpy(Dst, Src, Len); }
int CompareMem(const void *A, const void *B, UINTN Len) { return memcmp(A, B, Len); }
void *AllocateZeroPool(UINTN Size) { return calloc(1, Size); }
void FreePool(void *Buf) { free(Buf); }
void *WriteBackDataCacheRange(void *Addr, UINTN Len) {
  (void)Len;
  gCacheFlushed = true;
  return Addr;
}

static EFI_STATUS MockAllocatePages(EFI_ALLOCATE_TYPE T, EFI_MEMORY_TYPE M, UINTN Pages, EFI_PHYSICAL_ADDRESS *Addr) {
  (void)T;
  if (M != EfiReservedMemoryType || Pages != EFI_SIZE_TO_PAGES(AURA_DPAU_HANDOFF_SIZE)) return EFI_INVALID_PARAMETER;
  if (gFailAllocPages || gHandoffInUse) return EFI_OUT_OF_RESOURCES;
  gHandoffInUse = true;
  gLivePages += (int)Pages;
  *Addr = (EFI_PHYSICAL_ADDRESS)(UINTN)gHandoffStorage;
  return EFI_SUCCESS;
}

static EFI_STATUS MockFreePages(EFI_PHYSICAL_ADDRESS Addr, UINTN Pages) {
  gFreeCalls++;
  gLastFreedAddr = Addr;
  gLastFreedPages = Pages;
  if (Addr == (EFI_PHYSICAL_ADDRESS)(UINTN)gHandoffStorage && gHandoffInUse) {
    gHandoffInUse = false;
    gLivePages -= (int)Pages;
    return EFI_SUCCESS;
  }
  return EFI_INVALID_PARAMETER;
}

static EFI_BOOT_SERVICES gBootServices = { MockAllocatePages, MockFreePages };
EFI_BOOT_SERVICES *gBS = &gBootServices;

/* ---- ADT / PMGR mocks ---- */

dt_node_t *dt_get(const char *Name) {
  for (UINT32 i = 0; i < gNodeCount; i++) {
    if (strcmp(gNodes[i].Path, Name) == 0) return &gNodes[i];
  }
  return NULL;
}

void *dt_node_prop(dt_node_t *Node, const char *Prop, UINTN *Size) {
  if (!Node) return NULL;
  for (UINT32 i = 0; i < Node->PropCount; i++) {
    if (strcmp(Node->Props[i].Key, Prop) == 0) {
      if (Size) *Size = Node->Props[i].Len;
      return (void *)Node->Props[i].Data;
    }
  }
  return NULL;
}

int dt_node_reg(dt_node_t *Node, UINT32 Idx, UINT64 *PAddr, UINT64 *PSize) {
  if (!Node || Idx >= Node->RegCount || Node->Reg[Idx][1] == 0ULL) return 1;
  if (PAddr) *PAddr = Node->Reg[Idx][0];
  if (PSize) *PSize = Node->Reg[Idx][1];
  return 0;
}

EFI_STATUS AppleAnsPmgrResolveDomainEx(const CHAR8 *Tag, const CHAR8 *DomainName, BOOLEAN Quiet, UINT64 *Address) {
  (void)Tag; (void)Quiet;
  for (UINT32 i = 0; i < gPmgrDomainCount; i++) {
    if (strcmp(gPmgrDomains[i].Name, DomainName) == 0) {
      *Address = gPmgrDomains[i].Addr;
      return EFI_SUCCESS;
    }
  }
  return EFI_NOT_FOUND;
}

/* ---- AML / ACPI mocks ---- */

static bool ShouldFailAml(void) {
  gAmlCallCount++;
  return (gFailAmlAtCall > 0) && (gAmlCallCount == gFailAmlAtCall);
}

EFI_STATUS AmlCodeGenDefinitionBlock(const CHAR8 *Sig, const CHAR8 *OemId, const CHAR8 *OemTableId, UINT32 Rev, AML_ROOT_NODE_HANDLE *Root) {
  (void)Sig; (void)OemId; (void)Rev;
  if (ShouldFailAml()) return EFI_OUT_OF_RESOURCES;
  struct _AML_NODE *n = calloc(1, sizeof(*n));
  if (!n) return EFI_OUT_OF_RESOURCES;
  strncpy(n->Rec.OemTableId, OemTableId, 8);
  gAmlAllocTrees++;
  *Root = n;
  return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenScope(const CHAR8 *Name, AML_ROOT_NODE_HANDLE Parent, AML_OBJECT_NODE_HANDLE *Out) {
  (void)Name;
  if (ShouldFailAml()) return EFI_DEVICE_ERROR;
  *Out = Parent;
  return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenDevice(const CHAR8 *Name, AML_OBJECT_NODE_HANDLE Parent, AML_OBJECT_NODE_HANDLE *Out) {
  if (ShouldFailAml()) return EFI_DEVICE_ERROR;
  strncpy(Parent->Rec.DevName, Name, sizeof(Parent->Rec.DevName) - 1);
  *Out = Parent;
  return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenNameString(const CHAR8 *Name, const CHAR8 *Val, AML_OBJECT_NODE_HANDLE Parent, AML_OBJECT_NODE_HANDLE *Out) {
  (void)Out;
  if (ShouldFailAml()) return EFI_DEVICE_ERROR;
  if (strcmp(Name, "_HID") == 0) strncpy(Parent->Rec.Hid, Val, sizeof(Parent->Rec.Hid) - 1);
  return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenNameInteger(const CHAR8 *Name, UINT64 Val, AML_OBJECT_NODE_HANDLE Parent, AML_OBJECT_NODE_HANDLE *Out) {
  (void)Name; (void)Val; (void)Parent; (void)Out;
  return ShouldFailAml() ? EFI_DEVICE_ERROR : EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenNameResourceTemplate(const CHAR8 *Name, AML_OBJECT_NODE_HANDLE Parent, AML_OBJECT_NODE_HANDLE *Out) {
  (void)Name;
  if (ShouldFailAml()) return EFI_DEVICE_ERROR;
  Parent->Rec.HasCrs = TRUE;
  *Out = Parent;
  return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenNamePackage(const CHAR8 *Name, AML_OBJECT_NODE_HANDLE Parent, AML_OBJECT_NODE_HANDLE *Out) {
  (void)Name;
  if (ShouldFailAml()) return EFI_DEVICE_ERROR;
  *Out = Parent;
  return EFI_SUCCESS;
}
EFI_STATUS AmlAddDeviceDataDescriptorPackage(const EFI_GUID *Guid, AML_OBJECT_NODE_HANDLE Dsd, AML_OBJECT_NODE_HANDLE *Out) {
  (void)Guid;
  if (ShouldFailAml()) return EFI_DEVICE_ERROR;
  *Out = Dsd;
  return EFI_SUCCESS;
}
EFI_STATUS AmlAddNameIntegerPackage(const CHAR8 *Key, UINT64 Val, AML_OBJECT_NODE_HANDLE Pkg) {
  if (ShouldFailAml()) return EFI_DEVICE_ERROR;
  if (strcmp(Key, "aura,dcpext-mask") == 0) { Pkg->Rec.DsdMask = Val; Pkg->Rec.HasDsdMask = TRUE; }
  if (strcmp(Key, "aura,handoff-base") == 0) { Pkg->Rec.DsdHandoffBase = Val; Pkg->Rec.HasDsdHandoffBase = TRUE; }
  if (strcmp(Key, "aura,handoff-size") == 0) { Pkg->Rec.DsdHandoffSize = Val; Pkg->Rec.HasDsdHandoffSize = TRUE; }
  return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenRdQWordMemory(
  BOOLEAN IsResourceConsumer, BOOLEAN IsPosDecode, BOOLEAN IsMinFixed, BOOLEAN IsMaxFixed,
  AML_MEMORY_ATTRIBUTES_MEM Cacheability, BOOLEAN IsReadWrite, UINT64 Granularity,
  UINT64 MinAddr, UINT64 MaxAddr, UINT64 Translation, UINT64 RangeLen,
  UINT8 ResSourceIdx, const CHAR8 *ResSource, AML_ADDRESS_RANGE_TYPE RangeType,
  BOOLEAN IsTypeStatic, AML_OBJECT_NODE_HANDLE Parent, AML_OBJECT_NODE_HANDLE *Out) {
  (void)IsResourceConsumer; (void)IsPosDecode; (void)IsMinFixed; (void)IsMaxFixed;
  (void)Granularity; (void)Translation; (void)ResSourceIdx; (void)ResSource;
  (void)RangeType; (void)IsTypeStatic; (void)Out;
  if (ShouldFailAml()) return EFI_DEVICE_ERROR;
  if (MaxAddr != MinAddr + RangeLen - 1ULL) return EFI_INVALID_PARAMETER;
  if (Parent->Rec.MmioCount >= 32U) return EFI_OUT_OF_RESOURCES;
  Parent->Rec.Mmio[Parent->Rec.MmioCount++] = (REC_MMIO){
    MinAddr, RangeLen, IsReadWrite, (Cacheability == AmlMemoryCacheable) ? TRUE : FALSE
  };
  return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenRdInterrupt(
  BOOLEAN ResourceConsumer, BOOLEAN EdgeTriggered, BOOLEAN ActiveLow, BOOLEAN Shared,
  UINT32 *IrqList, UINT8 IrqCount, AML_OBJECT_NODE_HANDLE Parent, AML_OBJECT_NODE_HANDLE *Out) {
  (void)ResourceConsumer; (void)EdgeTriggered; (void)ActiveLow; (void)Shared; (void)Out;
  if (ShouldFailAml()) return EFI_DEVICE_ERROR;
  if (IrqCount != 1 || Parent->Rec.IrqCount >= 8U) return EFI_INVALID_PARAMETER;
  Parent->Rec.Irqs[Parent->Rec.IrqCount++] = IrqList[0];
  return EFI_SUCCESS;
}

typedef struct {
  EFI_ACPI_DESCRIPTION_HEADER Hdr;
  REC_TABLE                   Rec;
} SERIALIZED_TABLE;

EFI_STATUS AmlSerializeDefinitionBlock(AML_ROOT_NODE_HANDLE Root, EFI_ACPI_DESCRIPTION_HEADER **OutTable) {
  if (ShouldFailAml()) return EFI_OUT_OF_RESOURCES;
  SERIALIZED_TABLE *t = calloc(1, sizeof(*t));
  if (!t) return EFI_OUT_OF_RESOURCES;
  t->Hdr.Length = (UINT32)sizeof(*t);
  memcpy(t->Hdr.OemTableId, Root->Rec.OemTableId, 8);
  t->Rec = Root->Rec;
  *OutTable = &t->Hdr;
  return EFI_SUCCESS;
}
EFI_STATUS AmlDeleteTree(AML_ROOT_NODE_HANDLE Root) {
  if (Root) {
    free(Root);
    gAmlAllocTrees--;
  }
  return EFI_SUCCESS;
}

static EFI_STATUS MockInstallAcpiTable(EFI_ACPI_TABLE_PROTOCOL *This, VOID *Buf, UINTN Size, UINTN *Key) {
  (void)This; (void)Size; (void)Key;
  SERIALIZED_TABLE *t = (SERIALIZED_TABLE *)Buf;
  if (strcmp(t->Rec.DevName, "DPE0") == 0 && EFI_ERROR(gFailInstallDpe0)) return gFailInstallDpe0;
  if (strcmp(t->Rec.DevName, "DPAU") == 0 && EFI_ERROR(gFailInstallDpau)) return gFailInstallDpau;
  if (gInstalledCount >= 4U) return EFI_OUT_OF_RESOURCES;
  gInstalled[gInstalledCount++] = t->Rec;
  return EFI_SUCCESS;
}

static EFI_ACPI_TABLE_PROTOCOL gAcpiProto = { MockInstallAcpiTable };

/* ---- Fixture builders ---- */

static void ResetAll(void) {
  memset(gNodes, 0, sizeof(gNodes));
  gNodeCount = 0;
  memset(gPmgrDomains, 0, sizeof(gPmgrDomains));
  gPmgrDomainCount = 0;
  memset(gHandoffStorage, 0, sizeof(gHandoffStorage));
  gHandoffInUse = false;
  gFailAllocPages = false;
  gLivePages = 0;
  gFreeCalls = 0;
  gLastFreedAddr = 0;
  gLastFreedPages = 0;
  gCacheFlushed = false;
  gAmlAllocTrees = 0;
  gFailAmlAtCall = 0;
  gAmlCallCount = 0;
  memset(gInstalled, 0, sizeof(gInstalled));
  gInstalledCount = 0;
  gFailInstallDpe0 = EFI_SUCCESS;
  gFailInstallDpau = EFI_SUCCESS;
  HostPcdSocId = 0x8142U;
}

static dt_node_t *AddNode(const char *Path) {
  dt_node_t *n = &gNodes[gNodeCount++];
  n->Path = Path;
  return n;
}
static void AddReg(dt_node_t *n, UINT64 Base, UINT64 Size) {
  n->Reg[n->RegCount][0] = Base;
  n->Reg[n->RegCount][1] = Size;
  n->RegCount++;
}
static void AddProp(dt_node_t *n, const char *Key, const void *Data, UINTN Len) {
  n->Props[n->PropCount++] = (DT_PROP){ Key, (const UINT8 *)Data, Len };
}
static void AddPmgrDomain(const char *Name, UINT64 Addr) {
  gPmgrDomains[gPmgrDomainCount++] = (MOCK_PMGR_DOMAIN){ Name, Addr };
}

static void PutLe16(UINT8 *p, UINT16 v) { p[0] = (UINT8)v; p[1] = (UINT8)(v >> 8); }
static void PutLe32(UINT8 *p, UINT32 v) {
  p[0] = (UINT8)v; p[1] = (UINT8)(v >> 8); p[2] = (UINT8)(v >> 16); p[3] = (UINT8)(v >> 24);
}
static void PutLe64(UINT8 *p, UINT64 v) { PutLe32(p, (UINT32)v); PutLe32(p + 4, (UINT32)(v >> 32)); }
static void PutTunable24(UINT8 *p, UINT32 Off, UINT32 Sz, UINT64 Mask, UINT64 Val) {
  PutLe32(p + 0, Off); PutLe32(p + 4, Sz); PutLe64(p + 8, Mask); PutLe64(p + 16, Val);
}

#define WANT(cond) do { if (!(cond)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #cond); return 1; } } while (0)

static const char *FindSection(const AURA_DPAU_HANDOFF_HEADER *Hdr, UINT32 Type, UINT16 Port, UINT32 *OutLen) {
  const UINT8 *Base = (const UINT8 *)Hdr;
  const AURA_DPAU_SECTION *Secs = (const AURA_DPAU_SECTION *)(Base + sizeof(*Hdr));
  for (UINT32 i = 0; i < Hdr->SectionCount; i++) {
    if (Secs[i].Type == Type && Secs[i].Port == Port) {
      if (OutLen) *OutLen = Secs[i].Length;
      return (const char *)(Base + Secs[i].Offset);
    }
  }
  return NULL;
}

/* ---- Test 1: T8142 2-port DPE0 + DPAU (5-slot _CRS) + 24->12B tunables + zero-pad + rejects + 128 cap ---- */
static int TestT8142AndTunables(void) {
  static const char CompatT8110[] = "dart,t8110";
  static UINT8 ChipT8142[4];
  static UINT8 Irq0[4], Irq1[4];
  static UINT8 Ced0[12 * 24];
  static UINT8 Ssw0[140 * 24];
  PutLe32(ChipT8142, 0x8142U);
  PutLe32(Irq0, 894U);
  PutLe32(Irq1, 969U);

  /* Ced0: test valid, boundary 0x3FFC, bad size, misaligned, OOB (0x4000, 0xFFFFFFFC),
   * >32-bit mask, >32-bit value, zero-pad stop, and valid-after-zero-pad (must NOT be emitted). */
  memset(Ced0, 0, sizeof(Ced0));
  PutTunable24(Ced0 +  0 * 24, 0x0010U, 4U, 0x0000FFFFULL, 0x00001234ULL);   /* KEEP #0 */
  PutTunable24(Ced0 +  1 * 24, 0x0014U, 8U, 0xFFFFFFFFULL, 0x00000001ULL);   /* REJECT: SizeBytes != 4 */
  PutTunable24(Ced0 +  2 * 24, 0x0012U, 4U, 0xFFFFFFFFULL, 0x00000001ULL);   /* REJECT: misaligned */
  PutTunable24(Ced0 +  3 * 24, 0x4000U, 4U, 0xFFFFFFFFULL, 0x00000001ULL);   /* REJECT: OOB (> 16 KiB) */
  PutTunable24(Ced0 +  4 * 24, 0xFFFFFFFCU, 4U, 0xFFULL,   0x00000001ULL);   /* REJECT: wraparound OOB */
  PutTunable24(Ced0 +  5 * 24, 0x0020U, 4U, (1ULL << 32),  0x00000001ULL);   /* REJECT: Mask >> 32 != 0 */
  PutTunable24(Ced0 +  6 * 24, 0x0024U, 4U, 0xFFFFFFFFULL, (1ULL << 33));    /* REJECT: Value >> 32 != 0 */
  PutTunable24(Ced0 +  7 * 24, 0x3FFCU, 4U, 0x00FF00FFULL, 0x00AA0055ULL);   /* KEEP #1 (last valid u32 in 16 KiB) */
  PutTunable24(Ced0 +  8 * 24, 0x0000U, 0U, 0ULL,          0ULL);            /* STOP: all-zero padding row */
  PutTunable24(Ced0 +  9 * 24, 0x0040U, 4U, 0xFFFFFFFFULL, 0xDEADBEEFULL);   /* MUST NOT BE EMITTED (after zero-pad) */

  /* Ssw0: 140 valid entries -> must cap strictly at AURA_DPAU_MAX_TUNABLES (128). */
  for (UINT32 i = 0; i < 140U; i++) {
    PutTunable24(Ssw0 + i * 24U, i * 4U, 4U, 0xFFFF0000ULL | i, 0x10000000ULL | i);
  }

  ResetAll();
  dt_node_t *chosen = AddNode("/chosen");
  AddProp(chosen, "chip-id", ChipT8142, sizeof(ChipT8142));

  /* DPE0 slots 0 & 1 */
  AddNode("/arm-io/dcpext0");
  dt_node_t *dd0 = AddNode("/arm-io/dart-dcpext0");   AddProp(dd0, "compatible", CompatT8110, sizeof(CompatT8110));
  dt_node_t *ds0 = AddNode("/arm-io/dart-dispext0");  AddProp(ds0, "compatible", CompatT8110, sizeof(CompatT8110));
  AddNode("/arm-io/dcpext1");
  dt_node_t *dd1 = AddNode("/arm-io/dart-dcpext1");   AddProp(dd1, "compatible", CompatT8110, sizeof(CompatT8110));
  dt_node_t *ds1 = AddNode("/arm-io/dart-dispext1");  AddProp(ds1, "compatible", CompatT8110, sizeof(CompatT8110));

  /* DPAU port 0 & 1 */
  dt_node_t *a0 = AddNode("/arm-io/admac-dispext0");
  AddReg(a0, 0x140000ULL, 0x24000ULL);
  AddProp(a0, "interrupts", Irq0, sizeof(Irq0));
  dt_node_t *i0 = AddNode("/arm-io/dart-dispext0-isoc");
  AddReg(i0, 0x180000ULL, 0x20000ULL);
  AddProp(i0, "compatible", CompatT8110, sizeof(CompatT8110));
  dt_node_t *c0 = AddNode("/arm-io/admac-dispext0-ced-ssw");
  AddReg(c0, 0x2F4000ULL, 0x4000ULL);
  AddReg(c0, 0x1A0000ULL, 0x4000ULL);
  AddProp(c0, "ced-tunables", Ced0, 10 * 24U);
  AddProp(c0, "ssw-tunables", Ssw0, sizeof(Ssw0));

  dt_node_t *a1 = AddNode("/arm-io/admac-dispext1");
  AddReg(a1, 0x9140000ULL, 0x24000ULL);
  AddProp(a1, "interrupts", Irq1, sizeof(Irq1));
  dt_node_t *i1 = AddNode("/arm-io/dart-dispext1-isoc");
  AddReg(i1, 0x9180000ULL, 0x20000ULL);
  AddProp(i1, "compatible", CompatT8110, sizeof(CompatT8110));
  dt_node_t *c1 = AddNode("/arm-io/admac-dispext1-ced-ssw");
  AddReg(c1, 0x92F4000ULL, 0x4000ULL);
  AddReg(c1, 0x91A0000ULL, 0x4000ULL);

  AddPmgrDomain("DISPEXT0_ADMA", 0x700420ULL);
  AddPmgrDomain("DISPEXT1_ADMA", 0x7003B0ULL);

  WANT(AuraInstallDcpExtTables(&gAcpiProto) == EFI_SUCCESS);
  WANT(gInstalledCount == 2U);
  WANT(gAmlAllocTrees == 0);
  WANT(gLivePages == 16 && gCacheFlushed);

  /* DPE0 checks: empty _CRS, mask = 0x3 */
  WANT(strcmp(gInstalled[0].OemTableId, "AURADPE0") == 0);
  WANT(strcmp(gInstalled[0].DevName, "DPE0") == 0);
  WANT(strcmp(gInstalled[0].Hid, "AURA8181") == 0);
  WANT(!gInstalled[0].HasCrs && gInstalled[0].MmioCount == 0 && gInstalled[0].IrqCount == 0);
  WANT(gInstalled[0].HasDsdMask && gInstalled[0].DsdMask == 0x3ULL);

  /* DPAU checks: 5-slot _CRS on T8142 -> 1 handoff + 10 MMIO windows + 2 IRQs */
  WANT(strcmp(gInstalled[1].OemTableId, "AURADPAU") == 0);
  WANT(strcmp(gInstalled[1].DevName, "DPAU") == 0);
  WANT(strcmp(gInstalled[1].Hid, "AURA8183") == 0);
  WANT(gInstalled[1].HasCrs);
  WANT(gInstalled[1].MmioCount == 11U);
  WANT(gInstalled[1].Mmio[0].Base == (UINT64)(UINTN)gHandoffStorage);
  WANT(gInstalled[1].Mmio[0].Length == AURA_DPAU_HANDOFF_SIZE);
  WANT(gInstalled[1].Mmio[0].Cacheable && !gInstalled[1].Mmio[0].ReadWrite);
  WANT(gInstalled[1].Mmio[1].Base == 0x140000ULL && gInstalled[1].Mmio[1].Length == 0x24000ULL);
  WANT(gInstalled[1].Mmio[5].Base == 0x700420ULL && gInstalled[1].Mmio[5].Length == 4ULL);
  WANT(gInstalled[1].Mmio[10].Base == 0x7003B0ULL && gInstalled[1].Mmio[10].Length == 4ULL);
  WANT(gInstalled[1].IrqCount == 2U && gInstalled[1].Irqs[0] == 894U && gInstalled[1].Irqs[1] == 969U);
  WANT(gInstalled[1].HasDsdMask && gInstalled[1].DsdMask == 0x3ULL);
  WANT(gInstalled[1].HasDsdHandoffBase && gInstalled[1].DsdHandoffBase == (UINT64)(UINTN)gHandoffStorage);
  WANT(gInstalled[1].HasDsdHandoffSize && gInstalled[1].DsdHandoffSize == AURA_DPAU_HANDOFF_SIZE);

  /* Handoff page wire-format verification (Version 1: CED + SSW tunable sections only) */
  const AURA_DPAU_HANDOFF_HEADER *Hdr = (const AURA_DPAU_HANDOFF_HEADER *)gHandoffStorage;
  WANT(Hdr->Magic == AURA_DPAU_HANDOFF_MAGIC);
  WANT(Hdr->Version == AURA_DPAU_HANDOFF_VERSION);
  WANT(Hdr->PortMask == 0x3U);
  WANT(Hdr->SectionCount == 2U); /* port0 CED, port0 SSW */
  WANT(Hdr->TotalBytes <= AURA_DPAU_HANDOFF_SIZE);

  UINT32 Len = 0;
  const AURA_DPAU_TUNABLE_ENTRY *CedOut = (const AURA_DPAU_TUNABLE_ENTRY *)FindSection(Hdr, AURA_DPAU_SEC_CED_TUNABLES, 0, &Len);
  WANT(CedOut != NULL && Len == 2U * sizeof(AURA_DPAU_TUNABLE_ENTRY));
  WANT(sizeof(AURA_DPAU_TUNABLE_ENTRY) == 12U);
  WANT(CedOut[0].Offset == 0x0010U && CedOut[0].Mask == 0x0000FFFFU && CedOut[0].Value == 0x00001234U);
  WANT(CedOut[1].Offset == 0x3FFCU && CedOut[1].Mask == 0x00FF00FFU && CedOut[1].Value == 0x00AA0055U);

  const AURA_DPAU_TUNABLE_ENTRY *SswOut = (const AURA_DPAU_TUNABLE_ENTRY *)FindSection(Hdr, AURA_DPAU_SEC_SSW_TUNABLES, 0, &Len);
  WANT(SswOut != NULL && Len == AURA_DPAU_MAX_TUNABLES * sizeof(AURA_DPAU_TUNABLE_ENTRY));
  WANT(SswOut[0].Offset == 0U && SswOut[127].Offset == 127U * 4U);
  return 0;
}

/* ---- Test 2: T6050 & T6051 publish 4-port DPE0 + 4-slot DPAU with PMGR_PA handoff ---- */
static int TestT605xPublishes4PortDpe0AndHandoffPmgrDpau(UINT32 ChipId, BOOLEAN ValidIrq) {
  static const char CompatT8110[] = "dart,t8110";
  static const char *DcpPaths[4]     = { "/arm-io/dcpext0", "/arm-io/dcpext1", "/arm-io/dcpext2", "/arm-io/dcpext3" };
  static const char *DartDcpPaths[4] = { "/arm-io/dart-dcpext0", "/arm-io/dart-dcpext1", "/arm-io/dart-dcpext2", "/arm-io/dart-dcpext3" };
  static const char *DartDispPaths[4]= { "/arm-io/dart-dispext0", "/arm-io/dart-dispext1", "/arm-io/dart-dispext2", "/arm-io/dart-dispext3" };
  static const char *AdmacPaths[4]   = { "/arm-io/admac-dispext0", "/arm-io/admac-dispext1", "/arm-io/admac-dispext2", "/arm-io/admac-dispext3" };
  static const char *IsocPaths[4]    = { "/arm-io/dart-dispext0-isoc", "/arm-io/dart-dispext1-isoc", "/arm-io/dart-dispext2-isoc", "/arm-io/dart-dispext3-isoc" };
  static const char *CedPaths[4]     = { "/arm-io/admac-dispext0-ced-ssw", "/arm-io/admac-dispext1-ced-ssw", "/arm-io/admac-dispext2-ced-ssw", "/arm-io/admac-dispext3-ced-ssw" };
  static const char *DpAudPaths[4]   = { "/arm-io/dp-audio1", "/arm-io/dp-audio2", "/arm-io/dp-audio3", "/arm-io/dp-audio4" };
  static const UINT32 HighIrqs[4]    = { 1092U, 1164U, 1236U, 1308U };
  static const UINT32 AliasedIrqs[4] = { 1015U, 1016U, 1017U, 1018U };
  static const UINT32 LowIrqs[4]     = { 894U, 969U, 970U, 971U };
  static UINT8 ChipProp[4];
  static UINT8 IrqProps[4][4];
  static UINT8 GateProps[4][4];
  static UINT8 PmgrDevs[4 * 48];
  static UINT8 PmgrGroups[12];

  ResetAll();
  PutLe32(ChipProp, ChipId);
  dt_node_t *chosen = AddNode("/chosen");
  AddProp(chosen, "chip-id", ChipProp, sizeof(ChipProp));

  memset(PmgrDevs, 0, sizeof(PmgrDevs));
  memset(PmgrGroups, 0, sizeof(PmgrGroups));
  PutLe32(PmgrGroups + 0, 0U);
  for (UINT32 p = 0; p < 4U; p++) {
    UINT16 GateId = (UINT16)(0x100U + p);
    UINT32 RegOff = 0x1200U + p * 8U;
    PutLe32(PmgrDevs + p * 48U + 16U, RegOff);
    PutLe16(PmgrDevs + p * 48U + 26U, GateId);
    PutLe32(GateProps[p], GateId);
    PutLe32(IrqProps[p], ValidIrq ? LowIrqs[p] : HighIrqs[p]);
  }
  dt_node_t *pmgr = AddNode("/arm-io/pmgr");
  AddReg(pmgr, 0x50000000ULL, 0x100000ULL);
  AddProp(pmgr, "devices", PmgrDevs, sizeof(PmgrDevs));
  AddProp(pmgr, "ps-groups", PmgrGroups, sizeof(PmgrGroups));

  for (UINT32 p = 0; p < 4U; p++) {
    UINT64 Base = 0x10000000ULL + (UINT64)p * 0x1000000ULL;
    AddNode(DcpPaths[p]);
    dt_node_t *dd = AddNode(DartDcpPaths[p]);  AddProp(dd, "compatible", CompatT8110, sizeof(CompatT8110));
    dt_node_t *ds = AddNode(DartDispPaths[p]); AddProp(ds, "compatible", CompatT8110, sizeof(CompatT8110));

    dt_node_t *a = AddNode(AdmacPaths[p]);
    AddReg(a, Base + 0x140000ULL, 0x24000ULL);
    AddProp(a, "interrupts", IrqProps[p], 4U);

    dt_node_t *i = AddNode(IsocPaths[p]);
    AddReg(i, Base + 0x180000ULL, 0x20000ULL);
    AddProp(i, "compatible", CompatT8110, sizeof(CompatT8110));

    dt_node_t *c = AddNode(CedPaths[p]);
    AddReg(c, Base + 0x2F4000ULL, 0x4000ULL);
    AddReg(c, Base + 0x1A0000ULL, 0x4000ULL);

    dt_node_t *dpa = AddNode(DpAudPaths[p]);
    AddProp(dpa, "power-gates", GateProps[p], 4U);
  }

  WANT(AuraInstallDcpExtTables(&gAcpiProto) == EFI_SUCCESS);
  /* 4-port DPE0 + 4-port DPAU (1 handoff + 4*4 MMIO = 17, NO PMGR in _CRS). */
  WANT(gInstalledCount == 2U);
  WANT(strcmp(gInstalled[0].OemTableId, "AURADPE0") == 0);
  WANT(strcmp(gInstalled[0].DevName, "DPE0") == 0);
  WANT(strcmp(gInstalled[0].Hid, "AURA8181") == 0);
  WANT(!gInstalled[0].HasCrs);
  WANT(gInstalled[0].HasDsdMask && gInstalled[0].DsdMask == 0xFULL);

  WANT(strcmp(gInstalled[1].OemTableId, "AURADPAU") == 0);
  WANT(strcmp(gInstalled[1].DevName, "DPAU") == 0);
  WANT(strcmp(gInstalled[1].Hid, "AURA8183") == 0);
  WANT(gInstalled[1].HasCrs && gInstalled[1].MmioCount == 17U);
  WANT(gInstalled[1].Mmio[0].Base == (UINT64)(UINTN)gHandoffStorage);
  WANT(gInstalled[1].IrqCount == 4U);
  for (UINT32 p = 0; p < 4U; p++) {
    UINT32 wantIrq = ValidIrq ? LowIrqs[p] : AliasedIrqs[p];
    WANT(gInstalled[1].Irqs[p] == wantIrq);
  }
  const AURA_DPAU_HANDOFF_HEADER *Hdr = (const AURA_DPAU_HANDOFF_HEADER *)gHandoffStorage;
  WANT(Hdr->Magic == AURA_DPAU_HANDOFF_MAGIC && Hdr->PortMask == 0xFU && Hdr->SectionCount == 4U);
  for (UINT32 p = 0; p < 4U; p++) {
    UINT32 Len = 0;
    const char *Sec = FindSection(Hdr, AURA_DPAU_SEC_PMGR_PA, (UINT16)p, &Len);
    UINT64 Pa = 0;
    WANT(Sec != NULL && Len == sizeof(UINT64));
    memcpy(&Pa, Sec, sizeof(UINT64));
    WANT(Pa == (0x50001200ULL + (UINT64)p * 8ULL));
  }
  WANT(gLivePages == 16 && gCacheFlushed && gAmlAllocTrees == 0);
  return 0;
}

/* ---- Test 2b: PMGR resolution via power-gates (M3-M6 u16id layout) into 5-slot _CRS ---- */
static int TestPmgrGateFallbackInto5SlotCrs(void) {
  static const char CompatT8110[] = "dart,t8110";
  static UINT8 ChipProp[4], IrqProp[4], GateProp[4], PmgrDevs[48], PmgrGroups[12];
  ResetAll();
  PutLe32(ChipProp, 0x8142U);
  PutLe32(IrqProp, 894U);
  PutLe32(GateProp, 0x142U);
  memset(PmgrDevs, 0, sizeof(PmgrDevs));
  memset(PmgrGroups, 0, sizeof(PmgrGroups));
  PutLe32(PmgrGroups + 0, 0U);
  PutLe32(PmgrDevs + 16U, 0x1208U);
  PutLe16(PmgrDevs + 26U, 0x142U);

  AddProp(AddNode("/chosen"), "chip-id", ChipProp, 4U);
  dt_node_t *pmgr = AddNode("/arm-io/pmgr");
  AddReg(pmgr, 0x50000000ULL, 0x100000ULL);
  AddProp(pmgr, "devices", PmgrDevs, sizeof(PmgrDevs));
  AddProp(pmgr, "ps-groups", PmgrGroups, sizeof(PmgrGroups));

  AddNode("/arm-io/dcpext0");
  AddProp(AddNode("/arm-io/dart-dcpext0"), "compatible", CompatT8110, sizeof(CompatT8110));
  AddProp(AddNode("/arm-io/dart-dispext0"), "compatible", CompatT8110, sizeof(CompatT8110));
  dt_node_t *a0 = AddNode("/arm-io/admac-dispext0");
  AddReg(a0, 0x140000ULL, 0x24000ULL);
  AddProp(a0, "interrupts", IrqProp, 4U);
  dt_node_t *i0 = AddNode("/arm-io/dart-dispext0-isoc");
  AddReg(i0, 0x180000ULL, 0x20000ULL);
  AddProp(i0, "compatible", CompatT8110, sizeof(CompatT8110));
  dt_node_t *c0 = AddNode("/arm-io/admac-dispext0-ced-ssw");
  AddReg(c0, 0x2F4000ULL, 0x4000ULL);
  AddReg(c0, 0x1A0000ULL, 0x4000ULL);
  AddProp(AddNode("/arm-io/dp-audio1"), "power-gates", GateProp, 4U);

  WANT(AuraInstallDcpExtTables(&gAcpiProto) == EFI_SUCCESS);
  WANT(gInstalledCount == 2U && gInstalled[1].MmioCount == 6U);
  WANT(gInstalled[1].Mmio[5].Base == 0x50001208ULL && gInstalled[1].Mmio[5].Length == 4ULL);
  return 0;
}

/* ---- Test 3: GSIV bounds [32, 1020) strictly enforced (PhysIrq >= 1020 fails closed) ---- */
static int TestGsivBounds(void) {
  static const char CompatT8110[] = "dart,t8110";
  static UINT8 ChipProp[4], IrqProp[4];
  const struct { UINT32 Chip; UINT32 Phys; BOOLEAN WantOk; UINT32 WantGsiv; } Cases[] = {
    { 0x8142U, 0U,    FALSE, 0U    },
    { 0x8142U, 31U,   FALSE, 0U    },
    { 0x8142U, 32U,   TRUE,  32U   },
    { 0x8142U, 894U,  TRUE,  894U  },
    { 0x8142U, 1019U, TRUE,  1019U },
    { 0x8142U, 1020U, FALSE, 0U    },
    { 0x8142U, 1092U, FALSE, 0U    },
    { 0x8142U, 1164U, FALSE, 0U    },
    { 0x8142U, 1236U, FALSE, 0U    },
    { 0x8142U, 1308U, FALSE, 0U    },
    { 0x6050U, 1092U, TRUE,  1015U },
    { 0x6050U, 1164U, TRUE,  1016U },
    { 0x6050U, 1236U, TRUE,  1017U },
    { 0x6050U, 1308U, TRUE,  1018U },
    { 0x6050U, 1020U, FALSE, 0U    },
    { 0x6051U, 1308U, TRUE,  1018U },
    { 0x6051U, 1400U, FALSE, 0U    },
  };
  for (UINT32 k = 0; k < sizeof(Cases) / sizeof(Cases[0]); k++) {
    ResetAll();
    PutLe32(ChipProp, Cases[k].Chip);
    PutLe32(IrqProp, Cases[k].Phys);
    AddProp(AddNode("/chosen"), "chip-id", ChipProp, 4U);
    AddNode("/arm-io/dcpext0");
    AddProp(AddNode("/arm-io/dart-dcpext0"), "compatible", CompatT8110, sizeof(CompatT8110));
    AddProp(AddNode("/arm-io/dart-dispext0"), "compatible", CompatT8110, sizeof(CompatT8110));
    dt_node_t *a0 = AddNode("/arm-io/admac-dispext0");
    AddReg(a0, 0x140000ULL, 0x24000ULL);
    AddProp(a0, "interrupts", IrqProp, 4U);
    dt_node_t *i0 = AddNode("/arm-io/dart-dispext0-isoc");
    AddReg(i0, 0x180000ULL, 0x20000ULL);
    AddProp(i0, "compatible", CompatT8110, sizeof(CompatT8110));
    dt_node_t *c0 = AddNode("/arm-io/admac-dispext0-ced-ssw");
    AddReg(c0, 0x2F4000ULL, 0x4000ULL);
    AddReg(c0, 0x1A0000ULL, 0x4000ULL);
    AddPmgrDomain("DISPEXT0_ADMA", 0x700420ULL);

    WANT(AuraInstallDcpExtTables(&gAcpiProto) == EFI_SUCCESS);
    if (Cases[k].WantOk) {
      WANT(gInstalledCount == 2U && gInstalled[1].IrqCount == 1U && gInstalled[1].Irqs[0] == Cases[k].WantGsiv);
    } else {
      WANT(gInstalledCount == 1U && gLivePages == 0); /* DPE0 published, DPAU skipped cleanly */
    }
  }
  return 0;
}

/* ---- Test 4: Unified DPE0 (unindexed M2/M3, t6000 M1 Pro/Max, Gen3/t8152 & t8020 fail-closed) ---- */
static int TestDpe0UnificationAndFailClosed(void) {
  static const char T8110[]     = "dart,t8110";
  static const char T6000[]     = "dart,t6000";
  static const char T8020[]     = "dart,t8020";
  static const char Gen3[]      = "dart,gen3";
  static const char T8152[]     = "dart,t8152";
  static const char MixedGen3[] = "dart,gen3\0dart,t8110";
  static const char Mixed8020[] = "dart,t8020\0dart,t8110";
  static const char MultiOk[]   = "dart,custom\0dart,t8110";
  static UINT8 Irq0[4];
  PutLe32(Irq0, 894U);

  /* 4a. Unindexed /arm-io/dcpext (M2/M3 single-external-display, SIO-only) -> DPE0 mask=0x1, no DPAU */
  ResetAll();
  AddNode("/arm-io/dcpext");
  AddProp(AddNode("/arm-io/dart-dcpext"), "compatible", T8110, sizeof(T8110));
  AddProp(AddNode("/arm-io/dart-dispext"), "compatible", T8110, sizeof(T8110));
  WANT(AuraInstallDcpExtTables(&gAcpiProto) == EFI_SUCCESS);
  WANT(gInstalledCount == 1U && gInstalled[0].DsdMask == 0x1ULL && gLivePages == 0);

  /* 4b. M1 Pro/Max (dart,t6000, 3 slots): DPE0 mask=0x7; DPAU rejects dart,t6000 isoc-DART */
  ResetAll();
  const char *dcp[3]  = { "/arm-io/dcpext0", "/arm-io/dcpext1", "/arm-io/dcpext2" };
  const char *ddcp[3] = { "/arm-io/dart-dcpext0", "/arm-io/dart-dcpext1", "/arm-io/dart-dcpext2" };
  const char *ddsp[3] = { "/arm-io/dart-dispext0", "/arm-io/dart-dispext1", "/arm-io/dart-dispext2" };
  for (int s = 0; s < 3; s++) {
    AddNode(dcp[s]);
    AddProp(AddNode(ddcp[s]), "compatible", T6000, sizeof(T6000));
    AddProp(AddNode(ddsp[s]), "compatible", T6000, sizeof(T6000));
  }
  dt_node_t *a0 = AddNode("/arm-io/admac-dispext0");
  AddReg(a0, 0x140000ULL, 0x24000ULL); AddProp(a0, "interrupts", Irq0, 4U);
  dt_node_t *i0 = AddNode("/arm-io/dart-dispext0-isoc");
  AddReg(i0, 0x180000ULL, 0x20000ULL); AddProp(i0, "compatible", T6000, sizeof(T6000));
  dt_node_t *c0 = AddNode("/arm-io/admac-dispext0-ced-ssw");
  AddReg(c0, 0x2F4000ULL, 0x4000ULL); AddReg(c0, 0x1A0000ULL, 0x4000ULL);
  AddPmgrDomain("DISPEXT0_ADMA", 0x700420ULL);
  WANT(AuraInstallDcpExtTables(&gAcpiProto) == EFI_SUCCESS);
  WANT(gInstalledCount == 1U && gInstalled[0].DsdMask == 0x7ULL && gLivePages == 0);

  /* 4c. Multi-string compatible with valid dart,t8110 -> accepted */
  ResetAll();
  AddNode("/arm-io/dcpext0");
  AddProp(AddNode("/arm-io/dart-dcpext0"), "compatible", MultiOk, sizeof(MultiOk));
  AddProp(AddNode("/arm-io/dart-dispext0"), "compatible", T8110, sizeof(T8110));
  WANT(AuraInstallDcpExtTables(&gAcpiProto) == EFI_SUCCESS);
  WANT(gInstalledCount == 1U && gInstalled[0].DsdMask == 0x1ULL);

  /* 4d. Gen3 / T8152 / T8020 / mixed-with-Gen3 / mixed-with-T8020 / unterminated -> fail closed */
  const struct { const char *Compat; UINTN Len; } Rejects[] = {
    { Gen3,      sizeof(Gen3)      },
    { T8152,     sizeof(T8152)     },
    { T8020,     sizeof(T8020)     },
    { MixedGen3, sizeof(MixedGen3) },
    { Mixed8020, sizeof(Mixed8020) },
    { "dart,t8110", 10U            }, /* missing NUL terminator */
  };
  for (UINT32 r = 0; r < sizeof(Rejects) / sizeof(Rejects[0]); r++) {
    ResetAll();
    AddNode("/arm-io/dcpext0");
    AddProp(AddNode("/arm-io/dart-dcpext0"), "compatible", Rejects[r].Compat, Rejects[r].Len);
    AddProp(AddNode("/arm-io/dart-dispext0"), "compatible", T8110, sizeof(T8110));
    WANT(AuraInstallDcpExtTables(&gAcpiProto) == EFI_NOT_FOUND);
    WANT(gInstalledCount == 0U && gLivePages == 0);

    /* Same for unindexed /arm-io/dcpext */
    ResetAll();
    AddNode("/arm-io/dcpext");
    AddProp(AddNode("/arm-io/dart-dcpext"), "compatible", T8110, sizeof(T8110));
    AddProp(AddNode("/arm-io/dart-dispext"), "compatible", Rejects[r].Compat, Rejects[r].Len);
    WANT(AuraInstallDcpExtTables(&gAcpiProto) == EFI_NOT_FOUND);
    WANT(gInstalledCount == 0U && gLivePages == 0);
  }

  /* 4e. DPAU rejects dart,gen3 on dart-dispext0-isoc even if DPE0 succeeded */
  ResetAll();
  AddNode("/arm-io/dcpext0");
  AddProp(AddNode("/arm-io/dart-dcpext0"), "compatible", T8110, sizeof(T8110));
  AddProp(AddNode("/arm-io/dart-dispext0"), "compatible", T8110, sizeof(T8110));
  a0 = AddNode("/arm-io/admac-dispext0");
  AddReg(a0, 0x140000ULL, 0x24000ULL); AddProp(a0, "interrupts", Irq0, 4U);
  i0 = AddNode("/arm-io/dart-dispext0-isoc");
  AddReg(i0, 0x180000ULL, 0x20000ULL); AddProp(i0, "compatible", Gen3, sizeof(Gen3));
  c0 = AddNode("/arm-io/admac-dispext0-ced-ssw");
  AddReg(c0, 0x2F4000ULL, 0x4000ULL); AddReg(c0, 0x1A0000ULL, 0x4000ULL);
  AddPmgrDomain("DISPEXT0_ADMA", 0x700420ULL);
  WANT(AuraInstallDcpExtTables(&gAcpiProto) == EFI_SUCCESS);
  WANT(gInstalledCount == 1U && gLivePages == 0);
  return 0;
}

/* ---- Test 5: Error-path FreePages() rollback and incomplete-port isolation ---- */
static void PopulateSingleT8142Port(void) {
  static const char T8110[] = "dart,t8110";
  static UINT8 Irq0[4];
  PutLe32(Irq0, 894U);
  AddNode("/arm-io/dcpext0");
  AddProp(AddNode("/arm-io/dart-dcpext0"), "compatible", T8110, sizeof(T8110));
  AddProp(AddNode("/arm-io/dart-dispext0"), "compatible", T8110, sizeof(T8110));
  dt_node_t *a0 = AddNode("/arm-io/admac-dispext0");
  AddReg(a0, 0x140000ULL, 0x24000ULL); AddProp(a0, "interrupts", Irq0, 4U);
  dt_node_t *i0 = AddNode("/arm-io/dart-dispext0-isoc");
  AddReg(i0, 0x180000ULL, 0x20000ULL); AddProp(i0, "compatible", T8110, sizeof(T8110));
  dt_node_t *c0 = AddNode("/arm-io/admac-dispext0-ced-ssw");
  AddReg(c0, 0x2F4000ULL, 0x4000ULL); AddReg(c0, 0x1A0000ULL, 0x4000ULL);
  AddPmgrDomain("DISPEXT0_ADMA", 0x700420ULL);
}

static int TestErrorPathsAndFreePagesRollback(void) {
  /* NULL protocol guard */
  WANT(AuraInstallDcpExtTables(NULL) == EFI_INVALID_PARAMETER);

  /* DPE0 install failure: returns error, never allocates handoff page */
  ResetAll(); PopulateSingleT8142Port(); gFailInstallDpe0 = EFI_DEVICE_ERROR;
  WANT(AuraInstallDcpExtTables(&gAcpiProto) == EFI_DEVICE_ERROR);
  WANT(gInstalledCount == 0U && gLivePages == 0 && gFreeCalls == 0 && gAmlAllocTrees == 0);

  /* AllocatePages failure: returns EFI_OUT_OF_RESOURCES, DPE0 stays installed, 0 leaks */
  ResetAll(); PopulateSingleT8142Port(); gFailAllocPages = true;
  WANT(AuraInstallDcpExtTables(&gAcpiProto) == EFI_OUT_OF_RESOURCES);
  WANT(gInstalledCount == 1U && gLivePages == 0 && gFreeCalls == 0 && gAmlAllocTrees == 0);

  /* DPAU InstallAcpiTable failure: rolls back handoff page via gBS->FreePages() */
  ResetAll(); PopulateSingleT8142Port(); gFailInstallDpau = EFI_DEVICE_ERROR;
  WANT(AuraInstallDcpExtTables(&gAcpiProto) == EFI_DEVICE_ERROR);
  WANT(gInstalledCount == 1U && gLivePages == 0 && gFreeCalls == 1);
  WANT(gLastFreedAddr == (UINT64)(UINTN)gHandoffStorage && gLastFreedPages == 16U);
  WANT(gAmlAllocTrees == 0);

  /* Mid-way AML CodeGen failure inside InstallDpAudioSsdt: rolls back handoff page & tree */
  ResetAll(); PopulateSingleT8142Port(); gFailAmlAtCall = 15; /* inside DPAU _CRS/_DSD */
  WANT(EFI_ERROR(AuraInstallDcpExtTables(&gAcpiProto)));
  WANT(gInstalledCount == 1U && gLivePages == 0 && gFreeCalls == 1);
  WANT(gLastFreedAddr == (UINT64)(UINTN)gHandoffStorage && gLastFreedPages == 16U);
  WANT(gAmlAllocTrees == 0);

  /* Overflow / zero-base window guard on port 0 */
  ResetAll(); PopulateSingleT8142Port();
  dt_get("/arm-io/dart-dispext0-isoc")->Reg[0][0] = MAX_UINT64 - 0xFFFFULL;
  WANT(AuraInstallDcpExtTables(&gAcpiProto) == EFI_SUCCESS);
  WANT(gInstalledCount == 1U && gLivePages == 0);
  return 0;
}

int main(void) {
  if (TestT8142AndTunables() != 0) return 1;
  if (TestT605xPublishes4PortDpe0AndHandoffPmgrDpau(0x6050U, FALSE) != 0) return 1;
  if (TestT605xPublishes4PortDpe0AndHandoffPmgrDpau(0x6050U, TRUE) != 0) return 1;
  if (TestT605xPublishes4PortDpe0AndHandoffPmgrDpau(0x6051U, FALSE) != 0) return 1;
  if (TestPmgrGateFallbackInto5SlotCrs() != 0) return 1;
  if (TestGsivBounds() != 0) return 1;
  if (TestDpe0UnificationAndFailClosed() != 0) return 1;
  if (TestErrorPathsAndFreePagesRollback() != 0) return 1;
  puts("ok");
  return 0;
}
"""


class ExternalDisplayAudio(unittest.TestCase):
    def test_no_size_t_and_no_fixed_hardware_address(self):
        for path in (SOURCE_C, SOURCE_H):
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"\bsize_t\b", f"{path.name} must use UINTN, not size_t")
            self.assertIsNone(
                re.search(r"0x0*[0-9A-Fa-f]{9,}U?L?L?\b", text),
                f"{path.name} must not hardcode 36-bit+ hardware MMIO addresses",
            )

    def test_unified_dcpext_and_dpau_publisher_asan_ubsan(self):
        compiler = shutil.which("clang") or shutil.which("cc")
        self.assertIsNotNone(compiler, "no host C compiler found")
        with tempfile.TemporaryDirectory(prefix="mu-134-dcpext-") as tmp:
            tdp = Path(tmp)
            inc = tdp / "include"
            inc.mkdir()
            (tdp / "host_stub.h").write_text(HOST_STUB_H, encoding="utf-8")
            for hdr in (
                "Uefi.h",
                "Protocol/AcpiTable.h",
                "Library/AmlLib/AmlLib.h",
                "Library/AppleDTLib.h",
                "Library/BaseLib.h",
                "Library/BaseMemoryLib.h",
                "Library/CacheMaintenanceLib.h",
                "Library/DebugLib.h",
                "Library/MemoryAllocationLib.h",
                "Library/PcdLib.h",
                "Library/PrintLib.h",
                "Library/UefiBootServicesTableLib.h",
                "Drivers/AppleAnsPmgrDomain.h",
            ):
                p = inc / hdr
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('#include "host_stub.h"\n', encoding="utf-8")

            harness = tdp / "harness.c"
            harness.write_text(HOST_HARNESS_C, encoding="utf-8")
            exe = tdp / "dcpext_test"
            cmd = [
                compiler,
                "-std=c17",
                "-O1",
                "-g",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-fsanitize=address,undefined",
                "-fno-sanitize-recover=all",
                f"-I{inc}",
                f"-I{tdp}",
                f"-I{PUBLISHER_DIR}",
                str(SOURCE_C),
                str(harness),
                "-o",
                str(exe),
            ]
            comp = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(comp.returncode, 0, f"compile failed:\n{comp.stdout}\n{comp.stderr}")
            run = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual((run.returncode, run.stdout), (0, "ok\n"), run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
