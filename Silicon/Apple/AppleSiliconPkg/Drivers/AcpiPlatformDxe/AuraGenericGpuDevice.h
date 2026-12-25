/* SPDX-License-Identifier: MIT */
/*
 * Apple Silicon GPU + Display ACPI admission and live-ADT fallback publisher:
 *   - AuraBoardGpuTableAdmitted(): table-driven static board GPU SSDT
 *     admission and carveout patching for J313 ("AURA810F"),
 *     J516c/J514s ("AURA603F"), and J804/J873 ("AURA815F"/"AURA815G").
 *   - AuraInstallGenericGpuTable(): fallback live-ADT unified GPU + Display
 *     SSDT publisher (_HID "AURAAGX0" with SoC-specific _CID, SSDT "AURAGPU0"),
 *     running only when no static board GPU SSDT was seen or installed and
 *     Aura injected /chosen/aura,windows-unified-display-v1 == 1. Supports all
 *     single-ASC (G13/G14/G15/G16) and dual-ASC (G17/G18) Apple Silicon SoCs
 *     except T6032 (M3 Ultra), which is explicitly refused.
 */
#ifndef AURA_GENERIC_GPU_DEVICE_H_
#define AURA_GENERIC_GPU_DEVICE_H_

#include <IndustryStandard/Acpi.h>
#include <Protocol/AcpiTable.h>
#include <Uefi.h>

#define AURA_GENERIC_UNIFIED_DISPLAY_MARKER  "aura,windows-unified-display-v1"
#define AURA_GPU_FW_MARKER                   "aura,windows-gpu-fw-v1"

/* TRUE for every table except the static board GPU SSDTs ("AURA810F",
 * "AURA603F", "AURA815F", "AURA815G"), which are admitted and patched in place
 * only when the board PCD, Aura markers, chip/board identity, required ADT
 * nodes, and iBoot GPU DRAM carveouts all validate fail-closed. */
BOOLEAN
AuraBoardGpuTableAdmitted (
  IN OUT EFI_ACPI_DESCRIPTION_HEADER  *Table,
  IN     UINTN                        Size
  );

EFI_STATUS
AuraInstallGenericGpuTable (
  IN EFI_ACPI_TABLE_PROTOCOL  *AcpiTable
  );

#endif /* AURA_GENERIC_GPU_DEVICE_H_ */
