/** @file
  Unified dynamic ACPI SSDT publisher for Apple Silicon (M1-M6) external
  DisplayPort controller (\_SB.DPE0, ACPI\AURA8181 -> AppleDisplayExt.sys)
  and DisplayPort/HDMI Audio engines (admac-dispext0..3 + dart-dispext0..3-isoc
  + ced-ssw -> \_SB.DPAU, ACPI\AURA8183 -> AppleDpAudio.sys).

  - \_SB.DPE0 (AURA8181): probes both unindexed /arm-io/dcpext (slot 0 on
    M1/M2/M3 single-external-display SoCs) and indexed /arm-io/dcpext0..3
    (up to 4 slots), gated strictly on live DART compatible ("dart,t8110" or
    "dart,t6000"; fail-closed on "dart,gen3"/"dart,t8152" and "dart,t8020").
    Omits _CRS cleanly (no resource conflict with GPU0) and publishes _DSD
    "aura,dcpext-mask".
  - \_SB.DPAU (AURA8183): probes /arm-io/admac-dispext0..3 requiring live
    "dart,t8110" compatible on /arm-io/dart-dispext{p}-isoc (fail-closed on
    M6 dart,gen3 and M1-M4 SIO-only SoCs). Enforces 32 <= GSIV < 1020 directly
    or maps T6050/T6051 aliased ADMAC IRQs (1092/1164/1236/1308 -> 1015..1018).
    Converts 24-byte ADT CED/SSW tunables into 12-byte AppleDpAudio.sys wire
    entries in a 64 KiB reserved handoff page (< 42-bit PA). Emits the standard
    5-slot _CRS (ADMAC, DART, CED, SSW, PMGR) on T8142 and other non-T605x SoCs,
    and emits a PMGR-free 4-slot _CRS (ADMAC, DART, CED, SSW) with per-port
    AURA_DPAU_SEC_PMGR_PA handoff entries on T6050/T6051 (zero arbiter overlap
    with AURAUSB4). Rolls back the handoff page with gBS->FreePages() on error.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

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

#include <Drivers/AppleAnsPmgrDomain.h>

#include "AuraDcpExtAcpiPublisher.h"

#define AURA_DPAU_ADT_TUNABLE_SIZE  24U
#define AURA_DPAU_GSIV_MIN          32U
#define AURA_DPAU_GSIV_MAX          1020U
#define AURA_DPAU_PHYS_LIMIT        (1ULL << 42)

/* One port's audio windows from the ADT: ADMAC, isoc-DART, CED, SSW, and PMGR PS. */
#define DPE_AUDIO_WINDOWS           5U
#define DPE_AUDIO_WINDOWS_NO_PMGR   4U

typedef enum {
  DPE_DART_UNKNOWN = 0,
  DPE_DART_GEN3,
  DPE_DART_T8020,
  DPE_DART_T6000,
  DPE_DART_T8110
} DPE_DART_KIND;

typedef struct _DPE_MMIO_WIN {
  UINT64  Base;
  UINT64  Size;
} DPE_MMIO_WIN;

typedef struct _DPE_AUDIO_PORT {
  DPE_MMIO_WIN             Wins[DPE_AUDIO_WINDOWS];
  UINT32                   Gsiv;
  UINT32                   CedCount;
  UINT32                   SswCount;
  AURA_DPAU_TUNABLE_ENTRY  Ced[AURA_DPAU_MAX_TUNABLES];
  AURA_DPAU_TUNABLE_ENTRY  Ssw[AURA_DPAU_MAX_TUNABLES];
} DPE_AUDIO_PORT;

STATIC CONST EFI_GUID  mDsdPropsGuid = {
  0xDAFFD814, 0x6EBA, 0x4D8C, { 0x8A, 0x91, 0xBC, 0x9B, 0xBF, 0x4A, 0xA3, 0x01 }
};

STATIC
UINT16
RdLe16 (
  IN CONST UINT8  *Bytes
  )
{
  return (UINT16)((UINT16)Bytes[0] | ((UINT16)Bytes[1] << 8));
}

STATIC
UINT32
RdLe32 (
  IN CONST UINT8  *Bytes
  )
{
  return (UINT32)Bytes[0]
         | ((UINT32)Bytes[1] << 8)
         | ((UINT32)Bytes[2] << 16)
         | ((UINT32)Bytes[3] << 24);
}

STATIC
UINT64
RdLe64 (
  IN CONST UINT8  *Bytes
  )
{
  return (UINT64)RdLe32 (Bytes) | ((UINT64)RdLe32 (Bytes + 4) << 32);
}

STATIC
BOOLEAN
CompatListContains (
  IN CONST CHAR8  *List,
  IN UINTN        Length,
  IN CONST CHAR8  *Wanted
  )
{
  UINTN  Size;
  UINTN  At;

  if ((List == NULL) || (Wanted == NULL) || (Length == 0)) {
    return FALSE;
  }

  Size = AsciiStrSize (Wanted);
  if ((Size <= 1) || (Size > Length)) {
    return FALSE;
  }

  for (At = 0; At + Size <= Length; At++) {
    if (((At == 0) || (List[At - 1] == '\0')) &&
        (CompareMem (List + At, Wanted, Size) == 0))
    {
      return TRUE;
    }
  }

  return FALSE;
}

STATIC
DPE_DART_KIND
ClassifyDartNode (
  IN dt_node_t  *DartNode
  )
{
  CONST CHAR8  *Compat;
  UINTN        Len = 0;

  if (DartNode == NULL) {
    return DPE_DART_UNKNOWN;
  }

  Compat = (CONST CHAR8 *)dt_node_prop (DartNode, "compatible", &Len);
  if ((Compat == NULL) || (Len == 0)) {
    return DPE_DART_UNKNOWN;
  }

  /* Match unsupported Gen3 (M6/T8152) and T8020 (M1) first so they fail closed. */
  if (CompatListContains (Compat, Len, "dart,gen3") ||
      CompatListContains (Compat, Len, "dart,t8152"))
  {
    return DPE_DART_GEN3;
  }

  if (CompatListContains (Compat, Len, "dart,t8020")) {
    return DPE_DART_T8020;
  }

  if (CompatListContains (Compat, Len, "dart,t6000")) {
    return DPE_DART_T6000;
  }

  if (CompatListContains (Compat, Len, "dart,t8110")) {
    return DPE_DART_T8110;
  }

  return DPE_DART_UNKNOWN;
}

STATIC
BOOLEAN
IsDcpExtDartSupported (
  IN dt_node_t  *DartNode
  )
{
  DPE_DART_KIND  Kind;

  Kind = ClassifyDartNode (DartNode);
  return (Kind == DPE_DART_T8110) || (Kind == DPE_DART_T6000);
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
    Prop = (CONST UINT8 *)dt_node_prop (Chosen, "chip-id", &Len);
    if ((Prop != NULL) && (Len >= sizeof (UINT32))) {
      return RdLe32 (Prop);
    }
  }

  return FixedPcdGet32 (PcdAppleSocIdentifier);
}

STATIC
BOOLEAN
IsT605xChip (
  IN UINT32  ChipId
  )
{
  return (ChipId == 0x6050U) || (ChipId == 0x6051U);
}

STATIC
BOOLEAN
TranslateDpAudioIrq (
  IN  UINT32  ChipId,
  IN  UINT32  PhysIrq,
  OUT UINT32  *GsivOut
  )
{
  if (GsivOut == NULL) {
    return FALSE;
  }

  *GsivOut = 0U;
  /* Accept directly routable SPIs [32, 1020) on all SoCs. */
  if ((PhysIrq >= AURA_DPAU_GSIV_MIN) && (PhysIrq < AURA_DPAU_GSIV_MAX)) {
    *GsivOut = PhysIrq;
    return TRUE;
  }

  /* T6050/T6051 ADMAC IRQs >= 1020 are aliased by Aura hv_aic_aliases_t6050[]. */
  if (IsT605xChip (ChipId)) {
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
UINT32
ParseDpAudioTunables (
  IN  CONST UINT8              *Raw,
  IN  UINTN                    RawLen,
  IN  UINT64                   WindowSize,
  OUT AURA_DPAU_TUNABLE_ENTRY  *Out,
  IN  UINT32                   MaxEntries
  )
{
  UINT32  Count;
  UINTN   Off;

  if ((Raw == NULL) || (Out == NULL) || (MaxEntries == 0U) ||
      (RawLen < AURA_DPAU_ADT_TUNABLE_SIZE) || (WindowSize < sizeof (UINT32)))
  {
    return 0U;
  }

  Count = 0U;
  for (Off = 0; (Off + AURA_DPAU_ADT_TUNABLE_SIZE <= RawLen) && (Count < MaxEntries);
       Off += AURA_DPAU_ADT_TUNABLE_SIZE)
  {
    UINT32  RegOff;
    UINT32  SizeBytes;
    UINT64  Mask;
    UINT64  Value;

    RegOff    = RdLe32 (Raw + Off + 0U);
    SizeBytes = RdLe32 (Raw + Off + 4U);
    Mask      = RdLe64 (Raw + Off + 8U);
    Value     = RdLe64 (Raw + Off + 16U);

    if ((RegOff == 0U) && (SizeBytes == 0U) && (Mask == 0ULL) && (Value == 0ULL)) {
      break;
    }

    if ((SizeBytes != sizeof (UINT32)) ||
        ((RegOff & 3U) != 0U) ||
        ((UINT64)RegOff > WindowSize - sizeof (UINT32)) ||
        ((Mask >> 32) != 0ULL) ||
        ((Value >> 32) != 0ULL))
    {
      continue;
    }

    Out[Count].Offset = RegOff;
    Out[Count].Mask   = (UINT32)Mask;
    Out[Count].Value  = (UINT32)Value;
    Count++;
  }

  return Count;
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

  if (PsAddrOut == NULL) {
    return FALSE;
  }

  *PsAddrOut = 0ULL;
  PmgrNode   = dt_get ("/arm-io/pmgr");
  Devs       = (PmgrNode != NULL) ? (CONST UINT8 *)dt_node_prop (PmgrNode, "devices", &DevsLen) : NULL;
  if ((PmgrNode == NULL) || (Devs == NULL) || (DevsLen < 48U)) {
    PmgrNode = dt_get ("/arm-io/pmgr-child");
    if (PmgrNode == NULL) {
      return FALSE;
    }

    DevsLen = 0;
    Devs    = (CONST UINT8 *)dt_node_prop (PmgrNode, "devices", &DevsLen);
    if ((Devs == NULL) || (DevsLen < 48U)) {
      return FALSE;
    }
  }

  Groups = (CONST UINT8 *)dt_node_prop (PmgrNode, "ps-groups", &GroupsLen);
  if ((Groups != NULL) && (GroupsLen >= 12U)) {
    UseGroups = TRUE;
  } else {
    GroupsLen = 0;
    Groups    = (CONST UINT8 *)dt_node_prop (PmgrNode, "ps-regs", &GroupsLen);
    if ((Groups == NULL) || (GroupsLen < 12U)) {
      return FALSE;
    }
  }

  /* Match M3-M6 u16id PMGR device table entries (id2 at offset 26); M1/M2
   * u8id SoCs use SIO-DMA audio and do not expose admac-dispext nodes. */
  for (Off = 0; Off + 48U <= DevsLen; Off += 48U) {
    CONST UINT8  *Ent       = Devs + Off;
    UINT16       Id2        = RdLe16 (Ent + 26U);
    UINT32       GrpIdx;
    UINT32       RegOff;
    UINT32       BaseRegIdx;
    UINT32       BaseRegOff = 0U;
    UINT64       PmgrBase   = 0ULL;
    UINT64       PmgrSize   = 0ULL;
    UINT64       TotalOff;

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
    if ((dt_node_reg (PmgrNode, BaseRegIdx, &PmgrBase, &PmgrSize) != 0) ||
        (PmgrBase == 0ULL))
    {
      return FALSE;
    }

    if (!UseGroups) {
      BaseRegOff = RdLe32 (Groups + (UINTN)GrpIdx * 12U + 4U);
    }

    TotalOff = (UINT64)BaseRegOff + (UINT64)RegOff;
    if (((TotalOff & 3ULL) != 0ULL) ||
        (PmgrBase > MAX_UINT64 - TotalOff) ||
        ((PmgrSize != 0ULL) &&
         ((PmgrSize < sizeof (UINT32)) || (TotalOff > PmgrSize - sizeof (UINT32)))))
    {
      return FALSE;
    }

    *PsAddrOut = PmgrBase + TotalOff;
    return TRUE;
  }

  return FALSE;
}

STATIC
BOOLEAN
ResolveDpAudioPmgrPa (
  IN  UINT32     Port,
  IN  dt_node_t  *AdmacNode,
  OUT UINT64     *PmgrPaOut
  )
{
  CHAR8        Name[48];
  dt_node_t    *DpAudioNode;
  CONST UINT8  *GateProp;
  UINTN        GateLen;

  if (PmgrPaOut == NULL) {
    return FALSE;
  }

  *PmgrPaOut = 0ULL;

  AsciiSPrint (Name, sizeof (Name), "DISPEXT%u_ADMA", Port);
  if (!EFI_ERROR (AppleAnsPmgrResolveDomainEx ("Aura DpAudio ACPI", Name, TRUE, PmgrPaOut)) &&
      (*PmgrPaOut != 0ULL) && ((*PmgrPaOut & 3ULL) == 0ULL))
  {
    return TRUE;
  }

  *PmgrPaOut = 0ULL;
  if (AdmacNode != NULL) {
    GateLen  = 0;
    GateProp = (CONST UINT8 *)dt_node_prop (AdmacNode, "power-gates", &GateLen);
    if ((GateProp != NULL) && (GateLen >= sizeof (UINT32)) &&
        ResolvePmgrPsByGateId ((UINT16)RdLe32 (GateProp), PmgrPaOut))
    {
      return TRUE;
    }
  }

  AsciiSPrint (Name, sizeof (Name), "/arm-io/dp-audio%u", Port + 1U);
  DpAudioNode = dt_get (Name);
  if (DpAudioNode != NULL) {
    GateLen  = 0;
    GateProp = (CONST UINT8 *)dt_node_prop (DpAudioNode, "power-gates", &GateLen);
    if ((GateProp != NULL) && (GateLen >= sizeof (UINT32)) &&
        ResolvePmgrPsByGateId ((UINT16)RdLe32 (GateProp), PmgrPaOut))
    {
      return TRUE;
    }
  }

  return FALSE;
}

/* TRUE when the ADT describes the complete T8110-DART ADMAC audio path for this port. */
STATIC
BOOLEAN
ReadDpAudioPort (
  IN  UINT32          ChipId,
  IN  UINT32          Port,
  OUT DPE_AUDIO_PORT  *Audio
  )
{
  CHAR8        Path[48];
  dt_node_t    *Admac;
  dt_node_t    *Isoc;
  dt_node_t    *CedSsw;
  CONST UINT8  *Irq;
  UINTN        IrqLen = 0;
  CONST UINT8  *Prop;
  UINTN        PropLen;
  UINTN        Idx;

  if ((Audio == NULL) || (Port >= AURA_DPAU_MAX_PORTS)) {
    return FALSE;
  }

  ZeroMem (Audio, sizeof (*Audio));

  AsciiSPrint (Path, sizeof (Path), "/arm-io/admac-dispext%u", Port);
  Admac = dt_get (Path);
  AsciiSPrint (Path, sizeof (Path), "/arm-io/dart-dispext%u-isoc", Port);
  Isoc = dt_get (Path);
  AsciiSPrint (Path, sizeof (Path), "/arm-io/admac-dispext%u-ced-ssw", Port);
  CedSsw = dt_get (Path);
  if ((Admac == NULL) || (Isoc == NULL) || (CedSsw == NULL)) {
    return FALSE;
  }

  /* Require live "dart,t8110" compatible on the isoc-DART (fail-closed on Gen3 / SIO). */
  if (ClassifyDartNode (Isoc) != DPE_DART_T8110) {
    return FALSE;
  }

  if ((dt_node_reg (Admac, 0, &Audio->Wins[0].Base, &Audio->Wins[0].Size) != 0) ||
      (dt_node_reg (Isoc, 0, &Audio->Wins[1].Base, &Audio->Wins[1].Size) != 0) ||
      (dt_node_reg (CedSsw, 0, &Audio->Wins[2].Base, &Audio->Wins[2].Size) != 0) ||
      (dt_node_reg (CedSsw, 1, &Audio->Wins[3].Base, &Audio->Wins[3].Size) != 0))
  {
    return FALSE;
  }

  if (!ResolveDpAudioPmgrPa (Port, Admac, &Audio->Wins[4].Base)) {
    return FALSE;
  }
  Audio->Wins[4].Size = sizeof (UINT32);

  Irq = (CONST UINT8 *)dt_node_prop (Admac, "interrupts", &IrqLen);
  if ((Irq == NULL) || (IrqLen < sizeof (UINT32))) {
    return FALSE;
  }

  if (!TranslateDpAudioIrq (ChipId, RdLe32 (Irq), &Audio->Gsiv)) {
    return FALSE;
  }

  for (Idx = 0; Idx < DPE_AUDIO_WINDOWS; Idx++) {
    if ((Audio->Wins[Idx].Base == 0ULL) || (Audio->Wins[Idx].Size == 0ULL) ||
        (Audio->Wins[Idx].Size > MAX_UINT64 - Audio->Wins[Idx].Base))
    {
      return FALSE;
    }
  }

  PropLen = 0;
  Prop    = (CONST UINT8 *)dt_node_prop (CedSsw, "ced-tunables", &PropLen);
  if ((Prop != NULL) && (PropLen >= AURA_DPAU_ADT_TUNABLE_SIZE)) {
    Audio->CedCount = ParseDpAudioTunables (
                        Prop,
                        PropLen,
                        Audio->Wins[2].Size,
                        Audio->Ced,
                        AURA_DPAU_MAX_TUNABLES
                        );
  }

  PropLen = 0;
  Prop    = (CONST UINT8 *)dt_node_prop (CedSsw, "ssw-tunables", &PropLen);
  if ((Prop != NULL) && (PropLen >= AURA_DPAU_ADT_TUNABLE_SIZE)) {
    Audio->SswCount = ParseDpAudioTunables (
                        Prop,
                        PropLen,
                        Audio->Wins[3].Size,
                        Audio->Ssw,
                        AURA_DPAU_MAX_TUNABLES
                        );
  }

  return TRUE;
}

STATIC
EFI_STATUS
AddDpeMmioRes (
  IN AML_OBJECT_NODE_HANDLE  Crs,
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
           Crs,
           NULL
           );
}

STATIC
EFI_STATUS
AddDpeIrqRes (
  IN AML_OBJECT_NODE_HANDLE  Crs,
  IN UINT32                  Gsiv
  )
{
  return AmlCodeGenRdInterrupt (
           TRUE,
           FALSE,
           FALSE,
           FALSE,
           &Gsiv,
           1,
           Crs,
           NULL
           );
}

STATIC
BOOLEAN
AppendDpAudioHandoffSection (
  IN OUT UINT8              *Buf,
  IN OUT AURA_DPAU_SECTION  *Secs,
  IN OUT UINT32             *SecIdx,
  IN OUT UINT32             *Cursor,
  IN     UINT32             Type,
  IN     UINT16             Port,
  IN     CONST VOID         *Data,
  IN     UINT32             DataLen
  )
{
  UINT32  AlignedOff;

  if ((*SecIdx >= AURA_DPAU_MAX_SECTIONS) || (Data == NULL) || (DataLen == 0U)) {
    return FALSE;
  }

  AlignedOff = (*Cursor + 7U) & ~7U;
  if ((AlignedOff > AURA_DPAU_HANDOFF_SIZE) ||
      (DataLen > AURA_DPAU_HANDOFF_SIZE - AlignedOff))
  {
    return FALSE;
  }

  CopyMem (Buf + AlignedOff, Data, DataLen);
  Secs[*SecIdx].Type     = Type;
  Secs[*SecIdx].Port     = Port;
  Secs[*SecIdx].Reserved = 0U;
  Secs[*SecIdx].Offset   = AlignedOff;
  Secs[*SecIdx].Length   = DataLen;
  (*SecIdx)++;
  *Cursor = AlignedOff + DataLen;
  return TRUE;
}

STATIC
UINT64
BuildDpAudioHandoff (
  IN UINT32                PortMask,
  IN CONST DPE_AUDIO_PORT  *Audio,
  IN BOOLEAN               IncludePmgrPa
  )
{
  EFI_PHYSICAL_ADDRESS      Phys = AURA_DPAU_PHYS_LIMIT - 1ULL;
  EFI_STATUS                Status;
  UINT8                     *Buf;
  AURA_DPAU_HANDOFF_HEADER  *Hdr;
  AURA_DPAU_SECTION         *Secs;
  UINT32                    Cursor;
  UINT32                    SecIdx = 0;
  UINT32                    Port;

  Status = gBS->AllocatePages (
                  AllocateMaxAddress,
                  EfiReservedMemoryType,
                  EFI_SIZE_TO_PAGES (AURA_DPAU_HANDOFF_SIZE),
                  &Phys
                  );
  if (EFI_ERROR (Status) || (Phys == 0ULL)) {
    return 0ULL;
  }

  Buf = (UINT8 *)(UINTN)Phys;
  ZeroMem (Buf, AURA_DPAU_HANDOFF_SIZE);
  Hdr    = (AURA_DPAU_HANDOFF_HEADER *)Buf;
  Secs   = (AURA_DPAU_SECTION *)(Buf + sizeof (AURA_DPAU_HANDOFF_HEADER));
  Cursor = (UINT32)(sizeof (AURA_DPAU_HANDOFF_HEADER) +
                    AURA_DPAU_MAX_SECTIONS * sizeof (AURA_DPAU_SECTION));

  for (Port = 0; Port < AURA_DPAU_MAX_PORTS; Port++) {
    if ((PortMask & (1U << Port)) == 0U) {
      continue;
    }

    if (Audio[Port].CedCount > 0U) {
      if (!AppendDpAudioHandoffSection (
             Buf,
             Secs,
             &SecIdx,
             &Cursor,
             AURA_DPAU_SEC_CED_TUNABLES,
             (UINT16)Port,
             Audio[Port].Ced,
             Audio[Port].CedCount * (UINT32)sizeof (AURA_DPAU_TUNABLE_ENTRY)
             ))
      {
        gBS->FreePages (Phys, EFI_SIZE_TO_PAGES (AURA_DPAU_HANDOFF_SIZE));
        return 0ULL;
      }
    }

    if (Audio[Port].SswCount > 0U) {
      if (!AppendDpAudioHandoffSection (
             Buf,
             Secs,
             &SecIdx,
             &Cursor,
             AURA_DPAU_SEC_SSW_TUNABLES,
             (UINT16)Port,
             Audio[Port].Ssw,
             Audio[Port].SswCount * (UINT32)sizeof (AURA_DPAU_TUNABLE_ENTRY)
             ))
      {
        gBS->FreePages (Phys, EFI_SIZE_TO_PAGES (AURA_DPAU_HANDOFF_SIZE));
        return 0ULL;
      }
    }

    if (IncludePmgrPa) {
      UINT64  PmgrPa = Audio[Port].Wins[4].Base;
      if (!AppendDpAudioHandoffSection (
             Buf,
             Secs,
             &SecIdx,
             &Cursor,
             AURA_DPAU_SEC_PMGR_PA,
             (UINT16)Port,
             &PmgrPa,
             (UINT32)sizeof (UINT64)
             ))
      {
        gBS->FreePages (Phys, EFI_SIZE_TO_PAGES (AURA_DPAU_HANDOFF_SIZE));
        return 0ULL;
      }
    }
  }

  Hdr->Magic        = AURA_DPAU_HANDOFF_MAGIC;
  Hdr->Version      = AURA_DPAU_HANDOFF_VERSION;
  Hdr->PortMask     = PortMask;
  Hdr->SectionCount = SecIdx;
  Hdr->TotalBytes   = Cursor;
  Hdr->Reserved     = 0U;
  WriteBackDataCacheRange (Buf, AURA_DPAU_HANDOFF_SIZE);
  return (UINT64)Phys;
}

STATIC
EFI_STATUS
InstallDcpExtSsdt (
  IN EFI_ACPI_TABLE_PROTOCOL  *AcpiTable,
  IN UINT32                   PortMask
  )
{
  AML_ROOT_NODE_HANDLE         Root = NULL;
  AML_OBJECT_NODE_HANDLE       Scope = NULL;
  AML_OBJECT_NODE_HANDLE       Dev = NULL;
  AML_OBJECT_NODE_HANDLE       Dsd = NULL;
  AML_OBJECT_NODE_HANDLE       DsdPkg = NULL;
  EFI_ACPI_DESCRIPTION_HEADER  *Table = NULL;
  UINTN                        TableHandle = 0;
  EFI_STATUS                   Status;

  Status = AmlCodeGenDefinitionBlock ("SSDT", "AURORA", "AURADPE0", 1, &Root);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenScope ("\\_SB_", Root, &Scope);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenDevice ("DPE0", Scope, &Dev);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenNameString ("_HID", "AURA8181", Dev, NULL);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenNameInteger ("_UID", 0, Dev, NULL);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenNameInteger ("_CCA", 1, Dev, NULL);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenNameInteger ("_STA", 0x0F, Dev, NULL);
  if (EFI_ERROR (Status)) { goto Done; }

  Status = AmlCodeGenNamePackage ("_DSD", Dev, &Dsd);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlAddDeviceDataDescriptorPackage (&mDsdPropsGuid, Dsd, &DsdPkg);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlAddNameIntegerPackage ("aura,dcpext-mask", PortMask, DsdPkg);
  if (EFI_ERROR (Status)) { goto Done; }

  Status = AmlSerializeDefinitionBlock (Root, &Table);
  if (EFI_ERROR (Status)) { goto Done; }

  Status = AcpiTable->InstallAcpiTable (AcpiTable, Table, Table->Length, &TableHandle);
  if (!EFI_ERROR (Status)) {
    DEBUG ((DEBUG_INIT | DEBUG_INFO, "Aura DcpExt ACPI: AURA8181 (DPE0) published mask=0x%x\n", PortMask));
  }

Done:
  if (Table != NULL) { FreePool (Table); }
  if (Root != NULL) { AmlDeleteTree (Root); }
  return Status;
}

STATIC
EFI_STATUS
InstallDpAudioSsdt (
  IN EFI_ACPI_TABLE_PROTOCOL  *AcpiTable,
  IN UINT32                   PortMask,
  IN CONST DPE_AUDIO_PORT     *Audio,
  IN UINT64                   HandoffBase,
  IN BOOLEAN                  UseHandoffPmgr
  )
{
  AML_ROOT_NODE_HANDLE         Root = NULL;
  AML_OBJECT_NODE_HANDLE       Scope = NULL;
  AML_OBJECT_NODE_HANDLE       Dev = NULL;
  AML_OBJECT_NODE_HANDLE       Crs = NULL;
  AML_OBJECT_NODE_HANDLE       Dsd = NULL;
  AML_OBJECT_NODE_HANDLE       DsdPkg = NULL;
  EFI_ACPI_DESCRIPTION_HEADER  *Table = NULL;
  UINTN                        TableHandle = 0;
  EFI_STATUS                   Status;
  UINTN                        WindowCount;
  UINTN                        Idx;
  UINT32                       Port;

  WindowCount = UseHandoffPmgr ? DPE_AUDIO_WINDOWS_NO_PMGR : DPE_AUDIO_WINDOWS;

  Status = AmlCodeGenDefinitionBlock ("SSDT", "AURORA", "AURADPAU", 1, &Root);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenScope ("\\_SB_", Root, &Scope);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenDevice ("DPAU", Scope, &Dev);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenNameString ("_HID", "AURA8183", Dev, NULL);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenNameInteger ("_UID", 0, Dev, NULL);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenNameInteger ("_CCA", 1, Dev, NULL);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenNameInteger ("_STA", 0x0F, Dev, NULL);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenNameResourceTemplate ("_CRS", Dev, &Crs);
  if (EFI_ERROR (Status)) { goto Done; }

  Status = AddDpeMmioRes (Crs, HandoffBase, AURA_DPAU_HANDOFF_SIZE, FALSE, TRUE);
  if (EFI_ERROR (Status)) { goto Done; }

  for (Port = 0; Port < AURA_DPAU_MAX_PORTS; Port++) {
    if ((PortMask & (1U << Port)) == 0U) {
      continue;
    }

    for (Idx = 0; Idx < WindowCount; Idx++) {
      Status = AddDpeMmioRes (
                 Crs,
                 Audio[Port].Wins[Idx].Base,
                 Audio[Port].Wins[Idx].Size,
                 TRUE,
                 FALSE
                 );
      if (EFI_ERROR (Status)) { goto Done; }
    }
  }

  for (Port = 0; Port < AURA_DPAU_MAX_PORTS; Port++) {
    if ((PortMask & (1U << Port)) == 0U) {
      continue;
    }

    Status = AddDpeIrqRes (Crs, Audio[Port].Gsiv);
    if (EFI_ERROR (Status)) { goto Done; }
  }

  Status = AmlCodeGenNamePackage ("_DSD", Dev, &Dsd);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlAddDeviceDataDescriptorPackage (&mDsdPropsGuid, Dsd, &DsdPkg);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlAddNameIntegerPackage ("aura,dcpext-mask", PortMask, DsdPkg);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlAddNameIntegerPackage ("aura,handoff-base", HandoffBase, DsdPkg);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlAddNameIntegerPackage ("aura,handoff-size", AURA_DPAU_HANDOFF_SIZE, DsdPkg);
  if (EFI_ERROR (Status)) { goto Done; }

  Status = AmlSerializeDefinitionBlock (Root, &Table);
  if (EFI_ERROR (Status)) { goto Done; }

  Status = AcpiTable->InstallAcpiTable (AcpiTable, Table, Table->Length, &TableHandle);
  if (!EFI_ERROR (Status)) {
    DEBUG ((
      DEBUG_INIT | DEBUG_INFO,
      "Aura DpAudio ACPI: AURA8183 (DPAU) published mask=0x%x handoff=0x%lx slots=%u\n",
      PortMask,
      HandoffBase,
      (UINT32)WindowCount
      ));
  }

Done:
  if (Table != NULL) { FreePool (Table); }
  if (Root != NULL) { AmlDeleteTree (Root); }
  return Status;
}

/* TRUE when the ADT exposes this external display slot with supported DARTs
 * ("dart,t8110" or "dart,t6000"; fail-closed on Gen3 / T8020). Supports both
 * indexed /arm-io/dcpext0..3 and unindexed /arm-io/dcpext (slot 0). */
STATIC
BOOLEAN
DcpExtSlotPresent (
  IN UINT32  Slot
  )
{
  CHAR8      Path[48];
  dt_node_t  *DcpExt;
  dt_node_t  *DartDcp;
  dt_node_t  *DartDisp;

  if (Slot >= AURA_DPAU_MAX_PORTS) {
    return FALSE;
  }

  AsciiSPrint (Path, sizeof (Path), "/arm-io/dcpext%u", Slot);
  DcpExt = dt_get (Path);
  if (DcpExt != NULL) {
    AsciiSPrint (Path, sizeof (Path), "/arm-io/dart-dcpext%u", Slot);
    DartDcp = dt_get (Path);
    AsciiSPrint (Path, sizeof (Path), "/arm-io/dart-dispext%u", Slot);
    DartDisp = dt_get (Path);
    return IsDcpExtDartSupported (DartDcp) && IsDcpExtDartSupported (DartDisp);
  }

  if (Slot == 0U) {
    DcpExt = dt_get ("/arm-io/dcpext");
    if (DcpExt != NULL) {
      DartDcp  = dt_get ("/arm-io/dart-dcpext");
      DartDisp = dt_get ("/arm-io/dart-dispext");
      return IsDcpExtDartSupported (DartDcp) && IsDcpExtDartSupported (DartDisp);
    }
  }

  return FALSE;
}

EFI_STATUS
AuraInstallDcpExtTables (
  IN EFI_ACPI_TABLE_PROTOCOL  *AcpiTable
  )
{
  DPE_AUDIO_PORT  *Audio = NULL;
  UINT32          ChipId;
  BOOLEAN         UseHandoffPmgr;
  UINT32          PortMask = 0U;
  UINT32          AudioMask = 0U;
  UINT32          Port;
  UINT64          HandoffBase;
  EFI_STATUS      Status;

  if (AcpiTable == NULL) {
    return EFI_INVALID_PARAMETER;
  }

  for (Port = 0; Port < AURA_DPAU_MAX_PORTS; Port++) {
    if (DcpExtSlotPresent (Port)) {
      PortMask |= (1U << Port);
    }
  }

  if (PortMask == 0U) {
    return EFI_NOT_FOUND;
  }

  Status = InstallDcpExtSsdt (AcpiTable, PortMask);
  if (EFI_ERROR (Status)) {
    /* Without the display controller there is nothing external audio could play on. */
    return Status;
  }

  ChipId         = ReadAdtChipId ();
  UseHandoffPmgr = IsT605xChip (ChipId);

  Audio = AllocateZeroPool (sizeof (DPE_AUDIO_PORT) * AURA_DPAU_MAX_PORTS);
  if (Audio == NULL) {
    return EFI_OUT_OF_RESOURCES;
  }

  for (Port = 0; Port < AURA_DPAU_MAX_PORTS; Port++) {
    if ((PortMask & (1U << Port)) == 0U) {
      continue;
    }

    if (ReadDpAudioPort (ChipId, Port, &Audio[Port])) {
      AudioMask |= (1U << Port);
    } else {
      DEBUG ((DEBUG_WARN, "Aura DpAudio ACPI: port %u not described with T8110 ADMAC audio; skipping\n", Port));
    }
  }

  if (AudioMask == 0U) {
    FreePool (Audio);
    return EFI_SUCCESS;
  }

  HandoffBase = BuildDpAudioHandoff (AudioMask, Audio, UseHandoffPmgr);
  if (HandoffBase == 0ULL) {
    FreePool (Audio);
    return EFI_OUT_OF_RESOURCES;
  }

  Status = InstallDpAudioSsdt (AcpiTable, AudioMask, Audio, HandoffBase, UseHandoffPmgr);
  if (EFI_ERROR (Status)) {
    gBS->FreePages (HandoffBase, EFI_SIZE_TO_PAGES (AURA_DPAU_HANDOFF_SIZE));
  }

  FreePool (Audio);
  return Status;
}
