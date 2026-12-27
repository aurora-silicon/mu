/** @file
  Read-only NTFS file reader for Aurora UEFI BIOS.

  Allows AuroraBios to load board-specific trackpad firmware directly from the
  user's existing Windows installation (\Windows\System32\drivers\tpmtfw.bin
  or any HIDF *.bin in \Windows\System32\drivers\) via EFI_BLOCK_IO_PROTOCOL
  without bundling or duplicating Apple firmware.

  Dual-compiled for AArch64 UEFI and host unit tests (AURORA_BIOS_HOST_TEST).

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#ifndef AURORA_NTFS_LIB_H_
#define AURORA_NTFS_LIB_H_

#ifdef AURORA_BIOS_HOST_TEST
#ifndef AURORA_BIOS_HOST_TYPES_DEFINED
#define AURORA_BIOS_HOST_TYPES_DEFINED
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
typedef uint8_t   UINT8;
typedef uint16_t  UINT16;
typedef uint32_t  UINT32;
typedef uint64_t  UINT64;
typedef int8_t    INT8;
typedef int16_t   INT16;
typedef int32_t   INT32;
typedef int64_t   INT64;
typedef size_t    UINTN;
typedef bool      BOOLEAN;
#define VOID      void
#ifndef TRUE
#define TRUE  true
#endif
#ifndef FALSE
#define FALSE false
#endif
#endif  // AURORA_BIOS_HOST_TYPES_DEFINED
#else
#include <Uefi.h>
#endif

typedef BOOLEAN (*AURORA_NTFS_READ_FN) (
  VOID    *Context,
  UINT64  ByteOffset,
  UINTN   Length,
  VOID    *OutBuffer
  );

// Read a specific file by backslash-separated ASCII path from an NTFS partition.
BOOLEAN
AuroraNtfsReadFile (
  AURORA_NTFS_READ_FN  ReadFn,
  VOID                 *Context,
  UINT64               PartitionSizeBytes,
  const char           *Path,
  UINT8                *OutBuffer,
  UINTN                MaxLength,
  UINTN                *OutLength
  );

// Scan a directory (e.g. "Windows\\System32\\drivers") for any .bin file whose
// first 4 bytes equal MagicLe32 (e.g. 0x46444948 = 'HIDF'), returning its full
// contents and matched filename.
BOOLEAN
AuroraNtfsFindMagicBinInDir (
  AURORA_NTFS_READ_FN  ReadFn,
  VOID                 *Context,
  UINT64               PartitionSizeBytes,
  const char           *DirPath,
  UINT32               MagicLe32,
  UINT8                *OutBuffer,
  UINTN                MaxLength,
  UINTN                *OutLength,
  char                 *MatchedNameOut,
  UINTN                MatchedNameCap
  );

// Opaque streaming read handle for multi-GiB files (e.g. Windows 7 .iso on NTFS).
typedef struct AURORA_NTFS_STREAM_S AURORA_NTFS_STREAM;

AURORA_NTFS_STREAM *
AuroraNtfsStreamOpen (
  AURORA_NTFS_READ_FN  ReadFn,
  VOID                 *Context,
  UINT64               PartitionSizeBytes,
  const char           *Path
  );

UINT64
AuroraNtfsStreamSize (
  const AURORA_NTFS_STREAM  *Stream
  );

BOOLEAN
AuroraNtfsStreamRead (
  const AURORA_NTFS_STREAM  *Stream,
  UINT64                    ByteOffset,
  UINTN                     Length,
  UINT8                     *OutBuffer
  );

VOID
AuroraNtfsStreamClose (
  AURORA_NTFS_STREAM  *Stream
  );

// List up to MaxEntries filenames ending with Ext (e.g. ".iso") in DirPath ("" or "ISOs").
UINT32
AuroraNtfsListExtInDir (
  AURORA_NTFS_READ_FN  ReadFn,
  VOID                 *Context,
  UINT64               PartitionSizeBytes,
  const char           *DirPath,
  const char           *Ext,
  char                 OutNames[][64],
  UINT32               MaxEntries
  );

#endif  // AURORA_NTFS_LIB_H_
