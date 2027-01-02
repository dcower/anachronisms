#include "grove_io.h"
#include "pico_config.h"
#include "pico/stdlib.h"
#include "hardware/i2c.h"
#include "hardware/adc.h"
#include <stdio.h>
#include <string.h>

static const uint8_t FONT5X7[64][5] = {
    {0x00,0x00,0x00,0x00,0x00}, {0x00,0x00,0x5F,0x00,0x00},
    {0x00,0x07,0x00,0x07,0x00}, {0x14,0x7F,0x14,0x7F,0x14},
    {0x24,0x2A,0x7F,0x2A,0x12}, {0x23,0x13,0x08,0x64,0x62},
    {0x36,0x49,0x55,0x22,0x50}, {0x00,0x05,0x03,0x00,0x00},
    {0x00,0x1C,0x22,0x41,0x00}, {0x00,0x41,0x22,0x1C,0x00},
    {0x14,0x08,0x3E,0x08,0x14}, {0x08,0x08,0x3E,0x08,0x08},
    {0x00,0x50,0x30,0x00,0x00}, {0x08,0x08,0x08,0x08,0x08},
    {0x00,0x60,0x60,0x00,0x00}, {0x20,0x10,0x08,0x04,0x02},
    {0x3E,0x51,0x49,0x45,0x3E}, {0x00,0x42,0x7F,0x40,0x00},
    {0x42,0x61,0x51,0x49,0x46}, {0x21,0x41,0x45,0x4B,0x31},
    {0x18,0x14,0x12,0x7F,0x10}, {0x27,0x45,0x45,0x45,0x39},
    {0x3C,0x4A,0x49,0x49,0x30}, {0x01,0x71,0x09,0x05,0x03},
    {0x36,0x49,0x49,0x49,0x36}, {0x06,0x49,0x49,0x29,0x1E},
    {0x00,0x36,0x36,0x00,0x00}, {0x00,0x56,0x36,0x00,0x00},
    {0x08,0x14,0x22,0x41,0x00}, {0x14,0x14,0x14,0x14,0x14},
    {0x00,0x41,0x22,0x14,0x08}, {0x02,0x01,0x51,0x09,0x06},
    {0x32,0x49,0x79,0x41,0x3E}, {0x7E,0x11,0x11,0x11,0x7E},
    {0x7F,0x49,0x49,0x49,0x36}, {0x3E,0x41,0x41,0x41,0x22},
    {0x7F,0x41,0x41,0x22,0x1C}, {0x7F,0x49,0x49,0x49,0x41},
    {0x7F,0x09,0x09,0x09,0x01}, {0x3E,0x41,0x49,0x49,0x7A},
    {0x7F,0x08,0x08,0x08,0x7F}, {0x00,0x41,0x7F,0x41,0x00},
    {0x20,0x40,0x41,0x3F,0x01}, {0x7F,0x08,0x14,0x22,0x41},
    {0x7F,0x40,0x40,0x40,0x40}, {0x7F,0x02,0x0C,0x02,0x7F},
    {0x7F,0x04,0x08,0x10,0x7F}, {0x3E,0x41,0x41,0x41,0x3E},
    {0x7F,0x09,0x09,0x09,0x06}, {0x3E,0x41,0x51,0x21,0x5E},
    {0x7F,0x09,0x19,0x29,0x46}, {0x46,0x49,0x49,0x49,0x31},
    {0x01,0x01,0x7F,0x01,0x01}, {0x3F,0x40,0x40,0x40,0x3F},
    {0x1F,0x20,0x40,0x20,0x1F}, {0x3F,0x40,0x38,0x40,0x3F},
    {0x63,0x14,0x08,0x14,0x63}, {0x07,0x08,0x70,0x08,0x07},
    {0x61,0x51,0x49,0x45,0x43}, {0x00,0x7F,0x41,0x41,0x00},
    {0x02,0x04,0x08,0x10,0x20}, {0x00,0x41,0x41,0x7F,0x00},
    {0x04,0x02,0x01,0x02,0x04}, {0x40,0x40,0x40,0x40,0x40}
};

typedef struct {
    uint     pin;
    bool     pressed;
    bool     long_fired;
    bool     pending_single;
    uint32_t press_ms;
    uint32_t release_ms;
    uint32_t last_change_ms;
} BtnState;

static BtnState s_btn_style;
static BtnState s_btn_temp;

static i2c_inst_t *s_disp_i2c = NULL;
static uint8_t  s_oled_fb[128 * 8];
static uint32_t s_last_disp_ms = 0u;
static uint8_t  s_last_rgb_style = 0xFFu;
static uint32_t s_last_row_seen = 0u;
static uint32_t s_led_off_ms = 0u;

static inline uint32_t now_ms(void) {
    return to_ms_since_boot(get_absolute_time());
}

static bool i2c_probe_addr(i2c_inst_t *i2c, uint8_t addr) {
    uint8_t dummy = 0;
    return i2c_read_timeout_us(i2c, addr, &dummy, 1, false, 3000) >= 0;
}

static void lcd_cmd(uint8_t cmd) {
    uint8_t buf[2] = { 0x80u, cmd };
    i2c_write_timeout_us(s_disp_i2c, 0x3Eu, buf, 2, false, 3000);
}

static void lcd_write_line(uint8_t row, const char *text) {
    lcd_cmd(row == 0u ? 0x80u : 0xC0u);
    uint8_t buf[17];
    buf[0] = 0x40u;
    size_t len = strlen(text);
    for (size_t i = 0; i < 16; i++) buf[1 + i] = (i < len) ? (uint8_t)text[i] : (uint8_t)' ';
    i2c_write_timeout_us(s_disp_i2c, 0x3Eu, buf, 17, false, 5000);
}

static void lcd_rgb_set(uint8_t r, uint8_t g, uint8_t b) {
    uint8_t regs[3][2] = { {0x04u, r}, {0x03u, g}, {0x02u, b} };
    for (int i = 0; i < 3; i++) {
        i2c_write_timeout_us(s_disp_i2c, 0x62u, regs[i], 2, false, 2000);
    }
}

static void lcd_init(bool has_rgb) {
    sleep_ms(35);
    lcd_cmd(0x38u); sleep_ms(5);
    lcd_cmd(0x38u); sleep_ms(2);
    lcd_cmd(0x0Cu);
    lcd_cmd(0x01u); sleep_ms(2);
    lcd_cmd(0x06u);
    if (has_rgb) {
        uint8_t init_rgb[4][2] = { {0x00u, 0x00u}, {0x01u, 0x00u}, {0x08u, 0xAAu}, {0x04u, 0x48u} };
        for (int i = 0; i < 4; i++) i2c_write_timeout_us(s_disp_i2c, 0x62u, init_rgb[i], 2, false, 2000);
        lcd_rgb_set(240, 190, 60);
    }
}

static void oled_cmd(uint8_t c) {
    uint8_t buf[2] = { 0x00u, c };
    i2c_write_timeout_us(s_disp_i2c, 0x3Cu, buf, 2, false, 2000);
}

static void oled_init(void) {
    static const uint8_t seq[] = {
        0xAE, 0xD5, 0x80, 0xA8, 0x3F, 0xD3, 0x00, 0x40,
        0x8D, 0x14, 0x20, 0x00, 0xA1, 0xC8, 0xDA, 0x12,
        0x81, 0xCF, 0xD9, 0xF1, 0xDB, 0x40, 0xA4, 0xA6, 0xAF
    };
    for (size_t i = 0; i < sizeof(seq); i++) oled_cmd(seq[i]);
    memset(s_oled_fb, 0, sizeof(s_oled_fb));
}

static void oled_draw_str(uint8_t col, uint8_t page, const char *s) {
    if (page >= 8u) return;
    while (*s && col <= 122u) {
        char ch = *s++;
        if (ch >= 'a' && ch <= 'z') ch = (char)(ch - 'a' + 'A');
        if (ch < 0x20 || ch > 0x5F) ch = ' ';
        const uint8_t *g = FONT5X7[(uint8_t)(ch - 0x20)];
        uint8_t *dst = &s_oled_fb[(size_t)page * 128u + col];
        for (int i = 0; i < 5; i++) dst[i] = g[i];
        dst[5] = 0x00u;
        col += 6u;
    }
}

static void oled_flush(void) {
    oled_cmd(0x21u); oled_cmd(0x00u); oled_cmd(0x7Fu);
    oled_cmd(0x22u); oled_cmd(0x00u); oled_cmd(0x07u);
    uint8_t pkt[129];
    pkt[0] = 0x40u;
    for (uint8_t page = 0; page < 8u; page++) {
        memcpy(&pkt[1], &s_oled_fb[(size_t)page * 128u], 128u);
        i2c_write_timeout_us(s_disp_i2c, 0x3Cu, pkt, 129, false, 8000);
    }
}

static bool probe_i2c_bus(GroveStatus *st, uint8_t bus_idx, i2c_inst_t *i2c, uint sda, uint scl) {
    i2c_init(i2c, 400u * 1000u);
    gpio_set_function(sda, GPIO_FUNC_I2C);
    gpio_set_function(scl, GPIO_FUNC_I2C);
    gpio_pull_up(sda);
    gpio_pull_up(scl);
    sleep_ms(5);

    if (i2c_probe_addr(i2c, 0x3Cu)) {
        s_disp_i2c = i2c;
        st->disp_type = GROVE_DISP_OLED_SSD1306;
        st->disp_i2c_idx = bus_idx;
        oled_init();
        return true;
    }
    if (i2c_probe_addr(i2c, 0x3Eu)) {
        bool rgb = i2c_probe_addr(i2c, 0x62u);
        s_disp_i2c = i2c;
        st->disp_type = rgb ? GROVE_DISP_LCD16X2_RGB : GROVE_DISP_LCD16X2;
        st->disp_i2c_idx = bus_idx;
        lcd_init(rgb);
        return true;
    }
    i2c_deinit(i2c);
    gpio_set_function(sda, GPIO_FUNC_NULL);
    gpio_set_function(scl, GPIO_FUNC_NULL);
    return false;
}

static bool detect_grove_rotary(uint pin) {
    adc_init();
    adc_gpio_init(pin);
    adc_select_input(pin - 26u);
    gpio_pull_down(pin); sleep_us(200); uint16_t lo = adc_read();
    gpio_pull_up(pin);   sleep_us(200); uint16_t hi = adc_read();
    gpio_disable_pulls(pin); sleep_us(100);
    int32_t swing = (int32_t)hi - (int32_t)lo;
    if (swing < 0) swing = -swing;
    return swing < 1400;
}

static void init_btn(BtnState *b, uint pin) {
    memset(b, 0, sizeof(*b));
    b->pin = pin;
    gpio_init(pin);
    gpio_set_dir(pin, GPIO_IN);
    gpio_pull_down(pin);
}

static GroveBtnEvent poll_one_btn(BtnState *b, uint32_t t_ms) {
    bool raw = gpio_get(b->pin);
    if (raw != b->pressed && (t_ms - b->last_change_ms) >= 30u) {
        b->last_change_ms = t_ms;
        b->pressed = raw;
        if (raw) {
            b->press_ms = t_ms;
            b->long_fired = false;
        } else if (!b->long_fired) {
            if (b->pending_single && (t_ms - b->release_ms) <= 320u) {
                b->pending_single = false;
                return GROVE_BTN_DOUBLE;
            }
            b->pending_single = true;
            b->release_ms = t_ms;
        }
    }
    if (b->pressed && !b->long_fired && (t_ms - b->press_ms) >= 650u) {
        b->long_fired = true;
        b->pending_single = false;
        return GROVE_BTN_LONG;
    }
    if (b->pending_single && !b->pressed && (t_ms - b->release_ms) > 320u) {
        b->pending_single = false;
        return GROVE_BTN_SHORT;
    }
    return GROVE_BTN_NONE;
}

void grove_init(GroveStatus *st) {
    memset(st, 0, sizeof(*st));
#ifdef PICO_DEFAULT_LED_PIN
    gpio_init(PICO_DEFAULT_LED_PIN);
    gpio_set_dir(PICO_DEFAULT_LED_PIN, GPIO_OUT);
    gpio_put(PICO_DEFAULT_LED_PIN, 1);
#endif
    init_btn(&s_btn_style, CHQ2_BTN_STYLE_PIN);
    init_btn(&s_btn_temp, CHQ2_BTN_TEMP_PIN);

    if (!probe_i2c_bus(st, 0u, i2c0, CHQ2_I2C0_SDA_PIN, CHQ2_I2C0_SCL_PIN)) {
        probe_i2c_bus(st, 1u, i2c1, CHQ2_I2C1_SDA_PIN, CHQ2_I2C1_SCL_PIN);
    }

    st->rotary_present = detect_grove_rotary(CHQ2_ROTARY_PIN);
    st->rotary_mode = GROVE_ROTARY_TEMP;
    if (st->rotary_present) {
        adc_select_input(CHQ2_ROTARY_PIN - 26u);
        st->rotary_last_raw = adc_read();
    }
}

void grove_poll_buttons(GroveBtnEvent *ev_style, GroveBtnEvent *ev_temp) {
    uint32_t t = now_ms();
    *ev_style = poll_one_btn(&s_btn_style, t);
    *ev_temp  = poll_one_btn(&s_btn_temp, t);
}

bool grove_poll_rotary(GroveStatus *st, uint16_t *out_permille) {
    if (!st->rotary_present) return false;
    adc_select_input(CHQ2_ROTARY_PIN - 26u);
    uint32_t sum = 0;
    for (int i = 0; i < 4; i++) sum += adc_read();
    uint16_t raw = (uint16_t)(sum >> 2);
    int32_t diff = (int32_t)raw - (int32_t)st->rotary_last_raw;
    if (diff < 0) diff = -diff;
    if (diff < 120) return false;
    st->rotary_last_raw = raw;
    uint32_t pm = ((uint32_t)raw * 1000u) / 4095u;
    if (pm > 1000u) pm = 1000u;
    *out_permille = (uint16_t)pm;
    return true;
}

void grove_update_led(const ChipSynth *syn) {
#ifdef PICO_DEFAULT_LED_PIN
    uint32_t t = now_ms();
    uint32_t rc = syn->row_counter;
    if (rc != s_last_row_seen) {
        s_last_row_seen = rc;
        if ((syn->cur_row & 3u) == 0u || (syn->voice_trig_mask & 0x10u)) {
            gpio_put(PICO_DEFAULT_LED_PIN, 1);
            s_led_off_ms = t + ((syn->cur_row == 0u) ? 85u : 32u);
        }
    }
    if (s_led_off_ms != 0u && t >= s_led_off_ms) {
        gpio_put(PICO_DEFAULT_LED_PIN, 0);
        s_led_off_ms = 0u;
    }
#else
    (void)syn;
#endif
}

void grove_update_display(
    const GroveStatus *st,
    const ChipSynth *syn,
    uint8_t temp_idx,
    uint32_t gen_ms
) {
    if (st->disp_type == GROVE_DISP_NONE || s_disp_i2c == NULL) return;
    uint32_t t = now_ms();
    if ((t - s_last_disp_ms) < 90u) return;
    s_last_disp_ms = t;

    uint8_t sid = syn->active_style & 3u;
    uint8_t mid = syn->active_mode & 1u;
    uint8_t chd = syn->active_chord % CHQ2_N_CHORDS;
    uint8_t arp = syn->active_arp & 7u;
    uint8_t sec = syn->active_sec < 6u ? syn->active_sec : 1u;

    if (st->disp_type == GROVE_DISP_LCD16X2 || st->disp_type == GROVE_DISP_LCD16X2_RGB) {
        char l1[20], l2[20];
        snprintf(l1, sizeof(l1), "%-6.6s %-3.3s %-5.5s",
                 CHQ2_STYLE_NAMES[sid], mid ? "MAJ" : "MIN", CHQ2_SEC_NAMES[sec]);
        snprintf(l2, sizeof(l2), "%-5.5s %-6.6s %3u",
                 CHQ2_CHORDS[chd].name, CHQ2_ARP_NAMES[arp], (unsigned)syn->bpm);
        lcd_write_line(0u, l1);
        lcd_write_line(1u, l2);

        if (st->disp_type == GROVE_DISP_LCD16X2_RGB && sid != s_last_rgb_style) {
            s_last_rgb_style = sid;
            static const uint8_t RGB[3][3] = {
                {240, 190, 50},  /* KEYGEN gold */
                {240, 64,  64},  /* NES red */
                {50,  210, 240}  /* DEMO cyan */
            };
            lcd_rgb_set(RGB[sid % 3u][0], RGB[sid % 3u][1], RGB[sid % 3u][2]);
        }
    } else if (st->disp_type == GROVE_DISP_OLED_SSD1306) {
        memset(s_oled_fb, 0, sizeof(s_oled_fb));
        char buf[26];
        snprintf(buf, sizeof(buf), "CHQ2-S  S%02u B%02u/32",
                 (unsigned)syn->active_song_num, (unsigned)(syn->active_bar_in_song + 1u));
        oled_draw_str(0, 0, buf);

        snprintf(buf, sizeof(buf), "%-6s %-3s %-6s",
                 CHQ2_STYLE_NAMES[sid], mid ? "MAJ" : "MIN", CHQ2_SEC_NAMES[sec]);
        oled_draw_str(0, 2, buf);

        snprintf(buf, sizeof(buf), "CHD:%-5s ARP:%-6.6s",
                 CHQ2_CHORDS[chd].name, CHQ2_ARP_NAMES[arp]);
        oled_draw_str(0, 3, buf);

        snprintf(buf, sizeof(buf), "%3uBPM %s %4lums",
                 (unsigned)syn->bpm, CHQ2_TEMP_NAMES[temp_idx & 3u], (unsigned long)gen_ms);
        oled_draw_str(0, 4, buf);

        uint8_t row = syn->cur_row & 15u;
        for (uint8_t r = 0; r < 16u; r++) {
            uint8_t x0 = (uint8_t)(r * 8u + 1u);
            uint8_t fill = (r == row) ? 0x7Eu : ((r & 3u) == 0u ? 0x42u : 0x24u);
            for (uint8_t dx = 0; dx < 6u; dx++) {
                s_oled_fb[6u * 128u + x0 + dx] = fill;
            }
        }

        uint8_t vm = syn->voice_trig_mask;
        snprintf(buf, sizeof(buf), "L:%c H:%c A:%c B:%c D:%c",
                 (vm & 0x01u) ? '#' : '.', (vm & 0x02u) ? '#' : '.',
                 (vm & 0x04u) ? '#' : '.', (vm & 0x08u) ? '#' : '.',
                 (vm & 0x10u) ? '#' : '.');
        oled_draw_str(0, 7, buf);
        oled_flush();
    }
}

const char *grove_display_name(GroveDisplayType t) {
    switch (t) {
        case GROVE_DISP_LCD16X2:      return "Grove 16x2 LCD (0x3E)";
        case GROVE_DISP_LCD16X2_RGB:  return "Grove 16x2 RGB LCD (0x3E/0x62)";
        case GROVE_DISP_OLED_SSD1306: return "Grove 0.96\" SSD1306 OLED (0x3C)";
        default:                      return "None (USB Serial HUD active)";
    }
}
