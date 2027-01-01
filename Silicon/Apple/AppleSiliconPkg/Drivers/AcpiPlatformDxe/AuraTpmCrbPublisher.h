/* SPDX-License-Identifier: MIT */
#ifndef AURA_TPM_CRB_PUBLISHER_H_
#define AURA_TPM_CRB_PUBLISHER_H_

#include <PiDxe.h>
#include <Protocol/AcpiTable.h>

EFI_STATUS
AuraInstallTpmTables (
  IN EFI_ACPI_TABLE_PROTOCOL  *AcpiTable
  );

#endif /* AURA_TPM_CRB_PUBLISHER_H_ */
