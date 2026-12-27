/** @file
  Shared Apple Silicon PEI memory initialization, HOB setup, and MMU mapping.

  SoC family packages include this file from Library/MemoryInitPeiLib/MemoryInitPeiLib.c
  after:
    - including their <Library/<SoC>FamilyVirtualMemoryMapDefines.h>
    - defining MAX_VIRTUAL_MEMORY_MAP_DESCRIPTORS
    - defining APPLE_MEMINIT_MAP_MMIO_RANGES() using MAP_DEVICE_RANGE(Base, Size)
    - optionally defining APPLE_MEMINIT_SOC_NAME (string literal for diagnostics)
    - optionally defining APPLE_MEMINIT_ENABLE_WIRELESS_HANDOFF to 1 when
      NTASI_ENABLE_WIRELESS_DART_HANDOFF is enabled on a wireless-capable SoC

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

#if defined (APPLE_MEMINIT_ENABLE_WIRELESS_HANDOFF) && APPLE_MEMINIT_ENABLE_WIRELESS_HANDOFF
#include <Library/NtasiWirelessReservationLib.h>
#include <IndustryStandard/WirelessHandoff.h>
#endif

#ifndef APPLE_MEMINIT_SOC_NAME
#define APPLE_MEMINIT_SOC_NAME  "Apple"
#endif

#ifndef EFI_NOT_FOUND
#define EFI_NOT_FOUND  ((EFI_STATUS)(0x8000000000000000ULL | 14ULL))
#endif

#ifndef EFI_ABORTED
#define EFI_ABORTED    ((EFI_STATUS)(0x8000000000000000ULL | 21ULL))
#endif

#define DDR_ATTRIBUTES_CACHED    ARM_MEMORY_REGION_ATTRIBUTE_WRITE_BACK
#define DDR_ATTRIBUTES_UNCACHED  ARM_MEMORY_REGION_ATTRIBUTE_UNCACHED_UNBUFFERED

STATIC CONST EFI_GUID  mNtasiAppendedRamdiskLocationHobGuid =
  NTASI_APPENDED_RAMDISK_LOCATION_HOB_GUID;

#if defined (APPLE_MEMINIT_ENABLE_WIRELESS_HANDOFF) && APPLE_MEMINIT_ENABLE_WIRELESS_HANDOFF
STATIC CONST EFI_GUID  mNtasiWirelessDartReservationHobGuid =
  NTASI_WIRELESS_DART_RESERVATION_HOB_GUID;
#endif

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
//   EFI_SUCCESS   - carved and reserved cleanly
//   EFI_ABORTED   - system memory overlaps only in part (cannot safely reserve)
//   EFI_NOT_FOUND - no system memory HOB overlaps the range
//
STATIC EFI_STATUS
ReserveMemoryRegion (
  IN EFI_PHYSICAL_ADDRESS  ReservedRegionBase,
  IN UINT32                ReservedRegionSize
  )
{
  EFI_RESOURCE_ATTRIBUTE_TYPE  ResourceAttributes;
  EFI_PHYSICAL_ADDRESS         ReservedRegionTop;
  EFI_PHYSICAL_ADDRESS         ResourceTop;
  EFI_PEI_HOB_POINTERS         NextHob;
  UINT64                       ResourceLength;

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
      return EFI_SUCCESS;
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
      return EFI_ABORTED;
    }

    NextHob.Raw = GET_NEXT_HOB (NextHob);
  }

  DEBUG ((
    DEBUG_WARN,
    "MemoryInitPeiLib: 0x%lx..0x%lx is outside system memory; nothing to reserve\n",
    ReservedRegionBase,
    ReservedRegionTop
    ));
  return EFI_NOT_FOUND;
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
  UINT64                  Top;
  UINT64                  Size;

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

  Top  = ALIGN_VALUE (AdtBase + BootArgs->devtree_size, EFI_PAGE_SIZE);
  Size = Top - Base;
  if ((Top > SystemMemoryTop) || (Size > MAX_UINT32) ||
      ((Base < FdTop) && (PcdGet64 (PcdFdBaseAddress) < Top)) ||
      (UefiMemorySize > MAX_UINT64 - UefiMemoryBase) ||
      ((Base < UefiMemoryBase + UefiMemorySize) && (UefiMemoryBase < Top)) ||
      EFI_ERROR (ReserveMemoryRegion (Base, (UINT32)Size)))
  {
    DEBUG ((DEBUG_ERROR, "MemoryInitPeiLib: copied boot handoff conflicts with reserved memory\n"));
    return EFI_COMPROMISED_DATA;
  }

  DEBUG ((DEBUG_INFO, "MemoryInitPeiLib: reserved copied boot handoff 0x%lx..0x%lx\n", Base, Top));
  return EFI_SUCCESS;
}

//
// Reserve the 2 MiB MTP carveout ([1 MiB firmware staging | 1 MiB RTKit grant
// pool]) at FixedPcdGet64 (PcdAppleMtpStagingBase) when configured, not
// disabled by Aura (/chosen/aura,windows-mtp-disabled), and /arm-io/mtp exists
// in the live ADT.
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

  Base = FixedPcdGet64 (PcdAppleMtpStagingBase);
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

  if (dt_get ("/arm-io/mtp") == NULL) {
    return EFI_SUCCESS;
  }

  if (Base > MAX_UINT64 - AURA_J813_MTP_RESERVED_SIZE) {
    return EFI_COMPROMISED_DATA;
  }

  Top              = Base + AURA_J813_MTP_RESERVED_SIZE;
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
      EFI_ERROR (ReserveMemoryRegion (Base, (UINT32)AURA_J813_MTP_RESERVED_SIZE)))
  {
    DEBUG ((DEBUG_ERROR, "MemoryInitPeiLib: active MTP conflicts with guest memory\n"));
    return EFI_COMPROMISED_DATA;
  }

  DEBUG ((DEBUG_INFO, "MemoryInitPeiLib: reserved active MTP [0x%Lx, 0x%Lx)\n", Base, Top));
  return EFI_SUCCESS;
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
  CONST NTASI_APPENDED_RAMDISK_HEADER  *AppendedHeader;
  UINT64                               AppendedReservationSize;
  EFI_PHYSICAL_ADDRESS                 AppendedTop;
  NTASI_APPENDED_RAMDISK_LOCATION      AppendedLocation;
  EFI_STATUS                           Status;

#if defined (APPLE_MEMINIT_ENABLE_WIRELESS_HANDOFF) && APPLE_MEMINIT_ENABLE_WIRELESS_HANDOFF
  {
    EFI_PHYSICAL_ADDRESS  EarlySystemMemoryTop;
    EFI_PHYSICAL_ADDRESS  EarlyWirelessDartBase;
    UINT32                EarlyWirelessDartSize;

    EarlySystemMemoryTop = (EFI_PHYSICAL_ADDRESS)PcdGet64 (PcdSystemMemoryBase) +
                           (EFI_PHYSICAL_ADDRESS)PcdGet64 (PcdSystemMemorySize);
    if (NtasiDeriveWirelessReservation (
          PcdGet64 (PcdSystemMemoryBase),
          EarlySystemMemoryTop,
          &EarlyWirelessDartBase,
          &EarlyWirelessDartSize
          ))
    {
      PatchPcdSet64 (PcdAppleWirelessDartPageTableBase, EarlyWirelessDartBase);
      PatchPcdSet32 (PcdAppleWirelessDartPageTableSize, EarlyWirelessDartSize);
    }
  }
#endif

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
          EfiBootServicesData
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

    if (EFI_ERROR (ReserveMemoryRegion (FdTop, (UINT32)AppendedReservationSize))) {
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

#if defined (APPLE_MEMINIT_ENABLE_WIRELESS_HANDOFF) && APPLE_MEMINIT_ENABLE_WIRELESS_HANDOFF
  {
    EFI_PHYSICAL_ADDRESS  WirelessDartBase;
    UINT32                WirelessDartSize;

    WirelessDartBase = PcdGet64 (PcdAppleWirelessDartPageTableBase);
    WirelessDartSize = PcdGet32 (PcdAppleWirelessDartPageTableSize);
    if (WirelessDartBase != 0) {
      if (!NtasiValidateWirelessHandoffV2 (
             WirelessDartBase,
             WirelessDartSize,
             SystemMemoryTop
             ))
      {
        DEBUG ((
          DEBUG_ERROR,
          "MemoryInitPeiLib: wireless: invalid ABI v2 descriptor at derived 0x%lx/+0x%x; wireless withheld\n",
          WirelessDartBase,
          WirelessDartSize
          ));
        PatchPcdSet64 (PcdAppleWirelessDartPageTableBase, 0);
        PatchPcdSet32 (PcdAppleWirelessDartPageTableSize, 0);
      } else {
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
  }
#endif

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
      (UINT32)(((UINT64)Carveout[3] << 32) | Carveout[2])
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

#if defined (APPLE_MEMINIT_ENABLE_WIRELESS_HANDOFF) && APPLE_MEMINIT_ENABLE_WIRELESS_HANDOFF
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
#endif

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
