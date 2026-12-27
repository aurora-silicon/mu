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
  UINT32  Value;

  if (!AuraAcpiTableHeaderValid (Table, Size)) {
    return FALSE;
  }

  if (AuraClassifyStaticGpuDisplayTable (Table) != AuraGpuDisplayTableJ813LegacyDisplay) {
    return TRUE;
  }

  /* Selection, not successful GPU publication: failure cannot republish a
   * second owner. BasicDisplay retains the POST framebuffer. */
  if (AppleJ813UnifiedDisplaySelected () ||
      !FixedPcdGetBool (PcdAppleJ813DisplayDevice)) {
    return FALSE;
  }

  Value = 0;
  if (!AuraDtReadU32 ("/chosen", "chip-id", &Value) || (Value != 0x8142)) {
    DEBUG ((DEBUG_ERROR, "Aura J813 display: not T8142 (chip-id 0x%x); AURA8180 withheld\n", Value));
    return FALSE;
  }

  if (!AuraDtHasDisplayPairWithCompatible ()) {
    DEBUG ((DEBUG_ERROR, "Aura J813 display: ADT has no dcp/disp0; AURA8180 withheld\n"));
    return FALSE;
  }

  DEBUG ((DEBUG_INIT | DEBUG_INFO, "Aura J813 display: publishing AURA8180\n"));
  return TRUE;
}
