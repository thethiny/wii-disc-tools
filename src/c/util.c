#include "wiitools.h"
#include "sha1.h"

WT_API int buf_is_zero(const uint8_t *buf, uint32_t len) {
    const uint64_t *p64 = (const uint64_t *)buf;
    uint32_t i;

    uint32_t n64 = len / 8;
    for (i = 0; i < n64; i++) {
        if (p64[i] != 0) return 0;
    }
    for (i = n64 * 8; i < len; i++) {
        if (buf[i] != 0) return 0;
    }
    return 1;
}

WT_API void sha1_calc(const uint8_t *data, uint32_t len, uint8_t out[20]) {
    SHA1_CTX ctx;
    sha1_init(&ctx);
    sha1_update(&ctx, data, len);
    sha1_final(&ctx, out);
}
