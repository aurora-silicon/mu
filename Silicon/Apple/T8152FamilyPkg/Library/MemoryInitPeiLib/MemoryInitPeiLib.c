/**
 * @file MemoryInitPeiLib.c
 *
 * Page table setup, memory HOB setup, and MMU initialization for T8152
 * (Apple M6). Adapted from T6050FamilyPkg/Library/MemoryInitPeiLib.
 *
 * Copyright (c) 2026 Aurora Silicon
 * SPDX-License-Identifier: BSD-2-Clause-Patent
 */

#include <PiPei.h>

#include <Library/ArmMmuLib.h>
#include <Library/ArmPlatformLib.h>
#include <Library/BaseLib.h>
#include <Library/DebugLib.h>
#include <Library/HobLib.h>
#include <Library/MemoryAllocationLib.h>
#include <Library/PcdLib.h>
#include <Library/IoLib.h>
#include <Library/PrintLib.h>
#include <Library/AppleDTLib.h>

#include <AppendedRamdisk.h>
#include <IndustryStandard/AuraMtpHandoff.h>

// 12 T8152 core MMIO ranges + DRAM + framebuffer + terminator = 15 descriptors.
#define MAX_VIRTUAL_MEMORY_MAP_DESCRIPTORS  28

// T8152 laptop MTP SCM-over-RTKit carveout: 8 MiB at PcdAppleMtpStagingBase
// (TX ring, RX ring, wake ring, and 1 MiB staging/telemetry window; matches
// Platform/J804BoardPkg/AcpiTables/MTP.asl).
#define T8152_MTP_RESERVED_SIZE  0x800000ULL

#define DDR_ATTRIBUTES_CACHED    ARM_MEMORY_REGION_ATTRIBUTE_WRITE_BACK
#define DDR_ATTRIBUTES_UNCACHED  ARM_MEMORY_REGION_ATTRIBUTE_UNCACHED_UNBUFFERED

STATIC CONST EFI_GUID  mNtasiAppendedRamdiskLocationHobGuid =
  NTASI_APPENDED_RAMDISK_LOCATION_HOB_GUID;

VOID
BuildMemoryTypeInformationHob (
  VOID
  );

VOID
BuildVirtualMemoryMap (
  OUT ARM_MEMORY_REGION_DESCRIPTOR  **VirtualMemoryMap
  );

STATIC
VOID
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

STATIC
BOOLEAN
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

  return FALSE;
}

typedef struct {
  UINT64  RamBase;
  UINT64  RamTop;
  UINT64  FdBase;
  UINT64  FdTop;
  UINT64  UefiBase;
  UINT64  UefiTop;
} T8152_CARVEOUT_CTX;

STATIC
UINT64
ReadLe64 (
  IN CONST UINT8  *Bytes
  )
{
  return ((UINT64)Bytes[0]) |
         ((UINT64)Bytes[1] << 8) |
         ((UINT64)Bytes[2] << 16) |
         ((UINT64)Bytes[3] << 24) |
         ((UINT64)Bytes[4] << 32) |
         ((UINT64)Bytes[5] << 40) |
         ((UINT64)Bytes[6] << 48) |
         ((UINT64)Bytes[7] << 56);
}

STATIC
VOID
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
    BOOLEAN  Punched = FALSE;

    for (NextHob.Raw = GetHobList ();
         NextHob.Raw != NULL;
         NextHob.Raw = GetNextHob (EFI_HOB_TYPE_RESOURCE_DESCRIPTOR, NextHob.Raw))
    {
      if (NextHob.ResourceDescriptor->ResourceType == EFI_RESOURCE_SYSTEM_MEMORY) {
        UINT64  HobStart = NextHob.ResourceDescriptor->PhysicalStart;
        UINT64  HobTop   = HobStart + NextHob.ResourceDescriptor->ResourceLength;
        UINT64  OvStart  = (RangeBase > HobStart) ? RangeBase : HobStart;
        UINT64  OvTop    = (RangeTop < HobTop) ? RangeTop : HobTop;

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

STATIC
VOID
ReserveRangeExcludingProtected (
  IN CONST T8152_CARVEOUT_CTX  *Ctx,
  IN UINT64                    Base,
  IN UINT64                    Top
  )
{
  if (Base >= Top) {
    return;
  }

  if ((Base < Ctx->FdTop) && (Ctx->FdBase < Top)) {
    DEBUG ((DEBUG_WARN, "MemoryInitPeiLib: carveout [0x%lx, 0x%lx) overlaps FD; skipping FD\n", Base, Top));
    if (Base < Ctx->FdBase) {
      ReserveRangeExcludingProtected (Ctx, Base, Ctx->FdBase);
    }
    if (Top > Ctx->FdTop) {
      ReserveRangeExcludingProtected (Ctx, Ctx->FdTop, Top);
    }
    return;
  }

  if ((Base < Ctx->UefiTop) && (Ctx->UefiBase < Top)) {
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

STATIC
int
ReserveCarveoutCallback (
  IN VOID          *Context,
  IN dt_node_t     *Node,
  IN int           Depth,
  IN CONST CHAR8   *Key,
  IN VOID          *Value,
  IN UINTN         Length
  )
{
  CONST T8152_CARVEOUT_CTX  *Ctx = Context;
  UINT64                    Base;
  UINT64                    Size;
  UINT64                    Top;

  if ((AsciiStrnCmp (Key, "region-id-", 10) != 0) || (Length < 2 * sizeof (UINT64))) {
    return 0;
  }

  // region-id-24 describes usable DRAM itself, not a firmware carveout.
  if (AsciiStrnCmp (Key, "region-id-24", 13) == 0) {
    return 0;
  }

  Base = ReadLe64 ((CONST UINT8 *)Value);
  Size = ReadLe64 ((CONST UINT8 *)Value + sizeof (UINT64));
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
  if (Top <= MAX_UINT64 - EFI_PAGE_MASK) {
    Top = ALIGN_VALUE (Top, EFI_PAGE_SIZE);
  }

  if (Top > Ctx->RamTop) {
    Top = Ctx->RamTop & ~(UINT64)EFI_PAGE_MASK;
  }

  ReserveRangeExcludingProtected (Ctx, Base, Top);
  DEBUG ((DEBUG_INFO, "MemoryInitPeiLib: reserved ADT carveout %a [0x%lx, 0x%lx)\n", Key, Base, Top));
  return 0;
}

STATIC
VOID
ReserveAdtCarveouts (
  IN EFI_PHYSICAL_ADDRESS  SystemMemoryBase,
  IN EFI_PHYSICAL_ADDRESS  SystemMemoryTop,
  IN EFI_PHYSICAL_ADDRESS  FdBase,
  IN EFI_PHYSICAL_ADDRESS  FdTop,
  IN EFI_PHYSICAL_ADDRESS  UefiMemoryBase,
  IN UINT64                UefiMemorySize
  )
{
  dt_node_t           *Carveouts;
  T8152_CARVEOUT_CTX  Ctx;

  Carveouts = dt_get ("/chosen/carveout-memory-map");
  if (Carveouts == NULL) {
    return;
  }

  Ctx.RamBase  = SystemMemoryBase;
  Ctx.RamTop   = SystemMemoryTop;
  Ctx.FdBase   = FdBase;
  Ctx.FdTop    = FdTop;
  Ctx.UefiBase = UefiMemoryBase;
  Ctx.UefiTop  = (UefiMemorySize <= MAX_UINT64 - UefiMemoryBase) ?
                 (UefiMemoryBase + UefiMemorySize) : MAX_UINT64;

  dt_parse (Carveouts, -1, NULL, NULL, NULL, ReserveCarveoutCallback, &Ctx);
}

STATIC
EFI_STATUS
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
      !ReserveMemoryRegion (Base, (UINT32)Size))
  {
    DEBUG ((DEBUG_ERROR, "MemoryInitPeiLib: copied boot handoff conflicts with reserved memory\n"));
    return EFI_COMPROMISED_DATA;
  }

  DEBUG ((DEBUG_INFO, "MemoryInitPeiLib: reserved copied boot handoff 0x%lx..0x%lx\n", Base, Top));
  return EFI_SUCCESS;
}

STATIC
EFI_STATUS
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

  if (dt_get ("/arm-io/mtp") == NULL) {
    return EFI_SUCCESS;
  }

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
      return EFI_COMPROMISED_DATA;
    }

    Disabled = (UINT32)Policy[0] | ((UINT32)Policy[1] << 8) |
               ((UINT32)Policy[2] << 16) | ((UINT32)Policy[3] << 24);
    if (Disabled == 1) {
      return EFI_SUCCESS;
    }

    if (Disabled != 0) {
      return EFI_COMPROMISED_DATA;
    }
  }

  if (Base > MAX_UINT64 - T8152_MTP_RESERVED_SIZE) {
    return EFI_COMPROMISED_DATA;
  }

  Top              = Base + T8152_MTP_RESERVED_SIZE;
  SystemMemoryBase = PcdGet64 (PcdSystemMemoryBase);
  if (SystemMemoryTop < SystemMemoryBase) {
    return EFI_COMPROMISED_DATA;
  }

  if ((Top <= SystemMemoryBase) || (Base >= SystemMemoryTop)) {
    DEBUG ((DEBUG_INFO, "MemoryInitPeiLib: active T8152 MTP lies outside guest RAM\n"));
    return EFI_SUCCESS;
  }

  if ((Base < SystemMemoryBase) || (Top > SystemMemoryTop) ||
      ((Base < FdTop) && (PcdGet64 (PcdFdBaseAddress) < Top)) ||
      (UefiMemorySize > MAX_UINT64 - UefiMemoryBase) ||
      ((Base < UefiMemoryBase + UefiMemorySize) && (UefiMemoryBase < Top)) ||
      !ReserveMemoryRegion (Base, (UINT32)T8152_MTP_RESERVED_SIZE))
  {
    DEBUG ((DEBUG_ERROR, "MemoryInitPeiLib: active T8152 MTP conflicts with guest memory\n"));
    return EFI_COMPROMISED_DATA;
  }

  DEBUG ((DEBUG_INFO, "MemoryInitPeiLib: reserved active T8152 MTP [0x%Lx, 0x%Lx)\n", Base, Top));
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
      DEBUG ((DEBUG_ERROR, "MemoryInitPeiLib: appended ramdisk lies outside T8152 system RAM\n"));
      return EFI_COMPROMISED_DATA;
    }

    ReserveMemoryRegion (FdTop, (UINT32)AppendedReservationSize);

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

  // Reserve per-CPU carveouts where present; skip absent/fused-off CPU slots.
  for (int i = 0; i < (int)PcdGet32 (PcdCoreCount); i++) {
    CHAR8      CpuNodeName[16];
    UINTN      CarveoutLength = 0;
    dt_node_t  *CpuNode;
    UINT32     *Carveout;

    AsciiSPrint (CpuNodeName, ARRAY_SIZE (CpuNodeName), "/cpus/cpu%d", i);
    CpuNode = dt_get (CpuNodeName);
    if (CpuNode == NULL) {
      DEBUG ((DEBUG_INFO, "MemoryPeim: no %a node, skipping its carveout\n", CpuNodeName));
      continue;
    }

    Carveout = (UINT32 *)dt_node_prop (CpuNode, "cpm-impl-reg", &CarveoutLength);
    if ((Carveout == NULL) || (CarveoutLength < 4 * sizeof (UINT32))) {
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

  ReserveAdtCarveouts (
    PcdGet64 (PcdSystemMemoryBase),
    SystemMemoryTop,
    PcdGet64 (PcdFdBaseAddress),
    FdTop,
    UefiMemoryBase,
    UefiMemorySize
    );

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
  UINTN                         Index = 0;
  ARM_MEMORY_REGION_DESCRIPTOR  *VirtualMemoryTable;

  ASSERT (VirtualMemoryMap != NULL);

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

#define MAP_DEVICE_RANGE(Base, Size)                                         \
  do {                                                                       \
    VirtualMemoryTable[Index].PhysicalBase = (Base);                         \
    VirtualMemoryTable[Index].VirtualBase  = (Base);                         \
    VirtualMemoryTable[Index].Length       = (Size);                         \
    VirtualMemoryTable[Index].Attributes   = ARM_MEMORY_REGION_ATTRIBUTE_DEVICE; \
    Index++;                                                                 \
  } while (FALSE)

  // Unconditional T8152 MMIO map (pairwise-disjoint, verified against J804/J873 ADT).
  MAP_DEVICE_RANGE (0x300700000ULL, 0xD0000);   // pmgr-child reg[0]
  MAP_DEVICE_RANGE (0x301000000ULL, 0x1cc000);  // AIC3
  MAP_DEVICE_RANGE (0x308128000ULL, 0x8000);    // DockChannel
  MAP_DEVICE_RANGE (0x308280000ULL, 0x80000);   // pmgr-child reg[1] (NUB, incl. WD1 at 0x3082b0000)
  MAP_DEVICE_RANGE (0x308900000ULL, 0x110000);  // nub-spmi-a0 + nub-spmi-a1
  MAP_DEVICE_RANGE (0x314700000ULL, 0x20000);   // mtp ASCWrap-v8 post-office
  MAP_DEVICE_RANGE (0x316000000ULL, 0x30000);   // ans ASCWrap-v8 post-office
  MAP_DEVICE_RANGE (0x321600000ULL, 0x74000);   // ans ASC wrapper
  MAP_DEVICE_RANGE (0x325C50000ULL, 0xC000);    // sart-ans v4
  MAP_DEVICE_RANGE (0x325CC0000ULL, 0x60000);   // ans NVMe + NVMMU
  MAP_DEVICE_RANGE (0x331200000ULL, 0x4000);    // uart0 / carrier vUART
  MAP_DEVICE_RANGE (0x408000000ULL, 0xC000000); // ATC1 + ATC3 USB-C/USB4 blocks

#undef MAP_DEVICE_RANGE

  Index--;

  // System DRAM
  VirtualMemoryTable[++Index].PhysicalBase = PcdGet64 (PcdSystemMemoryBase);
  VirtualMemoryTable[Index].VirtualBase    = PcdGet64 (PcdSystemMemoryBase);
  VirtualMemoryTable[Index].Length         = PcdGet64 (PcdSystemMemorySize);
  VirtualMemoryTable[Index].Attributes     = CacheAttributes;

  // Framebuffer
  VirtualMemoryTable[++Index].PhysicalBase = PcdGet64 (PcdFrameBufferAddress);
  VirtualMemoryTable[Index].VirtualBase    = PcdGet64 (PcdFrameBufferAddress);
  VirtualMemoryTable[Index].Length         = PcdGet64 (PcdFrameBufferSize);
  VirtualMemoryTable[Index].Attributes     = ARM_MEMORY_REGION_ATTRIBUTE_UNCACHED_UNBUFFERED;

  // Terminator
  VirtualMemoryTable[++Index].PhysicalBase = 0;
  VirtualMemoryTable[Index].VirtualBase    = 0;
  VirtualMemoryTable[Index].Length         = 0;
  VirtualMemoryTable[Index].Attributes     = (ARM_MEMORY_REGION_ATTRIBUTES)0;

  ASSERT ((Index + 1) <= MAX_VIRTUAL_MEMORY_MAP_DESCRIPTORS);
  *VirtualMemoryMap = VirtualMemoryTable;
}
