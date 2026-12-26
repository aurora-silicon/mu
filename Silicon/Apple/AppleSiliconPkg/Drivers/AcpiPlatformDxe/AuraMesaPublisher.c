/* SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT */
/*
 * Universal Apple Silicon Touch ID (SEP + Mesa, \_SB.MESA / ACPI\NTAS00B0)
 * dynamic ACPI SSDT publisher.
 *
 * Queries Aura EL2's J8MEDCAP HVC (bit 2 = MESA), maps and verifies the EL2
 * read-only "MESAJ804" handoff header at 0xF70014000, discovers the board's
 * Touch ID SPI controller from the live Apple Device Tree (/arm-io/spi* with a
 * direct biosensor,mesa child), and dynamically emits SSDT J804MES0 with the
 * five QWordMemory windows and _DSD board/SoC properties ("ntasp,board" /
 * "ntasp,soc") expected by AppleMesaBio.sys.
 *
 * Non-fatal when Aura EL2 has not armed Touch ID or no Mesa SPI node exists.
 */
#include <PiDxe.h>
#include <IndustryStandard/Acpi.h>
#include <Library/AmlLib/AmlLib.h>
#include <Library/AppleDTLib.h>
#include <Library/ArmHvcLib.h>
#include <Library/BaseLib.h>
#include <Library/BaseMemoryLib.h>
#include <Library/DebugLib.h>
#include <Library/DxeServicesTableLib.h>
#include <Library/MemoryAllocationLib.h>

#include "AuraMesaPublisher.h"

#define AURA_MESA_MEDIA_CAPS_CALL  0x4A384D4544434150ULL /* "J8MEDCAP" */
#define AURA_MESA_MEDIA_CAPS_ACK   0x4A384D45444F4BULL   /* "J8MEDOK\0" */
#define AURA_MESA_MEDIA_CAP_MESA   (1ULL << 2)

#define AURA_MESA_HANDOFF_MAGIC       0x4D4553414A383034ULL /* "MESAJ804" */
#define AURA_MESA_HANDOFF_BASE        0x0000000F70014000ULL
#define AURA_MESA_HANDOFF_SIZE        0x0000000000010000ULL
#define AURA_MESA_HANDOFF_PROBE_SIZE  0x0000000000004000ULL

#define AURA_MESA_MBOX_ALIAS_BASE  0x0000000F70024000ULL
#define AURA_MESA_MBOX_ALIAS_SIZE  0x0000000000004000ULL
#define AURA_MESA_SPI_SIZE         0x0000000000004000ULL
#define AURA_MESA_GPIO_ALIAS_BASE  0x0000000F70028000ULL
#define AURA_MESA_GPIO_ALIAS_SIZE  0x0000000000004000ULL
#define AURA_MESA_ARENA_BASE       0x0000000F81000000ULL
#define AURA_MESA_ARENA_SIZE       0x0000000000400000ULL

#define AURA_MESA_ID_STR_MAX  16U

typedef struct {
  dt_node_t  *SpiNode;
} AURA_MESA_SPI_FIND_CTX;

STATIC CONST UINT8  mDsdPropertiesUuid[16] = {
  // daffd814-6eba-4d8c-8a91-bc9bbf4aa301
  0x14, 0xD8, 0xFF, 0xDA, 0xBA, 0x6E, 0x8C, 0x4D,
  0x8A, 0x91, 0xBC, 0x9B, 0xBF, 0x4A, 0xA3, 0x01
};

STATIC
BOOLEAN
AdtPropHasToken (
  IN dt_node_t    *Node,
  IN CONST CHAR8  *PropName,
  IN CONST CHAR8  *Token
  )
{
  CONST CHAR8  *Val;
  UINTN        Len;
  UINTN        TokenLen;
  UINTN        Pos;

  if ((Node == NULL) || (PropName == NULL) || (Token == NULL)) {
    return FALSE;
  }

  Len = 0;
  Val = (CONST CHAR8 *)dt_prop (Node, PropName, &Len);
  if ((Val == NULL) || (Len == 0)) {
    return FALSE;
  }

  TokenLen = AsciiStrLen (Token);
  Pos      = 0;
  while (Pos < Len) {
    UINTN  End = Pos;

    while ((End < Len) && (Val[End] != '\0')) {
      End++;
    }

    if (((End - Pos) == TokenLen) && (CompareMem (Val + Pos, Token, TokenLen) == 0)) {
      return TRUE;
    }

    Pos = End + 1;
  }

  return FALSE;
}

STATIC
VOID
SanitizeLowerAlnum (
  IN  CONST CHAR8  *Src,
  IN  UINTN        SrcLen,
  OUT CHAR8        *Out,
  IN  UINTN        OutSize
  )
{
  UINTN  i;
  UINTN  n = 0;

  if ((Out == NULL) || (OutSize == 0)) {
    return;
  }

  Out[0] = '\0';
  if ((Src == NULL) || (SrcLen == 0)) {
    return;
  }

  for (i = 0; (i < SrcLen) && (Src[i] != '\0') && (n + 1 < OutSize); i++) {
    CHAR8  c = Src[i];

    if ((c >= 'A') && (c <= 'Z')) {
      c = (CHAR8)(c - 'A' + 'a');
    }

    if (((c >= 'a') && (c <= 'z')) || ((c >= '0') && (c <= '9'))) {
      Out[n++] = c;
    }
  }

  Out[n] = '\0';
}

STATIC
VOID
ReadBoardAndSocFromAdt (
  IN  dt_node_t  *ArmIo,
  OUT CHAR8      BoardOut[AURA_MESA_ID_STR_MAX + 1],
  OUT CHAR8      SocOut[AURA_MESA_ID_STR_MAX + 1]
  )
{
  dt_node_t    *Root;
  CONST CHAR8  *Val;
  UINTN        Len;

  BoardOut[0] = '\0';
  SocOut[0]   = '\0';

  Root = (ArmIo != NULL) ? dt_node_parent (ArmIo) : NULL;
  if (Root == NULL) {
    Root = dt_get ("/");
  }

  Len = 0;
  Val = (Root != NULL) ? (CONST CHAR8 *)dt_prop (Root, "target-type", &Len) : NULL;
  if ((Val != NULL) && (Len > 0)) {
    SanitizeLowerAlnum (Val, Len, BoardOut, AURA_MESA_ID_STR_MAX + 1);
  }

  if (ArmIo != NULL) {
    Len = 0;
    Val = (CONST CHAR8 *)dt_prop (ArmIo, "compatible", &Len);
    if ((Val != NULL) && (Len > 0)) {
      STATIC CONST CHAR8  Prefix[]   = "arm-io,";
      CONST UINTN         PrefixLen  = sizeof (Prefix) - 1;
      UINTN               Pos        = 0;

      while (Pos < Len) {
        UINTN  End = Pos;

        while ((End < Len) && (Val[End] != '\0')) {
          End++;
        }

        if (((End - Pos) > PrefixLen) &&
            (CompareMem (Val + Pos, Prefix, PrefixLen) == 0))
        {
          SanitizeLowerAlnum (
            Val + Pos + PrefixLen,
            (End - Pos) - PrefixLen,
            SocOut,
            AURA_MESA_ID_STR_MAX + 1
            );
          if (SocOut[0] != '\0') {
            break;
          }
        }

        Pos = End + 1;
      }
    }
  }
}

STATIC
UINTN
AmlPkgLenSize (
  IN UINTN  BodyLen
  )
{
  return ((BodyLen + 1) <= 63) ? 1 : 2;
}

STATIC
EFI_STATUS
AmlWritePkgLen (
  IN OUT UINT8  *Buf,
  IN     UINTN  Cap,
  IN OUT UINTN  *Pos,
  IN     UINTN  BodyLen
  )
{
  UINTN  LenBytes = AmlPkgLenSize (BodyLen);
  UINTN  Total    = BodyLen + LenBytes;

  if ((Total > 4095) || (*Pos + LenBytes > Cap)) {
    return EFI_BUFFER_TOO_SMALL;
  }

  if (LenBytes == 1) {
    Buf[(*Pos)++] = (UINT8)Total;
  } else {
    Buf[(*Pos)++] = (UINT8)(0x40U | (Total & 0x0FU));
    Buf[(*Pos)++] = (UINT8)((Total >> 4) & 0xFFU);
  }

  return EFI_SUCCESS;
}

STATIC
UINTN
AmlStringPairPkgSize (
  IN CONST CHAR8  *Key,
  IN CONST CHAR8  *Val
  )
{
  UINTN  BodyLen = 1 + (1 + AsciiStrLen (Key) + 1) + (1 + AsciiStrLen (Val) + 1);

  return 1 + AmlPkgLenSize (BodyLen) + BodyLen;
}

STATIC
EFI_STATUS
AmlAppendStringPairPkg (
  IN OUT UINT8        *Buf,
  IN     UINTN        Cap,
  IN OUT UINTN        *Pos,
  IN     CONST CHAR8  *Key,
  IN     CONST CHAR8  *Val
  )
{
  UINTN       KeyLen  = AsciiStrLen (Key);
  UINTN       ValLen  = AsciiStrLen (Val);
  UINTN       BodyLen = 1 + (1 + KeyLen + 1) + (1 + ValLen + 1);
  EFI_STATUS  Status;

  if (*Pos + 1 > Cap) {
    return EFI_BUFFER_TOO_SMALL;
  }

  Buf[(*Pos)++] = 0x12; // PackageOp
  Status        = AmlWritePkgLen (Buf, Cap, Pos, BodyLen);
  if (EFI_ERROR (Status)) {
    return Status;
  }

  if (*Pos + BodyLen > Cap) {
    return EFI_BUFFER_TOO_SMALL;
  }

  Buf[(*Pos)++] = 2;    // NumElements
  Buf[(*Pos)++] = 0x0D; // StringPrefix
  CopyMem (Buf + *Pos, Key, KeyLen + 1);
  *Pos += KeyLen + 1;

  Buf[(*Pos)++] = 0x0D; // StringPrefix
  CopyMem (Buf + *Pos, Val, ValLen + 1);
  *Pos += ValLen + 1;
  return EFI_SUCCESS;
}

/*
 * EDK2's DynamicTablesPkg AmlLib exposes AmlAddNameIntegerPackage() but not
 * a string-valued _DSD pair helper. Build a minimal SSDT holding Name(_DSD, ...)
 * with ACPI 6.4 string properties, validate it through AmlParseDefinitionBlock(),
 * and attach the parsed _DSD node onto Dev.
 */
STATIC
EFI_STATUS
AddMesaDsdNode (
  IN AML_OBJECT_NODE_HANDLE  Dev,
  IN CONST CHAR8             *BoardName,
  IN CONST CHAR8             *SocName
  )
{
  UINT8                        SsdtBuf[256];
  UINTN                        Pos;
  UINT8                        PropCount     = 0;
  UINTN                        PairsLen      = 0;
  UINTN                        InnerBodyLen;
  UINTN                        InnerPkgLen;
  UINTN                        OuterBodyLen;
  UINTN                        OuterPkgLen;
  UINTN                        TotalLen;
  EFI_ACPI_DESCRIPTION_HEADER  *Hdr;
  AML_ROOT_NODE_HANDLE         DsdRoot = NULL;
  AML_NODE_HANDLE              DsdNode = NULL;
  EFI_STATUS                   Status;

  if ((SocName != NULL) && (SocName[0] != '\0')) {
    PropCount++;
    PairsLen += AmlStringPairPkgSize ("ntasp,soc", SocName);
  }

  if ((BoardName != NULL) && (BoardName[0] != '\0')) {
    PropCount++;
    PairsLen += AmlStringPairPkgSize ("ntasp,board", BoardName);
  }

  if (PropCount == 0) {
    return EFI_SUCCESS;
  }

  InnerBodyLen = 1 + PairsLen;
  InnerPkgLen  = 1 + AmlPkgLenSize (InnerBodyLen) + InnerBodyLen;
  // Outer Package(2): 1B NumElements + 20B Buffer(16){UUID} + InnerPkgLen
  OuterBodyLen = 1 + 20 + InnerPkgLen;
  OuterPkgLen  = 1 + AmlPkgLenSize (OuterBodyLen) + OuterBodyLen;
  // 36B SSDT header + 1B NameOp + 4B "_DSD" + OuterPkgLen
  TotalLen = sizeof (EFI_ACPI_DESCRIPTION_HEADER) + 5 + OuterPkgLen;
  if (TotalLen > sizeof (SsdtBuf)) {
    return EFI_BUFFER_TOO_SMALL;
  }

  ZeroMem (SsdtBuf, TotalLen);
  Hdr           = (EFI_ACPI_DESCRIPTION_HEADER *)SsdtBuf;
  Hdr->Signature = EFI_ACPI_6_3_SECONDARY_SYSTEM_DESCRIPTION_TABLE_SIGNATURE;
  Hdr->Length    = (UINT32)TotalLen;
  Hdr->Revision  = 2;
  CopyMem (Hdr->OemId, "AURORA", 6);
  CopyMem (&Hdr->OemTableId, "MESADSD0", 8);
  Hdr->OemRevision = 1;

  Pos = sizeof (EFI_ACPI_DESCRIPTION_HEADER);
  // Name (_DSD, Package (2) { ToUUID(...), Package (PropCount) { ... } })
  SsdtBuf[Pos++] = 0x08; // NameOp
  SsdtBuf[Pos++] = '_';
  SsdtBuf[Pos++] = 'D';
  SsdtBuf[Pos++] = 'S';
  SsdtBuf[Pos++] = 'D';

  SsdtBuf[Pos++] = 0x12; // PackageOp (outer)
  Status         = AmlWritePkgLen (SsdtBuf, sizeof (SsdtBuf), &Pos, OuterBodyLen);
  if (EFI_ERROR (Status)) {
    return Status;
  }

  SsdtBuf[Pos++] = 2;    // NumElements

  // Buffer (0x10) { UUID }
  SsdtBuf[Pos++] = 0x11; // BufferOp
  SsdtBuf[Pos++] = 0x13; // PkgLength = 1 + 2 + 16 = 19
  SsdtBuf[Pos++] = 0x0A; // BytePrefix
  SsdtBuf[Pos++] = 0x10; // 16
  CopyMem (SsdtBuf + Pos, mDsdPropertiesUuid, sizeof (mDsdPropertiesUuid));
  Pos += sizeof (mDsdPropertiesUuid);

  // Package (PropCount) { ... }
  SsdtBuf[Pos++] = 0x12; // PackageOp (inner)
  Status         = AmlWritePkgLen (SsdtBuf, sizeof (SsdtBuf), &Pos, InnerBodyLen);
  if (EFI_ERROR (Status)) {
    return Status;
  }

  SsdtBuf[Pos++] = PropCount;

  if ((SocName != NULL) && (SocName[0] != '\0')) {
    Status = AmlAppendStringPairPkg (SsdtBuf, sizeof (SsdtBuf), &Pos, "ntasp,soc", SocName);
    if (EFI_ERROR (Status)) {
      return Status;
    }
  }

  if ((BoardName != NULL) && (BoardName[0] != '\0')) {
    Status = AmlAppendStringPairPkg (SsdtBuf, sizeof (SsdtBuf), &Pos, "ntasp,board", BoardName);
    if (EFI_ERROR (Status)) {
      return Status;
    }
  }

  if (Pos != TotalLen) {
    return EFI_INVALID_PARAMETER;
  }

  Hdr->Checksum = CalculateCheckSum8 (SsdtBuf, TotalLen);

  Status = AmlParseDefinitionBlock (Hdr, &DsdRoot);
  if (EFI_ERROR (Status)) {
    return Status;
  }

  Status = AmlFindNode ((AML_NODE_HANDLE)DsdRoot, "\\_DSD", &DsdNode);
  if (EFI_ERROR (Status)) {
    AmlDeleteTree (DsdRoot);
    return Status;
  }

  Status = AmlDetachNode (DsdNode);
  if (EFI_ERROR (Status)) {
    AmlDeleteTree (DsdRoot);
    return Status;
  }

  Status = AmlAttachNode ((AML_NODE_HANDLE)Dev, DsdNode);
  if (EFI_ERROR (Status)) {
    AmlDeleteTree (DsdNode);
  }

  AmlDeleteTree (DsdRoot);
  return Status;
}

STATIC
INT32
FindMesaChildCb (
  IN VOID       *Arg,
  IN dt_node_t  *Node,
  IN INT32       Depth
  )
{
  BOOLEAN  *Found = (BOOLEAN *)Arg;

  if (Depth != 1) {
    return 0;
  }

  if (AdtPropHasToken (Node, "compatible", "biosensor,mesa") ||
      AdtPropHasToken (Node, "device_type", "mesa"))
  {
    *Found = TRUE;
    return 1;
  }

  return 0;
}

STATIC
INT32
FindMesaSpiCb (
  IN VOID       *Arg,
  IN dt_node_t  *Node,
  IN INT32       Depth
  )
{
  AURA_MESA_SPI_FIND_CTX  *Ctx = (AURA_MESA_SPI_FIND_CTX *)Arg;
  BOOLEAN                 HasMesa;

  if (Depth != 1) {
    return 0;
  }

  if (!AdtPropHasToken (Node, "compatible", "spi-1,spimc") &&
      !AdtPropHasToken (Node, "device_type", "spi"))
  {
    return 0;
  }

  HasMesa = FALSE;
  dt_parse (Node, 0, NULL, FindMesaChildCb, &HasMesa, NULL, NULL);
  if (HasMesa) {
    Ctx->SpiNode = Node;
    return 1;
  }

  return 0;
}

STATIC
EFI_STATUS
MapMesaHandoffPage (
  IN UINT64  Base,
  IN UINT64  Size
  )
{
  EFI_GCD_MEMORY_SPACE_DESCRIPTOR  Desc;
  EFI_STATUS                       Status;

  if (gDS == NULL) {
    return EFI_NOT_READY;
  }

  Status = gDS->GetMemorySpaceDescriptor (Base, &Desc);
  if (EFI_ERROR (Status)) {
    return Status;
  }

  if (Desc.GcdMemoryType == EfiGcdMemoryTypeNonExistent) {
    Status = gDS->AddMemorySpace (
                    EfiGcdMemoryTypeMemoryMappedIo,
                    Base,
                    Size,
                    EFI_MEMORY_UC
                    );
  } else if ((Desc.GcdMemoryType != EfiGcdMemoryTypeMemoryMappedIo) ||
             (Desc.BaseAddress > Base) ||
             (Desc.BaseAddress + Desc.Length < Base + Size))
  {
    return EFI_ACCESS_DENIED;
  }

  if (EFI_ERROR (Status)) {
    return Status;
  }

  return gDS->SetMemorySpaceAttributes (Base, Size, EFI_MEMORY_UC);
}

STATIC
EFI_STATUS
AddMesaQWordMemory (
  IN AML_OBJECT_NODE_HANDLE  CrsNode,
  IN UINT64                  Base,
  IN UINT64                  Length,
  IN BOOLEAN                 IsWritable
  )
{
  if ((Length == 0ULL) || (Base > MAX_UINT64 - (Length - 1ULL))) {
    return EFI_INVALID_PARAMETER;
  }

  return AmlCodeGenRdQWordMemory (
           TRUE,                       // IsResourceConsumer (ResourceConsumer)
           TRUE,                       // IsPosDecode (PosDecode)
           TRUE,                       // IsMinFixed (MinFixed)
           TRUE,                       // IsMaxFixed (MaxFixed)
           AmlMemoryNonCacheable,      // Cacheable
           IsWritable,                 // IsReadWrite
           0,                          // AddressGranularity
           Base,                       // AddressMinimum
           Base + Length - 1ULL,       // AddressMaximum
           0,                          // AddressTranslation
           Length,                     // RangeLength
           0,                          // ResourceSourceIndex
           NULL,                       // ResourceSource
           AmlAddressRangeMemory,      // MemoryRangeType
           TRUE,                       // IsTypeStatic
           CrsNode,
           NULL
           );
}

EFI_STATUS
EFIAPI
AuraInstallMesaTable (
  IN EFI_ACPI_TABLE_PROTOCOL  *AcpiTable
  )
{
  ARM_HVC_ARGS                 Call;
  UINT64                       HandoffMagic;
  dt_node_t                    *ArmIo;
  AURA_MESA_SPI_FIND_CTX       SpiFind;
  UINT64                       SpiBase;
  UINT64                       SpiSize;
  CHAR8                        BoardName[AURA_MESA_ID_STR_MAX + 1];
  CHAR8                        SocName[AURA_MESA_ID_STR_MAX + 1];
  AML_ROOT_NODE_HANDLE         Root        = NULL;
  AML_OBJECT_NODE_HANDLE       Scope       = NULL;
  AML_OBJECT_NODE_HANDLE       Dev         = NULL;
  AML_OBJECT_NODE_HANDLE       Crs         = NULL;
  EFI_ACPI_DESCRIPTION_HEADER  *Table      = NULL;
  UINTN                        TableHandle = 0;
  EFI_STATUS                   Status;

  if (AcpiTable == NULL) {
    return EFI_INVALID_PARAMETER;
  }

  //
  // 1. Query Aura EL2 J8MEDCAP HVC (bit 2 = Touch ID / MESA armed).
  //
  ZeroMem (&Call, sizeof (Call));
  Call.Arg0 = AURA_MESA_MEDIA_CAPS_CALL;
  ArmCallHvc (&Call);
  if ((Call.Arg0 != AURA_MESA_MEDIA_CAPS_ACK) ||
      ((Call.Arg1 & AURA_MESA_MEDIA_CAP_MESA) == 0ULL))
  {
    return EFI_NOT_FOUND;
  }

  //
  // 2. Ensure the synthetic EL2 RO handoff page at 0xF70014000 is mapped in
  //    UEFI Stage-1 page tables (non-runtime MMIO so OS GetMemoryMap is
  //    unaffected) and verify the "MESAJ804" magic.
  //
  Status = MapMesaHandoffPage (AURA_MESA_HANDOFF_BASE, AURA_MESA_HANDOFF_PROBE_SIZE);
  if (EFI_ERROR (Status)) {
    DEBUG ((
      DEBUG_WARN,
      "Aura MESA ACPI: failed to map RO handoff page 0x%lx: %r; withholding MESA\n",
      AURA_MESA_HANDOFF_BASE,
      Status
      ));
    return EFI_NOT_FOUND;
  }

  HandoffMagic = *(CONST volatile UINT64 *)(UINTN)AURA_MESA_HANDOFF_BASE;
  if (HandoffMagic != AURA_MESA_HANDOFF_MAGIC) {
    DEBUG ((
      DEBUG_WARN,
      "Aura MESA ACPI: RO handoff magic mismatch at 0x%lx (got 0x%lx, expected 0x%lx); withholding MESA\n",
      AURA_MESA_HANDOFF_BASE,
      HandoffMagic,
      AURA_MESA_HANDOFF_MAGIC
      ));
    return EFI_NOT_FOUND;
  }

  //
  // 3. Discover the Touch ID SPI controller from the live ADT.
  //
  ArmIo = dt_get ("/arm-io");
  if (ArmIo == NULL) {
    return EFI_NOT_FOUND;
  }

  ZeroMem (&SpiFind, sizeof (SpiFind));
  dt_parse (ArmIo, 0, NULL, FindMesaSpiCb, &SpiFind, NULL, NULL);
  if (SpiFind.SpiNode == NULL) {
    DEBUG ((DEBUG_WARN, "Aura MESA ACPI: no /arm-io SPI controller with mesa child in ADT; withholding MESA\n"));
    return EFI_NOT_FOUND;
  }

  SpiBase = 0ULL;
  SpiSize = 0ULL;
  if ((dt_node_reg (SpiFind.SpiNode, 0, &SpiBase, &SpiSize) != 0) ||
      (SpiBase == 0ULL) ||
      (SpiSize < AURA_MESA_SPI_SIZE) ||
      (SpiBase > MAX_UINT64 - (AURA_MESA_SPI_SIZE - 1ULL)))
  {
    DEBUG ((
      DEBUG_WARN,
      "Aura MESA ACPI: invalid SPI reg (base=0x%lx size=0x%lx); withholding MESA\n",
      SpiBase,
      SpiSize
      ));
    return EFI_NOT_FOUND;
  }

  ReadBoardAndSocFromAdt (ArmIo, BoardName, SocName);

  //
  // 4. Build SSDT J804MES0 (Revision 2, OemId "AURORA", OemRevision 1)
  //    with \_SB.MESA (_HID "NTAS00B0"), its 5 QWordMemory windows, and
  //    _DSD ("ntasp,soc" / "ntasp,board") for exact calibration filename lookup.
  //
  Status = AmlCodeGenDefinitionBlock ("SSDT", "AURORA", "J804MES0", 1, &Root);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  Status = AmlCodeGenScope ("\\_SB_", Root, &Scope);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  Status = AmlCodeGenDevice ("MESA", Scope, &Dev);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  Status = AmlCodeGenNameString ("_HID", "NTAS00B0", Dev, NULL);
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

  // Win 0: SEP mailbox alias (RW)
  Status = AddMesaQWordMemory (Crs, AURA_MESA_MBOX_ALIAS_BASE, AURA_MESA_MBOX_ALIAS_SIZE, TRUE);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  // Win 1: Board SPI controller (RW)
  Status = AddMesaQWordMemory (Crs, SpiBase, AURA_MESA_SPI_SIZE, TRUE);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  // Win 2: GPIO/PMGR alias (RW)
  Status = AddMesaQWordMemory (Crs, AURA_MESA_GPIO_ALIAS_BASE, AURA_MESA_GPIO_ALIAS_SIZE, TRUE);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  // Win 3: 64 KiB RO handoff region (RO)
  Status = AddMesaQWordMemory (Crs, AURA_MESA_HANDOFF_BASE, AURA_MESA_HANDOFF_SIZE, FALSE);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  // Win 4: 4 MiB NC SEP DMA arena (RW)
  Status = AddMesaQWordMemory (Crs, AURA_MESA_ARENA_BASE, AURA_MESA_ARENA_SIZE, TRUE);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  Status = AddMesaDsdNode (Dev, BoardName, SocName);
  if (EFI_ERROR (Status)) {
    DEBUG ((
      DEBUG_WARN,
      "Aura MESA ACPI: failed to attach _DSD (board=%a soc=%a): %r; continuing without _DSD\n",
      BoardName,
      SocName,
      Status
      ));
    Status = EFI_SUCCESS;
  }

  Status = AmlSerializeDefinitionBlock (Root, &Table);
  if (EFI_ERROR (Status)) {
    goto Done;
  }

  Status = AcpiTable->InstallAcpiTable (AcpiTable, Table, Table->Length, &TableHandle);
  if (!EFI_ERROR (Status)) {
    DEBUG ((
      DEBUG_INIT | DEBUG_INFO,
      "Aura MESA ACPI: published \\_SB.MESA (NTAS00B0, SPI=0x%lx, board=%a, soc=%a)\n",
      SpiBase,
      BoardName[0] != '\0' ? BoardName : "unknown",
      SocName[0] != '\0' ? SocName : "unknown"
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
