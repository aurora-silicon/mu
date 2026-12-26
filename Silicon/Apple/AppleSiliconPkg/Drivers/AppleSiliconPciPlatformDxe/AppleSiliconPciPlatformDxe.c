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
#include <Library/PcdLib.h>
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

STATIC BOOLEAN
IsT602xOrNewer (
  IN UINT32  SocId
  )
{
  switch (SocId) {
    case 0x6020:
    case 0x6021:
    case 0x6022:
    case 0x8122:
    case 0x6030:
    case 0x6031:
    case 0x6032:
    case 0x6034:
    case 0x8132:
    case 0x6040:
    case 0x6041:
    case 0x8140:
    case 0x8142:
    case 0x6050:
    case 0x6051:
    case 0x8152:
      return TRUE;
    default:
      return FALSE;
  }
}

typedef struct {
  UINT32   SharedRegs;
  UINT32   PerPortRegs;
  UINT32   PortCount;
  BOOLEAN  AllowLegacyPhyFallback;
} APPLE_APCIE_LAYOUT;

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
  if (DtCompatHas (Compat, CompatLen, "apcie,t8103") ||
      DtCompatHas (Compat, CompatLen, "apcie,t6000") ||
      DtCompatHas (Compat, CompatLen, "apcie,t8112"))
  {
    SharedRegs             = 6;
    AllowLegacyPhyFallback = TRUE;
  } else if (DtCompatHas (Compat, CompatLen, "apcie,t8122") ||
             DtCompatHas (Compat, CompatLen, "apcie,t6030") ||
             DtCompatHas (Compat, CompatLen, "apcie,t8132") ||
             DtCompatHas (Compat, CompatLen, "apcie,t6040") ||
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
  IN UINT32                   PortIndex
  )
{
  APPLE_PCIE_DEVICE_PORT_INFO  *PciePortInfo;
  EFI_STATUS                   Status;
  APPLE_PCIE_GPIO_DESC         ResetGpioStruct;
  EMBEDDED_GPIO                *GpioProtocol;
  UINTN                        RetrievedGpioValue;
  BOOLEAN                      T602xOrNewer;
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

  T602xOrNewer = IsT602xOrNewer (PcdGet32 (PcdAppleSocIdentifier));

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

  PcieComplexInfoStruct = AllocateZeroPool (sizeof (APPLE_PCIE_COMPLEX_INFO));
  if (PcieComplexInfoStruct == NULL) {
    return EFI_OUT_OF_RESOURCES;
  }

  if ((dt_node_reg (ApcieNode, 0, &PcieComplexInfoStruct->EcamCfgRegionBase, &PcieComplexInfoStruct->EcamCfgRegionSize) != 0) ||
      (dt_node_reg (ApcieNode, 1, &PcieComplexInfoStruct->RcRegionBase, NULL) != 0))
  {
    DEBUG ((DEBUG_ERROR, "%a - failed to read ECAM/RC reg entries; skipping\n", __FUNCTION__));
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
    AsciiSPrint (PcieBridgeName, ARRAY_SIZE (PcieBridgeName), "/pci-bridge%u", PortIndex);
    PcieSubNode = dt_find (ApcieNode, PcieBridgeName);
    if (PcieSubNode == NULL) {
      continue;
    }

    PortRegIdx = Layout.SharedRegs + PortIndex * Layout.PerPortRegs;
    if (dt_node_reg (ApcieNode, PortRegIdx, &PcieComplexInfoStruct->PortRegionBase[PortIndex], NULL) != 0) {
      DEBUG ((DEBUG_ERROR, "%a - port %u failed to read reg[%u]; skipping port\n", __FUNCTION__, PortIndex, PortRegIdx));
      continue;
    }

    PcieComplexInfoStruct->PortPhyRegionBase[PortIndex] = 0;
    if ((dt_node_reg (ApcieNode, PortRegIdx + 2, &PcieComplexInfoStruct->PortPhyRegionBase[PortIndex], NULL) != 0) ||
        (PcieComplexInfoStruct->PortPhyRegionBase[PortIndex] == 0))
    {
      if (Layout.AllowLegacyPhyFallback) {
        PcieComplexInfoStruct->PortPhyRegionBase[PortIndex] =
          PcieComplexInfoStruct->RcRegionBase + CORE_PHY_DEFAULT_BASE (PortIndex);
      } else {
        DEBUG ((DEBUG_ERROR, "%a - port %u failed to read PHY reg[%u]; skipping port\n", __FUNCTION__, PortIndex, PortRegIdx + 2));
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

    Status = AppleSiliconPciePlatformDxeSetupPciePort (PcieComplexInfoStruct, PcieSubNode, PortIndex);
    if (EFI_ERROR (Status)) {
      DEBUG ((DEBUG_ERROR, "%a - port %u setup failed (%r); continuing\n", __FUNCTION__, PortIndex, Status));
      continue;
    }

    DEBUG ((DEBUG_INFO, "%a - port %u setup succeeded\n", __FUNCTION__, PortIndex));
  }

  FreePool (PcieComplexInfoStruct);
  return EFI_SUCCESS;
}