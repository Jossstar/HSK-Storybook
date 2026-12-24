#include "story.h"
#ifdef STORY_V2
#include "story_v2.h"
#endif

static const unsigned seconds[] = {30, 60, 120, 300, 0};
static const unsigned light[] = {20, 40, 60, 80, 100};
static const unsigned volume[] = {0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100};
#define LENGTH(a) (sizeof(a) / sizeof((a)[0]))
static const uint8_t levels[] = {LENGTH(seconds), LENGTH(light), LENGTH(volume), 3};

bool story_valid(const story_record_t *r) {
    if (!r || r->version != STORY_SCHEMA || !r->book || r->book > STORY_BOOKS) return false;
    for (unsigned i = 0; i < SET_COUNT; ++i)
        if (r->options[i] >= levels[i]) return false;
    for (unsigned i = 0; i < STORY_BOOKS; ++i) {
#ifdef STORY_V2
        if (r->progress[i].review_next>story_total(i+1)) return false;
#endif
        if (r->progress[i].resume > story_total(i + 1)) return false;
        for (unsigned j = 0; j < STORY_CAPACITY; ++j)
            if (r->progress[i].state[j] > CARD_STATE_KNOWN) return false;
    }
    return true;
}

void story_init(story_t *s, const story_record_t *saved, uint32_t now) {
    *s = (story_t){
        .data = {.version = STORY_SCHEMA, .book = story_level_slot(), .options = {1, 3, 5, PAPER}},
        .page = HOME, .menu = MENU_ORDERED, .idle_since = now
    };
    if (story_valid(saved)) s->data = *saved;
#ifdef STORY_V2
    if (!story_total(s->data.book)) s->data.book=1;
    s->selection=s->data.book-1;
    if (!library.profile || library.show) s->page=PROFILE;
    s->page_since=now;
#endif
}

uint8_t story_value(const story_t *s, story_option_t opt) {
    return s->editing && s->option == opt ? s->preview : s->data.options[opt];
}

unsigned story_level(const story_t *s, story_option_t opt) {
    uint8_t v = story_value(s, opt);
    switch (opt) {
        case SET_SLEEP: return seconds[v];
        case SET_VOLUME: return volume[v];
        case SET_LIGHT: return light[v];
        default: return v;
    }
}

story_stats_t story_stats(const story_t *s) {
    story_stats_t stats = {.total = story_total(s->data.book)};
    const book_progress_t *book = &s->data.progress[s->data.book - 1];
    for (unsigned i = 0; i < stats.total; ++i) {
        stats.known += book->state[i] == CARD_STATE_KNOWN;
        stats.weak += book->state[i] == CARD_STATE_WEAK;
    }
    if (stats.total) stats.percent = 100 * stats.known / stats.total;
    return stats;
}

card_state_t story_status(const story_t *s) {
    if (!s->card || s->card > story_total(s->data.book)) return CARD_STATE_UNSEEN;
    return (card_state_t)s->data.progress[s->data.book - 1].state[s->card - 1];
}

static void dirty(story_t *s, uint32_t now) {
#ifdef STORY_V2
    if (!s->dirty) s->changed_at=now;
#else
    s->changed_at = now;
#endif
    s->dirty = true;
}

static unsigned save(story_t *s) {
    if (!s->dirty) return 0;
    s->dirty = false;
    s->advances=0;
    return STORY_SAVE;
}

static unsigned page(story_t *s, story_page_t where, uint32_t now) {
    s->page = where;
    s->page_since = now;
    s->autoplay = where == FRONT && s->card != 0;
    s->notice = NOTICE_NONE;
    if (where == HOME) {
        s->review = false;
        s->editing = false;
        s->card = 0;
    }
    return STORY_REDRAW | STORY_STOP;
}

static uint8_t next_weak(const story_t *s, uint8_t after) {
    const book_progress_t *book = &s->data.progress[s->data.book - 1];
    for (unsigned i = after; i < story_total(s->data.book); ++i)
        if (book->state[i] == CARD_STATE_WEAK) return i + 1;
    return 0;
}

static unsigned advance(story_t *s, uint32_t now) {
    book_progress_t *book = &s->data.progress[s->data.book - 1];
    if (s->review) {
        s->card = next_weak(s, s->card); // each weak sentence at most once per pass
#ifdef STORY_V2
        book->review_next=s->card;
        dirty(s,now);
#endif
    } else {
        s->card = s->card < story_total(s->data.book) ? s->card + 1 : 0;
        book->resume = s->card;
        dirty(s, now);
    }
#ifdef STORY_V2
    ++s->advances;
#endif
    if (s->card) return page(s, FRONT, now);
    unsigned effects = page(s, COMPLETE, now);
    return effects | save(s);
}

static unsigned home(story_t *s, story_press_t key, uint32_t now) {
    if (key == PRESS_HOLD) {
        s->option = SET_SLEEP;
        return page(s, SETTINGS, now);
    }
    if (key == PRESS_UP || key == PRESS_DOWN) {
        s->menu = (s->menu + (key == PRESS_UP ? MENU_COUNT - 1 : 1)) % MENU_COUNT;
        s->notice = NOTICE_NONE;
        return STORY_REDRAW;
    }
    if (key != PRESS_ONE) return 0;
    if (s->menu == MENU_BOOK) {
#ifdef STORY_V2
        s->selection=s->data.book-1;
        return page(s,SHELF,now);
#else
        s->data.book = s->data.book % STORY_BOOKS + 1;
        s->notice = NOTICE_NONE;
        dirty(s, now);
        return STORY_REDRAW;
#endif
    }
    bool review = s->menu == MENU_REVIEW;
    uint8_t start = review ? next_weak(s, 0) : s->data.progress[s->data.book - 1].resume;
#ifdef STORY_V2
    unsigned rev=s->data.progress[s->data.book-1].review_next;
    if (review && rev && next_weak(s,rev-1)) start=next_weak(s,rev-1);
#endif
    if ((review && !start) || !story_total(s->data.book)) {
        s->notice = review ? NOTICE_NO_WEAK : NOTICE_EMPTY;
        s->notice_since = now;
        return STORY_REDRAW;
    }
    s->card = start;
    s->review = review;
    return page(s, FRONT, now);
}

static unsigned settings(story_t *s, story_press_t key, uint32_t now) {
    if (key == PRESS_UP || key == PRESS_DOWN) {
        unsigned count = s->editing ? levels[s->option] : SET_COUNT;
        if (s->editing) s->preview = (s->preview + (key == PRESS_UP ? 1 : count - 1)) % count;
        else s->option = (s->option + (key == PRESS_UP ? count - 1 : 1)) % count;
        return STORY_REDRAW;
    }
    if (key == PRESS_HOLD) {
        if (!s->editing) return page(s, HOME, now);
        s->editing = false;  // preview never entered the save snapshot
        return STORY_REDRAW;
    }
    if (key == PRESS_ONE) {
        if (s->editing) {
            s->editing = false;
            if (s->data.options[s->option] != s->preview) {
                s->data.options[s->option] = s->preview;
                dirty(s, now);
                return STORY_REDRAW | save(s);
            }
        } else {
            s->preview = s->data.options[s->option];
            s->editing = true;
        }
        return STORY_REDRAW;
    }
    return 0;
}

unsigned story_press(story_t *s, story_press_t key, uint32_t now) {
    if (key == PRESS_NONE) return 0;
    s->idle_since = now;
    if (s->asleep) {
        s->asleep = false;
        return STORY_REDRAW;
    }
    if (key == PRESS_TOUCH) return 0;
    switch (s->page) {
#ifdef STORY_V2
        case PROFILE: return key==PRESS_ONE ? page(s,HOME,now) : 0;
        case SHELF:
            if (key==PRESS_HOLD) return page(s,HOME,now);
            if (!library.count) return 0;
            if (key==PRESS_UP || key==PRESS_DOWN) {
                s->selection=(s->selection+(key==PRESS_UP ? library.count-1 : 1))%library.count;
                return STORY_REDRAW;
            }
            if (key!=PRESS_ONE) return 0;
            s->data.book=s->selection+1;
            s->menu=MENU_ORDERED;
            dirty(s,now);
            return home(s,PRESS_ONE,now) | save(s);
        case HOME:
            if (key==PRESS_TWO) return page(s,PROFILE,now);
            return home(s,key,now);
#else
        case HOME: return home(s, key, now);
#endif
        case SETTINGS: return settings(s, key, now);
        case FRONT:
        case BACK:
            if (key == PRESS_ONE) {
                s->autoplay = false;
                return STORY_PLAY; // play replaces the old job, including a delayed auto-play
            }
            if (s->page == FRONT) {
                if (key == PRESS_TWO) return page(s, BACK, now);
                if (key == PRESS_HOLD) {
                    unsigned effects = page(s, HOME, now);
                    return effects | save(s);
                }
                return 0;
            }
            if (key == PRESS_HOLD) return page(s, FRONT, now);
            if (key == PRESS_UP || key == PRESS_DOWN) {
                if (s->card) {
                    uint8_t *status = &s->data.progress[s->data.book - 1].state[s->card - 1];
                    uint8_t mark = key == PRESS_UP ? CARD_STATE_WEAK : CARD_STATE_KNOWN;
                    if (*status != mark) {
                        *status = mark;
                        dirty(s, now);
                    }
                }
                return page(s, FEEDBACK, now);
            }
            return 0;
        case COMPLETE:
            if (key == PRESS_ONE) return page(s, HOME, now);
            return 0;
        default: return 0;
    }
}

unsigned story_step(story_t *s, story_key_t raw, uint32_t now, bool playing) {
    bool suppress = s->asleep || s->page == FEEDBACK;
    story_press_t press = story_keys_sample(&s->keys, raw, now, suppress);
    unsigned effects = story_press(s, press, now);
#ifdef STORY_V2
    if (s->page==PROFILE) s->idle_since=now;
#endif
    if (s->page == FEEDBACK && now - s->page_since >= STORY_FEEDBACK_MS)
        effects |= advance(s, now);
    if (s->notice != NOTICE_NONE && now - s->notice_since >= STORY_NOTICE_MS) {
        s->notice = NOTICE_NONE;
        effects |= STORY_REDRAW;
    }
    if (s->autoplay && now - s->page_since >= STORY_AUTOPLAY_MS) {
        s->autoplay = false;
        effects |= STORY_PLAY;
    }
    if (playing || s->was_playing || (effects & STORY_PLAY) ||
        s->keys.stable != KEY_NONE || s->keys.pending) s->idle_since = now;
    s->was_playing = playing;
    unsigned timeout = story_level(s, SET_SLEEP) * 1000;
    if (!s->asleep && timeout && now - s->idle_since >= timeout) {
        s->asleep = true;
        effects |= STORY_REDRAW;
    }
    if (s->dirty && s->page != FEEDBACK && !playing && !(effects & STORY_PLAY) &&
        (s->advances>=5 || now - s->changed_at >= STORY_CHECKPOINT_MS)) effects |= save(s);
    return effects;
}
