// Headless libretro frontend for real SNES + SuperFX + Sony SPC700/S-DSP (bsnes / snes9x)
// Captures authentic SNES PPU frames, real 32 kHz stereo S-DSP WAV audio,
// injects SNES joypad inputs, and dumps WRAM/SRAM for cycle-accurate verification.

#include <dlfcn.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define RETRO_ENVIRONMENT_SET_PIXEL_FORMAT 10
#define RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY 9
#define RETRO_ENVIRONMENT_GET_SAVE_DIRECTORY 31
#define RETRO_ENVIRONMENT_GET_CAN_DUPE 3
#define RETRO_ENVIRONMENT_GET_VARIABLE 15
#define RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE 17
#define RETRO_ENVIRONMENT_SET_MEMORY_MAPS (36 | 0x10000)

struct retro_memory_descriptor {
    uint64_t flags;
    void *ptr;
    size_t offset;
    size_t start;
    size_t select;
    size_t disconnect;
    size_t len;
    const char *addrspace;
};

struct retro_memory_map {
    const struct retro_memory_descriptor *descriptors;
    unsigned num_descriptors;
};

static uint8_t *g_map_wram = NULL;
static size_t g_map_wram_len = 0;
static uint8_t *g_map_sram = NULL;
static size_t g_map_sram_len = 0;

#define RETRO_PIXEL_FORMAT_0RGB1555 0
#define RETRO_PIXEL_FORMAT_XRGB8888 1
#define RETRO_PIXEL_FORMAT_RGB565 2

#define RETRO_DEVICE_JOYPAD 1
#define RETRO_DEVICE_ID_JOYPAD_B 0
#define RETRO_DEVICE_ID_JOYPAD_Y 1
#define RETRO_DEVICE_ID_JOYPAD_SELECT 2
#define RETRO_DEVICE_ID_JOYPAD_START 3
#define RETRO_DEVICE_ID_JOYPAD_UP 4
#define RETRO_DEVICE_ID_JOYPAD_DOWN 5
#define RETRO_DEVICE_ID_JOYPAD_LEFT 6
#define RETRO_DEVICE_ID_JOYPAD_RIGHT 7
#define RETRO_DEVICE_ID_JOYPAD_A 8
#define RETRO_DEVICE_ID_JOYPAD_X 9
#define RETRO_DEVICE_ID_JOYPAD_L 10
#define RETRO_DEVICE_ID_JOYPAD_R 11

#define RETRO_MEMORY_SAVE_RAM 0
#define RETRO_MEMORY_SYSTEM_RAM 2

struct retro_game_info {
    const char *path;
    const void *data;
    size_t size;
    const char *meta;
};

struct retro_system_av_info {
    struct {
        unsigned base_width;
        unsigned base_height;
        unsigned max_width;
        unsigned max_height;
        float aspect_ratio;
    } geometry;
    struct {
        double fps;
        double sample_rate;
    } timing;
};

struct retro_variable {
    const char *key;
    const char *value;
};

typedef bool (*retro_environment_t)(unsigned cmd, void *data);
typedef void (*retro_video_refresh_t)(const void *data, unsigned width, unsigned height, size_t pitch);
typedef void (*retro_audio_sample_t)(int16_t left, int16_t right);
typedef size_t (*retro_audio_sample_batch_t)(const int16_t *data, size_t frames);
typedef void (*retro_input_poll_t)(void);
typedef int16_t (*retro_input_state_t)(unsigned port, unsigned device, unsigned index, unsigned id);

static unsigned g_pixel_format = RETRO_PIXEL_FORMAT_0RGB1555;
static uint8_t *g_rgb_frame = NULL;
static unsigned g_frame_w = 0, g_frame_h = 0;
static uint16_t g_joypad_mask = 0;
static bool g_raw_color = false;

// Audio capture ring/dynamic buffer (stereo interleaved int16)
static bool g_record_audio = false;
static bool g_audio_active = false;
static int16_t *g_audio_buf = NULL;
static size_t g_audio_frames = 0;
static size_t g_audio_cap = 0;

static void audio_reserve(size_t extra_frames) {
    if (g_audio_frames + extra_frames <= g_audio_cap) return;
    size_t new_cap = g_audio_cap ? g_audio_cap * 2 : 65536;
    while (new_cap < g_audio_frames + extra_frames) new_cap *= 2;
    g_audio_buf = (int16_t *)realloc(g_audio_buf, new_cap * 2 * sizeof(int16_t));
    g_audio_cap = new_cap;
}

static void cb_audio_sample(int16_t left, int16_t right) {
    if (!g_record_audio || !g_audio_active) return;
    audio_reserve(1);
    g_audio_buf[g_audio_frames * 2 + 0] = left;
    g_audio_buf[g_audio_frames * 2 + 1] = right;
    g_audio_frames++;
}

static size_t cb_audio_sample_batch(const int16_t *data, size_t frames) {
    if (g_record_audio && g_audio_active && data && frames > 0) {
        audio_reserve(frames);
        memcpy(g_audio_buf + g_audio_frames * 2, data, frames * 2 * sizeof(int16_t));
        g_audio_frames += frames;
    }
    return frames;
}

static bool cb_environment(unsigned cmd, void *data) {
    switch (cmd) {
        case RETRO_ENVIRONMENT_SET_PIXEL_FORMAT: {
            unsigned fmt = *(const unsigned *)data;
            if (fmt <= RETRO_PIXEL_FORMAT_RGB565) {
                g_pixel_format = fmt;
                return true;
            }
            return false;
        }
        case RETRO_ENVIRONMENT_GET_CAN_DUPE:
            *(bool *)data = true;
            return true;
        case RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY:
        case RETRO_ENVIRONMENT_GET_SAVE_DIRECTORY:
            *(const char **)data = "/tmp";
            return true;
        case RETRO_ENVIRONMENT_GET_VARIABLE: {
            struct retro_variable *var = (struct retro_variable *)data;
            if (!var || !var->key) return false;
            if (g_raw_color) {
                if (strcmp(var->key, "bsnes_gamma") == 0) { var->value = "100"; return true; }
                if (strcmp(var->key, "bsnes_luminance") == 0) { var->value = "100"; return true; }
                if (strcmp(var->key, "bsnes_saturation") == 0) { var->value = "100"; return true; }
                if (strcmp(var->key, "bsnes_video_gamma") == 0) { var->value = "100"; return true; }
                if (strcmp(var->key, "bsnes_video_luminance") == 0) { var->value = "100"; return true; }
                if (strcmp(var->key, "bsnes_video_saturation") == 0) { var->value = "100"; return true; }
                if (strcmp(var->key, "bsnes_gamma_ramp") == 0) { var->value = "OFF"; return true; }
            }
            return false;
        }
        case RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE:
            *(bool *)data = false;
            return true;
        case RETRO_ENVIRONMENT_SET_MEMORY_MAPS: {
            const struct retro_memory_map *mm = (const struct retro_memory_map *)data;
            if (mm && mm->descriptors) {
                for (unsigned i = 0; i < mm->num_descriptors; i++) {
                    const struct retro_memory_descriptor *d = &mm->descriptors[i];
                    if (!d->ptr || d->len == 0) continue;
                    // Match WRAM ($7E0000, 128KB or 64KB) and SuperFX Cart SRAM ($700000, 64KB)
                    if ((d->start == 0x7E0000 || d->start == 0x000000) && d->len >= 0x10000 && !g_map_wram) {
                        g_map_wram = (uint8_t *)d->ptr + d->offset;
                        g_map_wram_len = d->len;
                    } else if ((d->start == 0x700000 || d->start == 0x600000) && d->len >= 0x8000 && !g_map_sram) {
                        g_map_sram = (uint8_t *)d->ptr + d->offset;
                        g_map_sram_len = d->len;
                    }
                }
            }
            return true;
        }
        default:
            return false;
    }
}

static void cb_video_refresh(const void *data, unsigned width, unsigned height, size_t pitch) {
    if (!data || width == 0 || height == 0) return;
    if (width != g_frame_w || height != g_frame_h) {
        g_frame_w = width;
        g_frame_h = height;
        free(g_rgb_frame);
        g_rgb_frame = (uint8_t *)malloc((size_t)width * height * 3);
    }
    const uint8_t *src = (const uint8_t *)data;
    for (unsigned y = 0; y < height; y++) {
        uint8_t *dst_row = g_rgb_frame + (size_t)y * width * 3;
        if (g_pixel_format == RETRO_PIXEL_FORMAT_XRGB8888) {
            const uint32_t *row = (const uint32_t *)(src + y * pitch);
            for (unsigned x = 0; x < width; x++) {
                uint32_t p = row[x];
                dst_row[x * 3 + 0] = (p >> 16) & 0xFF;
                dst_row[x * 3 + 1] = (p >> 8) & 0xFF;
                dst_row[x * 3 + 2] = p & 0xFF;
            }
        } else if (g_pixel_format == RETRO_PIXEL_FORMAT_RGB565) {
            const uint16_t *row = (const uint16_t *)(src + y * pitch);
            for (unsigned x = 0; x < width; x++) {
                uint16_t p = row[x];
                uint8_t r = (p >> 11) & 0x1F;
                uint8_t g = (p >> 5) & 0x3F;
                uint8_t b = p & 0x1F;
                dst_row[x * 3 + 0] = (r << 3) | (r >> 2);
                dst_row[x * 3 + 1] = (g << 2) | (g >> 4);
                dst_row[x * 3 + 2] = (b << 3) | (b >> 2);
            }
        } else {
            const uint16_t *row = (const uint16_t *)(src + y * pitch);
            for (unsigned x = 0; x < width; x++) {
                uint16_t p = row[x];
                uint8_t r = (p >> 10) & 0x1F;
                uint8_t g = (p >> 5) & 0x1F;
                uint8_t b = p & 0x1F;
                dst_row[x * 3 + 0] = (r << 3) | (r >> 2);
                dst_row[x * 3 + 1] = (g << 3) | (g >> 2);
                dst_row[x * 3 + 2] = (b << 3) | (b >> 2);
            }
        }
    }
}

static void cb_input_poll(void) {}
static int16_t cb_input_state(unsigned port, unsigned device, unsigned index, unsigned id) {
    (void)index;
    if (port == 0 && device == RETRO_DEVICE_JOYPAD && id < 16) {
        return (g_joypad_mask & (1u << id)) ? 1 : 0;
    }
    return 0;
}

static void save_ppm(const char *path) {
    if (!g_rgb_frame || g_frame_w == 0 || g_frame_h == 0) return;
    FILE *f = fopen(path, "wb");
    if (!f) {
        fprintf(stderr, "Failed to open %s\n", path);
        return;
    }
    fprintf(f, "P6\n%u %u\n255\n", g_frame_w, g_frame_h);
    fwrite(g_rgb_frame, 1, (size_t)g_frame_w * g_frame_h * 3, f);
    fclose(f);
}

static void write_u16_le(FILE *f, uint16_t v) {
    uint8_t b[2] = { (uint8_t)(v & 0xFF), (uint8_t)((v >> 8) & 0xFF) };
    fwrite(b, 1, 2, f);
}

static void write_u32_le(FILE *f, uint32_t v) {
    uint8_t b[4] = {
        (uint8_t)(v & 0xFF),
        (uint8_t)((v >> 8) & 0xFF),
        (uint8_t)((v >> 16) & 0xFF),
        (uint8_t)((v >> 24) & 0xFF)
    };
    fwrite(b, 1, 4, f);
}

static void save_wav(const char *path, uint32_t sample_rate) {
    FILE *f = fopen(path, "wb");
    if (!f) {
        fprintf(stderr, "Failed to open WAV %s\n", path);
        return;
    }
    uint32_t data_bytes = (uint32_t)(g_audio_frames * 2 * sizeof(int16_t));
    fwrite("RIFF", 1, 4, f);
    write_u32_le(f, 36 + data_bytes);
    fwrite("WAVE", 1, 4, f);
    fwrite("fmt ", 1, 4, f);
    write_u32_le(f, 16);             // PCM chunk size
    write_u16_le(f, 1);              // PCM format
    write_u16_le(f, 2);              // Stereo
    write_u32_le(f, sample_rate);    // Sample rate
    write_u32_le(f, sample_rate * 4);// Byte rate
    write_u16_le(f, 4);              // Block align
    write_u16_le(f, 16);             // Bits per sample
    fwrite("data", 1, 4, f);
    write_u32_le(f, data_bytes);
    if (g_audio_frames > 0) {
        fwrite(g_audio_buf, sizeof(int16_t), g_audio_frames * 2, f);
    }
    fclose(f);

    double sum_l2 = 0.0, sum_r2 = 0.0, sum_l = 0.0, sum_r = 0.0;
    int peak = 0;
    for (size_t i = 0; i < g_audio_frames; i++) {
        int l = g_audio_buf[i * 2 + 0];
        int r = g_audio_buf[i * 2 + 1];
        sum_l2 += (double)l * l;
        sum_r2 += (double)r * r;
        sum_l += (double)l;
        sum_r += (double)r;
        int al = l < 0 ? -l : l;
        int ar = r < 0 ? -r : r;
        if (al > peak) peak = al;
        if (ar > peak) peak = ar;
    }
    double rms_l = g_audio_frames ? sqrt(sum_l2 / g_audio_frames) / 32768.0 : 0.0;
    double rms_r = g_audio_frames ? sqrt(sum_r2 / g_audio_frames) / 32768.0 : 0.0;
    double dc_l = g_audio_frames ? (sum_l / g_audio_frames) / 32768.0 : 0.0;
    double dc_r = g_audio_frames ? (sum_r / g_audio_frames) / 32768.0 : 0.0;
    printf("Saved WAV %s (%zu frames, %u Hz, %.2fs) | RMS L=%.4f R=%.4f | Peak=%.4f | DC L=%.5f R=%.5f\n",
           path, g_audio_frames, sample_rate,
           sample_rate ? (double)g_audio_frames / (double)sample_rate : 0.0,
           rms_l, rms_r, peak / 32768.0, dc_l, dc_r);
}

static uint16_t parse_buttons(const char *s) {
    uint16_t mask = 0;
    if (!s) return 0;
    char buf[128];
    strncpy(buf, s, sizeof(buf) - 1);
    buf[sizeof(buf) - 1] = 0;
    for (char *tok = strtok(buf, ",+"); tok; tok = strtok(NULL, ",+")) {
        if (strcmp(tok, "B") == 0) mask |= (1u << RETRO_DEVICE_ID_JOYPAD_B);
        else if (strcmp(tok, "Y") == 0) mask |= (1u << RETRO_DEVICE_ID_JOYPAD_Y);
        else if (strcmp(tok, "SELECT") == 0) mask |= (1u << RETRO_DEVICE_ID_JOYPAD_SELECT);
        else if (strcmp(tok, "START") == 0) mask |= (1u << RETRO_DEVICE_ID_JOYPAD_START);
        else if (strcmp(tok, "UP") == 0) mask |= (1u << RETRO_DEVICE_ID_JOYPAD_UP);
        else if (strcmp(tok, "DOWN") == 0) mask |= (1u << RETRO_DEVICE_ID_JOYPAD_DOWN);
        else if (strcmp(tok, "LEFT") == 0) mask |= (1u << RETRO_DEVICE_ID_JOYPAD_LEFT);
        else if (strcmp(tok, "RIGHT") == 0) mask |= (1u << RETRO_DEVICE_ID_JOYPAD_RIGHT);
        else if (strcmp(tok, "A") == 0) mask |= (1u << RETRO_DEVICE_ID_JOYPAD_A);
        else if (strcmp(tok, "X") == 0) mask |= (1u << RETRO_DEVICE_ID_JOYPAD_X);
        else if (strcmp(tok, "L") == 0) mask |= (1u << RETRO_DEVICE_ID_JOYPAD_L);
        else if (strcmp(tok, "R") == 0) mask |= (1u << RETRO_DEVICE_ID_JOYPAD_R);
    }
    return mask;
}

typedef struct {
    int start_frame;
    int end_frame;
    uint16_t mask;
} InputEvent;

typedef struct {
    int frame;
    char path[256];
} DumpEvent;

int main(int argc, char **argv) {
    if (argc < 4) {
        fprintf(stderr,
                "Usage: %s <core.dylib> <rom.sfc> <num_frames> "
                "[--hold start:end:BTN] [--dump frame:out.ppm] "
                "[--dump-seq start:step:end:prefix] [--wav-out out.wav] [--wav-start frame] "
                "[--dump-wram out.bin] [--dump-sram out.bin] [--raw-color]\n",
                argv[0]);
        return 1;
    }
    const char *core_path = argv[1];
    const char *rom_path = argv[2];
    int num_frames = atoi(argv[3]);

    InputEvent inputs[512];
    int n_inputs = 0;
    DumpEvent dumps[512];
    int n_dumps = 0;
    const char *wram_dump = NULL;
    const char *sram_dump = NULL;
    const char *wav_out = NULL;
    int wav_start_frame = 0;

    bool has_seq = false;
    int seq_start = 0, seq_step = 1, seq_end = 0;
    char seq_prefix[256] = {0};

    for (int i = 4; i < argc; i++) {
        if (strcmp(argv[i], "--hold") == 0 && i + 1 < argc && n_inputs < 512) {
            char buf[256];
            strncpy(buf, argv[++i], sizeof(buf) - 1);
            buf[sizeof(buf) - 1] = 0;
            char *p1 = strchr(buf, ':');
            char *p2 = p1 ? strchr(p1 + 1, ':') : NULL;
            if (p1 && p2) {
                *p1 = 0; *p2 = 0;
                inputs[n_inputs].start_frame = atoi(buf);
                inputs[n_inputs].end_frame = atoi(p1 + 1);
                inputs[n_inputs].mask = parse_buttons(p2 + 1);
                n_inputs++;
            }
        } else if (strcmp(argv[i], "--dump") == 0 && i + 1 < argc && n_dumps < 512) {
            char buf[300];
            strncpy(buf, argv[++i], sizeof(buf) - 1);
            buf[sizeof(buf) - 1] = 0;
            char *p1 = strchr(buf, ':');
            if (p1) {
                *p1 = 0;
                dumps[n_dumps].frame = atoi(buf);
                strncpy(dumps[n_dumps].path, p1 + 1, sizeof(dumps[n_dumps].path) - 1);
                n_dumps++;
            }
        } else if (strcmp(argv[i], "--dump-seq") == 0 && i + 1 < argc) {
            char buf[320];
            strncpy(buf, argv[++i], sizeof(buf) - 1);
            buf[sizeof(buf) - 1] = 0;
            char *p1 = strchr(buf, ':');
            char *p2 = p1 ? strchr(p1 + 1, ':') : NULL;
            char *p3 = p2 ? strchr(p2 + 1, ':') : NULL;
            if (p1 && p2 && p3) {
                *p1 = 0; *p2 = 0; *p3 = 0;
                seq_start = atoi(buf);
                seq_step = atoi(p1 + 1);
                if (seq_step < 1) seq_step = 1;
                seq_end = atoi(p2 + 1);
                strncpy(seq_prefix, p3 + 1, sizeof(seq_prefix) - 1);
                has_seq = true;
            }
        } else if (strcmp(argv[i], "--wav-out") == 0 && i + 1 < argc) {
            wav_out = argv[++i];
            g_record_audio = true;
        } else if (strcmp(argv[i], "--wav-start") == 0 && i + 1 < argc) {
            wav_start_frame = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--dump-wram") == 0 && i + 1 < argc) {
            wram_dump = argv[++i];
        } else if (strcmp(argv[i], "--dump-sram") == 0 && i + 1 < argc) {
            sram_dump = argv[++i];
        } else if (strcmp(argv[i], "--raw-color") == 0) {
            g_raw_color = true;
        }
    }

    void *lib = dlopen(core_path, RTLD_LAZY);
    if (!lib) {
        fprintf(stderr, "dlopen failed: %s\n", dlerror());
        return 1;
    }

    void (*retro_init)(void) = dlsym(lib, "retro_init");
    void (*retro_deinit)(void) = dlsym(lib, "retro_deinit");
    void (*retro_set_environment)(retro_environment_t) = dlsym(lib, "retro_set_environment");
    void (*retro_set_video_refresh)(retro_video_refresh_t) = dlsym(lib, "retro_set_video_refresh");
    void (*retro_set_audio_sample)(retro_audio_sample_t) = dlsym(lib, "retro_set_audio_sample");
    void (*retro_set_audio_sample_batch)(retro_audio_sample_batch_t) = dlsym(lib, "retro_set_audio_sample_batch");
    void (*retro_set_input_poll)(retro_input_poll_t) = dlsym(lib, "retro_set_input_poll");
    void (*retro_set_input_state)(retro_input_state_t) = dlsym(lib, "retro_set_input_state");
    bool (*retro_load_game)(const struct retro_game_info *) = dlsym(lib, "retro_load_game");
    void (*retro_unload_game)(void) = dlsym(lib, "retro_unload_game");
    void (*retro_run)(void) = dlsym(lib, "retro_run");
    void (*retro_get_system_av_info)(struct retro_system_av_info *) = dlsym(lib, "retro_get_system_av_info");
    void *(*retro_get_memory_data)(unsigned) = dlsym(lib, "retro_get_memory_data");
    size_t (*retro_get_memory_size)(unsigned) = dlsym(lib, "retro_get_memory_size");
    size_t (*retro_serialize_size)(void) = dlsym(lib, "retro_serialize_size");
    bool (*retro_serialize)(void *, size_t) = dlsym(lib, "retro_serialize");

    retro_set_environment(cb_environment);
    retro_set_video_refresh(cb_video_refresh);
    retro_set_audio_sample(cb_audio_sample);
    retro_set_audio_sample_batch(cb_audio_sample_batch);
    retro_set_input_poll(cb_input_poll);
    retro_set_input_state(cb_input_state);
    retro_init();

    FILE *rf = fopen(rom_path, "rb");
    if (!rf) {
        fprintf(stderr, "Cannot open ROM: %s\n", rom_path);
        return 1;
    }
    fseek(rf, 0, SEEK_END);
    long rsize = ftell(rf);
    fseek(rf, 0, SEEK_SET);
    uint8_t *rdata = (uint8_t *)malloc((size_t)rsize);
    if (fread(rdata, 1, (size_t)rsize, rf) != (size_t)rsize) {
        fprintf(stderr, "Failed reading ROM\n");
        fclose(rf);
        return 1;
    }
    fclose(rf);

    struct retro_game_info ginfo = { rom_path, rdata, (size_t)rsize, NULL };
    if (!retro_load_game(&ginfo)) {
        fprintf(stderr, "retro_load_game failed!\n");
        return 1;
    }

    struct retro_system_av_info av;
    memset(&av, 0, sizeof(av));
    retro_get_system_av_info(&av);
    printf("Loaded %s (%ld bytes) | Core timing: %.4f Hz | Audio: %.2f Hz | Base: %ux%u\n",
           rom_path, rsize, av.timing.fps, av.timing.sample_rate,
           av.geometry.base_width, av.geometry.base_height);

    int seq_idx = 0;
    for (int f = 0; f < num_frames; f++) {
        g_audio_active = (f >= wav_start_frame);
        g_joypad_mask = 0;
        for (int j = 0; j < n_inputs; j++) {
            if (f >= inputs[j].start_frame && f <= inputs[j].end_frame) {
                g_joypad_mask |= inputs[j].mask;
            }
        }
        retro_run();
        for (int d = 0; d < n_dumps; d++) {
            if (dumps[d].frame == f) {
                save_ppm(dumps[d].path);
                printf("Saved frame %d (%ux%u) -> %s\n", f, g_frame_w, g_frame_h, dumps[d].path);
            }
        }
        if (has_seq && f >= seq_start && f <= seq_end && ((f - seq_start) % seq_step == 0)) {
            char spath[320];
            snprintf(spath, sizeof(spath), "%s_%04d.ppm", seq_prefix, seq_idx++);
            save_ppm(spath);
        }
    }
    if (has_seq) {
        printf("Saved %d sequence frames (%s_*.ppm)\n", seq_idx, seq_prefix);
    }

    if (wav_out) {
        uint32_t sr = av.timing.sample_rate > 1000.0 ? (uint32_t)llround(av.timing.sample_rate) : 32040;
        save_wav(wav_out, sr);
    }

    uint8_t *ser_buf = NULL;
    size_t ser_sz = 0;
    if ((wram_dump || sram_dump) && retro_serialize_size && retro_serialize) {
        void *wp = (retro_get_memory_data && retro_get_memory_size) ? retro_get_memory_data(RETRO_MEMORY_SYSTEM_RAM) : NULL;
        size_t wsz = (retro_get_memory_data && retro_get_memory_size) ? retro_get_memory_size(RETRO_MEMORY_SYSTEM_RAM) : 0;
        if (!wp || wsz == 0) {
            ser_sz = retro_serialize_size();
            if (ser_sz > 0) {
                ser_buf = (uint8_t *)malloc(ser_sz);
                if (ser_buf && !retro_serialize(ser_buf, ser_sz)) {
                    free(ser_buf);
                    ser_buf = NULL;
                    ser_sz = 0;
                }
            }
        }
    }

    if (wram_dump) {
        void *p = (retro_get_memory_data && retro_get_memory_size) ? retro_get_memory_data(RETRO_MEMORY_SYSTEM_RAM) : NULL;
        size_t sz = (retro_get_memory_data && retro_get_memory_size) ? retro_get_memory_size(RETRO_MEMORY_SYSTEM_RAM) : 0;
        if ((!p || sz == 0) && g_map_wram && g_map_wram_len > 0) {
            p = g_map_wram;
            sz = g_map_wram_len;
        }
        if ((!p || sz == 0) && ser_buf && ser_sz > 0x23100) {
            static const char sig[20] = "OVERWORLD\0BOSS     ";
            for (size_t i = 0x3100; i + 20 <= ser_sz; i++) {
                if (memcmp(ser_buf + i, sig, 20) == 0 && (i - 0x3100) + 0x20000 <= ser_sz) {
                    p = ser_buf + (i - 0x3100);
                    sz = 0x20000;
                    break;
                }
            }
        }
        if (p && sz > 0) {
            FILE *wf = fopen(wram_dump, "wb");
            if (wf) { fwrite(p, 1, sz, wf); fclose(wf); }
            printf("Dumped WRAM (%zu bytes) -> %s\n", sz, wram_dump);
        }
    }
    if (sram_dump) {
        void *p = (retro_get_memory_data && retro_get_memory_size) ? retro_get_memory_data(RETRO_MEMORY_SAVE_RAM) : NULL;
        size_t sz = (retro_get_memory_data && retro_get_memory_size) ? retro_get_memory_size(RETRO_MEMORY_SAVE_RAM) : 0;
        if ((!p || sz == 0) && g_map_sram && g_map_sram_len > 0) {
            p = g_map_sram;
            sz = g_map_sram_len;
        }
        if ((!p || sz == 0) && ser_buf && ser_sz > 0x10000) {
            static const char ssig[9] = "SMUSLOG!";
            for (size_t i = 0x0FF8; i + 8 <= ser_sz; i++) {
                if (memcmp(ser_buf + i, ssig, 8) == 0 && (i - 0x0FF8) + 0x10000 <= ser_sz) {
                    p = ser_buf + (i - 0x0FF8);
                    sz = 0x10000;
                    break;
                }
            }
        }
        if (p && sz > 0) {
            FILE *sf = fopen(sram_dump, "wb");
            if (sf) { fwrite(p, 1, sz, sf); fclose(sf); }
            printf("Dumped SRAM (%zu bytes) -> %s\n", sz, sram_dump);
        }
    }
    free(ser_buf);

    retro_unload_game();
    retro_deinit();
    free(rdata);
    free(g_rgb_frame);
    free(g_audio_buf);
    dlclose(lib);
    return 0;
}
