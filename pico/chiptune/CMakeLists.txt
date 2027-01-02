cmake_minimum_required(VERSION 3.13)

if(NOT DEFINED PICO_SDK_PATH AND DEFINED ENV{PICO_SDK_PATH})
    set(PICO_SDK_PATH $ENV{PICO_SDK_PATH})
endif()

include(${PICO_SDK_PATH}/external/pico_sdk_import.cmake)

project(pico_chq2_chiptune C CXX ASM)
set(CMAKE_C_STANDARD 11)
set(CMAKE_CXX_STANDARD 17)

pico_sdk_init()

find_package(Python3 REQUIRED COMPONENTS Interpreter)
set(CHQ2_ASSETS_C "${CMAKE_CURRENT_LIST_DIR}/generated/chq2_assets.c")
set(CHQ2_ASSETS_H "${CMAKE_CURRENT_LIST_DIR}/generated/chq2_assets.h")
set(CHQ2_MODEL_BIN "${CMAKE_CURRENT_LIST_DIR}/../../snes/demos/wrong-decade/chiptune/chiptune_chq2_s.bin")
set(CHIP_BRR_BIN   "${CMAKE_CURRENT_LIST_DIR}/../../snes/demos/wrong-decade/spc/out/spc_brr_data.bin")
set(CHIP_META_JSON "${CMAKE_CURRENT_LIST_DIR}/../../snes/demos/wrong-decade/spc/out/spc_soundfont_meta.json")

add_custom_command(
    OUTPUT ${CHQ2_ASSETS_C} ${CHQ2_ASSETS_H}
    COMMAND ${Python3_EXECUTABLE} "${CMAKE_CURRENT_LIST_DIR}/tools/gen_chq2_assets.py"
            --model "${CHQ2_MODEL_BIN}"
            --brr "${CHIP_BRR_BIN}"
            --meta "${CHIP_META_JSON}"
            --out-dir "${CMAKE_CURRENT_LIST_DIR}/generated"
    DEPENDS
        "${CMAKE_CURRENT_LIST_DIR}/tools/gen_chq2_assets.py"
        "${CHQ2_MODEL_BIN}"
        "${CHIP_BRR_BIN}"
        "${CHIP_META_JSON}"
    COMMENT "Generating CHQ2-S (831 KB) + Chip BRR Soundfont Flash asset tables"
)

set(CHQ2_COMMON_SOURCES
    src/main_pico.c
    src/chq2_engine.c
    src/chip_synth.c
    src/grove_io.c
    ${CHQ2_ASSETS_C}
)

set(CHQ2_COMMON_LIBS
    pico_stdlib
    pico_multicore
    pico_rand
    hardware_pwm
    hardware_dma
    hardware_irq
    hardware_clocks
    hardware_vreg
    hardware_i2c
    hardware_adc
    m
)

function(add_chq2_target TARGET_NAME AUDIO_SRC BACKEND_VAL)
    add_executable(${TARGET_NAME}
        ${CHQ2_COMMON_SOURCES}
        ${AUDIO_SRC}
    )
    target_include_directories(${TARGET_NAME} PRIVATE
        "${CMAKE_CURRENT_LIST_DIR}/src"
        "${CMAKE_CURRENT_LIST_DIR}/generated"
    )
    target_compile_definitions(${TARGET_NAME} PRIVATE
        CHQ2_AUDIO_BACKEND=${BACKEND_VAL}
    )
    target_compile_options(${TARGET_NAME} PRIVATE -O3 -Wall -Wextra)
    target_link_libraries(${TARGET_NAME} ${CHQ2_COMMON_LIBS})
    pico_enable_stdio_usb(${TARGET_NAME} 1)
    pico_enable_stdio_uart(${TARGET_NAME} 0)
    pico_add_extra_outputs(${TARGET_NAME})
endfunction()

# 1. PWM Stereo 12-bit 64 kHz (GP18=L, GP19=R)
add_chq2_target(pico_chq2_pwm_stereo src/audio_pwm.c 0)

# 2. PWM Mono Boosted 12-bit 64 kHz (GP18 — Grove Passive Buzzer / Speaker on D18)
add_chq2_target(pico_chq2_pwm_mono src/audio_pwm.c 1)

# 3. I2S 16-bit Stereo 32 kHz (DIN=GP2, BCK=GP3, LRCK=GP4 — PCM5102A / MAX98357A)
add_chq2_target(pico_chq2_i2s src/audio_i2s.c 2)
pico_generate_pio_header(pico_chq2_i2s "${CMAKE_CURRENT_LIST_DIR}/src/audio_i2s.pio")
target_link_libraries(pico_chq2_i2s hardware_pio)
