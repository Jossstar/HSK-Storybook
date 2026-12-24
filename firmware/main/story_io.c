#include "story_io.h"
#include "bsp_battery.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "nvs_flash.h"
#include "voice_pack.h"
#include <stdio.h>
#include <stdatomic.h>
#include <string.h>

static QueueHandle_t writes;
static atomic_int battery = -1;
static atomic_bool ready;
static const char *TAG = "story_io";

#include "story_v2.h"
#include "esp_rom_crc.h"
#include "esp_partition.h"

// NVS atomically replaces a single blob. Store the complete identity as well
// as the compact key so a digest collision can never load another learner's data.
typedef struct {
    char role[16];
    uint32_t version;
    uint16_t id;
    uint8_t schema, options[SET_COUNT];
    book_progress_t progress;
} snapshot_t;
static snapshot_t snapshot(unsigned i, const story_record_t *s) {
    snapshot_t x={.schema=STORY_SCHEMA,.id=library.book[i].id,.version=library.book[i].version,.progress=s->progress[i]};
    memcpy(x.role,library.role,16);
    memcpy(x.options,s->options,SET_COUNT);
    return x;
}
static esp_err_t transfer(unsigned i,story_record_t *s,bool write) {
    char ns[16],key[16];
    snapshot_t x=snapshot(i,s);
    unsigned hash=esp_rom_crc32_le(0,(const uint8_t *)x.role,strlen(library.role));
    snprintf(ns,sizeof(ns),"b%u",(unsigned)x.id);
    snprintf(key,sizeof(key),"%07x%08x",hash&0xfffffff,(unsigned)x.version);
    nvs_handle_t h;
    esp_err_t err=nvs_open_from_partition("study",ns,write?NVS_READWRITE:NVS_READONLY,&h);
    if (err==ESP_ERR_NVS_NOT_FOUND && !write) return ESP_OK;
    if (err!=ESP_OK) return err;
    snapshot_t old;
    size_t n=sizeof(old);
    err=nvs_get_blob(h,key,&old,&n);
    if (err==ESP_OK) {
        if (n!=sizeof(old) || old.schema!=x.schema || old.version!=x.version || old.id!=x.id ||
            memcmp(old.role,x.role,16) || old.progress.review_next>story_total(i+1)) err=ESP_ERR_INVALID_STATE;
        else if (!write) {
            story_record_t candidate=*s;
            candidate.progress[i]=old.progress;
            if (story_valid(&candidate)) *s=candidate;
            else err=ESP_ERR_INVALID_STATE;
        }
    } else if (err==ESP_ERR_NVS_NOT_FOUND) err=ESP_OK;
    if (write && err==ESP_OK) err=nvs_set_blob(h,key,&x,sizeof(x));
    if (write && err==ESP_OK) err=nvs_commit(h);
    nvs_close(h);
    return err;
}
static void storage_task(void *param) {
    QueueHandle_t initial = param;
    nvs_handle_t handle = 0;
    story_t defaults;
    story_init(&defaults,NULL,0);
    story_record_t saved=defaults.data;
    const esp_partition_t *study=esp_partition_find_first(ESP_PARTITION_TYPE_DATA,ESP_PARTITION_SUBTYPE_DATA_NVS,"study");
    esp_err_t err=study && study->address==V2_PART_STUDY_START && study->size==V2_PART_STUDY_SIZE ?
        nvs_flash_init_partition("study") : ESP_ERR_INVALID_STATE;
    if (err==ESP_OK) err=nvs_open_from_partition("study","shelf",NVS_READWRITE,&handle);
    if (err==ESP_OK) {
        snapshot_t last;
        size_t length=sizeof(last);
        err=nvs_get_blob(handle,"last",&last,&length);
        if (err==ESP_ERR_NVS_NOT_FOUND) err=ESP_OK;
        else if (err==ESP_OK) {
            if (length!=sizeof(last) || last.schema!=STORY_SCHEMA) err=ESP_ERR_INVALID_STATE;
            else {
                memcpy(saved.options,last.options,SET_COUNT);
                for (unsigned i=0;i<library.count;++i)
                    if (library.book[i].id==last.id && library.book[i].version==last.version &&
                        !memcmp(last.role,library.role,16)) saved.book=i+1;
                if (!story_valid(&saved)) err=ESP_ERR_INVALID_STATE;
            }
        }
    }
    bool blocked[STORY_BOOKS]={0}, degraded=false;
    if (err==ESP_OK) for (unsigned i=0;i<library.count;++i) {
        blocked[i]=transfer(i,&saved,false)!=ESP_OK;
        degraded|=blocked[i];
    }
    if (err != ESP_OK) {
        // Never erase a shared NVS partition or overwrite a newer oversized schema.
        ESP_LOGW(TAG, "Progress read unavailable: %s", esp_err_to_name(err));
        if (handle) nvs_close(handle);
        saved = (story_record_t){0};
        xQueueSend(initial, &saved, 0);
        vTaskDelete(NULL);
        return;
    }
    atomic_store(&ready, !degraded);
    xQueueSend(initial, &saved, 0);
    story_record_t next;
    bool retry = false, last_known=false;
    for (;;) {
        if (!retry) xQueueReceive(writes, &next, portMAX_DELAY);
        // One pending full snapshot. Coalesce changes while waiting for an audio gap.
        while (voice_pack_is_playing())
            xQueueReceive(writes, &next, pdMS_TO_TICKS(100));
        if (last_known && !memcmp(&saved, &next, sizeof(next)) && !retry) continue;
        err=ESP_OK;
        for (unsigned i=0;i<library.count && err==ESP_OK;++i)
            if (!blocked[i] && memcmp(&saved.progress[i],&next.progress[i],sizeof(book_progress_t)))
                err=transfer(i,&next,true);
        if (err==ESP_OK && (!last_known || next.book!=saved.book || memcmp(saved.options,next.options,SET_COUNT))) {
            snapshot_t last=snapshot(next.book-1,&next);
            err=nvs_set_blob(handle,"last",&last,sizeof(last));
            if (err==ESP_OK) err=nvs_commit(handle);
        }
        retry = err != ESP_OK;
        atomic_store(&ready, !retry && !degraded);
        if (retry) {
            ESP_LOGW(TAG, "Save deferred: %s", esp_err_to_name(err));
            xQueueReceive(writes, &next, pdMS_TO_TICKS(5000));
        } else {
            last_known=true;
            saved = next;
            ESP_LOGI(TAG, "Saved book=%u next=%u", (unsigned)saved.book,
                     (unsigned)saved.progress[saved.book - 1].resume);
        }
    }
}

bool story_storage_start(story_record_t *initial) {
    QueueHandle_t reply = xQueueCreate(1, sizeof(*initial));
    writes = xQueueCreate(1, sizeof(*initial));
    if (!reply || !writes ||
        xTaskCreate(storage_task, "story_nvs", 6144, reply, 2, NULL) != pdPASS) {
        if (reply) vQueueDelete(reply);
        if (writes) vQueueDelete(writes);
        writes = NULL;
        return false;
    }
    xQueueReceive(reply, initial, portMAX_DELAY);
    vQueueDelete(reply);
    return story_storage_ready();
}

void story_storage_save(const story_record_t *data) {
    if (writes) xQueueOverwrite(writes, data);
}

bool story_storage_ready(void) {
    return atomic_load(&ready);
}

static void battery_task(void *arg) {
    (void)arg;
    esp_err_t err = bsp_battery_init();
    if (err == ESP_OK || err == ESP_ERR_TIMEOUT) {
        for (;;) {
            atomic_store(&battery, bsp_battery_soc());
            vTaskDelay(pdMS_TO_TICKS(15000));
        }
    }
    vTaskDelete(NULL);
}

void story_battery_start(void) {
    if (xTaskCreate(battery_task, "story_battery", 3072, NULL, 1, NULL) != pdPASS)
        ESP_LOGW(TAG, "Battery gauge unavailable");
}

int story_battery(void) {
    return atomic_load(&battery);
}
