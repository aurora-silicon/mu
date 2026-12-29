#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Conservative fresh-overlay transform for NT Standard PC HAL PIT/IRQ0 timing.

Applies strictly to a fresh AuroraCsm overlay's ``AuroraCsmDevices.c`` so
Windows 2000 Pro SP4 and Windows XP Pro SP3 Standard PC HAL (8259A PIC + 8254
PIT Channel 0, uniprocessor, non-APIC) do not lose PIT/IRQ0 clock and QPC ticks
across long translated frames, synchronous GPU/VGA stalls, thermal sleeps, or
1-bit Master PIC IRR coalescing.

See ``nt_clock.md`` for root cause, pre-implementation failure modes,
assumptions and hardware verification instructions.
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

HERE = Path(__file__).resolve().parent

MARKER = "// GlassXP NT Standard PC HAL PIT/IRQ0 clock catch-up v1"
FORBIDDEN_SMC_TOKENS = _overlay.FORBIDDEN_SMC_TOKENS

MAX_BACKLOG_TICKS = 32
MAX_BACKLOG_MS = 500
MIN_PERIOD_US = 500
MIN_SPACING_US = 250
MAX_SPACING_US = 2000

PIT_TICK_START = (
    "static void\n"
    "PitTick (\n"
    "  CSM_MACHINE  *M,\n"
    "  CSM_U64      NowNs\n"
    "  )\n"
    "{"
)
PIT_TICK_END = "\nstatic CSM_U8\nPitIoRead ("
PIT_TICK_PREIMAGE_SHA256 = (
    "93acd2364794a0a823d983ca421a88fec4e12abd8b150f37ebff3a7049d9c4b7"
)


class NtClockError(ValueError):
    """Fail-closed error raised when a fresh overlay cannot be transformed."""


def _fail(msg: str) -> None:
    raise NtClockError(msg)


def _apply_clock_hooks(text: str, state_inc: str, tick_inc: str) -> str:
    rep = lambda s, old, new, lbl: _overlay.replace_exact(s, old, new, lbl, NtClockError)

    text = rep(
        text,
        "static CSM_U64  sSimNowNs = 0;\n",
        "static CSM_U64  sSimNowNs = 0;\n\n" + state_inc.rstrip("\n") + "\n",
        "PIT0 clock state insertion",
    )

    text = rep(
        text,
        "  M->Pic.Master.Irr &= (CSM_U8)(~(1u << Irq));\n"
        "  if (!M->Pic.Master.AutoEoi) {\n"
        "    M->Pic.Master.Isr |= (CSM_U8)(1u << Irq);\n"
        "  }\n"
        "  return (CSM_S32)(M->Pic.Master.VectorOffset + (CSM_U8)Irq);",
        "  M->Pic.Master.Irr &= (CSM_U8)(~(1u << Irq));\n"
        "  if (!M->Pic.Master.AutoEoi) {\n"
        "    M->Pic.Master.Isr |= (CSM_U8)(1u << Irq);\n"
        "  }\n"
        "  if (Irq == 0 && sPit0Clock.Owner == M && sPit0Clock.Active) {\n"
        "    sPit0Clock.LastIrqNs = GetNowNs (M);\n"
        "  }\n"
        "  return (CSM_S32)(M->Pic.Master.VectorOffset + (CSM_U8)Irq);",
        "PicAcknowledge IRQ0 timestamp",
    )

    text = rep(
        text,
        "      C->Irr         = 0;\n"
        "      C->ReadIsr     = 0;\n"
        "      C->AutoEoi     = 0;\n"
        "      C->SpecialMask = 0;\n"
        "    } else if ((Val & 0x18u) == 0x00u) {",
        "      C->Irr         = 0;\n"
        "      C->ReadIsr     = 0;\n"
        "      C->AutoEoi     = 0;\n"
        "      C->SpecialMask = 0;\n"
        "      if (!IsSlave && sPit0Clock.Owner == M) {\n"
        "        sPit0Clock.Active  = 0u;\n"
        "        sPit0Clock.Pending = 0u;\n"
        "      }\n"
        "    } else if ((Val & 0x18u) == 0x00u) {",
        "PicIoWrite ICW1 reset",
    )

    text = rep(
        text,
        "      PicRelatchLevel (M, C, BaseIrq);\n"
        "      PicUpdateCascade (M);\n"
        "    } else if ((Val & 0x18u) == 0x08u) {\n"
        "      // OCW3\n"
        "      if (Val & 0x02u) {\n"
        "        C->ReadIsr = (Val & 0x01u) ? 1u : 0u;\n"
        "      }\n"
        "      if (Val & 0x40u) {\n"
        "        C->SpecialMask = (Val & 0x20u) ? 1u : 0u;\n"
        "      }\n"
        "    }",
        "      PicRelatchLevel (M, C, BaseIrq);\n"
        "      PicUpdateCascade (M);\n"
        "      if (sPit0Clock.Owner == M && sPit0Clock.Active && PicChipPendingIrq (&M->Pic.Master) >= 0) {\n"
        "        __atomic_store_n (&M->Cpu.IrqCheckPending, 1u, __ATOMIC_RELEASE);\n"
        "      }\n"
        "    } else if ((Val & 0x18u) == 0x08u) {\n"
        "      // OCW3\n"
        "      if (Val & 0x02u) {\n"
        "        C->ReadIsr = (Val & 0x01u) ? 1u : 0u;\n"
        "      }\n"
        "      if (Val & 0x40u) {\n"
        "        C->SpecialMask = (Val & 0x20u) ? 1u : 0u;\n"
        "        if (sPit0Clock.Owner == M && sPit0Clock.Active && PicChipPendingIrq (&M->Pic.Master) >= 0) {\n"
        "          __atomic_store_n (&M->Cpu.IrqCheckPending, 1u, __ATOMIC_RELEASE);\n"
        "        }\n"
        "      }\n"
        "    }",
        "PicIoWrite OCW2/OCW3 pending check",
    )

    text = rep(
        text,
        "    // OCW1: IMR\n"
        "    C->Imr = Val;\n"
        "    PicUpdateCascade (M);\n"
        "  }\n"
        "}",
        "    // OCW1: IMR\n"
        "    C->Imr = Val;\n"
        "    PicUpdateCascade (M);\n"
        "    if (sPit0Clock.Owner == M && sPit0Clock.Active && PicChipPendingIrq (&M->Pic.Master) >= 0) {\n"
        "      __atomic_store_n (&M->Cpu.IrqCheckPending, 1u, __ATOMIC_RELEASE);\n"
        "    }\n"
        "  }\n"
        "}",
        "PicIoWrite OCW1 pending check",
    )

    text = _overlay.replace_span(
        text,
        PIT_TICK_START,
        PIT_TICK_END,
        PIT_TICK_PREIMAGE_SHA256,
        tick_inc.rstrip("\n") + "\n",
        "PitTick catch-up replacement",
        NtClockError,
    )

    text = rep(
        text,
        "  C   = &M->Pit.Chan[ChanIdx];\n"
        "  Val = C->Latched ? C->Latch : PitReadCounter (C, GetNowNs (M));",
        "  C = &M->Pit.Chan[ChanIdx];\n"
        "  if (C->Latched) {\n"
        "    Val = C->Latch;\n"
        "  } else {\n"
        "    CSM_U64  NowNs = GetNowNs (M);\n"
        "    if (ChanIdx == 0u && (C->AccessMode != 3u || C->ReadLo)) {\n"
        "      Pit0SyncForRead (M, NowNs);\n"
        "    }\n"
        "    Val = PitReadCounter (C, NowNs);\n"
        "  }",
        "PitIoRead counter sync",
    )

    text = rep(
        text,
        "        for (I = 0; I < 3u; I++) {\n"
        "          if (Val & (1u << (I + 1u))) {\n"
        "            M->Pit.Chan[I].Latch   = PitReadCounter (&M->Pit.Chan[I], NowNs);",
        "        for (I = 0; I < 3u; I++) {\n"
        "          if (Val & (1u << (I + 1u))) {\n"
        "            if (I == 0u) {\n"
        "              Pit0SyncForRead (M, NowNs);\n"
        "            }\n"
        "            M->Pit.Chan[I].Latch   = PitReadCounter (&M->Pit.Chan[I], NowNs);",
        "PitIoWrite read-back latch sync",
    )

    text = rep(
        text,
        "    if (Acc == 0u) {\n"
        "      // Counter Latch Command\n"
        "      M->Pit.Chan[Ch].Latch   = PitReadCounter (&M->Pit.Chan[Ch], NowNs);",
        "    if (Acc == 0u) {\n"
        "      // Counter Latch Command\n"
        "      if (Ch == 0u) {\n"
        "        Pit0SyncForRead (M, NowNs);\n"
        "      }\n"
        "      M->Pit.Chan[Ch].Latch   = PitReadCounter (&M->Pit.Chan[Ch], NowNs);",
        "PitIoWrite counter latch sync",
    )

    text = rep(
        text,
        "    M->Pit.Chan[Ch].ReadLo     = 1;\n"
        "    M->Pit.Chan[Ch].WriteLo    = 1;\n"
        "    M->Pit.Chan[Ch].Latched    = 0;\n"
        "    M->Pit.Chan[Ch].Out        = (Mode == 0u) ? 0u : 1u;\n"
        "    return;",
        "    M->Pit.Chan[Ch].ReadLo     = 1;\n"
        "    M->Pit.Chan[Ch].WriteLo    = 1;\n"
        "    M->Pit.Chan[Ch].Latched    = 0;\n"
        "    M->Pit.Chan[Ch].Out        = (Mode == 0u) ? 0u : 1u;\n"
        "    if (Ch == 0u) {\n"
        "      if (sPit0Clock.Owner != M) {\n"
        "        Pit0ClockReset (M, NowNs);\n"
        "      } else {\n"
        "        sPit0Clock.Programmed = 0u;\n"
        "        sPit0Clock.Active     = 0u;\n"
        "        sPit0Clock.Pending    = 0u;\n"
        "        sPit0Clock.LastPeriod = 0ULL;\n"
        "      }\n"
        "    }\n"
        "    return;",
        "PitIoWrite mode reset",
    )

    text = rep(
        text,
        "    if (Complete) {\n"
        "      C->StartNs    = NowNs;\n"
        "      C->LastTickNs = NowNs;\n"
        "      C->Out        = (C->Mode == 0u) ? 0u : 1u;\n"
        "    }",
        "    if (Complete) {\n"
        "      C->StartNs    = NowNs;\n"
        "      C->LastTickNs = NowNs;\n"
        "      C->Out        = (C->Mode == 0u) ? 0u : 1u;\n"
        "      if (Ch == 0u) {\n"
        "        CSM_U32  Rel      = PitReloadVal (C);\n"
        "        CSM_U64  PeriodNs = ((CSM_U64)Rel * 1000000000ULL) / CSM_PIT_FREQ_HZ;\n"
        "        if (PeriodNs < 1000ULL) {\n"
        "          PeriodNs = 1000ULL;\n"
        "        }\n"
        "        if (sPit0Clock.Owner != M) {\n"
        "          Pit0ClockReset (M, NowNs);\n"
        "        }\n"
        "        sPit0Clock.Programmed = 1u;\n"
        "        sPit0Clock.LastPeriod = 0ULL;\n"
        "        sPit0Clock.Pending    = 0u;\n"
        "        sPit0Clock.LastIrqNs  = NowNs;\n"
        "        sPit0Clock.Active     = Pit0NtCatchupEligible (M, C, PeriodNs) ? 1u : 0u;\n"
        "      }\n"
        "    } else if (Ch == 0u && sPit0Clock.Owner == M) {\n"
        "      sPit0Clock.Active  = 0u;\n"
        "      sPit0Clock.Pending = 0u;\n"
        "    }",
        "PitIoWrite reload tracking",
    )

    text = rep(
        text,
        "    M->Pit.Chan[I].Out        = 1u;\n"
        "    M->Pit.Chan[I].StartNs    = NowNs;\n"
        "    M->Pit.Chan[I].LastTickNs = NowNs;\n"
        "  }\n"
        "\n"
        "  // --- HPET ---",
        "    M->Pit.Chan[I].Out        = 1u;\n"
        "    M->Pit.Chan[I].StartNs    = NowNs;\n"
        "    M->Pit.Chan[I].LastTickNs = NowNs;\n"
        "  }\n"
        "  Pit0ClockReset (M, NowNs);\n"
        "\n"
        "  // --- HPET ---",
        "CsmDevicesInit Pit0ClockReset",
    )

    return text


def apply(overlay: Path) -> dict:
    """Apply conservative NT Standard PC HAL PIT/IRQ0 catch-up to a fresh overlay.

    Modifies only ``overlay / "AuroraCsmDevices.c"`` fail-closed and returns a
    JSON-serializable summary dictionary suitable for ``prepare.py`` manifests.
    """
    overlay = _overlay.check_dir(overlay, "overlay", NtClockError)
    devices = overlay / "AuroraCsmDevices.c"
    raw, orig = _overlay.read_regular_utf8(devices, "AuroraCsmDevices.c in overlay", NtClockError)

    if MARKER in orig or "GXP_PIT0_MAX_BACKLOG_TICKS" in orig:
        _fail("AuroraCsmDevices.c already has the NT PIT/IRQ0 clock transform")

    _, state_inc = _overlay.read_inc(HERE / "nt_clock_state.inc", NtClockError)
    state_inc += "\n"
    _, tick_inc = _overlay.read_inc(HERE / "nt_clock_tick.inc", NtClockError)
    tick_inc += "\n"
    if MARKER not in state_inc:
        _fail("nt_clock_state.inc is missing expected version marker")

    before_sha = sha256(raw).hexdigest()
    text = _apply_clock_hooks(orig, state_inc, tick_inc)

    _overlay.check_postconditions("AuroraCsmDevices.c", orig, text, NtClockError)
    if text.count(MARKER) != 1:
        _fail("internal check failed: transform marker count mismatch")
    if text.count("Pit0ClockReset (M, NowNs);") != 4:
        _fail("internal check failed: unexpected Pit0ClockReset call count")

    out_bytes = text.encode("utf-8")
    devices.write_bytes(out_bytes)
    after_sha = sha256(out_bytes).hexdigest()
    return {
        "version": 1,
        "target_file": "AuroraCsmDevices.c",
        "max_backlog_ticks": MAX_BACKLOG_TICKS,
        "max_backlog_ms": MAX_BACKLOG_MS,
        "min_period_us": MIN_PERIOD_US,
        "min_spacing_us": MIN_SPACING_US,
        "max_spacing_us": MAX_SPACING_US,
        "sha256_before": before_sha,
        "sha256_after": after_sha,
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: nt_clock.py <fresh-overlay-dir>", file=sys.stderr)
        return 2
    try:
        meta = apply(Path(args[0]))
    except NtClockError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(meta, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
