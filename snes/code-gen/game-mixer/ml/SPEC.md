# `GMIX` v1 Binary Contract & Bit-Exact SuperFX + 65C816 Spec

Locked contract between `@mixer-ml` (`snes-game-mixer/ml/`) and `@mixer-rom` (`snes-game-mixer/rom/`) for **SUPER FX2 // AI GAME MIXER** (`snes-game-mixer`).

The **ENTIRE** binary (`mixer_llm.bin` = `54,920 B = 0xD688 < 65,536 B`) fits inside a **single 64 KB GSU-2 linear ROM bank (`ROMB = $41`)** (mirrored for 65C816 LoROM reads at `$02:8000..$02:FFFF` and `$03:8000..$03:FFFF`) — zero bank crossings during LLM generation or Art Forge rasterization!

Both the 21.47 MHz SuperFX GSU-2 **Engine A** (MinGRU LLM + AI Art Forge), the 3.58 MHz 65C816 **Engine B** (60 FPS Multi-Mechanic Runtime), and the pure-integer Python reference (`snes-game-mixer/ml/ref_mixer.py`) MUST implement every equation, palette blend, sprite rasterizer, rounding rule, collision box, and LFSR step below **bit-for-bit**.

---

## 1. Integer Conventions & Prompt Indexing

- `to_u16(x)`: `x & 0xFFFF` (unsigned 16-bit).
- `to_i16(x)`: `x &= 0xFFFF; return x - 65536 if x >= 32768 else x` (signed 16-bit two's-complement).
- `clamp_i8(x)`: `max(-127, min(127, x))` (symmetric signed `int8`, never `-128` for activations/states).
- All right shifts `>>` on signed integers are **arithmetic right shifts** (matching Python `>>` and GSU-2 `ASR` / `FMULT; ROL`).
- All multi-byte fields in `mixer_llm.bin` are **little-endian**.
- **6 Mini-Game Ingredients (`0..5`)**:
  - `0: SPACE` · `1: FLAPPY` · `2: BRICK` · `3: SNAKE` · `4: FROGGER` · `5: ASTEROID`
- **4 Combination Slots (`6 × 6 × 7 × 4 = 1,008` Mashups!)**:
  - **Slot 0 (`game_a in 0..5`)**: Hero / Controls / Art base (`SPACE..ASTEROID`)
  - **Slot 1 (`game_b in 0..5`)**: Primary World / Enemy / Art fusion (`SPACE..ASTEROID`)
  - **Slot 2 (`game_c in 0..6`)**: 3rd Game Layer (`0: NONE`, `1..6: SPACE..ASTEROID`)
  - **Slot 3 (`twist in 0..3`)**: `0: CLASSIC` · `1: LOW-GRAV` · `2: TURBO` · `3: CHAOS`
- **Prompt Index (`prompt_idx in 0..1007`)**:
  - `prompt_idx = ((game_a * 6 + game_b) * 7 + game_c) * 4 + twist`
  - `OOD_MASK[126]` (`uint8[126]` at `0x0040..0x00BD`, LSB-first):
    `is_ood(prompt_idx) = (OOD_MASK[prompt_idx >> 3] >> (prompt_idx & 7)) & 1`
  - **Strict Zero-Leakage `[OOD]` Holdout (`656 / 1,008` Mashups, ZERO training examples!)**:
    - **12 complete 2-game `(game_a, game_b)` pairs (`game_c = 0`) × 4 twists = 48 held-out 2-game mashups**:
      `(FLAPPY, SPACE)`, `(SNAKE, FROGGER)`, `(BRICK, SPACE)`, `(FLAPPY, BRICK)`, `(SPACE, SNAKE)`, `(BRICK, SNAKE)`, `(FROGGER, SPACE)`, `(ASTEROID, BRICK)`, `(SNAKE, FLAPPY)`, `(FROGGER, BRICK)`, `(ASTEROID, FLAPPY)`, `(SPACE, ASTEROID)`.
    - **152 complete 3-game `(game_a, game_b, game_c)` triples (`70.4%` of all `216` triples) × 4 twists = 608 held-out 3-game mashups**, including every triple built on the 12 held-out `(A, B)` pairs PLUS headline triples like `FLAPPY + SPACE + BRICK`, `SNAKE + FROGGER + SPACE`, `BRICK + ASTEROID + FLAPPY`, `SPACE + SNAKE + FROGGER`, `FLAPPY + BRICK + SNAKE`, `FROGGER + SPACE + ASTEROID`.
    - `OOD_SHOWCASE[16][4]` (`0x00C0..0x00FF`): up to 16 curated `(game_a, game_b, game_c, twist)` tuples (`0xFF` in byte 0 terminates unused entries) for instant `Y`-button browsing on SNES!

---

## 2. Mode 1 Playfield, Palette Fusion & AI Art Forge

### 2.1 Mode 1 Playfield (`256 × 224`)
- Top HUD bar (BG2): `y = 0..23` (3 tile rows: Mashup Title `[A+B · TWIST]`, `[OOD]` badge, Score, HP hearts, Goal)
- Bottom rule-flash bar (BG2): `y = 208..223` (2 tile rows: live triggered opcode flash + SNES keycap hints)
- Active Arena (BG1 + OAM): `X in [8, 248)` (`240 px`), `Y in [24, 208)` (`184 px`)
- `16 × 16` sprite top-left Q8.8 bounds:
  - `X_MIN = 8 << 8` (`0x0800`), `X_MAX = 232 << 8` (`0xE800`)
  - `Y_MIN = 24 << 8` (`0x1800`), `Y_MAX = 192 << 8` (`0xC000`)

### 2.2 AI Palette Fusion (`PAL_RAMPS`, `144 B` at `0x0500`)
Stored in Bank `$41`:
- `BG_RAMP[6][8]` (`96 B`, `uint16` LE SNES `BGR555` at `0x0500`): 8 arena background shades per ingredient (`0..5`).
- `OBJ_RAMP[6][4]` (`48 B`, `uint16` LE SNES `BGR555` at `0x0560`): `[shadow, mid, bright, hot_accent]` per ingredient (`0..5`).

Exact zero-division 50/50 `BGR555` blend helper:
```python
def blend_bgr555(c1: int, c2: int) -> int:
    return ((c1 & 0x7BDE) >> 1) + ((c2 & 0x7BDE) >> 1)
```
Given `pal_a` (`0..5`) and `pal_b` (`0..5`) from Part 1 bytecode:
- **Fused BG1 Palette (`bg_pal[16]`, `32 B`)**:
  - `bg_pal[0..7]  = BG_RAMP[pal_a][0..7]`
  - `bg_pal[8..15] = BG_RAMP[pal_b][0..7]`
- **Fused OBJ Palette (`obj_pal[16]`, `32 B`)**:
  - `obj_pal[0] = 0x0000` (transparent)
  - `obj_pal[1] = 0x0842` (crisp 16-bit dark ink outline)
  - `obj_pal[2..4]   = OBJ_RAMP[pal_a][0..2]` (**Ramp 0 = Game A**)
  - `obj_pal[5..7]   = OBJ_RAMP[pal_b][0..2]` (**Ramp 1 = Game B**)
  - `obj_pal[8..10]  = [blend_bgr555(OBJ_RAMP[pal_a][k], OBJ_RAMP[pal_b][k]) for k in range(3)]` (**Ramp 2 = Blended**)
  - `obj_pal[11..13] = [OBJ_RAMP[pal_a][3], OBJ_RAMP[pal_b][3], blend_bgr555(OBJ_RAMP[pal_b][3], 0x7FFF)]` (**Ramp 3 = Hot Accent**)
  - `obj_pal[14] = 0x5EFB` (warm ivory shine)
  - `obj_pal[15] = 0x7FFF` (pure specular white)

### 2.3 SuperFX AI Art Forge (`4 × 16×16` 4bpp SNES OAM Sprites)
Bank `$41` stores `ART_PARTS[36][64]` (`2,304 B` at `0x0600`): 36 modular `16×16` 2bpp pixel-art stamps (`64 B` each, 4 pixels/byte LSB-first: `pix2 = (part[y*4 + (x>>2)] >> ((x & 3) << 1)) & 3`).

Four `16×16` chunky canvases (`canvas[4][256]`, `uint8` values `0..15`, Cart SRAM `$70:0800..$70:0BFF`):
- `Slot 0`: `HERO`
- `Slot 1`: `ENEMY`
- `Slot 2`: `HAZARD`
- `Slot 3`: `PICKUP`

Execution of Part 1 (AI Art Forge bytecode, `0..59`, ending at `ART_DONE = 60`):
1. Initialize `canvas[0..3][0..255] = 0`, `pal_a = 0`, `pal_b = 1`, `cur_slot = 0`, `cur_ramp = 0`, `bg = 0`.
2. On `PAL_A_*` (`0..5`): `pal_a = op`.
3. On `PAL_B_*` (`6..11`): `pal_b = op - 6`.
4. On `FORGE_*` (`12..15`): `cur_slot = op - 12`.
5. On `RAMP_*` (`16..19`): `cur_ramp = op - 16`.
6. On any part stamp opcode (`20..55`, `part_id = op - 20`):
   - `base = 2 + cur_ramp * 3` (`2, 5, 8, or 11`).
   - For `y = 0..15`, `x = 0..15`:
     - `p2 = (ART_PARTS[part_id][y*4 + (x>>2)] >> ((x & 3) << 1)) & 3`
     - If `p2 != 0`: `canvas[cur_slot][y*16 + x] = base + (p2 - 1)`.
7. On `BG_*` (`56..59`): `bg = op - 56`.
8. **Auto 1px Dark Outline Pass** (run on each slot `s = 0..3` upon `ART_DONE`, or live after each part stamp for preview):
   - First clear any prior outline pixels (`if c == 1: c = 0`, only needed if previewing mid-stream).
   - For `y = 0..15`, `x = 0..15`:
     - If `canvas[s][y*16 + x] == 0`:
       - If any in-bounds 4-neighbor `(x-1,y), (x+1,y), (x,y-1), (x,y+1)` has value `>= 2`:
         - `canvas[s][y*16 + x] = 1`.
   - *(Checking `>= 2` guarantees single-pass in-place outline with ZERO cascading and ZERO scratch buffer!)*
9. **Exact SNES 4bpp Planar OBJ Tile Packer (`4 × 128 B = 512 B` at `$70:0600..$70:07FF`)**:
   - Each `16×16` sprite `s` emits 4 `8×8` SNES 4bpp tiles in order:
     - Tile `0` (`+0 B`): top-left (`x=0..7, y=0..7`)
     - Tile `1` (`+32 B`): top-right (`x=8..15, y=0..7`)
     - Tile `2` (`+64 B`): bottom-left (`x=0..7, y=8..15`)
     - Tile `3` (`+96 B`): bottom-right (`x=8..15, y=8..15`)
   - *(In SNES OBJ VRAM with 16-tile row stride, DMA Tiles `0,1` to row `r` cols `c,c+1` and Tiles `2,3` to row `r+1` cols `c,c+1`!)*
   - Within each `8×8` tile (`32 B`), for row `ry = 0..7`:
     - `bp0..bp3` accumulate bit `0..3` of pixel `x = 0..7` with `x=0` at MSB (`bit 7`) and `x=7` at LSB (`bit 0`).
     - Bytes `0..15`: `bp0[ry], bp1[ry]` interleaved (`tile[ry*2] = bp0`, `tile[ry*2+1] = bp1`).
     - Bytes `16..31`: `bp2[ry], bp3[ry]` interleaved (`tile[16+ry*2] = bp2`, `tile[16+ry*2+1] = bp3`).

---

## 3. Unified Bytecode ISA (`M_out = 104`, `V = 127`)

Every generated program is `28..56` bytes (`min_len = 28`, `max_len = 56`) containing Part 1 (`0..59`), `ART_DONE` (`60`), Part 2 (`61..101`), and `HALT` (`102`).

### 3.1 Complete 104-Opcode Table (`0..103`)

| Opcode | Mnemonic | Category & Effect |
|---:|---|---|
| `0..5` | `PAL_A_SPACE, PAL_A_FLAPPY, PAL_A_BRICK, PAL_A_SNAKE, PAL_A_FROG, PAL_A_ASTRO` | `art.pal_a = op - 0` |
| `6..11` | `PAL_B_SPACE, PAL_B_FLAPPY, PAL_B_BRICK, PAL_B_SNAKE, PAL_B_FROG, PAL_B_ASTRO` | `art.pal_b = op - 6` |
| `12..15` | `FORGE_HERO, FORGE_ENEMY, FORGE_HAZARD, FORGE_PICKUP` | `cur_slot = op - 12` |
| `16..19` | `RAMP_A, RAMP_B, RAMP_BLEND, RAMP_HOT` | `cur_ramp = op - 16` |
| `20..25` | `H_SHIP, H_BIRD, H_PADDLE, H_VIPER, H_FROG, H_DELTA` | Stamp `ART_PARTS[0..5]` (Hero bases) |
| `26..31` | `A_WINGS, A_BEAK, A_BUMPER, A_FANGS, A_LEGS, A_THRUST` | Stamp `ART_PARTS[6..11]` (Hero fused attachments) |
| `32..39` | `E_ALIEN, E_PIPE, E_BRICK, E_CAR, E_METEOR, E_DRONE, E_TURRET, E_SPIKES` | Stamp `ART_PARTS[12..19]` (Enemy bases & overlays) |
| `40..45` | `Z_PIPE, Z_BRICK, Z_CAR, Z_ROCK, Z_LASER, Z_NEON` | Stamp `ART_PARTS[20..25]` (Hazard bases & overlays) |
| `46..51` | `P_APPLE, P_STAR, P_RING, P_GEM, P_LILY, P_COIN` | Stamp `ART_PARTS[26..31]` (Pickup bases) |
| `52..55` | `P_HALO, P_SPARK, Z_SHIELD, Z_CROWN` | Stamp `ART_PARTS[32..35]` (Extra fused accents) |
| `56..59` | `BG_STARS, BG_SKY, BG_GRID, BG_HIGHWAY` | `cfg.bg = op - 56` |
| `60` | `ART_DONE` | End of Part 1 (Art Forge); start of Part 2 (Game Logic) |
| `61..65` | `MOVE_FLAP, MOVE_HORIZ, MOVE_FREE4, MOVE_LANE_HOP, MOVE_DRIFT` | `cfg.move = op - 61` |
| `66..68` | `SPD_SLOW, SPD_MED, SPD_FAST` | `cfg.spd = op - 66` |
| `69..73` | `TOOL_LASER_UP, TOOL_LASER_FWD, TOOL_BALL, TOOL_TRAIL, TOOL_SHIELD` | `cfg.tools |= 1 << (op - 69)` (concurrent bitmask!) |
| `74..76` | `WORLD_PIPES, WORLD_BRICKS, WORLD_TRAFFIC` | `cfg.world_mask |= 1 << (op - 74)` (concurrent bitmask!) |
| `77..80` | `ENEMY_NONE, ENEMY_ALIENS, ENEMY_METEORS, ENEMY_DRONES` | `cfg.enemy = op - 77` |
| `81..83` | `EFIRE_NONE, EFIRE_DOWN, EFIRE_AIM` | `cfg.efire = op - 81` |
| `84..86` | `RATE_SLOW, RATE_MED, RATE_FAST` | `cfg.rate = op - 84` |
| `87..89` | `PICKUP_NONE, PICKUP_DRIFT, PICKUP_ARENA` | `cfg.pickup = op - 87` |
| `90..93` | `SCORE_KILL, SCORE_GATE, SCORE_BRICK, SCORE_PICKUP` | `cfg.score_mask |= 1 << (op - 90)` |
| `94..95` | `GOAL_12, GOAL_20` | `cfg.goal = 12 if op == 94 else 20` |
| `96..97` | `HP_3, HP_5` | `cfg.hp_max = 3 if op == 96 else 5` |
| `98..101` | `TWIST_CLASSIC, TWIST_LOWGRAV, TWIST_TURBO, TWIST_CHAOS` | `cfg.twist = op - 98` |
| `102` | `HALT` | Stop compilation |
| `103` | `NOP` | Masked out (`-128`) during LLM sampling |

### 3.2 Prompt Tokens (LLM Input Only, `104..126`, `V = 127`)
- `104..109`: `<A:SPACE>, <A:FLAPPY>, <A:BRICK>, <A:SNAKE>, <A:FROGGER>, <A:ASTEROID>` (`104 + game_a`)
- `110..115`: `<B:SPACE>, <B:FLAPPY>, <B:BRICK>, <B:SNAKE>, <B:FROGGER>, <B:ASTEROID>` (`110 + game_b`)
- `116..122`: `<C:NONE>, <C:SPACE>, <C:FLAPPY>, <C:BRICK>, <C:SNAKE>, <C:FROGGER>, <C:ASTEROID>` (`116 + game_c`)
- `123..126`: `<T:CLASSIC>, <T:LOWGRAV>, <T:TURBO>, <T:CHAOS>` (`123 + twist`)

### 3.3 Compiler Defaults & Safety Guards (`compile_mix(prog)`)
Defaults before scanning `prog` (stopping at `HALT = 102`):
- `pal_a=0, pal_b=1, bg=0, move=2 (FREE4), spd=1 (MED), tools=0, world_mask=0, enemy=0, efire=0, rate=1, pickup=0, score_mask=0, goal=12, hp_max=5, twist=0`
- Post-scan safety guards (identical in Python & 65C816):
  - If `world_mask == 0` and `enemy == 0` and `pickup == 0`: `enemy = 1 (ENEMY_ALIENS)`.
  - If `tools == 0` and (`enemy != 0` or `(world_mask & 2) != 0`): `tools = 1 (TOOL_LASER_UP)`.
  - If `score_mask == 0`: `score_mask = 0x0F`.
  - If `canvas[s]` is completely empty (all zeros) for any `s in 0..3`: stamp default part (`[0, 12, 20, 26][s]`) with `ramp = s & 3` before auto-outline so every sprite slot is always visible!

---

## 4. Engine B: Exact 60 FPS Deterministic Multi-Mechanic Runtime

### 4.1 Capacities, Joypad & Tables
- Capacities: `MAX_PIPES = 2`, `MAX_BRICKS = 10` (`2×5`), `MAX_CARS = 6` (`3 lanes × 2`), `MAX_BALLS = 2`, `MAX_TRAIL = 8`, `MAX_ENT = 6`, `MAX_PICKUP = 2`, `MAX_PBUL = 6`, `MAX_EBUL = 8`.
- SNES Joypad bitmask (`pad`, `uint16`, `$4218`):
  - `BTN_R=0x0010, BTN_L=0x0020, BTN_X=0x0040, BTN_A=0x0080`
  - `BTN_RIGHT=0x0100, BTN_LEFT=0x0200, BTN_DOWN=0x0400, BTN_UP=0x0800`
  - `BTN_START=0x1000, BTN_SELECT=0x2000, BTN_Y=0x4000, BTN_B=0x8000`
- **Twist-Indexed Lookup Tables (Zero Multiply, Zero Divide)**:
  - `HERO_SPD[3][4]` (`[spd][twist]`):
    - `SLOW (0)`: `[0x01A0, 0x01A0, 0x0240, 0x01E0]`
    - `MED  (1)`: `[0x0240, 0x0240, 0x0300, 0x0280]`
    - `FAST (2)`: `[0x02E0, 0x02E0, 0x03C0, 0x0340]`
  - `FLAP_GRAV[4]` = `[0x002C, 0x0018, 0x0038, 0x0030]`
  - `FLAP_VEL[4]`  = `[-0x03E0, -0x02E0, -0x0480, -0x0420]`
  - `PIPE_SPD[4]`  = `[0x0120, 0x0100, 0x01A0, 0x0160]`
  - `PIPE_GAP[4]`  = `[64, 72, 60, 58]` (pixels)
  - `BALL_SPD[4]`  = `[0x01B0, 0x0140, 0x0250, 0x0200]`
  - `CAR_SPD[4]`   = `[0x0140, 0x0110, 0x01E0, 0x01A0]`
  - `CAR_SPD_F[4]` = `[0x01C0, 0x0170, 0x0280, 0x0240]`
  - `RATE_INT[3][4]` (`[rate][twist]`):
    - `SLOW (0)`: `[68, 72, 50, 48]`
    - `MED  (1)`: `[48, 52, 36, 34]`
    - `FAST (2)`: `[34, 38, 26, 24]`
  - `SHOT_CD[4]` = `[10, 10, 8, 8]`
  - `EFIRE_CD[4]` = `[72, 76, 56, 44]`
  - Brick grid fixed coordinates (`b = 0..9`, `row = b // 5`, `col = b % 5`):
    - `BRICK_X[5] = [32, 76, 120, 164, 208]`, `BRICK_Y[2] = [34, 56]`.
  - Traffic fixed lane Y (`lane = 0..2`):
    - `LANE_Y[3] = [88, 124, 160]`.

### 4.2 Deterministic Helpers
1. **16-bit Galois LFSR (`next_rng`)**: `lsb = rng & 1; rng >>= 1; if lsb: rng ^= 0xB400; return rng`.
2. **`rand_x_192(r)`**: `v = r & 0xFF; if v >= 192: v -= 192; return 24 + v` (`24..215`).
3. **`rand_y_128(r)`**: `return 44 + (r & 0x7F)` (`44..171`).
4. **`octant_vel(dx, dy, card_spd, diag_spd, def_vy)`**: Identical to `ARCD` v1:
   - `adx = abs(dx), ady = abs(dy)`
   - If `adx == 0 and ady == 0`: `(0, def_vy)`
   - If `adx > (ady << 1)`: `(card_spd if dx >= 0 else -card_spd, 0)`
   - If `ady > (adx << 1)`: `(0, card_spd if dy >= 0 else -card_spd)`
   - Else: `(diag_spd if dx >= 0 else -diag_spd, diag_spd if dy >= 0 else -diag_spd)`.

### 4.3 Game Reset (`reset_game(cfg, prompt_idx, seed_u16)`)
- `game_rng = ((seed_u16 ^ (((prompt_idx + 1) * 0x5A3D) & 0xFFFF)) ^ 0xA55A) & 0xFFFF`; if `0`: `0xBEEF`.
- `frame = 0`, `score = 0`, `hp = cfg.hp_max`, `status = 0` (`0=PLAY, 1=WIN, 2=LOSE`).
- `invuln = 0`, `shot_cd = 0`, `shield_timer = 0`, `shield_cd = 0`, `hop_cd = 0`, `frog_crossed = 0`, `prev_pad = 0`, `last_rule_op = 0xFF`, `rule_flash = 0`, `p_vx = 0`, `p_vy = 0`.
- Initial hero position by `cfg.move`:
  - `MOVE_FLAP (0)`: `(56 << 8, 104 << 8)`
  - `MOVE_HORIZ (1)`: `(120 << 8, 186 << 8)`
  - `MOVE_FREE4 (2)`: `(120 << 8, 136 << 8)`
  - `MOVE_LANE_HOP (3)`: `(120 << 8, 184 << 8)`
  - `MOVE_DRIFT (4)`: `(120 << 8, 128 << 8)`
- Clear `ents[0..5]`, `pbul[0..5]`, `ebul[0..7]`.
- **Pipes** (if `cfg.world_mask & 1`):
  - `pipe[0] = (x=136<<8, gap_y=96, scored=0, active=1)`
  - `pipe[1] = (x=236<<8, gap_y=116, scored=0, active=1)`
  - Else both `active=0`.
- **Bricks** (if `cfg.world_mask & 2`): `bricks[0..9] = 1`; else `0`.
- **Traffic** (if `cfg.world_mask & 4`):
  - `sp = CAR_SPD[cfg.twist]`, `spf = CAR_SPD_F[cfg.twist]`.
  - `cars[0] = (24<<8,  +sp)` (lane 0), `cars[1] = (152<<8, +sp)` (lane 0)
  - `cars[2] = (64<<8, -spf)` (lane 1), `cars[3] = (192<<8, -spf)` (lane 1)
  - `cars[4] = (100<<8, +sp)` (lane 2), `cars[5] = (220<<8, +sp)` (lane 2)
  - All `active = 1`; else `active = 0`.
- **Balls** (if `cfg.tools & 4`):
  - `bs = BALL_SPD[cfg.twist]`
  - `ball[0] = (120<<8, 104<<8, +bs, +bs, active=1)`
  - If `cfg.twist == 3 (CHAOS)`: `ball[1] = (136<<8, 92<<8, -bs, +bs, active=1)` else `active=0`.
  - Else both `active=0`.
- **Trail** (if `cfg.tools & 8`):
  - `trail_len = 4`, `trail_cd = 0`; initialize `trail[0..7] = (p_x, p_y)`.
  - Else `trail_len = 0`.
- **Enemy spawner**: `spawn_timer = 18` if `cfg.enemy != 0` else `0xFFFF`.
- **Pickups**:
  - If `cfg.pickup == 2 (PICKUP_ARENA)`: spawn both `pickups[0..1]` immediately using `r = next_rng()`, `x = rand_x_192(r)<<8`, `y = rand_y_128(next_rng())<<8`, `vx=0, vy=0, active=1`.
  - Else if `cfg.pickup == 1 (PICKUP_DRIFT)`: `pickup_timer = 32`, `pickups[0..1].active = 0`.
  - Else: `pickup_timer = 0xFFFF`, `pickups[0..1].active = 0`.

### 4.4 Exact Per-Frame Update Order (`step_frame(pad)`)
If `status != 0`: `prev_pad = pad`; return immediately.

1. **Frame & Timers**:
   - `frame += 1`; `pressed = pad & (~prev_pad & 0xFFFF)`; `prev_pad = pad`.
   - Decrement `invuln, shot_cd, shield_timer, shield_cd, hop_cd, rule_flash` by 1 if `> 0`.

2. **Hero Movement (`cfg.move`)**:
   - `spd = HERO_SPD[cfg.spd][cfg.twist]`; if `shield_timer > 0`: `spd += 0x00C0`.
   - `MOVE_FLAP (0)`:
     - `dx = ((spd >> 1) if (pad & BTN_RIGHT) else 0) - ((spd >> 1) if (pad & BTN_LEFT) else 0)`
     - `p_x = max(16<<8, min(224<<8, (p_x + dx) & 0xFFFF))`
     - If `(pressed & (BTN_UP | BTN_B)) != 0`: `p_vy = FLAP_VEL[cfg.twist]`.
     - `p_vy = min(0x0480, p_vy + FLAP_GRAV[cfg.twist])`
     - `p_y = (p_y + p_vy) & 0xFFFF`
     - If `p_y < Y_MIN or p_y >= 0xE000`: `p_y = Y_MIN; p_vy = 0`
     - Else if `p_y > Y_MAX`: `p_y = Y_MAX; p_vy = 0`.
   - `MOVE_HORIZ (1)`:
     - `dx = (spd if (pad & BTN_RIGHT) else 0) - (spd if (pad & BTN_LEFT) else 0)`
     - `dy = ((spd >> 1) if (pad & BTN_DOWN) else 0) - ((spd >> 1) if (pad & BTN_UP) else 0)`
     - `p_x = max(X_MIN, min(X_MAX, (p_x + dx) & 0xFFFF))`
     - `p_y = max(168<<8, min(Y_MAX, (p_y + dy) & 0xFFFF))`.
   - `MOVE_FREE4 (2)`:
     - `dx = (spd if (pad & BTN_RIGHT) else 0) - (spd if (pad & BTN_LEFT) else 0)`
     - `dy = (spd if (pad & BTN_DOWN) else 0) - (spd if (pad & BTN_UP) else 0)`
     - `p_x = max(X_MIN, min(X_MAX, (p_x + dx) & 0xFFFF))`
     - `p_y = max(Y_MIN, min(Y_MAX, (p_y + dy) & 0xFFFF))`.
   - `MOVE_LANE_HOP (3)`:
     - `dx = (spd if (pad & BTN_RIGHT) else 0) - (spd if (pad & BTN_LEFT) else 0)`
     - `p_x = max(X_MIN, min(X_MAX, (p_x + dx) & 0xFFFF))`
     - If `hop_cd == 0`:
       - If `pad & BTN_UP`: `p_y = max(Y_MIN, p_y - (24<<8))`; `hop_cd = 10`
       - Else if `pad & BTN_DOWN`: `p_y = min(Y_MAX, p_y + (24<<8))`; `hop_cd = 10`.
     - If `(cfg.world_mask & 4) != 0`:
       - If `p_y <= (40<<8)` and `frog_crossed == 0`: `frog_crossed = 1`; `score += 2`; `last_rule_op = 91 (SCORE_GATE)`; `rule_flash = 20`.
       - Else if `p_y >= (168<<8)`: `frog_crossed = 0`.
   - `MOVE_DRIFT (4)`:
     - `acc = 0x0058 if cfg.twist == 2 else 0x0040`
     - If `pad & BTN_RIGHT`: `p_vx += acc`
     - If `pad & BTN_LEFT`:  `p_vx -= acc`
     - If `pad & BTN_DOWN`:  `p_vy += acc`
     - If `pad & BTN_UP`:    `p_vy -= acc`
     - Drag: `sh = 5 if cfg.twist == 1 else 4`; `p_vx -= (p_vx >> sh)`; `p_vy -= (p_vy >> sh)`.
     - Clamp `p_vx, p_vy` to `[-spd, +spd]`.
     - `p_x = (p_x + p_vx) & 0xFFFF`; `p_y = (p_y + p_vy) & 0xFFFF`.
     - Wrap: if `p_x < X_MIN or p_x >= 0xF800`: `p_x = X_MAX`; elif `p_x > X_MAX`: `p_x = X_MIN`.
       If `p_y < Y_MIN or p_y >= 0xE800`: `p_y = Y_MAX`; elif `p_y > Y_MAX`: `p_y = Y_MIN`.

3. **Hero Active Tools (`cfg.tools`)**:
   - `fire_held = ((pad & BTN_Y) != 0) or (cfg.move != 0 and (pad & BTN_B) != 0)`
   - `fire_edge = ((pressed & BTN_Y) != 0) or (cfg.move != 0 and (pressed & BTN_B) != 0)`
   - **Lasers** (`cfg.tools & 3`): if `fire_held` and `shot_cd == 0`:
     - If `cfg.tools & 1` (`TOOL_LASER_UP`): spawn `pbul(p_x + 0x0400, p_y - 0x0400, 0, -0x0480)`.
     - If `cfg.tools & 2` (`TOOL_LASER_FWD`):
       - If `cfg.move == 0 (MOVE_FLAP)`: spawn `pbul(p_x + 0x0C00, p_y + 0x0400, +0x0480, 0)`.
       - Else: find lowest active enemy `i` minimizing `|ex - px| + |ey - py|` (strict `<`); if found, `(vx, vy) = octant_vel(ex-px, ey-py, 0x0440, 0x0300, -0x0440)` else `(0, -0x0440)`; spawn `pbul(p_x + 0x0400, p_y + 0x0400, vx, vy)`.
     - `shot_cd = SHOT_CD[cfg.twist]`.
   - **Shield** (`cfg.tools & 16`): if `fire_edge` and `shield_cd == 0`: `shield_timer = 24`; `shield_cd = 64`.
   - **Neon Trail** (`cfg.tools & 8`):
     - If `cfg.move == 0 (MOVE_FLAP)`: shift every active trail node left by `PIPE_SPD[cfg.twist]` (`x = max(X_MIN, x - PIPE_SPD[cfg.twist])`).
     - If `trail_cd > 0`: `trail_cd -= 1`.
     - If `trail_cd == 0`:
       - `d_man = abs((p_x >> 8) - (trail[0].x >> 8)) + abs((p_y >> 8) - (trail[0].y >> 8))`
       - If `d_man >= 5` or `cfg.move == 0`:
         - For `k = 7` down to `1`: `trail[k] = trail[k-1]`
         - `trail[0] = (p_x, p_y)`; `trail_cd = 4`.

4. **Update World Obstacles (`cfg.world_mask`)**:
   - **Pipes (`bit 0`)**: for `p = 0..1`:
     - `pipe.x = (pipe.x - PIPE_SPD[cfg.twist]) & 0xFFFF`
     - If `pipe.x < 0x0400 or pipe.x >= 0xF000`: `pipe.x = 238 << 8`; `pipe.gap_y = 64 + (next_rng() & 0x3F)`; `pipe.scored = 0`.
     - If `pipe.scored == 0` and `(pipe.x >> 8) + 16 < (p_x >> 8)`:
       `pipe.scored = 1`; `score += 1`; `last_rule_op = 91 (SCORE_GATE)`; `rule_flash = 20`.
   - **Traffic (`bit 2`)**: for `c = 0..5`:
     - `car.x = (car.x + car.vx) & 0xFFFF`
     - If `car.vx > 0` and `car.x > 240 << 8`: `car.x = 8 << 8`
     - Else if `car.vx < 0` and (`car.x < 8 << 8` or `car.x >= 0xF000`): `car.x = 240 << 8`.

5. **Update Bouncing Energy Balls (`cfg.tools & 4`)**:
   - For `bi = 0..1`: if `ball.active == 0`: continue.
     - `ball.x = (ball.x + ball.vx) & 0xFFFF`; `ball.y = (ball.y + ball.vy) & 0xFFFF`.
     - Left/Right walls: if `ball.x < X_MIN or ball.x >= 0xF800`: `ball.x = X_MIN`; `ball.vx = abs(ball.vx)`.
       Elif `ball.x > X_MAX`: `ball.x = X_MAX`; `ball.vx = -abs(ball.vx)`.
     - Top wall: if `ball.y < Y_MIN or ball.y >= 0xE800`: `ball.y = Y_MIN`; `ball.vy = abs(ball.vy)`.
     - Bottom wall: if `ball.y > Y_MAX`:
       - `ball.y = Y_MAX`; `ball.vy = -abs(ball.vy)`.
     - Hero deflection: `(bx, by) = (ball.x>>8, ball.y>>8)`, `(px, py) = (p_x>>8, p_y>>8)`:
       - If `abs(bx - px) < 16` and `abs(by - py) < 14` and `ball.vy > 0`:
         - `bs = BALL_SPD[cfg.twist]`
         - `ball.vy = -bs`
         - `ball.vx = max(-0x0280, min(0x0280, (bx - px) << 4))`
         - If `ball.vx == 0`: `ball.vx = bs if (frame & 1) == 0 else -bs`
         - `ball.y = max(Y_MIN, p_y - (12<<8))`
         - If `(cfg.world_mask & 2) == 0` and `cfg.enemy == 0`: `score += 1`; `last_rule_op = 92`; `rule_flash = 20`.

6. **Enemy & Pickup Spawners**:
   - **Enemy spawner (`cfg.enemy != 0`)**:
     - `spawn_timer -= 1`. When `spawn_timer == 0`:
       - `spawn_timer = RATE_INT[cfg.rate][cfg.twist]`.
       - Count active `ents`. If `< 5`, allocate lowest free slot `i in 0..5`:
         - `r = next_rng()`.
         - `ENEMY_ALIENS (1)`:
           - If `cfg.move == 0 (MOVE_FLAP)`: `x = 232<<8`, `y = rand_y_128(r)<<8`, `vx = -PIPE_SPD[cfg.twist]`, `vy = 0`.
           - Else: `x = rand_x_192(r)<<8`, `y = 26<<8`, `vx = 0`, `vy = 0x0120` (`0x0180` turbo/chaos).
         - `ENEMY_METEORS (2)`:
           - `side = (r >> 8) & 3`: `0:(rand_x_192(r)<<8, 26<<8)`, `1:(rand_x_192(r)<<8, 190<<8)`, `2:(10<<8, rand_y_128(r)<<8)`, `3:(230<<8, rand_y_128(r)<<8)`.
           - `ms = 0x01A0 if cfg.twist >= 2 else 0x0130`.
           - `vx = +ms if (r & 0x0400) == 0 else -ms`; `vy = +ms if (r & 0x0800) == 0 else -ms`.
         - `ENEMY_DRONES (3)`:
           - `x = (232<<8) if cfg.move == 0 else (rand_x_192(r)<<8)`, `y = (rand_y_128(r)<<8) if cfg.move == 0 else (26<<8)`, `vx = 0, vy = 0`.
         - `e.active = 1, e.age = 0, e.fire_cd = 36 + ((r >> 8) & 0x1F)`.
   - **Drift Pickup spawner (`cfg.pickup == 1`)**:
     - `pickup_timer -= 1`. When `pickup_timer == 0`:
       - `pickup_timer = 76`. Find lowest free `pk in 0..1`. If found:
         - `r = next_rng()`.
         - If `cfg.move == 0 (MOVE_FLAP)`: `x = 232<<8, y = rand_y_128(r)<<8, vx = -PIPE_SPD[cfg.twist], vy = 0, active = 1`.
         - Else: `x = rand_x_192(r)<<8, y = 26<<8, vx = 0, vy = 0x0100, active = 1`.

7. **Update Bullets, Pickups & Enemies**:
   - **`pbul[0..5]`** & **`ebul[0..7]`**: add `(vx, vy)`, deactivate if pixel `x < 6 or x > 242 or y < 20 or y > 204`.
   - **`pickups[0..1]`** (if `cfg.pickup == 1`): add `(vx, vy)`, deactivate if offscreen `[6..242] × [20..204]`.
   - **`ents[0..5]`**:
     - `e.age = (e.age + 1) & 0xFFFF`.
     - `ENEMY_ALIENS (1)`:
       - `wave = SIN_LUT[(e.age << 2) & 0xFF]`.
       - If `cfg.move == 0`: `e.x = (e.x + e.vx) & 0xFFFF`; `e.y = max(Y_MIN, min(Y_MAX, (e.y + (wave << 1)) & 0xFFFF))`.
       - Else: `e.x = max(X_MIN, min(X_MAX, (e.x + (wave << 1)) & 0xFFFF))`; `e.y = (e.y + e.vy) & 0xFFFF`.
     - `ENEMY_METEORS (2)`:
       - `e.x = (e.x + e.vx) & 0xFFFF`; `e.y = (e.y + e.vy) & 0xFFFF`.
       - Bounce off `X_MIN, X_MAX, Y_MIN, Y_MAX`.
     - `ENEMY_DRONES (3)`:
       - `ds = 0x0130 if cfg.twist >= 2 else 0x00F0`, `dd = 0x00D8 if cfg.twist >= 2 else 0x00A8`.
       - `(vx, vy) = octant_vel((p_x>>8)-(e.x>>8), (p_y>>8)-(e.y>>8), ds, dd, ds)`; `e.x = (e.x + vx) & 0xFFFF`; `e.y = (e.y + vy) & 0xFFFF`.
     - Offscreen despawn (for `ALIENS` / `DRONES`): if `ex < 6 or ex > 240 or ey < 18 or ey > 200`: `e.active = 0`; continue.
     - **Enemy Firing**: `eff_efire = cfg.efire if cfg.efire != 0 else (1 if cfg.twist == 3 else 0)`.
       - If `eff_efire != 0`: decrement `e.fire_cd`; when `0`: `e.fire_cd = EFIRE_CD[cfg.twist]`; spawn `ebul` at `(e.x+0x0400, e.y+0x0400)`:
         - `eff_efire == 1 (DOWN)`: `(-0x0220, 0)` if `cfg.move == 0` else `(0, +0x0220)`.
         - `eff_efire == 2 (AIM)`: `octant_vel((p_x>>8)-(e.x>>8), (p_y>>8)-(e.y>>8), 0x0220, 0x0180, 0x0220)`.

8. **Collisions (Exact Sequential Order)**:
   - **8a. `pbul[0..5]` vs `bricks[0..9]`, `ents[0..5]`, `cars[0..5]`** (first hit consumes bullet!):
     - vs `bricks[b]` (`|bx - BRICK_X[b%5]| < 12` and `|by - BRICK_Y[b//5]| < 12`): deactivate brick & bullet, `score += 1`, `last_rule_op = 92 (SCORE_BRICK)`, `rule_flash = 20`.
     - vs `ents[i]` (`ex-6 <= bx <= ex+14` and `ey-6 <= by <= ey+14`): deactivate enemy & bullet, `score += 1`, `last_rule_op = 90 (SCORE_KILL)`, `rule_flash = 20`.
     - vs `cars[c]` (`cx-6 <= bx <= cx+14` and `cy-6 <= by <= cy+14`, where `cy = LANE_Y[c>>1]`): reset car to entry edge (`8<<8` if `vx>0` else `240<<8`), deactivate bullet, `score += 1`, `last_rule_op = 90`, `rule_flash = 20`.
   - **8b. `balls[0..1]` vs `bricks[0..9]`, `ents[0..5]`, `cars[0..5]`**:
     - vs `bricks[b]` (`|bx - brx| < 14` and `|by - bry| < 14`): deactivate brick, `ball.vy = -ball.vy`, `score += 1`, `last_rule_op = 92`, `rule_flash = 20`, break brick loop.
     - vs `ents[i]` (`|bx - ex| < 14` and `|by - ey| < 14`): deactivate enemy, `ball.vy = -ball.vy`, `score += 1`, `last_rule_op = 90`, `rule_flash = 20`, break ent loop.
     - vs `cars[c]` (`|bx - cx| < 14` and `|by - cy| < 14`): reset car to entry edge, `ball.vy = -ball.vy`, `score += 1`, `last_rule_op = 90`, `rule_flash = 20`, break car loop.
   - **8c. `trail[1..trail_len-1]` vs `ents[0..5]` & `bricks[0..9]`** (if `cfg.tools & 8`):
     - vs `ents[i]` (`|tx - ex| < 12` and `|ty - ey| < 12`): deactivate enemy, `score += 1`, `last_rule_op = 90`, `rule_flash = 20`.
     - vs `bricks[b]` (`|tx - brx| < 12` and `|ty - bry| < 12`): deactivate brick, `score += 1`, `last_rule_op = 92`, `rule_flash = 20`.
   - **8d. Brick Wave Clear Respawn**:
     - If `(cfg.world_mask & 2) != 0` and all `bricks[0..9] == 0`: `bricks[0..9] = 1`; `score += 3`; `last_rule_op = 92`; `rule_flash = 20`.
   - **8e. Hero vs `pickups[0..1]`**:
     - If `|px - pkx| < 14` and `|py - pky| < 14`: `score += 1`; `last_rule_op = 93 (SCORE_PICKUP)`; `rule_flash = 20`; if `(cfg.tools & 8)` and `trail_len < 8`: `trail_len += 1`.
     - If `cfg.pickup == 2 (ARENA)`: respawn pickup immediately at `(rand_x_192(next_rng())<<8, rand_y_128(next_rng())<<8)`; else `pk.active = 0`.
   - **8f. Hero vs Hazards (`pipes`, `cars`, `ents`, `ebul`)** (helper `hurt_hero()`):
     - `hurt_hero()`: if `shield_timer == 0` and `invuln == 0`: `hp = max(0, hp - 1)`; `invuln = 45`.
     - vs `pipes[0..1]`: `half_g = PIPE_GAP[cfg.twist] >> 1`; if `abs(px - (pipe.x>>8)) < 13` and (`py < pipe.gap_y - half_g + 4` or `py + 14 > pipe.gap_y + half_g - 4`): `hurt_hero()`.
     - vs `cars[0..5]`: if `abs(px - (car.x>>8)) < 13` and `abs(py - LANE_Y[c>>1]) < 12`: if `shield_timer > 0`: reset car & `score += 1`; else `hurt_hero()`.
     - vs `ents[0..5]`: if `abs(px - ex) < 13` and `abs(py - ey) < 13`: if `shield_timer > 0`: `e.active = 0; score += 1; last_rule_op = 90; rule_flash = 20`; else if `invuln == 0`: `hurt_hero(); e.active = 0`.
     - vs `ebul[0..7]`: if `px-5 <= bx <= px+13` and `py-5 <= by <= py+13`: `ebul.active = 0`; `hurt_hero()`.

9. **Win / Lose Check**:
   - If `hp == 0`: `status = 2 (LOSE)`.
   - Else if `score >= cfg.goal`: `status = 1 (WIN)`.

---

## 5. Engine A: Pure-Integer 1.58-Bit MinGRU LLM

Identical arithmetic core to `ARCD` v1:
- **Hyperparameters**: `L = 3`, `D = 96`, `D_ff = 96`, `V = 127`, `M_out = 104`, `top_k = 8`, `min_len = 28`, `max_len = 56`.
- **Uniform 1.58-Bit Ternary `scaled_dot`**:
  - Binary block (`M × K`, `K % 4 == 0`, size `M * (K // 4) + M + 2`):
    `W_packed` (4 trits/byte LSB-first: `00->0, 01->+1, 10->-1, 11->0`), `bias_i8[M]`, `mult_q15` (`uint16` LE).
  - `acc = sum(w[m,k] * vec[k]); val = (acc * mult_q15) >> 15; out = clamp_i8(val + bias_i8[m])`.
- **3-Token Prompt Prefill + Autoregressive Generation (`generate(game_a, game_b, game_c, twist, seed_u16) -> prog`)**:
  1. Zero `h[3][96]`. `prompt_idx = ((game_a * 6 + game_b) * 7 + game_c) * 4 + twist` (`0..1007`).
  2. `rng = (seed_u16 ^ (((prompt_idx + 1) * 0x9E37) & 0xFFFF)) & 0xFFFF`; if `rng == 0`: `rng = 0xACE1`.
  3. **Prefill 0**: `step_layers(104 + game_a, h)` (runs `EMB` + 3 MinGRU layers; skips `LM_HEAD`).
  4. **Prefill 1**: `step_layers(110 + game_b, h)` (runs `EMB` + 3 MinGRU layers; skips `LM_HEAD`).
  5. **Prefill 2**: `step_layers(116 + game_c, h)` (runs `EMB` + 3 MinGRU layers; skips `LM_HEAD`).
  6. Set `tok = 123 + twist`.
  7. For `step = 0..55`:
     - If `step == 55`: append `102 (HALT)` and break (no forward step, no LFSR advance).
     - `logits = step_token(tok, h)` (`int8[104]`).
     - Masking: `logits[103] = -128` (`NOP` never sampled); if `step < 28`: `logits[102] = -128` (`HALT` suppressed before `min_len = 28`).
     - Top-8 selection (`v = 0..103` ascending, strict `>`, lower token ID wins ties).
     - `w[i] = EXP_LUT[min(255, top_val[0] - top_val[i])]`, `sum_w = sum(w)`.
     - Advance 16-bit Galois LFSR (`0xB400`) once; `thresh = ((rng & 0xFF) * sum_w) >> 8`; pick first `i` where cumulative `sum(w[0..i]) > thresh`.
     - Append `next_tok`; if `next_tok == 102 (HALT)`: break; else `tok = next_tok`.

---

## 6. Shared Lookup Tables (Exact Formulas)

1. `SIGMOID_LUT[256]` (`uint8`): `round(255.0 / (1.0 + math.exp(-(u - 128) / 32.0)))`
2. `TANH_LUT[256]` (`int8`): `round(127.0 * math.tanh((u - 128) / 32.0))`
3. `EXP_LUT[256]` (`uint8`, `0..31`): Stored verbatim in `mixer_llm.bin` (default `T = 0.70`: `round(31.0 * math.exp(-d / (16.0 * T)))`, `EXP_LUT[0] = 31`).
4. `SIN_LUT[256]` (`int8`): `round(127.0 * math.sin(2.0 * math.pi * i / 256.0))`

---

## 7. `mixer_llm.bin` Binary Layout (`54,920 B = 0xD688`, Single GSU-2 Bank `$41`)

### 7.1 Header (`64 B`, `0x0000..0x003F`)

| Offset | Size | Type | Field | Value (`v1`) |
|---:|---:|---|---|---|
| `0x00` | 4 | `char[4]` | `magic` | `"GMIX"` |
| `0x04` | 1 | `uint8` | `version` | `1` |
| `0x05` | 1 | `uint8` | `n_layers` | `3` |
| `0x06` | 1 | `uint8` | `d_model` | `96` |
| `0x07` | 1 | `uint8` | `d_ff` | `96` |
| `0x08` | 1 | `uint8` | `vocab_size` | `127` |
| `0x09` | 1 | `uint8` | `m_out` | `104` |
| `0x0A` | 1 | `uint8` | `n_games` | `6` |
| `0x0B` | 1 | `uint8` | `n_twists` | `4` |
| `0x0C` | 1 | `uint8` | `top_k` | `8` |
| `0x0D` | 1 | `uint8` | `min_len` | `28` |
| `0x0E` | 1 | `uint8` | `max_len` | `56` |
| `0x0F` | 1 | `uint8` | `n_art_parts` | `36` |
| `0x10` | 2 | `uint16` | `off_ood` | `0x0040` (`64`) |
| `0x12` | 2 | `uint16` | `off_luts` | `0x0100` (`256`) |
| `0x14` | 2 | `uint16` | `off_pals` | `0x0500` (`1,280`) |
| `0x16` | 2 | `uint16` | `off_art_parts` | `0x0600` (`1,536`) |
| `0x18` | 2 | `uint16` | `off_emb` | `0x1000` (`4,096`) |
| `0x1A` | 2 | `uint16` | `off_layers` | `0x3FA0` (`16,288`) |
| `0x1C` | 2 | `uint16` | `off_lm_head` | `0xCC5E` (`52,318`) |
| `0x1E` | 2 | `uint16` | `total_bytes` | `0xD688` (`54,920`) |
| `0x20` | 2 | `uint16` | `crc16` | CRC-16/CCITT (poly `0x1021`, init `0x0000`, `crc16` zeroed) |
| `0x22` | 2 | `uint16` | `flags` | `0` |
| `0x24` | 28 | `uint8[28]` | `reserved` | All zeros |

### 7.2 Sections (`0x0040..0xD687`, Page-Aligned LUTs & Art Parts!)

| Offset | Size | Section |
|---:|---:|---|
| `0x0040` | `126 B` | `OOD_MASK[126]` (`1,008` bits LSB-first) |
| `0x00BE` | `2 B` | Zero padding |
| `0x00C0` | `64 B` | `OOD_SHOWCASE[16][4]` (`(game_a, game_b, game_c, twist)`, `0xFF`-terminated) |
| `0x0100` | `256 B` | `SIGMOID_LUT[256]` (`uint8`) |
| `0x0200` | `256 B` | `TANH_LUT[256]` (`int8`) |
| `0x0300` | `256 B` | `EXP_LUT[256]` (`uint8`) |
| `0x0400` | `256 B` | `SIN_LUT[256]` (`int8`) |
| `0x0500` | `96 B` | `BG_RAMP[6][8]` (`uint16` LE SNES `BGR555`) |
| `0x0560` | `48 B` | `OBJ_RAMP[6][4]` (`uint16` LE SNES `BGR555`) |
| `0x0590` | `112 B` | Zero padding |
| `0x0600` | `2,304 B` | `ART_PARTS[36][64]` (36 modular `16×16` 2bpp stamps, LSB-first) |
| `0x0F00` | `256 B` | Zero padding |
| `0x1000` | `12,192 B` | `EMB[127][96]` (`int8`) |
| `0x3FA0` | `36,030 B` | `LAYERS[0..2]` (`12,010 B` each: `W_z, W_h, W_o, W_up, W_dn`) |
| `0xCC5E` | `2,602 B` | `LM_HEAD` (`104 × 96` ternary block) |
| **`0xD688`** | **`54,920 B`** | **End of file** |
