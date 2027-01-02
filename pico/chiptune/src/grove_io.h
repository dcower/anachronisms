#ifndef GROVE_IO_H
#define GROVE_IO_H

#include <stdint.h>
#include <stdbool.h>
#include "chip_synth.h"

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
    GROVE_ROTARY_BPM  = 1,
    GROVE_ROTARY_VOL  = 2
} GroveRotaryMode;

typedef struct {
    GroveDisplayType disp_type;
    uint8_t          disp_i2c_idx;
    bool             rotary_present;
    GroveRotaryMode  rotary_mode;
    uint16_t         rotary_last_raw;
} GroveStatus;

void grove_init(GroveStatus *st);
void grove_poll_buttons(GroveBtnEvent *ev_style, GroveBtnEvent *ev_temp);
bool grove_poll_rotary(GroveStatus *st, uint16_t *out_permille);
void grove_update_led(const ChipSynth *syn);
void grove_update_display(
    const GroveStatus *st,
    const ChipSynth *syn,
    uint8_t temp_idx,
    uint32_t gen_ms
);
const char *grove_display_name(GroveDisplayType t);

#endif /* GROVE_IO_H */
