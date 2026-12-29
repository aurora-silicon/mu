# SPDX-License-Identifier: MIT
"""Explicit services for a private AuroraCsm desktop build. Never run in a checkout."""
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent


def apply_patch(overlay: Path, name: str) -> None:
    if name not in {"radio.patch", "restart-power.patch"}:
        raise ValueError("unknown service")
    subprocess.run(["git", "apply", "--whitespace=error", HERE / name],
                   cwd=overlay, check=True)


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"unexpected CSM profile near {old!r}")
    return text.replace(old, new)


def configure(host: Path, *, offline: bool, pcnet: bool, jit: bool, render: bool) -> None:
    """Select transports after the board adapter and thermal policy have been installed."""
    if (jit or pcnet) and not offline:
        raise ValueError("JIT and in-memory PCnet are offline-only")
    text = host.read_text()
    # No automatic frame uploads, even during a disk-only recovery test.
    if "STATIC BOOLEAN CaptureOff = TRUE;" not in text or "CaptureOff = FALSE;" in text:
        raise ValueError("automatic frame upload must remain disabled")
    if offline:
        text = replace(text, "  G9Startup(H);\n  G9BootJoin(H);",
                       "  (VOID)G9Startup;\n  (VOID)G9BootJoin;")
        if pcnet:
            # The offline TCP/IP provider needs its bound adapter even for local
            # sockets. Expose the same PCI function with no external transport.
            anchor = "  Ops.HwMmuVecPage    = H->HwMmuVecPage;"
            text = replace(text, anchor, """  // Use Mu's in-memory lab network for DHCP. No boot file, PXE,
  // radio, SNP or host network forwarding. GetOps replaces every callback
  // and sets its own context (never pass that context to UefiGetTicksNs).
  STATIC CSM_PXE_TEST_SERVER OfflineNetwork;
  // Disposable offline games have no checkpoint inbox. Suppress both
  // the save hotkey and exit uploads even if the picker never opens.
  G9Private = TRUE;
  CsmPxeTestServerInit(&OfflineNetwork, "", NULL, 0);
  CsmPxeTestServerGetOps(&OfflineNetwork, &Ops.Net);
  Ops.UsePcnet = 1;
  Ops.DisableNic = 0;
  Ops.DisablePxe = 1;
""" + anchor)
    if jit:
        if not offline or "  WantHwMmu = FALSE;" not in text or "  ReqVcpus = 1u;" not in text:
            raise ValueError("JIT requires the single-CPU offline software-MMU profile")
        text = replace(text, "ScratchBytes, BootMode, WantTso, FALSE))",
                       "ScratchBytes, BootMode, WantTso, TRUE))")
        if render:
            # Snapshot cumulative counters at the existing five-second cadence.
            # Include only the time actually spent in the thermal delay loop.
            anchor = "static BOOLEAN G9GpuAdmitted;"
            text = replace(text, anchor, anchor + """
static UINT64 G9WaitNs;
extern UINT64 G9Translated(CSM_MACHINE *);
extern void g9_hw_profile(UINT64 *, UINT64 *, UINT64 *);""")
            anchor = "      H->Machine->LastPollNs = NowNs;"
            text = replace(text, anchor, "      G9WaitNs += NowNs - StartNs;\n" + anchor)
            anchor = "    H->LastStatNs    = NowNs;"
            text = replace(text, anchor, r"""    if (G9GpuAdmitted) {
      UINT64 Draw, Submit, Copy;
      g9_hw_profile(&Draw, &Submit, &Copy);
      DEBUG ((DEBUG_ERROR, "[G9PROFILE] elapsed_ns=%lu insns=%lu native=%lu wait_ns=%lu draw_ticks=%lu submit_ticks=%lu copy_ticks=%lu\r\n",
              NowNs - H->StartNs, TotInsns, G9Translated(M), G9WaitNs, Draw, Submit, Copy));
    }
""" + anchor)
    host.write_text(text)


def radio(overlay: Path) -> None:
    """Add the PCnet and radio callbacks to a private copy of the volatile host."""
    apply_patch(overlay, "radio.patch")
    text = (overlay / "AuroraCsmUefiHost.c").read_text()
    if (text.count("STATIC BOOLEAN CaptureOff = TRUE;") != 1 or
            "CaptureOff = FALSE;" in text or text.count("G9Startup(H);") != 1):
        raise ValueError("unexpected capture policy or wireless hooks")
    apply_patch(overlay, "restart-power.patch")
