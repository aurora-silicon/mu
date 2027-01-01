/* SPDX-License-Identifier: MIT
 * Shared 2D/Quad/Blur8 GPU offload wire ABI for Glass7.
 *
 * Consumed identically by:
 *   - Windows 7 WDDM UMD/KMD (MSVC / clang-cl, including -mno-sse kernel mode)
 *   - Freestanding ARM64 UEFI G15C compute submitter (zero float / zero _fltused)
 *   - Offline Mesa AGX3B compute shaders (g7_2d_*.comp)
 *   - macOS host Metal 2D backend (tools/console/g7_2d.metal + accel2d.inc)
 *
 * All wire floating-point values are transported as raw IEEE-754 binary32
 * uint32_t bit patterns (*_bits) so freestanding ARM64 and -mno-sse kernel
 * code never emit FP instructions or reference _fltused while preserving
 * bit-exact NaN/Inf rejection and cross-backend determinism.
 */
#ifndef G7_ACCEL2D_ABI_H
#define G7_ACCEL2D_ABI_H

#if defined(__METAL_VERSION__)
#include <metal_stdlib>
#elif defined(_KERNEL_MODE) && defined(_MSC_VER) && !defined(__clang__)
typedef signed char        int8_t;
typedef unsigned char      uint8_t;
typedef short              int16_t;
typedef unsigned short     uint16_t;
typedef int                int32_t;
typedef unsigned int       uint32_t;
typedef long long          int64_t;
typedef unsigned long long uint64_t;
#else
#include <stddef.h>
#include <stdint.h>
#endif

#if defined(__METAL_VERSION__)
#define G7_2D_STATIC_ASSERT(cond, msg) static_assert((cond), msg)
#elif defined(__cplusplus)
#define G7_2D_STATIC_ASSERT(cond, msg) static_assert((cond), msg)
#else
#define G7_2D_STATIC_ASSERT(cond, msg) _Static_assert((cond), msg)
#endif

#if defined(__cplusplus) && !defined(__METAL_VERSION__)
extern "C" {
#endif

/* ---- BAR2 Register Map (+0x610..+0x63C) ----------------------------------
 * Disjoint from WDDM IRQ/Fence (+0x600..+0x60C) and Triangle V3 (+0x640+). */

#define G7_2D_ID               0x47373244u /* 'G72D' */
#define G7_2D_ABI_VERSION      1u

#define G7_2D_REG_BASE         0x610u /* RO: G7_2D_ID when enabled, else 0 */
#define G7_2D_REG_CAPS         0x614u /* RO: G7_2D_CAP_* bitmask */
#define G7_2D_REG_STATUS       0x618u /* RO: G7_2D_STATUS_* */
#define G7_2D_REG_DESC_LO      0x61Cu /* RW: 64 KiB desc page GPA [31:0] */
#define G7_2D_REG_DESC_HI      0x620u /* RW: 64 KiB desc page GPA [63:32] */
#define G7_2D_REG_SUBMIT_SEQ   0x624u /* RW: write done_seq+1 to kick; RO: last submitted */
#define G7_2D_REG_DONE_SEQ     0x628u /* RO: last retired batch sequence */
#define G7_2D_REG_LAST_ERR     0x62Cu /* RO: last G7_2D_ERR_* code */
#define G7_2D_REG_SYNC_OP      0x630u /* RW: G7_2D_SYNC_* doorbell */
#define G7_2D_REG_SYNC_ARG     0x634u /* RW: surf_id argument for SYNC_OP */
#define G7_2D_REG_POOL_MB      0x638u /* RO: GPU surface pool size in MiB */
#define G7_2D_REG_RESERVED     0x63Cu /* RO: reserved (0) */
#define G7_2D_REG_END          0x63Cu

G7_2D_STATIC_ASSERT(G7_2D_REG_BASE == 0x610u, "accel2d BAR2 base must be 0x610");
G7_2D_STATIC_ASSERT(G7_2D_REG_END == 0x63Cu, "accel2d BAR2 end must be 0x63C");
G7_2D_STATIC_ASSERT(G7_2D_REG_BASE > 0x60Cu, "accel2d must not overlap WDDM IRQ regs");
G7_2D_STATIC_ASSERT(G7_2D_REG_END < 0x640u, "accel2d must not overlap Triangle V3 regs");

/* Capabilities (G7_2D_REG_CAPS) */
#define G7_2D_CAP_BLT          (1u << 0)
#define G7_2D_CAP_QUAD2D       (1u << 1)
#define G7_2D_CAP_BLUR8        (1u << 2)
#define G7_2D_CAP_SYNC         (1u << 3)
#define G7_2D_CAP_VER_SHIFT    8u
#define G7_2D_CAP_VER_MASK     (0xFFu << 8)
#define G7_2D_CAP_BACKEND_METAL (1u << 16)
#define G7_2D_CAP_BACKEND_G15C  (1u << 17)
#define G7_2D_CAPS_CORE        (G7_2D_CAP_BLT | G7_2D_CAP_QUAD2D | G7_2D_CAP_BLUR8 | \
                                G7_2D_CAP_SYNC | (G7_2D_ABI_VERSION << G7_2D_CAP_VER_SHIFT))

/* Engine status (G7_2D_REG_STATUS) */
#define G7_2D_STATUS_DISABLED  0u
#define G7_2D_STATUS_IDLE      1u
#define G7_2D_STATUS_PENDING   2u
#define G7_2D_STATUS_BUSY      3u
#define G7_2D_STATUS_READY     4u
#define G7_2D_STATUS_FAULT     5u

/* Sync doorbell opcodes (G7_2D_REG_SYNC_OP) */
#define G7_2D_SYNC_NOP         0u
#define G7_2D_SYNC_TO_CPU      1u /* Readback gpu_dirty surface SYNC_ARG -> guest RAM */
#define G7_2D_SYNC_FROM_CPU    2u /* Mark surface SYNC_ARG cpu_dirty */
#define G7_2D_SYNC_UNREGISTER  3u /* Evict/drop surface SYNC_ARG without readback */
#define G7_2D_SYNC_FLUSH_ALL   4u /* Readback all gpu_dirty surfaces -> guest RAM */
#define G7_2D_SYNC_REGISTER    5u /* Process surf table in DESC_PAGE with 0 ops */

/* Error codes (G7_2D_REG_LAST_ERR / negative API returns) */
#define G7_2D_OK               0u
#define G7_2D_ERR_ARGUMENT     1u
#define G7_2D_ERR_STATE        2u
#define G7_2D_ERR_BUSY         3u
#define G7_2D_ERR_BATCH        4u
#define G7_2D_ERR_SURFACE      5u
#define G7_2D_ERR_UNKNOWN_SURF 6u
#define G7_2D_ERR_OP           7u
#define G7_2D_ERR_BOUNDS       8u
#define G7_2D_ERR_FLOAT        9u
#define G7_2D_ERR_POOL_FULL    10u
#define G7_2D_ERR_SCRATCH_FULL 11u
#define G7_2D_ERR_GUEST_MEM    12u
#define G7_2D_ERR_CDM_OVERFLOW 13u
#define G7_2D_ERR_GPU_SUBMIT   14u
#define G7_2D_ERR_GPU_TIMEOUT  15u
#define G7_2D_ERR_GPU_FAULT    16u

/* ---- Limits & Pool Geometry --------------------------------------------- */

#define G7_2D_DESC_PAGE_BYTES  65536u
#define G7_2D_PAGE_SIZE        16384u            /* 16 KiB GPU UAT granule */
#define G7_2D_GUEST_PAGE_SIZE  4096u             /* 4 KiB x64 guest PFN granule */
#define G7_2D_POOL_BYTES       (64u * 1024u * 1024u)
#define G7_2D_POOL_MB          64u
#define G7_2D_SCRATCH_BYTES    (16u * 1024u * 1024u)
#define G7_2D_MAX_DIM          4096u
#define G7_2D_MAX_PITCH        16384u            /* bytes (4096 pixels * 4 B) */
#define G7_2D_MAX_SURF_BYTES   (16u * 1024u * 1024u)
#define G7_2D_MAX_SURF_PFNS    4097u             /* 16 MiB + 1 page for unaligned start */
#define G7_2D_MAX_SURFACES     64u
#define G7_2D_MAX_BATCH_OPS    256u
#define G7_2D_MAX_DISPATCHES   512u              /* 256 ops * 2 (with src==dst staging) */
#define G7_2D_GPU_DESC_STRIDE  512u
#define G7_2D_LOCAL_SIZE_X     8u
#define G7_2D_LOCAL_SIZE_Y     8u
#define G7_2D_LOCAL_SIZE_Z     1u

/* Surface formats */
#define G7_2D_FMT_X8R8G8B8     1u
#define G7_2D_FMT_A8R8G8B8     2u

/* Surface backing segments */
#define G7_2D_SEG_VRAM         1u /* Linear VRAM offset in pfn_offset */
#define G7_2D_SEG_APERTURE     2u /* VidMm Aperture: pfn_count 4 KiB PFNs at pfn_offset */

/* Surface flags */
#define G7_2D_SURF_FLAG_CPU_DIRTY   (1u << 0)
#define G7_2D_SURF_FLAG_KEEP_GPU    (1u << 1)
#define G7_2D_SURF_FLAG_SYNC_AFTER  (1u << 2)
#define G7_2D_SURF_FLAGS_VALID      (G7_2D_SURF_FLAG_CPU_DIRTY | \
                                     G7_2D_SURF_FLAG_KEEP_GPU | \
                                     G7_2D_SURF_FLAG_SYNC_AFTER)

/* Batch flags */
#define G7_2D_BATCH_FLAG_SYNC_DST_AFTER (1u << 0)
#define G7_2D_BATCH_FLAGS_VALID         (G7_2D_BATCH_FLAG_SYNC_DST_AFTER)

/* Opcodes */
#define G7_2D_OP_BLT           1u
#define G7_2D_OP_QUAD2D        2u
#define G7_2D_OP_BLUR8         3u

/* BLT flags */
#define G7_2D_BLT_LINEAR       (1u << 0)
#define G7_2D_BLT_MIRROR_X     (1u << 1)
#define G7_2D_BLT_MIRROR_Y     (1u << 2)
#define G7_2D_BLT_SRC_XRGB     (1u << 3)
#define G7_2D_BLT_DST_XRGB     (1u << 4)
#define G7_2D_BLT_FORCE_OPAQUE (1u << 5)
#define G7_2D_BLT_FLAGS_VALID  0x3Fu

/* QUAD2D flags & enums */
#define G7_2D_QUAD_IS_RECT     (1u << 0)
#define G7_2D_QUAD_SRC_XRGB    (1u << 1)
#define G7_2D_QUAD_DST_XRGB    (1u << 2)
#define G7_2D_QUAD_FLAGS_VALID 0x07u

#define G7_2D_QUAD_MODE_SOLID   0u
#define G7_2D_QUAD_MODE_TEX     1u
#define G7_2D_QUAD_MODE_TEX_MUL 2u

#define G7_2D_FILTER_POINT     0u
#define G7_2D_FILTER_LINEAR    1u

#define G7_2D_ADDR_CLAMP       0u
#define G7_2D_ADDR_WRAP        1u

#define G7_2D_BLEND_OPAQUE     0u
#define G7_2D_BLEND_PREMUL     1u
#define G7_2D_BLEND_STRAIGHT   2u

/* BLUR8 flags */
#define G7_2D_BLUR_SRC_XRGB    (1u << 0)
#define G7_2D_BLUR_DST_XRGB    (1u << 1)
#define G7_2D_BLUR_ADDR_U_WRAP (1u << 2)
#define G7_2D_BLUR_ADDR_V_WRAP (1u << 3)
#define G7_2D_BLUR_FLAGS_VALID 0x0Fu

/* ---- Shared Wire Structures (Guest <-> Host/Firmware 64 KiB Desc Page) --- */

typedef struct G7_2D_RECT {
    int32_t left;
    int32_t top;
    int32_t right;
    int32_t bottom;
} G7_2D_RECT;

typedef struct G7_2D_SURF_DESC {
    uint32_t surf_id;      /* Non-zero unique handle */
    uint32_t width;        /* 1..G7_2D_MAX_DIM pixels */
    uint32_t height;       /* 1..G7_2D_MAX_DIM pixels */
    uint32_t pitch;        /* Row stride in bytes (>= width*4, multiple of 4, <= 16384) */
    uint32_t format;       /* G7_2D_FMT_X8R8G8B8 or G7_2D_FMT_A8R8G8B8 */
    uint32_t seg;          /* G7_2D_SEG_VRAM (1) or G7_2D_SEG_APERTURE (2) */
    uint32_t pfn_count;    /* Number of 4 KiB PFNs covering byte_offset + height*pitch */
    uint32_t pfn_offset;   /* Byte offset into 64 KiB desc page (Aperture) or VRAM offset (VRAM) */
    uint32_t flags;        /* G7_2D_SURF_FLAG_* */
    uint32_t byte_offset;  /* Offset inside first 4 KiB page (0..4092, 4-byte aligned) */
    uint32_t reserved[2];  /* Must be 0 */
} G7_2D_SURF_DESC;

typedef struct G7_2D_BATCH {
    uint32_t magic;            /* G7_2D_ID */
    uint32_t abi_version;      /* G7_2D_ABI_VERSION */
    uint32_t seq;              /* Monotonic sequence number */
    uint32_t flags;            /* G7_2D_BATCH_FLAG_* */
    uint32_t surf_count;       /* 0..G7_2D_MAX_SURFACES */
    uint32_t surf_offset;      /* 8-byte aligned offset of G7_2D_SURF_DESC[surf_count] */
    uint32_t op_count;         /* 0..G7_2D_MAX_BATCH_OPS */
    uint32_t op_offset;        /* 16-byte aligned offset of packed G7_2D_CMD_* stream */
    uint32_t op_bytes;         /* 16-byte aligned total byte length of packed op stream */
    uint32_t pfn_table_offset; /* 4-byte aligned offset of uint32_t PFN table */
    uint32_t pfn_table_count;  /* Entry count of uint32_t PFN table */
    uint32_t total_bytes;      /* <= G7_2D_DESC_PAGE_BYTES */
    uint32_t reserved[4];      /* Must be 0 */
} G7_2D_BATCH;

typedef struct G7_2D_OP_HDR {
    uint16_t opcode;      /* G7_2D_OP_* */
    uint16_t size_bytes;  /* Exact sizeof(G7_2D_CMD_*) */
    uint32_t flags;       /* Op-specific flags */
    uint32_t src_surf_id; /* Source surface ID (0 allowed only for QUAD2D SOLID) */
    uint32_t dst_surf_id; /* Destination surface ID (non-zero) */
} G7_2D_OP_HDR;

typedef struct G7_2D_CMD_BLT {
    G7_2D_OP_HDR hdr;
    G7_2D_RECT   src_rect;
    G7_2D_RECT   dst_rect;
    G7_2D_RECT   clip_rect;
} G7_2D_CMD_BLT;

/* When G7_2D_QUAD_IS_RECT is set:
 *   v0 = top-left  (x0, y0, u0, v0)
 *   v1 = top-right (x1, y0, u1, v0) with x1 > x0
 *   v2 = bot-left  (x0, y1, u0, v1) with y1 > y0
 * Otherwise v0, v1, v2 are an arbitrary affine 2D triangle in D3D9 pixel-center
 * coordinates (pixel center at integer (px, py)). */
typedef struct G7_2D_CMD_QUAD2D {
    G7_2D_OP_HDR hdr;
    G7_2D_RECT   clip_rect;
    uint32_t     v0_bits[4];  /* IEEE-754 f32 bits: {x, y, u, v} */
    uint32_t     v1_bits[4];  /* IEEE-754 f32 bits: {x, y, u, v} */
    uint32_t     v2_bits[4];  /* IEEE-754 f32 bits: {x, y, u, v} */
    uint32_t     const_argb;  /* SOLID mode ARGB */
    uint32_t     border_argb; /* Fallback border ARGB */
    uint16_t     mul_rgba[4]; /* Fixed 8.8 [mr, mg, mb, ma] in 0..256 */
    int32_t      force_a;     /* -1 (none) or 0..255 */
    uint8_t      mode;        /* G7_2D_QUAD_MODE_* */
    uint8_t      filter;      /* G7_2D_FILTER_* */
    uint8_t      addr_u;      /* G7_2D_ADDR_* */
    uint8_t      addr_v;      /* G7_2D_ADDR_* */
    uint8_t      blend;       /* G7_2D_BLEND_* */
    uint8_t      pad[3];      /* Must be 0 */
    uint32_t     reserved;    /* Must be 0 */
} G7_2D_CMD_QUAD2D;

typedef struct G7_2D_CMD_BLUR8 {
    G7_2D_OP_HDR hdr;
    G7_2D_RECT   dst_rect;
    G7_2D_RECT   clip_rect;
    uint32_t     uv_base_bits[2];        /* {u_base, v_base} at (dst_rect.left, dst_rect.top) */
    uint32_t     du_dx_bits;             /* du per +1 px in X */
    uint32_t     dv_dy_bits;             /* dv per +1 px in Y */
    uint32_t     du_dy_bits;             /* du per +1 px in Y (0 for separable) */
    uint32_t     dv_dx_bits;             /* dv per +1 px in X (0 for separable) */
    uint32_t     border_argb;            /* Fallback border ARGB */
    int32_t      force_a;                /* -1 (none) or 0..255 */
    uint8_t      blend;                  /* G7_2D_BLEND_* */
    uint8_t      pad[3];                 /* Must be 0 */
    uint32_t     reserved[3];            /* Must be 0 */
    uint32_t     tap_du_bits[8];         /* 8 tap U offsets */
    uint32_t     tap_dv_bits[8];         /* 8 tap V offsets */
    uint32_t     tap_weight_bits[8][4];  /* 8 tap RGBA float32 weights */
    uint32_t     const_add_bits[4];      /* RGBA float32 constant add/tint */
} G7_2D_CMD_BLUR8;

G7_2D_STATIC_ASSERT(sizeof(G7_2D_RECT) == 16u, "G7_2D_RECT must be 16 bytes");
G7_2D_STATIC_ASSERT(sizeof(G7_2D_SURF_DESC) == 48u, "G7_2D_SURF_DESC must be 48 bytes");
G7_2D_STATIC_ASSERT(sizeof(G7_2D_BATCH) == 64u, "G7_2D_BATCH must be 64 bytes");
G7_2D_STATIC_ASSERT(sizeof(G7_2D_OP_HDR) == 16u, "G7_2D_OP_HDR must be 16 bytes");
G7_2D_STATIC_ASSERT(sizeof(G7_2D_CMD_BLT) == 64u, "G7_2D_CMD_BLT must be 64 bytes");
G7_2D_STATIC_ASSERT(sizeof(G7_2D_CMD_QUAD2D) == 112u, "G7_2D_CMD_QUAD2D must be 112 bytes");
G7_2D_STATIC_ASSERT(sizeof(G7_2D_CMD_BLUR8) == 304u, "G7_2D_CMD_BLUR8 must be 304 bytes");

/* ---- GPU Kernel Descriptor ABI (1:1 identical across AGX3B & Metal) ------ */

typedef struct G7_2D_GPU_BLT_DESC {
    uint64_t self_va;       /* +0x00: GPU VA of this descriptor (loaded by G15C IOTO) */
    uint64_t src_va;        /* +0x08: Source surface GPU VA (G15C) */
    uint64_t dst_va;        /* +0x10: Destination surface GPU VA (G15C) */
    uint32_t src_w;         /* +0x18 */
    uint32_t src_h;         /* +0x1C */
    uint32_t src_pitch_px;  /* +0x20 */
    uint32_t dst_w;         /* +0x24 */
    uint32_t dst_h;         /* +0x28 */
    uint32_t dst_pitch_px;  /* +0x2C */
    int32_t  clip_x0;       /* +0x30: clamped dispatch origin X */
    int32_t  clip_y0;       /* +0x34: clamped dispatch origin Y */
    uint32_t disp_w;        /* +0x38: clamped dispatch width */
    uint32_t disp_h;        /* +0x3C: clamped dispatch height */
    int32_t  src_x0;        /* +0x40 */
    int32_t  src_y0;        /* +0x44 */
    int32_t  dst_x0;        /* +0x48 */
    int32_t  dst_y0;        /* +0x4C */
    uint32_t sw;            /* +0x50 */
    uint32_t sh;            /* +0x54 */
    uint32_t dw;            /* +0x58 */
    uint32_t dh;            /* +0x5C */
    uint32_t flags;         /* +0x60: G7_2D_BLT_* */
    uint32_t pad[3];        /* +0x64..+0x6F */
} G7_2D_GPU_BLT_DESC;

typedef struct G7_2D_GPU_QUAD_DESC {
    uint64_t self_va;       /* +0x00 */
    uint64_t src_va;        /* +0x08 (valid mapped VA even for SOLID) */
    uint64_t dst_va;        /* +0x10 */
    uint32_t src_w;         /* +0x18 */
    uint32_t src_h;         /* +0x1C */
    uint32_t src_pitch_px;  /* +0x20 */
    uint32_t dst_w;         /* +0x24 */
    uint32_t dst_h;         /* +0x28 */
    uint32_t dst_pitch_px;  /* +0x2C */
    int32_t  clip_x0;       /* +0x30 */
    int32_t  clip_y0;       /* +0x34 */
    uint32_t disp_w;        /* +0x38 */
    uint32_t disp_h;        /* +0x3C */
    uint32_t v0_bits[4];    /* +0x40 */
    uint32_t v1_bits[4];    /* +0x50 */
    uint32_t v2_bits[4];    /* +0x60 */
    uint32_t const_argb;    /* +0x70 */
    uint32_t border_argb;   /* +0x74 */
    uint32_t flags;         /* +0x78: G7_2D_QUAD_* */
    uint32_t mode_pack;     /* +0x7C: mode | (filter<<8) | (addr_u<<16) | (addr_v<<24) */
    uint32_t mr;            /* +0x80: 0..256 */
    uint32_t mg;            /* +0x84: 0..256 */
    uint32_t mb;            /* +0x88: 0..256 */
    uint32_t ma;            /* +0x8C: 0..256 */
    int32_t  force_a;       /* +0x90: -1 or 0..255 */
    uint32_t blend;         /* +0x94: G7_2D_BLEND_* */
    uint32_t pad[2];        /* +0x98..+0x9F */
} G7_2D_GPU_QUAD_DESC;

typedef struct G7_2D_GPU_BLUR8_DESC {
    uint64_t self_va;               /* +0x00 */
    uint64_t src_va;                /* +0x08 */
    uint64_t dst_va;                /* +0x10 */
    uint32_t src_w;                 /* +0x18 */
    uint32_t src_h;                 /* +0x1C */
    uint32_t src_pitch_px;          /* +0x20 */
    uint32_t dst_w;                 /* +0x24 */
    uint32_t dst_h;                 /* +0x28 */
    uint32_t dst_pitch_px;          /* +0x2C */
    int32_t  clip_x0;               /* +0x30 */
    int32_t  clip_y0;               /* +0x34 */
    uint32_t disp_w;                /* +0x38 */
    uint32_t disp_h;                /* +0x3C */
    int32_t  dst_x0;                /* +0x40 */
    int32_t  dst_y0;                /* +0x44 */
    uint32_t flags;                 /* +0x48: G7_2D_BLUR_* */
    uint32_t border_argb;           /* +0x4C */
    int32_t  force_a;               /* +0x50: -1 or 0..255 */
    uint32_t blend;                 /* +0x54: G7_2D_BLEND_* */
    uint32_t uv_base_bits[2];       /* +0x58..+0x5F */
    uint32_t du_dx_bits;            /* +0x60 */
    uint32_t dv_dy_bits;            /* +0x64 */
    uint32_t du_dy_bits;            /* +0x68 */
    uint32_t dv_dx_bits;            /* +0x6C */
    uint32_t tap_du_bits[8];        /* +0x70..+0x8F */
    uint32_t tap_dv_bits[8];        /* +0x90..+0xAF */
    uint32_t tap_weight_bits[8][4]; /* +0xB0..+0x12F */
    uint32_t const_add_bits[4];     /* +0x130..+0x13F */
} G7_2D_GPU_BLUR8_DESC;

G7_2D_STATIC_ASSERT(sizeof(G7_2D_GPU_BLT_DESC) == 112u, "G7_2D_GPU_BLT_DESC must be 112 bytes");
G7_2D_STATIC_ASSERT(sizeof(G7_2D_GPU_QUAD_DESC) == 160u, "G7_2D_GPU_QUAD_DESC must be 160 bytes");
G7_2D_STATIC_ASSERT(sizeof(G7_2D_GPU_BLUR8_DESC) == 320u, "G7_2D_GPU_BLUR8_DESC must be 320 bytes");
G7_2D_STATIC_ASSERT(sizeof(G7_2D_GPU_BLUR8_DESC) <= G7_2D_GPU_DESC_STRIDE,
                    "GPU descriptors must fit inside G7_2D_GPU_DESC_STRIDE");

/* Pure integer IEEE-754 binary32 finiteness check (usable in -mno-sse & freestanding ARM64). */
static inline int g7_2d_f32_bits_finite(uint32_t bits)
{
    return (bits & 0x7F800000u) != 0x7F800000u;
}

static inline uint32_t g7_2d_quad_pack_mode(uint8_t mode, uint8_t filter,
                                            uint8_t addr_u, uint8_t addr_v)
{
    return (uint32_t)mode |
           ((uint32_t)filter << 8) |
           ((uint32_t)addr_u << 16) |
           ((uint32_t)addr_v << 24);
}

#if !defined(__METAL_VERSION__) && !defined(_KERNEL_MODE) && !defined(G7_2D_NO_FLOAT)
static inline uint32_t g7_2d_f32_to_bits(float v)
{
    union {
        float    f;
        uint32_t u;
    } x;
    x.f = v;
    return x.u;
}

static inline float g7_2d_bits_to_f32(uint32_t bits)
{
    union {
        float    f;
        uint32_t u;
    } x;
    x.u = bits;
    return x.f;
}
#endif

#if defined(__cplusplus) && !defined(__METAL_VERSION__)
}
#endif

#endif /* G7_ACCEL2D_ABI_H */
