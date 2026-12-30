#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""
End-to-end contract verifier for Mu live-ADT cross-device USB-C/USB4 and
Generic Unified GPU+Display ACPI publishers (AcpiPlatformDxe).
"""
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

MU_ROOT = Path(__file__).resolve().parents[1]
ACPI_DIR = MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Drivers/AcpiPlatformDxe"


class AdtCrossDeviceContractTests(unittest.TestCase):
    def test_hw_desc_packed_abi_layout(self):
        mu_h = (ACPI_DIR / "AuraUsbAcpiPublisher.h").read_text()
        lines = [l for l in mu_h.splitlines() if not l.strip().startswith("#include <")]
        preamble = (
            "#include <stdint.h>\n"
            "#include <stddef.h>\n"
            "#include <assert.h>\n"
            "typedef uint8_t UINT8; typedef uint16_t UINT16;\n"
            "typedef uint32_t UINT32; typedef uint64_t UINT64;\n"
            "typedef int EFI_STATUS;\n"
            "typedef struct { int unused; } EFI_ACPI_TABLE_PROTOCOL;\n"
            "#define IN\n"
            "#define STATIC_ASSERT _Static_assert\n"
        )
        checker = r"""
#include <stddef.h>
#include <assert.h>
#include "mu_usb_abi.h"
#define OFF(f) offsetof(AURA_USBC_ADT_HW_DESC, f)
int main(void) {
    assert(sizeof(AURA_USBC_ADT_HW_DESC) == 88);
    assert(AURA_USBC_SEC_HW_DESC == 0x36U);
    assert(AURA_USBC_HW_DESC_VERSION == 1U);
    assert(OFF(Version) == 0);
    assert(OFF(Flags) == 4);
    assert(OFF(SpmiBusCount) == 8);
    assert(OFF(DpXbarKind) == 9);
    assert(OFF(DcpExtMask) == 10);
    assert(OFF(HpmBus) == 12);
    assert(OFF(HpmUsid) == 16);
    assert(OFF(DpXbarState) == 20);
    assert(OFF(LstxPins) == 24);
    assert(OFF(AopGpioPa) == 40);
    assert(OFF(AopGpioSize) == 48);
    assert(OFF(DpXbarOffset) == 52);
    assert(OFF(PmgrPortStride) == 56);
    assert(OFF(PmgrPortSlot) == 72);
    assert(OFF(CioResetReg) == 76);
    assert(OFF(CioPreBusyMask) == 84);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            (tdp / "mu_usb_abi.h").write_text(preamble + "\n".join(lines))
            src = tdp / "check.c"
            exe = tdp / "check"
            src.write_text(checker)
            subprocess.run(
                ["clang", "-std=c11", "-Wall", "-Wextra", "-Werror",
                 "-fsanitize=address,undefined", f"-I{td}", str(src), "-o", str(exe)],
                check=True,
            )
            subprocess.run([str(exe)], check=True)

    def test_generic_gpu_and_usb_sources_wired_in_inf_and_platform(self):
        inf_text = (ACPI_DIR / "AcpiPlatformDxe.inf").read_text()
        self.assertIn("AuraGenericGpuDevice.c", inf_text)
        self.assertIn("AuraGenericGpuDevice.h", inf_text)
        for removed in (
            "AuraJ313GpuDevice.c",
            "AuraJ313GpuDevice.h",
            "AuraJ516cGpuDevice.c",
            "AuraJ516cGpuDevice.h",
            "AuraJ804GpuDevice.c",
            "AuraJ804GpuDevice.h",
        ):
            self.assertNotIn(removed, inf_text)
            self.assertFalse((ACPI_DIR / removed).exists(), removed)

        plat_text = (ACPI_DIR / "AcpiPlatform.c").read_text()
        self.assertIn("AuraBoardGpuTableAdmitted", plat_text)
        self.assertIn("AuraInstallGenericGpuTable", plat_text)
        self.assertIn("StaticGpuTableSeen", plat_text)
        self.assertIn("StaticGpuTableInstalled", plat_text)
        self.assertIn("if (!StaticGpuTableSeen && !StaticGpuTableInstalled)", plat_text)
        self.assertIn("IsStaticGpuSsdt", plat_text)

    def test_generic_gpu_refuses_t6032_and_validates_ram_disjointness(self):
        gpu_text = (ACPI_DIR / "AuraGenericGpuDevice.c").read_text()
        helpers_text = (ACPI_DIR / "AuraAcpiPatchHelpers.h").read_text()
        self.assertIn("0x6032U", gpu_text)
        self.assertIn('"AURAAGX0"', gpu_text)
        self.assertIn('"AURA8174"', gpu_text)
        self.assertIn("AuraAcpiOverlapsSystemMemory", gpu_text)
        self.assertIn("AURA_GENERIC_UNIFIED_DISPLAY_MARKER", gpu_text)
        self.assertIn("AuraDtReadUnifiedMarker", gpu_text)
        self.assertIn("AuraGpuValidateAndPatchCarveouts", gpu_text)
        self.assertIn("ReadValidAscRecvIrq", gpu_text)
        self.assertIn("AuraDtReadUnifiedMarker", helpers_text)
        self.assertIn("AuraGpuValidateAndPatchCarveouts", helpers_text)

    def test_unified_board_gpu_admission_and_asc_irq_e2e(self):
        """Compile real AuraGenericGpuDevice.c + iasl-built board SSDTs under ASan/UBSan."""
        if not shutil.which("iasl"):
            self.skipTest("iasl not installed")

        asl_tables = {
            "j313": MU_ROOT / "Platform/MacBookAirMid2020Pkg/AcpiTables/GPUF.asl",
            "j516c": MU_ROOT / "Platform/J516cBoardPkg/AcpiTables/GPUF.asl",
            "j514s": MU_ROOT / "Platform/J514sBoardPkg/AcpiTables/GPUF.asl",
            "j804f": MU_ROOT / "Platform/J804BoardPkg/AcpiTables/GPUF.asl",
        }
        harness_c = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "acpi-table-loop-host.h"

/* Host model for AuraGenericGpuDevice.c: real board SSDTs + live-ADT IRQ capture. */
BOOLEAN HostPcd_PcdAppleJ313UnifiedDisplay  = FALSE;
BOOLEAN HostPcd_PcdAppleJ516cUnifiedDisplay = FALSE;

void HostDebugPrint (UINTN Level, const char *Format, ...) { (void)Level; (void)Format; }
UINTN AsciiSPrint (CHAR8 *Buf, UINTN Sz, CONST CHAR8 *Fmt, ...) {
    /* Only "%a-base" / "%a-size" are formatted by AuraGenericGpuDevice.c. */
    char fixed[128];
    size_t j = 0;
    for (size_t i = 0; Fmt[i] && j + 2 < sizeof (fixed); i++) {
        if (Fmt[i] == '%' && Fmt[i + 1] == 'a') { fixed[j++] = '%'; fixed[j++] = 's'; i++; }
        else fixed[j++] = Fmt[i];
    }
    fixed[j] = 0;
    va_list ap;
    va_start (ap, Fmt);
    int n = vsnprintf (Buf, Sz, fixed, ap);
    va_end (ap);
    return n < 0 ? 0 : (UINTN)n;
}
VOID FreePool (VOID *Buffer) { free (Buffer); }

struct HOST_DT_NODE { const char *path; };
static struct HOST_DT_NODE n_chosen = {"/chosen"}, n_armio = {"/arm-io"}, n_sgx = {"/arm-io/sgx"},
    n_gfx = {"/arm-io/gfx-asc"}, n_gfx1 = {"/arm-io/gfx1-asc"}, n_iop = {"/arm-io/gfx-asc/iop-gfx-nub"},
    n_disp0 = {"/arm-io/disp0"}, n_dcp = {"/arm-io/dcp"}, n_dcp0 = {"/arm-io/dcp0"},
    n_dart_disp0 = {"/arm-io/dart-disp0"}, n_dart_dcp = {"/arm-io/dart-dcp"};

typedef struct {
    UINT32 chip_id, board_id, unified_marker;
    bool has_board_id, has_unified_marker;
    bool has_dcp, has_dcp0, has_disp0, has_gfx1, has_iop_nub;
    struct { UINT64 phys, virt, remap; UINT32 size, flags; } seg[3];
    size_t seg_len;
    bool has_rw_size;
    UINT64 rw_size;
    UINT64 reg_base[7], reg_size[7];
    const char *reg_name[7];
    size_t reg_count;
    UINT32 gfx_irqs[8]; size_t gfx_irq_bytes;
    UINT32 gfx1_irqs[8]; size_t gfx1_irq_bytes;
    UINT32 dcp_irqs[8]; size_t dcp_irq_bytes;
    UINT64 ram_base, ram_len;
} MOCK_STATE;
static MOCK_STATE S;

static EFI_STATUS EFIAPI MockGetMemorySpaceMap (UINTN *Count, EFI_GCD_MEMORY_SPACE_DESCRIPTOR **Map) {
    EFI_GCD_MEMORY_SPACE_DESCRIPTOR *m = calloc (1, sizeof (*m));
    m[0].BaseAddress = S.ram_base;
    m[0].Length = S.ram_len;
    m[0].GcdMemoryType = EfiGcdMemoryTypeSystemMemory;
    *Count = 1;
    *Map = m;
    return EFI_SUCCESS;
}
static HOST_DXE_SERVICES MockDs = { MockGetMemorySpaceMap };
HOST_DXE_SERVICES *gDS = &MockDs;

dt_node_t *dt_get (const char *Name) {
    if (!strcmp (Name, "/chosen")) return &n_chosen;
    if (!strcmp (Name, "/arm-io")) return &n_armio;
    if (!strcmp (Name, "/arm-io/sgx")) return &n_sgx;
    if (!strcmp (Name, "/arm-io/gfx-asc")) return &n_gfx;
    if (!strcmp (Name, "/arm-io/gfx1-asc")) return S.has_gfx1 ? &n_gfx1 : NULL;
    if (!strcmp (Name, "/arm-io/gfx-asc/iop-gfx-nub")) return S.has_iop_nub ? &n_iop : NULL;
    if (!strcmp (Name, "/arm-io/disp0")) return S.has_disp0 ? &n_disp0 : NULL;
    if (!strcmp (Name, "/arm-io/dcp")) return S.has_dcp ? &n_dcp : NULL;
    if (!strcmp (Name, "/arm-io/dcp0")) return S.has_dcp0 ? &n_dcp0 : NULL;
    if (!strcmp (Name, "/arm-io/dart-disp0")) return &n_dart_disp0;
    if (!strcmp (Name, "/arm-io/dart-dcp")) return &n_dart_dcp;
    return NULL;
}

void *dt_prop (dt_node_t *Node, const char *Key, size_t *Length) {
    if (Node == &n_chosen) {
        if (!strcmp (Key, "aura,windows-unified-display-v1") && S.has_unified_marker) {
            *Length = sizeof (S.unified_marker); return &S.unified_marker;
        }
        if (!strcmp (Key, "chip-id")) { *Length = sizeof (S.chip_id); return &S.chip_id; }
        if (!strcmp (Key, "board-id") && S.has_board_id) { *Length = sizeof (S.board_id); return &S.board_id; }
    } else if (Node == &n_sgx) {
        if (!strcmp (Key, "gfx-data-shared-rw-size") && S.has_rw_size) {
            *Length = sizeof (S.rw_size); return &S.rw_size;
        }
        for (size_t i = 0; i < S.reg_count; i++) {
            char bname[48], sname[48];
            if (!S.reg_name[i]) continue;
            snprintf (bname, sizeof (bname), "%s-base", S.reg_name[i]);
            snprintf (sname, sizeof (sname), "%s-size", S.reg_name[i]);
            if (!strcmp (Key, bname)) { *Length = sizeof (UINT64); return &S.reg_base[i]; }
            if (!strcmp (Key, sname)) { *Length = sizeof (UINT64); return &S.reg_size[i]; }
        }
    } else if (Node == &n_gfx) {
        if (!strcmp (Key, "segment-ranges") && S.seg_len) { *Length = S.seg_len; return S.seg; }
        if (!strcmp (Key, "interrupts") && S.gfx_irq_bytes) { *Length = S.gfx_irq_bytes; return S.gfx_irqs; }
    } else if (Node == &n_gfx1) {
        if (!strcmp (Key, "interrupts") && S.gfx1_irq_bytes) { *Length = S.gfx1_irq_bytes; return S.gfx1_irqs; }
    } else if (Node == &n_dcp || Node == &n_dcp0) {
        if (!strcmp (Key, "interrupts") && S.dcp_irq_bytes) { *Length = S.dcp_irq_bytes; return S.dcp_irqs; }
    }
    return NULL;
}
void *dt_node_prop (dt_node_t *Node, const char *Key, size_t *Length) { return dt_prop (Node, Key, Length); }
void *dt_get_prop (const char *Device, const char *Prop, size_t *Size) {
    dt_node_t *n = dt_get (Device);
    return n ? dt_prop (n, Prop, Size) : NULL;
}
int dt_node_reg (dt_node_t *Node, int Index, UINT64 *Base, UINT64 *Size) {
    if (Node == &n_sgx && Index == 0)        { *Base = 0x204000000ULL; *Size = 0x1000000ULL; return 0; }
    if (Node == &n_gfx && Index == 0)        { *Base = 0x206000000ULL; *Size = 0x80000ULL;   return 0; }
    if (Node == &n_gfx1 && Index == 0)       { *Base = 0x206800000ULL; *Size = 0x80000ULL;   return 0; }
    if (Node == &n_disp0 && Index == 0)      { *Base = 0x284000000ULL; *Size = 0x800000ULL;  return 0; }
    if (Node == &n_disp0 && Index == 1)      { *Base = 0x286240000ULL; *Size = 0x10000ULL;   return 0; }
    if (Node == &n_dart_disp0 && Index == 0) { *Base = 0x286300000ULL; *Size = 0xC000ULL;    return 0; }
    if (Node == &n_dart_dcp && Index == 0)   { *Base = 0x286340000ULL; *Size = 0x20000ULL;   return 0; }
    if (Node == &n_disp0 && Index == 2)      { *Base = 0x2863AC000ULL; *Size = 0x4000ULL;    return 0; }
    if (Node == &n_disp0 && Index == 3)      { *Base = 0x286800000ULL; *Size = 0x800000ULL;  return 0; }
    if (Node == &n_disp0 && Index == 4)      { *Base = 0x382700000ULL; *Size = 0x114000ULL;  return 0; }
    return -1;
}

/* Capture AmlCodeGenRdInterrupt vectors and _CID emitted by AuraInstallGenericGpuTable. */
static UINT32 CapturedIrqs[8];
static size_t CapturedIrqCount;
static size_t CapturedMemCount;
static char   CapturedCid[16];
static int    InstalledCount;
static EFI_STATUS EFIAPI MockInstallAcpiTable (EFI_ACPI_TABLE_PROTOCOL *T, VOID *Buf, UINTN Sz, UINTN *H) {
    (void)T; (void)Buf; (void)Sz; *H = ++InstalledCount; return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenDefinitionBlock (CONST CHAR8 *a, CONST CHAR8 *b, CONST CHAR8 *c, UINT32 d, AML_ROOT_NODE_HANDLE *e)
{ (void)a; (void)b; (void)c; (void)d; *e = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenScope (CONST CHAR8 *a, AML_ROOT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenDevice (CONST CHAR8 *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenNameString (CONST CHAR8 *a, CONST CHAR8 *b, AML_OBJECT_NODE_HANDLE c, AML_OBJECT_NODE_HANDLE *d)
{ (void)c; if (d) *d = (VOID *)1; if (a && b && !strcmp (a, "_CID")) { snprintf (CapturedCid, sizeof (CapturedCid), "%s", b); } return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenNameInteger (CONST CHAR8 *a, UINT64 b, AML_OBJECT_NODE_HANDLE c, AML_OBJECT_NODE_HANDLE *d)
{ (void)a; (void)b; (void)c; if (d) *d = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenNameResourceTemplate (CONST CHAR8 *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenRdQWordMemory (BOOLEAN a, BOOLEAN b, BOOLEAN c, BOOLEAN d, AML_MEMORY_ATTRIBUTES_MEM e, BOOLEAN f, UINT64 g, UINT64 h, UINT64 i, UINT64 j, UINT64 k, UINT8 l, CONST CHAR8 *m, AML_MEMORY_ATTRIBUTES_MTP n, BOOLEAN o, AML_OBJECT_NODE_HANDLE p, AML_OBJECT_NODE_HANDLE *q)
{ (void)a; (void)b; (void)c; (void)d; (void)e; (void)f; (void)g; (void)h; (void)i; (void)j; (void)k; (void)l; (void)m; (void)n; (void)o; (void)p; if (q) *q = (VOID *)1; CapturedMemCount++; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenRdInterrupt (BOOLEAN a, BOOLEAN b, BOOLEAN c, BOOLEAN d, UINT32 *e, UINT8 f, AML_OBJECT_NODE_HANDLE g, AML_OBJECT_NODE_HANDLE *h)
{ (void)a; (void)b; (void)c; (void)d; (void)g; if (h) *h = (VOID *)1; for (UINT8 k = 0; k < f && CapturedIrqCount < 8; k++) CapturedIrqs[CapturedIrqCount++] = e[k]; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenNamePackage (CONST CHAR8 *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlAddDeviceDataDescriptorPackage (CONST EFI_GUID *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlAddNameIntegerPackage (CONST CHAR8 *a, UINT64 b, AML_OBJECT_NODE_HANDLE c)
{ (void)a; (void)b; (void)c; return EFI_SUCCESS; }
EFI_STATUS AmlSerializeDefinitionBlock (AML_ROOT_NODE_HANDLE a, EFI_ACPI_DESCRIPTION_HEADER **b)
{ (void)a; *b = calloc (1, sizeof (EFI_ACPI_DESCRIPTION_HEADER)); (*b)->Length = sizeof (EFI_ACPI_DESCRIPTION_HEADER); return EFI_SUCCESS; }
EFI_STATUS AmlDeleteTree (AML_ROOT_NODE_HANDLE a) { (void)a; return EFI_SUCCESS; }

static uint8_t *load_file (const char *path, size_t *out_len) {
    FILE *f = fopen (path, "rb");
    assert (f != NULL);
    fseek (f, 0, SEEK_END);
    long sz = ftell (f);
    assert (sz > 36);
    rewind (f);
    uint8_t *buf = malloc ((size_t)sz);
    assert (fread (buf, 1, (size_t)sz, f) == (size_t)sz);
    fclose (f);
    *out_len = (size_t)sz;
    return buf;
}

static bool has_qword (const uint8_t *buf, size_t sz, UINT64 base, UINT64 len) {
    UINT64 max = base + len - 1ULL;
    for (size_t i = 36; i + 46 <= sz; i++) {
        if (buf[i] == 0x8A && buf[i + 1] == 0x2B && buf[i + 2] == 0 && buf[i + 3] == 0) {
            UINT64 mn, mx, ln;
            memcpy (&mn, buf + i + 14, 8);
            memcpy (&mx, buf + i + 22, 8);
            memcpy (&ln, buf + i + 38, 8);
            if (mn == base && mx == max && ln == len) return true;
        }
    }
    return false;
}

static void setup_j313 (void) {
    memset (&S, 0, sizeof (S));
    HostPcd_PcdAppleJ313UnifiedDisplay = TRUE;
    HostPcd_PcdAppleJ516cUnifiedDisplay = FALSE;
    S.chip_id = 0x8103; S.board_id = 0x26; S.has_board_id = true;
    S.unified_marker = 1; S.has_unified_marker = true;
    S.has_dcp = true; S.has_disp0 = true; S.has_iop_nub = true;
    S.has_rw_size = true; S.rw_size = 0;
    S.ram_base = 0x810000000ULL; S.ram_len = 0x100000000ULL;
    S.seg[0].phys = S.seg[0].remap = 0x9F0000000ULL; S.seg[0].size = 0x50000U;
    S.seg[1].phys = S.seg[1].remap = 0x9F0050000ULL; S.seg[1].size = 0x9C000U;
    S.seg[2].phys = S.seg[2].remap = 0x9F00EC000ULL; S.seg[2].size = 0x8000U;
    S.seg_len = sizeof (S.seg);
    static const char *names[7] = {"gfx-handoff","gpu-region","gfx-shared-region","gfx-shared-l2-region",NULL,"gfx-data","gfx-data-shared-ro"};
    UINT64 bases[7] = {0x9F1000000ULL,0x9F1010000ULL,0x9F1020000ULL,0x9F10A0000ULL,0,0x9F0050000ULL,0x9F00EC000ULL};
    UINT64 sizes[7] = {0x4000,0x4000,0x80000,0x4000,0,0x9C000,0x8000};
    S.reg_count = 7;
    for (int i = 0; i < 7; i++) { S.reg_name[i] = names[i]; S.reg_base[i] = bases[i]; S.reg_size[i] = sizes[i]; }
}

static void setup_j516c (UINT32 chip) {
    memset (&S, 0, sizeof (S));
    HostPcd_PcdAppleJ313UnifiedDisplay = FALSE;
    HostPcd_PcdAppleJ516cUnifiedDisplay = TRUE;
    S.chip_id = chip; S.board_id = 0x46; S.has_board_id = true;
    S.unified_marker = 1; S.has_unified_marker = true;
    S.has_dcp = true; S.has_disp0 = true;
    S.ram_base = 0x10100000000ULL; S.ram_len = 0x100000000ULL;
    S.seg[0].phys = 0x103F0000000ULL; S.seg[0].size = 0x60000U;
    S.seg_len = sizeof (S.seg);
    static const char *names[7] = {"gfx-handoff","gpu-region","gfx-shared-region","gfx-shared-l2-region",NULL,"gfx-data","gfx-data-shared-ro"};
    UINT64 bases[7] = {0x103F1000000ULL,0x103F1010000ULL,0x103F1020000ULL,0x103F10A0000ULL,0,0x103F0060000ULL,0x103F018C000ULL};
    UINT64 sizes[7] = {0x4000,0x4000,0x80000,0x4000,0,0x12C000,0x8000};
    S.reg_count = 7;
    for (int i = 0; i < 7; i++) { S.reg_name[i] = names[i]; S.reg_base[i] = bases[i]; S.reg_size[i] = sizes[i]; }
}

static void setup_j804 (bool unified) {
    memset (&S, 0, sizeof (S));
    HostPcd_PcdAppleJ313UnifiedDisplay = FALSE;
    HostPcd_PcdAppleJ516cUnifiedDisplay = FALSE;
    S.chip_id = 0x8152;
    S.unified_marker = unified ? 1 : 0; S.has_unified_marker = unified;
    S.has_dcp = true; S.has_disp0 = true; S.has_gfx1 = true;
    S.ram_base = 0x10100000000ULL; S.ram_len = 0x100000000ULL;
    static const char *names[6] = {"gfx-handoff","gpu-region","gfx-shared-region","gfx-shared-l2-region","gfx-data","gfx1-data"};
    UINT64 bases[6] = {0x103F1000000ULL,0x103F1010000ULL,0x103F1020000ULL,0x103F10A0000ULL,0x103F0000000ULL,0x103F0200000ULL};
    UINT64 sizes[6] = {0x4000,0x4000,0x80000,0x4000,0x120000,0x110000};
    S.reg_count = 6;
    for (int i = 0; i < 6; i++) { S.reg_name[i] = names[i]; S.reg_base[i] = bases[i]; S.reg_size[i] = sizes[i]; }
}

int main (int argc, char **argv) {
    assert (argc == 5);
    size_t sz_j313, sz_j516c, sz_j514s, sz_j804f;
    uint8_t *t_j313  = load_file (argv[1], &sz_j313);
    uint8_t *t_j516c = load_file (argv[2], &sz_j516c);
    uint8_t *t_j514s = load_file (argv[3], &sz_j514s);
    uint8_t *t_j804f = load_file (argv[4], &sz_j804f);
    uint8_t *buf = malloc (65536);

    /* 1. J313 (AURA810F) positive + strict invariants */
    setup_j313 ();
    memcpy (buf, t_j313, sz_j313);
    assert (AuraBoardGpuTableAdmitted ((EFI_ACPI_DESCRIPTION_HEADER *)buf, sz_j313));
    assert (has_qword (buf, sz_j313, 0x9F0000000ULL, 0x50000));
    assert (has_qword (buf, sz_j313, 0x9F0050000ULL, 0x9C000));
    assert (has_qword (buf, sz_j313, 0x9F00EC000ULL, 0x8000));
    setup_j313 (); S.has_iop_nub = false; memcpy (buf, t_j313, sz_j313);
    assert (!AuraBoardGpuTableAdmitted ((EFI_ACPI_DESCRIPTION_HEADER *)buf, sz_j313));
    setup_j313 (); S.seg[1].remap += 0x4000; memcpy (buf, t_j313, sz_j313);
    assert (!AuraBoardGpuTableAdmitted ((EFI_ACPI_DESCRIPTION_HEADER *)buf, sz_j313));
    setup_j313 (); S.seg[2].phys += 0x4000; S.seg[2].remap = S.seg[2].phys; S.reg_base[6] = S.seg[2].phys; memcpy (buf, t_j313, sz_j313);
    assert (!AuraBoardGpuTableAdmitted ((EFI_ACPI_DESCRIPTION_HEADER *)buf, sz_j313));
    setup_j313 (); S.rw_size = 0x4000; memcpy (buf, t_j313, sz_j313);
    assert (!AuraBoardGpuTableAdmitted ((EFI_ACPI_DESCRIPTION_HEADER *)buf, sz_j313));
    setup_j313 (); S.reg_base[0] = 0x10000000000ULL; memcpy (buf, t_j313, sz_j313); /* >= 40-bit limit */
    assert (!AuraBoardGpuTableAdmitted ((EFI_ACPI_DESCRIPTION_HEADER *)buf, sz_j313));

    /* 2. J516c / J514s (AURA603F) positive for 0x6030/0x6031/0x6034 + refusal for 0x6032/RAM overlap */
    UINT32 g15_chips[3] = {0x6030, 0x6031, 0x6034};
    for (int i = 0; i < 3; i++) {
        setup_j516c (g15_chips[i]);
        uint8_t *src = (i == 0) ? t_j514s : t_j516c;
        size_t sz = (i == 0) ? sz_j514s : sz_j516c;
        memcpy (buf, src, sz);
        assert (AuraBoardGpuTableAdmitted ((EFI_ACPI_DESCRIPTION_HEADER *)buf, sz));
        assert (has_qword (buf, sz, 0x103F0000000ULL, 0x60000));
        assert (has_qword (buf, sz, 0x103F0060000ULL, 0x12C000));
        assert (has_qword (buf, sz, 0x103F018C000ULL, 0x8000));
    }
    setup_j516c (0x6032); memcpy (buf, t_j516c, sz_j516c);
    assert (!AuraBoardGpuTableAdmitted ((EFI_ACPI_DESCRIPTION_HEADER *)buf, sz_j516c));
    setup_j516c (0x6031); S.reg_base[2] = S.ram_base; memcpy (buf, t_j516c, sz_j516c);
    assert (!AuraBoardGpuTableAdmitted ((EFI_ACPI_DESCRIPTION_HEADER *)buf, sz_j516c));

    /* 3. J804 (AURA815F / AURA8151): unconditional unified GPU+Display admission + DATA bounds */
    setup_j804 (true);
    memcpy (buf, t_j804f, sz_j804f);
    assert (AuraBoardGpuTableAdmitted ((EFI_ACPI_DESCRIPTION_HEADER *)buf, sz_j804f));
    assert (has_qword (buf, sz_j804f, 0x103F0000000ULL, 0x120000));
    setup_j804 (false);
    memcpy (buf, t_j804f, sz_j804f);
    assert (!AuraBoardGpuTableAdmitted ((EFI_ACPI_DESCRIPTION_HEADER *)buf, sz_j804f));
    setup_j804 (true); S.has_gfx1 = false; memcpy (buf, t_j804f, sz_j804f);
    assert (!AuraBoardGpuTableAdmitted ((EFI_ACPI_DESCRIPTION_HEADER *)buf, sz_j804f));
    setup_j804 (true); S.reg_size[4] = 0x404000; memcpy (buf, t_j804f, sz_j804f); /* > 0x400000 */
    assert (!AuraBoardGpuTableAdmitted ((EFI_ACPI_DESCRIPTION_HEADER *)buf, sz_j804f));

    /* 3b. P1-F4: AuraBoardGpuTableAdmitted must fail closed on NULL/short/truncated headers */
    assert (!AuraBoardGpuTableAdmitted (NULL, 0));
    assert (!AuraBoardGpuTableAdmitted ((EFI_ACPI_DESCRIPTION_HEADER *)buf, sizeof (EFI_ACPI_DESCRIPTION_HEADER) - 1));
    {
        EFI_ACPI_DESCRIPTION_HEADER bad;
        memset (&bad, 0, sizeof (bad));
        bad.Signature = EFI_ACPI_6_3_SECONDARY_SYSTEM_DESCRIPTION_TABLE_SIGNATURE;
        memcpy (&bad.OemTableId, "AURA815F", 8);
        bad.Length = sizeof (bad) - 1;
        assert (!AuraBoardGpuTableAdmitted (&bad, sizeof (bad)));
        bad.Length = (UINT32)sz_j804f + 4;
        assert (!AuraBoardGpuTableAdmitted (&bad, sz_j804f));
    }

    /* 3c. P1-F9: Carveout address wrap must fail closed */
    setup_j804 (true); S.reg_base[0] = 0xFFFFFFFFFFFFC000ULL; S.reg_size[0] = 0x8000ULL;
    memcpy (buf, t_j804f, sz_j804f);
    assert (!AuraBoardGpuTableAdmitted ((EFI_ACPI_DESCRIPTION_HEADER *)buf, sz_j804f));

    /* 4. Bug 2: AuraInstallGenericGpuTable ASC mailbox IRQ selection */
    EFI_ACPI_TABLE_PROTOCOL Acpi = { MockInstallAcpiTable };

    /* 4a. M4 T8132 real ADT interrupts: [send-ne, send-e, recv-ne, recv-e] -> selects Irqs[2] */
    setup_j516c (0x8132);
    S.gfx_irqs[0] = 994; S.gfx_irqs[1] = 993; S.gfx_irqs[2] = 996; S.gfx_irqs[3] = 995; S.gfx_irq_bytes = 16;
    S.dcp_irqs[0] = 654; S.dcp_irqs[1] = 653; S.dcp_irqs[2] = 656; S.dcp_irqs[3] = 655; S.dcp_irq_bytes = 16;
    CapturedIrqCount = 0; CapturedMemCount = 0; InstalledCount = 0;
    assert (AuraInstallGenericGpuTable (&Acpi) == EFI_SUCCESS);
    assert (InstalledCount == 1 && CapturedMemCount == 16 && CapturedIrqCount == 2);
    assert (CapturedIrqs[0] == 996 && CapturedIrqs[1] == 656);

    /* 4b. M4 Max T6041: 4-u32 gfx-asc (1504>=1020) and 8-u32 dcp (1146>=1020) -> 0 IRQs (polling) */
    setup_j516c (0x6041);
    S.gfx_irqs[0] = 1502; S.gfx_irqs[1] = 1501; S.gfx_irqs[2] = 1504; S.gfx_irqs[3] = 1503; S.gfx_irq_bytes = 16;
    S.dcp_irqs[0] = 1144; S.dcp_irqs[1] = 1143; S.dcp_irqs[2] = 1146; S.dcp_irqs[3] = 1145;
    S.dcp_irqs[4] = 1148; S.dcp_irqs[5] = 1147; S.dcp_irqs[6] = 1150; S.dcp_irqs[7] = 1149; S.dcp_irq_bytes = 32;
    CapturedIrqCount = 0; CapturedMemCount = 0; InstalledCount = 0;
    assert (AuraInstallGenericGpuTable (&Acpi) == EFI_SUCCESS);
    assert (InstalledCount == 1 && CapturedMemCount == 16 && CapturedIrqCount == 0);

    /* 4c. M6 T8152: 2-u32 gfx-asc/gfx1-asc and 3-u32 dcp -> non-standard counts cleanly omitted */
    setup_j804 (true);
    S.gfx_irqs[0] = 300; S.gfx_irqs[1] = 260; S.gfx_irq_bytes = 8;
    S.gfx1_irqs[0] = 301; S.gfx1_irqs[1] = 261; S.gfx1_irq_bytes = 8;
    S.dcp_irqs[0] = 304; S.dcp_irqs[1] = 264; S.dcp_irqs[2] = 224; S.dcp_irq_bytes = 12;
    CapturedIrqCount = 0; CapturedMemCount = 0; InstalledCount = 0;
    assert (AuraInstallGenericGpuTable (&Acpi) == EFI_SUCCESS);
    assert (InstalledCount == 1 && CapturedMemCount == 16 && CapturedIrqCount == 0);

    /* 4d. Single-IRQ legacy/post-office node (Len == 4) -> selects Irqs[0] */
    setup_j516c (0x8132);
    S.gfx_irqs[0] = 512; S.gfx_irq_bytes = 4;
    S.dcp_irqs[0] = 600; S.dcp_irq_bytes = 4;
    CapturedIrqCount = 0; CapturedMemCount = 0; InstalledCount = 0;
    assert (AuraInstallGenericGpuTable (&Acpi) == EFI_SUCCESS);
    assert (InstalledCount == 1 && CapturedIrqCount == 2);
    assert (CapturedIrqs[0] == 512 && CapturedIrqs[1] == 600);

    /* 4e. T6032 (M3 Ultra) explicitly refused */
    setup_j516c (0x6032);
    assert (AuraInstallGenericGpuTable (&Acpi) == EFI_NOT_FOUND);

    /* 4f. P1-F5: T6020 with real hardware /arm-io/dcp0 (no /arm-io/dcp) -> AURAAGX0 (_CID AURA6020) */
    setup_j516c (0x6020);
    S.has_dcp = false; S.has_dcp0 = true;
    S.gfx_irqs[0] = 900; S.gfx_irqs[1] = 901; S.gfx_irqs[2] = 902; S.gfx_irqs[3] = 903; S.gfx_irq_bytes = 16;
    S.dcp_irqs[0] = 932; S.dcp_irqs[1] = 933; S.dcp_irqs[2] = 935; S.dcp_irqs[3] = 934; S.dcp_irq_bytes = 16;
    CapturedIrqCount = 0; CapturedMemCount = 0; InstalledCount = 0; CapturedCid[0] = '\0';
    assert (AuraInstallGenericGpuTable (&Acpi) == EFI_SUCCESS);
    assert (InstalledCount == 1 && CapturedMemCount == 16 && CapturedIrqCount == 2);
    assert (strcmp (CapturedCid, "AURA6020") == 0);
    assert (CapturedIrqs[0] == 902 && CapturedIrqs[1] == 935);

    free (buf); free (t_j313); free (t_j516c); free (t_j514s); free (t_j804f);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            amls = {}
            for key, asl in asl_tables.items():
                subprocess.run(["iasl", "-vw", "6035", "-p", str(tdp / key), str(asl)], check=True, capture_output=True)
                amls[key] = tdp / f"{key}.aml"

            def flatten_mu(name: str) -> str:
                out_lines = []
                for line in (ACPI_DIR / name).read_text().splitlines():
                    s = line.strip()
                    if s.startswith("#include <"):
                        continue
                    if s.startswith('#include "') and s.endswith('"'):
                        hdr = s.split('"')[1]
                        out_lines.append(flatten_mu(hdr))
                        continue
                    out_lines.append(line)
                return "\n".join(out_lines) + "\n"

            gpu_c = tdp / "generic_gpu.c"
            gpu_c.write_text('#include "acpi-table-loop-host.h"\n' + flatten_mu("AuraGenericGpuDevice.c"))
            harness = tdp / "harness.c"
            harness.write_text(harness_c)
            exe = tdp / "gpu_e2e"
            subprocess.run(
                [
                    "clang", "-std=c17", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                    "-Wno-unused-parameter", "-fsanitize=address,undefined",
                    f"-I{MU_ROOT / 'Tests/e2e'}", str(harness), str(gpu_c), "-o", str(exe),
                ],
                check=True,
            )
            subprocess.run(
                [str(exe), str(amls["j313"]), str(amls["j516c"]), str(amls["j514s"]),
                 str(amls["j804f"])],
                check=True,
            )

    def test_shared_gpu_display_selection_policy_e2e(self):
        """P1 E2E: compile real AcpiDisplayGpuPublisher.c + AuraGenericGpuDevice.c together
        under ASan/UBSan to verify unified-vs-legacy selection, NTAS0024/0023/0070 vs AURAAGX0
        mutual exclusion, live-ADT display gating, no placeholder stranding on withhold, and
        NTASI_ENABLE_DISPLAY_ACPI_PUBLICATION=0 + NTASI_GPU_ACPI_HID=24 compilation."""
        plat_text = (ACPI_DIR / "AcpiPlatform.c").read_text()
        inf_text = (ACPI_DIR / "AcpiPlatformDxe.inf").read_text()
        self.assertIn("AuraGpuDisplayPolicy.h", inf_text)
        self.assertIn("AuraIsStaticGpuSsdt", plat_text)
        self.assertIn("AuraGpuDynamicFallbackAllowed", plat_text)

        shared_harness_c = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "acpi-table-loop-host.h"
#define BIT0  (1U << 0)
#define BIT1  (1U << 1)
#define BIT2  (1U << 2)
#define BIT3  (1U << 3)
#define BIT4  (1U << 4)
#define BIT5  (1U << 5)
#define BIT6  (1U << 6)
#define BIT7  (1U << 7)
#define SIZE_16KB  0x4000ULL
#define SIZE_4GB   0x100000000ULL
#define MAX_UINT32 UINT32_MAX
#define EFI_PAGE_SIZE 0x1000ULL
#define EFI_SIZE_TO_PAGES(s) (((s) + EFI_PAGE_SIZE - 1ULL) / EFI_PAGE_SIZE)
#define RUNTIME_PAGE_ALLOCATION_GRANULARITY 0x10000ULL
#define ALIGN_VALUE(Value, Alignment) (((Value) + ((Alignment) - 1ULL)) & ~((Alignment) - 1ULL))

struct boot_video {
    UINT64 base;
    UINT64 display;
    UINT64 stride;
    UINT64 width;
    UINT64 height;
    UINT64 depth;
};
struct boot_args {
    UINT16 revision;
    UINT16 version;
    UINT64 virt_base;
    UINT64 phys_base;
    UINT64 mem_size;
    UINT64 top_of_kernel_data;
    struct boot_video video;
    UINT32 machine_type;
    VOID  *devtree;
    UINT32 devtree_size;
    union {
        struct { char cmdline[256];  UINT64 boot_flags; UINT64 mem_size_actual; } rv1;
        struct { char cmdline[608];  UINT64 boot_flags; UINT64 mem_size_actual; } rv2;
        struct { char cmdline[1024]; UINT64 boot_flags; UINT64 mem_size_actual; } rv3;
    };
};

#include "gpu_backing_pool.inc"

BOOLEAN HostPcd_PcdAppleJ313UnifiedDisplay  = FALSE;
BOOLEAN HostPcd_PcdAppleJ516cUnifiedDisplay = FALSE;
UINT32  HostPcd_PcdAppleSocIdentifier       = 0x6020U;
static UINT64 HostPcd_PcdBootArgsPointer    = 0;
static UINT64 HostPcd_PcdSystemMemoryBase   = 0x10000000000ULL;
static UINT64 HostPcd_PcdSystemMemorySize   = 0x400000000ULL;
#define FixedPcdGet64(x) (HostPcd_##x)
#define PcdGet64(x)      (HostPcd_##x)

CONST EFI_GUID gAppleAnsDsdPropertiesGuid = {
    0xdaffd814, 0x6eba, 0x4d8c, { 0x8a, 0x91, 0xbc, 0x9b, 0xbf, 0x4a, 0xa3, 0x01 }
};

void HostDebugPrint (UINTN Level, const char *Format, ...) { (void)Level; (void)Format; }
VOID FreePool (VOID *Buffer) { free (Buffer); }
UINTN AsciiSPrint (CHAR8 *Buf, UINTN Sz, CONST CHAR8 *Fmt, ...) {
    char fixed[128];
    size_t j = 0;
    for (size_t i = 0; Fmt[i] && j + 2 < sizeof (fixed); i++) {
        if (Fmt[i] == '%' && Fmt[i + 1] == 'a') { fixed[j++] = '%'; fixed[j++] = 's'; i++; }
        else fixed[j++] = Fmt[i];
    }
    fixed[j] = 0;
    va_list ap;
    va_start (ap, Fmt);
    int n = vsnprintf (Buf, Sz, fixed, ap);
    va_end (ap);
    return n < 0 ? 0 : (UINTN)n;
}

static size_t g_reserved_allocs;
static void  *g_reserved_ptrs[16];
VOID *AllocateReservedPages (UINTN Pages) {
    void *p = NULL;
    if (posix_memalign (&p, 0x10000, Pages * EFI_PAGE_SIZE) != 0) return NULL;
    memset (p, 0, Pages * EFI_PAGE_SIZE);
    if (g_reserved_allocs < 16) g_reserved_ptrs[g_reserved_allocs] = p;
    g_reserved_allocs++;
    return p;
}

static size_t g_gcd_add_calls;
typedef struct {
    EFI_STATUS (EFIAPI *GetMemorySpaceMap)(UINTN *, EFI_GCD_MEMORY_SPACE_DESCRIPTOR **);
    EFI_STATUS (EFIAPI *AddMemorySpace)(EFI_GCD_MEMORY_TYPE, EFI_PHYSICAL_ADDRESS, UINT64, UINT64);
} EXT_DXE_SERVICES;

static struct boot_args g_ba;
struct HOST_DT_NODE { const char *path; };
static struct HOST_DT_NODE n_chosen = {"/chosen"}, n_armio = {"/arm-io"}, n_sgx = {"/arm-io/sgx"},
    n_gfx = {"/arm-io/gfx-asc"}, n_disp0 = {"/arm-io/disp0"}, n_dcp = {"/arm-io/dcp"},
    n_dcp0 = {"/arm-io/dcp0"}, n_dart_disp0 = {"/arm-io/dart-disp0"}, n_dart_dcp = {"/arm-io/dart-dcp"};

typedef struct {
    UINT32 chip_id;
    UINT32 dies, clusters, tables;
    const char *sgx_compat;
    UINTN sgx_compat_len;
    bool   has_chip;
    UINT32 unified_val;
    size_t unified_len;
    bool   has_unified;
    bool   has_disp0;
    bool   has_dcp;
    bool   has_dcp0;
    UINT64 disp0_base;
    bool   has_agbp_hob;
    NTASI_GPU_BACKING_POOL_V1 agbp;
    struct { UINT64 phys, virt, remap; UINT32 size, flags; } seg[3];
    UINT64 sgx_base[6], sgx_size[6];
    UINT32 gfx_irqs[4]; size_t gfx_irq_bytes;
    UINT32 dcp_irqs[4]; size_t dcp_irq_bytes;
} STATE;
static STATE ST;

static EFI_STATUS EFIAPI MockGetMap (UINTN *Count, EFI_GCD_MEMORY_SPACE_DESCRIPTOR **Map) {
    EFI_GCD_MEMORY_SPACE_DESCRIPTOR *m = calloc (1, sizeof (*m));
    m[0].BaseAddress   = g_ba.phys_base;
    m[0].Length        = g_ba.mem_size;
    m[0].GcdMemoryType = EfiGcdMemoryTypeSystemMemory;
    *Count = 1;
    *Map   = m;
    return EFI_SUCCESS;
}
static EFI_STATUS EFIAPI MockAddMem (EFI_GCD_MEMORY_TYPE T, EFI_PHYSICAL_ADDRESS B, UINT64 L, UINT64 C) {
    (void)T; (void)B; (void)L; (void)C;
    g_gcd_add_calls++;
    return EFI_SUCCESS;
}
static EXT_DXE_SERVICES g_ext_ds = { MockGetMap, MockAddMem };
#define gDS (&g_ext_ds)

static struct {
    EFI_HOB_GUID_TYPE         Hdr;
    NTASI_GPU_BACKING_POOL_V1 Data;
} g_agbp_hob;

VOID *GetFirstGuidHob (CONST EFI_GUID *Guid) {
    static const EFI_GUID AgbpGuid = NTASI_GPU_BACKING_POOL_HOB_GUID;
    if (ST.has_agbp_hob && memcmp (Guid, &AgbpGuid, sizeof (*Guid)) == 0) {
        g_agbp_hob.Hdr.Header.HobLength = (UINT16)sizeof (g_agbp_hob);
        g_agbp_hob.Data = ST.agbp;
        return &g_agbp_hob;
    }
    return NULL;
}

dt_node_t *dt_get (const char *Name) {
    if (!strcmp (Name, "/chosen")) return &n_chosen;
    if (!strcmp (Name, "/arm-io")) return &n_armio;
    if (!strcmp (Name, "/arm-io/sgx")) return &n_sgx;
    if (!strcmp (Name, "/arm-io/gfx-asc")) return &n_gfx;
    if (!strcmp (Name, "/arm-io/disp0")) return ST.has_disp0 ? &n_disp0 : NULL;
    if (!strcmp (Name, "/arm-io/dcp"))   return ST.has_dcp   ? &n_dcp   : NULL;
    if (!strcmp (Name, "/arm-io/dcp0"))  return ST.has_dcp0  ? &n_dcp0  : NULL;
    if (!strcmp (Name, "/arm-io/dart-disp0")) return &n_dart_disp0;
    if (!strcmp (Name, "/arm-io/dart-dcp"))   return &n_dart_dcp;
    return NULL;
}

static const char *kSgxNames[6] = {
    "gfx-handoff", "gpu-region", "gfx-shared-region",
    "gfx-shared-l2-region", "gfx-data", "gfx-data-shared-ro"
};

void *dt_prop (dt_node_t *Node, const char *Key, UINTN *Len) {
    if (Node == &n_chosen) {
        if (!strcmp (Key, "chip-id") && ST.has_chip) { *Len = sizeof (ST.chip_id); return &ST.chip_id; }
        if (!strcmp (Key, "aura,windows-unified-display-v1") && ST.has_unified) {
            *Len = ST.unified_len; return &ST.unified_val;
        }
    } else if (Node == &n_armio && !strcmp (Key, "die-count") && ST.dies) {
        *Len = sizeof (ST.dies); return &ST.dies;
    } else if (Node == &n_sgx) {
        if (!strcmp (Key, "gpu-num-clusters") && ST.clusters) { *Len = sizeof (ST.clusters); return &ST.clusters; }
        if (!strcmp (Key, "perf-state-table-count") && ST.tables) { *Len = sizeof (ST.tables); return &ST.tables; }
        if (!strcmp (Key, "compatible") && ST.sgx_compat) { *Len = ST.sgx_compat_len; return (void *)ST.sgx_compat; }
        for (int i = 0; i < 6; i++) {
            char b[48], s[48];
            snprintf (b, sizeof (b), "%s-base", kSgxNames[i]);
            snprintf (s, sizeof (s), "%s-size", kSgxNames[i]);
            if (!strcmp (Key, b)) { *Len = sizeof (UINT64); return &ST.sgx_base[i]; }
            if (!strcmp (Key, s)) { *Len = sizeof (UINT64); return &ST.sgx_size[i]; }
        }
    } else if (Node == &n_gfx) {
        if (!strcmp (Key, "segment-ranges")) { *Len = sizeof (ST.seg); return ST.seg; }
        if (!strcmp (Key, "interrupts") && ST.gfx_irq_bytes) { *Len = ST.gfx_irq_bytes; return ST.gfx_irqs; }
    } else if (Node == &n_dcp || Node == &n_dcp0) {
        if (!strcmp (Key, "interrupts") && ST.dcp_irq_bytes) { *Len = ST.dcp_irq_bytes; return ST.dcp_irqs; }
    }
    return NULL;
}
void *dt_node_prop (dt_node_t *Node, const char *Key, UINTN *Len) { return dt_prop (Node, Key, Len); }
void *dt_get_prop (const char *Dev, const char *Prop, UINTN *Len) {
    dt_node_t *n = dt_get (Dev);
    return n ? dt_prop (n, Prop, Len) : NULL;
}
int dt_node_reg (dt_node_t *Node, int Index, UINT64 *Base, UINT64 *Size) {
    if (Node == &n_sgx && Index == 0)        { if (Base) *Base = 0x404000000ULL; if (Size) *Size = 0x100000ULL;  return 0; }
    if (Node == &n_sgx && Index == 1)        { if (Base) *Base = 0x404400000ULL; if (Size) *Size = 0x100000ULL;  return 0; }
    if (Node == &n_gfx && Index == 0)        { if (Base) *Base = 0x406400000ULL; if (Size) *Size = 0x6C000ULL;   return 0; }
    if (Node == &n_disp0 && Index == 0)      { if (Base) *Base = ST.disp0_base;  if (Size) *Size = 0x61C000ULL;  return 0; }
    if (Node == &n_disp0 && Index == 1)      { if (Base) *Base = ST.disp0_base + 0x1320000ULL; if (Size) *Size = 0x4000ULL; return 0; }
    if (Node == &n_dart_disp0 && Index == 0) { if (Base) *Base = ST.disp0_base + 0x1304000ULL; if (Size) *Size = 0x4000ULL; return 0; }
    if (Node == &n_dart_dcp && Index == 0)   { if (Base) *Base = ST.disp0_base + 0x130C000ULL; if (Size) *Size = 0x4000ULL; return 0; }
    if (Node == &n_disp0 && Index == 2)      { if (Base) *Base = ST.disp0_base + 0x1344000ULL; if (Size) *Size = 0x4000ULL; return 0; }
    if (Node == &n_disp0 && Index == 3)      { if (Base) *Base = ST.disp0_base + 0x1800000ULL; if (Size) *Size = 0x800000ULL; return 0; }
    if (Node == &n_disp0 && Index == 4)      { if (Base) *Base = 0x28E3D0000ULL; if (Size) *Size = 0x4000ULL;    return 0; }
    return -1;
}

static char   g_last_hid[16];
static char   g_last_cid[16];
static size_t g_mem_cnt;
static UINT64 g_mem_bases[32];
static size_t g_irq_cnt;
static UINT32 g_irqs[16];
static size_t g_installed;
static void reset_capture (void) {
    g_last_hid[0] = '\0'; g_last_cid[0] = '\0';
    g_mem_cnt = 0; g_irq_cnt = 0; g_installed = 0;
    g_gcd_add_calls = 0;
    for (size_t i = 0; i < g_reserved_allocs && i < 16; i++) free (g_reserved_ptrs[i]);
    g_reserved_allocs = 0;
}

static EFI_STATUS EFIAPI MockInstall (EFI_ACPI_TABLE_PROTOCOL *T, VOID *Buf, UINTN Sz, UINTN *H) {
    (void)T; (void)Buf; (void)Sz; *H = ++g_installed; return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenDefinitionBlock (CONST CHAR8 *a, CONST CHAR8 *b, CONST CHAR8 *c, UINT32 d, AML_ROOT_NODE_HANDLE *e)
{ (void)a; (void)b; (void)c; (void)d; *e = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenScope (CONST CHAR8 *a, AML_ROOT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenDevice (CONST CHAR8 *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenNameString (CONST CHAR8 *a, CONST CHAR8 *b, AML_OBJECT_NODE_HANDLE c, AML_OBJECT_NODE_HANDLE *d) {
    (void)c; if (d) *d = (VOID *)1;
    if (a && b && !strcmp (a, "_HID")) snprintf (g_last_hid, sizeof (g_last_hid), "%s", b);
    if (a && b && !strcmp (a, "_CID")) snprintf (g_last_cid, sizeof (g_last_cid), "%s", b);
    return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenNameInteger (CONST CHAR8 *a, UINT64 b, AML_OBJECT_NODE_HANDLE c, AML_OBJECT_NODE_HANDLE *d)
{ (void)a; (void)b; (void)c; if (d) *d = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenNameResourceTemplate (CONST CHAR8 *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlCodeGenRdQWordMemory (BOOLEAN a, BOOLEAN b, BOOLEAN c, BOOLEAN d, AML_MEMORY_ATTRIBUTES_MEM e, BOOLEAN f, UINT64 g, UINT64 Base, UINT64 Max, UINT64 j, UINT64 Len, UINT8 l, CONST CHAR8 *m, AML_MEMORY_ATTRIBUTES_MTP n, BOOLEAN o, AML_OBJECT_NODE_HANDLE p, AML_OBJECT_NODE_HANDLE *q) {
    (void)a;(void)b;(void)c;(void)d;(void)e;(void)f;(void)g;(void)Max;(void)j;(void)Len;(void)l;(void)m;(void)n;(void)o;(void)p;
    if (q) *q = (VOID *)1;
    if (g_mem_cnt < 32) g_mem_bases[g_mem_cnt] = Base;
    g_mem_cnt++;
    return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenRdInterrupt (BOOLEAN a, BOOLEAN b, BOOLEAN c, BOOLEAN d, UINT32 *Vec, UINT8 Cnt, AML_OBJECT_NODE_HANDLE g, AML_OBJECT_NODE_HANDLE *h) {
    (void)a;(void)b;(void)c;(void)d;(void)g; if (h) *h = (VOID *)1;
    for (UINT8 i = 0; i < Cnt && g_irq_cnt < 16; i++) g_irqs[g_irq_cnt++] = Vec[i];
    return EFI_SUCCESS;
}
EFI_STATUS AmlCodeGenNamePackage (CONST CHAR8 *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlAddDeviceDataDescriptorPackage (CONST EFI_GUID *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; *c = (VOID *)1; return EFI_SUCCESS; }
EFI_STATUS AmlAddNameIntegerPackage (CONST CHAR8 *a, UINT64 b, AML_OBJECT_NODE_HANDLE c)
{ (void)a; (void)b; (void)c; return EFI_SUCCESS; }
EFI_STATUS AmlSerializeDefinitionBlock (AML_ROOT_NODE_HANDLE a, EFI_ACPI_DESCRIPTION_HEADER **b) {
    (void)a; *b = calloc (1, sizeof (EFI_ACPI_DESCRIPTION_HEADER));
    (*b)->Length = sizeof (EFI_ACPI_DESCRIPTION_HEADER);
    return EFI_SUCCESS;
}
EFI_STATUS AmlDeleteTree (AML_ROOT_NODE_HANDLE a) { (void)a; return EFI_SUCCESS; }

EFI_STATUS AppleAnsAddMemoryResource (AML_OBJECT_NODE_HANDLE CrsNode, UINT64 Base, UINT64 Length) {
    return AmlCodeGenRdQWordMemory (TRUE, TRUE, TRUE, TRUE, AmlMemoryNonCacheable, TRUE,
                                    0, Base, Base + Length - 1ULL, 0, Length, 0, NULL,
                                    AmlAddressRangeMemory, TRUE, CrsNode, NULL);
}

#include "display_gpu_pub.inc"
#include "generic_gpu_pub.inc"

static void setup_t6020 (bool unified) {
    reset_capture ();
    memset (&ST, 0, sizeof (ST));
    memset (&g_ba, 0, sizeof (g_ba));
    g_ba.revision = 2;
    g_ba.phys_base = 0x10002000000ULL;
    g_ba.mem_size  = 0x390000000ULL;
    g_ba.rv2.mem_size_actual = 0x400000000ULL;
    g_ba.video.base   = 0x103E0000000ULL;
    g_ba.video.width  = 3024;
    g_ba.video.height = 1964;
    g_ba.video.stride = 3024 * 4;
    g_ba.video.depth  = 30;
    HostPcd_PcdBootArgsPointer = (UINT64)(UINTN)&g_ba;

    ST.has_chip = true; ST.chip_id = 0x6020U;
    ST.has_unified = unified; ST.unified_val = unified ? 1U : 0U; ST.unified_len = 4;
    ST.has_disp0 = true; ST.has_dcp = false; ST.has_dcp0 = true;
    ST.disp0_base = 0x388000000ULL;
    ST.has_agbp_hob = true;
    ST.agbp.ReservationBase = 0x10394000000ULL;
    ST.agbp.ReservationSize = 0x40004000ULL;
    ST.seg[0].phys = 0x103F0000000ULL; ST.seg[0].size = 0x60000U;
    ST.sgx_base[0] = 0x103FFF70000ULL; ST.sgx_size[0] = 0x4000ULL;
    ST.sgx_base[1] = 0x103FFFB8000ULL; ST.sgx_size[1] = 0x4000ULL;
    ST.sgx_base[2] = 0x103FFF78000ULL; ST.sgx_size[2] = 0x40000ULL;
    ST.sgx_base[3] = 0x103FFF74000ULL; ST.sgx_size[3] = 0x4000ULL;
    ST.sgx_base[4] = 0x103F0060000ULL; ST.sgx_size[4] = 0x12C000ULL;
    ST.sgx_base[5] = 0x103F018C000ULL; ST.sgx_size[5] = 0x8000ULL;
    ST.gfx_irqs[0] = 900; ST.gfx_irqs[1] = 901; ST.gfx_irqs[2] = 902; ST.gfx_irqs[3] = 903; ST.gfx_irq_bytes = 16;
    ST.dcp_irqs[0] = 932; ST.dcp_irqs[1] = 933; ST.dcp_irqs[2] = 935; ST.dcp_irqs[3] = 934; ST.dcp_irq_bytes = 16;
}

int main (void) {
    EFI_ACPI_TABLE_PROTOCOL Acpi = { MockInstall };
#if NTASI_GPU_ACPI_HID == 24
    /* 1. P1-F1: Unified marker == 1 on T6020 -> NTAS0024 withheld (0 allocs/GCD), AURAAGX0 published */
    setup_t6020 (true);
    assert (NtasiPublishGpuIfEnabled (&Acpi) == EFI_NOT_FOUND);
    assert (g_installed == 0 && g_reserved_allocs == 0 && g_gcd_add_calls == 0);
    assert (AuraInstallGenericGpuTable (&Acpi) == EFI_SUCCESS);
    assert (g_installed == 1 && strcmp (g_last_hid, "AURAAGX0") == 0 && strcmp (g_last_cid, "AURA6020") == 0);
    assert (g_mem_cnt == 16 && g_irq_cnt == 2 && g_irqs[0] == 902 && g_irqs[1] == 935);

    /* Keep the unified resource fixture and vary only the T6050 identity.
     * Check the published compatible ID, including missing and conflicting hints. */
    static const struct {
        UINT32 dies, clusters, tables;
        const char *compat;
        UINTN len;
        const char *cid;
    } topology[] = {
        { 1, 0, 2, NULL, 0, "AURA6050" },
        { 1, 0, 4, NULL, 0, "AURA6051" },
        { 1, 0, 8, NULL, 0, "AURA6052" },
        { 1, 0, 5, NULL, 0, "AURA6050" },
        { 1, 2, 8, NULL, 0, "AURA6050" },
        { 2, 0, 4, NULL, 0, "AURA6052" },
        { 1, 0, 0, "sgx\0gpu,t6050c", sizeof ("sgx\0gpu,t6050c"), "AURA6051" },
        { 1, 0, 4, "gpu,t6050s", sizeof ("gpu,t6050s"), "AURA6050" },
        { 1, 0, 0, "gpu,g17d", sizeof ("gpu,g17d") - 1, "AURA6052" },
        { 1, 0, 0, "gpu,g17cx", sizeof ("gpu,g17cx"), "AURA6050" },
    };
    for (size_t i = 0; i < sizeof (topology) / sizeof (*topology); ++i) {
        setup_t6020 (true);
        ST.chip_id = 0x6050U;
        ST.dies = topology[i].dies;
        ST.clusters = topology[i].clusters;
        ST.tables = topology[i].tables;
        ST.sgx_compat = topology[i].compat;
        ST.sgx_compat_len = topology[i].len;
        assert (AuraInstallGenericGpuTable (&Acpi) == EFI_SUCCESS);
        assert (g_installed == 1 && strcmp (g_last_hid, "AURAAGX0") == 0);
        assert (strcmp (g_last_cid, topology[i].cid) == 0);
    }

    /* 2. P1-F2: Legacy T6020 (marker absent, 0, malformed) -> NTAS0024 published, AURAAGX0 withheld */
    setup_t6020 (false);
    assert (NtasiPublishGpuIfEnabled (&Acpi) == EFI_SUCCESS);
    assert (g_installed == 1 && strcmp (g_last_hid, "NTAS0024") == 0 && g_mem_cnt == 16 && g_irq_cnt == 6);
    assert (strcmp (g_last_cid, "NTAS6020") == 0);
    assert (AuraInstallGenericGpuTable (&Acpi) == EFI_NOT_FOUND);

    setup_t6020 (false); ST.has_unified = true; ST.unified_val = 0; ST.unified_len = 4;
    assert (NtasiPublishGpuIfEnabled (&Acpi) == EFI_SUCCESS);
    assert (g_installed == 1 && strcmp (g_last_hid, "NTAS0024") == 0);

    setup_t6020 (false); ST.has_unified = true; ST.unified_val = 1; ST.unified_len = 2; /* malformed */
    assert (NtasiPublishGpuIfEnabled (&Acpi) == EFI_SUCCESS);
    assert (g_installed == 1 && strcmp (g_last_hid, "NTAS0024") == 0);
    assert (AuraInstallGenericGpuTable (&Acpi) == EFI_NOT_FOUND);

    /* 3. P1-F2: Legacy T6000 (J316s) -> NTAS0024 with T6000 DCP windows + G13 DCP IRQ */
    setup_t6020 (false);
    ST.chip_id = 0x6000U; ST.disp0_base = 0x38A000000ULL; ST.has_dcp = true; ST.has_dcp0 = false;
    ST.dcp_irqs[0] = 842; ST.dcp_irqs[1] = 843; ST.dcp_irqs[2] = 845; ST.dcp_irqs[3] = 844; ST.dcp_irq_bytes = 16;
    assert (NtasiPublishGpuIfEnabled (&Acpi) == EFI_SUCCESS);
    assert (g_installed == 1 && strcmp (g_last_hid, "NTAS0024") == 0 && g_mem_cnt == 16 && g_irq_cnt == 2);
    assert (strcmp (g_last_cid, "NTAS6000") == 0);
    assert (g_mem_bases[8] == 0x38A000000ULL && g_irqs[0] == 46 && g_irqs[1] == 845);

    /* J475d and J180d use the combined WDDM node. A matching live
     * display layout is required even when the chip comes from the PCD. */
    setup_t6020 (false); ST.chip_id = 0x6022U;
    assert (NtasiPublishGpuIfEnabled (&Acpi) == EFI_SUCCESS);
    assert (g_installed == 1 && strcmp (g_last_hid, "NTAS0024") == 0 && g_mem_cnt == 16);
    assert (g_mem_bases[8] == 0x388000000ULL && g_irq_cnt == 6);
    setup_t6020 (false); ST.has_chip = false;
    assert (NtasiPublishGpuIfEnabled (&Acpi) == EFI_SUCCESS);
    assert (g_installed == 1 && strcmp (g_last_hid, "NTAS0024") == 0);

    /* 4. P1-F6: T6022 (no disp0/dcp) or absent AGBP -> NTAS0024 withheld with 0 placeholder allocs */
    setup_t6020 (false); ST.chip_id = 0x6022U; ST.has_disp0 = false; ST.has_dcp0 = false;
    assert (NtasiPublishGpuIfEnabled (&Acpi) == EFI_NOT_FOUND);
    assert (g_installed == 0 && g_reserved_allocs == 0);

    setup_t6020 (false); ST.disp0_base = 0x230000000ULL;
    assert (NtasiPublishGpuIfEnabled (&Acpi) == EFI_NOT_FOUND);
    assert (g_installed == 0 && g_reserved_allocs == 0);

    setup_t6020 (false); ST.has_agbp_hob = false;
    assert (NtasiPublishGpuIfEnabled (&Acpi) == EFI_NOT_FOUND);
    assert (g_installed == 0 && g_reserved_allocs == 0);
#else
    /* 5. P1-F1/F2 (HID=23 Vulkan + NTAS0070): legacy publishes both; unified withholds both */
    setup_t6020 (false);
    assert (NtasiInstallDisplayTable (&Acpi) == EFI_SUCCESS);
    assert (g_installed == 1 && strcmp (g_last_hid, "NTAS0070") == 0 && g_mem_cnt == 7);
    reset_capture ();
    assert (NtasiPublishGpuIfEnabled (&Acpi) == EFI_SUCCESS);
    assert (g_installed == 1 && strcmp (g_last_hid, "NTAS0023") == 0 && g_mem_cnt == 8 && g_irq_cnt == 1);

    setup_t6020 (true);
    assert (NtasiInstallDisplayTable (&Acpi) == EFI_NOT_FOUND);
    assert (NtasiPublishGpuIfEnabled (&Acpi) == EFI_NOT_FOUND);
    assert (g_installed == 0 && g_reserved_allocs == 0 && g_gcd_add_calls == 0);
    assert (AuraInstallGenericGpuTable (&Acpi) == EFI_SUCCESS);
    assert (g_installed == 1 && strcmp (g_last_hid, "AURAAGX0") == 0 && strcmp (g_last_cid, "AURA6020") == 0);
#endif
    /* 6. Static GPU SSDT classification single source of truth */
    {
        static const char *gpu_ids[6] = {"AURA817G","AURA817F","AURA817P","AURA810F","AURA603F","AURA815F"};
        EFI_ACPI_DESCRIPTION_HEADER hdr;
        memset (&hdr, 0, sizeof (hdr));
        hdr.Signature = EFI_ACPI_6_3_SECONDARY_SYSTEM_DESCRIPTION_TABLE_SIGNATURE;
        hdr.Length = sizeof (hdr);
        for (int i = 0; i < 6; i++) {
            memcpy (&hdr.OemTableId, gpu_ids[i], 8);
            assert (AuraIsStaticGpuSsdt (&hdr));
        }
        memcpy (&hdr.OemTableId, "AURA818D", 8);
        assert (!AuraIsStaticGpuSsdt (&hdr));
        assert (AuraClassifyStaticGpuDisplayTable (&hdr) == AuraGpuDisplayTableJ813LegacyDisplay);
        assert (AuraGpuDynamicFallbackAllowed (FALSE, FALSE));
        assert (!AuraGpuDynamicFallbackAllowed (TRUE, FALSE));
        assert (!AuraGpuDynamicFallbackAllowed (FALSE, TRUE));
    }
    reset_capture ();
    return 0;
}
'''
        def flatten_mu(name: str, seen: set[str]) -> str:
            out_lines = []
            for line in (ACPI_DIR / name).read_text().splitlines():
                s = line.strip()
                if s.startswith("#include <"):
                    continue
                if s.startswith('#include "') and s.endswith('"'):
                    hdr = s.split('"')[1]
                    if hdr in seen:
                        continue
                    seen.add(hdr)
                    out_lines.append(flatten_mu(hdr, seen))
                    continue
                out_lines.append(line)
            return "\n".join(out_lines) + "\n"

        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            agbp_h = (MU_ROOT / "Silicon/Apple/AppleSiliconPkg/Include/IndustryStandard/GpuBackingPool.h").read_text()
            (tdp / "gpu_backing_pool.inc").write_text(
                "\n".join(l for l in agbp_h.splitlines() if not l.strip().startswith("#include <")) + "\n"
            )
            seen: set[str] = set()
            (tdp / "display_gpu_pub.inc").write_text(flatten_mu("AcpiDisplayGpuPublisher.c", seen))
            (tdp / "generic_gpu_pub.inc").write_text(flatten_mu("AuraGenericGpuDevice.c", seen))
            harness = tdp / "shared_policy.c"
            harness.write_text(shared_harness_c)

            configs = [
                ("hid24_disp0", [
                    "-DNTASI_ENABLE_DISPLAY_ACPI_PUBLICATION=0",
                    "-DNTASI_GPU_RESOURCE_PROFILE=1",
                    "-DNTASI_ENABLE_GPU_ACPI_PUBLICATION=1",
                    "-DNTASI_GPU_ACPI_HID=24",
                    "-DNTASI_ENABLE_DISPLAY_INTERRUPTS=1",
                ]),
                ("hid23_disp1", [
                    "-DNTASI_ENABLE_DISPLAY_ACPI_PUBLICATION=1",
                    "-DNTASI_GPU_RESOURCE_PROFILE=1",
                    "-DNTASI_ENABLE_GPU_ACPI_PUBLICATION=1",
                    "-DNTASI_GPU_ACPI_HID=23",
                    "-DNTASI_ENABLE_DISPLAY_INTERRUPTS=0",
                ]),
            ]
            for tag, defs in configs:
                exe = tdp / f"shared_policy_{tag}"
                subprocess.run(
                    [
                        "clang", "-std=c17", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-parameter", "-Wno-unused-function",
                        "-fsanitize=address,undefined",
                        f"-I{tdp}", f"-I{MU_ROOT / 'Tests/e2e'}",
                        *defs, str(harness), "-o", str(exe),
                    ],
                    check=True,
                )
                subprocess.run([str(exe)], check=True)

    def test_usb_publisher_preserves_static_boards_and_adds_dynamic_fallback(self):
        usb_text = (ACPI_DIR / "AuraUsbAcpiPublisher.c").read_text()
        for board in ("J813", "J815", "J516c", "J514s", "J804", "J714s", "J713", "J773g", "J616s", "J616c"):
            self.assertIn(f'"{board}"', usb_text)
        self.assertIn("BuildDynamicUsbBoardFromAdt", usb_text)
        self.assertIn("PopulateAdtHwDesc", usb_text)
        self.assertIn("AURA_USBC_SEC_HW_DESC", usb_text)
        self.assertIn('"AURAUSBC"', usb_text)
        self.assertIn('"AURAUSB4"', usb_text)
        self.assertIn("0x0000000F00000000ULL", usb_text)
        self.assertIn("AppleAnsPmgrResolveDomainEx", usb_text)

    def test_wireless_dart_publisher_reads_live_adt(self):
        media_text = (ACPI_DIR / "AcpiMediaBatteryPublisher.c").read_text()
        self.assertIn('dt_get ("/arm-io/dart-apcie0")', media_text)
        self.assertIn("dt_node_reg", media_text)


if __name__ == "__main__":
    unittest.main()
