#pragma once
#include "story.h"
#include "voice_pack.h"

typedef struct {
    const story_t *story;
    int battery;
    bool playing, storage_ok, keys_ok, audio_ok;
    const voice_pack_image_t *image;
} story_view_t;

// Caller holds the display lock for both full renders and incremental updates.
#ifdef STORY_V2
void story_profile_tick(const story_view_t *view);
#endif
void story_render(const story_view_t *view);
