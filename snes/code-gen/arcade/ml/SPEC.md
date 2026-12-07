# `ARCD` v1 Binary Contract & Bit-Exact SuperFX + 65C816 Spec

Locked contract between `@arcade-ml` (`snes-ai-arcade/ml/`) and `@arcade-rom` (`snes-ai-arcade/rom/`) for the **1993 SNES + SuperFX (GSU-2) AI Playable Micro-Game Maker** (`snes-ai-arcade`).

The **ENTIRE** binary (`arcade_llm.bin` = `48,080 B < 65,536 B`) fits inside a **single 64 KB GSU-2 linear ROM bank (`ROMB = $41`)** (mirrored for 65C816 direct LoROM reads at `$02:8000..$02:FFFF` and `$03:8000..$03:FFFF`) — zero bank crossings during LLM code generation!

Both the 21.47 MHz SuperFX GSU-2 Engine A (`gsu_arcade.asm`), the 3.58 MHz 65C816 60 FPS Engine B (`main.asm`), and the pure-integer Python reference (`snes-ai-arcade/ml/ref_arcade.py`) MUST implement every equation, rounding rule, slot order, collision box, and LFSR step below **bit-for-bit**.

---

## 1. Integer Conventions

- `to_u16(x)`: `x & 0xFFFF` (unsigned 16-bit).
- `to_i16(x)`: `x &= 0xFFFF; return x - 65536 if x >= 32768 else x` (signed 16-bit two's-complement).
- `clamp_i8(x)`: `max(-127, min(127, x))` (symmetric signed `int8`, never `-128` for activations/states).
- All right shifts `>>` on signed integers are **arithmetic right shifts** (floor division by `2^k`, matching Python `>>` and GSU-2 `ASR` / `FMULT; ROL`).
- All multi-byte fields in `arcade_llm.bin` are **little-endian**.
- **Engine B Coordinates**: Positions `(x, y)` are **unsigned `uint16` Q8.8** (`pixel = pos >> 8`, i.e., high byte `0..255`). Velocities `(vx, vy)` are **signed `int16` Q8.8** (`pos = (pos + vel) & 0xFFFF`). All active bounds keep positions strictly inside `[0x0600, 0xF200]` and `|vel| <= 0x0640`, so 16-bit addition NEVER crosses `0x0000` or `0xFFFF`.

---

## 2. Mode 1 Playfield & Palettes

- **SNES Mode 1 Display**: `256 × 224`
  - Top HUD bar (BG2): `y = 0..23` (3 tile rows: Genre, Seed, Score, HP, Goal/Timer)
  - Bottom rule-flash bar (BG2): `y = 208..223` (2 tile rows: live triggered opcode flash + controls)
  - Active Arena (BG1 + OAM): `X in [8, 248)` (`240 px` wide), `Y in [24, 208)` (`184 px` tall)
  - `16 × 16` top-left bounds:
    - `X_MIN = 8 << 8` (`0x0800`), `X_MAX = 232 << 8` (`0xE800`)
    - `Y_MIN = 24 << 8` (`0x1800`), `Y_MAX = 192 << 8` (`0xC000`, also the `CTRL_JUMP` runner floor)
  - Arena center (for `CTRL_ORBIT`): `(CX_PX, CY_PX) = (120, 108)` (top-left of `16×16` sprite)
- **Theme Palettes (`PALETTES[6][32]`, `uint16` LE SNES `BGR555`, `384 B`)**:
  - 6 themes (`0:PAL_NEON`, `1:PAL_FIRE`, `2:PAL_MINT`, `3:PAL_GOLD`, `4:PAL_CYBER`, `5:PAL_ROYAL`):
    - Indices `0..15`: BG1 arena 4bpp palette (`0` = backdrop color, `1..15` = arena background shades)
    - Indices `16..31`: OBJ sprite primary 4bpp palette (`16` = transparent, `17..20` = player ramp, `21..24` = EntA ramp, `25..28` = EntB/gem ramp, `29..31` = bullet/explosion bright highlights)

---

## 3. Micro-Game Rule Bytecode ISA (`M_out = 80`, `V = 86`)

Every generated game is a `24..40` byte sequence (`min_len = 24`, `max_len = 40`) ending in `HALT` (`78`).

### 3.1 Complete 80-Opcode Table (`0..79`)

| Opcode | Mnemonic | Category & Compiled Effect |
|---:|---|---|
| `0..5` | `BG_STARS, BG_GRID, BG_SUNSET, BG_MATRIX, BG_CAVE, BG_OCEAN` | `cfg.bg = op - 0` |
| `6..11` | `PAL_NEON, PAL_FIRE, PAL_MINT, PAL_GOLD, PAL_CYBER, PAL_ROYAL` | `cfg.pal = op - 6` |
| `12..15` | `GRAV_NONE, GRAV_LOW, GRAV_MED, GRAV_HIGH` | `cfg.grav = op - 12` |
| `16..17` | `BOUNDS_CLAMP, BOUNDS_WRAP` | `cfg.bounds = op - 16` |
| `18..21` | `CTRL_FREE4, CTRL_HORIZ, CTRL_JUMP, CTRL_ORBIT` | `cfg.ctrl = op - 18` |
| `22..24` | `SPD_SLOW, SPD_MED, SPD_FAST` | `cfg.spd = op - 22` |
| `25..30` | `ACT_SHOOT_UP, ACT_SHOOT_RIGHT, ACT_SHOOT_AIM, ACT_DASH, ACT_SHIELD, ACT_NONE` | `cfg.act = op - 25` |
| `31..34` | `PLAYER_SHIP, PLAYER_BOT, PLAYER_PADDLE, PLAYER_RUNNER` | `cfg.player_spr = op - 31` |
| `35..36` | `ENT_A, ENT_B` | `cur_cls = op - 35; cfg.ent[cur_cls].enabled = 1` |
| `37..43` | `SPR_ALIEN, SPR_METEOR, SPR_ORB, SPR_DRONE, SPR_GEM, SPR_BLOCK, SPR_SPIKE` | `cfg.ent[cur_cls].spr = op - 37` |
| `44..48` | `SPAWN_TOP, SPAWN_RIGHT, SPAWN_EDGE, SPAWN_GRID, SPAWN_RAIN` | `cfg.ent[cur_cls].spawn = op - 44` |
| `49..51` | `RATE_SLOW, RATE_MED, RATE_FAST` | `cfg.ent[cur_cls].rate = op - 49` |
| `52..58` | `AI_FALL, AI_SINE, AI_CHASE, AI_BOUNCE, AI_SWOOP, AI_SCROLL_L, AI_STATIC` | `cfg.ent[cur_cls].ai = op - 52` |
| `59..63` | `FIRE_NONE, FIRE_DOWN, FIRE_AIM, FIRE_RING, FIRE_SPREAD` | `cfg.ent[cur_cls].fire = op - 59` |
| `64` | `ON_SHOT_KILL` | `cfg.ent[cur_cls].on_shot = 1` |
| `65` | `ON_SHOT_BOUNCE` | `cfg.ent[cur_cls].on_shot = 2` |
| `66` | `ON_TOUCH_SCORE` | `cfg.ent[cur_cls].on_touch = 1` |
| `67` | `ON_TOUCH_HURT` | `cfg.ent[cur_cls].on_touch = 2` |
| `68` | `ON_TOUCH_BOUNCE` | `cfg.ent[cur_cls].on_touch = 3` |
| `69` | `ON_MISS_HURT` | `cfg.ent[cur_cls].on_miss = 1` |
| `70..73` | `GOAL_SCORE_10, GOAL_SCORE_20, GOAL_SURVIVE_15S, GOAL_CLEAR_ALL` | `cfg.goal = op - 70` |
| `74..76` | `HP_1, HP_3, HP_5` | `cfg.hp_max = {1, 3, 5}[op - 74]` |
| `77` | `ON_MISS_SCORE` | `cfg.ent[cur_cls].on_miss = 2` |
| `78` | `HALT` | Stop bytecode compilation |
| `79` | `NOP` | No-op (masked out in LLM sampling) |

### 3.2 Genre Prompt Start Tokens (LLM Input Only, `80..85`)

| Token | Name | Genre Archetype |
|---:|---|---|
| `80` | `<SHMUP>` | Space / vertical / side shooter with waves, enemy fire & `ON_SHOT_KILL` |
| `81` | `<DODGER>` | High-speed bullet/meteor evasion with `ON_MISS_SCORE`, dash/shield & bonus gems |
| `82` | `<CATCHER>` | Horizontal catch-the-gems (`ON_TOUCH_SCORE`, `ON_MISS_HURT`) while dodging hazards |
| `83` | `<ARENA>` | Twin-style 4-way/orbit arena survival with `SPAWN_EDGE` chasers & auto-aim/shield |
| `84` | `<BREAKER>` | Paddle + bouncing energy orb (`ON_TOUCH_BOUNCE`) shattering `SPAWN_GRID` bricks |
| `85` | `<RUNNER>` | Side-scrolling jump runner (`CTRL_JUMP`, gravity) leaping `AI_SCROLL_L` spikes & grabbing gems |

### 3.3 Bytecode Compiler (`compile_game(prog) -> GameConfig`)

Initialize defaults before scanning `prog[0..prog_len-1]` (stopping at `HALT = 78`):
- `bg=0 (STARS)`, `pal=0 (NEON)`, `grav=0 (NONE)`, `bounds=0 (CLAMP)`
- `ctrl=0 (FREE4)`, `spd=1 (MED)`, `act=0 (SHOOT_UP)`, `player_spr=0 (SHIP)`
- `goal=0 (SCORE_10)`, `hp_max=3`, `cur_cls=0`
- `ent[0]`: `enabled=0, spr=0 (ALIEN), spawn=0 (TOP), rate=1 (MED), ai=0 (FALL), fire=0 (NONE), on_shot=0, on_touch=2 (HURT), on_miss=0`
- `ent[1]`: `enabled=0, spr=4 (GEM), spawn=0 (TOP), rate=0 (SLOW), ai=0 (FALL), fire=0 (NONE), on_shot=0, on_touch=1 (SCORE), on_miss=0`
- Scan each token `op` in `prog`:
  - If `op == 78` (`HALT`): break.
  - If `op == 35` (`ENT_A`): `cur_cls = 0; ent[0].enabled = 1; ent[0].on_shot = 0; ent[0].on_touch = 0; ent[0].on_miss = 0`.
  - If `op == 36` (`ENT_B`): `cur_cls = 1; ent[1].enabled = 1; ent[1].on_shot = 0; ent[1].on_touch = 0; ent[1].on_miss = 0`.
  - Apply the single field assignment from Section 3.1.
- Post-scan safety guard: if `ent[0].enabled == 0`: `ent[0].enabled = 1`.
- Note: clearing `on_shot/on_touch/on_miss` to `0` on `ENT_A`/`ENT_B` ensures rules come strictly from the explicit `ON_*` opcodes in that entity's clause!

---

## 4. Engine B: Exact 60 FPS Deterministic Micro-Game Runtime

### 4.1 Capacities, Constants & Tables

- `MAX_ENT = 16` (`0..15`), `MAX_PBUL = 8` (`0..7`), `MAX_EBUL = 12` (`0..11`).
- Joypad bitmask (`pad`, `uint16`, SNES `$4218`):
  - `BTN_R=0x0010, BTN_L=0x0020, BTN_X=0x0040, BTN_A=0x0080`
  - `BTN_RIGHT=0x0100, BTN_LEFT=0x0200, BTN_DOWN=0x0400, BTN_UP=0x0800`
  - `BTN_START=0x1000, BTN_SELECT=0x2000, BTN_Y=0x4000, BTN_B=0x8000`
- Physics tables (Q8.8):
  - `PLAYER_SPD = [0x0180, 0x0240, 0x0320]` (`SLOW, MED, FAST`)
  - `GRAV_ACC   = [0x0000, 0x0028, 0x0048, 0x0070]` (`NONE, LOW, MED, HIGH`)
  - `JUMP_VEL   = [-0x0520, -0x0420, -0x0520, -0x0640]` (indexed by `cfg.grav`; if `cfg.grav == 0` in `CTRL_JUMP`, use effective gravity `0x0048` and jump `-0x0520`)
  - `RATE_INT   = [68, 44, 28]` (`SLOW, MED, FAST`)

### 4.2 Deterministic Helpers (Zero Division, Zero Multiply!)

1. **16-bit Galois LFSR (`next_rng`)**:
   ```python
   lsb = game_rng & 1
   game_rng >>= 1
   if lsb:
       game_rng ^= 0xB400
   return game_rng
   ```
2. **Uniform Spawn Coords (`rand_x_208`, `rand_y_160`)**:
   ```python
   def rand_x_208(r):
       v = r & 0xFF
       if v >= 208:
           v -= 208
       return 16 + v   # 16..223

   def rand_y_160(r):
       v = r & 0xFF
       if v >= 160:
           v -= 160
       return 32 + v   # 32..191
   ```
3. **8-Way Octant Velocity (`octant_vel(dx, dy, card_spd, diag_spd, def_vy)`)**:
   ```python
   adx = -dx if dx < 0 else dx
   ady = -dy if dy < 0 else dy
   if adx == 0 and ady == 0:
       return (0, def_vy)
   if adx > (ady << 1):
       return (card_spd if dx >= 0 else -card_spd, 0)
   if ady > (adx << 1):
       return (0, card_spd if dy >= 0 else -card_spd)
   return (diag_spd if dx >= 0 else -diag_spd, diag_spd if dy >= 0 else -diag_spd)
   ```
4. **Orbit Position (`orbit_pos(p_ang)`)**:
   ```python
   sx = SIN_LUT[p_ang & 0xFF]              # int8 [-127..127]
   cy = SIN_LUT[(p_ang + 64) & 0xFF]       # int8 [-127..127]
   ox = (sx + (sx << 1)) >> 3              # [-48..+47]
   oy = (cy + (cy << 1)) >> 3              # [-48..+47]
   p_x = (120 + ox) << 8
   p_y = (108 - oy) << 8
   ```

### 4.3 Game Reset (`reset_game(cfg, genre_id, seed_u16)`)

- `game_rng = ((seed_u16 ^ (((genre_id + 1) * 0x5A3D) & 0xFFFF)) ^ 0xA55A) & 0xFFFF`
- If `game_rng == 0`: `game_rng = 0xBEEF`
- `frame = 0`, `score = 0`, `hp = cfg.hp_max`, `status = 0` (`0=PLAYING, 1=WIN, 2=LOSE`)
- `invuln = 0`, `act_cd = 0`, `dash_timer = 0`, `shield_timer = 0`, `prev_pad = 0`, `last_rule_op = 0xFF`, `rule_flash = 0`
- `p_vx = 0`, `p_vy = 0`, `p_ang = 0`, `on_ground = 0`
- Initial player position by `cfg.ctrl`:
  - `CTRL_FREE4 (0)`: `p_x = 120 << 8`, `p_y = 148 << 8`
  - `CTRL_HORIZ (1)`: `p_x = 120 << 8`, `p_y = 188 << 8`
  - `CTRL_JUMP (2)`:  `p_x = 40 << 8`,  `p_y = 192 << 8`, `on_ground = 1`
  - `CTRL_ORBIT (3)`: `p_ang = 0`, `(p_x, p_y) = orbit_pos(0)` (`120 << 8`, `61 << 8`)
- Clear all `ent[0..15]`, `pbul[0..7]`, `ebul[0..11]` (`active = 0`).
- Initialize spawners for `c = 0, 1`:
  - If `cfg.ent[c].enabled == 0`: `spawn_timer[c] = 0xFFFF`
  - Else if `cfg.ent[c].spawn == SPAWN_GRID (3)`:
    - Spawn 6 cols × 2 rows (`row = 0..1`, `col = 0..5` in row-major order) into lowest free slots:
      `x = (28 + col * 36) << 8`, `y = (38 + row * 24) << 8`, `vx = 0`, `vy = 0`, `age = 0`, `fire_cd = 40 + ((row * 6 + col) << 2)`, `cls = c`, `active = 1`.
    - `spawn_timer[c] = 0xFFFF` (no periodic respawn for grid).
  - Else: `spawn_timer[c] = 15 if c == 0 else 35`.

### 4.4 Exact Per-Frame Update Order (`step_frame(pad)`)

If `status != 0`: `prev_pad = pad`; return immediately.

1. **Frame & Timers**:
   - `frame += 1`
   - `pressed = pad & (~prev_pad & 0xFFFF)`; `prev_pad = pad`
   - Decrement each of `invuln`, `act_cd`, `dash_timer`, `shield_timer`, `rule_flash` by 1 if `> 0`.

2. **Player Movement & Bounds**:
   - `spd = PLAYER_SPD[cfg.spd]`; if `dash_timer > 0`: `spd <<= 1`.
   - `CTRL_FREE4`:
     - `dx = (spd if pad & BTN_RIGHT else 0) - (spd if pad & BTN_LEFT else 0)`
     - `dy = (spd if pad & BTN_DOWN else 0) - (spd if pad & BTN_UP else 0)`
     - `p_x = (p_x + dx) & 0xFFFF`
     - If `cfg.grav == GRAV_NONE`: `p_y = (p_y + dy) & 0xFFFF`
     - Else: `p_vy = max(-0x0400, min(0x0400, p_vy + GRAV_ACC[cfg.grav] + (dy >> 2)))`; `p_y = (p_y + p_vy) & 0xFFFF`.
   - `CTRL_HORIZ`:
     - `dx = (spd if pad & BTN_RIGHT else 0) - (spd if pad & BTN_LEFT else 0)`
     - `p_x = (p_x + dx) & 0xFFFF`; `p_y = 188 << 8`.
   - `CTRL_JUMP`:
     - `dx = ((spd >> 1) if pad & BTN_RIGHT else 0) - ((spd >> 1) if pad & BTN_LEFT else 0)`
     - `p_x = max(16 << 8, min(224 << 8, (p_x + dx) & 0xFFFF))`
     - `g_acc = GRAV_ACC[cfg.grav] if cfg.grav > 0 else 0x0048`
     - `j_vel = JUMP_VEL[cfg.grav]`
     - If `(pressed & (BTN_UP | BTN_B | BTN_Y)) != 0` and `on_ground == 1`:
       `p_vy = j_vel`; `on_ground = 0`.
     - `p_vy = min(0x0500, p_vy + g_acc)`; `p_y = (p_y + p_vy) & 0xFFFF`.
     - If `p_y >= Y_MAX`: `p_y = Y_MAX; p_vy = 0; on_ground = 1`.
     - Else if `p_y < Y_MIN`: `p_y = Y_MIN; p_vy = 0`.
   - `CTRL_ORBIT`:
     - `ang_step = 2 + cfg.spd`; if `dash_timer > 0`: `ang_step <<= 1`.
     - If `pad & (BTN_RIGHT | BTN_DOWN)`: `p_ang = (p_ang + ang_step) & 0xFF`.
     - If `pad & (BTN_LEFT | BTN_UP)`: `p_ang = (p_ang - ang_step) & 0xFF`.
     - `(p_x, p_y) = orbit_pos(p_ang)`.
   - **Bounds** (applied to `CTRL_FREE4` and `CTRL_HORIZ` only):
     - If `cfg.bounds == BOUNDS_CLAMP`:
       - `p_x = max(X_MIN, min(X_MAX, p_x))`
       - `p_y = max(Y_MIN, min(Y_MAX, p_y))`
       - If `cfg.grav != GRAV_NONE` and (`p_y == Y_MIN` or `p_y == Y_MAX`): `p_vy = 0`.
     - Else (`BOUNDS_WRAP`):
       - If `p_x < X_MIN`: `p_x = X_MAX`
       - Else if `p_x > X_MAX`: `p_x = X_MIN`
       - If `p_y < Y_MIN`: `p_y = Y_MAX`
       - Else if `p_y > Y_MAX`: `p_y = Y_MIN`

3. **Player Action (`cfg.act`)**:
   - `act_held = (pad & (BTN_B | BTN_Y)) != 0`, `act_edge = (pressed & (BTN_B | BTN_Y)) != 0`.
   - If `act_cd == 0`:
     - `ACT_SHOOT_UP (0)` if `act_held`: spawn pbul `(p_x + 0x0400, p_y - 0x0400, 0, -0x0480)`, `act_cd = 10`.
     - `ACT_SHOOT_RIGHT (1)` if `act_held`: spawn pbul `(p_x + 0x0C00, p_y + 0x0400, +0x0480, 0)`, `act_cd = 10`.
     - `ACT_SHOOT_AIM (2)` if `act_held`:
       - Find lowest active entity `i` minimizing `|ex - px| + |ey - py|` (strict `<`).
       - If found: `(vx, vy) = octant_vel(ex - px, ey - py, 0x0400, 0x02D0, -0x0400)` else `(0, -0x0400)`.
       - Spawn pbul `(p_x + 0x0400, p_y + 0x0400, vx, vy)`, `act_cd = 11`.
     - `ACT_DASH (3)` if `act_edge`: `dash_timer = 10`, `act_cd = 32`.
     - `ACT_SHIELD (4)` if `act_edge`: `shield_timer = 24`, `act_cd = 75`.
     - `ACT_NONE (5)`: no-op.
   - *(Note: `spawn_pbul` allocates lowest free `b in 0..7`; if full, does nothing, `act_cd` still sets.)*

4. **Entity Spawners (`c = 0`, then `c = 1`)**:
   - Skip if `cfg.ent[c].enabled == 0` or `cfg.ent[c].spawn == SPAWN_GRID`.
   - Decrement `spawn_timer[c]`. When `spawn_timer[c] == 0`:
     - `spawn_timer[c] = RATE_INT[cfg.ent[c].rate]`.
     - Determine class cap `cap`:
       - If `cfg.ent[c].ai == AI_BOUNCE` and `cfg.ent[c].on_touch == ON_TOUCH_BOUNCE`: `cap = 2 if cfg.ent[c].rate == RATE_FAST else 1`.
       - Else: `cap = 7`.
     - Count active entities with `e.cls == c`. If `count < cap`, find lowest free slot `i in 0..15`. If found:
       - `r = next_rng()`.
       - Special Breaker Ball spawn (`ai == AI_BOUNCE` and `on_touch == ON_TOUCH_BOUNCE`):
         - `x = (96 + (r & 0x3F)) << 8`, `y = 92 << 8`
         - `vx = +0x0180 if (r & 0x0100) == 0 else -0x0180`, `vy = +0x01C0`
       - Otherwise compute `(x, y)` from `cfg.ent[c].spawn`:
         - `SPAWN_TOP (0)` or `SPAWN_RAIN (4)`: `x = rand_x_208(r) << 8`, `y = 24 << 8`
         - `SPAWN_RIGHT (1)`: `x = 232 << 8`; if `cfg.ctrl == CTRL_JUMP and cfg.ent[c].ai == AI_SCROLL_L`: `y = (192 << 8) if (r & 3) != 0 else (156 << 8)` else `y = rand_y_160(r) << 8`
         - `SPAWN_EDGE (2)`: `side = (r >> 8) & 3`:
           - `0`: `(rand_x_208(r) << 8, 24 << 8)`
           - `1`: `(rand_x_208(r) << 8, 192 << 8)`
           - `2`: `(8 << 8, rand_y_160(r) << 8)`
           - `3`: `(232 << 8, rand_y_160(r) << 8)`
         - Initial `(vx, vy)` by `cfg.ent[c].ai`:
           - `AI_FALL (0)`: `(0, 0x01E0 if spawn == SPAWN_RAIN else 0x0150)`
           - `AI_SINE (1)`: `(-0x0150, 0)` if `spawn == SPAWN_RIGHT` else `(0, 0x0100)`
           - `AI_CHASE (2)`: `(0, 0)`
           - `AI_BOUNCE (3)`: `(+0x0180 if (r & 0x0100) == 0 else -0x0180, +0x0180 if (r & 0x0200) == 0 else -0x0180)`
           - `AI_SWOOP (4)`: `(0, 0x0180)`
           - `AI_SCROLL_L (5)`: `(-0x0240, 0)`
           - `AI_STATIC (6)`: `(0, 0)`
       - Set `e.active = 1, e.cls = c, e.age = 0, e.fire_cd = 40 + ((r >> 8) & 0x1F)`.

5. **Update Player Bullets (`b = 0..7`)**:
   - If active: `x = (x + vx) & 0xFFFF`, `y = (y + vy) & 0xFFFF`.
   - Pixel `(bx, by) = (x >> 8, y >> 8)`. If `bx < 6 or bx > 242 or by < 20 or by > 204`: `active = 0`.

6. **Update Enemy Bullets (`b = 0..11`)**:
   - Same update & despawn bounds `[6..242] × [20..204]`.

7. **Update Entities (`i = 0..15`)**:
   - If not active: continue.
   - `c = e.cls`, `ec = cfg.ent[c]`, `e.age = (e.age + 1) & 0xFFFF`.
   - **AI Movement**:
     - `AI_FALL (0)`: `e.y = (e.y + e.vy) & 0xFFFF`.
     - `AI_SINE (1)`:
       - `wave = SIN_LUT[(e.age << 2) & 0xFF]` (`int8`).
       - If `ec.spawn == SPAWN_RIGHT`:
         `e.x = (e.x + e.vx) & 0xFFFF`; `e.y = max(Y_MIN, min(Y_MAX, (e.y + (wave << 1)) & 0xFFFF))`.
       - Else:
         `e.x = max(X_MIN, min(X_MAX, (e.x + (wave << 1)) & 0xFFFF))`; `e.y = (e.y + e.vy) & 0xFFFF`.
     - `AI_CHASE (2)`:
       - `(vx, vy) = octant_vel((p_x >> 8) - (e.x >> 8), (p_y >> 8) - (e.y >> 8), 0x0110, 0x00C0, 0x0110)`.
       - `e.vx, e.vy = vx, vy`; `e.x = (e.x + vx) & 0xFFFF`; `e.y = (e.y + vy) & 0xFFFF`.
     - `AI_BOUNCE (3)`:
       - `e.x = (e.x + e.vx) & 0xFFFF`; `e.y = (e.y + e.vy) & 0xFFFF`.
       - If `e.x < X_MIN`: `e.x = X_MIN; e.vx = -e.vx if e.vx < 0 else e.vx`.
       - Else if `e.x > X_MAX`: `e.x = X_MAX; e.vx = -e.vx if e.vx > 0 else e.vx`.
       - If `e.y < Y_MIN`: `e.y = Y_MIN; e.vy = -e.vy if e.vy < 0 else e.vy`.
       - If `ec.on_touch != ON_TOUCH_BOUNCE`:
         - If `e.y > Y_MAX`: `e.y = Y_MAX; e.vy = -e.vy if e.vy > 0 else e.vy`.
       - *(If `ec.on_touch == ON_TOUCH_BOUNCE`, falling past `by > 200` is caught by the Miss check right below!)*
     - `AI_SWOOP (4)`:
       - If `e.age == 36`: `e.vx = +0x0200 if (p_x >> 8) >= (e.x >> 8) else -0x0200`; `e.vy = 0x00C0`.
       - `e.x = (e.x + e.vx) & 0xFFFF`; `e.y = (e.y + e.vy) & 0xFFFF`.
     - `AI_SCROLL_L (5)`: `e.x = (e.x + e.vx) & 0xFFFF`.
     - `AI_STATIC (6)`: no-op.
   - **Off-Screen / Miss Check** (for `ec.ai != AI_STATIC`):
     - `(ex, ey) = (e.x >> 8, e.y >> 8)`.
     - If `ex < 6 or ex > 240 or ey < 18 or ey > 200`:
       - `e.active = 0`
       - If `ec.on_miss == 1` (`ON_MISS_HURT`):
         - `hp = max(0, hp - 1)`; `last_rule_op = 69`; `rule_flash = 20`.
       - Else if `ec.on_miss == 2` (`ON_MISS_SCORE`):
         - `score += 1`; `last_rule_op = 77`; `rule_flash = 20`.
       - Continue to next entity!
   - **Entity Firing (`ec.fire != FIRE_NONE`)**:
     - If `e.fire_cd > 0`: `e.fire_cd -= 1`.
     - If `e.fire_cd == 0`:
       - `e.fire_cd = 54 if ec.rate == RATE_FAST else 72`.
       - Spawn position `(bx0, by0) = (e.x + 0x0400, e.y + 0x0400)` (lowest free `ebul` slot):
       - `FIRE_DOWN (1)`: `spawn_ebul(bx0, by0, 0, +0x0240)`
       - `FIRE_AIM (2)`: `(vx, vy) = octant_vel((p_x>>8)-(e.x>>8), (p_y>>8)-(e.y>>8), 0x0220, 0x0180, 0x0220)`; `spawn_ebul(bx0, by0, vx, vy)`
       - `FIRE_RING (3)`: if `(e.age & 1) == 0`: 4 cardinal `(±0x0200,0), (0,±0x0200)` else 4 diagonal `(±0x0170, ±0x0170)` in order `(+x,+y), (-x,+y), (+x,-y), (-x,-y)` (cardinal order: `(+x,0), (-x,0), (0,+y), (0,-y)`).
       - `FIRE_SPREAD (4)`: 3 bullets `(-0x0100, +0x0200)`, `(0, +0x0240)`, `(+0x0100, +0x0200)`.

8. **Collisions (Exact Sequential Order)**:
   - **8a. Player Bullets (`b = 0..7`) vs Entities (`i = 0..15`)**:
     - If `pbul[b].active == 0`: continue. `(bx, by) = (pbul[b].x >> 8, pbul[b].y >> 8)`.
     - For `i = 0..15`: if `ent[i].active == 0`: continue. `(ex, ey) = (ent[i].x >> 8, ent[i].y >> 8)`.
       - If `ex - 6 <= bx <= ex + 14` and `ey - 6 <= by <= ey + 14`:
         - `ec = cfg.ent[ent[i].cls]`
         - If `ec.on_shot == 1` (`ON_SHOT_KILL`):
           `pbul[b].active = 0`; `ent[i].active = 0`; `score += 1`; `last_rule_op = 64`; `rule_flash = 20`; break inner `i`.
         - Else if `ec.on_shot == 2` (`ON_SHOT_BOUNCE`):
           `pbul[b].active = 0`; `ent[i].vy = -0x0240`; `score += 1`; `last_rule_op = 65`; `rule_flash = 20`; break inner `i`.
   - **8b. `AI_BOUNCE` Entity (`i = 0..15`) vs `AI_STATIC` Entity (`j = 0..15`)**:
     - If `ent[i].active` and `cfg.ent[ent[i].cls].ai == AI_BOUNCE`:
       - `(ex, ey) = (ent[i].x >> 8, ent[i].y >> 8)`.
       - For `j = 0..15`: if `j != i` and `ent[j].active` and `cfg.ent[ent[j].cls].ai == AI_STATIC`:
         - `(jx, jy) = (ent[j].x >> 8, ent[j].y >> 8)`.
         - If `abs(ex - jx) < 14` and `abs(ey - jy) < 14`:
           `ent[j].active = 0`; `ent[i].vy = -ent[i].vy`; `score += 1`; `last_rule_op = 68`; `rule_flash = 20`; break inner `j`.
   - **8c. Player vs Entities (`i = 0..15`)**:
     - `(px, py) = (p_x >> 8, p_y >> 8)`.
     - For `i = 0..15`: if `ent[i].active == 0`: continue. `(ex, ey) = (ent[i].x >> 8, ent[i].y >> 8)`.
       - If `abs(px - ex) < 13` and `abs(py - ey) < 13`:
         - `ec = cfg.ent[ent[i].cls]`
         - If `ec.on_touch == 1` (`ON_TOUCH_SCORE`):
           `ent[i].active = 0`; `score += 1`; `last_rule_op = 66`; `rule_flash = 20`.
         - Else if `ec.on_touch == 3` (`ON_TOUCH_BOUNCE`):
           - `av = -ent[i].vy if ent[i].vy < 0 else ent[i].vy`
           - `ent[i].vy = -(av if av >= 0x0200 else 0x0200)`
           - `ent[i].vx = max(-0x0280, min(0x0280, (ex - px) << 4))`
           - `ent[i].y = max(Y_MIN, p_y - (14 << 8))`
           - `last_rule_op = 68`; `rule_flash = 20`
           - If neither enabled class has `ai == AI_STATIC`: `score += 1` (paddle juggle mode!).
         - Else if `ec.on_touch == 2` (`ON_TOUCH_HURT`):
           - If `shield_timer > 0`:
             `ent[i].active = 0`; `score += 1`; `last_rule_op = 29`; `rule_flash = 20`.
           - Else if `invuln == 0` and `dash_timer == 0`:
             `hp = max(0, hp - 1)`; `invuln = 45`; `last_rule_op = 67`; `rule_flash = 20`;
             if `ec.ai != AI_STATIC`: `ent[i].active = 0`.
   - **8d. Player vs Enemy Bullets (`b = 0..11`)**:
     - `(px, py) = (p_x >> 8, p_y >> 8)`.
     - For `b = 0..11`: if `ebul[b].active == 0`: continue. `(bx, by) = (ebul[b].x >> 8, ebul[b].y >> 8)`.
       - If `px - 5 <= bx <= px + 13` and `py - 5 <= by <= py + 13`:
         - `ebul[b].active = 0`.
         - If `shield_timer == 0` and `invuln == 0` and `dash_timer == 0`:
           `hp = max(0, hp - 1)`; `invuln = 45`; `last_rule_op = 67`; `rule_flash = 20`.

9. **Win / Lose Goal Check**:
   - If `hp == 0`: `status = 2` (`LOSE`).
   - Else:
     - `GOAL_SCORE_10 (0)`: if `score >= 10`: `status = 1` (`WIN`).
     - `GOAL_SCORE_20 (1)`: if `score >= 20`: `status = 1` (`WIN`).
     - `GOAL_SURVIVE_15S (2)`: if `frame >= 900`: `status = 1` (`WIN`).
     - `GOAL_CLEAR_ALL (3)`:
       - Let `has_grid = any(cfg.ent[c].enabled and cfg.ent[c].spawn == SPAWN_GRID for c in (0, 1))`.
       - If `has_grid`: if no active entity belongs to a `SPAWN_GRID` class: `status = 1` (`WIN`).
       - Else: if `score >= 10`: `status = 1` (`WIN`).

---

## 5. Engine A: Pure-Integer 1.58-Bit MinGRU Game-Coding LLM

Identical arithmetic core to `DSFX` v1 & `TRTL` v1:
- **Hyperparameters**: `L = 3`, `D = 96`, `D_ff = 96`, `V = 86`, `M_out = 80`, `top_k = 8`, `min_len = 24`, `max_len = 40`.
- **Uniform 1.58-Bit Ternary `scaled_dot`**:
  - Binary block (`M × K`, `K % 4 == 0`, size `M * (K // 4) + M + 2`):
    1. `W_packed[M * (K // 4)]`: 4 trits/byte LSB-first (`00->0, 01->+1, 10->-1, 11->0`).
    2. `bias_i8[M]`: signed `int8` in `[-127, +127]`.
    3. `mult_q15`: `uint16` LE in `[0, 32767]`.
  - Exact row math:
    ```python
    acc = sum(w[m, k] * vec[k] for k in range(K))
    val = (acc * mult_q15) >> 15             # exact GSU-2 FMULT; ROL
    out = clamp_i8(val + bias_i8[m])
    ```
- **Forward Step (`step_token(tok, h) -> logits[80]`)**:
  1. `x[k] = EMB[tok, k]` for `k = 0..95`.
  2. For `l = 0..2`:
     - For `i = 0..95`:
       ```python
       z_pre = scaled_dot(W_z[l][i], x, mult_z[l], b_z[l][i])
       h_pre = scaled_dot(W_h[l][i], x, mult_h[l], b_h[l][i])
       z_u8  = SIGMOID_LUT[z_pre + 128]
       ht_i8 = TANH_LUT[h_pre + 128]
       num   = (255 - z_u8) * (h[l][i] + 128) + z_u8 * (ht_i8 + 128) + 128
       h[l][i] = clamp_i8((num >> 8) - 128)
       ```
     - For `j = 0..95`: `x[j] = clamp_i8(x[j] + scaled_dot(W_o[l][j], h[l], mult_o[l], b_o[l][j]))`
     - For `m = 0..95`: `tmp[m] = max(0, scaled_dot(W_up[l][m], x, mult_up[l], b_up[l][m]))`
     - For `j = 0..95`: `x[j] = clamp_i8(x[j] + scaled_dot(W_dn[l][j], tmp, mult_dn[l], b_dn[l][j]))`
  3. For `v = 0..79`: `logits[v] = scaled_dot(W_lm[v], x, mult_lm, b_lm[v])`.
- **Deterministic Generation (`generate(genre_id, seed_u16) -> prog`)**:
  1. Zero `h[3][96]`. `rng = (seed_u16 ^ (((genre_id + 1) * 0x9E37) & 0xFFFF)) & 0xFFFF`; if `rng == 0`: `rng = 0xACE1`. `tok = 80 + genre_id` (`genre_id in 0..5`).
  2. For `step = 0..39`:
     - If `step == 39`: append `78` (`HALT`) and break (no forward step, no LFSR advance).
     - `logits = step_token(tok, h)` (`int8[80]`).
     - Masking: `logits[79] = -128` (`NOP` never sampled); if `step < 24`: `logits[78] = -128` (`HALT` suppressed before `min_len = 24`).
     - Top-8 selection (`v = 0..79` ascending, strict `>`, lower token ID wins ties).
     - `w[i] = EXP_LUT[min(255, top_val[0] - top_val[i])]`, `sum_w = sum(w)`.
     - Advance 16-bit Galois LFSR once: `lsb = rng & 1; rng >>= 1; if lsb: rng ^= 0xB400`.
     - `thresh = ((rng & 0xFF) * sum_w) >> 8`; pick first `i` where cumulative `sum(w[0..i]) > thresh`.
     - Append `next_tok`; if `next_tok == 78` (`HALT`): break; else `tok = next_tok`.

---

## 6. Shared Lookup Tables (Exact Formulas)

1. **`SIGMOID_LUT[256]` (`uint8`)**: `round(255.0 / (1.0 + math.exp(-(u - 128) / 32.0)))`
2. **`TANH_LUT[256]` (`int8`)**: `round(127.0 * math.tanh((u - 128) / 32.0))`
3. **`EXP_LUT[256]` (`uint8`, `0..31`)**: Stored verbatim in `arcade_llm.bin` (default `T = 0.75`: `round(31.0 * math.exp(-d / (16.0 * T)))`, `EXP_LUT[0] = 31`).
4. **`SIN_LUT[256]` (`int8`)**: `round(127.0 * math.sin(2.0 * math.pi * i / 256.0))`

---

## 7. `arcade_llm.bin` Binary Layout (`48,080 B` = `0xBBD0`, Single GSU-2 Bank `$41`)

### 7.1 Header (`64 B`, `0x0000..0x003F`)

| Offset | Size | Type | Field | Value (`v1`) |
|---:|---:|---|---|---|
| `0x00` | 4 | `char[4]` | `magic` | `"ARCD"` |
| `0x04` | 1 | `uint8` | `version` | `1` |
| `0x05` | 1 | `uint8` | `n_layers` | `3` |
| `0x06` | 1 | `uint8` | `d_model` | `96` |
| `0x07` | 1 | `uint8` | `d_ff` | `96` |
| `0x08` | 1 | `uint8` | `vocab_size` | `86` |
| `0x09` | 1 | `uint8` | `m_out` | `80` |
| `0x0A` | 1 | `uint8` | `n_genres` | `6` |
| `0x0B` | 1 | `uint8` | `top_k` | `8` |
| `0x0C` | 1 | `uint8` | `min_len` | `24` |
| `0x0D` | 1 | `uint8` | `max_len` | `40` |
| `0x0E` | 1 | `uint8` | `max_ent` | `16` |
| `0x0F` | 1 | `uint8` | `max_pbul` | `8` |
| `0x10` | 2 | `uint16` | `off_luts` | `0x0100` (`256`) |
| `0x12` | 2 | `uint16` | `off_palettes` | `0x0500` (`1,280`) |
| `0x14` | 2 | `uint16` | `off_emb` | `0x0700` (`1,792`) |
| `0x16` | 2 | `uint16` | `off_layers` | `0x2740` (`10,048`) |
| `0x18` | 2 | `uint16` | `off_lm_head` | `0xB3FE` (`46,078`) |
| `0x1A` | 2 | `uint16` | `total_bytes` | `0xBBD0` (`48,080`) |
| `0x1C` | 2 | `uint16` | `crc16` | CRC-16/CCITT (poly `0x1021`, init `0x0000`, `crc16` zeroed) |
| `0x1E` | 2 | `uint16` | `flags` | `0` |
| `0x20` | 32 | `uint8[32]` | `reserved` | All zeros |

### 7.2 Sections (`0x0040..0xBBCF`, Page-Aligned Math LUTs!)

| Offset | Size | Section |
|---:|---:|---|
| `0x0040` | `192 B` | Zero padding |
| `0x0100` | `256 B` | `SIGMOID_LUT[256]` (`uint8`) |
| `0x0200` | `256 B` | `TANH_LUT[256]` (`int8`) |
| `0x0300` | `256 B` | `EXP_LUT[256]` (`uint8`) |
| `0x0400` | `256 B` | `SIN_LUT[256]` (`int8`) |
| `0x0500` | `384 B` | `PALETTES[6][32]` (`uint16` LE SNES `BGR555`, BG1 `0..15` + OBJ `16..31`) |
| `0x0680` | `128 B` | Zero padding |
| `0x0700` | `8,256 B` | `EMB[86][96]` (`int8`) |
| `0x2740` | `36,030 B` | `LAYERS[0..2]` (`12,010 B` each: `W_z, W_h, W_o, W_up, W_dn`) |
| `0xB3FE` | `2,002 B` | `LM_HEAD` (`80 × 96` ternary block) |
| **`0xBBD0`** | **`48,080 B`** | **End of file** |
