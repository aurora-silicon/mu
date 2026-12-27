/** @file
  T602X PEI memory initialization wrapper.

  Preserves T602X's pre-MMU out-of-RAM appended ramdisk identity-map and
  allocated-RAM reservation path, EfiRuntimeServicesData FD allocation,
  AGBP v1 G14 backing-pool handoff, wireless DART handoff, and 0x10020000000
  MTP carveout.

  Copyright (c) 2026 Aurora Silicon.
  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#include <PiPei.h>

#include <Library/ArmMmuLib.h>
#include <Library/DebugLib.h>
#include <Library/HobLib.h>
#include <Library/PcdLib.h>

#include <AppendedRamdisk.h>
#include <IndustryStandard/AuraMtpHandoff.h>
#include <Library/T602XFamilyVirtualMemoryMapDefines.h>

#define MAX_VIRTUAL_MEMORY_MAP_DESCRIPTORS  48
#define APPLE_MEMINIT_SOC_NAME              "T602X"
#define APPLE_MEMINIT_ENABLE_AGBP           1
#define APPLE_MEMINIT_AGBP_GENERATION       14U
#define APPLE_MEMINIT_FD_ALLOC_TYPE         EfiRuntimeServicesData
#define APPLE_MEMINIT_MTP_BASE_EXPR         AURA_J813_MTP_STAGING_BASE
// Legacy Aura handoffs can be active without an /arm-io/mtp node.
#define APPLE_MEMINIT_MTP_REQUIRE_ADT_NODE  0

#if defined (NTASI_ENABLE_WIRELESS_DART_HANDOFF) && NTASI_ENABLE_WIRELESS_DART_HANDOFF
#define APPLE_MEMINIT_ENABLE_WIRELESS_HANDOFF  1
#endif

STATIC BOOLEAN  mAppendedRamdiskCorrupt;
STATIC UINT64   mAppendedRamdiskReservationSize;

STATIC BOOLEAN
ReserveMemoryRegion (
  IN EFI_PHYSICAL_ADDRESS  ReservedRegionBase,
  IN UINT64                ReservedRegionSize
  );

STATIC BOOLEAN
ReserveAllocatedSystemMemoryRegion (
  IN EFI_PHYSICAL_ADDRESS         Base,
  IN UINT64                       Size,
  IN EFI_RESOURCE_ATTRIBUTE_TYPE  Attributes
  )
{
  EFI_PEI_HOB_POINTERS  NextHob;

  if (!ReserveMemoryRegion (Base, Size)) {
    return FALSE;
  }

  for (NextHob.Raw = GetHobList ();
       NextHob.Raw != NULL;
       NextHob.Raw = GetNextHob (EFI_HOB_TYPE_RESOURCE_DESCRIPTOR, NextHob.Raw))
  {
    if ((NextHob.ResourceDescriptor->ResourceType == EFI_RESOURCE_MEMORY_RESERVED) &&
        (NextHob.ResourceDescriptor->PhysicalStart == Base) &&
        (NextHob.ResourceDescriptor->ResourceLength == Size))
    {
      // Preserve GCD CPU access while preventing DXE/OS allocation.
      NextHob.ResourceDescriptor->ResourceType      = EFI_RESOURCE_SYSTEM_MEMORY;
      NextHob.ResourceDescriptor->ResourceAttribute = Attributes;
      BuildMemoryAllocationHob (Base, Size, EfiReservedMemoryType);
      return TRUE;
    }

    NextHob.Raw = GET_NEXT_HOB (NextHob);
  }

  return FALSE;
}

//
// Inspect the appended ramdisk header while the MMU is still off and add a
// cached identity map when placed outside ordinary guest DRAM (e.g. m1n1
// proxy scratch).
//
STATIC VOID
T602xMapOutOfRamAppendedRamdisk (
  IN OUT ARM_MEMORY_REGION_DESCRIPTOR  *VirtualMemoryTable,
  IN OUT UINTN                         *IndexPtr,
  IN     ARM_MEMORY_REGION_ATTRIBUTES  CacheAttributes
  )
{
  EFI_PHYSICAL_ADDRESS                 AppendedFdTop;
  EFI_PHYSICAL_ADDRESS                 AppendedTop;
  CONST NTASI_APPENDED_RAMDISK_HEADER  *AppendedHeader;
  EFI_PHYSICAL_ADDRESS                 MapSystemTop;

  mAppendedRamdiskCorrupt         = FALSE;
  mAppendedRamdiskReservationSize = 0;
  AppendedFdTop                   = PcdGet64 (PcdFdBaseAddress) + PcdGet32 (PcdFdSize);
  if (AppendedFdTop < PcdGet64 (PcdFdBaseAddress)) {
    return;
  }

  AppendedHeader = (CONST NTASI_APPENDED_RAMDISK_HEADER *)(UINTN)AppendedFdTop;
  if (AppendedHeader->Signature != NTASI_APPENDED_RAMDISK_SIGNATURE) {
    return;
  }

  if (!NtasiValidateAppendedRamdisk (
         AppendedHeader,
         NTASI_APPENDED_RAMDISK_MAX_MAPPED_SPAN,
         FALSE,
         NULL,
         NULL,
         &mAppendedRamdiskReservationSize
         ))
  {
    mAppendedRamdiskCorrupt = TRUE;
    return;
  }

  AppendedTop  = AppendedFdTop + mAppendedRamdiskReservationSize;
  MapSystemTop = PcdGet64 (PcdSystemMemoryBase) + PcdGet64 (PcdSystemMemorySize);
  if ((AppendedTop < AppendedFdTop) || (MapSystemTop < PcdGet64 (PcdSystemMemoryBase))) {
    mAppendedRamdiskCorrupt = TRUE;
  } else if ((AppendedFdTop < PcdGet64 (PcdSystemMemoryBase)) || (AppendedTop > MapSystemTop)) {
    ASSERT ((*IndexPtr + 4) <= MAX_VIRTUAL_MEMORY_MAP_DESCRIPTORS);
    VirtualMemoryTable[*IndexPtr].PhysicalBase = AppendedFdTop;
    VirtualMemoryTable[*IndexPtr].VirtualBase  = AppendedFdTop;
    VirtualMemoryTable[*IndexPtr].Length       = mAppendedRamdiskReservationSize;
    VirtualMemoryTable[*IndexPtr].Attributes   = CacheAttributes;
    (*IndexPtr)++;
  }
}

STATIC EFI_STATUS
T602xReserveAppendedRamdisk (
  IN EFI_PHYSICAL_ADDRESS         FdTop,
  IN EFI_PHYSICAL_ADDRESS         SystemMemoryTop,
  IN EFI_RESOURCE_ATTRIBUTE_TYPE  ResourceAttributes
  )
{
  STATIC CONST EFI_GUID            HobGuid = NTASI_APPENDED_RAMDISK_LOCATION_HOB_GUID;
  EFI_PHYSICAL_ADDRESS             AppendedTop;
  EFI_PHYSICAL_ADDRESS             ReserveBase;
  EFI_PHYSICAL_ADDRESS             ReserveTop;
  NTASI_APPENDED_RAMDISK_LOCATION  Location;

  if (mAppendedRamdiskCorrupt) {
    DEBUG ((DEBUG_ERROR, "MemoryInitPeiLib: invalid appended ramdisk header\n"));
    return EFI_COMPROMISED_DATA;
  }

  if (mAppendedRamdiskReservationSize == 0) {
    return EFI_SUCCESS;
  }

  AppendedTop = FdTop + mAppendedRamdiskReservationSize;
  ReserveBase = MAX (FdTop, PcdGet64 (PcdSystemMemoryBase));
  ReserveTop  = MIN (AppendedTop, SystemMemoryTop);
  if (ReserveTop > ReserveBase) {
    if (!ReserveAllocatedSystemMemoryRegion (
           ReserveBase,
           ReserveTop - ReserveBase,
           ResourceAttributes
           ))
    {
      DEBUG ((DEBUG_ERROR, "MemoryInitPeiLib: cannot reserve appended ramdisk allocation\n"));
      return EFI_OUT_OF_RESOURCES;
    }
  }

  Location.Signature             = NTASI_APPENDED_RAMDISK_LOCATION_SIGNATURE;
  Location.Version               = NTASI_APPENDED_RAMDISK_LOCATION_VERSION;
  Location.StructureSize         = sizeof (Location);
  Location.HeaderPhysicalAddress = FdTop;
  Location.ReservationSize       = mAppendedRamdiskReservationSize;
  if (BuildGuidDataHob (&HobGuid, &Location, sizeof (Location)) == NULL) {
    DEBUG ((DEBUG_ERROR, "MemoryInitPeiLib: cannot publish appended ramdisk location HOB\n"));
    return EFI_OUT_OF_RESOURCES;
  }

  DEBUG ((
    DEBUG_INFO,
    "MemoryInitPeiLib: mapped appended ramdisk and published location HOB at 0x%lx (0x%lx bytes)\n",
    FdTop,
    mAppendedRamdiskReservationSize
    ));
  return EFI_SUCCESS;
}

#define APPLE_MEMINIT_EXTRA_VMAP_HOOK(Table, IndexPtr, CacheAttr) \
  T602xMapOutOfRamAppendedRamdisk ((Table), (IndexPtr), (CacheAttr))

#define APPLE_MEMINIT_CUSTOM_APPENDED_RAMDISK_HOOK(FdTop, SystemMemoryTop, ResourceAttributes) \
  T602xReserveAppendedRamdisk ((FdTop), (SystemMemoryTop), (ResourceAttributes))

#define APPLE_MEMINIT_MAP_MMIO_RANGES() \
  do { \
    MAP_DEVICE_RANGE (APPLE_CORE_SYSTEM_MMIO_RANGE_1_BASE,  APPLE_CORE_SYSTEM_MMIO_RANGE_1_SIZE); \
    MAP_DEVICE_RANGE (APPLE_CORE_SYSTEM_MMIO_RANGE_2_BASE,  APPLE_CORE_SYSTEM_MMIO_RANGE_2_SIZE); \
    MAP_DEVICE_RANGE (APPLE_CORE_SYSTEM_MMIO_RANGE_3_BASE,  APPLE_CORE_SYSTEM_MMIO_RANGE_3_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_1_BASE,         APPLE_PCIE_MMIO_RANGE_1_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_2_BASE,         APPLE_PCIE_MMIO_RANGE_2_SIZE); \
    MAP_DEVICE_RANGE (APPLE_CORE_SYSTEM_MMIO_RANGE_4_BASE,  APPLE_CORE_SYSTEM_MMIO_RANGE_4_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_3_BASE,         APPLE_PCIE_MMIO_RANGE_3_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_4_BASE,         APPLE_PCIE_MMIO_RANGE_4_SIZE); \
    MAP_DEVICE_RANGE (APPLE_CORE_SYSTEM_MMIO_RANGE_5_BASE,  APPLE_CORE_SYSTEM_MMIO_RANGE_5_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_5_BASE,         APPLE_PCIE_MMIO_RANGE_5_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_6_BASE,         APPLE_PCIE_MMIO_RANGE_6_SIZE); \
    MAP_DEVICE_RANGE (APPLE_CORE_SYSTEM_MMIO_RANGE_6_BASE,  APPLE_CORE_SYSTEM_MMIO_RANGE_6_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_7_BASE,         APPLE_PCIE_MMIO_RANGE_7_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_8_BASE,         APPLE_PCIE_MMIO_RANGE_8_SIZE); \
    MAP_DEVICE_RANGE (APPLE_CORE_SYSTEM_MMIO_RANGE_7_BASE,  APPLE_CORE_SYSTEM_MMIO_RANGE_7_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_9_BASE,         APPLE_PCIE_MMIO_RANGE_9_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_10_BASE,        APPLE_PCIE_MMIO_RANGE_10_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_22_BASE,        APPLE_PCIE_MMIO_RANGE_22_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_21_BASE,        APPLE_PCIE_MMIO_RANGE_21_SIZE); \
    MAP_DEVICE_RANGE (APPLE_CORE_SYSTEM_MMIO_RANGE_8_BASE,  APPLE_CORE_SYSTEM_MMIO_RANGE_8_SIZE); \
    MAP_DEVICE_RANGE (APPLE_CORE_SYSTEM_MMIO_RANGE_9_BASE,  APPLE_CORE_SYSTEM_MMIO_RANGE_9_SIZE); \
    MAP_DEVICE_RANGE (APPLE_CORE_SYSTEM_MMIO_RANGE_10_BASE, APPLE_CORE_SYSTEM_MMIO_RANGE_10_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_11_BASE,        APPLE_PCIE_MMIO_RANGE_11_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_12_BASE,        APPLE_PCIE_MMIO_RANGE_12_SIZE); \
    MAP_DEVICE_RANGE (APPLE_CORE_SYSTEM_MMIO_RANGE_11_BASE, APPLE_CORE_SYSTEM_MMIO_RANGE_11_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_13_BASE,        APPLE_PCIE_MMIO_RANGE_13_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_14_BASE,        APPLE_PCIE_MMIO_RANGE_14_SIZE); \
    MAP_DEVICE_RANGE (APPLE_CORE_SYSTEM_MMIO_RANGE_12_BASE, APPLE_CORE_SYSTEM_MMIO_RANGE_12_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_15_BASE,        APPLE_PCIE_MMIO_RANGE_15_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_16_BASE,        APPLE_PCIE_MMIO_RANGE_16_SIZE); \
    MAP_DEVICE_RANGE (APPLE_CORE_SYSTEM_MMIO_RANGE_13_BASE, APPLE_CORE_SYSTEM_MMIO_RANGE_13_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_17_BASE,        APPLE_PCIE_MMIO_RANGE_17_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_18_BASE,        APPLE_PCIE_MMIO_RANGE_18_SIZE); \
    MAP_DEVICE_RANGE (APPLE_CORE_SYSTEM_MMIO_RANGE_14_BASE, APPLE_CORE_SYSTEM_MMIO_RANGE_14_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_19_BASE,        APPLE_PCIE_MMIO_RANGE_19_SIZE); \
    MAP_DEVICE_RANGE (APPLE_PCIE_MMIO_RANGE_20_BASE,        APPLE_PCIE_MMIO_RANGE_20_SIZE); \
    MAP_DEVICE_RANGE (APPLE_CORE_SYSTEM_MMIO_RANGE_15_BASE, APPLE_CORE_SYSTEM_MMIO_RANGE_15_SIZE); \
    MAP_DEVICE_RANGE (APPLE_CORE_SYSTEM_MMIO_RANGE_16_BASE, APPLE_CORE_SYSTEM_MMIO_RANGE_16_SIZE); \
    MAP_DEVICE_RANGE (APPLE_CORE_SYSTEM_MMIO_RANGE_17_BASE, APPLE_CORE_SYSTEM_MMIO_RANGE_17_SIZE); \
  } while (FALSE)

#include <Library/AppleMemoryInitPeiCommon.c.inc>
