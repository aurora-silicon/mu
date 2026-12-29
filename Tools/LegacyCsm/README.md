# Legacy desktop profiles

The ordinary Mu build does not invoke these tools. They are for one supervised
RAM boot on J516c with internal storage disabled. Never flash the exported boot
manager or enable this profile for a new board by copying another board's ID.

Glass9x and GlassXP each export a pinned Mu revision and verify a deterministic
receipt before running profile code. Each client supplies its own board gate,
guest drivers, renderer headers, panel adapter and private firmware. A build
of either client works without a checkout of the other.

| Step | Owner and contract |
| --- | --- |
| Base | The client archives this directory, AuroraCsm, AuroraMtpInput.c and DeviceBootManagerLib.c from the same commit. Run the archived `export.py REVISION j516c GUEST` only in that fresh partial export. |
| Disk | Select `win95` for 504 MiB, `win98` or `winme` for 1008 MiB, or `nt5` for the NT client. The 9x IDE interrupt handler and Me EBDA are installed before building the radio, display or CPU layers. Only the Win9x exports allow 16-bit ring-3 access to emulated VGA ports 0x3B0–0x3DF. Stock firmware and NT retain their I/O permission checks. Both ROMs must reassemble exactly. |
| Desktop | Stage only the copied files. The radio adapter calls `services.radio` for PCnet and restart hooks. Link graphics with `graphics/overlay.py`, add the board adapter, then apply the thermal guard and `services.configure`. The board gate calls `graphics/panel.py` with its validated inputs. |
| CPU | Use JIT only on single-processor offline boots. The optional NT clock compensates for missed PIT ticks on the Standard PC HAL. The separate NT SMP interpreter profile owns virtual processors and physical worker placement. |
| Release | Confirm guest exit, parked workers, SMC acknowledgement, verified fan release when acquired, GPU shutdown and return to the proxy. Retain filtered counters and hashes outside the checkout. |

Before enabling a new combination, check for a wrong or mutated source receipt,
wrong guest geometry, stale ROM offsets or checksums, storage fallback, active
radio or uploads on an offline boot, missing thermal samples, partial fan
release, stalled display service and missing worker shutdown. Use a read-only
seed and a separate disposable copy. Confirm all five ANS flags are false in
the built manifest. Validate offline before accessing hardware. Require real
guest results for each affected edition and document the scope of untested Macs.

When changing the interface, regenerate each client's pinned receipts from
the exact same commit with Python 3.12 or newer and NASM. Review the sorted
file list and checksums in each `source.json` before recording its SHA-256.
Record the separate Aura commit providing the SMC controls.
