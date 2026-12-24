#pragma once
#include <stdbool.h>
#include <stdint.h>

// All interaction times, in milliseconds on the monotonic clock.
enum {
    STORY_DEBOUNCE_MS = 25,
    STORY_DOUBLE_MS = 280,
    STORY_LONG_MS = 700,
    STORY_AUTOPLAY_MS = 150,
    STORY_FEEDBACK_MS = 400,
    STORY_NOTICE_MS = 1200,
#ifdef STORY_V2
    STORY_CHECKPOINT_MS = 30000,
#else
    STORY_CHECKPOINT_MS = 1800,
#endif
    STORY_SAMPLE_MS = 5,
};

typedef enum { KEY_NONE, KEY_UP, KEY_DOWN, KEY_OK, KEY_INVALID } story_key_t;
typedef enum {
    PRESS_NONE, PRESS_TOUCH, PRESS_UP, PRESS_DOWN, PRESS_ONE, PRESS_TWO, PRESS_HOLD
} story_press_t;

typedef struct {
    story_key_t candidate, stable;
    uint32_t changed, down, released;
    bool pending, second, consumed;
} story_keys_t;

// Samples come from the BSP voltage windows, not its 180/500 ms gestures.
// suppress latches on stable key-down, including through a held wake key.
story_press_t story_keys_sample(story_keys_t *k, story_key_t raw, uint32_t now, bool suppress);
