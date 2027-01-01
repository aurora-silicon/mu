/** @file
  Unified dynamic ACPI SSDT publisher for Apple Silicon (M1-M6) external
  DisplayPort controller (\_SB.DPE0, ACPI\AURA8181 -> AppleDisplayExt.sys)
  and DisplayPort/HDMI Audio engines (admac-dispext0..3 + dart-dispext0..3-isoc
  + ced-ssw -> \_SB.DPAU, ACPI\AURA8183 -> AppleDpAudio.sys).

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#ifndef AURA_DCPEXT_ACPI_PUBLISHER_H_
#define AURA_DCPEXT_ACPI_PUBLISHER_H_

#include <Protocol/AcpiTable.h>
#include <Uefi.h>

#define AURA_DPAU_MAX_PORTS         4U
#define AURA_DPAU_HANDOFF_MAGIC     0x55415044U /* 'DPAU' */
#define AURA_DPAU_HANDOFF_VERSION   1U
#define AURA_DPAU_HANDOFF_SIZE      (64U * 1024U)
#define AURA_DPAU_MAX_SECTIONS      16U
#define AURA_DPAU_MAX_TUNABLES      128U

#define AURA_DPAU_SEC_CED_TUNABLES  1U
#define AURA_DPAU_SEC_SSW_TUNABLES  2U
#define AURA_DPAU_SEC_PMGR_PA       3U

#pragma pack(push, 1)
typedef struct _AURA_DPAU_HANDOFF_HEADER {
  UINT32  Magic;
  UINT32  Version;
  UINT32  PortMask;
  UINT32  SectionCount;
  UINT32  TotalBytes;
  UINT32  Reserved;
} AURA_DPAU_HANDOFF_HEADER;

typedef struct _AURA_DPAU_SECTION {
  UINT32  Type;
  UINT16  Port;
  UINT16  Reserved;
  UINT32  Offset;
  UINT32  Length;
} AURA_DPAU_SECTION;

typedef struct _AURA_DPAU_TUNABLE_ENTRY {
  UINT32  Offset;
  UINT32  Mask;
  UINT32  Value;
} AURA_DPAU_TUNABLE_ENTRY;
#pragma pack(pop)

EFI_STATUS
AuraInstallDcpExtTables (
  IN EFI_ACPI_TABLE_PROTOCOL  *AcpiTable
  );

#endif /* AURA_DCPEXT_ACPI_PUBLISHER_H_ */
