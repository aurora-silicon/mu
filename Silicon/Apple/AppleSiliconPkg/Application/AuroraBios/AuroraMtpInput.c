/** @file
  Native Apple MTP (DockChannel) Keyboard + Trackpad input and FPWM Keyboard
  Backlight controller for Aurora UEFI Setup on Apple Silicon (J813 / M5).

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#include "AuroraMtpInput.h"
#ifdef AURORA_BIOS_HOST_TEST
#include "../../Include/Library/AuroraNtfsLib.h"
#else
#include <Library/AuroraNtfsLib.h>
#endif

#ifdef AURORA_BIOS_HOST_TEST
#include <string.h>
#define MTP_ZERO(P, S)    memset ((P), 0, (S))
#define MTP_COPY(D, S, N) memcpy ((D), (S), (N))
#else
#include <Uefi.h>
#include <PiDxe.h>
#include <Guid/FileInfo.h>
#include <IndustryStandard/AuraMtpHandoff.h>
#include <Library/AppleDTLib.h>
#if defined(AURORA_CSM_MTP_PM2_RESET) && !defined(AURORA_BIOS_HOST_TEST)
#include <Library/ArmHvcLib.h>
#include <AuroraCsmCtl.h>
#endif
#include <Library/BaseLib.h>
#include <Library/BaseMemoryLib.h>
#include <IndustryStandard/AuraMtpAfeReset.h>
#include <Library/CacheMaintenanceLib.h>
#include <Library/DebugLib.h>
#include <Library/DxeServicesTableLib.h>
#include <Library/IoLib.h>
#include <Library/MemoryAllocationLib.h>
#include <Library/PcdLib.h>
#include <Library/TimerLib.h>
#include <Library/UefiBootServicesTableLib.h>
#include <Protocol/AppleMtpConsoleControl.h>
#include <Protocol/BlockIo.h>
#include <Protocol/SimpleFileSystem.h>
#define MTP_ZERO(P, S)    ZeroMem ((P), (S))
#define MTP_COPY(D, S, N) CopyMem ((D), (S), (N))
#endif

// ---------------------------------------------------------------------------
// Little-Endian Helpers
// ---------------------------------------------------------------------------
static UINT16
MtpRdLe16 (
  const UINT8  *P
  )
{
  return (UINT16)((UINT16)P[0] | ((UINT16)P[1] << 8));
}

static INT16
MtpRdLeS16 (
  const UINT8  *P
  )
{
  return (INT16)MtpRdLe16 (P);
}

static UINT32
MtpRdLe32 (
  const UINT8  *P
  )
{
  return (UINT32)P[0] |
         ((UINT32)P[1] << 8) |
         ((UINT32)P[2] << 16) |
         ((UINT32)P[3] << 24);
}

static VOID
MtpWrLe16 (
  UINT8   *P,
  UINT16  V
  )
{
  P[0] = (UINT8)(V & 0xFFu);
  P[1] = (UINT8)((V >> 8) & 0xFFu);
}

static VOID
MtpWrLe32 (
  UINT8   *P,
  UINT32  V
  )
{
  P[0] = (UINT8)(V & 0xFFu);
  P[1] = (UINT8)((V >> 8) & 0xFFu);
  P[2] = (UINT8)((V >> 16) & 0xFFu);
  P[3] = (UINT8)((V >> 24) & 0xFFu);
}

#ifndef AURORA_BIOS_HOST_TEST
static VOID
MtpWrLe64 (
  UINT8   *P,
  UINT64  V
  )
{
  MtpWrLe32 (P, (UINT32)(V & 0xFFFFFFFFULL));
  MtpWrLe32 (P + 4u, (UINT32)((V >> 32) & 0xFFFFFFFFULL));
}

static BOOLEAN
MtpStrEq (
  const UINT8  *Buf,
  UINTN        Len,
  const char   *Lit
  )
{
  UINTN  I = 0;

  while (Lit[I] != '\0') {
    if (I >= Len || Buf[I] != (UINT8)Lit[I]) {
      return FALSE;
    }
    I++;
  }
  return (I == Len);
}
#endif

// ---------------------------------------------------------------------------
// Portable DockChannel + MTP Protocol Core
// ---------------------------------------------------------------------------
UINT32
AuroraDcComputeChecksum (
  const UINT8  *Data,
  UINTN        Length
  )
{
  UINT32  Sum = 0;
  UINTN   Off;

  for (Off = 0; Off + 4u <= Length; Off += 4u) {
    Sum += MtpRdLe32 (Data + Off);
  }
  return 0xFFFFFFFFu - Sum;
}

BOOLEAN
AuroraMtpBuildCommandPacket (
  UINT8        Sequence,
  UINT8        Interface,
  UINT8        ReportType,
  UINT8        RequestType,
  const UINT8  *Payload,
  UINTN        PayloadLength,
  UINT8        *OutBuf,
  UINTN        OutCap,
  UINTN        *OutLen
  )
{
  UINTN   PaddedLen;
  UINTN   BodyLen;
  UINTN   TotalLen;
  UINT8   *Body;
  UINT32  Csum;

  if (OutBuf == NULL || OutLen == NULL || Interface >= AURORA_DC_MAX_IFACE) {
    return FALSE;
  }
  if (Payload == NULL && PayloadLength != 0u) {
    return FALSE;
  }

  PaddedLen = (PayloadLength + 3u) & ~(UINTN)3u;
  BodyLen   = AURORA_MTP_SUBHDR_SIZE + PaddedLen;
  TotalLen  = AURORA_DC_HDR_SIZE + BodyLen + AURORA_DC_CSUM_SIZE;
  if (TotalLen > OutCap || BodyLen > 0xFFFCu) {
    return FALSE;
  }

  // DockChannel 8-byte header
  OutBuf[0] = AURORA_DC_HDR_SIZE;
  OutBuf[1] = AURORA_DC_CHANNEL_CMD;
  MtpWrLe16 (OutBuf + 2u, (UINT16)BodyLen);
  OutBuf[4] = Sequence;
  OutBuf[5] = Interface;
  OutBuf[6] = 0;
  OutBuf[7] = 0;

  // MTP 8-byte subheader + aligned payload
  Body = OutBuf + AURORA_DC_HDR_SIZE;
  Body[0] = (UINT8)(((ReportType & 3u) << 6) | (RequestType & 0x3Fu));
  Body[1] = 0;
  MtpWrLe16 (Body + 2u, (UINT16)PayloadLength);
  MtpWrLe32 (Body + 4u, 0u);
  if (PayloadLength > 0u) {
    MTP_COPY (Body + AURORA_MTP_SUBHDR_SIZE, Payload, PayloadLength);
  }
  if (PaddedLen > PayloadLength) {
    MTP_ZERO (Body + AURORA_MTP_SUBHDR_SIZE + PayloadLength, PaddedLen - PayloadLength);
  }

  Csum = AuroraDcComputeChecksum (OutBuf, AURORA_DC_HDR_SIZE + BodyLen);
  MtpWrLe32 (OutBuf + AURORA_DC_HDR_SIZE + BodyLen, Csum);
  *OutLen = TotalLen;
  return TRUE;
}

static BOOLEAN
ParsePacketBuffer (
  const UINT8        *Buf,
  UINT32             Len,
  AURORA_MTP_PACKET  *Out
  )
{
  UINT16       BodyLen;
  UINT32       ExpectedCsum;
  UINT32       SuppliedCsum;
  const UINT8  *Body;
  UINT8        Flags;
  UINT8        Group;
  UINT8        Req;
  UINT16       PayloadLen;
  UINT32       PaddedLen;

  MTP_ZERO (Out, sizeof (*Out));
  if (Len < AURORA_DC_HDR_SIZE + AURORA_DC_CSUM_SIZE) {
    return FALSE;
  }
  if (Buf[0] != AURORA_DC_HDR_SIZE) {
    return FALSE;
  }
  if (Buf[1] != AURORA_DC_CHANNEL_CMD && Buf[1] != AURORA_DC_CHANNEL_RPT) {
    return FALSE;
  }
  if (Buf[5] >= AURORA_DC_MAX_IFACE || Buf[6] != 0u || Buf[7] != 0u) {
    return FALSE;
  }
  BodyLen = MtpRdLe16 (Buf + 2u);
  if ((BodyLen & 3u) != 0u) {
    return FALSE;
  }
  if (Len != (UINT32)AURORA_DC_HDR_SIZE + (UINT32)BodyLen + (UINT32)AURORA_DC_CSUM_SIZE) {
    return FALSE;
  }

  ExpectedCsum = AuroraDcComputeChecksum (Buf, (UINTN)AURORA_DC_HDR_SIZE + (UINTN)BodyLen);
  SuppliedCsum = MtpRdLe32 (Buf + AURORA_DC_HDR_SIZE + BodyLen);
  if (ExpectedCsum != SuppliedCsum) {
    return FALSE;
  }

  if (BodyLen < AURORA_MTP_SUBHDR_SIZE) {
    return FALSE;
  }
  Body       = Buf + AURORA_DC_HDR_SIZE;
  Flags      = Body[0];
  Group      = (Flags >> 6) & 3u;
  Req        = Flags & 0x3Fu;
  PayloadLen = MtpRdLe16 (Body + 2u);
  PaddedLen  = ((UINT32)PayloadLen + 3u) & ~3u;
  if (Body[1] != 0u || Group > 2u || Req > 1u) {
    return FALSE;
  }
  if ((UINT32)AURORA_MTP_SUBHDR_SIZE + PaddedLen != (UINT32)BodyLen) {
    return FALSE;
  }

  // Note: trailing bytes in [PayloadLen, PaddedLen) are NOT required to be zero
  // (Apple MTP firmware echoes the interface ID in the pad tail on ENABLE ACK).
  Out->Channel       = Buf[1];
  Out->Sequence      = Buf[4];
  Out->Interface     = Buf[5];
  Out->BodyLength    = BodyLen;
  Out->Body          = Body;
  Out->ReportType    = Group;
  Out->RequestType   = Req;
  Out->PayloadLength = PayloadLen;
  Out->ReturnCode    = MtpRdLe32 (Body + 4u);
  Out->Payload       = Body + AURORA_MTP_SUBHDR_SIZE;
  return TRUE;
}

BOOLEAN
AuroraMtpStreamPushByte (
  AURORA_MTP_STREAM  *Stream,
  UINT8              Byte,
  AURORA_MTP_PACKET  *OutPacket,
  BOOLEAN            *OutReady
  )
{
  UINT16  BodyLen;

  *OutReady = FALSE;
  if (Stream == NULL || OutPacket == NULL) {
    return FALSE;
  }
  if (Stream->Length >= sizeof (Stream->Buffer)) {
    MTP_ZERO (Stream, sizeof (*Stream));
    return FALSE;
  }

  // Re-sync byte-by-byte if the very first byte is not valid header length 0x08
  if (Stream->Length == 0u && Byte != AURORA_DC_HDR_SIZE) {
    return FALSE;
  }

  Stream->Buffer[Stream->Length++] = Byte;
  if (Stream->Length == AURORA_DC_HDR_SIZE) {
    if (Stream->Buffer[0] != AURORA_DC_HDR_SIZE ||
        (Stream->Buffer[1] != AURORA_DC_CHANNEL_CMD && Stream->Buffer[1] != AURORA_DC_CHANNEL_RPT) ||
        Stream->Buffer[5] >= AURORA_DC_MAX_IFACE ||
        Stream->Buffer[6] != 0u ||
        Stream->Buffer[7] != 0u) {
      MTP_ZERO (Stream, sizeof (*Stream));
      return FALSE;
    }
    BodyLen = MtpRdLe16 (Stream->Buffer + 2u);
    if ((BodyLen & 3u) != 0u) {
      MTP_ZERO (Stream, sizeof (*Stream));
      return FALSE;
    }
    Stream->ExpectedLength = AURORA_DC_HDR_SIZE + (UINT32)BodyLen + AURORA_DC_CSUM_SIZE;
    if (Stream->ExpectedLength > sizeof (Stream->Buffer)) {
      MTP_ZERO (Stream, sizeof (*Stream));
      return FALSE;
    }
  }

  if (Stream->ExpectedLength == 0u || Stream->Length < Stream->ExpectedLength) {
    return TRUE;
  }

  if (!ParsePacketBuffer (Stream->Buffer, Stream->Length, OutPacket)) {
    MTP_ZERO (Stream, sizeof (*Stream));
    return FALSE;
  }
  *OutReady = TRUE;
  return TRUE;
}

VOID
AuroraMtpStreamConsume (
  AURORA_MTP_STREAM  *Stream
  )
{
  if (Stream != NULL) {
    Stream->Length         = 0;
    Stream->ExpectedLength = 0;
  }
}

BOOLEAN
AuroraMtpHidUsesReportIds (
  const UINT8  *Descriptor,
  UINTN        Length,
  BOOLEAN      *UsesReportIds
  )
{
  UINTN  Off = 0;

  if (Descriptor == NULL || UsesReportIds == NULL || Length == 0u) {
    return FALSE;
  }
  *UsesReportIds = FALSE;
  while (Off < Length) {
    UINT8   Prefix = Descriptor[Off++];
    UINTN   DataLen;
    UINT32  Type;
    UINT32  Tag;

    if (Prefix == 0xFEu) {
      if (Length - Off < 2u) {
        return FALSE;
      }
      DataLen = Descriptor[Off];
      Off += 2u;
      if (DataLen > Length - Off) {
        return FALSE;
      }
      Off += DataLen;
      continue;
    }
    switch (Prefix & 3u) {
      case 0u: DataLen = 0u; break;
      case 1u: DataLen = 1u; break;
      case 2u: DataLen = 2u; break;
      default: DataLen = 4u; break;
    }
    if (DataLen > Length - Off) {
      return FALSE;
    }
    Type = (Prefix >> 2) & 3u;
    Tag  = (Prefix >> 4) & 0x0Fu;
    if (Type == 1u && Tag == 8u) {  // Global item: Report ID
      if (DataLen != 1u || Descriptor[Off] == 0u) {
        return FALSE;
      }
      *UsesReportIds = TRUE;
    }
    Off += DataLen;
  }
  return TRUE;
}

BOOLEAN
AuroraMtpPrepareFirmware (
  const UINT8  *Container,
  UINTN        ContainerLen,
  UINT8        TargetInterface,
  UINT8        *StagingOut,
  UINTN        StagingCap,
  UINTN        *OutPayloadLen
  )
{
  UINT32  Magic;
  UINT32  Version;
  UINT32  HdrLen;
  UINT32  DataLen;
  UINT32  IfaceOff;

  if (Container == NULL || StagingOut == NULL || OutPayloadLen == NULL) {
    return FALSE;
  }
  *OutPayloadLen = 0;
  if (TargetInterface == AURORA_MTP_IFACE_COMM || TargetInterface >= AURORA_DC_MAX_IFACE) {
    return FALSE;
  }
  if (ContainerLen < AURORA_MTP_FW_HDR_SIZE || ContainerLen > AURORA_MTP_FW_MAX_CONTAINER) {
    return FALSE;
  }

  Magic    = MtpRdLe32 (Container + 0u);
  Version  = MtpRdLe32 (Container + 4u);
  HdrLen   = MtpRdLe32 (Container + 8u);
  DataLen  = MtpRdLe32 (Container + 12u);
  IfaceOff = MtpRdLe32 (Container + 16u);
  if (Magic != AURORA_MTP_FW_MAGIC || Version != AURORA_MTP_FW_VERSION) {
    return FALSE;
  }
  if (HdrLen < AURORA_MTP_FW_HDR_SIZE || HdrLen > AURORA_MTP_FW_MAX_HDR || (UINTN)HdrLen > ContainerLen) {
    return FALSE;
  }
  if (DataLen == 0u || DataLen > AURORA_MTP_FW_MAX_DATA || (UINTN)DataLen > ContainerLen - (UINTN)HdrLen) {
    return FALSE;
  }
  if (IfaceOff >= DataLen || (UINTN)DataLen > StagingCap) {
    return FALSE;
  }

  MTP_COPY (StagingOut, Container + HdrLen, DataLen);
  if (IfaceOff != 0u) {
    StagingOut[IfaceOff] = TargetInterface;
  }
  *OutPayloadLen = DataLen;
  return TRUE;
}

// ---------------------------------------------------------------------------
// Apple USB-HID Keyboard Usage Translation + Key Repeat
// ---------------------------------------------------------------------------
AURORA_BIOS_KEY
AuroraMtpHidUsageToKey (
  UINT8    Usage,
  BOOLEAN  ShiftHeld
  )
{
  switch (Usage) {
    case 0x52u: return AURORA_KEY_UP;
    case 0x51u: return AURORA_KEY_DOWN;
    case 0x50u: return AURORA_KEY_LEFT;
    case 0x4Fu: return AURORA_KEY_RIGHT;
    case 0x28u:
    case 0x58u: return AURORA_KEY_ENTER;
    case 0x2Cu: return AURORA_KEY_SPACE;
    case 0x29u:
    case 0x2Au: return AURORA_KEY_ESC;
    case 0x2Bu: return ShiftHeld ? AURORA_KEY_SHIFT_TAB : AURORA_KEY_TAB;
    case 0x3Au: return AURORA_KEY_F1;
    case 0x3Bu: return AURORA_KEY_F2;
    case 0x3Cu: return AURORA_KEY_F3;
    case 0x3Du: return AURORA_KEY_F4;
    case 0x3Eu: return AURORA_KEY_F5;
    case 0x40u: return AURORA_KEY_F7;
    case 0x42u: return AURORA_KEY_F9;
    case 0x43u: return AURORA_KEY_F10;
    case 0x44u: return AURORA_KEY_F11;
    case 0x1Eu: return AURORA_KEY_F1;   // '1' -> Help / Tab 1
    case 0x1Fu: return AURORA_KEY_F2;   // '2' -> Easy/Advanced toggle
    case 0x20u: return AURORA_KEY_F3;   // '3' -> Sub-tab 3
    case 0x21u: return AURORA_KEY_F4;   // '4' -> Sub-tab 4
    case 0x22u: return AURORA_KEY_F5;   // '5' -> Sub-tab 5
    case 0x2Eu:
    case 0x57u: return AURORA_KEY_PLUS;
    case 0x2Du:
    case 0x56u: return AURORA_KEY_MINUS;
    case 0x0Bu: return AURORA_KEY_F1;   // 'H' -> Help
    default:    return AURORA_KEY_NONE;
  }
}

static BOOLEAN
IsUsageRepeatable (
  UINT8  Usage
  )
{
  return (Usage == 0x52u || Usage == 0x51u || Usage == 0x50u || Usage == 0x4Fu ||
          Usage == 0x2Eu || Usage == 0x2Du || Usage == 0x2Bu);
}

static VOID
PushEventKey (
  AURORA_MTP_INPUT_EVENTS  *Events,
  AURORA_BIOS_KEY          Key
  )
{
  if (Key != AURORA_KEY_NONE && Events->KeyCount < 8u) {
    Events->Keys[Events->KeyCount++] = (UINT8)Key;
  }
}

VOID
AuroraMtpDecodeKeyboardReport (
  AURORA_MTP_KB_STATE      *Kb,
  const UINT8              *WireReport,
  UINTN                    WireLen,
  BOOLEAN                  UsesReportIds,
  UINT32                   NowMs,
  AURORA_MTP_INPUT_EVENTS  *Events
  )
{
  const UINT8  *Payload;
  UINTN        PayloadLen;
  UINT8        Modifiers;
  BOOLEAN      ShiftHeld;
  const UINT8  *Keys;
  UINT32       I;
  UINT32       J;
  BOOLEAN      HeldStillPresent = FALSE;

  if (Kb == NULL || WireReport == NULL || Events == NULL || WireLen == 0u) {
    return;
  }

  if (UsesReportIds) {
    // Report ID 0x01 is the standard Apple MTP keyboard report.
    // Ignore non-keyboard reports (Fn/Consumer report IDs like 0x0C, 0xFF).
    if (WireReport[0] != 0x01u || WireLen < 9u) {
      return;
    }
    Payload    = WireReport + 1u;
    PayloadLen = WireLen - 1u;
  } else {
    if (WireLen < 8u) {
      return;
    }
    Payload    = WireReport;
    PayloadLen = WireLen;
  }

  if (PayloadLen < 8u) {
    return;
  }
  Modifiers = Payload[0];
  ShiftHeld = ((Modifiers & 0x22u) != 0u);  // Left Shift (0x02) or Right Shift (0x20)
  Keys      = Payload + 2u;

  // A menu key is a one-shot action. A legacy guest needs the actual
  // press and release reports, including an all-zero release.
  if (Events->LegacyInput) {
    for (I = 0; I < 6u; I++) {
      if (Keys[I] >= 1u && Keys[I] <= 3u) {
        return;  // HID rollover / POST failure / invalid report
      }
    }
    Events->HasKeyReport = TRUE;
    Events->Modifiers    = Modifiers;
    MTP_COPY (Kb->PrevKeys, Keys, 6u);
    return;
  }

  // Reject rollover error (all 0x01)
  if (Keys[0] == 0x01u && Keys[1] == 0x01u) {
    return;
  }

  for (I = 0; I < 6u; I++) {
    UINT8    Usage = Keys[I];
    BOOLEAN  WasDown = FALSE;

    if (Usage == 0u) {
      continue;
    }
    if (Usage == Kb->HeldKey) {
      HeldStillPresent = TRUE;
    }
    for (J = 0; J < 6u; J++) {
      if (Kb->PrevKeys[J] == Usage) {
        WasDown = TRUE;
        break;
      }
    }
    if (!WasDown) {
      AURORA_BIOS_KEY  Mapped = AuroraMtpHidUsageToKey (Usage, ShiftHeld);
      PushEventKey (Events, Mapped);
      if (IsUsageRepeatable (Usage)) {
        Kb->HeldKey       = Usage;
        Kb->HeldModifiers = Modifiers;
        Kb->HeldStartMs   = NowMs;
        Kb->LastRepeatMs  = NowMs;
        HeldStillPresent  = TRUE;
      }
    }
  }

  if (!HeldStillPresent) {
    Kb->HeldKey = 0;
  }
  MTP_COPY (Kb->PrevKeys, Keys, 6u);
}

VOID
AuroraMtpTickKeyboardRepeat (
  AURORA_MTP_KB_STATE      *Kb,
  UINT32                   NowMs,
  AURORA_MTP_INPUT_EVENTS  *Events
  )
{
  if (Kb == NULL || Events == NULL || Kb->HeldKey == 0u) {
    return;
  }
  if (NowMs - Kb->HeldStartMs >= 360u && NowMs - Kb->LastRepeatMs >= 55u) {
    BOOLEAN          ShiftHeld = ((Kb->HeldModifiers & 0x22u) != 0u);
    AURORA_BIOS_KEY  Mapped    = AuroraMtpHidUsageToKey (Kb->HeldKey, ShiftHeld);
    PushEventKey (Events, Mapped);
    Kb->LastRepeatMs = NowMs;
  }
}

// ---------------------------------------------------------------------------
// Apple MultiTouch Trackpad Decoder (MTP 0x75 & SPI 0x02 Layouts)
// ---------------------------------------------------------------------------
#define MTP_TP_REPORT_ID         0x75u
#define MTP_TP_HDR_LEN           38u
#define MTP_TP_FINGER_COUNT_OFF  22u
#define MTP_TP_BUTTONS_OFF       23u
#define MTP_TP_FINGER_STRIDE     30u
#define MTP_TP_FINGER_X_OFF      4u
#define MTP_TP_FINGER_Y_OFF      6u
#define MTP_TP_FINGER_MAJOR_OFF  18u

#define SPI_TP_REPORT_ID         0x02u
#define SPI_TP_HDR_LEN           46u
#define SPI_TP_FINGER_COUNT_OFF  30u
#define SPI_TP_BUTTONS_OFF       31u

#define TP_MOTION_DIVISOR        4
#define TP_LEGACY_MOTION_DIVISOR 5
#define TP_JUMP_GUARD_RAW        3500
#define TP_TAP_MAX_TIME_MS       220u
#define TP_TAP_MAX_DIST_RAW      260

static INT32
TpScaleMotion (
  INT32    RawDelta,
  INT32    *Remainder,
  BOOLEAN  Legacy
  )
{
  // Legacy PS/2 guests apply their own acceleration. Reduce travel by
  // one fifth before acceleration and carry sub-count motion per axis.
  INT32  Divisor = Legacy ? TP_LEGACY_MOTION_DIVISOR : TP_MOTION_DIVISOR;
  INT32  Limit   = Legacy ? 77 : 96;
  INT32  Total   = RawDelta + *Remainder;
  INT32  Scaled  = Total / Divisor;

  *Remainder = Total - Scaled * Divisor;
  if (Scaled > Limit) {
    Scaled     = Limit;
    *Remainder = 0;
  } else if (Scaled < -Limit) {
    Scaled     = -Limit;
    *Remainder = 0;
  }
  return Scaled;
}

// MTP reports may reorder contacts or lift one a frame before the other.
// Keep the pointer anchored until the whole gesture ends. A physical button
// stays left or right for its full lifetime, including a staggered release.
static VOID
TpLegacyGesture (
  AURORA_MTP_TP_STATE      *Tp,
  AURORA_MTP_INPUT_EVENTS  *Events,
  UINT32                   NowMs,
  UINT8                    Count,
  BOOLEAN                  Down,
  INT32                    X,
  INT32                    Y,
  INT32                    Span
  )
{
  if (Down != Tp->PhysicalDown) {
    Tp->Secondary = Down && (Count == 2u);
    Events->ButtonEdge = TRUE;
  }
  Events->RightDown = Tp->Secondary;
  if (Count >= 2u && !Tp->Multi) {
    Tp->Multi = TRUE;
    Tp->TwoTap = (Count == 2u) && !Tp->PhysicalDown &&
                 ((Tp->PrevFingerCount == 0u) ||
                  (Tp->TapCandidate && NowMs - Tp->TapStartMs <= 120u));
    Tp->TwoStart = NowMs;
    Tp->CenterX = X;
    Tp->CenterY = Tp->ScrollY = Y;
    Tp->Span = Span;
    Tp->TapCandidate = FALSE;
    Tp->Active = FALSE;
    Tp->RemX = Tp->RemY = 0;
  }
  if (!Tp->Multi) {
    return;
  }
  if (Down || Count > 2u || NowMs - Tp->TwoStart > TP_TAP_MAX_TIME_MS) {
    Tp->TwoTap = FALSE;
  }
  if (Count == 2u) {
    INT32 Offset = Y - Tp->ScrollY;
    INT32 Lines = Offset / 260; // about 2.6 mm per line on J516c
    if (Tp->PrevFingerCount != 2u || Offset <= -TP_JUMP_GUARD_RAW ||
        Offset >= TP_JUMP_GUARD_RAW || Down || Tp->PhysicalDown) {
      if (Tp->PrevFingerCount == 2u) {
        Tp->TwoTap = FALSE;
      }
      Tp->ScrollY = Y;
    } else if (Lines != 0) {
      Events->Wheel = Lines < -4 ? -4 : (Lines > 4 ? 4 : Lines);
      Tp->ScrollY += Lines * 260;
      Tp->TwoTap = FALSE;
    }
    if (X - Tp->CenterX > TP_TAP_MAX_DIST_RAW || X - Tp->CenterX < -TP_TAP_MAX_DIST_RAW ||
        Y - Tp->CenterY > TP_TAP_MAX_DIST_RAW || Y - Tp->CenterY < -TP_TAP_MAX_DIST_RAW ||
        Span - Tp->Span > 400 || Span - Tp->Span < -400) {
      Tp->TwoTap = FALSE;
    }
  } else if (Count == 0u) {
    Events->RightTap = Tp->TwoTap;
    Tp->TwoTap = Tp->Multi = FALSE;
  }
}

BOOLEAN
AuroraMtpDecodeTrackpadReport (
  AURORA_MTP_TP_STATE      *Tp,
  const UINT8              *WireReport,
  UINTN                    WireLen,
  UINT32                   NowMs,
  AURORA_MTP_INPUT_EVENTS  *Events
  )
{
  const UINT8  *Frame     = WireReport;
  UINTN        FrameLen   = WireLen;
  UINTN        HdrLen     = MTP_TP_HDR_LEN;
  UINTN        CountOff   = MTP_TP_FINGER_COUNT_OFF;
  UINTN        BtnOff     = MTP_TP_BUTTONS_OFF;
  UINT8        HwCount;
  UINT8        ActiveCount = 0;
  BOOLEAN      PhysDown;
  INT16        PrimaryX = 0;
  INT16        PrimaryY = 0;
  INT32        SecondX = 0;
  INT32        SecondY = 0;
  INT32        Dx       = 0;
  INT32        Dy       = 0;
  UINT32       I;

  if (Tp == NULL || WireReport == NULL || Events == NULL || WireLen < MTP_TP_HDR_LEN) {
    return FALSE;
  }

  // Detect MTP 0x75 prefixed frame vs raw 38-byte MTP frame vs SPI 0x02 frame
  if (WireLen >= 1u + MTP_TP_HDR_LEN &&
      WireReport[0] == MTP_TP_REPORT_ID &&
      ((WireLen - 1u - MTP_TP_HDR_LEN) % MTP_TP_FINGER_STRIDE) == 0u) {
    Frame    = WireReport + 1u;
    FrameLen = WireLen - 1u;
  } else if (WireLen >= SPI_TP_HDR_LEN &&
             WireReport[0] == SPI_TP_REPORT_ID &&
             ((WireLen - SPI_TP_HDR_LEN) % MTP_TP_FINGER_STRIDE) == 0u) {
    HdrLen   = SPI_TP_HDR_LEN;
    CountOff = SPI_TP_FINGER_COUNT_OFF;
    BtnOff   = SPI_TP_BUTTONS_OFF;
  } else if (((WireLen - MTP_TP_HDR_LEN) % MTP_TP_FINGER_STRIDE) != 0u) {
    return FALSE;
  }

  HwCount  = Frame[CountOff];
  PhysDown = ((Frame[BtnOff] & 1u) != 0u);
  if (HwCount > 16u || HdrLen + (UINTN)HwCount * MTP_TP_FINGER_STRIDE > FrameLen) {
    return FALSE;
  }

  // Find active contacts (TouchMajor != 0)
  for (I = 0; I < HwCount; I++) {
    const UINT8  *F = Frame + HdrLen + I * MTP_TP_FINGER_STRIDE;
    if (MtpRdLeS16 (F + MTP_TP_FINGER_MAJOR_OFF) == 0) {
      continue;
    }
    if (ActiveCount == 0u) {
      PrimaryX = MtpRdLeS16 (F + MTP_TP_FINGER_X_OFF);
      PrimaryY = MtpRdLeS16 (F + MTP_TP_FINGER_Y_OFF);
    } else if (ActiveCount == 1u) {
      SecondX = MtpRdLeS16 (F + MTP_TP_FINGER_X_OFF);
      SecondY = MtpRdLeS16 (F + MTP_TP_FINGER_Y_OFF);
    }
    ActiveCount++;
  }

  if (Events->LegacyInput) {
    INT32 Sx = PrimaryX - SecondX;
    INT32 Sy = PrimaryY - SecondY;
    TpLegacyGesture (Tp, Events, NowMs, ActiveCount, PhysDown,
                     (PrimaryX + SecondX) / 2, (PrimaryY + SecondY) / 2,
                     (Sx < 0 ? -Sx : Sx) + (Sy < 0 ? -Sy : Sy));
    if (Tp->Multi || Events->RightTap || Events->RightDown) {
      Tp->PrevFingerCount = ActiveCount;
      Tp->PhysicalDown = PhysDown;
      Events->LeftDown = PhysDown && !Tp->Secondary;
      Events->HasPointerEvent = TRUE;
      return TRUE;
    }
  }

  // Compute smooth relative cursor delta when primary finger is active
  if (ActiveCount >= 1u) {
    if (Tp->Active) {
      INT32  RawDx = (INT32)PrimaryX - (INT32)Tp->LastX;
      INT32  RawDy = (INT32)Tp->LastY - (INT32)PrimaryY;  // Invert Y: trackpad Y grows up
      if (RawDx > -TP_JUMP_GUARD_RAW && RawDx < TP_JUMP_GUARD_RAW &&
          RawDy > -TP_JUMP_GUARD_RAW && RawDy < TP_JUMP_GUARD_RAW) {
        Dx = TpScaleMotion (RawDx, &Tp->RemX, Events->LegacyInput);
        Dy = TpScaleMotion (RawDy, &Tp->RemY, Events->LegacyInput);
      } else {
        Tp->RemX = 0;
        Tp->RemY = 0;
      }
    } else {
      Tp->Active = TRUE;
      Tp->RemX   = 0;
      Tp->RemY   = 0;
    }
    Tp->LastX = PrimaryX;
    Tp->LastY = PrimaryY;
  } else {
    Tp->Active = FALSE;
    Tp->RemX   = 0;
    Tp->RemY   = 0;
  }

  // Tap-to-click detection (clean brief 1-finger tap without physical click)
  if (PhysDown) {
    Tp->TapCandidate = FALSE;
  } else if (ActiveCount == 1u) {
    if (Tp->PrevFingerCount == 0u) {
      Tp->TapCandidate = TRUE;
      Tp->TapStartMs   = NowMs;
      Tp->TapStartX    = PrimaryX;
      Tp->TapStartY    = PrimaryY;
    } else if (Tp->TapCandidate) {
      INT32  Dtx = (INT32)PrimaryX - (INT32)Tp->TapStartX;
      INT32  Dty = (INT32)PrimaryY - (INT32)Tp->TapStartY;
      if (NowMs - Tp->TapStartMs > TP_TAP_MAX_TIME_MS ||
          (INT64)Dtx * Dtx + (INT64)Dty * Dty > TP_TAP_MAX_DIST_RAW * TP_TAP_MAX_DIST_RAW) {
        Tp->TapCandidate = FALSE;
      }
    }
  } else if (ActiveCount == 0u) {
    if (Tp->TapCandidate && Tp->PrevFingerCount == 1u &&
        (NowMs - Tp->TapStartMs) <= TP_TAP_MAX_TIME_MS) {
      Events->TapPulse = TRUE;
    }
    Tp->TapCandidate = FALSE;
  } else {
    Tp->TapCandidate = FALSE;
  }

  Tp->PrevFingerCount = ActiveCount;
  Tp->PhysicalDown    = PhysDown;

  Events->HasPointerEvent = TRUE;
  Events->DeltaX         += Dx;
  Events->DeltaY         += Dy;
  Events->LeftDown        = PhysDown;
  return TRUE;
}

// ---------------------------------------------------------------------------
// Portable Apple FPWM Keyboard Backlight Cycle Formula (host tests; UEFI uses
// shared AppleSiliconPkg/Library/AuroraKblHwLib)
// ---------------------------------------------------------------------------
#ifdef AURORA_BIOS_HOST_TEST
VOID
AuroraKblComputeCycles (
  UINT32  Brightness,
  UINT32  *OnCycles,
  UINT32  *OffCycles
  )
{
  UINT64  DutyNs;
  UINT64  On;

  if (Brightness > 255u) {
    Brightness = 255u;
  }
  DutyNs = ((UINT64)AURORA_KBL_PERIOD_NS * (UINT64)Brightness) / 255ULL;
  On     = (AURORA_KBL_CLOCK_HZ * DutyNs) / 1000000000ULL;
  if (On > AURORA_KBL_TOTAL_CYCLES) {
    On = AURORA_KBL_TOTAL_CYCLES;
  }
  if (OnCycles != NULL) {
    *OnCycles = (UINT32)On;
  }
  if (OffCycles != NULL) {
    *OffCycles = (UINT32)(AURORA_KBL_TOTAL_CYCLES - On);
  }
}
#endif

// ---------------------------------------------------------------------------
// UEFI -> Windows AppleMtpHid.sys Preboot Handoff Builder & Validator
// ---------------------------------------------------------------------------
static UINT32
MtpCrc32Update (
  UINT32       Crc,
  const UINT8  *Data,
  UINTN        Len
  )
{
  UINTN   I;
  UINT32  Bit;

  for (I = 0; I < Len; I++) {
    Crc ^= (UINT32)Data[I];
    for (Bit = 0; Bit < 8u; Bit++) {
      if ((Crc & 1u) != 0u) {
        Crc = (Crc >> 1) ^ 0xEDB88320u;
      } else {
        Crc >>= 1;
      }
    }
  }
  return Crc;
}

static UINT32
MtpComputeHandoffCrc32 (
  const AURORA_MTP_PREBOOT_HANDOFF  *H
  )
{
  UINT32  Crc = 0xFFFFFFFFu;
  Crc = MtpCrc32Update (Crc, (const UINT8 *)H, 32u);
  Crc = MtpCrc32Update (Crc, H->InitStream, H->InitStreamLen);
  return ~Crc;
}

BOOLEAN
AuroraMtpBuildPrebootHandoff (
  const AURORA_MTP_CONTEXT    *Ctx,
  AURORA_MTP_PREBOOT_HANDOFF  *OutHandoff
  )
{
  UINT32  Flags = 0;

  if (Ctx == NULL || OutHandoff == NULL) {
    return FALSE;
  }
  if (Ctx->CapturedInitLen == 0u || Ctx->CapturedInitLen > AURORA_MTP_HANDOFF_MAX_INIT) {
    return FALSE;
  }

  if (Ctx->Stm.Ready) {
    Flags |= AURORA_MTP_HANDOFF_FLAG_STM_READY;
  }
  if (Ctx->Keyboard.Ready) {
    Flags |= AURORA_MTP_HANDOFF_FLAG_KB_READY;
  }
  if (Ctx->MultiTouch.Ready) {
    Flags |= AURORA_MTP_HANDOFF_FLAG_MT_READY;
  }

  MTP_ZERO (OutHandoff, sizeof (*OutHandoff));
  OutHandoff->Magic         = AURORA_MTP_HANDOFF_MAGIC;
  OutHandoff->Version       = AURORA_MTP_HANDOFF_VERSION;
  OutHandoff->Flags         = Flags;
  OutHandoff->InitStreamLen = Ctx->CapturedInitLen;
  MTP_COPY (OutHandoff->TxSeq, Ctx->TxSeq, sizeof (OutHandoff->TxSeq));
  MTP_COPY (OutHandoff->InitStream, Ctx->CapturedInit, Ctx->CapturedInitLen);
  OutHandoff->Reserved      = 0u;
  OutHandoff->Crc32         = MtpComputeHandoffCrc32 (OutHandoff);
  return TRUE;
}

BOOLEAN
AuroraMtpValidatePrebootHandoff (
  const AURORA_MTP_PREBOOT_HANDOFF  *Handoff
  )
{
  if (Handoff == NULL) {
    return FALSE;
  }
  if (Handoff->Magic != AURORA_MTP_HANDOFF_MAGIC ||
      Handoff->Version != AURORA_MTP_HANDOFF_VERSION) {
    return FALSE;
  }
  if (Handoff->InitStreamLen == 0u ||
      Handoff->InitStreamLen > AURORA_MTP_HANDOFF_MAX_INIT) {
    return FALSE;
  }
  return (Handoff->Crc32 == MtpComputeHandoffCrc32 (Handoff));
}

// ===========================================================================
// UEFI Hardware Driver Section (AArch64 Mu Runtime)
// ===========================================================================
#ifndef AURORA_BIOS_HOST_TEST

static UINT32
UefiNowMs (
  VOID
  )
{
  return (UINT32)(GetTimeInNanoSecond (GetPerformanceCounter ()) / 1000000ULL);
}

// ---------------------------------------------------------------------------
// BlockIo Byte-Level Reader Wrapper for AuroraNtfsReadFile
// ---------------------------------------------------------------------------
typedef struct {
  EFI_BLOCK_IO_PROTOCOL  *BlkIo;
  UINT32                 BlockSize;
  UINT8                  *BounceBuf;
  UINTN                  BounceCap;
} UEFI_BLKIO_READ_CTX;

static BOOLEAN
UefiBlkIoReadBytes (
  VOID    *Context,
  UINT64  ByteOffset,
  UINTN   Length,
  VOID    *OutBuffer
  )
{
  UEFI_BLKIO_READ_CTX  *C = (UEFI_BLKIO_READ_CTX *)Context;
  UINT32               Bs;
  UINTN                MaxChunkBlocks;
  UINT8                *Dst = (UINT8 *)OutBuffer;
  UINTN                Done = 0;

  if (C == NULL || C->BlkIo == NULL || C->BlockSize == 0u || Length == 0u) {
    return FALSE;
  }
  Bs = C->BlockSize;
  MaxChunkBlocks = (65536u / Bs);
  if (MaxChunkBlocks == 0u) {
    MaxChunkBlocks = 1u;
  }

  while (Done < Length) {
    UINT64      CurOff      = ByteOffset + (UINT64)Done;
    UINT64      StartLba    = CurOff / Bs;
    UINTN       InBlockOff  = (UINTN)(CurOff % Bs);
    UINTN       Rem         = Length - Done;
    UINTN       NeedBlocks  = (InBlockOff + Rem + Bs - 1u) / Bs;
    UINTN       TakeBlocks  = (NeedBlocks < MaxChunkBlocks) ? NeedBlocks : MaxChunkBlocks;
    UINTN       ReadBytes   = TakeBlocks * (UINTN)Bs;
    UINTN       AvailBytes  = ReadBytes - InBlockOff;
    UINTN       CopyBytes   = (Rem < AvailBytes) ? Rem : AvailBytes;
    EFI_STATUS  Status;

    if (StartLba + (UINT64)TakeBlocks - 1ULL > C->BlkIo->Media->LastBlock) {
      return FALSE;
    }

    if (ReadBytes > C->BounceCap) {
      if (C->BounceBuf != NULL) {
        FreePool (C->BounceBuf);
      }
      C->BounceBuf = AllocatePool (ReadBytes);
      if (C->BounceBuf == NULL) {
        C->BounceCap = 0;
        return FALSE;
      }
      C->BounceCap = ReadBytes;
    }

    Status = C->BlkIo->ReadBlocks (
                         C->BlkIo,
                         C->BlkIo->Media->MediaId,
                         StartLba,
                         ReadBytes,
                         C->BounceBuf
                         );
    if (EFI_ERROR (Status)) {
      return FALSE;
    }
    CopyMem (Dst + Done, C->BounceBuf + InBlockOff, CopyBytes);
    Done += CopyBytes;
  }
  return TRUE;
}

// Format "\EFI\Aurora\tpmtfw-<target-type>.bin" from live ADT root "target-type"
// (ASCII-lowercased, strictly alphanumeric/'-'/'_' to prevent traversal).
static BOOLEAN
AuroraFormatEspBoardMtpPath (
  OUT CHAR16       *OutPath,
  IN  UINTN        OutCap,
  IN  CONST CHAR8  *TargetType,
  IN  UINTN        TargetLen
  )
{
  static const CHAR16  Prefix[] = L"\\EFI\\Aurora\\tpmtfw-";
  static const CHAR16  Suffix[] = L".bin";
  UINTN                Pos      = 0u;
  UINTN                Idx;
  UINTN                Added    = 0u;

  if ((OutPath != NULL) && (OutCap > 0u)) {
    OutPath[0] = L'\0';
  }

  // Prefix (19) + max 24 board chars + Suffix (4) + NUL (1) = 48 CHAR16s.
  if ((OutPath == NULL) || (OutCap < 48u) || (TargetType == NULL) || (TargetLen == 0u)) {
    return FALSE;
  }

  for (Idx = 0u; Prefix[Idx] != L'\0'; Idx++) {
    OutPath[Pos++] = Prefix[Idx];
  }

  for (Idx = 0u; (Idx < TargetLen) && (TargetType[Idx] != '\0'); Idx++) {
    CHAR8  Ch = TargetType[Idx];
    if (Added >= 24u) {
      OutPath[0] = L'\0';
      return FALSE;
    }
    if ((Ch >= 'A') && (Ch <= 'Z')) {
      Ch = (CHAR8)(Ch - 'A' + 'a');
    }
    if (((Ch >= 'a') && (Ch <= 'z')) || ((Ch >= '0') && (Ch <= '9')) || (Ch == '-') || (Ch == '_')) {
      OutPath[Pos++] = (CHAR16)(UINT8)Ch;
      Added++;
    } else {
      OutPath[0] = L'\0';
      return FALSE;
    }
  }

  if (Added == 0u) {
    OutPath[0] = L'\0';
    return FALSE;
  }

  for (Idx = 0u; Suffix[Idx] != L'\0'; Idx++) {
    OutPath[Pos++] = Suffix[Idx];
  }
  OutPath[Pos] = L'\0';
  return TRUE;
}

// Try loading trackpad firmware (HIDF) from FAT ESP first, then Windows NTFS partition!
static BOOLEAN
LoadTrackpadFirmwareContainer (
  OUT UINT8   *OutBuf,
  IN  UINTN   MaxBytes,
  OUT UINTN   *OutLen,
  OUT char    *SourceOut,
  IN  UINTN   SourceCap
  )
{
  EFI_STATUS  Status;
  EFI_HANDLE  *Handles = NULL;
  UINTN       Count    = 0;
  UINTN       I;

  *OutLen = 0;
  AsciiStrCpyS (SourceOut, SourceCap, "NONE");

  // 1. Check FAT ESP volumes (\EFI\Aurora\tpmtfw-<target>.bin, then \EFI\Aurora\tpmtfw.bin).
  //    Never cross-load another board's suffixed blob on a shared ESP.
  Status = gBS->LocateHandleBuffer (
                  ByProtocol,
                  &gEfiSimpleFileSystemProtocolGuid,
                  NULL,
                  &Count,
                  &Handles
                  );
  if (!EFI_ERROR (Status) && Handles != NULL) {
    CHAR16        BoardPath[64];
    CONST CHAR16  *EspPaths[2];
    UINTN         PathCount = 0u;
    dt_node_t     *DtRoot   = dt_get ("/");

    if (DtRoot != NULL) {
      UINTN        TargetLen = 0u;
      CONST CHAR8  *Target   = (CONST CHAR8 *)dt_node_prop (DtRoot, "target-type", &TargetLen);
      if (AuroraFormatEspBoardMtpPath (BoardPath, ARRAY_SIZE (BoardPath), Target, TargetLen)) {
        EspPaths[PathCount++] = BoardPath;
      }
    }
    EspPaths[PathCount++] = L"\\EFI\\Aurora\\tpmtfw.bin";

    for (UINTN P = 0u; P < PathCount; P++) {
      for (I = 0; I < Count; I++) {
        EFI_SIMPLE_FILE_SYSTEM_PROTOCOL  *Fs   = NULL;
        EFI_FILE_PROTOCOL                *Root = NULL;
        EFI_FILE_PROTOCOL                *File = NULL;
        UINTN                            ReadSz;

        if (EFI_ERROR (gBS->HandleProtocol (Handles[I], &gEfiSimpleFileSystemProtocolGuid, (VOID **)&Fs)) || Fs == NULL) {
          continue;
        }
        if (EFI_ERROR (Fs->OpenVolume (Fs, &Root)) || Root == NULL) {
          continue;
        }
        if (!EFI_ERROR (Root->Open (Root, &File, (CHAR16 *)EspPaths[P], EFI_FILE_MODE_READ, 0)) && File != NULL) {
          ReadSz = MaxBytes;
          if (!EFI_ERROR (File->Read (File, &ReadSz, OutBuf)) &&
              ReadSz >= AURORA_MTP_FW_HDR_SIZE &&
              MtpRdLe32 (OutBuf) == AURORA_MTP_FW_MAGIC) {
            *OutLen = ReadSz;
            AsciiStrCpyS (SourceOut, SourceCap, "ESP");
            File->Close (File);
            Root->Close (Root);
            FreePool (Handles);
            return TRUE;
          }
          File->Close (File);
        }
        Root->Close (Root);
      }
    }
    FreePool (Handles);
  }

  // 2. Scan logical BlockIo partitions for NTFS \Windows\System32\drivers\tpmtfw.bin
  Handles = NULL;
  Count   = 0;
  Status = gBS->LocateHandleBuffer (
                  ByProtocol,
                  &gEfiBlockIoProtocolGuid,
                  NULL,
                  &Count,
                  &Handles
                  );
  DEBUG ((DEBUG_ERROR, "[AURORA MTP] Scanning %u BlockIo handles for NTFS tpmtfw.bin\r\n", (UINT32)Count));
  if (!EFI_ERROR (Status) && Handles != NULL) {
    UEFI_BLKIO_READ_CTX  RdCtx;
    ZeroMem (&RdCtx, sizeof (RdCtx));

    for (I = 0; I < Count; I++) {
      EFI_BLOCK_IO_PROTOCOL  *BlkIo = NULL;
      UINT64                 PartBytes;
      UINTN                  FoundLen = 0;
      UINT8                  BootSig[16];

      if (EFI_ERROR (gBS->HandleProtocol (Handles[I], &gEfiBlockIoProtocolGuid, (VOID **)&BlkIo)) ||
          BlkIo == NULL || BlkIo->Media == NULL || !BlkIo->Media->MediaPresent) {
        continue;
      }
      if (!BlkIo->Media->LogicalPartition || BlkIo->Media->BlockSize == 0u || BlkIo->Media->BlockSize > 16384u) {
        continue;
      }
      PartBytes       = (BlkIo->Media->LastBlock + 1ULL) * (UINT64)BlkIo->Media->BlockSize;
      RdCtx.BlkIo     = BlkIo;
      RdCtx.BlockSize = BlkIo->Media->BlockSize;

      ZeroMem (BootSig, sizeof (BootSig));
      if (UefiBlkIoReadBytes (&RdCtx, 0ULL, sizeof (BootSig), BootSig) &&
          BootSig[3] == 'N' && BootSig[4] == 'T' && BootSig[5] == 'F' && BootSig[6] == 'S') {
        DEBUG ((
          DEBUG_ERROR,
          "[AURORA MTP] Found NTFS partition #%u (bs=%u size=%Lu MiB)\r\n",
          (UINT32)I,
          BlkIo->Media->BlockSize,
          PartBytes / (1024ULL * 1024ULL)
          ));
      }

      if (AuroraNtfsReadFile (
            UefiBlkIoReadBytes,
            &RdCtx,
            PartBytes,
            "Windows\\System32\\drivers\\tpmtfw.bin",
            OutBuf,
            MaxBytes,
            &FoundLen
            ) &&
          FoundLen >= AURORA_MTP_FW_HDR_SIZE &&
          MtpRdLe32 (OutBuf) == AURORA_MTP_FW_MAGIC) {
        *OutLen = FoundLen;
        AsciiStrCpyS (SourceOut, SourceCap, "NTFS");
        if (RdCtx.BounceBuf != NULL) {
          FreePool (RdCtx.BounceBuf);
        }
        FreePool (Handles);
        return TRUE;
      }

      // Fallback: auto-discover any HIDF *.bin trackpad firmware inside \Windows\System32\drivers
      {
        char  MatchedName[64];
        if (AuroraNtfsFindMagicBinInDir (
              UefiBlkIoReadBytes,
              &RdCtx,
              PartBytes,
              "Windows\\System32\\drivers",
              AURORA_MTP_FW_MAGIC,
              OutBuf,
              MaxBytes,
              &FoundLen,
              MatchedName,
              sizeof (MatchedName)
              )) {
          DEBUG ((DEBUG_ERROR, "[AURORA MTP] Auto-discovered HIDF firmware in drivers\\%a (%u bytes)\r\n",
                  MatchedName, (UINT32)FoundLen));
          *OutLen = FoundLen;
          AsciiStrCpyS (SourceOut, SourceCap, "NTFS");
          if (RdCtx.BounceBuf != NULL) {
            FreePool (RdCtx.BounceBuf);
          }
          FreePool (Handles);
          return TRUE;
        }
      }
    }

    if (RdCtx.BounceBuf != NULL) {
      FreePool (RdCtx.BounceBuf);
    }
    FreePool (Handles);
  }

  return FALSE;
}

// ---------------------------------------------------------------------------
// DockChannel MMIO TX / RX Helpers
// ---------------------------------------------------------------------------
static BOOLEAN
MtpTxPacket (
  IN AURORA_MTP_CONTEXT  *Ctx,
  IN const UINT8         *Packet,
  IN UINTN               Length
  )
{
  UINT32  Wait;
  UINTN   Off = 0;

  if (Length == 0u || Length > AURORA_DC_FIFO_SIZE) {
    return FALSE;
  }

  // Wait briefly for TX FIFO space
  for (Wait = 0; Wait < 200u; Wait++) {
    UINT32  FreeBytes = MmioRead32 ((UINTN)(Ctx->DataBase + AURORA_DC_DATA_TX_FREE));
    if (FreeBytes >= (UINT32)Length) {
      break;
    }
    MicroSecondDelay (500);
  }
  if (MmioRead32 ((UINTN)(Ctx->DataBase + AURORA_DC_DATA_TX_FREE)) < (UINT32)Length) {
    return FALSE;
  }

  while (Length - Off >= 4u) {
    MmioWrite32 ((UINTN)(Ctx->DataBase + AURORA_DC_DATA_TX32), MtpRdLe32 (Packet + Off));
    Off += 4u;
  }
  while (Off < Length) {
    MmioWrite32 ((UINTN)(Ctx->DataBase + AURORA_DC_DATA_TX8), (UINT32)Packet[Off]);
    Off++;
  }
  return TRUE;
}

static VOID
HandleInitPacket (
  IN OUT AURORA_MTP_CONTEXT     *Ctx,
  IN     const AURORA_MTP_PACKET *Pkt
  )
{
  const UINT8               *P = Pkt->Payload;
  UINT8                     Iface;
  UINTN                     NameLen = 0;
  BOOLEAN                   MorePackets;
  AURORA_MTP_ENDPOINT_INFO  *Ep = NULL;
  UINTN                     Off;
  UINTN                     Rem;

  if (Pkt->PayloadLength < 22u || P[0] != AURORA_MTP_EVENT_INIT || P[1] != 1u || P[2] != 0u) {
    return;
  }
  Iface = P[3];
  if (Iface == AURORA_MTP_IFACE_COMM || Iface >= AURORA_DC_MAX_IFACE) {
    return;
  }
  while (NameLen < 16u && P[4u + NameLen] != 0u) {
    NameLen++;
  }
  MorePackets = (P[20] != 0u);

  if (MtpStrEq (P + 4u, NameLen, "stm")) {
    Ep = &Ctx->Stm;
  } else if (MtpStrEq (P + 4u, NameLen, "keyboard")) {
    Ep = &Ctx->Keyboard;
  } else if (MtpStrEq (P + 4u, NameLen, "multi-touch")) {
    Ep = &Ctx->MultiTouch;
  } else {
    return;
  }

  if (!Ep->Present) {
    Ep->Present   = TRUE;
    Ep->Interface = Iface;
  }

  // Parse TLV init blocks starting at offset 22
  Off = 22u;
  Rem = Pkt->PayloadLength - 22u;
  while (Rem >= 4u) {
    UINT16  BlkType = MtpRdLe16 (P + Off);
    UINT16  BlkLen  = MtpRdLe16 (P + Off + 2u);
    if ((UINTN)BlkLen > Rem - 4u) {
      break;
    }
    if (BlkType == 0u && BlkLen > 0u) {  // HID Descriptor
      BOOLEAN  UsesIds = FALSE;
      if (AuroraMtpHidUsesReportIds (P + Off + 4u, BlkLen, &UsesIds)) {
        Ep->UsesReportIds = UsesIds;
      }
      Ep->DescLength = BlkLen;
    } else if (BlkType == 1u) {          // GPIO request (not present on J813)
      Ep->HasGpio = TRUE;
    } else if (BlkType == 2u) {          // Terminator
      break;
    }
    Off += 4u + (UINTN)BlkLen;
    Rem -= 4u + (UINTN)BlkLen;
  }

  if (!MorePackets) {
    Ep->InitComplete = TRUE;
    DEBUG ((
      DEBUG_ERROR,
      "[AURORA MTP] INIT iface=%u name=%.*a desc=%u reportIds=%u gpio=%u\r\n",
      Iface,
      (INT32)NameLen,
      (const char *)(P + 4u),
      Ep->DescLength,
      Ep->UsesReportIds ? 1u : 0u,
      Ep->HasGpio ? 1u : 0u
      ));
  }
}

static VOID
HandleDecodedPacket (
  IN OUT AURORA_MTP_CONTEXT        *Ctx,
  IN     const AURORA_MTP_PACKET   *Pkt,
  IN     UINT32                    NowMs,
  IN OUT AURORA_MTP_INPUT_EVENTS   *Events  OPTIONAL
  )
{
  Ctx->PacketsRx++;

  // Command ACK channel (0x11)
  if (Pkt->Channel == AURORA_DC_CHANNEL_CMD) {
    if (Ctx->AckWaiting &&
        Pkt->Interface == Ctx->AckExpectedIface &&
        Pkt->Sequence == Ctx->AckExpectedSeq &&
        Pkt->PayloadLength >= 1u &&
        Pkt->Payload[0] == Ctx->AckExpectedCmd) {
      UINT32  CopyLen = (Pkt->PayloadLength > sizeof (Ctx->AckRespData))
                          ? (UINT32)sizeof (Ctx->AckRespData)
                          : (UINT32)Pkt->PayloadLength;
      Ctx->AckReceived   = TRUE;
      Ctx->AckReturnCode = Pkt->ReturnCode;
      Ctx->AckRespLen    = Pkt->PayloadLength;
      if (CopyLen > 0u) {
        MTP_COPY (Ctx->AckRespData, Pkt->Payload, CopyLen);
      }
    }
    return;
  }

  // Control event on COMM interface (0x12, iface 0)
  if (Pkt->Interface == AURORA_MTP_IFACE_COMM) {
    if (Pkt->PayloadLength >= 1u) {
      if (Pkt->Payload[0] == AURORA_MTP_EVENT_INIT) {
        // Capture verbatim raw DockChannel INIT packet for Windows AppleMtpHid handoff
        if (Ctx->Stream.Length > 0u &&
            Ctx->Stream.Length <= sizeof (Ctx->CapturedInit) - Ctx->CapturedInitLen) {
          MTP_COPY (
            Ctx->CapturedInit + Ctx->CapturedInitLen,
            Ctx->Stream.Buffer,
            Ctx->Stream.Length
            );
          Ctx->CapturedInitLen += Ctx->Stream.Length;
        }
        HandleInitPacket (Ctx, Pkt);
      } else if (Pkt->Payload[0] == AURORA_MTP_EVENT_READY && Pkt->PayloadLength >= 4u) {
        UINT8  ReadyIface = Pkt->Payload[1];
        DEBUG ((DEBUG_ERROR, "[AURORA MTP] EVENT_READY iface=%u\r\n", ReadyIface));
        if (Ctx->Stm.Present && Ctx->Stm.Interface == ReadyIface) {
          Ctx->Stm.Ready = TRUE;
        }
        if (Ctx->Keyboard.Present && Ctx->Keyboard.Interface == ReadyIface) {
          Ctx->Keyboard.Ready = TRUE;
        }
        if (Ctx->MultiTouch.Present && Ctx->MultiTouch.Interface == ReadyIface) {
          Ctx->MultiTouch.Ready = TRUE;
        }
      }
    }
    return;
  }

  // Live HID Input Reports (0x12, iface != 0)
  if (Pkt->ReportType == 0u && Pkt->RequestType == 0u && Pkt->PayloadLength > 0u) {
    if (Ctx->Keyboard.Present && Pkt->Interface == Ctx->Keyboard.Interface) {
      Ctx->KbReports++;
      if (Events != NULL) {
        AuroraMtpDecodeKeyboardReport (
          &Ctx->KbState,
          Pkt->Payload,
          Pkt->PayloadLength,
          Ctx->Keyboard.UsesReportIds,
          NowMs,
          Events
          );
      }
    } else if (Ctx->MultiTouch.Present && Pkt->Interface == Ctx->MultiTouch.Interface) {
      BOOLEAN  Decoded = FALSE;
      INT32    PrevDx  = (Events != NULL) ? Events->DeltaX : 0;
      INT32    PrevDy  = (Events != NULL) ? Events->DeltaY : 0;

      Ctx->TpReports++;
      if (Events != NULL) {
        Decoded = AuroraMtpDecodeTrackpadReport (
                    &Ctx->TpState,
                    Pkt->Payload,
                    Pkt->PayloadLength,
                    NowMs,
                    Events
                    );
      }
      // Log initial status reports + first 10 non-heartbeat touch/button frames
      if (Ctx->TpReports <= 2u ||
          (Pkt->Payload[0] != 0x60u && Pkt->Payload[0] != 0x52u && Ctx->TpTouchLogs < 10u)) {
        UINTN  OffShift = (Pkt->PayloadLength >= 39u && ((Pkt->PayloadLength - 39u) % 30u) == 0u) ? 1u : 0u;
        if (Pkt->Payload[0] != 0x60u && Pkt->Payload[0] != 0x52u) {
          Ctx->TpTouchLogs++;
        }
        DEBUG ((
          DEBUG_ERROR,
          "[AURORA MTP] TP rpt #%u len=%u hdr=%02x %02x %02x %02x cnt=%u btn=%u dec=%u d=(%d,%d)\r\n",
          Ctx->TpReports,
          Pkt->PayloadLength,
          Pkt->Payload[0],
          (Pkt->PayloadLength > 1u) ? Pkt->Payload[1] : 0u,
          (Pkt->PayloadLength > 2u) ? Pkt->Payload[2] : 0u,
          (Pkt->PayloadLength > 3u) ? Pkt->Payload[3] : 0u,
          (Pkt->PayloadLength > 22u + OffShift) ? Pkt->Payload[22u + OffShift] : 0u,
          (Pkt->PayloadLength > 23u + OffShift) ? Pkt->Payload[23u + OffShift] : 0u,
          Decoded ? 1u : 0u,
          (Events != NULL) ? (Events->DeltaX - PrevDx) : 0,
          (Events != NULL) ? (Events->DeltaY - PrevDy) : 0
          ));
      }
    }
  }
}

static VOID
MtpDrainRx (
  IN OUT AURORA_MTP_CONTEXT        *Ctx,
  IN     UINT32                    NowMs,
  IN OUT AURORA_MTP_INPUT_EVENTS   *Events  OPTIONAL
  )
{
  UINT32  Avail;
  UINT32  Budget;
  UINT32  Pass;

  // Drain up to 8 FIFO bursts per poll so rapid 125Hz touch bursts never queue up
  for (Pass = 0; Pass < 8u; Pass++) {
    Avail = MmioRead32 ((UINTN)(Ctx->DataBase + AURORA_DC_DATA_RX_COUNT));
    if (Avail == 0u) {
      break;
    }
    Budget = (Avail < AURORA_DC_FIFO_SIZE) ? Avail : AURORA_DC_FIFO_SIZE;

    while (Budget >= 4u) {
      UINT32             Val = MmioRead32 ((UINTN)(Ctx->DataBase + AURORA_DC_DATA_RX32));
      UINT32             B;
      AURORA_MTP_PACKET  Pkt;
      BOOLEAN            Ready = FALSE;

      for (B = 0; B < 4u; B++) {
        UINT8  Byte = (UINT8)((Val >> (B * 8u)) & 0xFFu);
        if (!AuroraMtpStreamPushByte (&Ctx->Stream, Byte, &Pkt, &Ready)) {
          Ctx->FramingErrors++;
        } else if (Ready) {
          HandleDecodedPacket (Ctx, &Pkt, NowMs, Events);
          AuroraMtpStreamConsume (&Ctx->Stream);
        }
      }
      // Finish the whole FIFO word before yielding. Do not merge a
      // quick press and release into a single empty keyboard report.
      if (Events != NULL && (Events->HasKeyReport ||
          (Events->LegacyInput && (Events->ButtonEdge || Events->TapPulse ||
                                   Events->RightTap || Events->Wheel != 0)))) {
        return;
      }
      Budget -= 4u;
    }
    while (Budget > 0u) {
      UINT32             Val  = MmioRead32 ((UINTN)(Ctx->DataBase + AURORA_DC_DATA_RX8));
      UINT8              Byte = (UINT8)((Val >> 8) & 0xFFu);
      AURORA_MTP_PACKET  Pkt;
      BOOLEAN            Ready = FALSE;

      if (!AuroraMtpStreamPushByte (&Ctx->Stream, Byte, &Pkt, &Ready)) {
        Ctx->FramingErrors++;
      } else if (Ready) {
        HandleDecodedPacket (Ctx, &Pkt, NowMs, Events);
        AuroraMtpStreamConsume (&Ctx->Stream);
      }
      if (Events != NULL && (Events->HasKeyReport ||
          (Events->LegacyInput && (Events->ButtonEdge || Events->TapPulse ||
                                   Events->RightTap || Events->Wheel != 0)))) {
        return;
      }
      Budget--;
    }
  }
}

static BOOLEAN
MtpSendCommCmdAndWaitAck (
  IN OUT AURORA_MTP_CONTEXT  *Ctx,
  IN     const UINT8         *CmdPayload,
  IN     UINTN               CmdLen,
  IN     UINT32              TimeoutMs
  )
{
  UINT8   PktBuf[128];
  UINTN   PktLen = 0;
  UINT8   Seq    = Ctx->TxSeq[AURORA_MTP_IFACE_COMM]++;
  UINT32  StartMs;

  if (!AuroraMtpBuildCommandPacket (
         Seq,
         AURORA_MTP_IFACE_COMM,
         2u,  // Feature report
         0u,  // Set report
         CmdPayload,
         CmdLen,
         PktBuf,
         sizeof (PktBuf),
         &PktLen
         )) {
    return FALSE;
  }

  Ctx->AckWaiting       = TRUE;
  Ctx->AckExpectedIface = AURORA_MTP_IFACE_COMM;
  Ctx->AckExpectedSeq   = Seq;
  Ctx->AckExpectedCmd   = CmdPayload[0];
  Ctx->AckReceived      = FALSE;
  Ctx->AckReturnCode    = 0xFFFFFFFFu;
  Ctx->AckRespLen       = 0;

  if (!MtpTxPacket (Ctx, PktBuf, PktLen)) {
    Ctx->AckWaiting = FALSE;
    return FALSE;
  }

  StartMs = UefiNowMs ();
  while ((UefiNowMs () - StartMs) < TimeoutMs) {
    MtpDrainRx (Ctx, UefiNowMs (), NULL);
    if (Ctx->AckReceived) {
      Ctx->AckWaiting = FALSE;
      return (Ctx->AckReturnCode == 0u);
    }
    MicroSecondDelay (1000);
  }
  Ctx->AckWaiting = FALSE;
  return FALSE;
}

static BOOLEAN
MtpSendEnableInterface (
  IN OUT AURORA_MTP_CONTEXT  *Ctx,
  IN     UINT8               TargetIface
  )
{
  UINT8  Cmd[2];
  Cmd[0] = AURORA_MTP_CMD_ENABLE;
  Cmd[1] = TargetIface;
  return MtpSendCommCmdAndWaitAck (Ctx, Cmd, sizeof (Cmd), 800u);
}

static BOOLEAN
MtpSendFirmwareCmd (
  IN OUT AURORA_MTP_CONTEXT  *Ctx,
  IN     UINT8               TargetIface,
  IN     UINT64              Dva,
  IN     UINT32              Size
  )
{
  UINT8  Cmd[16];
  Cmd[0] = AURORA_MTP_CMD_SEND_FW;
  Cmd[1] = 2u;
  Cmd[2] = 0u;
  Cmd[3] = TargetIface;
  MtpWrLe64 (Cmd + 4u, Dva);
  MtpWrLe32 (Cmd + 12u, Size);
  return MtpSendCommCmdAndWaitAck (Ctx, Cmd, sizeof (Cmd), 1200u);
}

static BOOLEAN
MtpSendResetInterface (
  IN OUT AURORA_MTP_CONTEXT  *Ctx,
  IN     UINT8               TargetIface,
  IN     UINT8               State,
  IN     UINT8               Method,
  IN     UINT8               Phase
  )
{
  UINT8  Cmd[9];
  Cmd[0] = AURORA_MTP_CMD_RESET;
  Cmd[1] = Method;
  Cmd[2] = TargetIface;
  Cmd[3] = State;
  if (Method == AURORA_MTP_POWER_DIRECT) {
    return MtpSendCommCmdAndWaitAck (Ctx, Cmd, 4u, 800u);
  }
  Cmd[4] = Phase;
  MtpWrLe32 (Cmd + 5u, 0u);
  return MtpSendCommCmdAndWaitAck (Ctx, Cmd, 9u, 800u);
}

#if defined(AURORA_CSM_MTP_PM2_RESET) && !defined(AURORA_BIOS_HOST_TEST)
// Paired with aura-j516c-trackpad.patch. The prepared J516c BSP is
// the only caller permitted to request a single off/on cycle at EL2.
#define G7_CSM_CTL_CAP_MTP_AFE  (1ULL << 5)
#define G7_CSM_CTL_OP_MTP_AFE   6ULL

static BOOLEAN
G7HasTrackpadReset (VOID)
{
  ARM_HVC_ARGS Args = { 0 };
  Args.Arg0 = AURORA_CSM_CTL_MAGIC;
  Args.Arg1 = AURORA_CSM_CTL_OP_QUERY;
  ArmCallHvc (&Args);
  return Args.Arg0 == AURORA_CSM_CTL_ACK && (Args.Arg1 & G7_CSM_CTL_CAP_MTP_AFE) != 0;
}

static BOOLEAN
G7TrackpadReset (BOOLEAN Release)
{
  ARM_HVC_ARGS Args = { 0 };
  Args.Arg0 = AURORA_CSM_CTL_MAGIC;
  Args.Arg1 = G7_CSM_CTL_OP_MTP_AFE;
  Args.Arg2 = Release ? 1 : 0;
  ArmCallHvc (&Args);
  BOOLEAN Ok = Args.Arg0 == AURORA_CSM_CTL_ACK && Args.Arg1 == 0;
  DEBUG ((DEBUG_ERROR, "[G7] trackpad AFE release=%u ok=%u\r\n", Release, Ok));
  return Ok;
}
#endif

static BOOLEAN
MtpQuerySensorDimensions (
  IN OUT AURORA_MTP_CONTEXT  *Ctx,
  IN     UINT8               TargetIface
  )
{
  UINT8   PktBuf[64];
  UINTN   PktLen   = 0;
  UINT8   ReportId = 0xD9u;
  UINT8   Seq      = Ctx->TxSeq[TargetIface]++;
  UINT32  StartMs;

  if (!AuroraMtpBuildCommandPacket (
         Seq,
         TargetIface,
         2u,  // Feature report
         1u,  // Get report
         &ReportId,
         1u,
         PktBuf,
         sizeof (PktBuf),
         &PktLen
         )) {
    return FALSE;
  }

  Ctx->AckWaiting       = TRUE;
  Ctx->AckExpectedIface = TargetIface;
  Ctx->AckExpectedSeq   = Seq;
  Ctx->AckExpectedCmd   = ReportId;
  Ctx->AckReceived      = FALSE;
  Ctx->AckReturnCode    = 0xFFFFFFFFu;
  Ctx->AckRespLen       = 0;

  if (!MtpTxPacket (Ctx, PktBuf, PktLen)) {
    Ctx->AckWaiting = FALSE;
    return FALSE;
  }

  StartMs = UefiNowMs ();
  while ((UefiNowMs () - StartMs) < 350u) {
    MtpDrainRx (Ctx, UefiNowMs (), NULL);
    if (Ctx->AckReceived) {
      Ctx->AckWaiting = FALSE;
      return (Ctx->AckReturnCode == 0u);
    }
    MicroSecondDelay (1000);
  }
  Ctx->AckWaiting = FALSE;
  return FALSE;
}

static VOID
MtpSettle (
  IN OUT AURORA_MTP_CONTEXT  *Ctx
  )
{
  UINT32  Start = UefiNowMs ();

  while ((UefiNowMs () - Start) < AURORA_MTP_POWER_SETTLE_MS) {
    MtpDrainRx (Ctx, UefiNowMs (), NULL);
    MicroSecondDelay (2000);
  }
}

static VOID
MtpConsoleControlSuspend (
  VOID
  )
{
  APPLE_MTP_CONSOLE_CONTROL_PROTOCOL  *Ctrl = NULL;

  if (!EFI_ERROR (gBS->LocateProtocol (&gAppleMtpConsoleControlProtocolGuid, NULL, (VOID **)&Ctrl)) &&
      Ctrl != NULL && Ctrl->Suspend != NULL) {
    (VOID)Ctrl->Suspend (Ctrl);
  }
}

static VOID
MtpConsoleControlResume (
  VOID
  )
{
  APPLE_MTP_CONSOLE_CONTROL_PROTOCOL  *Ctrl = NULL;

  if (!EFI_ERROR (gBS->LocateProtocol (&gAppleMtpConsoleControlProtocolGuid, NULL, (VOID **)&Ctrl)) &&
      Ctrl != NULL && Ctrl->Resume != NULL) {
    (VOID)Ctrl->Resume (Ctrl);
  }
}

static BOOLEAN
MtpTryAdoptPrebootHandoff (
  IN OUT AURORA_MTP_CONTEXT  *Ctx
  )
{
  AURORA_MTP_PREBOOT_HANDOFF  *Src;
  AURORA_MTP_PREBOOT_HANDOFF  *Copy;
  UINT32                      Idx;
  BOOLEAN                     Adopted = FALSE;

  if (Ctx == NULL || Ctx->StagingVa == 0ULL ||
      Ctx->StagingSize < AURORA_MTP_HANDOFF_OFFSET + sizeof (AURORA_MTP_PREBOOT_HANDOFF)) {
    return FALSE;
  }

  Src  = (AURORA_MTP_PREBOOT_HANDOFF *)(UINTN)(Ctx->StagingVa + AURORA_MTP_HANDOFF_OFFSET);
  Copy = AllocatePool (sizeof (*Copy));
  if (Copy == NULL) {
    return FALSE;
  }

  InvalidateDataCacheRange ((VOID *)Src, sizeof (*Src));
  CopyMem (Copy, Src, sizeof (*Copy));
  if (AuroraMtpValidatePrebootHandoff (Copy)) {
    MTP_COPY (Ctx->TxSeq, Copy->TxSeq, sizeof (Ctx->TxSeq));
    AuroraMtpStreamConsume (&Ctx->Stream);
    for (Idx = 0u; Idx < Copy->InitStreamLen; Idx++) {
      AURORA_MTP_PACKET  Pkt;
      BOOLEAN            Ready = FALSE;
      if (AuroraMtpStreamPushByte (&Ctx->Stream, Copy->InitStream[Idx], &Pkt, &Ready) && Ready) {
        HandleDecodedPacket (Ctx, &Pkt, 0u, NULL);
        AuroraMtpStreamConsume (&Ctx->Stream);
      }
    }
    AuroraMtpStreamConsume (&Ctx->Stream);

    if (Ctx->Stm.Present && (Copy->Flags & AURORA_MTP_HANDOFF_FLAG_STM_READY) != 0u) {
      Ctx->Stm.Enabled = TRUE;
      Ctx->Stm.Ready   = TRUE;
    }
    if (Ctx->Keyboard.Present && (Copy->Flags & AURORA_MTP_HANDOFF_FLAG_KB_READY) != 0u) {
      Ctx->Keyboard.Enabled = TRUE;
      Ctx->Keyboard.Ready   = TRUE;
    }
    if (Ctx->MultiTouch.Present && (Copy->Flags & AURORA_MTP_HANDOFF_FLAG_MT_READY) != 0u) {
      Ctx->MultiTouch.Enabled = TRUE;
      Ctx->MultiTouch.Ready   = TRUE;
    }

    Adopted = (Ctx->Stm.Present || Ctx->Keyboard.Present || Ctx->MultiTouch.Present);
    if (Adopted) {
      DEBUG ((
        DEBUG_ERROR,
        "[AURORA MTP] Adopted preboot 'MTPH' handoff (flags=0x%x initBytes=%u stm=%u kb=%u mt=%u)\r\n",
        Copy->Flags,
        Copy->InitStreamLen,
        Ctx->Stm.Ready ? 1u : 0u,
        Ctx->Keyboard.Ready ? 1u : 0u,
        Ctx->MultiTouch.Ready ? 1u : 0u
        ));
    }
  }

  FreePool (Copy);
  return Adopted;
}

static UINT64
MtpResolveStagingVa (
  IN UINT64  StagingPa,
  IN UINT32  StagingSize
  )
{
#ifdef AURORA_BIOS_HOST_TEST
  (VOID)StagingSize;
  return StagingPa;
#else
  EFI_GCD_MEMORY_SPACE_DESCRIPTOR  Desc;
  UINT64                           Window;
  EFI_STATUS                       Status;

  if ((StagingPa == 0ULL) || (StagingSize == 0u) || (gDS == NULL)) {
    return 0ULL;
  }
  Status = gDS->GetMemorySpaceDescriptor (StagingPa, &Desc);
  if (!EFI_ERROR (Status) && Desc.GcdMemoryType != EfiGcdMemoryTypeNonExistent) {
    return StagingPa;
  }
  Window = PcdGet64 (PcdAppleMtpStagingDva);
  if ((Window == 0ULL) || (Window > MAX_UINT64 - StagingSize)) {
    return 0ULL;
  }
  Status = gDS->GetMemorySpaceDescriptor (Window, &Desc);
  if (EFI_ERROR (Status)) {
    return 0ULL;
  }
  if (Desc.GcdMemoryType == EfiGcdMemoryTypeNonExistent) {
    Status = gDS->AddMemorySpace (
                    EfiGcdMemoryTypeMemoryMappedIo,
                    Window,
                    StagingSize,
                    EFI_MEMORY_UC | EFI_MEMORY_WC | EFI_MEMORY_WT | EFI_MEMORY_WB | EFI_MEMORY_XP
                    );
    if (EFI_ERROR (Status)) {
      DEBUG ((DEBUG_ERROR, "[AURORA MTP] cannot add staging window 0x%Lx: %r\r\n", Window, Status));
      return 0ULL;
    }
  } else if ((Desc.GcdMemoryType != EfiGcdMemoryTypeMemoryMappedIo) ||
             (Desc.BaseAddress + Desc.Length < Window + StagingSize))
  {
    DEBUG ((DEBUG_ERROR, "[AURORA MTP] staging window 0x%Lx GCD type %d; refusing\r\n", Window, Desc.GcdMemoryType));
    return 0ULL;
  }
  Status = gDS->SetMemorySpaceAttributes (Window, StagingSize, EFI_MEMORY_WB | EFI_MEMORY_XP);
  if (EFI_ERROR (Status)) {
    DEBUG ((DEBUG_ERROR, "[AURORA MTP] cannot map staging window 0x%Lx: %r\r\n", Window, Status));
    return 0ULL;
  }
  DEBUG ((DEBUG_ERROR, "[AURORA MTP] staging PA 0x%Lx outside guest RAM; using window 0x%Lx\r\n", StagingPa, Window));
  return Window;
#endif
}

BOOLEAN
AuroraMtpHwInit (
  OUT AURORA_MTP_CONTEXT  *Ctx
  )
{
  dt_node_t    *Chosen;
  dt_node_t    *DockNode;
  CONST UINT8  *DisabledProp;
  UINTN        PropLen = 0;
  UINT64       RegBase = 0;
  UINT64       RegSize = 0;
  UINT32       StartMs;
  UINT32       LastPacketMs;
  UINT32       LastCount;

  ZeroMem (Ctx, sizeof (*Ctx));
  AsciiStrCpyS (Ctx->FwSource, sizeof (Ctx->FwSource), "NONE");

  // Respect Aura's explicit disable flag if set
  Chosen = dt_get ("/chosen");
  if (Chosen != NULL) {
    DisabledProp = dt_node_prop (Chosen, AURA_MTP_DISABLED_PROPERTY, &PropLen);
    if (DisabledProp != NULL && PropLen == sizeof (UINT32) && MtpRdLe32 (DisabledProp) == 1u) {
      DEBUG ((DEBUG_ERROR, "[AURORA MTP] Disabled by /chosen/%a\r\n", AURA_MTP_DISABLED_PROPERTY));
      return FALSE;
    }
  }

  // Locate /arm-io/dockchannel-mtp MMIO registers from live ADT
  DockNode = dt_get ("/arm-io/dockchannel-mtp");
  if (DockNode == NULL) {
    DEBUG ((DEBUG_ERROR, "[AURORA MTP] /arm-io/dockchannel-mtp absent in ADT\r\n"));
    return FALSE;
  }

  if (dt_node_reg (DockNode, 1, &RegBase, &RegSize) == 0 && RegSize >= 0x1000u) {
    Ctx->IrqBase = RegBase;
  }
  if (dt_node_reg (DockNode, 2, &RegBase, &RegSize) == 0 && RegSize >= 0x1000u) {
    Ctx->CfgBase = RegBase;
  }
  if (dt_node_reg (DockNode, 3, &RegBase, &RegSize) == 0 && RegSize >= 0x1000u) {
    Ctx->DataBase = RegBase;
  } else if (Ctx->CfgBase != 0ULL) {
    Ctx->DataBase = Ctx->CfgBase + 0x4000ULL;
  }

  if (Ctx->IrqBase == 0ULL || Ctx->CfgBase == 0ULL || Ctx->DataBase == 0ULL) {
    DEBUG ((DEBUG_ERROR, "[AURORA MTP] Incomplete dockchannel MMIO regs\r\n"));
    return FALSE;
  }

  Ctx->StagingSize = PcdGet32 (PcdAppleMtpStagingSize);
  Ctx->StagingDva  = PcdGet64 (PcdAppleMtpStagingDva);
  Ctx->StagingVa   = MtpResolveStagingVa (PcdGet64 (PcdAppleMtpStagingBase), Ctx->StagingSize);

  // Suspend AppleMtpHidDxe (if active) before taking exclusive DockChannel ownership
  MtpConsoleControlSuspend ();

  // Mask channel-1 IRQ while UEFI polls DockChannel directly
  {
    UINT32  Mask = MmioRead32 ((UINTN)(Ctx->IrqBase + AURORA_DC_IRQ_MASK));
    MmioWrite32 ((UINTN)(Ctx->IrqBase + AURORA_DC_IRQ_MASK), Mask & ~0x0Cu);
    MmioWrite32 ((UINTN)(Ctx->IrqBase + AURORA_DC_IRQ_FLAG), 0x0Cu);
    MmioWrite32 ((UINTN)(Ctx->CfgBase + AURORA_DC_CFG_RX_THRESH), 1u);
  }

  DEBUG ((
    DEBUG_ERROR,
    "[AURORA MTP] Probing DockChannel irq=0x%Lx cfg=0x%Lx data=0x%Lx rx=%u\r\n",
    Ctx->IrqBase,
    Ctx->CfgBase,
    Ctx->DataBase,
    MmioRead32 ((UINTN)(Ctx->DataBase + AURORA_DC_DATA_RX_COUNT))
    ));

  // Step 1: Adopt existing 'MTPH' handoff (published by AppleMtpHidDxe) or drain
  // initial 0xF0 INIT packets emitted by prebooted MTP RTKit.
  if (!MtpTryAdoptPrebootHandoff (Ctx)) {
    StartMs      = UefiNowMs ();
    LastPacketMs = StartMs;
    LastCount    = 0;
    while ((UefiNowMs () - StartMs) < 900u) {
      MtpDrainRx (Ctx, UefiNowMs (), NULL);
      if (Ctx->PacketsRx != LastCount) {
        LastCount    = Ctx->PacketsRx;
        LastPacketMs = UefiNowMs ();
      }
      if (Ctx->Stm.InitComplete && Ctx->Keyboard.InitComplete && Ctx->MultiTouch.InitComplete) {
        break;
      }
      if ((Ctx->Stm.InitComplete || Ctx->Keyboard.InitComplete) &&
          (UefiNowMs () - LastPacketMs) >= 250u) {
        break;
      }
      MicroSecondDelay (2000);
    }
  }

  if (!Ctx->Stm.Present && !Ctx->Keyboard.Present && !Ctx->MultiTouch.Present) {
    DEBUG ((DEBUG_ERROR, "[AURORA MTP] No INIT interfaces seen (rxPkts=%u errs=%u)\r\n",
            Ctx->PacketsRx, Ctx->FramingErrors));
    return FALSE;
  }

  Ctx->Available = TRUE;

  // Step 2: Enable STM first (required ordering barrier on Apple MTP firmware)
  if (Ctx->Stm.Present && !Ctx->Stm.Ready) {
    if (MtpSendEnableInterface (Ctx, Ctx->Stm.Interface)) {
      Ctx->Stm.Enabled = TRUE;
      StartMs = UefiNowMs ();
      while (!Ctx->Stm.Ready && (UefiNowMs () - StartMs) < 800u) {
        MtpDrainRx (Ctx, UefiNowMs (), NULL);
        MicroSecondDelay (2000);
      }
      DEBUG ((DEBUG_ERROR, "[AURORA MTP] STM iface=%u enabled ready=%u\r\n",
              Ctx->Stm.Interface, Ctx->Stm.Ready ? 1u : 0u));
    } else {
      DEBUG ((DEBUG_ERROR, "[AURORA MTP] STM iface=%u enable failed\r\n", Ctx->Stm.Interface));
    }
  }

  // Step 3: Enable built-in Keyboard (requires ZERO firmware!)
  if (Ctx->Keyboard.Present && !Ctx->Keyboard.Ready) {
    if (MtpSendEnableInterface (Ctx, Ctx->Keyboard.Interface)) {
      Ctx->Keyboard.Enabled = TRUE;
      Ctx->Keyboard.Ready   = TRUE;
      DEBUG ((DEBUG_ERROR, "[AURORA MTP] KEYBOARD iface=%u LIVE!\r\n", Ctx->Keyboard.Interface));
    } else {
      DEBUG ((DEBUG_ERROR, "[AURORA MTP] KEYBOARD iface=%u enable failed\r\n", Ctx->Keyboard.Interface));
    }
  }

  // Step 4: Load tpmtfw.bin (ESP or Windows NTFS) & bootstrap MultiTouch Trackpad!
  if (Ctx->MultiTouch.Present && Ctx->MultiTouch.Ready && !Ctx->FwLoaded) {
    Ctx->FwLoaded = TRUE;
    AsciiStrCpyS (Ctx->FwSource, sizeof (Ctx->FwSource), "MTPH");
  }
  if (Ctx->MultiTouch.Present && !Ctx->MultiTouch.Ready && Ctx->StagingVa != 0ULL && Ctx->StagingSize >= 0x10000u) {
    UINT8  *FwContainer = AllocatePool (AURORA_MTP_FW_MAX_CONTAINER);
    UINTN  FwLen        = 0;

    if (FwContainer != NULL &&
        LoadTrackpadFirmwareContainer (
          FwContainer,
          AURORA_MTP_FW_MAX_CONTAINER,
          &FwLen,
          Ctx->FwSource,
          sizeof (Ctx->FwSource)
          )) {
      UINTN  PayloadLen = 0;
      UINTN  SafeCap    = (Ctx->StagingSize < AURORA_MTP_HANDOFF_OFFSET)
                          ? (UINTN)Ctx->StagingSize
                          : (UINTN)AURORA_MTP_HANDOFF_OFFSET;

      if (AuroraMtpPrepareFirmware (
            FwContainer,
            FwLen,
            Ctx->MultiTouch.Interface,
            (UINT8 *)(UINTN)Ctx->StagingVa,
            SafeCap,
            &PayloadLen
            )) {
        WriteBackInvalidateDataCacheRange ((VOID *)(UINTN)Ctx->StagingVa, PayloadLen);
        MemoryFence ();
        Ctx->FwLoaded      = TRUE;
        Ctx->FwPayloadSize = (UINT32)PayloadLen;

        DEBUG ((
          DEBUG_ERROR,
          "[AURORA MTP] Trackpad FW loaded (%u bytes from %a) -> staging 0x%Lx (DVA 0x%Lx)\r\n",
          Ctx->FwPayloadSize,
          Ctx->FwSource,
          Ctx->StagingVa,
          Ctx->StagingDva
          ));

        // Exact M5 transactional MultiTouch bootstrap:
        // ENABLE -> SEND_FIRMWARE -> RESET(0,WILL) -> RESET(0,HAS) -> RESET(2,WILL) -> 50ms -> RESET(2,HAS) -> READY
        // On J516c under AuroraCsm, PM2 needs the shared active-low AFE reset between
        // WILL and HAS for both transitions. Preserve firmware-managed PM2 on AuroraBios
        // setup and on monitors without the dedicated capability.
        {
          UINT8    Method = Ctx->MultiTouch.HasGpio ? AURORA_MTP_POWER_DIRECT : AURORA_MTP_POWER_TRANSACT;
#if defined(AURORA_CSM_MTP_PM2_RESET) && !defined(AURORA_BIOS_HOST_TEST)
          BOOLEAN  Reset    = Method == AURORA_MTP_POWER_TRANSACT &&
                              Ctx->MultiTouch.Interface == 1u && G7HasTrackpadReset ();
          BOOLEAN  Held     = FALSE;
          BOOLEAN  AfeReset = !Reset && (Method == AURORA_MTP_POWER_TRANSACT) && AuraMtpAfeResetOffered ();
#else
          BOOLEAN  AfeReset = (Method == AURORA_MTP_POWER_TRANSACT) && AuraMtpAfeResetOffered ();
#endif
          BOOLEAN  Ok;

          Ok = MtpSendEnableInterface (Ctx, Ctx->MultiTouch.Interface);
          // Hold the AFE in reset from before the upload until the power-on is announced.
          if (Ok && AfeReset) {
            Ok = AuraMtpSetAfeReset (TRUE);
            MtpSettle (Ctx);
          }
          if (Ok) {
            Ok = MtpSendFirmwareCmd (Ctx, Ctx->MultiTouch.Interface, Ctx->StagingDva, Ctx->FwPayloadSize);
          }
          if (Ok) {
            Ok = MtpSendResetInterface (Ctx, Ctx->MultiTouch.Interface, 0u, Method, AURORA_MTP_PHASE_WILL);
            if (AfeReset) {
              MtpSettle (Ctx);
            }
          }
#if defined(AURORA_CSM_MTP_PM2_RESET) && !defined(AURORA_BIOS_HOST_TEST)
          if (Ok && Reset) {
            Held = Ok = G7TrackpadReset (FALSE);
            if (Ok) {
              MicroSecondDelay (AURORA_MTP_POWER_SETTLE_MS * 1000u);
            }
          }
#endif
          if (Ok && Method == AURORA_MTP_POWER_TRANSACT) {
            Ok = MtpSendResetInterface (Ctx, Ctx->MultiTouch.Interface, 0u, Method, AURORA_MTP_PHASE_HAS);
          }
          if (Ok) {
            Ok = MtpSendResetInterface (Ctx, Ctx->MultiTouch.Interface, 2u, Method, AURORA_MTP_PHASE_WILL);
          }
#if defined(AURORA_CSM_MTP_PM2_RESET) && !defined(AURORA_BIOS_HOST_TEST)
          // Unwind even if the device failed to acknowledge OFF/HAS or ON/WILL.
          if (Held && !G7TrackpadReset (TRUE)) {
            Ok = FALSE;
          }
#endif
          if (AfeReset) {
            // Release the line even when a step failed.
            Ok = (BOOLEAN)(AuraMtpSetAfeReset (FALSE) && Ok);
          }
          if (Ok && Method == AURORA_MTP_POWER_TRANSACT) {
            MtpSettle (Ctx);
            Ok = MtpSendResetInterface (Ctx, Ctx->MultiTouch.Interface, 2u, Method, AURORA_MTP_PHASE_HAS);
          }

          if (Ok) {
            Ctx->MultiTouch.Enabled = TRUE;
            StartMs = UefiNowMs ();
            while (!Ctx->MultiTouch.Ready && (UefiNowMs () - StartMs) < 1500u) {
              MtpDrainRx (Ctx, UefiNowMs (), NULL);
              MicroSecondDelay (2000);
            }
            DEBUG ((
              DEBUG_ERROR,
              "[AURORA MTP] TRACKPAD iface=%u bootstrap OK ready=%u!\r\n",
              Ctx->MultiTouch.Interface,
              Ctx->MultiTouch.Ready ? 1u : 0u
              ));
            if (Ctx->MultiTouch.Ready) {
              if (MtpQuerySensorDimensions (Ctx, Ctx->MultiTouch.Interface) && Ctx->AckRespLen >= 17u) {
                DEBUG ((
                  DEBUG_ERROR,
                  "[AURORA MTP] TRACKPAD 0xD9 dims: %ux%u rawX=[%d..%d] rawY=[%d..%d]\r\n",
                  MtpRdLe32 (Ctx->AckRespData + 1u),
                  MtpRdLe32 (Ctx->AckRespData + 5u),
                  (INT32)MtpRdLeS16 (Ctx->AckRespData + 9u),
                  (INT32)MtpRdLeS16 (Ctx->AckRespData + 13u),
                  (INT32)MtpRdLeS16 (Ctx->AckRespData + 11u),
                  (INT32)MtpRdLeS16 (Ctx->AckRespData + 15u)
                  ));
              } else {
                DEBUG ((
                  DEBUG_ERROR,
                  "[AURORA MTP] TRACKPAD 0xD9 query: rx=%u ret=0x%x len=%u\r\n",
                  Ctx->AckReceived ? 1u : 0u,
                  Ctx->AckReturnCode,
                  Ctx->AckRespLen
                  ));
              }
            }
          } else {
            DEBUG ((DEBUG_ERROR, "[AURORA MTP] TRACKPAD iface=%u bootstrap cmd failed\r\n",
                    Ctx->MultiTouch.Interface));
          }
        }
      } else {
        DEBUG ((DEBUG_ERROR, "[AURORA MTP] Trackpad FW container invalid\r\n"));
      }
    } else {
      DEBUG ((DEBUG_ERROR, "[AURORA MTP] Trackpad FW (tpmtfw.bin) not found on ESP or NTFS; keyboard still active\r\n"));
    }

    if (FwContainer != NULL) {
      FreePool (FwContainer);
    }
  }

  Ctx->Initialized = (Ctx->Keyboard.Ready || Ctx->MultiTouch.Ready || Ctx->MultiTouch.Enabled);
  if (Ctx->Available) {
    AuroraMtpHwPublishHandoff (Ctx);
  }
  return Ctx->Initialized;
}

VOID
AuroraMtpHwPublishHandoff (
  IN OUT AURORA_MTP_CONTEXT  *Ctx
  )
{
  AURORA_MTP_PREBOOT_HANDOFF  *Dst;

  if (Ctx == NULL || !Ctx->Available) {
    return;
  }

  if (Ctx->StagingVa == 0ULL ||
      Ctx->StagingSize < AURORA_MTP_HANDOFF_OFFSET + sizeof (AURORA_MTP_PREBOOT_HANDOFF)) {
    return;
  }

  // Keep DockChannel channel-1 quiet across OS boot and IoConnectInterruptEx
  if (Ctx->IrqBase != 0ULL && Ctx->DataBase != 0ULL) {
    UINT32  Mask = MmioRead32 ((UINTN)(Ctx->IrqBase + AURORA_DC_IRQ_MASK));
    MmioWrite32 ((UINTN)(Ctx->IrqBase + AURORA_DC_IRQ_MASK), Mask & ~0x0Cu);
    MtpDrainRx (Ctx, UefiNowMs (), NULL);
    MmioWrite32 ((UINTN)(Ctx->IrqBase + AURORA_DC_IRQ_FLAG), 0x0Cu);
  }

  Dst = (AURORA_MTP_PREBOOT_HANDOFF *)(UINTN)(Ctx->StagingVa + AURORA_MTP_HANDOFF_OFFSET);
  if (AuroraMtpBuildPrebootHandoff (Ctx, Dst)) {
    WriteBackInvalidateDataCacheRange ((VOID *)Dst, sizeof (*Dst));
    MemoryFence ();
    DEBUG ((
      DEBUG_ERROR,
      "[AURORA MTP] Published OS handoff at 0x%Lx flags=0x%x initBytes=%u crc=0x%08x\r\n",
      Ctx->StagingVa + AURORA_MTP_HANDOFF_OFFSET,
      Dst->Flags,
      Dst->InitStreamLen,
      Dst->Crc32
      ));
  }
}

VOID
AuroraMtpHwYieldToConIn (
  IN OUT AURORA_MTP_CONTEXT  *Ctx
  )
{
  AuroraMtpHwPublishHandoff (Ctx);
  if (Ctx != NULL) {
    MtpConsoleControlResume ();
  }
}

VOID
AuroraMtpHwResume (
  IN OUT AURORA_MTP_CONTEXT  *Ctx
  )
{
  if (Ctx == NULL || !Ctx->Available) {
    return;
  }

  // Re-acquire exclusive DockChannel ownership from AppleMtpHidDxe and
  // re-sync TxSeq / MultiTouch readiness from 'MTPH' in case DXE sent commands.
  MtpConsoleControlSuspend ();
  if ((Ctx->StagingVa != 0ULL) &&
      (Ctx->StagingSize >= (AURORA_MTP_HANDOFF_OFFSET + sizeof (AURORA_MTP_PREBOOT_HANDOFF))))
  {
    AURORA_MTP_PREBOOT_HANDOFF  *Src  = (AURORA_MTP_PREBOOT_HANDOFF *)(UINTN)(Ctx->StagingVa + AURORA_MTP_HANDOFF_OFFSET);
    AURORA_MTP_PREBOOT_HANDOFF  *Copy = AllocatePool (sizeof (*Copy));
    if (Copy != NULL) {
      InvalidateDataCacheRange ((VOID *)Src, sizeof (*Src));
      CopyMem (Copy, Src, sizeof (*Copy));
      if (AuroraMtpValidatePrebootHandoff (Copy)) {
        CopyMem (Ctx->TxSeq, Copy->TxSeq, sizeof (Ctx->TxSeq));
        if ((Copy->Flags & AURORA_MTP_HANDOFF_FLAG_MT_READY) != 0u) {
          Ctx->MultiTouch.Ready = TRUE;
        }
      }
      FreePool (Copy);
    }
  }
  AuroraMtpStreamConsume (&Ctx->Stream);
  if (Ctx->IrqBase != 0ULL && Ctx->CfgBase != 0ULL) {
    UINT32  Mask = MmioRead32 ((UINTN)(Ctx->IrqBase + AURORA_DC_IRQ_MASK));
    MmioWrite32 ((UINTN)(Ctx->IrqBase + AURORA_DC_IRQ_MASK), Mask & ~0x0Cu);
    MmioWrite32 ((UINTN)(Ctx->IrqBase + AURORA_DC_IRQ_FLAG), 0x0Cu);
    MmioWrite32 ((UINTN)(Ctx->CfgBase + AURORA_DC_CFG_RX_THRESH), 1u);
  }
}

VOID
AuroraMtpHwPoll (
  IN OUT AURORA_MTP_CONTEXT  *Ctx,
  IN     UINT32              NowMs,
  IN OUT AURORA_BIOS_STATE   *BiosState
  )
{
  AURORA_MTP_INPUT_EVENTS  Events;
  UINT32                   I;

  if (Ctx == NULL || !Ctx->Available || BiosState == NULL) {
    return;
  }

  ZeroMem (&Events, sizeof (Events));
  MtpDrainRx (Ctx, NowMs, &Events);
  AuroraMtpTickKeyboardRepeat (&Ctx->KbState, NowMs, &Events);

  for (I = 0; I < Events.KeyCount; I++) {
    AuroraBiosHandleKey (BiosState, (AURORA_BIOS_KEY)Events.Keys[I]);
  }

  if (Events.HasPointerEvent) {
    if (Events.DeltaX != 0 || Events.DeltaY != 0 ||
        Events.LeftDown != BiosState->MouseLeftDown) {
      AuroraBiosHandleMouseDelta (BiosState, Events.DeltaX, Events.DeltaY, Events.LeftDown);
    }
  }
  if (Events.TapPulse) {
    // Clean synthetic tap-to-click: press then immediate release
    AuroraBiosHandleMouseDelta (BiosState, 0, 0, TRUE);
    AuroraBiosHandleMouseDelta (BiosState, 0, 0, FALSE);
  }

  // Update live telemetry snapshot
  BiosState->Info.MtpActive    = Ctx->Available;
  BiosState->Info.MtpKbReady   = Ctx->Keyboard.Ready;
  BiosState->Info.MtpTpReady   = (Ctx->MultiTouch.Ready || Ctx->TpReports > 0u);
  BiosState->Info.MtpFwLoaded  = Ctx->FwLoaded;
  BiosState->Info.MtpPacketsRx = Ctx->PacketsRx;
  BiosState->Info.MtpKbReports = Ctx->KbReports;
  BiosState->Info.MtpTpReports = Ctx->TpReports;
}

BOOLEAN
AuroraMtpHwPollRaw (
  IN OUT AURORA_MTP_CONTEXT       *Ctx,
  IN     UINT32                   NowMs,
  IN     BOOLEAN                  LegacyInput,
  OUT    AURORA_MTP_INPUT_EVENTS  *Events
  )
{
  if (Ctx == NULL || !Ctx->Available || Events == NULL) {
    return FALSE;
  }
  ZeroMem (Events, sizeof (*Events));
  Events->LegacyInput = LegacyInput;
  MtpDrainRx (Ctx, NowMs, Events);
  if (LegacyInput) {
    return Events->HasKeyReport || Events->HasPointerEvent || Events->TapPulse;
  }
  AuroraMtpTickKeyboardRepeat (&Ctx->KbState, NowMs, Events);
  return (Events->KeyCount > 0u || Events->HasPointerEvent || Events->TapPulse);
}

#endif  // !AURORA_BIOS_HOST_TEST
