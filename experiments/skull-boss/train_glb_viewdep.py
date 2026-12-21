#!/usr/bin/env python3
"""
Generic multi-node glTF-Binary (.glb) PBR + Iridescent/Clearcoat renderer,
3DGS + Smooth-STE Bayer-QAT trainer (560 splats), and 32-bin View-Dependent
SNES SH-Palette solver.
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

ROOT = Path(__file__).resolve().parent
ML_DIR = ROOT.parents[1] / "snes/gaussian-splats" / "ml"
if str(ML_DIR) not in sys.path:
    sys.path.insert(0, str(ML_DIR))

from dataset import build_camera_orbit
from ref_render import (
    CAM_DIST,
    FOCAL_PX,
    HEIGHT,
    WIDTH,
    Scene,
    Splat,
    bgr555_to_rgb888,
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
    return gltf, data[boff + 8 : boff + 8 + blen]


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
    arr = arr.reshape((count, cnt)) if cnt > 1 else arr.reshape((count,))
    if acc.get("normalized"):
        if dtype == np.uint8:
            arr = arr.astype(np.float32) / 255.0
        elif dtype == np.uint16:
            arr = arr.astype(np.float32) / 65535.0
    return arr


def _read_image_rgba(gltf: dict, bin_data: bytes, tex_idx: int) -> np.ndarray:
    img_idx = gltf["textures"][tex_idx]["source"]
    img_info = gltf["images"][img_idx]
    bv = gltf["bufferViews"][img_info["bufferView"]]
    off = bv.get("byteOffset", 0)
    raw = bin_data[off : off + bv["byteLength"]]
    return np.asarray(Image.open(io.BytesIO(raw)).convert("RGBA"), dtype=np.uint8)


def _quat_to_mat4(q) -> np.ndarray:
    x, y, z, w = q
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / n, y / n, z / n, w / n
    M = np.eye(4, dtype=np.float64)
    M[0, :3] = [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)]
    M[1, :3] = [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)]
    M[2, :3] = [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]
    return M


def _node_local_mat(node: dict) -> np.ndarray:
    if "matrix" in node:
        return np.array(node["matrix"], dtype=np.float64).reshape(4, 4).T
    T = np.eye(4, dtype=np.float64)
    T[:3, 3] = node.get("translation", [0, 0, 0])
    R = _quat_to_mat4(node.get("rotation", [0, 0, 0, 1]))
    s = node.get("scale", [1, 1, 1])
    S = np.diag([s[0], s[1], s[2], 1.0])
    return T @ R @ S


def rotation_matrix_np(yaw_rad: float, pitch_rad: float) -> np.ndarray:
    sy, cy = math.sin(yaw_rad), math.cos(yaw_rad)
    sp, cp = math.sin(pitch_rad), math.cos(pitch_rad)
    return np.array(
        [[cy, 0.0, sy], [sp * sy, cp, -sp * cy], [-cp * sy, sp, cp * cy]],
        dtype=np.float32,
    )


def load_glb_parts(
    glb_path: Path,
    yaw_deg: float = 0.0,
    target_ext: float = 1.82,
    skip_mats: Tuple[str, ...] = ("cloth", "backdrop", "floor", "ground", "shadow"),
    dragon_style: bool = False,
):
    gltf, bin_data = _read_glb(glb_path)
    nodes = gltf.get("nodes", [])
    mats = gltf.get("materials", [])
    parent: Dict[int, int] = {}
    for pi, n in enumerate(nodes):
        for ci in n.get("children", []):
            parent[ci] = pi

    world_mats: Dict[int, np.ndarray] = {}

    def get_world(ni: int) -> np.ndarray:
        if ni in world_mats:
            return world_mats[ni]
        M = _node_local_mat(nodes[ni])
        if ni in parent:
            M = get_world(parent[ni]) @ M
        world_mats[ni] = M
        return M

    tex_cache: Dict[int, np.ndarray] = {}
    white_tex = np.full((2, 2, 4), 255, dtype=np.uint8)
    raw_parts = []

    for ni, node in enumerate(nodes):
        if "mesh" not in node:
            continue
        M = get_world(ni)
        M3 = M[:3, :3]
        try:
            N3 = np.linalg.inv(M3).T
        except np.linalg.LinAlgError:
            N3 = M3
        mesh = gltf["meshes"][node["mesh"]]
        for prim in mesh["primitives"]:
            if prim.get("mode", 4) != 4:
                continue
            mat_idx = prim.get("material", None)
            mat = mats[mat_idx] if mat_idx is not None and mat_idx < len(mats) else {}
            mname = (mat.get("name") or "").lower()
            if any(k in mname for k in skip_mats):
                continue

            attrs = prim["attributes"]
            pos = _read_accessor(gltf, bin_data, attrs["POSITION"]).astype(np.float64)
            pos_w = (pos @ M3.T) + M[:3, 3]
            if "NORMAL" in attrs:
                nrm = _read_accessor(gltf, bin_data, attrs["NORMAL"]).astype(np.float64)
                nrm_w = nrm @ N3.T
            else:
                nrm_w = np.tile(np.array([[0.0, 1.0, 0.0]]), (len(pos), 1))
            nrm_w /= np.maximum(np.linalg.norm(nrm_w, axis=1, keepdims=True), 1e-6)

            if "TEXCOORD_0" in attrs:
                uv = _read_accessor(gltf, bin_data, attrs["TEXCOORD_0"]).astype(np.float32)
            else:
                uv = np.zeros((len(pos), 2), dtype=np.float32)

            if "indices" in prim:
                idx = _read_accessor(gltf, bin_data, prim["indices"]).astype(np.int64)
            else:
                idx = np.arange(len(pos), dtype=np.int64)

            pbr = mat.get("pbrMetallicRoughness", {})
            bf = np.array(pbr.get("baseColorFactor", [1.0, 1.0, 1.0, 1.0]), dtype=np.float32)
            met = float(pbr.get("metallicFactor", 0.25))
            rough = float(pbr.get("roughnessFactor", 0.35))
            em = np.array(mat.get("emissiveFactor", [0.0, 0.0, 0.0]), dtype=np.float32)
            exts = mat.get("extensions", {})
            if "KHR_materials_emissive_strength" in exts:
                em *= float(exts["KHR_materials_emissive_strength"].get("emissiveStrength", 1.0))
            irid = 1.0 if "KHR_materials_iridescence" in exts else 0.0
            clearcoat = float(exts.get("KHR_materials_clearcoat", {}).get("clearcoatFactor", 0.0))

            if dragon_style:
                # Rich imperial emerald-jade + gold iridescence so Stanford Dragon pops on SNES!
                bf = np.array([0.04, 0.78, 0.34, 1.0], dtype=np.float32)
                met = 0.38
                rough = 0.22
                clearcoat = 0.65
                irid = 0.90
            elif "car_paint" in mname or "body" in mname or "paint" in mname or clearcoat > 0.2:
                # Vivid Ferrari-crimson clearcoat on car body panels for crisp silhouette & reflection sweep!
                bf = np.array([0.92, 0.08, 0.12, 1.0], dtype=np.float32)
                met = 0.45
                rough = 0.18
                clearcoat = 0.85

            if "baseColorTexture" in pbr and not dragon_style:
                ti = pbr["baseColorTexture"]["index"]
                if ti not in tex_cache:
                    tex_cache[ti] = _read_image_rgba(gltf, bin_data, ti)
                tex_rgba = tex_cache[ti]
            else:
                tex_rgba = white_tex

            raw_parts.append(
                (
                    pos_w[idx].astype(np.float32),
                    nrm_w[idx].astype(np.float32),
                    uv[idx].astype(np.float32),
                    tex_rgba,
                    bf,
                    (met, rough, clearcoat, irid),
                    em,
                )
            )

    ang = math.radians(yaw_deg)
    ca, sa = math.cos(ang), math.sin(ang)
    Ry = np.array([[ca, 0.0, sa], [0.0, 1.0, 0.0], [-sa, 0.0, ca]], dtype=np.float32)

    all_v = np.concatenate([p[0] @ Ry.T for p in raw_parts], axis=0)
    vmin, vmax = all_v.min(axis=0), all_v.max(axis=0)
    center = 0.5 * (vmin + vmax)
    ext = vmax - vmin
    scale = target_ext / float(ext.max())

    norm_parts = []
    for v_tri, n_tri, uv_tri, tex_rgba, bf, mrci, em in raw_parts:
        v_n = (((v_tri @ Ry.T) - center) * scale).astype(np.float32)
        n_n = n_tri @ Ry.T
        n_n /= np.maximum(np.linalg.norm(n_n, axis=1, keepdims=True), 1e-6)
        norm_parts.append((v_n, n_n.astype(np.float32), uv_tri, tex_rgba, bf, mrci, em))

    total_tris = sum(len(p[0]) // 3 for p in norm_parts)
    print(f"Loaded {glb_path.name}: {len(norm_parts)} parts, {total_tris} tris, norm_ext={np.round(ext * scale, 3)}")
    return norm_parts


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

uniform sampler2D u_tex;
uniform vec4 u_base_factor;
uniform vec4 u_mrci;       // x=metallic, y=roughness, z=clearcoat, w=iridescence
uniform vec3 u_emissive;
uniform vec3 u_cam_pos;

layout(location = 0) out vec4 f_color;
layout(location = 1) out vec4 f_wpos;

// Vivid high-contrast showroom HDRI with sharp light strips for unmistakable view-dependent reflections!
vec3 sample_env(vec3 dir, float rough) {
    vec3 d = normalize(dir);
    float y = d.y;
    vec3 sky_top = vec3(0.55, 0.65, 0.85);
    vec3 sky_mid = vec3(0.10, 0.12, 0.20);
    vec3 gnd_col = vec3(0.22, 0.06, 0.08);
    vec3 env = y >= 0.0
        ? mix(sky_mid, sky_top, pow(clamp(y, 0.0, 1.0), 0.85))
        : mix(sky_mid * 0.5, gnd_col, pow(clamp(-y, 0.0, 1.0), 0.75));

    float sharp = mix(48.0, 4.0, rough * rough);
    float strip1 = pow(max(dot(d, normalize(vec3(-0.35, 0.75, -0.56))), 0.0), sharp);
    float strip2 = pow(max(dot(d, normalize(vec3(0.72, 0.35, -0.60))), 0.0), sharp * 0.65);
    float strip3 = pow(max(dot(d, normalize(vec3(-0.20, 0.50, 0.84))), 0.0), sharp * 0.55);
    env += vec3(2.20, 2.00, 1.65) * strip1
         + vec3(0.55, 1.35, 2.00) * strip2
         + vec3(1.85, 0.65, 0.35) * strip3;
    return env;
}

// View-dependent thin-film iridescence rainbow shift
vec3 irid_tint(float NdotV) {
    float t = clamp(1.0 - NdotV, 0.0, 1.0);
    vec3 c1 = vec3(0.20, 0.95, 0.55); // emerald core
    vec3 c2 = vec3(1.00, 0.80, 0.18); // gold mid-angle
    vec3 c3 = vec3(0.25, 0.85, 1.00); // cyan grazing Fresnel rim!
    return t < 0.5 ? mix(c1, c2, t * 2.0) : mix(c2, c3, (t - 0.5) * 2.0);
}

void main() {
    vec4 tex = texture(u_tex, v_uv);
    vec3 base_srgb = clamp(tex.rgb * u_base_factor.rgb, 0.0, 1.0);
    // Keep very dark car panels readable against obsidian background
    vec3 albedo = pow(max(base_srgb, vec3(0.035)), vec3(2.0));

    float metallic = clamp(u_mrci.x, 0.0, 1.0);
    float roughness = clamp(u_mrci.y, 0.08, 0.92);
    float clearcoat = clamp(u_mrci.z, 0.0, 1.0);
    float irid = clamp(u_mrci.w, 0.0, 1.0);

    vec3 N = normalize(v_world_norm);
    if (!gl_FrontFacing) N = -N;
    vec3 V = normalize(u_cam_pos - v_world_pos);
    float NdotV = max(dot(N, V), 0.001);

    vec3 F0 = mix(vec3(0.06), albedo, metallic);
    if (irid > 0.05) {
        F0 = mix(F0, irid_tint(NdotV), irid * 0.75);
    }
    vec3 F = F0 + (max(vec3(1.0 - roughness), F0) - F0) * pow(1.0 - NdotV, 4.0);

    vec3 R = reflect(-V, N);
    vec3 env_spec = sample_env(R, roughness);
    vec3 env_diff = sample_env(N, 0.90);

    vec3 kD = (1.0 - F) * (1.0 - metallic);
    vec3 col = kD * albedo * env_diff * 0.58 + F * env_spec * 0.48;

    // Clearcoat crisp sharp showroom glint (controlled so vivid paint/jade color stays saturated!)
    if (clearcoat > 0.05) {
        float Fc = 0.04 + 0.85 * pow(1.0 - NdotV, 4.5);
        col += clearcoat * Fc * sample_env(R, 0.10) * 0.42;
    }

    // 3-point direct key/fill/rim lights
    vec3 L1 = normalize(vec3(-0.40, 0.70, -0.59));
    vec3 L2 = normalize(vec3(0.68, 0.25, -0.68));
    vec3 L3 = normalize(vec3(0.10, 0.45, 0.89));
    float spec_exp = mix(64.0, 8.0, roughness);
    float s1 = pow(max(dot(N, normalize(L1 + V)), 0.0), spec_exp);
    float s2 = pow(max(dot(N, normalize(L2 + V)), 0.0), spec_exp * 0.7);
    col += (kD * albedo * max(dot(N, L1), 0.0) * 0.95 + F * s1 * 1.15) * vec3(1.08, 1.02, 0.94);
    col += (kD * albedo * max(dot(N, L2), 0.0) * 0.45 + F * s2 * 0.65) * vec3(0.65, 0.85, 1.15);
    col += (kD * albedo * max(dot(N, L3), 0.0) * 0.55) * vec3(1.15, 0.72, 0.48);

    // Emissive (headlights / taillights!)
    col += u_emissive * 1.8;

    // Filmic tonemap + sRGB + vivid SNES saturation boost
    col = (col * (2.51 * col + 0.03)) / (col * (2.43 * col + 0.59) + 0.14);
    col = pow(clamp(col, 0.0, 1.0), vec3(1.0 / 2.2));
    float luma = dot(col, vec3(0.299, 0.587, 0.114));
    col = clamp(mix(vec3(luma), col, 1.25), 0.0, 1.0);

    f_color = vec4(col, 1.0);
    f_wpos = vec4(v_world_pos, 1.0);
}
"""


class MultiMeshRenderer:
    def __init__(self, parts, width=WIDTH, height=HEIGHT, supersample=2):
        self.width = width
        self.height = height
        self.ss = supersample
        self.W = width * supersample
        self.H = height * supersample

        self.ctx = moderngl.create_standalone_context()
        self.ctx.enable(moderngl.DEPTH_TEST)
        self.prog = self.ctx.program(vertex_shader=VERT_SRC, fragment_shader=FRAG_SRC)

        self.col_tex = self.ctx.texture((self.W, self.H), 4, dtype="f4")
        self.pos_tex = self.ctx.texture((self.W, self.H), 4, dtype="f4")
        self.depth_rb = self.ctx.depth_renderbuffer((self.W, self.H))
        self.fbo = self.ctx.framebuffer(color_attachments=[self.col_tex, self.pos_tex], depth_attachment=self.depth_rb)

        self.gpu_parts = []
        for v_tri, n_tri, uv_tri, tex_rgba, bf, mrci, em in parts:
            data = np.concatenate([v_tri, n_tri, uv_tri], axis=1).astype(np.float32)
            vbo = self.ctx.buffer(data.tobytes())
            vao = self.ctx.simple_vertex_array(self.prog, vbo, "in_pos", "in_norm", "in_uv")
            th, tw, _ = tex_rgba.shape
            t = self.ctx.texture((tw, th), 4, tex_rgba.tobytes())
            t.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
            t.build_mipmaps()
            t.repeat_x = True
            t.repeat_y = True
            self.gpu_parts.append((vao, t, bf, mrci, em))

        f_px = float(FOCAL_PX) * supersample
        self.cam_dist = CAM_DIST / 8192.0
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
        for vao, t, bf, mrci, em in self.gpu_parts:
            t.use(0)
            self.prog["u_tex"].value = 0
            self.prog["u_base_factor"].value = tuple(bf.tolist())
            self.prog["u_mrci"].value = tuple(float(x) for x in mrci)
            self.prog["u_emissive"].value = tuple(em.tolist())
            vao.render(moderngl.TRIANGLES)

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


def pad_pal_256(pal_555: List[int]) -> List[int]:
    return (pal_555 + [0] * 256)[:256]


def init_stratified(sfm_pts: torch.Tensor, sfm_cols: torch.Tensor, num_splats: int, seed: int = 42):
    rng = np.random.default_rng(seed)
    pts_np = sfm_pts.cpu().numpy()
    cols_np = sfm_cols.cpu().numpy()
    vox = np.floor((pts_np + 1.5) / 0.032).astype(np.int32)
    keys = (vox[:, 0].astype(np.int64) << 32) | (vox[:, 1].astype(np.int64) << 16) | vox[:, 2].astype(np.int64)
    perm = rng.permutation(len(keys))
    _, uniq_idx = np.unique(keys[perm], return_index=True)
    u_pts = pts_np[perm][uniq_idx]
    u_cols = cols_np[perm][uniq_idx]
    chosen = rng.choice(len(u_pts), size=num_splats, replace=len(u_pts) < num_splats)
    pts = np.clip(u_pts[chosen] + rng.normal(0.0, 0.006, size=(num_splats, 3)), -0.97, 0.97).astype(np.float32)
    cols = u_cols[chosen].astype(np.float32)
    return torch.from_numpy(pts).to(sfm_pts.device), torch.from_numpy(cols).to(sfm_cols.device)


def solve_viewdep_palettes(base_scene: Scene, renderer: MultiMeshRenderer, n_bins: int = 32, n_colors: int = 208):
    rng = np.random.default_rng(42)
    n = len(base_scene.splats)
    feats = np.zeros((n, 6), dtype=np.float32)
    for i, sp in enumerate(base_scene.splats):
        r, g, b = bgr555_to_rgb888(int(base_scene.palette[int(sp.color_idx)]))
        feats[i, 0:3] = np.array([r, g, b], dtype=np.float32) / 255.0 * 1.35
        feats[i, 3:6] = np.array([sp.x, sp.y, sp.z], dtype=np.float32) / 8192.0 * 1.15

    centers = np.zeros((n_colors, 6), dtype=np.float32)
    centers[0] = feats[rng.integers(0, n)]
    min_d2 = np.sum((feats - centers[0]) ** 2, axis=1)
    for ci in range(1, n_colors):
        s = float(min_d2.sum())
        centers[ci] = feats[rng.choice(n, p=min_d2 / s)] if s > 1e-12 else feats[rng.integers(0, n)]
        min_d2 = np.minimum(min_d2, np.sum((feats - centers[ci]) ** 2, axis=1))
    assign = np.zeros(n, dtype=np.int32)
    for _ in range(25):
        assign = np.argmin(np.sum((feats[:, None, :] - centers[None, :, :]) ** 2, axis=2), axis=1)
        for ci in range(n_colors):
            m = assign == ci
            if np.any(m):
                centers[ci] = feats[m].mean(axis=0)

    new_splats = [
        Splat(sp.x, sp.y, sp.z, sp.radius_q13, 4 + int(assign[i]), sp.opacity_q6, sp.flags)
        for i, sp in enumerate(base_scene.splats)
    ]
    fallback_rgb = np.zeros((n_colors, 3), dtype=np.float32)
    for ci in range(n_colors):
        idxs = np.where(assign == ci)[0]
        if len(idxs) > 0:
            fallback_rgb[ci] = np.mean(
                [bgr555_to_rgb888(int(base_scene.palette[int(base_scene.splats[j].color_idx)])) for j in idxs], axis=0
            ) / 255.0

    probe = Scene("VD", base_scene.bg_rgb555, list(base_scene.palette), new_splats)
    gt_views, idx_maps = [], []
    for b in range(n_bins):
        y = b * (256 // n_bins)
        img_ds, _, _, _ = renderer.render_view(y, 4)
        gt_views.append(img_ds)
        imap, _ = render_scene_rgb(probe, y, 4)
        idx_maps.append(np.asarray(imap, dtype=np.int32))

    pal_rgb = np.zeros((n_bins, n_colors, 3), dtype=np.float32)
    vis_cnt = np.zeros((n_bins, n_colors), dtype=np.float32)
    for b in range(n_bins):
        gt, imap = gt_views[b], idx_maps[b]
        for ci in range(n_colors):
            m = imap == (4 + ci)
            cnt = int(m.sum())
            if cnt > 0:
                pal_rgb[b, ci] = gt[m].mean(axis=0)
                vis_cnt[b, ci] = float(cnt)

    for ci in range(n_colors):
        seen = np.where(vis_cnt[:, ci] > 0)[0]
        if len(seen) == 0:
            pal_rgb[:, ci] = fallback_rgb[ci]
            continue
        for b in range(n_bins):
            if vis_cnt[b, ci] == 0:
                dists = np.minimum(np.abs(seen - b), n_bins - np.abs(seen - b))
                pal_rgb[b, ci] = pal_rgb[seen[int(np.argmin(dists))], ci]

    pal_smooth = np.zeros_like(pal_rgb)
    for b in range(n_bins):
        pal_smooth[b] = 0.18 * pal_rgb[(b - 1) % n_bins] + 0.64 * pal_rgb[b] + 0.18 * pal_rgb[(b + 1) % n_bins]

    pal_bins_555 = np.zeros((n_bins, n_colors), dtype=np.uint16)
    for b in range(n_bins):
        for ci in range(n_colors):
            r8, g8, b8 = (np.clip(pal_smooth[b, ci], 0.0, 1.0) * 255.0).round().astype(int)
            pal_bins_555[b, ci] = rgb888_to_bgr555(int(r8), int(g8), int(b8))

    def psnr_u8(a, b):
        mse = float(np.mean((a.astype(np.float32) - b.astype(np.float32)) ** 2))
        return 60.0 if mse <= 1e-9 else 10.0 * math.log10((255.0 * 255.0) / mse)

    p_sh0, p_vd = [], []
    for b in range(n_bins):
        y = b * (256 // n_bins)
        gt_u8 = (np.clip(gt_views[b], 0.0, 1.0) * 255.0).round().astype(np.uint8)
        _, rgb0 = render_scene_rgb(base_scene, y, 4)
        p_sh0.append(psnr_u8(np.asarray(rgb0, dtype=np.uint8), gt_u8))
        pf = list(base_scene.palette[:4]) + [int(x) for x in pal_bins_555[b]] + [0] * (252 - n_colors)
        _, rgbv = render_scene_rgb(Scene("VD", base_scene.bg_rgb555, pf, new_splats), y, 4)
        p_vd.append(psnr_u8(np.asarray(rgbv, dtype=np.uint8), gt_u8))

    return new_splats, pal_bins_555, gt_views, float(np.mean(p_sh0)), float(np.mean(p_vd))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glb", type=Path, required=True)
    ap.add_argument("--slug", type=str, required=True)
    ap.add_argument("--out-dir", type=Path, default=ROOT / "out")
    ap.add_argument("--yaw-deg", type=float, default=0.0)
    ap.add_argument("--dragon-style", action="store_true")
    ap.add_argument("--num-splats", type=int, default=560)
    ap.add_argument("--steps-fp32", type=int, default=650)
    ap.add_argument("--steps-qat", type=int, default=300)
    ap.add_argument("--preview-only", action="store_true")
    args = ap.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    parts = load_glb_parts(args.glb, yaw_deg=args.yaw_deg, dragon_style=args.dragon_style)
    renderer = MultiMeshRenderer(parts, supersample=2)

    try:
        prev_tiles = []
        for y, p in [(0, 6), (32, 8), (64, 6), (128, 6)]:
            _, rgb_hi, _, _ = renderer.render_view(y, p)
            prev_tiles.append((np.clip(rgb_hi, 0.0, 1.0) * 255.0).round().astype(np.uint8))
        prev_path = args.out_dir / f"{args.slug}_gt_4view.png"
        Image.fromarray(np.concatenate(prev_tiles, axis=1), mode="RGB").save(prev_path)
        print(f"Saved 4-view PBR preview: {prev_path}")
        if args.preview_only:
            return

        train_angles, test_angles = build_camera_orbit(48, 16)
        train_imgs, all_pts, all_cols = [], [], []
        for y, p in train_angles:
            img_ds, _, pts, cols = renderer.render_view(y, p)
            train_imgs.append(torch.from_numpy(img_ds))
            all_pts.append(torch.from_numpy(pts))
            all_cols.append(torch.from_numpy(cols))
        test_imgs = [torch.from_numpy(renderer.render_view(y, p)[0]) for y, p in test_angles]

        device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
        print(f"Training {args.slug} 3DGS on {device}: {args.num_splats} splats", flush=True)
        train_t = torch.stack(train_imgs, dim=0).to(device)
        test_t = torch.stack(test_imgs, dim=0).to(device)
        sfm_pts = torch.cat(all_pts, dim=0).to(device)
        sfm_cols = torch.cat(all_cols, dim=0).to(device)

        t0 = time.time()
        init_rad = float(np.clip(0.088 * math.sqrt(512.0 / args.num_splats), 0.036, 0.135))
        init_pts, init_cols = init_stratified(sfm_pts, sfm_cols, args.num_splats, seed=42)
        model = GaussianSplatModel(init_pts, init_cols, BG_RGB, anisotropic=False, init_radius=init_rad).to(device)

        opt = torch.optim.Adam(
            [
                {"params": [model.means], "lr": 0.008},
                {"params": [model.log_radius], "lr": 0.025},
                {"params": [model.opacity_logits], "lr": 0.045},
                {"params": [model.color_logits], "lr": 0.035},
            ]
        )
        sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.steps_fp32, eta_min=1e-4)
        rng = np.random.default_rng(42)
        order, ptr = rng.permutation(len(train_angles)), 0

        for step in range(args.steps_fp32):
            if ptr >= len(train_angles):
                order, ptr = rng.permutation(len(train_angles)), 0
            vi = int(order[ptr]); ptr += 1
            y, p = train_angles[vi]
            pred = model.render(y, p, quantize=False, chunk_size=256)
            rad = torch.exp(model.log_radius)
            loss = 0.8 * F.l1_loss(pred, train_t[vi]) + 0.2 * (1.0 - ssim_torch(pred, train_t[vi])) + 0.005 * F.relu(rad - 0.135).mean()
            opt.zero_grad(set_to_none=True); loss.backward(); opt.step(); sched.step()
            if step in (args.steps_fp32 // 3, (2 * args.steps_fp32) // 3):
                with torch.no_grad():
                    op = torch.sigmoid(model.opacity_logits)
                    rad = torch.exp(model.log_radius)
                    dead = op < 0.08
                    nd = int(dead.sum().item())
                    if nd > 0:
                        sc = op * rad; sc[dead] = -1.0
                        top = torch.topk(sc, min(nd, args.num_splats - nd)).indices
                        di = torch.nonzero(dead, as_tuple=False).squeeze(1)[: top.shape[0]]
                        model.means.data[di] = (model.means.data[top] + torch.randn((top.shape[0], 3), device=device) * rad[top, None] * 0.35).clamp(-0.97, 0.97)
                        model.log_radius.data[di] = model.log_radius.data[top] - math.log(1.35)
                        model.log_radius.data[top] -= math.log(1.25)
                        model.opacity_logits.data[di] = 1.0
                        model.color_logits.data[di] = model.color_logits.data[top]

        fp_m = evaluate_model(model, test_angles, test_t, quantize=False)
        print(f"  [{args.slug} FP32] PSNR={fp_m['psnr_db']:.2f} dB ({time.time()-t0:.1f}s)", flush=True)

        with torch.no_grad():
            _, r_n, o_n, c_n = model.get_params(quantize=False)
            pal_555, pal_rgb_np = build_optimal_palette_bgr555(c_n.cpu().numpy(), (o_n * r_n * r_n).cpu().numpy(), BG_RGB, n_colors=208, seed=42)
        pal_555 = pad_pal_256(pal_555)
        pal_t = torch.from_numpy(pal_rgb_np).to(device)

        qopt = torch.optim.Adam(
            [
                {"params": [model.means], "lr": 0.0025},
                {"params": [model.log_radius], "lr": 0.010},
                {"params": [model.opacity_logits], "lr": 0.030},
                {"params": [model.color_logits], "lr": 0.015},
            ]
        )
        qsch = torch.optim.lr_scheduler.CosineAnnealingLR(qopt, T_max=max(1, args.steps_qat), eta_min=5e-5)
        for step in range(args.steps_qat):
            if ptr >= len(train_angles):
                order, ptr = rng.permutation(len(train_angles)), 0
            vi = int(order[ptr]); ptr += 1
            y, p = train_angles[vi]
            pred = model.render(y, p, quantize=True, palette_rgb=pal_t, chunk_size=256)
            op = torch.sigmoid(model.opacity_logits); rad = torch.exp(model.log_radius)
            op_push = (op * (1.0 - op)).mean() + 0.008 * F.relu(0.92 - op).mean()
            loss = 0.8 * F.l1_loss(pred, train_t[vi]) + 0.2 * (1.0 - ssim_torch(pred, train_t[vi])) + 0.018 * op_push + 0.005 * F.relu(rad - 0.135).mean()
            qopt.zero_grad(set_to_none=True); loss.backward(); qopt.step(); qsch.step()

        with torch.no_grad():
            _, r_n, o_n, c_n = model.get_params(quantize=False)
            pal_555, pal_rgb_np = build_optimal_palette_bgr555(c_n.cpu().numpy(), (o_n * r_n * r_n).cpu().numpy(), BG_RGB, n_colors=208, seed=42)
        pal_555 = pad_pal_256(pal_555)

        cal_idx = list(range(0, len(train_angles), max(1, len(train_angles) // 8)))[:8]
        best_cal, best_psnr = (1.0, 0.25, 0.45), -1.0
        for r_add in (0.0, 0.25, 0.5):
            for op_gam in (0.25, 0.45, 0.65):
                cand = export_model_to_scene(model, args.slug.upper(), BG_RGB, pal_555, pal_rgb_np, 1.0, r_add, op_gam)
                mc = evaluate_snes_fixed_point(cand, [train_angles[i] for i in cal_idx], train_t[cal_idx], device)
                if mc["psnr_db"] > best_psnr:
                    best_psnr, best_cal = mc["psnr_db"], (1.0, r_add, op_gam)
        snes_scene = export_model_to_scene(model, args.slug.upper(), BG_RGB, pal_555, pal_rgb_np, *best_cal)

        # Solve 32-bin View-Dependent SH-Palettes!
        vd_splats, pal_bins_555, gt_views, p_sh0, p_vd = solve_viewdep_palettes(snes_scene, renderer, 32, 208)
        print(
            f"  [{args.slug} DONE in {time.time()-t0:.1f}s] Static SH-0 = {p_sh0:.2f} dB -> "
            f"View-Dep 32-bin = {p_vd:.2f} dB (+{p_vd - p_sh0:.2f} dB!)",
            flush=True,
        )

        out_pkl = args.out_dir / f"{args.slug}_viewdep.pkl"
        with open(out_pkl, "wb") as f:
            pickle.dump(
                {
                    "splats": vd_splats,
                    "pal_bins_555": pal_bins_555,
                    "n_bins": 32,
                    "n_colors": 208,
                    "bg_rgb555": snes_scene.bg_rgb555,
                    "psnr_sh0": p_sh0,
                    "psnr_vd": p_vd,
                },
                f,
            )

        # Save 5-angle reflection sweep (GT | Static SH-0 | View-Dep 32-bin)
        pick = [0, 4, 8, 12, 16]
        r_gt, r_0, r_v = [], [], []
        for b in pick:
            y = b * 8
            r_gt.append((np.clip(gt_views[b], 0.0, 1.0) * 255.0).round().astype(np.uint8))
            _, rgb0 = render_scene_rgb(snes_scene, y, 4)
            r_0.append(np.asarray(rgb0, dtype=np.uint8))
            pf = list(snes_scene.palette[:4]) + [int(x) for x in pal_bins_555[b]] + [0] * 44
            _, rgbv = render_scene_rgb(Scene("VD", snes_scene.bg_rgb555, pf, vd_splats), y, 4)
            r_v.append(np.asarray(rgbv, dtype=np.uint8))
        comp = np.concatenate([np.concatenate(r_gt, axis=1), np.concatenate(r_0, axis=1), np.concatenate(r_v, axis=1)], axis=0)
        comp_path = args.out_dir / f"{args.slug}_viewdep_compare.png"
        Image.fromarray(comp, mode="RGB").save(comp_path)
        print(f"Saved {comp_path} ({comp.shape[1]}x{comp.shape[0]})")
    finally:
        renderer.release()


if __name__ == "__main__":
    main()
