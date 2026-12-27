/* SPDX-License-Identifier: MIT */
/*
 * Shared header-only helpers for dynamic ACPI SSDT QWordMemory descriptor
 * patching and ADT/GCD carveout validation (used by GPU/Display device
 * admission modules and host E2E harnesses).
 */
#ifndef AURA_ACPI_PATCH_HELPERS_H_
#define AURA_ACPI_PATCH_HELPERS_H_

#include <Uefi.h>
#include <IndustryStandard/Acpi.h>
#include <Library/AppleDTLib.h>
#include <Library/BaseMemoryLib.h>
#include <Library/DxeServicesTableLib.h>
#include <Library/MemoryAllocationLib.h>

#define AURA_GPU_UNIFIED_MAXIMUM         0x1000000ULL
#define AURA_GPU_PAGE_SIZE               0x4000ULL
#define AURA_GPU_PHYS_LIMIT              (1ULL << 42)
#define AURA_GPU_DRAM_BASE               0x10000000000ULL
#define AURA_GPU_UNIFIED_DISPLAY_MARKER  "aura,windows-unified-display-v1"

#define AURA_QWORD_TAG            0x8A
#define AURA_QWORD_LENGTH         0x2B
#define AURA_QWORD_MIN_OFFSET     14
#define AURA_QWORD_MAX_OFFSET     22
#define AURA_QWORD_LEN_OFFSET     38

/* ACPI 6.4 s6.2.5 Device Properties _DSD UUID: daffd814-6eba-4d8c-8a91-bc9bbf4aa301 */
#define AURA_ACPI_DSD_PROPERTIES_GUID_INIT \
  { 0xdaffd814, 0x6eba, 0x4d8c, { 0x8a, 0x91, 0xbc, 0x9b, 0xbf, 0x4a, 0xa3, 0x01 } }

#define AURA_ACPI_DSD_PROPERTIES_UUID_BYTES_INIT \
  { 0x14, 0xD8, 0xFF, 0xDA, 0xBA, 0x6E, 0x8C, 0x4D, \
    0x8A, 0x91, 0xBC, 0x9B, 0xBF, 0x4A, 0xA3, 0x01 }

#if defined (__GNUC__) || defined (__clang__)
#define AURA_ACPI_HELPER_FN  static inline __attribute__ ((unused))
#else
#define AURA_ACPI_HELPER_FN  static inline
#endif

/* Silent (dt_prop, no missing-prop log) exact-width readers for an ADT node. */
AURA_ACPI_HELPER_FN BOOLEAN
AuraDtNodeReadU32 (
  IN  dt_node_t    *Node,
  IN  CONST CHAR8  *Name,
  OUT UINT32       *Value
  )
{
  CONST VOID  *Property;
  UINTN       Length;

  if ((Node == NULL) || (Name == NULL) || (Value == NULL)) {
    return FALSE;
  }

  Length   = 0;
  Property = dt_prop (Node, Name, &Length);
  if ((Property == NULL) || (Length != sizeof (*Value))) {
    return FALSE;
  }

  CopyMem (Value, Property, sizeof (*Value));
  return TRUE;
}

AURA_ACPI_HELPER_FN BOOLEAN
AuraDtNodeReadU64 (
  IN  dt_node_t    *Node,
  IN  CONST CHAR8  *Name,
  OUT UINT64       *Value
  )
{
  CONST VOID  *Property;
  UINTN       Length;

  if ((Node == NULL) || (Name == NULL) || (Value == NULL)) {
    return FALSE;
  }

  Length   = 0;
  Property = dt_prop (Node, Name, &Length);
  if ((Property == NULL) || (Length != sizeof (*Value))) {
    return FALSE;
  }

  CopyMem (Value, Property, sizeof (*Value));
  return TRUE;
}

AURA_ACPI_HELPER_FN BOOLEAN
AuraDtReadChosenU32 (
  IN  CONST CHAR8  *Name,
  OUT UINT32       *Value
  )
{
  return AuraDtNodeReadU32 (dt_get ("/chosen"), Name, Value);
}

AURA_ACPI_HELPER_FN BOOLEAN
AuraDtChosenFlag (
  IN dt_node_t    *Chosen,
  IN CONST CHAR8  *Name
  )
{
  UINT32  Value;

  return (BOOLEAN)(AuraDtNodeReadU32 (Chosen, Name, &Value) && (Value == 1U));
}

AURA_ACPI_HELPER_FN BOOLEAN
AuraDtReadChosenChipId (
  OUT UINT32  *ChipId
  )
{
  return AuraDtReadChosenU32 ("chip-id", ChipId);
}

typedef enum {
  AuraUnifiedMarkerAbsent = 0,
  AuraUnifiedMarkerEnabled,       /* exactly 4 bytes, little-endian u32 == 1 */
  AuraUnifiedMarkerMalformed      /* wrong length or value != 1 */
} AURA_UNIFIED_MARKER_STATE;

/* Single authoritative parser for /chosen/aura,windows-unified-display-v1.
 * Uses dt_prop (never dt_get_prop) so an absent marker never prints a
 * "Missing DeviceTree prop" warning on default boots. */
AURA_ACPI_HELPER_FN AURA_UNIFIED_MARKER_STATE
AuraGpuReadUnifiedMarkerState (
  OUT UINTN   *LengthOut,
  OUT UINT32  *ValueOut
  )
{
  dt_node_t   *Chosen;
  CONST VOID  *Property;
  UINTN       Length;
  UINT32      Value;

  if (LengthOut != NULL) {
    *LengthOut = 0U;
  }

  if (ValueOut != NULL) {
    *ValueOut = 0U;
  }

  Chosen = dt_get ("/chosen");
  if (Chosen == NULL) {
    return AuraUnifiedMarkerAbsent;
  }

  Length   = 0U;
  Property = dt_prop (Chosen, AURA_GPU_UNIFIED_DISPLAY_MARKER, &Length);
  if (Property == NULL) {
    return AuraUnifiedMarkerAbsent;
  }

  if (LengthOut != NULL) {
    *LengthOut = Length;
  }

  if (Length != sizeof (Value)) {
    return AuraUnifiedMarkerMalformed;
  }

  CopyMem (&Value, Property, sizeof (Value));
  if (ValueOut != NULL) {
    *ValueOut = Value;
  }

  return (Value == 1U) ? AuraUnifiedMarkerEnabled : AuraUnifiedMarkerMalformed;
}

/* Read /chosen/aura,windows-unified-display-v1 without logging a missing-prop
 * warning on default boots (uses dt_prop, not dt_get_prop). Returns TRUE only
 * when the property exists, is exactly 4 bytes, and holds little-endian 1. */
AURA_ACPI_HELPER_FN BOOLEAN
AuraDtReadUnifiedMarker (
  VOID
  )
{
  return (BOOLEAN)(AuraGpuReadUnifiedMarkerState (NULL, NULL) == AuraUnifiedMarkerEnabled);
}

AURA_ACPI_HELPER_FN BOOLEAN
AuraDtReadU32 (
  IN  CONST CHAR8  *Node,
  IN  CONST CHAR8  *Name,
  OUT UINT32       *Value
  )
{
  CONST VOID  *Property;
  UINTN      Length;

  Property = dt_get_prop (Node, Name, &Length);
  if ((Property == NULL) || (Length != sizeof (*Value))) {
    return FALSE;
  }

  CopyMem (Value, Property, sizeof (*Value));
  return TRUE;
}

AURA_ACPI_HELPER_FN BOOLEAN
AuraDtReadU64 (
  IN  CONST CHAR8  *Node,
  IN  CONST CHAR8  *Name,
  OUT UINT64       *Value
  )
{
  CONST VOID  *Property;
  UINTN      Length;

  Property = dt_get_prop (Node, Name, &Length);
  if ((Property == NULL) || (Length != sizeof (*Value))) {
    return FALSE;
  }

  CopyMem (Value, Property, sizeof (*Value));
  return TRUE;
}

/* Overflow-safe half-open range overlap predicate [Base1, Base1 + Size1) vs
 * [Base2, Base2 + Size2). Fails closed (returns TRUE) if either range wraps
 * the 64-bit address space. */
AURA_ACPI_HELPER_FN BOOLEAN
AuraRangesOverlap (
  IN UINT64  Base1,
  IN UINT64  Size1,
  IN UINT64  Base2,
  IN UINT64  Size2
  )
{
  UINT64  End1;
  UINT64  End2;

  if ((Size1 == 0ULL) || (Size2 == 0ULL)) {
    return FALSE;
  }

  if ((Base1 > (~0ULL) - (Size1 - 1ULL)) ||
      (Base2 > (~0ULL) - (Size2 - 1ULL)))
  {
    return TRUE;
  }

  End1 = Base1 + (Size1 - 1ULL);
  End2 = Base2 + (Size2 - 1ULL);
  return (BOOLEAN)((Base1 <= End2) && (Base2 <= End1));
}

AURA_ACPI_HELPER_FN BOOLEAN
AuraAcpiOverlapsSystemMemory (
  IN UINT64  Base,
  IN UINT64  Size
  )
{
  EFI_GCD_MEMORY_SPACE_DESCRIPTOR  *Map;
  UINTN                            Count;
  UINTN                            Index;
  BOOLEAN                          Overlap = FALSE;

  if ((Size == 0ULL) || (Base > (~0ULL) - (Size - 1ULL))) {
    return TRUE;
  }

  if (EFI_ERROR (gDS->GetMemorySpaceMap (&Count, &Map))) {
    return TRUE;
  }

  for (Index = 0; Index < Count; Index++) {
    if ((Map[Index].GcdMemoryType != EfiGcdMemoryTypeSystemMemory) &&
        (Map[Index].GcdMemoryType != EfiGcdMemoryTypeMoreReliable) &&
        (Map[Index].GcdMemoryType != EfiGcdMemoryTypePersistent))
    {
      continue;
    }

    if (AuraRangesOverlap (Base, Size, Map[Index].BaseAddress, Map[Index].Length)) {
      Overlap = TRUE;
      break;
    }
  }

  FreePool (Map);
  return Overlap;
}

/* Replace the single QWordMemory descriptor whose minimum matches Placeholder. */
AURA_ACPI_HELPER_FN BOOLEAN
AuraAcpiPatchQwordDescriptor (
  IN OUT UINT8   *Bytes,
  IN     UINTN   Size,
  IN     UINT64  Placeholder,
  IN     UINT64  Base,
  IN     UINT64  Length
  )
{
  UINT64  Value;
  UINT64  Max;
  UINTN   Offset;
  UINTN   Found      = 0;
  UINTN   Descriptor = 0;

  for (Offset = sizeof (EFI_ACPI_DESCRIPTION_HEADER) + AURA_QWORD_MIN_OFFSET;
       Offset + sizeof (UINT64) <= Size; Offset++)
  {
    CopyMem (&Value, Bytes + Offset, sizeof (Value));
    if (Value == Placeholder) {
      Found++;
      Descriptor = Offset - AURA_QWORD_MIN_OFFSET;
    }
  }

  if ((Found != 1) || (Descriptor + 3 + AURA_QWORD_LENGTH > Size) ||
      (Bytes[Descriptor] != AURA_QWORD_TAG) ||
      (Bytes[Descriptor + 1] != AURA_QWORD_LENGTH) ||
      (Bytes[Descriptor + 2] != 0) || (Bytes[Descriptor + 3] != 0))
  {
    return FALSE;
  }

  Max = Base + Length - 1;
  CopyMem (Bytes + Descriptor + AURA_QWORD_MIN_OFFSET, &Base, sizeof (Base));
  CopyMem (Bytes + Descriptor + AURA_QWORD_MAX_OFFSET, &Max, sizeof (Max));
  CopyMem (Bytes + Descriptor + AURA_QWORD_LEN_OFFSET, &Length, sizeof (Length));
  return TRUE;
}

/* Validate iBoot GPU DRAM carveouts: non-zero, 16-KiB aligned, inside
 * [DramBase, PhysLimit), within per-region [MinLength, MaxLength] (MaxLength
 * == 0 disables the per-region ceiling), wholly outside UEFI System Memory,
 * and pairwise disjoint. When non-NULL, *FailedIndex receives the first
 * failing region index. */
AURA_ACPI_HELPER_FN BOOLEAN
AuraGpuValidateCarveouts (
  IN  CONST UINT64  *Base,
  IN  CONST UINT64  *Length,
  IN  CONST UINT64  *MinLength,
  IN  CONST UINT64  *MaxLength,
  IN  UINTN         Count,
  IN  UINT64        DramBase,
  IN  UINT64        PhysLimit,
  OUT UINTN         *FailedIndex
  )
{
  UINTN  Index;
  UINTN  Other;

  for (Index = 0; Index < Count; Index++) {
    if ((Length[Index] == 0ULL) ||
        (((Base[Index] | Length[Index]) & (AURA_GPU_PAGE_SIZE - 1ULL)) != 0ULL) ||
        (Base[Index] < DramBase) || (Base[Index] >= PhysLimit) ||
        (Length[Index] > PhysLimit - Base[Index]) ||
        (Length[Index] < MinLength[Index]) ||
        ((MaxLength[Index] != 0ULL) && (Length[Index] > MaxLength[Index])) ||
        AuraAcpiOverlapsSystemMemory (Base[Index], Length[Index]))
    {
      if (FailedIndex != NULL) {
        *FailedIndex = Index;
      }

      return FALSE;
    }

    for (Other = 0; Other < Index; Other++) {
      if (AuraRangesOverlap (Base[Index], Length[Index], Base[Other], Length[Other])) {
        if (FailedIndex != NULL) {
          *FailedIndex = Index;
        }

        return FALSE;
      }
    }
  }

  return TRUE;
}

/* Validate all carveouts via AuraGpuValidateCarveouts(), then patch the
 * corresponding PlaceholderBase | (Index << 36) QWordMemory descriptors in
 * place. When non-NULL, *FailedIndex receives the failing region index. */
AURA_ACPI_HELPER_FN BOOLEAN
AuraGpuValidateAndPatchCarveouts (
  IN OUT EFI_ACPI_DESCRIPTION_HEADER  *Table,
  IN     CONST UINT64                 *Base,
  IN     CONST UINT64                 *Length,
  IN     CONST UINT64                 *MinLength,
  IN     CONST UINT64                 *MaxLength,
  IN     UINTN                        Count,
  IN     UINT64                       DramBase,
  IN     UINT64                       PhysLimit,
  IN     UINT64                       PlaceholderBase,
  OUT    UINTN                        *FailedIndex
  )
{
  UINTN  Index;

  if (!AuraGpuValidateCarveouts (
         Base,
         Length,
         MinLength,
         MaxLength,
         Count,
         DramBase,
         PhysLimit,
         FailedIndex
         ))
  {
    return FALSE;
  }

  for (Index = 0; Index < Count; Index++) {
    if (!AuraAcpiPatchQwordDescriptor (
           (UINT8 *)Table,
           Table->Length,
           PlaceholderBase | ((UINT64)Index << 36),
           Base[Index],
           Length[Index]
           ))
    {
      if (FailedIndex != NULL) {
        *FailedIndex = Index;
      }

      return FALSE;
    }
  }

  return TRUE;
}

#if defined (AML_LIB_H_) || defined (AURA_ACPI_PATCH_HELPERS_AML)
/* Emit a fixed ResourceConsumer QWordMemory descriptor into CrsNode. */
AURA_ACPI_HELPER_FN EFI_STATUS
AuraAmlAddQWordMemory (
  IN AML_OBJECT_NODE_HANDLE  CrsNode,
  IN UINT64                  Base,
  IN UINT64                  Length,
  IN BOOLEAN                 Cacheable,
  IN BOOLEAN                 IsWritable
  )
{
  if ((Length == 0ULL) || (Base > MAX_UINT64 - (Length - 1ULL))) {
    return EFI_INVALID_PARAMETER;
  }

  return AmlCodeGenRdQWordMemory (
           TRUE,
           TRUE,
           TRUE,
           TRUE,
           Cacheable ? AmlMemoryCacheable : AmlMemoryNonCacheable,
           IsWritable,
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
#endif

#endif /* AURA_ACPI_PATCH_HELPERS_H_ */
