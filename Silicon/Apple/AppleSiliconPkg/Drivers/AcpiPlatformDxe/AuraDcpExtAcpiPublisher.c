/** @file
  Dynamic ACPI SSDT publisher for T8142 (J813/J815) external DisplayPort
  controller (\_SB.DPE0, ACPI\AURA8181 -> AppleDisplayExt.sys) and
  DisplayPort/HDMI Audio engines (admac-dispext0/1 + dart-dispext0/1-isoc +
  ced-ssw -> \_SB.DPAU, ACPI\AURA8183 -> AppleDpAudio.sys).

  Detects active dcpext0/dcpext1 ports directly from the live ADT. DPE0 has
  an empty _CRS (AppleDisplayExt maps dcpext0/1 directly with no resource
  conflict against GPU0), while DPAU carries the disjoint audio MMIO windows,
  ADMAC interrupts, and a reserved handoff page with live ADT ced/ssw tunables.
  Every address and interrupt comes from the ADT; a port whose audio nodes are
  not complete is left out.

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
#include <Library/PrintLib.h>
#include <Library/UefiBootServicesTableLib.h>

#include <Drivers/AppleAnsPmgrDomain.h>

#include "AuraDcpExtAcpiPublisher.h"

typedef struct _DPE_MMIO_WIN {
  UINT64  Base;
  UINT64  Size;
} DPE_MMIO_WIN;

STATIC CONST EFI_GUID  mDsdPropsGuid = {
  0xDAFFD814, 0x6EBA, 0x4D8C, { 0x8A, 0x91, 0xBC, 0x9B, 0xBF, 0x4A, 0xA3, 0x01 }
};

/* One port's audio, all from the ADT: the engine, its isochronous DART, the escalation detector (ced), the switch (ssw) and the
   engine's power register. */
#define DPE_AUDIO_WINDOWS  5U

typedef struct _DPE_AUDIO_PORT {
  DPE_MMIO_WIN  Wins[DPE_AUDIO_WINDOWS];
  UINT32        Gsiv;
} DPE_AUDIO_PORT;

/* TRUE when the ADT describes the whole audio path of this port. Nothing is guessed: without one of the nodes the port has no audio. */
STATIC
BOOLEAN
ReadDpAudioPort (
  IN  UINT32          Port,
  OUT DPE_AUDIO_PORT  *Audio
  )
{
  CHAR8         Name[32];
  dt_node_t     *Admac;
  dt_node_t     *Isoc;
  dt_node_t     *CedSsw;
  CONST UINT32  *Irq;
  UINTN         IrqLen = 0;
  UINTN         i;

  AsciiSPrint (Name, sizeof (Name), "admac-dispext%u", Port);
  Admac = dt_get (Name);
  AsciiSPrint (Name, sizeof (Name), "dart-dispext%u-isoc", Port);
  Isoc = dt_get (Name);
  AsciiSPrint (Name, sizeof (Name), "admac-dispext%u-ced-ssw", Port);
  CedSsw = dt_get (Name);
  if ((Admac == NULL) || (Isoc == NULL) || (CedSsw == NULL)) {
    return FALSE;
  }

  if ((dt_node_reg (Admac, 0, &Audio->Wins[0].Base, &Audio->Wins[0].Size) != 0) ||
      (dt_node_reg (Isoc, 0, &Audio->Wins[1].Base, &Audio->Wins[1].Size) != 0) ||
      (dt_node_reg (CedSsw, 0, &Audio->Wins[2].Base, &Audio->Wins[2].Size) != 0) ||
      (dt_node_reg (CedSsw, 1, &Audio->Wins[3].Base, &Audio->Wins[3].Size) != 0))
  {
    return FALSE;
  }

  AsciiSPrint (Name, sizeof (Name), "DISPEXT%u_ADMA", Port);
  if (EFI_ERROR (AppleAnsPmgrResolveDomain ("Aura DpAudio ACPI", Name, &Audio->Wins[4].Base))) {
    return FALSE;
  }
  Audio->Wins[4].Size = sizeof (UINT32);

  Irq = dt_node_prop (Admac, "interrupts", &IrqLen);
  if ((Irq == NULL) || (IrqLen < sizeof (UINT32))) {
    return FALSE;
  }
  Audio->Gsiv = Irq[0];

  for (i = 0; i < DPE_AUDIO_WINDOWS; i++) {
    if ((Audio->Wins[i].Base == 0) || (Audio->Wins[i].Size == 0) ||
        (Audio->Wins[i].Size > MAX_UINT64 - Audio->Wins[i].Base))
    {
      return FALSE;
    }
  }
  return TRUE;
}

STATIC
EFI_STATUS
AddDpeMmioRes (
  IN AML_OBJECT_NODE_HANDLE  Crs,
  IN UINT64                  Base,
  IN UINT64                  Length,
  IN BOOLEAN                 Cacheable
  )
{
  return AmlCodeGenRdQWordMemory (
           TRUE,
           TRUE,
           TRUE,
           TRUE,
           Cacheable ? AmlMemoryCacheable : AmlMemoryNonCacheable,
           TRUE,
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
UINT64
BuildDpAudioHandoff (
  IN UINT32  PortMask
  )
{
  EFI_PHYSICAL_ADDRESS      Phys = 0;
  EFI_STATUS                Status;
  UINT8                     *Buf;
  AURA_DPAU_HANDOFF_HEADER  *Hdr;
  AURA_DPAU_SECTION         *Secs;
  UINT32                    Cursor;
  UINT32                    SecIdx = 0;
  UINT32                    p;

  Status = gBS->AllocatePages (
                  AllocateAnyPages,
                  EfiReservedMemoryType,
                  EFI_SIZE_TO_PAGES (AURA_DPAU_HANDOFF_SIZE),
                  &Phys
                  );
  if (EFI_ERROR (Status)) {
    return 0;
  }

  Buf = (UINT8 *)(UINTN)Phys;
  ZeroMem (Buf, AURA_DPAU_HANDOFF_SIZE);
  Hdr    = (AURA_DPAU_HANDOFF_HEADER *)Buf;
  Secs   = (AURA_DPAU_SECTION *)(Buf + sizeof (AURA_DPAU_HANDOFF_HEADER));
  Cursor = (UINT32)(sizeof (AURA_DPAU_HANDOFF_HEADER) +
                    AURA_DPAU_MAX_SECTIONS * sizeof (AURA_DPAU_SECTION));

  for (p = 0; p < 2U; p++) {
    CHAR8       NodeName[32];
    dt_node_t   *Node;
    CONST VOID  *Prop;
    size_t      PropLen = 0;

    if ((PortMask & (1U << p)) == 0) {
      continue;
    }

    AsciiSPrint (NodeName, sizeof (NodeName), "admac-dispext%u-ced-ssw", p);
    Node = dt_get (NodeName);
    if (Node == NULL) {
      continue;
    }

    Prop = dt_node_prop (Node, "ced-tunables", &PropLen);
    if ((Prop != NULL) && (PropLen > 0) && (SecIdx < AURA_DPAU_MAX_SECTIONS) &&
        (PropLen <= AURA_DPAU_HANDOFF_SIZE - Cursor))
    {
      CopyMem (Buf + Cursor, Prop, PropLen);
      Secs[SecIdx].Type   = AURA_DPAU_SEC_CED_TUNABLES;
      Secs[SecIdx].Port   = (UINT16)p;
      Secs[SecIdx].Offset = Cursor;
      Secs[SecIdx].Length = (UINT32)PropLen;
      Cursor              = (Cursor + (UINT32)PropLen + 7U) & ~7U;
      SecIdx++;
    }

    PropLen = 0;
    Prop    = dt_node_prop (Node, "ssw-tunables", &PropLen);
    if ((Prop != NULL) && (PropLen > 0) && (SecIdx < AURA_DPAU_MAX_SECTIONS) &&
        (PropLen <= AURA_DPAU_HANDOFF_SIZE - Cursor))
    {
      CopyMem (Buf + Cursor, Prop, PropLen);
      Secs[SecIdx].Type   = AURA_DPAU_SEC_SSW_TUNABLES;
      Secs[SecIdx].Port   = (UINT16)p;
      Secs[SecIdx].Offset = Cursor;
      Secs[SecIdx].Length = (UINT32)PropLen;
      Cursor              = (Cursor + (UINT32)PropLen + 7U) & ~7U;
      SecIdx++;
    }
  }

  Hdr->Magic        = AURA_DPAU_HANDOFF_MAGIC;
  Hdr->Version      = AURA_DPAU_HANDOFF_VERSION;
  Hdr->PortMask     = PortMask;
  Hdr->SectionCount = SecIdx;
  Hdr->TotalBytes   = Cursor;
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

  Status = AmlCodeGenDefinitionBlock ("SSDT", "AURORA", "T8142DPE", 1, &Root);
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
  IN UINT64                   HandoffBase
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
  UINTN                        i;
  UINT32                       p;

  Status = AmlCodeGenDefinitionBlock ("SSDT", "AURORA", "T8142DPA", 1, &Root);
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

  Status = AddDpeMmioRes (Crs, HandoffBase, AURA_DPAU_HANDOFF_SIZE, TRUE);
  if (EFI_ERROR (Status)) { goto Done; }

  for (p = 0; p < 2U; p++) {
    if ((PortMask & (1U << p)) == 0) {
      continue;
    }
    for (i = 0; i < DPE_AUDIO_WINDOWS; i++) {
      Status = AddDpeMmioRes (Crs, Audio[p].Wins[i].Base, Audio[p].Wins[i].Size, FALSE);
      if (EFI_ERROR (Status)) { goto Done; }
    }
    Status = AddDpeIrqRes (Crs, Audio[p].Gsiv);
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
    DEBUG ((DEBUG_INIT | DEBUG_INFO, "Aura DpAudio ACPI: AURA8183 (DPAU) published mask=0x%x handoff=0x%lx\n",
            PortMask, HandoffBase));
  }

Done:
  if (Table != NULL) { FreePool (Table); }
  if (Root != NULL) { AmlDeleteTree (Root); }
  return Status;
}

/* TRUE when the ADT has this port with the display engine AppleDisplayExt drives. Other chips have the same node names and a different
   engine; its `compatible` tells them apart. */
STATIC
BOOLEAN
DcpExtPortPresent (
  IN UINT32  Port
  )
{
  CHAR8        Name[32];
  CHAR8        Wanted[32];
  dt_node_t    *Node;
  CONST CHAR8  *List;
  UINTN        Length = 0;
  UINTN        Size;
  UINTN        At;

  AsciiSPrint (Name, sizeof (Name), "dcpext%u", Port);
  if (dt_get (Name) == NULL) {
    return FALSE;
  }

  AsciiSPrint (Name, sizeof (Name), "dispext%u", Port);
  AsciiSPrint (Wanted, sizeof (Wanted), "dispext%u,t8142", Port);
  Node = dt_get (Name);
  List = (Node != NULL) ? (CONST CHAR8 *)dt_node_prop (Node, "compatible", &Length) : NULL;
  if (List == NULL) {
    return FALSE;
  }

  Size = AsciiStrSize (Wanted);
  for (At = 0; At + Size <= Length; At++) {
    if (((At == 0) || (List[At - 1] == '\0')) && (CompareMem (List + At, Wanted, Size) == 0)) {
      return TRUE;
    }
  }
  return FALSE;
}

EFI_STATUS
AuraInstallDcpExtTables (
  IN EFI_ACPI_TABLE_PROTOCOL  *AcpiTable
  )
{
  DPE_AUDIO_PORT  Audio[2];
  UINT32          PortMask = 0;
  UINT32          AudioMask = 0;
  UINT32          p;
  UINT64          HandoffBase;
  EFI_STATUS      Status;

  for (p = 0; p < 2U; p++) {
    if (DcpExtPortPresent (p)) {
      PortMask |= 1U << p;
    }
  }
  if (PortMask == 0) {
    return EFI_NOT_FOUND;
  }

  ZeroMem (Audio, sizeof (Audio));
  Status = InstallDcpExtSsdt (AcpiTable, PortMask);
  if (EFI_ERROR (Status)) {
    /* Without the display there is nothing the audio could play on. */
    return Status;
  }

  for (p = 0; p < 2U; p++) {
    if ((PortMask & (1U << p)) == 0) {
      continue;
    }
    if (ReadDpAudioPort (p, &Audio[p])) {
      AudioMask |= 1U << p;
    } else {
      DEBUG ((DEBUG_WARN, "Aura DpAudio ACPI: port %u is not described completely, no audio there\n", p));
    }
  }
  if (AudioMask == 0) {
    return EFI_SUCCESS;
  }

  HandoffBase = BuildDpAudioHandoff (AudioMask);
  if (HandoffBase == 0) {
    return EFI_OUT_OF_RESOURCES;
  }
  Status = InstallDpAudioSsdt (AcpiTable, AudioMask, Audio, HandoffBase);
  if (EFI_ERROR (Status)) {
    gBS->FreePages (HandoffBase, EFI_SIZE_TO_PAGES (AURA_DPAU_HANDOFF_SIZE));
  }
  return Status;
}
