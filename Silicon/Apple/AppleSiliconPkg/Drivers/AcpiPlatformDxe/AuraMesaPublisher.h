/* SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT */
#ifndef AURA_MESA_PUBLISHER_H_
#define AURA_MESA_PUBLISHER_H_

#include <PiDxe.h>
#include <Protocol/AcpiTable.h>

EFI_STATUS
EFIAPI
AuraInstallMesaTable (
  IN EFI_ACPI_TABLE_PROTOCOL  *AcpiTable
  );

#endif /* AURA_MESA_PUBLISHER_H_ */
