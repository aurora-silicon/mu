/** @file
  AppleMtpHidDxe - Native UEFI ConIn keyboard console driver over Apple MTP
  DockChannel (M2-and-later Apple Silicon laptops, including J813 & J815).

  Drives the prebooted MTP DockChannel directly (IRQ/CFG/DATA apertures from
  /arm-io/dockchannel-mtp, never touching /arm-io/mtp ASC registers), enables
  STM and the built-in keyboard, exposes EFI_SIMPLE_TEXT_INPUT_PROTOCOL and
  EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL for BDS/UEFI Shell/OS boot loaders, and
  publishes a CRC32-verified 'MTPH' preboot handoff record in the reserved
  MTP staging carveout so both AuroraBios and Windows AppleMtpHid.sys adopt
  the already-enumerated endpoints cleanly.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#include <Uefi.h>
#include <PiDxe.h>
#include <IndustryStandard/AuraMtpHandoff.h>
#include <Library/AppleDTLib.h>
#include <Library/BaseLib.h>
#include <Library/BaseMemoryLib.h>
#include <Library/CacheMaintenanceLib.h>
#include <Library/DebugLib.h>
#include <Library/DxeServicesTableLib.h>
#include <Library/IoLib.h>
#include <Library/MemoryAllocationLib.h>
#include <Library/PcdLib.h>
#include <Library/TimerLib.h>
#include <Library/UefiBootServicesTableLib.h>
#include <Library/UefiDriverEntryPoint.h>
#include <Library/UefiLib.h>
#include <Protocol/AppleMtpConsoleControl.h>
#include <Protocol/DevicePath.h>
#include <Protocol/SimpleTextIn.h>
#include <Protocol/SimpleTextInEx.h>

#include "AppleMtpConInCore.h"

STATIC_ASSERT (
  OFFSET_OF (APPLE_MTP_PREBOOT_HANDOFF_RECORD, Crc32) == 32,
  "APPLE_MTP_PREBOOT_HANDOFF_RECORD Crc32 offset must match Windows AppleMtpPrebootHandoff.h"
  );
STATIC_ASSERT (
  sizeof (APPLE_MTP_PREBOOT_HANDOFF_RECORD) == (40 + APPLE_MTP_HANDOFF_MAX_INIT),
  "APPLE_MTP_PREBOOT_HANDOFF_RECORD size must match Windows AppleMtpPrebootHandoff.h"
  );

#define APPLE_MTP_CONIN_POLL_PERIOD_100NS  100000ULL  // 10 ms
#define APPLE_MTP_NOTIFY_SIGNATURE         SIGNATURE_32 ('M', 'T', 'P', 'N')
#define APPLE_MTP_PENDING_NOTIFY_CAP       16u

#pragma pack(1)
typedef struct {
  VENDOR_DEVICE_PATH        Vendor;
  EFI_DEVICE_PATH_PROTOCOL  End;
} APPLE_MTP_CONSOLE_DEVICE_PATH;
#pragma pack()

typedef struct {
  UINT32                        Signature;
  LIST_ENTRY                    Link;
  EFI_KEY_DATA                  KeyData;
  EFI_KEY_NOTIFY_FUNCTION       NotifyFn;
} APPLE_MTP_KEY_NOTIFY_ENTRY;

typedef struct {
  EFI_HANDLE                           Handle;
  EFI_SIMPLE_TEXT_INPUT_PROTOCOL       TextIn;
  EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL    TextInEx;
  APPLE_MTP_CONSOLE_CONTROL_PROTOCOL   Control;
  APPLE_MTP_CONSOLE_DEVICE_PATH        DevicePath;

  UINT64                               IrqBase;
  UINT64                               CfgBase;
  UINT64                               DataBase;
  UINT64                               StagingVa;
  UINT32                               StagingSize;

  BOOLEAN                              Suspended;
  BOOLEAN                              ExitedBootServices;

  EFI_EVENT                            PollTimer;
  EFI_EVENT                            KeyNotifyEvent;
  EFI_EVENT                            ExitBootServicesEvent;

  LIST_ENTRY                           NotifyList;
  EFI_KEY_DATA                         PendingNotify[APPLE_MTP_PENDING_NOTIFY_CAP];
  UINT32                               PendingNotifyHead;
  UINT32                               PendingNotifyCount;

  APPLE_MTP_CONIN_CORE                 Core;
} APPLE_MTP_CONIN_DEV;

STATIC APPLE_MTP_CONIN_DEV  *mMtpDev = NULL;

STATIC
UINT32
MtpNowMs (
  VOID
  )
{
  return (UINT32)(GetTimeInNanoSecond (GetPerformanceCounter ()) / 1000000ULL);
}

STATIC
UINT32
MtpRdLe32Local (
  IN CONST UINT8  *Buf
  )
{
  return (UINT32)Buf[0] |
         ((UINT32)Buf[1] << 8) |
         ((UINT32)Buf[2] << 16) |
         ((UINT32)Buf[3] << 24);
}

STATIC
VOID
MtpConvertKeyToEfi (
  IN  CONST APPLE_MTP_UEFI_KEY  *Src,
  OUT EFI_KEY_DATA              *Dst
  )
{
  Dst->Key.ScanCode            = Src->ScanCode;
  Dst->Key.UnicodeChar         = Src->UnicodeChar;
  Dst->KeyState.KeyShiftState  = Src->KeyShiftState;
  Dst->KeyState.KeyToggleState = Src->KeyToggleState;
}

STATIC
VOID
MtpConvertEfiToKey (
  IN  CONST EFI_KEY_DATA    *Src,
  OUT APPLE_MTP_UEFI_KEY    *Dst
  )
{
  Dst->ScanCode       = Src->Key.ScanCode;
  Dst->UnicodeChar    = Src->Key.UnicodeChar;
  Dst->KeyShiftState  = Src->KeyState.KeyShiftState;
  Dst->KeyToggleState = Src->KeyState.KeyToggleState;
}

STATIC
BOOLEAN
MtpTxPacket (
  IN APPLE_MTP_CONIN_DEV  *Dev,
  IN CONST UINT8          *Packet,
  IN UINTN                Length
  )
{
  UINTN   Off = 0u;
  UINT32  StartMs = MtpNowMs ();

  while (Off < Length) {
    UINT32  FreeBytes = MmioRead32 ((UINTN)(Dev->DataBase + APPLE_MTP_DC_DATA_TX_FREE));
    if (FreeBytes == 0u) {
      if ((MtpNowMs () - StartMs) > 500u) {
        return FALSE;
      }

      MicroSecondDelay (500);
      continue;
    }

    while ((Off + 4u <= Length) && (FreeBytes >= 4u)) {
      UINT32  Word = MtpRdLe32Local (Packet + Off);
      MmioWrite32 ((UINTN)(Dev->DataBase + APPLE_MTP_DC_DATA_TX32), Word);
      Off       += 4u;
      FreeBytes -= 4u;
    }

    while ((Off < Length) && (FreeBytes > 0u) && ((Length - Off) < 4u)) {
      MmioWrite32 ((UINTN)(Dev->DataBase + APPLE_MTP_DC_DATA_TX8), (UINT32)Packet[Off]);
      Off++;
      FreeBytes--;
    }
  }

  return TRUE;
}

STATIC
VOID
MtpDrainRxLocked (
  IN OUT APPLE_MTP_CONIN_DEV  *Dev,
  IN     UINT32               NowMs
  )
{
  UINT32  Pass;

  for (Pass = 0u; Pass < 8u; Pass++) {
    UINT32  Avail = MmioRead32 ((UINTN)(Dev->DataBase + APPLE_MTP_DC_DATA_RX_COUNT));
    UINT32  Budget;

    if (Avail == 0u) {
      break;
    }

    Budget = (Avail < APPLE_MTP_DC_FIFO_SIZE) ? Avail : APPLE_MTP_DC_FIFO_SIZE;
    while (Budget >= 4u) {
      UINT32  Val = MmioRead32 ((UINTN)(Dev->DataBase + APPLE_MTP_DC_DATA_RX32));
      UINT32  ByteIdx;

      for (ByteIdx = 0u; ByteIdx < 4u; ByteIdx++) {
        AppleMtpCoreFeedByte (&Dev->Core, (UINT8)((Val >> (ByteIdx * 8u)) & 0xFFu), NowMs);
      }

      Budget -= 4u;
    }

    while (Budget > 0u) {
      UINT32  Val = MmioRead32 ((UINTN)(Dev->DataBase + APPLE_MTP_DC_DATA_RX8));
      AppleMtpCoreFeedByte (&Dev->Core, (UINT8)((Val >> 8) & 0xFFu), NowMs);
      Budget--;
    }
  }
}

STATIC
VOID
MtpQueueMatchingNotifiesLocked (
  IN OUT APPLE_MTP_CONIN_DEV     *Dev,
  IN     CONST APPLE_MTP_UEFI_KEY  *Key
  )
{
  LIST_ENTRY                  *Link;
  BOOLEAN                     Matched = FALSE;
  APPLE_MTP_UEFI_KEY          RegKey;

  if (IsListEmpty (&Dev->NotifyList) || (Dev->KeyNotifyEvent == NULL)) {
    return;
  }

  for (Link = GetFirstNode (&Dev->NotifyList);
       !IsNull (&Dev->NotifyList, Link);
       Link = GetNextNode (&Dev->NotifyList, Link))
  {
    APPLE_MTP_KEY_NOTIFY_ENTRY  *Entry = BASE_CR (Link, APPLE_MTP_KEY_NOTIFY_ENTRY, Link);
    MtpConvertEfiToKey (&Entry->KeyData, &RegKey);
    if (AppleMtpCoreMatchKeyNotify (&RegKey, Key)) {
      Matched = TRUE;
      break;
    }
  }

  if (Matched && (Dev->PendingNotifyCount < APPLE_MTP_PENDING_NOTIFY_CAP)) {
    UINT32  Tail = (Dev->PendingNotifyHead + Dev->PendingNotifyCount) % APPLE_MTP_PENDING_NOTIFY_CAP;
    MtpConvertKeyToEfi (Key, &Dev->PendingNotify[Tail]);
    Dev->PendingNotifyCount++;
    gBS->SignalEvent (Dev->KeyNotifyEvent);
  }
}

STATIC
VOID
MtpPollHardwareLocked (
  IN OUT APPLE_MTP_CONIN_DEV  *Dev
  )
{
  UINT32  NowMs;
  UINT32  BeforeCount;
  UINT32  AfterCount;
  UINT32  Idx;

  if ((Dev == NULL) || Dev->Suspended || Dev->ExitedBootServices) {
    return;
  }

  NowMs       = MtpNowMs ();
  BeforeCount = Dev->Core.QueueCount;

  MtpDrainRxLocked (Dev, NowMs);
  AppleMtpCoreTickRepeat (&Dev->Core, NowMs);

  AfterCount = Dev->Core.QueueCount;
  if (AfterCount > BeforeCount) {
    for (Idx = BeforeCount; Idx < AfterCount; Idx++) {
      UINT32  Slot = (Dev->Core.QueueHead + Idx) % APPLE_MTP_KEY_QUEUE_CAP;
      MtpQueueMatchingNotifiesLocked (Dev, &Dev->Core.Queue[Slot]);
    }
  }
}

STATIC
BOOLEAN
MtpSendEnableInterface (
  IN OUT APPLE_MTP_CONIN_DEV  *Dev,
  IN     UINT8                TargetIface
  )
{
  UINT8   Cmd[2];
  UINT8   PktBuf[64];
  UINTN   PktLen = 0u;
  UINT8   Seq    = Dev->Core.TxSeq[APPLE_MTP_IFACE_COMM]++;
  UINT32  StartMs;

  Cmd[0] = APPLE_MTP_CMD_ENABLE;
  Cmd[1] = TargetIface;
  if (!AppleMtpBuildCommandPacket (
         Seq,
         APPLE_MTP_IFACE_COMM,
         2u,
         0u,
         Cmd,
         sizeof (Cmd),
         PktBuf,
         sizeof (PktBuf),
         &PktLen
         ))
  {
    return FALSE;
  }

  Dev->Core.AckWaiting       = TRUE;
  Dev->Core.AckExpectedIface = APPLE_MTP_IFACE_COMM;
  Dev->Core.AckExpectedSeq   = Seq;
  Dev->Core.AckExpectedCmd   = APPLE_MTP_CMD_ENABLE;
  Dev->Core.AckReceived      = FALSE;
  Dev->Core.AckReturnCode    = 0xFFFFFFFFu;

  if (!MtpTxPacket (Dev, PktBuf, PktLen)) {
    Dev->Core.AckWaiting = FALSE;
    return FALSE;
  }

  StartMs = MtpNowMs ();
  while ((MtpNowMs () - StartMs) < 800u) {
    MtpDrainRxLocked (Dev, MtpNowMs ());
    if (Dev->Core.AckReceived) {
      Dev->Core.AckWaiting = FALSE;
      return (Dev->Core.AckReturnCode == 0u);
    }

    MicroSecondDelay (1000);
  }

  Dev->Core.AckWaiting = FALSE;
  return FALSE;
}

STATIC
BOOLEAN
MtpPublishHandoffLocked (
  IN APPLE_MTP_CONIN_DEV  *Dev
  )
{
  APPLE_MTP_PREBOOT_HANDOFF_RECORD  *Dst;

  if ((Dev == NULL) ||
      (Dev->StagingVa == 0ULL) ||
      (Dev->StagingSize < (APPLE_MTP_HANDOFF_OFFSET + sizeof (APPLE_MTP_PREBOOT_HANDOFF_RECORD))))
  {
    return FALSE;
  }

  Dst = (APPLE_MTP_PREBOOT_HANDOFF_RECORD *)(UINTN)(Dev->StagingVa + APPLE_MTP_HANDOFF_OFFSET);
  if (!AppleMtpBuildPrebootHandoff (&Dev->Core, Dst)) {
    return FALSE;
  }

  WriteBackInvalidateDataCacheRange ((VOID *)Dst, sizeof (*Dst));
  MemoryFence ();
  return TRUE;
}

STATIC
VOID
MtpQuiesceIrqLocked (
  IN OUT APPLE_MTP_CONIN_DEV  *Dev
  )
{
  UINT32  Mask;

  if ((Dev == NULL) || (Dev->IrqBase == 0ULL) || (Dev->DataBase == 0ULL)) {
    return;
  }

  Mask = MmioRead32 ((UINTN)(Dev->IrqBase + APPLE_MTP_DC_IRQ_MASK));
  MmioWrite32 ((UINTN)(Dev->IrqBase + APPLE_MTP_DC_IRQ_MASK), Mask & ~0x0Cu);
  MtpDrainRxLocked (Dev, MtpNowMs ());
  MmioWrite32 ((UINTN)(Dev->IrqBase + APPLE_MTP_DC_IRQ_FLAG), 0x0Cu);
}

//
// Timer, WaitForKey, KeyNotify, and ExitBootServices callbacks
//
STATIC
VOID
EFIAPI
MtpTimerPollCallback (
  IN EFI_EVENT  Event,
  IN VOID       *Context
  )
{
  APPLE_MTP_CONIN_DEV  *Dev = (APPLE_MTP_CONIN_DEV *)Context;

  (VOID)Event;
  if (Dev != NULL) {
    MtpPollHardwareLocked (Dev);
  }
}

STATIC
VOID
EFIAPI
MtpWaitForKeyNotify (
  IN EFI_EVENT  Event,
  IN VOID       *Context
  )
{
  APPLE_MTP_CONIN_DEV  *Dev = (APPLE_MTP_CONIN_DEV *)Context;

  if (Dev == NULL) {
    return;
  }

  MtpPollHardwareLocked (Dev);
  if (AppleMtpCoreHasKey (&Dev->Core, FALSE)) {
    gBS->SignalEvent (Event);
  }
}

STATIC
VOID
EFIAPI
MtpWaitForKeyExNotify (
  IN EFI_EVENT  Event,
  IN VOID       *Context
  )
{
  APPLE_MTP_CONIN_DEV  *Dev = (APPLE_MTP_CONIN_DEV *)Context;

  if (Dev == NULL) {
    return;
  }

  MtpPollHardwareLocked (Dev);
  if (AppleMtpCoreHasKey (&Dev->Core, TRUE)) {
    gBS->SignalEvent (Event);
  }
}

STATIC
VOID
EFIAPI
MtpDispatchKeyNotifies (
  IN EFI_EVENT  Event,
  IN VOID       *Context
  )
{
  APPLE_MTP_CONIN_DEV  *Dev = (APPLE_MTP_CONIN_DEV *)Context;

  (VOID)Event;
  if (Dev == NULL) {
    return;
  }

  for (;;) {
    EFI_TPL       OldTpl;
    EFI_KEY_DATA  KeyData;
    LIST_ENTRY    *Link;

    OldTpl = gBS->RaiseTPL (TPL_NOTIFY);
    if (Dev->PendingNotifyCount == 0u) {
      gBS->RestoreTPL (OldTpl);
      break;
    }

    KeyData                = Dev->PendingNotify[Dev->PendingNotifyHead];
    Dev->PendingNotifyHead = (Dev->PendingNotifyHead + 1u) % APPLE_MTP_PENDING_NOTIFY_CAP;
    Dev->PendingNotifyCount--;
    gBS->RestoreTPL (OldTpl);

    for (Link = GetFirstNode (&Dev->NotifyList);
         !IsNull (&Dev->NotifyList, Link);
         Link = GetNextNode (&Dev->NotifyList, Link))
    {
      APPLE_MTP_KEY_NOTIFY_ENTRY  *Entry = BASE_CR (Link, APPLE_MTP_KEY_NOTIFY_ENTRY, Link);
      APPLE_MTP_UEFI_KEY          RegKey;
      APPLE_MTP_UEFI_KEY          InKey;

      MtpConvertEfiToKey (&Entry->KeyData, &RegKey);
      MtpConvertEfiToKey (&KeyData, &InKey);
      if ((Entry->NotifyFn != NULL) && AppleMtpCoreMatchKeyNotify (&RegKey, &InKey)) {
        Entry->NotifyFn (&KeyData);
      }
    }
  }
}

STATIC
VOID
EFIAPI
MtpOnExitBootServices (
  IN EFI_EVENT  Event,
  IN VOID       *Context
  )
{
  APPLE_MTP_CONIN_DEV  *Dev = (APPLE_MTP_CONIN_DEV *)Context;

  (VOID)Event;
  if (Dev == NULL) {
    return;
  }

  if (Dev->PollTimer != NULL) {
    gBS->SetTimer (Dev->PollTimer, TimerCancel, 0);
  }

  Dev->ExitedBootServices = TRUE;

  //
  // If AuroraBios/AuroraCsm currently owns DockChannel (Suspended == TRUE),
  // it already published the authoritative 'MTPH' record (possibly including
  // MultiTouch readiness); do not overwrite it.
  //
  if (!Dev->Suspended) {
    MtpQuiesceIrqLocked (Dev);
    (VOID)MtpPublishHandoffLocked (Dev);
  }
}

//
// EFI_SIMPLE_TEXT_INPUT_PROTOCOL
//
STATIC
EFI_STATUS
EFIAPI
MtpTextInReset (
  IN EFI_SIMPLE_TEXT_INPUT_PROTOCOL  *This,
  IN BOOLEAN                         ExtendedVerification
  )
{
  APPLE_MTP_CONIN_DEV  *Dev = BASE_CR (This, APPLE_MTP_CONIN_DEV, TextIn);
  EFI_TPL              OldTpl;

  OldTpl = gBS->RaiseTPL (TPL_NOTIFY);
  if (!Dev->Suspended && !Dev->ExitedBootServices) {
    MtpDrainRxLocked (Dev, MtpNowMs ());
  }

  AppleMtpCoreResetQueue (&Dev->Core, ExtendedVerification);
  gBS->RestoreTPL (OldTpl);
  return EFI_SUCCESS;
}

STATIC
EFI_STATUS
EFIAPI
MtpTextInReadKeyStroke (
  IN  EFI_SIMPLE_TEXT_INPUT_PROTOCOL  *This,
  OUT EFI_INPUT_KEY                   *Key
  )
{
  APPLE_MTP_CONIN_DEV  *Dev = BASE_CR (This, APPLE_MTP_CONIN_DEV, TextIn);
  APPLE_MTP_UEFI_KEY   Popped;
  EFI_TPL              OldTpl;
  BOOLEAN              GotKey;

  if (Key == NULL) {
    return EFI_INVALID_PARAMETER;
  }

  OldTpl = gBS->RaiseTPL (TPL_NOTIFY);
  MtpPollHardwareLocked (Dev);
  GotKey = AppleMtpCorePopKey (&Dev->Core, &Popped, FALSE);
  gBS->RestoreTPL (OldTpl);

  if (!GotKey) {
    return EFI_NOT_READY;
  }

  Key->ScanCode    = Popped.ScanCode;
  Key->UnicodeChar = Popped.UnicodeChar;
  return EFI_SUCCESS;
}

//
// EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL
//
STATIC
EFI_STATUS
EFIAPI
MtpTextInExReset (
  IN EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL  *This,
  IN BOOLEAN                            ExtendedVerification
  )
{
  APPLE_MTP_CONIN_DEV  *Dev = BASE_CR (This, APPLE_MTP_CONIN_DEV, TextInEx);

  return MtpTextInReset (&Dev->TextIn, ExtendedVerification);
}

STATIC
EFI_STATUS
EFIAPI
MtpTextInExReadKeyStrokeEx (
  IN  EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL  *This,
  OUT EFI_KEY_DATA                       *KeyData
  )
{
  APPLE_MTP_CONIN_DEV  *Dev = BASE_CR (This, APPLE_MTP_CONIN_DEV, TextInEx);
  APPLE_MTP_UEFI_KEY   Popped;
  EFI_TPL              OldTpl;
  BOOLEAN              GotKey;

  if (KeyData == NULL) {
    return EFI_INVALID_PARAMETER;
  }

  OldTpl = gBS->RaiseTPL (TPL_NOTIFY);
  MtpPollHardwareLocked (Dev);
  GotKey = AppleMtpCorePopKey (&Dev->Core, &Popped, TRUE);
  if (!GotKey) {
    KeyData->Key.ScanCode            = SCAN_NULL;
    KeyData->Key.UnicodeChar         = CHAR_NULL;
    KeyData->KeyState.KeyShiftState  = APPLE_MTP_SHIFT_STATE_VALID;
    KeyData->KeyState.KeyToggleState = Dev->Core.ToggleState;
    gBS->RestoreTPL (OldTpl);
    return EFI_NOT_READY;
  }

  gBS->RestoreTPL (OldTpl);
  MtpConvertKeyToEfi (&Popped, KeyData);
  return EFI_SUCCESS;
}

STATIC
EFI_STATUS
EFIAPI
MtpTextInExSetState (
  IN EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL  *This,
  IN EFI_KEY_TOGGLE_STATE               *KeyToggleState
  )
{
  APPLE_MTP_CONIN_DEV  *Dev = BASE_CR (This, APPLE_MTP_CONIN_DEV, TextInEx);
  EFI_TPL              OldTpl;

  if (KeyToggleState == NULL) {
    return EFI_INVALID_PARAMETER;
  }

  if ((*KeyToggleState & EFI_TOGGLE_STATE_VALID) == 0u) {
    return EFI_UNSUPPORTED;
  }

  OldTpl = gBS->RaiseTPL (TPL_NOTIFY);
  AppleMtpCoreSetToggleState (&Dev->Core, *KeyToggleState);
  gBS->RestoreTPL (OldTpl);
  return EFI_SUCCESS;
}

STATIC
EFI_STATUS
EFIAPI
MtpTextInExRegisterKeyNotify (
  IN  EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL  *This,
  IN  EFI_KEY_DATA                       *KeyData,
  IN  EFI_KEY_NOTIFY_FUNCTION            KeyNotificationFunction,
  OUT VOID                               **NotifyHandle
  )
{
  APPLE_MTP_CONIN_DEV         *Dev = BASE_CR (This, APPLE_MTP_CONIN_DEV, TextInEx);
  APPLE_MTP_KEY_NOTIFY_ENTRY  *Entry;
  EFI_TPL                     OldTpl;

  if ((KeyData == NULL) || (KeyNotificationFunction == NULL) || (NotifyHandle == NULL)) {
    return EFI_INVALID_PARAMETER;
  }

  Entry = AllocateZeroPool (sizeof (*Entry));
  if (Entry == NULL) {
    return EFI_OUT_OF_RESOURCES;
  }

  Entry->Signature = APPLE_MTP_NOTIFY_SIGNATURE;
  Entry->KeyData   = *KeyData;
  Entry->NotifyFn  = KeyNotificationFunction;

  OldTpl = gBS->RaiseTPL (TPL_NOTIFY);
  InsertTailList (&Dev->NotifyList, &Entry->Link);
  gBS->RestoreTPL (OldTpl);

  *NotifyHandle = Entry;
  return EFI_SUCCESS;
}

STATIC
EFI_STATUS
EFIAPI
MtpTextInExUnregisterKeyNotify (
  IN EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL  *This,
  IN VOID                               *NotificationHandle
  )
{
  APPLE_MTP_CONIN_DEV  *Dev = BASE_CR (This, APPLE_MTP_CONIN_DEV, TextInEx);
  LIST_ENTRY           *Link;
  EFI_TPL              OldTpl;

  if (NotificationHandle == NULL) {
    return EFI_INVALID_PARAMETER;
  }

  OldTpl = gBS->RaiseTPL (TPL_NOTIFY);
  for (Link = GetFirstNode (&Dev->NotifyList);
       !IsNull (&Dev->NotifyList, Link);
       Link = GetNextNode (&Dev->NotifyList, Link))
  {
    APPLE_MTP_KEY_NOTIFY_ENTRY  *Entry = BASE_CR (Link, APPLE_MTP_KEY_NOTIFY_ENTRY, Link);
    if ((VOID *)Entry == NotificationHandle) {
      RemoveEntryList (&Entry->Link);
      gBS->RestoreTPL (OldTpl);
      FreePool (Entry);
      return EFI_SUCCESS;
    }
  }

  gBS->RestoreTPL (OldTpl);
  return EFI_INVALID_PARAMETER;
}

//
// APPLE_MTP_CONSOLE_CONTROL_PROTOCOL
//
STATIC
EFI_STATUS
EFIAPI
MtpControlSuspend (
  IN APPLE_MTP_CONSOLE_CONTROL_PROTOCOL  *This
  )
{
  APPLE_MTP_CONIN_DEV  *Dev = BASE_CR (This, APPLE_MTP_CONIN_DEV, Control);
  EFI_TPL              OldTpl;

  OldTpl = gBS->RaiseTPL (TPL_NOTIFY);
  if (!Dev->Suspended && !Dev->ExitedBootServices) {
    if (Dev->PollTimer != NULL) {
      gBS->SetTimer (Dev->PollTimer, TimerCancel, 0);
    }

    MtpQuiesceIrqLocked (Dev);
    (VOID)MtpPublishHandoffLocked (Dev);
    Dev->Suspended = TRUE;
  }

  gBS->RestoreTPL (OldTpl);
  return EFI_SUCCESS;
}

STATIC
EFI_STATUS
EFIAPI
MtpControlResume (
  IN APPLE_MTP_CONSOLE_CONTROL_PROTOCOL  *This
  )
{
  APPLE_MTP_CONIN_DEV  *Dev = BASE_CR (This, APPLE_MTP_CONIN_DEV, Control);
  EFI_TPL              OldTpl;

  OldTpl = gBS->RaiseTPL (TPL_NOTIFY);
  if (Dev->Suspended && !Dev->ExitedBootServices) {
    //
    // Sync TxSeq and endpoint readiness (especially MultiTouch.Ready) from the
    // 'MTPH' record published by AuroraBios/AuroraCsm before resuming polling.
    //
    if ((Dev->StagingVa != 0ULL) &&
        (Dev->StagingSize >= (APPLE_MTP_HANDOFF_OFFSET + sizeof (APPLE_MTP_PREBOOT_HANDOFF_RECORD))))
    {
      APPLE_MTP_PREBOOT_HANDOFF_RECORD  *Src;
      APPLE_MTP_PREBOOT_HANDOFF_RECORD  *Copy;

      Src  = (APPLE_MTP_PREBOOT_HANDOFF_RECORD *)(UINTN)(Dev->StagingVa + APPLE_MTP_HANDOFF_OFFSET);
      Copy = AllocatePool (sizeof (*Copy));
      if (Copy != NULL) {
        InvalidateDataCacheRange ((VOID *)Src, sizeof (*Src));
        CopyMem (Copy, Src, sizeof (*Copy));
        if (AppleMtpValidatePrebootHandoff (Copy)) {
          CopyMem (Dev->Core.TxSeq, Copy->TxSeq, sizeof (Dev->Core.TxSeq));
          if ((Copy->Flags & APPLE_MTP_HANDOFF_FLAG_STM_READY) != 0u) {
            Dev->Core.Stm.Ready = TRUE;
          }

          if ((Copy->Flags & APPLE_MTP_HANDOFF_FLAG_KB_READY) != 0u) {
            Dev->Core.Keyboard.Ready = TRUE;
          }

          if ((Copy->Flags & APPLE_MTP_HANDOFF_FLAG_MT_READY) != 0u) {
            Dev->Core.MultiTouch.Ready = TRUE;
          }
        }

        FreePool (Copy);
      }
    }

    AppleMtpStreamConsume (&Dev->Core.Stream);
    AppleMtpCoreResetQueue (&Dev->Core, TRUE);

    {
      UINT32  Mask = MmioRead32 ((UINTN)(Dev->IrqBase + APPLE_MTP_DC_IRQ_MASK));
      MmioWrite32 ((UINTN)(Dev->IrqBase + APPLE_MTP_DC_IRQ_MASK), Mask & ~0x0Cu);
      MmioWrite32 ((UINTN)(Dev->IrqBase + APPLE_MTP_DC_IRQ_FLAG), 0x0Cu);
      MmioWrite32 ((UINTN)(Dev->CfgBase + APPLE_MTP_DC_CFG_RX_THRESH), 1u);
    }

    Dev->Suspended = FALSE;
    if (Dev->PollTimer != NULL) {
      gBS->SetTimer (Dev->PollTimer, TimerPeriodic, APPLE_MTP_CONIN_POLL_PERIOD_100NS);
    }
  }

  gBS->RestoreTPL (OldTpl);
  return EFI_SUCCESS;
}

STATIC
EFI_STATUS
EFIAPI
MtpControlPublishHandoff (
  IN APPLE_MTP_CONSOLE_CONTROL_PROTOCOL  *This
  )
{
  APPLE_MTP_CONIN_DEV  *Dev = BASE_CR (This, APPLE_MTP_CONIN_DEV, Control);
  EFI_TPL              OldTpl;
  BOOLEAN              Ok;

  OldTpl = gBS->RaiseTPL (TPL_NOTIFY);
  Ok     = MtpPublishHandoffLocked (Dev);
  gBS->RestoreTPL (OldTpl);
  return Ok ? EFI_SUCCESS : EFI_NOT_READY;
}

STATIC
BOOLEAN
EFIAPI
MtpControlIsActive (
  IN APPLE_MTP_CONSOLE_CONTROL_PROTOCOL  *This
  )
{
  APPLE_MTP_CONIN_DEV  *Dev = BASE_CR (This, APPLE_MTP_CONIN_DEV, Control);

  return (!Dev->Suspended && !Dev->ExitedBootServices);
}

STATIC
BOOLEAN
MtpHasCarrierInputMailbox (
  VOID
  )
{
  dt_node_t  *Chosen;
  UINTN      Size = 0u;

  Chosen = dt_get ("/chosen");
  if (Chosen == NULL) {
    return FALSE;
  }

  return (dt_node_prop (Chosen, "aura,windows-input-v1", &Size) != NULL);
}

STATIC
BOOLEAN
MtpStagingRangeIsReservedInGcd (
  IN UINT64  Base,
  IN UINT64  Size
  )
{
  UINTN                            Count = 0u;
  EFI_GCD_MEMORY_SPACE_DESCRIPTOR  *Map  = NULL;
  UINTN                            Idx;
  UINT64                           Top;
  BOOLEAN                          Safe = TRUE;

  if ((Size == 0ULL) || (Base > (MAX_UINT64 - Size)) || (gDS == NULL)) {
    return FALSE;
  }

  Top = Base + Size;
  if (EFI_ERROR (gDS->GetMemorySpaceMap (&Count, &Map)) || (Map == NULL)) {
    return FALSE;
  }

  for (Idx = 0u; Idx < Count; Idx++) {
    UINT64  DescBase;
    UINT64  DescTop;

    if (Map[Idx].GcdMemoryType != EfiGcdMemoryTypeSystemMemory) {
      continue;
    }

    DescBase = Map[Idx].BaseAddress;
    if (Map[Idx].Length > (MAX_UINT64 - DescBase)) {
      Safe = FALSE;
      break;
    }

    DescTop = DescBase + Map[Idx].Length;
    if ((DescBase < Top) && (Base < DescTop)) {
      DEBUG ((
        DEBUG_ERROR,
        "MTPHID: staging range [0x%Lx, 0x%Lx) overlaps GCD system memory [0x%Lx, 0x%Lx); refusing\n",
        Base,
        Top,
        DescBase,
        DescTop
        ));
      Safe = FALSE;
      break;
    }
  }

  FreePool (Map);
  return Safe;
}

STATIC
BOOLEAN
MtpPolicyDisabledInAdt (
  VOID
  )
{
  dt_node_t    *Chosen;
  CONST UINT8  *Policy;
  UINTN        PolicySize = 0u;

  Chosen = dt_get ("/chosen");
  if (Chosen == NULL) {
    return FALSE;
  }

  Policy = (CONST UINT8 *)dt_node_prop (Chosen, AURA_MTP_DISABLED_PROPERTY, &PolicySize);
  if (Policy == NULL) {
    return FALSE;
  }

  if (PolicySize != sizeof (UINT32)) {
    return TRUE;
  }

  return (MtpRdLe32Local (Policy) != 0u);
}

STATIC
BOOLEAN
MtpTryAdoptExistingHandoff (
  IN OUT APPLE_MTP_CONIN_DEV  *Dev
  )
{
  APPLE_MTP_PREBOOT_HANDOFF_RECORD  *Src;
  APPLE_MTP_PREBOOT_HANDOFF_RECORD  *Copy;
  BOOLEAN                           Adopted;

  if ((Dev->StagingVa == 0ULL) ||
      (Dev->StagingSize < (APPLE_MTP_HANDOFF_OFFSET + sizeof (APPLE_MTP_PREBOOT_HANDOFF_RECORD))))
  {
    return FALSE;
  }

  Src  = (APPLE_MTP_PREBOOT_HANDOFF_RECORD *)(UINTN)(Dev->StagingVa + APPLE_MTP_HANDOFF_OFFSET);
  Copy = AllocatePool (sizeof (*Copy));
  if (Copy == NULL) {
    return FALSE;
  }

  InvalidateDataCacheRange ((VOID *)Src, sizeof (*Src));
  CopyMem (Copy, Src, sizeof (*Copy));
  Adopted = AppleMtpCoreAdoptHandoff (&Dev->Core, Copy);
  FreePool (Copy);
  return Adopted;
}

EFI_STATUS
EFIAPI
AppleMtpHidDxeInitialize (
  IN EFI_HANDLE        ImageHandle,
  IN EFI_SYSTEM_TABLE  *SystemTable
  )
{
  dt_node_t            *DockNode;
  UINT64               IrqBase  = 0ULL;
  UINT64               CfgBase  = 0ULL;
  UINT64               DataBase = 0ULL;
  UINT64               RegBase  = 0ULL;
  UINT64               RegSize  = 0ULL;
  UINT64               StagingVa;
  UINT32               StagingSize;
  APPLE_MTP_CONIN_DEV  *Dev;
  UINT32               StartMs;
  UINT32               LastPacketMs;
  UINT32               LastCount;
  BOOLEAN              Adopted;
  EFI_STATUS           Status;

  (VOID)ImageHandle;
  (VOID)SystemTable;

  //
  // Gate 1: Skip DockChannel if Aura exposes an EL2 carrier input mailbox
  // (/chosen/aura,windows-input-v1) instead of direct DockChannel access.
  //
  if (MtpHasCarrierInputMailbox ()) {
    DEBUG ((DEBUG_INFO, "MTPHID: carrier input mailbox present; leaving DockChannel untouched\n"));
    return EFI_SUCCESS;
  }

  //
  // Gate 2: Respect Aura's explicit /chosen/aura,windows-mtp-disabled policy.
  //
  if (MtpPolicyDisabledInAdt ()) {
    DEBUG ((DEBUG_INFO, "MTPHID: disabled by /chosen/%a\n", AURA_MTP_DISABLED_PROPERTY));
    return EFI_SUCCESS;
  }

  //
  // Gate 3: Require a valid reserved MTP staging carveout that does not overlap
  // live DXE SystemMemory in the GCD map, so we never consume the one-shot 0xF0
  // INIT stream without safely preserving 'MTPH' for Windows.
  //
  StagingVa   = PcdGet64 (PcdAppleMtpStagingBase);
  StagingSize = PcdGet32 (PcdAppleMtpStagingSize);
  if ((StagingVa == 0ULL) ||
      (StagingSize < (APPLE_MTP_HANDOFF_OFFSET + sizeof (APPLE_MTP_PREBOOT_HANDOFF_RECORD))) ||
      !MtpStagingRangeIsReservedInGcd (
         StagingVa + APPLE_MTP_HANDOFF_OFFSET,
         sizeof (APPLE_MTP_PREBOOT_HANDOFF_RECORD)
         ))
  {
    DEBUG ((DEBUG_INFO, "MTPHID: no reserved MTP staging carveout; leaving DockChannel untouched\n"));
    return EFI_SUCCESS;
  }

  //
  // Gate 4: Locate /arm-io/dockchannel-mtp MMIO apertures from live ADT.
  // Never touch /arm-io/mtp ASC registers.
  //
  DockNode = dt_get ("/arm-io/dockchannel-mtp");
  if (DockNode == NULL) {
    return EFI_SUCCESS;
  }

  if ((dt_node_reg (DockNode, 1, &RegBase, &RegSize) == 0) && (RegSize >= 0x1000u)) {
    IrqBase = RegBase;
  }

  if ((dt_node_reg (DockNode, 2, &RegBase, &RegSize) == 0) && (RegSize >= 0x1000u)) {
    CfgBase = RegBase;
  }

  if ((dt_node_reg (DockNode, 3, &RegBase, &RegSize) == 0) && (RegSize >= 0x1000u)) {
    DataBase = RegBase;
  } else if (CfgBase != 0ULL) {
    DataBase = CfgBase + 0x4000ULL;
  }

  if ((IrqBase == 0ULL) || (CfgBase == 0ULL) || (DataBase == 0ULL)) {
    DEBUG ((DEBUG_INFO, "MTPHID: incomplete /arm-io/dockchannel-mtp registers\n"));
    return EFI_SUCCESS;
  }

  Dev = AllocateZeroPool (sizeof (*Dev));
  if (Dev == NULL) {
    return EFI_OUT_OF_RESOURCES;
  }

  Dev->IrqBase     = IrqBase;
  Dev->CfgBase     = CfgBase;
  Dev->DataBase    = DataBase;
  Dev->StagingVa   = StagingVa;
  Dev->StagingSize = StagingSize;
  InitializeListHead (&Dev->NotifyList);
  AppleMtpCoreInit (&Dev->Core);

  //
  // Mask DockChannel channel-1 interrupts while UEFI polls the FIFO.
  //
  {
    UINT32  Mask = MmioRead32 ((UINTN)(Dev->IrqBase + APPLE_MTP_DC_IRQ_MASK));
    MmioWrite32 ((UINTN)(Dev->IrqBase + APPLE_MTP_DC_IRQ_MASK), Mask & ~0x0Cu);
    MmioWrite32 ((UINTN)(Dev->IrqBase + APPLE_MTP_DC_IRQ_FLAG), 0x0Cu);
    MmioWrite32 ((UINTN)(Dev->CfgBase + APPLE_MTP_DC_CFG_RX_THRESH), 1u);
  }

  Adopted = MtpTryAdoptExistingHandoff (Dev);
  if (!Adopted) {
    //
    // Drain initial 0xF0 INIT packets emitted by prebooted MTP RTKit.
    // Exits immediately once STM + Keyboard + MultiTouch INIT complete
    // (~1-5 ms on J813), or bails after 100 ms if the FIFO stays silent.
    //
    StartMs      = MtpNowMs ();
    LastPacketMs = StartMs;
    LastCount    = 0u;
    while ((MtpNowMs () - StartMs) < 900u) {
      MtpDrainRxLocked (Dev, MtpNowMs ());
      if (Dev->Core.PacketsRx != LastCount) {
        LastCount    = Dev->Core.PacketsRx;
        LastPacketMs = MtpNowMs ();
      }

      if (Dev->Core.Stm.InitComplete &&
          Dev->Core.Keyboard.InitComplete &&
          Dev->Core.MultiTouch.InitComplete)
      {
        break;
      }

      if ((Dev->Core.PacketsRx == 0u) && ((MtpNowMs () - StartMs) >= 100u)) {
        break;
      }

      if ((Dev->Core.Stm.InitComplete || Dev->Core.Keyboard.InitComplete) &&
          ((MtpNowMs () - LastPacketMs) >= 250u))
      {
        break;
      }

      MicroSecondDelay (2000);
    }
  }

  if (!Dev->Core.Stm.Present && !Dev->Core.Keyboard.Present) {
    DEBUG ((
      DEBUG_INFO,
      "MTPHID: no prebooted MTP INIT stream (rxPkts=%u errs=%u)\n",
      Dev->Core.PacketsRx,
      Dev->Core.FramingErrors
      ));
    FreePool (Dev);
    return EFI_SUCCESS;
  }

  //
  // Enable STM first (required ordering barrier on Apple MTP firmware).
  //
  if (Dev->Core.Stm.Present && !Dev->Core.Stm.Ready) {
    if (MtpSendEnableInterface (Dev, Dev->Core.Stm.Interface)) {
      Dev->Core.Stm.Enabled = TRUE;
      StartMs               = MtpNowMs ();
      while (!Dev->Core.Stm.Ready && ((MtpNowMs () - StartMs) < 800u)) {
        MtpDrainRxLocked (Dev, MtpNowMs ());
        MicroSecondDelay (2000);
      }
    }
  }

  //
  // Enable built-in keyboard (requires zero firmware upload).
  //
  if (Dev->Core.Keyboard.Present && !Dev->Core.Keyboard.Ready) {
    if (MtpSendEnableInterface (Dev, Dev->Core.Keyboard.Interface)) {
      Dev->Core.Keyboard.Enabled = TRUE;
      Dev->Core.Keyboard.Ready   = TRUE;
    }
  }

  //
  // Always publish 'MTPH' once we have consumed any 0xF0 INIT packets so
  // Windows AppleMtpHid.sys and AuroraBios can adopt the endpoints cleanly.
  //
  (VOID)MtpPublishHandoffLocked (Dev);

  if (!Dev->Core.Keyboard.Present || !Dev->Core.Keyboard.Ready) {
    DEBUG ((
      DEBUG_ERROR,
      "MTPHID: keyboard not ready (stm=%u kbPresent=%u kbReady=%u initBytes=%u); handoff preserved\n",
      Dev->Core.Stm.Ready ? 1u : 0u,
      Dev->Core.Keyboard.Present ? 1u : 0u,
      Dev->Core.Keyboard.Ready ? 1u : 0u,
      Dev->Core.CapturedInitLen
      ));
    FreePool (Dev);
    return EFI_SUCCESS;
  }

  //
  // Build VenHw(gAppleMtpConsoleDevicePathGuid) device path and protocol tables.
  //
  Dev->DevicePath.Vendor.Header.Type      = HARDWARE_DEVICE_PATH;
  Dev->DevicePath.Vendor.Header.SubType   = HW_VENDOR_DP;
  Dev->DevicePath.Vendor.Header.Length[0] = (UINT8)(sizeof (VENDOR_DEVICE_PATH) & 0xFFu);
  Dev->DevicePath.Vendor.Header.Length[1] = (UINT8)((sizeof (VENDOR_DEVICE_PATH) >> 8) & 0xFFu);
  CopyGuid (&Dev->DevicePath.Vendor.Guid, &gAppleMtpConsoleDevicePathGuid);
  Dev->DevicePath.End.Type      = END_DEVICE_PATH_TYPE;
  Dev->DevicePath.End.SubType   = END_ENTIRE_DEVICE_PATH_SUBTYPE;
  Dev->DevicePath.End.Length[0] = (UINT8)sizeof (EFI_DEVICE_PATH_PROTOCOL);
  Dev->DevicePath.End.Length[1] = 0u;

  Dev->TextIn.Reset         = MtpTextInReset;
  Dev->TextIn.ReadKeyStroke = MtpTextInReadKeyStroke;

  Dev->TextInEx.Reset               = MtpTextInExReset;
  Dev->TextInEx.ReadKeyStrokeEx     = MtpTextInExReadKeyStrokeEx;
  Dev->TextInEx.SetState            = MtpTextInExSetState;
  Dev->TextInEx.RegisterKeyNotify   = MtpTextInExRegisterKeyNotify;
  Dev->TextInEx.UnregisterKeyNotify = MtpTextInExUnregisterKeyNotify;

  Dev->Control.Revision       = APPLE_MTP_CONSOLE_CONTROL_PROTOCOL_REVISION;
  Dev->Control.Suspend        = MtpControlSuspend;
  Dev->Control.Resume         = MtpControlResume;
  Dev->Control.PublishHandoff = MtpControlPublishHandoff;
  Dev->Control.IsActive       = MtpControlIsActive;

  Status = gBS->CreateEvent (
                  EVT_NOTIFY_WAIT,
                  TPL_NOTIFY,
                  MtpWaitForKeyNotify,
                  Dev,
                  &Dev->TextIn.WaitForKey
                  );
  if (EFI_ERROR (Status)) {
    goto ErrorCleanup;
  }

  Status = gBS->CreateEvent (
                  EVT_NOTIFY_WAIT,
                  TPL_NOTIFY,
                  MtpWaitForKeyExNotify,
                  Dev,
                  &Dev->TextInEx.WaitForKeyEx
                  );
  if (EFI_ERROR (Status)) {
    goto ErrorCleanup;
  }

  Status = gBS->CreateEvent (
                  EVT_NOTIFY_SIGNAL,
                  TPL_CALLBACK,
                  MtpDispatchKeyNotifies,
                  Dev,
                  &Dev->KeyNotifyEvent
                  );
  if (EFI_ERROR (Status)) {
    goto ErrorCleanup;
  }

  Status = gBS->CreateEvent (
                  EVT_TIMER | EVT_NOTIFY_SIGNAL,
                  TPL_NOTIFY,
                  MtpTimerPollCallback,
                  Dev,
                  &Dev->PollTimer
                  );
  if (EFI_ERROR (Status)) {
    goto ErrorCleanup;
  }

  Status = gBS->CreateEventEx (
                  EVT_NOTIFY_SIGNAL,
                  TPL_NOTIFY,
                  MtpOnExitBootServices,
                  Dev,
                  &gEfiEventExitBootServicesGuid,
                  &Dev->ExitBootServicesEvent
                  );
  if (EFI_ERROR (Status)) {
    goto ErrorCleanup;
  }

  Status = gBS->InstallMultipleProtocolInterfaces (
                  &Dev->Handle,
                  &gEfiDevicePathProtocolGuid,
                  &Dev->DevicePath,
                  &gEfiSimpleTextInProtocolGuid,
                  &Dev->TextIn,
                  &gEfiSimpleTextInputExProtocolGuid,
                  &Dev->TextInEx,
                  &gAppleMtpConsoleControlProtocolGuid,
                  &Dev->Control,
                  NULL
                  );
  if (EFI_ERROR (Status)) {
    goto ErrorCleanup;
  }

  mMtpDev = Dev;
  gBS->SetTimer (Dev->PollTimer, TimerPeriodic, APPLE_MTP_CONIN_POLL_PERIOD_100NS);

  DEBUG ((
    DEBUG_ERROR,
    "MTPHID: ConIn keyboard ready (stm=%u kb=%u mt=%u rptIds=%u initBytes=%u handoff=0x%Lx)\n",
    Dev->Core.Stm.Ready ? 1u : 0u,
    Dev->Core.Keyboard.Interface,
    Dev->Core.MultiTouch.Present ? Dev->Core.MultiTouch.Interface : 0u,
    Dev->Core.Keyboard.UsesReportIds ? 1u : 0u,
    Dev->Core.CapturedInitLen,
    Dev->StagingVa + APPLE_MTP_HANDOFF_OFFSET
    ));

  return EFI_SUCCESS;

ErrorCleanup:
  if (Dev->ExitBootServicesEvent != NULL) {
    gBS->CloseEvent (Dev->ExitBootServicesEvent);
  }

  if (Dev->PollTimer != NULL) {
    gBS->CloseEvent (Dev->PollTimer);
  }

  if (Dev->KeyNotifyEvent != NULL) {
    gBS->CloseEvent (Dev->KeyNotifyEvent);
  }

  if (Dev->TextInEx.WaitForKeyEx != NULL) {
    gBS->CloseEvent (Dev->TextInEx.WaitForKeyEx);
  }

  if (Dev->TextIn.WaitForKey != NULL) {
    gBS->CloseEvent (Dev->TextIn.WaitForKey);
  }

  FreePool (Dev);
  return Status;
}
