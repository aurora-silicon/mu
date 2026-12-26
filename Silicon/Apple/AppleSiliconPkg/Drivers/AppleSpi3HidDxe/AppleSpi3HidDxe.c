/** @file
  AppleSpi3HidDxe - Native UEFI ConIn keyboard/pointer driver for the J313
  (MacBook Air M1/T8103) internal SPI3 keyboard and trackpad.

  The SPI-HID controller, GPIO, packet, and discovery core is adapted from
  Aurora Silicon's portable AppleSpiHid implementation, itself derived from
  Asahi Linux. UEFI key translation reuses AppleMtpHidDxe's transport-agnostic
  ConIn core.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#include <Uefi.h>
#include <PiDxe.h>
#include <Drivers/AppleAnsPmgrDomain.h>
#include <Library/AppleDTLib.h>
#include <Library/BaseLib.h>
#include <Library/BaseMemoryLib.h>
#include <Library/DebugLib.h>
#include <Library/IoLib.h>
#include <Library/MemoryAllocationLib.h>
#include <Library/TimerLib.h>
#include <Library/UefiBootServicesTableLib.h>
#include <Library/UefiDriverEntryPoint.h>
#include <Library/UefiLib.h>
#include <Protocol/DevicePath.h>
#include <Protocol/SimplePointer.h>
#include <Protocol/SimpleTextIn.h>
#include <Protocol/SimpleTextInEx.h>

#include "../AppleMtpHidDxe/AppleMtpConInCore.h"
#include "AppleSpi3Controller.h"
#include "AppleSpi3Gpio.h"
#include "AppleSpi3Transport.h"

#define APPLE_SPI3_SPI_BASE              0x000000023510c000ULL
#define APPLE_SPI3_AP_GPIO_BASE          0x000000023c100000ULL
#define APPLE_SPI3_NUB_GPIO_BASE         0x000000023d1f0000ULL
#define APPLE_SPI3_SPI_MMIO_LENGTH       0x4000ULL
#define APPLE_SPI3_AP_GPIO_MMIO_LENGTH   0x100000ULL
#define APPLE_SPI3_NUB_GPIO_MMIO_LENGTH  0x4000ULL

#define APPLE_SPI3_CLK_REF_HZ            120000000U
#define APPLE_SPI3_BUS_HZ                8000000U

//
// J313 board profile, compiled in only for J313_UNIFIED_LOADER_PROBE
// builds. Fields the guest ADT cannot express -- the enable pin and mux
// group live in iBoot-only function-* properties -- always come from here;
// fields the ADT does carry are overlaid on top and may corroborate or
// replace these values. Without the profile an incomplete ADT description
// means there is nothing safe to drive.
//
#define APPLE_SPI3_ENABLE_PIN            195U
#define APPLE_SPI3_READY_PIN             13U
#define APPLE_SPI3_MUX_PIN_FIRST         46U
#define APPLE_SPI3_MUX_PIN_COUNT         4U

//
// ADT "function-*" properties encode GPIO references as a fixed three-cell
// layout: [target phandle]["GPIO" fourcc][pin], optionally followed by flag
// cells. The fourcc is stored as a little-endian u32, so the bytes in the
// property read "OIPG": function-spi_en on J313 is
// <6e000000 4f495047 c3000000 01010100> -> pinctrl phandle 0x6e, pin 0xc3.
//
#define APPLE_SPI3_GPIO_FUNC_TAG_BYTES   "OIPG"
#define APPLE_SPI3_MAX_MUX_PINS          8U

#define APPLE_SPI3_POLL_PERIOD_100NS     100000ULL
#define APPLE_SPI3_INPUT_TIMEOUT_US      5000ULL
#define APPLE_SPI3_MAX_REPORTS_PER_POLL  8U
#define APPLE_SPI3_NOTIFY_SIGNATURE      SIGNATURE_32 ('S', 'P', 'I', 'K')
#define APPLE_SPI3_PENDING_NOTIFY_CAP    16U

#define APPLE_PMGR_AUTO_ENABLE           BIT28
#define APPLE_PMGR_WAS_CLKGATED          BIT9
#define APPLE_PMGR_WAS_PWRGATED          BIT8

#define APPLE_GPIO_DATA                  BIT0
#define APPLE_GPIO_MODE_MASK             (7U << 1)
#define APPLE_GPIO_PERIPHERAL_MASK       (3U << 5)
#define APPLE_GPIO_PERIPHERAL_SHIFT      5U
#define APPLE_GPIO_INPUT_ENABLE          BIT9

#pragma pack(1)
typedef struct {
  VENDOR_DEVICE_PATH        Vendor;
  EFI_DEVICE_PATH_PROTOCOL  End;
} APPLE_SPI3_CONSOLE_DEVICE_PATH;
#pragma pack()

typedef struct {
  UINTN  Base;
} APPLE_SPI3_MMIO;

//
// Everything the driver needs to know about the board wiring, either read
// live from /arm-io/spi3/ipd in the ADT or filled in from the J313 fallback
// profile above.
//
//
// Which topology fields the live ADT corroborated. The guest tree carries
// spi3/ipd with interrupts and phandle references, but the iBoot-only
// function-* blobs naming the enable and CS pins are stripped from it.
//
#define SPI3_ADT_SPI_BASE    BIT0
#define SPI3_ADT_IPD         BIT1
#define SPI3_ADT_READY_PIN   BIT2
#define SPI3_ADT_NUB_GPIO    BIT3
#define SPI3_ADT_ENABLE_PIN  BIT4
#define SPI3_ADT_AP_GPIO     BIT5
#define SPI3_ADT_MUX_PINS    BIT6

typedef struct {
  UINT64  SpiBase;
  UINT64  ApGpioBase;
  UINT64  NubGpioBase;
  UINT32  EnablePin;
  UINT32  ReadyPin;
  UINT32  MuxPins[APPLE_SPI3_MAX_MUX_PINS];
  UINTN   MuxPinCount;
  UINT32  AdtMask;
} APPLE_SPI3_TOPOLOGY;

typedef struct {
  UINT32                    Signature;
  LIST_ENTRY                Link;
  EFI_KEY_DATA              KeyData;
  EFI_KEY_NOTIFY_FUNCTION   NotifyFn;
  BOOLEAN                   Dispatched;
} APPLE_SPI3_KEY_NOTIFY_ENTRY;

typedef struct {
  EFI_HANDLE                        Handle;
  EFI_SIMPLE_TEXT_INPUT_PROTOCOL    TextIn;
  EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL TextInEx;
  EFI_SIMPLE_POINTER_PROTOCOL       SimplePointer;
  EFI_SIMPLE_POINTER_MODE           SimplePointerMode;
  APPLE_SPI3_CONSOLE_DEVICE_PATH    DevicePath;

  APPLE_SPI3_TOPOLOGY               Topology;
  APPLE_SPI3_MMIO                   SpiMmio;
  APPLE_SPI3_MMIO                   ApGpioMmio;
  APPLE_SPI3_MMIO                   NubGpioMmio;
  APPLE_SPI_CONTROLLER_IO           SpiIo;
  APPLE_GPIO_IO                     ApGpioIo;
  APPLE_GPIO_IO                     NubGpioIo;
  APPLE_SPI_HID_DEVICE              Hid;

  BOOLEAN                           ExitedBootServices;
  BOOLEAN                           TrackpadPresent;
  BOOLEAN                           InputErrorLogged;
  BOOLEAN                           TrackpadReportLogged;
  BOOLEAN                           TrackpadInvalidLogged;

  EFI_EVENT                         PollTimer;
  EFI_EVENT                         KeyNotifyEvent;
  EFI_EVENT                         ExitBootServicesEvent;

  LIST_ENTRY                        NotifyList;
  EFI_KEY_DATA                      PendingNotify[APPLE_SPI3_PENDING_NOTIFY_CAP];
  UINT32                            PendingNotifyHead;
  UINT32                            PendingNotifyCount;

  APPLE_MTP_CONIN_CORE              Core;
} APPLE_SPI3_CONIN_DEV;

STATIC
UINT32
Spi3Rd32 (
  IN VOID      *Context,
  IN UINT32    Offset
  )
{
  APPLE_SPI3_MMIO  *Mmio = Context;

  return MmioRead32 (Mmio->Base + (UINTN)Offset);
}

STATIC
VOID
Spi3Wr32 (
  IN VOID      *Context,
  IN UINT32    Offset,
  IN UINT32    Value
  )
{
  APPLE_SPI3_MMIO  *Mmio = Context;

  MmioWrite32 (Mmio->Base + (UINTN)Offset, Value);
}

STATIC
UINT64
Spi3NowUs (
  IN VOID  *Context
  )
{
  (VOID)Context;
  return GetTimeInNanoSecond (GetPerformanceCounter ()) / 1000ULL;
}

STATIC
VOID
Spi3DelayUs (
  IN VOID    *Context,
  IN UINT32  Microseconds
  )
{
  (VOID)Context;
  MicroSecondDelay (Microseconds);
}

STATIC
UINT32
Spi3NowMs (
  VOID
  )
{
  return (UINT32)(Spi3NowUs (NULL) / 1000ULL);
}

STATIC
INT32
Spi3TransportTransfer (
  IN VOID            *Context,
  IN CONST UINT8     *Transmit,
  IN UINT8           *Receive,
  IN UINTN           Length
  )
{
  APPLE_SPI3_CONIN_DEV  *Dev = Context;

  return (INT32)AppleSpiControllerTransfer (&Dev->SpiIo, Transmit, Receive, Length);
}

STATIC
VOID
Spi3TransportSetChipSelect (
  IN VOID   *Context,
  IN INT32  Active
  )
{
  APPLE_SPI3_CONIN_DEV  *Dev = Context;

  AppleSpiControllerSetChipSelect (&Dev->SpiIo, Active);
}

STATIC
INT32
Spi3IsReady (
  IN VOID  *Context
  )
{
  APPLE_SPI3_CONIN_DEV  *Dev = Context;

  return !AppleGpioGetValue (&Dev->NubGpioIo, Dev->Topology.ReadyPin);
}

STATIC
VOID
Spi3ConvertKeyToEfi (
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
Spi3ConvertEfiToKey (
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
CONST CHAR8 *
Spi3DiscoveryStageName (
  IN APPLE_SPI_HID_DISCOVERY_STAGE  Stage
  )
{
  switch (Stage) {
    case AppleSpiHidDiscoveryBootReady:
      return "boot-ready";
    case AppleSpiHidDiscoveryBootRead:
      return "boot-read";
    case AppleSpiHidDiscoveryDeviceInfoRequest:
      return "device-info-request";
    case AppleSpiHidDiscoveryDeviceInfoParse:
      return "device-info-parse";
    case AppleSpiHidDiscoveryInterfaceInfoRequest:
      return "interface-info-request";
    case AppleSpiHidDiscoveryInterfaceInfoParse:
      return "interface-info-parse";
    case AppleSpiHidDiscoveryDescriptorRequest:
      return "descriptor-request";
    case AppleSpiHidDiscoveryDescriptorCopy:
      return "descriptor-copy";
    case AppleSpiHidDiscoveryComplete:
      return "complete";
    default:
      return "not-started";
  }
}

STATIC
EFI_STATUS
Spi3PmgrEnsureActive (
  IN CONST CHAR8  *Name
  )
{
  EFI_STATUS  Status;
  UINT64      Address;
  UINT32      Value;
  UINT32      Write;
  UINT64      StartUs;

  //
  // The register address comes from the live ADT by exact domain name; a
  // hardcoded expectation would only reject a correct resolution on any SoC
  // whose PMGR layout differs from J313's.
  //
  Address = 0;
  Status  = AppleAnsPmgrResolveDomain ("SPI3", Name, &Address);
  if (EFI_ERROR (Status) || (Address == 0) ||
      ((Address & (sizeof (UINT32) - 1)) != 0))
  {
    DEBUG ((
      DEBUG_ERROR,
      "SPI3HID: PMGR %a resolve failed status=%r address=0x%Lx\n",
      Name,
      Status,
      Address
      ));
    return EFI_ERROR (Status) ? Status : EFI_NOT_FOUND;
  }

  Value = MmioRead32 ((UINTN)Address);
  if (((Value & APPLE_PMGR_PS_ACTUAL_MASK) >> APPLE_PMGR_PS_ACTUAL_SHIFT) == APPLE_PMGR_PS_ACTIVE) {
    DEBUG ((DEBUG_INFO, "SPI3HID: PMGR %a @0x%Lx already active (0x%08x)\n", Name, Address, Value));
    return EFI_SUCCESS;
  }

  Write = (Value &
           ~(APPLE_PMGR_AUTO_ENABLE |
             APPLE_PMGR_WAS_CLKGATED |
             APPLE_PMGR_WAS_PWRGATED |
             APPLE_PMGR_PS_TARGET_MASK)) |
          APPLE_PMGR_PS_ACTIVE;
  MmioWrite32 ((UINTN)Address, Write);

  StartUs = Spi3NowUs (NULL);
  do {
    Value = MmioRead32 ((UINTN)Address);
    if (((Value & APPLE_PMGR_PS_ACTUAL_MASK) >> APPLE_PMGR_PS_ACTUAL_SHIFT) == APPLE_PMGR_PS_ACTIVE) {
      DEBUG ((DEBUG_INFO, "SPI3HID: PMGR %a @0x%Lx powered (0x%08x)\n", Name, Address, Value));
      return EFI_SUCCESS;
    }

    MicroSecondDelay (APPLE_ANS_PMGR_POLL_STEP_US);
  } while ((Spi3NowUs (NULL) - StartUs) < APPLE_ANS_PMGR_POLL_TIMEOUT_US);

  DEBUG ((DEBUG_ERROR, "SPI3HID: PMGR %a @0x%Lx power timeout (0x%08x)\n", Name, Address, Value));
  return EFI_TIMEOUT;
}

STATIC
EFI_STATUS
Spi3PowerUp (
  VOID
  )
{
  //
  // Parent domains before children, exact PMGR names only.
  //
  STATIC CONST CHAR8  *Domains[] = {
    "GPIO",
    "SIO_BUSIF",
    "SIO",
    "SPI_P",
    "SPI3",
  };
  EFI_STATUS  Status;
  UINTN       Index;

  for (Index = 0; Index < ARRAY_SIZE (Domains); Index++) {
    Status = Spi3PmgrEnsureActive (Domains[Index]);
    if (EFI_ERROR (Status)) {
      return Status;
    }
  }

  return EFI_SUCCESS;
}

STATIC
VOID
Spi3ConfigureApGpioPeripheral (
  IN APPLE_SPI3_CONIN_DEV  *Dev,
  IN UINT32                Pin,
  IN UINT32                Function
  )
{
  UINT32  Offset;
  UINT32  Value;

  if (Pin >= (APPLE_SPI3_AP_GPIO_MMIO_LENGTH / sizeof (UINT32))) {
    DEBUG ((DEBUG_ERROR, "SPI3HID: AP GPIO pin %u out of range\n", Pin));
    return;
  }

  Offset = Pin * sizeof (UINT32);
  Value  = Spi3Rd32 (&Dev->ApGpioMmio, Offset);
  Value &= ~(APPLE_GPIO_DATA | APPLE_GPIO_MODE_MASK |
             APPLE_GPIO_PERIPHERAL_MASK | APPLE_GPIO_INPUT_ENABLE);
  Value |= APPLE_GPIO_INPUT_ENABLE |
           (Function << APPLE_GPIO_PERIPHERAL_SHIFT);
  Spi3Wr32 (&Dev->ApGpioMmio, Offset, Value);
}

STATIC
VOID
Spi3ConfigurePinMux (
  IN APPLE_SPI3_CONIN_DEV  *Dev
  )
{
  UINTN  Index;

  for (Index = 0; Index < Dev->Topology.MuxPinCount; Index++) {
    Spi3ConfigureApGpioPeripheral (Dev, Dev->Topology.MuxPins[Index], 1u);
  }
}

typedef struct {
  UINT32     Target;
  dt_node_t  *Found;
} SPI3_PHANDLE_LOOKUP;

STATIC
INT32
Spi3FindPhandleCb (
  IN VOID       *Arg,
  IN dt_node_t  *Node,
  IN INT32      Depth
  )
{
  SPI3_PHANDLE_LOOKUP  *Lookup = Arg;
  CONST UINT32         *Prop;
  UINTN                Len;

  (VOID)Depth;
  Len  = 0;
  Prop = dt_prop (Node, "AAPL,phandle", &Len);
  if ((Prop != NULL) && (Len >= sizeof (UINT32))) {
    UINT32  Value;

    CopyMem (&Value, Prop, sizeof (Value));
    if (Value == Lookup->Target) {
      Lookup->Found = Node;
      return 1;
    }
  }
  return 0;
}

STATIC
dt_node_t *
Spi3AdtPhandleNode (
  IN UINT32  Phandle
  )
{
  SPI3_PHANDLE_LOOKUP  Lookup;
  dt_node_t            *ArmIo;

  if (Phandle == 0) {
    return NULL;
  }

  ArmIo = dt_get ("/arm-io");
  if (ArmIo == NULL) {
    return NULL;
  }

  Lookup.Target = Phandle;
  Lookup.Found  = NULL;
  dt_parse (ArmIo, 0, NULL, Spi3FindPhandleCb, &Lookup, NULL, NULL);
  return Lookup.Found;
}

STATIC
BOOLEAN
Spi3AdtRegBase (
  IN  dt_node_t  *Node,
  IN  UINT64     MinSize,
  OUT UINT64     *Base
  )
{
  UINT64  Size;

  if ((Node == NULL) ||
      (dt_node_reg (Node, 0, Base, &Size) != 0) ||
      (*Base == 0) || (Size < MinSize) ||
      (*Base > ~(UINT64)0 - Size))
  {
    return FALSE;
  }
  return TRUE;
}

//
// TRUE when the named string-list property exists on the node but none of
// its entries contain Needle. A missing property is not a conflict: the
// guest tree strips many properties and a node we cannot corroborate is
// still worth overlaying fields from.
//
STATIC
BOOLEAN
Spi3AdtPropConflicts (
  IN dt_node_t    *Node,
  IN CONST CHAR8  *Property,
  IN CONST CHAR8  *Needle
  )
{
  CONST CHAR8  *Value;
  UINTN        Length;
  UINTN        Offset;

  Length = 0;
  Value  = dt_prop (Node, Property, &Length);
  if (Value == NULL) {
    return FALSE;
  }

  for (Offset = 0; Offset < Length; ) {
    UINTN  ItemLength;

    ItemLength = AsciiStrnLenS (Value + Offset, Length - Offset);
    if (AsciiStrStr (Value + Offset, Needle) != NULL) {
      return FALSE;
    }

    if (ItemLength == Length - Offset) {
      break;
    }

    Offset += ItemLength + 1;
  }

  return TRUE;
}

STATIC
BOOLEAN
Spi3ParseGpioFunction (
  IN  CONST VOID  *Blob,
  IN  UINTN       Length,
  OUT UINT32      *Phandle,
  OUT UINT32      *Pin
  )
{
  CONST UINT8  *Raw;

  //
  // The blob is [phandle]["OIPG" fourcc][pin][flags...]; anything shorter
  // cannot carry the full reference.
  //
  if ((Blob == NULL) || (Phandle == NULL) || (Pin == NULL) ||
      (Length < 3 * sizeof (UINT32)))
  {
    return FALSE;
  }

  Raw = Blob;
  if (CompareMem (Raw + sizeof (UINT32), APPLE_SPI3_GPIO_FUNC_TAG_BYTES,
                  sizeof (UINT32)) != 0)
  {
    return FALSE;
  }

  CopyMem (Phandle, Raw, sizeof (*Phandle));
  CopyMem (Pin, Raw + 2 * sizeof (UINT32), sizeof (*Pin));
  return TRUE;
}

STATIC
VOID
Spi3OverlayAdtTopology (
  IN OUT APPLE_SPI3_TOPOLOGY  *Topo
  )
{
  dt_node_t     *SpiNode;
  dt_node_t     *IpdNode;
  dt_node_t     *GpioNode;
  CONST UINT8   *Blob;
  CONST UINT32  *Irqs;
  UINTN         Len;
  UINT64        Base;
  UINT32        Phandle;
  UINT32        Pin;
  UINTN         Index;

  SpiNode = dt_get ("/arm-io/spi3");
  if (SpiNode == NULL) {
    SpiNode = dt_get ("spi3");
  }
  if ((SpiNode == NULL) ||
      Spi3AdtPropConflicts (SpiNode, "compatible", "spi-1"))
  {
    return;
  }

  if (Spi3AdtRegBase (SpiNode, APPLE_SPI3_SPI_MMIO_LENGTH, &Base)) {
    Topo->SpiBase  = Base;
    Topo->AdtMask |= SPI3_ADT_SPI_BASE;
  }

  IpdNode = dt_node (SpiNode, "ipd");
  if ((IpdNode == NULL) ||
      Spi3AdtPropConflicts (IpdNode, "compatible", "hid-transport,spi"))
  {
    return;
  }
  Topo->AdtMask |= SPI3_ADT_IPD;

  //
  // The ipd interrupt specifier carries the ready pin; the interrupt-parent
  // phandle names the nub GPIO controller serving it.
  //
  Len  = 0;
  Irqs = dt_prop (IpdNode, "interrupts", &Len);
  if ((Irqs != NULL) && (Len >= sizeof (UINT32))) {
    CopyMem (&Topo->ReadyPin, Irqs, sizeof (Topo->ReadyPin));
    Topo->AdtMask |= SPI3_ADT_READY_PIN;
  }

  GpioNode = Spi3AdtPhandleNode (dt_node_u32 (IpdNode, "interrupt-parent", 0));
  if (Spi3AdtRegBase (GpioNode, APPLE_SPI3_NUB_GPIO_MMIO_LENGTH, &Base)) {
    Topo->NubGpioBase  = Base;
    Topo->AdtMask     |= SPI3_ADT_NUB_GPIO;
  }

  //
  // function-spi_en is stripped from the guest ADT, but where a tree does
  // carry it the blob names the AP GPIO pin powering the HID device and,
  // via its phandle, the controller owning it.
  //
  Len  = 0;
  Blob = dt_prop (IpdNode, "function-spi_en", &Len);
  if (Spi3ParseGpioFunction (Blob, Len, &Phandle, &Pin)) {
    GpioNode = Spi3AdtPhandleNode (Phandle);
    if (Spi3AdtRegBase (GpioNode, APPLE_SPI3_AP_GPIO_MMIO_LENGTH, &Base)) {
      //
      // The pin is only as good as the controller it was resolved on; take
      // them together so an unresolved phandle cannot pair an ADT pin with
      // a profile controller.
      //
      Topo->EnablePin   = Pin;
      Topo->ApGpioBase  = Base;
      Topo->AdtMask    |= SPI3_ADT_ENABLE_PIN | SPI3_ADT_AP_GPIO;
    }
  }

  //
  // The chip-select pin tops a contiguous four-pin group (clk/mosi/miso/cs)
  // on the T8103 spi3 pinmux. function-spi_cs0 on the spi3 node -- or
  // function-enable_cs on the ipd child -- gives that top pin. The mux pins
  // are driven through ApGpioMmio, so only trust a blob whose phandle
  // resolves to the same controller ApGpioBase already names.
  //
  Len  = 0;
  Blob = dt_prop (SpiNode, "function-spi_cs0", &Len);
  if (Blob == NULL) {
    Len  = 0;
    Blob = dt_prop (IpdNode, "function-enable_cs", &Len);
  }
  if (Spi3ParseGpioFunction (Blob, Len, &Phandle, &Pin) &&
      (Pin + 1 >= APPLE_SPI3_MUX_PIN_COUNT))
  {
    GpioNode = Spi3AdtPhandleNode (Phandle);
    if (Spi3AdtRegBase (GpioNode, APPLE_SPI3_AP_GPIO_MMIO_LENGTH, &Base)) {
      if (Topo->ApGpioBase == 0) {
        Topo->ApGpioBase  = Base;
        Topo->AdtMask     |= SPI3_ADT_AP_GPIO;
      }
      if (Base == Topo->ApGpioBase) {
        Topo->MuxPinCount = APPLE_SPI3_MUX_PIN_COUNT;
        for (Index = 0; Index < Topo->MuxPinCount; Index++) {
          Topo->MuxPins[Index] = Pin - (APPLE_SPI3_MUX_PIN_COUNT - 1 - Index);
        }
        Topo->AdtMask |= SPI3_ADT_MUX_PINS;
      }
    }
  }

  DEBUG ((
    DEBUG_INFO,
    "SPI3HID: ADT topology mask=0x%02x spi=0x%Lx nub-gpio=0x%Lx en=%u rdy=%u\n",
    Topo->AdtMask,
    Topo->SpiBase,
    Topo->NubGpioBase,
    Topo->EnablePin,
    Topo->ReadyPin
    ));
}

STATIC
BOOLEAN
Spi3ResolveTopology (
  OUT APPLE_SPI3_TOPOLOGY  *Topo
  )
{
#if defined(J313_UNIFIED_LOADER_PROBE)
  UINTN  Index;
#endif

  ZeroMem (Topo, sizeof (*Topo));

  //
  // J313 board profile, compiled in only for loader-probe builds. The enable
  // pin and mux group live in iBoot-only function-* properties that never
  // reach the guest tree, so a profile always supplies them; everything the
  // ADT does carry is overlaid and corroborated below.
  //
#if defined(J313_UNIFIED_LOADER_PROBE)
  Topo->SpiBase     = APPLE_SPI3_SPI_BASE;
  Topo->ApGpioBase  = APPLE_SPI3_AP_GPIO_BASE;
  Topo->NubGpioBase = APPLE_SPI3_NUB_GPIO_BASE;
  Topo->EnablePin   = APPLE_SPI3_ENABLE_PIN;
  Topo->ReadyPin    = APPLE_SPI3_READY_PIN;
  Topo->MuxPinCount = APPLE_SPI3_MUX_PIN_COUNT;
  for (Index = 0; Index < Topo->MuxPinCount; Index++) {
    Topo->MuxPins[Index] = APPLE_SPI3_MUX_PIN_FIRST + Index;
  }
#endif

  Spi3OverlayAdtTopology (Topo);

  if ((Topo->SpiBase == 0) || (Topo->ApGpioBase == 0) ||
      (Topo->NubGpioBase == 0) || (Topo->EnablePin == 0) ||
      (Topo->ReadyPin == 0) || (Topo->MuxPinCount == 0))
  {
    DEBUG ((
      DEBUG_ERROR,
      "SPI3HID: no usable spi3/ipd topology (adt=0x%02x)\n",
      Topo->AdtMask
      ));
    return FALSE;
  }

  return TRUE;
}

STATIC
EFI_STATUS
Spi3InitializeHardware (
  IN OUT APPLE_SPI3_CONIN_DEV  *Dev
  )
{
  APPLE_SPI_CONTROLLER_STATUS   ControllerStatus;
  APPLE_GPIO_STATUS             GpioStatus;
  APPLE_SPI_HID_TRANSPORT_IO    TransportIo;
  APPLE_SPI_HID_STATUS          HidStatus;
  BOOLEAN                       UsesReportIds;
  APPLE_SPI_HID_INTERFACE       *Interface;

  Dev->SpiMmio.Base    = (UINTN)Dev->Topology.SpiBase;
  Dev->ApGpioMmio.Base = (UINTN)Dev->Topology.ApGpioBase;
  Dev->NubGpioMmio.Base = (UINTN)Dev->Topology.NubGpioBase;

  Dev->SpiIo.Context            = &Dev->SpiMmio;
  Dev->SpiIo.Read32             = Spi3Rd32;
  Dev->SpiIo.Write32            = Spi3Wr32;
  Dev->SpiIo.GetTimeUs          = Spi3NowUs;
  Dev->SpiIo.StallUs            = Spi3DelayUs;
  Dev->SpiIo.ResetCompletion    = NULL;
  Dev->SpiIo.WaitForCompletion  = NULL;

  Dev->ApGpioIo.Context = &Dev->ApGpioMmio;
  Dev->ApGpioIo.Read32  = Spi3Rd32;
  Dev->ApGpioIo.Write32 = Spi3Wr32;
  Dev->ApGpioIo.StallUs = Spi3DelayUs;

  Dev->NubGpioIo.Context = &Dev->NubGpioMmio;
  Dev->NubGpioIo.Read32  = Spi3Rd32;
  Dev->NubGpioIo.Write32 = Spi3Wr32;
  Dev->NubGpioIo.StallUs = Spi3DelayUs;

  Spi3ConfigurePinMux (Dev);

  GpioStatus = AppleGpioConfigureInput (&Dev->NubGpioIo, Dev->Topology.ReadyPin);
  if (GpioStatus != AppleGpioSuccess) {
    DEBUG ((DEBUG_ERROR, "SPI3HID: nub GPIO%u input failed status=%u\n", Dev->Topology.ReadyPin, GpioStatus));
    return EFI_DEVICE_ERROR;
  }

  GpioStatus = AppleSpiHidReset (&Dev->ApGpioIo, Dev->Topology.EnablePin);
  if (GpioStatus != AppleGpioSuccess) {
    DEBUG ((DEBUG_ERROR, "SPI3HID: AP GPIO%u reset failed status=%u\n", Dev->Topology.EnablePin, GpioStatus));
    return EFI_DEVICE_ERROR;
  }

  ControllerStatus = AppleSpiControllerInitialize (
                       &Dev->SpiIo,
                       APPLE_SPI3_CLK_REF_HZ,
                       APPLE_SPI3_BUS_HZ
                       );
  if (ControllerStatus != AppleSpiControllerSuccess) {
    DEBUG ((DEBUG_ERROR, "SPI3HID: SPI controller init failed status=%u\n", ControllerStatus));
    return EFI_DEVICE_ERROR;
  }

  AppleSpiControllerDisableInterrupts (&Dev->SpiIo);
  ZeroMem (&TransportIo, sizeof (TransportIo));
  TransportIo.Context       = Dev;
  TransportIo.Transfer      = Spi3TransportTransfer;
  TransportIo.SetChipSelect = Spi3TransportSetChipSelect;
  TransportIo.StallUs       = Spi3DelayUs;
  TransportIo.GetTimeUs     = Spi3NowUs;
  TransportIo.IsReady       = Spi3IsReady;
  AppleSpiHidDeviceInitialize (&Dev->Hid, &TransportIo);

  HidStatus = AppleSpiHidDiscover (&Dev->Hid);
  if (HidStatus != AppleSpiHidSuccess) {
    DEBUG ((
      DEBUG_ERROR,
      "SPI3HID: discovery failed status=%u stage=%a index=%u ready=%u "
      "requests=%u packets=%u flags=0x%02x device=0x%02x length=%u mismatches=%u\n",
      HidStatus,
      Spi3DiscoveryStageName (Dev->Hid.DiscoveryStage),
      Dev->Hid.DiscoveryIndex,
      Spi3IsReady (Dev),
      Dev->Hid.RequestsSent,
      Dev->Hid.PacketsRead,
      Dev->Hid.LastPacketFlags,
      Dev->Hid.LastPacketDevice,
      Dev->Hid.LastPacketLength,
      Dev->Hid.WriteStatusMismatches
      ));
    return EFI_DEVICE_ERROR;
  }

  Interface = &Dev->Hid.Interfaces[APPLE_SPI_DEVICE_KEYBOARD];
  if (!AppleMtpHidUsesReportIds (
        Interface->ReportDescriptor,
        Interface->ReportDescriptorLength,
        &UsesReportIds
        ))
  {
    UsesReportIds = TRUE;
  }

  Dev->Core.Keyboard.Present       = TRUE;
  Dev->Core.Keyboard.Interface     = APPLE_SPI_DEVICE_KEYBOARD;
  Dev->Core.Keyboard.InitComplete  = TRUE;
  Dev->Core.Keyboard.UsesReportIds = UsesReportIds;
  Dev->Core.Keyboard.Enabled       = TRUE;
  Dev->Core.Keyboard.Ready         = TRUE;
  Dev->Core.Keyboard.DescLength    = Interface->ReportDescriptorLength;

  Interface = &Dev->Hid.Interfaces[APPLE_SPI_DEVICE_TRACKPAD];
  Dev->TrackpadPresent = (Interface->ReportDescriptorLength != 0u);
  if (Dev->TrackpadPresent) {
    STATIC CONST UINT8  EnableMultitouchReport[] = { 0x02u, 0x01u };

    HidStatus = AppleSpiHidSetFeature (
                  &Dev->Hid,
                  APPLE_SPI_DEVICE_TRACKPAD,
                  EnableMultitouchReport[0],
                  EnableMultitouchReport,
                  (UINT16)sizeof (EnableMultitouchReport)
                  );
    if (HidStatus != AppleSpiHidSuccess) {
      DEBUG ((DEBUG_WARN, "SPI3HID: trackpad enable failed status=%u\n", HidStatus));
    }

    Dev->Core.MultiTouch.Present      = TRUE;
    Dev->Core.MultiTouch.Interface    = APPLE_SPI_DEVICE_TRACKPAD;
    Dev->Core.MultiTouch.InitComplete = TRUE;
    Dev->Core.MultiTouch.Enabled      = TRUE;
    Dev->Core.MultiTouch.Ready        = TRUE;
    Dev->Core.MultiTouch.DescLength   = Interface->ReportDescriptorLength;
  }

  DEBUG ((
    DEBUG_ERROR,
    "SPI3HID: discovered vendor=%04x product=%04x devices=%u kb-desc=%u kb-ids=%u tp-desc=%u\n",
    Dev->Hid.VendorId,
    Dev->Hid.ProductId,
    Dev->Hid.NumberOfDevices,
    Dev->Core.Keyboard.DescLength,
    Dev->Core.Keyboard.UsesReportIds ? 1u : 0u,
    Dev->Core.MultiTouch.DescLength
    ));
  return EFI_SUCCESS;
}

STATIC
VOID
Spi3DrainInputLocked (
  IN OUT APPLE_SPI3_CONIN_DEV  *Dev,
  IN     UINT32                NowMs
  )
{
  UINT32                       Index;
  APPLE_SPI_HID_STATUS         Status;
  APPLE_SPI_HID_INPUT_REPORT   Report;
  BOOLEAN                      TrackpadDecoded;

  for (Index = 0; Index < APPLE_SPI3_MAX_REPORTS_PER_POLL; Index++) {
    if (!Spi3IsReady (Dev)) {
      break;
    }

    Status = AppleSpiHidReadInputReport (&Dev->Hid, APPLE_SPI3_INPUT_TIMEOUT_US, &Report);
    if (Status == AppleSpiHidTimeout) {
      break;
    }

    if (Status != AppleSpiHidSuccess) {
      if (!Dev->InputErrorLogged) {
        Dev->InputErrorLogged = TRUE;
        DEBUG ((DEBUG_ERROR, "SPI3HID: input read failed status=%u\n", Status));
      }
      break;
    }

    Dev->Core.PacketsRx++;
    if (Report.Device == APPLE_SPI_DEVICE_KEYBOARD) {
      Dev->Core.KbReports++;
      AppleMtpCoreDecodeKeyboardReport (
        &Dev->Core,
        Report.Data,
        Report.Length,
        Dev->Core.Keyboard.UsesReportIds,
        NowMs
        );
    } else if (Report.Device == APPLE_SPI_DEVICE_TRACKPAD) {
      TrackpadDecoded = AppleMtpCoreDecodeTrackpadReport (&Dev->Core, Report.Data, Report.Length, NowMs);
      if (TrackpadDecoded && !Dev->TrackpadReportLogged) {
        Dev->TrackpadReportLogged = TRUE;
        DEBUG ((DEBUG_INFO, "SPI3HID: first trackpad report len=%u count=%u\n", Report.Length, Dev->Core.Ptr.TpReports));
      } else if (!TrackpadDecoded && !Dev->TrackpadInvalidLogged) {
        Dev->TrackpadInvalidLogged = TRUE;
        DEBUG ((
          DEBUG_WARN,
          "SPI3HID: invalid trackpad report len=%u first=%02x count-off=%02x btn-off=%02x\n",
          Report.Length,
          Report.Length > 0u ? Report.Data[0] : 0u,
          Report.Length > 30u ? Report.Data[30] : 0u,
          Report.Length > 31u ? Report.Data[31] : 0u
          ));
      }
    }
  }
}

STATIC
VOID
Spi3QueueMatchingNotifiesLocked (
  IN OUT APPLE_SPI3_CONIN_DEV   *Dev,
  IN     CONST APPLE_MTP_UEFI_KEY  *Key
  )
{
  LIST_ENTRY          *Link;
  BOOLEAN             Matched = FALSE;
  APPLE_MTP_UEFI_KEY  RegKey;

  if (IsListEmpty (&Dev->NotifyList) || (Dev->KeyNotifyEvent == NULL)) {
    return;
  }

  for (Link = GetFirstNode (&Dev->NotifyList);
       !IsNull (&Dev->NotifyList, Link);
       Link = GetNextNode (&Dev->NotifyList, Link))
  {
    APPLE_SPI3_KEY_NOTIFY_ENTRY  *Entry = BASE_CR (Link, APPLE_SPI3_KEY_NOTIFY_ENTRY, Link);
    Spi3ConvertEfiToKey (&Entry->KeyData, &RegKey);
    if (AppleMtpCoreMatchKeyNotify (&RegKey, Key)) {
      Matched = TRUE;
      break;
    }
  }

  if (Matched && (Dev->PendingNotifyCount < APPLE_SPI3_PENDING_NOTIFY_CAP)) {
    UINT32  Tail = (Dev->PendingNotifyHead + Dev->PendingNotifyCount) % APPLE_SPI3_PENDING_NOTIFY_CAP;
    Spi3ConvertKeyToEfi (Key, &Dev->PendingNotify[Tail]);
    Dev->PendingNotifyCount++;
    gBS->SignalEvent (Dev->KeyNotifyEvent);
  }
}

STATIC
VOID
Spi3PollHardwareLocked (
  IN OUT APPLE_SPI3_CONIN_DEV  *Dev
  )
{
  UINT32  NowMs;
  UINT32  BeforeCount;
  UINT32  AfterCount;
  UINT32  Index;

  if ((Dev == NULL) || Dev->ExitedBootServices) {
    return;
  }

  NowMs       = Spi3NowMs ();
  BeforeCount = Dev->Core.QueueCount;
  Spi3DrainInputLocked (Dev, NowMs);
  AppleMtpCoreTickRepeat (&Dev->Core, NowMs);

  AfterCount = Dev->Core.QueueCount;
  if (AfterCount > BeforeCount) {
    for (Index = BeforeCount; Index < AfterCount; Index++) {
      UINT32  Slot = (Dev->Core.QueueHead + Index) % APPLE_MTP_KEY_QUEUE_CAP;
      Spi3QueueMatchingNotifiesLocked (Dev, &Dev->Core.Queue[Slot]);
    }
  }
}

STATIC
VOID
EFIAPI
Spi3TimerPollCallback (
  IN EFI_EVENT  Event,
  IN VOID       *Context
  )
{
  APPLE_SPI3_CONIN_DEV  *Dev = Context;

  (VOID)Event;
  if (Dev == NULL) {
    return;
  }

  Spi3PollHardwareLocked (Dev);
  if (AppleMtpCoreHasKey (&Dev->Core, FALSE)) {
    gBS->SignalEvent (Dev->TextIn.WaitForKey);
  }

  if (AppleMtpCoreHasKey (&Dev->Core, TRUE)) {
    gBS->SignalEvent (Dev->TextInEx.WaitForKeyEx);
  }

  if (Dev->Core.MultiTouch.Ready && AppleMtpCoreHasPointerState (&Dev->Core)) {
    gBS->SignalEvent (Dev->SimplePointer.WaitForInput);
  }
}

STATIC
VOID
EFIAPI
Spi3WaitForKeyNotify (
  IN EFI_EVENT  Event,
  IN VOID       *Context
  )
{
  APPLE_SPI3_CONIN_DEV  *Dev = Context;

  if (Dev == NULL) {
    return;
  }

  Spi3PollHardwareLocked (Dev);
  if (AppleMtpCoreHasKey (&Dev->Core, FALSE)) {
    gBS->SignalEvent (Event);
  }
}

STATIC
VOID
EFIAPI
Spi3WaitForKeyExNotify (
  IN EFI_EVENT  Event,
  IN VOID       *Context
  )
{
  APPLE_SPI3_CONIN_DEV  *Dev = Context;

  if (Dev == NULL) {
    return;
  }

  Spi3PollHardwareLocked (Dev);
  if (AppleMtpCoreHasKey (&Dev->Core, TRUE)) {
    gBS->SignalEvent (Event);
  }
}

STATIC
VOID
EFIAPI
Spi3WaitForPointerNotify (
  IN EFI_EVENT  Event,
  IN VOID       *Context
  )
{
  APPLE_SPI3_CONIN_DEV  *Dev = Context;

  if ((Dev == NULL) || Dev->ExitedBootServices || !Dev->Core.MultiTouch.Ready) {
    return;
  }

  Spi3PollHardwareLocked (Dev);
  if (AppleMtpCoreHasPointerState (&Dev->Core)) {
    gBS->SignalEvent (Event);
  }
}

STATIC
VOID
EFIAPI
Spi3DispatchKeyNotifies (
  IN EFI_EVENT  Event,
  IN VOID       *Context
  )
{
  APPLE_SPI3_CONIN_DEV  *Dev = Context;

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
    Dev->PendingNotifyHead = (Dev->PendingNotifyHead + 1u) % APPLE_SPI3_PENDING_NOTIFY_CAP;
    Dev->PendingNotifyCount--;

    //
    // A callback may register or unregister any handle, including an entry
    // that would be visited next, so no list pointer may be held across the
    // call. Scan the live list at TPL_NOTIFY -- where no registration path
    // can run -- mark each matching entry as it is picked, copy its NotifyFn
    // out, then invoke the copy after dropping back to TPL_CALLBACK. The
    // entry itself may be freed while its callback runs.
    //
    for (;;) {
      APPLE_SPI3_KEY_NOTIFY_ENTRY  *Entry = NULL;
      EFI_KEY_NOTIFY_FUNCTION      NotifyFn;
      APPLE_MTP_UEFI_KEY           RegKey;
      APPLE_MTP_UEFI_KEY           InKey;

      for (Link = GetFirstNode (&Dev->NotifyList);
           !IsNull (&Dev->NotifyList, Link);
           Link = GetNextNode (&Dev->NotifyList, Link))
      {
        APPLE_SPI3_KEY_NOTIFY_ENTRY  *Candidate = BASE_CR (Link, APPLE_SPI3_KEY_NOTIFY_ENTRY, Link);

        if (!Candidate->Dispatched) {
          Entry = Candidate;
          break;
        }
      }
      if (Entry == NULL) {
        break;
      }

      Entry->Dispatched = TRUE;
      NotifyFn          = Entry->NotifyFn;
      Spi3ConvertEfiToKey (&Entry->KeyData, &RegKey);
      Spi3ConvertEfiToKey (&KeyData, &InKey);
      gBS->RestoreTPL (OldTpl);

      if ((NotifyFn != NULL) && AppleMtpCoreMatchKeyNotify (&RegKey, &InKey)) {
        NotifyFn (&KeyData);
      }

      OldTpl = gBS->RaiseTPL (TPL_NOTIFY);
    }

    for (Link = GetFirstNode (&Dev->NotifyList);
         !IsNull (&Dev->NotifyList, Link);
         Link = GetNextNode (&Dev->NotifyList, Link))
    {
      BASE_CR (Link, APPLE_SPI3_KEY_NOTIFY_ENTRY, Link)->Dispatched = FALSE;
    }
    gBS->RestoreTPL (OldTpl);
  }
}

STATIC
VOID
EFIAPI
Spi3OnExitBootServices (
  IN EFI_EVENT  Event,
  IN VOID       *Context
  )
{
  APPLE_SPI3_CONIN_DEV  *Dev = Context;

  (VOID)Event;
  if (Dev == NULL) {
    return;
  }

  if (Dev->PollTimer != NULL) {
    gBS->SetTimer (Dev->PollTimer, TimerCancel, 0);
  }

  Dev->ExitedBootServices = TRUE;
  AppleSpiControllerDisableInterrupts (&Dev->SpiIo);
  AppleSpiControllerSetChipSelect (&Dev->SpiIo, 0);
}

STATIC
EFI_STATUS
EFIAPI
Spi3TextInReset (
  IN EFI_SIMPLE_TEXT_INPUT_PROTOCOL  *This,
  IN BOOLEAN                         ExtendedVerification
  )
{
  APPLE_SPI3_CONIN_DEV  *Dev = BASE_CR (This, APPLE_SPI3_CONIN_DEV, TextIn);
  EFI_TPL               OldTpl;

  OldTpl = gBS->RaiseTPL (TPL_NOTIFY);
  if (!Dev->ExitedBootServices) {
    Spi3DrainInputLocked (Dev, Spi3NowMs ());
  }

  AppleMtpCoreResetQueue (&Dev->Core, ExtendedVerification);
  gBS->RestoreTPL (OldTpl);
  return EFI_SUCCESS;
}

STATIC
EFI_STATUS
EFIAPI
Spi3TextInReadKeyStroke (
  IN  EFI_SIMPLE_TEXT_INPUT_PROTOCOL  *This,
  OUT EFI_INPUT_KEY                   *Key
  )
{
  APPLE_SPI3_CONIN_DEV  *Dev = BASE_CR (This, APPLE_SPI3_CONIN_DEV, TextIn);
  APPLE_MTP_UEFI_KEY    Popped;
  EFI_TPL               OldTpl;
  BOOLEAN               GotKey;

  if (Key == NULL) {
    return EFI_INVALID_PARAMETER;
  }

  OldTpl = gBS->RaiseTPL (TPL_NOTIFY);
  Spi3PollHardwareLocked (Dev);
  GotKey = AppleMtpCorePopKey (&Dev->Core, &Popped, FALSE);
  gBS->RestoreTPL (OldTpl);

  if (!GotKey) {
    return EFI_NOT_READY;
  }

  Key->ScanCode    = Popped.ScanCode;
  Key->UnicodeChar = Popped.UnicodeChar;
  return EFI_SUCCESS;
}

STATIC
EFI_STATUS
EFIAPI
Spi3TextInExReset (
  IN EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL  *This,
  IN BOOLEAN                            ExtendedVerification
  )
{
  APPLE_SPI3_CONIN_DEV  *Dev = BASE_CR (This, APPLE_SPI3_CONIN_DEV, TextInEx);

  return Spi3TextInReset (&Dev->TextIn, ExtendedVerification);
}

STATIC
EFI_STATUS
EFIAPI
Spi3TextInExReadKeyStrokeEx (
  IN  EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL  *This,
  OUT EFI_KEY_DATA                       *KeyData
  )
{
  APPLE_SPI3_CONIN_DEV  *Dev = BASE_CR (This, APPLE_SPI3_CONIN_DEV, TextInEx);
  APPLE_MTP_UEFI_KEY    Popped;
  EFI_TPL               OldTpl;
  BOOLEAN               GotKey;

  if (KeyData == NULL) {
    return EFI_INVALID_PARAMETER;
  }

  OldTpl = gBS->RaiseTPL (TPL_NOTIFY);
  Spi3PollHardwareLocked (Dev);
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
  Spi3ConvertKeyToEfi (&Popped, KeyData);
  return EFI_SUCCESS;
}

STATIC
EFI_STATUS
EFIAPI
Spi3TextInExSetState (
  IN EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL  *This,
  IN EFI_KEY_TOGGLE_STATE               *KeyToggleState
  )
{
  APPLE_SPI3_CONIN_DEV  *Dev = BASE_CR (This, APPLE_SPI3_CONIN_DEV, TextInEx);
  EFI_TPL               OldTpl;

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
Spi3TextInExRegisterKeyNotify (
  IN  EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL  *This,
  IN  EFI_KEY_DATA                       *KeyData,
  IN  EFI_KEY_NOTIFY_FUNCTION            KeyNotificationFunction,
  OUT VOID                               **NotifyHandle
  )
{
  APPLE_SPI3_CONIN_DEV         *Dev = BASE_CR (This, APPLE_SPI3_CONIN_DEV, TextInEx);
  APPLE_SPI3_KEY_NOTIFY_ENTRY  *Entry;
  EFI_TPL                      OldTpl;

  if ((KeyData == NULL) || (KeyNotificationFunction == NULL) || (NotifyHandle == NULL)) {
    return EFI_INVALID_PARAMETER;
  }

  Entry = AllocateZeroPool (sizeof (*Entry));
  if (Entry == NULL) {
    return EFI_OUT_OF_RESOURCES;
  }

  Entry->Signature = APPLE_SPI3_NOTIFY_SIGNATURE;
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
Spi3TextInExUnregisterKeyNotify (
  IN EFI_SIMPLE_TEXT_INPUT_EX_PROTOCOL  *This,
  IN VOID                               *NotificationHandle
  )
{
  APPLE_SPI3_CONIN_DEV  *Dev = BASE_CR (This, APPLE_SPI3_CONIN_DEV, TextInEx);
  LIST_ENTRY            *Link;
  EFI_TPL               OldTpl;

  if (NotificationHandle == NULL) {
    return EFI_INVALID_PARAMETER;
  }

  OldTpl = gBS->RaiseTPL (TPL_NOTIFY);
  for (Link = GetFirstNode (&Dev->NotifyList);
       !IsNull (&Dev->NotifyList, Link);
       Link = GetNextNode (&Dev->NotifyList, Link))
  {
    APPLE_SPI3_KEY_NOTIFY_ENTRY  *Entry = BASE_CR (Link, APPLE_SPI3_KEY_NOTIFY_ENTRY, Link);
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

STATIC
EFI_STATUS
EFIAPI
Spi3SimplePointerReset (
  IN EFI_SIMPLE_POINTER_PROTOCOL  *This,
  IN BOOLEAN                      ExtendedVerification
  )
{
  APPLE_SPI3_CONIN_DEV  *Dev = BASE_CR (This, APPLE_SPI3_CONIN_DEV, SimplePointer);
  EFI_TPL               OldTpl;

  OldTpl = gBS->RaiseTPL (TPL_NOTIFY);
  if (!Dev->ExitedBootServices) {
    Spi3DrainInputLocked (Dev, Spi3NowMs ());
  }

  AppleMtpCoreResetPointer (&Dev->Core, ExtendedVerification);
  gBS->RestoreTPL (OldTpl);
  return EFI_SUCCESS;
}

STATIC
EFI_STATUS
EFIAPI
Spi3SimplePointerGetState (
  IN  EFI_SIMPLE_POINTER_PROTOCOL  *This,
  OUT EFI_SIMPLE_POINTER_STATE     *State
  )
{
  APPLE_SPI3_CONIN_DEV  *Dev = BASE_CR (This, APPLE_SPI3_CONIN_DEV, SimplePointer);
  EFI_TPL               OldTpl;
  BOOLEAN               Ok;

  if (State == NULL) {
    return EFI_INVALID_PARAMETER;
  }

  OldTpl = gBS->RaiseTPL (TPL_NOTIFY);
  if (Dev->ExitedBootServices || !Dev->Core.MultiTouch.Ready) {
    gBS->RestoreTPL (OldTpl);
    return EFI_NOT_READY;
  }

  Spi3PollHardwareLocked (Dev);
  Ok = AppleMtpCorePopPointerState (
         &Dev->Core,
         &State->RelativeMovementX,
         &State->RelativeMovementY,
         &State->RelativeMovementZ,
         &State->LeftButton,
         &State->RightButton
         );
  gBS->RestoreTPL (OldTpl);
  return Ok ? EFI_SUCCESS : EFI_NOT_READY;
}

STATIC
VOID
Spi3InitProtocolTables (
  IN OUT APPLE_SPI3_CONIN_DEV  *Dev
  )
{
  Dev->DevicePath.Vendor.Header.Type      = HARDWARE_DEVICE_PATH;
  Dev->DevicePath.Vendor.Header.SubType   = HW_VENDOR_DP;
  Dev->DevicePath.Vendor.Header.Length[0] = (UINT8)(sizeof (VENDOR_DEVICE_PATH) & 0xFFu);
  Dev->DevicePath.Vendor.Header.Length[1] = (UINT8)((sizeof (VENDOR_DEVICE_PATH) >> 8) & 0xFFu);
  CopyGuid (&Dev->DevicePath.Vendor.Guid, &gAppleSpi3HidDevicePathGuid);
  Dev->DevicePath.End.Type      = END_DEVICE_PATH_TYPE;
  Dev->DevicePath.End.SubType   = END_ENTIRE_DEVICE_PATH_SUBTYPE;
  Dev->DevicePath.End.Length[0] = (UINT8)sizeof (EFI_DEVICE_PATH_PROTOCOL);
  Dev->DevicePath.End.Length[1] = 0u;

  Dev->TextIn.Reset         = Spi3TextInReset;
  Dev->TextIn.ReadKeyStroke = Spi3TextInReadKeyStroke;

  Dev->TextInEx.Reset               = Spi3TextInExReset;
  Dev->TextInEx.ReadKeyStrokeEx     = Spi3TextInExReadKeyStrokeEx;
  Dev->TextInEx.SetState            = Spi3TextInExSetState;
  Dev->TextInEx.RegisterKeyNotify   = Spi3TextInExRegisterKeyNotify;
  Dev->TextInEx.UnregisterKeyNotify = Spi3TextInExUnregisterKeyNotify;

  Dev->SimplePointerMode.ResolutionX = APPLE_MTP_PTR_RESOLUTION;
  Dev->SimplePointerMode.ResolutionY = APPLE_MTP_PTR_RESOLUTION;
  Dev->SimplePointerMode.ResolutionZ = 0u;
  Dev->SimplePointerMode.LeftButton  = TRUE;
  Dev->SimplePointerMode.RightButton = TRUE;
  Dev->SimplePointer.Reset           = Spi3SimplePointerReset;
  Dev->SimplePointer.GetState        = Spi3SimplePointerGetState;
  Dev->SimplePointer.Mode            = &Dev->SimplePointerMode;
}

EFI_STATUS
EFIAPI
AppleSpi3HidDxeInitialize (
  IN EFI_HANDLE        ImageHandle,
  IN EFI_SYSTEM_TABLE  *SystemTable
  )
{
  APPLE_SPI3_CONIN_DEV  *Dev;
  APPLE_SPI3_TOPOLOGY   Topology;
  EFI_STATUS            Status;

  (VOID)ImageHandle;
  (VOID)SystemTable;

  //
  // Loader-probe builds seed the J313 board profile, then corroborate or
  // replace each field from the live /arm-io/spi3/ipd description. Without
  // a profile -- or when neither source yields a complete topology --
  // there is nothing safe to drive.
  //
  if (!Spi3ResolveTopology (&Topology)) {
    return EFI_UNSUPPORTED;
  }

  Status = Spi3PowerUp ();
  if (EFI_ERROR (Status)) {
    return Status;
  }

  Dev = AllocateZeroPool (sizeof (*Dev));
  if (Dev == NULL) {
    return EFI_OUT_OF_RESOURCES;
  }

  CopyMem (&Dev->Topology, &Topology, sizeof (Topology));
  InitializeListHead (&Dev->NotifyList);
  AppleMtpCoreInit (&Dev->Core);
  Spi3InitProtocolTables (Dev);

  Status = Spi3InitializeHardware (Dev);
  if (EFI_ERROR (Status)) {
    FreePool (Dev);
    return Status;
  }

  Status = gBS->CreateEvent (
                  EVT_NOTIFY_WAIT,
                  TPL_NOTIFY,
                  Spi3WaitForKeyNotify,
                  Dev,
                  &Dev->TextIn.WaitForKey
                  );
  if (EFI_ERROR (Status)) {
    goto ErrorCleanup;
  }

  Status = gBS->CreateEvent (
                  EVT_NOTIFY_WAIT,
                  TPL_NOTIFY,
                  Spi3WaitForKeyExNotify,
                  Dev,
                  &Dev->TextInEx.WaitForKeyEx
                  );
  if (EFI_ERROR (Status)) {
    goto ErrorCleanup;
  }

  Status = gBS->CreateEvent (
                  EVT_NOTIFY_WAIT,
                  TPL_NOTIFY,
                  Spi3WaitForPointerNotify,
                  Dev,
                  &Dev->SimplePointer.WaitForInput
                  );
  if (EFI_ERROR (Status)) {
    goto ErrorCleanup;
  }

  Status = gBS->CreateEvent (
                  EVT_NOTIFY_SIGNAL,
                  TPL_CALLBACK,
                  Spi3DispatchKeyNotifies,
                  Dev,
                  &Dev->KeyNotifyEvent
                  );
  if (EFI_ERROR (Status)) {
    goto ErrorCleanup;
  }

  Status = gBS->CreateEvent (
                  EVT_TIMER | EVT_NOTIFY_SIGNAL,
                  TPL_NOTIFY,
                  Spi3TimerPollCallback,
                  Dev,
                  &Dev->PollTimer
                  );
  if (EFI_ERROR (Status)) {
    goto ErrorCleanup;
  }

  Status = gBS->CreateEventEx (
                  EVT_NOTIFY_SIGNAL,
                  TPL_NOTIFY,
                  Spi3OnExitBootServices,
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
                  &gEfiConsoleInDeviceGuid,
                  NULL,
                  &gEfiSimpleTextInProtocolGuid,
                  &Dev->TextIn,
                  &gEfiSimpleTextInputExProtocolGuid,
                  &Dev->TextInEx,
                  NULL
                  );
  if (EFI_ERROR (Status)) {
    goto ErrorCleanup;
  }

  if (Dev->TrackpadPresent) {
    Status = gBS->InstallProtocolInterface (
                    &Dev->Handle,
                    &gEfiSimplePointerProtocolGuid,
                    EFI_NATIVE_INTERFACE,
                    &Dev->SimplePointer
                    );
    if (EFI_ERROR (Status)) {
      DEBUG ((DEBUG_WARN, "SPI3HID: failed to install SimplePointer protocol: %r\n", Status));
    }
  }

  gBS->SetTimer (Dev->PollTimer, TimerPeriodic, APPLE_SPI3_POLL_PERIOD_100NS);
  DEBUG ((DEBUG_ERROR, "SPI3HID: ConIn ready (%a trackpad)\n", Dev->TrackpadPresent ? "with" : "without"));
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

  if (Dev->SimplePointer.WaitForInput != NULL) {
    gBS->CloseEvent (Dev->SimplePointer.WaitForInput);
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
