#include "voice_pack.h"
#include "bsp_audio.h"
#include "esp_log.h"
#include "esp_partition.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "sdkconfig.h"
#include <string.h>

#if !CONFIG_I2S_ISR_IRAM_SAFE
#error "Enable CONFIG_I2S_ISR_IRAM_SAFE before streaming alongside NVS"
#endif

static const char *TAG = "voice_pack";
static TaskHandle_t worker;
#ifndef STORY_V2
static QueueHandle_t images;
#endif
static portMUX_TYPE lock = portMUX_INITIALIZER_UNLOCKED;
typedef struct {
    uint32_t generation, picture;
    uint16_t book, card, image_book, image_card;
    uint8_t volume;
    bool active;
} request_t;
static request_t request = {.volume = 50};
static vp_mount_t pack;
#ifndef STORY_V2
static voice_pack_image_t scratch;
static const esp_partition_t *partition;
static uint32_t reading_generation;
static bool checking_audio;

#endif
static request_t snapshot(void) {
    portENTER_CRITICAL(&lock);
    request_t r = request;
    portEXIT_CRITICAL(&lock);
    return r;
}

#ifndef STORY_V2
static bool flash_read(void *ctx, uint32_t at, void *dst, size_t size) {
    (void)ctx;
    // Abort verification of a large or corrupt clip at the next 512-byte read.
    if (checking_audio && snapshot().generation != reading_generation) return false;
    return esp_partition_read(partition, at, dst, size) == ESP_OK;
}

static void picture(request_t r) {
    vp_entry_t e;
    if (!vp_lookup(&pack, r.image_book, r.image_card, &e) || !vp_check(&pack, e.image) ||
        !vp_read(&pack, e.image, 0, scratch.pixels, sizeof(scratch.pixels))) return;
    scratch.book = r.image_book;
    scratch.card = r.image_card;
    if (snapshot().picture == r.picture) xQueueOverwrite(images, &scratch);
}

static void mock(request_t r) {
    ESP_LOGI(TAG, "[MOCK_AUDIO] play book=%u card=%u", (unsigned)r.book, (unsigned)r.card);
    const int64_t finish = esp_timer_get_time() + VOICE_PACK_MOCK_MS * 1000;
    while (snapshot().generation == r.generation) {
        int64_t remaining = finish - esp_timer_get_time();
        if (remaining <= 0) break;
        ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS((remaining + 999) / 1000) + 1);
    }
}

#endif
static void stream(request_t r, vp_blob_t audio) {
    uint8_t bytes[320];
    int16_t pcm[160];
    if (!r.volume || snapshot().generation != r.generation) return;
    if (bsp_audio_init() != ESP_OK || bsp_audio_wake() != ESP_OK ||
        bsp_audio_set_format(pack.rate, 16, 1) != ESP_OK) {
        ESP_LOGW(TAG, "Codec unavailable, cards remain usable");
        return;
    }
    uint8_t volume = r.volume;
    bsp_audio_set_volume(volume);
    const size_t width = pack.codec == VP_PCM16 ? 2 : 1;
    uint32_t offset = 0;
    // Flush six 240-frame DMA descriptors with silence on natural completion.
    size_t tail = 6 * 240;
    bool failed = false;
    while (offset < audio.length || tail) {
        request_t current = snapshot();
        if (current.generation != r.generation) break;
        if (volume != current.volume) {
            volume = current.volume;
            bsp_audio_set_volume(volume);
        }
        size_t samples = pack.rate / 100; // 10 ms of mono data at a time
        if (offset < audio.length) {
            size_t remaining = (audio.length - offset) / width;
            if (samples > remaining) samples = remaining;
            if (!vp_read(&pack, audio, offset, bytes, samples * width)) {
                failed = true;
                break;
            }
            offset += samples * width;
            if (width == 2) memcpy(pcm, bytes, samples * 2); // little-endian ESP32-C3
            else for (size_t i = 0; i < samples; ++i) pcm[i] = vp_mulaw_decode(bytes[i]);
        } else {
            if (samples > tail) samples = tail;
            memset(pcm, 0, samples * 2);
            tail -= samples;
        }
        if (snapshot().generation != r.generation) break;
        if (bsp_audio_write(pcm, samples * 2) != ESP_OK) {
            failed = true;
            break;
        }
    }
    if (failed) ESP_LOGW(TAG, "Audio read or write failed");
    // A replacement must not drain the previous sentence into the next one.
    if (failed || offset < audio.length || tail || snapshot().generation != r.generation) {
        bsp_audio_set_volume(0);
        if (bsp_audio_sleep() != ESP_OK) ESP_LOGW(TAG, "Codec stop failed");
    }
}

static void voice_task(void *arg) {
    (void)arg;
#ifndef STORY_V2
    partition = esp_partition_find_first(ESP_PARTITION_TYPE_DATA, 0x41, "voice_pack");
    if (!partition || !vp_mount(&pack, (voice_pack_provider_t){
            .capacity = partition->size, .read = flash_read})) {
        ESP_LOGI(TAG, "No valid voice pack, using simulated playback");
    }
    uint32_t picture_seen = 0;
#endif
    for (;;) {
        request_t r = snapshot();
#ifndef STORY_V2
        if (picture_seen != r.picture) {
            picture_seen = r.picture;
            picture(r);
            continue;
        }
#endif
        if (!r.active) {
            ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
            continue;
        }
#ifdef STORY_V2
        vp_blob_t clip;
        if (story_audio(r.book, r.card, &pack, &clip)) stream(r, clip);
#else
        vp_entry_t entry;
        reading_generation = r.generation;
        checking_audio = true;
        bool available = vp_lookup(&pack, r.book, r.card, &entry) && vp_check(&pack, entry.audio);
        checking_audio = false;
        if (snapshot().generation != r.generation) continue;
        if (available) stream(r, entry.audio);
        else mock(r);
#endif
        portENTER_CRITICAL(&lock);
        if (request.generation == r.generation) request.active = false;
        portEXIT_CRITICAL(&lock);
    }
}

bool voice_pack_init(void) {
    if (worker) return true;
#ifdef STORY_V2
    return xTaskCreate(voice_task, "voice_pack", 5120, NULL, 5, &worker) == pdPASS;
#else
    images = xQueueCreate(1, sizeof(voice_pack_image_t));
    if (!images) return false;
    if (xTaskCreate(voice_task, "voice_pack", 5120, NULL, 5, &worker) == pdPASS) return true;
    vQueueDelete(images);
    images = NULL;
    return false;
#endif
}

void voice_pack_play(uint16_t book_id, uint16_t card_id) {
    if (!worker) return;
    portENTER_CRITICAL(&lock);
    ++request.generation;
    request.book = book_id;
    request.card = card_id;
    request.active = true;
    portEXIT_CRITICAL(&lock);
    xTaskNotifyGive(worker);
}

void voice_pack_stop(void) {
    if (!worker) return;
    portENTER_CRITICAL(&lock);
    ++request.generation;
    request.active = false;
    portEXIT_CRITICAL(&lock);
    xTaskNotifyGive(worker);
}

bool voice_pack_is_playing(void) {
    return snapshot().active;
}

void voice_pack_set_volume(uint8_t percent) {
    portENTER_CRITICAL(&lock);
    request.volume = percent > 100 ? 100 : percent;
    if (!percent && request.active) {
        ++request.generation;
        request.active = false;
    }
    portEXIT_CRITICAL(&lock);
    if (worker) xTaskNotifyGive(worker);
}

#ifndef STORY_V2
void voice_pack_request_image(uint16_t book_id, uint16_t card_id) {
    if (!worker) return;
    portENTER_CRITICAL(&lock);
    ++request.picture;
    request.image_book = book_id;
    request.image_card = card_id;
    portEXIT_CRITICAL(&lock);
    xTaskNotifyGive(worker);
}

bool voice_pack_take_image(voice_pack_image_t *image) {
    return images && image && xQueueReceive(images, image, 0) == pdTRUE;
}
#endif
