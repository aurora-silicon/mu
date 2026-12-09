/** @file
  Apple Silicon RealTimeClockLib backed by the primary Apple SPMI PMU RTC
  (with optional /chosen/aura,boot-epoch override and build-date fallback).

  Boot-time hardware access ONLY:
    - LibRtcInitialize() probes /chosen/aura,boot-epoch, then (when the SPMI
      controller's MMIO window is mapped in DXE GCD memory space and not
      disabled by /chosen/aura,rtc-disabled) reads the primary Apple SPMI PMU
      65536 Hz RTC counter and clock offset once during DXE boot services,
      latching (mBaseEpochSeconds, mBaseCounter, mCounterFreq) in runtime data.
    - LibGetTime() is pure ARM Generic Timer + Gregorian calendar math with
      ZERO MMIO, ZERO ADT, and ZERO boot-services access — safe after
      ExitBootServices() and SetVirtualAddressMap() in OS kernel VA space.
    - LibSetTime() updates the runtime (mBaseEpochSeconds, mBaseCounter) pair
      immediately and, before ExitBootServices(), persists the new offset back
      to the SPMI PMU hardware when admitted.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#include <PiDxe.h>

#include <Library/AppleDTLib.h>
#include <Library/ArmGenericTimerCounterLib.h>
#include <Library/BaseLib.h>
#include <Library/BaseMemoryLib.h>
#include <Library/DebugLib.h>
#include <Library/DxeServicesTableLib.h>
#include <Library/IoLib.h>
#include <Library/PcdLib.h>
#include <Library/RealTimeClockLib.h>
#include <Library/TimeBaseLib.h>
#include <Library/TimerLib.h>
#include <Library/UefiBootServicesTableLib.h>
#include <Library/UefiRuntimeLib.h>

#include "AppleRtcCore.h"

STATIC UINT64                mBaseEpochSeconds = APPLE_RTC_FALLBACK_EPOCH;
STATIC UINT64                mBaseCounter      = 0;
STATIC UINT32                mCounterFreq      = 0;

STATIC BOOLEAN               mSpmiReady        = FALSE;
STATIC UINT64                mSpmiMmioBase     = 0;
STATIC APPLE_RTC_PMU_CONFIG  mSpmiPmuConfig;
STATIC EFI_EVENT             mExitBootServicesEvent = NULL;

typedef struct {
  UINT64  Base;
} APPLE_SPMI_MMIO_CTX;

STATIC
UINT32
AppleSpmiMmioRead32 (
  VOID    *Ctx,
  UINT32  Offset
  )
{
  CONST APPLE_SPMI_MMIO_CTX  *Mmio = (CONST APPLE_SPMI_MMIO_CTX *)Ctx;

  return MmioRead32 ((UINTN)(Mmio->Base + Offset));
}

STATIC
VOID
AppleSpmiMmioWrite32 (
  VOID    *Ctx,
  UINT32  Offset,
  UINT32  Value
  )
{
  CONST APPLE_SPMI_MMIO_CTX  *Mmio = (CONST APPLE_SPMI_MMIO_CTX *)Ctx;

  MmioWrite32 ((UINTN)(Mmio->Base + Offset), Value);
}

STATIC
VOID
AppleSpmiMmioStallUs (
  VOID    *Ctx,
  UINT32  Microseconds
  )
{
  (VOID)Ctx;
  MicroSecondDelay (Microseconds);
}

STATIC CONST APPLE_SPMI_MMIO_OPS  mSpmiMmioOps = {
  AppleSpmiMmioRead32,
  AppleSpmiMmioWrite32,
  AppleSpmiMmioStallUs
};

STATIC
VOID
EFIAPI
AppleRtcExitBootServicesNotify (
  IN EFI_EVENT  Event,
  IN VOID       *Context
  )
{
  (VOID)Event;
  (VOID)Context;

  //
  // Never touch SPMI MMIO after ExitBootServices() / SetVirtualAddressMap().
  //
  mSpmiReady    = FALSE;
  mSpmiMmioBase = 0;
}

STATIC
BOOLEAN
AdtNodeNameHasPrefix (
  IN dt_node_t    *Node,
  IN CONST CHAR8  *Prefix
  )
{
  UINTN        Len;
  CONST CHAR8  *Name;
  UINTN        PrefixLen;

  Name = (CONST CHAR8 *)dt_prop (Node, "name", &Len);
  if ((Name == NULL) || (Len == 0)) {
    return FALSE;
  }

  PrefixLen = AsciiStrLen (Prefix);
  if (Len < PrefixLen) {
    return FALSE;
  }

  return (CompareMem (Name, Prefix, PrefixLen) == 0);
}

typedef struct {
  dt_node_t             *CurrentBus;
  BOOLEAN               FoundPrimary;
  BOOLEAN               FoundFallback;
  dt_node_t             *BestBus;
  APPLE_RTC_PMU_CONFIG  BestCfg;
  dt_node_t             *FallbackBus;
  APPLE_RTC_PMU_CONFIG  FallbackCfg;
} SPMI_PMU_SEARCH_CTX;

STATIC
BOOLEAN
TryParsePmuRtcNode (
  IN  dt_node_t             *BusNode,
  IN  dt_node_t             *PmuNode,
  OUT APPLE_RTC_PMU_CONFIG  *OutCfg,
  OUT BOOLEAN               *OutIsPrimary
  )
{
  UINTN        Len;
  CONST VOID   *Prop;
  UINT32       SlaveId;
  UINT32       RtcReg;
  UINT32       OffWords[2];
  UINT32       OffReg;
  UINT32       OffLen;
  UINT32       Primary;
  INT32        Gen;

  Prop = dt_prop (PmuNode, "reg", &Len);
  if ((Prop == NULL) || (Len < sizeof (UINT32))) {
    return FALSE;
  }

  CopyMem (&SlaveId, Prop, sizeof (SlaveId));
  if (SlaveId > APPLE_SPMI_MAX_SLAVE_ID) {
    return FALSE;
  }

  Prop = dt_prop (PmuNode, "info-rtc", &Len);
  if ((Prop == NULL) || (Len < sizeof (UINT32))) {
    return FALSE;
  }

  CopyMem (&RtcReg, Prop, sizeof (RtcReg));
  if ((RtcReg == 0u) || (RtcReg > 0xFFFFu)) {
    return FALSE;
  }

  Prop = dt_prop (PmuNode, "info-clock_offset", &Len);
  if ((Prop == NULL) || (Len < sizeof (UINT32))) {
    return FALSE;
  }

  if (Len >= sizeof (OffWords)) {
    CopyMem (OffWords, Prop, sizeof (OffWords));
    OffReg = OffWords[0];
    OffLen = OffWords[1];
  } else {
    CopyMem (&OffReg, Prop, sizeof (OffReg));
    OffLen = APPLE_RTC_OFFSET_LEN_32K;
  }

  if ((OffReg == 0u) || (OffReg > 0xFFFFu)) {
    return FALSE;
  }

  if ((OffLen != APPLE_RTC_OFFSET_LEN_32K) && (OffLen != APPLE_RTC_OFFSET_LEN_SEC)) {
    return FALSE;
  }

  Gen  = -1;
  Prop = dt_prop (BusNode, "gen", &Len);
  if ((Prop != NULL) && (Len >= sizeof (INT32))) {
    CopyMem (&Gen, Prop, sizeof (Gen));
  }

  OutCfg->SpmiGen        = Gen;
  OutCfg->SlaveId        = (UINT8)SlaveId;
  OutCfg->RtcCounterReg  = (UINT16)RtcReg;
  OutCfg->ClockOffsetReg = (UINT16)OffReg;
  OutCfg->ClockOffsetLen = (UINT8)OffLen;

  if (AppleRtcValidatePmuConfig (OutCfg) != APPLE_RTC_OK) {
    return FALSE;
  }

  *OutIsPrimary = FALSE;
  Prop          = dt_prop (PmuNode, "is-primary", &Len);
  if ((Prop != NULL) && (Len >= sizeof (UINT32))) {
    CopyMem (&Primary, Prop, sizeof (Primary));
    if (Primary == 1u) {
      *OutIsPrimary = TRUE;
    }
  }

  return TRUE;
}

STATIC
int
SpmiPmuSearchNodeCb (
  void       *Arg,
  dt_node_t  *Node,
  int        Depth
  )
{
  SPMI_PMU_SEARCH_CTX   *Ctx = (SPMI_PMU_SEARCH_CTX *)Arg;
  APPLE_RTC_PMU_CONFIG  Cfg;
  BOOLEAN               IsPrimary;

  if (Depth == 1) {
    if (AdtNodeNameHasPrefix (Node, "nub-spmi") ||
        AdtNodeNameHasPrefix (Node, "spmi"))
    {
      Ctx->CurrentBus = Node;
    } else {
      Ctx->CurrentBus = NULL;
    }

    return 0;
  }

  if ((Depth == 2) && (Ctx->CurrentBus != NULL)) {
    if (TryParsePmuRtcNode (Ctx->CurrentBus, Node, &Cfg, &IsPrimary)) {
      if (IsPrimary) {
        Ctx->BestBus      = Ctx->CurrentBus;
        Ctx->BestCfg      = Cfg;
        Ctx->FoundPrimary = TRUE;
        return 1;
      }

      if (!Ctx->FoundFallback) {
        Ctx->FallbackBus   = Ctx->CurrentBus;
        Ctx->FallbackCfg   = Cfg;
        Ctx->FoundFallback = TRUE;
      }
    }
  }

  return 0;
}

STATIC
BOOLEAN
IsMmioWindowMappedInGcd (
  IN UINT64  Base,
  IN UINT64  MinSize
  )
{
  EFI_STATUS                       Status;
  EFI_GCD_MEMORY_SPACE_DESCRIPTOR  Desc;
  UINT64                           End;
  UINT64                           DescEnd;

  if ((gDS == NULL) || (Base == 0) || (MinSize == 0)) {
    return FALSE;
  }

  if (Base > (MAX_UINT64 - MinSize)) {
    return FALSE;
  }

  End    = Base + MinSize;
  Status = gDS->GetMemorySpaceDescriptor (Base, &Desc);
  if (EFI_ERROR (Status)) {
    return FALSE;
  }

  if (Desc.GcdMemoryType != EfiGcdMemoryTypeMemoryMappedIo) {
    return FALSE;
  }

  if (Desc.BaseAddress > (MAX_UINT64 - Desc.Length)) {
    return FALSE;
  }

  DescEnd = Desc.BaseAddress + Desc.Length;
  return (Base >= Desc.BaseAddress) && (End <= DescEnd);
}

STATIC
BOOLEAN
TryReadChosenBootEpoch (
  OUT UINT64  *OutEpochSeconds
  )
{
  dt_node_t     *Chosen;
  CONST UINT64  *EpochProp;
  UINTN         Len;
  UINT64        Epoch;

  Chosen = dt_get ("/chosen");
  if (Chosen == NULL) {
    return FALSE;
  }

  EpochProp = (CONST UINT64 *)dt_prop (Chosen, "aura,boot-epoch", &Len);
  if ((EpochProp == NULL) || (Len != sizeof (UINT64))) {
    return FALSE;
  }

  CopyMem (&Epoch, EpochProp, sizeof (Epoch));
  if ((Epoch < APPLE_RTC_MIN_HW_EPOCH) || (Epoch > APPLE_RTC_MAX_EPOCH)) {
    return FALSE;
  }

  *OutEpochSeconds = Epoch;
  return TRUE;
}

STATIC
BOOLEAN
IsHardwareRtcDisabledByChosen (
  VOID
  )
{
  dt_node_t     *Chosen;
  CONST UINT32  *Prop;
  UINTN         Len;
  UINT32        Disabled;

  Chosen = dt_get ("/chosen");
  if (Chosen == NULL) {
    return FALSE;
  }

  Prop = (CONST UINT32 *)dt_prop (Chosen, "aura,rtc-disabled", &Len);
  if ((Prop == NULL) || (Len < sizeof (UINT32))) {
    return FALSE;
  }

  CopyMem (&Disabled, Prop, sizeof (Disabled));
  return (Disabled != 0u);
}

STATIC
BOOLEAN
TryInitSpmiPmuRtc (
  OUT UINT64                *OutEpochSeconds,
  OUT UINT64                *OutMmioBase,
  OUT APPLE_RTC_PMU_CONFIG  *OutCfg
  )
{
  dt_node_t               *ArmIo;
  SPMI_PMU_SEARCH_CTX     Search;
  dt_node_t               *BusNode;
  APPLE_RTC_PMU_CONFIG    Cfg;
  APPLE_SPMI_REG_PROFILE  Prof;
  UINT64                  MmioBase;
  UINT64                  MmioSize;
  APPLE_SPMI_MMIO_CTX     MmioCtx;
  UINT64                  Epoch;

  if (IsHardwareRtcDisabledByChosen ()) {
    return FALSE;
  }

  ArmIo = dt_get ("/arm-io");
  if (ArmIo == NULL) {
    return FALSE;
  }

  ZeroMem (&Search, sizeof (Search));
  dt_parse (ArmIo, 0, NULL, SpmiPmuSearchNodeCb, &Search, NULL, NULL);

  if (Search.FoundPrimary) {
    BusNode = Search.BestBus;
    Cfg     = Search.BestCfg;
  } else if (Search.FoundFallback) {
    BusNode = Search.FallbackBus;
    Cfg     = Search.FallbackCfg;
  } else {
    return FALSE;
  }

  MmioBase = 0;
  MmioSize = 0;
  if (dt_node_reg (BusNode, 0, &MmioBase, &MmioSize) != 0) {
    return FALSE;
  }

  Prof = AppleSpmiGetRegProfile (Cfg.SpmiGen);
  if ((MmioSize != 0) && (MmioSize < Prof.MinMmioSize)) {
    return FALSE;
  }

  //
  // Gate direct SPMI MMIO on GCD mapping: platforms that deliberately omit
  // SPMI from the guest memory map (such as carrier-hosted T8152/J804) skip
  // MMIO cleanly without faulting.
  //
  if (!IsMmioWindowMappedInGcd (MmioBase, Prof.MinMmioSize)) {
    return FALSE;
  }

  MmioCtx.Base = MmioBase;
  if (AppleRtcSpmiReadEpoch (&mSpmiMmioOps, &MmioCtx, &Cfg, &Epoch) != APPLE_RTC_OK) {
    return FALSE;
  }

  *OutEpochSeconds = Epoch;
  *OutMmioBase     = MmioBase;
  *OutCfg          = Cfg;
  return TRUE;
}

STATIC
UINT64
ComputeBuildFallbackEpoch (
  VOID
  )
{
  APPLE_RTC_TIME  BuildTime;
  UINT64          Epoch;

  ZeroMem (&BuildTime, sizeof (BuildTime));
#ifdef TIME_BUILD_YEAR
  BuildTime.Year  = (UINT16)TIME_BUILD_YEAR;
  BuildTime.Month = (UINT8)TIME_BUILD_MONTH;
  BuildTime.Day   = (UINT8)TIME_BUILD_DAY;
#else
  BuildTime.Year  = 2026;
  BuildTime.Month = 1;
  BuildTime.Day   = 1;
#endif

  if (AppleRtcTimeToEpoch (&BuildTime, &Epoch) == APPLE_RTC_OK &&
      Epoch >= APPLE_RTC_MIN_HW_EPOCH)
  {
    return Epoch;
  }

  return APPLE_RTC_FALLBACK_EPOCH;
}

/**
  Returns the current time and date information, and the time-keeping capabilities
  of the platform RTC.

  Preserves Time->TimeZone and Time->Daylight populated by RealTimeClockRuntimeDxe.
  Uses only the ARM generic counter and latched runtime globals (zero MMIO/ADT).
**/
EFI_STATUS
EFIAPI
LibGetTime (
  OUT EFI_TIME               *Time,
  OUT EFI_TIME_CAPABILITIES  *Capabilities
  )
{
  UINT32          Freq;
  UINT64          UtcEpochSeconds;
  UINT64          LocalEpochSeconds;
  UINT32          Nanosecond;
  APPLE_RTC_TIME  RtcTime;

  if (Time == NULL) {
    return EFI_INVALID_PARAMETER;
  }

  Freq = (mCounterFreq != 0) ? mCounterFreq : ArmGenericTimerGetTimerFreq ();
  if (Freq == 0) {
    return EFI_DEVICE_ERROR;
  }

  if (Capabilities != NULL) {
    Capabilities->Resolution = 1;
    Capabilities->Accuracy   = 50000000;
    Capabilities->SetsToZero = FALSE;
  }

  if (AppleRtcComputeNow (
        mBaseEpochSeconds,
        mBaseCounter,
        GetPerformanceCounter (),
        Freq,
        &UtcEpochSeconds,
        &Nanosecond
        ) != APPLE_RTC_OK)
  {
    return EFI_DEVICE_ERROR;
  }

  if (!AppleRtcIsValidTimeZone (Time->TimeZone)) {
    Time->TimeZone = EFI_UNSPECIFIED_TIMEZONE;
  }

  if (!AppleRtcIsValidDaylight (Time->Daylight)) {
    Time->Daylight = 0;
  }

  if (AppleRtcUtcToLocalEpoch (
        UtcEpochSeconds,
        Time->TimeZone,
        Time->Daylight,
        &LocalEpochSeconds
        ) != APPLE_RTC_OK)
  {
    return EFI_DEVICE_ERROR;
  }

  if (AppleRtcEpochToTime (LocalEpochSeconds, Nanosecond, &RtcTime) != APPLE_RTC_OK) {
    return EFI_DEVICE_ERROR;
  }

  Time->Year       = RtcTime.Year;
  Time->Month      = RtcTime.Month;
  Time->Day        = RtcTime.Day;
  Time->Hour       = RtcTime.Hour;
  Time->Minute     = RtcTime.Minute;
  Time->Second     = RtcTime.Second;
  Time->Pad1       = 0;
  Time->Nanosecond = RtcTime.Nanosecond;
  // Preserve Time->TimeZone and Time->Daylight pre-filled by RealTimeClock.c.
  Time->Pad2       = 0;

  return EFI_SUCCESS;
}

/**
  Sets the current date and time.

  Converts local time (using Time->TimeZone / Time->Daylight, matching
  PL031RealTimeClockLib) to UTC before updating the monotonic anchor and,
  while still in Boot Services, writing the shared Apple SPMI PMU offset.
**/
EFI_STATUS
EFIAPI
LibSetTime (
  IN EFI_TIME  *Time
  )
{
  APPLE_RTC_TIME       RtcTime;
  UINT64               LocalEpoch;
  UINT64               UtcEpoch;
  APPLE_SPMI_MMIO_CTX  MmioCtx;

  if (Time == NULL) {
    return EFI_INVALID_PARAMETER;
  }

  if (!AppleRtcIsValidTimeZone (Time->TimeZone) ||
      !AppleRtcIsValidDaylight (Time->Daylight))
  {
    return EFI_INVALID_PARAMETER;
  }

  RtcTime.Year       = Time->Year;
  RtcTime.Month      = Time->Month;
  RtcTime.Day        = Time->Day;
  RtcTime.Hour       = Time->Hour;
  RtcTime.Minute     = Time->Minute;
  RtcTime.Second     = Time->Second;
  RtcTime.Nanosecond = Time->Nanosecond;

  if (AppleRtcTimeToEpoch (&RtcTime, &LocalEpoch) != APPLE_RTC_OK) {
    return EFI_INVALID_PARAMETER;
  }

  if (AppleRtcLocalToUtcEpoch (
        LocalEpoch,
        Time->TimeZone,
        Time->Daylight,
        &UtcEpoch
        ) != APPLE_RTC_OK)
  {
    return EFI_INVALID_PARAMETER;
  }

  mBaseEpochSeconds = UtcEpoch;
  mBaseCounter      = GetPerformanceCounter ();

  if (!EfiAtRuntime () && mSpmiReady && (mSpmiMmioBase != 0)) {
    MmioCtx.Base = mSpmiMmioBase;
    (VOID)AppleRtcSpmiWriteEpoch (&mSpmiMmioOps, &MmioCtx, &mSpmiPmuConfig, UtcEpoch);
  }

  return EFI_SUCCESS;
}

EFI_STATUS
EFIAPI
LibGetWakeupTime (
  OUT BOOLEAN   *Enabled,
  OUT BOOLEAN   *Pending,
  OUT EFI_TIME  *Time
  )
{
  (VOID)Enabled;
  (VOID)Pending;
  (VOID)Time;
  return EFI_UNSUPPORTED;
}

EFI_STATUS
EFIAPI
LibSetWakeupTime (
  IN BOOLEAN    Enabled,
  OUT EFI_TIME  *Time
  )
{
  (VOID)Enabled;
  (VOID)Time;
  return EFI_UNSUPPORTED;
}

EFI_STATUS
EFIAPI
LibRtcInitialize (
  IN EFI_HANDLE        ImageHandle,
  IN EFI_SYSTEM_TABLE  *SystemTable
  )
{
  UINT64                Epoch;
  UINT64                SpmiBase;
  APPLE_RTC_PMU_CONFIG  PmuCfg;

  (VOID)ImageHandle;
  (VOID)SystemTable;

  mCounterFreq = ArmGenericTimerGetTimerFreq ();
  mBaseCounter = GetPerformanceCounter ();
  mSpmiReady   = FALSE;
  mSpmiMmioBase = 0;

  if (TryReadChosenBootEpoch (&Epoch)) {
    mBaseEpochSeconds = Epoch;
    mBaseCounter      = GetPerformanceCounter ();
  } else if (TryInitSpmiPmuRtc (&Epoch, &SpmiBase, &PmuCfg)) {
    mBaseEpochSeconds = Epoch;
    mBaseCounter      = GetPerformanceCounter ();
    mSpmiMmioBase     = SpmiBase;
    mSpmiPmuConfig    = PmuCfg;
    mSpmiReady        = TRUE;
  } else {
    mBaseEpochSeconds = ComputeBuildFallbackEpoch ();
    mBaseCounter      = GetPerformanceCounter ();
  }

  if (gBS != NULL) {
    (VOID)gBS->CreateEventEx (
                 EVT_NOTIFY_SIGNAL,
                 TPL_NOTIFY,
                 AppleRtcExitBootServicesNotify,
                 NULL,
                 &gEfiEventExitBootServicesGuid,
                 &mExitBootServicesEvent
                 );
  }

  return EFI_SUCCESS;
}

VOID
EFIAPI
LibRtcVirtualNotifyEvent (
  IN EFI_EVENT  Event,
  IN VOID       *Context
  )
{
  (VOID)Event;
  (VOID)Context;
}
