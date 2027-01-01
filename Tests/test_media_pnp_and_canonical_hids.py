# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
"""Host contract tests for dynamic AVD/AVE media PnP SSDTs and canonical ISP/ANE HIDs.

Failure modes pinned before modifying implementation code:
  M1  AuraMediaPublisher.{h,c} is missing, unwired in AcpiPlatformDxe.inf, or
      not called via AuraInstallMediaTables (AcpiTable) in AcpiPlatform.c
      immediately after AuraInstallMesaTable (AcpiTable) with non-fatal
      handling that ignores EFI_NOT_FOUND.
  M2  AuraInstallMediaTables crashes on NULL AcpiTable instead of returning
      EFI_INVALID_PARAMETER, or fails to return EFI_NOT_FOUND when none of
      /arm-io/avd, /arm-io/avd0, /arm-io/ave, /arm-io/ave0 exist in the ADT.
  M3  Live ADT gating publishes AURAAVD0/AURAAVE0 on the wrong node, fails to
      accept both /arm-io/avd and /arm-io/avd0 (or /arm-io/ave and
      /arm-io/ave0), or emits duplicate tables when both aliases exist.
  M4  Partial installation or allocation failure on AURAAVD0 aborts before
      attempting AURAAVE0, masks an error status as EFI_SUCCESS, or leaks/
      double-frees pool memory.
  M5  Embedded AURAAVD0/AURAAVE0 AML templates carry a bad ACPI header or
      checksum, fail iasl -d disassembly or clean round-trip recompilation,
      omit Device (AVD0)/(AVE0), _HID, _UID Zero, _CCA One, or _STA 0x0F, or
      unexpectedly declare _CRS / Interrupt / memory resource descriptors.
  M6  Any Platform/*/AcpiTables/ISP.asl (including #include wrappers such as
      MacBookProLate2025Pkg) fails iasl compilation (with -vw 6035 for
      canonical mnemonic HIDs) or emits warnings, fails to declare
      _HID "AURAISP0", omits its board legacy HID or "NTAS0090" from
      Name (_CID, Package (...) { "<legacy-hid>", "NTAS0090" }), alters
      J804's J804ISP0 OEM table ID used by J8MEDCAP gating, or
      AppleSiliconPkg.dsc.inc omits *_*_*_ASL_FLAGS = -vw 6035.
  M7  Any Platform/*/AcpiTables/ANE.asl (including #include wrappers such as
      MacBookProLate2025Pkg) fails iasl compilation or emits warnings, fails to
      declare _HID "AURAANE0", or omits Name (_CID, "<legacy-hid>").
  M8  Docs/j804-windows-profile.md drifts from the canonical AURAISP0/AURAANE0
      HIDs or omits AuraMediaPublisher.c (AURAAVD0/AURAAVE0).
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
MEDIA_C = DXE / "AuraMediaPublisher.c"
MEDIA_H = DXE / "AuraMediaPublisher.h"
APPLE_SILICON_DSC_INC = ROOT / "Silicon/Apple/AppleSiliconPkg/AppleSiliconPkg.dsc.inc"
J804_DOC = ROOT / "Docs/j804-windows-profile.md"

EXPECTED_ISP_LEGACY_HIDS = {
    "J514sBoardPkg": "AURA6037",
    "J516cBoardPkg": "AURA6037",
    "J616cBoardPkg": "AURA8190",
    "J616sBoardPkg": "AURA8190",
    "J713BoardPkg": "AURA8190",
    "J714sBoardPkg": "AURA8190",
    "J804BoardPkg": "AURA8190",
    "J813BoardPkg": "AURA8190",
    "J815BoardPkg": "AURA8190",
    "MacBookProLate2025Pkg": "AURA8190",
}

EXPECTED_ANE_LEGACY_HIDS = {
    "J514sBoardPkg": "AURA6035",
    "J516cBoardPkg": "AURA6035",
    "J616cBoardPkg": "AURA8145",
    "J616sBoardPkg": "AURA8145",
    "J713BoardPkg": "AURA8145",
    "J714sBoardPkg": "AURA8145",
    "J773gBoardPkg": "AURA8145",
    "J804BoardPkg": "AURA815A",
    "J813BoardPkg": "AURA8145",
    "J815BoardPkg": "AURA8145",
    "MacBookProLate2025Pkg": "AURA8145",
}

MEDIA_HOST_HARNESS = r"""
#include <assert.h>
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
#define TRUE     true
#define FALSE    false
typedef uint8_t   UINT8;
typedef uint16_t  UINT16;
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
#define ARRAY_SIZE(a)          (sizeof (a) / sizeof ((a)[0]))
#define DEBUG_INIT             0x00000001
#define DEBUG_WARN             0x00000002
#define DEBUG_INFO             0x00000040
#define DEBUG_ERROR            0x80000000
#define DEBUG(x)               do { } while (0)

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
  EFI_STATUS (EFIAPI *InstallAcpiTable)(EFI_ACPI_TABLE_PROTOCOL *, VOID *, UINTN, UINTN *);
};

typedef struct HOST_DT_NODE {
  const char *status;
} dt_node_t;
static dt_node_t gAvdNode;
static dt_node_t gAvd0Node;
static dt_node_t gAvd1Node;
static dt_node_t gAveNode;
static dt_node_t gAve0Node;
static dt_node_t gAve1Node;
static dt_node_t gJpegNode;
static dt_node_t gJpeg0Node;
static dt_node_t gJpeg1Node;
static dt_node_t gProresNode;
static dt_node_t gProres0Node;
static dt_node_t gProres1Node;
static dt_node_t gAprNode;
static dt_node_t gApr0Node;
static dt_node_t gApr1Node;
static dt_node_t gScalerNode;
static dt_node_t gScaler0Node;
static dt_node_t gScaler1Node;

static bool gHasAvd     = false;
static bool gHasAvd0    = false;
static bool gHasAvd1    = false;
static bool gHasAve     = false;
static bool gHasAve0    = false;
static bool gHasAve1    = false;
static bool gHasJpeg    = false;
static bool gHasJpeg0   = false;
static bool gHasJpeg1   = false;
static bool gHasProres  = false;
static bool gHasProres0 = false;
static bool gHasProres1 = false;
static bool gHasApr     = false;
static bool gHasApr0    = false;
static bool gHasApr1    = false;
static bool gHasScaler  = false;
static bool gHasScaler0 = false;
static bool gHasScaler1 = false;

static int gLiveAllocs = 0;
static int gFailAllocAtCall = -1;
static int gAllocCallCount = 0;

dt_node_t *dt_get(const char *Name)
{
  if (gHasAvd     && strcmp(Name, "/arm-io/avd")     == 0) return &gAvdNode;
  if (gHasAvd0    && strcmp(Name, "/arm-io/avd0")    == 0) return &gAvd0Node;
  if (gHasAvd1    && strcmp(Name, "/arm-io/avd1")    == 0) return &gAvd1Node;
  if (gHasAve     && strcmp(Name, "/arm-io/ave")     == 0) return &gAveNode;
  if (gHasAve0    && strcmp(Name, "/arm-io/ave0")    == 0) return &gAve0Node;
  if (gHasAve1    && strcmp(Name, "/arm-io/ave1")    == 0) return &gAve1Node;
  if (gHasJpeg    && strcmp(Name, "/arm-io/jpeg")    == 0) return &gJpegNode;
  if (gHasJpeg0   && strcmp(Name, "/arm-io/jpeg0")   == 0) return &gJpeg0Node;
  if (gHasJpeg1   && strcmp(Name, "/arm-io/jpeg1")   == 0) return &gJpeg1Node;
  if (gHasProres  && strcmp(Name, "/arm-io/prores")  == 0) return &gProresNode;
  if (gHasProres0 && strcmp(Name, "/arm-io/prores0") == 0) return &gProres0Node;
  if (gHasProres1 && strcmp(Name, "/arm-io/prores1") == 0) return &gProres1Node;
  if (gHasApr     && strcmp(Name, "/arm-io/apr")     == 0) return &gAprNode;
  if (gHasApr0    && strcmp(Name, "/arm-io/apr0")    == 0) return &gApr0Node;
  if (gHasApr1    && strcmp(Name, "/arm-io/apr1")    == 0) return &gApr1Node;
  if (gHasScaler  && strcmp(Name, "/arm-io/scaler")  == 0) return &gScalerNode;
  if (gHasScaler0 && strcmp(Name, "/arm-io/scaler0") == 0) return &gScaler0Node;
  if (gHasScaler1 && strcmp(Name, "/arm-io/scaler1") == 0) return &gScaler1Node;
  return NULL;
}

void *dt_prop(dt_node_t *Node, const char *Key, UINTN *Len)
{
  if ((Node != NULL) && (strcmp(Key, "status") == 0) && (Node->status != NULL)) {
    if (Len != NULL) *Len = strlen(Node->status) + 1;
    return (void *)Node->status;
  }
  return NULL;
}

VOID *AllocateCopyPool(UINTN Size, CONST VOID *Buffer)
{
  gAllocCallCount++;
  if (gFailAllocAtCall == gAllocCallCount) {
    return NULL;
  }
  void *p = malloc(Size ? Size : 1);
  if (p) {
    gLiveAllocs++;
    if (Buffer && Size) memcpy(p, Buffer, Size);
  }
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

#define MAX_INSTALLED 8
static uint8_t gInstalledBuf[MAX_INSTALLED][4096];
static size_t  gInstalledLen[MAX_INSTALLED];
static int     gInstallCount = 0;
static int     gInstallAttempts = 0;
static int     gFailInstallAtCall = -1;
static EFI_STATUS gFailInstallStatus = EFI_DEVICE_ERROR;

static EFI_STATUS EFIAPI MockInstall(
  EFI_ACPI_TABLE_PROTOCOL *This, VOID *Buf, UINTN Size, UINTN *Handle)
{
  (void)This;
  assert(Buf != NULL);
  assert(Size > 0 && Size <= sizeof(gInstalledBuf[0]));
  gInstallAttempts++;
  if (gFailInstallAtCall == gInstallAttempts || gFailInstallAtCall == 0) {
    return gFailInstallStatus;
  }
  assert(gInstallCount < MAX_INSTALLED);
  memcpy(gInstalledBuf[gInstallCount], Buf, Size);
  gInstalledLen[gInstallCount] = Size;
  gInstallCount++;
  if (Handle) *Handle = (UINTN)gInstallCount;
  return EFI_SUCCESS;
}

#include "media_unit.c"

static void reset_state(bool avd, bool avd0, bool ave, bool ave0)
{
  gHasAvd = avd;
  gHasAvd0 = avd0;
  gHasAvd1 = false;
  gHasAve = ave;
  gHasAve0 = ave0;
  gHasAve1 = false;
  gHasJpeg = gHasJpeg0 = gHasJpeg1 = false;
  gHasProres = gHasProres0 = gHasProres1 = gHasApr = gHasApr0 = gHasApr1 = false;
  gHasScaler = gHasScaler0 = gHasScaler1 = false;
  gAvdNode.status = gAvd0Node.status = gAvd1Node.status = NULL;
  gAveNode.status = gAve0Node.status = gAve1Node.status = NULL;
  gJpegNode.status = gJpeg0Node.status = gJpeg1Node.status = NULL;
  gProresNode.status = gProres0Node.status = gProres1Node.status = NULL;
  gAprNode.status = gApr0Node.status = gApr1Node.status = NULL;
  gScalerNode.status = gScaler0Node.status = gScaler1Node.status = NULL;
  gInstallCount = 0;
  gInstallAttempts = 0;
  gFailInstallAtCall = -1;
  gFailInstallStatus = EFI_DEVICE_ERROR;
  gFailAllocAtCall = -1;
  gAllocCallCount = 0;
  memset(gInstalledLen, 0, sizeof(gInstalledLen));
}

static bool has_oem_table_id(int idx, const char id[8])
{
  assert(idx < gInstallCount);
  assert(gInstalledLen[idx] >= 36);
  return memcmp(gInstalledBuf[idx] + 16, id, 8) == 0;
}

int main(int argc, char **argv)
{
  EFI_ACPI_TABLE_PROTOCOL proto = { MockInstall };
  assert(argc == 6);

  /* M2: NULL AcpiTable -> EFI_INVALID_PARAMETER */
  reset_state(true, false, true, false);
  assert(AuraInstallMediaTables(NULL) == EFI_INVALID_PARAMETER);
  assert(gInstallCount == 0 && gInstallAttempts == 0 && gLiveAllocs == 0);

  /* M2: Neither AVD nor AVE node present -> EFI_NOT_FOUND */
  reset_state(false, false, false, false);
  assert(AuraInstallMediaTables(&proto) == EFI_NOT_FOUND);
  assert(gInstallCount == 0 && gInstallAttempts == 0 && gLiveAllocs == 0);

  /* M3: /arm-io/avd only -> AURAAVD0 only */
  reset_state(true, false, false, false);
  assert(AuraInstallMediaTables(&proto) == EFI_SUCCESS);
  assert(gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAAVD0"));

  /* M3: /arm-io/avd0 only -> AURAAVD0 only */
  reset_state(false, true, false, false);
  assert(AuraInstallMediaTables(&proto) == EFI_SUCCESS);
  assert(gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAAVD0"));

  /* M3: Both /arm-io/avd and /arm-io/avd0 -> single AURAAVD0 (no duplicate) */
  reset_state(true, true, false, false);
  assert(AuraInstallMediaTables(&proto) == EFI_SUCCESS);
  assert(gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAAVD0"));

  /* M3: /arm-io/ave only -> AURAAVE0 only */
  reset_state(false, false, true, false);
  assert(AuraInstallMediaTables(&proto) == EFI_SUCCESS);
  assert(gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAAVE0"));

  /* M3: /arm-io/ave0 only -> AURAAVE0 only */
  reset_state(false, false, false, true);
  assert(AuraInstallMediaTables(&proto) == EFI_SUCCESS);
  assert(gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAAVE0"));

  /* M3: Both /arm-io/ave and /arm-io/ave0 -> single AURAAVE0 (no duplicate) */
  reset_state(false, false, true, true);
  assert(AuraInstallMediaTables(&proto) == EFI_SUCCESS);
  assert(gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAAVE0"));

  /* M4: First InstallAcpiTable fails -> still attempts second, frees both, returns error */
  reset_state(true, false, true, false);
  gFailInstallAtCall = 1;
  gFailInstallStatus = EFI_DEVICE_ERROR;
  assert(AuraInstallMediaTables(&proto) == EFI_DEVICE_ERROR);
  assert(gInstallAttempts == 2 && gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAAVE0"));

  /* M4: Second InstallAcpiTable fails -> first installed, frees both, returns error */
  reset_state(true, false, true, false);
  gFailInstallAtCall = 2;
  gFailInstallStatus = EFI_DEVICE_ERROR;
  assert(AuraInstallMediaTables(&proto) == EFI_DEVICE_ERROR);
  assert(gInstallAttempts == 2 && gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAAVD0"));

  /* M4: Both InstallAcpiTable fail -> attempts both, frees both, returns error */
  reset_state(true, false, true, false);
  gFailInstallAtCall = 0;
  gFailInstallStatus = EFI_DEVICE_ERROR;
  assert(AuraInstallMediaTables(&proto) == EFI_DEVICE_ERROR);
  assert(gInstallAttempts == 2 && gInstallCount == 0 && gLiveAllocs == 0);

  /* M4: First AllocateCopyPool fails (OOM) -> still attempts second, returns OOM */
  reset_state(true, false, true, false);
  gFailAllocAtCall = 1;
  assert(AuraInstallMediaTables(&proto) == EFI_OUT_OF_RESOURCES);
  assert(gInstallAttempts == 1 && gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAAVE0"));

  /* M3 (Wave 2): JPEG (/arm-io/jpeg, jpeg0+jpeg1 dedup, status disabled) */
  reset_state(false, false, false, false);
  gHasJpeg0 = true; gHasJpeg1 = true;
  assert(AuraInstallMediaTables(&proto) == EFI_SUCCESS);
  assert(gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAJPG0"));

  reset_state(false, false, false, false);
  gHasJpeg0 = true; gJpeg0Node.status = "disabled";
  gHasJpeg1 = true; gJpeg1Node.status = "okay";
  assert(AuraInstallMediaTables(&proto) == EFI_SUCCESS);
  assert(gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAJPG0"));

  reset_state(false, false, false, false);
  gHasJpeg0 = true; gJpeg0Node.status = "disabled";
  assert(AuraInstallMediaTables(&proto) == EFI_NOT_FOUND);
  assert(gInstallCount == 0 && gLiveAllocs == 0);

  /* M3 (Wave 2): ProRes (/arm-io/prores* and Apple ADT /arm-io/apr* dedup) */
  reset_state(false, false, false, false);
  gHasProres = true; gHasApr = true;
  assert(AuraInstallMediaTables(&proto) == EFI_SUCCESS);
  assert(gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAPRS0"));

  reset_state(false, false, false, false);
  gHasApr = true; gAprNode.status = "ok";
  assert(AuraInstallMediaTables(&proto) == EFI_SUCCESS);
  assert(gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAPRS0"));

  reset_state(false, false, false, false);
  gHasProres0 = true; gProres0Node.status = "disabled";
  assert(AuraInstallMediaTables(&proto) == EFI_NOT_FOUND);
  assert(gInstallCount == 0 && gLiveAllocs == 0);

  /* M3 (Wave 2): Scaler (/arm-io/scaler, scaler0+scaler1 dedup, status disabled) */
  reset_state(false, false, false, false);
  gHasScaler0 = true; gHasScaler1 = true;
  assert(AuraInstallMediaTables(&proto) == EFI_SUCCESS);
  assert(gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURASCL0"));

  reset_state(false, false, false, false);
  gHasScaler0 = true; gScaler0Node.status = "disabled";
  assert(AuraInstallMediaTables(&proto) == EFI_NOT_FOUND);
  assert(gInstallCount == 0 && gLiveAllocs == 0);

  /* M3: Binned Max SoC (T6031/T6041/T6050): engine 0 disabled, engine 1 okay */
  reset_state(false, true, false, false);
  gAvd0Node.status = "disabled";
  gHasAvd1 = true; gAvd1Node.status = "okay";
  assert(AuraInstallMediaTables(&proto) == EFI_SUCCESS);
  assert(gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAAVD0"));

  reset_state(false, true, false, false);
  gHasAvd1 = true;
  assert(AuraInstallMediaTables(&proto) == EFI_SUCCESS);
  assert(gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAAVD0"));

  reset_state(false, false, false, true);
  gAve0Node.status = "disabled";
  gHasAve1 = true; gAve1Node.status = "okay";
  assert(AuraInstallMediaTables(&proto) == EFI_SUCCESS);
  assert(gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAAVE0"));

  reset_state(false, false, false, true);
  gHasAve1 = true;
  assert(AuraInstallMediaTables(&proto) == EFI_SUCCESS);
  assert(gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAAVE0"));

  reset_state(false, false, false, false);
  gHasApr0 = true; gApr0Node.status = "disabled";
  gHasApr1 = true; gApr1Node.status = "okay";
  assert(AuraInstallMediaTables(&proto) == EFI_SUCCESS);
  assert(gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAPRS0"));

  reset_state(false, false, false, false);
  gHasProres0 = true; gProres0Node.status = "disabled";
  gHasProres1 = true; gProres1Node.status = "okay";
  assert(AuraInstallMediaTables(&proto) == EFI_SUCCESS);
  assert(gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAPRS0"));

  reset_state(false, false, false, false);
  gHasApr0 = true; gHasApr1 = true;
  assert(AuraInstallMediaTables(&proto) == EFI_SUCCESS);
  assert(gInstallCount == 1 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAPRS0"));

  /* M3 + M5: All five media engines present -> emits all 5 tables cleanly */
  reset_state(false, true, false, true);
  gHasJpeg0 = true;
  gHasApr = true;
  gHasScaler0 = true;
  assert(AuraInstallMediaTables(&proto) == EFI_SUCCESS);
  assert(gInstallCount == 5 && gLiveAllocs == 0);
  assert(has_oem_table_id(0, "AURAAVD0"));
  assert(has_oem_table_id(1, "AURAAVE0"));
  assert(has_oem_table_id(2, "AURAJPG0"));
  assert(has_oem_table_id(3, "AURAPRS0"));
  assert(has_oem_table_id(4, "AURASCL0"));

  for (int i = 0; i < 5; i++) {
    FILE *fp = fopen(argv[1 + i], "wb");
    assert(fp != NULL);
    assert(fwrite(gInstalledBuf[i], 1, gInstalledLen[i], fp) == gInstalledLen[i]);
    fclose(fp);
  }

  return 0;
}
"""


def find_iasl() -> str | None:
    for candidate in ("/opt/homebrew/bin/iasl", shutil.which("iasl")):
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def compile_and_disassemble_board_asl(iasl: str, src: Path, workdir: Path) -> tuple[bytes, str]:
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


class TestMediaPnpAndCanonicalHids(unittest.TestCase):
    def test_m1_media_publisher_wiring_and_inf(self) -> None:
        self.assertTrue(MEDIA_C.is_file(), f"missing {MEDIA_C}")
        self.assertTrue(MEDIA_H.is_file(), f"missing {MEDIA_H}")
        inf_text = ACPI_PLATFORM_INF.read_text(encoding="utf-8")
        self.assertIn("AuraMediaPublisher.c", inf_text)
        self.assertIn("AuraMediaPublisher.h", inf_text)
        src_text = ACPI_PLATFORM_C.read_text(encoding="utf-8")
        self.assertIn('#include "AuraMediaPublisher.h"', src_text)
        mesa_idx = src_text.index("AuraInstallMesaTable (AcpiTable)")
        media_idx = src_text.index("AuraInstallMediaTables (AcpiTable)")
        self.assertGreater(
            media_idx,
            mesa_idx,
            "AuraInstallMediaTables must be called right after AuraInstallMesaTable",
        )
        between = src_text[mesa_idx:media_idx]
        self.assertNotIn("NtasiDumpReservedMemoryMap", between)
        after = src_text[media_idx : media_idx + 300]
        self.assertIn("EFI_NOT_FOUND", after)
        self.assertNotIn("return ", after.split("NtasiDumpReservedMemoryMap")[0])

    def test_m2_to_m5_media_host_gating_and_iasl_roundtrip(self) -> None:
        iasl = find_iasl()
        if iasl is None:
            self.skipTest("iasl is not installed")
        self.assertTrue(MEDIA_C.is_file(), f"missing {MEDIA_C}")
        self.assertTrue(MEDIA_H.is_file(), f"missing {MEDIA_H}")

        with tempfile.TemporaryDirectory(prefix="aura-media-test-") as tmp:
            td = Path(tmp)
            h_lines = [
                ln
                for ln in MEDIA_H.read_text(encoding="utf-8").splitlines()
                if not re.match(r"\s*#include\s+<", ln)
            ]
            c_lines = []
            for ln in MEDIA_C.read_text(encoding="utf-8").splitlines():
                if re.match(r"\s*#include\s+<", ln):
                    continue
                if re.match(r'\s*#include\s+"AuraMediaPublisher\.h"', ln):
                    c_lines.extend(h_lines)
                    continue
                c_lines.append(ln)
            (td / "media_unit.c").write_text("\n".join(c_lines) + "\n", encoding="utf-8")
            harness = td / "harness.c"
            harness.write_text(MEDIA_HOST_HARNESS, encoding="utf-8")
            exe = td / "media_test"
            comp = subprocess.run(
                [
                    "clang",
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
                comp.returncode, 0, f"host compile failed:\n{comp.stdout}\n{comp.stderr}"
            )

            avd_aml_path = td / "AURAAVD0.aml"
            ave_aml_path = td / "AURAAVE0.aml"
            jpg_aml_path = td / "AURAJPG0.aml"
            prs_aml_path = td / "AURAPRS0.aml"
            scl_aml_path = td / "AURASCL0.aml"
            run = subprocess.run(
                [
                    str(exe),
                    str(avd_aml_path),
                    str(ave_aml_path),
                    str(jpg_aml_path),
                    str(prs_aml_path),
                    str(scl_aml_path),
                ],
                text=True,
                capture_output=True,
            )
            self.assertEqual(
                run.returncode, 0, f"host run failed:\n{run.stdout}\n{run.stderr}"
            )

            for aml_path, dev_name, hid, oem_tid in (
                (avd_aml_path, "AVD0", "AURAAVD0", b"AURAAVD0"),
                (ave_aml_path, "AVE0", "AURAAVE0", b"AURAAVE0"),
                (jpg_aml_path, "JPG0", "AURAJPG0", b"AURAJPG0"),
                (prs_aml_path, "PRS0", "AURAPRS0", b"AURAPRS0"),
                (scl_aml_path, "SCL0", "AURASCL0", b"AURASCL0"),
            ):
                with self.subTest(table=hid):
                    aml = aml_path.read_bytes()
                    self.assertGreaterEqual(len(aml), 36)
                    sig, length, rev, _cksum, oem_id, table_id, oem_rev = struct.unpack_from(
                        "<4sIBB6s8sI", aml, 0
                    )
                    self.assertEqual(sig, b"SSDT")
                    self.assertEqual(length, len(aml))
                    self.assertEqual(rev, 2)
                    self.assertEqual(oem_id, b"AURORA")
                    self.assertEqual(table_id, oem_tid)
                    self.assertEqual(oem_rev, 1)
                    self.assertEqual(sum(aml) & 0xFF, 0, f"{hid} checksum invalid")

                    dis_prefix = td / f"{hid}_dis"
                    dis = subprocess.run(
                        [iasl, "-d", "-p", str(dis_prefix), str(aml_path)],
                        text=True,
                        capture_output=True,
                    )
                    self.assertEqual(
                        dis.returncode, 0, f"iasl -d failed for {hid}:\n{dis.stdout}\n{dis.stderr}"
                    )
                    dsl_path = dis_prefix.with_suffix(".dsl")
                    dsl = dsl_path.read_text(encoding="utf-8")
                    for required in (
                        "Scope (\\_SB)",
                        f"Device ({dev_name})",
                        f'Name (_HID, "{hid}")',
                        "Name (_UID, Zero)",
                        "Name (_CCA, One)",
                        "Method (_STA, 0, NotSerialized)",
                        "Return (0x0F)",
                    ):
                        self.assertIn(required, dsl, f"{hid} disassembly missing: {required}")
                    for forbidden in ("_CRS", "Interrupt", "QWordMemory", "DWordMemory", "Memory32Fixed"):
                        self.assertNotIn(forbidden, dsl, f"{hid} must not contain {forbidden}")

                    re_prefix = td / f"{hid}_re"
                    recomp = subprocess.run(
                        [iasl, "-vw", "6035", "-p", str(re_prefix), str(dsl_path)],
                        text=True,
                        capture_output=True,
                    )
                    combined = recomp.stdout + recomp.stderr
                    self.assertEqual(
                        recomp.returncode, 0, f"iasl round-trip failed for {hid}:\n{combined}"
                    )
                    self.assertNotRegex(combined, r"0 Errors,\s*[1-9]\d*\s*Warnings")

    def test_m6_all_board_isp_asl_canonical_hid_and_compat_cid(self) -> None:
        iasl = find_iasl()
        if iasl is None:
            self.skipTest("iasl is not installed")
        dsc_inc = APPLE_SILICON_DSC_INC.read_text(encoding="utf-8")
        self.assertRegex(
            dsc_inc,
            r"(?m)^\s*\*_\*_\*_ASL_FLAGS\s*=.*-vw\s+6035\b",
            "AppleSiliconPkg.dsc.inc must pass -vw 6035 in *_*_*_ASL_FLAGS for canonical mnemonic HIDs",
        )
        discovered = sorted((ROOT / "Platform").glob("*/AcpiTables/ISP.asl"))
        discovered_boards = {p.parent.parent.name: p for p in discovered}
        self.assertEqual(
            set(discovered_boards.keys()),
            set(EXPECTED_ISP_LEGACY_HIDS.keys()),
            "ISP.asl board list drifted from EXPECTED_ISP_LEGACY_HIDS",
        )
        with tempfile.TemporaryDirectory(prefix="aura-isp-asl-") as tmp:
            td = Path(tmp)
            for board, src in sorted(discovered_boards.items()):
                legacy_hid = EXPECTED_ISP_LEGACY_HIDS[board]
                with self.subTest(board=board):
                    aml, dsl = compile_and_disassemble_board_asl(iasl, src, td)
                    dsl_nc = re.sub(r"//[^\n]*", "", dsl)
                    self.assertEqual(sum(aml) & 0xFF, 0)
                    self.assertIn('Name (_HID, "AURAISP0")', dsl_nc)
                    self.assertRegex(
                        dsl_nc,
                        rf'Name\s*\(\s*_CID\s*,\s*Package\s*\(0x02\)\s*\{{\s*"{legacy_hid}"\s*,\s*"NTAS0090"\s*\}}\s*\)',
                        f"{board}/ISP.asl _CID mismatch in disassembly:\n{dsl}",
                    )
                    if board == "J804BoardPkg":
                        self.assertEqual(aml[16:24], b"J804ISP0")

    def test_m7_all_board_ane_asl_canonical_hid_and_compat_cid(self) -> None:
        iasl = find_iasl()
        if iasl is None:
            self.skipTest("iasl is not installed")
        discovered = sorted((ROOT / "Platform").glob("*/AcpiTables/ANE.asl"))
        discovered_boards = {p.parent.parent.name: p for p in discovered}
        self.assertEqual(
            set(discovered_boards.keys()),
            set(EXPECTED_ANE_LEGACY_HIDS.keys()),
            "ANE.asl board list drifted from EXPECTED_ANE_LEGACY_HIDS",
        )
        with tempfile.TemporaryDirectory(prefix="aura-ane-asl-") as tmp:
            td = Path(tmp)
            for board, src in sorted(discovered_boards.items()):
                legacy_hid = EXPECTED_ANE_LEGACY_HIDS[board]
                with self.subTest(board=board):
                    aml, dsl = compile_and_disassemble_board_asl(iasl, src, td)
                    self.assertEqual(sum(aml) & 0xFF, 0)
                    self.assertIn('Name (_HID, "AURAANE0")', dsl)
                    self.assertIn(f'Name (_CID, "{legacy_hid}")', dsl)

    def test_m8_j804_doc_updated(self) -> None:
        doc = J804_DOC.read_text(encoding="utf-8")
        self.assertIn("AURAISP0", doc)
        self.assertIn("AURAANE0", doc)
        self.assertIn("AuraMediaPublisher.c", doc)
        self.assertIn("AURAAVD0", doc)
        self.assertIn("AURAAVE0", doc)


if __name__ == "__main__":
    unittest.main()
