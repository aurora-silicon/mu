# SPDX-License-Identifier: MIT
"""Build a graphics-enabled copy of a staged, one-vCPU AuroraCsm source tree."""
from __future__ import annotations

import argparse
from collections.abc import Iterable
from pathlib import Path
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parent
EXPORT_ROOT = HERE.parents[2]

GEOMETRY_HEADERS = (
    "geometry_engine",
    "draw_types",
    "geometry",
    "geometry_light",
    "sample_math",
    "geometry_clip",
)


class UsageError(ValueError):
    """Caller-supplied path or precondition error."""


def _read_regular_text(path: Path, label: str) -> str:
    if path.is_symlink() or not path.is_file():
        raise UsageError(f"expected a regular file for {label}: {path}")
    return path.read_text()


def inject(text: str, anchor: str, code: str) -> str:
    if text.count(anchor) != 1:
        raise ValueError(f"unexpected AuroraCsm source at {anchor!r}")
    return text.replace(anchor, code + anchor)


def render_source(core: Path) -> str:
    # Inline only this closed set of driver headers. The staged Mu build
    # must remain self-contained and independent of local include paths.
    text = _read_regular_text(core / "render.h", "render.h")
    # The first G9R1 renderer kept the entire implementation in render.h.
    if "#include" not in text and "static unsigned G9Get(" in text:
        return text
    for name in GEOMETRY_HEADERS:
        anchor = f'#include "{name}.h"'
        if text.count(anchor) != 1:
            raise ValueError(f"unexpected geometry include {anchor}")
        text = text.replace(anchor, _read_regular_text(core / f"{name}.h", f"{name}.h"))
    return text


def apply_stream_cpu(cpu: str, state: str) -> str:
    """Accelerate G9_DATA only on the matching CSM interpreter."""
    bulk = "    // Fast bulk path for DF==0 REP STOS & REP MOVS when TLB is warm"
    stream = _read_regular_text(HERE / "stream.inc", "stream.inc")
    if "incoming_words" not in state:
        # The original single-level upload validates the dimensions in G9_UPLOAD.
        if "incoming_w, incoming_h, received;" not in state:
            raise UsageError("missing G9R1 upload bounds")
        stream = stream.replace("Surface->incoming_words", "Surface->incoming_w * Surface->incoming_h")
    cpu = inject(cpu, bulk, stream)
    read = "        CSM_U32 Val = CsmIoRead(M, Port, ElemSize);"
    write = "        if (!MemWriteVal(M, X86_SEG_ES, Di, ElemSize, (CSM_U64)Val)) goto FaultCommit;"
    if cpu.count(read + "\n" + write) != 1:
        raise ValueError("unexpected CSM string input")
    return cpu.replace(
        read + "\n" + write,
        """        // An INS page fault restarts at the same EDI and ECX. Undo only
        // the G9R1 data cursor, never an unrelated device's read.
        CSM_BOOL Replay = Port == G9_DATA && ElemSize == 4u && M->NumVcpus == 1u;
        CSM_U32 SavedCursor = Replay ? M->G9.cursor : 0u;
        CSM_U32 Val = CsmIoRead(M, Port, ElemSize);
        if (!MemWriteVal(M, X86_SEG_ES, Di, ElemSize, (CSM_U64)Val)) {
          if (Replay) M->G9.cursor = SavedCursor;
          goto FaultCommit;
        }""",
    )


def build(
    source: Path,
    output: Path,
    *,
    core: Path,
    stream_cpu: Path | None = None,
    forbidden_roots: Iterable[Path] = (),
) -> Path:
    """Create a graphics-enabled copy of a staged AuroraCsm overlay at output."""
    source_path = Path(source)
    output_path = Path(output)
    core_path = Path(core)
    if source_path.is_symlink() or not source_path.is_dir():
        raise UsageError(f"expected a source directory: {source_path}")
    if core_path.is_symlink() or not core_path.is_dir():
        raise UsageError(f"expected a graphics core directory: {core_path}")
    src = source_path.resolve()
    out = output_path.resolve()
    core_dir = core_path.resolve()
    roots = (src, core_dir, EXPORT_ROOT, *(Path(r).resolve() for r in forbidden_roots))
    if output_path.is_symlink() or out.exists() or any(out.is_relative_to(r) for r in roots):
        raise UsageError("choose a new temporary directory outside the source, core and Mu tree")
    hdr = _read_regular_text(src / "AuroraCsmMachine.h", "AuroraCsmMachine.h")
    dev = _read_regular_text(src / "AuroraCsmDevices.c", "AuroraCsmDevices.c")
    if "G9Surface" in hdr or "G9Present(" in dev:
        raise UsageError("graphics overlay already present")
    state = _read_regular_text(core_dir / "state.h", "state.h")
    files: dict[str, str] = {}
    if stream_cpu is not None:
        stream_path = Path(stream_cpu)
        name = "AuroraCsmCpu.c"
        staged = src / name
        if (
            stream_path.name != name
            or stream_path.is_symlink()
            or not stream_path.is_file()
            or staged.is_symlink()
        ):
            raise UsageError("expected a regular AuroraCsmCpu.c")
        if staged.exists() and staged.read_bytes() != stream_path.read_bytes():
            raise UsageError("mismatched CSM interpreters")
        files[name] = apply_stream_cpu(stream_path.read_text(), state)
        hdr = inject(hdr, "typedef struct CSM_MACHINE {", "#define G9_REP_STREAM 1\n")
    hdr = inject(
        hdr,
        "typedef struct CSM_MACHINE {",
        _read_regular_text(core_dir / "protocol.h", "protocol.h")
        + state,
    )
    hdr = inject(hdr, "} CSM_MACHINE;", "  G9Surface G9;\n")
    hook = "void\nCsmVgaPresentIfDirty (\n  CSM_MACHINE  *M\n  )\n{\n"
    raster = _read_regular_text(core_dir / "raster.h", "raster.h") + "\n"
    dev = inject(dev, hook, raster + render_source(core_dir) + "\n")
    dev = dev.replace(hook, hook + "  if (M && G9Present(M)) return;\n")
    for fn, call in (
        ("Read", "return G9Get(M, Port);"),
        ("Write", "{ G9Put(M, Port, Val); return; }"),
    ):
        sig = "\nCsmIo" + fn + "Unlocked ("
        if dev.count(sig) != 1:
            raise ValueError(f"unexpected AuroraCsm source at {sig!r}")
        start = dev.index(sig)
        pos = dev.index("\n  }\n", dev.index("  if (!M) {", start)) + 5
        dev = (
            dev[:pos]
            + "  if (Port >= G9_BASE && Port <= G9_TIMING && Size == 4) "
            + call
            + "\n"
            + dev[pos:]
        )
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        work = Path(tmp) / "csm"
        shutil.copytree(src, work, symlinks=True)
        files.update({"AuroraCsmMachine.h": hdr, "AuroraCsmDevices.c": dev})
        for name, text in files.items():
            dest = work / name
            if dest.is_symlink():
                raise ValueError("refusing symlink in input overlay")
            dest.unlink(missing_ok=True)
            dest.write_text(text)
        work.rename(out)
    return out


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--core",
        type=Path,
        required=True,
        help="directory containing G9R1 protocol, state, raster and render headers",
    )
    parser.add_argument(
        "--stream-cpu",
        type=Path,
        help="include restartable REP transfers using this matching AuroraCsmCpu.c",
    )
    parser.add_argument(
        "--forbid-root",
        type=Path,
        action="append",
        default=[],
        help="additional root directory that output must remain outside of",
    )
    args = parser.parse_args(argv)
    try:
        build(
            args.source,
            args.output,
            core=args.core,
            stream_cpu=args.stream_cpu,
            forbidden_roots=args.forbid_root,
        )
    except UsageError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    main()
