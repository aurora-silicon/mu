/* SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT */
/*
 * Universal Aurora Apple Media Engine dynamic SSDT publisher.
 *
 * Publishes resourceless SSDTs gated strictly on live ADT discovery (and
 * enabled status -- absent "status" property or "okay"/"ok"):
 *   - AURAAVD0 (\_SB.AVD0, _HID "AURAAVD0"): /arm-io/avd, /arm-io/avd0
 *   - AURAAVE0 (\_SB.AVE0, _HID "AURAAVE0"): /arm-io/ave, /arm-io/ave0
 *   - AURAJPG0 (\_SB.JPG0, _HID "AURAJPG0"): /arm-io/jpeg, /arm-io/jpeg0, /arm-io/jpeg1
 *   - AURAPRS0 (\_SB.PRS0, _HID "AURAPRS0"): /arm-io/prores, /arm-io/prores0,
 *                                            /arm-io/apr, /arm-io/apr0
 *   - AURASCL0 (\_SB.SCL0, _HID "AURASCL0"): /arm-io/scaler, /arm-io/scaler0,
 *                                            /arm-io/scaler1
 *
 * None of these tables declare _CRS or IRQ resources: the corresponding
 * Windows drivers resolve MMIO, DART, PMGR, and firmware carveouts directly
 * from the live ADT, so empty _CRS avoids all cross-SoC resource conflicts.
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

/*
 * Compiled with Intel iasl (-vw 6035) from:
 *
 * DefinitionBlock ("AURAJPG0.aml", "SSDT", 2, "AURORA", "AURAJPG0", 0x00000001)
 * {
 *     Scope (\_SB)
 *     {
 *         Device (JPG0)
 *         {
 *             Name (_HID, "AURAJPG0")
 *             Name (_UID, Zero)
 *             Name (_CCA, One)
 *             Method (_STA, 0, NotSerialized) { Return (0x0F) }
 *         }
 *     }
 * }
 */
STATIC CONST UINT8  mAuraJpgSsdtTemplate[] = {
  0x53, 0x53, 0x44, 0x54, 0x57, 0x00, 0x00, 0x00,
  0x02, 0xB6, 0x41, 0x55, 0x52, 0x4F, 0x52, 0x41,
  0x41, 0x55, 0x52, 0x41, 0x4A, 0x50, 0x47, 0x30,
  0x01, 0x00, 0x00, 0x00, 0x49, 0x4E, 0x54, 0x4C,
  0x08, 0x04, 0x26, 0x20, 0x10, 0x32, 0x5C, 0x5F,
  0x53, 0x42, 0x5F, 0x5B, 0x82, 0x2A, 0x4A, 0x50,
  0x47, 0x30, 0x08, 0x5F, 0x48, 0x49, 0x44, 0x0D,
  0x41, 0x55, 0x52, 0x41, 0x4A, 0x50, 0x47, 0x30,
  0x00, 0x08, 0x5F, 0x55, 0x49, 0x44, 0x00, 0x08,
  0x5F, 0x43, 0x43, 0x41, 0x01, 0x14, 0x09, 0x5F,
  0x53, 0x54, 0x41, 0x00, 0xA4, 0x0A, 0x0F
};

/*
 * Compiled with Intel iasl (-vw 6035) from:
 *
 * DefinitionBlock ("AURAPRS0.aml", "SSDT", 2, "AURORA", "AURAPRS0", 0x00000001)
 * {
 *     Scope (\_SB)
 *     {
 *         Device (PRS0)
 *         {
 *             Name (_HID, "AURAPRS0")
 *             Name (_UID, Zero)
 *             Name (_CCA, One)
 *             Method (_STA, 0, NotSerialized) { Return (0x0F) }
 *         }
 *     }
 * }
 */
STATIC CONST UINT8  mAuraPrsSsdtTemplate[] = {
  0x53, 0x53, 0x44, 0x54, 0x57, 0x00, 0x00, 0x00,
  0x02, 0x7A, 0x41, 0x55, 0x52, 0x4F, 0x52, 0x41,
  0x41, 0x55, 0x52, 0x41, 0x50, 0x52, 0x53, 0x30,
  0x01, 0x00, 0x00, 0x00, 0x49, 0x4E, 0x54, 0x4C,
  0x08, 0x04, 0x26, 0x20, 0x10, 0x32, 0x5C, 0x5F,
  0x53, 0x42, 0x5F, 0x5B, 0x82, 0x2A, 0x50, 0x52,
  0x53, 0x30, 0x08, 0x5F, 0x48, 0x49, 0x44, 0x0D,
  0x41, 0x55, 0x52, 0x41, 0x50, 0x52, 0x53, 0x30,
  0x00, 0x08, 0x5F, 0x55, 0x49, 0x44, 0x00, 0x08,
  0x5F, 0x43, 0x43, 0x41, 0x01, 0x14, 0x09, 0x5F,
  0x53, 0x54, 0x41, 0x00, 0xA4, 0x0A, 0x0F
};

/*
 * Compiled with Intel iasl (-vw 6035) from:
 *
 * DefinitionBlock ("AURASCL0.aml", "SSDT", 2, "AURORA", "AURASCL0", 0x00000001)
 * {
 *     Scope (\_SB)
 *     {
 *         Device (SCL0)
 *         {
 *             Name (_HID, "AURASCL0")
 *             Name (_UID, Zero)
 *             Name (_CCA, One)
 *             Method (_STA, 0, NotSerialized) { Return (0x0F) }
 *         }
 *     }
 * }
 */
STATIC CONST UINT8  mAuraSclSsdtTemplate[] = {
  0x53, 0x53, 0x44, 0x54, 0x57, 0x00, 0x00, 0x00,
  0x02, 0xB3, 0x41, 0x55, 0x52, 0x4F, 0x52, 0x41,
  0x41, 0x55, 0x52, 0x41, 0x53, 0x43, 0x4C, 0x30,
  0x01, 0x00, 0x00, 0x00, 0x49, 0x4E, 0x54, 0x4C,
  0x08, 0x04, 0x26, 0x20, 0x10, 0x32, 0x5C, 0x5F,
  0x53, 0x42, 0x5F, 0x5B, 0x82, 0x2A, 0x53, 0x43,
  0x4C, 0x30, 0x08, 0x5F, 0x48, 0x49, 0x44, 0x0D,
  0x41, 0x55, 0x52, 0x41, 0x53, 0x43, 0x4C, 0x30,
  0x00, 0x08, 0x5F, 0x55, 0x49, 0x44, 0x00, 0x08,
  0x5F, 0x43, 0x43, 0x41, 0x01, 0x14, 0x09, 0x5F,
  0x53, 0x54, 0x41, 0x00, 0xA4, 0x0A, 0x0F
};

typedef struct {
  CONST CHAR8  *HidName;
  CONST CHAR8  *DeviceName;
  CONST UINT8  *Template;
  UINTN        TemplateSize;
  CONST CHAR8  *AdtPaths[6];
} AURA_MEDIA_DEVICE_DESC;

STATIC CONST AURA_MEDIA_DEVICE_DESC  mAuraMediaDevices[] = {
  {
    "AURAAVD0",
    "AVD0",
    mAuraAvdSsdtTemplate,
    sizeof (mAuraAvdSsdtTemplate),
    { "/arm-io/avd", "/arm-io/avd0", "/arm-io/avd1", NULL, NULL, NULL }
  },
  {
    "AURAAVE0",
    "AVE0",
    mAuraAveSsdtTemplate,
    sizeof (mAuraAveSsdtTemplate),
    { "/arm-io/ave", "/arm-io/ave0", "/arm-io/ave1", NULL, NULL, NULL }
  },
  {
    "AURAJPG0",
    "JPG0",
    mAuraJpgSsdtTemplate,
    sizeof (mAuraJpgSsdtTemplate),
    { "/arm-io/jpeg", "/arm-io/jpeg0", "/arm-io/jpeg1", NULL, NULL, NULL }
  },
  {
    "AURAPRS0",
    "PRS0",
    mAuraPrsSsdtTemplate,
    sizeof (mAuraPrsSsdtTemplate),
    { "/arm-io/prores", "/arm-io/prores0", "/arm-io/prores1", "/arm-io/apr", "/arm-io/apr0", "/arm-io/apr1" }
  },
  {
    "AURASCL0",
    "SCL0",
    mAuraSclSsdtTemplate,
    sizeof (mAuraSclSsdtTemplate),
    { "/arm-io/scaler", "/arm-io/scaler0", "/arm-io/scaler1", NULL, NULL, NULL }
  }
};

STATIC
BOOLEAN
AuraMediaStatusIsOkay (
  IN CONST CHAR8  *StatusStr,
  IN UINTN        StatusLen
  )
{
  UINTN  Len;

  if ((StatusStr == NULL) || (StatusLen == 0)) {
    return TRUE;
  }

  Len = 0;
  while ((Len < StatusLen) && (StatusStr[Len] != '\0')) {
    Len++;
  }

  if (Len == 0) {
    return TRUE;
  }

  if ((Len == 4) &&
      (StatusStr[0] == 'o') && (StatusStr[1] == 'k') &&
      (StatusStr[2] == 'a') && (StatusStr[3] == 'y'))
  {
    return TRUE;
  }

  if ((Len == 2) && (StatusStr[0] == 'o') && (StatusStr[1] == 'k')) {
    return TRUE;
  }

  return FALSE;
}

STATIC
BOOLEAN
AuraMediaHasEnabledAdtNode (
  IN CONST AURA_MEDIA_DEVICE_DESC  *Desc
  )
{
  UINTN  PathIndex;

  for (PathIndex = 0; PathIndex < ARRAY_SIZE (Desc->AdtPaths); PathIndex++) {
    dt_node_t    *Node;
    CONST CHAR8  *StatusProp;
    UINTN        StatusLen;

    if (Desc->AdtPaths[PathIndex] == NULL) {
      break;
    }

    Node = dt_get (Desc->AdtPaths[PathIndex]);
    if (Node == NULL) {
      continue;
    }

    StatusLen  = 0;
    StatusProp = (CONST CHAR8 *)dt_prop (Node, "status", &StatusLen);
    if (AuraMediaStatusIsOkay (StatusProp, StatusLen)) {
      return TRUE;
    }
  }

  return FALSE;
}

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
  BOOLEAN     AnyFound;
  EFI_STATUS  OverallStatus;
  UINTN       Index;

  if (AcpiTable == NULL) {
    return EFI_INVALID_PARAMETER;
  }

  AnyFound      = FALSE;
  OverallStatus = EFI_SUCCESS;

  for (Index = 0; Index < ARRAY_SIZE (mAuraMediaDevices); Index++) {
    EFI_STATUS  Status;

    if (!AuraMediaHasEnabledAdtNode (&mAuraMediaDevices[Index])) {
      continue;
    }

    AnyFound = TRUE;
    Status   = AuraInstallMediaSsdt (
                 AcpiTable,
                 mAuraMediaDevices[Index].Template,
                 mAuraMediaDevices[Index].TemplateSize,
                 mAuraMediaDevices[Index].HidName,
                 mAuraMediaDevices[Index].DeviceName
                 );
    if (EFI_ERROR (Status) && !EFI_ERROR (OverallStatus)) {
      OverallStatus = Status;
    }
  }

  if (!AnyFound) {
    return EFI_NOT_FOUND;
  }

  return OverallStatus;
}
