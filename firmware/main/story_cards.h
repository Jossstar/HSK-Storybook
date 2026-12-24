#pragma once
#include <stdint.h>

#ifdef STORY_V2
#include "layout_v2_generated.h"
#define STORY_BOOKS V2_MAX_BOOKS_PER_INSTALL
#else
#define STORY_BOOKS 2
#endif
#define STORY_CAPACITY 60

typedef struct {
    const char *zh;
    const char *en;
    const char *gloss;
    const char *pinyin;
} story_card_t;

#include <stdbool.h>
#include <stddef.h>
bool story_load(const void *bytes, size_t length);
const char *story_title(uint16_t book);
uint16_t story_volume(void);
uint8_t story_level_slot(void);

// Book IDs are one-based. Card zero is a cover, never a sentence.
uint8_t story_total(uint16_t book);
const story_card_t *story_card(uint16_t book, uint16_t id);
const char *story_category(uint16_t book, uint16_t id);
