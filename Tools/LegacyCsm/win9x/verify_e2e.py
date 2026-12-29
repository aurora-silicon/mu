#!/usr/bin/env python3
# Copyright (c) 2026 Aurora Silicon
# SPDX-License-Identifier: BSD-2-Clause-Patent

"""Repeatable host end-to-end verification for Tools/LegacyCsm/win9x/disk.py.

Exercises fail-closed validation, NASM BIOS ROM regeneration, optional
byte-for-byte parity against an existing Glass9x overlay, and real x86
real-mode boots under compiled native AuroraCsmHostMain binaries for
'95', '98se', and 'me' across positive and negative disk/CD fixtures.
"""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import disk  # noqa: E402

HOST_SOURCES = (
    "AuroraCsmCore.c",
    "AuroraCsmMmu.c",
    "AuroraCsmHwMmu.c",
    "AuroraCsmCpu.c",
    "AuroraCsmSseFpu.c",
    "AuroraCsmJitA64.c",
    "AuroraCsmDevices.c",
    "AuroraCsmNetPxe.c",
    "AuroraCsmAudioUsb.c",
    "AuroraCsmStorage.c",
    "AuroraCsmAcpi.c",
    "AuroraCsmBios.c",
    "AuroraCsmUefi.c",
    "tests/AuroraCsmHostMain.c",
)

HDD_1008_BYTES = 1008 * 1024 * 1024
HDD_504_BYTES = 504 * 1024 * 1024
LAST_1008_LBA = 1024 * 32 * 63 - 1  # 2,064,383 (0x1F7FFF)

# ---------------------------------------------------------------------------
# Real-mode x86 probe (MBR loader + stage2 verification payload)
# ---------------------------------------------------------------------------
MBR_LOADER_ASM = r"""
BITS 16
ORG 0x7C00

start:
    cli
    xor ax, ax
    mov ds, ax
    mov es, ax
    mov ss, ax
    mov sp, 0x7C00

    ; Snapshot initial boot DL and IVT 13h before issuing any BIOS calls.
    mov [0x0500], dl
    mov ax, [0x004C]
    mov [0x0502], ax
    mov ax, [0x004E]
    mov [0x0504], ax

    ; Load 4 stage2 sectors (LBA 1..4 = C0/H0/S2..5) to 0000:8000 via bulk read.
    ; AL=4 uses stock int13_entry and preserves ATA taskfile registers.
    mov ax, 0x0204
    mov cx, 0x0002
    xor dh, dh
    mov bx, 0x8000
    int 0x13
    jc .fail
    jmp 0x0000:0x8000

.fail:
    mov si, .msg
.lp:
    lodsb
    test al, al
    jz .halt
    mov dx, 0x3F8
    out dx, al
    jmp .lp
.halt:
    mov dx, 0x0604
    mov ax, 0x3400
    out dx, ax
    hlt
.msg: db "PROBE_MBR_LOAD_FAIL", 10, 0

    times (446 - ($ - $$)) db 0x00
"""

STAGE2_PROBE_ASM = r"""
BITS 16
ORG 0x8000

stage2:
    cli
    xor ax, ax
    mov ds, ax
    mov es, ax
    mov ss, ax
    mov sp, 0x7C00

    ; 1. Report boot drive and IVT 13h
    mov si, k_boot_dl
    call puts
    mov al, [0x0500]
    call put_hex8
    call put_nl

    mov si, k_ivt13
    call puts
    mov ax, [0x0504]
    call put_hex16
    mov al, ':'
    call putc
    mov ax, [0x0502]
    call put_hex16
    call put_nl

    ; 2. Report CMOS drive bytes and validate 0x10..0x2D checksum vs 0x2E..0x2F
    mov si, k_cmos12
    call puts
    mov al, 0x12
    call cmos_read
    call put_hex8
    call put_nl

    mov si, k_cmos19
    call puts
    mov al, 0x19
    call cmos_read
    call put_hex8
    call put_nl

    mov si, k_cmos39
    call puts
    mov al, 0x39
    call cmos_read
    call put_hex8
    call put_nl

    mov si, k_cmos_tbl
    call puts
    mov bl, 0x1B
.tbl_loop:
    mov al, bl
    call cmos_read
    call put_hex8
    inc bl
    cmp bl, 0x24
    jb .tbl_loop
    call put_nl

    xor bx, bx
    mov cl, 0x10
.csum_loop:
    mov al, cl
    call cmos_read
    xor ah, ah
    add bx, ax
    inc cl
    cmp cl, 0x2E
    jb .csum_loop
    mov al, 0x2E
    call cmos_read
    mov ch, al
    mov al, 0x2F
    call cmos_read
    mov cl, al
    mov si, k_cmos_csum_ok
    call puts
    cmp bx, cx
    jne .csum_bad
    mov al, '1'
    jmp .csum_out
.csum_bad:
    mov al, '0'
.csum_out:
    call putc
    call put_nl

    ; 3. Report BDA EBDA/base RAM, INT 12h, INT 15h C1h, EBDA size & zero fill
    mov ax, [0x040E]
    mov [ebda_seg], ax
    mov si, k_bda_ebda
    call puts
    mov ax, [ebda_seg]
    call put_hex16
    call put_nl

    mov si, k_bda_ram
    call puts
    mov ax, [0x0413]
    call put_hex16
    call put_nl

    int 0x12
    mov si, k_int12
    call puts
    call put_hex16
    call put_nl

    mov ah, 0xC1
    int 0x15
    mov si, k_int15_c1
    call puts
    jc .c1_fail
    mov ax, es
    call put_hex16
    jmp .c1_done
.c1_fail:
    mov ax, 0xFFFF
    call put_hex16
.c1_done:
    call put_nl

    xor ax, ax
    mov es, ax
    push ds
    mov ax, [ebda_seg]
    mov ds, ax
    mov al, [0x0000]
    mov ah, al
    ; Check bytes 1 .. (kb*1024 - 1) are all zero
    xor cx, cx
    mov cl, al
    shl cx, 10
    dec cx
    mov di, 1
    mov bl, 1
.ebda_zero_lp:
    cmp byte [di], 0
    je .ebda_zero_ok
    xor bl, bl
.ebda_zero_ok:
    inc di
    loop .ebda_zero_lp
    pop ds

    mov si, k_ebda_kb
    call puts
    mov al, ah
    call put_hex8
    call put_nl

    mov si, k_ebda_zero
    call puts
    mov al, '0'
    add al, bl
    call putc
    call put_nl

    ; 4. Report E820 entries 0 and 1
    xor ebx, ebx
    mov di, 0x6000
    mov edx, 0x534D4150
    mov eax, 0xE820
    mov ecx, 24
    int 0x15
    mov [e820_cont], ebx
    mov si, k_e820_0
    call puts
    call print_e820_entry
    call put_nl

    mov ebx, [e820_cont]
    mov di, 0x6000
    mov edx, 0x534D4150
    mov eax, 0xE820
    mov ecx, 24
    int 0x15
    mov si, k_e820_1
    call puts
    call print_e820_entry
    call put_nl

    ; 5. Exercise INT 15h C207h + IRQ12 (INT 74h) via EBDA
    push cs
    pop es
    mov bx, mouse_cb
    mov ax, 0xC207
    int 0x15
    xor ax, ax
    mov es, ax

    ; Inject 3-byte PS/2 AUX packet (0x09, 0x12, 0x34) through i8042 0xD3
    cli
    mov al, 0xD3
    out 0x64, al
    mov al, 0x09
    out 0x60, al
    int 0x74

    mov al, 0xD3
    out 0x64, al
    mov al, 0x12
    out 0x60, al
    int 0x74

    mov al, 0xD3
    out 0x64, al
    mov al, 0x34
    out 0x60, al
    int 0x74

    mov si, k_mouse_cb
    call puts
    mov ax, [cb_calls]
    call put_hex16
    mov al, ':'
    call putc
    mov ax, [cb_s]
    call put_hex8
    mov al, ':'
    call putc
    mov ax, [cb_x]
    call put_hex8
    mov al, ':'
    call putc
    mov ax, [cb_y]
    call put_hex8
    mov al, ':'
    call putc
    mov ax, [cb_z]
    call put_hex8
    call put_nl

    ; Skip HDD disk checks when booted from CD (DL != 0x80)
    cmp byte [0x0500], 0x80
    jne .finish

    ; 6. INT 13h AH=08h drive parameters on DL=0x80
    mov ah, 0x08
    mov dl, 0x80
    int 0x13
    mov si, k_int13_08
    call puts
    mov ax, cx
    call put_hex16
    mov al, ':'
    call putc
    mov ax, dx
    call put_hex16
    call put_nl

    ; 7. Single-sector CHS read LBA 63 (C=0, H=1, S=1) with ATA sentinel check
    mov al, 0xAA
    mov ah, 0xBB
    mov bl, 0x05
    call ata_poison
    mov word [0x6200], 0
    mov word [0x6202], 0
    mov ax, 0x0201
    mov cx, 0x0001
    mov dx, 0x0180
    mov bx, 0x6200
    int 0x13
    mov si, k_chs63
    call puts
    call print_io_result

    ; 8. Bulk 2-sector CHS read LBA 63..64 (must stay on hypercall fallback!)
    mov al, 0x11
    mov ah, 0x22
    mov bl, 0x03
    call ata_poison
    mov word [0x6200], 0
    mov word [0x6400], 0
    mov ax, 0x0202
    mov cx, 0x0001
    mov dx, 0x0180
    mov bx, 0x6200
    int 0x13
    mov si, k_chs63_bulk
    call puts
    call print_io_result
    mov si, k_chs64_sig
    call puts
    mov eax, [0x6400]
    call put_hex32
    call put_nl

    ; 9. Segment-boundary tests: BX=0xFE00 (fits) vs BX=0xFE01 (crosses -> fallback)
    mov al, 0x33
    mov ah, 0x44
    mov bl, 0x06
    call ata_poison
    mov ax, 0x2000
    mov es, ax
    mov word [es:0xFE00], 0
    mov ax, 0x0201
    mov cx, 0x0001
    mov dx, 0x0180
    mov bx, 0xFE00
    int 0x13
    mov eax, [es:0xFE00]
    mov [0x6200], eax
    xor ax, ax
    mov es, ax
    mov si, k_chs_fe00
    call puts
    call print_io_result

    mov al, 0x33
    mov ah, 0x44
    mov bl, 0x06
    call ata_poison
    mov ax, 0x2000
    mov es, ax
    mov word [es:0xFE01], 0
    mov ax, 0x0201
    mov cx, 0x0001
    mov dx, 0x0180
    mov bx, 0xFE01
    int 0x13
    mov eax, [es:0xFE01]
    mov [0x6200], eax
    xor ax, ax
    mov es, ax
    mov si, k_chs_fe01
    call puts
    call print_io_result

    ; 10. 1008 MiB-specific checks (only if IVT 13h == F000:E200)
    cmp word [0x0502], 0xE200
    jne .finish

    ; 10a. High-cylinder single-sector CHS read: C=1023, H=31, S=63 -> LBA 2064383 (0x1F7FFF)
    mov al, 0x55
    mov ah, 0x66
    mov bl, 0x07
    call ata_poison
    mov dword [0x6200], 0
    mov ax, 0x0201
    mov cx, 0xFFFF                      ; Cyl=1023 (CH=0xFF, CL[7:6]=3), Sec=63 (CL[5:0]=63)
    mov dx, 0x1F80                      ; Head=31, DL=0x80
    mov bx, 0x6200
    int 0x13
    mov si, k_chs_last
    call puts
    call print_io_result

    ; 10b. EDD AH=42h 16-byte DAP count=1 LBA 2064383 -> ATA PIO
    mov al, 0x55
    mov ah, 0x66
    mov bl, 0x07
    call ata_poison
    mov dword [0x6200], 0
    mov ah, 0x42
    mov dl, 0x80
    mov si, dap_last1
    int 0x13
    mov si, k_edd_last
    call puts
    call print_io_result

    ; 10c. EDD AH=42h bulk count=2 LBA 63..64 -> hypercall fallback
    mov al, 0x11
    mov ah, 0x22
    mov bl, 0x03
    call ata_poison
    mov dword [0x6200], 0
    mov dword [0x6400], 0
    mov ah, 0x42
    mov dl, 0x80
    mov si, dap_bulk2
    int 0x13
    mov si, k_edd_bulk
    call puts
    call print_io_result
    mov si, k_edd64_sig
    call puts
    mov eax, [0x6400]
    call put_hex32
    call put_nl

    ; 10d. Out-of-range EDD AH=42h LBA 2064384 -> fallback error CF=1 AH=04, ATA untouched
    mov al, 0x11
    mov ah, 0x22
    mov bl, 0x03
    call ata_poison
    mov ah, 0x42
    mov dl, 0x80
    mov si, dap_oor
    int 0x13
    pushf
    pop bx
    and bx, 1
    mov si, k_edd_oor
    call puts
    mov al, '0'
    add al, bl
    call putc
    mov al, ':'
    call putc
    mov al, ah
    call put_hex8
    mov al, ':'
    call putc
    call print_ata_lba
    call put_nl

.finish:
    mov si, k_done
    call puts
    ; Clean ACPI S5 soft poweroff
    mov dx, 0x0604
    mov ax, 0x3400
    out dx, ax
    hlt

; Far PS/2 mouse callback invoked by int74_entry:
; stack: [bp+0]=bp, [bp+2]=ret_ip, [bp+4]=ret_cs, [bp+6]=Z, [bp+8]=Y, [bp+10]=X, [bp+12]=Status
mouse_cb:
    push bp
    mov bp, sp
    push ds
    xor ax, ax
    mov ds, ax
    inc word [cb_calls]
    mov ax, [bp+12]
    mov [cb_s], ax
    mov ax, [bp+10]
    mov [cb_x], ax
    mov ax, [bp+8]
    mov [cb_y], ax
    mov ax, [bp+6]
    mov [cb_z], ax
    pop ds
    pop bp
    retf

ata_poison:
    ; AL -> 0x1F3, AH -> 0x1F4, BL -> 0x1F5
    push dx
    mov dx, 0x1F3
    out dx, al
    inc dx
    mov al, ah
    out dx, al
    inc dx
    mov al, bl
    out dx, al
    pop dx
    ret

; Prints CF:AH:SIG32:1F3:1F4:1F5:1F6:1F7 and newline.
; Assumes CF and AH come from the preceding INT 13h, and signature is at [0x6200].
print_io_result:
    pushf
    pop bx
    and bx, 1
    push ax
    mov al, '0'
    add al, bl
    call putc
    mov al, ':'
    call putc
    pop ax
    mov al, ah
    call put_hex8
    mov al, ':'
    call putc
    mov eax, [0x6200]
    call put_hex32
    mov al, ':'
    call putc
    call print_ata_lba
    call put_nl
    ret

print_ata_lba:
    mov dx, 0x1F3
    in al, dx
    call put_hex8
    mov al, ':'
    call putc
    mov dx, 0x1F4
    in al, dx
    call put_hex8
    mov al, ':'
    call putc
    mov dx, 0x1F5
    in al, dx
    call put_hex8
    mov al, ':'
    call putc
    mov dx, 0x1F6
    in al, dx
    call put_hex8
    mov al, ':'
    call putc
    mov dx, 0x1F7
    in al, dx
    call put_hex8
    ret

print_e820_entry:
    mov eax, [0x6000]
    call put_hex32
    mov al, ':'
    call putc
    mov eax, [0x6008]
    call put_hex32
    mov al, ':'
    call putc
    mov eax, [0x6010]
    call put_hex32
    ret

cmos_read:
    out 0x70, al
    in al, 0x71
    ret

putc:
    push dx
    mov dx, 0x3F8
    out dx, al
    pop dx
    ret

put_nl:
    mov al, 10
    jmp putc

puts:
    push ax
.lp:
    lodsb
    test al, al
    jz .done
    call putc
    jmp .lp
.done:
    pop ax
    ret

put_nibble:
    and al, 0x0F
    cmp al, 10
    jb .dig
    add al, 'A' - 10
    jmp putc
.dig:
    add al, '0'
    jmp putc

put_hex8:
    push ax
    shr al, 4
    call put_nibble
    pop ax
    push ax
    call put_nibble
    pop ax
    ret

put_hex16:
    push ax
    mov al, ah
    call put_hex8
    pop ax
    jmp put_hex8

put_hex32:
    push eax
    shr eax, 16
    call put_hex16
    pop eax
    jmp put_hex16

; Data
ebda_seg:  dw 0
e820_cont: dd 0
cb_calls:  dw 0
cb_s:      dw 0
cb_x:      dw 0
cb_y:      dw 0
cb_z:      dw 0

dap_last1:
    db 0x10, 0x00
    dw 1
    dw 0x6200, 0x0000
    dd 1024 * 32 * 63 - 1
    dd 0

dap_bulk2:
    db 0x10, 0x00
    dw 2
    dw 0x6200, 0x0000
    dd 63
    dd 0

dap_oor:
    db 0x10, 0x00
    dw 1
    dw 0x6200, 0x0000
    dd 1024 * 32 * 63
    dd 0

k_boot_dl:      db "BOOT_DL=", 0
k_ivt13:        db "IVT13=", 0
k_cmos12:       db "CMOS12=", 0
k_cmos19:       db "CMOS19=", 0
k_cmos39:       db "CMOS39=", 0
k_cmos_tbl:     db "CMOS_TBL=", 0
k_cmos_csum_ok: db "CMOS_CSUM_OK=", 0
k_bda_ebda:     db "BDA_EBDA=", 0
k_bda_ram:      db "BDA_RAM=", 0
k_int12:        db "INT12=", 0
k_int15_c1:     db "INT15_C1=", 0
k_ebda_kb:      db "EBDA_KB=", 0
k_ebda_zero:    db "EBDA_ZERO=", 0
k_e820_0:       db "E820_0=", 0
k_e820_1:       db "E820_1=", 0
k_mouse_cb:     db "MOUSE_CB=", 0
k_int13_08:     db "INT13_08=", 0
k_chs63:        db "CHS63=", 0
k_chs63_bulk:   db "CHS63_BULK=", 0
k_chs64_sig:    db "CHS64_SIG=", 0
k_chs_fe00:     db "CHS_FE00=", 0
k_chs_fe01:     db "CHS_FE01=", 0
k_chs_last:     db "CHS_LAST=", 0
k_edd_last:     db "EDD_LAST=", 0
k_edd_bulk:     db "EDD_BULK=", 0
k_edd64_sig:    db "EDD64_SIG=", 0
k_edd_oor:      db "EDD_OOR=", 0
k_done:         db "PROBE_DONE=1", 10, 0

    times (2048 - ($ - $$)) db 0x00
"""

# Minimal El Torito no-emulation boot image that loads at 0x07C0:0000 (=0000:7C00)
# and jumps directly into the embedded stage2 probe at 0000:8000 (4 sectors = 2048B
# at 0x7C00..0x83FF, or copy stage2 to 0x8000 and jump).
CD_ELTORITO_ASM = r"""
BITS 16
ORG 0x7C00

cd_start:
    cli
    xor ax, ax
    mov ds, ax
    mov es, ax
    mov ss, ax
    mov sp, 0x7C00

    mov [0x0500], dl
    mov ax, [0x004C]
    mov [0x0502], ax
    mov ax, [0x004E]
    mov [0x0504], ax

    ; Copy 2048-byte stage2 payload from 0x7E00..0x85FF to 0x8000..0x87FF
    ; backwards to avoid overlap.
    mov si, 0x85FE
    mov di, 0x87FE
    mov cx, 1024
    std
    rep movsw
    cld
    jmp 0x0000:0x8000

    times (512 - ($ - $$)) db 0x00
"""


def _nasm_bin(nasm: str, src_text: str, scratch: Path, name: str) -> bytes:
    src = scratch / f"{name}.asm"
    out = scratch / f"{name}.bin"
    src.write_text(src_text, encoding="utf-8", newline="\n")
    subprocess.run([nasm, "-f", "bin", "-Werror", "-o", str(out), str(src)], check=True)
    return out.read_bytes()


def _build_hdd_image(
    path: Path, size_bytes: int, mbr_code: bytes, stage2: bytes, end_head: int
) -> None:
    assert len(mbr_code) == 446
    assert len(stage2) == 2048
    total_secs = size_bytes // 512
    part_secs = total_secs - 63
    # Primary active FAT16 partition at LBA 63 with explicit end_head and end_sec=63.
    part0 = struct.pack(
        "<BBBBBBBBII",
        0x80,       # bootable
        1,          # start head
        1,          # start sector
        0,          # start cylinder
        0x06,       # FAT16B
        end_head,   # end head (31 -> 32h, 15 -> 16h)
        0xFF,       # end sector 63 | cyl high bits
        0xFF,       # end cyl low
        63,         # start LBA
        part_secs,  # sector count
    )
    mbr = mbr_code + part0 + bytes(48) + b"\x55\xAA"
    assert len(mbr) == 512

    sec63 = b"SEC0" + bytes(range(256)) + bytes(range(252))
    sec64 = b"SEC1" + bytes(reversed(range(256))) + bytes(range(252))
    sec_last = b"LAST" + bytes(508)

    with path.open("wb") as f:
        f.truncate(size_bytes)
        f.seek(0)
        f.write(mbr)
        f.write(stage2)
        f.seek(63 * 512)
        f.write(sec63)
        f.write(sec64)
        if size_bytes == HDD_1008_BYTES:
            f.seek(LAST_1008_LBA * 512)
            f.write(sec_last)


def _build_eltorito_iso(path: Path, cd_stub: bytes, stage2: bytes) -> None:
    assert len(cd_stub) == 512
    assert len(stage2) == 2048
    boot_img = cd_stub + stage2  # 2560 bytes = 5 x 512B sectors
    boot_sectors_512 = len(boot_img) // 512
    iso_sectors = 32  # 64 KiB minimal ISO-9660 + El Torito
    buf = bytearray(iso_sectors * 2048)

    # Sector 16: Primary Volume Descriptor
    pvd = 16 * 2048
    buf[pvd] = 0x01
    buf[pvd + 1 : pvd + 6] = b"CD001"
    buf[pvd + 6] = 0x01
    struct.pack_into("<I", buf, pvd + 80, iso_sectors)
    struct.pack_into(">I", buf, pvd + 84, iso_sectors)
    struct.pack_into("<H", buf, pvd + 128, 2048)
    struct.pack_into(">H", buf, pvd + 130, 2048)

    # Sector 17: El Torito Boot Record Volume Descriptor -> catalog at LBA 19
    br = 17 * 2048
    buf[br] = 0x00
    buf[br + 1 : br + 6] = b"CD001"
    buf[br + 6] = 0x01
    buf[br + 7 : br + 39] = b"EL TORITO SPECIFICATION".ljust(32, b"\x00")
    struct.pack_into("<I", buf, br + 71, 19)

    # Sector 18: Volume Descriptor Set Terminator
    term = 18 * 2048
    buf[term] = 0xFF
    buf[term + 1 : term + 6] = b"CD001"
    buf[term + 6] = 0x01

    # Sector 19: El Torito Boot Catalog (validation + initial/default entry)
    cat = 19 * 2048
    val = bytearray(32)
    val[0] = 0x01  # header ID
    val[1] = 0x00  # x86
    val[30] = 0x55
    val[31] = 0xAA
    words = struct.unpack("<16H", val)
    csum = (-sum(words)) & 0xFFFF
    struct.pack_into("<H", val, 28, csum)
    buf[cat : cat + 32] = val

    # Initial/Default Entry: bootable 0x88, media=0 (no emulation), load_seg=0x07C0,
    # sector_count=boot_sectors_512, load_rba=20.
    ent = bytearray(32)
    ent[0] = 0x88
    ent[1] = 0x00
    struct.pack_into("<H", ent, 2, 0x07C0)
    struct.pack_into("<H", ent, 6, boot_sectors_512)
    struct.pack_into("<I", ent, 8, 20)
    buf[cat + 32 : cat + 64] = ent

    # Sector 20..21: boot image
    buf[20 * 2048 : 20 * 2048 + len(boot_img)] = boot_img
    path.write_bytes(buf)


def _compile_host(clang: str, csm_dir: Path, out_bin: Path) -> None:
    cmd = [
        clang,
        "-O2",
        "-DAURORA_CSM_HOST",
        "-DAURORA_CSM_ENABLE_PCNET",
        "-I",
        str(csm_dir),
        *[str(csm_dir / src) for src in HOST_SOURCES],
        "-lpthread",
        "-lm",
        "-o",
        str(out_bin),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"clang build failed for {out_bin.name}:\n{res.stderr}")


def _run_probe(
    host_bin: Path,
    scratch: Path,
    name: str,
    *,
    hdd: Path | None = None,
    iso: Path | None = None,
    boot_order: str = "hdd",
) -> dict[str, str]:
    serial_path = scratch / f"{name}.serial"
    cmd = [
        str(host_bin),
        "--mode",
        "bios",
        "--boot-order",
        boot_order,
        "--cpus",
        "1",
        "--ram",
        "128",
        "--no-jit",
        "--no-periph",
        "--max-secs",
        "15",
        "--serial",
        str(serial_path),
    ]
    if hdd is not None:
        cmd.extend(["--hdd-cow", str(hdd)])
    if iso is not None:
        cmd.extend(["--iso", str(iso)])
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    serial = serial_path.read_text(encoding="ascii", errors="replace") if serial_path.exists() else ""
    if res.returncode != 0:
        raise RuntimeError(
            f"host run {name} failed (rc={res.returncode})\nserial:\n{serial}\nstderr:\n{res.stderr[-1000:]}"
        )
    kv: dict[str, str] = {}
    for line in serial.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            kv[k.strip()] = v.strip()
    if kv.get("PROBE_DONE") != "1":
        raise RuntimeError(
            f"host run {name} did not finish cleanly:\nserial:\n{serial}\nstderr:\n{res.stderr[-1000:]}"
        )
    return kv


def _compare_dirs(a: Path, b: Path) -> list[str]:
    diffs: list[str] = []
    af = sorted(p.relative_to(a) for p in a.rglob("*") if p.is_file())
    bf = sorted(p.relative_to(b) for p in b.rglob("*") if p.is_file())
    if af != bf:
        diffs.append(f"file list mismatch: {sorted(str(x) for x in set(af) ^ set(bf))}")
    for rel in af:
        if (a / rel).read_bytes() != (b / rel).read_bytes():
            diffs.append(f"content differs: {rel}")
    return diffs


def _dir_digests(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _check_fail_closed(src_csm: Path, mu_root: Path | None, scratch: Path) -> dict[str, bool]:
    checks: dict[str, bool] = {}

    # 1. Invalid edition names must fail without mutating anything.
    probe = scratch / "neg_edition"
    shutil.copytree(src_csm, probe)
    before = _dir_digests(probe)
    for bad in ("98", "98fe", "win95", "win98", "winme", "98SE", ""):
        try:
            disk.apply(probe, bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"edition {bad!r} should have been rejected")
    assert _dir_digests(probe) == before
    checks["reject_unknown_editions"] = True

    # 2. Pre-volatile AuroraCsm (missing int74_entry / CsmBiosRead) must fail closed.
    pre_vol = scratch / "neg_pre_volatile"
    if mu_root is not None and (mu_root / ".git").exists():
        # Archive the pinned pre-volatile commit (or HEAD if pre-volatile) cleanly.
        pre_vol.mkdir()
        rel_csm = "Silicon/Apple/AppleSiliconPkg/Application/AuroraCsm"
        ref = "b74d4ae8663e7285572f005f0f6b9e4f8d8c3594"
        check_ref = subprocess.run(
            ["git", "-C", str(mu_root), "cat-file", "-e", f"{ref}^{{commit}}"],
            capture_output=True,
            check=False,
        )
        if check_ref.returncode == 0:
            tar_bytes = subprocess.check_output(
                ["git", "-C", str(mu_root), "archive", "--format=tar", ref, rel_csm]
            )
            import io
            import tarfile

            with tarfile.open(fileobj=io.BytesIO(tar_bytes)) as tf:
                tf.extractall(pre_vol, filter="data")
            stock_copy = pre_vol / rel_csm
        else:
            shutil.copytree(src_csm, pre_vol / "csm")
            stock_copy = pre_vol / "csm"
            bc = stock_copy / "AuroraCsmBios.c"
            bc.write_text(
                bc.read_text(encoding="utf-8").replace(
                    "BiosSetIvt(M, 0x74u, 0xF000u, CSM_BIOSROM_INT74_ENTRY);", ""
                ),
                encoding="utf-8",
            )
    else:
        shutil.copytree(src_csm, pre_vol)
        stock_copy = pre_vol
        bc = stock_copy / "AuroraCsmBios.c"
        bc.write_text(
            bc.read_text(encoding="utf-8").replace(
                "BiosSetIvt(M, 0x74u, 0xF000u, CSM_BIOSROM_INT74_ENTRY);", ""
            ),
            encoding="utf-8",
        )
    before_stock = _dir_digests(stock_copy)
    for ed in disk.EDITIONS:
        try:
            disk.apply(stock_copy, ed)
        except ValueError:
            pass
        else:
            raise AssertionError(f"pre-volatile tree should fail for {ed}")
    assert _dir_digests(stock_copy) == before_stock
    checks["reject_pre_volatile_tree"] = True

    # 3. Desynced AuroraCsmBiosRom.h (stale ROM bytes) must fail with zero writes.
    desync = scratch / "neg_desync"
    shutil.copytree(src_csm, desync)
    rom_h = desync / "AuroraCsmBiosRom.h"
    # Flip a NOP byte at 0xE200 and adjust checksum in header only so header
    # checksum stays valid but no longer matches roms/csm_bios.asm.
    rom_txt = rom_h.read_text(encoding="utf-8")
    idx = rom_txt.index("0x90, 0x90, 0x90, 0x90")
    rom_h.write_text(rom_txt[:idx] + "0x91" + rom_txt[idx + 4 :], encoding="utf-8")
    before_desync = _dir_digests(desync)
    for ed in ("98se", "me"):
        try:
            disk.apply(desync, ed)
        except ValueError:
            pass
        else:
            raise AssertionError(f"desynced BIOS ROM header should fail for {ed}")
    assert _dir_digests(desync) == before_desync
    checks["reject_desynced_bios_rom_header"] = True

    # 4. Symlinked directory and symlinked target file must fail closed.
    sym_dir = scratch / "neg_symlink_dir"
    sym_dir.symlink_to(probe)
    try:
        disk.apply(sym_dir, "95")
    except ValueError:
        pass
    else:
        raise AssertionError("symlinked csm dir should fail")

    sym_file_dir = scratch / "neg_symlink_file"
    shutil.copytree(src_csm, sym_file_dir)
    (sym_file_dir / "AuroraCsmBios.c").unlink()
    (sym_file_dir / "AuroraCsmBios.c").symlink_to(probe / "AuroraCsmBios.c")
    try:
        disk.apply(sym_file_dir, "98se")
    except ValueError:
        pass
    else:
        raise AssertionError("symlinked AuroraCsmBios.c should fail")
    checks["reject_symlinks"] = True

    # 5. Re-application onto an already-patched 98se/me directory must fail closed.
    for first in ("98se", "me"):
        reapply = scratch / f"neg_reapply_{first}"
        shutil.copytree(src_csm, reapply)
        disk.apply(reapply, first)
        before_re = _dir_digests(reapply)
        for second in disk.EDITIONS:
            try:
                disk.apply(reapply, second)
            except ValueError:
                pass
            else:
                raise AssertionError(f"re-apply {second} after {first} should fail")
        assert _dir_digests(reapply) == before_re
    checks["reject_reapplication"] = True

    return checks


def _check_glass9x_parity(src_csm: Path, glass9x: Path, scratch: Path) -> dict[str, bool]:
    results: dict[str, bool] = {}
    win9x = glass9x / "patches/win9x"
    radio = glass9x / "patches/win95/radio"
    restart = glass9x / "patches/win95/restart-power.patch"

    for ed in disk.EDITIONS:
        a = scratch / f"parity_full_new_{ed}"
        b = scratch / f"parity_full_ref_{ed}"
        shutil.copytree(src_csm, a)
        shutil.copytree(src_csm, b)
        disk.apply(a, ed)
        if ed == "me":
            subprocess.run(["git", "apply", str(win9x / "me-ebda.patch")], cwd=b, check=True)
        if ed in ("98se", "me"):
            subprocess.run([sys.executable, "-B", str(win9x / "ide_rom.py"), str(b)], check=True)
        diffs = _compare_dirs(a, b)
        if diffs:
            raise AssertionError(f"full parity mismatch for {ed}: {diffs}")
        results[f"full_export_{ed}_zero_diff"] = True

    for ed in disk.EDITIONS:
        a = scratch / f"parity_radio_new_{ed}"
        b = scratch / f"parity_radio_ref_{ed}"
        for ov in (a, b):
            ov.mkdir()
            for name in (
                "AuroraCsm.inf",
                "AuroraCsmBios.c",
                "AuroraCsmDevices.c",
                "AuroraCsmMachine.h",
                "AuroraCsmUefiHost.c",
            ):
                shutil.copyfile(src_csm / name, ov / name)
            subprocess.run(["git", "apply", str(radio / "csm.patch")], cwd=ov, check=True)
            subprocess.run(["git", "apply", str(restart)], cwd=ov, check=True)
            if ed != "95":
                (ov / "roms").mkdir()
                for name in ("AuroraCsmBiosRom.h", "roms/csm_bios.asm"):
                    shutil.copyfile(src_csm / name, ov / name)
        disk.apply(a, ed)
        if ed == "me":
            subprocess.run(["git", "apply", str(win9x / "me-ebda.patch")], cwd=b, check=True)
        if ed in ("98se", "me"):
            subprocess.run([sys.executable, "-B", str(win9x / "ide_rom.py"), str(b)], check=True)
        diffs = _compare_dirs(a, b)
        if diffs:
            raise AssertionError(f"radio overlay parity mismatch for {ed}: {diffs}")
        results[f"radio_overlay_{ed}_zero_diff"] = True

    return results


def _assert_ebda(kv: dict[str, str], *, is_me: bool) -> None:
    if is_me:
        assert kv["BDA_EBDA"] == "9F00", kv
        assert kv["BDA_RAM"] == "027C", kv   # 636 KiB
        assert kv["INT12"] == "027C", kv
        assert kv["INT15_C1"] == "9F00", kv
        assert kv["EBDA_KB"] == "04", kv
        assert kv["EBDA_ZERO"] == "1", kv
        assert kv["E820_0"] == "00000000:0009F000:00000001", kv
        assert kv["E820_1"] == "0009F000:00001000:00000002", kv
    else:
        assert kv["BDA_EBDA"] == "9FC0", kv
        assert kv["BDA_RAM"] == "027F", kv   # 639 KiB
        assert kv["INT12"] == "027F", kv
        assert kv["INT15_C1"] == "9FC0", kv
        assert kv["EBDA_KB"] == "01", kv
        assert kv["EBDA_ZERO"] == "1", kv
        assert kv["E820_0"] == "00000000:0009FC00:00000001", kv
        assert kv["E820_1"] == "0009FC00:00000400:00000002", kv
    # IRQ12 PS/2 mouse callback must deliver all 3 bytes + Z=0 via the active EBDA.
    assert kv["MOUSE_CB"] == "0001:09:12:34:00", kv


def _assert_ide_active(kv: dict[str, str]) -> None:
    assert kv["IVT13"] == "F000:E200", kv
    assert kv["CMOS12"] == "F0", kv
    assert kv["CMOS19"] == "2F", kv  # 47
    assert kv["CMOS39"] == "01", kv
    assert kv["CMOS_TBL"] == "000810FFFFC8FF073F", kv
    assert kv["CMOS_CSUM_OK"] == "1", kv
    assert kv["INT13_08"] == "FFFF:1F01", kv  # 1024c/32h/63s, 1 drive
    # Single-sector CHS LBA 63 -> "SEC0" (0x30434553 LE) through ATA PIO (1F3=3F, 1F6=E0, 1F7=50)
    assert kv["CHS63"] == "0:00:30434553:3F:00:00:E0:50", kv
    # Bulk 2-sector CHS -> fallback (ATA stays poisoned 11:22:03), reads SEC0 + SEC1
    assert kv["CHS63_BULK"].startswith("0:00:30434553:11:22:03:"), kv
    assert kv["CHS64_SIG"] == "31434553", kv
    # Segment boundary: BX=0xFE00 -> ATA PIO; BX=0xFE01 -> hypercall fallback
    assert kv["CHS_FE00"] == "0:00:30434553:3F:00:00:E0:50", kv
    assert kv["CHS_FE01"].startswith("0:00:30434553:33:44:06:"), kv
    # High cylinder C=1023/H=31/S=63 (LBA 0x1F7FFF) -> "LAST" (0x5453414C LE) via ATA PIO
    assert kv["CHS_LAST"] == "0:00:5453414C:FF:7F:1F:E0:50", kv
    # EDD 16-byte DAP count=1 LBA 0x1F7FFF -> "LAST" via ATA PIO
    assert kv["EDD_LAST"] == "0:00:5453414C:FF:7F:1F:E0:50", kv
    # EDD bulk count=2 -> fallback (ATA stays poisoned 11:22:03)
    assert kv["EDD_BULK"].startswith("0:00:30434553:11:22:03:"), kv
    assert kv["EDD64_SIG"] == "31434553", kv
    # EDD out-of-range LBA 2064384 -> fallback error CF=1 AH=04, ATA stays 11:22:03
    assert kv["EDD_OOR"].startswith("1:04:11:22:03:"), kv


def _assert_ide_inactive(kv: dict[str, str], *, is_hdd: bool) -> None:
    assert kv["IVT13"] == "F000:E0C0", kv
    assert kv["CMOS12"] == "00", kv
    assert kv["CMOS19"] == "00", kv
    assert kv["CMOS39"] == "00", kv
    if is_hdd:
        # Single-sector CHS LBA 63 must stay on hypercall path (ATA stays poisoned AA:BB:05)
        assert kv["CHS63"].startswith("0:00:30434553:AA:BB:05:"), kv
        assert kv["CHS63_BULK"].startswith("0:00:30434553:11:22:03:"), kv
        assert kv["CHS64_SIG"] == "31434553", kv


def run_e2e(
    csm_source: Path,
    *,
    mu_root: Path | None,
    glass9x: Path | None,
    nasm: str,
    clang: str,
    report_path: Path | None,
) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="legacy-csm-e2e-") as tmp:
        scratch = Path(tmp)

        fail_closed = _check_fail_closed(csm_source, mu_root, scratch)
        parity = _check_glass9x_parity(csm_source, glass9x, scratch) if glass9x else None

        # Assemble real-mode probe fixtures once.
        mbr_code = _nasm_bin(nasm, MBR_LOADER_ASM, scratch, "mbr")
        stage2 = _nasm_bin(nasm, STAGE2_PROBE_ASM, scratch, "stage2")
        cd_stub = _nasm_bin(nasm, CD_ELTORITO_ASM, scratch, "cd_stub")

        hdd_1008_32h = scratch / "hdd_1008_32h.img"
        hdd_504_16h = scratch / "hdd_504_16h.img"
        hdd_1008_16h = scratch / "hdd_1008_16h.img"
        cd_iso = scratch / "cd_eltorito.iso"

        _build_hdd_image(hdd_1008_32h, HDD_1008_BYTES, mbr_code, stage2, end_head=31)
        _build_hdd_image(hdd_504_16h, HDD_504_BYTES, mbr_code, stage2, end_head=15)
        _build_hdd_image(hdd_1008_16h, HDD_1008_BYTES, mbr_code, stage2, end_head=15)
        _build_eltorito_iso(cd_iso, cd_stub, stage2)

        profiles: dict[str, dict[str, object]] = {}
        host_runs: dict[str, dict[str, str]] = {}

        for ed in disk.EDITIONS:
            ed_csm = scratch / f"csm_{ed}"
            shutil.copytree(csm_source, ed_csm)
            # Exercise the CLI interface as well as apply().
            cli = subprocess.run(
                [sys.executable, "-B", str(HERE / "disk.py"), str(ed_csm), "--edition", ed, "--nasm", nasm, "--json"],
                capture_output=True,
                text=True,
                check=True,
            )
            profiles[ed] = json.loads(cli.stdout)
            host_bin = scratch / f"aurora_csm_host_{ed}"
            _compile_host(clang, ed_csm, host_bin)

            is_me = ed == "me"

            # Boot 1: 504 MiB HDD (16x63) — IDE profile must stay inactive for all editions.
            kv_504 = _run_probe(host_bin, scratch, f"{ed}_hdd504", hdd=hdd_504_16h)
            _assert_ebda(kv_504, is_me=is_me)
            _assert_ide_inactive(kv_504, is_hdd=True)
            host_runs[f"{ed}_hdd_504m_16h"] = kv_504

            # Boot 2: 1008 MiB HDD (32x63) — IDE active on 98se/me, inactive on 95.
            kv_1008 = _run_probe(host_bin, scratch, f"{ed}_hdd1008_32h", hdd=hdd_1008_32h)
            _assert_ebda(kv_1008, is_me=is_me)
            if ed == "95":
                _assert_ide_inactive(kv_1008, is_hdd=True)
            else:
                _assert_ide_active(kv_1008)
            host_runs[f"{ed}_hdd_1008m_32h"] = kv_1008

            if ed in ("98se", "me"):
                # Boot 3: 1008 MiB HDD with mismatched 16-head MBR -> guard keeps stock path.
                kv_16h = _run_probe(host_bin, scratch, f"{ed}_hdd1008_16h", hdd=hdd_1008_16h)
                _assert_ebda(kv_16h, is_me=is_me)
                _assert_ide_inactive(kv_16h, is_hdd=True)
                host_runs[f"{ed}_hdd_1008m_16h_guard"] = kv_16h

                # Boot 4: El Torito CD boot with 1008 MiB HDD attached -> guard keeps stock path.
                kv_cd = _run_probe(
                    host_bin,
                    scratch,
                    f"{ed}_eltorito_cd",
                    hdd=hdd_1008_32h,
                    iso=cd_iso,
                    boot_order="iso",
                )
                _assert_ebda(kv_cd, is_me=is_me)
                _assert_ide_inactive(kv_cd, is_hdd=False)
                host_runs[f"{ed}_eltorito_cd_guard"] = kv_cd

    report: dict[str, object] = {
        "result": "PASS",
        "qualification": "host-emulated",
        "editions_verified": list(disk.EDITIONS),
        "fail_closed_checks": fail_closed,
        "glass9x_overlay_parity": parity,
        "profiles": profiles,
        "host_emulator_runs": host_runs,
        "gaps": [
            "Host-emulated verification only; physical J516c hardware and retail Windows 98 SE / Me desktop boots are not executed here.",
            "Only the 1008 MiB (32x63 logical / 2048x16x63 ATA) primary-master disk profile is enabled; other sizes/geometries stay on the stock BIOS path.",
            "IDE transfers use PIO only; Bus Master IDE DMA remains unqualified.",
            "Windows 98 First Edition ('98fe') is intentionally rejected.",
            "Host UEFI glue (win98.hdd/winme.hdd, DirtyMiB[1008], 768 MiB RAM, radio/panel overlays) stays outside disk.py.",
        ],
    }
    if report_path is not None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--csm",
        type=Path,
        required=True,
        help="Path to a post-volatile disposable AuroraCsm directory (read-only input)",
    )
    parser.add_argument(
        "--mu",
        type=Path,
        default=None,
        help="Optional Mu repository root to also verify stock pre-volatile rejection",
    )
    parser.add_argument(
        "--compare-glass9x",
        type=Path,
        default=None,
        help="Optional Glass9x repository root to verify 0-byte overlay parity",
    )
    parser.add_argument("--nasm", default=os.environ.get("NASM", "nasm"))
    parser.add_argument("--clang", default=os.environ.get("CC", "clang"))
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="Optional output path for the sanitized JSON verification artifact",
    )
    args = parser.parse_args(argv)
    report = run_e2e(
        args.csm.resolve(),
        mu_root=args.mu.resolve() if args.mu else None,
        glass9x=args.compare_glass9x.resolve() if args.compare_glass9x else None,
        nasm=args.nasm,
        clang=args.clang,
        report_path=args.report.resolve() if args.report else None,
    )
    print(
        f"PASS: {len(report['host_emulator_runs'])} host emulator boots, "
        f"{len(report['fail_closed_checks'])} fail-closed checks"
        + (
            f", {len(report['glass9x_overlay_parity'])} Glass9x parity checks"
            if report["glass9x_overlay_parity"]
            else ""
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
