# SPDX-License-Identifier: MIT
"""Build the opt-in RAM-only profile inside a fresh git archive."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CSM = Path("Silicon/Apple/AppleSiliconPkg/Application/AuroraCsm")
EDITIONS = {"win95": "95", "win98": "98se", "winme": "me", "nt5": None}


def verify_rom(name, asm):
    """A profile may change BIOS offsets. Reject stale embedded arrays."""
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / "rom.bin"
        subprocess.run(["nasm", "-f", "bin", "-o", binary, ROOT / CSM / "roms" / asm], check=True)
        rom = binary.read_bytes()
    header = (ROOT / CSM / f"AuroraCsm{name}Rom.h").read_text()
    start = header.index("{", header.index(f"gAuroraCsm{name}Rom[")) + 1
    values = re.findall(r"0x([0-9a-fA-F]{2})\b", header[start:header.index("};", start)])
    if len(rom) != 8192 or sum(rom) % 256 or bytes.fromhex("".join(values)) != rom:
        raise ValueError(f"{name} ROM checksum, size or assembled image mismatch")
    if name == "Vga" and rom[0xeef:0xef7] != bytes.fromhex("00ffffffffffff00"):
        raise ValueError("unexpected VGA EDID location")


def prepare(pin, target, guest):
    if target != "j516c" or guest not in EDITIONS or not re.fullmatch("[a-f0-9]{40}", pin):
        raise ValueError("unsupported legacy desktop target, guest or revision")
    if (ROOT / ".git").exists() or (ROOT / "source.json").exists() or (ROOT / "Platform").exists():
        raise ValueError("expected a fresh, partial Mu archive outside a checkout")
    patch = HERE / "volatile.patch"
    subprocess.run(["git", "apply", "--whitespace=error", patch], cwd=ROOT, check=True)
    if EDITIONS[guest]:
        # The Win9x display driver uses the virtual VGA registers from
        # 16-bit protected mode. Preserve the normal I/O bitmap on NT.
        subprocess.run(["git", "apply", "--whitespace=error", HERE / "win9x/vga.patch"],
                       cwd=ROOT, check=True)
        from win9x.disk import apply
        apply(ROOT / CSM, EDITIONS[guest])
    verify_rom("Bios", "csm_bios.asm")
    verify_rom("Vga", "csm_vgabios.asm")
    files = {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
             for p in sorted(ROOT.rglob("*")) if p.is_file()}
    manifest = dict(schema=1, target=target, guest=guest, mu=pin, csm=str(CSM),
                    files=files, patch=sha256(patch.read_bytes()).hexdigest())
    (ROOT / "source.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    prepare(*sys.argv[1:])
