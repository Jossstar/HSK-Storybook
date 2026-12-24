#include "voice_pack_provider.h"
#include <string.h>

static uint16_t get16(const uint8_t *p) {
    return (uint16_t)(p[0] | (uint16_t)p[1] << 8);
}

static uint32_t get32(const uint8_t *p) {
    return get16(p) | (uint32_t)get16(p + 2) << 16;
}

static uint32_t crc_step(uint32_t crc, const uint8_t *bytes, size_t length) {
    while (length--) {
        crc ^= *bytes++;
        for (unsigned i = 0; i != 8; ++i)
            crc = (crc >> 1) ^ ((crc & 1) ? 0xedb88320u : 0);
    }
    return crc;
}

bool vp_read(const vp_mount_t *p, vp_blob_t b, uint32_t pos, void *dst, size_t bytes) {
    return p && p->io.read && dst && bytes && b.offset <= p->length &&
           b.length <= p->length - b.offset && pos <= b.length && bytes <= b.length - pos &&
           p->io.read(p->io.context, b.offset + pos, dst, bytes);
}

bool vp_check(const vp_mount_t *p, vp_blob_t b) {
    uint8_t chunk[512];
    uint32_t crc = UINT32_MAX;
    for (uint32_t pos = 0; pos < b.length;) {
        size_t n = b.length - pos;
        if (n > sizeof(chunk)) n = sizeof(chunk);
        if (!vp_read(p, b, pos, chunk, n)) return false;
        crc = crc_step(crc, chunk, n);
        pos += n;
    }
    return b.length && ~crc == b.crc;
}

static vp_blob_t blob(const uint8_t *p) {
    return (vp_blob_t){get32(p), get32(p + 4), get32(p + 8)};
}

static bool entry(const vp_mount_t *p, uint32_t index, vp_entry_t *e, uint32_t *crc) {
    uint8_t bytes[VP_ENTRY];
    if (index >= p->count ||
        !p->io.read(p->io.context, VP_HEADER + index * VP_ENTRY, bytes, sizeof(bytes))) return false;
    if (crc) *crc = crc_step(*crc, bytes, sizeof(bytes));
    *e = (vp_entry_t){get16(bytes), get16(bytes + 2), blob(bytes + 4), blob(bytes + 16)};
    return true;
}

static bool advance(vp_blob_t b, uint32_t *cursor, uint32_t limit) {
    if (!b.length) return !b.offset && !b.crc;
    if (b.offset != *cursor || b.length > limit - *cursor) return false;
    *cursor += b.length;
    return true;
}

bool vp_mount(vp_mount_t *out, voice_pack_provider_t source) {
    uint8_t h[VP_HEADER];
    if (!out) return false;
    *out = (vp_mount_t){0};
    if (!source.read || source.capacity < sizeof(h) ||
        !source.read(source.context, 0, h, sizeof(h)) ||
        memcmp(h, "VPK1", 4) || get16(h + 4) != 1) return false;
    vp_mount_t p = {
        .io = source, .count = get16(h + 6), .length = get32(h + 8),
        .rate = get32(h + 16), .codec = get32(h + 20)
    };
    if (!p.count || p.count > VP_MAX_ENTRIES || p.length > source.capacity ||
        (p.rate != 8000 && p.rate != 16000) ||
        (p.codec != VP_PCM16 && p.codec != VP_MULAW)) return false;
    vp_blob_t meta = {VP_HEADER + p.count * VP_ENTRY, get32(h + 12), get32(h + 28)};
    if (meta.length > 65536 || !vp_check(&p, meta)) return false;
    uint32_t cursor = meta.offset + meta.length, previous = 0;
    uint32_t crc = crc_step(UINT32_MAX, h, 24);
    for (uint32_t i = 0; i < p.count; ++i) {
        vp_entry_t e;
        if (!entry(&p, i, &e, &crc)) return false;
        uint32_t id = ((uint32_t)e.book << 16) | e.card;
        if (!e.book || id <= previous || (!e.audio.length && !e.image.length) ||
            (p.codec == VP_PCM16 && (e.audio.length & 1)) ||
            (e.image.length && e.image.length != VP_IMAGE_BYTES) ||
            !advance(e.audio, &cursor, p.length) || !advance(e.image, &cursor, p.length))
            return false;
        previous = id;
    }
    if (cursor != p.length || ~crc != get32(h + 24)) return false;
    *out = p;
    return true;
}

bool vp_lookup(const vp_mount_t *p, uint16_t book, uint16_t card, vp_entry_t *result) {
    if (!p || !result) return false;
    uint32_t lo = 0, hi = p->count;
    while (lo < hi) {
        uint32_t m = lo + (hi - lo) / 2;
        vp_entry_t e;
        if (!entry(p, m, &e, NULL)) return false;
        if (e.book == book && e.card == card) {
            *result = e;
            return true;
        }
        if (e.book < book || (e.book == book && e.card < card)) lo = m + 1;
        else hi = m;
    }
    return false;
}

int16_t vp_mulaw_decode(uint8_t sample) {
    uint8_t u = (uint8_t)~sample;
    int magnitude = (((u & 15) << 3) + 132) << ((u >> 4) & 7);
    return (int16_t)((u & 0x80) ? 132 - magnitude : magnitude - 132);
}
