/** @file
  T8140 PEI memory initialization wrapper.

  Copyright (c) 2026 Aurora Silicon.
  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#include <Library/T8140FamilyVirtualMemoryMapDefines.h>

#define MAX_VIRTUAL_MEMORY_MAP_DESCRIPTORS  9
#define APPLE_MEMINIT_SOC_NAME              "T8140"

#define APPLE_MEMINIT_MAP_MMIO_RANGES() \
  do { \
    MAP_DEVICE_RANGE (APPLE_CORE_SYSTEM_MMIO_RANGE_1_BASE, APPLE_CORE_SYSTEM_MMIO_RANGE_1_SIZE); \
    MAP_DEVICE_RANGE (APPLE_CORE_SYSTEM_MMIO_RANGE_2_BASE, APPLE_CORE_SYSTEM_MMIO_RANGE_2_SIZE); \
  } while (FALSE)

#include <Library/AppleMemoryInitPeiCommon.c.inc>
