/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/*
 * Host harness for AcpiPlatform's device-table and SoC-table loops.
 * loop-init.inc, loop.inc, soc-loop.inc and helpers.inc are cut verbatim from
 * AcpiPlatform.c by acpi-table-loop.py, and the G17, J813 display and
 * unified-selection admission sources are compiled verbatim beside this file;
 * everything below models the firmware services around them:
 *
 *   FV2 ReadSection  follows DxeCore FwVolReadSection: a NULL *Buffer is
 *                    allocated from pool, a non-NULL one is filled in place,
 *                    and *BufferSize returns the section size.  A truncating
 *                    fill (a warning the loop ignores before overrunning the
 *                    buffer) is reported as F2 and stops the run.
 *   ArmCallHvc       models Aura's EL2 FEAT_NV2 query HVC (AuroraNv2Ctl.h)
 *                    so verbatim AuroraNv2IsArmed() and UseMadtGicV2m run
 *                    unmodified against off/armed/supported/bad-ack states.
 *   gBS->FreePool    pool memory is never returned to the host allocator, so
 *   FreePool         a double free or a write into freed pool is observed and
 *                    reported instead of corrupting the harness.
 *   InstallAcpiTable copies the table, as AcpiTableDxe does.
 *   ADT              /chosen (cpufreq, unified, S0ix and PSCI-suspend markers,
 *                    chip-id, board-id, MTP policy), /arm-io/sgx regions, /arm-io/dcp, /disp0.
 *                    Missing properties print the "Missing DeviceTree prop"
 *                    warning dt_get_prop prints.
 *   GCD map          one system-memory range (boot 147's UEFI RAM), or with
 *                    gcd=FILE the map j813-gpu-pool.py derives from
 *                    MemoryPeim's resource HOBs.
 *   HOB list         empty, or with hobs=FILE the GUID HOBs MemoryPeim built.
 *
 * Output: one JSON line on stdout.
 */
#include <setjmp.h>
#include "acpi-table-loop-host.h"

typedef struct EFI_FIRMWARE_VOLUME2_PROTOCOL EFI_FIRMWARE_VOLUME2_PROTOCOL;
struct EFI_FIRMWARE_VOLUME2_PROTOCOL {
  EFI_STATUS (EFIAPI *ReadSection)(CONST EFI_FIRMWARE_VOLUME2_PROTOCOL *, CONST EFI_GUID *,
                                   EFI_SECTION_TYPE, UINTN, VOID **, UINTN *, UINT32 *);
};
typedef struct {
  EFI_STATUS (EFIAPI *FreePool)(VOID *);
} HOST_BOOT_SERVICES;

/* ---- recorded outcome ---------------------------------------------------- */
#define MAX_RECORDS  64
#define MAX_LOG      256
static char     *Violations[MAX_RECORDS];
static unsigned ViolationCount;
static jmp_buf  AbortLoop;
static unsigned ReadCalls, ReadLimit, MarkerReads;
static unsigned SocReadCalls, SocReadLimit;
static char     *Installed[MAX_RECORDS];
static unsigned InstalledCount;
static char     *SocInstalled[MAX_RECORDS];
static unsigned SocInstalledCount;
static bool     InSocLoop;
static char     *LogText[MAX_LOG];
static UINTN    LogLevel[MAX_LOG];
static unsigned LogCount;

void
Violation (const char *Format, ...)
{
  char    Text[256];
  va_list Args;

  va_start (Args, Format);
  vsnprintf (Text, sizeof (Text), Format, Args);
  va_end (Args);
  if (ViolationCount < MAX_RECORDS) {
    Violations[ViolationCount++] = strdup (Text);
  }
}

/* Translate the EDK II specifiers the admission code uses to host printf. */
static void
HostFormat (char *Out, size_t OutSize, const char *Format)
{
  size_t Used = 0;

  while (*Format != '\0' && Used + 4 < OutSize) {
    if (Format[0] == '%' && Format[1] == 'a') {
      Out[Used++] = '%'; Out[Used++] = 's'; Format += 2;
    } else if (Format[0] == '%' && (Format[1] == 'l' || Format[1] == 'L') && Format[2] == 'x') {
      Out[Used++] = '%'; Out[Used++] = 'l'; Out[Used++] = 'l'; Out[Used++] = 'x'; Format += 3;
    } else if (Format[0] == '%' && Format[1] == 'r') {
      Out[Used++] = '%'; Out[Used++] = 'l'; Out[Used++] = 'l'; Out[Used++] = 'x'; Format += 2;
    } else {
      Out[Used++] = *Format++;
    }
  }
  Out[Used] = '\0';
}

void
HostDebugPrint (UINTN Level, const char *Format, ...)
{
  char    HostFmt[512];
  char    Text[512];
  va_list Args;
  char    *Nl;

  HostFormat (HostFmt, sizeof (HostFmt), Format);
  va_start (Args, Format);
  vsnprintf (Text, sizeof (Text), HostFmt, Args);
  va_end (Args);
  while ((Nl = strpbrk (Text, "\r\n\"\\")) != NULL) {
    *Nl = (*Nl == '"') ? '\'' : ((*Nl == '\\') ? '/' : ' ');
  }
  if (LogCount < MAX_LOG) {
    LogLevel[LogCount] = Level;
    LogText[LogCount++] = strdup (Text);
  }
}

UINTN
AsciiSPrint (CHAR8 *Buffer, UINTN Size, CONST CHAR8 *Format, ...)
{
  char    HostFmt[256];
  va_list Args;
  int     Count;

  HostFormat (HostFmt, sizeof (HostFmt), Format);
  va_start (Args, Format);
  Count = vsnprintf (Buffer, Size, HostFmt, Args);
  va_end (Args);
  return Count < 0 ? 0 : (UINTN)Count;
}

/* ---- pool model ---------------------------------------------------------- */
typedef struct { UINT8 *Base; UINTN Size; bool Freed; } POOL_BLOCK;
static POOL_BLOCK Pool[MAX_RECORDS * 8];
static unsigned   PoolCount;

static POOL_BLOCK *
PoolFind (const void *Pointer)
{
  for (unsigned Index = 0; Index < PoolCount; Index++) {
    if (Pool[Index].Base == Pointer) {
      return &Pool[Index];
    }
  }
  return NULL;
}

static void *
PoolAllocate (UINTN Size)
{
  if (PoolCount == sizeof (Pool) / sizeof (Pool[0])) {
    Violation ("pool model exhausted");
    longjmp (AbortLoop, 1);
  }
  Pool[PoolCount].Base  = calloc (1, Size ? Size : 1);
  Pool[PoolCount].Size  = Size;
  Pool[PoolCount].Freed = false;
  return Pool[PoolCount++].Base;
}

static EFI_STATUS EFIAPI
HostFreePool (VOID *Buffer)
{
  POOL_BLOCK *Block = PoolFind (Buffer);

  if (Block == NULL) {
    Violation ("FreePool of a pointer the pool never returned");
    longjmp (AbortLoop, 1);
  }
  if (Block->Freed) {
    /* DxeCore asserts here (Pool.c), which is how boot 145 ended. */
    Violation ("double free of a %u-byte buffer (F1)", (unsigned)Block->Size);
    longjmp (AbortLoop, 1);
  }
  Block->Freed = true;
  memset (Block->Base, 0xAF, Block->Size);
  return EFI_SUCCESS;
}

VOID *
AllocatePool (UINTN AllocationSize)
{
  return PoolAllocate (AllocationSize);
}

VOID *
AllocateCopyPool (UINTN AllocationSize, CONST VOID *Buffer)
{
  VOID *Copy = PoolAllocate (AllocationSize);
  if ((Copy != NULL) && (Buffer != NULL) && (AllocationSize > 0)) {
    memcpy (Copy, Buffer, AllocationSize);
  }
  return Copy;
}

VOID
FreePool (VOID *Buffer)
{
  (void)HostFreePool (Buffer);
}

static HOST_BOOT_SERVICES  HostBs = { HostFreePool };
static HOST_BOOT_SERVICES  *gBS   = &HostBs;

/* ---- GCD memory map ------------------------------------------------------ */
static UINT64  RamBase = 0x1001AB80000ULL, RamTop = 0x103DC600000ULL;  /* boot 147 */
/* gcd=FILE replaces the default map with one built from MemoryPeim's HOBs
 * (j813-gpu-pool.py): records of base, length (u64) and GCD type (u32). */
static EFI_GCD_MEMORY_SPACE_DESCRIPTOR  GcdFromFile[64];
static UINTN                            GcdFromFileCount;
static bool                             GcdFileGiven;

static EFI_STATUS EFIAPI
HostGetMemorySpaceMap (UINTN *Count, EFI_GCD_MEMORY_SPACE_DESCRIPTOR **Map)
{
  EFI_GCD_MEMORY_SPACE_DESCRIPTOR  *Out;

  if (GcdFileGiven) {
    Out = PoolAllocate (GcdFromFileCount * sizeof (*Out));
    memcpy (Out, GcdFromFile, GcdFromFileCount * sizeof (*Out));
    *Count = GcdFromFileCount;
    *Map   = Out;
    return EFI_SUCCESS;
  }
  Out = PoolAllocate (3 * sizeof (*Out));
  Out[0] = (EFI_GCD_MEMORY_SPACE_DESCRIPTOR){ 0, RamBase, 0, 0, EfiGcdMemoryTypeMemoryMappedIo, NULL, NULL };
  Out[1] = (EFI_GCD_MEMORY_SPACE_DESCRIPTOR){ RamBase, RamTop - RamBase, 0, 0, EfiGcdMemoryTypeSystemMemory, NULL, NULL };
  Out[2] = (EFI_GCD_MEMORY_SPACE_DESCRIPTOR){ RamTop, (1ULL << 42) - RamTop, 0, 0, EfiGcdMemoryTypeReserved, NULL, NULL };
  *Count = 3;
  *Map   = Out;
  return EFI_SUCCESS;
}

static HOST_DXE_SERVICES  HostDs = { HostGetMemorySpaceMap };
HOST_DXE_SERVICES         *gDS   = &HostDs;

/* ---- HOB list (GUID HOBs only) ------------------------------------------- */
/* hobs=FILE: records of a 16-byte GUID, a u32 data length and the data, laid
 * out here as EFI_HOB_GUID_TYPE HOBs (8-byte aligned) and an end-of-list HOB,
 * the shape HobLib walks.  Without the flag the list holds only its end. */
#define HOB_TYPE_GUID_EXTENSION  0x0004
#define HOB_TYPE_END_OF_LIST     0xFFFF
static UINT64  HobList[4096 / 8] = { HOB_TYPE_END_OF_LIST | (8u << 16) };

static bool
LoadHobs (const char *Path)
{
  FILE    *File = fopen (Path, "rb");
  UINT8   *Cursor = (UINT8 *)HobList;
  UINT8   *Limit = (UINT8 *)HobList + sizeof (HobList) - sizeof (EFI_HOB_GENERIC_HEADER);
  UINT8   Guid[16];
  UINT32  Length;

  if (File == NULL) {
    return false;
  }
  while (fread (Guid, 1, sizeof (Guid), File) == sizeof (Guid)) {
    EFI_HOB_GUID_TYPE *Hob = (EFI_HOB_GUID_TYPE *)Cursor;
    UINTN             Total;

    if (fread (&Length, 4, 1, File) != 1) {
      fclose (File);
      return false;
    }
    Total = (sizeof (*Hob) + Length + 7) & ~(UINTN)7;
    if ((Total > 0xFFFF) || (Cursor + Total > Limit)) {
      fclose (File);
      return false;
    }
    memset (Hob, 0, Total);
    Hob->Header.HobType   = HOB_TYPE_GUID_EXTENSION;
    Hob->Header.HobLength = (UINT16)Total;
    memcpy (&Hob->Name, Guid, sizeof (Guid));
    if (fread (Hob + 1, 1, Length, File) != Length) {
      fclose (File);
      return false;
    }
    Cursor += Total;
  }
  fclose (File);
  ((EFI_HOB_GENERIC_HEADER *)Cursor)->HobType   = HOB_TYPE_END_OF_LIST;
  ((EFI_HOB_GENERIC_HEADER *)Cursor)->HobLength = sizeof (EFI_HOB_GENERIC_HEADER);
  return true;
}

VOID *
GetNextGuidHob (CONST EFI_GUID *Guid, CONST VOID *HobStart)
{
  CONST UINT8  *Cursor = HobStart;

  while (((CONST EFI_HOB_GENERIC_HEADER *)Cursor)->HobType != HOB_TYPE_END_OF_LIST) {
    CONST EFI_HOB_GUID_TYPE *Hob = (CONST EFI_HOB_GUID_TYPE *)Cursor;
    if ((Hob->Header.HobType == HOB_TYPE_GUID_EXTENSION) &&
        (memcmp (&Hob->Name, Guid, sizeof (*Guid)) == 0))
    {
      return (VOID *)Hob;
    }
    Cursor += Hob->Header.HobLength;
  }
  return NULL;
}

VOID *
GetFirstGuidHob (CONST EFI_GUID *Guid)
{
  return GetNextGuidHob (Guid, HobList);
}

/* ---- build-time PCDs (gpu-disp profile) ---------------------------------- */
BOOLEAN  HostPcd_PcdAppleG17GpuProbe           = TRUE;
BOOLEAN  HostPcd_PcdAppleJ813DisplayDevice     = TRUE;
BOOLEAN  HostPcd_PcdAppleJ813UnifiedDisplay    = TRUE;
BOOLEAN  HostPcd_PcdAppleN1BusHandoff          = TRUE;
/* Off unless pool=1: the images every acpi-table-loop.py case models. */
BOOLEAN  HostPcd_PcdAppleJ813GpuLocalPool      = FALSE;
BOOLEAN  HostPcd_PcdAppleJ516cUnifiedDisplay   = FALSE;
BOOLEAN  HostPcd_PcdAppleJ313UnifiedDisplay    = FALSE;
BOOLEAN  HostPcd_PcdAppleUsbDisabledAcpiPolicy = TRUE;
BOOLEAN  HostPcd_PcdAppleCpuFreqAcpiPolicy     = TRUE;
BOOLEAN  HostPcd_PcdAppleMtpAcpiPolicy         = TRUE;
UINT32   HostPcd_PcdAppleSocIdentifier         = 0x8142;

/* ---- storage files ------------------------------------------------------- */
static EFI_GUID PcdDeviceAcpiTableStorageFile = { 0x7E374E25, 0x8E01, 0x4FEE, { 0x87, 0xF2, 0x39, 0x0C, 0x23, 0xC6, 0x06, 0xCD } };
static EFI_GUID PcdSocAcpiTableStorageFile    = { 0xD1430D86, 0x24A4, 0x4C2F, { 0x8F, 0x22, 0xD2, 0x43, 0x76, 0xE2, 0xE8, 0x88 } };
#define PcdGetPtr(x)  (&(x))
static UINT8    *Tables[MAX_RECORDS];
static UINTN    TableSizes[MAX_RECORDS];
static unsigned TableCount;
static UINT8    *SocTables[MAX_RECORDS];
static UINTN    SocTableSizes[MAX_RECORDS];
static unsigned SocTableCount;
static bool     SocTablesGiven;

static EFI_STATUS
HostReadFromStorage (
  CONST EFI_GUID    *ExpectedGuid,
  UINT8             **StorageTables,
  CONST UINTN       *StorageSizes,
  unsigned          StorageCount,
  unsigned          *Calls,
  unsigned          Limit,
  CONST EFI_GUID    *NameGuid,
  EFI_SECTION_TYPE  SectionType,
  UINTN             SectionInstance,
  VOID              **Buffer,
  UINTN             *BufferSize,
  UINT32            *AuthenticationStatus
  )
{
  EFI_STATUS  Status = EFI_SUCCESS;
  UINTN       CopySize;

  if (++(*Calls) > Limit) {
    Violation ("ReadSection called %u times for %u tables: instance %u never advances (F3)",
               *Calls, StorageCount, (unsigned)SectionInstance);
    longjmp (AbortLoop, 1);
  }
  if ((NameGuid != ExpectedGuid) || (SectionType != EFI_SECTION_RAW)) {
    Violation ("ReadSection for an unexpected file or section type");
  }
  if (SectionInstance >= StorageCount) {
    return EFI_NOT_FOUND;
  }
  CopySize = StorageSizes[SectionInstance];
  if (*Buffer != NULL) {
    POOL_BLOCK *Block = PoolFind (*Buffer);
    if (Block == NULL) {
      Violation ("ReadSection given a caller buffer the pool never returned");
      longjmp (AbortLoop, 1);
    }
    if (Block->Freed) {
      Violation ("ReadSection writes instance %u into a freed table buffer (F2)", (unsigned)SectionInstance);
    }
    if (*BufferSize < CopySize) {
      /* FwVolReadSection truncates with a warning, which the loop does not
       * treat as an error: it then checksums and installs Length bytes from
       * a smaller buffer.  Firmware corrupts pool there; stop the model. */
      Violation ("ReadSection truncates instance %u into a %u-byte caller buffer the loop then overruns (F2)",
                 (unsigned)SectionInstance, (unsigned)*BufferSize);
      longjmp (AbortLoop, 1);
    }
    if (CopySize > Block->Size) {
      Violation ("ReadSection caller buffer smaller than its claimed size");
      longjmp (AbortLoop, 1);
    }
  } else {
    *Buffer = PoolAllocate (CopySize);
  }
  memcpy (*Buffer, StorageTables[SectionInstance], CopySize);
  *BufferSize           = StorageSizes[SectionInstance];
  *AuthenticationStatus = 0;
  return Status;
}

static EFI_STATUS EFIAPI
HostReadSection (
  CONST EFI_FIRMWARE_VOLUME2_PROTOCOL  *This,
  CONST EFI_GUID                       *NameGuid,
  EFI_SECTION_TYPE                     SectionType,
  UINTN                                SectionInstance,
  VOID                                 **Buffer,
  UINTN                                *BufferSize,
  UINT32                               *AuthenticationStatus
  )
{
  (void)This;
  return HostReadFromStorage (
           &PcdDeviceAcpiTableStorageFile,
           Tables,
           TableSizes,
           TableCount,
           &ReadCalls,
           ReadLimit,
           NameGuid,
           SectionType,
           SectionInstance,
           Buffer,
           BufferSize,
           AuthenticationStatus
           );
}

static EFI_STATUS EFIAPI
HostReadSocSection (
  CONST EFI_FIRMWARE_VOLUME2_PROTOCOL  *This,
  CONST EFI_GUID                       *NameGuid,
  EFI_SECTION_TYPE                     SectionType,
  UINTN                                SectionInstance,
  VOID                                 **Buffer,
  UINTN                                *BufferSize,
  UINT32                               *AuthenticationStatus
  )
{
  (void)This;
  return HostReadFromStorage (
           &PcdSocAcpiTableStorageFile,
           SocTables,
           SocTableSizes,
           SocTableCount,
           &SocReadCalls,
           SocReadLimit,
           NameGuid,
           SectionType,
           SectionInstance,
           Buffer,
           BufferSize,
           AuthenticationStatus
           );
}

/* ---- ACPI table protocol ------------------------------------------------- */
static EFI_STATUS EFIAPI
HostInstallAcpiTable (EFI_ACPI_TABLE_PROTOCOL *This, VOID *Buffer, UINTN Size, UINTN *Handle)
{
  POOL_BLOCK *Block = PoolFind (Buffer);
  char       *Hex;

  (void)This;
  if ((Block == NULL) || Block->Freed || (Size > Block->Size)) {
    Violation ("InstallAcpiTable from memory that is not a live table buffer");
  }
  Hex = calloc (1, Size * 2 + 1);
  for (UINTN Index = 0; Index < Size; Index++) {
    snprintf (Hex + Index * 2, 3, "%02x", ((UINT8 *)Buffer)[Index]);
  }
  if (InSocLoop) {
    if (SocInstalledCount < MAX_RECORDS) {
      SocInstalled[SocInstalledCount++] = Hex;
    }
    *Handle = InstalledCount + SocInstalledCount;
  } else {
    if (InstalledCount < MAX_RECORDS) {
      Installed[InstalledCount++] = Hex;
    }
    *Handle = InstalledCount;
  }
  return EFI_SUCCESS;
}

/* ---- ADT ------------------------------------------------------------------ */
struct HOST_DT_NODE { const char *Path; };
static struct HOST_DT_NODE  ChosenNode = { "/chosen" };

static UINT32      ChipId = 0x8142, BoardId = 0x24, CpufMarker = 1, MtpDisabled;
static bool        CpufMarkerPresent = true, CpufMarkerShort, MtpPolicyPresent;
static UINT32      PcieFlags;
static size_t      PcieSize;
static UINT16      CpufMarkerShortValue = 1;
static const char  *UnifiedMode = "absent";    /* absent | 1 | 0 | 2 | short | long */
static UINT32      UnifiedValue;
static UINT16      UnifiedShort = 1;
static UINT64      UnifiedLong = 1;
static bool        DcpPresent = true, Disp0Present = true;
static char        RejectOemTableId[9];
static const char  *UsbPolicy = "none";
static const char  *S0ixMode = "absent";       /* absent | 1 | 0 | 2 | short */
static const char  *PsciMode = "absent";       /* absent | 1 | 0 | 2 | short */
static bool        ChosenPresent = true;
static UINT32      S0ixValue, PsciValue;
static UINT16      S0ixShort = 1, PsciShort = 1;
static const char  *SgxNames[6] = { "gfx-handoff", "gpu-region", "gfx-shared-region",
                                    "gfx-shared-l2-region", "gfx-data", "gfx1-data" };
/* Boot 147's AURA8170 ranges 3-8 as Windows listed them (GPU.asl order). */
static UINT64      SgxBase[6] = { 0x103fff30000ULL, 0x103fffb8000ULL, 0x103fff38000ULL,
                                  0x103fff34000ULL, 0x1000249c000ULL, 0x100025d0000ULL };
static UINT64      SgxSize[6] = { 0x4000, 0x4000, 0x80000, 0x4000, 0x134000, 0x130000 };
static const char  Compatible[] = "host,model";

dt_node_t *
dt_get (const char *Name)
{
  if ((strcmp (Name, "/chosen") == 0) && ChosenPresent) {
    return &ChosenNode;
  }
  HostDebugPrint (DEBUG_WARN, "Missing DeviceTree node: %a\n", Name);
  return NULL;
}

void *
dt_prop (dt_node_t *Node, const char *Key, size_t *Length)
{
  if ((Node == &ChosenNode) && (strcmp (Key, "aura,windows-pcie-v1") == 0)) {
    if (PcieSize == 0) {
      return NULL;
    }
    *Length = PcieSize;
    return &PcieFlags;
  }
  if ((Node == &ChosenNode) && (strcmp (Key, "aura,windows-psci-suspend-v1") == 0)) {
    if (strcmp (PsciMode, "absent") == 0) {
      return NULL;
    }
    if (strcmp (PsciMode, "short") == 0) {
      *Length = sizeof (PsciShort);
      return &PsciShort;
    }
    PsciValue = (UINT32)strtoul (PsciMode, NULL, 0);
    *Length   = sizeof (PsciValue);
    return &PsciValue;
  }
  if ((Node == &ChosenNode) && (strcmp (Key, "aura,windows-s0ix-v1") == 0)) {
    if (strcmp (S0ixMode, "absent") == 0) {
      return NULL;
    }
    if (strcmp (S0ixMode, "short") == 0) {
      *Length = sizeof (S0ixShort);
      return &S0ixShort;
    }
    S0ixValue = (UINT32)strtoul (S0ixMode, NULL, 0);
    *Length   = sizeof (S0ixValue);
    return &S0ixValue;
  }
  if ((Node != &ChosenNode) || (strcmp (Key, "aura,windows-unified-display-v1") != 0)) {
    return NULL;
  }
  MarkerReads++;
  if (strcmp (UnifiedMode, "absent") == 0) {
    return NULL;
  }
  if (strcmp (UnifiedMode, "short") == 0) {
    *Length = sizeof (UnifiedShort);
    return &UnifiedShort;
  }
  if (strcmp (UnifiedMode, "long") == 0) {
    *Length = sizeof (UnifiedLong);
    return &UnifiedLong;
  }
  UnifiedValue = (UINT32)strtoul (UnifiedMode, NULL, 0);
  *Length      = sizeof (UnifiedValue);
  return &UnifiedValue;
}

void *
dt_node_prop (dt_node_t *Node, const char *Key, size_t *Length)
{
  return dt_prop (Node, Key, Length);
}

int
dt_node_reg (dt_node_t *Node, int Index, UINT64 *Base, UINT64 *Size)
{
  (void)Node;
  (void)Index;
  (void)Base;
  (void)Size;
  return -1;
}

EFI_STATUS AmlCodeGenDefinitionBlock (CONST CHAR8 *a, CONST CHAR8 *b, CONST CHAR8 *c, UINT32 d, AML_ROOT_NODE_HANDLE *e)
{ (void)a; (void)b; (void)c; (void)d; (void)e; return EFI_UNSUPPORTED; }
EFI_STATUS AmlCodeGenScope (CONST CHAR8 *a, AML_ROOT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; (void)c; return EFI_UNSUPPORTED; }
EFI_STATUS AmlCodeGenDevice (CONST CHAR8 *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; (void)c; return EFI_UNSUPPORTED; }
EFI_STATUS AmlCodeGenNameString (CONST CHAR8 *a, CONST CHAR8 *b, AML_OBJECT_NODE_HANDLE c, AML_OBJECT_NODE_HANDLE *d)
{ (void)a; (void)b; (void)c; (void)d; return EFI_UNSUPPORTED; }
EFI_STATUS AmlCodeGenNameInteger (CONST CHAR8 *a, UINT64 b, AML_OBJECT_NODE_HANDLE c, AML_OBJECT_NODE_HANDLE *d)
{ (void)a; (void)b; (void)c; (void)d; return EFI_UNSUPPORTED; }
EFI_STATUS AmlCodeGenNameResourceTemplate (CONST CHAR8 *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; (void)c; return EFI_UNSUPPORTED; }
EFI_STATUS AmlCodeGenRdQWordMemory (BOOLEAN a, BOOLEAN b, BOOLEAN c, BOOLEAN d, AML_MEMORY_ATTRIBUTES_MEM e, BOOLEAN f, UINT64 g, UINT64 h, UINT64 i, UINT64 j, UINT64 k, UINT8 l, CONST CHAR8 *m, AML_MEMORY_ATTRIBUTES_MTP n, BOOLEAN o, AML_OBJECT_NODE_HANDLE p, AML_OBJECT_NODE_HANDLE *q)
{ (void)a; (void)b; (void)c; (void)d; (void)e; (void)f; (void)g; (void)h; (void)i; (void)j; (void)k; (void)l; (void)m; (void)n; (void)o; (void)p; (void)q; return EFI_UNSUPPORTED; }
EFI_STATUS AmlCodeGenRdInterrupt (BOOLEAN a, BOOLEAN b, BOOLEAN c, BOOLEAN d, UINT32 *e, UINT8 f, AML_OBJECT_NODE_HANDLE g, AML_OBJECT_NODE_HANDLE *h)
{ (void)a; (void)b; (void)c; (void)d; (void)e; (void)f; (void)g; (void)h; return EFI_UNSUPPORTED; }
EFI_STATUS AmlCodeGenNamePackage (CONST CHAR8 *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; (void)c; return EFI_UNSUPPORTED; }
EFI_STATUS AmlAddDeviceDataDescriptorPackage (CONST EFI_GUID *a, AML_OBJECT_NODE_HANDLE b, AML_OBJECT_NODE_HANDLE *c)
{ (void)a; (void)b; (void)c; return EFI_UNSUPPORTED; }
EFI_STATUS AmlAddNameIntegerPackage (CONST CHAR8 *a, UINT64 b, AML_OBJECT_NODE_HANDLE c)
{ (void)a; (void)b; (void)c; return EFI_UNSUPPORTED; }
EFI_STATUS AmlSerializeDefinitionBlock (AML_ROOT_NODE_HANDLE a, EFI_ACPI_DESCRIPTION_HEADER **b)
{ (void)a; (void)b; return EFI_UNSUPPORTED; }
EFI_STATUS AmlDeleteTree (AML_ROOT_NODE_HANDLE a)
{ (void)a; return EFI_SUCCESS; }

static void *
ChosenProp (const char *Prop, size_t *Size)
{
  if (!strcmp (Prop, "aura,windows-pcie-v1") && PcieSize) {
    *Size = PcieSize;
    return &PcieFlags;
  }
  if (!strcmp (Prop, "aura,windows-cpufreq-v1") && CpufMarkerPresent) {
    if (CpufMarkerShort) {
      *Size = sizeof (CpufMarkerShortValue);
      return &CpufMarkerShortValue;
    }
    *Size = sizeof (CpufMarker);
    return &CpufMarker;
  }
  if (!strcmp (Prop, "chip-id")) {
    *Size = sizeof (ChipId);
    return &ChipId;
  }
  if (!strcmp (Prop, "board-id")) {
    *Size = sizeof (BoardId);
    return &BoardId;
  }
  if (!strcmp (Prop, "aura,windows-mtp-disabled") && MtpPolicyPresent) {
    *Size = sizeof (MtpDisabled);
    return &MtpDisabled;
  }
  if (!strcmp (Prop, "aura,windows-unified-display-v1")) {
    return dt_prop (&ChosenNode, Prop, Size);
  }
  return NULL;
}

static void *
SgxProp (const char *Prop, size_t *Size)
{
  char Name[64];

  for (unsigned Index = 0; Index < 6; Index++) {
    snprintf (Name, sizeof (Name), "%s-base", SgxNames[Index]);
    if (!strcmp (Prop, Name)) {
      *Size = sizeof (UINT64);
      return &SgxBase[Index];
    }
    snprintf (Name, sizeof (Name), "%s-size", SgxNames[Index]);
    if (!strcmp (Prop, Name)) {
      *Size = sizeof (UINT64);
      return &SgxSize[Index];
    }
  }
  return NULL;
}

void *
dt_get_prop (const char *Device, const char *Prop, size_t *Size)
{
  void  *Value = NULL;
  bool  Node   = true;

  if (!strcmp (Device, "/chosen")) {
    Value = ChosenProp (Prop, Size);
  } else if (!strcmp (Device, "/arm-io/sgx")) {
    Value = SgxProp (Prop, Size);
  } else if (!strcmp (Device, "/arm-io/dcp") || !strcmp (Device, "/arm-io/disp0")) {
    Node = !strcmp (Device, "/arm-io/dcp") ? DcpPresent : Disp0Present;
    if (Node && !strcmp (Prop, "compatible")) {
      *Size = sizeof (Compatible);
      Value = (void *)Compatible;
    }
  } else {
    Node = false;
  }
  if (!Node) {
    HostDebugPrint (DEBUG_WARN, "Missing DeviceTree node: %a\n", Device);
  }
  if (Value == NULL) {
    HostDebugPrint (DEBUG_WARN, "Missing DeviceTree prop: %a\n", Prop);
  }
  return Value;
}

/* ---- calls the loop makes that are outside the compiled sources --------- */
UINT8
CalculateCheckSum8 (CONST UINT8 *Buffer, UINTN Size)
{
  UINT8 Sum = 0;

  for (UINTN Index = 0; Index < Size; Index++) {
    Sum = (UINT8)(Sum + Buffer[Index]);
  }
  return (UINT8)(0x100 - Sum);
}

/* The real N1 admission reads the controller over MMIO; modeled by OEM id. */
static BOOLEAN
AppleN1TableAdmitted (IN CONST EFI_ACPI_DESCRIPTION_HEADER *Table, IN UINTN Size)
{
  (void)Size;
  return !(RejectOemTableId[0] && (memcmp (&Table->OemTableId, RejectOemTableId, 8) == 0));
}

static __attribute__((unused)) BOOLEAN
AppleMcfgTableAdmitted (IN CONST EFI_ACPI_DESCRIPTION_HEADER *Table, IN UINTN Size)
{
  (void)Table;
  (void)Size;
  return TRUE;
}

static __attribute__((unused)) BOOLEAN
AppleJ804MediaTableAdmitted (IN CONST EFI_ACPI_DESCRIPTION_HEADER *Table, IN UINTN Size)
{
  (void)Table;
  (void)Size;
  return TRUE;
}

#ifndef HOST_HAS_IS_STATIC_GPU_SSDT
static __attribute__((unused)) BOOLEAN
IsStaticGpuSsdt (IN CONST EFI_ACPI_DESCRIPTION_HEADER *Table)
{
  (void)Table;
  return FALSE;
}
#endif

static __attribute__((unused)) EFI_STATUS
AppleApplyPcieHandoffPolicy (IN OUT EFI_ACPI_COMMON_HEADER **Table)
{
  (void)Table;
  return EFI_SUCCESS;
}

static __attribute__((unused)) VOID
AppleAcpiPatchCpuSsdtMask (
  IN OUT EFI_ACPI_COMMON_HEADER  **Table,
  IN OUT UINTN                   *TableSize,
  IN     UINT64                  LiveCpuUidMask
  )
{
  (void)Table;
  (void)TableSize;
  (void)LiveCpuUidMask;
}

static __attribute__((unused)) VOID
AppleAcpiTrimMadtToAdt (
  IN OUT EFI_ACPI_DESCRIPTION_HEADER  *Table,
  IN OUT UINTN                        *TableSize
  )
{
  (void)Table;
  (void)TableSize;
}

static __attribute__((unused)) VOID
AppleAcpiTrimPpttToUidMask (
  IN OUT EFI_ACPI_DESCRIPTION_HEADER  *Table,
  IN OUT UINTN                        *TableSize,
  IN     UINT64                       LiveCpuUidMask
  )
{
  (void)Table;
  (void)TableSize;
  (void)LiveCpuUidMask;
}

/* The production policy rewrites the J813 DSDT through AmlLib and hands back a
 * new pool buffer, freeing the old one; failure leaves *Table untouched. */
static EFI_STATUS
AppleApplyUsbDisabledPolicy (IN OUT EFI_ACPI_COMMON_HEADER **Table)
{
  EFI_ACPI_DESCRIPTION_HEADER *Header = (EFI_ACPI_DESCRIPTION_HEADER *)*Table;
  UINT8                       *Updated;

  if ((Header->Signature != SIGNATURE_32 ('D', 'S', 'D', 'T')) ||
      (memcmp (&Header->OemTableId, "J813", 4) != 0) || !strcmp (UsbPolicy, "none"))
  {
    return EFI_SUCCESS;
  }
  if (!strcmp (UsbPolicy, "fail")) {
    return EFI_COMPROMISED_DATA;
  }
  Updated = PoolAllocate (Header->Length);
  memcpy (Updated, Header, Header->Length);
  Updated[Header->Length - 1] ^= 0xFF;
  gBS->FreePool (*Table);
  *Table = (EFI_ACPI_COMMON_HEADER *)Updated;
  return EFI_SUCCESS;
}

#ifdef HOST_HAS_GPU_DISPLAY_POLICY
#include "gpu-display-policy.inc"
#endif

#include "helpers.inc"

/* ---- EL2 FEAT_NV2 HVC model --------------------------------------------- */
/* When the revision carries AuroraNv2Ctl.h, helpers.inc defines the exact
 * production HVC constants above; these fallbacks apply only to pre-NV2
 * historical revisions that never invoke ArmCallHvc(). */
#ifndef AURORA_NV2_CTL_MAGIC
#define AURORA_NV2_CTL_MAGIC          0x415552414E563243ULL
#define AURORA_NV2_CTL_ACK            0x415552414E563241ULL
#define AURORA_NV2_CTL_OP_QUERY       0ULL
#define AURORA_NV2_CTL_CAP_SUPPORTED  (1ULL << 0)
#define AURORA_NV2_CTL_CAP_ARMED      (1ULL << 1)
#endif

static const char  *Nv2Mode = "off";    /* off | armed | supported | bad-ack */
static unsigned    Nv2HvcCalls;

VOID
ArmCallHvc (
  IN OUT ARM_HVC_ARGS  *Args
  )
{
  Nv2HvcCalls++;
  if ((Args->Arg0 != AURORA_NV2_CTL_MAGIC) || (Args->Arg1 != AURORA_NV2_CTL_OP_QUERY)) {
    Violation ("unexpected HVC call Arg0=0x%llx Arg1=0x%llx",
               (unsigned long long)Args->Arg0, (unsigned long long)Args->Arg1);
    Args->Arg0 = 0;
    Args->Arg1 = 0;
    return;
  }
  if (strcmp (Nv2Mode, "armed") == 0) {
    Args->Arg0 = AURORA_NV2_CTL_ACK;
    Args->Arg1 = AURORA_NV2_CTL_CAP_SUPPORTED | AURORA_NV2_CTL_CAP_ARMED;
  } else if (strcmp (Nv2Mode, "supported") == 0) {
    Args->Arg0 = AURORA_NV2_CTL_ACK;
    Args->Arg1 = AURORA_NV2_CTL_CAP_SUPPORTED;
  } else if (strcmp (Nv2Mode, "bad-ack") == 0) {
    Args->Arg0 = 0xDEADBEEFULL;
    Args->Arg1 = AURORA_NV2_CTL_CAP_SUPPORTED | AURORA_NV2_CTL_CAP_ARMED;
  } else {
    Args->Arg0 = 0;
    Args->Arg1 = 0;
  }
}

static BOOLEAN     LastStaticGpuTableSeen;
static BOOLEAN     LastStaticGpuTableInstalled;
static BOOLEAN     LastNv2Armed;
static BOOLEAN     LastUseMadtGicV2m;
static EFI_STATUS  LastSocLoopStatus = EFI_NOT_FOUND;
static bool        SocLoopRan;

static EFI_STATUS
RunDeviceTableLoop (
  EFI_ACPI_TABLE_PROTOCOL        *AcpiTable,
  EFI_FIRMWARE_VOLUME2_PROTOCOL  *FwVol,
  EFI_FIRMWARE_VOLUME2_PROTOCOL  *FwVol2
  )
{
  EFI_STATUS              Status       = EFI_SUCCESS;
  INTN                    Instance     = 0;
  EFI_ACPI_COMMON_HEADER  *CurrentTable = NULL;
  UINTN                   TableHandle  = 0;
  UINT32                  FvStatus;
  UINTN                   TableSize;
  UINTN                   Size;
  UINT32                  Signature    = 0;
  BOOLEAN                 BoardFadtInstalled = FALSE;
  BOOLEAN                 Nv2Armed = FALSE;
  BOOLEAN                 UseMadtGicV2m = FALSE;
  BOOLEAN                 StaticGpuTableSeen = FALSE;
  BOOLEAN                 StaticGpuTableInstalled = FALSE;
  UINT64                  LiveCpuUidMask = 0ULL;
  BOOLEAN                 HasLiveCpuMask = FALSE;

  (void)TableHandle;
  (void)Signature;
  (void)BoardFadtInstalled;
  (void)Nv2Armed;
  (void)UseMadtGicV2m;
  (void)StaticGpuTableSeen;
  (void)StaticGpuTableInstalled;
  (void)LiveCpuUidMask;
  (void)HasLiveCpuMask;
  (void)FwVol2;

#include "loop-init.inc"
  LastNv2Armed      = Nv2Armed;
  LastUseMadtGicV2m = UseMadtGicV2m;

  InSocLoop = false;
#include "loop.inc"
  LastStaticGpuTableSeen      = StaticGpuTableSeen;
  LastStaticGpuTableInstalled = StaticGpuTableInstalled;

  if ((Status != EFI_ABORTED) && SocTablesGiven) {
    EFI_STATUS  DeviceStatus = Status;
    Status       = EFI_SUCCESS;
    Instance     = 0;
    CurrentTable = NULL;
    TableHandle  = 0;
    SocLoopRan   = true;
    InSocLoop    = true;
#include "soc-loop.inc"
    InSocLoop                   = false;
    LastSocLoopStatus           = Status;
    LastStaticGpuTableInstalled = StaticGpuTableInstalled;
    if (Status == EFI_ABORTED) {
      return Status;
    }
    Status = DeviceStatus;
  }
  return Status;
}

static bool
LoadTableFile (const char *Path, UINT8 **OutTables, UINTN *OutSizes, unsigned *OutCount)
{
  FILE    *File = fopen (Path, "rb");
  UINT32  Count, Length;

  if ((File == NULL) || (fread (&Count, 4, 1, File) != 1) || (Count > MAX_RECORDS)) {
    if (File != NULL) {
      fclose (File);
    }
    return false;
  }
  for (unsigned Index = 0; Index < Count; Index++) {
    if (fread (&Length, 4, 1, File) != 1) {
      fclose (File);
      return false;
    }
    OutTables[Index] = malloc (Length);
    OutSizes[Index]  = Length;
    if (fread (OutTables[Index], 1, Length, File) != Length) {
      fclose (File);
      return false;
    }
  }
  fclose (File);
  *OutCount = Count;
  return true;
}

static const char *
StatusName (EFI_STATUS Status)
{
  static char Text[32];

  if (Status == EFI_SUCCESS) return "EFI_SUCCESS";
  if (Status == EFI_NOT_FOUND) return "EFI_NOT_FOUND";
  if (Status == EFI_ABORTED) return "EFI_ABORTED";
  snprintf (Text, sizeof (Text), "0x%llx", (unsigned long long)Status);
  return Text;
}

int
main (int Argc, char **Argv)
{
  EFI_FIRMWARE_VOLUME2_PROTOCOL  FwVol     = { HostReadSection };
  EFI_FIRMWARE_VOLUME2_PROTOCOL  FwVol2    = { HostReadSocSection };
  EFI_ACPI_TABLE_PROTOCOL        AcpiTable = { HostInstallAcpiTable };
  const char                     *Outcome  = "returned";
  EFI_STATUS                     Status    = EFI_SUCCESS;
  unsigned                       Live      = 0;

  if (Argc < 2 || !LoadTableFile (Argv[1], Tables, TableSizes, &TableCount)) {
    fprintf (stderr, "usage: %s TABLES [marker=1|0|absent|short] [pcie=N|short] [soc=N] [chip=N] [board=N] [nv2=off|armed|supported|bad-ack] "
                     "[soc-tables=FILE] [reject=OEMTABLE] [mtp=N] [usb=none|replace|fail] "
                     "[s0ix=absent|1|0|2|short] [psci=absent|1|0|2|short] [no-chosen] [unified=absent|1|0|2|short|long] [gate=0|1] "
                     "[dcp=0] [disp0=0] [region=I:BASE:SIZE] [pool=0|1] [gcd=FILE] [hobs=FILE]\n", Argv[0]);
    return 2;
  }
  for (int Index = 2; Index < Argc; Index++) {
    const char *Arg = Argv[Index];
    if (!strcmp (Arg, "marker=absent")) CpufMarkerPresent = false;
    else if (!strcmp (Arg, "marker=short")) CpufMarkerShort = true;
    else if (!strncmp (Arg, "marker=", 7)) CpufMarker = (UINT32)strtoul (Arg + 7, NULL, 0);
    else if (!strncmp (Arg, "pcie=", 5)) {
      bool Short = !strcmp (Arg + 5, "short");
      PcieSize  = Short ? sizeof (UINT16) : sizeof (PcieFlags);
      PcieFlags = Short ? 3 : (UINT32)strtoul (Arg + 5, NULL, 0);
    }
    else if (!strncmp (Arg, "soc=", 4)) HostPcd_PcdAppleSocIdentifier = (UINT32)strtoul (Arg + 4, NULL, 0);
    else if (!strncmp (Arg, "chip=", 5)) ChipId = (UINT32)strtoul (Arg + 5, NULL, 0);
    else if (!strncmp (Arg, "board=", 6)) BoardId = (UINT32)strtoul (Arg + 6, NULL, 0);
    else if (!strncmp (Arg, "nv2=", 4)) {
      Nv2Mode = Arg + 4;
      if (strcmp (Nv2Mode, "off") && strcmp (Nv2Mode, "armed") &&
          strcmp (Nv2Mode, "supported") && strcmp (Nv2Mode, "bad-ack"))
      {
        fprintf (stderr, "unknown nv2 mode %s\n", Nv2Mode);
        return 2;
      }
    }
    else if (!strncmp (Arg, "soc-tables=", 11)) {
      if (!LoadTableFile (Arg + 11, SocTables, SocTableSizes, &SocTableCount)) return 2;
      SocTablesGiven = true;
    }
    else if (!strncmp (Arg, "reject=", 7)) snprintf (RejectOemTableId, sizeof (RejectOemTableId), "%-8.8s", Arg + 7);
    else if (!strncmp (Arg, "mtp=", 4)) { MtpPolicyPresent = true; MtpDisabled = (UINT32)strtoul (Arg + 4, NULL, 0); }
    else if (!strncmp (Arg, "usb=", 4)) UsbPolicy = Arg + 4;
    else if (!strncmp (Arg, "s0ix=", 5)) S0ixMode = Arg + 5;
    else if (!strncmp (Arg, "psci=", 5)) PsciMode = Arg + 5;
    else if (!strcmp (Arg, "no-chosen")) ChosenPresent = false;
    else if (!strncmp (Arg, "unified=", 8)) UnifiedMode = Arg + 8;
    else if (!strncmp (Arg, "gate=", 5)) HostPcd_PcdAppleJ813UnifiedDisplay = Arg[5] == '1';
    else if (!strcmp (Arg, "dcp=0")) DcpPresent = false;
    else if (!strcmp (Arg, "disp0=0")) Disp0Present = false;
    else if (!strncmp (Arg, "pool=", 5)) HostPcd_PcdAppleJ813GpuLocalPool = Arg[5] == '1';
    else if (!strncmp (Arg, "hobs=", 5)) { if (!LoadHobs (Arg + 5)) return 2; }
    else if (!strncmp (Arg, "gcd=", 4)) {
      FILE    *Gcd = fopen (Arg + 4, "rb");
      UINT64  Range[2];
      UINT32  Type;
      if (Gcd == NULL) return 2;
      while (fread (Range, 8, 2, Gcd) == 2 && fread (&Type, 4, 1, Gcd) == 1 &&
             GcdFromFileCount < sizeof (GcdFromFile) / sizeof (GcdFromFile[0])) {
        GcdFromFile[GcdFromFileCount++] = (EFI_GCD_MEMORY_SPACE_DESCRIPTOR){
          Range[0], Range[1], 0, 0, (EFI_GCD_MEMORY_TYPE)Type, NULL, NULL };
      }
      fclose (Gcd);
      GcdFileGiven = true;
    }
    else if (!strncmp (Arg, "region=", 7)) {
      char           *End;
      unsigned long  Region = strtoul (Arg + 7, &End, 0);
      if (Region > 5 || *End != ':') return 2;
      SgxBase[Region] = strtoull (End + 1, &End, 0);
      if (*End != ':') return 2;
      SgxSize[Region] = strtoull (End + 1, NULL, 0);
    }
    else { fprintf (stderr, "unknown flag %s\n", Arg); return 2; }
  }
  ReadLimit    = 4 * TableCount + 8;
  SocReadLimit = 4 * SocTableCount + 8;

  EFI_STATUS                     Lps0Status = EFI_NOT_FOUND;

  if (setjmp (AbortLoop) == 0) {
    Status = RunDeviceTableLoop (&AcpiTable, &FwVol, &FwVol2);
#ifdef HOST_HAS_LPS0_PUBLISHER
    if (Status != EFI_ABORTED) {
      Lps0Status = AuraInstallLps0Table (&AcpiTable);
    }
#endif
  } else {
    Outcome = "aborted";
  }
  for (unsigned Index = 0; Index < PoolCount; Index++) {
    Live += !Pool[Index].Freed;
  }

  printf ("{\"outcome\":\"%s\",\"loop_status\":\"%s\",\"lps0_status\":\"%s\",\"read_calls\":%u,\"allocations\":%u,"
          "\"live_allocations\":%u,\"marker_reads\":%u,\"static_gpu_seen\":%s,\"static_gpu_installed\":%s,"
          "\"nv2_hvc_calls\":%u,\"nv2_armed\":%s,\"use_madt_gic_v2m\":%s,"
          "\"soc_loop_ran\":%s,\"soc_loop_status\":\"%s\",\"soc_read_calls\":%u,\"installed\":[",
          Outcome, Outcome[0] == 'a' ? "aborted" : StatusName (Status), StatusName (Lps0Status),
          ReadCalls, PoolCount, Live, MarkerReads,
          LastStaticGpuTableSeen ? "true" : "false",
          LastStaticGpuTableInstalled ? "true" : "false",
          Nv2HvcCalls,
          LastNv2Armed ? "true" : "false",
          LastUseMadtGicV2m ? "true" : "false",
          SocLoopRan ? "true" : "false",
          Outcome[0] == 'a' ? "aborted" : StatusName (LastSocLoopStatus),
          SocReadCalls);
  for (unsigned Index = 0; Index < InstalledCount; Index++) {
    printf ("%s\"%s\"", Index ? "," : "", Installed[Index]);
  }
  printf ("],\"soc_installed\":[");
  for (unsigned Index = 0; Index < SocInstalledCount; Index++) {
    printf ("%s\"%s\"", Index ? "," : "", SocInstalled[Index]);
  }
  printf ("],\"violations\":[");
  for (unsigned Index = 0; Index < ViolationCount; Index++) {
    printf ("%s\"%s\"", Index ? "," : "", Violations[Index]);
  }
  printf ("],\"log\":[");
  for (unsigned Index = 0; Index < LogCount; Index++) {
    printf ("%s[%llu,\"%s\"]", Index ? "," : "", (unsigned long long)LogLevel[Index], LogText[Index]);
  }
  printf ("]}\n");
  return 0;
}
