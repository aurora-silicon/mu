# Opt-in Win9x Legacy CSM Disk, CMOS, and EBDA Profile

`disk.py` provides an opt-in profile for a fresh, disposable post-`volatile.patch`
`AuroraCsm` directory so Windows 98 SE and Windows Me guests can start the inbox
protected-mode IDE driver (`ESDI_506.PDR` / `IOS.VXD`) and, on Windows Me, boot
with a page-aligned EBDA for `EBIOS`.

The checked-in `Silicon/Apple/AppleSiliconPkg/Application/AuroraCsm` sources are
not modified by this tool.

## Prerequisites

- A fresh, disposable `AuroraCsm` directory with `volatile.patch` and its
  post-volatile BIOS ROM array rebuild already applied (so `roms/csm_bios.asm`
  contains `int74_entry` and assembles byte-for-byte to `gAuroraCsmBiosRom` in
  `AuroraCsmBiosRom.h`).
- `nasm` on `PATH` (or `$NASM` / `--nasm`) for `'98se'` and `'me'`.

## Usage

Python API:

```python
from pathlib import Path
from disk import apply

summary = apply(Path("/path/to/disposable/AuroraCsm"), "98se")  # or "95", "me"
```

CLI:

```sh
python3 -B Tools/LegacyCsm/win9x/disk.py /path/to/disposable/AuroraCsm --edition 98se --json
```

## Edition Boundaries

| Edition | `AuroraCsmMachine.h` (EBDA) | `AuroraCsmBios.c` | `roms/csm_bios.asm` & `AuroraCsmBiosRom.h` |
| --- | --- | --- | --- |
| `'95'` | Unchanged (`0x9FC00`, 1 KiB) | Unchanged | Unchanged (zero files modified) |
| `'98se'` | Unchanged (`0x9FC00`, 1 KiB) | Adds `BiosInstallIdeDisk` + call in `CsmBiosPrepareBoot` | Adds `int13_ide` at `F000:E200`, recalculates checksum, regenerates `gAuroraCsmBiosRom` via NASM |
| `'me'` | 4 KiB page-aligned EBDA (`0x9F000`, 636 KiB base RAM) | Dynamic BDA base RAM, 4 KiB EBDA init, 4 KiB E820 entry + `BiosInstallIdeDisk` | Updates `int74_entry` to read BDA `[0x040E]`, adds `int13_ide` at `F000:E200`, recalculates checksum, regenerates `gAuroraCsmBiosRom` via NASM |

All other edition names (including `'98'` / `'98fe'`) are rejected fail-closed
with `ValueError`. All edits and NASM layout/checksum checks complete in memory
and a temporary scratch directory before any file in `csm` is written.

### Runtime Guards

- `BiosInstallIdeDisk` activates CMOS user type 47 (`2048/16/63` ATA geometry,
  CMOS `0x12=0xF0`, `0x19=47`, `0x1B..0x23`, checksum `0x2E..0x2F`, `0x39=1`)
  and points IVT `0x13` to `F000:E200` **only** when `!M->Bios.BootFromCd`,
  `HddSizeBytes == 1008 MiB`, and `BiosComputeHddChs` reports `32` heads and
  `63` sectors per track.
- `int13_ide` routes only single-sector primary-master (`DL=0x80`) reads
  (`AH=02h AL=01h` with `DH<32`, `CL&63!=0`, `BX<=0xFE00`, and 16-byte `AH=42h`
  with count `1`, offset `<=0xFE00`, `LBA < 1024*32*63`) through ATA PIO
  (`0x1F0..0x1F7`, `READ SECTORS 0x20`). Other drives, bulk transfers, writes,
  flat-address DAPs, segment-wrapping buffers, and out-of-range calls fall back
  to the stock `int13_entry` hypercall handler.

## Host End-to-End Verification

Run the repeatable host E2E harness against a disposable post-volatile
`AuroraCsm` directory (requires `clang` and `nasm`):

```sh
python3 -B Tools/LegacyCsm/win9x/verify_e2e.py \
  --csm /path/to/disposable/AuroraCsm \
  --report /path/to/private/report.json
```

This checks fail-closed rejections, regenerates the `95`/`98se`/`me` profiles,
compiles native `AuroraCsmHostMain` binaries for all three editions, and boots a
real-mode x86 probe across positive and negative disk/CD fixtures.

## Known Gaps and Qualification Limits

- **Host-emulated vs. physical hardware**: `verify_e2e.py` proves profile
  generation, NASM ROM layout/checksum integrity, CMOS/EBDA/E820/IVT state,
  real-mode `int13_ide` ATA PIO correlation/fallbacks, and `int74_entry` BDA
  EBDA callback delivery under the host interpreter. It does **not** boot retail
  Windows 98 SE or Windows Me kernels or qualify physical Mac hardware.
- **Fixed disk profile**: Only the exact 1008 MiB (`32x63` logical / `2048x16x63`
  ATA) primary-master HDD layout is handled. Larger disks, FAT32 layouts, and
  secondary drives remain on the stock path.
- **PIO only**: Bus Master IDE DMA (`0xC8`/`0xCA`) is not enabled or qualified
  by this profile.
- **EDD `AH=48h` CHS fields**: Stock `AuroraCsmBios.c` continues to report
  `1024/16/63` in `INT 13h AH=48h` (while `TotalSecs`, `AH=08h`, and ATA
  `IDENTIFY` report the actual geometry); only `AH=02h`/`AH=42h` correlation and
  CMOS type 47 are modified here.
- **Windows 98 FE excluded**: `'98fe'` is intentionally unsupported.
- **Host/UEFI glue out of scope**: Disk naming (`win98.hdd`/`winme.hdd`),
  `DirtyMiB[1008]`, 768 MiB RAM overrides, and radio/graphics/panel overlays stay
  in the downstream consumer (`Glass9x`), not in `disk.py`.
