#ifndef AUDIO_OUT_H
#define AUDIO_OUT_H

#include <stdint.h>
#include <stddef.h>
#include "pico_config.h"

/* Callback invoked by Core 1 loop to fill `n_frames` interleaved stereo int16 samples */
typedef void (*AudioRenderFn)(int16_t *out_lr, size_t n_frames, void *user_ctx);

/* Initialize the selected audio backend (PWM or I2S) with double-buffered DMA */
void audio_out_init(void);

/* Run the continuous Core 1 audio pump (blocks forever, filling DMA ping-pong buffers) */
void audio_out_run_loop(AudioRenderFn render_fn, void *user_ctx);

/* Human-readable backend name for USB serial banner */
const char *audio_out_backend_name(void);

#endif /* AUDIO_OUT_H */
