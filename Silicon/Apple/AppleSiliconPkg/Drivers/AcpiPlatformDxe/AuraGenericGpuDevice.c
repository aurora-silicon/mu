/* SPDX-License-Identifier: MIT */
/*
 * Unified Apple Silicon GPU + Display ACPI admission and live-ADT publisher:
 *   1. AuraBoardGpuTableAdmitted(): table-driven static board GPU SSDT
 *      admission and carveout patching for J313 ("AURA810F"),
 *      J516c/J514s ("AURA603F"), and J804/J873 ("AURA815F").
 *   2. AuraInstallGenericGpuTable(): synthesizes \_SB.GPU0 (_HID "AURAAGX0",
 *      SoC-specific _CID) directly from the live iBoot ADT (/chosen/chip-id,
 *      /chosen/board-id, /arm-io/sgx, /arm-io/gfx-asc, optional
 *      /arm-io/gfx1-asc, /arm-io/disp0, /arm-io/dcp, /arm-io/dart-disp0,
 *      /arm-io/dart-dcp).
 *
 * Produces the exact 16-entry QWordMemory _CRS shape validated by Glass
 * agxw_multi_unified_resources():
 *   Single-ASC: [0..1] 2 GPU MMIO + [2..8] 7 Cacheable carveouts + [9..15] 7 display windows
 *   Dual-ASC:   [0..2] 3 GPU MMIO + [3..8] 6 Cacheable carveouts + [9..15] 7 display windows
 */
#include <PiDxe.h>
#include <IndustryStandard/Acpi.h>
#include <Library/AmlLib/AmlLib.h>
#include <Library/AppleDTLib.h>
#include <Library/BaseLib.h>
#include <Library/BaseMemoryLib.h>
#include <Library/DebugLib.h>
#include <Library/MemoryAllocationLib.h>
#include <Library/PcdLib.h>
#include <Library/PrintLib.h>

#define AURA_ACPI_PATCH_HELPERS_AML  1
#include "AuraGpuDisplayPolicy.h"
#include "AuraGenericGpuDevice.h"

#define AURA_GEN_GPU_TOTAL_WINDOWS    16U
#define AURA_GEN_GPU_CARVEOUT_MAX_LO  0x1000000ULL /* 16 MiB (handoff/ttbat/pt/l2) */
#define AURA_GEN_GPU_CARVEOUT_MAX_FW  0x2000000ULL /* 32 MiB (fw text/data/ro) */
#define AURA_GEN_GPU_MMIO_CAP         0x2000000ULL /* 32 MiB sgx cap (< 64 MiB KMD limit) */

#define AURA_STATIC_GPU_MAX_REGIONS   7U
#define AURA_STATIC_GPU_MAX_CHIPS     3U

#define AURA_BOARD_GPU_FLAG_REQUIRE_BOARD_ID  (1U << 0)
#define AURA_BOARD_GPU_FLAG_REQUIRE_IOP_NUB   (1U << 1)
#define AURA_BOARD_GPU_FLAG_DUAL_ASC          (1U << 2)
#define AURA_BOARD_GPU_FLAG_SEGMENT_TEXT      (1U << 3)
#define AURA_BOARD_GPU_FLAG_STRICT_SEGMENTS   (1U << 4)

typedef enum {
  AuraBoardGpuPcdNone,
  AuraBoardGpuPcdJ313,
  AuraBoardGpuPcdJ516c
} AURA_BOARD_GPU_PCD_ID;

typedef struct {
  CONST CHAR8            *Name;
  CONST CHAR8            *UnifiedOemId;
  CONST CHAR8            *UnifiedHid;
  AURA_BOARD_GPU_PCD_ID  PcdId;
  UINT32                 ChipIds[AURA_STATIC_GPU_MAX_CHIPS];
  UINTN                  ChipCount;
  UINT32                 Flags;
  UINT64                 DramBase;
  UINT64                 PhysLimit;
  UINT64                 PlaceholderBase;
  UINTN                  RegionCount;
  CONST CHAR8            *RegionNames[AURA_STATIC_GPU_MAX_REGIONS];
  UINT64                 MinLength[AURA_STATIC_GPU_MAX_REGIONS];
  UINT64                 MaxLength[AURA_STATIC_GPU_MAX_REGIONS];
} AURA_STATIC_GPU_BOARD;

STATIC CONST AURA_STATIC_GPU_BOARD  mStaticGpuBoards[] = {
  {
    /* J313 (T8103 / MacBookAir10,1): G13G 27.2 unified GPU+Display */
    "J313",
    AURA_GPU_OEM_ID_J313_UNIFIED,
    "AURA8101",
    AuraBoardGpuPcdJ313,
    { 0x8103U, 0U, 0U },
    1U,
    AURA_BOARD_GPU_FLAG_REQUIRE_BOARD_ID |
    AURA_BOARD_GPU_FLAG_REQUIRE_IOP_NUB |
    AURA_BOARD_GPU_FLAG_SEGMENT_TEXT |
    AURA_BOARD_GPU_FLAG_STRICT_SEGMENTS,
    0x800000000ULL,
    (1ULL << 40),
    0xA810000000000000ULL,
    7U,
    {
      "gfx-handoff", "gpu-region", "gfx-shared-region",
      "gfx-shared-l2-region", NULL, "gfx-data", "gfx-data-shared-ro"
    },
    { 0x648ULL, 0x400ULL, 0x40000ULL, AURA_GPU_PAGE_SIZE, 0x50000ULL, 0x9C000ULL, 0x8000ULL },
    {
      AURA_GPU_UNIFIED_MAXIMUM, AURA_GPU_UNIFIED_MAXIMUM, AURA_GPU_UNIFIED_MAXIMUM,
      AURA_GPU_UNIFIED_MAXIMUM, 0x50000ULL, 0x9C000ULL, 0x8000ULL
    }
  },
  {
    /* J516c / J514s (T6030 / T6031 / T6034): G15S/G15C unified GPU+Display */
    "G15",
    AURA_GPU_OEM_ID_G15_UNIFIED,
    "AURA603F",
    AuraBoardGpuPcdJ516c,
    { 0x6030U, 0x6031U, 0x6034U },
    3U,
    AURA_BOARD_GPU_FLAG_REQUIRE_BOARD_ID |
    AURA_BOARD_GPU_FLAG_SEGMENT_TEXT,
    AURA_GPU_DRAM_BASE,
    AURA_GPU_PHYS_LIMIT,
    0xA603000000000000ULL,
    7U,
    {
      "gfx-handoff", "gpu-region", "gfx-shared-region",
      "gfx-shared-l2-region", NULL, "gfx-data", "gfx-data-shared-ro"
    },
    { 0x648ULL, 0x400ULL, 0x40000ULL, AURA_GPU_PAGE_SIZE, 0x60000ULL, 0x12C000ULL, 0x8000ULL },
    {
      AURA_GPU_UNIFIED_MAXIMUM, AURA_GPU_UNIFIED_MAXIMUM, AURA_GPU_UNIFIED_MAXIMUM,
      AURA_GPU_UNIFIED_MAXIMUM, 0x60000ULL, 0x12C000ULL, 0x8000ULL
    }
  },
  {
    /* J804 / J873 (T8152 / Apple M6, G18G): unified GPU+Display (AURA815F / AURA8151) */
    "J804",
    AURA_GPU_OEM_ID_J804_UNIFIED,
    "AURA8151",
    AuraBoardGpuPcdNone,
    { 0x8152U, 0U, 0U },
    1U,
    AURA_BOARD_GPU_FLAG_DUAL_ASC,
    AURA_GPU_DRAM_BASE,
    AURA_GPU_PHYS_LIMIT,
    0xA815000000000000ULL,
    6U,
    {
      "gfx-handoff", "gpu-region", "gfx-shared-region",
      "gfx-shared-l2-region", "gfx-data", "gfx1-data", NULL
    },
    { 0x648ULL, 0x400ULL, 0x44000ULL, AURA_GPU_PAGE_SIZE, 0x4000ULL, 0x4000ULL, 0ULL },
    {
      AURA_GPU_UNIFIED_MAXIMUM, AURA_GPU_UNIFIED_MAXIMUM, AURA_GPU_UNIFIED_MAXIMUM,
      AURA_GPU_UNIFIED_MAXIMUM, 0x400000ULL, 0x400000ULL, 0ULL
    }
  }
};

STATIC CONST EFI_GUID  mGenericGpuDsdGuid = AURA_ACPI_DSD_PROPERTIES_GUID_INIT;

#pragma pack(push, 1)
typedef struct {
  UINT64  Phys;
  UINT64  Virt;
  UINT64  Remap;
  UINT32  Size;
  UINT32  Flags;
} AURA_GEN_ADT_SEG_RANGE;
#pragma pack(pop)

typedef struct {
  UINT64   Base;
  UINT64   Size;
  BOOLEAN  Cacheable;
} AURA_GEN_WINDOW;

// Match the T6050 SGX compatible list in Glass (AppleAdtGpuIdentityCallback).
// Bound each token by the property length, including a final unterminated token.
STATIC
CHAR8
T6050GpuVariant (
  VOID
  )
{
  CONST CHAR8  *List;
  UINTN        Size;
  UINTN        Start;
  UINTN        End;
  UINTN        Length;
  CHAR8        Variant;

  Size    = 0U;
  List    = dt_get_prop ("/arm-io/sgx", "compatible", &Size);
  Variant = 0;
  for (Start = 0; (List != NULL) && (Start < Size); Start = End + 1U) {
    for (End = Start; (End < Size) && (List[End] != 0); ++End) {
    }

    Length = End - Start;
    if (((Length == sizeof ("gpu,t6050c") - 1U) &&
         (CompareMem (List + Start, "gpu,t6050", Length - 1U) == 0)) ||
        ((Length == sizeof ("gpu,g17c") - 1U) &&
         (CompareMem (List + Start, "gpu,g17", Length - 1U) == 0))) {
      switch (List[End - 1U]) {
        case 'd':
          return 'd';
        case 'c':
          Variant = 'c';
          break;
        case 's':
          if (Variant == 0) {
            Variant = 's';
          }

          break;
      }
    }
  }

  return Variant;
}

STATIC
BOOLEAN
SelectGenericGpuSocInfo (
  IN  UINT32       ChipId,
  IN  UINT32       BoardId,
  IN  BOOLEAN      HasBoardId,
  OUT CONST CHAR8  **CidOut,
  OUT UINT32       *OasBitsOut
  )
{
  UINT32  DieCount    = 1U;
  UINT32  GpuClusters = 0U;
  CHAR8   Variant;

  (VOID)AuraDtReadU32 ("/arm-io", "die-count", &DieCount);
  (VOID)AuraDtReadU32 ("/arm-io/sgx", "gpu-num-clusters", &GpuClusters);

  switch (ChipId) {
    case 0x8103U: *CidOut = "AURA8101"; *OasBitsOut = 40U; return TRUE;
    case 0x8112U: *CidOut = "AURA8112"; *OasBitsOut = 40U; return TRUE;
    case 0x6000U: *CidOut = "AURA6000"; *OasBitsOut = 42U; return TRUE;
    case 0x6001U: *CidOut = "AURA6001"; *OasBitsOut = 42U; return TRUE;
    case 0x6002U: *CidOut = "AURA6002"; *OasBitsOut = 42U; return TRUE;
    case 0x6020U: *CidOut = "AURA6020"; *OasBitsOut = 42U; return TRUE;
    case 0x6021U: *CidOut = "AURA6021"; *OasBitsOut = 42U; return TRUE;
    case 0x6022U: *CidOut = "AURA6022"; *OasBitsOut = 42U; return TRUE;
    case 0x8122U: *CidOut = "AURA8122"; *OasBitsOut = 42U; return TRUE;
    case 0x6030U: *CidOut = "AURA6030"; *OasBitsOut = 42U; return TRUE;
    case 0x6031U:
    case 0x6034U: *CidOut = "AURA6031"; *OasBitsOut = 42U; return TRUE;
    case 0x6032U:
      /* T6032 (M3 Ultra) is explicitly refused. */
      return FALSE;
    case 0x8132U: *CidOut = "AURA8132"; *OasBitsOut = 42U; return TRUE;
    case 0x6040U: *CidOut = "AURA6040"; *OasBitsOut = 42U; return TRUE;
    case 0x6041U: *CidOut = "AURA6041"; *OasBitsOut = 42U; return TRUE;
    case 0x8140U: *CidOut = "AURA8140"; *OasBitsOut = 42U; return TRUE;
    case 0x8142U:
      *CidOut     = (HasBoardId && (BoardId == 0x22U)) ? "AURA8174" : "AURA8171";
      *OasBitsOut = 42U;
      return TRUE;
    case 0x6050U:
      // T6050 SGX exposes one perf-state table per cluster (Aura kboot_gpu.c).
      // Some live trees omit gpu-num-clusters. Keep explicit topology first.
      Variant = T6050GpuVariant ();
      if ((GpuClusters == 0U) && (Variant == 0)) {
        UINT32  Tables;

        if (AuraDtReadU32 ("/arm-io/sgx", "perf-state-table-count", &Tables) &&
            ((Tables == 2U) || (Tables == 4U) || (Tables == 8U))) {
          GpuClusters = Tables;
        }
      }
      if ((Variant == 'd') || (DieCount >= 2U) || (GpuClusters >= 8U)) {
        *CidOut = "AURA6052";
      } else if ((Variant == 'c') || (GpuClusters >= 4U)) {
        *CidOut = "AURA6051";
      } else {
        *CidOut = "AURA6050";
      }
      *OasBitsOut = 42U;
      return TRUE;
    case 0x8152U: *CidOut = "AURA8151"; *OasBitsOut = 42U; return TRUE;
    default:
      return FALSE;
  }
}

STATIC
BOOLEAN
ReadValidAscRecvIrq (
  IN  dt_node_t  *Node,
  OUT UINT32     *IrqOut
  )
{
  return AuraDtReadValidAscRecvIrq (Node, IrqOut);
}

STATIC
BOOLEAN
BoardGpuPcdEnabled (
  IN AURA_BOARD_GPU_PCD_ID  PcdId
  )
{
  switch (PcdId) {
    case AuraBoardGpuPcdNone:  return TRUE;
    case AuraBoardGpuPcdJ313:  return FixedPcdGetBool (PcdAppleJ313UnifiedDisplay);
    case AuraBoardGpuPcdJ516c: return FixedPcdGetBool (PcdAppleJ516cUnifiedDisplay);
    default:                   return FALSE;
  }
}

BOOLEAN
AuraBoardGpuTableAdmitted (
  IN OUT EFI_ACPI_DESCRIPTION_HEADER  *Table,
  IN     UINTN                        Size
  )
{
  CONST AURA_STATIC_GPU_BOARD  *Board          = NULL;
  BOOLEAN                      UnifiedSelected;
  BOOLEAN                      ChipMatched     = FALSE;
  CONST CHAR8                  *Hid;
  UINT32                       Chip            = 0;
  UINT32                       BoardId         = 0;
  dt_node_t                    *SgxNode;
  AURA_GEN_ADT_SEG_RANGE       Seg[3];
  UINT64                       Base[AURA_STATIC_GPU_MAX_REGIONS];
  UINT64                       Length[AURA_STATIC_GPU_MAX_REGIONS];
  CONST CHAR8                  *MissingSuffix;
  UINTN                        Index;
  UINTN                        FailedIndex     = 0;

  if (!AuraAcpiTableHeaderValid (Table, Size)) {
    return FALSE;
  }

  if (AuraClassifyStaticGpuDisplayTable (Table) != AuraGpuDisplayTableBoardUnifiedGpu) {
    return TRUE;
  }

  for (Index = 0; Index < ARRAY_SIZE (mStaticGpuBoards); Index++) {
    if (CompareMem (&Table->OemTableId, mStaticGpuBoards[Index].UnifiedOemId, 8) == 0) {
      Board = &mStaticGpuBoards[Index];
      break;
    }
  }

  if (Board == NULL) {
    return TRUE;
  }

  Hid = Board->UnifiedHid;

  if (!BoardGpuPcdEnabled (Board->PcdId)) {
    DEBUG ((DEBUG_INFO, "Aura %a GPU: board PCD disabled; withholding %a\n", Board->Name, Hid));
    return FALSE;
  }

  UnifiedSelected = AuraDtReadUnifiedMarker () &&
                    (AuraDtGetDcpNode () != NULL) &&
                    (dt_get ("/arm-io/disp0") != NULL);

  if (!UnifiedSelected) {
    DEBUG ((DEBUG_INFO, "Aura %a GPU: unified marker or dcp/disp0 absent; withholding %a\n", Board->Name, Hid));
    return FALSE;
  }

  if (!AuraDtReadU32 ("/chosen", "chip-id", &Chip) ||
      (((Board->Flags & AURA_BOARD_GPU_FLAG_REQUIRE_BOARD_ID) != 0U) &&
       !AuraDtReadU32 ("/chosen", "board-id", &BoardId)))
  {
    DEBUG ((DEBUG_WARN, "Aura %a GPU: chip/board id missing; withholding %a\n", Board->Name, Hid));
    return FALSE;
  }

  for (Index = 0; Index < Board->ChipCount; Index++) {
    if (Chip == Board->ChipIds[Index]) {
      ChipMatched = TRUE;
      break;
    }
  }

  if (!ChipMatched) {
    DEBUG ((DEBUG_WARN, "Aura %a GPU: chip/board mismatch (0x%x/0x%x); withholding %a\n",
            Board->Name, Chip, BoardId, Hid));
    return FALSE;
  }

  SgxNode = dt_get ("/arm-io/sgx");
  if ((SgxNode == NULL) ||
      (dt_get ("/arm-io/gfx-asc") == NULL) ||
      (((Board->Flags & AURA_BOARD_GPU_FLAG_DUAL_ASC) != 0U) &&
       (dt_get ("/arm-io/gfx1-asc") == NULL)) ||
      (((Board->Flags & AURA_BOARD_GPU_FLAG_REQUIRE_IOP_NUB) != 0U) &&
       (dt_get ("/arm-io/gfx-asc/iop-gfx-nub") == NULL)))
  {
    DEBUG ((DEBUG_WARN, "Aura %a GPU: missing required GPU ADT nodes; withholding %a\n", Board->Name, Hid));
    return FALSE;
  }

  ZeroMem (Seg, sizeof (Seg));
  if ((Board->Flags & AURA_BOARD_GPU_FLAG_SEGMENT_TEXT) != 0U) {
    CONST VOID  *SegProp;
    UINTN       SegLen = 0;

    SegProp = dt_get_prop ("/arm-io/gfx-asc", "segment-ranges", &SegLen);
    if ((SegProp == NULL) || (SegLen < sizeof (Seg))) {
      DEBUG ((DEBUG_WARN, "Aura %a GPU: /arm-io/gfx-asc segment-ranges missing or short (%u bytes)\n",
              Board->Name, (UINT32)SegLen));
      return FALSE;
    }

    CopyMem (Seg, SegProp, sizeof (Seg));

    if ((Board->Flags & AURA_BOARD_GPU_FLAG_STRICT_SEGMENTS) != 0U) {
      CONST VOID  *RwProp;
      UINTN       RwLen  = 0;
      UINT64      RwSize = 0;

      for (Index = 0; Index < 3U; Index++) {
        if ((Seg[Index].Phys == 0ULL) ||
            (Seg[Index].Phys != Seg[Index].Remap) ||
            (Seg[Index].Size == 0U))
        {
          DEBUG ((DEBUG_WARN, "Aura %a GPU: /arm-io/gfx-asc segment %u invalid; withholding %a\n",
                  Board->Name, (UINT32)Index, Hid));
          return FALSE;
        }
      }

      RwProp = dt_prop (SgxNode, "gfx-data-shared-rw-size", &RwLen);
      if ((RwProp != NULL) && (RwLen == sizeof (RwSize))) {
        CopyMem (&RwSize, RwProp, sizeof (RwSize));
        if (RwSize != 0ULL) {
          DEBUG ((DEBUG_WARN, "Aura %a GPU: non-zero gfx-data-shared-rw (0x%lx); withholding %a\n",
                  Board->Name, RwSize, Hid));
          return FALSE;
        }
      }
    }
  }

  ZeroMem (Base, sizeof (Base));
  ZeroMem (Length, sizeof (Length));

  for (Index = 0; Index < Board->RegionCount; Index++) {
    if (Board->RegionNames[Index] == NULL) {
      Base[Index]   = Seg[0].Phys;
      Length[Index] = (UINT64)Seg[0].Size;
    } else {
      MissingSuffix = NULL;
      if (!AuraGpuReadSgxRegion (Board->RegionNames[Index], &Base[Index], &Length[Index], &MissingSuffix)) {
        DEBUG ((DEBUG_WARN, "Aura %a GPU: missing /arm-io/sgx/%a%a; withholding %a\n",
                Board->Name, Board->RegionNames[Index],
                (MissingSuffix != NULL) ? MissingSuffix : "", Hid));
        return FALSE;
      }
    }

    if ((Board->Flags & AURA_BOARD_GPU_FLAG_STRICT_SEGMENTS) != 0U) {
      if ((Index == 5U) &&
          ((Base[Index] != Seg[1].Phys) || (Length[Index] != (UINT64)Seg[1].Size)))
      {
        DEBUG ((DEBUG_WARN, "Aura %a GPU: gfx-data disagrees with segment-ranges[1]; withholding %a\n",
                Board->Name, Hid));
        return FALSE;
      }

      if ((Index == 6U) &&
          ((Base[Index] != Seg[2].Phys) || (Length[Index] != (UINT64)Seg[2].Size) ||
           (Seg[2].Phys != Seg[1].Phys + (UINT64)Seg[1].Size)))
      {
        DEBUG ((DEBUG_WARN, "Aura %a GPU: gfx-data-shared-ro disagrees with segment-ranges[2]; withholding %a\n",
                Board->Name, Hid));
        return FALSE;
      }
    }
  }

  if (!AuraGpuValidateAndPatchCarveouts (
         Table,
         Base,
         Length,
         Board->MinLength,
         Board->MaxLength,
         Board->RegionCount,
         Board->DramBase,
         Board->PhysLimit,
         Board->PlaceholderBase,
         &FailedIndex
         ))
  {
    DEBUG ((
      DEBUG_WARN,
      "Aura %a GPU: region %u (0x%lx + 0x%lx) failed validation or patch; withholding %a\n",
      Board->Name,
      (UINT32)FailedIndex,
      Base[FailedIndex],
      Length[FailedIndex],
      Hid
      ));
    return FALSE;
  }

  DEBUG ((
    DEBUG_INIT | DEBUG_INFO,
    "Aura %a GPU: %a admitted (handoff=0x%lx ttbat=0x%lx pt=0x%lx l2=0x%lx r4=0x%lx+0x%lx r5=0x%lx+0x%lx)\n",
    Board->Name, Hid, Base[0], Base[1], Base[2], Base[3], Base[4], Length[4], Base[5], Length[5]
    ));
  return TRUE;
}

EFI_STATUS
AuraInstallGenericGpuTable (
  IN EFI_ACPI_TABLE_PROTOCOL  *AcpiTable
  )
{
  UINT32                       ChipId    = 0;
  UINT32                       BoardId   = 0;
  BOOLEAN                      HasBoardId;
  CONST CHAR8                  *SocCid = NULL;
  UINT32                       OasBits = 42U;
  UINT64                       DramMin;
  UINT64                       DramLimit;
  dt_node_t                    *Sgx, *GfxAsc, *Gfx1Asc, *Disp0, *Dcp, *DartDisp0, *DartDcp;
  BOOLEAN                      SingleAsc;
  UINTN                        MmioCount;
  AURA_GEN_WINDOW              Win[AURA_GEN_GPU_TOTAL_WINDOWS];
  UINT32                       Irqs[3];
  UINTN                        IrqCount = 0;
  UINTN                        i, j;
  AML_ROOT_NODE_HANDLE         Root = NULL;
  AML_OBJECT_NODE_HANDLE       Scope = NULL;
  AML_OBJECT_NODE_HANDLE       Dev = NULL;
  AML_OBJECT_NODE_HANDLE       Crs = NULL;
  AML_OBJECT_NODE_HANDLE       Dsd = NULL;
  AML_OBJECT_NODE_HANDLE       DsdPkg = NULL;
  EFI_ACPI_DESCRIPTION_HEADER  *Table = NULL;
  UINTN                        TableHandle = 0;
  EFI_STATUS                   Status;

  if (AcpiTable == NULL) {
    return EFI_INVALID_PARAMETER;
  }

  /* Gate generic fallback on /chosen/AURA_GENERIC_UNIFIED_DISPLAY_MARKER == 1. */
  if (!AuraDtReadUnifiedMarker ()) {
    return EFI_NOT_FOUND;
  }

  if (!AuraDtReadU32 ("/chosen", "chip-id", &ChipId)) {
    return EFI_NOT_FOUND;
  }
  HasBoardId = AuraDtReadU32 ("/chosen", "board-id", &BoardId);

  if (!SelectGenericGpuSocInfo (ChipId, BoardId, HasBoardId, &SocCid, &OasBits)) {
    DEBUG ((DEBUG_WARN, "Aura Generic GPU: unsupported or refused chip-id 0x%x; withholding AURAAGX0\n", ChipId));
    return EFI_NOT_FOUND;
  }

  Sgx       = dt_get ("/arm-io/sgx");
  GfxAsc    = dt_get ("/arm-io/gfx-asc");
  Gfx1Asc   = dt_get ("/arm-io/gfx1-asc");
  Disp0     = dt_get ("/arm-io/disp0");
  Dcp       = AuraDtGetDcpNode ();
  DartDisp0 = dt_get ("/arm-io/dart-disp0");
  DartDcp   = dt_get ("/arm-io/dart-dcp");
  if ((Sgx == NULL) || (GfxAsc == NULL) || (Disp0 == NULL) ||
      (Dcp == NULL) || (DartDisp0 == NULL) || (DartDcp == NULL))
  {
    DEBUG ((DEBUG_WARN, "Aura Generic GPU: missing required GPU/display ADT nodes; withholding AURAAGX0\n"));
    return EFI_NOT_FOUND;
  }

  SingleAsc = (Gfx1Asc == NULL);
  MmioCount = SingleAsc ? 2U : 3U;
  DramMin   = (OasBits <= 40U) ? 0x800000000ULL : 0x10000000000ULL;
  DramLimit = (1ULL << OasBits);

  ZeroMem (Win, sizeof (Win));

  /* 1. GPU MMIO windows: [0]=sgx, [1]=gfx-asc, optional [2]=gfx1-asc. */
  if ((dt_node_reg (Sgx, 0, &Win[0].Base, &Win[0].Size) != 0) ||
      (dt_node_reg (GfxAsc, 0, &Win[1].Base, &Win[1].Size) != 0))
  {
    return EFI_NOT_FOUND;
  }
  if (!SingleAsc && (dt_node_reg (Gfx1Asc, 0, &Win[2].Base, &Win[2].Size) != 0)) {
    return EFI_NOT_FOUND;
  }

  /* Clamp sgx MMIO below gfx-asc / gfx1-asc (and <= 32 MiB) so Windows PnP sees
   * pairwise-disjoint 16-KiB-aligned windows. */
  if (Win[0].Size > AURA_GEN_GPU_MMIO_CAP) {
    Win[0].Size = AURA_GEN_GPU_MMIO_CAP;
  }
  for (i = 1U; i < MmioCount; i++) {
    if ((Win[i].Base > Win[0].Base) && (Win[0].Base + Win[0].Size > Win[i].Base)) {
      Win[0].Size = (Win[i].Base - Win[0].Base) & ~(AURA_GPU_PAGE_SIZE - 1ULL);
    }
    if ((Win[i].Size > 0ULL) && ((Win[i].Size & (AURA_GPU_PAGE_SIZE - 1ULL)) != 0ULL)) {
      Win[i].Size = (Win[i].Size + (AURA_GPU_PAGE_SIZE - 1ULL)) & ~(AURA_GPU_PAGE_SIZE - 1ULL);
    }
  }
  Win[0].Size &= ~(AURA_GPU_PAGE_SIZE - 1ULL);

  /* 2. Cacheable GPU iBoot carveouts: [2..8] (single-ASC) or [3..8] (dual-ASC). */
  if (SingleAsc) {
    STATIC CONST CHAR8  *kSingleNames[7] = {
      "gfx-handoff", "gpu-region", "gfx-shared-region", "gfx-shared-l2-region",
      NULL, "gfx-data", "gfx-data-shared-ro"
    };
    CONST VOID              *SegProp;
    UINTN                   SegLen = 0;
    AURA_GEN_ADT_SEG_RANGE  Seg0;

    SegProp = dt_node_prop (GfxAsc, "segment-ranges", &SegLen);
    if ((SegProp == NULL) || (SegLen < sizeof (Seg0))) {
      DEBUG ((DEBUG_WARN, "Aura Generic GPU: /arm-io/gfx-asc segment-ranges missing\n"));
      return EFI_NOT_FOUND;
    }
    CopyMem (&Seg0, SegProp, sizeof (Seg0));

    for (i = 0; i < 7U; i++) {
      UINT64  B = 0, L = 0;
      if (i == 4U) {
        B = Seg0.Phys;
        L = (UINT64)Seg0.Size;
      } else if (!AuraGpuReadSgxRegion (kSingleNames[i], &B, &L, NULL)) {
        return EFI_NOT_FOUND;
      }
      Win[2U + i].Base      = B;
      Win[2U + i].Size      = L;
      Win[2U + i].Cacheable = TRUE;
    }
  } else {
    STATIC CONST CHAR8  *kDualNames[6] = {
      "gfx-handoff", "gpu-region", "gfx-shared-region",
      "gfx-shared-l2-region", "gfx-data", "gfx1-data"
    };
    for (i = 0; i < 6U; i++) {
      UINT64  B = 0, L = 0;
      if (!AuraGpuReadSgxRegion (kDualNames[i], &B, &L, NULL)) {
        return EFI_NOT_FOUND;
      }
      Win[3U + i].Base      = B;
      Win[3U + i].Size      = L;
      Win[3U + i].Cacheable = TRUE;
    }
  }

  /* 3. Display MMIO windows [9..15]:
   *    [9]=disp0 reg[0], [10]=disp0 reg[1], [11]=dart-disp0 reg[0],
   *    [12]=dart-dcp reg[0], [13]=disp0 reg[2], [14]=disp0 reg[3], [15]=disp0 reg[4]. */
  if ((dt_node_reg (Disp0, 0, &Win[9].Base, &Win[9].Size) != 0) ||
      (dt_node_reg (Disp0, 1, &Win[10].Base, &Win[10].Size) != 0) ||
      (dt_node_reg (DartDisp0, 0, &Win[11].Base, &Win[11].Size) != 0) ||
      (dt_node_reg (DartDcp, 0, &Win[12].Base, &Win[12].Size) != 0) ||
      (dt_node_reg (Disp0, 2, &Win[13].Base, &Win[13].Size) != 0))
  {
    return EFI_NOT_FOUND;
  }
  if (dt_node_reg (Disp0, 3, &Win[14].Base, &Win[14].Size) != 0) {
    UINT64  DcpVbar = 0, DcpSz = 0;
    if (dt_node_reg (Dcp, 1, &DcpVbar, &DcpSz) != 0) {
      return EFI_NOT_FOUND;
    }
    Win[14].Base = DcpVbar & ~0x7FFFFFULL;
    Win[14].Size = 0x800000ULL;
  }
  if (dt_node_reg (Disp0, 4, &Win[15].Base, &Win[15].Size) != 0) {
    return EFI_NOT_FOUND;
  }

  /* Clamp disp-0 size below disp-1..4 / dart-disp0 / dart-dcp when disp0 reg[0]
   * spans the entire display subsystem aperture (e.g. 0x4000000 on T603x). */
  for (i = 10U; i < AURA_GEN_GPU_TOTAL_WINDOWS; i++) {
    if ((Win[i].Base > Win[9].Base) && (Win[9].Base + Win[9].Size > Win[i].Base)) {
      Win[9].Size = (Win[i].Base - Win[9].Base) & ~(AURA_GPU_PAGE_SIZE - 1ULL);
    }
  }

  /* 4. Strict validation matching Glass agxw_multi_unified_resources().
   *    Validate the cacheable carveout slice through the shared
   *    AuraGpuValidateCarveouts() helper, then enforce alignment, MMIO size
   *    caps, RAM-disjointness, and pairwise disjointness across all 16 windows. */
  {
    UINT64  CarveBase[AURA_STATIC_GPU_MAX_REGIONS];
    UINT64  CarveLen[AURA_STATIC_GPU_MAX_REGIONS];
    UINT64  CarveMin[AURA_STATIC_GPU_MAX_REGIONS];
    UINT64  CarveMax[AURA_STATIC_GPU_MAX_REGIONS];
    UINTN   CarveCount  = 9U - MmioCount;
    UINTN   FailedIndex = 0U;

    for (i = 0; i < CarveCount; i++) {
      CarveBase[i] = Win[MmioCount + i].Base;
      CarveLen[i]  = Win[MmioCount + i].Size;
      CarveMin[i]  = AURA_GPU_PAGE_SIZE;
      CarveMax[i]  = (i < 4U) ? AURA_GEN_GPU_CARVEOUT_MAX_LO : AURA_GEN_GPU_CARVEOUT_MAX_FW;
    }

    if (!AuraGpuValidateCarveouts (
           CarveBase,
           CarveLen,
           CarveMin,
           CarveMax,
           CarveCount,
           DramMin,
           DramLimit,
           &FailedIndex
           ))
    {
      DEBUG ((
        DEBUG_WARN,
        "Aura Generic GPU: carveout %u (0x%lx + 0x%lx) failed validation; withholding AURAAGX0\n",
        (UINT32)FailedIndex, CarveBase[FailedIndex], CarveLen[FailedIndex]
        ));
      return EFI_NOT_FOUND;
    }
  }

  for (i = 0; i < AURA_GEN_GPU_TOTAL_WINDOWS; i++) {
    if (!Win[i].Cacheable) {
      if ((Win[i].Size == 0ULL) ||
          (Win[i].Base > MAX_UINT64 - Win[i].Size) ||
          (((Win[i].Base | Win[i].Size) & (AURA_GPU_PAGE_SIZE - 1ULL)) != 0ULL) ||
          (Win[i].Size > (64ULL << 20)) ||
          AuraAcpiOverlapsSystemMemory (Win[i].Base, Win[i].Size))
      {
        DEBUG ((
          DEBUG_WARN,
          "Aura Generic GPU: window %u (0x%lx + 0x%lx) failed alignment, size, or RAM-disjoint check; withholding AURAAGX0\n",
          (UINT32)i, Win[i].Base, Win[i].Size
          ));
        return EFI_NOT_FOUND;
      }
    }

    for (j = 0; j < i; j++) {
      if (AuraRangesOverlap (Win[i].Base, Win[i].Size, Win[j].Base, Win[j].Size)) {
        DEBUG ((
          DEBUG_WARN,
          "Aura Generic GPU: windows %u and %u overlap; withholding AURAAGX0\n",
          (UINT32)j, (UINT32)i
          ));
        return EFI_NOT_FOUND;
      }
    }
  }

  /* 5. Collect optional <1020 ASC recv-not-empty IRQs (polling works when omitted). */
  if (ReadValidAscRecvIrq (GfxAsc, &Irqs[IrqCount])) {
    IrqCount++;
  }
  if (!SingleAsc && (IrqCount < 3U) && ReadValidAscRecvIrq (Gfx1Asc, &Irqs[IrqCount])) {
    IrqCount++;
  }
  if ((IrqCount < (SingleAsc ? 2U : 3U)) && ReadValidAscRecvIrq (Dcp, &Irqs[IrqCount])) {
    IrqCount++;
  }
  /* T6050 (J714s): native AIC3 IRQs 2798/2802/1044 are >= 1020; use Aura's
   * aliased GSIVs (968 -> 2798, 969 -> 2802, 975 -> 1044). */
  if ((ChipId == 0x6050U) && !SingleAsc && (IrqCount == 0U)) {
    Irqs[0]  = 968U;
    Irqs[1]  = 969U;
    Irqs[2]  = 975U;
    IrqCount = 3U;
  }

  /* 6. Serialize AML SSDT (\_SB.GPU0, _HID "AURAAGX0", _CID SocCid). */
  Status = AmlCodeGenDefinitionBlock ("SSDT", "AURORA", "AURAGPU0", 1, &Root);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenScope ("\\_SB_", Root, &Scope);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenDevice ("GPU0", Scope, &Dev);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenNameString ("_HID", "AURAAGX0", Dev, NULL);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenNameString ("_CID", SocCid, Dev, NULL);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenNameInteger ("_UID", 0, Dev, NULL);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenNameInteger ("_CCA", 1, Dev, NULL);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenNameInteger ("_STA", 0x0F, Dev, NULL);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlCodeGenNameResourceTemplate ("_CRS", Dev, &Crs);
  if (EFI_ERROR (Status)) { goto Done; }

  for (i = 0; i < AURA_GEN_GPU_TOTAL_WINDOWS; i++) {
    Status = AuraAmlAddQWordMemory (Crs, Win[i].Base, Win[i].Size, Win[i].Cacheable, TRUE);
    if (EFI_ERROR (Status)) { goto Done; }
  }
  for (i = 0; i < IrqCount; i++) {
    UINT32  Vec = Irqs[i];
    Status = AmlCodeGenRdInterrupt (TRUE, FALSE, FALSE, FALSE, &Vec, 1, Crs, NULL);
    if (EFI_ERROR (Status)) { goto Done; }
  }

  Status = AmlCodeGenNamePackage ("_DSD", Dev, &Dsd);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlAddDeviceDataDescriptorPackage (&mGenericGpuDsdGuid, Dsd, &DsdPkg);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlAddNameIntegerPackage ("aura,chip-id", ChipId, DsdPkg);
  if (EFI_ERROR (Status)) { goto Done; }
  if (HasBoardId) {
    Status = AmlAddNameIntegerPackage ("aura,board-id", BoardId, DsdPkg);
    if (EFI_ERROR (Status)) { goto Done; }
  }
  Status = AmlAddNameIntegerPackage ("aura,single-asc", SingleAsc ? 1U : 0U, DsdPkg);
  if (EFI_ERROR (Status)) { goto Done; }
  Status = AmlAddNameIntegerPackage ("aura,oas-bits", OasBits, DsdPkg);
  if (EFI_ERROR (Status)) { goto Done; }

  Status = AmlSerializeDefinitionBlock (Root, &Table);
  if (EFI_ERROR (Status)) { goto Done; }

  Status = AcpiTable->InstallAcpiTable (AcpiTable, Table, Table->Length, &TableHandle);
  if (!EFI_ERROR (Status)) {
    DEBUG ((
      DEBUG_INIT | DEBUG_INFO,
      "Aura Generic GPU: AURAAGX0 (_CID %a) published from live ADT (chip=0x%x board=0x%x single_asc=%u irqs=%u)\n",
      SocCid, ChipId, BoardId, SingleAsc ? 1U : 0U, (UINT32)IrqCount
      ));
  }

Done:
  if (Table != NULL) { FreePool (Table); }
  if (Root != NULL) { AmlDeleteTree (Root); }
  return Status;
}
