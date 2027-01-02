cmake_minimum_required(VERSION 3.13)

# Support PICO_SDK_PATH from environment or -DPICO_SDK_PATH=...
if(NOT DEFINED PICO_SDK_PATH AND DEFINED ENV{PICO_SDK_PATH})
    set(PICO_SDK_PATH $ENV{PICO_SDK_PATH})
endif()

include(${PICO_SDK_PATH}/external/pico_sdk_import.cmake)

project(pico_ai_symphony C CXX ASM)
set(CMAKE_C_STANDARD 11)
set(CMAKE_CXX_STANDARD 17)

pico_sdk_init()

# Auto-generate Flash C asset tables from snes/music-gen/v2/ binaries
find_package(Python3 REQUIRED COMPONENTS Interpreter)
set(SMUS_ASSETS_C "${CMAKE_CURRENT_LIST_DIR}/generated/smus_assets.c")
set(SMUS_ASSETS_H "${CMAKE_CURRENT_LIST_DIR}/generated/smus_assets.h")
set(SMUS_LLM_BIN  "${CMAKE_CURRENT_LIST_DIR}/../../snes/music-gen/v2/ml/out/music_llm.bin")
set(SMUS_BRR_BIN  "${CMAKE_CURRENT_LIST_DIR}/../../snes/music-gen/v2/rom/out/spc_brr_data.bin")
set(SMUS_META_JSON "${CMAKE_CURRENT_LIST_DIR}/../../snes/music-gen/v2/rom/out/spc_soundfont_meta.json")

add_custom_command(
    OUTPUT ${SMUS_ASSETS_C} ${SMUS_ASSETS_H}
    COMMAND ${Python3_EXECUTABLE} "${CMAKE_CURRENT_LIST_DIR}/tools/gen_assets.py"
            --llm "${SMUS_LLM_BIN}"
            --brr "${SMUS_BRR_BIN}"
            --meta "${SMUS_META_JSON}"
            --out-dir "${CMAKE_CURRENT_LIST_DIR}/generated"
    DEPENDS
        "${CMAKE_CURRENT_LIST_DIR}/tools/gen_assets.py"
        "${SMUS_LLM_BIN}"
        "${SMUS_BRR_BIN}"
        "${SMUS_META_JSON}"
    COMMENT "Generating SMUS v2 Flash asset tables (music_llm.bin + spc_brr_data.bin)"
)

set(SMUS_COMMON_SOURCES
    src/main_pico.c
    src/smus_engine.c
    src/sdsp_emu.c
    src/grove_io.c
    ${SMUS_ASSETS_C}
)

set(SMUS_COMMON_LIBS
    pico_stdlib
    pico_multicore
    pico_rand
    hardware_pwm
    hardware_dma
    hardware_irq
    hardware_clocks
    hardware_i2c
    hardware_adc
)

# Helper macro to define each audio-backend UF2 firmware image
function(add_smus_target TARGET_NAME AUDIO_SRC BACKEND_VAL)
    add_executable(${TARGET_NAME}
        ${SMUS_COMMON_SOURCES}
        ${AUDIO_SRC}
    )
    target_include_directories(${TARGET_NAME} PRIVATE
        "${CMAKE_CURRENT_LIST_DIR}/src"
        "${CMAKE_CURRENT_LIST_DIR}/generated"
    )
    target_compile_definitions(${TARGET_NAME} PRIVATE
        SMUS_AUDIO_BACKEND=${BACKEND_VAL}
    )
    target_compile_options(${TARGET_NAME} PRIVATE -O3 -Wall -Wextra)
    target_link_libraries(${TARGET_NAME} ${SMUS_COMMON_LIBS})
    pico_enable_stdio_usb(${TARGET_NAME} 1)
    pico_enable_stdio_uart(${TARGET_NAME} 0)
    pico_add_extra_outputs(${TARGET_NAME})
endfunction()

# 1. PWM Stereo (GP18=L, GP19=R — also works on Grove D18 Passive Buzzer / Speaker!)
add_smus_target(pico_smus_pwm_stereo src/audio_pwm.c 0)

# 2. PWM Mono Boosted (GP18=(L+R)/2 +3dB — tuned for Grove Passive Buzzer / Speaker on D18)
add_smus_target(pico_smus_pwm_mono src/audio_pwm.c 1)

# 3. I2S 16-bit Stereo 32 kHz (DIN=GP2, BCK=GP3, LRCK=GP4 — PCM5102A / MAX98357A)
add_smus_target(pico_smus_i2s src/audio_i2s.c 2)
pico_generate_pio_header(pico_smus_i2s "${CMAKE_CURRENT_LIST_DIR}/src/audio_i2s.pio")
target_link_libraries(pico_smus_i2s hardware_pio)
