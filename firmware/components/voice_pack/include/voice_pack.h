#pragma once
#include "voice_pack_provider.h"

#define VOICE_PACK_MOCK_MS 600

// Initialize once before play. Empty/unrecognized storage is a valid mock pack.
// Single controller, non-blocking commands. Only the worker touches the codec.
#ifdef STORY_V2
bool story_audio(uint16_t book, uint16_t card, vp_mount_t *pack, vp_blob_t *clip);
#endif
bool voice_pack_init(void);
void voice_pack_play(uint16_t book_id, uint16_t card_id);
void voice_pack_stop(void);
bool voice_pack_is_playing(void);
void voice_pack_set_volume(uint8_t percent);

typedef struct {
    uint16_t book, card;
    uint16_t pixels[VP_IMAGE_W * VP_IMAGE_H];
} voice_pack_image_t;

// The caller owns the destination. The worker never touches the LVGL source.
void voice_pack_request_image(uint16_t book_id, uint16_t card_id);
bool voice_pack_take_image(voice_pack_image_t *image);
