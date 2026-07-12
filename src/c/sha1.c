/* SHA-1 implementation based on RFC 3174 */
#include "sha1.h"
#include <string.h>

#define ROL(v, n) (((v) << (n)) | ((v) >> (32 - (n))))

static void sha1_transform(uint32_t state[5], const uint8_t block[64]) {
    uint32_t w[80];
    uint32_t a, b, c, d, e, f, k, temp;
    int i;

    for (i = 0; i < 16; i++) {
        w[i] = ((uint32_t)block[i*4] << 24) |
               ((uint32_t)block[i*4+1] << 16) |
               ((uint32_t)block[i*4+2] << 8) |
               ((uint32_t)block[i*4+3]);
    }
    for (i = 16; i < 80; i++) {
        w[i] = ROL(w[i-3] ^ w[i-8] ^ w[i-14] ^ w[i-16], 1);
    }

    a = state[0]; b = state[1]; c = state[2]; d = state[3]; e = state[4];

    for (i = 0; i < 80; i++) {
        if (i < 20)      { f = (b & c) | ((~b) & d);            k = 0x5A827999; }
        else if (i < 40) { f = b ^ c ^ d;                       k = 0x6ED9EBA1; }
        else if (i < 60) { f = (b & c) | (b & d) | (c & d);    k = 0x8F1BBCDC; }
        else              { f = b ^ c ^ d;                       k = 0xCA62C1D6; }

        temp = ROL(a, 5) + f + e + k + w[i];
        e = d; d = c; c = ROL(b, 30); b = a; a = temp;
    }

    state[0] += a; state[1] += b; state[2] += c; state[3] += d; state[4] += e;
}

void sha1_init(SHA1_CTX *ctx) {
    ctx->state[0] = 0x67452301;
    ctx->state[1] = 0xEFCDAB89;
    ctx->state[2] = 0x98BADCFE;
    ctx->state[3] = 0x10325476;
    ctx->state[4] = 0xC3D2E1F0;
    ctx->count = 0;
}

void sha1_update(SHA1_CTX *ctx, const uint8_t *data, size_t len) {
    size_t i, idx;
    idx = (size_t)(ctx->count & 63);
    ctx->count += len;

    for (i = 0; i < len; i++) {
        ctx->buffer[idx++] = data[i];
        if (idx == 64) {
            sha1_transform(ctx->state, ctx->buffer);
            idx = 0;
        }
    }
}

void sha1_final(SHA1_CTX *ctx, uint8_t digest[20]) {
    uint8_t pad[64];
    uint64_t bits = ctx->count * 8;
    size_t idx = (size_t)(ctx->count & 63);
    int i;

    memset(pad, 0, sizeof(pad));
    pad[0] = 0x80;

    if (idx < 56) {
        sha1_update(ctx, pad, 56 - idx);
    } else {
        sha1_update(ctx, pad, 64 - idx + 56);
    }

    pad[0] = (uint8_t)(bits >> 56);
    pad[1] = (uint8_t)(bits >> 48);
    pad[2] = (uint8_t)(bits >> 40);
    pad[3] = (uint8_t)(bits >> 32);
    pad[4] = (uint8_t)(bits >> 24);
    pad[5] = (uint8_t)(bits >> 16);
    pad[6] = (uint8_t)(bits >> 8);
    pad[7] = (uint8_t)(bits);
    sha1_update(ctx, pad, 8);

    for (i = 0; i < 5; i++) {
        digest[i*4]   = (uint8_t)(ctx->state[i] >> 24);
        digest[i*4+1] = (uint8_t)(ctx->state[i] >> 16);
        digest[i*4+2] = (uint8_t)(ctx->state[i] >> 8);
        digest[i*4+3] = (uint8_t)(ctx->state[i]);
    }
}
