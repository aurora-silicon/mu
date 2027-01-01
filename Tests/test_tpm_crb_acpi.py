# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
"""Host contract tests for the universal TPM 2.0 CRB ACPI publisher.

Failure modes pinned before modifying implementation code:
  T1  AuraTpmCrbPublisher.c/.h or IndustryStandard/AuraTpmCrbAcpi.h is
      missing, unwired in AcpiPlatformDxe.inf, or never invoked by
      AcpiPlatformEntryPoint.
  T2  AuraInstallTpmTables publishes anything without an exact 8-byte
      /chosen/aura,tpm-base, or with a zero, misaligned, in-DRAM or
      unverifiable (GCD query failed) base; it must stay fail-closed.
  T3  With a valid base the publisher emits the wrong TPM2 table (signature,
      length, revision, checksum, OEM/creator IDs, flags, StartMethod 7,
      AddressOfControlArea = base + 0x40) or installs it after the SSDT.
  T4  The MSFT0101 SSDT does not describe \\_SB.TPM0 with _HID "MSFT0101",
      _UID 0, _STA 0x0F and a non-cacheable read/write QWordMemory _CRS
      covering exactly the 4 KiB locality page, static type
      (TypeSpecificFlags 0x01, bit 5 clear, same as Glass).
  T5  Pool memory or the AML tree leaks, an AmlLib failure still installs a
      table, an InstallAcpiTable failure is swallowed, or the TPM2 table
      is left installed after the SSDT install fails.
  T6  The Mu mirror of the Glass drivers/AppleTpmCrb/AppleTpmCrbCore.h
      constants drifts from the pinned values or (when the Glass checkout is
      beside this tree) from the Glass header itself.
  T7  A static DSDT already declares MSFT0101 or a "TPM2" table, which would
      collide with the dynamic objects.
"""

from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
DXE = ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe"
ACPI_PLATFORM_C = DXE / "AcpiPlatform.c"
ACPI_PLATFORM_INF = DXE / "AcpiPlatformDxe.inf"
TPM_C = DXE / "AuraTpmCrbPublisher.c"
TPM_H = DXE / "AuraTpmCrbPublisher.h"
HELPER_H = DXE / "AuraAcpiPatchHelpers.h"
TPM_ACPI_H = (
    ROOT
    / "Silicon/Apple/AppleSiliconPkg/Include/IndustryStandard/AuraTpmCrbAcpi.h"
)
GLASS_CORE_H = ROOT.parent / "Glass/drivers/AppleTpmCrb/AppleTpmCrbCore.h"

PINNED_HEADER = {
    "NTASI_TPM_ADT_BASE_PROP": "aura,tpm-base",
    "NTASI_TPM_CTRL_REQ": 0x040,
    "NTASI_TPM_LOCALITY_SIZE": 0x1000,
    "NTASI_TPM_ACPI_HID": "MSFT0101",
    "NTASI_TPM2_ACPI_SIGNATURE": "TPM2",
    "NTASI_TPM2_ACPI_TABLE_LENGTH": 52,
    "NTASI_TPM2_ACPI_REVISION": 4,
    "NTASI_TPM2_ACPI_OEM_ID": "AURORA",
    "NTASI_TPM2_ACPI_OEM_TABLE_ID": "AURATPM0",
    "NTASI_TPM2_ACPI_OEM_REVISION": 1,
    "NTASI_TPM2_ACPI_CREATOR_ID": "AUR ",
    "NTASI_TPM2_ACPI_CREATOR_REVISION": 1,
    "NTASI_TPM2_ACPI_FLAGS_OFFSET": 36,
    "NTASI_TPM2_ACPI_CONTROL_AREA_OFFSET": 40,
    "NTASI_TPM2_ACPI_START_METHOD_OFFSET": 48,
    "NTASI_TPM2_ACPI_PLATFORM_CLASS_CLIENT": 0,
    "NTASI_TPM2_ACPI_START_METHOD_CRB": 7,
    "NTASI_TPM_CTRL_AREA_OFFSET": 0x40,
}


def _strip_c_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    return text.replace("\\\n", " ")


def _eval_header_int(raw: str, env: dict) -> int:
    expr = raw
    for _ in range(len(env) + 1):
        replaced = re.sub(
            r"\b(NTASI_[A-Z0-9_]+)\b",
            lambda m: str(env[m.group(1)]) if m.group(1) in env else m.group(1),
            expr,
        )
        if replaced == expr:
            break
        expr = replaced
    expr = re.sub(r"(?<=[0-9a-fA-F])[uUlL]+\b", "", expr)
    if not re.fullmatch(r"[0-9a-fA-FxX()|<>&~^+\-*/ \t]+", expr):
        raise ValueError(f"cannot evaluate header expression {raw!r} -> {expr!r}")
    return int(eval(expr, {"__builtins__": {}}, {}))


def _parse_header_defines(path: Path) -> dict:
    text = _strip_c_comments(path.read_text(encoding="utf-8"))
    raw_defs = {}
    for m in re.finditer(
        r"^[ \t]*#[ \t]*define[ \t]+(NTASI_[A-Z0-9_]+)[ \t]+(.+?)[ \t]*$",
        text,
        flags=re.M,
    ):
        raw_defs[m.group(1)] = m.group(2).strip()
    values = {}
    for _ in range(len(raw_defs) + 1):
        progress = False
        for name, raw in raw_defs.items():
            if name in values:
                continue
            if raw.startswith('"') and raw.endswith('"') and raw.count('"') == 2:
                values[name] = raw[1:-1]
                progress = True
                continue
            try:
                values[name] = _eval_header_int(raw, values)
                progress = True
            except ValueError:
                pass
        if not progress:
            break
    # Glass-only expressions that use C casts or helpers stay unevaluated;
    # the Mu header test compares the full dict against PINNED_HEADER.
    return values


TPM_HOST_HARNESS = r"""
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
#define VOID     void
#define EFIAPI
#define TRUE     true
#define FALSE    false
typedef uint8_t   UINT8;
typedef uint32_t  UINT32;
typedef uint64_t  UINT64;
typedef uintptr_t UINTN;
typedef intptr_t  INTN;
typedef char      CHAR8;
typedef bool      BOOLEAN;
typedef UINTN     EFI_STATUS;

#define ENCODE_ERROR(x)        ((EFI_STATUS)(((UINTN)1 << 63) | (x)))
#define EFI_SUCCESS            0
#define EFI_INVALID_PARAMETER  ENCODE_ERROR (2)
#define EFI_DEVICE_ERROR       ENCODE_ERROR (7)
#define EFI_OUT_OF_RESOURCES   ENCODE_ERROR (9)
#define EFI_NOT_FOUND          ENCODE_ERROR (14)
#define EFI_ERROR(s)           ((INTN)(s) < 0)
#define CopyMem(d, s, n)       memcpy ((d), (s), (n))
#define ZeroMem(d, n)          memset ((d), 0, (n))
#define DEBUG_INIT             0x00000001
#define DEBUG_WARN             0x00000002
#define DEBUG_INFO             0x00000040
#define DEBUG_ERROR            0x80000000
#define DEBUG(x)               do { } while (0)

#define CHECK(cond) do { \
    if (!(cond)) { \
      fprintf (stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
      return 1; \
    } \
  } while (0)

#pragma pack(1)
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
#pragma pack()

typedef struct EFI_ACPI_TABLE_PROTOCOL EFI_ACPI_TABLE_PROTOCOL;
struct EFI_ACPI_TABLE_PROTOCOL {
  EFI_STATUS (EFIAPI *InstallAcpiTable)(
    EFI_ACPI_TABLE_PROTOCOL *, VOID *, UINTN, UINTN *);
  EFI_STATUS (EFIAPI *UninstallAcpiTable)(
    EFI_ACPI_TABLE_PROTOCOL *, UINTN);
};

/* DxeServicesTableLib / AuraAcpiOverlapsSystemMemory stubs. */
#define EfiGcdMemoryTypeNonExistent  0
#define EfiGcdMemoryTypeSystemMemory 2
#define EfiGcdMemoryTypeMoreReliable 7
#define EfiGcdMemoryTypePersistent   10
typedef struct {
  UINT64 BaseAddress;
  UINT64 Length;
  UINT32 GcdMemoryType;
} EFI_GCD_MEMORY_SPACE_DESCRIPTOR;
typedef struct {
  EFI_STATUS (EFIAPI *GetMemorySpaceMap)(
    UINTN *, EFI_GCD_MEMORY_SPACE_DESCRIPTOR **);
} EFI_DXE_SERVICES;

/* AppleDTLib / pool stubs. */
typedef struct HOST_DT_NODE { int dummy; } dt_node_t;
static dt_node_t gChosenNode;
static bool gHasChosen = true;
static bool gHasBase = false;
static uint64_t gBaseVal = 0;
static size_t gBaseLen = 8;
static int gPropCalls = 0;
static int gGetPropCalls = 0;
static int gLiveAllocs = 0;
static EFI_GCD_MEMORY_SPACE_DESCRIPTOR gGcdEntry;
static int gGcdFail = 0;

dt_node_t *dt_get(const char *Name)
{
  if (gHasChosen && strcmp(Name, "/chosen") == 0) {
    return &gChosenNode;
  }
  return NULL;
}

void *dt_prop(dt_node_t *Node, const char *Key, size_t *Length)
{
  if (Node != &gChosenNode) {
    return NULL;
  }
  if (strcmp(Key, "aura,tpm-base") == 0) {
    gPropCalls++;
    if (!gHasBase) {
      return NULL;
    }
    *Length = gBaseLen;
    return &gBaseVal;
  }
  return NULL;
}

void *dt_get_prop(const char *Device, const char *Prop, size_t *Size)
{
  (void)Device; (void)Prop; (void)Size;
  gGetPropCalls++;
  return NULL;
}

VOID *AllocatePool(UINTN Size)
{
  void *p = calloc(1, Size ? Size : 1);
  if (p) gLiveAllocs++;
  return p;
}

VOID FreePool(VOID *Buffer)
{
  assert(Buffer != NULL);
  assert(gLiveAllocs > 0);
  gLiveAllocs--;
  free(Buffer);
}

UINT8 CalculateCheckSum8(CONST UINT8 *Buffer, UINTN Size)
{
  UINT8 sum = 0;
  for (UINTN i = 0; i < Size; i++) sum = (UINT8)(sum + Buffer[i]);
  return (UINT8)(0x100u - sum);
}

static EFI_STATUS EFIAPI MockGetMemorySpaceMap(
  UINTN *Count, EFI_GCD_MEMORY_SPACE_DESCRIPTOR **Map)
{
  if (gGcdFail) {
    return EFI_NOT_FOUND;
  }
  EFI_GCD_MEMORY_SPACE_DESCRIPTOR *p = AllocatePool(sizeof(*p));
  if (p == NULL) {
    return EFI_OUT_OF_RESOURCES;
  }
  *p = gGcdEntry;
  *Count = 1;
  *Map = p;
  return EFI_SUCCESS;
}

static EFI_DXE_SERVICES gDxServices = { MockGetMemorySpaceMap };
EFI_DXE_SERVICES *gDS = &gDxServices;

/* AmlLib stubs: record every call, serialize a fixed 36-byte SSDT stub. */
typedef struct AmlNode *AML_ROOT_NODE_HANDLE;
typedef struct AmlNode *AML_OBJECT_NODE_HANDLE;
#define AmlMemoryNonCacheable 0
#define AmlAddressRangeMemory 0

static struct {
  int blocks, scopes, devices, nameStrings, nameIntegers;
  int crsTemplates, qwords, serializes, deleteTrees;
  int consumer, posDecode, minFixed, maxFixed, rw, isTypeStatic, memType;
  UINT8 cacheability, srcIndex;
  UINT64 oemRev, intVal[2], granularity;
  UINT64 qMin, qMax, qTranslation, qLength;
  const char *src;
  char sig[8], oem[8], tid[12];
  char scopeName[16], devName[16], strName[8], strValue[16];
  char intName[2][8], crsName[8];
  AML_ROOT_NODE_HANDLE root, serializeRoot;
  AML_OBJECT_NODE_HANDLE scopeParent, scope, devParent, dev;
  AML_OBJECT_NODE_HANDLE strParent, intParent[2], crsParent, crs, qParent;
  int failSerialize;
  UINT8 serialized[36];
} gAml;

static EFI_STATUS AmlCodeGenDefinitionBlock(
  const CHAR8 *Sig, const CHAR8 *OemId, const CHAR8 *OemTableId,
  UINT64 OemRevision, AML_ROOT_NODE_HANDLE *Root)
{
  gAml.blocks++;
  snprintf(gAml.sig, sizeof(gAml.sig), "%s", Sig);
  snprintf(gAml.oem, sizeof(gAml.oem), "%s", OemId);
  snprintf(gAml.tid, sizeof(gAml.tid), "%s", OemTableId);
  gAml.oemRev = OemRevision;
  gAml.root = (AML_ROOT_NODE_HANDLE)(uintptr_t)0x1001;
  *Root = gAml.root;
  return EFI_SUCCESS;
}

static EFI_STATUS AmlCodeGenScope(
  const CHAR8 *ScopeName, AML_OBJECT_NODE_HANDLE Parent,
  AML_OBJECT_NODE_HANDLE *Out)
{
  gAml.scopes++;
  snprintf(gAml.scopeName, sizeof(gAml.scopeName), "%s", ScopeName);
  gAml.scopeParent = Parent;
  gAml.scope = (AML_OBJECT_NODE_HANDLE)(uintptr_t)0x2001;
  *Out = gAml.scope;
  return EFI_SUCCESS;
}

static EFI_STATUS AmlCodeGenDevice(
  const CHAR8 *DeviceName, AML_OBJECT_NODE_HANDLE Parent,
  AML_OBJECT_NODE_HANDLE *Out)
{
  gAml.devices++;
  snprintf(gAml.devName, sizeof(gAml.devName), "%s", DeviceName);
  gAml.devParent = Parent;
  gAml.dev = (AML_OBJECT_NODE_HANDLE)(uintptr_t)0x3001;
  *Out = gAml.dev;
  return EFI_SUCCESS;
}

static EFI_STATUS AmlCodeGenNameString(
  const CHAR8 *Name, const CHAR8 *Value, AML_OBJECT_NODE_HANDLE Parent,
  AML_OBJECT_NODE_HANDLE *Out)
{
  (void)Out;
  assert(gAml.nameStrings == 0);
  gAml.nameStrings++;
  snprintf(gAml.strName, sizeof(gAml.strName), "%s", Name);
  snprintf(gAml.strValue, sizeof(gAml.strValue), "%s", Value);
  gAml.strParent = Parent;
  return EFI_SUCCESS;
}

static EFI_STATUS AmlCodeGenNameInteger(
  const CHAR8 *Name, UINT64 Value, AML_OBJECT_NODE_HANDLE Parent,
  AML_OBJECT_NODE_HANDLE *Out)
{
  (void)Out;
  int i = gAml.nameIntegers++;
  assert(i < 2);
  snprintf(gAml.intName[i], sizeof(gAml.intName[i]), "%s", Name);
  gAml.intVal[i] = Value;
  gAml.intParent[i] = Parent;
  return EFI_SUCCESS;
}

static EFI_STATUS AmlCodeGenNameResourceTemplate(
  const CHAR8 *Name, AML_OBJECT_NODE_HANDLE Parent,
  AML_OBJECT_NODE_HANDLE *Out)
{
  gAml.crsTemplates++;
  snprintf(gAml.crsName, sizeof(gAml.crsName), "%s", Name);
  gAml.crsParent = Parent;
  gAml.crs = (AML_OBJECT_NODE_HANDLE)(uintptr_t)0x4001;
  *Out = gAml.crs;
  return EFI_SUCCESS;
}

static EFI_STATUS AmlCodeGenRdQWordMemory(
  BOOLEAN IsResourceConsumer, BOOLEAN IsPosDecode, BOOLEAN IsMinFixed,
  BOOLEAN IsMaxFixed, UINT8 Cacheable, BOOLEAN IsReadWrite,
  UINT64 AddressGranularity, UINT64 AddressMinimum, UINT64 AddressMaximum,
  UINT64 AddressTranslation, UINT64 RangeLength, UINT8 ResourceSourceIndex,
  CONST CHAR8 *ResourceSource, int MemoryRangeType, BOOLEAN IsTypeStatic,
  AML_OBJECT_NODE_HANDLE NameOpNode, AML_OBJECT_NODE_HANDLE *NewRdNode)
{
  (void)NewRdNode;
  gAml.qwords++;
  gAml.consumer = IsResourceConsumer;
  gAml.posDecode = IsPosDecode;
  gAml.minFixed = IsMinFixed;
  gAml.maxFixed = IsMaxFixed;
  gAml.cacheability = Cacheable;
  gAml.rw = IsReadWrite;
  gAml.granularity = AddressGranularity;
  gAml.qMin = AddressMinimum;
  gAml.qMax = AddressMaximum;
  gAml.qTranslation = AddressTranslation;
  gAml.qLength = RangeLength;
  gAml.srcIndex = ResourceSourceIndex;
  gAml.src = ResourceSource;
  gAml.memType = MemoryRangeType;
  gAml.isTypeStatic = IsTypeStatic;
  gAml.qParent = NameOpNode;
  return EFI_SUCCESS;
}

static EFI_STATUS AmlSerializeDefinitionBlock(
  AML_ROOT_NODE_HANDLE Root, EFI_ACPI_DESCRIPTION_HEADER **Buffer)
{
  gAml.serializes++;
  gAml.serializeRoot = Root;
  if (gAml.failSerialize) {
    return EFI_OUT_OF_RESOURCES;
  }
  UINT8 *p = AllocatePool(36);
  if (p == NULL) {
    return EFI_OUT_OF_RESOURCES;
  }
  memset(p, 0, 36);
  p[0] = 'S'; p[1] = 'S'; p[2] = 'D'; p[3] = 'T';
  p[4] = 36;
  p[8] = 2;
  memcpy(p + 10, "AURORA", 6);
  memcpy(p + 16, "AURATPM0", 8);
  memcpy(gAml.serialized, p, 36);
  *Buffer = (EFI_ACPI_DESCRIPTION_HEADER *)(void *)p;
  return EFI_SUCCESS;
}

static VOID AmlDeleteTree(AML_ROOT_NODE_HANDLE Root)
{
  (void)Root;
  gAml.deleteTrees++;
}

static UINT8 gInstalled[2][512];
static UINTN gInstalledSize[2];
static int gInstalledCount = 0;
static int gInstallAttempts = 0;
static int gFailInstallAt = 0;
static int gUninstallCalls = 0;
static UINTN gUninstalledKey[4];
static UINT8 gEverInstalled[512];
static UINTN gEverInstalledSize = 0;

static EFI_STATUS EFIAPI MockInstall(
  EFI_ACPI_TABLE_PROTOCOL *This, VOID *Buf, UINTN Size, UINTN *Handle)
{
  (void)This;
  assert(Buf != NULL);
  assert(Size > 0 && Size <= sizeof(gInstalled[0]));
  gInstallAttempts++;
  if (gFailInstallAt == gInstallAttempts) {
    return EFI_DEVICE_ERROR;
  }
  assert(gInstalledCount < 2);
  memcpy(gInstalled[gInstalledCount], Buf, Size);
  gInstalledSize[gInstalledCount] = Size;
  memcpy(gEverInstalled, Buf, Size);
  gEverInstalledSize = Size;
  if (Handle != NULL) {
    *Handle = (UINTN)(gInstalledCount + 1);
  }
  gInstalledCount++;
  return EFI_SUCCESS;
}

static EFI_STATUS EFIAPI MockUninstall(
  EFI_ACPI_TABLE_PROTOCOL *This, UINTN TableKey)
{
  (void)This;
  assert(TableKey >= 1 && TableKey <= (UINTN)gInstalledCount);
  assert(gUninstallCalls < 4);
  gUninstalledKey[gUninstallCalls++] = TableKey;
  {
    int idx = (int)TableKey - 1;
    int tail = gInstalledCount - idx - 1;
    if (tail > 0) {
      memmove(&gInstalled[idx], &gInstalled[idx + 1],
              (size_t)tail * sizeof(gInstalled[0]));
      memmove(&gInstalledSize[idx], &gInstalledSize[idx + 1],
              (size_t)tail * sizeof(gInstalledSize[0]));
    }
    gInstalledCount--;
  }
  return EFI_SUCCESS;
}

#include "tpm_unit.c"

static const UINT8 kGolden[52] = {
  0x54, 0x50, 0x4D, 0x32, 0x34, 0x00, 0x00, 0x00,
  0x04, 0xBE, 0x41, 0x55, 0x52, 0x4F, 0x52, 0x41,
  0x41, 0x55, 0x52, 0x41, 0x54, 0x50, 0x4D, 0x30,
  0x01, 0x00, 0x00, 0x00, 0x41, 0x55, 0x52, 0x20,
  0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
  0x40, 0x00, 0x80, 0x00, 0x02, 0x00, 0x00, 0x00,
  0x07, 0x00, 0x00, 0x00
};

static void reset_state(void)
{
  memset(&gAml, 0, sizeof(gAml));
  memset(gInstalled, 0, sizeof(gInstalled));
  memset(gInstalledSize, 0, sizeof(gInstalledSize));
  gInstalledCount = 0;
  gInstallAttempts = 0;
  gFailInstallAt = 0;
  gUninstallCalls = 0;
  gEverInstalledSize = 0;
  gHasChosen = true;
  gHasBase = false;
  gBaseVal = 0;
  gBaseLen = 8;
  gPropCalls = 0;
  gGetPropCalls = 0;
  gLiveAllocs = 0;
  gGcdFail = 0;
  /* DRAM far from the 0x200800000 locality base used by most cases. */
  gGcdEntry.BaseAddress = 0x10000000000ULL;
  gGcdEntry.Length = 0x200000000ULL;
  gGcdEntry.GcdMemoryType = EfiGcdMemoryTypeSystemMemory;
}

static int check_success_case(void)
{
  CHECK(gInstallAttempts == 2);
  CHECK(gInstalledCount == 2);
  CHECK(gInstalledSize[0] == sizeof(kGolden));
  CHECK(memcmp(gInstalled[0], kGolden, sizeof(kGolden)) == 0);
  CHECK(gInstalledSize[1] == 36);
  CHECK(memcmp(gInstalled[1], gAml.serialized, 36) == 0);

  CHECK(gAml.blocks == 1);
  CHECK(strcmp(gAml.sig, "SSDT") == 0);
  CHECK(strcmp(gAml.oem, "AURORA") == 0);
  CHECK(strcmp(gAml.tid, "AURATPM0") == 0);
  CHECK(gAml.oemRev == 1);

  CHECK(gAml.scopes == 1);
  CHECK(strcmp(gAml.scopeName, "\\_SB_") == 0);
  CHECK(gAml.scopeParent == (AML_OBJECT_NODE_HANDLE)gAml.root);
  CHECK(gAml.devices == 1);
  CHECK(strcmp(gAml.devName, "TPM0") == 0);
  CHECK(gAml.devParent == gAml.scope);

  CHECK(gAml.nameStrings == 1);
  CHECK(strcmp(gAml.strName, "_HID") == 0);
  CHECK(strcmp(gAml.strValue, "MSFT0101") == 0);
  CHECK(gAml.strParent == gAml.dev);
  CHECK(gAml.nameIntegers == 2);
  CHECK(strcmp(gAml.intName[0], "_UID") == 0);
  CHECK(gAml.intVal[0] == 0);
  CHECK(gAml.intParent[0] == gAml.dev);
  CHECK(strcmp(gAml.intName[1], "_STA") == 0);
  CHECK(gAml.intVal[1] == 0x0F);
  CHECK(gAml.intParent[1] == gAml.dev);

  CHECK(gAml.crsTemplates == 1);
  CHECK(strcmp(gAml.crsName, "_CRS") == 0);
  CHECK(gAml.crsParent == gAml.dev);

  CHECK(gAml.qwords == 1);
  CHECK(gAml.consumer == 1 && gAml.minFixed == 1 && gAml.maxFixed == 1);
  CHECK(gAml.posDecode == 1 && gAml.rw == 1);
  CHECK(gAml.isTypeStatic == 1);
  CHECK(gAml.cacheability == AmlMemoryNonCacheable);
  CHECK(gAml.memType == AmlAddressRangeMemory);
  CHECK(gAml.granularity == 0);
  CHECK(gAml.qMin == 0x200800000ULL);
  CHECK(gAml.qMax == 0x200800FFFULL);
  CHECK(gAml.qTranslation == 0);
  CHECK(gAml.qLength == 0x1000ULL);
  CHECK(gAml.srcIndex == 0);
  CHECK(gAml.src == NULL);
  CHECK(gAml.qParent == gAml.crs);

  CHECK(gAml.serializes == 1);
  CHECK(gAml.serializeRoot == gAml.root);
  CHECK(gAml.deleteTrees == 1);
  CHECK(gLiveAllocs == 0);
  CHECK(gGetPropCalls == 0);
  return 0;
}

static int run_cases(const char *out_path)
{
  EFI_ACPI_TABLE_PROTOCOL proto = { MockInstall, MockUninstall };
  EFI_STATUS st;

  /* 1. NULL protocol fails cleanly. */
  reset_state();
  CHECK(AuraInstallTpmTables(NULL) == EFI_INVALID_PARAMETER);
  CHECK(gInstallAttempts == 0 && gAml.blocks == 0 && gLiveAllocs == 0);

  /* 2. No /chosen: nothing published, no property looked up. */
  reset_state();
  gHasChosen = false;
  CHECK(AuraInstallTpmTables(&proto) == EFI_NOT_FOUND);
  CHECK(gPropCalls == 0 && gInstallAttempts == 0 && gAml.blocks == 0);
  CHECK(gLiveAllocs == 0);

  /* 3. /chosen without aura,tpm-base: the default no-TPM boot. */
  reset_state();
  CHECK(AuraInstallTpmTables(&proto) == EFI_NOT_FOUND);
  CHECK(gPropCalls == 1 && gGetPropCalls == 0);
  CHECK(gInstallAttempts == 0 && gAml.blocks == 0 && gLiveAllocs == 0);

  /* 4. Wrong property length (not 8 bytes). */
  reset_state();
  gHasBase = true;
  gBaseVal = 0x200800000ULL;
  gBaseLen = 4;
  CHECK(AuraInstallTpmTables(&proto) == EFI_NOT_FOUND);
  CHECK(gInstallAttempts == 0 && gAml.blocks == 0);

  /* 5. Zero base. */
  reset_state();
  gHasBase = true;
  gBaseVal = 0;
  CHECK(AuraInstallTpmTables(&proto) == EFI_INVALID_PARAMETER);
  CHECK(gInstallAttempts == 0 && gAml.blocks == 0);

  /* 6. Misaligned base (not a 4 KiB page). */
  reset_state();
  gHasBase = true;
  gBaseVal = 0x200800800ULL;
  CHECK(AuraInstallTpmTables(&proto) == EFI_INVALID_PARAMETER);
  CHECK(gInstallAttempts == 0 && gAml.blocks == 0);

  /* 7a. Base inside DRAM (first page). */
  reset_state();
  gHasBase = true;
  gBaseVal = 0x10000000000ULL;
  CHECK(AuraInstallTpmTables(&proto) == EFI_INVALID_PARAMETER);
  CHECK(gInstallAttempts == 0 && gAml.blocks == 0);

  /* 7b. Base intersects DRAM at its last page. */
  reset_state();
  gHasBase = true;
  gBaseVal = 0x101FFFFF000ULL;
  CHECK(AuraInstallTpmTables(&proto) == EFI_INVALID_PARAMETER);
  CHECK(gInstallAttempts == 0 && gAml.blocks == 0);

  /* 8. GCD query fails: cannot prove the base is outside RAM. */
  reset_state();
  gHasBase = true;
  gBaseVal = 0x200800000ULL;
  gGcdFail = 1;
  CHECK(AuraInstallTpmTables(&proto) == EFI_INVALID_PARAMETER);
  CHECK(gInstallAttempts == 0 && gAml.blocks == 0 && gLiveAllocs == 0);

  /* 9. Valid base, DRAM ending exactly at the base (no overlap). */
  reset_state();
  gHasBase = true;
  gBaseVal = 0x200800000ULL;
  gGcdEntry.BaseAddress = 0x200000000ULL;
  gGcdEntry.Length = 0x800000ULL;
  st = AuraInstallTpmTables(&proto);
  CHECK(st == EFI_SUCCESS);
  if (check_success_case() != 0) {
    return 1;
  }
  {
    FILE *f = fopen(out_path, "wb");
    CHECK(f != NULL);
    CHECK(fwrite(gInstalled[0], 1, gInstalledSize[0], f) == gInstalledSize[0]);
    CHECK(fclose(f) == 0);
  }

  /* 10. TPM2 install fails: SSDT is not attempted, nothing leaks. */
  reset_state();
  gHasBase = true;
  gBaseVal = 0x200800000ULL;
  gFailInstallAt = 1;
  CHECK(AuraInstallTpmTables(&proto) == EFI_DEVICE_ERROR);
  CHECK(gInstallAttempts == 1 && gInstalledCount == 0);
  CHECK(gAml.serializes == 1 && gAml.deleteTrees == 1 && gLiveAllocs == 0);

  /* 11. SSDT install fails after TPM2: error returned, TPM2 rolled back. */
  reset_state();
  gHasBase = true;
  gBaseVal = 0x200800000ULL;
  gFailInstallAt = 2;
  CHECK(AuraInstallTpmTables(&proto) == EFI_DEVICE_ERROR);
  CHECK(gInstallAttempts == 2 && gInstalledCount == 0);
  CHECK(gUninstallCalls == 1 && gUninstalledKey[0] == 1);
  CHECK(gEverInstalledSize == sizeof(kGolden));
  CHECK(memcmp(gEverInstalled, kGolden, sizeof(kGolden)) == 0);
  CHECK(gAml.deleteTrees == 1 && gLiveAllocs == 0);

  /* 12. AML serialize failure: neither object is installed. */
  reset_state();
  gHasBase = true;
  gBaseVal = 0x200800000ULL;
  gAml.failSerialize = 1;
  CHECK(AuraInstallTpmTables(&proto) == EFI_OUT_OF_RESOURCES);
  CHECK(gInstallAttempts == 0 && gAml.blocks == 1);
  CHECK(gAml.deleteTrees == 1 && gLiveAllocs == 0);

  printf("ok\n");
  return 0;
}

int main(int argc, char **argv)
{
  if (argc != 2) {
    fprintf(stderr, "usage: %s <tpm2.bin>\n", argv[0]);
    return 2;
  }
  return run_cases(argv[1]);
}
"""


def _inline_unit() -> str:
    acpi_h = TPM_ACPI_H.read_text(encoding="utf-8").splitlines()
    pub_h = [
        ln
        for ln in TPM_H.read_text(encoding="utf-8").splitlines()
        if not re.match(r"\s*#include\s+<", ln)
    ]
    helper_h = [
        ln
        for ln in HELPER_H.read_text(encoding="utf-8").splitlines()
        if not re.match(r"\s*#include\s+<", ln)
    ]
    out = []
    for ln in TPM_C.read_text(encoding="utf-8").splitlines():
        if re.match(r"\s*#include\s+<\s*IndustryStandard/AuraTpmCrbAcpi\.h\s*>", ln):
            out.extend(acpi_h)
            continue
        if re.match(r'\s*#include\s+"AuraTpmCrbPublisher\.h"', ln):
            out.extend(pub_h)
            continue
        if re.match(r'\s*#include\s+"AuraAcpiPatchHelpers\.h"', ln):
            out.extend(helper_h)
            continue
        if re.match(r"\s*#include\s+<", ln):
            continue
        out.append(ln)
    return "\n".join(out) + "\n"


class TestTpmCrbAcpi(unittest.TestCase):
    def test_publisher_wiring_and_inf(self) -> None:
        for path in (TPM_C, TPM_H, TPM_ACPI_H):
            self.assertTrue(path.is_file(), f"missing {path}")
        inf_text = ACPI_PLATFORM_INF.read_text(encoding="utf-8")
        self.assertIn("AuraTpmCrbPublisher.c", inf_text)
        self.assertIn("AuraTpmCrbPublisher.h", inf_text)
        src_text = ACPI_PLATFORM_C.read_text(encoding="utf-8")
        self.assertIn('#include "AuraTpmCrbPublisher.h"', src_text)
        self.assertIn("AuraInstallTpmTables (AcpiTable)", src_text)
        lps0_pos = src_text.index("AuraInstallLps0Table (AcpiTable)")
        tpm_pos = src_text.index("AuraInstallTpmTables (AcpiTable)")
        self.assertGreater(tpm_pos, lps0_pos)
        self.assertIn(
            "if (EFI_ERROR (TpmAcpiStatus) && (TpmAcpiStatus != EFI_NOT_FOUND))",
            src_text,
        )
        c_text = TPM_C.read_text(encoding="utf-8")
        self.assertIn("#include <IndustryStandard/AuraTpmCrbAcpi.h>", c_text)
        # Constants the publisher resolves to bytes or call arguments.
        # NTASI_TPM_CTRL_REQ is reached through NTASI_TPM_CTRL_AREA_OFFSET
        # and pinned by the header test.
        for name in (
            "NTASI_TPM2_ACPI_SIGNATURE",
            "NTASI_TPM2_ACPI_TABLE_LENGTH",
            "NTASI_TPM2_ACPI_REVISION",
            "NTASI_TPM2_ACPI_OEM_ID",
            "NTASI_TPM2_ACPI_OEM_TABLE_ID",
            "NTASI_TPM2_ACPI_OEM_REVISION",
            "NTASI_TPM2_ACPI_CREATOR_ID",
            "NTASI_TPM2_ACPI_CREATOR_REVISION",
            "NTASI_TPM2_ACPI_FLAGS_OFFSET",
            "NTASI_TPM2_ACPI_CONTROL_AREA_OFFSET",
            "NTASI_TPM2_ACPI_START_METHOD_OFFSET",
            "NTASI_TPM2_ACPI_PLATFORM_CLASS_CLIENT",
            "NTASI_TPM2_ACPI_START_METHOD_CRB",
            "NTASI_TPM_CTRL_AREA_OFFSET",
            "NTASI_TPM_LOCALITY_SIZE",
            "NTASI_TPM_ACPI_HID",
            "NTASI_TPM_ADT_BASE_PROP",
        ):
            self.assertIn(name, c_text, f"{name} unused by the publisher")

    def test_header_constants_pinned(self) -> None:
        defs = _parse_header_defines(TPM_ACPI_H)
        self.assertEqual(defs, PINNED_HEADER)
        self.assertEqual(len(defs["NTASI_TPM2_ACPI_OEM_ID"]), 6)
        self.assertEqual(len(defs["NTASI_TPM2_ACPI_OEM_TABLE_ID"]), 8)
        self.assertEqual(len(defs["NTASI_TPM2_ACPI_CREATOR_ID"]), 4)
        self.assertEqual(len(defs["NTASI_TPM2_ACPI_SIGNATURE"]), 4)

    def test_header_parity_with_glass_core(self) -> None:
        if not GLASS_CORE_H.is_file():
            self.skipTest(f"Glass checkout not found at {GLASS_CORE_H}")
        mu_defs = _parse_header_defines(TPM_ACPI_H)
        glass_defs = _parse_header_defines(GLASS_CORE_H)
        for name, value in mu_defs.items():
            if name == "NTASI_TPM_ADT_BASE_PROP":
                # Mu-only handoff property: the EL2 device publishes it,
                # so Glass has no reason to name it.
                continue
            self.assertIn(name, glass_defs, f"{name} absent from Glass header")
            self.assertEqual(
                value,
                glass_defs[name],
                f"{name} differs: Mu {value!r} vs Glass {glass_defs[name]!r}",
            )

    def test_no_static_msft0101_or_tpm2(self) -> None:
        asl_files = []
        for base in (ROOT / "Platform", ROOT / "Silicon/Apple"):
            if base.is_dir():
                asl_files.extend(sorted(base.glob("*/AcpiTables/*.asl")))
        self.assertGreater(len(asl_files), 0, "no static ASL tables found")
        for path in asl_files:
            text = path.read_text(encoding="utf-8", errors="replace")
            self.assertNotIn("MSFT0101", text, f"{path} already declares MSFT0101")
            self.assertNotIn('"TPM2"', text, f'{path} already declares a "TPM2" table')

    def test_host_publisher_contract(self) -> None:
        clang = shutil.which("clang")
        if clang is None:
            self.skipTest("clang is not installed")
        with tempfile.TemporaryDirectory(prefix="aura-tpm-test-") as tmp:
            td = Path(tmp)
            (td / "tpm_unit.c").write_text(_inline_unit(), encoding="utf-8")
            harness = td / "harness.c"
            harness.write_text(TPM_HOST_HARNESS, encoding="utf-8")
            exe = td / "tpm_test"
            comp = subprocess.run(
                [
                    clang,
                    "-std=c17",
                    "-O1",
                    "-g",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-fsanitize=address,undefined",
                    "-fno-omit-frame-pointer",
                    "-I",
                    str(td),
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

            table_path = td / "TPM2.bin"
            run = subprocess.run(
                [str(exe), str(table_path)], text=True, capture_output=True
            )
            self.assertEqual(
                run.returncode,
                0,
                f"host run failed:\n{run.stdout}\n{run.stderr}",
            )

            data = table_path.read_bytes()
            self.assertEqual(len(data), 52)
            sig, length, rev, cksum, oem_id, oem_tid = struct.unpack_from(
                "<4sIBB6s8s", data, 0
            )
            self.assertEqual(sig, b"TPM2")
            self.assertEqual(length, 52)
            self.assertEqual(rev, 4)
            self.assertEqual(sum(data) & 0xFF, 0)
            self.assertEqual(cksum, 0xBE)
            self.assertEqual(oem_id, b"AURORA")
            self.assertEqual(oem_tid, b"AURATPM0")
            oem_rev, creator_id, creator_rev, flags, ctrl_area, start = (
                struct.unpack_from("<I4sIIQI", data, 24)
            )
            self.assertEqual(oem_rev, 1)
            self.assertEqual(creator_id, b"AUR ")
            self.assertEqual(creator_rev, 1)
            self.assertEqual(flags, 0)
            self.assertEqual(ctrl_area, 0x200800040)
            self.assertEqual(start, 7)


if __name__ == "__main__":
    unittest.main()
