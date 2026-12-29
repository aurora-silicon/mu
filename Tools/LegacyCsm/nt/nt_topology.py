#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Fresh-overlay transform for NT5 HALMPS x86 MP Specification 1.4 tables and CPUID topology.

Applies strictly to a private freshly composed desktop Mu CSM overlay directory,
editing only ``AuroraCsmBios.c`` (MPS 1.4 ``_MP_`` floating pointer + ``PCMP``
configuration table inside read-only Legacy BIOS ROM ``0x000FC000..0x000FCFFF``)
and ``AuroraCsmCpu.c`` (CPUID Leaves ``0x1``, ``0x4``, ``0xB`` topology hook).

Does not modify scheduler, CPU count/admission, ACPI tables, or device emulation.
Supports the i386 MPS profiles and the XP x64 ACPI profile with at most
2 virtual packages, power-of-2 addressable cores per package (<= 32),
Virtual Wire Mode (``IMCRP = 0``), live PCI/ISA IOAPIC routing, and
fail-closed validation.
"""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import sys

if __package__:
    from . import _overlay
else:
    import _overlay

MARKER = "// GlassXP NT5 HALMPS x86 MP Specification 1.4 tables & CPUID topology v1"
FORBIDDEN_SMC_TOKENS = _overlay.FORBIDDEN_SMC_TOKENS

MIN_CPUS = 2
MAX_CPUS = 64

MP_FP_OFFSET = 0xC000
MP_FP_GPA = 0x000FC000
MP_CFG_OFFSET = 0xC010
MP_CFG_GPA = 0x000FC010
MP_CFG_MAX_LEN = 0x0FF0

BIOS_HELPER_ANCHOR = (
    "// ---------------------------------------------------------------------------\n"
    "// Public: CsmBiosInit\n"
    "// ---------------------------------------------------------------------------"
)
BIOS_CALL_ANCHOR = (
    "  BiosInitTables(M);\n"
    "  BiosParseElTorito(M);"
)
BIOS_CALL_REPLACEMENT = (
    "  BiosInitTables(M);\n"
    "  if (!GxpBuildMpTables(M)) {\n"
    "    return CSM_FALSE;\n"
    "  }\n"
    "  BiosParseElTorito(M);"
)

CPU_CPUID_ANCHOR = (
    "    case 0xA2: {  // CPUID\n"
    "      CSM_U32 Eax, Ebx, Ecx, Edx;\n"
    "      CsmCpuid(M, (CSM_U32)Cpu->Regs[X86_RAX], (CSM_U32)Cpu->Regs[X86_RCX], &Eax, &Ebx, &Ecx, &Edx);\n"
    "      Cpu->Regs[X86_RAX] = Eax;\n"
    "      Cpu->Regs[X86_RBX] = Ebx;\n"
    "      Cpu->Regs[X86_RCX] = Ecx;\n"
    "      Cpu->Regs[X86_RDX] = Edx;\n"
    "      return CSM_TRUE;\n"
    "    }"
)
CPU_CPUID_REPLACEMENT = (
    "    case 0xA2: {  // CPUID\n"
    "      CSM_U32 Leaf = (CSM_U32)Cpu->Regs[X86_RAX];\n"
    "      CSM_U32 SubLeaf = (CSM_U32)Cpu->Regs[X86_RCX];\n"
    "      CSM_U32 Eax, Ebx, Ecx, Edx;\n"
    "      extern void GxpApplyCpuidTopology(CSM_MACHINE *M, CSM_U32 Leaf, CSM_U32 SubLeaf,\n"
    "                                        CSM_U32 *Eax, CSM_U32 *Ebx, CSM_U32 *Ecx, CSM_U32 *Edx);\n"
    "      CsmCpuid(M, Leaf, SubLeaf, &Eax, &Ebx, &Ecx, &Edx);\n"
    "      GxpApplyCpuidTopology(M, Leaf, SubLeaf, &Eax, &Ebx, &Ecx, &Edx);\n"
    "      Cpu->Regs[X86_RAX] = Eax;\n"
    "      Cpu->Regs[X86_RBX] = Ebx;\n"
    "      Cpu->Regs[X86_RCX] = Ecx;\n"
    "      Cpu->Regs[X86_RDX] = Edx;\n"
    "      return CSM_TRUE;\n"
    "    }"
)


class NtTopologyError(ValueError):
    """Fail-closed error raised when a fresh overlay cannot be transformed."""


def _fail(msg: str) -> None:
    raise NtTopologyError(msg)


def _topology_layout(count: int) -> dict[str, int]:
    """Compute package/core/shift layout matching GxpTopologyLayout in nt_topology.inc."""
    if count <= 2:
        pkg_shift, addr_ids, packages = 1, 2, 1
    elif count <= 4:
        pkg_shift, addr_ids, packages = 2, 4, 1
    elif count <= 8:
        pkg_shift, addr_ids, packages = 3, 8, 1
    elif count <= 16:
        pkg_shift, addr_ids, packages = 4, 16, 1
    elif count <= 32:
        pkg_shift, addr_ids, packages = 4, 16, 2
    else:
        pkg_shift, addr_ids, packages = 5, 32, 2
    return {
        "packages": packages,
        "pkg_shift": pkg_shift,
        "addressable_cores_per_package": addr_ids,
        "threads_per_core": 1,
    }


def apply(overlay: Path, count: int) -> dict:
    """Apply MPS 1.4 tables and CPUID topology to a fresh desktop Mu CSM overlay.

    Modifies only ``overlay / "AuroraCsmBios.c"`` and ``overlay / "AuroraCsmCpu.c"``
    fail-closed (leaving the overlay untouched on any error) and returns a
    JSON-serializable summary dictionary suitable for ``prepare.py`` manifests.
    """
    if isinstance(count, bool) or not isinstance(count, int):
        _fail("count must be an integer")
    if not (MIN_CPUS <= count <= MAX_CPUS):
        _fail(f"count must be within {MIN_CPUS}..{MAX_CPUS}, got {count}")

    overlay = _overlay.check_dir(overlay, "overlay", NtTopologyError)
    bios_path = overlay / "AuroraCsmBios.c"
    cpu_path = overlay / "AuroraCsmCpu.c"
    inc_path = Path(__file__).resolve().with_suffix(".inc")

    bios_raw, bios_orig = _overlay.read_regular_utf8(
        bios_path, "AuroraCsmBios.c in overlay", NtTopologyError
    )
    cpu_raw, cpu_orig = _overlay.read_regular_utf8(
        cpu_path, "AuroraCsmCpu.c in overlay", NtTopologyError
    )
    inc_raw, inc_text = _overlay.read_inc(inc_path, NtTopologyError)
    if MARKER not in inc_text:
        _fail("nt_topology.inc is missing expected version marker")

    for forbidden in (MARKER, "GxpBuildMpTables", "GxpApplyCpuidTopology", '"_MP_"', '"PCMP"'):
        if forbidden in bios_orig:
            _fail(f"AuroraCsmBios.c already contains MPS/topology marker {forbidden!r}")
    for forbidden in ("GxpApplyCpuidTopology", "GXP_TOPOLOGY_CPUS"):
        if forbidden in cpu_orig:
            _fail(f"AuroraCsmCpu.c already contains CPUID topology marker {forbidden!r}")

    if "CSM_BIOS_POWER_OFFSET" not in bios_orig or "CSM_BIOS_APM_ENTRY" not in bios_orig:
        _fail("AuroraCsmBios.c does not match expected desktop Mu CSM BIOS ROM layout")

    helper_block = f"#define GXP_TOPOLOGY_CPUS {count}u\n" + inc_text.rstrip("\n") + "\n\n"
    bios_new = _overlay.replace_exact(
        bios_orig,
        BIOS_HELPER_ANCHOR,
        helper_block + BIOS_HELPER_ANCHOR,
        "AuroraCsmBios.c helper insertion",
        NtTopologyError,
    )
    bios_new = _overlay.replace_exact(
        bios_new,
        BIOS_CALL_ANCHOR,
        BIOS_CALL_REPLACEMENT,
        "AuroraCsmBios.c CsmBiosInit call",
        NtTopologyError,
    )
    cpu_new = _overlay.replace_exact(
        cpu_orig,
        CPU_CPUID_ANCHOR,
        CPU_CPUID_REPLACEMENT,
        "AuroraCsmCpu.c CPUID hook",
        NtTopologyError,
    )

    _overlay.check_postconditions("AuroraCsmBios.c", bios_orig, bios_new, NtTopologyError)
    _overlay.check_postconditions("AuroraCsmCpu.c", cpu_orig, cpu_new, NtTopologyError)
    if bios_new.count(MARKER) != 1:
        _fail("internal check failed: topology marker count mismatch in AuroraCsmBios.c")
    if bios_new.count("GxpBuildMpTables(M)") != 1:
        _fail("internal check failed: unexpected GxpBuildMpTables call count")
    if cpu_new.count("GxpApplyCpuidTopology(M, Leaf, SubLeaf, &Eax, &Ebx, &Ecx, &Edx);") != 1:
        _fail("internal check failed: unexpected GxpApplyCpuidTopology call count")

    bios_out = bios_new.encode("utf-8")
    cpu_out = cpu_new.encode("utf-8")

    _overlay.write_batch({bios_path: bios_out, cpu_path: cpu_out}, NtTopologyError)

    layout = _topology_layout(count)
    return {
        "version": 1,
        "cpus": count,
        "packages": layout["packages"],
        "pkg_shift": layout["pkg_shift"],
        "addressable_cores_per_package": layout["addressable_cores_per_package"],
        "threads_per_core": layout["threads_per_core"],
        "mps_spec_rev": "1.4",
        "imcr_present": False,
        "interrupt_mode": "virtual-wire",
        "mp_fp_offset": f"0x{MP_FP_OFFSET:04X}",
        "mp_fp_gpa": f"0x{MP_FP_GPA:08X}",
        "mp_cfg_offset": f"0x{MP_CFG_OFFSET:04X}",
        "mp_cfg_gpa": f"0x{MP_CFG_GPA:08X}",
        "mp_cfg_max_len": MP_CFG_MAX_LEN,
        "target_files": ["AuroraCsmBios.c", "AuroraCsmCpu.c"],
        "inc_sha256": sha256(inc_raw).hexdigest(),
        "sha256_before": {
            "AuroraCsmBios.c": sha256(bios_raw).hexdigest(),
            "AuroraCsmCpu.c": sha256(cpu_raw).hexdigest(),
        },
        "sha256_after": {
            "AuroraCsmBios.c": sha256(bios_out).hexdigest(),
            "AuroraCsmCpu.c": sha256(cpu_out).hexdigest(),
        },
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print("usage: nt_topology.py <fresh-overlay-dir> <cpu-count:2..64>", file=sys.stderr)
        return 2
    try:
        count = int(args[1], 10)
    except ValueError:
        print(f"ERROR: invalid cpu count: {args[1]!r}", file=sys.stderr)
        return 2
    try:
        meta = apply(Path(args[0]), count)
    except NtTopologyError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(meta, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
