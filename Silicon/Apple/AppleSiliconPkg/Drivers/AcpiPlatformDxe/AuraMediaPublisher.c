/* SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT */
/*
 * Universal Aurora Apple Video Decoder (AVD0 / AURAAVD0) and Apple Video
 * Encoder (AVE0 / AURAAVE0) dynamic SSDT publisher.
 *
 * Publishes resourceless SSDTs gated strictly on live ADT discovery:
 *   - AURAAVD0 (\_SB.AVD0, _HID "AURAAVD0") iff /arm-io/avd or /arm-io/avd0 exists.
 *   - AURAAVE0 (\_SB.AVE0, _HID "AURAAVE0") iff /arm-io/ave or /arm-io/ave0 exists.
 *
 * Neither table declares _CRS or IRQ resources: AppleAvd and AppleAve resolve
 * MMIO, DART, PMGR, and firmware carveouts directly from the live ADT, so
 * empty _CRS avoids all cross-SoC resource conflicts.
 */
#include <PiDxe.h>
#include <IndustryStandard/Acpi.h>
#include <Library/AppleDTLib.h>
#include <Library/BaseLib.h>
#include <Library/BaseMemoryLib.h>
#include <Library/DebugLib.h>
#include <Library/MemoryAllocationLib.h>

#include "AuraMediaPublisher.h"

/*
 * Compiled with Intel iasl (-vw 6035) from:
 *
 * DefinitionBlock ("AURAAVD0.aml", "SSDT", 2, "AURORA", "AURAAVD0", 0x00000001)
 * {
 *     Scope (\_SB)
 *     {
 *         Device (AVD0)
 *         {
 *             Name (_HID, "AURAAVD0")
 *             Name (_UID, Zero)
 *             Name (_CCA, One)
 *             Method (_STA, 0, NotSerialized) { Return (0x0F) }
 *         }
 *     }
 * }
 */
STATIC CONST UINT8  mAuraAvdSsdtTemplate[] = {
  0x53, 0x53, 0x44, 0x54, 0x57, 0x00, 0x00, 0x00,
  0x02, 0xC8, 0x41, 0x55, 0x52, 0x4F, 0x52, 0x41,
  0x41, 0x55, 0x52, 0x41, 0x41, 0x56, 0x44, 0x30,
  0x01, 0x00, 0x00, 0x00, 0x49, 0x4E, 0x54, 0x4C,
  0x08, 0x04, 0x26, 0x20, 0x10, 0x32, 0x5C, 0x5F,
  0x53, 0x42, 0x5F, 0x5B, 0x82, 0x2A, 0x41, 0x56,
  0x44, 0x30, 0x08, 0x5F, 0x48, 0x49, 0x44, 0x0D,
  0x41, 0x55, 0x52, 0x41, 0x41, 0x56, 0x44, 0x30,
  0x00, 0x08, 0x5F, 0x55, 0x49, 0x44, 0x00, 0x08,
  0x5F, 0x43, 0x43, 0x41, 0x01, 0x14, 0x09, 0x5F,
  0x53, 0x54, 0x41, 0x00, 0xA4, 0x0A, 0x0F
};

/*
 * Compiled with Intel iasl (-vw 6035) from:
 *
 * DefinitionBlock ("AURAAVE0.aml", "SSDT", 2, "AURORA", "AURAAVE0", 0x00000001)
 * {
 *     Scope (\_SB)
 *     {
 *         Device (AVE0)
 *         {
 *             Name (_HID, "AURAAVE0")
 *             Name (_UID, Zero)
 *             Name (_CCA, One)
 *             Method (_STA, 0, NotSerialized) { Return (0x0F) }
 *         }
 *     }
 * }
 */
STATIC CONST UINT8  mAuraAveSsdtTemplate[] = {
  0x53, 0x53, 0x44, 0x54, 0x57, 0x00, 0x00, 0x00,
  0x02, 0xC5, 0x41, 0x55, 0x52, 0x4F, 0x52, 0x41,
  0x41, 0x55, 0x52, 0x41, 0x41, 0x56, 0x45, 0x30,
  0x01, 0x00, 0x00, 0x00, 0x49, 0x4E, 0x54, 0x4C,
  0x08, 0x04, 0x26, 0x20, 0x10, 0x32, 0x5C, 0x5F,
  0x53, 0x42, 0x5F, 0x5B, 0x82, 0x2A, 0x41, 0x56,
  0x45, 0x30, 0x08, 0x5F, 0x48, 0x49, 0x44, 0x0D,
  0x41, 0x55, 0x52, 0x41, 0x41, 0x56, 0x45, 0x30,
  0x00, 0x08, 0x5F, 0x55, 0x49, 0x44, 0x00, 0x08,
  0x5F, 0x43, 0x43, 0x41, 0x01, 0x14, 0x09, 0x5F,
  0x53, 0x54, 0x41, 0x00, 0xA4, 0x0A, 0x0F
};

STATIC
EFI_STATUS
AuraInstallMediaSsdt (
  IN EFI_ACPI_TABLE_PROTOCOL  *AcpiTable,
  IN CONST UINT8              *Template,
  IN UINTN                    TemplateSize,
  IN CONST CHAR8              *HidName,
  IN CONST CHAR8              *DeviceName
  )
{
  EFI_ACPI_DESCRIPTION_HEADER  *Table;
  UINTN                        TableHandle;
  EFI_STATUS                   Status;

  (VOID)HidName;
  (VOID)DeviceName;

  Table = AllocateCopyPool (TemplateSize, Template);
  if (Table == NULL) {
    return EFI_OUT_OF_RESOURCES;
  }

  Table->Checksum = 0;
  Table->Checksum = CalculateCheckSum8 ((CONST UINT8 *)Table, TemplateSize);

  TableHandle = 0;
  Status      = AcpiTable->InstallAcpiTable (
                             AcpiTable,
                             Table,
                             TemplateSize,
                             &TableHandle
                             );
  FreePool (Table);

  if (!EFI_ERROR (Status)) {
    DEBUG ((
      DEBUG_INIT | DEBUG_INFO,
      "Aura Media: SSDT %a (\\_SB.%a) published (%u bytes)\n",
      HidName,
      DeviceName,
      (UINT32)TemplateSize
      ));
  }

  return Status;
}

EFI_STATUS
AuraInstallMediaTables (
  IN EFI_ACPI_TABLE_PROTOCOL  *AcpiTable
  )
{
  BOOLEAN     HasAvd;
  BOOLEAN     HasAve;
  EFI_STATUS  OverallStatus;
  EFI_STATUS  Status;

  if (AcpiTable == NULL) {
    return EFI_INVALID_PARAMETER;
  }

  HasAvd = (dt_get ("/arm-io/avd") != NULL) || (dt_get ("/arm-io/avd0") != NULL);
  HasAve = (dt_get ("/arm-io/ave") != NULL) || (dt_get ("/arm-io/ave0") != NULL);
  if (!HasAvd && !HasAve) {
    return EFI_NOT_FOUND;
  }

  OverallStatus = EFI_SUCCESS;

  if (HasAvd) {
    Status = AuraInstallMediaSsdt (
               AcpiTable,
               mAuraAvdSsdtTemplate,
               sizeof (mAuraAvdSsdtTemplate),
               "AURAAVD0",
               "AVD0"
               );
    if (EFI_ERROR (Status) && !EFI_ERROR (OverallStatus)) {
      OverallStatus = Status;
    }
  }

  if (HasAve) {
    Status = AuraInstallMediaSsdt (
               AcpiTable,
               mAuraAveSsdtTemplate,
               sizeof (mAuraAveSsdtTemplate),
               "AURAAVE0",
               "AVE0"
               );
    if (EFI_ERROR (Status) && !EFI_ERROR (OverallStatus)) {
      OverallStatus = Status;
    }
  }

  return OverallStatus;
}
