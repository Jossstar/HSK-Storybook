idf_component_register(
    SRCS "voice_pack.c" "voice_pack_provider.c"
    INCLUDE_DIRS "include"
    PRIV_REQUIRES bsp esp_partition esp_timer
)
target_compile_definitions(${COMPONENT_LIB} PRIVATE STORY_V2=1)
