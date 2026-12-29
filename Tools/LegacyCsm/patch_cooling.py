#!/usr/bin/env python3
"""Narrowly safe in-place cooling reliability patcher for staged AuroraCsmUefiHost.c.

Targets staged J516c AuroraCsm overlays with restart-power.patch applied.

Safety guarantees:
- Strict exact-anchor matching (count == 1 for all 5 hunks); fails closed on any
  drift, duplicate match, or partial state without modifying the input file.
- Detects already-patched files by verifying all 5 post-patch anchors.
- Refuses symlinks, non-regular files, and CRLF line endings.
- Atomic in-place replacement (same-directory temp file + fsync + os.replace),
  or new-file output via --output.
- Zero SMC writes, zero new HVC operations, zero lowering of cooling delays,
  and full preservation of the 32-byte G9SM ABI and [CSM-POWER] log schema.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import os
from pathlib import Path
import stat
import sys
import tempfile
from typing import NamedTuple


class Hunk(NamedTuple):
    name: str
    old: str
    new: str


PATCH_MARKER = "// Glass9x cooling reliability patch v1"

HUNKS: tuple[Hunk, ...] = (
    Hunk(
        name="host_ctx_power_fields",
        old=(
            "  UINT64                             PowerLastNs;\n"
            "  UINT32                             PowerSequence;\n"
            "  UINT64                             PowerDelay;\n"
            "  EFI_EVENT                          PowerTimer;\n"
            "  BOOLEAN                            PowerTimerReady;\n"
            "  UINT64                             AuraXferBase;\n"
        ),
        new=(
            "  UINT64                             PowerLastNs;\n"
            "  UINT32                             PowerSequence;\n"
            "  UINT64                             PowerDelay;\n"
            "  EFI_EVENT                          PowerTimer;\n"
            "  BOOLEAN                            PowerTimerReady;\n"
            "  BOOLEAN                            PowerSessionOpen;\n"
            "  BOOLEAN                            PowerReleased;\n"
            "  BOOLEAN                            PowerRepublish;\n"
            "  UINT8                              PowerInvalidStreak;\n"
            "  UINT8                              PowerLastFanPolicy;\n"
            "  UINT64                             PowerLastLoggedDelay;\n"
            "  UINT64                             AuraXferBase;\n"
        ),
    ),
    Hunk(
        name="close_and_poll_legacy_power",
        old=(
            "// The SMC controller, thermal guard and EFI timer belong to the host.\n"
            "// Guest-only reboots replace the PC, leaving all three resources live.\n"
            "STATIC\n"
            "VOID\n"
            "CloseLegacyPower (\n"
            "  IN OUT UEFI_CSM_HOST_CTX  *H\n"
            "  )\n"
            "{\n"
            "  if (H->PowerSequence != 0) {\n"
            "    ARM_HVC_ARGS  CloseArgs;\n"
            "    ZeroMem (&CloseArgs, sizeof (CloseArgs));\n"
            "    CloseArgs.Arg0 = AURORA_CSM_CTL_MAGIC;\n"
            "    CloseArgs.Arg1 = AURORA_CSM_CTL_OP_POWER_CLOSE;\n"
            "    ArmCallHvc (&CloseArgs);\n"
            "  }\n"
            "  if (H->PowerTimer != NULL) {\n"
            "    gBS->CloseEvent (H->PowerTimer);\n"
            "    H->PowerTimer = NULL;\n"
            "    H->PowerTimerReady = FALSE;\n"
            "  }\n"
            "}\n"
            "\n"
            "// The interpreter polls input on the BSP even while the x86 guest is halted.\n"
            "// Keep sampling independent of Windows, its timer and the monitor process.\n"
            "STATIC\n"
            "VOID\n"
            "PollLegacyPower (\n"
            "  IN OUT UEFI_CSM_HOST_CTX  *H,\n"
            "  IN     UINT64             NowNs\n"
            "  )\n"
            "{\n"
            "  ARM_HVC_ARGS  Args;\n"
            "  UINT8         *Block;\n"
            "  UINT32        Sequence;\n"
            "  UINT16        Valid;\n"
            "  UINT16        Hot;\n"
            "  UINTN         Index;\n"
            "\n"
            "  if (((H->AuraCaps & AURORA_CSM_CTL_CAP_POWER) == 0) || (H->Machine == NULL) ||\n"
            "      (H->Machine->ActiveBootMode != CSM_BOOT_LEGACY_BIOS) ||\n"
            "      (H->Machine->NumVcpus != 1) || (H->Machine->BiosRom == NULL)) {\n"
            "    return;\n"
            "  }\n"
            "\n"
            "  // Delay the next slice of guest work while hot. Use a firmware timer that\n"
            "  // has already fired successfully on this boot. Never spin in the guest.\n"
            "  if ((H->PowerDelay != 0) && (H->PowerTimer != NULL) && GetInterruptState ()) {\n"
            "    if (!H->PowerTimerReady && !EFI_ERROR (gBS->CheckEvent (H->PowerTimer))) {\n"
            "      H->PowerTimerReady = TRUE;\n"
            "    }\n"
            "    if (H->PowerTimerReady &&\n"
            "        !EFI_ERROR (gBS->SetTimer (H->PowerTimer, TimerRelative, H->PowerDelay))) {\n"
            "      // A late firmware timer can consume the entire input poll interval.\n"
            "      // Keep the thermal delay, then give the guest a full poll interval\n"
            "      // to service the pending PS/2 interrupts before sleeping again.\n"
            "      if (!EFI_ERROR (gBS->WaitForEvent (1, &H->PowerTimer, &Index))) {\n"
            "        H->Machine->LastPollNs = UefiNowNs (H);\n"
            "      }\n"
            "    }\n"
            "  }\n"
            "\n"
            "  if ((H->PowerLastNs != 0) && (NowNs - H->PowerLastNs < 2000000000ULL)) {\n"
            "    return;\n"
            "  }\n"
            "  H->PowerLastNs = NowNs;\n"
            "  ZeroMem (&Args, sizeof (Args));\n"
            "  Args.Arg0 = AURORA_CSM_CTL_MAGIC;\n"
            "  Args.Arg1 = AURORA_CSM_CTL_OP_POWER;\n"
            "  ArmCallHvc (&Args);\n"
            "  if ((Args.Arg0 != AURORA_CSM_CTL_ACK) || ((Args.Arg1 & 0xFC00) != 0)) {\n"
            "    Args.Arg1 = Args.Arg2 = Args.Arg3 = 0;\n"
            "  }\n"
            "\n"
            "  Valid = (UINT16)Args.Arg1;\n"
            "  Hot   = (UINT16)Args.Arg2;\n"
            "  // Keep an existing guard on loss of telemetry. These are conservative\n"
            "  // workload limits for CSM, not hardware trip points or fan setpoints.\n"
            "  if ((Valid & BIT4) && (Hot >= 150) && (Hot <= 1450)) {\n"
            "    if (Hot >= 950) {\n"
            "      H->PowerDelay = 100000; // 10 ms in 100 ns units\n"
            "    } else if (Hot >= 850) {\n"
            "      H->PowerDelay = 20000;  // 2 ms\n"
            "    } else if (Hot <= 800) {\n"
            "      H->PowerDelay = 0;\n"
            "    }\n"
            "    if ((H->PowerDelay != 0) && (H->PowerTimer == NULL) &&\n"
            "        !EFI_ERROR (gBS->CreateEvent (EVT_TIMER, TPL_CALLBACK, NULL, NULL, &H->PowerTimer))) {\n"
            "      gBS->SetTimer (H->PowerTimer, TimerRelative, 10000);\n"
            "    }\n"
            "  }\n"
            "\n"
            "  // The Win95 VMM remaps the EBDA. Use an unused, guest-read-only slot\n"
            "  // below the actual BIOS image at FE000. Never read guest-supplied fields.\n"
            "  Block    = H->Machine->BiosRom + CSM_BIOS_POWER_OFFSET;\n"
            "  if ((H->PowerSequence != 0) &&\n"
            "      ((((CsmReadLe16 (Block + 6) ^ Valid) & 7u) != 0) ||\n"
            "       (((CsmReadLe32 (Block + 12) ^ (UINT32)(Args.Arg1 >> 16)) & 0x00FFFFFFu) != 0))) {\n"
            "    H->Machine->Bios.ApmPowerChanged = CSM_TRUE;\n"
            "  }\n"
            "  Sequence = H->PowerSequence + 2u;\n"
            "  if (Sequence == 0) {\n"
            "    Sequence = 2;\n"
            "  }\n"
            "  CsmWriteLe32 (Block + 8, Sequence - 1);\n"
            "  MemoryFence ();\n"
            "  CsmWriteLe32 (Block, 0x4D533947u);  // G9SM\n"
            "  Block[4] = 1;\n"
            "  Block[5] = 32;\n"
            "  CsmWriteLe16 (Block + 6, Valid);\n"
            "  CsmWriteLe32 (Block + 12, (UINT32)(Args.Arg1 >> 16));\n"
            "  CsmWriteLe64 (Block + 16, Args.Arg2);\n"
            "  CsmWriteLe32 (Block + 24, (UINT32)Args.Arg3);\n"
            "  H->Machine->Bios.ApmMinutes = (UINT16)(Args.Arg3 >> 32);\n"
            "  CsmWriteLe32 (Block + 28, 0);\n"
            "  MemoryFence ();\n"
            "  CsmWriteLe32 (Block + 8, Sequence);\n"
            "  H->PowerSequence = Sequence;\n"
            "  if (Sequence < 180u || (Sequence % 30u) == 0u) {\n"
            "    DEBUG ((DEBUG_ERROR, \"[CSM-POWER] seq=%u mask=%x pct=%u ac=%u chg=%u fan=%u hot=%u pack=%u rpm=%u,%u max=%u,%u guard=%u\\r\\n\",\n"
            "      Sequence, (UINT32)Valid, (UINT32)Block[12], (UINT32)Block[13], (UINT32)Block[14], (UINT32)Block[15], (UINT32)Hot,\n"
            "      (UINT32)CsmReadLe16 (Block + 18), (UINT32)CsmReadLe16 (Block + 20), (UINT32)CsmReadLe16 (Block + 22),\n"
            "      (UINT32)CsmReadLe16 (Block + 24), (UINT32)CsmReadLe16 (Block + 26), (UINT32)H->PowerDelay));\n"
            "  }\n"
            "}\n"
        ),
        new=(
            "#include <Library/CpuLib.h>\n"
            "// The SMC controller, thermal guard and EFI timer belong to the host.\n"
            "// Guest-only reboots replace the PC, leaving all three resources live.\n"
            f"{PATCH_MARKER}\n"
            "// Earlier graduated workload throttling, zero-RPM cooling-deficit margin,\n"
            "// full step-down hysteresis, telemetry-loss fail-safe, and reliable SMC return.\n"
            "STATIC\n"
            "BOOLEAN\n"
            "ReleaseLegacyPowerSession (\n"
            "  IN OUT UEFI_CSM_HOST_CTX  *H,\n"
            "  IN     BOOLEAN            Force\n"
            "  )\n"
            "{\n"
            "  ARM_HVC_ARGS  CloseArgs;\n"
            "  BOOLEAN       Ack;\n"
            "\n"
            "  if (((H->AuraCaps & AURORA_CSM_CTL_CAP_POWER) == 0ULL) ||\n"
            "      (!Force && !H->PowerSessionOpen)) {\n"
            "    return TRUE;\n"
            "  }\n"
            "  ZeroMem (&CloseArgs, sizeof (CloseArgs));\n"
            "  CloseArgs.Arg0 = AURORA_CSM_CTL_MAGIC;\n"
            "  CloseArgs.Arg1 = AURORA_CSM_CTL_OP_POWER_CLOSE;\n"
            "  ArmCallHvc (&CloseArgs);\n"
            "  Ack = (CloseArgs.Arg0 == AURORA_CSM_CTL_ACK);\n"
            "  if (Ack) {\n"
            "    H->PowerSessionOpen = FALSE;\n"
            "  }\n"
            "  DEBUG ((DEBUG_ERROR, \"[CSM-POWER] close ack=%u\\r\\n\", Ack ? 1u : 0u));\n"
            "  return Ack;\n"
            "}\n"
            "\n"
            "STATIC\n"
            "VOID\n"
            "CloseLegacyPower (\n"
            "  IN OUT UEFI_CSM_HOST_CTX  *H\n"
            "  )\n"
            "{\n"
            "  ReleaseLegacyPowerSession (H, FALSE);\n"
            "  if (H->PowerTimer != NULL) {\n"
            "    gBS->CloseEvent (H->PowerTimer);\n"
            "    H->PowerTimer = NULL;\n"
            "    H->PowerTimerReady = FALSE;\n"
            "  }\n"
            "}\n"
            "\n"
            "// Compute conservative CSM workload delay in 100 ns units (4 ms guest slice).\n"
            "// Never writes SMC keys or lowers cooling below the original 85/95 C curve.\n"
            "STATIC\n"
            "UINT64\n"
            "ComputeThermalWorkloadDelay (\n"
            "  IN UINT64   CurrentDelay,\n"
            "  IN UINT16   Hot,\n"
            "  IN BOOLEAN  AnyFanStopped\n"
            "  )\n"
            "{\n"
            "  // Add a 4.0 C margin when a valid tachometer reports 0 RPM so throttling\n"
            "  // engages earlier while fans are still idle or stalled.\n"
            "  UINT32  EffHot = (UINT32)Hot + (AnyFanStopped ? 40u : 0u);\n"
            "  UINT64  MinDelay;\n"
            "  UINT64  HoldCeiling;\n"
            "\n"
            "  // Escalate immediately across four graduated tiers (67/50/29/20% duty).\n"
            "  if (EffHot >= 920u) {\n"
            "    MinDelay = 160000ULL;  // 16 ms in 100 ns units\n"
            "  } else if (EffHot >= 880u) {\n"
            "    MinDelay = 100000ULL;  // 10 ms\n"
            "  } else if (EffHot >= 830u) {\n"
            "    MinDelay = 40000ULL;   // 4 ms\n"
            "  } else if (EffHot >= 780u) {\n"
            "    MinDelay = 20000ULL;   // 2 ms\n"
            "  } else {\n"
            "    MinDelay = 0ULL;\n"
            "  }\n"
            "\n"
            "  // Require a full 4.0 C cooldown margin before stepping down any tier.\n"
            "  if (EffHot > 880u) {\n"
            "    HoldCeiling = 160000ULL;\n"
            "  } else if (EffHot > 840u) {\n"
            "    HoldCeiling = 100000ULL;\n"
            "  } else if (EffHot > 790u) {\n"
            "    HoldCeiling = 40000ULL;\n"
            "  } else if (EffHot > 740u) {\n"
            "    HoldCeiling = 20000ULL;\n"
            "  } else {\n"
            "    HoldCeiling = 0ULL;\n"
            "  }\n"
            "\n"
            "  if (MinDelay > CurrentDelay) {\n"
            "    return MinDelay;\n"
            "  }\n"
            "  if (HoldCeiling < CurrentDelay) {\n"
            "    return (HoldCeiling > MinDelay) ? HoldCeiling : MinDelay;\n"
            "  }\n"
            "  return CurrentDelay;\n"
            "}\n"
            "\n"
            "// The interpreter polls input on the BSP even while the x86 guest is halted.\n"
            "// Keep sampling independent of Windows, its timer and the monitor process.\n"
            "STATIC\n"
            "VOID\n"
            "PollLegacyPower (\n"
            "  IN OUT UEFI_CSM_HOST_CTX  *H,\n"
            "  IN     UINT64             NowNs\n"
            "  )\n"
            "{\n"
            "  ARM_HVC_ARGS  Args;\n"
            "  UINT8         *Block;\n"
            "  UINT32        Sequence;\n"
            "  UINT16        Valid;\n"
            "  UINT16        Hot;\n"
            "  UINT16        Rpm0;\n"
            "  UINT16        Rpm1;\n"
            "  BOOLEAN       HotValid;\n"
            "  BOOLEAN       AnyFanStopped;\n"
            "  UINT64        MinIntervalNs;\n"
            "\n"
            "  if (((H->AuraCaps & AURORA_CSM_CTL_CAP_POWER) == 0ULL) || (H->Machine == NULL) ||\n"
            "      (H->Machine->ActiveBootMode != CSM_BOOT_LEGACY_BIOS) ||\n"
            "      (H->Machine->NumVcpus != 1) || (H->Machine->BiosRom == NULL)) {\n"
            "    return;\n"
            "  }\n"
            "\n"
            "  // Delay the next slice of guest work while hot. Use a firmware timer that\n"
            "  // has already fired successfully on this boot. Never spin in the guest.\n"
            "  if ((H->PowerDelay != 0ULL) && (H->PowerTimer != NULL) && GetInterruptState ()) {\n"
            "    if (!H->PowerTimerReady && !EFI_ERROR (gBS->CheckEvent (H->PowerTimer))) {\n"
            "      H->PowerTimerReady = TRUE;\n"
            "    }\n"
            "    if (H->PowerTimerReady &&\n"
            "        !EFI_ERROR (gBS->SetTimer (H->PowerTimer, TimerRelative, H->PowerDelay))) {\n"
            "      // Mu's WaitForEvent can busy-poll without EFI_CPU2_PROTOCOL.\n"
            "      // Only sleep with IRQs enabled and a timer proven on this boot.\n"
            "      // Recheck after unrelated IRQs and renew the guest input slice.\n"
            "      UINT64 StartNs = UefiNowNs (H);\n"
            "      while (GetInterruptState () &&\n"
            "             (UefiNowNs (H) - StartNs < H->PowerDelay * 100ULL) &&\n"
            "             (gBS->CheckEvent (H->PowerTimer) == EFI_NOT_READY)) {\n"
            "        CpuSleep ();\n"
            "      }\n"
            "      NowNs = UefiNowNs (H);\n"
            "      H->Machine->LastPollNs = NowNs;\n"
            "    }\n"
            "  }\n"
            "\n"
            "  // Once the operator explicitly releases SMC (|), never re-open the EL2\n"
            "  // power session; keep any active workload delay above intact.\n"
            "  if (H->PowerReleased) {\n"
            "    return;\n"
            "  }\n"
            "\n"
            "  // After a guest-only restart, republish as soon as Aura's 1 s EL2 rate\n"
            "  // limit has elapsed so Boot 2 does not receive a spurious mask=0 sample.\n"
            "  MinIntervalNs = H->PowerRepublish ? 1100000000ULL : 2000000000ULL;\n"
            "  if ((H->PowerLastNs != 0ULL) && (NowNs >= H->PowerLastNs) &&\n"
            "      (NowNs - H->PowerLastNs < MinIntervalNs)) {\n"
            "    return;\n"
            "  }\n"
            "  H->PowerRepublish = FALSE;\n"
            "  H->PowerLastNs = NowNs;\n"
            "  H->PowerSessionOpen = TRUE;\n"
            "  ZeroMem (&Args, sizeof (Args));\n"
            "  Args.Arg0 = AURORA_CSM_CTL_MAGIC;\n"
            "  Args.Arg1 = AURORA_CSM_CTL_OP_POWER;\n"
            "  ArmCallHvc (&Args);\n"
            "  if ((Args.Arg0 != AURORA_CSM_CTL_ACK) || ((Args.Arg1 & 0xFC00) != 0)) {\n"
            "    Args.Arg1 = Args.Arg2 = Args.Arg3 = 0;\n"
            "  }\n"
            "\n"
            "  Valid    = (UINT16)Args.Arg1;\n"
            "  Hot      = (UINT16)Args.Arg2;\n"
            "  Rpm0     = (UINT16)(Args.Arg2 >> 32);\n"
            "  Rpm1     = (UINT16)(Args.Arg2 >> 48);\n"
            "  HotValid = ((Valid & BIT4) != 0u) && (Hot >= 150u) && (Hot <= 1450u);\n"
            "\n"
            "  // Conservative workload limits for CSM, not hardware trip points or fan\n"
            "  // setpoints. Never lower an active guard on telemetry loss and never write\n"
            "  // SMC or disturb automatic control when telemetry is invalid.\n"
            "  if (HotValid) {\n"
            "    H->PowerInvalidStreak = 0u;\n"
            "    AnyFanStopped = ((((Valid & BIT6) != 0u) && (Rpm0 == 0u)) ||\n"
            "                     (((Valid & BIT7) != 0u) && (Rpm1 == 0u)));\n"
            "    H->PowerDelay = ComputeThermalWorkloadDelay (H->PowerDelay, Hot, AnyFanStopped);\n"
            "  } else {\n"
            "    if (H->PowerInvalidStreak < 255u) {\n"
            "      H->PowerInvalidStreak++;\n"
            "    }\n"
            "    // Keep any stronger existing guard; after two consecutive invalid polls,\n"
            "    // enforce a conservative 4 ms (50% duty) fail-safe workload floor.\n"
            "    if ((H->PowerInvalidStreak >= 2u) && (H->PowerDelay < 40000ULL)) {\n"
            "      H->PowerDelay = 40000ULL;\n"
            "    }\n"
            "  }\n"
            "\n"
            "  if ((H->PowerDelay != 0ULL) && (H->PowerTimer == NULL)) {\n"
            "    if (!EFI_ERROR (gBS->CreateEvent (EVT_TIMER, TPL_CALLBACK, NULL, NULL, &H->PowerTimer))) {\n"
            "      if (EFI_ERROR (gBS->SetTimer (H->PowerTimer, TimerRelative, 10000ULL))) {\n"
            "        gBS->CloseEvent (H->PowerTimer);\n"
            "        H->PowerTimer = NULL;\n"
            "      }\n"
            "    }\n"
            "  }\n"
            "\n"
            "  // The Win95 VMM remaps the EBDA. Use an unused, guest-read-only slot\n"
            "  // below the actual BIOS image at FE000. Never read guest-supplied fields.\n"
            "  Block    = H->Machine->BiosRom + CSM_BIOS_POWER_OFFSET;\n"
            "  if ((H->PowerSequence != 0u) &&\n"
            "      ((((CsmReadLe16 (Block + 6) ^ Valid) & 7u) != 0) ||\n"
            "       (((CsmReadLe32 (Block + 12) ^ (UINT32)(Args.Arg1 >> 16)) & 0x00FFFFFFu) != 0))) {\n"
            "    H->Machine->Bios.ApmPowerChanged = CSM_TRUE;\n"
            "  }\n"
            "  Sequence = H->PowerSequence + 2u;\n"
            "  if (Sequence == 0u) {\n"
            "    Sequence = 2u;\n"
            "  }\n"
            "  CsmWriteLe32 (Block + 8, Sequence - 1u);\n"
            "  MemoryFence ();\n"
            "  CsmWriteLe32 (Block, 0x4D533947u);  // G9SM\n"
            "  Block[4] = 1;\n"
            "  Block[5] = 32;\n"
            "  CsmWriteLe16 (Block + 6, Valid);\n"
            "  CsmWriteLe32 (Block + 12, (UINT32)(Args.Arg1 >> 16));\n"
            "  CsmWriteLe64 (Block + 16, Args.Arg2);\n"
            "  CsmWriteLe32 (Block + 24, (UINT32)Args.Arg3);\n"
            "  H->Machine->Bios.ApmMinutes = (UINT16)(Args.Arg3 >> 32);\n"
            "  CsmWriteLe32 (Block + 28, 0);\n"
            "  MemoryFence ();\n"
            "  CsmWriteLe32 (Block + 8, Sequence);\n"
            "  H->PowerSequence = Sequence;\n"
            "  // Preserve the preceding stopped sample and every transition poll\n"
            "  // for wake verification even after the initial dense log window.\n"
            "  if ((Sequence < 180u) || ((Sequence % 30u) == 0u) || !HotValid ||\n"
            "      ((Rpm0 == 0u) && (Rpm1 == 0u)) || (Block[15] == 0u) ||\n"
            "      (H->PowerDelay != H->PowerLastLoggedDelay) || (Block[15] != H->PowerLastFanPolicy)) {\n"
            "    DEBUG ((DEBUG_ERROR, \"[CSM-POWER] seq=%u mask=%x pct=%u ac=%u chg=%u fan=%u hot=%u pack=%u rpm=%u,%u max=%u,%u guard=%u\\r\\n\",\n"
            "      Sequence, (UINT32)Valid, (UINT32)Block[12], (UINT32)Block[13], (UINT32)Block[14], (UINT32)Block[15], (UINT32)Hot,\n"
            "      (UINT32)CsmReadLe16 (Block + 18), (UINT32)CsmReadLe16 (Block + 20), (UINT32)CsmReadLe16 (Block + 22),\n"
            "      (UINT32)CsmReadLe16 (Block + 24), (UINT32)CsmReadLe16 (Block + 26), (UINT32)H->PowerDelay));\n"
            "    H->PowerLastLoggedDelay = H->PowerDelay;\n"
            "    H->PowerLastFanPolicy   = Block[15];\n"
            "  }\n"
            "}\n"
        ),
    ),
    Hunk(
        name="manual_pipe_release",
        old=(
            "      if (Key.UnicodeChar == L'|') {\n"
            "        ARM_HVC_ARGS ReleaseArgs;\n"
            "        ZeroMem (&ReleaseArgs, sizeof (ReleaseArgs));\n"
            "        ReleaseArgs.Arg0 = AURORA_CSM_CTL_MAGIC;\n"
            "        ReleaseArgs.Arg1 = AURORA_CSM_CTL_OP_POWER_CLOSE;\n"
            "        ArmCallHvc (&ReleaseArgs);\n"
            "        DEBUG ((DEBUG_ERROR,\"[TEMP] Power session closed ack=%u\\r\\n\",ReleaseArgs.Arg0 == AURORA_CSM_CTL_ACK));\n"
            "        continue;\n"
            "      }\n"
        ),
        new=(
            "      if (Key.UnicodeChar == L'|') {\n"
            "        BOOLEAN Ack = ReleaseLegacyPowerSession (H, TRUE);\n"
            "        H->PowerReleased = TRUE;\n"
            "        DEBUG ((DEBUG_ERROR,\"[TEMP] Power session closed ack=%u\\r\\n\", Ack ? 1u : 0u));\n"
            "        continue;\n"
            "      }\n"
        ),
    ),
    Hunk(
        name="terminal_exit_and_tempsave_release",
        old=(
            "    ExitReason = CsmMachineRun (M);\n"
            "    if(ExitReason != CSM_EXIT_REBOOT)G9Shutdown();\n"
            "    if (ExitReason == CSM_EXIT_REBOOT || ExitReason == CSM_EXIT_SHUTDOWN) {\n"
            "      if (!G9Private && !TempSave (H)) {\n"
            "        DEBUG ((DEBUG_ERROR,\"[TEMP] Snapshot failure; keeping RAM disk powered\\r\\n\"));\n"
            "        for (;;) CpuPause ();\n"
            "      }\n"
            "    }\n"
            "    CsmVgaPresentIfDirty (M);\n"
        ),
        new=(
            "    ExitReason = CsmMachineRun (M);\n"
            "    if (ExitReason != CSM_EXIT_REBOOT || H->NumVcpus != 1 || H->RamDiskHdd == NULL ||\n"
            "        H->UsbHddBlk != NULL || RestartCount >= 6u) {\n"
            "      // Return SMC fan/power control immediately on terminal exit before any\n"
            "      // slow or potentially stalling disk checkpoint.\n"
            "      CloseLegacyPower (H);\n"
            "    }\n"
            "    if(ExitReason != CSM_EXIT_REBOOT)G9Shutdown();\n"
            "    if (ExitReason == CSM_EXIT_REBOOT || ExitReason == CSM_EXIT_SHUTDOWN) {\n"
            "      if (!G9Private && !TempSave (H)) {\n"
            "        // Never park in an infinite loop with an open SMC or manual fan session.\n"
            "        CloseLegacyPower (H);\n"
            "        DEBUG ((DEBUG_ERROR,\"[TEMP] Snapshot failure; keeping RAM disk powered\\r\\n\"));\n"
            "        for (;;) CpuPause ();\n"
            "      }\n"
            "    }\n"
            "    CsmVgaPresentIfDirty (M);\n"
        ),
    ),
    Hunk(
        name="restart_republish_rate_limit",
        old=(
            "  if (ExitReason == CSM_EXIT_REBOOT && H->NumVcpus == 1 && H->RamDiskHdd != NULL &&\n"
            "      H->UsbHddBlk == NULL && ++RestartCount <= 6u) {\n"
            "    // On Aura, disabling TSO closes the SMC and restores the host timer.\n"
            "    // Retain that EL2 session across this in-place restart. Only detach\n"
            "    // the retiring machine's callback. Ops still owns the original one.\n"
            "    M->Host.SetTso = NULL;\n"
            "    CsmMachineDestroy (M);\n"
            "    DEBUG ((DEBUG_ERROR, \"[TEMP] Guest-only restart %u, retaining RAM disk\\r\\n\", RestartCount));\n"
            "    ZeroMem ((VOID *)(UINTN)RamAddr, (UINTN)RamBytes);\n"
            "    ZeroMem ((VOID *)(UINTN)VramAddr, (UINTN)CSM_GPA_LFB_SIZE);\n"
            "    ZeroMem ((VOID *)(UINTN)ScratchAddr, ScratchBytes);\n"
            "    H->LastFrameValid = FALSE;\n"
            "    H->StartNs = H->LastStatNs = H->LastStatInsns = 0;\n"
            "    H->EscChordCount = 0;\n"
            "    Ops.BootDeviceOrder = AURORA_CSM_BOOT_HDD_FIRST;\n"
            "    // Republish into the new BIOS even if the prior sample was recent.\n"
            "    H->PowerLastNs = 0;\n"
            "    goto RestartGuest;\n"
            "  }\n"
        ),
        new=(
            "  if (ExitReason == CSM_EXIT_REBOOT && H->NumVcpus == 1 && H->RamDiskHdd != NULL &&\n"
            "      H->UsbHddBlk == NULL && ++RestartCount <= 6u) {\n"
            "    // On Aura, disabling TSO closes the SMC and restores the host timer.\n"
            "    // Retain that EL2 session across this in-place restart. Only detach\n"
            "    // the retiring machine's callback. Ops still owns the original one.\n"
            "    M->Host.SetTso = NULL;\n"
            "    CsmMachineDestroy (M);\n"
            "    DEBUG ((DEBUG_ERROR, \"[TEMP] Guest-only restart %u, retaining RAM disk\\r\\n\", RestartCount));\n"
            "    ZeroMem ((VOID *)(UINTN)RamAddr, (UINTN)RamBytes);\n"
            "    ZeroMem ((VOID *)(UINTN)VramAddr, (UINTN)CSM_GPA_LFB_SIZE);\n"
            "    ZeroMem ((VOID *)(UINTN)ScratchAddr, ScratchBytes);\n"
            "    H->LastFrameValid = FALSE;\n"
            "    H->StartNs = H->LastStatNs = H->LastStatInsns = 0;\n"
            "    H->EscChordCount = 0;\n"
            "    Ops.BootDeviceOrder = AURORA_CSM_BOOT_HDD_FIRST;\n"
            "    // Republish into the new BIOS once Aura's 1 s EL2 rate limit permits.\n"
            "    H->PowerRepublish = TRUE;\n"
            "    goto RestartGuest;\n"
            "  }\n"
        ),
    ),
)

FORBIDDEN_TOKENS = ("Ftst", "F0Md", "F1Md", "F0Tg", "F1Tg", "smc_write")


class PatchError(ValueError):
    """Raised when an input file cannot be safely patched."""


class AlreadyPatchedError(PatchError):
    """Raised when all 5 cooling patch hunks are already present."""


def read_regular_lf_source(path: Path) -> tuple[str, int]:
    if path.is_symlink():
        raise PatchError(f"{path}: refusing symlink target")
    try:
        st = os.lstat(path)
    except OSError as exc:
        raise PatchError(f"{path}: cannot stat: {exc}") from exc
    if not stat.S_ISREG(st.st_mode):
        raise PatchError(f"{path}: expected a regular file")
    raw = path.read_bytes()
    if b"\r\n" in raw or b"\r" in raw:
        raise PatchError(f"{path}: unexpected CR/CRLF line endings; expected LF-only source")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PatchError(f"{path}: invalid UTF-8: {exc}") from exc
    return text, stat.S_IMODE(st.st_mode)


def apply_cooling_patch(source: str) -> str:
    # The AGX attachment can precede or follow cooling. Preserve its
    # checkpoint failure hook while retaining exact anchor validation.
    hunks = HUNKS
    if "extern void g9_hw_stop (void);" in source:
        park = "        for (;;) CpuPause ();"
        stop = "        g9_hw_stop ();\n" + park
        hunks = tuple(Hunk(h.name, h.old.replace(park, stop), h.new.replace(park, stop))
                      for h in HUNKS)
    old_counts = {h.name: source.count(h.old) for h in hunks}
    new_counts = {h.name: source.count(h.new) for h in hunks}

    if all(c == 0 for c in old_counts.values()) and all(c == 1 for c in new_counts.values()):
        if PATCH_MARKER in source:
            raise AlreadyPatchedError("all 5 cooling reliability hunks are already applied")

    missing = [name for name, c in old_counts.items() if c == 0]
    dupes = [name for name, c in old_counts.items() if c > 1]
    partial = [name for name, c in new_counts.items() if c > 0]
    if missing or dupes or partial:
        parts = []
        if missing:
            parts.append("missing anchors: " + ", ".join(missing))
        if dupes:
            parts.append("duplicate anchors: " + ", ".join(dupes))
        if partial:
            parts.append("partial post-patch anchors already present: " + ", ".join(partial))
        raise PatchError(
            "source does not match expected retain*/agx* AuroraCsmUefiHost.c baseline ("
            + "; ".join(parts)
            + ")"
        )

    patched = source
    for hunk in hunks:
        patched = patched.replace(hunk.old, hunk.new, 1)

    # Self-verify output before ever touching disk.
    for hunk in hunks:
        if patched.count(hunk.old) != 0:
            raise PatchError(f"internal check failed: pre-patch anchor remained for {hunk.name}")
        if patched.count(hunk.new) != 1:
            raise PatchError(f"internal check failed: post-patch anchor count != 1 for {hunk.name}")
    for token in FORBIDDEN_TOKENS:
        if token in patched and token not in source:
            raise PatchError(f"safety check failed: forbidden SMC token {token!r} introduced")
    if patched.count("{") - patched.count("}") != source.count("{") - source.count("}"):
        raise PatchError("internal check failed: brace balance changed")

    return patched


def atomic_write_in_place(path: Path, data: bytes, mode: int) -> None:
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.cooling.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Apply the J516c cooling reliability patch to staged AuroraCsmUefiHost.c copies."
    )
    parser.add_argument(
        "targets",
        nargs="+",
        type=Path,
        help="staged AuroraCsmUefiHost.c file(s) to patch in place (use private build copies only)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="validate anchors and self-checks without modifying any file",
    )
    parser.add_argument(
        "--diff",
        action="store_true",
        help="print unified diff to stdout",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="write patched result to a new file instead of editing in place (single target only)",
    )
    parser.add_argument(
        "--allow-already-patched",
        action="store_true",
        help="exit 0 instead of 2 when a target already has all 5 cooling hunks applied",
    )
    args = parser.parse_args(argv)

    if args.output is not None and len(args.targets) != 1:
        parser.error("--output requires exactly one input file")
    if args.output is not None and args.check:
        parser.error("--output cannot be combined with --check")

    # Two-phase validation: check every target before modifying any file so a
    # batch run across 95/98/Me copies never leaves a partially updated set.
    planned: list[tuple[Path, int, str, str, str, str]] = []
    already_patched_any = False

    for target in args.targets:
        try:
            source, mode = read_regular_lf_source(target)
            before_sha = hashlib.sha256(source.encode("utf-8")).hexdigest()
            patched = apply_cooling_patch(source)
        except AlreadyPatchedError as exc:
            print(f"ALREADY_PATCHED {target}: {exc}", file=sys.stderr)
            already_patched_any = True
            continue
        except PatchError as exc:
            print(f"ERROR {target}: {exc}", file=sys.stderr)
            return 1

        after_sha = hashlib.sha256(patched.encode("utf-8")).hexdigest()
        planned.append((target, mode, source, patched, before_sha, after_sha))

    if already_patched_any and not args.allow_already_patched:
        if not planned:
            return 2
        print(
            "ERROR: mixed patched and unpatched targets; aborting without writes "
            "(pass --allow-already-patched to skip already-patched files)",
            file=sys.stderr,
        )
        return 2

    if args.output is not None and planned:
        if args.output.exists() or args.output.is_symlink():
            print(f"ERROR {args.output}: output path already exists", file=sys.stderr)
            return 1

    for target, mode, source, patched, before_sha, after_sha in planned:
        after_bytes = patched.encode("utf-8")

        if args.diff:
            diff_lines = difflib.unified_diff(
                source.splitlines(keepends=True),
                patched.splitlines(keepends=True),
                fromfile=f"a/{target.name}",
                tofile=f"b/{target.name}",
            )
            sys.stdout.writelines(diff_lines)

        if args.check:
            print(f"CHECK_OK {target} before={before_sha[:12]} after={after_sha[:12]}")
            continue

        if args.output is not None:
            with args.output.open("xb") as out:
                out.write(after_bytes)
            print(f"WROTE {args.output} before={before_sha[:12]} after={after_sha[:12]}")
        else:
            atomic_write_in_place(target, after_bytes, mode)
            print(f"PATCHED {target} before={before_sha[:12]} after={after_sha[:12]}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
