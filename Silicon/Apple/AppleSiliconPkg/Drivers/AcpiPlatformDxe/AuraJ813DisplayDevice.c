/* SPDX-License-Identifier: MIT */
/*
 * J813 display coprocessor device (Platform/J813BoardPkg/AcpiTables/
 * DISP.asl, ACPI\AURA8180).
 *
 * The SSDT is admitted only in images built with PcdAppleJ813DisplayDevice,
 * on T8142 (chip 0x8142), when the ADT describes /arm-io/dcp and
 * /arm-io/disp0. Its seven MMIO windows are fixed T8142 addresses and are
 * not patched. Any doubt withholds the device; BasicDisplay is unaffected
 * either way.
 */
#include <Uefi.h>
#include <IndustryStandard/Acpi.h>
#include <Library/AppleDTLib.h>
#include <Library/BaseMemoryLib.h>
#include <Library/DebugLib.h>
#include <Library/PcdLib.h>

#include "AuraGpuDisplayPolicy.h"
#include "AuraJ813DisplayDevice.h"
#include "AuraJ813UnifiedDisplay.h"

BOOLEAN
AppleJ813DisplayTableAdmitted (
  IN CONST EFI_ACPI_DESCRIPTION_HEADER  *Table,
  IN       UINTN                        Size
  )
{
  if (!AuraAcpiTableHeaderValid (Table, Size)) {
    return FALSE;
  }

  if (AuraClassifyStaticGpuDisplayTable (Table) != AuraGpuDisplayTableJ813LegacyDisplay) {
    return TRUE;
  }

  /* Legacy split display SSDT (AURA818D) is retired: internal DCP scanout is
   * owned exclusively by unified AURAAGX0/AURA8171 (GPUF/GPUP). Always
   * withhold fail-closed so no phantom unbound device is exposed. */
  DEBUG ((DEBUG_INIT | DEBUG_INFO, "Aura J813 display: withholding retired legacy split display SSDT\n"));
  return FALSE;
}
