/* SPDX-License-Identifier: MIT */

#pragma once

#include <Uefi.h>
#include <Library/BaseMemoryLib.h>

typedef UINT8   uint8_t;
typedef UINT16  uint16_t;
typedef UINT32  uint32_t;
typedef UINT64  uint64_t;
typedef INT8    int8_t;
typedef INT16   int16_t;
typedef INT32   int32_t;
typedef INT64   int64_t;
typedef UINTN   size_t;

#ifndef UINT8_MAX
#define UINT8_MAX  MAX_UINT8
#endif
#ifndef UINT16_MAX
#define UINT16_MAX  MAX_UINT16
#endif
#ifndef UINT32_MAX
#define UINT32_MAX  MAX_UINT32
#endif
#ifndef UINT64_MAX
#define UINT64_MAX  MAX_UINT64
#endif

#ifndef memcpy
#define memcpy(Dest, Src, Len)  CopyMem ((Dest), (Src), (Len))
#endif
#ifndef memset
#define memset(Dest, Val, Len)  SetMem ((Dest), (Len), (Val))
#endif
#ifndef memcmp
#define memcmp(Left, Right, Len)  CompareMem ((Left), (Right), (Len))
#endif
