idf_component_register(
    SRCS "storybook_main.c" "story_io.c" "story.c" "story_keys.c"
         "story_v2.c" "story_ui.c" "story_art.c"
    INCLUDE_DIRS "."
    REQUIRES bsp voice_pack esp_timer esp_hw_support esp_partition nvs_flash
)

target_compile_definitions(${COMPONENT_LIB} PRIVATE STORY_V2=1)
foreach(size IN ITEMS 11 12 14 16 18 20 22 26 32 40)
    target_sources(${COMPONENT_LIB} PRIVATE "${CMAKE_CURRENT_LIST_DIR}/../assets/fonts/story_${size}.c")
endforeach()

