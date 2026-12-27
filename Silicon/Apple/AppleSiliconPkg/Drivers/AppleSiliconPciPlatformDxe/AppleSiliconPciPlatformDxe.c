/**
 * Copyright (c) 2023, amarioguy (AppleWOA authors).
 * 
 * Module Name:
 *     AppleSiliconPciPlatformDxe.c
 * 
 * Abstract:
 *     Platform specific driver for Apple silicon platforms to bring up PCIe root ports/link devices.
 * 
 * Environment:
 *     UEFI DXE (Driver Execution Environment).
 * 
 * License:
 *     SPDX-License-Identifier: (BSD-2-Clause-Patent OR MIT) AND GPL-2.0
 * 
 *     Original code basis is from the Asahi Linux project, original copyright and author notices below.
 *     Copyright (C) 2021 Alyssa Rosenzweig <alyssa@rosenzweig.io>
 *     Copyright (C) 2021 Google LLC
 *     Copyright (C) 2021 Corellium LLC
 *     Copyright (C) 2021 Mark Kettenis <kettenis@openbsd.org>
 * 
 *     Original authors of the Linux code:
 *     Author: Alyssa Rosenzweig <alyssa@rosenzweig.io>
 *     Author: Marc Zyngier <maz@kernel.org>
*/

#include <PiDxe.h>
#include <Uefi.h>
#include <Library/BaseLib.h>
#include <Library/DebugLib.h>
#include <Library/IoLib.h>
#include <Library/MemoryAllocationLib.h>
#include <Library/UefiBootServicesTableLib.h>
#include <Library/UefiLib.h>
#include <Library/ArmLib.h>
#include <Library/PrintLib.h>
#include <Library/DxeServicesLib.h>
#include <Library/PciLib.h>
#include <Library/PciSegmentLib.h>
#include <Library/PciExpressLib.h>
#include <IndustryStandard/Pci.h>
#include <Library/TimerLib.h>
#include <Protocol/EmbeddedGpio.h>
#include <Drivers/AppleSiliconPciPlatformDxe.h>

//
// This driver's purpose is to bring up the PCIe root ports and link devices.
// As such, this also needs to register MSIs (which will be handled by the AIC driver)
// This will be run after AIC is brought up, but before the default UEFI PCIe driver runs.
//

STATIC UINT16
ReadLe16 (
  IN CONST UINT8  *Bytes
  )
{
  return (UINT16)((UINT16)Bytes[0] | ((UINT16)Bytes[1] << 8));
}

STATIC UINT32
ReadLe32 (
  IN CONST UINT8  *Bytes
  )
{
  return (UINT32)Bytes[0] |
         ((UINT32)Bytes[1] << 8) |
         ((UINT32)Bytes[2] << 16) |
         ((UINT32)Bytes[3] << 24);
}

STATIC UINT64
ReadLe64 (
  IN CONST UINT8  *Bytes
  )
{
  return (UINT64)ReadLe32 (Bytes) | ((UINT64)ReadLe32 (Bytes + 4) << 32);
}

STATIC BOOLEAN
DtCompatHas (
  IN CONST CHAR8  *Compat,
  IN UINTN        CompatLen,
  IN CONST CHAR8  *Needle
  )
{
  UINTN  NeedleLen;
  UINTN  Offset;
  UINTN  EntryLen;

  if ((Compat == NULL) || (CompatLen == 0) || (Needle == NULL)) {
    return FALSE;
  }

  NeedleLen = AsciiStrLen (Needle);
  Offset    = 0;
  while (Offset < CompatLen) {
    EntryLen = 0;
    while ((Offset + EntryLen < CompatLen) && (Compat[Offset + EntryLen] != '\0')) {
      EntryLen++;
    }

    if ((EntryLen == NeedleLen) && (AsciiStrnCmp (Compat + Offset, Needle, NeedleLen) == 0)) {
      return TRUE;
    }

    Offset += EntryLen + 1;
  }

  return FALSE;
}

#define APPLE_PMGR_DEVICE_SIZE   48u
#define APPLE_PMGR_FLAG_VIRTUAL  0x10u
#define APPLE_PMGR_DEV_DISABLE   BIT(10)
#define APPLE_PMGR_PS_ACTIVE     0xFu
#define APPLE_PMGR_DIE_OFFSET    0x2000000000ULL

typedef struct {
  UINT32   SharedRegs;
  UINT32   PerPortRegs;
  UINT32   PortCount;
  BOOLEAN  AllowLegacyPhyFallback;
  BOOLEAN  IsT602xOrNewer;
} APPLE_APCIE_LAYOUT;

//
// Verify that all real (non-virtual) PMGR clock-gates declared on ApcieNode
// are actively powered (PS_ACTUAL == 0xF, DEV_DISABLE clear) before touching
// any APCIE/PHY MMIO. Mirrors Aura's pmgr_adt_is_powered() across u8 (M1/M2)
// and u16 (M2 Pro..M6) device tables, ps-regs and ps-groups, /arm-io/pmgr and
// /arm-io/pmgr-child, and multi-die die-stride.
//
STATIC BOOLEAN
ApcieControllerIsPowered (
  IN dt_node_t  *ApcieNode
  )
{
  CONST UINT8  *Gates;
  UINTN        GatesLen;
  dt_node_t    *PmgrNode;
  CONST UINT8  *Devs;
  UINTN        DevsLen;
  CONST UINT8  *PsTable;
  UINTN        PsTableLen;
  BOOLEAN      UseGroups;
  BOOLEAN      UseU8Id;
  UINTN        DevCount;
  UINT64       DieStride;
  CONST UINT8  *StrideProp;
  UINTN        StrideLen;
  UINTN        GateOff;

  if (ApcieNode == NULL) {
    return FALSE;
  }

  GatesLen = 0;
  Gates    = (CONST UINT8 *)dt_node_prop (ApcieNode, "clock-gates", &GatesLen);
  if (Gates == NULL) {
    // Minimal/synthetic ADT without PMGR clock-gates metadata.
    return TRUE;
  }

  if ((GatesLen == 0) || ((GatesLen % sizeof (UINT32)) != 0)) {
    DEBUG ((DEBUG_WARN, "%a - apcie clock-gates property malformed (len=%u); skipping\n", __FUNCTION__, (UINT32)GatesLen));
    return FALSE;
  }

  PmgrNode = dt_get ("/arm-io/pmgr");
  DevsLen  = 0;
  Devs     = (PmgrNode != NULL) ? (CONST UINT8 *)dt_node_prop (PmgrNode, "devices", &DevsLen) : NULL;
  if ((PmgrNode == NULL) || (Devs == NULL) || (DevsLen < APPLE_PMGR_DEVICE_SIZE)) {
    dt_node_t  *ChildNode = dt_get ("/arm-io/pmgr-child");
    if (ChildNode != NULL) {
      PmgrNode = ChildNode;
      DevsLen  = 0;
      Devs     = (CONST UINT8 *)dt_node_prop (PmgrNode, "devices", &DevsLen);
    }
  }

  if ((PmgrNode == NULL) || (Devs == NULL) || (DevsLen < APPLE_PMGR_DEVICE_SIZE) ||
      ((DevsLen % APPLE_PMGR_DEVICE_SIZE) != 0))
  {
    DEBUG ((DEBUG_WARN, "%a - apcie declares clock-gates but PMGR devices table is unavailable; failing closed\n", __FUNCTION__));
    return FALSE;
  }

  UseGroups  = FALSE;
  PsTableLen = 0;
  PsTable    = (CONST UINT8 *)dt_node_prop (PmgrNode, "ps-regs", &PsTableLen);
  if ((PsTable == NULL) || (PsTableLen < 12u)) {
    PsTableLen = 0;
    PsTable    = (CONST UINT8 *)dt_node_prop (PmgrNode, "ps-groups", &PsTableLen);
    UseGroups  = TRUE;
  }

  if ((PsTable == NULL) || (PsTableLen < 12u) || ((PsTableLen % 12u) != 0)) {
    DEBUG ((DEBUG_WARN, "%a - PMGR missing valid ps-regs/ps-groups; failing closed\n", __FUNCTION__));
    return FALSE;
  }

  DevCount = DevsLen / APPLE_PMGR_DEVICE_SIZE;
  UseU8Id  = (DevCount >= 2u) && (Devs[3] != Devs[APPLE_PMGR_DEVICE_SIZE + 3u]);

  DieStride  = APPLE_PMGR_DIE_OFFSET;
  StrideLen  = 0;
  StrideProp = (CONST UINT8 *)dt_node_prop (PmgrNode, "die-stride", &StrideLen);
  if ((StrideProp != NULL) && (StrideLen == sizeof (UINT64))) {
    UINT64  Parsed = ReadLe64 (StrideProp);
    if (Parsed != 0ULL) {
      DieStride = Parsed;
    }
  }

  for (GateOff = 0; GateOff < GatesLen; GateOff += sizeof (UINT32)) {
    UINT32       GateEntry = ReadLe32 (Gates + GateOff);
    UINT16       DevId     = (UINT16)(GateEntry & 0xFFFFu);
    UINT8        Die       = (UINT8)((GateEntry >> 28) & 0xFu);
    CONST UINT8  *FoundEnt = NULL;
    UINTN        Idx;
    UINT32       PsIdx;
    UINT32       DevOff;
    UINT32       RegIdx;
    UINT32       BaseRegOff;
    UINT64       PmgrBase;
    UINT64       PsAddr;
    UINT32       PsVal;

    if (DevId == 0u) {
      DEBUG ((DEBUG_WARN, "%a - apcie clock-gate entry has zero device ID; failing closed\n", __FUNCTION__));
      return FALSE;
    }

    for (Idx = 0; Idx < DevCount; Idx++) {
      CONST UINT8  *Ent   = Devs + Idx * APPLE_PMGR_DEVICE_SIZE;
      UINT16       EntId  = UseU8Id ? (UINT16)Ent[3] : ReadLe16 (Ent + 26u);
      if (EntId == DevId) {
        FoundEnt = Ent;
        break;
      }
    }

    if (FoundEnt == NULL) {
      DEBUG ((DEBUG_WARN, "%a - apcie clock-gate ID 0x%x not found in PMGR; failing closed\n", __FUNCTION__, DevId));
      return FALSE;
    }

    if ((FoundEnt[0] & APPLE_PMGR_FLAG_VIRTUAL) != 0u) {
      continue;
    }

    if (UseGroups) {
      UINT32  GroupWord = ReadLe32 (FoundEnt + 16u);
      PsIdx  = (GroupWord >> 24) & 0xFFu;
      DevOff = GroupWord & 0xFFFFFFu;
    } else {
      PsIdx  = FoundEnt[11];
      DevOff = ((UINT32)FoundEnt[10]) << 3;
    }

    if (((UINTN)PsIdx + 1u) * 12u > PsTableLen) {
      DEBUG ((DEBUG_WARN, "%a - PMGR ps index %u out of range; failing closed\n", __FUNCTION__, PsIdx));
      return FALSE;
    }

    RegIdx     = ReadLe32 (PsTable + (UINTN)PsIdx * 12u);
    BaseRegOff = ReadLe32 (PsTable + (UINTN)PsIdx * 12u + 4u);
    PmgrBase   = 0ULL;
    if ((dt_node_reg (PmgrNode, RegIdx, &PmgrBase, NULL) != 0) || (PmgrBase == 0ULL)) {
      DEBUG ((DEBUG_WARN, "%a - PMGR reg[%u] unavailable; failing closed\n", __FUNCTION__, RegIdx));
      return FALSE;
    }

    PsAddr = PmgrBase + (UINT64)BaseRegOff + (UINT64)DevOff + ((UINT64)Die * DieStride);
    PsVal  = MmioRead32 ((UINTN)PsAddr);
    if (((PsVal & APPLE_PMGR_DEV_DISABLE) != 0u) || (((PsVal >> 4) & 0xFu) != APPLE_PMGR_PS_ACTIVE)) {
      DEBUG ((
        DEBUG_WARN,
        "%a - apcie clock-gate 0x%x (die %u) unpowered (PS@0x%llx=0x%x); failing closed\n",
        __FUNCTION__,
        DevId,
        Die,
        PsAddr,
        PsVal
        ));
      return FALSE;
    }
  }

  return TRUE;
}

STATIC BOOLEAN
ResolveApcieLayout (
  IN  dt_node_t           *ApcieNode,
  OUT APPLE_APCIE_LAYOUT  *Layout
  )
{
  CONST CHAR8  *Compat;
  UINTN        CompatLen;
  CONST UINT8  *PortsProp;
  UINTN        PortsLen;
  CONST VOID   *RegProp;
  UINTN        RegLen;
  UINT32       SharedRegs;
  UINT32       PortCount;
  UINT32       TotalRegs;
  UINT32       PerPortRegs;
  BOOLEAN      AllowLegacyPhyFallback;
  BOOLEAN      IsT602xOrNewer;

  if ((ApcieNode == NULL) || (Layout == NULL)) {
    return FALSE;
  }

  CompatLen = 0;
  Compat    = (CONST CHAR8 *)dt_prop (ApcieNode, "compatible", &CompatLen);
  if ((Compat == NULL) || (CompatLen == 0)) {
    DEBUG ((DEBUG_WARN, "%a - apcie node missing compatible property; skipping\n", __FUNCTION__));
    return FALSE;
  }

  //
  // T8142 (M5) and T8152 (M6) use distinct AUS5 / storage-gate PCIe bringup
  // owned by hypervisor/OS handoff; never poke generic APCIE MMIO on them.
  //
  if (DtCompatHas (Compat, CompatLen, "apcie,t8142") ||
      DtCompatHas (Compat, CompatLen, "apcie,t8152"))
  {
    DEBUG ((DEBUG_INFO, "%a - skipping generic PCIe setup on T8142/T8152\n", __FUNCTION__));
    return FALSE;
  }

  AllowLegacyPhyFallback = FALSE;
  IsT602xOrNewer         = TRUE;
  if (DtCompatHas (Compat, CompatLen, "apcie,t8103") ||
      DtCompatHas (Compat, CompatLen, "apcie,t6000") ||
      DtCompatHas (Compat, CompatLen, "apcie,t8112"))
  {
    SharedRegs             = 6;
    AllowLegacyPhyFallback = TRUE;
    IsT602xOrNewer         = FALSE;
  } else if (DtCompatHas (Compat, CompatLen, "apcie,t8122") ||
             DtCompatHas (Compat, CompatLen, "apcie,t6030") ||
             DtCompatHas (Compat, CompatLen, "apcie,t8132") ||
             DtCompatHas (Compat, CompatLen, "apcie,t6040") ||
             DtCompatHas (Compat, CompatLen, "apcie,t6041") ||
             DtCompatHas (Compat, CompatLen, "apcie,t8140"))
  {
    SharedRegs = 7;
  } else if (DtCompatHas (Compat, CompatLen, "apcie,t6020") ||
             DtCompatHas (Compat, CompatLen, "apcie,t6031"))
  {
    SharedRegs = 8;
  } else if (DtCompatHas (Compat, CompatLen, "apcie,t6050") ||
             DtCompatHas (Compat, CompatLen, "apcie,t6051"))
  {
    SharedRegs = 16;
  } else {
    DEBUG ((DEBUG_WARN, "%a - unsupported apcie compatible; skipping\n", __FUNCTION__));
    return FALSE;
  }

  PortsLen  = 0;
  PortsProp = (CONST UINT8 *)dt_prop (ApcieNode, "#ports", &PortsLen);
  if ((PortsProp == NULL) || (PortsLen != sizeof (UINT32))) {
    DEBUG ((DEBUG_WARN, "%a - apcie node missing valid #ports property; skipping\n", __FUNCTION__));
    return FALSE;
  }

  PortCount = ReadLe32 (PortsProp);
  if ((PortCount == 0) || (PortCount > APPLE_PCIE_MAX_PORTS)) {
    DEBUG ((DEBUG_WARN, "%a - apcie #ports %u out of range (1..%u); skipping\n", __FUNCTION__, PortCount, APPLE_PCIE_MAX_PORTS));
    return FALSE;
  }

  RegLen  = 0;
  RegProp = dt_prop (ApcieNode, "reg", &RegLen);
  if ((RegProp == NULL) || (RegLen == 0) || ((RegLen % 16) != 0)) {
    DEBUG ((DEBUG_WARN, "%a - apcie reg property invalid (len=%u); skipping\n", __FUNCTION__, (UINT32)RegLen));
    return FALSE;
  }

  TotalRegs = (UINT32)(RegLen / 16);
  if ((TotalRegs <= SharedRegs) || (((TotalRegs - SharedRegs) % PortCount) != 0)) {
    DEBUG ((
      DEBUG_WARN,
      "%a - apcie reg count %u incompatible with shared=%u ports=%u; skipping\n",
      __FUNCTION__,
      TotalRegs,
      SharedRegs,
      PortCount
      ));
    return FALSE;
  }

  PerPortRegs = (TotalRegs - SharedRegs) / PortCount;
  if (PerPortRegs < 4) {
    DEBUG ((
      DEBUG_WARN,
      "%a - apcie per-port reg count %u < 4; skipping\n",
      __FUNCTION__,
      PerPortRegs
      ));
    return FALSE;
  }

  Layout->SharedRegs             = SharedRegs;
  Layout->PerPortRegs            = PerPortRegs;
  Layout->PortCount              = PortCount;
  Layout->AllowLegacyPhyFallback = AllowLegacyPhyFallback;
  Layout->IsT602xOrNewer         = IsT602xOrNewer;
  return TRUE;
}

//
// Description:
//   Gets the reset GPIO number for a given PCIe port.
//
// Return values:
//   EFI_SUCCESS           - GPIO number found
//   EFI_NOT_FOUND         - function-perst missing or malformed
//   EFI_INVALID_PARAMETER - NULL argument
//
STATIC EFI_STATUS
AppleSiliconPciePlatformDxeGetResetGpios (
  IN  dt_node_t             *SubNode,
  IN  UINT32                Index,
  OUT APPLE_PCIE_GPIO_DESC  *Desc
  )
{
  UINTN        Len;
  CONST UINT8  *FunctionPerst;

  if ((SubNode == NULL) || (Desc == NULL)) {
    return EFI_INVALID_PARAMETER;
  }

  Len           = 0;
  FunctionPerst = (CONST UINT8 *)dt_node_prop (SubNode, "function-perst", &Len);
  if ((FunctionPerst == NULL) || (Len < 4 * sizeof (UINT32))) {
    DEBUG ((
      DEBUG_WARN,
      "%a - port %u missing/short function-perst (ptr=%p len=%u)\n",
      __FUNCTION__,
      Index,
      FunctionPerst,
      (UINT32)Len
      ));
    return EFI_NOT_FOUND;
  }

  Desc->GpioNum            = ReadLe32 (FunctionPerst + 2 * sizeof (UINT32));
  Desc->GpioActivePolarity = (ReadLe32 (FunctionPerst + 3 * sizeof (UINT32)) == 0);
  DEBUG ((DEBUG_INFO, "%a - GPIO found is 0x%x, polarity is 0x%x\n", __FUNCTION__, Desc->GpioNum, Desc->GpioActivePolarity));
  return EFI_SUCCESS;
}

STATIC VOID
AppleSiliconPcieSetBits (
  IN UINT32  BitsToSet,
  IN UINTN   Address
  )
{
  UINT32  OriginalValue;
  UINT32  UpdatedValue;
  UINT32  NewValue;

  OriginalValue = MmioRead32 (Address);
  DEBUG ((DEBUG_INFO, "%a - Original MMIO value for 0x%llx is 0x%x\n", __FUNCTION__, Address, OriginalValue));
  UpdatedValue = OriginalValue | BitsToSet;
  DEBUG ((DEBUG_INFO, "%a - MMIO value to be written to 0x%llx is 0x%x\n", __FUNCTION__, Address, UpdatedValue));
  MmioWrite32 (Address, UpdatedValue);
  NewValue = MmioRead32 (Address);
  (VOID)NewValue;
  DEBUG ((DEBUG_INFO, "%a - MMIO value for 0x%llx that was read back is 0x%x\n", __FUNCTION__, Address, NewValue));
}

STATIC VOID
AppleSiliconPcieClearBits (
  IN UINT32  BitsToClear,
  IN UINTN   Address
  )
{
  UINT32  OriginalValue;
  UINT32  UpdatedValue;
  UINT32  NewValue;

  OriginalValue = MmioRead32 (Address);
  DEBUG ((DEBUG_INFO, "%a - Original MMIO value for 0x%llx is 0x%x\n", __FUNCTION__, Address, OriginalValue));
  UpdatedValue = OriginalValue & (~BitsToClear);
  DEBUG ((DEBUG_INFO, "%a - MMIO value to be written to 0x%llx is 0x%x\n", __FUNCTION__, Address, UpdatedValue));
  MmioWrite32 (Address, UpdatedValue);
  NewValue = MmioRead32 (Address);
  (VOID)NewValue;
  DEBUG ((DEBUG_INFO, "%a - MMIO value for 0x%llx that was read back is 0x%x\n", __FUNCTION__, Address, NewValue));
}

STATIC EFI_STATUS
AppleSiliconPciePlatformDxeSetupPciePort (
  IN APPLE_PCIE_COMPLEX_INFO  *PcieComplex,
  IN dt_node_t                *SubNode,
  IN UINT32                   PortIndex,
  IN BOOLEAN                  T602xOrNewer
  )
{
  APPLE_PCIE_DEVICE_PORT_INFO  *PciePortInfo;
  EFI_STATUS                   Status;
  APPLE_PCIE_GPIO_DESC         ResetGpioStruct;
  EMBEDDED_GPIO                *GpioProtocol;
  UINTN                        RetrievedGpioValue;
  BOOLEAN                      RefClk0Acked;
  BOOLEAN                      RefClk1Acked;
  BOOLEAN                      PortReady;
  BOOLEAN                      LinkUp;
  UINT32                       i;

  if ((PcieComplex == NULL) || (SubNode == NULL) || (PortIndex >= APPLE_PCIE_MAX_PORTS)) {
    return EFI_INVALID_PARAMETER;
  }

  Status = gBS->LocateProtocol (&gEmbeddedGpioProtocolGuid, NULL, (VOID **)&GpioProtocol);
  if (EFI_ERROR (Status)) {
    DEBUG ((DEBUG_ERROR, "%a: Couldn't find the Embedded GPIO protocol\n", __FUNCTION__));
    return Status;
  }

  Status = AppleSiliconPciePlatformDxeGetResetGpios (SubNode, PortIndex, &ResetGpioStruct);
  if (EFI_ERROR (Status)) {
    return Status;
  }

  PciePortInfo = AllocateZeroPool (sizeof (APPLE_PCIE_DEVICE_PORT_INFO));
  if (PciePortInfo == NULL) {
    return EFI_OUT_OF_RESOURCES;
  }

  PciePortInfo->Complex              = PcieComplex;
  PciePortInfo->DevicePortIndex      = PortIndex;
  PciePortInfo->PortSubNode          = SubNode;
  PciePortInfo->ResetGpioDesc        = ResetGpioStruct;
  PciePortInfo->DeviceBaseAddress    = PcieComplex->PortRegionBase[PortIndex];
  PciePortInfo->DevicePhyBaseAddress = PcieComplex->PortPhyRegionBase[PortIndex];

  DEBUG ((
    DEBUG_INFO,
    "%a - Reset GPIO number is 0x%x, device base 0x%llx, PHY base 0x%llx\n",
    __FUNCTION__,
    ResetGpioStruct.GpioNum,
    PciePortInfo->DeviceBaseAddress,
    PciePortInfo->DevicePhyBaseAddress
    ));

  //
  // Begin bringing up the PCIe device.
  //
  AppleSiliconPcieSetBits (PORT_APPCLK_EN, PciePortInfo->DeviceBaseAddress + PORT_APPCLK);

  //
  // Per Asahi U-Boot, assert PERST#.
  //
  RetrievedGpioValue = 0;
  Status             = GpioProtocol->Get (GpioProtocol, ResetGpioStruct.GpioNum, &RetrievedGpioValue);
  DEBUG ((DEBUG_INFO, "%a - GPIO value before asserting PERST# is 0x%llx\n", __FUNCTION__, RetrievedGpioValue));
  Status = GpioProtocol->Set (GpioProtocol, ResetGpioStruct.GpioNum, GPIO_MODE_OUTPUT_0);
  Status = GpioProtocol->Get (GpioProtocol, ResetGpioStruct.GpioNum, &RetrievedGpioValue);
  DEBUG ((DEBUG_INFO, "%a - GPIO value after asserting PERST# is 0x%llx\n", __FUNCTION__, RetrievedGpioValue));

  //
  // Set up REFCLK. No PHY_LANE_CTL on T602X+ SoCs.
  //
  if (!T602xOrNewer) {
    AppleSiliconPcieSetBits (PHY_LANE_CTL_CFGACC, PciePortInfo->DevicePhyBaseAddress + PHY_LANE_CTL);
  }

  AppleSiliconPcieSetBits (PHY_LANE_CFG_REFCLK0REQ, PciePortInfo->DevicePhyBaseAddress + PHY_LANE_CFG);

  i            = 0;
  RefClk0Acked = (MmioRead32 (PciePortInfo->DevicePhyBaseAddress + PHY_LANE_CFG) & PHY_LANE_CFG_REFCLK0ACK) != 0;
  while (!RefClk0Acked) {
    MicroSecondDelay (100);
    RefClk0Acked = (MmioRead32 (PciePortInfo->DevicePhyBaseAddress + PHY_LANE_CFG) & PHY_LANE_CFG_REFCLK0ACK) != 0;
    if (RefClk0Acked || (i >= 500)) {
      break;
    }

    i++;
  }

  if (!RefClk0Acked) {
    DEBUG ((DEBUG_ERROR, "%a - port %u REFCLK0ACK timed out or failed\n", __FUNCTION__, PortIndex));
    FreePool (PciePortInfo);
    return EFI_TIMEOUT;
  }

  AppleSiliconPcieSetBits (PHY_LANE_CFG_REFCLK1REQ, PciePortInfo->DevicePhyBaseAddress + PHY_LANE_CFG);

  i            = 0;
  RefClk1Acked = (MmioRead32 (PciePortInfo->DevicePhyBaseAddress + PHY_LANE_CFG) & PHY_LANE_CFG_REFCLK1ACK) != 0;
  while (!RefClk1Acked) {
    MicroSecondDelay (100);
    RefClk1Acked = (MmioRead32 (PciePortInfo->DevicePhyBaseAddress + PHY_LANE_CFG) & PHY_LANE_CFG_REFCLK1ACK) != 0;
    if (RefClk1Acked || (i >= 500)) {
      break;
    }

    i++;
  }

  if (!RefClk1Acked) {
    DEBUG ((DEBUG_ERROR, "%a - port %u REFCLK1ACK timed out or failed\n", __FUNCTION__, PortIndex));
    FreePool (PciePortInfo);
    return EFI_TIMEOUT;
  }

  if (!T602xOrNewer) {
    AppleSiliconPcieClearBits (PHY_LANE_CTL_CFGACC, PciePortInfo->DevicePhyBaseAddress + PHY_LANE_CTL);
  }

  AppleSiliconPcieSetBits (PHY_LANE_CFG_REFCLKEN, PciePortInfo->DevicePhyBaseAddress + PHY_LANE_CFG);

  if (!T602xOrNewer) {
    AppleSiliconPcieSetBits (PORT_REFCLK_EN, PciePortInfo->DeviceBaseAddress + PORT_REFCLK);
  }

  //
  // Wait 100us for TPERST-CLK, then de-assert PERST#.
  //
  MicroSecondDelay (100);

  AppleSiliconPcieSetBits (
    PORT_PERST_OFF,
    PciePortInfo->DeviceBaseAddress + (T602xOrNewer ? PORT_T602X_PERST : PORT_PERST)
    );

  Status = GpioProtocol->Set (GpioProtocol, ResetGpioStruct.GpioNum, GPIO_MODE_OUTPUT_1);
  MicroSecondDelay (100 * 1000);

  i         = 0;
  PortReady = (MmioRead32 (PciePortInfo->DeviceBaseAddress + PORT_STATUS) & PORT_STATUS_READY) != 0;
  while (!PortReady) {
    MicroSecondDelay (100);
    PortReady = (MmioRead32 (PciePortInfo->DeviceBaseAddress + PORT_STATUS) & PORT_STATUS_READY) != 0;
    if (PortReady || (i >= 2500)) {
      break;
    }

    i++;
  }

  if (!PortReady) {
    DEBUG ((DEBUG_ERROR, "%a - port %u ready signal timed out\n", __FUNCTION__, PciePortInfo->DevicePortIndex));
    FreePool (PciePortInfo);
    return EFI_TIMEOUT;
  }

  DEBUG ((DEBUG_INFO, "%a - port %u is ready\n", __FUNCTION__, PciePortInfo->DevicePortIndex));

  MmioWrite32 (PciePortInfo->DeviceBaseAddress + PORT_LTSSMCTL, PORT_LTSSMCTL_START);

  i      = 0;
  LinkUp = (MmioRead32 (PciePortInfo->DeviceBaseAddress + PORT_LINKSTS) & PORT_LINKSTS_UP) != 0;
  while (!LinkUp) {
    MicroSecondDelay (100);
    LinkUp = (MmioRead32 (PciePortInfo->DeviceBaseAddress + PORT_LINKSTS) & PORT_LINKSTS_UP) != 0;
    if (LinkUp || (i >= 1000)) {
      break;
    }

    i++;
  }

  if (T602xOrNewer) {
    AppleSiliconPcieSetBits (PHY_LANE_CFG_REFCLKCGEN, PciePortInfo->DevicePhyBaseAddress + PHY_LANE_CFG);
  } else {
    AppleSiliconPcieClearBits (PORT_REFCLK_CGDIS, PciePortInfo->DeviceBaseAddress + PORT_REFCLK);
  }

  AppleSiliconPcieClearBits (PORT_APPCLK_CGDIS, PciePortInfo->DeviceBaseAddress + PORT_APPCLK);

  DEBUG ((DEBUG_INFO, "%a - PCIe port %u setup done\n", __FUNCTION__, PciePortInfo->DevicePortIndex));
  FreePool (PciePortInfo);
  return EFI_SUCCESS;
}

EFI_STATUS
EFIAPI
AppleSiliconPciPlatformDxeInitialize (
  IN EFI_HANDLE        ImageHandle,
  IN EFI_SYSTEM_TABLE  *SystemTable
  )
{
  dt_node_t                *ApcieNode;
  APPLE_APCIE_LAYOUT       Layout;
  APPLE_PCIE_COMPLEX_INFO  *PcieComplexInfoStruct;
  CHAR8                    PcieBridgeName[32];
  dt_node_t                *PcieSubNode;
  EFI_STATUS               Status;
  UINT32                   PortIndex;
  UINT32                   PortRegIdx;

  DEBUG ((DEBUG_INFO, "%a - started\n", __FUNCTION__));

  ApcieNode = dt_get ("/arm-io/apcie");
  if (ApcieNode == NULL) {
    ApcieNode = dt_get ("/arm-io/apcie0");
  }

  if (ApcieNode == NULL) {
    DEBUG ((DEBUG_INFO, "%a - no /arm-io/apcie or /arm-io/apcie0 node; skipping\n", __FUNCTION__));
    return EFI_SUCCESS;
  }

  if (!ResolveApcieLayout (ApcieNode, &Layout)) {
    return EFI_SUCCESS;
  }

  if (!ApcieControllerIsPowered (ApcieNode)) {
    return EFI_SUCCESS;
  }

  PcieComplexInfoStruct = AllocateZeroPool (sizeof (APPLE_PCIE_COMPLEX_INFO));
  if (PcieComplexInfoStruct == NULL) {
    return EFI_OUT_OF_RESOURCES;
  }

  if ((dt_node_reg (ApcieNode, 0, &PcieComplexInfoStruct->EcamCfgRegionBase, &PcieComplexInfoStruct->EcamCfgRegionSize) != 0) ||
      (dt_node_reg (ApcieNode, 1, &PcieComplexInfoStruct->RcRegionBase, NULL) != 0) ||
      (PcieComplexInfoStruct->EcamCfgRegionBase == 0ULL) ||
      (PcieComplexInfoStruct->RcRegionBase == 0ULL))
  {
    DEBUG ((DEBUG_ERROR, "%a - failed to read valid ECAM/RC reg entries; skipping\n", __FUNCTION__));
    FreePool (PcieComplexInfoStruct);
    return EFI_SUCCESS;
  }

  PcieComplexInfoStruct->PortCount = Layout.PortCount;
  DEBUG ((
    DEBUG_INFO,
    "%a - ECAM=0x%llx (+0x%llx) RC=0x%llx shared=%u per_port=%u ports=%u\n",
    __FUNCTION__,
    PcieComplexInfoStruct->EcamCfgRegionBase,
    PcieComplexInfoStruct->EcamCfgRegionSize,
    PcieComplexInfoStruct->RcRegionBase,
    Layout.SharedRegs,
    Layout.PerPortRegs,
    Layout.PortCount
    ));

  for (PortIndex = 0; PortIndex < Layout.PortCount; PortIndex++) {
    UINT64  PortRegionSize;
    UINT64  PortPhyRegionSize;

    AsciiSPrint (PcieBridgeName, ARRAY_SIZE (PcieBridgeName), "/pci-bridge%u", PortIndex);
    PcieSubNode = dt_find (ApcieNode, PcieBridgeName);
    if (PcieSubNode == NULL) {
      continue;
    }

    PortRegIdx     = Layout.SharedRegs + PortIndex * Layout.PerPortRegs;
    PortRegionSize = 0ULL;
    if ((dt_node_reg (ApcieNode, PortRegIdx, &PcieComplexInfoStruct->PortRegionBase[PortIndex], &PortRegionSize) != 0) ||
        (PcieComplexInfoStruct->PortRegionBase[PortIndex] == 0ULL) ||
        ((PortRegionSize != 0ULL) && (PortRegionSize < 0x900ULL)))
    {
      DEBUG ((DEBUG_ERROR, "%a - port %u invalid reg[%u] (base=0x%llx size=0x%llx); skipping port\n", __FUNCTION__, PortIndex, PortRegIdx, PcieComplexInfoStruct->PortRegionBase[PortIndex], PortRegionSize));
      continue;
    }

    PcieComplexInfoStruct->PortPhyRegionBase[PortIndex] = 0;
    PortPhyRegionSize                                   = 0ULL;
    if ((dt_node_reg (ApcieNode, PortRegIdx + 2, &PcieComplexInfoStruct->PortPhyRegionBase[PortIndex], &PortPhyRegionSize) != 0) ||
        (PcieComplexInfoStruct->PortPhyRegionBase[PortIndex] == 0ULL) ||
        ((PortPhyRegionSize != 0ULL) && (PortPhyRegionSize < 0x10ULL)))
    {
      if (Layout.AllowLegacyPhyFallback) {
        PcieComplexInfoStruct->PortPhyRegionBase[PortIndex] =
          PcieComplexInfoStruct->RcRegionBase + CORE_PHY_DEFAULT_BASE (PortIndex);
      } else {
        DEBUG ((DEBUG_ERROR, "%a - port %u invalid PHY reg[%u] (base=0x%llx size=0x%llx); skipping port\n", __FUNCTION__, PortIndex, PortRegIdx + 2, PcieComplexInfoStruct->PortPhyRegionBase[PortIndex], PortPhyRegionSize));
        continue;
      }
    }

    DEBUG ((
      DEBUG_INFO,
      "%a - PCIe port %u base=0x%llx phy=0x%llx\n",
      __FUNCTION__,
      PortIndex,
      PcieComplexInfoStruct->PortRegionBase[PortIndex],
      PcieComplexInfoStruct->PortPhyRegionBase[PortIndex]
      ));

    Status = AppleSiliconPciePlatformDxeSetupPciePort (PcieComplexInfoStruct, PcieSubNode, PortIndex, Layout.IsT602xOrNewer);
    if (EFI_ERROR (Status)) {
      DEBUG ((DEBUG_ERROR, "%a - port %u setup failed (%r); continuing\n", __FUNCTION__, PortIndex, Status));
      continue;
    }

    DEBUG ((DEBUG_INFO, "%a - port %u setup succeeded\n", __FUNCTION__, PortIndex));
  }

  FreePool (PcieComplexInfoStruct);
  return EFI_SUCCESS;
}