#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum {
    VP_IMAGE_W = 56, VP_IMAGE_H = 32,
    VP_IMAGE_BYTES = VP_IMAGE_W * VP_IMAGE_H * 2,
    VP_HEADER = 32, VP_ENTRY = 28, VP_MAX_ENTRIES = 256,
    VP_PCM16 = 1, VP_MULAW = 2
};

// A provider has no LVGL/IDF dependencies. Call read only from a worker.
typedef struct {
    void *context;
    uint32_t capacity;
    bool (*read)(void *context, uint32_t offset, void *dst, size_t bytes);
} voice_pack_provider_t;

typedef struct {
    voice_pack_provider_t io;
    uint32_t rate, codec, count, length;
} vp_mount_t;
typedef struct { uint32_t offset, length, crc; } vp_blob_t;
typedef struct { uint16_t book, card; vp_blob_t audio, image; } vp_entry_t;

bool vp_mount(vp_mount_t *pack, voice_pack_provider_t source);
bool vp_lookup(const vp_mount_t *pack, uint16_t book, uint16_t card, vp_entry_t *result);
bool vp_read(const vp_mount_t *pack, vp_blob_t blob, uint32_t offset, void *dst, size_t bytes);
bool vp_check(const vp_mount_t *pack, vp_blob_t blob);
int16_t vp_mulaw_decode(uint8_t sample);
