/** @file
  Portable pure-C core for AppleMtpHidDxe (UEFI ConIn keyboard driver over
  Apple MTP DockChannel).

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#include "AppleMtpConInCore.h"

#ifdef APPLE_MTP_CONIN_HOST_TEST
#include <string.h>
#define MTP_CORE_ZERO(P, S)     memset ((P), 0, (S))
#define MTP_CORE_COPY(D, S, N)  memcpy ((D), (S), (N))
#else
#include <Library/BaseMemoryLib.h>
#define MTP_CORE_ZERO(P, S)     ZeroMem ((P), (S))
#define MTP_CORE_COPY(D, S, N)  CopyMem ((D), (S), (N))
#endif

static UINT16
RdLe16 (
  const UINT8  *P
  )
{
  return (UINT16)((UINT16)P[0] | ((UINT16)P[1] << 8));
}

static UINT32
RdLe32 (
  const UINT8  *P
  )
{
  return (UINT32)P[0] |
         ((UINT32)P[1] << 8) |
         ((UINT32)P[2] << 16) |
         ((UINT32)P[3] << 24);
}

static VOID
WrLe16 (
  UINT8   *P,
  UINT16  V
  )
{
  P[0] = (UINT8)(V & 0xFFu);
  P[1] = (UINT8)((V >> 8) & 0xFFu);
}

static VOID
WrLe32 (
  UINT8   *P,
  UINT32  V
  )
{
  P[0] = (UINT8)(V & 0xFFu);
  P[1] = (UINT8)((V >> 8) & 0xFFu);
  P[2] = (UINT8)((V >> 16) & 0xFFu);
  P[3] = (UINT8)((V >> 24) & 0xFFu);
}

static BOOLEAN
BytesEqLit (
  const UINT8  *Buf,
  UINTN        Len,
  const char   *Lit
  )
{
  UINTN  Idx = 0;

  while (Lit[Idx] != '\0') {
    if ((Idx >= Len) || (Buf[Idx] != (UINT8)Lit[Idx])) {
      return FALSE;
    }

    Idx++;
  }

  return (Idx == Len);
}

VOID
AppleMtpCoreInit (
  APPLE_MTP_CONIN_CORE  *Core
  )
{
  if (Core == NULL) {
    return;
  }

  MTP_CORE_ZERO (Core, sizeof (*Core));
  Core->ToggleState = APPLE_MTP_TOGGLE_STATE_VALID;
}

UINT32
AppleMtpDcComputeChecksum (
  const UINT8  *Data,
  UINTN        Length
  )
{
  UINT32  Sum = 0;
  UINTN   Off;

  for (Off = 0; Off + 4u <= Length; Off += 4u) {
    Sum += RdLe32 (Data + Off);
  }

  return 0xFFFFFFFFu - Sum;
}

BOOLEAN
AppleMtpBuildCommandPacket (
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

  if ((OutBuf == NULL) || (OutLen == NULL) || (Interface >= APPLE_MTP_DC_MAX_IFACE)) {
    return FALSE;
  }

  if ((Payload == NULL) && (PayloadLength != 0u)) {
    return FALSE;
  }

  if (PayloadLength > (0xFFFCu - APPLE_MTP_SUBHDR_SIZE)) {
    return FALSE;
  }

  PaddedLen = (PayloadLength + 3u) & ~(UINTN)3u;
  BodyLen   = APPLE_MTP_SUBHDR_SIZE + PaddedLen;
  TotalLen  = APPLE_MTP_DC_HDR_SIZE + BodyLen + APPLE_MTP_DC_CSUM_SIZE;
  if ((TotalLen > OutCap) || (BodyLen > 0xFFFCu)) {
    return FALSE;
  }

  OutBuf[0] = APPLE_MTP_DC_HDR_SIZE;
  OutBuf[1] = APPLE_MTP_DC_CHANNEL_CMD;
  WrLe16 (OutBuf + 2u, (UINT16)BodyLen);
  OutBuf[4] = Sequence;
  OutBuf[5] = Interface;
  OutBuf[6] = 0u;
  OutBuf[7] = 0u;

  Body    = OutBuf + APPLE_MTP_DC_HDR_SIZE;
  Body[0] = (UINT8)(((ReportType & 3u) << 6) | (RequestType & 0x3Fu));
  Body[1] = 0u;
  WrLe16 (Body + 2u, (UINT16)PayloadLength);
  WrLe32 (Body + 4u, 0u);
  if (PayloadLength > 0u) {
    MTP_CORE_COPY (Body + APPLE_MTP_SUBHDR_SIZE, Payload, PayloadLength);
  }

  if (PaddedLen > PayloadLength) {
    MTP_CORE_ZERO (Body + APPLE_MTP_SUBHDR_SIZE + PayloadLength, PaddedLen - PayloadLength);
  }

  Csum = AppleMtpDcComputeChecksum (OutBuf, APPLE_MTP_DC_HDR_SIZE + BodyLen);
  WrLe32 (OutBuf + APPLE_MTP_DC_HDR_SIZE + BodyLen, Csum);
  *OutLen = TotalLen;
  return TRUE;
}

static BOOLEAN
ParsePacketBuffer (
  const UINT8          *Buf,
  UINT32               Len,
  APPLE_MTP_DC_PACKET  *Out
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

  MTP_CORE_ZERO (Out, sizeof (*Out));
  if (Len < APPLE_MTP_DC_HDR_SIZE + APPLE_MTP_DC_CSUM_SIZE) {
    return FALSE;
  }

  if (Buf[0] != APPLE_MTP_DC_HDR_SIZE) {
    return FALSE;
  }

  if ((Buf[1] != APPLE_MTP_DC_CHANNEL_CMD) && (Buf[1] != APPLE_MTP_DC_CHANNEL_RPT)) {
    return FALSE;
  }

  if ((Buf[5] >= APPLE_MTP_DC_MAX_IFACE) || (Buf[6] != 0u) || (Buf[7] != 0u)) {
    return FALSE;
  }

  BodyLen = RdLe16 (Buf + 2u);
  if ((BodyLen & 3u) != 0u) {
    return FALSE;
  }

  if (Len != (UINT32)APPLE_MTP_DC_HDR_SIZE + (UINT32)BodyLen + (UINT32)APPLE_MTP_DC_CSUM_SIZE) {
    return FALSE;
  }

  ExpectedCsum = AppleMtpDcComputeChecksum (Buf, (UINTN)APPLE_MTP_DC_HDR_SIZE + (UINTN)BodyLen);
  SuppliedCsum = RdLe32 (Buf + APPLE_MTP_DC_HDR_SIZE + BodyLen);
  if (ExpectedCsum != SuppliedCsum) {
    return FALSE;
  }

  if (BodyLen < APPLE_MTP_SUBHDR_SIZE) {
    return FALSE;
  }

  Body       = Buf + APPLE_MTP_DC_HDR_SIZE;
  Flags      = Body[0];
  Group      = (Flags >> 6) & 3u;
  Req        = Flags & 0x3Fu;
  PayloadLen = RdLe16 (Body + 2u);
  PaddedLen  = ((UINT32)PayloadLen + 3u) & ~3u;
  if ((Body[1] != 0u) || (Group > 2u) || (Req > 1u)) {
    return FALSE;
  }

  if ((UINT32)APPLE_MTP_SUBHDR_SIZE + PaddedLen != (UINT32)BodyLen) {
    return FALSE;
  }

  //
  // Trailing pad bytes in [PayloadLen, PaddedLen) are intentionally unchecked:
  // Apple MTP firmware echoes the target interface ID in the pad tail of
  // ENABLE (0xB4) ACKs.
  //
  Out->Channel       = Buf[1];
  Out->Sequence      = Buf[4];
  Out->Interface     = Buf[5];
  Out->BodyLength    = BodyLen;
  Out->Body          = Body;
  Out->ReportType    = Group;
  Out->RequestType   = Req;
  Out->PayloadLength = PayloadLen;
  Out->ReturnCode    = RdLe32 (Body + 4u);
  Out->Payload       = Body + APPLE_MTP_SUBHDR_SIZE;
  return TRUE;
}

BOOLEAN
AppleMtpStreamPushByte (
  APPLE_MTP_DC_STREAM  *Stream,
  UINT8                Byte,
  APPLE_MTP_DC_PACKET  *OutPacket,
  BOOLEAN              *OutReady
  )
{
  UINT16  BodyLen;

  if (OutReady != NULL) {
    *OutReady = FALSE;
  }

  if ((Stream == NULL) || (OutPacket == NULL) || (OutReady == NULL)) {
    return FALSE;
  }

  if (Stream->Length >= sizeof (Stream->Buffer)) {
    MTP_CORE_ZERO (Stream, sizeof (*Stream));
    return FALSE;
  }

  if ((Stream->Length == 0u) && (Byte != APPLE_MTP_DC_HDR_SIZE)) {
    return FALSE;
  }

  Stream->Buffer[Stream->Length++] = Byte;
  if (Stream->Length == APPLE_MTP_DC_HDR_SIZE) {
    if ((Stream->Buffer[0] != APPLE_MTP_DC_HDR_SIZE) ||
        ((Stream->Buffer[1] != APPLE_MTP_DC_CHANNEL_CMD) &&
         (Stream->Buffer[1] != APPLE_MTP_DC_CHANNEL_RPT)) ||
        (Stream->Buffer[5] >= APPLE_MTP_DC_MAX_IFACE) ||
        (Stream->Buffer[6] != 0u) ||
        (Stream->Buffer[7] != 0u))
    {
      MTP_CORE_ZERO (Stream, sizeof (*Stream));
      return FALSE;
    }

    BodyLen = RdLe16 (Stream->Buffer + 2u);
    if ((BodyLen & 3u) != 0u) {
      MTP_CORE_ZERO (Stream, sizeof (*Stream));
      return FALSE;
    }

    Stream->ExpectedLength = APPLE_MTP_DC_HDR_SIZE + (UINT32)BodyLen + APPLE_MTP_DC_CSUM_SIZE;
    if (Stream->ExpectedLength > sizeof (Stream->Buffer)) {
      MTP_CORE_ZERO (Stream, sizeof (*Stream));
      return FALSE;
    }
  }

  if ((Stream->ExpectedLength == 0u) || (Stream->Length < Stream->ExpectedLength)) {
    return TRUE;
  }

  if (!ParsePacketBuffer (Stream->Buffer, Stream->Length, OutPacket)) {
    MTP_CORE_ZERO (Stream, sizeof (*Stream));
    return FALSE;
  }

  *OutReady = TRUE;
  return TRUE;
}

VOID
AppleMtpStreamConsume (
  APPLE_MTP_DC_STREAM  *Stream
  )
{
  if (Stream != NULL) {
    Stream->Length         = 0u;
    Stream->ExpectedLength = 0u;
  }
}

BOOLEAN
AppleMtpHidUsesReportIds (
  const UINT8  *Descriptor,
  UINTN        Length,
  BOOLEAN      *UsesReportIds
  )
{
  UINTN  Off = 0u;

  if ((Descriptor == NULL) || (UsesReportIds == NULL) || (Length == 0u)) {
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
      Off    += 2u;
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
    if ((Type == 1u) && (Tag == 8u)) {
      if ((DataLen != 1u) || (Descriptor[Off] == 0u)) {
        return FALSE;
      }

      *UsesReportIds = TRUE;
    }

    Off += DataLen;
  }

  return TRUE;
}

//
// USB HID Usage Page 0x07 -> UEFI EFI_KEY_DATA translation
//
static UINT32
HidModifiersToUefiShiftState (
  UINT8  Modifiers
  )
{
  UINT32  Shift = APPLE_MTP_SHIFT_STATE_VALID;

  if ((Modifiers & 0x01u) != 0u) { Shift |= APPLE_MTP_LEFT_CONTROL_PRESSED; }
  if ((Modifiers & 0x02u) != 0u) { Shift |= APPLE_MTP_LEFT_SHIFT_PRESSED; }
  if ((Modifiers & 0x04u) != 0u) { Shift |= APPLE_MTP_LEFT_ALT_PRESSED; }
  if ((Modifiers & 0x08u) != 0u) { Shift |= APPLE_MTP_LEFT_LOGO_PRESSED; }
  if ((Modifiers & 0x10u) != 0u) { Shift |= APPLE_MTP_RIGHT_CONTROL_PRESSED; }
  if ((Modifiers & 0x20u) != 0u) { Shift |= APPLE_MTP_RIGHT_SHIFT_PRESSED; }
  if ((Modifiers & 0x40u) != 0u) { Shift |= APPLE_MTP_RIGHT_ALT_PRESSED; }
  if ((Modifiers & 0x80u) != 0u) { Shift |= APPLE_MTP_RIGHT_LOGO_PRESSED; }

  return Shift;
}

static BOOLEAN
IsKeyPartial (
  const APPLE_MTP_UEFI_KEY  *Key
  )
{
  return ((Key->ScanCode == APPLE_MTP_SCAN_NULL) && (Key->UnicodeChar == 0u));
}

static VOID
PushKeyToQueue (
  APPLE_MTP_CONIN_CORE      *Core,
  const APPLE_MTP_UEFI_KEY  *Key
  )
{
  UINT32  Tail;

  if (Core->QueueCount >= APPLE_MTP_KEY_QUEUE_CAP) {
    Core->QueueDropped++;
    return;
  }

  Tail              = (Core->QueueHead + Core->QueueCount) % APPLE_MTP_KEY_QUEUE_CAP;
  Core->Queue[Tail] = *Key;
  Core->QueueCount++;
}

static BOOLEAN
TranslateHidUsageToUefiKey (
  UINT8               Usage,
  UINT8               Modifiers,
  UINT8               ToggleState,
  APPLE_MTP_UEFI_KEY  *OutKey
  )
{
  static const CHAR16  NumUnshifted[10] = {
    L'1', L'2', L'3', L'4', L'5', L'6', L'7', L'8', L'9', L'0'
  };
  static const CHAR16  NumShifted[10] = {
    L'!', L'@', L'#', L'$', L'%', L'^', L'&', L'*', L'(', L')'
  };
  static const CHAR16  SymUnshifted[12] = {
    L'-', L'=', L'[', L']', L'\\', L'#', L';', L'\'', L'`', L',', L'.', L'/'
  };
  static const CHAR16  SymShifted[12] = {
    L'_', L'+', L'{', L'}', L'|', L'~', L':', L'"', L'~', L'<', L'>', L'?'
  };
  BOOLEAN  ShiftHeld = ((Modifiers & 0x22u) != 0u);
  BOOLEAN  CtrlHeld  = ((Modifiers & 0x11u) != 0u);
  BOOLEAN  CapsOn    = ((ToggleState & APPLE_MTP_CAPS_LOCK_ACTIVE) != 0u);

  MTP_CORE_ZERO (OutKey, sizeof (*OutKey));
  OutKey->KeyShiftState  = HidModifiersToUefiShiftState (Modifiers);
  OutKey->KeyToggleState = (UINT8)(ToggleState | APPLE_MTP_TOGGLE_STATE_VALID);

  //
  // Letters A..Z (0x04..0x1D)
  //
  if ((Usage >= 0x04u) && (Usage <= 0x1Du)) {
    UINT16  Offset = (UINT16)(Usage - 0x04u);
    if (CtrlHeld) {
      OutKey->UnicodeChar = (CHAR16)(1u + Offset);
    } else if (ShiftHeld ^ CapsOn) {
      OutKey->UnicodeChar = (CHAR16)(L'A' + Offset);
    } else {
      OutKey->UnicodeChar = (CHAR16)(L'a' + Offset);
    }

    return TRUE;
  }

  //
  // Top-row digits 1..0 (0x1E..0x27)
  //
  if ((Usage >= 0x1Eu) && (Usage <= 0x27u)) {
    UINTN  Idx = (UINTN)(Usage - 0x1Eu);
    OutKey->UnicodeChar = ShiftHeld ? NumShifted[Idx] : NumUnshifted[Idx];
    return TRUE;
  }

  //
  // Punctuation block (0x2D..0x38)
  //
  if ((Usage >= 0x2Du) && (Usage <= 0x38u)) {
    UINTN  Idx = (UINTN)(Usage - 0x2Du);
    if (CtrlHeld && (Usage == 0x2Fu)) {
      OutKey->UnicodeChar = 0x001Bu; // Ctrl+[ -> ESC
    } else if (CtrlHeld && (Usage == 0x31u)) {
      OutKey->UnicodeChar = 0x001Cu; // Ctrl+\ -> FS
    } else if (CtrlHeld && (Usage == 0x30u)) {
      OutKey->UnicodeChar = 0x001Du; // Ctrl+] -> GS
    } else {
      OutKey->UnicodeChar = ShiftHeld ? SymShifted[Idx] : SymUnshifted[Idx];
    }

    return TRUE;
  }

  //
  // Function keys F1..F12 (0x3A..0x45)
  //
  if ((Usage >= 0x3Au) && (Usage <= 0x45u)) {
    OutKey->ScanCode = (UINT16)(APPLE_MTP_SCAN_F1 + (Usage - 0x3Au));
    return TRUE;
  }

  switch (Usage) {
    case 0x28u: // Enter
    case 0x58u: // Keypad Enter
      OutKey->UnicodeChar = 0x000Du;
      return TRUE;
    case 0x29u: // Escape
      OutKey->ScanCode = APPLE_MTP_SCAN_ESC;
      return TRUE;
    case 0x2Au: // Backspace
      OutKey->UnicodeChar = 0x0008u;
      return TRUE;
    case 0x2Bu: // Tab
      OutKey->UnicodeChar = 0x0009u;
      return TRUE;
    case 0x2Cu: // Space
      OutKey->UnicodeChar = L' ';
      return TRUE;
    case 0x49u: OutKey->ScanCode = APPLE_MTP_SCAN_INSERT;    return TRUE;
    case 0x4Au: OutKey->ScanCode = APPLE_MTP_SCAN_HOME;      return TRUE;
    case 0x4Bu: OutKey->ScanCode = APPLE_MTP_SCAN_PAGE_UP;   return TRUE;
    case 0x4Cu: OutKey->ScanCode = APPLE_MTP_SCAN_DELETE;    return TRUE;
    case 0x4Du: OutKey->ScanCode = APPLE_MTP_SCAN_END;       return TRUE;
    case 0x4Eu: OutKey->ScanCode = APPLE_MTP_SCAN_PAGE_DOWN; return TRUE;
    case 0x4Fu: OutKey->ScanCode = APPLE_MTP_SCAN_RIGHT;     return TRUE;
    case 0x50u: OutKey->ScanCode = APPLE_MTP_SCAN_LEFT;      return TRUE;
    case 0x51u: OutKey->ScanCode = APPLE_MTP_SCAN_DOWN;      return TRUE;
    case 0x52u: OutKey->ScanCode = APPLE_MTP_SCAN_UP;        return TRUE;
    case 0x54u: OutKey->UnicodeChar = L'/';                  return TRUE;
    case 0x55u: OutKey->UnicodeChar = L'*';                  return TRUE;
    case 0x56u: OutKey->UnicodeChar = L'-';                  return TRUE;
    case 0x57u: OutKey->UnicodeChar = L'+';                  return TRUE;
    case 0x59u: OutKey->UnicodeChar = L'1';                  return TRUE;
    case 0x5Au: OutKey->UnicodeChar = L'2';                  return TRUE;
    case 0x5Bu: OutKey->UnicodeChar = L'3';                  return TRUE;
    case 0x5Cu: OutKey->UnicodeChar = L'4';                  return TRUE;
    case 0x5Du: OutKey->UnicodeChar = L'5';                  return TRUE;
    case 0x5Eu: OutKey->UnicodeChar = L'6';                  return TRUE;
    case 0x5Fu: OutKey->UnicodeChar = L'7';                  return TRUE;
    case 0x60u: OutKey->UnicodeChar = L'8';                  return TRUE;
    case 0x61u: OutKey->UnicodeChar = L'9';                  return TRUE;
    case 0x62u: OutKey->UnicodeChar = L'0';                  return TRUE;
    case 0x63u: OutKey->UnicodeChar = L'.';                  return TRUE;
    case 0x64u: // ISO Non-US backslash/pipe
      OutKey->UnicodeChar = ShiftHeld ? L'|' : L'\\';
      return TRUE;
    default:
      return FALSE;
  }
}

static BOOLEAN
IsUsageRepeatable (
  UINT8  Usage
  )
{
  if ((Usage >= 0x04u) && (Usage <= 0x28u)) {
    return TRUE;
  }

  if ((Usage >= 0x2Au) && (Usage <= 0x38u)) {
    return TRUE;
  }

  if ((Usage >= 0x4Au) && (Usage <= 0x64u)) {
    return TRUE;
  }

  return FALSE;
}

VOID
AppleMtpCoreDecodeKeyboardReport (
  APPLE_MTP_CONIN_CORE  *Core,
  const UINT8           *WireReport,
  UINTN                 WireLen,
  BOOLEAN               UsesReportIds,
  UINT32                NowMs
  )
{
  const UINT8  *Payload;
  UINTN        PayloadLen;
  UINT8        Modifiers;
  const UINT8  *Keys;
  UINT32       I;
  UINT32       J;
  BOOLEAN      HeldStillPresent = FALSE;
  BOOLEAN      EmittedKey       = FALSE;

  if ((Core == NULL) || (WireReport == NULL) || (WireLen == 0u)) {
    return;
  }

  if (UsesReportIds) {
    //
    // Report ID 0x01 is the standard Apple MTP keyboard report. Ignore other
    // report IDs (Fn/Consumer/Vendor reports such as 0x0C, 0xFF).
    //
    if ((WireReport[0] != 0x01u) || (WireLen < 9u)) {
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
  Keys      = Payload + 2u;

  //
  // Reject keyboard rollover error phantom report without clobbering state.
  //
  if ((Keys[0] == 0x01u) && (Keys[1] == 0x01u)) {
    return;
  }

  for (I = 0u; I < 6u; I++) {
    UINT8    Usage   = Keys[I];
    BOOLEAN  WasDown = FALSE;

    if (Usage == 0u) {
      continue;
    }

    if (Usage == Core->HeldUsage) {
      HeldStillPresent = TRUE;
    }

    for (J = 0u; J < 6u; J++) {
      if (Core->PrevKeys[J] == Usage) {
        WasDown = TRUE;
        break;
      }
    }

    if (WasDown) {
      continue;
    }

    if (Usage == 0x39u) {
      Core->ToggleState ^= APPLE_MTP_CAPS_LOCK_ACTIVE;
      Core->ToggleState |= APPLE_MTP_TOGGLE_STATE_VALID;
      if ((Core->ToggleState & APPLE_MTP_KEY_STATE_EXPOSED) != 0u) {
        APPLE_MTP_UEFI_KEY  Partial;
        MTP_CORE_ZERO (&Partial, sizeof (Partial));
        Partial.KeyShiftState  = HidModifiersToUefiShiftState (Modifiers);
        Partial.KeyToggleState = Core->ToggleState;
        PushKeyToQueue (Core, &Partial);
        EmittedKey = TRUE;
      }

      continue;
    }

    {
      APPLE_MTP_UEFI_KEY  Key;
      if (TranslateHidUsageToUefiKey (Usage, Modifiers, Core->ToggleState, &Key)) {
        PushKeyToQueue (Core, &Key);
        EmittedKey = TRUE;
        if (IsUsageRepeatable (Usage)) {
          Core->HeldUsage     = Usage;
          Core->HeldModifiers = Modifiers;
          Core->HeldStartMs   = NowMs;
          Core->LastRepeatMs  = NowMs;
          HeldStillPresent    = TRUE;
        }
      }
    }
  }

  if (!HeldStillPresent) {
    Core->HeldUsage = 0u;
  }

  //
  // Per UEFI Spec 12.2, if EFI_KEY_STATE_EXPOSED is set and modifier state
  // changed without producing a full keystroke, report a partial keystroke.
  //
  if (!EmittedKey &&
      ((Core->ToggleState & APPLE_MTP_KEY_STATE_EXPOSED) != 0u) &&
      (Modifiers != Core->PrevModifiers))
  {
    APPLE_MTP_UEFI_KEY  Partial;
    MTP_CORE_ZERO (&Partial, sizeof (Partial));
    Partial.KeyShiftState  = HidModifiersToUefiShiftState (Modifiers);
    Partial.KeyToggleState = (UINT8)(Core->ToggleState | APPLE_MTP_TOGGLE_STATE_VALID);
    PushKeyToQueue (Core, &Partial);
  }

  Core->PrevModifiers = Modifiers;
  MTP_CORE_COPY (Core->PrevKeys, Keys, 6u);
}

VOID
AppleMtpCoreTickRepeat (
  APPLE_MTP_CONIN_CORE  *Core,
  UINT32                NowMs
  )
{
  APPLE_MTP_UEFI_KEY  Key;

  if ((Core == NULL) || (Core->HeldUsage == 0u)) {
    return;
  }

  if (((NowMs - Core->HeldStartMs) >= APPLE_MTP_REPEAT_DELAY_MS) &&
      ((NowMs - Core->LastRepeatMs) >= APPLE_MTP_REPEAT_INTERVAL_MS))
  {
    if (TranslateHidUsageToUefiKey (Core->HeldUsage, Core->HeldModifiers, Core->ToggleState, &Key)) {
      PushKeyToQueue (Core, &Key);
    }

    Core->LastRepeatMs = NowMs;
  }
}

VOID
AppleMtpCoreResetQueue (
  APPLE_MTP_CONIN_CORE  *Core,
  BOOLEAN               ResetState
  )
{
  if (Core == NULL) {
    return;
  }

  Core->QueueHead  = 0u;
  Core->QueueCount = 0u;
  Core->HeldUsage  = 0u;
  if (ResetState) {
    MTP_CORE_ZERO (Core->PrevKeys, sizeof (Core->PrevKeys));
    Core->PrevModifiers = 0u;
  }
}

VOID
AppleMtpCoreSetToggleState (
  APPLE_MTP_CONIN_CORE  *Core,
  UINT8                 KeyToggleState
  )
{
  if (Core == NULL) {
    return;
  }

  if ((KeyToggleState & APPLE_MTP_TOGGLE_STATE_VALID) == 0u) {
    return;
  }

  Core->ToggleState = (UINT8)((KeyToggleState & (APPLE_MTP_KEY_STATE_EXPOSED |
                                                 APPLE_MTP_SCROLL_LOCK_ACTIVE |
                                                 APPLE_MTP_NUM_LOCK_ACTIVE |
                                                 APPLE_MTP_CAPS_LOCK_ACTIVE)) |
                              APPLE_MTP_TOGGLE_STATE_VALID);
}

BOOLEAN
AppleMtpCoreHasKey (
  const APPLE_MTP_CONIN_CORE  *Core,
  BOOLEAN                     IncludePartial
  )
{
  UINT32  Idx;

  if ((Core == NULL) || (Core->QueueCount == 0u)) {
    return FALSE;
  }

  if (IncludePartial) {
    return TRUE;
  }

  for (Idx = 0u; Idx < Core->QueueCount; Idx++) {
    UINT32  Slot = (Core->QueueHead + Idx) % APPLE_MTP_KEY_QUEUE_CAP;
    if (!IsKeyPartial (&Core->Queue[Slot])) {
      return TRUE;
    }
  }

  return FALSE;
}

BOOLEAN
AppleMtpCorePopKey (
  APPLE_MTP_CONIN_CORE  *Core,
  APPLE_MTP_UEFI_KEY    *OutKey,
  BOOLEAN               IncludePartial
  )
{
  if ((Core == NULL) || (OutKey == NULL)) {
    return FALSE;
  }

  while (Core->QueueCount > 0u) {
    APPLE_MTP_UEFI_KEY  Candidate = Core->Queue[Core->QueueHead];
    Core->QueueHead = (Core->QueueHead + 1u) % APPLE_MTP_KEY_QUEUE_CAP;
    Core->QueueCount--;

    if (IncludePartial || !IsKeyPartial (&Candidate)) {
      *OutKey = Candidate;
      return TRUE;
    }
  }

  return FALSE;
}

BOOLEAN
AppleMtpCoreMatchKeyNotify (
  const APPLE_MTP_UEFI_KEY  *Registered,
  const APPLE_MTP_UEFI_KEY  *Incoming
  )
{
  if ((Registered == NULL) || (Incoming == NULL)) {
    return FALSE;
  }

  //
  // Per UEFI Spec 12.2.5: if both ScanCode and UnicodeChar in Registered are 0,
  // match any keystroke (subject to shift/toggle filter if valid).
  //
  if ((Registered->ScanCode != 0u) || (Registered->UnicodeChar != 0u)) {
    if ((Registered->ScanCode != Incoming->ScanCode) ||
        (Registered->UnicodeChar != Incoming->UnicodeChar))
    {
      return FALSE;
    }
  }

  if ((Registered->KeyShiftState & APPLE_MTP_SHIFT_STATE_VALID) != 0u) {
    if (Registered->KeyShiftState != Incoming->KeyShiftState) {
      return FALSE;
    }
  }

  if ((Registered->KeyToggleState & APPLE_MTP_TOGGLE_STATE_VALID) != 0u) {
    if (Registered->KeyToggleState != Incoming->KeyToggleState) {
      return FALSE;
    }
  }

  return TRUE;
}

//
// 0xF0 INIT packet parser & packet dispatcher
//
static VOID
HandleInitPacket (
  APPLE_MTP_CONIN_CORE       *Core,
  const APPLE_MTP_DC_PACKET  *Pkt
  )
{
  const UINT8         *P = Pkt->Payload;
  UINT8               Iface;
  UINTN               NameLen = 0u;
  BOOLEAN             MorePackets;
  APPLE_MTP_ENDPOINT  *Ep = NULL;
  UINTN               Off;
  UINTN               Rem;

  if (Pkt->PayloadLength < 22u) {
    return;
  }

  Iface = P[3];
  if ((Iface == APPLE_MTP_IFACE_COMM) || (Iface >= APPLE_MTP_DC_MAX_IFACE)) {
    return;
  }

  while ((NameLen < 16u) && (P[4u + NameLen] != 0u)) {
    NameLen++;
  }

  MorePackets = (P[20] != 0u);

  if (BytesEqLit (P + 4u, NameLen, "stm")) {
    Ep = &Core->Stm;
  } else if (BytesEqLit (P + 4u, NameLen, "keyboard")) {
    Ep = &Core->Keyboard;
  } else if (BytesEqLit (P + 4u, NameLen, "multi-touch")) {
    Ep = &Core->MultiTouch;
  } else {
    return;
  }

  if (!Ep->Present) {
    Ep->Present   = TRUE;
    Ep->Interface = Iface;
  }

  Off = 22u;
  Rem = Pkt->PayloadLength - 22u;
  while (Rem >= 4u) {
    UINT16  BlkType = RdLe16 (P + Off);
    UINT16  BlkLen  = RdLe16 (P + Off + 2u);
    if ((UINTN)BlkLen > (Rem - 4u)) {
      break;
    }

    if ((BlkType == 0u) && (BlkLen > 0u)) {
      BOOLEAN  UsesIds = FALSE;
      if (AppleMtpHidUsesReportIds (P + Off + 4u, BlkLen, &UsesIds)) {
        Ep->UsesReportIds = UsesIds;
      }

      Ep->DescLength = BlkLen;
    } else if (BlkType == 1u) {
      Ep->HasGpio = TRUE;
    } else if (BlkType == 2u) {
      break;
    }

    Off += 4u + (UINTN)BlkLen;
    Rem -= 4u + (UINTN)BlkLen;
  }

  if (!MorePackets) {
    Ep->InitComplete = TRUE;
  }
}

static VOID
HandleDecodedPacket (
  APPLE_MTP_CONIN_CORE       *Core,
  const APPLE_MTP_DC_PACKET  *Pkt,
  UINT32                     NowMs
  )
{
  Core->PacketsRx++;

  if (Pkt->Channel == APPLE_MTP_DC_CHANNEL_CMD) {
    if (Core->AckWaiting &&
        (Pkt->Interface == Core->AckExpectedIface) &&
        (Pkt->Sequence == Core->AckExpectedSeq) &&
        (Pkt->PayloadLength >= 1u) &&
        (Pkt->Payload[0] == Core->AckExpectedCmd))
    {
      Core->AckReceived   = TRUE;
      Core->AckReturnCode = Pkt->ReturnCode;
    }

    return;
  }

  if (Pkt->Interface == APPLE_MTP_IFACE_COMM) {
    if (Pkt->PayloadLength >= 1u) {
      if (Pkt->Payload[0] == APPLE_MTP_EVENT_INIT) {
        //
        // Capture verbatim raw DockChannel INIT packet for Windows AppleMtpHid
        // and AuroraBios preboot handoff.
        //
        if ((Core->Stream.Length > 0u) &&
            (Core->Stream.Length <= (sizeof (Core->CapturedInit) - Core->CapturedInitLen)))
        {
          MTP_CORE_COPY (
            Core->CapturedInit + Core->CapturedInitLen,
            Core->Stream.Buffer,
            Core->Stream.Length
            );
          Core->CapturedInitLen += Core->Stream.Length;
        }

        HandleInitPacket (Core, Pkt);
      } else if ((Pkt->Payload[0] == APPLE_MTP_EVENT_READY) && (Pkt->PayloadLength >= 4u)) {
        UINT8  ReadyIface = Pkt->Payload[1];
        if (Core->Stm.Present && (Core->Stm.Interface == ReadyIface)) {
          Core->Stm.Ready = TRUE;
        }

        if (Core->Keyboard.Present && (Core->Keyboard.Interface == ReadyIface)) {
          Core->Keyboard.Ready = TRUE;
        }

        if (Core->MultiTouch.Present && (Core->MultiTouch.Interface == ReadyIface)) {
          Core->MultiTouch.Ready = TRUE;
        }
      }
    }

    return;
  }

  if ((Pkt->ReportType == 0u) && (Pkt->RequestType == 0u) && (Pkt->PayloadLength > 0u)) {
    if (Core->Keyboard.Present && (Pkt->Interface == Core->Keyboard.Interface)) {
      Core->KbReports++;
      AppleMtpCoreDecodeKeyboardReport (
        Core,
        Pkt->Payload,
        Pkt->PayloadLength,
        Core->Keyboard.UsesReportIds,
        NowMs
        );
    }
  }
}

BOOLEAN
AppleMtpCoreFeedByte (
  APPLE_MTP_CONIN_CORE  *Core,
  UINT8                 Byte,
  UINT32                NowMs
  )
{
  APPLE_MTP_DC_PACKET  Pkt;
  BOOLEAN              Ready = FALSE;

  if (Core == NULL) {
    return FALSE;
  }

  if (!AppleMtpStreamPushByte (&Core->Stream, Byte, &Pkt, &Ready)) {
    Core->FramingErrors++;
    return FALSE;
  }

  if (Ready) {
    HandleDecodedPacket (Core, &Pkt, NowMs);
    AppleMtpStreamConsume (&Core->Stream);
  }

  return TRUE;
}

//
// 'MTPH' Preboot Handoff Builder, Validator, and Adopter
//
static UINT32
Crc32Update (
  UINT32       Crc,
  const UINT8  *Data,
  UINTN        Len
  )
{
  UINTN   I;
  UINT32  Bit;

  for (I = 0u; I < Len; I++) {
    Crc ^= (UINT32)Data[I];
    for (Bit = 0u; Bit < 8u; Bit++) {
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
ComputeHandoffCrc32 (
  const APPLE_MTP_PREBOOT_HANDOFF_RECORD  *H
  )
{
  UINT32  Crc = 0xFFFFFFFFu;

  Crc = Crc32Update (Crc, (const UINT8 *)H, 32u);
  Crc = Crc32Update (Crc, H->InitStream, H->InitStreamLen);
  return ~Crc;
}

BOOLEAN
AppleMtpBuildPrebootHandoff (
  const APPLE_MTP_CONIN_CORE        *Core,
  APPLE_MTP_PREBOOT_HANDOFF_RECORD  *OutHandoff
  )
{
  UINT32  Flags = 0u;

  if ((Core == NULL) || (OutHandoff == NULL)) {
    return FALSE;
  }

  if ((Core->CapturedInitLen == 0u) ||
      (Core->CapturedInitLen > APPLE_MTP_HANDOFF_MAX_INIT))
  {
    return FALSE;
  }

  if (Core->Stm.Ready) {
    Flags |= APPLE_MTP_HANDOFF_FLAG_STM_READY;
  }

  if (Core->Keyboard.Ready) {
    Flags |= APPLE_MTP_HANDOFF_FLAG_KB_READY;
  }

  if (Core->MultiTouch.Ready) {
    Flags |= APPLE_MTP_HANDOFF_FLAG_MT_READY;
  }

  MTP_CORE_ZERO (OutHandoff, sizeof (*OutHandoff));
  OutHandoff->Magic         = APPLE_MTP_HANDOFF_MAGIC;
  OutHandoff->Version       = APPLE_MTP_HANDOFF_VERSION;
  OutHandoff->Flags         = Flags;
  OutHandoff->InitStreamLen = Core->CapturedInitLen;
  MTP_CORE_COPY (OutHandoff->TxSeq, Core->TxSeq, sizeof (OutHandoff->TxSeq));
  MTP_CORE_COPY (OutHandoff->InitStream, Core->CapturedInit, Core->CapturedInitLen);
  OutHandoff->Reserved      = 0u;
  OutHandoff->Crc32         = ComputeHandoffCrc32 (OutHandoff);
  return TRUE;
}

BOOLEAN
AppleMtpValidatePrebootHandoff (
  const APPLE_MTP_PREBOOT_HANDOFF_RECORD  *Handoff
  )
{
  if (Handoff == NULL) {
    return FALSE;
  }

  if ((Handoff->Magic != APPLE_MTP_HANDOFF_MAGIC) ||
      (Handoff->Version != APPLE_MTP_HANDOFF_VERSION))
  {
    return FALSE;
  }

  if ((Handoff->InitStreamLen == 0u) ||
      (Handoff->InitStreamLen > APPLE_MTP_HANDOFF_MAX_INIT))
  {
    return FALSE;
  }

  return (Handoff->Crc32 == ComputeHandoffCrc32 (Handoff));
}

BOOLEAN
AppleMtpCoreAdoptHandoff (
  APPLE_MTP_CONIN_CORE                    *Core,
  const APPLE_MTP_PREBOOT_HANDOFF_RECORD  *Handoff
  )
{
  UINT32  Idx;

  if ((Core == NULL) || !AppleMtpValidatePrebootHandoff (Handoff)) {
    return FALSE;
  }

  AppleMtpCoreInit (Core);
  MTP_CORE_COPY (Core->TxSeq, Handoff->TxSeq, sizeof (Core->TxSeq));

  for (Idx = 0u; Idx < Handoff->InitStreamLen; Idx++) {
    AppleMtpCoreFeedByte (Core, Handoff->InitStream[Idx], 0u);
  }

  AppleMtpStreamConsume (&Core->Stream);

  if (Core->Stm.Present && ((Handoff->Flags & APPLE_MTP_HANDOFF_FLAG_STM_READY) != 0u)) {
    Core->Stm.Enabled = TRUE;
    Core->Stm.Ready   = TRUE;
  }

  if (Core->Keyboard.Present && ((Handoff->Flags & APPLE_MTP_HANDOFF_FLAG_KB_READY) != 0u)) {
    Core->Keyboard.Enabled = TRUE;
    Core->Keyboard.Ready   = TRUE;
  }

  if (Core->MultiTouch.Present && ((Handoff->Flags & APPLE_MTP_HANDOFF_FLAG_MT_READY) != 0u)) {
    Core->MultiTouch.Enabled = TRUE;
    Core->MultiTouch.Ready   = TRUE;
  }

  return (Core->Stm.Present || Core->Keyboard.Present || Core->MultiTouch.Present);
}
