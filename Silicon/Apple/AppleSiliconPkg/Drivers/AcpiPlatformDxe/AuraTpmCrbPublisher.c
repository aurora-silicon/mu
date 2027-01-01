/* SPDX-License-Identifier: MIT */
/*
 * Universal Aurora TPM 2.0 CRB ACPI publisher.
 *
 * When the host announces an emulated TPM CRB through /chosen/aura,tpm-base
 * (u64 little-endian locality page base), publish the two objects Windows
 * needs to find it:
 *
 *   - the "TPM2" ACPI table (revision 4, 52 bytes, StartMethod 7 = CRB,
 *     AddressOfControlArea = base + 0x40);
 *   - an SSDT with \_SB.TPM0 (_HID "MSFT0101", _STA 0x0F, _CRS claiming the
 *     4 KiB locality page as non-cacheable read/write MMIO).
 *
 * The constants mirror drivers/AppleTpmCrb/AppleTpmCrbCore.h in Glass. The
 * base is validated (nonzero, 4 KiB aligned, outside system memory) before
 * anything is installed. Without /chosen/aura,tpm-base this returns
 * EFI_NOT_FOUND and the ACPI namespace is byte-identical to a boot with no
 * TPM attached. Non-fatal by construction.
 */
#include <PiDxe.h>
#include <IndustryStandard/Acpi.h>
#include <IndustryStandard/AuraTpmCrbAcpi.h>
#include <Library/AmlLib/AmlLib.h>
#include <Library/AppleDTLib.h>
#include <Library/BaseLib.h>
#include <Library/BaseMemoryLib.h>
#include <Library/DebugLib.h>
#include <Library/MemoryAllocationLib.h>

#include "AuraAcpiPatchHelpers.h"
#include "AuraTpmCrbPublisher.h"

STATIC
VOID
AuraTpmWriteLe32 (
  OUT UINT8   *Out,
  IN  UINT32  Value
  )
{
  Out[0] = (UINT8)(Value & 0xFFu);
  Out[1] = (UINT8)((Value >> 8) & 0xFFu);
  Out[2] = (UINT8)((Value >> 16) & 0xFFu);
  Out[3] = (UINT8)(Value >> 24);
}

STATIC
VOID
AuraTpmWriteLe64 (
  OUT UINT8   *Out,
  IN  UINT64  Value
  )
{
  AuraTpmWriteLe32 (Out, (UINT32)(Value & 0xFFFFFFFFu));
  AuraTpmWriteLe32 (Out + 4, (UINT32)(Value >> 32));
}

/*
 * Serialize the "TPM2" table for a validated locality page base into the
 * 52-byte buffer Out. Same byte image as ntasi_tpm_acpi_build_tpm2() in
 * Glass drivers/AppleTpmCrb/AppleTpmCrbCore.c, checksum included.
 */
STATIC
VOID
AuraTpmBuildTpm2Table (
  IN  UINT64  LocalityBase,
  OUT UINT8   *Out
  )
{
  ZeroMem (Out, NTASI_TPM2_ACPI_TABLE_LENGTH);

  CopyMem (Out, NTASI_TPM2_ACPI_SIGNATURE, sizeof (NTASI_TPM2_ACPI_SIGNATURE) - 1);
  AuraTpmWriteLe32 (Out + 4, NTASI_TPM2_ACPI_TABLE_LENGTH);
  Out[8] = (UINT8)NTASI_TPM2_ACPI_REVISION;
  CopyMem (Out + 10, NTASI_TPM2_ACPI_OEM_ID, sizeof (NTASI_TPM2_ACPI_OEM_ID) - 1);
  CopyMem (
    Out + 16,
    NTASI_TPM2_ACPI_OEM_TABLE_ID,
    sizeof (NTASI_TPM2_ACPI_OEM_TABLE_ID) - 1
    );
  AuraTpmWriteLe32 (Out + 24, NTASI_TPM2_ACPI_OEM_REVISION);
  CopyMem (Out + 28, NTASI_TPM2_ACPI_CREATOR_ID, sizeof (NTASI_TPM2_ACPI_CREATOR_ID) - 1);
  AuraTpmWriteLe32 (Out + 32, NTASI_TPM2_ACPI_CREATOR_REVISION);
  AuraTpmWriteLe32 (
    Out + NTASI_TPM2_ACPI_FLAGS_OFFSET,
    NTASI_TPM2_ACPI_PLATFORM_CLASS_CLIENT
    );
  AuraTpmWriteLe64 (
    Out + NTASI_TPM2_ACPI_CONTROL_AREA_OFFSET,
    LocalityBase + (UINT64)NTASI_TPM_CTRL_AREA_OFFSET
    );
  AuraTpmWriteLe32 (
    Out + NTASI_TPM2_ACPI_START_METHOD_OFFSET,
    NTASI_TPM2_ACPI_START_METHOD_CRB
    );

  Out[9] = CalculateCheckSum8 (Out, NTASI_TPM2_ACPI_TABLE_LENGTH);
}

STATIC
BOOLEAN
AuraTpmBaseValid (
  IN UINT64  Base
  )
{
  if ((Base == 0) ||
      ((Base & ((UINT64)NTASI_TPM_LOCALITY_SIZE - 1)) != 0))
  {
    DEBUG ((
      DEBUG_ERROR,
      "Aura TPM ACPI: base 0x%lx is not a nonzero 4 KiB aligned page; "
      "withholding TPM2/MSFT0101\n",
      Base
      ));
    return FALSE;
  }

  if (AuraAcpiOverlapsSystemMemory (Base, (UINT64)NTASI_TPM_LOCALITY_SIZE)) {
    DEBUG ((
      DEBUG_ERROR,
      "Aura TPM ACPI: base 0x%lx lies in system memory; "
      "withholding TPM2/MSFT0101\n",
      Base
      ));
    return FALSE;
  }

  return TRUE;
}

EFI_STATUS
AuraInstallTpmTables (
  IN EFI_ACPI_TABLE_PROTOCOL  *AcpiTable
  )
{
  dt_node_t                    *Chosen;
  CONST VOID                   *Prop;
  UINTN                        PropLen;
  UINT64                       Base;
  UINT8                        Tpm2Table[NTASI_TPM2_ACPI_TABLE_LENGTH];
  AML_ROOT_NODE_HANDLE         Root = NULL;
  AML_OBJECT_NODE_HANDLE       Scope = NULL;
  AML_OBJECT_NODE_HANDLE       Dev = NULL;
  AML_OBJECT_NODE_HANDLE       Crs = NULL;
  EFI_ACPI_DESCRIPTION_HEADER  *Ssdt = NULL;
  UINTN                        TableHandle;
  UINTN                        Tpm2TableHandle;
  EFI_STATUS                   Status;

  if (AcpiTable == NULL) {
    return EFI_INVALID_PARAMETER;
  }

  Chosen = dt_get ("/chosen");
  if (Chosen == NULL) {
    return EFI_NOT_FOUND;
  }

  //
  // dt_prop, not dt_get_prop: an absent marker is the normal "no TPM"
  // default and must not print a missing-property warning.
  //
  PropLen = 0;
  Prop    = dt_prop (Chosen, NTASI_TPM_ADT_BASE_PROP, &PropLen);
  if ((Prop == NULL) || (PropLen != sizeof (Base))) {
    return EFI_NOT_FOUND;
  }

  CopyMem (&Base, Prop, sizeof (Base));
  if (!AuraTpmBaseValid (Base)) {
    return EFI_INVALID_PARAMETER;
  }

  //
  // Build both objects before installing either, so a builder failure
  // leaves no half-published TPM in the ACPI namespace.
  //
  Status = AmlCodeGenDefinitionBlock (
             "SSDT",
             NTASI_TPM2_ACPI_OEM_ID,
             NTASI_TPM2_ACPI_OEM_TABLE_ID,
             1,
             &Root
             );
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  Status = AmlCodeGenScope ("\\_SB_", Root, &Scope);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  Status = AmlCodeGenDevice ("TPM0", Scope, &Dev);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  Status = AmlCodeGenNameString ("_HID", NTASI_TPM_ACPI_HID, Dev, NULL);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  Status = AmlCodeGenNameInteger ("_UID", 0, Dev, NULL);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  Status = AmlCodeGenNameInteger ("_STA", 0x0F, Dev, NULL);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  Status = AmlCodeGenNameResourceTemplate ("_CRS", Dev, &Crs);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  //
  // IsTypeStatic = TRUE: Glass ntasi_tpm_acpi_build_crs() fixes
  // TypeSpecificFlags at 0x01 (read/write, non-cacheable, memory range,
  // static type -- bit 5 clear), and AmlCodeGenRdQWordMemory() maps
  // IsTypeStatic=TRUE to exactly that byte. The two must agree.
  //
  Status = AmlCodeGenRdQWordMemory (
             TRUE,                      // IsResourceConsumer
             TRUE,                      // IsPosDecode
             TRUE,                      // IsMinFixed
             TRUE,                      // IsMaxFixed
             AmlMemoryNonCacheable,
             TRUE,                      // IsReadWrite
             0,
             Base,
             Base + (UINT64)NTASI_TPM_LOCALITY_SIZE - 1,
             0,
             (UINT64)NTASI_TPM_LOCALITY_SIZE,
             0,
             NULL,
             AmlAddressRangeMemory,
             TRUE,                      // IsTypeStatic
             Crs,
             NULL
             );
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  Status = AmlSerializeDefinitionBlock (Root, &Ssdt);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  AuraTpmBuildTpm2Table (Base, Tpm2Table);

  //
  // Install TPM2 before the SSDT: an MSFT0101 device must never exist
  // without the table behind it. If the SSDT install fails, roll the TPM2
  // table back so neither object is left half-published.
  //
  Tpm2TableHandle = 0;
  Status          = AcpiTable->InstallAcpiTable (
                                AcpiTable,
                                Tpm2Table,
                                sizeof (Tpm2Table),
                                &Tpm2TableHandle
                                );
  if (!EFI_ERROR (Status)) {
    Status = AcpiTable->InstallAcpiTable (
                                AcpiTable,
                                Ssdt,
                                Ssdt->Length,
                                &TableHandle
                                );
    if (EFI_ERROR (Status)) {
      AcpiTable->UninstallAcpiTable (AcpiTable, Tpm2TableHandle);
    }
  }

  if (!EFI_ERROR (Status)) {
    DEBUG ((
      DEBUG_INIT | DEBUG_INFO,
      "Aura TPM ACPI: TPM2 table and \\_SB.TPM0 (%a, base=0x%lx, "
      "control area=0x%lx) published\n",
      NTASI_TPM_ACPI_HID,
      Base,
      Base + (UINT64)NTASI_TPM_CTRL_AREA_OFFSET
      ));
  }

Done:
  if (Ssdt != NULL) {
    FreePool (Ssdt);
  }

  if (Root != NULL) {
    AmlDeleteTree (Root);
  }

  return Status;
}
