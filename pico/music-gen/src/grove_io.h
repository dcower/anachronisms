#ifndef GROVE_IO_H
#define GROVE_IO_H

#include <stdint.h>
#include <stdbool.h>
#include "sdsp_emu.h"

typedef enum {
    GROVE_DISP_NONE = 0,
    GROVE_DISP_LCD16X2,
    GROVE_DISP_LCD16X2_RGB,
    GROVE_DISP_OLED_SSD1306
} GroveDisplayType;

typedef enum {
    GROVE_BTN_NONE = 0,
    GROVE_BTN_SHORT,
    GROVE_BTN_DOUBLE,
    GROVE_BTN_LONG
} GroveBtnEvent;

typedef enum {
    GROVE_ROTARY_TEMP = 0,
    GROVE_ROTARY_STYLE = 1,
    GROVE_ROTARY_VOL = 2
} GroveRotaryMode;

typedef struct {
    GroveDisplayType disp_type;
    uint8_t          disp_i2c_idx; /* 0 = I2C0 (GP8/9), 1 = I2C1 (GP6/7) */
    bool             rotary_present;
    GroveRotaryMode  rotary_mode;
    uint16_t         rotary_last_raw;
} GroveStatus;

/* Initialize onboard LED, Grove buttons, rotary auto-detect, and I2C display auto-probe */
void grove_init(GroveStatus *st);

/* Poll Grove buttons (D16 style/echo/reseed, D20 temp/pause) — call from Core 0 loop */
void grove_poll_buttons(GroveBtnEvent *ev_style, GroveBtnEvent *ev_temp);

/* Poll Grove Rotary Angle Sensor on A0 (GP26). Returns true + 0..1000 normalized value when moved */
bool grove_poll_rotary(GroveStatus *st, uint16_t *out_permille);

/* Update onboard LED beat indicator from live S-DSP telemetry */
void grove_update_led(const SdspEmu *emu);

/* Refresh Grove LCD 16x2 or SSD1306 OLED HUD (throttled internally to ~12 Hz) */
void grove_update_display(
    const GroveStatus *st,
    const SdspEmu *emu,
    uint8_t target_style,
    uint8_t temp_idx,
    uint32_t gen_ms
);

const char *grove_display_name(GroveDisplayType t);

#endif /* GROVE_IO_H */
