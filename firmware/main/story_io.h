#pragma once
#include "story.h"

// Startup waits only for the initial snapshot. Runtime saves never block the UI.
bool story_storage_start(story_record_t *initial);
void story_storage_save(const story_record_t *data);
bool story_storage_ready(void);
void story_battery_start(void);
int story_battery(void);
