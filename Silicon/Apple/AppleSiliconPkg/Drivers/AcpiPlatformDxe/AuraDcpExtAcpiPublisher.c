/* SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT */
/*
 * Dynamic ACPI SSDT publisher for external DisplayPort/HDMI audio
 * (\_SB.DPAU, _HID "AURA8183") on Apple Silicon SoCs with evolved
 * display ADMAC (/arm-io/admac-dispext0..3).
 *
 * Discovers each port's ADMAC, isoc-DART, CED/SSW MMIO windows, CED/SSW
 * tunables, ADMAC IRQ (mapped through the SoC's AIC alias table), and PMGR
 * power-state register from the live Apple Device Tree.
 *
 * Packs CED/SSW tunables and each port's PMGR PS register PA into a 64 KiB
 * EfiReservedMemoryType 'DPAU' handoff page so \_SB.DPAU claims only its
 * disjoint ADMAC/DART/CED/SSW windows in _CRS (zero PMGR arbiter overlap with
 * AURAUSB4 on T6050). Non-fatal when no admac-dispext nodes exist.
 */
#include <PiDxe.h>
#include <IndustryStandard/Acpi.h>
#include <Drivers/AppleAnsPmgrDomain.h>
#include <Library/AmlLib/AmlLib.h>
#include <Library/AppleDTLib.h>
#include <Library/BaseLib.h>
#include <Library/BaseMemoryLib.h>
#include <Library/CacheMaintenanceLib.h>
#include <Library/DebugLib.h>
#include <Library/MemoryAllocationLib.h>
#include <Library/PcdLib.h>
#include <Library/PrintLib.h>
#include <Library/UefiBootServicesTableLib.h>

#include "AuraDcpExtAcpiPublisher.h"

#define AURA_DPAU_MAX_PORTS         4U
#define AURA_DPAU_HANDOFF_MAGIC     0x55415044U /* 'DPAU' */
#define AURA_DPAU_HANDOFF_VERSION   1U
#define AURA_DPAU_HANDOFF_SIZE      (64U * 1024U)
#define AURA_DPAU_MAX_SECTIONS      16U
#define AURA_DPAU_MAX_TUNABLES      128U

#define AURA_DPAU_SEC_CED_TUNABLES  1U
#define AURA_DPAU_SEC_SSW_TUNABLES  2U
#define AURA_DPAU_SEC_PMGR_PA       3U

#define AURA_DPAU_PHYS_LIMIT        (1ULL << 42)
#define AURA_DPAU_ADT_TUNABLE_SIZE  24U

#pragma pack(push, 1)
typedef struct {
  UINT32  Magic;
  UINT32  Version;
  UINT32  PortMask;
  UINT32  SectionCount;
  UINT32  TotalBytes;
  UINT32  Reserved;
} AURA_DPAU_HANDOFF_HEADER;

typedef struct {
  UINT32  Type;
  UINT16  Port;
  UINT16  Reserved;
  UINT32  Offset;
  UINT32  Length;
} AURA_DPAU_SECTION;

typedef struct {
  UINT32  Offset;
  UINT32  Mask;
  UINT32  Value;
} AURA_DPAU_TUNABLE_ENTRY;
#pragma pack(pop)

typedef struct {
  BOOLEAN   Present;
  UINT64    AdmacBase;
  UINT64    AdmacSize;
  UINT64    DartBase;
  UINT64    DartSize;
  UINT64    CedBase;
  UINT64    CedSize;
  UINT64    SswBase;
  UINT64    SswSize;
  UINT64    PmgrPa;
  UINT32    Gsiv;
  UINT32    CedCount;
  UINT32    SswCount;
  AURA_DPAU_TUNABLE_ENTRY  Ced[AURA_DPAU_MAX_TUNABLES];
  AURA_DPAU_TUNABLE_ENTRY  Ssw[AURA_DPAU_MAX_TUNABLES];
} AURA_DPAU_PORT_DESC;

STATIC
UINT16
RdLe16 (
  IN CONST UINT8  *P
  )
{
  return (UINT16)((UINT16)P[0] | ((UINT16)P[1] << 8));
}

STATIC
UINT32
RdLe32 (
  IN CONST UINT8  *P
  )
{
  return (UINT32)P[0]
         | ((UINT32)P[1] << 8)
         | ((UINT32)P[2] << 16)
         | ((UINT32)P[3] << 24);
}

STATIC
UINT64
RdLe64 (
  IN CONST UINT8  *P
  )
{
  return (UINT64)RdLe32 (P) | ((UINT64)RdLe32 (P + 4) << 32);
}

STATIC
UINT32
ReadAdtChipId (
  VOID
  )
{
  dt_node_t    *Chosen;
  CONST UINT8  *Prop;
  UINTN        Len = 0;

  Chosen = dt_get ("/chosen");
  if (Chosen != NULL) {
    Prop = (CONST UINT8 *)dt_prop (Chosen, "chip-id", &Len);
    if ((Prop != NULL) && (Len >= sizeof (UINT32))) {
      return RdLe32 (Prop);
    }
  }

  return FixedPcdGet32 (PcdAppleSocIdentifier);
}

STATIC
BOOLEAN
TranslateAdmacIrq (
  IN  UINT32  ChipId,
  IN  UINT32  PhysIrq,
  OUT UINT32  *GsivOut
  )
{
  if (PhysIrq == 0U) {
    return FALSE;
  }

  if (PhysIrq < 1020U) {
    *GsivOut = PhysIrq;
    return TRUE;
  }

  if ((ChipId == 0x6050U) || (ChipId == 0x6051U)) {
    switch (PhysIrq) {
      case 1092U: *GsivOut = 1015U; return TRUE;
      case 1164U: *GsivOut = 1016U; return TRUE;
      case 1236U: *GsivOut = 1017U; return TRUE;
      case 1308U: *GsivOut = 1018U; return TRUE;
      default:    return FALSE;
    }
  }

  return FALSE;
}

STATIC
BOOLEAN
ResolvePmgrPsByGateId (
  IN  UINT16  GateId,
  OUT UINT64  *PsAddrOut
  )
{
  dt_node_t    *PmgrNode;
  CONST UINT8  *Devs;
  UINTN        DevsLen = 0;
  CONST UINT8  *Groups;
  UINTN        GroupsLen = 0;
  BOOLEAN      UseGroups = FALSE;
  UINTN        Off;

  *PsAddrOut = 0ULL;
  PmgrNode   = dt_get ("/arm-io/pmgr");
  if (PmgrNode == NULL) {
    return FALSE;
  }

  Devs = (CONST UINT8 *)dt_node_prop (PmgrNode, "devices", &DevsLen);
  if ((Devs == NULL) || (DevsLen < 48U)) {
    PmgrNode = dt_get ("/arm-io/pmgr-child");
    if (PmgrNode == NULL) {
      return FALSE;
    }

    Devs = (CONST UINT8 *)dt_node_prop (PmgrNode, "devices", &DevsLen);
    if ((Devs == NULL) || (DevsLen < 48U)) {
      return FALSE;
    }
  }

  Groups = (CONST UINT8 *)dt_node_prop (PmgrNode, "ps-groups", &GroupsLen);
  if ((Groups != NULL) && (GroupsLen >= 12U)) {
    UseGroups = TRUE;
  } else {
    Groups = (CONST UINT8 *)dt_node_prop (PmgrNode, "ps-regs", &GroupsLen);
    if ((Groups == NULL) || (GroupsLen < 12U)) {
      return FALSE;
    }
  }

  for (Off = 0; Off + 48U <= DevsLen; Off += 48U) {
    CONST UINT8  *Ent       = Devs + Off;
    UINT16       Id2        = RdLe16 (Ent + 26U);
    UINT32       GrpIdx;
    UINT32       RegOff;
    UINT32       BaseRegIdx;
    UINT32       BaseRegOff = 0U;
    UINT64       PmgrBase   = 0ULL;

    if (Id2 != GateId) {
      continue;
    }

    if (UseGroups) {
      UINT32  Go = RdLe32 (Ent + 16U);
      RegOff = Go & 0x00FFFFFFU;
      GrpIdx = (Go >> 24) & 0xFFU;
    } else {
      RegOff = ((UINT32)Ent[10]) << 3;
      GrpIdx = Ent[11];
    }

    if (((UINTN)GrpIdx + 1U) * 12U > GroupsLen) {
      return FALSE;
    }

    BaseRegIdx = RdLe32 (Groups + (UINTN)GrpIdx * 12U);
    if (dt_node_reg (PmgrNode, BaseRegIdx, &PmgrBase, NULL) != 0) {
      return FALSE;
    }

    if (!UseGroups) {
      BaseRegOff = RdLe32 (Groups + (UINTN)GrpIdx * 12U + 4U);
    }

    *PsAddrOut = PmgrBase + (UINT64)BaseRegOff + (UINT64)RegOff;
    return (*PsAddrOut != 0ULL);
  }

  return FALSE;
}

STATIC
UINT32
ParseAdtTunables (
  IN  dt_node_t                *Node,
  IN  CONST CHAR8              *PropName,
  OUT AURA_DPAU_TUNABLE_ENTRY  *Out,
  IN  UINT32                   MaxEntries
  )
{
  CONST UINT8  *Raw;
  UINTN        Len = 0;
  UINT32       Count = 0;
  UINTN        Off;

  if ((Node == NULL) || (PropName == NULL) || (Out == NULL) || (MaxEntries == 0U)) {
    return 0U;
  }

  Raw = (CONST UINT8 *)dt_prop (Node, PropName, &Len);
  if ((Raw == NULL) || (Len < AURA_DPAU_ADT_TUNABLE_SIZE)) {
    return 0U;
  }

  for (Off = 0; Off + AURA_DPAU_ADT_TUNABLE_SIZE <= Len && Count < MaxEntries;
       Off += AURA_DPAU_ADT_TUNABLE_SIZE)
  {
    UINT32  RegOff = RdLe32 (Raw + Off + 0U);
    UINT32  Size   = RdLe32 (Raw + Off + 4U);
    UINT64  Mask   = RdLe64 (Raw + Off + 8U);
    UINT64  Val    = RdLe64 (Raw + Off + 16U);

    if (Size != sizeof (UINT32)) {
      continue;
    }

    Out[Count].Offset = RegOff;
    Out[Count].Mask   = (UINT32)Mask;
    Out[Count].Value  = (UINT32)Val;
    Count++;
  }

  return Count;
}

STATIC
EFI_STATUS
AddDpauMmio (
  IN AML_OBJECT_NODE_HANDLE  CrsNode,
  IN UINT64                  Base,
  IN UINT64                  Length,
  IN BOOLEAN                 ReadWrite,
  IN BOOLEAN                 Cacheable
  )
{
  return AmlCodeGenRdQWordMemory (
           TRUE,
           TRUE,
           TRUE,
           TRUE,
           Cacheable ? AmlMemoryCacheable : AmlMemoryNonCacheable,
           ReadWrite,
           0,
           Base,
           Base + Length - 1ULL,
           0,
           Length,
           0,
           NULL,
           AmlAddressRangeMemory,
           TRUE,
           CrsNode,
           NULL
           );
}

STATIC
EFI_STATUS
AddDpauIrq (
  IN AML_OBJECT_NODE_HANDLE  CrsNode,
  IN UINT32                  Gsiv
  )
{
  UINT32  Vec = Gsiv;

  return AmlCodeGenRdInterrupt (TRUE, FALSE, FALSE, FALSE, &Vec, 1, CrsNode, NULL);
}

STATIC
BOOLEAN
AppendHandoffSection (
  IN OUT UINT8            *Buf,
  IN OUT AURA_DPAU_SECTION *Secs,
  IN OUT UINT32           *SecCount,
  IN OUT UINT32           *Cursor,
  IN     UINT32           Type,
  IN     UINT16           Port,
  IN     CONST VOID       *Data,
  IN     UINT32           DataLen
  )
{
  UINT32  AlignedOff;

  if ((*SecCount >= AURA_DPAU_MAX_SECTIONS) || (Data == NULL) || (DataLen == 0U)) {
    return FALSE;
  }

  AlignedOff = (*Cursor + 7U) & ~7U;
  if ((AlignedOff > AURA_DPAU_HANDOFF_SIZE) ||
      (DataLen > AURA_DPAU_HANDOFF_SIZE - AlignedOff))
  {
    return FALSE;
  }

  CopyMem (Buf + AlignedOff, Data, DataLen);
  Secs[*SecCount].Type     = Type;
  Secs[*SecCount].Port     = Port;
  Secs[*SecCount].Reserved = 0U;
  Secs[*SecCount].Offset   = AlignedOff;
  Secs[*SecCount].Length   = DataLen;
  (*SecCount)++;
  *Cursor = AlignedOff + DataLen;
  return TRUE;
}

EFI_STATUS
EFIAPI
AuraInstallDcpExtAudioTable (
  IN EFI_ACPI_TABLE_PROTOCOL  *AcpiTable
  )
{
  AURA_DPAU_PORT_DESC          Ports[AURA_DPAU_MAX_PORTS];
  UINT32                       ChipId;
  UINT32                       PortMask = 0U;
  UINT32                       PortCount = 0U;
  UINT32                       p;
  EFI_PHYSICAL_ADDRESS         HandoffPhys = 0ULL;
  UINT8                        *HandoffBuf = NULL;
  AURA_DPAU_HANDOFF_HEADER     Hdr;
  AURA_DPAU_SECTION            Secs[AURA_DPAU_MAX_SECTIONS];
  UINT32                       SecCount = 0U;
  UINT32                       Cursor;
  AML_ROOT_NODE_HANDLE         Root = NULL;
  AML_OBJECT_NODE_HANDLE       Scope = NULL;
  AML_OBJECT_NODE_HANDLE       Dev = NULL;
  AML_OBJECT_NODE_HANDLE       Crs = NULL;
  EFI_ACPI_DESCRIPTION_HEADER  *Table = NULL;
  UINTN                        TableHandle = 0;
  EFI_STATUS                   Status;

  if (AcpiTable == NULL) {
    return EFI_INVALID_PARAMETER;
  }

  ZeroMem (Ports, sizeof (Ports));
  ChipId = ReadAdtChipId ();

  for (p = 0U; p < AURA_DPAU_MAX_PORTS; p++) {
    CHAR8        Path[64];
    dt_node_t    *AdmacNode;
    dt_node_t    *DartNode;
    dt_node_t    *CedSswNode;
    dt_node_t    *DpAudioNode;
    CONST UINT8  *IrqProp;
    UINTN        IrqLen = 0;
    UINT32       PhysIrq;
    UINT32       Gsiv = 0U;

    AsciiSPrint (Path, sizeof (Path), "/arm-io/admac-dispext%u", p);
    AdmacNode = dt_get (Path);
    if (AdmacNode == NULL) {
      continue;
    }

    if ((dt_node_reg (AdmacNode, 0, &Ports[p].AdmacBase, &Ports[p].AdmacSize) != 0) ||
        (Ports[p].AdmacBase == 0ULL) || (Ports[p].AdmacSize == 0ULL))
    {
      continue;
    }

    IrqProp = (CONST UINT8 *)dt_prop (AdmacNode, "interrupts", &IrqLen);
    if ((IrqProp == NULL) || (IrqLen < sizeof (UINT32))) {
      continue;
    }

    PhysIrq = RdLe32 (IrqProp);
    if (!TranslateAdmacIrq (ChipId, PhysIrq, &Gsiv)) {
      DEBUG ((
        DEBUG_WARN,
        "Aura DPAU ACPI: port %u phys IRQ %u has no GSIV alias for chip 0x%x; skipping\n",
        p,
        PhysIrq,
        ChipId
        ));
      continue;
    }

    AsciiSPrint (Path, sizeof (Path), "/arm-io/dart-dispext%u-isoc", p);
    DartNode = dt_get (Path);
    if ((DartNode == NULL) ||
        (dt_node_reg (DartNode, 0, &Ports[p].DartBase, &Ports[p].DartSize) != 0) ||
        (Ports[p].DartBase == 0ULL) || (Ports[p].DartSize == 0ULL))
    {
      continue;
    }

    AsciiSPrint (Path, sizeof (Path), "/arm-io/admac-dispext%u-ced-ssw", p);
    CedSswNode = dt_get (Path);
    if ((CedSswNode == NULL) ||
        (dt_node_reg (CedSswNode, 0, &Ports[p].CedBase, &Ports[p].CedSize) != 0) ||
        (dt_node_reg (CedSswNode, 1, &Ports[p].SswBase, &Ports[p].SswSize) != 0) ||
        (Ports[p].CedBase == 0ULL) || (Ports[p].CedSize == 0ULL) ||
        (Ports[p].SswBase == 0ULL) || (Ports[p].SswSize == 0ULL))
    {
      continue;
    }

    Ports[p].CedCount = ParseAdtTunables (
                          CedSswNode,
                          "ced-tunables",
                          Ports[p].Ced,
                          AURA_DPAU_MAX_TUNABLES
                          );
    Ports[p].SswCount = ParseAdtTunables (
                          CedSswNode,
                          "ssw-tunables",
                          Ports[p].Ssw,
                          AURA_DPAU_MAX_TUNABLES
                          );

    /* Resolve PMGR PS register from /arm-io/dp-audio{p+1} power-gates[0],
     * falling back to named DISPEXT{p}_ADMA domain lookup. */
    AsciiSPrint (Path, sizeof (Path), "/arm-io/dp-audio%u", p + 1U);
    DpAudioNode = dt_get (Path);
    if (DpAudioNode != NULL) {
      UINTN        GateLen = 0;
      CONST UINT8  *GateProp = (CONST UINT8 *)dt_prop (DpAudioNode, "power-gates", &GateLen);
      if ((GateProp != NULL) && (GateLen >= sizeof (UINT32))) {
        (VOID)ResolvePmgrPsByGateId ((UINT16)RdLe32 (GateProp), &Ports[p].PmgrPa);
      }
    }

    if (Ports[p].PmgrPa == 0ULL) {
      CHAR8  DomName[32];
      AsciiSPrint (DomName, sizeof (DomName), "DISPEXT%u_ADMA", p);
      (VOID)AppleAnsPmgrResolveDomainEx ("Aura DPAU ACPI", DomName, TRUE, &Ports[p].PmgrPa);
    }

    if (Ports[p].PmgrPa == 0ULL) {
      DEBUG ((DEBUG_WARN, "Aura DPAU ACPI: port %u PMGR domain not resolved; skipping\n", p));
      continue;
    }

    Ports[p].Gsiv    = Gsiv;
    Ports[p].Present = TRUE;
    PortMask        |= (1U << p);
    PortCount++;
  }

  if (PortCount == 0U) {
    return EFI_NOT_FOUND;
  }

  /* Allocate 64 KiB EfiReservedMemoryType 'DPAU' handoff page (< 42-bit PA). */
  HandoffPhys = AURA_DPAU_PHYS_LIMIT - 1ULL;
  Status = gBS->AllocatePages (
                  AllocateMaxAddress,
                  EfiReservedMemoryType,
                  EFI_SIZE_TO_PAGES (AURA_DPAU_HANDOFF_SIZE),
                  &HandoffPhys
                  );
  if (EFI_ERROR (Status)) {
    DEBUG ((DEBUG_ERROR, "Aura DPAU ACPI: failed to allocate 64 KiB handoff page: %r\n", Status));
    return Status;
  }

  HandoffBuf = (UINT8 *)(UINTN)HandoffPhys;
  ZeroMem (HandoffBuf, AURA_DPAU_HANDOFF_SIZE);
  ZeroMem (Secs, sizeof (Secs));

  Cursor = (UINT32)(sizeof (AURA_DPAU_HANDOFF_HEADER) +
                    AURA_DPAU_MAX_SECTIONS * sizeof (AURA_DPAU_SECTION));

  for (p = 0U; p < AURA_DPAU_MAX_PORTS; p++) {
    if (!Ports[p].Present) {
      continue;
    }

    if (Ports[p].CedCount > 0U) {
      (VOID)AppendHandoffSection (
              HandoffBuf,
              Secs,
              &SecCount,
              &Cursor,
              AURA_DPAU_SEC_CED_TUNABLES,
              (UINT16)p,
              Ports[p].Ced,
              Ports[p].CedCount * (UINT32)sizeof (AURA_DPAU_TUNABLE_ENTRY)
              );
    }

    if (Ports[p].SswCount > 0U) {
      (VOID)AppendHandoffSection (
              HandoffBuf,
              Secs,
              &SecCount,
              &Cursor,
              AURA_DPAU_SEC_SSW_TUNABLES,
              (UINT16)p,
              Ports[p].Ssw,
              Ports[p].SswCount * (UINT32)sizeof (AURA_DPAU_TUNABLE_ENTRY)
              );
    }

    (VOID)AppendHandoffSection (
            HandoffBuf,
            Secs,
            &SecCount,
            &Cursor,
            AURA_DPAU_SEC_PMGR_PA,
            (UINT16)p,
            &Ports[p].PmgrPa,
            (UINT32)sizeof (UINT64)
            );
  }

  ZeroMem (&Hdr, sizeof (Hdr));
  Hdr.Magic        = AURA_DPAU_HANDOFF_MAGIC;
  Hdr.Version      = AURA_DPAU_HANDOFF_VERSION;
  Hdr.PortMask     = PortMask;
  Hdr.SectionCount = SecCount;
  Hdr.TotalBytes   = Cursor;
  CopyMem (HandoffBuf, &Hdr, sizeof (Hdr));
  CopyMem (
    HandoffBuf + sizeof (Hdr),
    Secs,
    SecCount * sizeof (AURA_DPAU_SECTION)
    );
  WriteBackInvalidateDataCacheRange (HandoffBuf, AURA_DPAU_HANDOFF_SIZE);

  Status = AmlCodeGenDefinitionBlock ("SSDT", "AURORA", "AURADPAU", 1, &Root);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  Status = AmlCodeGenScope ("\\_SB_", Root, &Scope);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  Status = AmlCodeGenDevice ("DPAU", Scope, &Dev);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  Status = AmlCodeGenNameString ("_HID", "AURA8183", Dev, NULL);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  Status = AmlCodeGenNameInteger ("_UID", 0, Dev, NULL);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  Status = AmlCodeGenNameInteger ("_CCA", 1, Dev, NULL);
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

  for (p = 0U; p < AURA_DPAU_MAX_PORTS; p++) {
    if (!Ports[p].Present) {
      continue;
    }

    Status = AddDpauMmio (Crs, Ports[p].AdmacBase, Ports[p].AdmacSize, TRUE, FALSE);
    if (EFI_ERROR (Status)) {
      goto Done;
    }

    Status = AddDpauMmio (Crs, Ports[p].DartBase, Ports[p].DartSize, TRUE, FALSE);
    if (EFI_ERROR (Status)) {
      goto Done;
    }

    Status = AddDpauMmio (Crs, Ports[p].CedBase, Ports[p].CedSize, TRUE, FALSE);
    if (EFI_ERROR (Status)) {
      goto Done;
    }

    Status = AddDpauMmio (Crs, Ports[p].SswBase, Ports[p].SswSize, TRUE, FALSE);
    if (EFI_ERROR (Status)) {
      goto Done;
    }
  }

  /* 64 KiB RO 'DPAU' handoff page (carries tunables + PMGR PS PAs). */
  Status = AddDpauMmio (Crs, HandoffPhys, AURA_DPAU_HANDOFF_SIZE, FALSE, TRUE);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  for (p = 0U; p < AURA_DPAU_MAX_PORTS; p++) {
    if (!Ports[p].Present) {
      continue;
    }

    Status = AddDpauIrq (Crs, Ports[p].Gsiv);
    if (EFI_ERROR (Status)) {
      goto Done;
    }
  }

  Status = AmlSerializeDefinitionBlock (Root, &Table);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  Status = AcpiTable->InstallAcpiTable (AcpiTable, Table, Table->Length, &TableHandle);
  if (!EFI_ERROR (Status)) {
    DEBUG ((
      DEBUG_INIT | DEBUG_INFO,
      "Aura DPAU ACPI: published \\_SB.DPAU (AURA8183, ports=0x%x, handoff=0x%lx, secs=%u)\n",
      PortMask,
      (UINT64)HandoffPhys,
      SecCount
      ));
  }

Done:
  if (Table != NULL) {
    FreePool (Table);
  }

  if (Root != NULL) {
    AmlDeleteTree (Root);
  }

  return Status;
}
