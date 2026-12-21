#!/usr/bin/env python3
"""
Render Khronos DamagedHelmet.glb with full PBR (BaseColor + MetallicRoughness +
Emissive + Occlusion + Normal + Studio IBL) via headless ModernGL, then train
real 3D Gaussian Splatting + Smooth-STE Bayer-QAT splats (560 splats, 208 free
BG1 CGRAM colors) for the SNES SuperFX boss fight ROM.
"""
from __future__ import annotations

import argparse
import io
import json
import math
import pickle
import struct
import sys
import time
from pathlib import Path
from typing import Dict, List, Tuple

import moderngl
import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
ML_DIR = REPO_ROOT.parent / "snes/gaussian-splats" / "ml"
if str(ML_DIR) not in sys.path:
    sys.path.insert(0, str(ML_DIR))

from dataset import build_camera_orbit
from ref_render import (
    CAM_DIST,
    FOCAL_PX,
    HEIGHT,
    WIDTH,
    render_scene_rgb,
    rgb888_to_bgr555,
)
from train_3dgs import (
    GaussianSplatModel,
    build_optimal_palette_bgr555,
    evaluate_model,
    evaluate_snes_fixed_point,
    export_model_to_scene,
    ssim_torch,
)

# Dark obsidian void matching snes-skull-boss BG2 sky
BG_RGB: Tuple[int, int, int] = (8, 4, 14)

COMP_DTYPE = {
    5120: np.int8,
    5121: np.uint8,
    5122: np.int16,
    5123: np.uint16,
    5125: np.uint32,
    5126: np.float32,
}
TYPE_CNT = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def _read_glb(path: Path) -> Tuple[dict, bytes]:
    data = path.read_bytes()
    jlen = struct.unpack_from("<I", data, 12)[0]
    gltf = json.loads(data[20 : 20 + jlen])
    boff = 20 + jlen
    blen, _ = struct.unpack_from("<II", data, boff)
    bin_data = data[boff + 8 : boff + 8 + blen]
    return gltf, bin_data


def _read_accessor(gltf: dict, bin_data: bytes, idx: int) -> np.ndarray:
    acc = gltf["accessors"][idx]
    bv = gltf["bufferViews"][acc["bufferView"]]
    dtype = COMP_DTYPE[acc["componentType"]]
    cnt = TYPE_CNT[acc["type"]]
    count = acc["count"]
    offset = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    elem_bytes = np.dtype(dtype).itemsize * cnt
    stride = bv.get("byteStride", elem_bytes)
    if stride == elem_bytes:
        arr = np.frombuffer(bin_data, dtype=dtype, count=count * cnt, offset=offset)
    else:
        arr = np.empty((count, cnt), dtype=dtype)
        for i in range(count):
            arr[i] = np.frombuffer(bin_data, dtype=dtype, count=cnt, offset=offset + i * stride)
    return arr.reshape((count, cnt)) if cnt > 1 else arr.reshape((count,))


def _read_image_rgba(gltf: dict, bin_data: bytes, tex_idx: int) -> np.ndarray:
    img_idx = gltf["textures"][tex_idx]["source"]
    img_info = gltf["images"][img_idx]
    bv = gltf["bufferViews"][img_info["bufferView"]]
    off = bv.get("byteOffset", 0)
    raw = bin_data[off : off + bv["byteLength"]]
    im = Image.open(io.BytesIO(raw)).convert("RGBA")
    return np.asarray(im, dtype=np.uint8)


def _quat_to_mat3(q) -> np.ndarray:
    x, y, z, w = q
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / n, y / n, z / n, w / n
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ],
        dtype=np.float32,
    )


def rotation_matrix_np(yaw_rad: float, pitch_rad: float) -> np.ndarray:
    sy, cy = math.sin(yaw_rad), math.cos(yaw_rad)
    sp, cp = math.sin(pitch_rad), math.cos(pitch_rad)
    return np.array(
        [
            [cy, 0.0, sy],
            [sp * sy, cp, -sp * cy],
            [-cp * sy, sp, cp * cy],
        ],
        dtype=np.float32,
    )


def load_damaged_helmet(glb_path: Path, yaw_deg: float = 180.0, target_ext: float = 1.78):
    gltf, bin_data = _read_glb(glb_path)
    node = gltf["nodes"][0]
    R_node = _quat_to_mat3(node.get("rotation", [0, 0, 0, 1]))
    prim = gltf["meshes"][node["mesh"]]["primitives"][0]

    pos = _read_accessor(gltf, bin_data, prim["attributes"]["POSITION"]).astype(np.float32)
    nrm = _read_accessor(gltf, bin_data, prim["attributes"]["NORMAL"]).astype(np.float32)
    uv = _read_accessor(gltf, bin_data, prim["attributes"]["TEXCOORD_0"]).astype(np.float32)
    idx = _read_accessor(gltf, bin_data, prim["indices"]).astype(np.int64)

    pos_w = pos @ R_node.T
    nrm_w = nrm @ R_node.T

    ang = math.radians(yaw_deg)
    ca, sa = math.cos(ang), math.sin(ang)
    Ry = np.array([[ca, 0.0, sa], [0.0, 1.0, 0.0], [-sa, 0.0, ca]], dtype=np.float32)
    pos_w = pos_w @ Ry.T
    nrm_w = nrm_w @ Ry.T
    nrm_w /= np.maximum(np.linalg.norm(nrm_w, axis=1, keepdims=True), 1e-6)

    vmin, vmax = pos_w.min(axis=0), pos_w.max(axis=0)
    center = 0.5 * (vmin + vmax)
    ext = vmax - vmin
    scale = target_ext / float(ext.max())
    pos_w = (pos_w - center) * scale

    mat = gltf["materials"][prim["material"]]
    pbr = mat["pbrMetallicRoughness"]
    tex_base = _read_image_rgba(gltf, bin_data, pbr["baseColorTexture"]["index"])
    tex_mr = _read_image_rgba(gltf, bin_data, pbr["metallicRoughnessTexture"]["index"])
    tex_em = _read_image_rgba(gltf, bin_data, mat["emissiveTexture"]["index"])
    tex_ao = _read_image_rgba(gltf, bin_data, mat["occlusionTexture"]["index"])
    tex_nrm = _read_image_rgba(gltf, bin_data, mat["normalTexture"]["index"])

    print(
        f"Loaded DamagedHelmet: {len(idx)//3} tris, norm_ext={np.round(ext * scale, 3)}, "
        f"base={tex_base.shape[:2]}"
    )
    return (
        pos_w[idx].astype(np.float32),
        nrm_w[idx].astype(np.float32),
        uv[idx].astype(np.float32),
        tex_base,
        tex_mr,
        tex_em,
        tex_ao,
        tex_nrm,
    )


VERT_SRC = """
#version 330 core
in vec3 in_pos;
in vec3 in_norm;
in vec2 in_uv;

uniform mat3 u_R;
uniform float u_cam_dist;
uniform float u_fx;
uniform float u_fy;
uniform float u_near;
uniform float u_far;

out vec3 v_world_pos;
out vec3 v_world_norm;
out vec2 v_uv;

void main() {
    v_world_pos = in_pos;
    v_world_norm = in_norm;
    v_uv = in_uv;
    vec3 vc = u_R * in_pos + vec3(0.0, 0.0, u_cam_dist);
    gl_Position = vec4(
        u_fx * vc.x,
        u_fy * vc.y,
        ((u_far + u_near) / (u_far - u_near)) * vc.z - (2.0 * u_far * u_near) / (u_far - u_near),
        vc.z
    );
}
"""

FRAG_SRC = """
#version 330 core
in vec3 v_world_pos;
in vec3 v_world_norm;
in vec2 v_uv;

uniform sampler2D u_base;
uniform sampler2D u_mr;
uniform sampler2D u_emissive;
uniform sampler2D u_ao;
uniform sampler2D u_normal;
uniform vec3 u_cam_pos;

layout(location = 0) out vec4 f_color;
layout(location = 1) out vec4 f_wpos;

// Dramatic high-contrast studio HDRI so DamagedHelmet's metallic gold visor & scarred plating pop on SNES
vec3 sample_env(vec3 dir, float rough) {
    vec3 d = normalize(dir);
    float y = d.y;
    vec3 sky_top = vec3(0.55, 0.42, 0.30);
    vec3 sky_mid = vec3(0.10, 0.14, 0.22);
    vec3 gnd_col = vec3(0.18, 0.05, 0.03);
    vec3 env = y >= 0.0
        ? mix(sky_mid, sky_top, pow(clamp(y, 0.0, 1.0), 0.9))
        : mix(sky_mid * 0.45, gnd_col, pow(clamp(-y, 0.0, 1.0), 0.8));

    float sharp = mix(42.0, 4.0, rough * rough);
    float strip1 = pow(max(dot(d, normalize(vec3(-0.45, 0.65, -0.60))), 0.0), sharp);
    float strip2 = pow(max(dot(d, normalize(vec3(0.65, 0.30, -0.68))), 0.0), sharp * 0.6);
    float strip3 = pow(max(dot(d, normalize(vec3(0.10, 0.45, 0.88))), 0.0), sharp * 0.5);
    env += vec3(1.55, 1.15, 0.55) * strip1
         + vec3(0.55, 0.78, 1.15) * strip2
         + vec3(1.10, 0.48, 0.18) * strip3;
    return env;
}

vec3 perturb_normal(vec3 N, vec3 pos, vec2 uv) {
    vec3 map_n = texture(u_normal, uv).xyz * 2.0 - 1.0;
    vec3 dp1 = dFdx(pos);
    vec3 dp2 = dFdy(pos);
    vec2 duv1 = dFdx(uv);
    vec2 duv2 = dFdy(uv);
    vec3 dp2perp = cross(dp2, N);
    vec3 dp1perp = cross(N, dp1);
    vec3 T = dp2perp * duv1.x + dp1perp * duv2.x;
    vec3 B = dp2perp * duv1.y + dp1perp * duv2.y;
    float invmax = inversesqrt(max(dot(T, T), dot(B, B)) + 1e-8);
    mat3 TBN = mat3(T * invmax, B * invmax, N);
    return normalize(TBN * map_n);
}

void main() {
    vec3 base_srgb = texture(u_base, v_uv).rgb;
    vec3 albedo = pow(base_srgb, vec3(2.2));
    vec4 mr = texture(u_mr, v_uv);
    float roughness = clamp(mr.g, 0.08, 0.96);
    float metallic = clamp(mr.b, 0.0, 1.0);
    float ao = mix(0.35, 1.0, texture(u_ao, v_uv).r);
    vec3 emissive = pow(texture(u_emissive, v_uv).rgb, vec3(2.2)) * 2.2;

    vec3 Ng = normalize(v_world_norm);
    if (!gl_FrontFacing) Ng = -Ng;
    vec3 N = perturb_normal(Ng, v_world_pos, v_uv);
    vec3 V = normalize(u_cam_pos - v_world_pos);
    float NdotV = max(dot(N, V), 0.001);

    // Metallic-roughness PBR Fresnel
    vec3 F0 = mix(vec3(0.04), albedo, metallic);
    vec3 F = F0 + (max(vec3(1.0 - roughness), F0) - F0) * pow(1.0 - NdotV, 5.0);

    // Environment diffuse + specular IBL
    vec3 R = reflect(-V, N);
    vec3 env_spec = sample_env(R, roughness);
    vec3 env_diff = sample_env(N, 0.92);

    vec3 kD = (1.0 - F) * (1.0 - metallic);
    vec3 col = (kD * albedo * env_diff * 0.45 + F * env_spec * 0.72) * ao;

    // Direct 3-point key/fill/rim lights for strong 3D form & contrast on SNES
    vec3 L1 = normalize(vec3(-0.42, 0.65, -0.63));
    vec3 L2 = normalize(vec3(0.65, 0.25, -0.71));
    vec3 L3 = normalize(vec3(0.15, 0.45, 0.88));
    vec3 H1 = normalize(L1 + V);
    vec3 H2 = normalize(L2 + V);
    float spec_exp = mix(48.0, 6.0, roughness);
    float s1 = pow(max(dot(N, H1), 0.0), spec_exp) * (0.9 - 0.5 * roughness);
    float s2 = pow(max(dot(N, H2), 0.0), spec_exp * 0.7) * (0.5 - 0.3 * roughness);

    col += (kD * albedo * max(dot(N, L1), 0.0) * 0.78 + F * s1) * vec3(1.10, 0.96, 0.82) * ao;
    col += (kD * albedo * max(dot(N, L2), 0.0) * 0.36 + F * s2) * vec3(0.55, 0.75, 1.05) * ao;
    col += (kD * albedo * max(dot(N, L3), 0.0) * 0.52) * vec3(1.15, 0.62, 0.32) * ao;

    // Glowing cyan visor target & orange rear/side vents
    col += emissive * 1.4;

    // ACES-like filmic tonemap + sRGB gamma + subtle saturation boost
    col = (col * (2.51 * col + 0.03)) / (col * (2.43 * col + 0.59) + 0.14);
    col = pow(clamp(col, 0.0, 1.0), vec3(1.0 / 2.2));
    float luma = dot(col, vec3(0.299, 0.587, 0.114));
    col = clamp(mix(vec3(luma), col, 1.22), 0.0, 1.0);

    f_color = vec4(col, 1.0);
    f_wpos = vec4(v_world_pos, 1.0);
}
"""


class HelmetRenderer:
    def __init__(self, mesh_tuple, width=WIDTH, height=HEIGHT, supersample=2):
        self.width = width
        self.height = height
        self.ss = supersample
        self.W = width * supersample
        self.H = height * supersample

        pos, nrm, uv, t_base, t_mr, t_em, t_ao, t_nrm = mesh_tuple

        self.ctx = moderngl.create_standalone_context()
        self.ctx.enable(moderngl.DEPTH_TEST)
        self.prog = self.ctx.program(vertex_shader=VERT_SRC, fragment_shader=FRAG_SRC)

        self.col_tex = self.ctx.texture((self.W, self.H), 4, dtype="f4")
        self.pos_tex = self.ctx.texture((self.W, self.H), 4, dtype="f4")
        self.depth_rb = self.ctx.depth_renderbuffer((self.W, self.H))
        self.fbo = self.ctx.framebuffer(color_attachments=[self.col_tex, self.pos_tex], depth_attachment=self.depth_rb)

        data = np.concatenate([pos, nrm, uv], axis=1).astype(np.float32)
        self.vbo = self.ctx.buffer(data.tobytes())
        self.vao = self.ctx.simple_vertex_array(self.prog, self.vbo, "in_pos", "in_norm", "in_uv")

        self.texs = []
        for arr, uname, slot in [
            (t_base, "u_base", 0),
            (t_mr, "u_mr", 1),
            (t_em, "u_emissive", 2),
            (t_ao, "u_ao", 3),
            (t_nrm, "u_normal", 4),
        ]:
            th, tw, _ = arr.shape
            t = self.ctx.texture((tw, th), 4, arr.tobytes())
            t.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
            t.build_mipmaps()
            t.repeat_x = True
            t.repeat_y = True
            self.texs.append((t, uname, slot))

        f_px = float(FOCAL_PX) * supersample
        self.cam_dist = CAM_DIST / 8192.0  # 2.5
        self.prog["u_cam_dist"].value = self.cam_dist
        self.prog["u_fx"].value = 2.0 * f_px / self.W
        self.prog["u_fy"].value = 2.0 * f_px / self.H
        self.prog["u_near"].value = 0.4
        self.prog["u_far"].value = 10.0

    def render_view(self, yaw_idx: int, pitch_idx: int):
        self.fbo.use()
        self.fbo.clear(0.0, 0.0, 0.0, 0.0, viewport=(0, 0, self.W, self.H))

        yaw_rad = yaw_idx * 2.0 * math.pi / 256.0
        p_signed = pitch_idx - 256 if pitch_idx >= 128 else pitch_idx
        pitch_rad = p_signed * 2.0 * math.pi / 256.0
        R = rotation_matrix_np(yaw_rad, pitch_rad)
        cam_pos = R.T @ np.array([0.0, 0.0, -self.cam_dist], dtype=np.float32)

        self.prog["u_R"].write(R.T.astype(np.float32).tobytes())
        self.prog["u_cam_pos"].value = tuple(cam_pos.tolist())
        for t, uname, slot in self.texs:
            t.use(slot)
            self.prog[uname].value = slot
        self.vao.render(moderngl.TRIANGLES)

        col_hi = np.flipud(np.frombuffer(self.col_tex.read(), dtype=np.float32).reshape(self.H, self.W, 4))
        pos_hi = np.flipud(np.frombuffer(self.pos_tex.read(), dtype=np.float32).reshape(self.H, self.W, 4))

        hit = pos_hi[..., 3] > 0.5
        bg = np.array([c / 255.0 for c in BG_RGB], dtype=np.float32)
        rgb_hi = np.where(hit[..., None], col_hi[..., :3], bg)
        img_ds = rgb_hi.reshape(self.height, self.ss, self.width, self.ss, 3).mean(axis=(1, 3)) if self.ss > 1 else rgb_hi.copy()

        pts = pos_hi[..., :3][hit]
        cols = col_hi[..., :3][hit]
        if pts.shape[0] > 700:
            stride = max(1, pts.shape[0] // 700)
            pts = pts[::stride]
            cols = cols[::stride]
        return img_ds.astype(np.float32), rgb_hi.astype(np.float32), pts.astype(np.float32), cols.astype(np.float32)

    def release(self):
        self.ctx.release()


def init_stratified_splats(sfm_pts: torch.Tensor, sfm_cols: torch.Tensor, num_splats: int, seed: int = 42):
    rng = np.random.default_rng(seed)
    pts_np = sfm_pts.cpu().numpy()
    cols_np = sfm_cols.cpu().numpy()

    vox = np.floor((pts_np + 1.5) / 0.032).astype(np.int32)
    keys = (vox[:, 0].astype(np.int64) << 32) | (vox[:, 1].astype(np.int64) << 16) | vox[:, 2].astype(np.int64)
    perm = rng.permutation(len(keys))
    pts_shuf = pts_np[perm]
    cols_shuf = cols_np[perm]
    _, uniq_idx = np.unique(keys[perm], return_index=True)

    u_pts = pts_shuf[uniq_idx]
    u_cols = cols_shuf[uniq_idx]

    # Slightly prioritize the front gold visor (-Z) and glowing orange rear vents (+Z)
    weights = np.ones(len(u_pts), dtype=np.float64)
    is_visor = (u_pts[:, 2] < -0.25) & (u_pts[:, 1] > -0.30) & (u_pts[:, 1] < 0.35)
    is_rear_em = (u_pts[:, 2] > 0.25) & (u_cols[:, 0] > 0.55)
    weights[is_visor] = 1.45
    weights[is_rear_em] = 1.50
    probs = weights / weights.sum()

    chosen = rng.choice(len(u_pts), size=num_splats, replace=len(u_pts) < num_splats, p=probs)
    pts = np.clip(u_pts[chosen] + rng.normal(0.0, 0.006, size=(num_splats, 3)), -0.97, 0.97).astype(np.float32)
    cols = u_cols[chosen].astype(np.float32)
    return torch.from_numpy(pts).to(sfm_pts.device), torch.from_numpy(cols).to(sfm_cols.device)


def pad_pal_256(pal_555: List[int]) -> List[int]:
    return (pal_555 + [0] * 256)[:256]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glb", type=Path, default=Path("experiments/skull-boss/assets/DamagedHelmet.glb"))
    ap.add_argument("--out-dir", type=Path, default=Path("experiments/skull-boss/out"))
    ap.add_argument("--yaw-deg", type=float, default=180.0)
    ap.add_argument("--num-splats", type=int, default=560)
    ap.add_argument("--n-colors", type=int, default=208)
    ap.add_argument("--steps-fp32", type=int, default=750)
    ap.add_argument("--steps-qat", type=int, default=350)
    ap.add_argument("--preview-only", action="store_true")
    args = ap.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    mesh = load_damaged_helmet(args.glb, yaw_deg=args.yaw_deg, target_ext=1.78)
    renderer = HelmetRenderer(mesh, width=WIDTH, height=HEIGHT, supersample=2)

    try:
        # 4-view high-res preview: Front (0), 3/4 (32), Side (64), Back (128)
        preview_tiles = []
        for y, p in [(0, 4), (32, 6), (64, 4), (128, 4)]:
            _, rgb_hi, _, _ = renderer.render_view(y, p)
            preview_tiles.append((np.clip(rgb_hi, 0.0, 1.0) * 255.0).round().astype(np.uint8))
        preview_grid = np.concatenate(preview_tiles, axis=1)
        prev_path = args.out_dir / "helmet_gt_4view.png"
        Image.fromarray(preview_grid, mode="RGB").save(prev_path)
        print(f"Saved 4-view PBR preview: {prev_path} ({preview_grid.shape[1]}x{preview_grid.shape[0]})")
        if args.preview_only:
            return

        # 64-view dataset (48 train + 16 test)
        train_angles, test_angles = build_camera_orbit(48, 16)
        train_imgs, all_pts, all_cols = [], [], []
        for y, p in train_angles:
            img_ds, _, pts, cols = renderer.render_view(y, p)
            train_imgs.append(torch.from_numpy(img_ds))
            all_pts.append(torch.from_numpy(pts))
            all_cols.append(torch.from_numpy(cols))
        test_imgs = [torch.from_numpy(renderer.render_view(y, p)[0]) for y, p in test_angles]
    finally:
        renderer.release()

    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    print(f"Training DamagedHelmet 3DGS on {device}: {args.num_splats} splats, {args.n_colors} colors")
    train_imgs_t = torch.stack(train_imgs, dim=0).to(device)
    test_imgs_t = torch.stack(test_imgs, dim=0).to(device)
    sfm_pts = torch.cat(all_pts, dim=0).to(device)
    sfm_cols = torch.cat(all_cols, dim=0).to(device)

    t0 = time.time()
    init_rad = float(np.clip(0.088 * math.sqrt(512.0 / args.num_splats), 0.036, 0.135))
    init_pts, init_cols = init_stratified_splats(sfm_pts, sfm_cols, args.num_splats, seed=42)

    model = GaussianSplatModel(
        init_pts=init_pts,
        init_cols=init_cols,
        bg_rgb=BG_RGB,
        anisotropic=False,
        init_radius=init_rad,
    ).to(device)

    optimizer = torch.optim.Adam(
        [
            {"params": [model.means], "lr": 0.008},
            {"params": [model.log_radius], "lr": 0.025},
            {"params": [model.opacity_logits], "lr": 0.045},
            {"params": [model.color_logits], "lr": 0.035},
        ]
    )
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.steps_fp32, eta_min=1e-4)

    rng = np.random.default_rng(42)
    n_train = len(train_angles)
    order_buf = rng.permutation(n_train)
    ptr = 0

    for step in range(args.steps_fp32):
        if ptr >= n_train:
            order_buf = rng.permutation(n_train)
            ptr = 0
        vi = int(order_buf[ptr])
        ptr += 1

        yaw_idx, pitch_idx = train_angles[vi]
        gt = train_imgs_t[vi]
        pred = model.render(yaw_idx, pitch_idx, quantize=False, chunk_size=256)

        l1 = F.l1_loss(pred, gt)
        ssim_loss = 1.0 - ssim_torch(pred, gt)
        rad = torch.exp(model.log_radius)
        loss = 0.8 * l1 + 0.2 * ssim_loss + 0.005 * F.relu(rad - 0.135).mean()

        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        optimizer.step()
        scheduler.step()

        if step in (args.steps_fp32 // 3, (2 * args.steps_fp32) // 3):
            with torch.no_grad():
                op = torch.sigmoid(model.opacity_logits)
                rad = torch.exp(model.log_radius)
                dead = op < 0.08
                n_dead = int(dead.sum().item())
                if n_dead > 0:
                    scores = op * rad
                    scores[dead] = -1.0
                    top_src = torch.topk(scores, min(n_dead, args.num_splats - n_dead)).indices
                    dead_idx = torch.nonzero(dead, as_tuple=False).squeeze(1)[: top_src.shape[0]]
                    jitter = torch.randn((top_src.shape[0], 3), device=device) * rad[top_src, None] * 0.35
                    model.means.data[dead_idx] = (model.means.data[top_src] + jitter).clamp(-0.97, 0.97)
                    model.log_radius.data[dead_idx] = model.log_radius.data[top_src] - math.log(1.35)
                    model.log_radius.data[top_src] = model.log_radius.data[top_src] - math.log(1.25)
                    model.opacity_logits.data[dead_idx] = 1.0
                    model.color_logits.data[dead_idx] = model.color_logits.data[top_src]

        if (step + 1) % 150 == 0 or step == args.steps_fp32 - 1:
            print(f"  [FP32 {step+1:4d}/{args.steps_fp32}] loss={loss.item():.4f} l1={l1.item():.4f} ({time.time()-t0:.1f}s)", flush=True)

    fp32_m = evaluate_model(model, test_angles, test_imgs_t, quantize=False)
    print(f"  [FP32 Eval] PSNR={fp32_m['psnr_db']:.2f} dB SSIM={fp32_m['ssim']:.4f}", flush=True)

    # Stage 2: Scene-optimal 208-color BGR555 palette + Smooth-STE QAT
    with torch.no_grad():
        _, rad_now, op_now, col_now = model.get_params(quantize=False)
        wts_np = (op_now * rad_now * rad_now).cpu().numpy()
        cols_np = col_now.cpu().numpy()
    pal_bgr555, splat_pal_rgb_np = build_optimal_palette_bgr555(cols_np, wts_np, BG_RGB, n_colors=args.n_colors, seed=42)
    pal_bgr555 = pad_pal_256(pal_bgr555)
    pal_rgb_t = torch.from_numpy(splat_pal_rgb_np).to(device)

    qat_opt = torch.optim.Adam(
        [
            {"params": [model.means], "lr": 0.0025},
            {"params": [model.log_radius], "lr": 0.010},
            {"params": [model.opacity_logits], "lr": 0.030},
            {"params": [model.color_logits], "lr": 0.015},
        ]
    )
    qat_sched = torch.optim.lr_scheduler.CosineAnnealingLR(qat_opt, T_max=max(1, args.steps_qat), eta_min=5e-5)

    for step in range(args.steps_qat):
        if ptr >= n_train:
            order_buf = rng.permutation(n_train)
            ptr = 0
        vi = int(order_buf[ptr])
        ptr += 1

        yaw_idx, pitch_idx = train_angles[vi]
        gt = train_imgs_t[vi]
        pred = model.render(yaw_idx, pitch_idx, quantize=True, palette_rgb=pal_rgb_t, chunk_size=256)

        l1 = F.l1_loss(pred, gt)
        ssim_loss = 1.0 - ssim_torch(pred, gt)
        op = torch.sigmoid(model.opacity_logits)
        op_push = (op * (1.0 - op)).mean() + 0.008 * F.relu(0.92 - op).mean()
        rad = torch.exp(model.log_radius)
        loss = 0.8 * l1 + 0.2 * ssim_loss + 0.018 * op_push + 0.005 * F.relu(rad - 0.135).mean()

        qat_opt.zero_grad(set_to_none=True)
        loss.backward()
        qat_opt.step()
        qat_sched.step()

        if (step + 1) % 100 == 0 or step == args.steps_qat - 1:
            print(f"  [QAT  {step+1:4d}/{args.steps_qat}] loss={loss.item():.4f} l1={l1.item():.4f} ({time.time()-t0:.1f}s)", flush=True)

    # Refresh 208-color palette post-QAT
    with torch.no_grad():
        _, rad_now, op_now, col_now = model.get_params(quantize=False)
        wts_np = (op_now * rad_now * rad_now).cpu().numpy()
        cols_np = col_now.cpu().numpy()
    pal_bgr555, splat_pal_rgb_np = build_optimal_palette_bgr555(cols_np, wts_np, BG_RGB, n_colors=args.n_colors, seed=42)
    pal_bgr555 = pad_pal_256(pal_bgr555)

    # Calibrate fmult-floor compensation + Bayer opacity gamma on 8 train views
    cal_indices = list(range(0, len(train_angles), max(1, len(train_angles) // 8)))[:8]
    cal_angles = [train_angles[i] for i in cal_indices]
    cal_imgs = train_imgs_t[cal_indices]
    best_cal = (1.0, 0.25, 0.45)
    best_psnr = -1.0
    for r_add in (0.0, 0.25, 0.5, 0.85):
        for op_gam in (0.25, 0.45, 0.65, 0.85):
            cand = export_model_to_scene(
                model, "DAMAGED HELMET", BG_RGB, pal_bgr555, splat_pal_rgb_np,
                radius_mul=1.0, radius_add_px=r_add, opacity_gamma=op_gam,
            )
            m_cal = evaluate_snes_fixed_point(cand, cal_angles, cal_imgs, device)
            if m_cal["psnr_db"] > best_psnr:
                best_psnr = m_cal["psnr_db"]
                best_cal = (1.0, r_add, op_gam)

    snes_scene = export_model_to_scene(
        model, "DAMAGED HELMET", BG_RGB, pal_bgr555, splat_pal_rgb_np,
        radius_mul=best_cal[0], radius_add_px=best_cal[1], opacity_gamma=best_cal[2],
    )
    snes_m = evaluate_snes_fixed_point(snes_scene, test_angles, test_imgs_t, device)
    print(
        f"  [SNES-QAT] PSNR={snes_m['psnr_db']:.2f} dB SSIM={snes_m['ssim']:.4f} "
        f"splats={len(snes_scene.splats)} cal={best_cal} total={time.time()-t0:.1f}s",
        flush=True,
    )

    pkl_path = args.out_dir / "helmet_qat_scene.pkl"
    with open(pkl_path, "wb") as f:
        pickle.dump({"scene": snes_scene, "n_colors": args.n_colors, "metrics": {"fp32": fp32_m, "snes_qat": snes_m}}, f)
    print(f"Saved trained SNES scene: {pkl_path}")

    # Render 3x4 comparison sheet (GT | FP32 | SNES Mode 3 QAT) on 4 held-out test views
    pick = [0, 4, 8, 12]
    rows = []
    for ti in pick:
        y, p = test_angles[ti]
        gt_u8 = (test_imgs[ti].numpy() * 255.0).clip(0, 255).round().astype(np.uint8)
        with torch.no_grad():
            fp_u8 = (model.render(y, p, quantize=False).cpu().numpy() * 255.0).clip(0, 255).round().astype(np.uint8)
        sn_u8 = render_scene_rgb(snes_scene, y, p)
        rows.append(np.concatenate([gt_u8, fp_u8, sn_u8], axis=1))
    comp = np.concatenate(rows, axis=0)
    comp_path = args.out_dir / "helmet_comparison.png"
    Image.fromarray(comp, mode="RGB").save(comp_path)
    print(f"Saved comparison sheet: {comp_path} ({comp.shape[1]}x{comp.shape[0]})")


if __name__ == "__main__":
    main()
