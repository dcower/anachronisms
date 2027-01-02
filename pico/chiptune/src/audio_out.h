#ifndef AUDIO_OUT_H
#define AUDIO_OUT_H

#include <stdint.h>
#include <stddef.h>
#include "pico_config.h"

typedef void (*AudioRenderFn)(int16_t *out_lr, size_t n_frames, void *user_ctx);

void audio_out_init(void);
void audio_out_run_loop(AudioRenderFn render_fn, void *user_ctx);
const char *audio_out_backend_name(void);

#endif /* AUDIO_OUT_H */
