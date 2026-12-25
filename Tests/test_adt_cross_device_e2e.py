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
            "j804g": MU_ROOT / "Platform/J804BoardPkg/AcpiTables/GPU.asl",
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
BOOLEAN HostPcd_PcdAppleJ804UnifiedDisplay  = FALSE;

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
    n_disp0 = {"/arm-io/disp0"}, n_dcp = {"/arm-io/dcp"},
    n_dart_disp0 = {"/arm-io/dart-disp0"}, n_dart_dcp = {"/arm-io/dart-dcp"};

typedef struct {
    UINT32 chip_id, board_id, unified_marker;
    bool has_board_id, has_unified_marker, has_fw_receipt;
    size_t fw_receipt_len;
    bool has_dcp, has_disp0, has_gfx1, has_iop_nub;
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
    if (!strcmp (Name, "/arm-io/dart-disp0")) return &n_dart_disp0;
    if (!strcmp (Name, "/arm-io/dart-dcp")) return &n_dart_dcp;
    return NULL;
}

static UINT8 FwReceipt[32];
void *dt_prop (dt_node_t *Node, const char *Key, size_t *Length) {
    if (Node == &n_chosen) {
        if (!strcmp (Key, "aura,windows-unified-display-v1") && S.has_unified_marker) {
            *Length = sizeof (S.unified_marker); return &S.unified_marker;
        }
        if (!strcmp (Key, "aura,windows-gpu-fw-v1") && S.has_fw_receipt) {
            *Length = S.fw_receipt_len; return FwReceipt;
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
    } else if (Node == &n_dcp) {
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

/* Capture AmlCodeGenRdInterrupt vectors emitted by AuraInstallGenericGpuTable. */
static UINT32 CapturedIrqs[8];
static size_t CapturedIrqCount;
static size_t CapturedMemCount;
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
{ (void)a; (void)b; (void)c; if (d) *d = (VOID *)1; return EFI_SUCCESS; }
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
    HostPcd_PcdAppleJ804UnifiedDisplay = FALSE;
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
    HostPcd_PcdAppleJ804UnifiedDisplay = FALSE;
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

static void setup_j804 (bool unified, bool fw_receipt) {
    memset (&S, 0, sizeof (S));
    HostPcd_PcdAppleJ313UnifiedDisplay = FALSE;
    HostPcd_PcdAppleJ516cUnifiedDisplay = FALSE;
    HostPcd_PcdAppleJ804UnifiedDisplay = TRUE;
    S.chip_id = 0x8152;
    S.unified_marker = unified ? 1 : 0; S.has_unified_marker = unified;
    S.has_fw_receipt = fw_receipt; S.fw_receipt_len = 32;
    S.has_dcp = true; S.has_disp0 = true; S.has_gfx1 = true;
    S.ram_base = 0x10100000000ULL; S.ram_len = 0x100000000ULL;
    static const char *names[6] = {"gfx-handoff","gpu-region","gfx-shared-region","gfx-shared-l2-region","gfx-data","gfx1-data"};
    UINT64 bases[6] = {0x103F1000000ULL,0x103F1010000ULL,0x103F1020000ULL,0x103F10A0000ULL,0x103F0000000ULL,0x103F0200000ULL};
    UINT64 sizes[6] = {0x4000,0x4000,0x80000,0x4000,0x120000,0x110000};
    S.reg_count = 6;
    for (int i = 0; i < 6; i++) { S.reg_name[i] = names[i]; S.reg_base[i] = bases[i]; S.reg_size[i] = sizes[i]; }
}

int main (int argc, char **argv) {
    assert (argc == 6);
    size_t sz_j313, sz_j516c, sz_j514s, sz_j804f, sz_j804g;
    uint8_t *t_j313  = load_file (argv[1], &sz_j313);
    uint8_t *t_j516c = load_file (argv[2], &sz_j516c);
    uint8_t *t_j514s = load_file (argv[3], &sz_j514s);
    uint8_t *t_j804f = load_file (argv[4], &sz_j804f);
    uint8_t *t_j804g = load_file (argv[5], &sz_j804g);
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

    /* 3. J804 (AURA815F vs AURA815G) mutual exclusivity + flexible DATA bounds */
    setup_j804 (true, true);
    memcpy (buf, t_j804f, sz_j804f);
    assert (AuraBoardGpuTableAdmitted ((EFI_ACPI_DESCRIPTION_HEADER *)buf, sz_j804f));
    assert (has_qword (buf, sz_j804f, 0x103F0000000ULL, 0x120000));
    memcpy (buf, t_j804g, sz_j804g);
    assert (!AuraBoardGpuTableAdmitted ((EFI_ACPI_DESCRIPTION_HEADER *)buf, sz_j804g)); /* mutually exclusive */
    setup_j804 (false, true);
    memcpy (buf, t_j804f, sz_j804f);
    assert (!AuraBoardGpuTableAdmitted ((EFI_ACPI_DESCRIPTION_HEADER *)buf, sz_j804f));
    memcpy (buf, t_j804g, sz_j804g);
    assert (AuraBoardGpuTableAdmitted ((EFI_ACPI_DESCRIPTION_HEADER *)buf, sz_j804g));
    setup_j804 (false, true); S.fw_receipt_len = 15; memcpy (buf, t_j804g, sz_j804g);
    assert (!AuraBoardGpuTableAdmitted ((EFI_ACPI_DESCRIPTION_HEADER *)buf, sz_j804g));
    setup_j804 (true, true); S.reg_size[4] = 0x404000; memcpy (buf, t_j804f, sz_j804f); /* > 0x400000 */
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
    setup_j804 (true, true);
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

    free (buf); free (t_j313); free (t_j516c); free (t_j514s); free (t_j804f); free (t_j804g);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            amls = {}
            for key, asl in asl_tables.items():
                subprocess.run(["iasl", "-p", str(tdp / key), str(asl)], check=True, capture_output=True)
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
                 str(amls["j804f"]), str(amls["j804g"])],
                check=True,
            )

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
