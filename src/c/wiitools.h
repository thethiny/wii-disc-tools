#ifndef WIITOOLS_H
#define WIITOOLS_H

#include <stdint.h>
#include <stddef.h>

#ifdef _WIN32
  #ifdef WIITOOLS_EXPORTS
    #define WT_API __declspec(dllexport)
  #else
    #define WT_API __declspec(dllimport)
  #endif
#else
  #define WT_API
#endif

#define WII_DISC_SL 4699979776ULL
#define WII_DISC_DL 8511160320ULL

/* ---- INODE INFO (Wiimms extension, offset 0x80-0xFF in disc header) ---- */

#define WBFS_INODE_INFO_OFF   0x80
#define WBFS_INODE_INFO_SIZE  0x80
#define WBFS_INODE_INFO_CMP   10

typedef struct {
    uint8_t  magic[4];        /* "WBFS" */
    uint32_t n_hd_sec;        /* BE: copy from WBFS header */
    uint8_t  hd_sec_sz_s;
    uint8_t  wbfs_sec_sz_s;
    uint8_t  wbfs_version;
    uint8_t  head_padding;
    uint32_t info_version;    /* BE: == 1 */
    uint64_t itime;           /* BE: insertion time */
    uint64_t mtime;           /* BE: last modification time */
    uint64_t ctime;           /* BE: last status change time */
    uint64_t atime;           /* BE: last access time */
    uint64_t dtime;           /* BE: deletion time */
} WbfsInodeInfo;

/* ---- WBFS ---- */

typedef struct WbfsHandle WbfsHandle;
typedef struct WbfsWriteHandle WbfsWriteHandle;

typedef struct {
    uint32_t hd_sec_sz;
    uint32_t wbfs_sec_sz;
    uint32_t n_wbfs_sec;
    uint32_t n_used_sec;
    uint64_t disc_size;
    uint8_t  disc_header[0x100];
    char     disc_id[7];
    int      has_inode_info;
    WbfsInodeInfo inode_info;
    uint16_t wlba_table[8192];
    uint8_t  fbt[1024];       /* rebuilt free blocks table */
    uint32_t fbt_bytes;       /* actual FBT size in bytes */
    uint32_t n_wbfs_sec_total;/* total WBFS blocks on device */
} WbfsInfo;

WT_API int      wbfs_open(const char *path, WbfsHandle **out);
WT_API void     wbfs_close(WbfsHandle *h);
WT_API int      wbfs_get_info(WbfsHandle *h, WbfsInfo *info);
WT_API int      wbfs_read_sector(WbfsHandle *h, uint32_t disc_idx, uint8_t *buf);

WT_API int      wbfs_write_start(const char *path, const uint8_t *disc_header,
                                 uint64_t disc_size, uint8_t sec_shift,
                                 WbfsWriteHandle **out);
WT_API int      wbfs_write_sector(WbfsWriteHandle *h, uint32_t disc_idx,
                                  const uint8_t *data);
WT_API int      wbfs_write_finish(WbfsWriteHandle *h);

/* ---- Junk Data PRNG ---- */

WT_API void     junk_fill(const uint8_t disc_id[6], uint64_t disc_offset,
                          uint8_t *buf, uint32_t len);
WT_API int      junk_compare(const uint8_t disc_id[6], uint64_t disc_offset,
                             const uint8_t *buf, uint32_t len);

/* ---- High-level conversions (all I/O in C, no Python overhead) ---- */

typedef void (*progress_fn)(uint32_t done, uint32_t total, void *user);

WT_API int      convert_iso_to_wbfs(const char *iso_path, const char *wbfs_path,
                                    uint64_t disc_size, uint8_t sec_shift,
                                    progress_fn cb, void *user);
WT_API int      convert_wbfs_to_iso(const char *wbfs_path, const char *iso_path,
                                    int regen_junk, progress_fn cb, void *user);

/* ---- Utilities ---- */

WT_API int      buf_is_zero(const uint8_t *buf, uint32_t len);
WT_API void     sha1_calc(const uint8_t *data, uint32_t len, uint8_t out[20]);

#endif
