# SPDX-License-Identifier: MIT
"""Mu-owned opt-in offline NT5 overlay transforms for AuroraCsm.

This package owns the explicitly offline, opt-in NT5 profile transforms applied
on top of a freshly composed GlassXP desktop overlay:

- ``nt_clock``: Standard PC HAL PIT/IRQ0 missed-tick catch-up (uniprocessor).
- ``nt_smp``: NT5 APIC/IOAPIC/SMP interpreter profile, 3 GiB ATA geometry and
  XP x64 PIIX3 IDE subsystem (``configure_ide``), optional J516c physical-core
  scheduler, and optional ordered SMP graphics streaming.
- ``nt_topology``: Intel MPS 1.4 ``_MP_``/``PCMP`` tables and CPUID Leaves
  ``0x1``/``0x4``/``0xB`` topology publication.
"""

from __future__ import annotations

from . import nt_clock, nt_smp, nt_topology
from .nt_smp import configure_ide

__all__ = [
    "configure_ide",
    "nt_clock",
    "nt_smp",
    "nt_topology",
]
