/** @file
  Shared Apple Silicon ACPI PCI Express MCFG Table.

  Board packages include this header from their AcpiTables/MCFG.aslc,
  optionally overriding APPLE_MCFG_ECAM_BASE, APPLE_MCFG_BUS_MIN, and
  APPLE_MCFG_BUS_MAX before inclusion.

  Copyright (c) 2026 Aurora Silicon.
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#ifndef APPLE_MCFG_TABLE_H_
#define APPLE_MCFG_TABLE_H_

#include <Library/AcpiLib.h>
#include <Library/PcdLib.h>
#include <IndustryStandard/Acpi65.h>
#include <IndustryStandard/MemoryMappedConfigurationSpaceAccessTable.h>
#include <Acpi/AcpiHeader.h>

#ifndef APPLE_MCFG_ECAM_BASE
#define APPLE_MCFG_ECAM_BASE  FixedPcdGet64 (PcdPciExpressBaseAddress)
#endif

#ifndef APPLE_MCFG_BUS_MIN
#define APPLE_MCFG_BUS_MIN    FixedPcdGet32 (PcdPciBusMin)
#endif

#ifndef APPLE_MCFG_BUS_MAX
#define APPLE_MCFG_BUS_MAX    FixedPcdGet32 (PcdPciBusMax)
#endif

#pragma pack (1)

typedef struct {
  EFI_ACPI_MEMORY_MAPPED_CONFIGURATION_BASE_ADDRESS_TABLE_HEADER                        Header;
  EFI_ACPI_MEMORY_MAPPED_ENHANCED_CONFIGURATION_SPACE_BASE_ADDRESS_ALLOCATION_STRUCTURE Allocation;
} NTASI_MCFG_TABLE;

#pragma pack ()

STATIC NTASI_MCFG_TABLE  Mcfg = {
  {
    __ACPI_HEADER (
      EFI_ACPI_6_5_PCI_EXPRESS_MEMORY_MAPPED_CONFIGURATION_SPACE_BASE_ADDRESS_DESCRIPTION_TABLE_SIGNATURE,
      NTASI_MCFG_TABLE,
      EFI_ACPI_MEMORY_MAPPED_CONFIGURATION_SPACE_ACCESS_TABLE_REVISION
      ),
    0
  },
  {
    APPLE_MCFG_ECAM_BASE,  // BaseAddress
    0,                     // PciSegmentGroupNumber
    APPLE_MCFG_BUS_MIN,    // StartBusNumber
    APPLE_MCFG_BUS_MAX,    // EndBusNumber
    0                      // Reserved
  }
};

VOID *CONST  ReferenceAcpiTable = &Mcfg;

#endif /* APPLE_MCFG_TABLE_H_ */
