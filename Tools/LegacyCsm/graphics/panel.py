# SPDX-License-Identifier: MIT
"""Link a portable Glass display session and board panel bridge into a private AuroraCsm overlay."""
from __future__ import annotations

import argparse
from collections.abc import Iterable, Mapping
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Any

HERE = Path(__file__).resolve().parent
EXPORT_ROOT = HERE.parents[2]

GROUPS: dict[str, str] = {
    "common/display": "DisplayDirectSession DisplayDirectScanout DisplayDirect DisplayMode",
    "common/dcp": "DcpRtkitTransport DcpAfkTransport DcpDcpep DcpDcpepRuntime DcpIomfb DcpIomfbV26Client DcpIomfbV26 DcpIomfbV27 DcpSystemV26",
    "drivers/AppleDart": "Dart DartHandoff DartT8110HandoffMmio",
    "drivers/AppleRtkit": "Asc Rtkit RtkitRuntime Afk AfkRuntime",
}

DEFAULT_SHADOW_WIDTH = 3456
DEFAULT_SHADOW_HEIGHT = 2234


class UsageError(ValueError):
    """Caller-supplied path or precondition error."""


def replace(text: str, key: str, new: str) -> str:
    if text.count(key) != 1:
        raise ValueError("unexpected source near " + key[:45])
    return text.replace(key, new)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _resolve_tool(env_name: str, default: str) -> str:
    val = os.environ.get(env_name)
    if val:
        return val
    found = shutil.which(default)
    if found:
        return found
    brew = Path("/opt/homebrew/opt/llvm/bin") / default
    return str(brew) if brew.is_file() and os.access(brew, os.X_OK) else default


def _require_regular_file(path: Path, label: str) -> Path:
    if path.is_symlink() or not path.is_file():
        raise UsageError(f"expected a regular file for {label}: {path}")
    return path


def _require_dir(path: Path, label: str) -> Path:
    if path.is_symlink() or not path.is_dir():
        raise UsageError(f"expected a directory for {label}: {path}")
    return path


def add_common_args(parser: argparse.ArgumentParser) -> None:
    """Register the shared positional and optional arguments for downstream panel wrappers."""
    for arg in ("glass", "overlay", "out"):
        parser.add_argument(arg, type=Path)
    parser.add_argument(
        "--exercise",
        action="store_true",
        help="measure panel swaps and restore brightness",
    )
    parser.add_argument("--csm", type=Path, required=True)
    parser.add_argument("--core", type=Path, required=True)


def build(
    glass: Path,
    overlay: Path,
    out: Path,
    *,
    board_dir: Path,
    csm: Path,
    core: Path,
    device: Any = None,
    exercise: bool = False,
    forbidden_roots: Iterable[Path] = (),
    extra_sources: Iterable[Path] | None = None,
    shadow_width: int = DEFAULT_SHADOW_WIDTH,
    shadow_height: int = DEFAULT_SHADOW_HEIGHT,
    groups: Mapping[str, str] = GROUPS,
) -> dict[str, Any]:
    """Compile and attach a downstream board panel bridge onto a staged AuroraCsm overlay."""
    if shadow_width <= 0 or shadow_height <= 0:
        raise UsageError("shadow dimensions must be positive")
    glass_path = _require_dir(Path(glass), "glass")
    overlay_path = _require_dir(Path(overlay), "overlay")
    board_path = _require_dir(Path(board_dir), "board_dir")
    csm_path = _require_dir(Path(csm), "csm")
    core_path = _require_regular_file(Path(core), "core")
    out_path = Path(out)

    glass_dir = glass_path.resolve()
    src = overlay_path.resolve()
    board_root = board_path.resolve()
    csm_dir = csm_path.resolve()
    out_dir = out_path.resolve()

    roots = (
        src,
        glass_dir,
        board_root,
        csm_dir,
        EXPORT_ROOT,
        *(Path(r).resolve() for r in forbidden_roots),
    )
    if out_path.is_symlink() or out_dir.exists() or any(out_dir.is_relative_to(r) for r in roots):
        raise UsageError("choose a new private output outside the inputs and repositories")
    if any(f.is_symlink() for f in src.rglob("*")):
        raise UsageError("no symlinks in a firmware overlay")

    panel_c = _require_regular_file(board_root / "panel.c", "panel.c")
    panel_inc = _require_regular_file(board_root / "panel.inc", "panel.inc")
    keys_inc = _require_regular_file(board_root / "keys.inc", "keys.inc")
    exercise_inc = _require_regular_file(board_root / "exercise.inc", "exercise.inc")
    board_include = _require_dir(board_root / "include", "board include directory")
    bridge_path = _require_regular_file(csm_dir / "AuroraCsmBridgeDeps.c", "AuroraCsmBridgeDeps.c")
    mtp_path = _require_regular_file(
        csm_dir.parent / "AuroraBios/AuroraMtpInput.c", "AuroraMtpInput.c"
    )

    cc = _resolve_tool("CLANG", "clang")
    lib = _resolve_tool("LLVM_LIB", "llvm-lib")
    flags = [
        "--target=aarch64-windows-msvc",
        "-std=c11",
        "-O2",
        "-ffreestanding",
        "-fshort-wchar",
        "-fno-builtin",
        "-fno-stack-protector",
        "-mno-stack-arg-probe",
        "-mstrict-align",
        "-ffunction-sections",
        "-fdata-sections",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-I" + str(board_include),
        "-I" + str(glass_dir / "common/display"),
    ]
    sources = [
        _require_regular_file(glass_dir / folder / f"Apple{name}Core.c", f"Apple{name}Core.c")
        for folder, names in groups.items()
        for name in names.split()
    ]
    if exercise:
        flags.append("-DG9_PANEL_EXERCISE")

    if extra_sources is None:
        wrapper = board_root / "build.py"
        extras = [wrapper] if wrapper.is_file() and not wrapper.is_symlink() else []
    else:
        extras = [_require_regular_file(Path(p), str(p)).resolve() for p in extra_sources]

    with tempfile.TemporaryDirectory(dir=out_dir.parent) as tmp:
        dst = Path(tmp) / "overlay"
        shutil.copytree(src, dst)
        objs = []
        for path in [*sources, panel_c]:
            obj = Path(tmp) / (path.stem + ".obj")
            if obj.exists():
                raise ValueError(f"duplicate compiled object stem: {path.stem}")
            subprocess.run([cc, *flags, "-c", path, "-o", obj], check=True)
            objs.append(obj)
        subprocess.run(
            [lib, "/out:" + str(dst / "G9Wifi.lib"), src / "G9Wifi.lib", *objs], check=True
        )

        host = dst / "AuroraCsmUefiHost.c"
        s = host.read_text()
        key = "static VOID G9GpuStart (UEFI_CSM_HOST_CTX *H) {"
        s = replace(s, key, panel_inc.read_text() + "\n" + key)
        key = "  G9GpuStart (H);"
        s = replace(s, key, key + "\n  G9PanelStart (H);")
        key = "  if (G9GpuAdmitted) g9_hw_idle ();"
        s = replace(s, key, key + "\n  if (G9PanelReady) G9Steps=g9_panel_service (G9Steps);")

        core_text = core_path.read_text()
        # A single x86 port operation can synchronously compare an entire
        # surface. A 65,536-instruction burst kept DCP from being polled for
        # 1.77 s on 98 SE. Return to the normal host poll loop more often
        # during reference draws, without re-entering it from the GPU callback.
        devices = dst / "AuroraCsmDevices.c"
        if devices.is_file() and "#define G9_VERIFY_PIXELS 1" in devices.read_text().splitlines():
            key = "    CSM_U32 Budget = (M->NumVcpus > 1u) ? 16384u : kBurstInsns;"
            core_text = replace(
                core_text, key, key + "\n    if (M->G9.width && Budget > 1024u) Budget = 1024u;"
            )
        key = "static const CSM_U64 kFrameIntervalNs     = 16666667ULL;  // 60 Hz display present"
        core_text = replace(
            core_text,
            key,
            "extern unsigned g9_panel_rate(void);\n  const CSM_U64 kFrameIntervalNs = g9_panel_rate()==120 ? 8333333ULL : 16666667ULL;",
        )
        (dst / "AuroraCsmCore.c").write_text(core_text)

        machine = dst / "AuroraCsmMachine.h"
        header = machine.read_text()
        small = "CSM_GPA_LFB_SIZE       0x01000000ULL"
        large = "CSM_GPA_LFB_SIZE       0x02000000ULL"
        if header.count(small) + header.count(large) != 1:
            raise ValueError("unexpected framebuffer aperture")
        machine.write_text(header.replace(small, large))

        dev = dst / "AuroraCsmDevices.c"
        dev_text = replace(
            dev.read_text(),
            "CSM_U64  Phase = GetNowNs (M) % 16666667ULL;",
            "extern unsigned g9_panel_rate(void);\n      CSM_U64 Phase = GetNowNs (M) % (g9_panel_rate()==120 ? 8333333ULL : 16666667ULL);",
        ).replace("synthesize 60 Hz VSync", "synthesize panel VSync")
        dev_text = replace(
            dev_text,
            "#define G9_REFRESH() 60u",
            "extern unsigned g9_panel_rate(void);\n#define G9_REFRESH() (g9_panel_rate()==120 ? 120u : 60u)",
        )
        dev.write_text(dev_text)

        bridge = bridge_path.read_text()
        mtp = mtp_path.read_text()
        mtp = replace(
            mtp, '#include "AuroraMtpInput.h"', '#include "../AuroraBios/AuroraMtpInput.h"'
        )
        mtp = replace(
            mtp,
            "    MTP_COPY (Kb->PrevKeys, Keys, 6u);",
            "    G9PanelKeys (Kb->PrevKeys, Keys, PayloadLen>=9 && (Payload[8]&2)!=0);",
        )
        bridge = replace(
            bridge,
            '#include "../AuroraBios/AuroraMtpInput.c"',
            "extern VOID G9PanelKeys (UINT8 *, CONST UINT8 *, BOOLEAN);\n" + mtp,
        )
        (dst / "AuroraCsmBridgeDeps.c").write_text(bridge.rstrip() + "\n")

        if s.count("1280u * 1024u") != 2:
            raise ValueError("expected matching allocation and shadow frame capacity")
        s = s.replace("1280u * 1024u", f"{shadow_width}u * {shadow_height}u").replace(
            "5 MiB cached shadow", "native cached shadow"
        )
        key = "    Host->PresentCount++;"
        s = replace(
            s, key, "    extern void g9_panel_dirty (void);\n    g9_panel_dirty ();\n" + key
        )
        key = "static BOOLEAN G9PanelReady;"
        s = replace(s, key, keys_inc.read_text() + "\n" + key)
        if exercise:
            key = "static VOID G9PanelStart (UEFI_CSM_HOST_CTX *H) {"
            s = replace(s, key, exercise_inc.read_text() + "\n" + key)
            key = "  G9PanelStart (H);"
            s = replace(s, key, key + "\n  if (G9PanelReady) G9PanelExercise ();")
        host.write_text(s)

        receipt_sources: dict[str, str] = {}
        for p in [*sources, panel_c, panel_inc, keys_inc, exercise_inc, Path(__file__).resolve(), *extras]:
            file_digest = digest(p)
            if p.name in receipt_sources and receipt_sources[p.name] != file_digest:
                raise ValueError(f"duplicate receipt source name: {p.name}")
            receipt_sources[p.name] = file_digest

        receipt = {
            "device": device,
            "exercise": exercise,
            "glass": subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=glass_dir, text=True
            ).strip(),
            "sources": receipt_sources,
            "overlay": {p.name: digest(p) for p in dst.iterdir() if p.is_file()},
        }
        dst.rename(out_dir)
    return receipt


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_args(parser)
    parser.add_argument(
        "--board-dir",
        type=Path,
        required=True,
        help="downstream directory containing board-specific panel.c, panel.inc, keys.inc, exercise.inc and include/",
    )
    parser.add_argument(
        "--device-json",
        help="JSON-encoded validated target metadata from the downstream backend gate",
    )
    parser.add_argument(
        "--forbid-root",
        type=Path,
        action="append",
        default=[],
        help="additional root directory that output must remain outside of",
    )
    parser.add_argument(
        "--extra-source",
        type=Path,
        action="append",
        default=None,
        help="additional downstream source file(s) to record in the receipt",
    )
    parser.add_argument("--shadow-width", type=int, default=DEFAULT_SHADOW_WIDTH)
    parser.add_argument("--shadow-height", type=int, default=DEFAULT_SHADOW_HEIGHT)
    args = parser.parse_args(argv)
    device = None
    if args.device_json is not None:
        try:
            device = json.loads(args.device_json)
        except json.JSONDecodeError as exc:
            parser.error(f"invalid --device-json: {exc}")
    try:
        receipt = build(
            args.glass,
            args.overlay,
            args.out,
            board_dir=args.board_dir,
            csm=args.csm,
            core=args.core,
            device=device,
            exercise=args.exercise,
            forbidden_roots=args.forbid_root,
            extra_sources=args.extra_source,
            shadow_width=args.shadow_width,
            shadow_height=args.shadow_height,
        )
    except UsageError as exc:
        parser.error(str(exc))
    print(json.dumps(receipt, indent=2, sort_keys=True))


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    main()
