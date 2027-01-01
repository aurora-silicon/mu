/** @file
  Shared Apple Silicon PEI memory initialization, HOB setup, and MMU mapping.

  SoC family packages include this file from Library/MemoryInitPeiLib/MemoryInitPeiLib.c
  after:
    - including their <Library/<SoC>FamilyVirtualMemoryMapDefines.h> (when used)
    - defining MAX_VIRTUAL_MEMORY_MAP_DESCRIPTORS
    - defining APPLE_MEMINIT_MAP_MMIO_RANGES() using MAP_DEVICE_RANGE(Base, Size)
    - optionally defining:
        APPLE_MEMINIT_SOC_NAME
        APPLE_MEMINIT_WIRELESS_DART_BASE
        APPLE_MEMINIT_ENABLE_AGBP / APPLE_MEMINIT_AGBP_GENERATION /
          APPLE_MEMINIT_AGBP_ALLOW_LOWER_GUEST_BASE
        APPLE_MEMINIT_FD_ALLOC_TYPE
        APPLE_MEMINIT_MTP_BASE_EXPR
        APPLE_MEMINIT_MTP_REQUIRE_ADT_NODE
        APPLE_MEMINIT_MTP_SIZE
        APPLE_MEMINIT_FIXED_ADT_WINDOW_SIZE
        APPLE_MEMINIT_POST_MTP_HOOK(SystemMemoryTop, FdTop, UefiMemoryBase, UefiMemorySize)
        APPLE_MEMINIT_EXTRA_VMAP_HOOK(VirtualMemoryTable, IndexPtr, CacheAttributes)
        APPLE_MEMINIT_CUSTOM_APPENDED_RAMDISK_HOOK(FdTop, SystemMemoryTop, ResourceAttributes)

  Copyright (c) amarioguy (Arminder Singh) 2022.
  Copyright (c) 2026 Aurora Silicon.
  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#include <PiPei.h>

#include <Library/ArmMmuLib.h>
#include <Library/ArmPlatformLib.h>
#include <Library/DebugLib.h>
#include <Library/HobLib.h>
#include <Library/MemoryAllocationLib.h>
#include <Library/PcdLib.h>
#include <Library/IoLib.h>
#include <Library/PrintLib.h>
#include <Library/AppleDTLib.h>

#include <AppendedRamdisk.h>
#include <IndustryStandard/AuraMtpHandoff.h>

#if defined (APPLE_MEMINIT_ENABLE_AGBP) && APPLE_MEMINIT_ENABLE_AGBP
#include <IndustryStandard/GpuBackingPool.h>
#endif

#include <Library/NtasiWirelessReservationLib.h>
#include <IndustryStandard/WirelessHandoff.h>

#ifndef APPLE_MEMINIT_SOC_NAME
#define APPLE_MEMINIT_SOC_NAME  "Apple"
#endif

#ifndef APPLE_MEMINIT_FD_ALLOC_TYPE
#define APPLE_MEMINIT_FD_ALLOC_TYPE  EfiBootServicesData
#endif

#ifndef APPLE_MEMINIT_MTP_BASE_EXPR
#define APPLE_MEMINIT_MTP_BASE_EXPR  FixedPcdGet64 (PcdAppleMtpStagingBase)
#endif

#ifndef APPLE_MEMINIT_MTP_REQUIRE_ADT_NODE
#define APPLE_MEMINIT_MTP_REQUIRE_ADT_NODE  1
#endif

#ifndef APPLE_MEMINIT_MTP_SIZE
#define APPLE_MEMINIT_MTP_SIZE  AURA_J813_MTP_RESERVED_SIZE
#endif

#ifndef APPLE_MEMINIT_FIXED_ADT_WINDOW_SIZE
#define APPLE_MEMINIT_FIXED_ADT_WINDOW_SIZE  0x400000ULL
#endif

#ifndef APPLE_MEMINIT_AGBP_ALLOW_LOWER_GUEST_BASE
#define APPLE_MEMINIT_AGBP_ALLOW_LOWER_GUEST_BASE  0
#endif

#define DDR_ATTRIBUTES_CACHED    ARM_MEMORY_REGION_ATTRIBUTE_WRITE_BACK
#define DDR_ATTRIBUTES_UNCACHED  ARM_MEMORY_REGION_ATTRIBUTE_UNCACHED_UNBUFFERED

#ifndef APPLE_MEMINIT_CUSTOM_APPENDED_RAMDISK_HOOK
STATIC CONST EFI_GUID  mNtasiAppendedRamdiskLocationHobGuid =
  NTASI_APPENDED_RAMDISK_LOCATION_HOB_GUID;
#endif

#if defined (APPLE_MEMINIT_ENABLE_AGBP) && APPLE_MEMINIT_ENABLE_AGBP
STATIC BOOLEAN                    mGpuBackingPoolValid;
STATIC NTASI_GPU_BACKING_POOL_V1  mGpuBackingPool;

STATIC CONST EFI_GUID  mNtasiGpuBackingPoolHobGuid =
  NTASI_GPU_BACKING_POOL_HOB_GUID;

//
// Validate and copy the 128-byte AGBP v1 header at SystemMemoryTop while the
// pre-MMU physical identity view is still available. The 1..4 GiB data extent
// is intentionally not added to the generic virtual-memory map. A missing or
// malformed header leaves the pool withheld and NTAS0024 unpublished; boot
// continues.
//
STATIC VOID
NtasiValidateEarlyGpuBackingPool (
  IN EFI_PHYSICAL_ADDRESS  SystemMemoryBase,
  IN EFI_PHYSICAL_ADDRESS  SystemMemoryTop
  )
{
  CONST struct boot_args           *BootArgs;
  CONST NTASI_GPU_BACKING_POOL_V1  *Header;
  UINT64                           MemSizeActual;
  UINT64                           PhysicalTop;
  UINT64                           GuestBase;
  UINT32                           ChipId;
  UINT8                            Variant;

  mGpuBackingPoolValid = FALSE;
  BootArgs             = (CONST struct boot_args *)(UINTN)FixedPcdGet64 (PcdBootArgsPointer);
  if (BootArgs == NULL) {
    return;
  }

  switch (BootArgs->revision) {
    case 1: MemSizeActual = BootArgs->rv1.mem_size_actual; break;
    case 2: MemSizeActual = BootArgs->rv2.mem_size_actual; break;
    case 3: MemSizeActual = BootArgs->rv3.mem_size_actual; break;
    default: return;
  }

  PhysicalTop = (SystemMemoryBase & ~(SIZE_4GB - 1)) + MemSizeActual;
  if ((SystemMemoryTop > PhysicalTop) ||
      (NTASI_GPU_BACKING_POOL_V1_RESERVATION_SIZE > PhysicalTop - SystemMemoryTop))
  {
    return;
  }

  Header    = (CONST VOID *)(UINTN)SystemMemoryTop;
  ChipId    = FixedPcdGet32 (PcdAppleSocIdentifier);
  Variant   = ((ChipId & 0xFU) == 1U) ? (UINT8)'C' :
              (((ChipId & 0xFU) == 2U) ? (UINT8)'D' : (UINT8)'S');
  GuestBase = SystemMemoryBase;
#if APPLE_MEMINIT_AGBP_ALLOW_LOWER_GUEST_BASE
  if ((Header->GuestMemoryBase <= SystemMemoryBase) &&
      ((Header->GuestMemoryBase & ~(SIZE_4GB - 1)) == (SystemMemoryBase & ~(SIZE_4GB - 1))))
  {
    GuestBase = Header->GuestMemoryBase;
  }
#endif

  if (!NtasiValidateGpuBackingPoolV1 (
         Header,
         SystemMemoryTop,
         GuestBase,
         PhysicalTop,
         ChipId,
         (UINT16)(APPLE_MEMINIT_AGBP_GENERATION),
         Variant
         ))
  {
    DEBUG ((
      DEBUG_ERROR,
      "MemoryInitPeiLib: AGBP v1 header invalid; pool withheld (sig 0x%x base 0x%lx guest 0x%lx/0x%lx top 0x%lx/0x%lx orig 0x%lx)\n",
      Header->Signature,
      Header->ReservationBase,
      Header->GuestMemoryBase,
      SystemMemoryBase,
      Header->PhysicalMemoryTop,
      PhysicalTop,
      Header->OriginalGuestTop
      ));
    return;
  }

  if (((Header->GpuInitdataSize != 0) &&
       ((Header->GpuInitdataBase < Header->ReservationBase + Header->ReservationSize) &&
        (Header->ReservationBase < Header->GpuInitdataBase + Header->GpuInitdataSize))) ||
      ((Header->WirelessSize != 0) &&
       ((Header->WirelessBase < Header->ReservationBase + Header->ReservationSize) &&
        (Header->ReservationBase < Header->WirelessBase + Header->WirelessSize))))
  {
    DEBUG ((DEBUG_ERROR, "MemoryInitPeiLib: AGBP overlaps a fixed handoff; pool withheld\n"));
    return;
  }

  mGpuBackingPool      = *Header;
  mGpuBackingPoolValid = TRUE;
  DEBUG ((
    DEBUG_INFO,
    "MemoryInitPeiLib: authenticated AGBP v1 at 0x%lx/+0x%lx\n",
    mGpuBackingPool.ReservationBase,
    mGpuBackingPool.ReservationSize
    ));
}
#endif

STATIC CONST EFI_GUID  mNtasiWirelessDartReservationHobGuid =
  NTASI_WIRELESS_DART_RESERVATION_HOB_GUID;

STATIC UINT64
NtasiWirelessReadLe64 (
  IN CONST UINT8  *Bytes
  )
{
  UINT64  Value;
  UINTN   Byte;

  Value = 0;
  for (Byte = 0; Byte < sizeof (UINT64); Byte++) {
    Value |= (UINT64)Bytes[Byte] << (8 * Byte);
  }

  return Value;
}

STATIC BOOLEAN
NtasiWirelessContainsAscii (
  IN CONST CHAR8  *Haystack,
  IN UINTN        HaystackLen,
  IN CONST CHAR8  *Needle,
  IN UINTN        NeedleLen
  )
{
  UINTN  Index;
  UINTN  Sub;

  if ((Haystack == NULL) || (Needle == NULL) || (NeedleLen == 0) || (HaystackLen < NeedleLen)) {
    return FALSE;
  }

  for (Index = 0; Index + NeedleLen <= HaystackLen; Index++) {
    if (Haystack[Index] == '\0') {
      break;
    }

    for (Sub = 0; Sub < NeedleLen; Sub++) {
      if (Haystack[Index + Sub] != Needle[Sub]) {
        break;
      }
    }

    if (Sub == NeedleLen) {
      return TRUE;
    }
  }

  return FALSE;
}

//
// Hardware-reserved /chosen/carveout-memory-map entries that must never be
// probed or handed to UEFI/Windows as allocatable system memory (matching
// Aura's mcc.c and kboot_mte.c):
//   - region-id-2:   MCC TrustZone TZ1 carveout (ANS/GPU/Secure)
//   - region-id-4:   MCC TrustZone TZ0 carveout (SEP/Secure Monitor)
//   - region-id-218: Hardware MTE2 tag storage (dram-size / 32 at top of
//                    region-id-24 on MTE2 SoCs such as T8142/T6050/T8152)
//
// Real macOS ADTs also list dozens of XNU/iBoot/Exclave software sub-regions
// inside region-id-24 (usable OS DRAM itself), e.g. region-id-45/46/48/167/
// 186/195/248/353 (~1.9-2.9 GiB total). Under Aura (as under Linux kboot.c),
// macOS SPTM/Exclaves are inactive and those interior region-id-24 entries are
// ordinary OS RAM that must remain allocatable. Real ADTs also carry
// region-id-81 flush against PhysTop which remains mapped in RAM-HIGH.
//
STATIC CONST CHAR8  *CONST mHardwareReservedCarveouts[] = {
  "region-id-2",
  "region-id-4",
  "region-id-218"
};

//
// Avoid probing top-of-DRAM if it overlaps a range Aura unmaps in stage 2
// (mHardwareReservedCarveouts) or any /defaults/pmap-io-ranges entry
// (matching Aura's reserve_nwh2_window() in windows_pcie_t6031.py).
//
STATIC BOOLEAN
NtasiWirelessOverlapsCarveout (
  IN UINT64  CandidateBase,
  IN UINT32  CandidateSize
  )
{
  dt_node_t    *Carveouts;
  dt_node_t    *Defaults;
  CONST UINT8  *Bytes;
  UINTN        Length;
  UINT64       CandidateTop;
  UINT64       Base;
  UINT64       Size;
  UINTN        Index;
  UINTN        Offset;

  if ((CandidateSize == 0) || (CandidateBase > MAX_UINT64 - CandidateSize)) {
    return TRUE;
  }

  CandidateTop = CandidateBase + CandidateSize;

  Carveouts = dt_get ("/chosen/carveout-memory-map");
  if (Carveouts != NULL) {
    for (Index = 0; Index < ARRAY_SIZE (mHardwareReservedCarveouts); Index++) {
      Length = 0;
      Bytes  = dt_prop (Carveouts, mHardwareReservedCarveouts[Index], &Length);
      if (Bytes == NULL) {
        continue;
      }

      if (Length != 2 * sizeof (UINT64)) {
        return TRUE;
      }

      Base = NtasiWirelessReadLe64 (Bytes);
      Size = NtasiWirelessReadLe64 (Bytes + sizeof (UINT64));
      if (Size == 0) {
        continue;
      }

      if (Base > MAX_UINT64 - Size) {
        return TRUE;
      }

      if ((Base < CandidateTop) && (CandidateBase < Base + Size)) {
        return TRUE;
      }
    }
  }

  Defaults = dt_get ("/defaults");
  if (Defaults != NULL) {
    Length = 0;
    Bytes  = dt_prop (Defaults, "pmap-io-ranges", &Length);
    if (Bytes != NULL) {
      if ((Length % 24) != 0) {
        return TRUE;
      }

      for (Offset = 0; Offset < Length; Offset += 24) {
        Base = NtasiWirelessReadLe64 (Bytes + Offset);
        Size = NtasiWirelessReadLe64 (Bytes + Offset + sizeof (UINT64));
        if (Size == 0) {
          continue;
        }

        if (Base > MAX_UINT64 - Size) {
          return TRUE;
        }

        if ((Base < CandidateTop) && (CandidateBase < Base + Size)) {
          return TRUE;
        }
      }
    }
  }

  return FALSE;
}

//
// Probing [PhysTop - 64 KiB, PhysTop) reads above SystemMemoryTop (RAM-HIGH).
// Proxy Aura / m1n1 HV maps RAM-HIGH (less MCC carveouts) and appends
// " on aura hypervisor" / " on m1n1 hypervisor" to /product/product-name.
// Standalone C-native Aura (hv_windows_start) maps ONLY [guest_phys_base,
// mem_top) in Stage 2, never modifies /product/product-name, and inserts
// /chosen/aura,windows-secboot-v1 and /chosen/aura,windows-psci-suspend-v1.
// Reading RAM-HIGH under standalone Aura without an explicit wireless-handoff
// mapping faults with "HV: Unmapped IPA".
//
STATIC BOOLEAN
NtasiWirelessProbeAllowed (
  VOID
  )
{
  STATIC CONST CHAR8  *StandaloneHvMarkers[] = {
    "aura,windows-secboot-v1",
    "aura,windows-psci-suspend-v1",
    "aura,rtc-hvc-v1",
    "aura,rtc-tad-v1",
    "aura,boot-epoch",
    "aura,windows-cpufreq-v1",
    "aura,windows-gpu-fw-v1",
    "aura,windows-n1-v1",
    "aura,windows-s0ix-v1",
    "aura,windows-hiber-write-v1",
    "aura,windows-mtp-disabled",
    "aura,windows-usb-disabled"
  };
  dt_node_t           *Chosen;
  dt_node_t           *Product;
  CONST UINT8         *Bytes;
  CONST CHAR8         *ProductName;
  UINTN               Length;
  UINT32              ExplicitFlag;
  UINTN               Index;

  Chosen = dt_get ("/chosen");
  if (Chosen != NULL) {
    Length = 0;
    Bytes  = dt_prop (Chosen, "aura,windows-wireless-handoff-v2", &Length);
    if ((Bytes != NULL) && (Length == sizeof (UINT32))) {
      ExplicitFlag = (UINT32)Bytes[0] |
                     ((UINT32)Bytes[1] << 8) |
                     ((UINT32)Bytes[2] << 16) |
                     ((UINT32)Bytes[3] << 24);
      if (ExplicitFlag == 1U) {
        return TRUE;
      }
    }
  }

  //
  // Check proxy HV identity before standalone /chosen markers because proxy
  // boots can also populate aura,windows-secboot-v1 / psci-suspend-v1.
  //
  Product = dt_get ("/product");
  if (Product != NULL) {
    Length      = 0;
    ProductName = (CONST CHAR8 *)dt_prop (Product, "product-name", &Length);
    if (NtasiWirelessContainsAscii (ProductName, Length, " hypervisor", 11)) {
      return TRUE;
    }
  }

  if (Chosen != NULL) {
    for (Index = 0; Index < ARRAY_SIZE (StandaloneHvMarkers); Index++) {
      Length = 0;
      if (dt_prop (Chosen, StandaloneHvMarkers[Index], &Length) != NULL) {
        return FALSE;
      }
    }
  }

  return TRUE;
}

//
// Resolve the expected wireless PCIe DART aperture using the same live-ADT
// rule as AcpiPlatformDxe's NtasiInstallWirelessDartTable().
//
STATIC UINT64
NtasiResolveWirelessDartBase (
  VOID
  )
{
  dt_node_t  *DartNode;
  UINT64     AdtBase;
  UINT64     AdtSize;

  DartNode = dt_get ("/arm-io/dart-apcie0");
  if (DartNode != NULL) {
    AdtBase = 0;
    AdtSize = 0;
    if ((dt_node_reg (DartNode, 0, &AdtBase, &AdtSize) == 0) &&
        (AdtBase != 0) && (AdtSize != 0))
    {
      return AdtBase;
    }
  }

#ifdef APPLE_MEMINIT_WIRELESS_DART_BASE
  return APPLE_MEMINIT_WIRELESS_DART_BASE;
#else
  return NTASI_WIRELESS_HANDOFF_V2_DART_BASE;
#endif
}

VOID
BuildMemoryTypeInformationHob (
  VOID
  );

VOID
BuildVirtualMemoryMap (
  OUT ARM_MEMORY_REGION_DESCRIPTOR  **VirtualMemoryMap
  );

STATIC VOID
InitMmu (
  IN ARM_MEMORY_REGION_DESCRIPTOR  *MemoryTable
  )
{
  VOID           *MemoryTranslationTableBase;
  UINTN          MemoryTranslationTableSize;
  RETURN_STATUS  StatusCode;

  DEBUG ((
    DEBUG_INFO,
    "MemoryInitPeiLib: Enabling MMU, Page Table Base: 0x%p, Page Table Size: 0x%p\n",
    &MemoryTranslationTableBase,
    &MemoryTranslationTableSize
    ));
  StatusCode = ArmConfigureMmu (MemoryTable, &MemoryTranslationTableBase, &MemoryTranslationTableSize);
  if (EFI_ERROR (StatusCode)) {
    DEBUG ((DEBUG_ERROR | DEBUG_INFO, "MemoryInitPeiLib: MMU enable failed!! Status: %llx\n", StatusCode));
  }
}

//
// Carve [ReservedRegionBase, +ReservedRegionSize) out of the system memory HOB
// that covers it and describe it as reserved.
//   TRUE  - carved and reserved cleanly
//   FALSE - invalid range, outside system memory, or only partially covered
//
STATIC BOOLEAN
ReserveMemoryRegion (
  IN EFI_PHYSICAL_ADDRESS  ReservedRegionBase,
  IN UINT64                ReservedRegionSize
  )
{
  EFI_RESOURCE_ATTRIBUTE_TYPE  ResourceAttributes;
  EFI_PHYSICAL_ADDRESS         ReservedRegionTop;
  EFI_PHYSICAL_ADDRESS         ResourceTop;
  EFI_PEI_HOB_POINTERS         NextHob;
  UINT64                       ResourceLength;

  if ((ReservedRegionSize == 0) || (ReservedRegionBase > MAX_UINT64 - ReservedRegionSize)) {
    return FALSE;
  }

  ReservedRegionTop = ReservedRegionBase + ReservedRegionSize;

  for (NextHob.Raw = GetHobList ();
       NextHob.Raw != NULL;
       NextHob.Raw = GetNextHob (EFI_HOB_TYPE_RESOURCE_DESCRIPTOR, NextHob.Raw))
  {
    if ((NextHob.ResourceDescriptor->ResourceType == EFI_RESOURCE_SYSTEM_MEMORY) &&
        (ReservedRegionBase >= NextHob.ResourceDescriptor->PhysicalStart) &&
        (ReservedRegionTop <= NextHob.ResourceDescriptor->PhysicalStart +
         NextHob.ResourceDescriptor->ResourceLength))
    {
      ResourceAttributes = NextHob.ResourceDescriptor->ResourceAttribute;
      ResourceLength     = NextHob.ResourceDescriptor->ResourceLength;
      ResourceTop        = NextHob.ResourceDescriptor->PhysicalStart + ResourceLength;

      if (ReservedRegionBase == NextHob.ResourceDescriptor->PhysicalStart) {
        NextHob.ResourceDescriptor->PhysicalStart  += ReservedRegionSize;
        NextHob.ResourceDescriptor->ResourceLength -= ReservedRegionSize;
      } else if ((NextHob.ResourceDescriptor->PhysicalStart +
                  NextHob.ResourceDescriptor->ResourceLength) == ReservedRegionTop)
      {
        NextHob.ResourceDescriptor->ResourceLength -= ReservedRegionSize;
      } else {
        NextHob.ResourceDescriptor->ResourceLength =
          ReservedRegionBase - NextHob.ResourceDescriptor->PhysicalStart;

        BuildResourceDescriptorHob (
          EFI_RESOURCE_SYSTEM_MEMORY,
          ResourceAttributes,
          ReservedRegionTop,
          ResourceTop - ReservedRegionTop
          );
      }

      BuildResourceDescriptorHob (
        EFI_RESOURCE_MEMORY_RESERVED,
        0,
        ReservedRegionBase,
        ReservedRegionSize
        );
      return TRUE;
    }

    NextHob.Raw = GET_NEXT_HOB (NextHob);
  }

  for (NextHob.Raw = GetHobList ();
       NextHob.Raw != NULL;
       NextHob.Raw = GetNextHob (EFI_HOB_TYPE_RESOURCE_DESCRIPTOR, NextHob.Raw))
  {
    if ((NextHob.ResourceDescriptor->ResourceType == EFI_RESOURCE_SYSTEM_MEMORY) &&
        (ReservedRegionBase < NextHob.ResourceDescriptor->PhysicalStart +
         NextHob.ResourceDescriptor->ResourceLength) &&
        (NextHob.ResourceDescriptor->PhysicalStart < ReservedRegionTop))
    {
      DEBUG ((
        DEBUG_ERROR,
        "MemoryInitPeiLib: cannot reserve 0x%lx..0x%lx: system memory 0x%lx..0x%lx covers it only in part\n",
        ReservedRegionBase,
        ReservedRegionTop,
        NextHob.ResourceDescriptor->PhysicalStart,
        NextHob.ResourceDescriptor->PhysicalStart + NextHob.ResourceDescriptor->ResourceLength
        ));
      return FALSE;
    }

    NextHob.Raw = GET_NEXT_HOB (NextHob);
  }

  DEBUG ((
    DEBUG_WARN,
    "MemoryInitPeiLib: 0x%lx..0x%lx is outside system memory; nothing to reserve\n",
    ReservedRegionBase,
    ReservedRegionTop
    ));
  return FALSE;
}

//
// EarlySetup's fixed boot_args and ADT copies remain live throughout DXE and
// must stay EFI_RESOURCE_MEMORY_RESERVED so Windows/Hyper-V never allocates
// over them.
//
STATIC EFI_STATUS
ReserveBootHandoff (
  IN EFI_PHYSICAL_ADDRESS  SystemMemoryTop,
  IN EFI_PHYSICAL_ADDRESS  FdTop,
  IN EFI_PHYSICAL_ADDRESS  UefiMemoryBase,
  IN UINT64                UefiMemorySize
  )
{
  CONST struct boot_args  *BootArgs;
  UINT64                  Base;
  UINT64                  AdtBase;
  UINT64                  ExactTop;
  UINT64                  ExactSize;
  UINT64                  Top;
  UINT64                  Window;
  BOOLEAN                 Reserved;

  Base    = FixedPcdGet64 (PcdBootArgsPointer);
  AdtBase = FixedPcdGet64 (PcdAdtPointer);
  if ((SystemMemoryTop < PcdGet64 (PcdSystemMemoryBase)) ||
      (Base < PcdGet64 (PcdSystemMemoryBase)) || (Base >= SystemMemoryTop) ||
      ((Base & EFI_PAGE_MASK) != 0) || ((AdtBase & EFI_PAGE_MASK) != 0) ||
      (SystemMemoryTop - Base < sizeof (*BootArgs)) ||
      (AdtBase < Base + sizeof (*BootArgs)) || (AdtBase >= SystemMemoryTop))
  {
    return EFI_COMPROMISED_DATA;
  }

  BootArgs = (CONST struct boot_args *)(UINTN)Base;
  if ((BootArgs->devtree_size == 0) || (BootArgs->devtree_size > 0x400000) ||
      ((UINT64)BootArgs->devtree_size > SystemMemoryTop - AdtBase) ||
      (AdtBase > MAX_UINT64 - BootArgs->devtree_size - EFI_PAGE_MASK))
  {
    return EFI_COMPROMISED_DATA;
  }

  ExactTop  = ALIGN_VALUE (AdtBase + BootArgs->devtree_size, EFI_PAGE_SIZE);
  ExactSize = ExactTop - Base;
  if ((ExactTop > SystemMemoryTop) || (ExactSize > MAX_UINT32) ||
      ((Base < FdTop) && (PcdGet64 (PcdFdBaseAddress) < ExactTop)) ||
      (UefiMemorySize > MAX_UINT64 - UefiMemoryBase) ||
      ((Base < UefiMemoryBase + UefiMemorySize) && (UefiMemoryBase < ExactTop)))
  {
    DEBUG ((DEBUG_ERROR, "MemoryInitPeiLib: copied boot handoff conflicts with reserved memory\n"));
    return EFI_COMPROMISED_DATA;
  }

  Top      = ExactTop;
  Reserved = FALSE;
  Window   = (UINT64)(APPLE_MEMINIT_FIXED_ADT_WINDOW_SIZE);
  // Reserve the full fixed ADT contract window (default 4 MiB) when page-aligned,
  // below SystemMemoryTop, disjoint from the FD and UEFI regions, and free of any
  // already-carved HOB (such as an appended ramdisk or carveout) so a 4 KiB
  // devtree_size change across cold boots does not shift the EfiReservedMemoryType
  // descriptor (Windows S4 hibernation contract).
  if ((Window != 0ULL) && ((Window & EFI_PAGE_MASK) == 0ULL) &&
      (AdtBase <= MAX_UINT64 - Window))
  {
    EFI_PHYSICAL_ADDRESS  FixedTop;

    FixedTop = AdtBase + Window;
    if ((FixedTop > ExactTop) && (FixedTop <= SystemMemoryTop) &&
        ((FixedTop - Base) <= MAX_UINT32) &&
        !((Base < FdTop) && (PcdGet64 (PcdFdBaseAddress) < FixedTop)) &&
        !((Base < UefiMemoryBase + UefiMemorySize) && (UefiMemoryBase < FixedTop)) &&
        ReserveMemoryRegion (Base, FixedTop - Base))
    {
      Top      = FixedTop;
      Reserved = TRUE;
    }
  }

  if (!Reserved && !ReserveMemoryRegion (Base, ExactSize)) {
    DEBUG ((DEBUG_ERROR, "MemoryInitPeiLib: copied boot handoff conflicts with reserved memory\n"));
    return EFI_COMPROMISED_DATA;
  }

  (VOID)Top;
  DEBUG ((DEBUG_INFO, "MemoryInitPeiLib: reserved copied boot handoff 0x%lx..0x%lx\n", Base, Top));
  return EFI_SUCCESS;
}

//
// Reserve the MTP carveout at APPLE_MEMINIT_MTP_BASE_EXPR (size
// APPLE_MEMINIT_MTP_SIZE) when configured, not disabled by Aura
// (/chosen/aura,windows-mtp-disabled), and (unless disabled by
// APPLE_MEMINIT_MTP_REQUIRE_ADT_NODE == 0) /arm-io/mtp exists in the live ADT.
//
STATIC EFI_STATUS
ReserveMtpHandoff (
  IN EFI_PHYSICAL_ADDRESS  SystemMemoryTop,
  IN EFI_PHYSICAL_ADDRESS  FdTop,
  IN EFI_PHYSICAL_ADDRESS  UefiMemoryBase,
  IN UINT64                UefiMemorySize
  )
{
  dt_node_t    *Chosen;
  CONST UINT8  *Policy;
  UINTN        PolicySize;
  UINT32       Disabled;
  UINT64       Base;
  UINT64       Top;
  UINT64       SystemMemoryBase;

  Base = (UINT64)(APPLE_MEMINIT_MTP_BASE_EXPR);
  if (Base == 0) {
    return EFI_SUCCESS;
  }

  Chosen     = dt_get ("/chosen");
  PolicySize = 0;
  Policy     = (Chosen == NULL) ? NULL :
               dt_node_prop (Chosen, AURA_MTP_DISABLED_PROPERTY, &PolicySize);
  if (Policy != NULL) {
    if (PolicySize != sizeof (UINT32)) {
      DEBUG ((DEBUG_ERROR, "MemoryInitPeiLib: malformed %a (len=%lu)\n",
              AURA_MTP_DISABLED_PROPERTY, (UINT64)PolicySize));
      return EFI_COMPROMISED_DATA;
    }

    Disabled = (UINT32)Policy[0] | ((UINT32)Policy[1] << 8) |
               ((UINT32)Policy[2] << 16) | ((UINT32)Policy[3] << 24);
    if (Disabled == 1) {
      DEBUG ((DEBUG_INFO, "MemoryInitPeiLib: MTP disabled by Aura; skipping MTP carveout\n"));
      return EFI_SUCCESS;
    }

    if (Disabled != 0) {
      DEBUG ((DEBUG_ERROR, "MemoryInitPeiLib: invalid %a (%u)\n",
              AURA_MTP_DISABLED_PROPERTY, Disabled));
      return EFI_COMPROMISED_DATA;
    }
  }

#if APPLE_MEMINIT_MTP_REQUIRE_ADT_NODE
  if (dt_get ("/arm-io/mtp") == NULL) {
    return EFI_SUCCESS;
  }
#endif

  if (Base > MAX_UINT64 - (UINT64)(APPLE_MEMINIT_MTP_SIZE)) {
    return EFI_COMPROMISED_DATA;
  }

  Top              = Base + (UINT64)(APPLE_MEMINIT_MTP_SIZE);
  SystemMemoryBase = PcdGet64 (PcdSystemMemoryBase);
  if (SystemMemoryTop < SystemMemoryBase) {
    return EFI_COMPROMISED_DATA;
  }

  if ((Top <= SystemMemoryBase) || (Base >= SystemMemoryTop)) {
    DEBUG ((DEBUG_INFO, "MemoryInitPeiLib: active MTP lies outside guest RAM\n"));
    return EFI_SUCCESS;
  }

  if ((Base < SystemMemoryBase) || (Top > SystemMemoryTop) ||
      ((Base < FdTop) && (PcdGet64 (PcdFdBaseAddress) < Top)) ||
      (UefiMemorySize > MAX_UINT64 - UefiMemoryBase) ||
      ((Base < UefiMemoryBase + UefiMemorySize) && (UefiMemoryBase < Top)) ||
      !ReserveMemoryRegion (Base, (UINT64)(APPLE_MEMINIT_MTP_SIZE)))
  {
    DEBUG ((DEBUG_ERROR, "MemoryInitPeiLib: active MTP conflicts with guest memory\n"));
    return EFI_COMPROMISED_DATA;
  }

  DEBUG ((DEBUG_INFO, "MemoryInitPeiLib: reserved active MTP [0x%Lx, 0x%Lx)\n", Base, Top));
  return EFI_SUCCESS;
}

typedef struct {
  UINT64  RamBase;
  UINT64  RamTop;
  UINT64  FdBase;
  UINT64  FdTop;
  UINT64  UefiBase;
  UINT64  UefiTop;
} APPLE_ADT_CARVEOUT_CTX;

STATIC BOOLEAN
AppleMemInitEqualsAscii (
  IN CONST CHAR8  *Left,
  IN CONST CHAR8  *Right
  )
{
  UINTN  Index;

  if ((Left == NULL) || (Right == NULL)) {
    return FALSE;
  }

  for (Index = 0; ; Index++) {
    if (Left[Index] != Right[Index]) {
      return FALSE;
    }

    if (Left[Index] == '\0') {
      return TRUE;
    }
  }
}

STATIC BOOLEAN
AppleMemInitIsHardwareReservedCarveout (
  IN CONST CHAR8  *Key
  )
{
  UINTN  Index;

  for (Index = 0; Index < ARRAY_SIZE (mHardwareReservedCarveouts); Index++) {
    if (AppleMemInitEqualsAscii (Key, mHardwareReservedCarveouts[Index])) {
      return TRUE;
    }
  }

  return FALSE;
}

STATIC VOID
ReserveSystemMemoryOverlap (
  IN EFI_PHYSICAL_ADDRESS  RangeBase,
  IN EFI_PHYSICAL_ADDRESS  RangeTop
  )
{
  EFI_PEI_HOB_POINTERS  NextHob;

  if (RangeBase >= RangeTop) {
    return;
  }

  //
  // Punch out every intersection of [RangeBase, RangeTop) with current
  // EFI_RESOURCE_SYSTEM_MEMORY HOBs. Re-scan after any split because
  // BuildResourceDescriptorHob() appends to the HOB list.
  //
  for ( ; ; ) {
    BOOLEAN  Punched;

    Punched = FALSE;
    for (NextHob.Raw = GetHobList ();
         NextHob.Raw != NULL;
         NextHob.Raw = GetNextHob (EFI_HOB_TYPE_RESOURCE_DESCRIPTOR, NextHob.Raw))
    {
      if (NextHob.ResourceDescriptor->ResourceType == EFI_RESOURCE_SYSTEM_MEMORY) {
        UINT64  HobStart;
        UINT64  HobTop;
        UINT64  OvStart;
        UINT64  OvTop;

        HobStart = NextHob.ResourceDescriptor->PhysicalStart;
        HobTop   = HobStart + NextHob.ResourceDescriptor->ResourceLength;
        OvStart  = (RangeBase > HobStart) ? RangeBase : HobStart;
        OvTop    = (RangeTop < HobTop) ? RangeTop : HobTop;

        if ((OvStart < OvTop) && ReserveMemoryRegion (OvStart, OvTop - OvStart)) {
          Punched = TRUE;
          break;
        }
      }

      NextHob.Raw = GET_NEXT_HOB (NextHob);
    }

    if (!Punched) {
      break;
    }
  }
}

STATIC VOID
ReserveRangeExcludingProtected (
  IN CONST APPLE_ADT_CARVEOUT_CTX  *Ctx,
  IN UINT64                        Base,
  IN UINT64                        Top
  )
{
  if (Base >= Top) {
    return;
  }

  if ((Ctx->FdBase < Ctx->FdTop) && (Base < Ctx->FdTop) && (Ctx->FdBase < Top)) {
    DEBUG ((DEBUG_WARN, "MemoryInitPeiLib: carveout [0x%lx, 0x%lx) overlaps FD; skipping FD\n", Base, Top));
    if (Base < Ctx->FdBase) {
      ReserveRangeExcludingProtected (Ctx, Base, Ctx->FdBase);
    }

    if (Top > Ctx->FdTop) {
      ReserveRangeExcludingProtected (Ctx, Ctx->FdTop, Top);
    }

    return;
  }

  if ((Ctx->UefiBase < Ctx->UefiTop) && (Base < Ctx->UefiTop) && (Ctx->UefiBase < Top)) {
    DEBUG ((DEBUG_WARN, "MemoryInitPeiLib: carveout [0x%lx, 0x%lx) overlaps UEFI region; skipping UEFI\n", Base, Top));
    if (Base < Ctx->UefiBase) {
      ReserveRangeExcludingProtected (Ctx, Base, Ctx->UefiBase);
    }

    if (Top > Ctx->UefiTop) {
      ReserveRangeExcludingProtected (Ctx, Ctx->UefiTop, Top);
    }

    return;
  }

  ReserveSystemMemoryOverlap (Base, Top);
}

STATIC int
ReserveAdtCarveoutCallback (
  IN VOID         *Context,
  IN dt_node_t    *Node,
  IN int          Depth,
  IN CONST CHAR8  *Key,
  IN VOID         *Value,
  IN UINTN        Length
  )
{
  CONST APPLE_ADT_CARVEOUT_CTX  *Ctx;
  UINT64                        Base;
  UINT64                        Size;
  UINT64                        Top;

  (VOID)Node;
  (VOID)Depth;

  Ctx = (CONST APPLE_ADT_CARVEOUT_CTX *)Context;
  if ((Ctx == NULL) || (Key == NULL) || (Value == NULL)) {
    return 0;
  }

  //
  // Only reserve known hardware-off-limits carveouts (mHardwareReservedCarveouts:
  // MCC TZ region-id-2/4 and MTE2 tag storage region-id-218). Do not reserve
  // arbitrary region-id-* entries simply because they are listed: real ADTs
  // describe ~1.9-2.9 GiB of XNU/iBoot/Exclave software sub-regions inside
  // region-id-24 that are ordinary usable OS RAM under Aura.
  //
  if (!AppleMemInitIsHardwareReservedCarveout (Key) ||
      (Length != 2 * sizeof (UINT64)))
  {
    return 0;
  }

  Base = NtasiWirelessReadLe64 ((CONST UINT8 *)Value);
  Size = NtasiWirelessReadLe64 ((CONST UINT8 *)Value + sizeof (UINT64));
  if ((Size == 0) || (Base > MAX_UINT64 - Size)) {
    return 0;
  }

  Top = Base + Size;
  if ((Base <= Ctx->RamBase) && (Top >= Ctx->RamTop)) {
    return 0;
  }

  if ((Top <= Ctx->RamBase) || (Base >= Ctx->RamTop)) {
    return 0;
  }

  if (Base < Ctx->RamBase) {
    Base = Ctx->RamBase;
  }

  if (Top > Ctx->RamTop) {
    Top = Ctx->RamTop;
  }

  Base &= ~(UINT64)EFI_PAGE_MASK;
  if (Base < Ctx->RamBase) {
    Base = (Ctx->RamBase <= MAX_UINT64 - EFI_PAGE_MASK) ?
           ALIGN_VALUE (Ctx->RamBase, EFI_PAGE_SIZE) : Ctx->RamBase;
  }

  if (Top <= MAX_UINT64 - EFI_PAGE_MASK) {
    Top = ALIGN_VALUE (Top, EFI_PAGE_SIZE);
  }

  if (Top > Ctx->RamTop) {
    Top = Ctx->RamTop & ~(UINT64)EFI_PAGE_MASK;
  }

  if (Base >= Top) {
    return 0;
  }

  ReserveRangeExcludingProtected (Ctx, Base, Top);
  DEBUG ((DEBUG_INFO, "MemoryInitPeiLib: reserved ADT carveout %a [0x%lx, 0x%lx)\n", Key, Base, Top));
  return 0;
}

STATIC VOID
ReserveAdtCarveouts (
  IN EFI_PHYSICAL_ADDRESS  SystemMemoryBase,
  IN EFI_PHYSICAL_ADDRESS  SystemMemoryTop,
  IN EFI_PHYSICAL_ADDRESS  FdBase,
  IN EFI_PHYSICAL_ADDRESS  FdTop,
  IN EFI_PHYSICAL_ADDRESS  UefiMemoryBase,
  IN UINT64                UefiMemorySize
  )
{
  dt_node_t               *Carveouts;
  APPLE_ADT_CARVEOUT_CTX  Ctx;

  if (SystemMemoryTop <= SystemMemoryBase) {
    return;
  }

  Carveouts = dt_get ("/chosen/carveout-memory-map");
  if (Carveouts == NULL) {
    return;
  }

  Ctx.RamBase  = SystemMemoryBase;
  Ctx.RamTop   = SystemMemoryTop;
  Ctx.FdBase   = FdBase;
  Ctx.FdTop    = (FdTop >= FdBase) ? FdTop : FdBase;
  Ctx.UefiBase = UefiMemoryBase;
  Ctx.UefiTop  = (UefiMemorySize <= MAX_UINT64 - UefiMemoryBase) ?
                 (UefiMemoryBase + UefiMemorySize) : MAX_UINT64;

  dt_parse (Carveouts, -1, NULL, NULL, NULL, ReserveAdtCarveoutCallback, &Ctx);
}

EFI_STATUS
EFIAPI
MemoryPeim (
  IN EFI_PHYSICAL_ADDRESS  UefiMemoryBase,
  IN UINT64                UefiMemorySize
  )
{
  ARM_MEMORY_REGION_DESCRIPTOR         *MemoryTable;
  EFI_RESOURCE_ATTRIBUTE_TYPE          ResourceAttributes;
  UINT64                               ResourceLength;
  EFI_PEI_HOB_POINTERS                 NextHob;
  EFI_PHYSICAL_ADDRESS                 FdTop;
  EFI_PHYSICAL_ADDRESS                 SystemMemoryTop;
  EFI_PHYSICAL_ADDRESS                 ResourceTop;
  BOOLEAN                              Found;
#ifndef APPLE_MEMINIT_CUSTOM_APPENDED_RAMDISK_HOOK
  CONST NTASI_APPENDED_RAMDISK_HEADER  *AppendedHeader;
  UINT64                               AppendedReservationSize;
  EFI_PHYSICAL_ADDRESS                 AppendedTop;
  NTASI_APPENDED_RAMDISK_LOCATION      AppendedLocation;
#endif
  EFI_STATUS                           Status;

#if defined (APPLE_MEMINIT_ENABLE_AGBP) && APPLE_MEMINIT_ENABLE_AGBP
  NtasiValidateEarlyGpuBackingPool (
    PcdGet64 (PcdSystemMemoryBase),
    PcdGet64 (PcdSystemMemoryBase) + PcdGet64 (PcdSystemMemorySize)
    );
#endif

  PatchPcdSet64 (PcdAppleWirelessDartPageTableBase, 0);
  PatchPcdSet32 (PcdAppleWirelessDartPageTableSize, 0);
  {
    EFI_PHYSICAL_ADDRESS  EarlySystemMemoryBase;
    EFI_PHYSICAL_ADDRESS  EarlySystemMemorySize;
    EFI_PHYSICAL_ADDRESS  EarlySystemMemoryTop;
    EFI_PHYSICAL_ADDRESS  EarlyWirelessDartBase;
    UINT32                EarlyWirelessDartSize;

    EarlySystemMemoryBase = (EFI_PHYSICAL_ADDRESS)PcdGet64 (PcdSystemMemoryBase);
    EarlySystemMemorySize = (EFI_PHYSICAL_ADDRESS)PcdGet64 (PcdSystemMemorySize);
    if (EarlySystemMemoryBase <= MAX_UINT64 - EarlySystemMemorySize) {
      EarlySystemMemoryTop = EarlySystemMemoryBase + EarlySystemMemorySize;
      if (NtasiDeriveWirelessReservation (
            EarlySystemMemoryBase,
            EarlySystemMemoryTop,
            &EarlyWirelessDartBase,
            &EarlyWirelessDartSize
            ))
      {
        UINT64  ExpectedDartBase;

        if (((EarlyWirelessDartBase > MAX_UINT64 - EarlyWirelessDartSize) ||
             (EarlyWirelessDartBase + EarlyWirelessDartSize > EarlySystemMemoryTop)) &&
            !NtasiWirelessProbeAllowed ())
        {
          DEBUG ((
            DEBUG_INFO,
            "MemoryInitPeiLib: wireless: RAM-HIGH probe skipped (standalone HV without wireless handoff marker); wireless withheld\n"
            ));
        } else if (NtasiWirelessOverlapsCarveout (EarlyWirelessDartBase, EarlyWirelessDartSize)) {
          DEBUG ((
            DEBUG_INFO,
            "MemoryInitPeiLib: wireless: candidate 0x%lx/+0x%x overlaps ADT carveout/pmap-io-range; wireless withheld\n",
            EarlyWirelessDartBase,
            EarlyWirelessDartSize
            ));
        } else {
          ExpectedDartBase = NtasiResolveWirelessDartBase ();
          if (!NtasiValidateWirelessHandoffV2ForDart (
                 EarlyWirelessDartBase,
                 EarlyWirelessDartSize,
                 EarlySystemMemoryTop,
                 ExpectedDartBase
                 ))
          {
            DEBUG ((
              DEBUG_INFO,
              "MemoryInitPeiLib: wireless: no valid ABI v2 descriptor at derived 0x%lx/+0x%x (dart 0x%lx); wireless withheld\n",
              EarlyWirelessDartBase,
              EarlyWirelessDartSize,
              ExpectedDartBase
              ));
          } else {
            PatchPcdSet64 (PcdAppleWirelessDartPageTableBase, EarlyWirelessDartBase);
            PatchPcdSet32 (PcdAppleWirelessDartPageTableSize, EarlyWirelessDartSize);
          }
        }
      }
    }
  }

  BuildVirtualMemoryMap (&MemoryTable);
  ASSERT (PcdGet64 (PcdSystemMemorySize) != 0);

  ResourceAttributes = (
    EFI_RESOURCE_ATTRIBUTE_PRESENT |
    EFI_RESOURCE_ATTRIBUTE_INITIALIZED |
    EFI_RESOURCE_ATTRIBUTE_WRITE_COMBINEABLE |
    EFI_RESOURCE_ATTRIBUTE_WRITE_THROUGH_CACHEABLE |
    EFI_RESOURCE_ATTRIBUTE_WRITE_BACK_CACHEABLE |
    EFI_RESOURCE_ATTRIBUTE_TESTED
    );

  Found       = FALSE;
  NextHob.Raw = GetHobList ();
  while ((NextHob.Raw = GetNextHob (EFI_HOB_TYPE_RESOURCE_DESCRIPTOR, NextHob.Raw)) != NULL) {
    if ((NextHob.ResourceDescriptor->ResourceType == EFI_RESOURCE_SYSTEM_MEMORY) &&
        (PcdGet64 (PcdSystemMemoryBase) >= NextHob.ResourceDescriptor->PhysicalStart) &&
        (NextHob.ResourceDescriptor->PhysicalStart + NextHob.ResourceDescriptor->ResourceLength <=
         PcdGet64 (PcdSystemMemoryBase) + PcdGet64 (PcdSystemMemorySize)))
    {
      Found = TRUE;
      break;
    }

    NextHob.Raw = GET_NEXT_HOB (NextHob);
  }

  if (!Found) {
    BuildResourceDescriptorHob (
      EFI_RESOURCE_SYSTEM_MEMORY,
      ResourceAttributes,
      PcdGet64 (PcdSystemMemoryBase),
      PcdGet64 (PcdSystemMemorySize)
      );
  }

#if defined (APPLE_MEMINIT_ENABLE_AGBP) && APPLE_MEMINIT_ENABLE_AGBP
  if (mGpuBackingPoolValid) {
    BuildResourceDescriptorHob (
      EFI_RESOURCE_SYSTEM_MEMORY,
      ResourceAttributes,
      mGpuBackingPool.ReservationBase,
      mGpuBackingPool.ReservationSize
      );
    BuildMemoryAllocationHob (
      mGpuBackingPool.ReservationBase,
      mGpuBackingPool.ReservationSize,
      EfiReservedMemoryType
      );
    if (BuildGuidDataHob (
          &mNtasiGpuBackingPoolHobGuid,
          &mGpuBackingPool,
          sizeof (mGpuBackingPool)
          ) == NULL)
    {
      DEBUG ((DEBUG_ERROR, "MemoryInitPeiLib: AGBP HOB allocation failed; NTAS0024 pool withheld\n"));
      mGpuBackingPoolValid = FALSE;
    }
  }
#endif

  SystemMemoryTop = (EFI_PHYSICAL_ADDRESS)PcdGet64 (PcdSystemMemoryBase) +
                    (EFI_PHYSICAL_ADDRESS)PcdGet64 (PcdSystemMemorySize);
  FdTop           = (EFI_PHYSICAL_ADDRESS)PcdGet64 (PcdFdBaseAddress) +
                    (EFI_PHYSICAL_ADDRESS)PcdGet32 (PcdFdSize);

  if ((PcdGet64 (PcdFdBaseAddress) >= PcdGet64 (PcdSystemMemoryBase)) && (FdTop <= SystemMemoryTop)) {
    Found       = FALSE;
    NextHob.Raw = GetHobList ();
    while ((NextHob.Raw = GetNextHob (EFI_HOB_TYPE_RESOURCE_DESCRIPTOR, NextHob.Raw)) != NULL) {
      if ((NextHob.ResourceDescriptor->ResourceType == EFI_RESOURCE_SYSTEM_MEMORY) &&
          (PcdGet64 (PcdFdBaseAddress) >= NextHob.ResourceDescriptor->PhysicalStart) &&
          (FdTop <= NextHob.ResourceDescriptor->PhysicalStart + NextHob.ResourceDescriptor->ResourceLength))
      {
        ResourceAttributes = NextHob.ResourceDescriptor->ResourceAttribute;
        ResourceLength     = NextHob.ResourceDescriptor->ResourceLength;
        ResourceTop        = NextHob.ResourceDescriptor->PhysicalStart + ResourceLength;

        if (PcdGet64 (PcdFdBaseAddress) == NextHob.ResourceDescriptor->PhysicalStart) {
          if (SystemMemoryTop != FdTop) {
            BuildResourceDescriptorHob (
              EFI_RESOURCE_SYSTEM_MEMORY,
              ResourceAttributes,
              PcdGet64 (PcdFdBaseAddress),
              PcdGet32 (PcdFdSize)
              );
            NextHob.ResourceDescriptor->PhysicalStart  += PcdGet32 (PcdFdSize);
            NextHob.ResourceDescriptor->ResourceLength -= PcdGet32 (PcdFdSize);
          }
        } else {
          BuildResourceDescriptorHob (
            EFI_RESOURCE_SYSTEM_MEMORY,
            ResourceAttributes,
            PcdGet64 (PcdFdBaseAddress),
            PcdGet32 (PcdFdSize)
            );
          NextHob.ResourceDescriptor->ResourceLength =
            PcdGet64 (PcdFdBaseAddress) - NextHob.ResourceDescriptor->PhysicalStart;
          if (FdTop < NextHob.ResourceDescriptor->PhysicalStart + ResourceLength) {
            BuildResourceDescriptorHob (
              EFI_RESOURCE_SYSTEM_MEMORY,
              ResourceAttributes,
              FdTop,
              ResourceTop - FdTop
              );
          }
        }

        BuildMemoryAllocationHob (
          PcdGet64 (PcdFdBaseAddress),
          PcdGet32 (PcdFdSize),
          APPLE_MEMINIT_FD_ALLOC_TYPE
          );
        Found = TRUE;
        break;
      }

      NextHob.Raw = GET_NEXT_HOB (NextHob);
    }

    ASSERT (Found);
  }

  //
  // Reserve an appended NTASI ramdisk placed immediately after the FD and
  // publish its physical location to BootRamdiskHelperDxe.
  //
#ifndef APPLE_MEMINIT_CUSTOM_APPENDED_RAMDISK_HOOK
  AppendedReservationSize = 0;
  AppendedHeader          = (CONST NTASI_APPENDED_RAMDISK_HEADER *)(UINTN)FdTop;
  if (AppendedHeader->Signature == NTASI_APPENDED_RAMDISK_SIGNATURE) {
    if (!NtasiValidateAppendedRamdisk (
           AppendedHeader,
           NTASI_APPENDED_RAMDISK_MAX_MAPPED_SPAN,
           FALSE,
           NULL,
           NULL,
           &AppendedReservationSize
           ))
    {
      DEBUG ((DEBUG_ERROR, "MemoryInitPeiLib: invalid appended ramdisk header at 0x%lx\n", FdTop));
      return EFI_COMPROMISED_DATA;
    }

    AppendedTop = FdTop + AppendedReservationSize;
    if ((AppendedTop < FdTop) ||
        (AppendedTop > SystemMemoryTop) ||
        (AppendedReservationSize > MAX_UINT32))
    {
      DEBUG ((DEBUG_ERROR, "MemoryInitPeiLib: appended ramdisk lies outside %a system RAM\n",
              APPLE_MEMINIT_SOC_NAME));
      return EFI_COMPROMISED_DATA;
    }

    if (!ReserveMemoryRegion (FdTop, AppendedReservationSize)) {
      DEBUG ((DEBUG_ERROR, "MemoryInitPeiLib: appended ramdisk conflicts with reserved memory\n"));
      return EFI_COMPROMISED_DATA;
    }

    AppendedLocation.Signature             = NTASI_APPENDED_RAMDISK_LOCATION_SIGNATURE;
    AppendedLocation.Version               = NTASI_APPENDED_RAMDISK_LOCATION_VERSION;
    AppendedLocation.StructureSize         = sizeof (AppendedLocation);
    AppendedLocation.HeaderPhysicalAddress = FdTop;
    AppendedLocation.ReservationSize       = AppendedReservationSize;
    if (BuildGuidDataHob (
          &mNtasiAppendedRamdiskLocationHobGuid,
          &AppendedLocation,
          sizeof (AppendedLocation)
          ) == NULL)
    {
      DEBUG ((DEBUG_ERROR, "MemoryInitPeiLib: cannot publish appended ramdisk location HOB\n"));
      return EFI_OUT_OF_RESOURCES;
    }

    DEBUG ((
      DEBUG_INFO,
      "MemoryInitPeiLib: reserved appended ramdisk and published location HOB at 0x%lx (0x%lx bytes)\n",
      FdTop,
      AppendedReservationSize
      ));
  } else {
    DEBUG ((DEBUG_INFO, "MemoryInitPeiLib: no appended ramdisk header at FdTop 0x%lx\n", FdTop));
  }
#endif

  {
    EFI_PHYSICAL_ADDRESS  WirelessDartBase;
    UINT32                WirelessDartSize;

    WirelessDartBase = PcdGet64 (PcdAppleWirelessDartPageTableBase);
    WirelessDartSize = PcdGet32 (PcdAppleWirelessDartPageTableSize);
    if ((WirelessDartBase != 0) && (WirelessDartSize != 0)) {
      NTASI_WIRELESS_DART_RESERVATION_HOB  Reservation;

      BuildResourceDescriptorHob (
        EFI_RESOURCE_SYSTEM_MEMORY,
        ResourceAttributes,
        WirelessDartBase,
        WirelessDartSize
        );
      BuildMemoryAllocationHob (
        WirelessDartBase,
        WirelessDartSize,
        EfiReservedMemoryType
        );
      DEBUG ((
        DEBUG_INFO,
        "MemoryInitPeiLib: wireless: authenticated and reserved ABI v2 at 0x%lx (0x%x bytes)\n",
        WirelessDartBase,
        WirelessDartSize
        ));

      Reservation.Signature       = NTASI_WIRELESS_DART_RESERVATION_HOB_SIGNATURE;
      Reservation.Version         = NTASI_WIRELESS_DART_RESERVATION_HOB_VERSION;
      Reservation.StructureSize   = sizeof (Reservation);
      Reservation.ReservationBase = WirelessDartBase;
      Reservation.ReservationSize = WirelessDartSize;
      Reservation.GuestMemoryTop  = SystemMemoryTop;
      if (BuildGuidDataHob (
            &mNtasiWirelessDartReservationHobGuid,
            &Reservation,
            sizeof (Reservation)
            ) == NULL)
      {
        DEBUG ((DEBUG_ERROR, "MemoryInitPeiLib: wireless: could not publish reservation HOB; DRT0 withheld\n"));
      } else {
        DEBUG ((
          DEBUG_INFO,
          "MemoryInitPeiLib: wireless: published reservation HOB 0x%lx/+0x%x (guest_top 0x%lx) for AcpiPlatformDxe\n",
          WirelessDartBase,
          WirelessDartSize,
          SystemMemoryTop
          ));
      }
    }
  }

  // Reserve per-CPU carveouts where present; skip fused-off or absent /cpus/cpuN nodes.
  for (UINT32 i = 0; i < PcdGet32 (PcdCoreCount); i++) {
    CHAR8      CpuNodeName[16];
    UINTN      CarveoutLength;
    dt_node_t  *CpuNode;
    UINT32     *Carveout;

    CarveoutLength = 0;
    AsciiSPrint (CpuNodeName, ARRAY_SIZE (CpuNodeName), "/cpus/cpu%u", i);
    CpuNode = dt_get (CpuNodeName);
    if (CpuNode == NULL) {
      DEBUG ((DEBUG_INFO, "MemoryPeim: no %a node, skipping its carveout\n", CpuNodeName));
      continue;
    }

    Carveout = (UINT32 *)dt_node_prop (CpuNode, "cpm-impl-reg", &CarveoutLength);
    if ((Carveout == NULL) || (CarveoutLength < 4 * sizeof (UINT32))) {
      DEBUG ((DEBUG_WARN, "MemoryPeim: %a has no usable cpm-impl-reg (len 0x%x), skipping\n",
              CpuNodeName, (UINT32)CarveoutLength));
      continue;
    }

    ReserveMemoryRegion (
      ((UINT64)Carveout[1] << 32) | Carveout[0],
      ((UINT64)Carveout[3] << 32) | Carveout[2]
      );
  }

  Status = ReserveBootHandoff (SystemMemoryTop, FdTop, UefiMemoryBase, UefiMemorySize);
  if (EFI_ERROR (Status)) {
    return Status;
  }

  Status = ReserveMtpHandoff (SystemMemoryTop, FdTop, UefiMemoryBase, UefiMemorySize);
  if (EFI_ERROR (Status)) {
    return Status;
  }

  //
  // Reserve known hardware-reserved carveouts under /chosen/carveout-memory-map
  // (MCC TZ region-id-2/4 and MTE2 tag storage region-id-218) that overlap
  // guest RAM before T602X ramdisk and platform post-MTP allocations run.
  //
  ReserveAdtCarveouts (
    PcdGet64 (PcdSystemMemoryBase),
    SystemMemoryTop,
    PcdGet64 (PcdFdBaseAddress),
    FdTop,
    UefiMemoryBase,
    UefiMemorySize
    );

  // T602X keeps the ramdisk CPU-accessible as allocated system memory.
  // Carve out the boot, MTP, and ADT carveouts first, so a conflicting image
  // cannot be split by a later reservation inside its allocation HOB.
#ifdef APPLE_MEMINIT_CUSTOM_APPENDED_RAMDISK_HOOK
  Status = APPLE_MEMINIT_CUSTOM_APPENDED_RAMDISK_HOOK (FdTop, SystemMemoryTop, ResourceAttributes);
  if (EFI_ERROR (Status)) {
    return Status;
  }
#endif

#ifdef APPLE_MEMINIT_POST_MTP_HOOK
  APPLE_MEMINIT_POST_MTP_HOOK (SystemMemoryTop, FdTop, UefiMemoryBase, UefiMemorySize);
#endif

  InitMmu (MemoryTable);

  if (FeaturePcdGet (PcdPrePiProduceMemoryTypeInformationHob)) {
    BuildMemoryTypeInformationHob ();
  }

  return EFI_SUCCESS;
}

VOID
BuildVirtualMemoryMap (
  OUT ARM_MEMORY_REGION_DESCRIPTOR  **VirtualMemoryMap
  )
{
  ARM_MEMORY_REGION_ATTRIBUTES  CacheAttributes;
  UINTN                         Index;
  ARM_MEMORY_REGION_DESCRIPTOR  *VirtualMemoryTable;

  ASSERT (VirtualMemoryMap != NULL);

  Index = 0;
  DEBUG ((DEBUG_INFO, "Allocating virtual memory table pages\n"));
  VirtualMemoryTable = (ARM_MEMORY_REGION_DESCRIPTOR *)AllocatePages (
                         EFI_SIZE_TO_PAGES (
                           sizeof (ARM_MEMORY_REGION_DESCRIPTOR) *
                           MAX_VIRTUAL_MEMORY_MAP_DESCRIPTORS
                           )
                         );
  if (VirtualMemoryTable == NULL) {
    DEBUG ((DEBUG_INFO, "Unexpected failure to allocate VirtualMemoryTable\n"));
    return;
  }

  CacheAttributes = DDR_ATTRIBUTES_CACHED;

#define MAP_DEVICE_RANGE(Base, Size)                                           \
  do {                                                                         \
    ASSERT (Index < MAX_VIRTUAL_MEMORY_MAP_DESCRIPTORS);                       \
    VirtualMemoryTable[Index].PhysicalBase = (Base);                           \
    VirtualMemoryTable[Index].VirtualBase  = (Base);                           \
    VirtualMemoryTable[Index].Length       = (Size);                           \
    VirtualMemoryTable[Index].Attributes   = ARM_MEMORY_REGION_ATTRIBUTE_DEVICE; \
    Index++;                                                                   \
  } while (FALSE)

  APPLE_MEMINIT_MAP_MMIO_RANGES ();

#undef MAP_DEVICE_RANGE

#ifdef APPLE_MEMINIT_EXTRA_VMAP_HOOK
  APPLE_MEMINIT_EXTRA_VMAP_HOOK (VirtualMemoryTable, &Index, CacheAttributes);
#endif

  {
    EFI_PHYSICAL_ADDRESS  WirelessDartBase;
    UINT32                WirelessDartSize;
    EFI_PHYSICAL_ADDRESS  MapSystemTop;

    WirelessDartBase = PcdGet64 (PcdAppleWirelessDartPageTableBase);
    WirelessDartSize = PcdGet32 (PcdAppleWirelessDartPageTableSize);
    MapSystemTop     = PcdGet64 (PcdSystemMemoryBase) + PcdGet64 (PcdSystemMemorySize);
    if ((WirelessDartBase != 0) && (WirelessDartSize != 0) &&
        ((WirelessDartBase < PcdGet64 (PcdSystemMemoryBase)) ||
         (WirelessDartBase + WirelessDartSize > MapSystemTop)))
    {
      ASSERT ((Index + 4) <= MAX_VIRTUAL_MEMORY_MAP_DESCRIPTORS);
      VirtualMemoryTable[Index].PhysicalBase = WirelessDartBase;
      VirtualMemoryTable[Index].VirtualBase  = WirelessDartBase;
      VirtualMemoryTable[Index].Length       = WirelessDartSize;
      VirtualMemoryTable[Index].Attributes   = CacheAttributes;
      Index++;
    }
  }

  // System DRAM
  VirtualMemoryTable[Index].PhysicalBase = PcdGet64 (PcdSystemMemoryBase);
  VirtualMemoryTable[Index].VirtualBase  = PcdGet64 (PcdSystemMemoryBase);
  VirtualMemoryTable[Index].Length       = PcdGet64 (PcdSystemMemorySize);
  VirtualMemoryTable[Index].Attributes   = CacheAttributes;

  DEBUG ((
    DEBUG_ERROR,
    "%a: Dumping System DRAM Memory Map:\n"
    "\tPhysicalBase: 0x%lX\n"
    "\tVirtualBase: 0x%lX\n"
    "\tLength: 0x%lX\n"
    "\tTop of system RAM: 0x%lX\n",
    __FUNCTION__,
    VirtualMemoryTable[Index].PhysicalBase,
    VirtualMemoryTable[Index].VirtualBase,
    VirtualMemoryTable[Index].Length,
    VirtualMemoryTable[Index].PhysicalBase + VirtualMemoryTable[Index].Length
    ));
  Index++;

  // Framebuffer
  VirtualMemoryTable[Index].PhysicalBase = PcdGet64 (PcdFrameBufferAddress);
  VirtualMemoryTable[Index].VirtualBase  = PcdGet64 (PcdFrameBufferAddress);
  VirtualMemoryTable[Index].Length       = PcdGet64 (PcdFrameBufferSize);
  VirtualMemoryTable[Index].Attributes   = ARM_MEMORY_REGION_ATTRIBUTE_UNCACHED_UNBUFFERED;
  Index++;

  // End of table
  VirtualMemoryTable[Index].PhysicalBase = 0;
  VirtualMemoryTable[Index].VirtualBase  = 0;
  VirtualMemoryTable[Index].Length       = 0;
  VirtualMemoryTable[Index].Attributes   = (ARM_MEMORY_REGION_ATTRIBUTES)0;
  Index++;

  ASSERT (Index <= MAX_VIRTUAL_MEMORY_MAP_DESCRIPTORS);

  *VirtualMemoryMap = VirtualMemoryTable;
}
