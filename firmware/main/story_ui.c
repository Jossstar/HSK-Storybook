#include "story_ui.h"
#include "story_art.h"
#ifdef STORY_V2
#include "story_v2.h"
#endif
#include "lvgl.h"
#include <stdio.h>
#include <string.h>

LV_FONT_DECLARE(story_11)
LV_FONT_DECLARE(story_12)
LV_FONT_DECLARE(story_22)
LV_FONT_DECLARE(story_14)
LV_FONT_DECLARE(story_16)
LV_FONT_DECLARE(story_18)
LV_FONT_DECLARE(story_20)
LV_FONT_DECLARE(story_26)
LV_FONT_DECLARE(story_32)
LV_FONT_DECLARE(story_40)

typedef struct {
    uint32_t ground, paper, ink, muted, line, top, top_text;
    uint32_t accent, select, edge, warm, gold, tag;
} palette_t;
static const palette_t colors[] = {
    // 默认紫色用于灭霸及未识别的角色。
    {0xeeeaf6,0xfffdff,0x2d2441,0x645a79,0xd8cfe5,0x503173,0xffffff,
     0x633ea0,0xe1d3fa,0x7651ae,0x913817,0xffcf78,0xede4fc},
    {0x171322,0x272138,0xf9f4ff,0xc5b8d7,0x463a5b,0x382659,0xffffff,
     0xd5baff,0x47364b,0xfab64b,0xffaf86,0xffca63,0x3d3057},
    {0x000000,0x111111,0xffffff,0xffffff,0x929292,0x000000,0xffffff,
     0xffe76e,0x2e2606,0xffe76e,0xffbda7,0xffe76e,0x373441}
};
static const palette_t *role_palette(void) {
    static const struct { const char *id, *name; palette_t color; } roles[] = {
        {"hoot", "Hoot", {0xf8efdf,0xfffdf8,0x382519,0x705742,0xe4d1b6,0x69412a,0xffffff,
            0x844511,0xffe2ad,0xa45d19,0x962e26,0xffd47e,0xf8e8cc}},
        {"judy", "Judy", {0xe9f1ff,0xfcfdff,0x172c4a,0x475b79,0xc8d8ee,0x244777,0xffffff,
            0x204f96,0xd1e4ff,0x3671b9,0x983e23,0xffda86,0xe0edff}},
        {"xiaolin", "Xiaolin", {0xe5f5ee,0xfbfffd,0x14382e,0x405f56,0xc2e2d4,0x155a4c,0xffffff,
            0x10604c,0xc5efdd,0x228262,0x963c22,0xffdc8e,0xdaf4e9}},
        {"peter", "Peter", {0xffeded,0xfffcfc,0x351f2d,0x70505a,0xf0ccce,0x9b2037,0xffffff,
            0xa01833,0xffd6dc,0xbf3048,0x314a86,0xffda82,0xffe3e6}},
        {"star", "Star", {0xedecff,0xfefeff,0x242346,0x56567b,0xd2d1ef,0x393979,0xffffff,
            0x424595,0xdcdcff,0x6061ba,0x983918,0xffdc7a,0xe6e6ff}}
    };
#ifdef STORY_V2
    const char *role = library.role;
#else
    const story_card_t *cover = story_card(story_level_slot(), 0);
    const char *role = cover ? cover->en : "";
#endif
    if (!strcmp(role, "spiderman") || !strcmp(role, "Spider-Man")) role = "peter";
    for (size_t i = 0; i < sizeof(roles) / sizeof(roles[0]); ++i)
        if (!strcmp(role, roles[i].id) || !strcmp(role, roles[i].name)) return &roles[i].color;
    return &colors[PAPER];
}
static const palette_t *pal;
static lv_obj_t *root;
// These buffers live longer than their widgets and are modified only under the LVGL lock.
#ifndef STORY_V2
static uint16_t art[VP_IMAGE_W * VP_IMAGE_H];
#endif
static uint16_t icons[MENU_COUNT][STORY_ICON * STORY_ICON];
static lv_image_dsc_t scene, icon[MENU_COUNT];

static lv_obj_t *box(int x, int y, int w, int h, int radius, uint32_t color) {
    if (w <= 0 || h <= 0) return NULL;
    lv_obj_t *obj = lv_obj_create(root);
    lv_obj_remove_style_all(obj);
    lv_obj_remove_flag(obj, LV_OBJ_FLAG_SCROLLABLE | LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_pos(obj, x, y);
    lv_obj_set_size(obj, w, h);
    lv_obj_set_style_bg_color(obj, lv_color_hex(color), 0);
    lv_obj_set_style_bg_opa(obj, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(obj, radius, 0);
    return obj;
}

static void label(int x, int y, int w, const lv_font_t *font, uint32_t color,
                  lv_text_align_t align, const char *text) {
    lv_obj_t *obj = lv_label_create(root);
    lv_obj_remove_style_all(obj);
    lv_obj_set_pos(obj, x, y);
    lv_obj_set_size(obj, w, LV_SIZE_CONTENT);
    lv_obj_set_style_text_font(obj, font, 0);
    lv_obj_set_style_text_color(obj, lv_color_hex(color), 0);
    lv_obj_set_style_text_align(obj, align, 0);
    lv_obj_set_style_text_line_space(obj, 0, 0);
    lv_label_set_long_mode(obj, LV_LABEL_LONG_WRAP);
    lv_label_set_text(obj, text);
}

#define MID(x,y,w,f,c,t) label(x,y,w,&story_##f,c,LV_TEXT_ALIGN_CENTER,t)
#define LEFT(x,y,w,f,c,t) label(x,y,w,&story_##f,c,LV_TEXT_ALIGN_LEFT,t)
#define RIGHT(x,y,w,f,c,t) label(x,y,w,&story_##f,c,LV_TEXT_ALIGN_RIGHT,t)

static void sprite(lv_image_dsc_t *src, const uint16_t *pixels, int x, int y, int w, int h, int scale) {
    *src = (lv_image_dsc_t){
        .header = {.magic = LV_IMAGE_HEADER_MAGIC, .cf = LV_COLOR_FORMAT_RGB565,
                   .w = w, .h = h, .stride = w * 2},
        .data_size = w * h * 2, .data = (const uint8_t *)pixels
    };
    lv_obj_t *obj = lv_image_create(root);
    lv_image_set_src(obj, src);
    lv_image_set_pivot(obj, 0, 0);
    lv_image_set_antialias(obj, false);
    lv_image_set_scale(obj, scale * 256);
    lv_obj_set_pos(obj, x, y);
}

static void panel(int x, int y, int w, int h, bool selected) {
    lv_obj_t *obj = box(x, y, w, h, 10, selected ? pal->select : pal->paper);
    lv_obj_set_style_border_width(obj, selected ? 2 : 1, 0);
    lv_obj_set_style_border_color(obj, lv_color_hex(selected ? pal->edge : pal->line), 0);
}

static void bar(const char *name, int soc) {
    box(0, 0, 240, 35, 0, pal->top);
    LEFT(15, 5, 141, 18, pal->top_text, name);
    char text[16] = "--";
    if (soc >= 0 && soc <= 100) snprintf(text, sizeof(text), "%d%%", soc);
    RIGHT(146, 8, 45, 14, pal->top_text, text);
    box(196, 11, 24, 13, 3, pal->top_text);
    box(220, 15, 2, 5, 1, pal->top_text);
    box(198, 13, 20, 9, 1, pal->top);
    if (soc > 0 && soc <= 100)
        box(199, 14, (18 * soc + 99) / 100, 7, 1, soc <= 15 ? pal->gold : pal->top_text);
}

static void tag(int x, int y, int w, uint32_t bg, uint32_t fg, const char *name) {
    box(x, y, w, 23, 7, bg);
    MID(x, y + 2, w, 14, fg, name);
}

static void home_page(const story_view_t *v) {
    const story_t *s = v->story;
    story_stats_t st = story_stats(s);
    char text[56];
    bar("My Cards", v->battery);
#ifdef STORY_V2
    unsigned book = library.count ? library.book[s->data.book - 1].id : 0;
#else
    unsigned book = story_volume();
#endif
    if (book) {
        snprintf(text, sizeof(text), "%u", book);
        tag(102, 6, 46, pal->gold, 0x2b183c, text);
    }
    unsigned counts[] = {st.known, st.weak, st.total};
    static const char *const captions[] = {"KNOWN", "WEAK", "TOTAL"};
    for (int i = 0; i < 3; ++i) {
        int x = 8 + 76 * i;
        panel(x, 42, 72, 55, false);
        snprintf(text, sizeof(text), "%u", counts[i]);
        uint32_t fg = i == 0 ? pal->accent : i == 1 ? pal->warm : pal->ink;
        MID(x, 43, 72, 26, fg, text);
        MID(x, 74, 72, 14, pal->muted, captions[i]);
    }
    if (s->notice != NOTICE_NONE) {
        MID(9, 105, 222, 16, pal->warm, s->notice == NOTICE_NO_WEAK ? "No weak cards yet" : "This book is empty");
    } else {
        LEFT(12, 99, 115, 16, pal->ink, "Mastery");
        snprintf(text, sizeof(text), "%u%%", st.percent);
        RIGHT(147, 99, 81, 16, pal->accent, text);
        box(10, 124, 220, 6, 3, pal->line);
        box(10, 124, 220 * st.percent / 100, 6, 3, pal->accent);
    }
    static const char *const menu[] = {"Word book", "Study in order", "Review weak cards"};
    for (int i = 0; i < MENU_COUNT; ++i) {
        int y = 138 + i * 50;
        bool selected = s->menu == (story_menu_t)i;
        uint32_t bg = selected ? pal->select : pal->paper;
        panel(8, y, 224, 46, selected);
        story_icon(icons[i], i, selected ? pal->ink : pal->accent, bg);
        sprite(&icon[i], icons[i], 18, y + 15, STORY_ICON, STORY_ICON, 1);
        LEFT(43, y + 1, 172, 16, pal->ink, menu[i]);
        unsigned cursor = s->data.progress[s->data.book - 1].resume;
        const char *hint = text;
        if (i == MENU_BOOK) {
            if (!book) hint = "Sync books to recover";
            else snprintf(text, sizeof(text), "Book %u  ·  OK to switch", book);
        } else if (i == MENU_ORDERED) {
            if (!st.total) hint = "This book is empty";
            else if (!cursor) hint = "Start with the cover";
            else snprintf(text, sizeof(text), "Resume at %u of %u", cursor, st.total);
        } else if (!st.weak) hint = "No weak cards yet";
        else snprintf(text, sizeof(text), "%u %s to revisit", st.weak, st.weak == 1 ? "card" : "cards");
        LEFT(43, y + 23, 180, 14, pal->muted, hint);
        if (selected) MID(209, y + 9, 16, 20, pal->ink, ">");
    }
    const char *hint = !v->keys_ok ? "Keys unavailable" : !v->storage_ok ? "Progress not saved" :
                       !v->audio_ok ? "Audio unavailable" : "2x OK Profile   Hold OK Settings";
    MID(8, 291, 224, 14, pal->muted, hint);
}

static void settings_page(const story_view_t *v) {
    const story_t *s = v->story;
    static const char *const names[] = {"Screen off", "Brightness", "Volume", "Theme"};
    static const char *const times[] = {"30 sec", "1 min", "2 min", "5 min", "Always on"};
    static const char *const themes[] = {"Role", "Night", "Contrast"};
    bar("Settings", v->battery);
    if (s->editing) tag(100, 6, 44, pal->gold, 0x2b183c, "Edit");
    for (int i = 0; i < SET_COUNT; ++i) {
        int y = 46 + i * 54;
        bool focus = s->option == (story_option_t)i;
        panel(8, y, 224, 47, focus);
        LEFT(19, y + 12, 111, 16, pal->ink, names[i]);
        char value[28];
        unsigned number = story_level(s, i);
        if (i == SET_SLEEP) snprintf(value, sizeof(value), "%s", times[story_value(s, i)]);
        else if (i == SET_THEME) snprintf(value, sizeof(value), "%s", themes[number]);
        else if (i == SET_VOLUME && !number) snprintf(value, sizeof(value), "Mute 0%%");
        else snprintf(value, sizeof(value), "%u%%", number);
        RIGHT(126, y + 12, 94, 16, pal->accent, value);
        if (focus && s->editing) box(162, y + 36, 56, 3, 1, pal->edge);
    }
    MID(8, 267, 224, 16, pal->ink, s->editing ? "↑↓ Adjust    OK Save" : "↑↓ Select    OK Edit");
    MID(8, 291, 224, 14, pal->muted, s->editing ? "Hold OK to cancel" : "Hold OK for home");
}

static void card_header(const story_view_t *v) {
    const story_t *s = v->story;
    char text[28];
    if (s->review) snprintf(text, sizeof(text), "Review  %02u", (unsigned)s->card);
    else if (!s->card) snprintf(text, sizeof(text), "%s  Cover", story_title(s->data.book));
    else snprintf(text, sizeof(text), "%u / %u", (unsigned)s->card, (unsigned)story_total(s->data.book));
    bar(text, v->battery);
    bool silent=false;
#ifdef STORY_V2
    silent=!(library.book[s->data.book-1].table[34+32*s->card]&1);
#endif
    if (!story_level(s, SET_VOLUME) || silent) {
        RIGHT(113, 8, 40, 14, pal->gold, silent ? "Silent" : "Mute");
    } else if (v->playing) {
        for (int i = 0; i < 5; ++i) {
            static const int heights[] = {5, 12, 17, 10, 5};
            box(126 + 5 * i, 17 - heights[i] / 2, 3, heights[i], 1, pal->gold);
        }
    }
}

// VPK1 stores words (and sometimes line breaks), not one token per character.
static const struct { char han[4], sound[12]; } readings[] = {
#include "story_readings.inc"
};

static bool annotated_line(const story_card_t *card) {
    struct { char han[4]; const char *sound; int width; } cells[8] = {0};
    const char *py = card->pinyin;
    size_t len = strlen(card->zh);
    if (!len || len % 3 || len > 3 * 8) return false;
    int count = len / 3;
    for (int i = 0; i < count; ++i) {
        memcpy(cells[i].han, card->zh + 3*i, 3);
        if (!strcmp(cells[i].han, "。") || !strcmp(cells[i].han, "？")) continue;
        py += strspn(py, " '\n");
        for (size_t j = 0; j < sizeof(readings)/sizeof(readings[0]); ++j) {
            if (strcmp(readings[j].han, cells[i].han)) continue;
            size_t n = strlen(readings[j].sound);
            if (!strncmp(py, readings[j].sound, n)) {
                cells[i].sound = readings[j].sound;
                py += n;
                break;
            }
        }
        if (!cells[i].sound) return false;
    }
    if (py[strspn(py, ".? \n")]) return false;
    static const struct { const lv_font_t *zh, *py; int size; } styles[] = {
        {&story_32,&story_16,32}, {&story_26,&story_16,26},
        {&story_26,&story_14,26}, {&story_22,&story_14,22},
        {&story_22,&story_12,22}, {&story_22,&story_11,22}
    };
    for (size_t k = 0; k < sizeof(styles)/sizeof(styles[0]); ++k) {
        int total = 0;
        for (int i = 0; i < count; ++i) {
            lv_point_t b = {0};
            if (cells[i].sound)
                lv_text_get_size(&b, cells[i].sound, styles[k].py, 0, 0, LV_COORD_MAX, LV_TEXT_FLAG_NONE);
            int w = b.x + (styles[k].py == &story_11 ? 1 : 2);
            cells[i].width = w > styles[k].size ? w : styles[k].size;
            total += cells[i].width;
        }
        if (total > 214) continue;
        int x = (240-total)/2;
        for (int i = 0; i < count; ++i) {
            int w = cells[i].width;
            if (cells[i].sound)
                label(x, 194-styles[k].py->line_height, w, styles[k].py, pal->accent, LV_TEXT_ALIGN_CENTER, cells[i].sound);
            label(x, 196, w, styles[k].zh, pal->ink, LV_TEXT_ALIGN_CENTER, cells[i].han);
            x += w;
        }
        return true;
    }
    return false;
}

static void front_page(const story_view_t *v, const story_card_t *card) {
    const story_t *s = v->story;
    card_header(v);
    panel(8, 44, 224, 214, false);
#ifdef STORY_V2
    unsigned w,h;
    const uint16_t *pixels=story_picture(s->data.book,s->card,&w,&h);
    if (pixels) {
        unsigned scale=w==56 ? 3 : 1;
        sprite(&scene,pixels,(240-w*scale)/2,47+(112-h*scale)/2,w,h,scale);
    } else MID(24,90,192,18,pal->muted,"No picture");
#else
    if (v->image && v->image->book == s->data.book && v->image->card == s->card) {
        memcpy(art, v->image->pixels, sizeof(art));
        sprite(&scene, art, 36, 55, VP_IMAGE_W, VP_IMAGE_H, 3);
    }
#endif
    if (!s->card) MID(13, 178, 214, 32, pal->ink, card->en);
    else if (!annotated_line(card)) {
        // An unsupported external pack must never show a guessed pronunciation.
        MID(13, 187, 214, 26, pal->ink, card->zh);
    }
    MID(8, 266, 224, 16, pal->ink, "OK Replay   ·   2x OK Flip");
    MID(8, 291, 224, 14, pal->muted, "Hold OK for home");
}


static void back_page(const story_view_t *v, const story_card_t *card) {
    const story_t *s = v->story;
    card_header(v);
    panel(8, 44, 224, 214, false);
    static const char *const statuses[] = {"New", "Weak", "Known"};
    card_state_t grade = story_status(s);
    if (!s->card) {
        tag(66, 67, 108, pal->tag, pal->accent, "Character");
        MID(15, 105, 210, 32, pal->ink, card->en);
        MID(18, 172, 204, 16, pal->muted, card->gloss);
    } else {
        tag(18, 48, 132, pal->tag, pal->accent, story_category(s->data.book, s->card));
        tag(154, 48, 68, pal->select, grade == CARD_STATE_WEAK ? pal->warm : pal->ink, statuses[grade]);
        MID(18, 80, 204, 14, pal->accent, "TRANSLATION");
        MID(18, 105, 204, 16, pal->ink, card->en);
        box(27, 162, 186, 1, 0, pal->line);
        MID(18, 170, 204, 14, pal->accent, "KEY WORDS");
        MID(18, 195, 204, 16, pal->muted, card->gloss);
    }
    MID(8, 266, 224, 16, pal->ink, s->card ? "↑ Weak      ↓ Known" : "Press ↑ or ↓ to start");
    MID(8, 291, 224, 14, pal->muted, "OK Replay    Hold OK to flip");
}

static void feedback(const story_view_t *v) {
    const story_t *s = v->story;
    card_header(v);
    bool weak = story_status(s) == CARD_STATE_WEAK;
    panel(16, 111, 208, 94, true);
    MID(18, 143, 204, 20, weak ? pal->warm : pal->ink,
        !s->card ? "Let's begin!" : weak ? "Marked weak" : "Marked known");
}

static void complete(const story_view_t *v) {
    bar(v->story->review ? "Review" : "Study", v->battery);
    story_stats_t stats = story_stats(v->story);
    panel(8, 44, 224, 214, false);
    MID(12, 86, 216, 40, pal->accent, "All done!");
    MID(16, 147, 208, 18, pal->ink, "Round complete");
    char text[52];
    snprintf(text, sizeof(text), "Known %u   ·   Weak %u", stats.known, stats.weak);
    MID(15, 193, 210, 16, pal->muted, text);
    MID(8, 278, 224, 16, pal->ink, "OK  Back to home");
}

#ifdef STORY_V2
static bool profile_active;
static unsigned phase;

static const uint8_t *slot_frame(const story_slot_t *s, unsigned tick) {
    return s->data+(tick%s->frames)*((s->w*s->h+1)/2);
}

static uint16_t pixel(const uint8_t *frame, unsigned i, uint16_t base) {
    unsigned index=(frame[i/2] >> ((i&1) ? 0 : 4)) & 15;
    return index ? library.animation.palette[index] : base;
}

// LVGL has already rendered the base into this partial RGB565 buffer. Composite
// before the port swaps bytes, without retaining a second framebuffer or tiles.
static void profile_flush(lv_event_t *event) {
    if (!profile_active) return;
    const lv_area_t *area=lv_event_get_param(event);
    lv_draw_buf_t *buf=lv_display_get_buf_active(lv_event_get_target(event));
    for (unsigned n=0;n<library.animation.count;++n) {
        const story_slot_t *s=&library.animation.slot[n];
        lv_area_t clip={LV_MAX(area->x1,s->x), LV_MAX(area->y1,s->y),
                        LV_MIN(area->x2,s->x+s->w-1), LV_MIN(area->y2,s->y+s->h-1)};
        if (clip.x1>clip.x2 || clip.y1>clip.y2) continue;
        const uint8_t *frame=slot_frame(s,phase);
        for (int y=clip.y1;y<=clip.y2;++y) {
            uint16_t *row=(uint16_t *)(buf->data+(y-area->y1)*buf->header.stride);
            for (int x=clip.x1;x<=clip.x2;++x) {
                unsigned i=(y-s->y)*s->w+x-s->x;
                row[x-area->x1]=pixel(frame,i,library.profile[y*240+x]);
            }
        }
    }
}

void story_profile_tick(const story_view_t *v) {
    if (!profile_active || v->story->page!=PROFILE || v->story->asleep || v->playing) return;
    for (unsigned n=0;n<library.animation.count;++n) {
        const story_slot_t *s=&library.animation.slot[n];
        const uint8_t *prev=slot_frame(s,phase), *next=slot_frame(s,phase+1);
        lv_area_t dirty={240,320,-1,-1};
        unsigned i=0;
        for (int y=s->y;y<s->y+s->h;++y) {
            for (int x=s->x;x<s->x+s->w;++x,++i) {
                uint16_t base=library.profile[y*240+x];
                if (pixel(prev,i,base)==pixel(next,i,base)) continue;
                if (x<dirty.x1) dirty.x1=x;
                if (x>dirty.x2) dirty.x2=x;
                if (y<dirty.y1) dirty.y1=y;
                dirty.y2=y;
            }
        }
        if (dirty.x2>=0) lv_obj_invalidate_area(root,&dirty);
    }
    phase=(phase+1)%12; // common cycle of 2, 3 and 4 frames
}
#endif

void story_render(const story_view_t *v) {
#ifdef STORY_V2
    static bool registered;
    profile_active=v->story->page==PROFILE && library.animation.count;
    phase=0;
    if (profile_active && !registered) {
        lv_display_add_event_cb(lv_display_get_default(),profile_flush,LV_EVENT_FLUSH_START,NULL);
        registered=true;
    }
#endif
    const story_t *s = v->story;
    unsigned theme = story_level(s, SET_THEME);
    pal = theme == PAPER ? role_palette() : &colors[theme];
    root = lv_screen_active();
    lv_obj_clean(root);
    lv_obj_remove_style_all(root);
    lv_obj_remove_flag(root, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_style_bg_color(root, lv_color_hex(pal->ground), 0);
    lv_obj_set_style_bg_opa(root, LV_OPA_COVER, 0);
    const story_card_t *card = story_card(s->data.book, s->card);
    switch (s->page) {
#ifdef STORY_V2
        case PROFILE:
            if (library.profile) sprite(&scene,library.profile,0,0,240,320,1);
            else {
                panel(14,56,212,208,false);
                MID(18,100,204,40,pal->accent,"HSK");
                MID(18,162,204,20,pal->ink,"My Storybook");
                MID(18,214,204,14,pal->muted,"Press OK");
            }
            break;
        case SHELF:
            bar("Switch book",v->battery);
            if (!library.count) MID(12,130,216,16,pal->warm,"Sync books to recover");
            for (unsigned i=0;i<library.count;++i) {
                char line[48];
                int y=44+i*54;
                unsigned known=0;
                const book_progress_t *pr=&s->data.progress[i];
                for (unsigned j=0;j<library.book[i].count;++j) known+=pr->state[j]==CARD_STATE_KNOWN;
                panel(8,y,224,50,i==s->selection);
                snprintf(line,sizeof(line),"Book %u   %s",(unsigned)library.book[i].id,story_title(i+1));
                LEFT(18,y+3,160,16,pal->ink,line);
                if (s->data.book==i+1) RIGHT(173,y+4,45,14,pal->accent,"Last");
                snprintf(line,sizeof(line),"Known %u/%u   Resume %u",known,(unsigned)library.book[i].count,(unsigned)pr->resume);
                LEFT(18,y+25,208,14,pal->muted,line);
            }
            MID(8,267,224,16,pal->ink,"↑↓ Select   OK Resume");
            MID(8,291,224,14,pal->muted,"Hold OK for home");
            break;
#endif
        case SETTINGS: settings_page(v); break;
        case FRONT: front_page(v, card); break;
        case BACK: back_page(v, card); break;
        case FEEDBACK: feedback(v); break;
        case COMPLETE: complete(v); break;
        default: home_page(v); break;
    }
}
