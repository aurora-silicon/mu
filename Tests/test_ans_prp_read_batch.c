/* SPDX-License-Identifier: MIT */
/* Host ASan/UBSan test for 1 MiB PRP-list batched NVMe reads and read_to_bounce. */

#include "AppleNvmeBlockCore.h"
#include "AppleNvmeControllerCore.h"
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define BOUNCE_DMA   UINT64_C(0x100000000)
#define PRP_LIST_DMA UINT64_C(0x100200000)
#define BATCH_BYTES  NTASI_ANS_PRP_LIST_BATCH_MAX_BYTES /* 1 MiB */
#define NS_BLOCKS    (UINT64_C(0x100000000) + 4096u)

struct fixture {
    struct ntasi_ans_controller c;
    struct ntasi_ans_block_device b;
    struct ntasi_ans_sqe asq[64], isq[64];
    struct ntasi_ans_cqe acq[64], icq[64];
    struct ntasi_ans_tcb atcb[64], itcb[64];
    unsigned char *bounce;
    uint64_t prp_list[NTASI_ANS_PRP_ENTRIES_PER_PAGE];
    uint32_t cc;
    uint32_t sector;
    uint32_t reads;
    uint32_t fail_read;
    uint8_t ctrl_mdts;
    uint64_t bad_lba;
    uint64_t lbas[256];
    uint32_t blocks[256];
    uint64_t prp2[256];
};

static unsigned checks;
static void need(int ok, const char *why)
{
    checks++;
    if (!ok) {
        fprintf(stderr, "FAIL: %s\n", why);
        exit(1);
    }
}

static unsigned char pattern(uint64_t lba, size_t i)
{
    return (unsigned char)(lba * 37u + i * 13u + (i >> 8));
}

static uint32_t read32(void *o, uint32_t reg)
{
    struct fixture *f = o;
    if (reg == NTASI_ANS_REG_BOOT_STATUS)
        return NTASI_ANS_BOOT_STATUS_OK;
    if (reg == NTASI_ANS_REG_CC)
        return f->cc;
    if (reg == NTASI_ANS_REG_CSTS)
        return (f->cc & NTASI_ANS_CC_EN ? NTASI_ANS_CSTS_RDY : 0) |
               ((f->cc & NTASI_ANS_CC_SHN_MASK)
                    ? NTASI_ANS_CSTS_SHST_DONE << NTASI_ANS_CSTS_SHST_SHIFT
                    : 0);
    return 0;
}

static void write32(void *o, uint32_t reg, uint32_t value)
{
    struct fixture *f = o;
    if (reg == NTASI_ANS_REG_CC) {
        f->cc = value;
        return;
    }
    if (reg != ntasi_ans_sq_db_off(true) && reg != ntasi_ans_sq_db_off(false))
        return;
    int admin = reg == ntasi_ans_sq_db_off(true);
    struct ntasi_ans_controller_queue *q = admin ? &f->c.admin : &f->c.io;
    struct ntasi_ans_sqe *s = &((struct ntasi_ans_sqe *)q->memory.commands)[value];
    struct ntasi_ans_tcb *t = &q->memory.tcbs[value];

    need(t->opcode == s->opcode && t->command_id == s->tag &&
             t->length == (uint16_t)s->cdw12 && t->prp1 == s->prp1 &&
             t->prp2 == s->prp2,
         "TCB matches SQE");

    if (admin && s->opcode == NTASI_ANS_ADMIN_CMD_IDENTIFY) {
        memset(f->bounce, 0, 4096);
        if (s->cdw10 == NTASI_ANS_IDENTIFY_CNS_CONTROLLER) {
            need(s->nsid == 0, "Identify Controller uses NSID 0");
            f->bounce[NTASI_ANS_ID_CTRL_MDTS_OFFSET] = f->ctrl_mdts;
        } else {
            uint64_t n = NS_BLOCKS;
            memcpy(f->bounce, &n, 8);
            f->bounce[0x82] = f->sector == 4096 ? 12 : 9;
        }
    } else if (!admin) {
        need(s->opcode == NTASI_ANS_CMD_READ && s->nsid == 1, "READ command");
        uint64_t lba = ((uint64_t)s->cdw11 << 32) | s->cdw10;
        uint32_t n = (s->cdw12 & 0xffffu) + 1u;
        size_t bytes = (size_t)n * f->sector;
        size_t pages = (bytes + NTASI_ANS_DATA_ALIGN - 1u) / NTASI_ANS_DATA_ALIGN;

        need(f->reads < 256, "trace capacity");
        f->lbas[f->reads] = lba;
        f->blocks[f->reads] = n;
        f->prp2[f->reads] = s->prp2;
        f->reads++;

        need(!(s->cdw12 & 0xffff0000u) && bytes <= BATCH_BYTES &&
                 s->prp1 == BOUNCE_DMA,
             "READ NLB and PRP1");
        if (bytes <= NTASI_ANS_DATA_ALIGN) {
            need(s->prp2 == 0, "1-page READ has PRP2 == 0");
        } else if (bytes <= 2u * NTASI_ANS_DATA_ALIGN) {
            need(s->prp2 == BOUNCE_DMA + NTASI_ANS_DATA_ALIGN,
                 "2-page READ uses direct PRP2");
        } else {
            need(s->prp2 == PRP_LIST_DMA, "multi-page READ uses PRP list DMA");
            for (size_t p = 1; p < pages; p++) {
                need(f->prp_list[p - 1] ==
                         BOUNCE_DMA + (uint64_t)p * NTASI_ANS_DATA_ALIGN,
                     "PRP list entry points to bounce page");
            }
        }
        need(t->dma_flags == NTASI_ANS_DMA_FROM_DEVICE, "DMA direction");
        need(lba < NS_BLOCKS && n <= NS_BLOCKS - lba, "media range");
        for (uint32_t k = 0; k < n; k++)
            for (uint32_t j = 0; j < f->sector; j++)
                f->bounce[(size_t)k * f->sector + j] = pattern(lba + k, j);
    }

    struct ntasi_ans_cqe *e = &q->memory.completions[q->completion.head];
    memset(e, 0, sizeof(*e));
    e->tag = s->tag;
    e->status = q->completion.phase;
    if (!admin && f->fail_read != 0 && f->reads == f->fail_read)
        e->status |= 2u;
    if (!admin && f->bad_lba != 0) {
        uint64_t rlba = f->lbas[f->reads - 1];
        uint32_t rn = f->blocks[f->reads - 1];
        if (rlba <= f->bad_lba && f->bad_lba < rlba + rn)
            e->status |= 2u;
    }
}

static void write64(void *o, uint32_t reg, uint64_t value)
{
    write32(o, reg, (uint32_t)value);
    write32(o, reg + 4u, (uint32_t)(value >> 32));
}
static void noop(void *o) { (void)o; }

static int execute(void *o, bool admin, const struct ntasi_ans_sqe *s,
                   enum ntasi_ans_dma_direction d, uint64_t *r)
{
    struct fixture *f = o;
    return ntasi_ans_controller_execute(&f->c, admin ? &f->c.admin : &f->c.io,
                                        s, d, r);
}

static struct fixture *start(uint32_t sector, bool enable_prp)
{
    struct fixture *f = calloc(1, sizeof(*f));
    need(f != NULL, "fixture alloc");
    f->bounce = calloc(1, BATCH_BYTES);
    need(f->bounce != NULL, "bounce alloc");
    f->sector = sector;

    struct ntasi_ans_queue_memory a = {
        f->asq, f->acq, f->atcb, 0x100000, 0x104000, 0x108000
    };
    struct ntasi_ans_queue_memory i = {
        f->isq, f->icq, f->itcb, 0x10c000, 0x110000, 0x114000
    };
    struct ntasi_ans_controller_ops ops = {
        read32, write32, write64, noop, noop, noop
    };
    need(ntasi_ans_controller_start_variant(&f->c, &ops, &ntasi_ans_hw_t603x,
                                            f, 64, 8, &a, &i) == 0,
         "T603x controller start");
    need(ntasi_ans_block_device_init(&f->b, execute, f, f->bounce, BOUNCE_DMA,
                                     BATCH_BYTES) == 0,
         "block init");
    need(ntasi_ans_block_identify(&f->b, 1) == 0, "identify");
    if (enable_prp) {
        need(ntasi_ans_block_set_prp_read_batch(
                 &f->b, f->prp_list, PRP_LIST_DMA, sizeof(f->prp_list),
                 BATCH_BYTES) == 0,
             "enable 1 MiB PRP-list batching");
    }
    return f;
}

static void finish(struct fixture *f)
{
    need(ntasi_ans_controller_stop(&f->c) == 0, "controller stop");
    free(f->bounce);
    free(f);
}

int main(void)
{
    /* 1. Verify PRP list entries and 1-page / 2-page / multi-page / >1 MiB reads. */
    struct fixture *f = start(4096, true);
    for (size_t p = 1; p < BATCH_BYTES / NTASI_ANS_DATA_ALIGN; p++) {
        need(f->prp_list[p - 1] ==
                 BOUNCE_DMA + (uint64_t)p * NTASI_ANS_DATA_ALIGN,
             "populated prp_list entry");
    }
    for (size_t p = BATCH_BYTES / NTASI_ANS_DATA_ALIGN;
         p <= NTASI_ANS_PRP_ENTRIES_PER_PAGE; p++) {
        need(f->prp_list[p - 1] == 0, "trailing prp_list entries zeroed");
    }

    /* 600 blocks (2.34 MiB): 256 + 256 + 88 = 3 NVMe commands, all PRP list. */
    const uint32_t total_blocks = 600;
    const size_t total_bytes = (size_t)total_blocks * 4096u;
    unsigned char *out = malloc(total_bytes + 2);
    need(out != NULL, "out alloc");
    memset(out, 0x5a, total_bytes + 2);
    need(ntasi_ans_block_read(&f->b, 100, total_blocks, out + 1, total_bytes) == 0,
         "600-block PRP read");
    need(f->reads == 3 && f->blocks[0] == 256 && f->blocks[1] == 256 &&
             f->blocks[2] == 88,
         "exact 3-command 1 MiB chunking");
    need(f->prp2[0] == PRP_LIST_DMA && f->prp2[1] == PRP_LIST_DMA &&
             f->prp2[2] == PRP_LIST_DMA,
         "all 3 chunks used PRP list");
    need(out[0] == 0x5a && out[total_bytes + 1] == 0x5a, "output canaries");
    for (uint32_t k = 0; k < total_blocks; k++)
        for (uint32_t j = 0; j < 4096; j++)
            need(out[1 + (size_t)k * 4096u + j] == pattern(100 + k, j),
                 "600-block byte oracle");

    /* Small 1-block and 2-block reads under PRP mode still use PRP2=0 and direct PRP2. */
    need(ntasi_ans_block_read(&f->b, 5, 1, out, 4096) == 0, "1-block read");
    need(f->prp2[f->reads - 1] == 0, "1-block read uses PRP2=0");
    need(ntasi_ans_block_read(&f->b, 6, 2, out, 8192) == 0, "2-block read");
    need(f->prp2[f->reads - 1] == BOUNCE_DMA + 4096, "2-block uses direct PRP2");

    /* 2. ntasi_ans_block_read_to_bounce() fills bounce in one 1 MiB command. */
    uint32_t before = f->reads;
    need(ntasi_ans_block_read_to_bounce(&f->b, 4096, 256) == 0,
         "256-block read_to_bounce");
    need(f->reads == before + 1 && f->blocks[before] == 256 &&
             f->prp2[before] == PRP_LIST_DMA,
         "single 1 MiB PRP command");
    for (uint32_t k = 0; k < 256; k++)
        for (uint32_t j = 0; j < 4096; j++)
            need(f->bounce[(size_t)k * 4096u + j] == pattern(4096 + k, j),
                 "bounce byte oracle");
    /* Zero-block read_to_bounce is a no-op; > batch or out-of-range rejects. */
    need(ntasi_ans_block_read_to_bounce(&f->b, 0, 0) == 0 && f->reads == before + 1,
         "0-block read_to_bounce no-op");
    need(ntasi_ans_block_read_to_bounce(&f->b, 0, 257) == NTASI_ANS_BLOCK_ERR_BUFFER,
         "oversized read_to_bounce rejected");
    need(ntasi_ans_block_read_to_bounce(&f->b, NS_BLOCKS - 1, 2) == NTASI_ANS_BLOCK_ERR_RANGE,
         "out-of-range read_to_bounce rejected");
    finish(f);

    /* 3. Fault on 2nd 1 MiB chunk preserves 1st chunk and leaves 2nd/tail untouched. */
    f = start(4096, true);
    f->fail_read = 2;
    memset(out, 0xa5, total_bytes);
    need(ntasi_ans_block_read(&f->b, 200, total_blocks, out, total_bytes) == -8,
         "chunk 2 status error");
    need(f->reads == 2, "stopped at failing chunk");
    for (size_t i = 0; i < BATCH_BYTES; i++)
        need(out[i] == pattern(200 + i / 4096u, i % 4096u), "chunk 1 retained");
    for (size_t i = BATCH_BYTES; i < total_bytes; i++)
        need(out[i] == 0xa5, "failed chunk and tail untouched");
    finish(f);
    free(out);

    /* 4. Validation & revocation checks. */
    f = start(4096, false);
    struct ntasi_ans_block_device saved = f->b;
    need(ntasi_ans_block_set_prp_read_batch(&f->b, NULL, PRP_LIST_DMA, 4096, BATCH_BYTES) < 0,
         "NULL prp_list rejected");
    need(ntasi_ans_block_set_prp_read_batch(&f->b, f->prp_list, 0, 4096, BATCH_BYTES) < 0,
         "zero prp_list_dma rejected");
    need(ntasi_ans_block_set_prp_read_batch(&f->b, f->prp_list, PRP_LIST_DMA + 8, 4096, BATCH_BYTES) < 0,
         "unaligned prp_list_dma rejected");
    need(ntasi_ans_block_set_prp_read_batch(&f->b, f->prp_list, PRP_LIST_DMA, 2048, BATCH_BYTES) < 0,
         "short prp_list_size rejected");
    need(ntasi_ans_block_set_prp_read_batch(&f->b, f->prp_list, PRP_LIST_DMA, 4096, BATCH_BYTES + 4096) < 0,
         "over-max batch_bytes rejected");
    f->b.dma_size = 8192;
    need(ntasi_ans_block_set_prp_read_batch(&f->b, f->prp_list, PRP_LIST_DMA, 4096, 16384) < 0,
         "small dma_size rejected");
    f->b = saved;
    f->b.dma_address = UINT64_MAX - 4095u;
    need(ntasi_ans_block_set_prp_read_batch(&f->b, f->prp_list, PRP_LIST_DMA, 4096, 16384) < 0,
         "DMA overflow rejected");
    f->b = saved;

    /* Enabling direct 2-page batching clears prior PRP list; re-identify clears both. */
    need(ntasi_ans_block_set_prp_read_batch(&f->b, f->prp_list, PRP_LIST_DMA, 4096, BATCH_BYTES) == 0,
         "enable PRP batch");
    need(ntasi_ans_block_set_read_batch(&f->b, 8192) == 0 && f->b.prp_list == NULL &&
             f->b.prp_list_dma == 0 && f->b.read_batch_bytes == 8192,
         "direct batch clears prp_list");
    need(ntasi_ans_block_set_prp_read_batch(&f->b, f->prp_list, PRP_LIST_DMA, 4096, BATCH_BYTES) == 0,
         "re-enable PRP batch");
    need(ntasi_ans_block_identify(&f->b, 1) == 0 && f->b.prp_list == NULL &&
             f->b.read_batch_bytes == 0,
         "re-identify revokes PRP batch");
    finish(f);

    /* 5. Identify Controller MDTS parsing and batch-size enforcement. */
    {
        unsigned char idctrl[4096];
        size_t max_x = 123u;
        memset(idctrl, 0, sizeof(idctrl));
        need(ntasi_ans_parse_identify_controller_mdts(idctrl, sizeof(idctrl), 0, &max_x) == 0 &&
                 max_x == 0,
             "MDTS=0 means unlimited");
        idctrl[NTASI_ANS_ID_CTRL_MDTS_OFFSET] = 7u; /* 2^7 * 4 KiB = 512 KiB */
        need(ntasi_ans_parse_identify_controller_mdts(idctrl, sizeof(idctrl), 0, &max_x) == 0 &&
                 max_x == 512u * 1024u,
             "MDTS=7 mpsmin=0 -> 512 KiB");
        need(ntasi_ans_parse_identify_controller_mdts(idctrl, sizeof(idctrl), 1, &max_x) == 0 &&
                 max_x == 1024u * 1024u,
             "MDTS=7 mpsmin=1 -> 1 MiB");
        idctrl[NTASI_ANS_ID_CTRL_MDTS_OFFSET] = 255u;
        need(ntasi_ans_parse_identify_controller_mdts(idctrl, sizeof(idctrl), 0, &max_x) == 0 &&
                 max_x == 0,
             "large MDTS caps cleanly without shift UB");
        need(ntasi_ans_parse_identify_controller_mdts(idctrl, 512, 0, &max_x) < 0,
             "short identify buffer rejected");
        need(ntasi_ans_parse_identify_controller_mdts(idctrl, sizeof(idctrl), 16, &max_x) < 0,
             "invalid mpsmin rejected");
    }

    f = start(4096, false);
    f->ctrl_mdts = 6u; /* 256 KiB cap */
    need(ntasi_ans_block_identify_controller(&f->b, 0) == 0 &&
             f->b.max_transfer_bytes == 256u * 1024u,
         "identify controller probes 256 KiB MDTS");
    need(ntasi_ans_block_set_prp_read_batch(&f->b, f->prp_list, PRP_LIST_DMA, 4096, BATCH_BYTES) ==
             NTASI_ANS_BLOCK_ERR_BUFFER,
         "PRP batch exceeding MDTS rejected");
    need(ntasi_ans_block_set_prp_read_batch(&f->b, f->prp_list, PRP_LIST_DMA, 4096, 256u * 1024u) == 0 &&
             f->b.read_batch_bytes == 256u * 1024u,
         "PRP batch within MDTS accepted");

    /* 6. Speculative read-ahead hitting a bad tail sector falls back cleanly to exact read. */
    f->bad_lba = 510u; /* caller asks for [500, 504), speculative [500, 564) hits bad_lba 510 */
    unsigned char exact[4u * 4096u];
    memset(exact, 0, sizeof(exact));
    need(ntasi_ans_block_read_to_bounce(&f->b, 500u, 64u) != 0,
         "speculative read-ahead covering bad tail sector fails");
    need(ntasi_ans_block_read(&f->b, 500u, 4u, exact, sizeof(exact)) == 0,
         "exact-range fallback read succeeds");
    for (uint32_t k = 0; k < 4u; k++)
        for (uint32_t j = 0; j < 4096u; j++)
            need(exact[(size_t)k * 4096u + j] == pattern(500u + k, j),
                 "exact-range fallback byte oracle");
    finish(f);

    printf("PASS ans_prp_read_batch (%u assertions)\n", checks);
    return 0;
}
