/*
 * Wii disc junk data PRNG.
 *
 * Unused disc space is filled with deterministic pseudo-random data
 * generated per 0x8000-byte (32KB) block. The PRNG is seeded from the
 * disc ID and the block offset. Algorithm reverse-engineered by WIT/Wiimms.
 */
#include "wiitools.h"
#include <string.h>

static uint32_t read_be32(const uint8_t *p) {
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8)  | (uint32_t)p[3];
}

static uint16_t read_be16(const uint8_t *p) {
    return ((uint16_t)p[0] << 8) | (uint16_t)p[1];
}

#define JUNK_BLOCK_SIZE 0x8000

static void junk_fill_block(const uint8_t disc_id[6], uint64_t block_offset,
                            uint8_t *buf, uint32_t len) {
    uint32_t i;
    uint16_t t;
    uint32_t x, y, z;

    uint32_t id4  = read_be32(disc_id);
    uint16_t id2  = read_be16(disc_id + 4);
    uint32_t idx  = (uint32_t)(block_offset / JUNK_BLOCK_SIZE);

    x = (uint32_t)(id4 * 0x260BCD5u) ^ idx;
    y = (uint32_t)((x ^ id4) * 0x1EF29123u);
    z = (uint32_t)((y ^ (id2 << 16)) * 0x0AB323FDu);

    x = (x ^ (x >> 16)) * 0x41C64E6Du + 0x3039u;
    y = (y ^ (y >> 16)) * 0x41C64E6Du + 0x3039u;
    z = (z ^ (z >> 16)) * 0x41C64E6Du + 0x3039u;

    for (i = 0; i < len; i++) {
        x = x * 0x41C64E6Du + 0x3039u;
        y = y * 0x41C64E6Du + 0x3039u;
        z = z * 0x41C64E6Du + 0x3039u;

        t = (uint16_t)((x >> 16) + (y >> 16) + (z >> 16));
        buf[i] = (uint8_t)(t >> 8);
        if (++i < len)
            buf[i] = (uint8_t)(t & 0xFF);
    }
}

WT_API void junk_fill(const uint8_t disc_id[6], uint64_t disc_offset,
                      uint8_t *buf, uint32_t len) {
    uint64_t block_start;
    uint32_t block_off, chunk;

    while (len > 0) {
        block_start = disc_offset & ~((uint64_t)JUNK_BLOCK_SIZE - 1);
        block_off = (uint32_t)(disc_offset - block_start);
        chunk = JUNK_BLOCK_SIZE - block_off;
        if (chunk > len) chunk = len;

        if (block_off == 0 && chunk == JUNK_BLOCK_SIZE) {
            junk_fill_block(disc_id, block_start, buf, JUNK_BLOCK_SIZE);
        } else {
            uint8_t tmp[JUNK_BLOCK_SIZE];
            junk_fill_block(disc_id, block_start, tmp, JUNK_BLOCK_SIZE);
            memcpy(buf, tmp + block_off, chunk);
        }

        buf += chunk;
        disc_offset += chunk;
        len -= chunk;
    }
}

WT_API int junk_compare(const uint8_t disc_id[6], uint64_t disc_offset,
                        const uint8_t *buf, uint32_t len) {
    uint8_t tmp[JUNK_BLOCK_SIZE];
    uint64_t block_start;
    uint32_t block_off, chunk;

    while (len > 0) {
        block_start = disc_offset & ~((uint64_t)JUNK_BLOCK_SIZE - 1);
        block_off = (uint32_t)(disc_offset - block_start);
        chunk = JUNK_BLOCK_SIZE - block_off;
        if (chunk > len) chunk = len;

        junk_fill_block(disc_id, block_start, tmp, JUNK_BLOCK_SIZE);
        if (memcmp(buf, tmp + block_off, chunk) != 0)
            return 0;

        buf += chunk;
        disc_offset += chunk;
        len -= chunk;
    }
    return 1;
}
