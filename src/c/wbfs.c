#include "wiitools.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Wii sector = 32KB. Max sectors per disc is a format constant. */
#define WII_SEC_SZ_S        15
#define WII_SEC_SZ           (1u << WII_SEC_SZ_S)
#define MAX_WII_SEC_PER_DISC 143432u * 2  /* 286864 */

static uint32_t calc_wbfs_sec_per_disc(uint8_t wbfs_sec_sz_s) {
    return MAX_WII_SEC_PER_DISC >> (wbfs_sec_sz_s - WII_SEC_SZ_S);
}

static uint32_t read_be32(const uint8_t *p) {
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8)  | (uint32_t)p[3];
}

static uint16_t read_be16(const uint8_t *p) {
    return ((uint16_t)p[0] << 8) | (uint16_t)p[1];
}

static void write_be32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v >> 24); p[1] = (uint8_t)(v >> 16);
    p[2] = (uint8_t)(v >> 8);  p[3] = (uint8_t)(v);
}

static void write_be16(uint8_t *p, uint16_t v) {
    p[0] = (uint8_t)(v >> 8); p[1] = (uint8_t)(v);
}

static uint64_t read_be64(const uint8_t *p) {
    return ((uint64_t)read_be32(p) << 32) | read_be32(p + 4);
}

static void write_be64(uint8_t *p, uint64_t v) {
    write_be32(p, (uint32_t)(v >> 32));
    write_be32(p + 4, (uint32_t)v);
}

/* Detect disc size from the disc header's magic word at offset 0x18 */
static uint64_t detect_disc_size(const uint8_t *disc_header) {
    uint32_t magic = read_be32(disc_header + 0x18);
    if (magic == 0x5D1C9EA3)  /* Wii magic */
        return WII_DISC_SL;
    /* Could add dual-layer detection here via partition table scanning */
    return WII_DISC_SL;
}

/* ---- FBT: rebuild from wlba table ---- */

static void fbt_rebuild(uint8_t *fbt, uint32_t fbt_bytes,
                        uint32_t n_wbfs_blocks,
                        const uint16_t *wlba, uint32_t wlba_count) {
    uint32_t i;

    /* Start with all blocks free (bit=1) */
    memset(fbt, 0xFF, fbt_bytes);

    /* Block 0 is always used (management data) */
    if (fbt_bytes > 0)
        fbt[0] &= ~(1u << 7);  /* block 1 → bit 7 of byte 0 (1-based!) */

    /* Actually, FBT is 1-based: byte 0 covers blocks 1-8 */
    /* Clear bit = block used. Set bit = block free. */
    /* Block B (1-based) → byte (B-1)/8, bit 7 - ((B-1)%8) */

    /* Mark block 0 as used by clearing the right position */
    /* Block 0 is implicitly used (it's the header block), but the FBT */
    /* only tracks blocks 1..N-1. So we just need to mark wlba references. */

    /* First, set all bits (all free) */
    memset(fbt, 0xFF, fbt_bytes);

    /* Mark any bits beyond n_wbfs_blocks as used (0) */
    for (i = n_wbfs_blocks; i < fbt_bytes * 8 + 1; i++) {
        uint32_t b = i - 1;  /* 0-based bit index for block i */
        if (b / 8 < fbt_bytes)
            fbt[b / 8] &= ~(1u << (7 - (b % 8)));
    }

    /* Scan wlba and mark referenced blocks as used */
    for (i = 0; i < wlba_count; i++) {
        uint16_t blk = wlba[i];
        if (blk > 0 && blk < n_wbfs_blocks) {
            uint32_t b = blk - 1;  /* FBT is 1-based */
            fbt[b / 8] &= ~(1u << (7 - (b % 8)));
        }
    }
}

/* ---- INODE INFO ---- */

static int inode_info_valid(const uint8_t *disc_header, const uint8_t *wbfs_hdr) {
    const uint8_t *inode = disc_header + WBFS_INODE_INFO_OFF;
    return memcmp(inode, wbfs_hdr, WBFS_INODE_INFO_CMP) == 0;
}

static void inode_info_parse(const uint8_t *disc_header, WbfsInodeInfo *out) {
    const uint8_t *p = disc_header + WBFS_INODE_INFO_OFF;
    memcpy(out->magic, p, 4);
    out->n_hd_sec      = read_be32(p + 4);
    out->hd_sec_sz_s   = p[8];
    out->wbfs_sec_sz_s = p[9];
    out->wbfs_version  = p[10];
    out->head_padding  = p[11];
    out->info_version  = read_be32(p + 12);
    out->itime         = read_be64(p + 16);
    out->mtime         = read_be64(p + 24);
    out->ctime         = read_be64(p + 32);
    out->atime         = read_be64(p + 40);
    out->dtime         = read_be64(p + 48);
}

static void inode_info_write(uint8_t *disc_header, const WbfsInodeInfo *info) {
    uint8_t *p = disc_header + WBFS_INODE_INFO_OFF;
    memset(p, 0, WBFS_INODE_INFO_SIZE);
    memcpy(p, info->magic, 4);
    write_be32(p + 4,  info->n_hd_sec);
    p[8]  = info->hd_sec_sz_s;
    p[9]  = info->wbfs_sec_sz_s;
    p[10] = info->wbfs_version;
    p[11] = info->head_padding;
    write_be32(p + 12, info->info_version);
    write_be64(p + 16, info->itime);
    write_be64(p + 24, info->mtime);
    write_be64(p + 32, info->ctime);
    write_be64(p + 40, info->atime);
    write_be64(p + 48, info->dtime);
}

/* ---- Read Handle ---- */

struct WbfsHandle {
    FILE    *fp;
    uint32_t hd_sec_sz;
    uint32_t wbfs_sec_sz;
    uint8_t  wbfs_sec_sz_s;
    uint32_t n_wbfs_sec;       /* sectors needed for the disc */
    uint32_t wlba_entries;     /* wlba table entry count (format constant) */
    uint32_t n_wbfs_sec_total; /* total WBFS blocks on device/file */
    uint32_t n_used;
    uint64_t disc_size;
    uint8_t  disc_header[0x100];
    uint8_t  raw_hdr[12];
    uint16_t *wlba;
    int      has_inode;
    WbfsInodeInfo inode;
    uint8_t  *fbt;
    uint32_t fbt_bytes;
};

WT_API int wbfs_open(const char *path, WbfsHandle **out) {
    uint8_t hdr[12];
    WbfsHandle *h;
    uint32_t i;
    uint8_t *tbl;
    uint64_t total_bytes;

    FILE *fp = fopen(path, "rb");
    if (!fp) return -1;

    if (fread(hdr, 1, 12, fp) != 12) { fclose(fp); return -2; }
    if (memcmp(hdr, "WBFS", 4) != 0) { fclose(fp); return -3; }

    h = (WbfsHandle *)calloc(1, sizeof(WbfsHandle));
    if (!h) { fclose(fp); return -4; }

    h->fp = fp;
    memcpy(h->raw_hdr, hdr, 12);
    h->hd_sec_sz = 1u << hdr[8];
    h->wbfs_sec_sz_s = hdr[9];
    h->wbfs_sec_sz = 1u << hdr[9];

    /* Total device size from header */
    total_bytes = (uint64_t)read_be32(hdr + 4) * h->hd_sec_sz;
    h->n_wbfs_sec_total = (uint32_t)(total_bytes / h->wbfs_sec_sz);

    /* Read disc header at offset hd_sec_sz */
    fseek(fp, (long)h->hd_sec_sz, SEEK_SET);
    if (fread(h->disc_header, 1, 0x100, fp) != 0x100) {
        free(h); fclose(fp); return -5;
    }

    /* Detect disc size (single-layer vs dual-layer) */
    h->disc_size = detect_disc_size(h->disc_header);

    /* For dual-layer, also check if file is big enough */
    {
        uint64_t file_sz;
        _fseeki64(fp, 0, SEEK_END);
        file_sz = (uint64_t)_ftelli64(fp);
        if (file_sz > (WII_DISC_SL / h->wbfs_sec_sz + 1) * (uint64_t)h->wbfs_sec_sz)
            h->disc_size = WII_DISC_DL;
    }

    h->n_wbfs_sec = (uint32_t)(h->disc_size / h->wbfs_sec_sz);
    h->wlba_entries = calc_wbfs_sec_per_disc(h->wbfs_sec_sz_s);

    /* Read wlba table (sized by format constant, not disc size) */
    h->wlba = (uint16_t *)calloc(h->wlba_entries, sizeof(uint16_t));
    if (!h->wlba) { free(h); fclose(fp); return -6; }

    tbl = (uint8_t *)malloc(h->wlba_entries * 2);
    if (!tbl) { free(h->wlba); free(h); fclose(fp); return -7; }

    fseek(fp, (long)(h->hd_sec_sz + 0x100), SEEK_SET);
    fread(tbl, 1, h->wlba_entries * 2, fp);

    h->n_used = 0;
    for (i = 0; i < h->wlba_entries; i++) {
        h->wlba[i] = read_be16(tbl + i * 2);
        if (h->wlba[i] != 0) h->n_used++;
    }
    free(tbl);

    /* Parse INODE INFO if present */
    h->has_inode = inode_info_valid(h->disc_header, h->raw_hdr);
    if (h->has_inode)
        inode_info_parse(h->disc_header, &h->inode);

    /* Rebuild FBT from wlba table */
    {
        uint32_t n_blk = h->n_wbfs_sec_total > 0 ? h->n_wbfs_sec_total : h->n_used + 1;
        h->fbt_bytes = (n_blk + 7) / 8;
        if (h->fbt_bytes > 0) {
            h->fbt = (uint8_t *)malloc(h->fbt_bytes);
            if (h->fbt)
                fbt_rebuild(h->fbt, h->fbt_bytes, n_blk, h->wlba, h->n_wbfs_sec);
        }
    }

    *out = h;
    return 0;
}

WT_API void wbfs_close(WbfsHandle *h) {
    if (!h) return;
    if (h->fp) fclose(h->fp);
    free(h->wlba);
    free(h->fbt);
    free(h);
}

WT_API int wbfs_get_info(WbfsHandle *h, WbfsInfo *info) {
    uint32_t i, n;
    if (!h || !info) return -1;

    memset(info, 0, sizeof(WbfsInfo));
    info->hd_sec_sz = h->hd_sec_sz;
    info->wbfs_sec_sz = h->wbfs_sec_sz;
    info->n_wbfs_sec = h->n_wbfs_sec;
    info->n_used_sec = h->n_used;
    info->disc_size = h->disc_size;
    info->n_wbfs_sec_total = h->n_wbfs_sec_total;
    memcpy(info->disc_header, h->disc_header, 0x100);
    memcpy(info->disc_id, h->disc_header, 6);
    info->disc_id[6] = '\0';

    /* INODE INFO */
    info->has_inode_info = h->has_inode;
    if (h->has_inode)
        info->inode_info = h->inode;

    /* wlba table */
    n = h->n_wbfs_sec < 8192 ? h->n_wbfs_sec : 8192;
    for (i = 0; i < n; i++)
        info->wlba_table[i] = h->wlba[i];

    /* FBT */
    if (h->fbt && h->fbt_bytes > 0) {
        uint32_t copy = h->fbt_bytes < 1024 ? h->fbt_bytes : 1024;
        memcpy(info->fbt, h->fbt, copy);
        info->fbt_bytes = h->fbt_bytes;
    }

    return 0;
}

WT_API int wbfs_read_sector(WbfsHandle *h, uint32_t disc_idx, uint8_t *buf) {
    uint16_t file_idx;
    uint64_t offset;

    if (!h || !buf || disc_idx >= h->n_wbfs_sec) return -1;

    file_idx = h->wlba[disc_idx];
    if (file_idx == 0) {
        memset(buf, 0, h->wbfs_sec_sz);
        return 1; /* unused sector */
    }

    offset = (uint64_t)file_idx << h->wbfs_sec_sz_s;
    _fseeki64(h->fp, (__int64)offset, SEEK_SET);
    if (fread(buf, 1, h->wbfs_sec_sz, h->fp) != h->wbfs_sec_sz)
        return -2;

    return 0;
}

/* ---- Write Handle ---- */

struct WbfsWriteHandle {
    FILE    *fp;
    uint32_t wbfs_sec_sz;
    uint8_t  wbfs_sec_sz_s;
    uint32_t n_wbfs_sec;
    uint32_t wlba_entries;
    uint32_t next_file_sec;
    uint8_t  disc_header[0x100];
    uint16_t *wlba;
    uint64_t disc_size;
    uint32_t hd_sec_sz;
    int      has_inode;
    WbfsInodeInfo inode;
};

WT_API int wbfs_write_start(const char *path, const uint8_t *disc_header,
                            uint64_t disc_size, uint8_t sec_shift,
                            WbfsWriteHandle **out) {
    WbfsWriteHandle *h;

    FILE *fp = fopen(path, "wb");
    if (!fp) return -1;

    h = (WbfsWriteHandle *)calloc(1, sizeof(WbfsWriteHandle));
    if (!h) { fclose(fp); return -2; }

    h->fp = fp;
    h->wbfs_sec_sz_s = sec_shift;
    h->wbfs_sec_sz = 1u << sec_shift;
    h->hd_sec_sz = 512;
    h->disc_size = disc_size;
    h->n_wbfs_sec = (uint32_t)(disc_size / h->wbfs_sec_sz);
    h->wlba_entries = calc_wbfs_sec_per_disc(sec_shift);
    h->next_file_sec = 1;
    memcpy(h->disc_header, disc_header, 0x100);

    h->wlba = (uint16_t *)calloc(h->wlba_entries, sizeof(uint16_t));
    if (!h->wlba) { free(h); fclose(fp); return -3; }

    /* Write block 0: header + disc table + disc info + FBT */
    /* Everything in block 0 will be rewritten in finish */
    {
        uint8_t *block0 = (uint8_t *)calloc(1, h->wbfs_sec_sz);
        if (!block0) { free(h->wlba); free(h); fclose(fp); return -4; }
        fwrite(block0, 1, h->wbfs_sec_sz, fp);
        free(block0);
    }

    *out = h;
    return 0;
}

WT_API int wbfs_write_sector(WbfsWriteHandle *h, uint32_t disc_idx,
                             const uint8_t *data) {
    uint64_t offset;
    if (!h || !data || disc_idx >= h->n_wbfs_sec) return -1;

    h->wlba[disc_idx] = (uint16_t)h->next_file_sec;
    offset = (uint64_t)h->next_file_sec << h->wbfs_sec_sz_s;

    _fseeki64(h->fp, (__int64)offset, SEEK_SET);
    if (fwrite(data, 1, h->wbfs_sec_sz, h->fp) != h->wbfs_sec_sz)
        return -2;

    h->next_file_sec++;
    return 0;
}

WT_API int wbfs_write_finish(WbfsWriteHandle *h) {
    uint32_t n_hd_sec, i;
    uint64_t file_size;
    uint8_t *tbl;
    uint8_t *fbt;
    uint32_t fbt_bytes;

    if (!h) return -1;

    file_size = (uint64_t)h->next_file_sec << h->wbfs_sec_sz_s;
    n_hd_sec = (uint32_t)(file_size / h->hd_sec_sz);

    /* Rewrite header with correct n_hd_sec */
    /* Compute disc_info_sz (aligned to hd_sec_sz) */
    {
        uint32_t disc_info_raw = 0x100 + h->wlba_entries * 2;
        uint32_t disc_info_sz = (disc_info_raw + h->hd_sec_sz - 1)
                                & ~(h->hd_sec_sz - 1);
        uint32_t max_disc = (h->wbfs_sec_sz / disc_info_sz) - 1;
        uint32_t fbt_lba;

        /* n_hd_sec based on file size */
        n_hd_sec = (uint32_t)(file_size / h->hd_sec_sz);

        /* FBT at last sector of block 0 */
        fbt_lba = h->wbfs_sec_sz / h->hd_sec_sz - 1;
        fbt_bytes = (h->next_file_sec + 7) / 8;

        /* Build block 0 in memory */
        {
            uint8_t *block0 = (uint8_t *)calloc(1, h->wbfs_sec_sz);
            if (!block0) { fclose(h->fp); free(h->wlba); free(h); return -5; }

            /* WBFS header at offset 0 */
            memcpy(block0, "WBFS", 4);
            write_be32(block0 + 4, n_hd_sec);
            block0[8] = 9;  /* hd_sec_sz_s */
            block0[9] = h->wbfs_sec_sz_s;
            block0[10] = 1; /* wbfs_version */

            /* Disc table: slot 0 occupied */
            block0[12] = 1;

            /* Preserve or write INODE INFO into disc header */
            if (h->has_inode) {
                h->inode.n_hd_sec = n_hd_sec;
                h->inode.hd_sec_sz_s = 9;
                h->inode.wbfs_sec_sz_s = h->wbfs_sec_sz_s;
                inode_info_write(h->disc_header, &h->inode);
            }

            /* Disc info for slot 0 at offset hd_sec_sz */
            memcpy(block0 + h->hd_sec_sz, h->disc_header, 0x100);

            /* wlba table */
            tbl = block0 + h->hd_sec_sz + 0x100;
            for (i = 0; i < h->wlba_entries; i++)
                write_be16(tbl + i * 2, h->wlba[i]);

            /* FBT at fbt_lba */
            fbt = block0 + (uint64_t)fbt_lba * h->hd_sec_sz;
            fbt_rebuild(fbt, fbt_bytes, h->next_file_sec,
                        h->wlba, h->wlba_entries);

            /* Write entire block 0 */
            fseek(h->fp, 0, SEEK_SET);
            fwrite(block0, 1, h->wbfs_sec_sz, h->fp);
            free(block0);
        }
    }

    fclose(h->fp);
    h->fp = NULL;
    free(h->wlba);
    free(h);
    return 0;
}

/* ---- High-level conversions ---- */

WT_API int convert_iso_to_wbfs(const char *iso_path, const char *wbfs_path,
                               uint64_t disc_size, uint8_t sec_shift,
                               progress_fn cb, void *user) {
    FILE *iso;
    WbfsWriteHandle *wh = NULL;
    uint8_t disc_header[0x100];
    uint32_t sec_sz = 1u << sec_shift;
    uint32_t n_sec;
    uint8_t *buf;
    uint32_t i;
    int ret;

    if (disc_size == 0) disc_size = WII_DISC_SL;
    n_sec = (uint32_t)(disc_size / sec_sz);

    iso = fopen(iso_path, "rb");
    if (!iso) return -1;

    /* Auto-detect disc size from file size */
    if (disc_size == WII_DISC_SL) {
        uint64_t fsz;
        _fseeki64(iso, 0, SEEK_END);
        fsz = (uint64_t)_ftelli64(iso);
        if (fsz > WII_DISC_SL)
            disc_size = WII_DISC_DL;
        n_sec = (uint32_t)(disc_size / sec_sz);
        fseek(iso, 0, SEEK_SET);
    }

    if (fread(disc_header, 1, 0x100, iso) != 0x100) {
        fclose(iso); return -2;
    }

    ret = wbfs_write_start(wbfs_path, disc_header, disc_size, sec_shift, &wh);
    if (ret != 0) { fclose(iso); return ret; }

    buf = (uint8_t *)malloc(sec_sz);
    if (!buf) { fclose(iso); return -3; }

    for (i = 0; i < n_sec; i++) {
        uint64_t offset = (uint64_t)i * sec_sz;
        size_t got;
        _fseeki64(iso, (__int64)offset, SEEK_SET);

        got = fread(buf, 1, sec_sz, iso);
        if (got < sec_sz)
            memset(buf + got, 0, sec_sz - got);

        if (buf_is_zero(buf, sec_sz)) {
            /* skip zero sector */
        } else if (junk_compare(disc_header, offset, buf, sec_sz)) {
            /* skip junk sector */
        } else {
            wbfs_write_sector(wh, i, buf);
        }

        if (cb) cb(i + 1, n_sec, user);
    }

    free(buf);
    fclose(iso);
    return wbfs_write_finish(wh);
}

WT_API int convert_wbfs_to_iso(const char *wbfs_path, const char *iso_path,
                               int regen_junk, progress_fn cb, void *user) {
    WbfsHandle *rh = NULL;
    FILE *iso;
    uint8_t *buf;
    uint32_t i;
    int ret;

    ret = wbfs_open(wbfs_path, &rh);
    if (ret != 0) return ret;

    iso = fopen(iso_path, "wb");
    if (!iso) { wbfs_close(rh); return -1; }

    buf = (uint8_t *)malloc(rh->wbfs_sec_sz);
    if (!buf) { fclose(iso); wbfs_close(rh); return -2; }

    /* Pre-allocate the full ISO file using actual disc size */
    {
        uint64_t iso_size = rh->disc_size;
        _fseeki64(iso, (__int64)(iso_size - 1), SEEK_SET);
        fputc(0, iso);
    }

    for (i = 0; i < rh->n_wbfs_sec; i++) {
        uint64_t offset = (uint64_t)i << rh->wbfs_sec_sz_s;

        if (rh->wlba[i] != 0) {
            ret = wbfs_read_sector(rh, i, buf);
            if (ret < 0) break;
            _fseeki64(iso, (__int64)offset, SEEK_SET);
            fwrite(buf, 1, rh->wbfs_sec_sz, iso);
        } else if (regen_junk) {
            junk_fill(rh->disc_header, offset, buf, rh->wbfs_sec_sz);
            _fseeki64(iso, (__int64)offset, SEEK_SET);
            fwrite(buf, 1, rh->wbfs_sec_sz, iso);
        }

        if (cb) cb(i + 1, rh->n_wbfs_sec, user);
    }

    free(buf);
    fclose(iso);
    wbfs_close(rh);
    return 0;
}
