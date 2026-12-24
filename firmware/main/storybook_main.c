#include "bsp_button.h"
#include "bsp_display.h"
#include "bsp_i2c.h"
#include "bsp_pins.h"
#include "story_io.h"
#include "story_ui.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "story_v2.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "storybook";
static story_t state;


static uint32_t now_ms(void) {
    return (uint32_t)(esp_timer_get_time() / 1000);
}

// Use the BSP's calibrated ADC and windows only. Its default press/release lock
// delays differ by 80 ms and would distort the 25/280/700 ms timing contract.
static story_key_t read_key(void) {
    static const int ranges[BSP_BTN_COUNT][2] = BSP_BTN_MV_TABLE;
    static const story_key_t keys[BSP_BTN_COUNT] = {
        [BSP_BTN_UP] = KEY_UP, [BSP_BTN_DOWN] = KEY_DOWN, [BSP_BTN_OK] = KEY_OK
    };
    int mv = bsp_button_read_mv();
    if (mv < 0) return KEY_INVALID;
    for (unsigned i = 0; i < BSP_BTN_COUNT; ++i)
        if (mv >= ranges[i][0] && mv < ranges[i][1]) return keys[i];
    return KEY_NONE;
}

void app_main(void) {
    story_record_t initial = {0};
    if (bsp_display_init() != ESP_OK || !bsp_lvgl_init()) {
        ESP_LOGE(TAG, "Display unavailable");
        return;
    }
    bsp_display_backlight(0);
    bool bus_ok = bsp_i2c_init() == ESP_OK;
    if (!story_mount()) {
        ESP_LOGW(TAG, "No compatible content; books empty");
    }
    story_storage_start(&initial);
    story_init(&state, &initial, now_ms());
    story_view_t view = {
        .story = &state, .battery = -1, .storage_ok = story_storage_ready(),
        .audio_ok = voice_pack_init(), .keys_ok = bsp_button_init(NULL, NULL) == ESP_OK
    };
    if (bus_ok) story_battery_start();
    bool redraw = true, first = true, released = false;
    uint32_t last_frame = 0;
    unsigned volume = 101, light = 101;
    ESP_LOGI(TAG, "HSK%u loaded. Free=%u largest=%u",
             (unsigned)state.data.book, (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
             (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL));
    for (;;) {
        story_key_t key = view.keys_ok ? read_key() : KEY_NONE;
        if (key == KEY_NONE) released = true; // swallow a key held across boot
        unsigned effects = story_step(&state, released ? key : KEY_NONE,
                                      now_ms(), voice_pack_is_playing());
        if (effects & STORY_STOP) voice_pack_stop();
        if (effects & STORY_SAVE) story_storage_save(&state.data);
        if (effects & STORY_PLAY) voice_pack_play(state.data.book, state.card);
        if (effects & STORY_REDRAW) redraw = true;
        unsigned new_volume = story_level(&state, SET_VOLUME);
        if (new_volume != volume) {
            volume = new_volume;
            voice_pack_set_volume(volume);
        }
        bool playing = voice_pack_is_playing(), storage_ok = story_storage_ready();
        int battery = story_battery();
        if (state.page != PROFILE &&
            (view.playing != playing || view.storage_ok != storage_ok || view.battery != battery))
            redraw = true;
        view.playing = playing;
        view.storage_ok = storage_ok;
        view.battery = battery;
        uint32_t now = now_ms();
        bool animate = state.page == PROFILE && library.animation.count && !playing;
        if (!animate || state.asleep) last_frame = now;
        bool due = animate && now - last_frame >= 1000u / library.animation.fps;
        if (!state.asleep && (redraw || due) && bsp_lvgl_lock(3)) {
            if (redraw) story_render(&view);
            else story_profile_tick(&view);
            last_frame = now;
            bsp_lvgl_unlock();
            redraw = false;
            first = false;
        }
        unsigned new_light = state.asleep ? 0 : story_level(&state, SET_LIGHT);
        if (!first && light != new_light) {
            light = new_light;
            bsp_display_backlight(light);
        }
        vTaskDelay(pdMS_TO_TICKS(STORY_SAMPLE_MS));
    }
}
