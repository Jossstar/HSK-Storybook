#pragma once
#include "story_cards.h"
#include "voice_pack_provider.h"

typedef struct {
    uint16_t id;
    uint8_t level, count;
    uint32_t version;
    const uint8_t *table, *text;
} story_book_t;

typedef struct {
    const uint8_t *data;
    uint8_t x, y, w, h, frames;
} story_slot_t;

typedef struct {
    uint16_t palette[16];
    story_slot_t slot[8];
    uint8_t count, fps;
} story_animation_t;

typedef struct {
    char role[17];
    uint8_t count;
    story_book_t book[STORY_BOOKS];
    const uint8_t *gallery;
    const uint16_t *profile;
    story_animation_t animation;
    bool show;
} story_library_t;

extern story_library_t library;
#ifdef ESP_PLATFORM
bool story_mount(void);
#else
bool story_mount_sized(const uint8_t *a, const uint8_t *b, const uint8_t *gallery,
                       const uint8_t *profile, size_t profile_size);
bool story_mount(const uint8_t *a, const uint8_t *b, const uint8_t *gallery, const uint8_t *profile);
#endif
const uint16_t *story_picture(unsigned book, unsigned card, unsigned *width, unsigned *height);
bool story_audio(uint16_t book, uint16_t card, vp_mount_t *pack, vp_blob_t *clip);
