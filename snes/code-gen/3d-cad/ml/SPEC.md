# `M3D1` v1 Binary Contract & Bit-Exact SuperFX GSU-2 Spec

Locked contract between `@mesh3d-ml` (`snes-ai-3d/ml/`) and `@mesh3d-rom` (`snes-ai-3d/rom/`) for the **1993 SNES + SuperFX (GSU-2) AI 3D Star-Fox Mesh Coder** (`snes-ai-3d`).

The **ENTIRE** binary (`mesh3d_llm.bin` = **`47,508 B` = `0xB994` < `65,536 B`**) fits inside a **single 64 KB GSU-2 linear ROM bank (`ROMB = $41`)** — zero bank crossings during LLM 3D code generation (Engine A), on-chip 3D mesh compilation (Engine B), and real-time Star-Fox 3D polygon rendering (Engine C)!

Both the 21.47 MHz SuperFX GSU-2 assembly (`snes-ai-3d/rom/src/gsu_mesh3d.asm`) and the pure-integer Python reference (`snes-ai-3d/ml/ref_mesh3d.py`) MUST implement every equation, rounding rule, clamp, cull, and LUT below **bit-for-bit**.

---

## 1. Integer Conventions

- `to_i16(x)`: `x &= 0xFFFF; return x - 65536 if x >= 32768 else x` (two's-complement 16-bit wrap).
- `clamp_i8(x)`: `max(-127, min(127, x))` (symmetric signed `int8`, never `-128` for activations/states/normals).
- `fmult(a, b)`: exact SuperFX `FMULT` = `(to_i16(a) * to_i16(b)) >> 16`.
- `fmult_rol(a, b)`: exact SuperFX `FMULT; ROL` = `(to_i16(a) * to_i16(b)) >> 15`.
- All right shifts `>>` on signed integers are **arithmetic right shifts** (floor division by `2^k`, matching Python `>>` and GSU-2 `ASR` / `FMULT`).
- All multi-byte fields in `mesh3d_llm.bin` are **little-endian**.

---

## 2. Mode 3 Canvas, CGRAM & Palettes

- **Native Resolution**: `W = 160`, `H = 128` (`20,480` pixels, row-major `idx = y * 160 + x`, `0 <= x < 160`, `0 <= y < 128`).
  - Hardware 8bpp Mode 3 (`SCBR = $01`, 20×16 = 320 tiles = `20,480 B` in Cart SRAM), plotted 1×1 via GSU-2 `PLOT`.
  - Before rendering each 3D frame, the `20,480 B` framebuffer is cleared to **`0`** (`STW` zero-clear = ~1.6 ms; CGRAM `0` displays the deep-space/sky backdrop `BG_COLORS[prompt]`).
- **CGRAM Allocation (100% Collision-Free)**:
  - `0`: Per-prompt canvas backdrop `BG_COLORS[prompt]` (`uint16` LE SNES `BGR555`, stored at `0x0D00`).
  - `1..15`: BG2 4bpp HUD Palette 0 (managed by ROM/65C816; never written to Mode 3 FB in Solid mode).
  - `16..31`: BG2 4bpp HUD Palette 1 (syntax highlights & wireframe color; never written to Mode 3 FB in Solid mode).
  - **`32..127`**: **Active prompt's 6 × 16-shade Lambertian flat-shaded material ramps** (`PALETTES[prompt][0..95]`, `uint16` LE SNES `BGR555`):
    - Material `mat_id` (`0..5`) at Lambertian shade `shade` (`0..15`, `0 = deep ambient shadow`, `15 = crisp highlight`) plots Mode 3 palette index:
      ```python
      col = 32 + (mat_id << 4) + shade   # strictly in 32..127 (never 0!)
      ```
- **Canonical Frame Hash**: `fb_sha256` is SHA-256 over the `20,480`-byte `uint8` row-major array `[fb[y * 160 + x] for y in range(128) for x in range(160)]` of Mode 3 palette indices (values strictly in `{0, 32..127}` for Solid mode).

---

## 3. Engine B: 3D Procedural Modeling ISA (`M_out = 52` Opcodes)

### 3.1 Compiler State (Initialized Before Every Program)

- Cursor position: `px = 0`, `py = 0`, `pz = 0` (signed `int16` modeling units in `[-96, +96]`).
- Cursor scale: `sx = 12`, `sy = 12`, `sz = 12` (integer modeling half-extents in `[2, 48]`).
- Cursor yaw index: `rot_y = 0` (`uint8` in `0..23`, `15°` increments around `+Y`).
- Mirror flag: `mirror_x = 0` (`0` = off, `1` = emit original + X-mirrored copy).
- Material index: `mat_id = 0` (`uint8` in `0..5`).
- **State Stack** (4-deep): `stack[0..3]` holding `(px, py, pz, sx, sy, sz, rot_y, mirror_x, mat_id)`, `sp = 0`.
  - `PUSH`: if `sp < 4`: push state; `sp += 1` (else no-op).
  - `POP`: if `sp > 0`: `sp -= 1`; pop state (else no-op).
- **1-Deep Loop Register**: `loop_active = 0`, `loop_start_pc = 0`, `loop_rem = 0`.
- **Execution Cap**: `MAX_VM_STEPS = 256` (every executed opcode increments `vm_steps` by 1; halt cleanly at `HALT`, `pc >= prog_len`, or `vm_steps >= 256`).
- **Compiled Mesh Buffers (Cart SRAM)**:
  - `MAX_VERTS = 160`: `VERTS[n_verts]`, each `6 B` (`int16 x_q14, y_q14, z_q14` in `[-16256, +16256]`, Q2.14 where `1.0 = 16384`).
  - `MAX_TRIS = 160`: `TRIS[n_tris]`, each `8 B` (`uint8 v0, v1, v2, mat_id; int8 nx, ny, nz; uint8 pad=0`).
  - Initialized to `n_verts = 0`, `n_tris = 0`.

### 3.2 Primitive Emission Equations (Generic Table-Driven Loop)

Each of the 7 primitives (`prim_id in 0..6`) is stored in `PRIM_DATA` (Bank `$41`) as:
- `nv` (`uint8`), `nt` (`uint8`)
- `verts[nv]`: `3 × int8` `(lx, ly, lz)` in `[-16, +16]`
- `tris[nt]`: `3 × uint8` `(i0, i1, i2)` + `3 × int8` `(tnx, tny, tnz)` (unit outward face normal, `|tn| ≈ 127`)

When executing a primitive opcode `prim_id` (`0..6`):
1. Emit pass `mirrored = 0` via `emit_prim_copy(prim_id, mirrored=0)`.
2. If `mirror_x == 1`: also emit pass `mirrored = 1` via `emit_prim_copy(prim_id, mirrored=1)`.

`emit_prim_copy(prim_id, mirrored)`:
1. **Capacity Guard**: If `n_verts + nv > MAX_VERTS` or `n_tris + nt > MAX_TRIS`: return immediately (no partial emit).
2. `base_v = n_verts`. Fetch `rc = RY_COS[rot_y]`, `rs = RY_SIN[rot_y]` (`int8`, Q0.6, `1.0 = 64`).
3. **Emit `nv` vertices** (`k = 0 .. nv - 1`):
   ```python
   dx = clamp_i8((lx * sx) >> 4)
   dy = clamp_i8((ly * sy) >> 4)
   dz = clamp_i8((lz * sz) >> 4)
   rx = (dx * rc + dz * rs) >> 6
   rz = (-dx * rs + dz * rc) >> 6
   wx = clamp_i8(px + rx)
   wy = clamp_i8(py + dy)
   wz = clamp_i8(pz + rz)
   if mirrored:
       wx = -wx
   VERTS[n_verts] = (wx << 7, wy << 7, wz << 7)   # exact Q2.14 int16 in [-16256, +16256]
   n_verts += 1
   ```
4. **Emit `nt` triangles** (`j = 0 .. nt - 1`):
   ```python
   nx = clamp_i8((tnx * rc + tnz * rs) >> 6)
   ny = tny
   nz = clamp_i8((-tnx * rs + tnz * rc) >> 6)
   if mirrored:
       nx = -nx
       v0, v1, v2 = base_v + i0, base_v + i2, base_v + i1   # flipped winding keeps CCW!
   else:
       v0, v1, v2 = base_v + i0, base_v + i1, base_v + i2
   TRIS[n_tris] = (v0, v1, v2, mat_id, nx, ny, nz)
   n_tris += 1
   ```

### 3.3 Orbit-Aware Rotation Opcodes (`ROT_Y_45`, `ROT_Y_60`, `ROT_Y_90`)

- `ROT_Y_45` (`d = 3`, `c = RY_COS[3] = 45`, `s = RY_SIN[3] = 45`):
  ```python
  npx = max(-96, min(96, (px * 45 + pz * 45 + 32) >> 6))
  npz = max(-96, min(96, (-px * 45 + pz * 45 + 32) >> 6))
  px, pz = npx, npz
  rot_y = (rot_y + 3) % 24
  ```
- `ROT_Y_60` (`d = 4`, `c = RY_COS[4] = 32`, `s = RY_SIN[4] = 55`):
  ```python
  npx = max(-96, min(96, (px * 32 + pz * 55 + 32) >> 6))
  npz = max(-96, min(96, (-px * 55 + pz * 32 + 32) >> 6))
  px, pz = npx, npz
  rot_y = (rot_y + 4) % 24
  ```
- `ROT_Y_90` (`d = 6`, exact lossless 90° orbit):
  ```python
  px, pz = pz, -px
  rot_y = (rot_y + 6) % 24
  ```
*(Note: When `(px, pz) == (0, 0)`, these rotate the cursor orientation in place; when off-axis, they orbit `(px, pz)` around the Y axis so `REP_4 ... ROT_Y_90 END_REP` and `REP_6 ... ROT_Y_60 END_REP` place radial fins, turrets, and crystal rings with zero drift!)*

### 3.4 Complete 52-Opcode Table (`0..51`)

| Opcode | Mnemonic | Exact Semantics |
|---:|---|---|
| `0` | `BOX` | Unit cube `[-16,+16]^3` (8 verts, 12 tris) |
| `1` | `PYRAMID` | Vertical 4-sided pyramid pointing `+Y` (5 verts, 6 tris) |
| `2` | `NOSE` | Forward 4-sided pyramid pointing `-Z` (5 verts, 6 tris) |
| `3` | `WING` | Swept delta wing tapering `+X` toward rear `+Z` (6 verts, 8 tris) |
| `4` | `FIN` | Vertical sloped fin/ramp tapering `+Y` toward rear `+Z` (6 verts, 8 tris) |
| `5` | `OCTA` | Octahedron double-pyramid (6 verts, 8 tris) |
| `6` | `PRISM` | Vertical 6-sided hexagonal prism (12 verts, 20 tris) |
| `7..12` | `TX_P4, TX_P12, TX_P24, TX_M4, TX_M12, TX_M24` | `px = clamp(px + {+4, +12, +24, -4, -12, -24}, -96, 96)` |
| `13..18` | `TY_P4, TY_P12, TY_P24, TY_M4, TY_M12, TY_M24` | `py = clamp(py + {+4, +12, +24, -4, -12, -24}, -96, 96)` |
| `19..24` | `TZ_P4, TZ_P12, TZ_P24, TZ_M4, TZ_M12, TZ_M24` | `pz = clamp(pz + {+4, +12, +24, -4, -12, -24}, -96, 96)` |
| `25` | `SC_WIDE` | `sx = min(48, sx + 8)` |
| `26` | `SC_NARROW` | `sx = max(2, sx >> 1)` |
| `27` | `SC_TALL` | `sy = min(48, sy + 8)` |
| `28` | `SC_FLAT` | `sy = max(2, sy >> 1)` |
| `29` | `SC_LONG` | `sz = min(48, sz + 8)` |
| `30` | `SC_SHORT` | `sz = max(2, sz >> 1)` |
| `31` | `SC_BIG` | `sx = min(48, sx + 6); sy = min(48, sy + 6); sz = min(48, sz + 6)` |
| `32` | `SC_SMALL` | `sx = max(2, sx - 4); sy = max(2, sy - 4); sz = max(2, sz - 4)` |
| `33` | `SC_RESET` | `sx = 12; sy = 12; sz = 12` |
| `34` | `MIRROR_ON` | `mirror_x = 1` |
| `35` | `MIRROR_OFF` | `mirror_x = 0` |
| `36..38` | `ROT_Y_45, ROT_Y_60, ROT_Y_90` | Orbit `(px, pz)` & increment `rot_y` by `{+3, +4, +6} mod 24` |
| `39..40` | `REP_4, REP_6` | If `loop_active == 0`: `loop_active = 1; loop_start_pc = pc + 1; loop_rem = {4, 6}` |
| `41` | `END_REP` | If `loop_active == 1`: `loop_rem -= 1`; if `loop_rem > 0`: `pc = loop_start_pc` (skip `pc += 1`); else `loop_active = 0` |
| `42` | `PUSH` | Push 9-field cursor state if `sp < 4` |
| `43` | `POP` | Pop 9-field cursor state if `sp > 0` |
| `44` | `HOME` | `px=0; py=0; pz=0; sx=12; sy=12; sz=12; rot_y=0; mirror_x=0` (`mat_id` unchanged) |
| `45..50` | `MAT_0 .. MAT_5` | `mat_id = opcode - 45` |
| `51` | `HALT` | Stop execution immediately |

### 3.5 Prompt Start Tokens (LLM Input Only, `52..57`)

| Token | Name | Backdrop (`BG_COLORS`) & 6 Flat-Shaded Material Ramps (`MAT_0..MAT_5`) |
|---:|---|---|
| `52` | `<STARFIGHTER>` | Deep starfield navy; Arwing titanium white, cobalt wing blue, crimson stripe, cyan cockpit glass, dark gunmetal cannons, thruster gold-orange |
| `53` | `<MECH>` | Tactical hangar slate; armor ivory-steel, command cobalt, crimson chest/pauldrons, dark frame charcoal, visor emerald-cyan, reactor gold |
| `54` | `<TOWER>` | Twilight citadel blue; warm limestone, dark slate buttress, royal crimson spire roof, gilded gold trim, glowing beacon cyan, moss-bronze base |
| `55` | `<SATELLITE>` | Orbital void indigo; Kapton gold foil, titanium silver bus, deep photovoltaic solar blue, copper dish bronze, telemetry cyan, beacon crimson |
| `56` | `<CRYSTAL>` | Abyssal cavern violet; electric cyan quartz, neon amethyst purple, luminous magenta shard, glacier ice white, dark obsidian rock base, energy gold |
| `57` | `<ROCKET>` | Launch midnight blue; Saturn ceramic white, NASA crimson fins/nose, brushed steel stage, dark nozzle iron, porthole sky cyan, plasma exhaust amber |

---

## 4. Engine C: Bit-Exact Star-Fox 3D Polygon Renderer

### 4.1 Camera, Lighting & Vertex Projection

Parameters: `yaw_idx` (`0..255`, default `24`), `pitch_idx` (`0..255`, default `18`), `cam_dist` (Q3.13, default `20480` = `2.5`; interactive zoom range `[14336, 28672]`).

1. **Clear** `FB[0..20479]` to `0` and `BUCKET_HEAD[0..255]` to `-1` (`0xFFFF`).
2. **Camera Rotation Matrix `R(yaw_idx, pitch_idx)`** (identical to `snes-superfx-3dgs`):
   ```python
   sy = SIN_LUT[yaw_idx & 255]
   cy = SIN_LUT[(yaw_idx + 64) & 255]
   sp = SIN_LUT[pitch_idx & 255]
   cp = SIN_LUT[(pitch_idx + 64) & 255]

   R00 = cy;  R01 = 0;  R02 = sy
   R10 = fmult_rol(sp, sy);   R11 = cp;  R12 = fmult_rol(-sp, cy)
   R20 = fmult_rol(-cp, sy);  R21 = sp;  R22 = fmult_rol(cp, cy)
   ```
3. **Object-Space Key Light `L_model = R^T @ L_cam`** (computed ONCE per frame; `L_cam = (-56, +80, -81)`):
   ```python
   lx = clamp_i8(fmult_rol(-56, R00) + fmult_rol(80, R10) + fmult_rol(-81, R20))
   ly = clamp_i8(fmult_rol(80, R11) + fmult_rol(-81, R21))
   lz = clamp_i8(fmult_rol(-56, R02) + fmult_rol(80, R12) + fmult_rol(-81, R22))
   ```
4. **Transform & Project `v = 0 .. n_verts - 1`**:
   ```python
   vz = fmult(x, R20) + fmult(y, R21) + fmult(z, R22) + cam_dist
   if vz < 8192:
       proj_z[v] = -1; continue
   z_idx = (vz - 8192) >> 7
   if z_idx > 255:
       proj_z[v] = -1; continue
   inv_z = INV_Z_LUT[z_idx]
   vx = fmult(x, R00) + fmult(z, R02)
   vy = fmult(x, R10) + fmult(y, R11) + fmult(z, R12)
   proj_x[v] = 80 + fmult(vx, inv_z)
   proj_y[v] = 64 - fmult(vy, inv_z)
   proj_z[v] = z_idx
   ```

### 4.2 Triangle Cull, Lambertian Shade & 256-Bucket Painter Sort

For `t = 0 .. n_tris - 1`:
1. Fetch `i0, i1, i2`. If `proj_z[i0] < 0` or `proj_z[i1] < 0` or `proj_z[i2] < 0`: skip.
2. Fetch `(sx0, sy0, z0)`, `(sx1, sy1, z1)`, `(sx2, sy2, z2)`.
3. **Safe Rasterizer Guard Bounds**: If ANY of `sx0, sx1, sx2` is `< -40` or `> 199`, OR ANY of `sy0, sy1, sy2` is `< -32` or `> 160`: skip.
4. **Viewport AABB Cull**: If `max(sx0, sx1, sx2) < 0` or `min(sx0, sx1, sx2) >= 160` or `max(sy0, sy1, sy2) < 0` or `min(sy0, sy1, sy2) >= 128`: skip.
5. **Backface Cull (Exact 32-bit Signed Area)**:
   ```python
   area2 = (sx1 - sx0) * (sy2 - sy0) - (sy1 - sy0) * (sx2 - sx0)
   if area2 >= 0:
       continue   # CCW front-facing triangles have area2 < 0 on Y-down screen
   ```
6. **Lambertian Flat Shading (`shade in 0..15`)**:
   ```python
   dot = (nx * lx + ny * ly + nz * lz) >> 7
   if dot < -128: dot = -128
   if dot > 127:  dot = 127
   shade = (dot + 128) >> 4
   tri_col[t] = 32 + (mat_id << 4) + shade
   ```
7. **Depth Bucket Push (LIFO, zero-multiply)**:
   ```python
   tri_z = (z0 + z1 + z2) >> 1
   if tri_z > 255: tri_z = 255
   tri_next[t] = BUCKET_HEAD[tri_z]
   BUCKET_HEAD[tri_z] = t
   ```

### 4.3 Back-to-Front Division-Free Scanline Triangle Rasterizer

Traverse `b = 255` down to `0`, walking `t = BUCKET_HEAD[b]` via `t = tri_next[t]` until `t == -1`.
For each visible triangle `(x0, y0)`, `(x1, y1)`, `(x2, y2)` with `col = tri_col[t]`:
1. **Sort vertices by `y` ascending** (exact 3-step swap):
   ```python
   if y0 > y1: x0, y0, x1, y1 = x1, y1, x0, y0
   if y1 > y2: x1, y1, x2, y2 = x2, y2, x1, y1
   if y0 > y1: x0, y0, x1, y1 = x1, y1, x0, y0
   if y0 == y2: continue
   ```
2. **Division-Free Biased Q10.6 Edge Slope** (`X_BIAS = 48`, `INV_DY_LUT[dy] = (16384 + (dy >> 1)) // dy`):
   ```python
   def step_q6(dx: int, dy: int) -> int:
       return fmult_rol(dx << 7, INV_DY_LUT[dy])   # exact ((dx << 7) * inv_dy) >> 15
   ```
   *(Guaranteed zero overflow: `sx in [-40, 199]` -> `x + 48 in [8, 247]`, `|dx| <= 239`, `|dx << 7| <= 30592`, `INV_DY_LUT[dy] in [64, 16384]`, `x_u_q6` strictly in `[352, 16032]` so `((x_u_q6 << 2) >> 8) - 48 == (x_u_q6 >> 6) - 48` with zero sign wrap!)*
3. **Two-Half Scanline Fill**:
   ```python
   xa_q6 = ((x0 + 48) << 6) + 32
   da_q6 = step_q6(x2 - x0, y2 - y0)

   if y0 < y1:
       xb_q6 = ((x0 + 48) << 6) + 32
       db_q6 = step_q6(x1 - x0, y1 - y0)
       for y in range(y0, y1):
           if 0 <= y < 128:
               lx = (xa_q6 >> 6) - 48
               rx = (xb_q6 >> 6) - 48
               if lx > rx: lx, rx = rx, lx
               hline(lx, rx, y, col)   # inclusive [max(0, lx)..min(159, rx)]
           xa_q6 = to_i16(xa_q6 + da_q6)
           xb_q6 = to_i16(xb_q6 + db_q6)

   if y1 < y2:
       xb_q6 = ((x1 + 48) << 6) + 32
       db_q6 = step_q6(x2 - x1, y2 - y1)
       for y in range(y1, y2):
           if 0 <= y < 128:
               lx = (xa_q6 >> 6) - 48
               rx = (xb_q6 >> 6) - 48
               if lx > rx: lx, rx = rx, lx
               hline(lx, rx, y, col)
           xa_q6 = to_i16(xa_q6 + da_q6)
           xb_q6 = to_i16(xb_q6 + db_q6)
   ```

---

## 5. Shared Lookup Tables (Exact Formulas)

1. **`SIGMOID_LUT[256]` (`uint8`)**: `round(255.0 / (1.0 + math.exp(-(u - 128) / 32.0)))`
2. **`TANH_LUT[256]` (`int8`)**: `round(127.0 * math.tanh((u - 128) / 32.0))`
3. **`EXP_LUT[256]` (`uint8`, `0..31`)**: Stored verbatim in `mesh3d_llm.bin` (default `T = 0.75`: `round(31.0 * math.exp(-d / (16.0 * T)))`, `EXP_LUT[0] = 31`).
4. **`SIN_LUT[256]` (`int16` LE)**: `round(32767.0 * math.sin(i * 2.0 * math.pi / 256.0))`
5. **`INV_Z_LUT[256]` (`int16` LE)**: `min(32767, round(128.0 * 65536.0 / (8192.0 + i * 128.0 + 64.0)))`
6. **`INV_DY_LUT[256]` (`int16` LE)**: `0` at `i = 0`; `(16384 + (i >> 1)) // i` for `i = 1..255`.
7. **`RY_COS[24]` (`int8`)**: `round(64.0 * math.cos(2.0 * math.pi * a / 24.0))`
8. **`RY_SIN[24]` (`int8`)**: `round(64.0 * math.sin(2.0 * math.pi * a / 24.0))`

---

## 6. Engine A: Pure-Integer 1.58-Bit MinGRU Code-Gen LLM

Identical arithmetic core to `TRTL` v1 / `DSFX` v1:
- **Hyperparameters**: `L = 3`, `D = 96`, `D_ff = 96`, `V = 58`, `M_out = 52`, `top_k = 8`, `min_len = 16`, `max_len = 48`.
- **Uniform 1.58-Bit Ternary `scaled_dot`**:
  - Binary block (`M × K`, `K % 4 == 0`, size `M * (K // 4) + M + 2`):
    1. `W_packed[M * (K // 4)]`: 4 trits/byte LSB-first (`00->0, 01->+1, 10->-1, 11->0`).
    2. `bias_i8[M]`: signed `int8` in `[-127, +127]`.
    3. `mult_q15`: `uint16` LE in `[0, 32767]`.
  - Exact row math: `out = clamp_i8(((sum(w[m, k] * vec[k]) * mult_q15) >> 15) + bias_i8[m])`.
- **Forward Step (`step_token(tok, h) -> logits[52]`)**:
  1. `x[k] = EMB[tok, k]` for `k = 0..95`.
  2. For `l = 0..2`:
     - `z_pre = scaled_dot(W_z[l][i], x, ...)`; `h_pre = scaled_dot(W_h[l][i], x, ...)`
     - `z_u8 = SIGMOID_LUT[z_pre + 128]`; `ht_i8 = TANH_LUT[h_pre + 128]`
     - `h[l][i] = clamp_i8((((255 - z_u8) * (h[l][i] + 128) + z_u8 * (ht_i8 + 128) + 128) >> 8) - 128)`
     - `x[j] = clamp_i8(x[j] + scaled_dot(W_o[l][j], h[l], ...))`
     - `tmp[m] = max(0, scaled_dot(W_up[l][m], x, ...))`
     - `x[j] = clamp_i8(x[j] + scaled_dot(W_dn[l][j], tmp, ...))`
  3. `logits[v] = scaled_dot(W_lm[v], x, mult_lm, b_lm[v])` for `v = 0..51`.
- **Deterministic Generation (`generate(prompt_id, seed_u16) -> prog`)**:
  1. Zero `h[3][96]`. `rng = (seed_u16 ^ (((prompt_id + 1) * 0x9E37) & 0xFFFF)) & 0xFFFF`; if `rng == 0`: `rng = 0xACE1`. `tok = 52 + prompt_id`.
  2. For `step = 0..47`:
     - If `step == 47`: append `51` (`HALT`) and break (no forward step, no LFSR advance).
     - `logits = step_token(tok, h)` (`int8[52]`).
     - Masking: if `step < 16`: `logits[51] = -128` (`HALT` suppressed before `min_len = 16`).
     - Top-8 selection (`v = 0..51` ascending, strict `>`, lower token ID wins ties).
     - `w[i] = EXP_LUT[min(255, top_val[0] - top_val[i])]`, `sum_w = sum(w)`.
     - Advance 16-bit Galois LFSR once: `lsb = rng & 1; rng >>= 1; if lsb: rng ^= 0xB400`.
     - `thresh = ((rng & 0xFF) * sum_w) >> 8`; pick first `i` where cumulative `sum(w[0..i]) > thresh`.
     - Append `next_tok`; if `next_tok == 51` (`HALT`): break; else `tok = next_tok`.

---

## 7. `mesh3d_llm.bin` Binary Layout (`47,508 B` = `0xB994`, Single GSU-2 Bank `$41`)

### 7.1 Header (`64 B`, `0x0000..0x003F`)

| Offset | Size | Type | Field | Value (`v1`) |
|---:|---:|---|---|---|
| `0x00` | 4 | `char[4]` | `magic` | `"M3D1"` |
| `0x04` | 1 | `uint8` | `version` | `1` |
| `0x05` | 1 | `uint8` | `n_layers` | `3` |
| `0x06` | 1 | `uint8` | `d_model` | `96` |
| `0x07` | 1 | `uint8` | `d_ff` | `96` |
| `0x08` | 1 | `uint8` | `vocab_size` | `58` |
| `0x09` | 1 | `uint8` | `m_out` | `52` |
| `0x0A` | 1 | `uint8` | `n_prompts` | `6` |
| `0x0B` | 1 | `uint8` | `top_k` | `8` |
| `0x0C` | 1 | `uint8` | `min_len` | `16` |
| `0x0D` | 1 | `uint8` | `max_len` | `48` |
| `0x0E` | 1 | `uint8` | `canvas_w` | `160` |
| `0x0F` | 1 | `uint8` | `canvas_h` | `128` |
| `0x10` | 2 | `uint16` | `off_luts` | `0x0100` (`256`) |
| `0x12` | 2 | `uint16` | `off_prims` | `0x0A30` (`2,608`) |
| `0x14` | 2 | `uint16` | `off_palettes` | `0x0D00` (`3,328`) |
| `0x16` | 2 | `uint16` | `off_emb` | `0x1200` (`4,608`) |
| `0x18` | 2 | `uint16` | `off_layers` | `0x27C0` (`10,176`) |
| `0x1A` | 2 | `uint16` | `off_lm_head` | `0xB47E` (`46,206`) |
| `0x1C` | 2 | `uint16` | `total_bytes` | `0xB994` (`47,508`) |
| `0x1E` | 2 | `uint16` | `crc16` | CRC-16/CCITT (poly `0x1021`, init `0x0000`, `crc16` zeroed) |
| `0x20` | 1 | `uint8` | `max_verts` | `160` |
| `0x21` | 1 | `uint8` | `max_tris` | `160` |
| `0x22` | 1 | `uint8` | `n_prims` | `7` |
| `0x23` | 29 | `uint8[29]` | `reserved` | All zeros |

### 7.2 Sections (`0x0040..0xB993`, Page-Aligned Math LUTs!)

| Offset | Size | Section |
|---:|---:|---|
| `0x0040` | `192 B` | Zero padding |
| `0x0100` | `256 B` | `SIGMOID_LUT[256]` (`uint8`) |
| `0x0200` | `256 B` | `TANH_LUT[256]` (`int8`) |
| `0x0300` | `256 B` | `EXP_LUT[256]` (`uint8`) |
| `0x0400` | `512 B` | `SIN_LUT[256]` (`int16` LE) |
| `0x0600` | `512 B` | `INV_Z_LUT[256]` (`int16` LE) |
| `0x0800` | `512 B` | `INV_DY_LUT[256]` (`int16` LE) |
| `0x0A00` | `24 B` | `RY_COS[24]` (`int8`, Q0.6) |
| `0x0A18` | `24 B` | `RY_SIN[24]` (`int8`, Q0.6) |
| `0x0A30` | `14 B` | `PRIM_OFFSETS[7]` (`uint16` LE absolute Bank `$41` offsets) |
| `0x0A3E` | `566 B` | `PRIM_DATA` (7 primitive records: `BOX, PYRAMID, NOSE, WING, FIN, OCTA, PRISM`) |
| `0x0C74` | `140 B` | Zero padding |
| `0x0D00` | `12 B` | `BG_COLORS[6]` (`uint16` LE SNES `BGR555`, CGRAM `0` backdrop per prompt) |
| `0x0D0C` | `4 B` | Zero padding |
| `0x0D10` | `1,152 B` | `PALETTES[6][96]` (`uint16` LE SNES `BGR555`, CGRAM `32..127` per prompt) |
| `0x1190` | `112 B` | Zero padding |
| `0x1200` | `5,568 B` | `EMB[58][96]` (`int8`) |
| `0x27C0` | `36,030 B` | `LAYERS[0..2]` (`12,010 B` each: `W_z, W_h, W_o, W_up, W_dn`) |
| `0xB47E` | `1,302 B` | `LM_HEAD` (`52 × 96` ternary block) |
| **`0xB994`** | **`47,508 B`** | **End of file** |
