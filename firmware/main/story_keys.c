#include "story_keys.h"

story_press_t story_keys_sample(story_keys_t *k, story_key_t raw, uint32_t now, bool suppress) {
    if (raw == KEY_INVALID) {
        // A failed ADC conversion cannot create a press or extend a valid candidate.
        k->candidate = k->stable;
        k->changed = now;
        return PRESS_NONE;
    }
    if (k->candidate != raw) {
        k->candidate = raw;
        k->changed = now;
    }
    bool settled = now - k->changed >= STORY_DEBOUNCE_MS;
    // A second depression that *started* in the window can finish debouncing later.
    bool in_window = raw == KEY_OK && k->changed - k->released <= STORY_DOUBLE_MS;
    if (k->pending && !in_window && (now - k->released >= STORY_DOUBLE_MS ||
                                   (settled && raw != KEY_NONE))) {
        k->pending = false;
        return suppress ? PRESS_NONE : PRESS_ONE;
    }
    if (k->stable == KEY_NONE && raw != KEY_NONE && settled) {
        k->stable = raw;
        k->down = k->changed;
        k->consumed = suppress;
        k->second = k->pending && in_window;
        k->pending = false;
        if (suppress || raw == KEY_OK) return PRESS_TOUCH;
        return raw == KEY_UP ? PRESS_UP : PRESS_DOWN;
    }
    // Ignore neighbouring windows during a press. Require a stable release.
    if (k->stable != KEY_NONE && raw == KEY_NONE && settled) {
        story_key_t key = k->stable;
        k->stable = KEY_NONE;
        if (k->consumed || key != KEY_OK || suppress) return PRESS_NONE;
        if (k->changed - k->down >= STORY_LONG_MS) return PRESS_HOLD;
        if (k->second) return PRESS_TWO;
        k->released = k->changed;
        k->pending = true;
    } else if (k->stable == KEY_OK && raw == KEY_OK && !k->consumed &&
               now - k->down >= STORY_LONG_MS) {
        k->consumed = true;
        return suppress ? PRESS_NONE : PRESS_HOLD;
    }
    return PRESS_NONE;
}
