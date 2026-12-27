/* SPDX-License-Identifier: MIT */
/*
 * Authoritative shared GPU and Display ACPI selection, classification, and
 * live-ADT admission policy across AcpiDisplayGpuPublisher, AuraG17GpuDevice,
 * AuraJ813DisplayDevice, AuraJ813UnifiedDisplay, AuraGenericGpuDevice, and
 * AcpiPlatform.
 *
 * Header-only so the exact same fail-closed policy compiles verbatim into
 * AcpiPlatformDxe (EDK2 AArch64) and every host E2E harness without adding
 * link dependencies to minimal standalone shims.
 */
#ifndef AURA_GPU_DISPLAY_POLICY_H_
#define AURA_GPU_DISPLAY_POLICY_H_

#include "AuraAcpiPatchHelpers.h"

/* Canonical OEM table IDs for static GPU and display SSDTs admitted in the
 * AcpiPlatform device-table loop. Keeping all seven IDs here guarantees that
 * AcpiPlatform's fail-closed StaticGpuTableSeen guard and the per-table
 * admission modules can never drift out of sync. */
#define AURA_GPU_OEM_ID_J813_LEGACY   "AURA817G"
#define AURA_GPU_OEM_ID_J813_UNIFIED  "AURA817F"
#define AURA_GPU_OEM_ID_J813_POOL     "AURA817P"
#define AURA_DISP_OEM_ID_J813_LEGACY  "AURA818D"
#define AURA_GPU_OEM_ID_J313_UNIFIED  "AURA810F"
#define AURA_GPU_OEM_ID_G15_UNIFIED   "AURA603F"
#define AURA_GPU_OEM_ID_J804_UNIFIED  "AURA815F"

typedef enum {
  AuraGpuDisplayTableNone = 0,
  AuraGpuDisplayTableJ813LegacyGpu,
  AuraGpuDisplayTableJ813UnifiedGpu,
  AuraGpuDisplayTableJ813UnifiedGpuPool,
  AuraGpuDisplayTableJ813LegacyDisplay,
  AuraGpuDisplayTableBoardUnifiedGpu
} AURA_GPU_DISPLAY_TABLE_KIND;

/* Fail-closed ACPI header bounds check shared by every static GPU/display
 * SSDT admission helper. */
AURA_ACPI_HELPER_FN BOOLEAN
AuraAcpiTableHeaderValid (
  IN CONST EFI_ACPI_DESCRIPTION_HEADER  *Table,
  IN       UINTN                        Size
  )
{
  return (BOOLEAN)((Table != NULL) &&
                   (Size >= sizeof (*Table)) &&
                   (Table->Length >= sizeof (*Table)) &&
                   (Table->Length <= Size));
}

/* Classify a static GPU or display SSDT by signature and 8-byte OEM Table ID. */
AURA_ACPI_HELPER_FN AURA_GPU_DISPLAY_TABLE_KIND
AuraClassifyStaticGpuDisplayTable (
  IN CONST EFI_ACPI_DESCRIPTION_HEADER  *Header
  )
{
  if ((Header == NULL) || (Header->Signature != SIGNATURE_32 ('S', 'S', 'D', 'T'))) {
    return AuraGpuDisplayTableNone;
  }

  if (CompareMem (&Header->OemTableId, AURA_GPU_OEM_ID_J813_POOL, 8) == 0) {
    return AuraGpuDisplayTableJ813UnifiedGpuPool;
  }

  if (CompareMem (&Header->OemTableId, AURA_GPU_OEM_ID_J813_UNIFIED, 8) == 0) {
    return AuraGpuDisplayTableJ813UnifiedGpu;
  }

  if (CompareMem (&Header->OemTableId, AURA_GPU_OEM_ID_J813_LEGACY, 8) == 0) {
    return AuraGpuDisplayTableJ813LegacyGpu;
  }

  if (CompareMem (&Header->OemTableId, AURA_DISP_OEM_ID_J813_LEGACY, 8) == 0) {
    return AuraGpuDisplayTableJ813LegacyDisplay;
  }

  if ((CompareMem (&Header->OemTableId, AURA_GPU_OEM_ID_J313_UNIFIED, 8) == 0) ||
      (CompareMem (&Header->OemTableId, AURA_GPU_OEM_ID_G15_UNIFIED, 8) == 0) ||
      (CompareMem (&Header->OemTableId, AURA_GPU_OEM_ID_J804_UNIFIED, 8) == 0))
  {
    return AuraGpuDisplayTableBoardUnifiedGpu;
  }

  return AuraGpuDisplayTableNone;
}

/* TRUE iff Header is one of the static GPU SSDTs (excluding standalone J813
 * legacy display AURA818D). Used by AcpiPlatform's StaticGpuTableSeen and
 * StaticGpuTableInstalled fail-closed tracking. */
AURA_ACPI_HELPER_FN BOOLEAN
AuraIsStaticGpuSsdt (
  IN CONST EFI_ACPI_DESCRIPTION_HEADER  *Header
  )
{
  AURA_GPU_DISPLAY_TABLE_KIND  Kind;

  Kind = AuraClassifyStaticGpuDisplayTable (Header);
  return (BOOLEAN)((Kind == AuraGpuDisplayTableJ813LegacyGpu) ||
                   (Kind == AuraGpuDisplayTableJ813UnifiedGpu) ||
                   (Kind == AuraGpuDisplayTableJ813UnifiedGpuPool) ||
                   (Kind == AuraGpuDisplayTableBoardUnifiedGpu));
}

/* Dynamic GPU/display publishers (legacy NTAS0070/NTAS0023/NTAS0024 and
 * generic AURAAGX0) may run only when the board neither shipped a static GPU
 * SSDT nor already installed one. A board whose static fail-closed gate
 * withheld its GPU SSDT must never silently fall back to another publisher. */
AURA_ACPI_HELPER_FN BOOLEAN
AuraGpuDynamicFallbackAllowed (
  IN BOOLEAN  StaticGpuTableSeen,
  IN BOOLEAN  StaticGpuTableInstalled
  )
{
  return (BOOLEAN)(!StaticGpuTableSeen && !StaticGpuTableInstalled);
}

/* Legacy NTAS GPU/display publishers (NTAS0070, NTAS0023, NTAS0024) are
 * allowed only when unified display mode (/chosen/aura,windows-unified-display-v1
 * == 1) is NOT active. Absent or malformed markers fail closed to legacy mode. */
AURA_ACPI_HELPER_FN BOOLEAN
AuraGpuDisplayLegacyModeAllowed (
  VOID
  )
{
  return (BOOLEAN)(AuraGpuReadUnifiedMarkerState (NULL, NULL) != AuraUnifiedMarkerEnabled);
}

AURA_ACPI_HELPER_FN BOOLEAN
AuraGpuIsT600xChip (
  IN UINT32  ChipId
  )
{
  return (BOOLEAN)((ChipId == 0x6000U) || (ChipId == 0x6001U) || (ChipId == 0x6002U));
}

AURA_ACPI_HELPER_FN BOOLEAN
AuraGpuIsLegacyDisplayChip (
  IN UINT32   ChipId,
  IN BOOLEAN  CombinedWddm
  )
{
  // J475d and J180d use NTAS0024. Keep NTAS0070 limited to the standalone
  // display families. Both paths still validate the live display windows.
  return (BOOLEAN)(AuraGpuIsT600xChip (ChipId) || (ChipId == 0x6020U) ||
                   (ChipId == 0x6021U) || (CombinedWddm && (ChipId == 0x6022U)));
}

/* Resolve the internal DCP ADT node across Apple Silicon generations: most
 * SoCs expose /arm-io/dcp while T6020/T6021 live ADTs expose /arm-io/dcp0. */
AURA_ACPI_HELPER_FN dt_node_t *
AuraDtGetDcpNode (
  VOID
  )
{
  dt_node_t  *DcpNode;

  DcpNode = dt_get ("/arm-io/dcp");
  if (DcpNode == NULL) {
    DcpNode = dt_get ("/arm-io/dcp0");
  }

  return DcpNode;
}

AURA_ACPI_HELPER_FN BOOLEAN
AuraDtNodeHasCompatible (
  IN CONST CHAR8  *NodePath
  )
{
  UINTN  Length;

  if (NodePath == NULL) {
    return FALSE;
  }

  Length = 0U;
  return (BOOLEAN)((dt_get_prop (NodePath, "compatible", &Length) != NULL) && (Length != 0U));
}

/* Strict J813/J815 display ADT presence check requiring non-empty compatible
 * strings on both /arm-io/dcp and /arm-io/disp0. */
AURA_ACPI_HELPER_FN BOOLEAN
AuraDtHasDisplayPairWithCompatible (
  VOID
  )
{
  return (BOOLEAN)(AuraDtNodeHasCompatible ("/arm-io/dcp") &&
                   AuraDtNodeHasCompatible ("/arm-io/disp0"));
}

/*
 * Authoritative ASC v4/v6 mailbox recv-not-empty IRQ extractor shared by
 * AcpiDisplayGpuPublisher and AuraGenericGpuDevice.
 *
 * Apple ASC mailbox nodes list their four interrupt lines as
 * [send-not-empty, send-empty, recv-not-empty, recv-empty] (optionally
 * followed by a secondary/exclave quartet on T6041/T6050 dcp). Select
 * index 2 (recv-not-empty) for 4+ u32 mailbox lists, or index 0 only for
 * single-IRQ post-office/legacy nodes. Non-standard counts (2- or 3-IRQ
 * nodes), zero, and unaliased lines >= 1020 (above Windows' GSIV arbiter
 * ceiling) are rejected so callers fall back to polling or a board default.
 */
AURA_ACPI_HELPER_FN BOOLEAN
AuraDtReadValidAscRecvIrq (
  IN  dt_node_t  *Node,
  OUT UINT32     *IrqOut
  )
{
  CONST UINT8  *Raw;
  UINTN        Length;
  UINTN        Index;
  UINT32       Irq;

  if ((Node == NULL) || (IrqOut == NULL)) {
    return FALSE;
  }

  Length = 0U;
  Raw    = (CONST UINT8 *)dt_prop (Node, "interrupts", &Length);
  if ((Raw == NULL) || ((Length % sizeof (UINT32)) != 0U)) {
    return FALSE;
  }

  if (Length >= 4U * sizeof (UINT32)) {
    Index = 2U; /* recv-not-empty */
  } else if (Length == sizeof (UINT32)) {
    Index = 0U; /* single-IRQ post-office / legacy node */
  } else {
    return FALSE;
  }

  Irq = 0U;
  CopyMem (&Irq, Raw + Index * sizeof (UINT32), sizeof (Irq));
  if ((Irq == 0U) || (Irq >= 1020U)) {
    return FALSE;
  }

  *IrqOut = Irq;
  return TRUE;
}

/* Bounded "<Prefix><Suffix>" formatter without PrintLib dependency so minimal
 * standalone host shims stay link-clean. */
AURA_ACPI_HELPER_FN BOOLEAN
AuraGpuFormatRegionPropName (
  OUT CHAR8        *Buffer,
  IN  UINTN        BufferSize,
  IN  CONST CHAR8  *Prefix,
  IN  CONST CHAR8  *Suffix
  )
{
  UINTN  Pos;
  UINTN  Index;

  if ((Buffer == NULL) || (BufferSize == 0U) || (Prefix == NULL) || (Suffix == NULL)) {
    return FALSE;
  }

  Pos = 0U;
  for (Index = 0U; Prefix[Index] != '\0'; Index++) {
    if (Pos + 1U >= BufferSize) {
      Buffer[0] = '\0';
      return FALSE;
    }

    Buffer[Pos++] = Prefix[Index];
  }

  for (Index = 0U; Suffix[Index] != '\0'; Index++) {
    if (Pos + 1U >= BufferSize) {
      Buffer[0] = '\0';
      return FALSE;
    }

    Buffer[Pos++] = Suffix[Index];
  }

  Buffer[Pos] = '\0';
  return TRUE;
}

/* Read an iBoot GPU DRAM carveout "<Prefix>-base"/"<Prefix>-size" pair from
 * /arm-io/sgx via dt_get_prop. */
AURA_ACPI_HELPER_FN BOOLEAN
AuraGpuReadSgxRegion (
  IN  CONST CHAR8  *Prefix,
  OUT UINT64       *BaseOut,
  OUT UINT64       *SizeOut,
  OUT CONST CHAR8  **MissingSuffixOut
  )
{
  CHAR8  PropName[48];

  if ((Prefix == NULL) || (BaseOut == NULL) || (SizeOut == NULL)) {
    return FALSE;
  }

  if (MissingSuffixOut != NULL) {
    *MissingSuffixOut = NULL;
  }

  if (!AuraGpuFormatRegionPropName (PropName, sizeof (PropName), Prefix, "-base") ||
      !AuraDtReadU64 ("/arm-io/sgx", PropName, BaseOut))
  {
    if (MissingSuffixOut != NULL) {
      *MissingSuffixOut = "-base";
    }

    return FALSE;
  }

  if (!AuraGpuFormatRegionPropName (PropName, sizeof (PropName), Prefix, "-size") ||
      !AuraDtReadU64 ("/arm-io/sgx", PropName, SizeOut))
  {
    if (MissingSuffixOut != NULL) {
      *MissingSuffixOut = "-size";
    }

    return FALSE;
  }

  return TRUE;
}

/* Silent node-scoped "<Prefix>-base"/"<Prefix>-size" reader (uses dt_prop +
 * CopyMem, avoiding unaligned dereferences and missing-prop warnings for
 * optional properties such as hw-data-a/b/gpu-globals). */
AURA_ACPI_HELPER_FN BOOLEAN
AuraGpuReadSgxNodeRegion (
  IN  dt_node_t    *SgxNode,
  IN  CONST CHAR8  *Prefix,
  OUT UINT64       *BaseOut,
  OUT UINT64       *SizeOut,
  OUT CONST CHAR8  **MissingSuffixOut
  )
{
  CHAR8  PropName[48];

  if ((SgxNode == NULL) || (Prefix == NULL) || (BaseOut == NULL) || (SizeOut == NULL)) {
    return FALSE;
  }

  if (MissingSuffixOut != NULL) {
    *MissingSuffixOut = NULL;
  }

  if (!AuraGpuFormatRegionPropName (PropName, sizeof (PropName), Prefix, "-base") ||
      !AuraDtNodeReadU64 (SgxNode, PropName, BaseOut))
  {
    if (MissingSuffixOut != NULL) {
      *MissingSuffixOut = "-base";
    }

    return FALSE;
  }

  if (!AuraGpuFormatRegionPropName (PropName, sizeof (PropName), Prefix, "-size") ||
      !AuraDtNodeReadU64 (SgxNode, PropName, SizeOut))
  {
    if (MissingSuffixOut != NULL) {
      *MissingSuffixOut = "-size";
    }

    return FALSE;
  }

  return TRUE;
}

#endif /* AURA_GPU_DISPLAY_POLICY_H_ */
