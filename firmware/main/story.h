#pragma once
#include "story_cards.h"
#include "story_keys.h"

typedef enum { CARD_STATE_UNSEEN, CARD_STATE_WEAK, CARD_STATE_KNOWN } card_state_t;
typedef enum { HOME, SETTINGS, FRONT, BACK, FEEDBACK, COMPLETE, SHELF, PROFILE } story_page_t;
typedef enum { MENU_BOOK, MENU_ORDERED, MENU_REVIEW, MENU_COUNT } story_menu_t;
typedef enum { SET_SLEEP, SET_LIGHT, SET_VOLUME, SET_THEME, SET_COUNT } story_option_t;
typedef enum { NOTICE_NONE, NOTICE_EMPTY, NOTICE_NO_WEAK } story_notice_t;
typedef enum { PAPER, NIGHT, CONTRAST } story_theme_t;

enum {
    STORY_SCHEMA = 1,
    STORY_REDRAW = 1 << 0, STORY_PLAY = 1 << 1, STORY_STOP = 1 << 2, STORY_SAVE = 1 << 3,
};
typedef struct {
    uint8_t resume; // zero = start with the character cover
#ifdef STORY_V2
    uint8_t review_next;
#endif
    uint8_t state[STORY_CAPACITY]; // card id minus one, no cover slot
} book_progress_t;

// Only this versioned, byte-only layout is persisted. Counts are derived.
typedef struct {
    uint8_t version, book, options[SET_COUNT];
    book_progress_t progress[STORY_BOOKS];
} story_record_t;
typedef struct { unsigned known, weak, total, percent; } story_stats_t;
typedef struct {
    story_record_t data;
    story_keys_t keys;
    story_page_t page;
    story_menu_t menu;
    story_option_t option;
    story_notice_t notice;
    uint8_t preview, card, selection, advances;
    bool editing, review, asleep, was_playing, autoplay, dirty;
    uint32_t idle_since, page_since, changed_at, notice_since;
} story_t;

bool story_valid(const story_record_t *record);
void story_init(story_t *s, const story_record_t *saved, uint32_t now);
story_stats_t story_stats(const story_t *s);
card_state_t story_status(const story_t *s);
uint8_t story_value(const story_t *s, story_option_t opt);
unsigned story_level(const story_t *s, story_option_t opt);
unsigned story_press(story_t *s, story_press_t press, uint32_t now);
unsigned story_step(story_t *s, story_key_t raw, uint32_t now, bool playing);
