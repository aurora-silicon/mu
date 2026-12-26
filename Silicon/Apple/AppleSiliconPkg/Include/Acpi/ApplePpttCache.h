/** @file
  Shared Apple Silicon ACPI 6.4 PPTT (rev 3) cache topology helpers.

  MODELS THE UNIFIED M1-M6 + A18 PRO CACHE HIERARCHY

  Every Apple Silicon SoC uses private per-core split L1I/L1D caches (64-byte
  lines) backed by a unified L2 cache (128-byte lines) shared across a cluster
  or shared L2 domain. System-Level Cache (SLC) is a memory-side fabric cache
  shared with GPU/ANE rather than an architected CPU L3, so L2 terminates the
  CPU cache hierarchy.

  ACPI 6.4 / 6.5 PPTT SPEC INVARIANTS (Sections 5.2.29.1, 5.2.29.2, 5.2.29.4)
  ---------------------------------------------------------------------------
  1. All 8 Cache Type Structure flags (Size, NumberOfSets, Associativity,
     AllocationType, CacheType, WritePolicy, LineSize, CacheId) MUST be valid
     on AArch64 (PPTT rev 3), and Size == NumberOfSets * Associativity *
     LineSize.
  2. NextLevelOfCache ONLY chains caches private to the SAME Processor
     Hierarchy Node (Type 0). Because Apple Silicon has no core-private L2,
     per-core L1D and L1I structures MUST set NextLevelOfCache = 0; the
     cluster-shared L2 is attached to the parent Cluster (or shared-L2 domain)
     node via PrivateResources[0] with NextLevelOfCache = 0. Pointing
     L1.NextLevelOfCache to a cluster-owned L2 causes spec-compliant OS
     parsers (Windows kernel topology discovery and Linux drivers/acpi/pptt.c)
     to double-count L2 as both a private L2 and a phantom shared L3.
  3. Every Cache Type Structure carries a globally unique non-zero 32-bit
     CacheId (PPTT rev 3 requires CacheId != 0 when CacheIdValid == 1).
  4. Heterogeneous package/die nodes MUST clear IdenticalImplementation (0),
     while homogeneous clusters of identical cores set it to 1.

  HARDWARE PROVENANCE
  -------------------
  - L1 line size (64 B) and L2 line size (128 B): verified from live Apple
    Silicon CCSIDR_EL1 (L1I 0x203fe01a: 64B/4-way/512-set; L1D 0x700fe03a:
    64B/8-way/128-set; L2 0x71ffe07b: 128B/16-way/4096-set).
  - E-core / M-core L1: 128 KiB L1I (4-way, 512 sets, 64 B),
                        64 KiB L1D (8-way, 128 sets, 64 B).
  - P-core / Super L1:  192 KiB L1I (6-way, 512 sets, 64 B),
                        128 KiB L1D (8-way, 256 sets, 64 B).
  - Cluster L2 sizes: verified per SoC from Linux arch/arm64/boot/dts/apple,
    live hardware ADTs (j516c, j700, j873, T6050), and macOS sysctl perflevel.

  Copyright (c) 2026 Aurora Silicon
  SPDX-License-Identifier: BSD-2-Clause-Patent OR MIT
**/

#ifndef APPLE_PPTT_CACHE_H_
#define APPLE_PPTT_CACHE_H_

#include <IndustryStandard/Acpi64.h>
#include <Acpi/SgiAcpiHeader.h>

//
// Verified Apple Silicon cache line sizes (CCSIDR_EL1).
//
#define APPLE_L1_CACHE_LINE_SIZE         64U
#define APPLE_L2_CACHE_LINE_SIZE         128U

//
// Efficiency / mid-tier core (E-core / M-core) private L1 geometry.
// Applies to Icestorm, Blizzard, Sawtooth, Donan-E, Brava-E, Tahiti-E,
// M5 E/M cores, and M6 E/M cores.
//
#define APPLE_ECORE_L1I_SIZE             0x00020000U  // 128 KiB
#define APPLE_ECORE_L1I_SETS             512U
#define APPLE_ECORE_L1I_WAYS             4U
#define APPLE_ECORE_L1I_LINE_SIZE        APPLE_L1_CACHE_LINE_SIZE

#define APPLE_ECORE_L1D_SIZE             0x00010000U  // 64 KiB
#define APPLE_ECORE_L1D_SETS             128U
#define APPLE_ECORE_L1D_WAYS             8U
#define APPLE_ECORE_L1D_LINE_SIZE        APPLE_L1_CACHE_LINE_SIZE

//
// Performance / Super core (P-core) private L1 geometry.
// Applies to Firestorm, Avalanche, Everest, Donan-P, Brava-P, Tahiti-P,
// M5 Super cores, and M6 P cores.
//
#define APPLE_PCORE_L1I_SIZE             0x00030000U  // 192 KiB
#define APPLE_PCORE_L1I_SETS             512U
#define APPLE_PCORE_L1I_WAYS             6U
#define APPLE_PCORE_L1I_LINE_SIZE        APPLE_L1_CACHE_LINE_SIZE

#define APPLE_PCORE_L1D_SIZE             0x00020000U  // 128 KiB
#define APPLE_PCORE_L1D_SETS             256U
#define APPLE_PCORE_L1D_WAYS             8U
#define APPLE_PCORE_L1D_LINE_SIZE        APPLE_L1_CACHE_LINE_SIZE

//
// Shared cluster L2 geometry presets (unified, write-back, 128 B lines).
//
#define APPLE_L2_4MB_SIZE                0x00400000U  // 4 MiB (M1-M4/A18Pro E)
#define APPLE_L2_4MB_SETS                2048U
#define APPLE_L2_4MB_WAYS                16U

#define APPLE_L2_6MB_SIZE                0x00600000U  // 6 MiB (M5 base E)
#define APPLE_L2_6MB_SETS                4096U
#define APPLE_L2_6MB_WAYS                12U

#define APPLE_L2_8MB_SIZE                0x00800000U  // 8 MiB (M5 Pro/Max M, M6 E)
#define APPLE_L2_8MB_SETS                4096U
#define APPLE_L2_8MB_WAYS                16U

#define APPLE_L2_12MB_SIZE               0x00C00000U  // 12 MiB (M1/Pro/Max/Ultra P)
#define APPLE_L2_12MB_SETS               8192U
#define APPLE_L2_12MB_WAYS               12U

#define APPLE_L2_16MB_SIZE               0x01000000U  // 16 MiB (M2-M5/A18Pro P)
#define APPLE_L2_16MB_SETS               8192U
#define APPLE_L2_16MB_WAYS               16U

#define APPLE_L2_20MB_SIZE               0x01400000U  // 20 MiB (M6 shared P+M)
#define APPLE_L2_20MB_SETS               8192U
#define APPLE_L2_20MB_WAYS               20U

STATIC_ASSERT (
  APPLE_ECORE_L1I_SIZE == (APPLE_ECORE_L1I_SETS * APPLE_ECORE_L1I_WAYS * APPLE_ECORE_L1I_LINE_SIZE),
  "E-core L1I geometry mismatch"
  );
STATIC_ASSERT (
  APPLE_ECORE_L1D_SIZE == (APPLE_ECORE_L1D_SETS * APPLE_ECORE_L1D_WAYS * APPLE_ECORE_L1D_LINE_SIZE),
  "E-core L1D geometry mismatch"
  );
STATIC_ASSERT (
  APPLE_PCORE_L1I_SIZE == (APPLE_PCORE_L1I_SETS * APPLE_PCORE_L1I_WAYS * APPLE_PCORE_L1I_LINE_SIZE),
  "P-core L1I geometry mismatch"
  );
STATIC_ASSERT (
  APPLE_PCORE_L1D_SIZE == (APPLE_PCORE_L1D_SETS * APPLE_PCORE_L1D_WAYS * APPLE_PCORE_L1D_LINE_SIZE),
  "P-core L1D geometry mismatch"
  );
STATIC_ASSERT (
  APPLE_L2_4MB_SIZE == (APPLE_L2_4MB_SETS * APPLE_L2_4MB_WAYS * APPLE_L2_CACHE_LINE_SIZE),
  "4 MiB L2 geometry mismatch"
  );
STATIC_ASSERT (
  APPLE_L2_6MB_SIZE == (APPLE_L2_6MB_SETS * APPLE_L2_6MB_WAYS * APPLE_L2_CACHE_LINE_SIZE),
  "6 MiB L2 geometry mismatch"
  );
STATIC_ASSERT (
  APPLE_L2_8MB_SIZE == (APPLE_L2_8MB_SETS * APPLE_L2_8MB_WAYS * APPLE_L2_CACHE_LINE_SIZE),
  "8 MiB L2 geometry mismatch"
  );
STATIC_ASSERT (
  APPLE_L2_12MB_SIZE == (APPLE_L2_12MB_SETS * APPLE_L2_12MB_WAYS * APPLE_L2_CACHE_LINE_SIZE),
  "12 MiB L2 geometry mismatch"
  );
STATIC_ASSERT (
  APPLE_L2_16MB_SIZE == (APPLE_L2_16MB_SETS * APPLE_L2_16MB_WAYS * APPLE_L2_CACHE_LINE_SIZE),
  "16 MiB L2 geometry mismatch"
  );
STATIC_ASSERT (
  APPLE_L2_20MB_SIZE == (APPLE_L2_20MB_SETS * APPLE_L2_20MB_WAYS * APPLE_L2_CACHE_LINE_SIZE),
  "20 MiB L2 geometry mismatch"
  );

//
// Processor Hierarchy Node (Type 0) flags for heterogeneous Apple Silicon SoCs.
// Package/die and heterogeneous shared-cache containers MUST clear
// IdenticalImplementation; homogeneous clusters set it to 1.
// All Reserved bitfields are initialized explicitly for -Wextra cleanliness.
//
#define APPLE_PPTT_PACKAGE_FLAGS                                               \
  {                                                                            \
    EFI_ACPI_6_4_PPTT_PACKAGE_PHYSICAL,                                        \
    EFI_ACPI_6_4_PPTT_PROCESSOR_ID_INVALID,                                    \
    EFI_ACPI_6_4_PPTT_PROCESSOR_IS_NOT_THREAD,                                 \
    EFI_ACPI_6_4_PPTT_NODE_IS_NOT_LEAF,                                        \
    EFI_ACPI_6_4_PPTT_IMPLEMENTATION_NOT_IDENTICAL,                            \
    0                                                                          \
  }

#define APPLE_PPTT_PACKAGE_ID_VALID_FLAGS                                      \
  {                                                                            \
    EFI_ACPI_6_4_PPTT_PACKAGE_PHYSICAL,                                        \
    EFI_ACPI_6_4_PPTT_PROCESSOR_ID_VALID,                                      \
    EFI_ACPI_6_4_PPTT_PROCESSOR_IS_NOT_THREAD,                                 \
    EFI_ACPI_6_4_PPTT_NODE_IS_NOT_LEAF,                                        \
    EFI_ACPI_6_4_PPTT_IMPLEMENTATION_NOT_IDENTICAL,                            \
    0                                                                          \
  }

#define APPLE_PPTT_SHARED_DOMAIN_FLAGS                                         \
  {                                                                            \
    EFI_ACPI_6_4_PPTT_PACKAGE_NOT_PHYSICAL,                                    \
    EFI_ACPI_6_4_PPTT_PROCESSOR_ID_INVALID,                                    \
    EFI_ACPI_6_4_PPTT_PROCESSOR_IS_NOT_THREAD,                                 \
    EFI_ACPI_6_4_PPTT_NODE_IS_NOT_LEAF,                                        \
    EFI_ACPI_6_4_PPTT_IMPLEMENTATION_NOT_IDENTICAL,                            \
    0                                                                          \
  }

#define APPLE_PPTT_CLUSTER_FLAGS                                               \
  {                                                                            \
    EFI_ACPI_6_4_PPTT_PACKAGE_NOT_PHYSICAL,                                    \
    EFI_ACPI_6_4_PPTT_PROCESSOR_ID_VALID,                                      \
    EFI_ACPI_6_4_PPTT_PROCESSOR_IS_NOT_THREAD,                                 \
    EFI_ACPI_6_4_PPTT_NODE_IS_NOT_LEAF,                                        \
    EFI_ACPI_6_4_PPTT_IMPLEMENTATION_IDENTICAL,                                \
    0                                                                          \
  }

#define APPLE_PPTT_CORE_FLAGS                                                  \
  {                                                                            \
    EFI_ACPI_6_4_PPTT_PACKAGE_NOT_PHYSICAL,                                    \
    EFI_ACPI_6_4_PPTT_PROCESSOR_ID_VALID,                                      \
    EFI_ACPI_6_4_PPTT_PROCESSOR_IS_NOT_THREAD,                                 \
    EFI_ACPI_6_4_PPTT_NODE_IS_LEAF,                                            \
    EFI_ACPI_6_4_PPTT_IMPLEMENTATION_NOT_IDENTICAL,                            \
    0                                                                          \
  }

#define APPLE_PPTT_CACHE_FLAGS                                                 \
  {                                                                            \
    EFI_ACPI_6_4_PPTT_CACHE_SIZE_VALID,                                        \
    EFI_ACPI_6_4_PPTT_NUMBER_OF_SETS_VALID,                                    \
    EFI_ACPI_6_4_PPTT_ASSOCIATIVITY_VALID,                                     \
    EFI_ACPI_6_4_PPTT_ALLOCATION_TYPE_VALID,                                   \
    EFI_ACPI_6_4_PPTT_CACHE_TYPE_VALID,                                        \
    EFI_ACPI_6_4_PPTT_WRITE_POLICY_VALID,                                      \
    EFI_ACPI_6_4_PPTT_LINE_SIZE_VALID,                                         \
    EFI_ACPI_6_4_PPTT_CACHE_ID_VALID,                                          \
    0                                                                          \
  }

//
// Exact byte length of a Type 0 Processor Hierarchy Node with PrivResCount
// entries in its trailing PrivateResources[] array.
//
#define APPLE_PPTT_PROC_NODE_LENGTH(PrivResCount)                              \
  ((UINT8)(sizeof (EFI_ACPI_6_4_PPTT_STRUCTURE_PROCESSOR) +                    \
           ((PrivResCount) * sizeof (UINT32))))

//
// Unique non-zero 32-bit CacheId (PPTT rev 3).
// CacheType is L1DataCache (1), L1InstructionCache (2), or L2Cache (3), so
// bits [3:0] are always non-zero and cluster L2 (CoreId=0, Type=3) never
// collides with core 0's L1D/L1I (CoreId=0, Type=1/2).
//
#define APPLE_PPTT_CACHE_ID(DieId, ClusterId, CoreId, CacheType)               \
  RD_PPTT_CACHE_ID ((DieId), (ClusterId), (CoreId), (CacheType))

//
// Packed core sub-unit: Type 0 leaf processor node + 2 private resource
// offsets + private L1D and L1I Type 1 cache structures.
//
#pragma pack (1)
typedef struct {
  EFI_ACPI_6_4_PPTT_STRUCTURE_PROCESSOR  Core;
  UINT32                                 PrivateResources[2];
  EFI_ACPI_6_4_PPTT_STRUCTURE_CACHE      L1D;
  EFI_ACPI_6_4_PPTT_STRUCTURE_CACHE      L1I;
} APPLE_PPTT_CORE;
#pragma pack ()

STATIC_ASSERT (
  sizeof (EFI_ACPI_6_4_PPTT_STRUCTURE_PROCESSOR) == 20U,
  "ACPI 6.4 PPTT processor node header must be 20 bytes"
  );
STATIC_ASSERT (
  sizeof (EFI_ACPI_6_4_PPTT_STRUCTURE_CACHE) == 28U,
  "ACPI 6.4 PPTT rev 3 cache structure must be 28 bytes"
  );
STATIC_ASSERT (
  sizeof (APPLE_PPTT_CORE) == (20U + (2U * 4U) + (2U * 28U)),
  "APPLE_PPTT_CORE must be packed without padding (84 bytes)"
  );

//
// Generic Type 1 Cache Structure initializer with all 8 ACPI 6.4 rev 3 validity
// flags set. Attributes are passed as scalar fields (AllocationType, CacheType,
// WritePolicy) rather than brace-enclosed aggregates so nested macro expansion
// never splits commas across arguments.
//
#define APPLE_PPTT_CACHE_INIT(NextLevelOfCache, Size, Sets, Ways,              \
  AllocType, CacheTypeAttr, WritePolicy, LineSize, CacheId)                    \
  {                                                                            \
    EFI_ACPI_6_4_PPTT_TYPE_CACHE,                                              \
    sizeof (EFI_ACPI_6_4_PPTT_STRUCTURE_CACHE),                                \
    {                                                                          \
      EFI_ACPI_RESERVED_BYTE,                                                  \
      EFI_ACPI_RESERVED_BYTE                                                   \
    },                                                                         \
    APPLE_PPTT_CACHE_FLAGS,                                                    \
    (NextLevelOfCache),                                                        \
    (Size),                                                                    \
    (Sets),                                                                    \
    (Ways),                                                                    \
    {                                                                          \
      (AllocType),                                                             \
      (CacheTypeAttr),                                                         \
      (WritePolicy),                                                           \
      0                                                                        \
    },                                                                         \
    (LineSize),                                                                \
    (CacheId)                                                                  \
  }

//
// Per-core private L1D / L1I cache initializers.
// NextLevelOfCache is 0 per ACPI 6.4 Section 5.2.29.2 because L2 is owned by
// the parent Cluster (or shared-L2 domain) node rather than private to the core.
//
#define APPLE_PPTT_ECORE_L1D_INIT(DieId, ClusterId, CoreId)                    \
  APPLE_PPTT_CACHE_INIT (                                                      \
    0,                                                                         \
    APPLE_ECORE_L1D_SIZE,                                                      \
    APPLE_ECORE_L1D_SETS,                                                      \
    APPLE_ECORE_L1D_WAYS,                                                      \
    EFI_ACPI_6_4_CACHE_ATTRIBUTES_ALLOCATION_READ_WRITE,                       \
    EFI_ACPI_6_4_CACHE_ATTRIBUTES_CACHE_TYPE_DATA,                             \
    EFI_ACPI_6_4_CACHE_ATTRIBUTES_WRITE_POLICY_WRITE_BACK,                     \
    APPLE_ECORE_L1D_LINE_SIZE,                                                 \
    APPLE_PPTT_CACHE_ID ((DieId), (ClusterId), (CoreId), L1DataCache)          \
    )

#define APPLE_PPTT_ECORE_L1I_INIT(DieId, ClusterId, CoreId)                    \
  APPLE_PPTT_CACHE_INIT (                                                      \
    0,                                                                         \
    APPLE_ECORE_L1I_SIZE,                                                      \
    APPLE_ECORE_L1I_SETS,                                                      \
    APPLE_ECORE_L1I_WAYS,                                                      \
    EFI_ACPI_6_4_CACHE_ATTRIBUTES_ALLOCATION_READ,                             \
    EFI_ACPI_6_4_CACHE_ATTRIBUTES_CACHE_TYPE_INSTRUCTION,                      \
    EFI_ACPI_6_4_CACHE_ATTRIBUTES_WRITE_POLICY_WRITE_BACK,                     \
    APPLE_ECORE_L1I_LINE_SIZE,                                                 \
    APPLE_PPTT_CACHE_ID ((DieId), (ClusterId), (CoreId), L1InstructionCache)   \
    )

#define APPLE_PPTT_PCORE_L1D_INIT(DieId, ClusterId, CoreId)                    \
  APPLE_PPTT_CACHE_INIT (                                                      \
    0,                                                                         \
    APPLE_PCORE_L1D_SIZE,                                                      \
    APPLE_PCORE_L1D_SETS,                                                      \
    APPLE_PCORE_L1D_WAYS,                                                      \
    EFI_ACPI_6_4_CACHE_ATTRIBUTES_ALLOCATION_READ_WRITE,                       \
    EFI_ACPI_6_4_CACHE_ATTRIBUTES_CACHE_TYPE_DATA,                             \
    EFI_ACPI_6_4_CACHE_ATTRIBUTES_WRITE_POLICY_WRITE_BACK,                     \
    APPLE_PCORE_L1D_LINE_SIZE,                                                 \
    APPLE_PPTT_CACHE_ID ((DieId), (ClusterId), (CoreId), L1DataCache)          \
    )

#define APPLE_PPTT_PCORE_L1I_INIT(DieId, ClusterId, CoreId)                    \
  APPLE_PPTT_CACHE_INIT (                                                      \
    0,                                                                         \
    APPLE_PCORE_L1I_SIZE,                                                      \
    APPLE_PCORE_L1I_SETS,                                                      \
    APPLE_PCORE_L1I_WAYS,                                                      \
    EFI_ACPI_6_4_CACHE_ATTRIBUTES_ALLOCATION_READ,                             \
    EFI_ACPI_6_4_CACHE_ATTRIBUTES_CACHE_TYPE_INSTRUCTION,                      \
    EFI_ACPI_6_4_CACHE_ATTRIBUTES_WRITE_POLICY_WRITE_BACK,                     \
    APPLE_PCORE_L1I_LINE_SIZE,                                                 \
    APPLE_PPTT_CACHE_ID ((DieId), (ClusterId), (CoreId), L1InstructionCache)   \
    )

//
// Shared cluster L2 cache initializers (unified, write-back, 128 B line size).
//
#define APPLE_PPTT_L2_INIT(DieId, ClusterId, Size, Sets, Ways)                 \
  APPLE_PPTT_CACHE_INIT (                                                      \
    0,                                                                         \
    (Size),                                                                    \
    (Sets),                                                                    \
    (Ways),                                                                    \
    EFI_ACPI_6_4_CACHE_ATTRIBUTES_ALLOCATION_READ_WRITE,                       \
    EFI_ACPI_6_4_CACHE_ATTRIBUTES_CACHE_TYPE_UNIFIED,                          \
    EFI_ACPI_6_4_CACHE_ATTRIBUTES_WRITE_POLICY_WRITE_BACK,                     \
    APPLE_L2_CACHE_LINE_SIZE,                                                  \
    APPLE_PPTT_CACHE_ID ((DieId), (ClusterId), 0, L2Cache)                     \
    )

#define APPLE_PPTT_L2_4MB_INIT(DieId, ClusterId)                               \
  APPLE_PPTT_L2_INIT ((DieId), (ClusterId), APPLE_L2_4MB_SIZE,                 \
    APPLE_L2_4MB_SETS, APPLE_L2_4MB_WAYS)

#define APPLE_PPTT_L2_6MB_INIT(DieId, ClusterId)                               \
  APPLE_PPTT_L2_INIT ((DieId), (ClusterId), APPLE_L2_6MB_SIZE,                 \
    APPLE_L2_6MB_SETS, APPLE_L2_6MB_WAYS)

#define APPLE_PPTT_L2_8MB_INIT(DieId, ClusterId)                               \
  APPLE_PPTT_L2_INIT ((DieId), (ClusterId), APPLE_L2_8MB_SIZE,                 \
    APPLE_L2_8MB_SETS, APPLE_L2_8MB_WAYS)

#define APPLE_PPTT_L2_12MB_INIT(DieId, ClusterId)                              \
  APPLE_PPTT_L2_INIT ((DieId), (ClusterId), APPLE_L2_12MB_SIZE,                \
    APPLE_L2_12MB_SETS, APPLE_L2_12MB_WAYS)

#define APPLE_PPTT_L2_16MB_INIT(DieId, ClusterId)                              \
  APPLE_PPTT_L2_INIT ((DieId), (ClusterId), APPLE_L2_16MB_SIZE,                \
    APPLE_L2_16MB_SETS, APPLE_L2_16MB_WAYS)

#define APPLE_PPTT_L2_20MB_INIT(DieId, ClusterId)                              \
  APPLE_PPTT_L2_INIT ((DieId), (ClusterId), APPLE_L2_20MB_SIZE,                \
    APPLE_L2_20MB_SETS, APPLE_L2_20MB_WAYS)

//
// Complete APPLE_PPTT_CORE initializers binding the core Type 0 node to its
// parent cluster and its own private L1D/L1I Type 1 structures.
//
#define APPLE_PPTT_ECORE_INIT(TableType, ParentField, CoreField, AcpiUid,      \
  DieId, ClusterId, CoreId)                                                    \
  {                                                                            \
    EFI_ACPI_6_4_PPTT_STRUCTURE_PROCESSOR_INIT (                               \
      APPLE_PPTT_PROC_NODE_LENGTH (2),                                         \
      APPLE_PPTT_CORE_FLAGS,                                                   \
      OFFSET_OF (TableType, ParentField),                                      \
      (AcpiUid),                                                               \
      2                                                                        \
      ),                                                                       \
    {                                                                          \
      OFFSET_OF (TableType, CoreField.L1D),                                    \
      OFFSET_OF (TableType, CoreField.L1I)                                     \
    },                                                                         \
    APPLE_PPTT_ECORE_L1D_INIT ((DieId), (ClusterId), (CoreId)),                \
    APPLE_PPTT_ECORE_L1I_INIT ((DieId), (ClusterId), (CoreId))                 \
  }

#define APPLE_PPTT_MCORE_INIT(TableType, ParentField, CoreField, AcpiUid,      \
  DieId, ClusterId, CoreId)                                                    \
  APPLE_PPTT_ECORE_INIT (                                                      \
    TableType,                                                                 \
    ParentField,                                                               \
    CoreField,                                                                 \
    (AcpiUid),                                                                 \
    (DieId),                                                                   \
    (ClusterId),                                                               \
    (CoreId)                                                                   \
    )

#define APPLE_PPTT_PCORE_INIT(TableType, ParentField, CoreField, AcpiUid,      \
  DieId, ClusterId, CoreId)                                                    \
  {                                                                            \
    EFI_ACPI_6_4_PPTT_STRUCTURE_PROCESSOR_INIT (                               \
      APPLE_PPTT_PROC_NODE_LENGTH (2),                                         \
      APPLE_PPTT_CORE_FLAGS,                                                   \
      OFFSET_OF (TableType, ParentField),                                      \
      (AcpiUid),                                                               \
      2                                                                        \
      ),                                                                       \
    {                                                                          \
      OFFSET_OF (TableType, CoreField.L1D),                                    \
      OFFSET_OF (TableType, CoreField.L1I)                                     \
    },                                                                         \
    APPLE_PPTT_PCORE_L1D_INIT ((DieId), (ClusterId), (CoreId)),                \
    APPLE_PPTT_PCORE_L1I_INIT ((DieId), (ClusterId), (CoreId))                 \
  }

#endif /* APPLE_PPTT_CACHE_H_ */
