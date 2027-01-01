#!/usr/bin/env python3
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent

"""Opt-in Mu Legacy CSM disk, CMOS and Windows Me EBDA profile.

Applies the Windows 9x protected-mode IDE disk profile (CMOS type 47 plus
single-sector ATA PIO INT 13h routing at F000:E200) and, for Windows Me only,
a 4 KiB page-aligned EBDA at 0x9F000 with dynamic BDA [0x040E] IRQ12 lookup.

Target input: a fresh, disposable AuroraCsm directory AFTER the normal
volatile.patch changes and post-volatile ROM array rebuild have been applied.
Never run this against the checked-in Mu source tree.

Editions:
  - '95':   Validates the post-volatile AuroraCsm state and leaves disk/EBDA
            completely untouched (504 MiB profile, 1 KiB EBDA at 0x9FC00).
  - '98se': Installs the 1008 MiB (32x63 logical / 2048x16x63 ATA) CMOS +
            ROM INT 13h ATA PIO path and rebuilds AuroraCsmBiosRom.h with NASM.
            Keeps the 1 KiB EBDA at 0x9FC00.
  - 'me':   Installs the 4 KiB page-aligned EBDA at 0x9F000 (636 KiB base RAM,
            dynamic BDA [0x040E] lookup in IRQ12 int74_entry) plus the 1008 MiB
            CMOS + ROM INT 13h ATA PIO path, rebuilding AuroraCsmBiosRom.h with
            NASM.
"""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

EDITIONS: tuple[str, ...] = ("95", "98se", "me")

BIOS_ROM_SIZE = 8192
INT74_ROM_OFFSET = 0x0120
INT13_IDE_ROM_OFFSET = 0x0200
SYS_CONFIG_ROM_OFFSET = 0x06F5

_HEX_BYTE_RE = re.compile(r"0x[0-9A-Fa-f]{2}\b")
_CHECKSUM_LINE_RE = re.compile(
    r"(?m)^    db 0x[0-9A-Fa-f]{2}(?= +; 0xFFFF: Checksum byte)"
)

_VOLATILE_BIOS_MARKERS = (
    "BiosSetIvt(M, 0x74u, 0xF000u, CSM_BIOSROM_INT74_ENTRY);",
    "CsmBiosRead(M,",
)

_STOCK_EBDA_HEADER = """#define CSM_GPA_EBDA_BASE      0x0009FC00ULL  // 1 KiB EBDA
#define CSM_GPA_LOW_MEM_END    0x0009FC00ULL  // 639 KiB conventional"""

_ME_EBDA_HEADER = """// Windows Me's EBIOS needs a page-aligned extended BIOS data area.
#define CSM_GPA_EBDA_SIZE      0x1000u
#define CSM_GPA_EBDA_BASE      (0x000A0000ULL - CSM_GPA_EBDA_SIZE)
#define CSM_GPA_LOW_MEM_END    CSM_GPA_EBDA_BASE"""

_STOCK_BDA_BASE_RAM = (
    "  CsmPhysWrite16(M, CSM_GPA_BDA_BASE + 0x13u, 639u);"
    "                           // Base RAM KiB"
)
_ME_BDA_BASE_RAM = (
    "  CsmPhysWrite16(M, CSM_GPA_BDA_BASE + 0x13u,"
    " (CSM_U16)(CSM_GPA_LOW_MEM_END / 1024u));"
)

_STOCK_EBDA_INIT = """  // 3. Initialize 1 KiB EBDA at 0x9FC00
  for (CSM_U32 off = 0; off < 1024u; off += 256u) {
    CsmPhysWrite(M, CSM_GPA_EBDA_BASE + off, 256u, Zero256);
  }
  CsmPhysWrite8(M, CSM_GPA_EBDA_BASE, 1u);  // EBDA size = 1 KiB"""

_ME_EBDA_INIT = """  // 3. Initialize the full EBDA page below VGA memory
  for (CSM_U32 off = 0; off < CSM_GPA_EBDA_SIZE; off += 256u) {
    CsmPhysWrite(M, CSM_GPA_EBDA_BASE + off, 256u, Zero256);
  }
  CsmPhysWrite8(M, CSM_GPA_EBDA_BASE, CSM_GPA_EBDA_SIZE / 1024u);"""

_STOCK_E820_EBDA = (
    "    Entries[N++] = (BIOS_E820_ENTRY){ CSM_GPA_EBDA_BASE, 0x00000400ULL, 2u };"
)
_ME_E820_EBDA = (
    "    Entries[N++] = (BIOS_E820_ENTRY){ CSM_GPA_EBDA_BASE, CSM_GPA_EBDA_SIZE, 2u };"
)

_PREPARE_BOOT_ANCHOR = """}

// ---------------------------------------------------------------------------
// Public: CsmBiosPrepareBoot"""

_IDE_BIOS_FUNC = """}

static void
BiosComputeHddChs(const CSM_MACHINE *M, CSM_U64 DiskSize, CSM_U32 *HeadsOut, CSM_U32 *SptOut);

static void
BiosInstallIdeDisk(CSM_MACHINE *M)
{
  // Glass9x FAT16 image: ATA 2048/16/63, BIOS 1024/32/63.
  // Leave other disks, including El Torito hard disk images, on the stock path.
  if (M->Bios.BootFromCd || M->Bios.HddSizeBytes != 1008ULL * 1024 * 1024) {
    return;
  }
  CSM_U32 Heads, Spt;
  BiosComputeHddChs(M, M->Bios.HddSizeBytes, &Heads, &Spt);
  if (Heads != 32u || Spt != 63u) {
    return;
  }

  // AT extended user type 47, primary master only. IOS skips a type-zero disk.
  const CSM_U8 Disk[] = { 0x00, 0x08, 16, 0xFF, 0xFF, 0xC8, 0xFF, 0x07, 63 };
  M->Rtc.Cmos[0x12] = 0xF0;
  M->Rtc.Cmos[0x19] = 47;
  for (CSM_U32 i = 0; i < sizeof(Disk); ++i) {
    M->Rtc.Cmos[0x1B + i] = Disk[i];
  }
  CSM_U16 Sum = 0;
  for (CSM_U32 i = 0x10; i < 0x2E; ++i) {
    Sum += M->Rtc.Cmos[i];
  }
  M->Rtc.Cmos[0x2E] = (CSM_U8)(Sum >> 8);
  M->Rtc.Cmos[0x2F] = (CSM_U8)Sum;
  M->Rtc.Cmos[0x39] = 1;  // LBA translation, disk 0
  BiosSetIvt(M, 0x13u, 0xF000u, 0xE200u);  // int13_ide in roms/csm_bios.asm
}

// ---------------------------------------------------------------------------
// Public: CsmBiosPrepareBoot"""

_PREPARE_BOOT_CALL_ANCHOR = """  if (!Loaded) {
    CsmLogMsg(M, "[BIOS] No bootable El Torito image or MBR found\\n");
    return CSM_FALSE;
  }

  // Set clean 16-bit Real Mode CPU entry state"""

_PREPARE_BOOT_CALL_REPL = """  if (!Loaded) {
    CsmLogMsg(M, "[BIOS] No bootable El Torito image or MBR found\\n");
    return CSM_FALSE;
  }

  BiosInstallIdeDisk(M);

  // Set clean 16-bit Real Mode CPU entry state"""

_STOCK_INT74_EBDA = """    cmp al, 0x21
    jne .eoi
    mov ax, 0x9fc0
    mov ds, ax"""

_ME_INT74_EBDA = """    cmp al, 0x21
    jne .eoi
    xor ax, ax
    mov ds, ax
    mov ax, [0x040e]                    ; BDA extended BIOS data segment
    mov ds, ax"""

_ASM_INT13_ANCHOR = """    pop es
    pop ds
    popad
    iret

; IBM PC/AT Fixed Compatibility Addresses"""

_ASM_INT13_IDE = """    pop es
    pop ds
    popad
    iret

; INT 13h on the 1008 MiB Glass9x boot disk. ESDI_506 correlates the
; single-sector BIOS read with activity at the primary ATA ports. A host
; ReadDisk hypercall alone leaves Windows unable to identify the drive.
    times (0x0200 - ($ - $$)) db 0x90
int13_ide:
    cmp dl, 0x80
    jne int13_entry
    cmp ah, 0x42
    je .edd

    ; AH=02h, ES:BX, translated CHS. Preserve the original handler for
    ; bulk transfers, writes, segment crossings and invalid requests.
    cmp ax, 0x0201
    jne int13_entry
    cmp dh, 32
    jae int13_entry
    test cl, 63
    jz int13_entry
    cmp bx, 0xfe00
    ja int13_entry
    push bp
    mov bp, sp
    push es
    pushad
    mov di, bx
    movzx eax, cl
    and ax, 0xc0
    shl ax, 2
    mov al, ch
    shl eax, 5
    movzx ebx, dh
    add eax, ebx
    imul eax, 63
    and ecx, 63
    lea ebx, [eax+ecx-1]
    jmp .read

.edd:
    ; AH=42h, DS:SI -> 16-byte disk address packet, segment:offset buffer.
    cmp si, 0xfff0
    ja int13_entry
    cmp word [si], 0x10
    jne int13_entry
    cmp word [si+2], 1
    jne int13_entry
    cmp word [si+4], 0xfe00
    ja int13_entry
    cmp dword [si+12], 0
    jne int13_entry
    cmp dword [si+8], 1024 * 32 * 63
    jae int13_entry
    push bp
    mov bp, sp
    push es
    pushad
    les di, [si+4]
    mov ebx, [si+8]

.read:
    ; EBX = LBA (fits in 21 bits), ES:DI = destination.
    cld
    mov dx, 0x1f6
    mov al, 0xe0
    out dx, al
    mov dx, 0x1f2
    mov al, 1
    out dx, al
    inc dx
    mov al, bl
    out dx, al
    inc dx
    mov al, bh
    out dx, al
    inc dx
    shr ebx, 16
    mov al, bl
    out dx, al
    mov dx, 0x1f7
    sti
    mov al, 0x20                       ; READ SECTORS
    out dx, al
    xor cx, cx
.wait:
    in al, dx
    test al, 0x80                      ; BSY
    jnz .next
    test al, 0x21                      ; DF or ERR
    jnz .error
    test al, 8                         ; DRQ
    jnz .ready
.next:
    loop .wait
.error:
    cli
    popad
    pop es
    mov ah, 0x20                       ; controller failure
    or word [bp+6], 1                  ; saved FLAGS.CF
    pop bp
    iret
.ready:
    mov dx, 0x1f0
    mov cx, 256
    rep insw
    mov dx, 0x1f7
    in al, dx
    test al, 0xa9                      ; BSY, DF, DRQ or ERR
    jnz .error
    cli
    popad
    pop es
    xor ah, ah
    and word [bp+6], byte -2
    pop bp
    iret

; IBM PC/AT Fixed Compatibility Addresses"""


def _replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise ValueError(f"expected exactly 1 match for {label}, found {count}")
    return text.replace(old, new, 1)


def _safe_file(csm_root: Path, rel: str) -> Path:
    parts = Path(rel).parts
    cur = csm_root
    for part in parts[:-1]:
        cur = cur / part
        if cur.is_symlink() or not cur.is_dir():
            raise ValueError(f"missing or symlinked directory for {rel}")
    path = cur / parts[-1]
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"missing or symlinked file: {rel}")
    if not path.resolve().is_relative_to(csm_root):
        raise ValueError(f"path escapes AuroraCsm directory: {rel}")
    return path


def _parse_bios_rom_header(header_text: str) -> tuple[int, int, str, bytes]:
    if "CSM_BIOSROM_INT74_ENTRY" not in header_text:
        raise ValueError(
            "AuroraCsmBiosRom.h lacks CSM_BIOSROM_INT74_ENTRY "
            "(apply volatile.patch first)"
        )
    try:
        sym = header_text.index("gAuroraCsmBiosRom[")
        start = header_text.index("{", sym) + 1
        end = header_text.index("};", start)
    except ValueError as exc:
        raise ValueError("missing gAuroraCsmBiosRom array in AuroraCsmBiosRom.h") from exc
    array_text = header_text[start:end]
    rom_bytes = bytes(int(tok, 16) for tok in _HEX_BYTE_RE.findall(array_text))
    if len(rom_bytes) != BIOS_ROM_SIZE:
        raise ValueError(
            f"unexpected gAuroraCsmBiosRom size {len(rom_bytes)} (expected {BIOS_ROM_SIZE})"
        )
    if sum(rom_bytes) % 256 != 0:
        raise ValueError("gAuroraCsmBiosRom has nonzero checksum before patching")
    return start, end, array_text, rom_bytes


def _format_bios_rom_header(
    header_text: str, start: int, end: int, array_text: str, image: bytes
) -> str:
    if len(image) != BIOS_ROM_SIZE:
        raise ValueError(f"rebuilt BIOS ROM has length {len(image)}")
    values = iter(image)
    updated_array = _HEX_BYTE_RE.sub(lambda _: f"0x{next(values):02X}", array_text)
    if next(values, None) is not None:
        raise ValueError("gAuroraCsmBiosRom array placeholder count mismatch")
    return header_text[:start] + updated_array + header_text[end:]


def _resolve_nasm(nasm: str | None) -> str:
    tool = nasm if nasm is not None else os.environ.get("NASM", "nasm")
    if Path(tool).is_file():
        return str(Path(tool))
    resolved = shutil.which(tool)
    if resolved is None:
        raise FileNotFoundError(f"NASM assembler not found: {tool}")
    return resolved


def _assemble_bios(nasm_bin: str, asm_text: str, scratch: Path, tag: str) -> bytes:
    src = scratch / f"{tag}.asm"
    out = scratch / f"{tag}.bin"
    src.write_text(asm_text, encoding="utf-8", newline="\n")
    result = subprocess.run(
        [nasm_bin, "-f", "bin", "-Werror", "-o", str(out), str(src)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        stderr = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"NASM failed assembling {tag}: {stderr}")
    return out.read_bytes()


def _validate_post_volatile_common(bios_c: str, machine_h: str) -> None:
    for marker in _VOLATILE_BIOS_MARKERS:
        if marker not in bios_c:
            raise ValueError(
                f"AuroraCsmBios.c is missing post-volatile marker {marker!r} "
                "(apply volatile.patch first)"
            )
    if "BiosInstallIdeDisk" in bios_c:
        raise ValueError("AuroraCsmBios.c already has the Win9x IDE disk profile")
    if "CSM_GPA_EBDA_SIZE" in machine_h or "CSM_GPA_EBDA_SIZE" in bios_c:
        raise ValueError("AuroraCsm already has the Windows Me EBDA profile")
    if machine_h.count(_STOCK_EBDA_HEADER) != 1:
        raise ValueError("unexpected EBDA definitions in AuroraCsmMachine.h")


def apply(csm: Path, edition: str, *, nasm: str | None = None) -> dict[str, object]:
    """Apply the opt-in Win9x legacy disk/CMOS/EBDA profile to a disposable AuroraCsm tree.

    Args:
        csm: Path to a fresh disposable AuroraCsm directory after volatile.patch
            (and post-volatile BIOS ROM array regeneration) have been applied.
        edition: Target Windows 9x edition: '95', '98se', or 'me'.
        nasm: Optional path or command name for NASM (defaults to $NASM or 'nasm').

    Returns:
        Sanitized summary dictionary describing the resulting disk/EBDA profile
        and regenerated BIOS ROM digest (no local host paths).
    """
    if not isinstance(edition, str) or edition not in EDITIONS:
        allowed = ", ".join(repr(e) for e in EDITIONS)
        raise ValueError(
            f"unsupported Win9x edition {edition!r}; expected one of {allowed}"
        )
    if not isinstance(csm, (Path, str, os.PathLike)):
        raise TypeError("csm must be a path")

    csm_path = Path(csm)
    if csm_path.is_symlink() or not csm_path.is_dir():
        raise ValueError(f"csm must be an existing non-symlink directory: {csm_path}")
    csm_root = csm_path.resolve()

    bios_c_path = _safe_file(csm_root, "AuroraCsmBios.c")
    machine_h_path = _safe_file(csm_root, "AuroraCsmMachine.h")
    bios_c = bios_c_path.read_text(encoding="utf-8")
    machine_h = machine_h_path.read_text(encoding="utf-8")
    _validate_post_volatile_common(bios_c, machine_h)

    if edition == "95":
        # 95 leaves the 504 MiB disk path and 1 KiB EBDA at 0x9FC00 untouched.
        # Verify optional ROM files (when present) are also unpatched.
        asm_candidate = csm_root / "roms/csm_bios.asm"
        if asm_candidate.exists() or asm_candidate.is_symlink():
            asm_path = _safe_file(csm_root, "roms/csm_bios.asm")
            asm_text = asm_path.read_text(encoding="utf-8")
            if "int74_entry:" not in asm_text:
                raise ValueError(
                    "roms/csm_bios.asm lacks int74_entry (apply volatile.patch first)"
                )
            if "int13_ide:" in asm_text or "[0x040e]" in asm_text:
                raise ValueError("roms/csm_bios.asm is already patched for 98se/me")
        rom_sha256: str | None = None
        rom_h_candidate = csm_root / "AuroraCsmBiosRom.h"
        if rom_h_candidate.exists() or rom_h_candidate.is_symlink():
            rom_h_path = _safe_file(csm_root, "AuroraCsmBiosRom.h")
            _, _, _, orig_rom = _parse_bios_rom_header(
                rom_h_path.read_text(encoding="utf-8")
            )
            rom_sha256 = sha256(orig_rom).hexdigest()
        return {
            "edition": "95",
            "ide_disk_profile": False,
            "ebda_page_aligned": False,
            "ebda_base": "0x0009FC00",
            "ebda_size": 0x400,
            "changed_files": [],
            "bios_rom_sha256": rom_sha256,
        }

    # 98se and me require both BIOS ROM source and checked C array, plus NASM.
    rom_h_path = _safe_file(csm_root, "AuroraCsmBiosRom.h")
    asm_path = _safe_file(csm_root, "roms/csm_bios.asm")
    rom_h = rom_h_path.read_text(encoding="utf-8")
    asm_text = asm_path.read_text(encoding="utf-8")

    if "int74_entry:" not in asm_text:
        raise ValueError(
            "roms/csm_bios.asm lacks int74_entry (apply volatile.patch first)"
        )
    if "int13_ide:" in asm_text:
        raise ValueError("roms/csm_bios.asm already contains int13_ide")
    if "[0x040e]" in asm_text:
        raise ValueError("roms/csm_bios.asm already uses dynamic BDA EBDA lookup")

    arr_start, arr_end, arr_text, original_rom = _parse_bios_rom_header(rom_h)
    nasm_bin = _resolve_nasm(nasm)

    # Validate baseline ROM sync and compute all updates before touching disk.
    with tempfile.TemporaryDirectory(prefix="legacy-csm-disk-") as tmp:
        scratch = Path(tmp)
        baseline_rom = _assemble_bios(nasm_bin, asm_text, scratch, "baseline")
        if baseline_rom != original_rom:
            raise ValueError(
                "roms/csm_bios.asm does not match gAuroraCsmBiosRom in "
                "AuroraCsmBiosRom.h (rebuild BIOS ROM after volatile.patch first)"
            )
        nop_slack = bytes([0x90]) * (SYS_CONFIG_ROM_OFFSET - INT13_IDE_ROM_OFFSET)
        if original_rom[INT13_IDE_ROM_OFFSET:SYS_CONFIG_ROM_OFFSET] != nop_slack:
            raise ValueError(
                "unexpected non-NOP bytes in BIOS ROM region 0xE200..0xE6F4"
            )

        new_bios_c = bios_c
        new_machine_h = machine_h
        new_asm = asm_text
        expected_prefix = original_rom[:INT13_IDE_ROM_OFFSET]

        if edition == "me":
            new_machine_h = _replace_once(
                new_machine_h,
                _STOCK_EBDA_HEADER,
                _ME_EBDA_HEADER,
                "AuroraCsmMachine.h EBDA macros",
            )
            new_bios_c = _replace_once(
                new_bios_c,
                _STOCK_BDA_BASE_RAM,
                _ME_BDA_BASE_RAM,
                "AuroraCsmBios.c BDA base RAM KiB",
            )
            new_bios_c = _replace_once(
                new_bios_c,
                _STOCK_EBDA_INIT,
                _ME_EBDA_INIT,
                "AuroraCsmBios.c EBDA initialization",
            )
            new_bios_c = _replace_once(
                new_bios_c,
                _STOCK_E820_EBDA,
                _ME_E820_EBDA,
                "AuroraCsmBios.c E820 EBDA entry",
            )
            new_asm = _replace_once(
                new_asm,
                _STOCK_INT74_EBDA,
                _ME_INT74_EBDA,
                "roms/csm_bios.asm int74_entry EBDA segment",
            )
            ebda_rom = _assemble_bios(nasm_bin, new_asm, scratch, "me_ebda")
            if (
                len(ebda_rom) != BIOS_ROM_SIZE
                or ebda_rom[:INT74_ROM_OFFSET] != original_rom[:INT74_ROM_OFFSET]
                or ebda_rom[INT13_IDE_ROM_OFFSET:SYS_CONFIG_ROM_OFFSET] != nop_slack
                or ebda_rom[SYS_CONFIG_ROM_OFFSET:] != original_rom[SYS_CONFIG_ROM_OFFSET:]
                or ebda_rom[INT74_ROM_OFFSET:INT13_IDE_ROM_OFFSET]
                == original_rom[INT74_ROM_OFFSET:INT13_IDE_ROM_OFFSET]
            ):
                raise ValueError(
                    "unexpected ROM layout after Windows Me IRQ12 EBDA relocation"
                )
            expected_prefix = ebda_rom[:INT13_IDE_ROM_OFFSET]

        # Protected-mode IDE CMOS + single-sector ATA PIO INT 13h (98se and me).
        new_bios_c = _replace_once(
            new_bios_c,
            _PREPARE_BOOT_ANCHOR,
            _IDE_BIOS_FUNC,
            "AuroraCsmBios.c BiosInstallIdeDisk insertion point",
        )
        new_bios_c = _replace_once(
            new_bios_c,
            _PREPARE_BOOT_CALL_ANCHOR,
            _PREPARE_BOOT_CALL_REPL,
            "AuroraCsmBios.c CsmBiosPrepareBoot hook",
        )
        new_asm = _replace_once(
            new_asm,
            _ASM_INT13_ANCHOR,
            _ASM_INT13_IDE,
            "roms/csm_bios.asm int13_ide insertion point",
        )

        pre_csum_rom = _assemble_bios(nasm_bin, new_asm, scratch, "ide_pre_csum")
        if (
            len(pre_csum_rom) != BIOS_ROM_SIZE
            or pre_csum_rom[:INT13_IDE_ROM_OFFSET] != expected_prefix
            or pre_csum_rom[SYS_CONFIG_ROM_OFFSET:] != original_rom[SYS_CONFIG_ROM_OFFSET:]
            or pre_csum_rom[INT13_IDE_ROM_OFFSET] == 0x90
        ):
            raise ValueError("unexpected ROM layout for INT 13h at F000:E200")

        checksum = (pre_csum_rom[-1] - sum(pre_csum_rom)) & 0xFF
        new_asm, count = _CHECKSUM_LINE_RE.subn(f"    db 0x{checksum:02X}", new_asm)
        if count != 1:
            raise ValueError("missing or ambiguous final BIOS ROM checksum line")

        final_rom = _assemble_bios(nasm_bin, new_asm, scratch, "final")
        if (
            len(final_rom) != BIOS_ROM_SIZE
            or sum(final_rom) % 256 != 0
            or final_rom[:-1] != pre_csum_rom[:-1]
        ):
            raise ValueError("invalid rebuilt BIOS ROM after checksum update")

    new_rom_h = _format_bios_rom_header(rom_h, arr_start, arr_end, arr_text, final_rom)

    # All validations passed; write updates.
    updates: list[tuple[str, Path, str]] = [
        ("AuroraCsmBios.c", bios_c_path, new_bios_c),
        ("AuroraCsmBiosRom.h", rom_h_path, new_rom_h),
        ("roms/csm_bios.asm", asm_path, new_asm),
    ]
    if edition == "me":
        updates.insert(2, ("AuroraCsmMachine.h", machine_h_path, new_machine_h))

    changed: list[str] = []
    for rel, path, content in updates:
        path.write_text(content, encoding="utf-8", newline="\n")
        changed.append(rel)

    return {
        "edition": edition,
        "ide_disk_profile": True,
        "ebda_page_aligned": edition == "me",
        "ebda_base": "0x0009F000" if edition == "me" else "0x0009FC00",
        "ebda_size": 0x1000 if edition == "me" else 0x400,
        "int13_ide_offset": "0xE200",
        "changed_files": sorted(changed),
        "bios_rom_checksum": f"0x{checksum:02X}",
        "bios_rom_sha256": sha256(final_rom).hexdigest(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Apply the opt-in Win9x legacy IDE/CMOS/EBDA profile to a fresh "
            "disposable post-volatile AuroraCsm directory."
        )
    )
    parser.add_argument(
        "csm",
        type=Path,
        help="Path to a fresh disposable post-volatile AuroraCsm directory",
    )
    parser.add_argument(
        "--edition",
        required=True,
        choices=EDITIONS,
        help="Target Windows 9x edition ('95', '98se', or 'me')",
    )
    parser.add_argument(
        "--nasm",
        default=None,
        help="Path to NASM executable (defaults to $NASM or 'nasm')",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit the sanitized result summary as JSON",
    )
    args = parser.parse_args(argv)
    result = apply(args.csm, args.edition, nasm=args.nasm)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        changed = ", ".join(result["changed_files"]) or "none"
        print(
            f"edition={result['edition']} ide={result['ide_disk_profile']} "
            f"ebda={result['ebda_base']}+{result['ebda_size']:#x} changed={changed}"
        )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
