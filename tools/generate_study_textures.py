#!/usr/bin/env python3
"""Generate seamless procedural PBR textures, minimalist architectural wall art,
and museum-grade high-contrast signage PNGs for the GazeVoice Unity 6 study pavilion.

Outputs:
  - unity_study_project/Assets/StudyScene/Textures/*.png
  - unity_study_project/Assets/StudyScene/Textures/Signs/*.png

Usage:
  "/Users/ghanibhutigogoi/Library/Application Support/GazeVoice/venvs/gaze/bin/python" \
      tools/generate_study_textures.py
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parent.parent
TEX_DIR = REPO_ROOT / "unity_study_project" / "Assets" / "StudyScene" / "Textures"
SIGN_DIR = TEX_DIR / "Signs"

FONT_PRIMARY = "/System/Library/Fonts/Avenir Next.ttc"
FONT_FALLBACK = "/System/Library/Fonts/HelveticaNeue.ttc"

# Verified TTC indices via Pillow ImageFont.getname()
AVENIR_INDICES = {
    "regular": 7,
    "medium": 5,
    "demi": 2,
    "bold": 0,
}
HELVETICA_INDICES = {
    "regular": 0,
    "medium": 10,
    "demi": 10,
    "bold": 1,
}


def load_font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    """Load Avenir Next TTC (verified indices) with HelveticaNeue fallback."""
    if Path(FONT_PRIMARY).exists():
        return ImageFont.truetype(FONT_PRIMARY, size=size, index=AVENIR_INDICES[weight])
    return ImageFont.truetype(FONT_FALLBACK, size=size, index=HELVETICA_INDICES[weight])


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def hex_to_arr(hex_color: str) -> np.ndarray:
    return np.array(hex_to_rgb(hex_color), dtype=np.float32) / 255.0


# ---------------------------------------------------------------------------
# Seamless Periodic Noise & Normal-Map Utilities
# ---------------------------------------------------------------------------

def _quintic(t: np.ndarray) -> np.ndarray:
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)


def periodic_value_noise(
    height: int,
    width: int,
    freq_y: int,
    freq_x: int,
    rng: np.random.Generator,
) -> np.ndarray:
    """Exact seamlessly tileable 2D value noise in [0, 1]."""
    grid = rng.random((freq_y, freq_x), dtype=np.float32)

    ys = np.linspace(0.0, float(freq_y), height, endpoint=False, dtype=np.float32)
    xs = np.linspace(0.0, float(freq_x), width, endpoint=False, dtype=np.float32)

    y0 = np.floor(ys).astype(np.int32) % freq_y
    x0 = np.floor(xs).astype(np.int32) % freq_x
    y1 = (y0 + 1) % freq_y
    x1 = (x0 + 1) % freq_x

    fy = _quintic(ys - np.floor(ys))[:, None]
    fx = _quintic(xs - np.floor(xs))[None, :]

    v00 = grid[np.ix_(y0, x0)]
    v10 = grid[np.ix_(y0, x1)]
    v01 = grid[np.ix_(y1, x0)]
    v11 = grid[np.ix_(y1, x1)]

    top = v00 + (v10 - v00) * fx
    bot = v01 + (v11 - v01) * fx
    return top + (bot - top) * fy


def periodic_fbm(
    size: int,
    base_freq_y: int,
    base_freq_x: int,
    octaves: int = 5,
    persistence: float = 0.5,
    lacunarity: int = 2,
    rng: np.random.Generator | None = None,
    height: int | None = None,
    width: int | None = None,
) -> np.ndarray:
    """Seamless periodic anisotropic fractal Brownian motion normalized to [0, 1]."""
    if rng is None:
        rng = np.random.default_rng(42)
    h = height if height is not None else size
    w = width if width is not None else size

    total = np.zeros((h, w), dtype=np.float32)
    amp = 1.0
    norm = 0.0
    fy = base_freq_y
    fx = base_freq_x

    for _ in range(octaves):
        # Clamp max frequency to half resolution to prevent aliasing while keeping period integer
        cy = max(1, min(fy, h // 2))
        cx = max(1, min(fx, w // 2))
        total += amp * periodic_value_noise(h, w, cy, cx, rng)
        norm += amp
        amp *= persistence
        fy *= lacunarity
        fx *= lacunarity

    total /= max(norm, 1e-6)
    lo, hi = float(total.min()), float(total.max())
    if hi - lo > 1e-6:
        total = (total - lo) / (hi - lo)
    return total


def height_to_normal(height_map: np.ndarray, strength: float = 2.0) -> np.ndarray:
    """Convert a seamless [0, 1] height field to a seamless tangent-space OpenGL normal map.

    Neutral flat pixels encode to RGB (128, 128, 255).
    Uses periodic np.roll so left=right and top=bottom edges match exactly.
    """
    h = height_map.astype(np.float32)

    # Periodic 3x3 Sobel kernels (normalized by 8)
    tl = np.roll(np.roll(h, 1, axis=0), 1, axis=1)
    tc = np.roll(h, 1, axis=0)
    tr = np.roll(np.roll(h, 1, axis=0), -1, axis=1)
    ml = np.roll(h, 1, axis=1)
    mr = np.roll(h, -1, axis=1)
    bl = np.roll(np.roll(h, -1, axis=0), 1, axis=1)
    bc = np.roll(h, -1, axis=0)
    br = np.roll(np.roll(h, -1, axis=0), -1, axis=1)

    gx = ((tr + 2.0 * mr + br) - (tl + 2.0 * ml + bl)) * 0.125
    gy = ((bl + 2.0 * bc + br) - (tl + 2.0 * tc + tr)) * 0.125

    # OpenGL tangent-space convention (+X right, +Y up, +Z out)
    # Rising toward right (gx > 0) -> normal tilts left (nx < 0)
    # Rising toward bottom of image (gy > 0, lower UV.y) -> normal tilts up (ny > 0)
    nx = -gx * strength
    ny = gy * strength
    nz = np.ones_like(h)

    inv_len = 1.0 / np.sqrt(nx * nx + ny * ny + nz * nz + 1e-8)
    nx *= inv_len
    ny *= inv_len
    nz *= inv_len

    rgb = np.stack([nx * 0.5 + 0.5, ny * 0.5 + 0.5, nz * 0.5 + 0.5], axis=-1)
    return np.clip(rgb * 255.0 + 0.5, 0, 255).astype(np.uint8)


def save_rgb(arr: np.ndarray, path: Path) -> None:
    if arr.dtype != np.uint8:
        arr = np.clip(arr * 255.0 + 0.5, 0, 255).astype(np.uint8)
    Image.fromarray(arr, mode="RGB").save(path, format="PNG", optimize=True)


def save_rgba(arr: np.ndarray, path: Path) -> None:
    if arr.dtype != np.uint8:
        arr = np.clip(arr * 255.0 + 0.5, 0, 255).astype(np.uint8)
    Image.fromarray(arr, mode="RGBA").save(path, format="PNG", optimize=True)


def save_metallic_smoothness(
    smoothness_01: np.ndarray,
    path: Path,
    metallic_01: float | np.ndarray = 0.0,
) -> None:
    """Save URP MetallicSmoothness map (RGBA PNG: R=G=B=metallic, A=smoothness)."""
    h, w = smoothness_01.shape
    if isinstance(metallic_01, np.ndarray):
        m = np.clip(metallic_01 * 255.0 + 0.5, 0, 255).astype(np.uint8)
    else:
        val = int(np.clip(metallic_01 * 255.0 + 0.5, 0, 255))
        m = np.full((h, w), val, dtype=np.uint8)
    a = np.clip(smoothness_01 * 255.0 + 0.5, 0, 255).astype(np.uint8)
    rgba = np.stack([m, m, m, a], axis=-1)
    save_rgba(rgba, path)


def dilate_rgb_into_transparent(
    rgb_u8: np.ndarray,
    alpha_u8: np.ndarray,
    alpha_threshold: int = 16,
    max_iters: int = 64,
    fallback_rgb: tuple[int, int, int] = (76, 94, 54),
) -> np.ndarray:
    """Propagate opaque RGB outward into transparent pixels to prevent mipmap halos.

    Pixels with alpha <= alpha_threshold receive averaged RGB from neighboring
    filled pixels iteratively, guaranteeing zero white/gray/black fringes at edges.
    """
    rgb = rgb_u8.astype(np.float32).copy()
    filled = alpha_u8 > alpha_threshold
    if not np.any(filled):
        rgb[:] = np.array(fallback_rgb, dtype=np.float32)
        return np.clip(rgb, 0, 255).astype(np.uint8)

    offsets = [
        (-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
        (-1, -1, 0.7071), (-1, 1, 0.7071), (1, -1, 0.7071), (1, 1, 0.7071),
    ]
    h, w = alpha_u8.shape
    for _ in range(max_iters):
        unfilled = ~filled
        if not np.any(unfilled):
            break
        acc = np.zeros_like(rgb)
        wsum = np.zeros((h, w), dtype=np.float32)
        for dy, dx, wt in offsets:
            s_mask = np.zeros((h, w), dtype=bool)
            s_rgb = np.zeros_like(rgb)
            y0_d, y1_d = max(0, dy), h + min(0, dy)
            x0_d, x1_d = max(0, dx), w + min(0, dx)
            y0_s, y1_s = max(0, -dy), h + min(0, -dy)
            x0_s, x1_s = max(0, -dx), w + min(0, -dx)
            s_mask[y0_d:y1_d, x0_d:x1_d] = filled[y0_s:y1_s, x0_s:x1_s]
            s_rgb[y0_d:y1_d, x0_d:x1_d] = rgb[y0_s:y1_s, x0_s:x1_s]
            active = s_mask & unfilled
            acc += s_rgb * (active * wt)[..., None]
            wsum += active * wt
        newly = unfilled & (wsum > 0.0)
        if not np.any(newly):
            break
        rgb[newly] = acc[newly] / wsum[newly, None]
        filled[newly] = True

    if np.any(~filled):
        rgb[~filled] = np.array(fallback_rgb, dtype=np.float32)
    return np.clip(rgb + 0.5, 0, 255).astype(np.uint8)


def downsample_seamless(img: Image.Image, target_size: int, ss: int = 2) -> Image.Image:
    """Downsample a tileable supersampled image with periodic padding for zero seam drift."""
    pad = 16 * ss
    arr = np.asarray(img)
    if arr.ndim == 2:
        padded = np.pad(arr, ((pad, pad), (pad, pad)), mode="wrap")
    else:
        padded = np.pad(arr, ((pad, pad), (pad, pad), (0, 0)), mode="wrap")
    pad_img = Image.fromarray(padded, mode=img.mode)
    full_w = target_size + (pad * 2) // ss
    resized = pad_img.resize((full_w, full_w), Image.Resampling.LANCZOS)
    off = pad // ss
    return resized.crop((off, off, off + target_size, off + target_size))


def blend_colors(c0: np.ndarray, c1: np.ndarray, t: np.ndarray) -> np.ndarray:
    t3 = np.clip(t, 0.0, 1.0)[..., None]
    return c0 * (1.0 - t3) + c1 * t3


def smoothstep(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - edge0) / (edge1 - edge0 + 1e-8), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def verify_seamless(arr: np.ndarray, name: str) -> tuple[float, float]:
    """Return (edge_jump, interior_step) ratios to confirm tileability."""
    f = arr.astype(np.float32)
    lr_edge = float(np.mean(np.abs(f[:, 0] - f[:, -1])))
    tb_edge = float(np.mean(np.abs(f[0, :] - f[-1, :])))
    lr_int = float(np.mean(np.abs(f[:, 1:] - f[:, :-1])))
    tb_int = float(np.mean(np.abs(f[1:, :] - f[:-1, :])))
    edge = max(lr_edge, tb_edge)
    interior = max(lr_int, tb_int, 1e-4)
    if edge > max(interior * 4.0, 18.0):
        print(f"  [WARN] Seam check {name}: edge={edge:.2f}, interior={interior:.2f}")
    return edge, interior


# ---------------------------------------------------------------------------
# A. Seamless 512x512 Procedural PBR Materials
# ---------------------------------------------------------------------------

def gen_plaster(size: int = 512) -> None:
    rng = np.random.default_rng(101)
    base = hex_to_arr("#EAE4DA")
    warm = hex_to_arr("#EFEAE1")
    cool = hex_to_arr("#DDD5C8")

    # Broad lime-wash clouding + directional trowel sweeps + fine mineral pores
    broad = periodic_fbm(size, 3, 3, octaves=4, persistence=0.55, rng=rng)
    trowel_a = periodic_fbm(size, 5, 11, octaves=4, persistence=0.50, rng=rng)
    trowel_b = periodic_fbm(size, 11, 5, octaves=4, persistence=0.45, rng=rng)
    trowel = 0.55 * trowel_a + 0.45 * trowel_b
    fine = periodic_fbm(size, 32, 32, octaves=3, persistence=0.55, rng=rng)

    # Subtle pinpoint lime pores
    pore_field = periodic_value_noise(size, size, 128, 128, rng)
    pores = smoothstep(0.92, 0.99, pore_field)

    albedo = blend_colors(cool, warm, 0.35 + 0.55 * broad)
    albedo = blend_colors(albedo, base, 0.38)
    albedo *= (0.965 + 0.065 * (trowel - 0.5))[..., None]
    albedo *= (0.975 + 0.045 * (fine - 0.5))[..., None]
    albedo *= (1.0 - 0.055 * pores)[..., None]

    height = 0.45 * broad + 0.40 * trowel + 0.15 * fine - 0.28 * pores
    height = (height - height.min()) / (height.max() - height.min() + 1e-6)
    normal = height_to_normal(height, strength=1.7)

    save_rgb(albedo, TEX_DIR / "Plaster_Albedo.png")
    save_rgb(normal, TEX_DIR / "Plaster_Normal.png")

    # Matte lime plaster: subtle organic sheen variation (A ≈ 15–42), rougher pores
    smooth_val = (15.0 + 27.0 * np.clip(0.45 * broad + 0.40 * trowel + 0.15 * (1.0 - fine), 0.0, 1.0)) / 255.0
    smooth_val = np.clip(smooth_val * (1.0 - 0.35 * pores), 10.0 / 255.0, 44.0 / 255.0)
    save_metallic_smoothness(smooth_val, TEX_DIR / "Plaster_MetallicSmoothness.png")


def gen_oak_wood(size: int = 512) -> None:
    rng = np.random.default_rng(202)
    base = hex_to_arr("#C9A67C")
    light = hex_to_arr("#DABF9A")
    dark = hex_to_arr("#A27F56")
    pore_col = hex_to_arr("#7E5D3B")
    groove_col = hex_to_arr("#5D4329")

    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) / size

    num_planks = 6
    # Offset plank grid by half a plank height so horizontal grooves never split across y=0/1
    y_shifted = (yy + 0.5 / num_planks) % 1.0
    plank_idx = np.floor(y_shifted * num_planks).astype(np.int32)
    plank_v = (y_shifted * num_planks) % 1.0

    plank_tone = np.array([-0.045, 0.032, -0.018, 0.040, -0.030, 0.022], dtype=np.float32)[plank_idx]
    plank_v_shift = np.array([0.07, 0.31, 0.63, 0.19, 0.81, 0.47], dtype=np.float32)[plank_idx]
    plank_u_shift = np.array([0.13, 0.59, 0.27, 0.74, 0.41, 0.88], dtype=np.float32)[plank_idx]
    butt_pos = np.array([0.18, 0.64, 0.37, 0.82, 0.50, 0.09], dtype=np.float32)

    # Fine elongated anisotropic noise stretched along X (grain direction)
    fiber_fine = periodic_fbm(size, 128, 6, octaves=4, persistence=0.62, rng=rng)
    fiber_mid = periodic_fbm(size, 48, 4, octaves=4, persistence=0.55, rng=rng)
    warp = periodic_fbm(size, 6, 2, octaves=3, persistence=0.50, rng=rng)
    pore_noise = periodic_fbm(size, 128, 12, octaves=2, persistence=0.58, rng=rng)

    # Per-plank subtle straight-to-gently-swept annual ring variation (zero zebra sine look)
    sweep = (warp - 0.5) * 0.42 + 0.08 * np.sin(2.0 * np.pi * (xx + plank_u_shift))
    # Shift plank grain smoothly by indexing periodic fiber rows with gentle curve
    ring_coord = (plank_v * 0.42 + plank_v_shift + sweep) % 1.0
    ring_wave = np.power(0.5 + 0.5 * np.sin(2.0 * np.pi * ring_coord * 6.0), 1.6)
    subtle_rings = 0.5 + 0.5 * np.sin(2.0 * np.pi * (ring_coord * 19.0 + fiber_mid * 0.35))

    grain = np.clip(0.46 * fiber_fine + 0.24 * fiber_mid + 0.18 * ring_wave + 0.12 * subtle_rings, 0.0, 1.0)
    albedo = blend_colors(dark, light, grain)
    albedo = blend_colors(albedo, base, 0.24)
    albedo *= (1.0 + plank_tone)[..., None]

    # Delicate horizontal oak open-grain pores
    pores = smoothstep(0.76, 0.94, pore_noise) * (0.45 + 0.55 * (1.0 - fiber_fine))
    albedo = blend_colors(albedo, pore_col, pores * 0.42)

    # Soft natural mineral warmth / plank edge darkening
    seam_dist = np.minimum(plank_v, 1.0 - plank_v)
    h_groove = 1.0 - smoothstep(0.006, 0.022, seam_dist)
    bu = np.abs(((xx - butt_pos[plank_idx] + 0.5) % 1.0) - 0.5)
    v_groove = 1.0 - smoothstep(0.0014, 0.0046, bu)
    grooves = np.maximum(h_groove, v_groove * 0.80)

    edge_ao = 1.0 - smoothstep(0.015, 0.08, seam_dist)
    albedo *= (1.0 - 0.045 * edge_ao)[..., None]
    albedo = blend_colors(albedo, groove_col, grooves * 0.72)

    bevel = smoothstep(0.0, 0.036, seam_dist)
    height = 0.74 + 0.10 * fiber_fine + 0.06 * fiber_mid + 0.08 * bevel - 0.10 * pores - 0.48 * grooves
    normal = height_to_normal(height, strength=2.6)

    save_rgb(albedo, TEX_DIR / "OakWood_Albedo.png")
    save_rgb(normal, TEX_DIR / "OakWood_Normal.png")

    # Natural oiled oak: rough grain pores (A ≈ 42), satin ridges (A ≈ 105–148), matte grooves
    oak_smooth = (105.0 + 43.0 * np.clip(0.55 * grain + 0.25 * fiber_fine + 0.20 * (1.0 - fiber_mid), 0.0, 1.0)) / 255.0
    oak_smooth = oak_smooth * (1.0 - pores) + (42.0 / 255.0) * pores
    oak_smooth = oak_smooth * (1.0 - grooves) + (28.0 / 255.0) * grooves
    save_metallic_smoothness(np.clip(oak_smooth, 0.0, 1.0), TEX_DIR / "OakWood_MetallicSmoothness.png")


def gen_walnut_wood(size: int = 512) -> None:
    rng = np.random.default_rng(303)
    base = hex_to_arr("#78533A")
    light = hex_to_arr("#9C7252")
    dark = hex_to_arr("#4A3121")

    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) / size

    warp_macro = periodic_fbm(size, 3, 2, octaves=4, persistence=0.50, rng=rng)
    warp_mid = periodic_fbm(size, 10, 4, octaves=4, persistence=0.48, rng=rng)
    fiber_fine = periodic_fbm(size, 128, 6, octaves=3, persistence=0.60, rng=rng)
    streak = periodic_fbm(size, 64, 4, octaves=3, persistence=0.56, rng=rng)
    pores = periodic_fbm(size, 128, 12, octaves=2, persistence=0.55, rng=rng)

    # Organic cathedral arching rings enriched with fine straight walnut veneer fibers
    arch = np.sin(2.0 * np.pi * xx) * 0.42 + np.sin(4.0 * np.pi * xx + 0.8) * 0.14
    phase = yy * 7.0 + arch * (0.45 + 0.65 * warp_macro) + (warp_mid - 0.5) * 1.1
    cathedral = np.power(0.5 + 0.5 * np.sin(2.0 * np.pi * phase), 1.4)

    ribbon = smoothstep(0.32, 0.78, np.sin(2.0 * np.pi * (phase * 2.0 + 0.35)) * 0.5 + 0.5)
    grain = np.clip(0.34 * cathedral + 0.28 * fiber_fine + 0.22 * streak + 0.16 * (1.0 - ribbon), 0.0, 1.0)

    albedo = blend_colors(dark, light, grain)
    albedo = blend_colors(albedo, base, 0.26)
    pore_mask = smoothstep(0.74, 0.94, pores)
    albedo *= (1.0 - 0.20 * pore_mask)[..., None]

    height = 0.54 + 0.22 * fiber_fine + 0.14 * grain + 0.10 * streak - 0.26 * pore_mask
    normal = height_to_normal(height, strength=2.4)

    save_rgb(albedo, TEX_DIR / "WalnutWood_Albedo.png")
    save_rgb(normal, TEX_DIR / "WalnutWood_Normal.png")

    # Satin polished walnut: rough grain pores (A ≈ 45), satin ridges (A ≈ 120–165)
    wal_smooth = (120.0 + 45.0 * np.clip(0.50 * grain + 0.30 * fiber_fine + 0.20 * streak, 0.0, 1.0)) / 255.0
    wal_smooth = wal_smooth * (1.0 - pore_mask) + (45.0 / 255.0) * pore_mask
    save_metallic_smoothness(np.clip(wal_smooth, 0.0, 1.0), TEX_DIR / "WalnutWood_MetallicSmoothness.png")


def gen_travertine(size: int = 512) -> None:
    rng = np.random.default_rng(404)
    base = hex_to_arr("#DCD4C6")
    light = hex_to_arr("#E7E0D4")
    vein_col = hex_to_arr("#BEB29F")
    grout_col = hex_to_arr("#B4AA9B")

    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) / size

    # 2x2 staggered ashlar layout (row 0 unshifted, row 1 shifted by 0.5 tile)
    rows, cols = 2, 2
    row_idx = np.floor(yy * rows).astype(np.int32)
    row_v = (yy * rows) % 1.0
    stagger = (row_idx % 2).astype(np.float32) * 0.5
    col_coord = (xx * cols + stagger) % cols
    col_idx = np.floor(col_coord).astype(np.int32)
    col_u = col_coord % 1.0

    tile_id = row_idx * cols + col_idx
    tile_tone = np.array([-0.025, 0.018, 0.022, -0.015], dtype=np.float32)[tile_id]
    tile_v_off = np.array([0.0, 0.37, 0.61, 0.19], dtype=np.float32)[tile_id]

    warp = periodic_fbm(size, 4, 4, octaves=4, persistence=0.5, rng=rng)
    vein_noise = periodic_fbm(size, 16, 4, octaves=5, persistence=0.54, rng=rng)
    mineral = periodic_fbm(size, 40, 28, octaves=3, persistence=0.5, rng=rng)
    pits = periodic_fbm(size, 64, 18, octaves=2, persistence=0.55, rng=rng)

    # Travertine sedimentary veining along X
    band = 0.5 + 0.5 * np.sin(2.0 * np.pi * (yy * 6.0 + tile_v_off * 2.0 + warp * 0.9 + vein_noise * 0.6))
    veins = smoothstep(0.55, 0.96, band) * 0.55 + (1.0 - vein_noise) * 0.25

    albedo = blend_colors(light, base, 0.55)
    albedo = blend_colors(albedo, vein_col, veins * 0.58)
    albedo *= (0.97 + 0.055 * (mineral - 0.5) + tile_tone)[..., None]

    # Subtle honed travertine pin-pits
    pit_mask = smoothstep(0.84, 0.97, pits)
    albedo *= (1.0 - 0.075 * pit_mask)[..., None]

    # Fine warm grout joints
    edge_v = np.minimum(row_v, 1.0 - row_v)
    edge_u = np.minimum(col_u, 1.0 - col_u)
    edge_d = np.minimum(edge_u, edge_v)
    grout = 1.0 - smoothstep(0.005, 0.015, edge_d)

    albedo = blend_colors(albedo, grout_col, grout * 0.85)

    bevel = smoothstep(0.004, 0.028, edge_d)
    height = 0.72 + 0.09 * mineral - 0.06 * veins - 0.12 * pit_mask + 0.10 * bevel - 0.45 * grout
    normal = height_to_normal(height, strength=2.6)

    save_rgb(albedo, TEX_DIR / "Travertine_Albedo.png")
    save_rgb(normal, TEX_DIR / "Travertine_Normal.png")

    # Honed travertine: rough matte grout seams (A ≈ 18), pitted areas rougher, variable honed satin (A ≈ 105–158)
    trav_smooth = (105.0 + 53.0 * np.clip(0.52 * mineral + 0.28 * (1.0 - veins) + 0.20 * (0.5 + tile_tone * 6.0), 0.0, 1.0)) / 255.0
    trav_smooth = trav_smooth * (1.0 - pit_mask * 0.65) + (38.0 / 255.0) * (pit_mask * 0.65)
    trav_smooth = trav_smooth * (1.0 - grout) + (18.0 / 255.0) * grout
    save_metallic_smoothness(np.clip(trav_smooth, 0.0, 1.0), TEX_DIR / "Travertine_MetallicSmoothness.png")


def gen_boucle(size: int = 512) -> None:
    rng = np.random.default_rng(505)
    # Bright neutral so URP _BaseColor tints cleanly into Red/Yellow/Blue/Deep Green/Beige/Navy
    base = hex_to_arr("#F0EDE7")
    hi = hex_to_arr("#F8F6F2")
    lo = hex_to_arr("#DCD7CE")

    # Organic looped wool bouclé nubs with subtle woven backing (avoid harsh diagonal stripes)
    nub_macro = periodic_fbm(size, 22, 22, octaves=4, persistence=0.62, rng=rng)
    nub_mid = periodic_fbm(size, 48, 48, octaves=3, persistence=0.65, rng=rng)
    nub_micro = periodic_fbm(size, 96, 96, octaves=2, persistence=0.62, rng=rng)
    slub_x = periodic_fbm(size, 56, 16, octaves=3, persistence=0.55, rng=rng)
    slub_y = periodic_fbm(size, 16, 56, octaves=3, persistence=0.55, rng=rng)
    slubs = 0.5 * slub_x + 0.5 * slub_y

    loops = np.clip(0.32 * nub_macro + 0.28 * nub_mid + 0.20 * nub_micro + 0.20 * slubs, 0.0, 1.0)
    # Soft loop shadows + airy neutral wool highlights
    loop_ao = smoothstep(0.18, 0.84, loops)

    albedo = blend_colors(lo, hi, loop_ao)
    albedo = blend_colors(albedo, base, 0.30)

    height = 0.34 * nub_macro + 0.32 * nub_mid + 0.20 * nub_micro + 0.14 * slubs
    normal = height_to_normal(height, strength=4.2)

    save_rgb(albedo, TEX_DIR / "Boucle_Albedo.png")
    save_rgb(normal, TEX_DIR / "Boucle_Normal.png")


def gen_wool_rug(size: int = 512) -> None:
    rng = np.random.default_rng(606)
    base = hex_to_arr("#CFC6B7")
    hi = hex_to_arr("#DDD5C7")
    lo = hex_to_arr("#B2A796")

    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) / size

    # Warm oatmeal herringbone twill (periodic integer counts)
    stripe_cols = 8.0
    col_t = (xx * stripe_cols) % 1.0
    col_parity = (np.floor(xx * stripe_cols).astype(np.int32) % 2) * 2.0 - 1.0

    # Diagonal rib reversing per column for classic herringbone
    diag_phase = (yy * 40.0 + col_parity * col_t * 5.0)
    rib = 0.5 + 0.5 * np.sin(2.0 * np.pi * diag_phase)
    # Crisp subtle vertical stitch trough at column reversal
    seam_x = np.minimum(col_t, 1.0 - col_t)
    stitch = 1.0 - smoothstep(0.0, 0.06, seam_x)

    fiber_v = periodic_fbm(size, 64, 16, octaves=3, persistence=0.60, rng=rng)
    fiber_h = periodic_fbm(size, 16, 64, octaves=3, persistence=0.58, rng=rng)
    heather = periodic_fbm(size, 14, 14, octaves=4, persistence=0.55, rng=rng)
    fuzz = periodic_fbm(size, 96, 96, octaves=2, persistence=0.60, rng=rng)

    pattern = np.clip(0.54 * rib + 0.18 * fiber_v + 0.14 * fiber_h + 0.14 * heather, 0.0, 1.0)
    pattern = pattern * (1.0 - 0.18 * stitch)

    albedo = blend_colors(lo, hi, smoothstep(0.18, 0.85, pattern))
    albedo = blend_colors(albedo, base, 0.25)
    albedo *= (0.955 + 0.09 * (fuzz - 0.5))[..., None]

    height = 0.52 * rib + 0.20 * fuzz + 0.18 * heather - 0.22 * stitch
    normal = height_to_normal(height, strength=4.0)

    save_rgb(albedo, TEX_DIR / "WoolRug_Albedo.png")
    save_rgb(normal, TEX_DIR / "WoolRug_Normal.png")


def gen_courtyard_paver(size: int = 512) -> None:
    rng = np.random.default_rng(707)
    base = hex_to_arr("#B6AFA3")
    light = hex_to_arr("#C6BFB3")
    dark = hex_to_arr("#999286")
    joint_col = hex_to_arr("#706B62")

    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) / size

    # Architectural running-bond flagstone layout (4 rows x 2 wide pavers)
    rows, cols = 4, 2
    row_idx = np.floor(yy * rows).astype(np.int32)
    row_v = (yy * rows) % 1.0
    stagger = (row_idx % 2).astype(np.float32) * 0.5
    col_coord = (xx * cols + stagger) % cols
    col_idx = np.floor(col_coord).astype(np.int32)
    col_u = col_coord % 1.0

    paver_id = row_idx * cols + col_idx
    paver_tone = rng.uniform(-0.048, 0.048, size=rows * cols).astype(np.float32)[paver_id]

    # Slightly organic joint wobble
    wobble = (periodic_fbm(size, 12, 12, octaves=3, persistence=0.5, rng=rng) - 0.5) * 0.008
    edge_v = np.minimum(row_v, 1.0 - row_v) + wobble
    edge_u = np.minimum(col_u, 1.0 - col_u) + wobble * 0.7
    edge_d = np.minimum(edge_u * 2.0, edge_v)  # equalize visual joint thickness for 2:1 stones

    stone_macro = periodic_fbm(size, 6, 6, octaves=4, persistence=0.52, rng=rng)
    stone_mid = periodic_fbm(size, 20, 20, octaves=3, persistence=0.52, rng=rng)
    grit = periodic_fbm(size, 64, 64, octaves=2, persistence=0.56, rng=rng)
    # Genuine fine pixel-scale mineral sand speckle (no boxy low-res grid cells)
    sand_noise = rng.normal(0.0, 1.0, size=(size, size)).astype(np.float32)
    hi_fleck = np.clip(sand_noise - 1.65, 0.0, 2.0) * 0.032
    lo_fleck = np.clip(-sand_noise - 1.55, 0.0, 2.0) * 0.036

    albedo = blend_colors(dark, light, 0.32 + 0.42 * stone_macro + 0.20 * stone_mid)
    albedo = blend_colors(albedo, base, 0.28)
    albedo *= (1.0 + paver_tone + 0.065 * (grit - 0.5))[..., None]
    albedo = np.clip(albedo + hi_fleck[..., None] - lo_fleck[..., None], 0.0, 1.0)

    joint = 1.0 - smoothstep(0.016, 0.036, edge_d)
    # Soft ambient shadow along recessed paver border
    lip = 1.0 - smoothstep(0.032, 0.075, edge_d)
    albedo *= (1.0 - 0.06 * lip)[..., None]
    albedo = blend_colors(albedo, joint_col, joint * 0.90)

    bevel = smoothstep(0.014, 0.06, edge_d)
    height = 0.68 + 0.12 * stone_macro + 0.09 * grit + 0.04 * (sand_noise * 0.15) + 0.12 * bevel - 0.55 * joint
    normal = height_to_normal(height, strength=3.4)

    save_rgb(albedo, TEX_DIR / "CourtyardPaver_Albedo.png")
    save_rgb(normal, TEX_DIR / "CourtyardPaver_Normal.png")

    # Honed architectural flagstone: rough stone joints (A ≈ 15), natural stone satin variation (A ≈ 72–125)
    paver_smooth = (72.0 + 53.0 * np.clip(0.45 * stone_macro + 0.30 * stone_mid + 0.25 * (1.0 - grit), 0.0, 1.0)) / 255.0
    paver_smooth *= (1.0 + paver_tone * 1.4)
    paver_smooth = np.clip(paver_smooth, 68.0 / 255.0, 128.0 / 255.0)
    paver_smooth = paver_smooth * (1.0 - joint) + (15.0 / 255.0) * joint
    save_metallic_smoothness(np.clip(paver_smooth, 0.0, 1.0), TEX_DIR / "CourtyardPaver_MetallicSmoothness.png")


def gen_grass_meadow(size: int = 512) -> None:
    """Photorealistic muted coastal sage-olive meadow with golden-straw blades."""
    rng = np.random.default_rng(808)
    ss = 2
    s = size * ss

    deep_soil = hex_to_arr("#272F1F")
    moss = hex_to_arr("#35402A")
    base = hex_to_arr("#4C5B3A")
    olive_sage = hex_to_arr("#5D6B46")
    dry_straw = hex_to_arr("#7C7758")
    dry_tip = hex_to_arr("#918864")

    # Organic macro clumping & natural sunlit dry patches (computed at supersampled res)
    clump = periodic_fbm(s, 3, 3, octaves=4, persistence=0.54, rng=rng)
    patch = periodic_fbm(s, 8, 8, octaves=4, persistence=0.56, rng=rng)
    micro = periodic_fbm(s, 28, 28, octaves=3, persistence=0.58, rng=rng)
    dry_zone = periodic_fbm(s, 4, 4, octaves=3, persistence=0.52, rng=rng)
    tuft = 0.50 * clump + 0.34 * patch + 0.16 * micro

    turf = blend_colors(deep_soil, moss, smoothstep(0.08, 0.42, tuft))
    turf = blend_colors(turf, base, smoothstep(0.30, 0.72, tuft))
    turf = blend_colors(turf, olive_sage, smoothstep(0.60, 0.96, tuft))
    turf = blend_colors(turf, dry_straw, smoothstep(0.62, 0.94, dry_zone) * 0.24)
    turf *= (0.90 + 0.18 * micro)[..., None]

    # Precompute small soft root shadow speckles so ground feels dense & deep
    img = Image.fromarray(np.clip(turf * 255.0 + 0.5, 0, 255).astype(np.uint8), mode="RGB")
    draw = ImageDraw.Draw(img)
    h_base = 0.18 + 0.24 * tuft + 0.08 * micro
    height_img = Image.fromarray(np.clip(h_base * 255.0, 0, 255).astype(np.uint8), mode="L")
    hdraw = ImageDraw.Draw(height_img)

    # Layer fine curved tapered grass blades back-to-front (dark shaded roots -> sunlit tips)
    num_blades = 13500
    for i in range(num_blades):
        bx = float(rng.uniform(0, s))
        by = float(rng.uniform(0, s))
        length = float(rng.uniform(14.0, 44.0))
        width = float(rng.uniform(1.6, 3.8))
        angle = float(rng.uniform(0.0, math.tau))
        bend = float(rng.uniform(-9.5, 9.5))

        depth = i / num_blades
        iy = int(by) % s
        ix = int(bx) % s
        local_tuft = float(tuft[iy, ix])
        local_dry = float(dry_zone[iy, ix])

        # Decide whether this blade is dry warm golden straw or muted sage-olive
        dry_prob = 0.10 + 0.28 * max(0.0, local_dry - 0.42)
        is_dry = rng.random() < dry_prob

        if is_dry:
            t_col = float(np.clip(0.35 + 0.55 * depth + rng.uniform(-0.15, 0.18), 0.0, 1.0))
            col = blend_colors(dry_straw * 0.78, dry_tip, np.array(t_col, dtype=np.float32))
        else:
            tone = float(np.clip(depth * 0.58 + local_tuft * 0.42 + rng.uniform(-0.16, 0.16), 0.0, 1.0))
            if tone < 0.36:
                col = blend_colors(moss, base, np.array(tone / 0.36, dtype=np.float32))
            elif tone < 0.78:
                col = blend_colors(base, olive_sage, np.array((tone - 0.36) / 0.42, dtype=np.float32))
            else:
                col = blend_colors(olive_sage, dry_straw, np.array((tone - 0.78) / 0.22 * 0.62, dtype=np.float32))

        # Slight organic per-blade value jitter, keeping saturation strictly muted
        col = np.clip(col * float(rng.uniform(0.86, 1.08)), 0.0, 1.0)
        fill = tuple(int(c * 255.0 + 0.5) for c in col)
        hval_base = int(np.clip((0.28 + 0.42 * depth) * 255.0, 0, 255))
        hval_tip = int(np.clip((0.46 + 0.50 * depth) * 255.0, 0, 255))

        ca, sa = math.cos(angle), math.sin(angle)
        px_n, py_n = -sa, ca

        # Smooth 3-segment curved quadratic blade tapering cleanly to a fine tip
        left_pts = []
        right_pts = []
        for t, wf in ((0.0, 0.50), (0.35, 0.36), (0.70, 0.20)):
            cx_t = bx + length * t * ca + bend * (t * t) * px_n
            cy_t = by + length * t * sa + bend * (t * t) * py_n
            hw = width * wf
            left_pts.append((cx_t - px_n * hw, cy_t - py_n * hw))
            right_pts.append((cx_t + px_n * hw, cy_t + py_n * hw))
        tip = (bx + length * ca + bend * px_n, by + length * sa + bend * py_n)
        poly = left_pts + [tip] + list(reversed(right_pts))
        # Upper tip sub-polygon gives subtle sunlit tip gradient & height tilt
        tip_poly = [left_pts[2], tip, right_pts[2]]
        tip_fill = tuple(min(255, int(c * 1.12 + 4)) for c in fill)

        xs_raw = [p[0] for p in poly]
        ys_raw = [p[1] for p in poly]
        min_x, max_x = min(xs_raw), max(xs_raw)
        min_y, max_y = min(ys_raw), max(ys_raw)

        ox_list = (0,)
        if min_x < 2:
            ox_list = (0, s)
        elif max_x > s - 2:
            ox_list = (-s, 0)
        oy_list = (0,)
        if min_y < 2:
            oy_list = (0, s)
        elif max_y > s - 2:
            oy_list = (-s, 0)

        for ox in ox_list:
            for oy in oy_list:
                shifted = [(px + ox, py + oy) for (px, py) in poly]
                draw.polygon(shifted, fill=fill)
                hdraw.polygon(shifted, fill=hval_base)
                if depth > 0.32:
                    tshifted = [(px + ox, py + oy) for (px, py) in tip_poly]
                    draw.polygon(tshifted, fill=tip_fill)
                    hdraw.polygon(tshifted, fill=hval_tip)

    albedo_img = downsample_seamless(img, size, ss=ss)
    height_down = downsample_seamless(height_img, size, ss=ss)
    albedo_arr = np.asarray(albedo_img, dtype=np.uint8)
    height_arr = np.asarray(height_down, dtype=np.float32) / 255.0
    normal = height_to_normal(height_arr, strength=2.9)

    save_rgb(albedo_arr, TEX_DIR / "GrassMeadow_Albedo.png")
    save_rgb(normal, TEX_DIR / "GrassMeadow_Normal.png")


def gen_gravel_apron(size: int = 512) -> None:
    """Seamless pale warm crushed architectural limestone gravel."""
    rng = np.random.default_rng(1212)
    ss = 2
    s = size * ss

    base = hex_to_arr("#ABA59B")
    dark_peb = hex_to_arr("#8C857A")
    light_peb = hex_to_arr("#C4BEB4")
    warm_peb = hex_to_arr("#B8B0A2")
    crevice = hex_to_arr("#706A61")

    # Compacted limestone dust bed with gentle macro moisture/compaction variation
    macro = periodic_fbm(s, 4, 4, octaves=4, persistence=0.52, rng=rng)
    mid = periodic_fbm(s, 18, 18, octaves=3, persistence=0.56, rng=rng)
    dust = periodic_fbm(s, 64, 64, octaves=2, persistence=0.60, rng=rng)

    bed = blend_colors(crevice, dark_peb, 0.30 + 0.45 * mid)
    bed = blend_colors(bed, base, 0.28 + 0.24 * macro)
    bed *= (0.94 + 0.12 * dust)[..., None]

    img = Image.fromarray(np.clip(bed * 255.0 + 0.5, 0, 255).astype(np.uint8), mode="RGB")
    draw = ImageDraw.Draw(img)
    h_img = Image.fromarray(np.clip((0.10 + 0.10 * mid + 0.05 * dust) * 255.0, 0, 255).astype(np.uint8), mode="L")
    hdraw = ImageDraw.Draw(h_img)

    # Dense tightly packed crushed architectural limestone across 3 size tiers (~90%+ stone coverage)
    tiers = [
        (4800, 10.0, 19.5, 0.28, 0.62),  # coarse packed interlocking stones
        (6800, 5.5, 11.5, 0.44, 0.86),   # medium crushed chips
        (6200, 2.8, 6.2, 0.54, 0.98),    # fine mineral grit
    ]

    for count, r_min, r_max, h_lo, h_hi in tiers:
        for _ in range(count):
            cx = float(rng.uniform(0, s))
            cy = float(rng.uniform(0, s))
            rx = float(rng.uniform(r_min, r_max))
            ry = rx * float(rng.uniform(0.56, 0.95))
            angle = float(rng.uniform(0.0, math.tau))
            n_verts = int(rng.integers(5, 8))

            angles = np.sort(rng.uniform(0.0, math.tau, size=n_verts))
            radii = rng.uniform(0.76, 1.14, size=n_verts)
            ca, sa = math.cos(angle), math.sin(angle)
            poly = []
            inner = []
            for th, rf in zip(angles, radii):
                lx = math.cos(th) * rx * rf
                ly = math.sin(th) * ry * rf
                px = cx + lx * ca - ly * sa
                py = cy + lx * sa + ly * ca
                poly.append((px, py))
                inner.append((cx + (lx * 0.64) * ca - (ly * 0.64) * sa - 0.5,
                              cy + (lx * 0.64) * sa + (ly * 0.64) * ca - 0.5))

            pick = rng.random()
            if pick < 0.30:
                col = blend_colors(dark_peb, base, np.array(rng.uniform(0.0, 0.72), dtype=np.float32))
            elif pick < 0.72:
                col = blend_colors(base, light_peb, np.array(rng.uniform(0.0, 0.88), dtype=np.float32))
            else:
                col = blend_colors(warm_peb, light_peb, np.array(rng.uniform(0.0, 0.60), dtype=np.float32))

            local_m = float(macro[int(cy) % s, int(cx) % s])
            col = np.clip(col * float(rng.uniform(0.91, 1.06)) * (0.95 + 0.10 * local_m), 0.0, 1.0)
            fill = tuple(int(c * 255.0 + 0.5) for c in col)
            # Soft natural bevel shading (avoid cartoon dark outlines)
            edge_fill = tuple(max(0, int(c * 0.90)) for c in fill)
            crown_fill = tuple(min(255, int(c * 1.04)) for c in fill)
            ao_fill = tuple(max(0, int(c * 0.68)) for c in fill)

            h_edge = int(np.clip(rng.uniform(h_lo, h_hi * 0.84) * 255.0, 0, 255))
            h_crown = int(np.clip(h_edge + rng.uniform(20, 48), 0, 255))

            min_x = min(p[0] for p in poly)
            max_x = max(p[0] for p in poly)
            min_y = min(p[1] for p in poly)
            max_y = max(p[1] for p in poly)

            ox_list = (0,)
            if min_x < 2:
                ox_list = (0, s)
            elif max_x > s - 2:
                ox_list = (-s, 0)
            oy_list = (0,)
            if min_y < 2:
                oy_list = (0, s)
            elif max_y > s - 2:
                oy_list = (-s, 0)

            for ox in ox_list:
                for oy in oy_list:
                    sp = [(p[0] + ox, p[1] + oy) for p in poly]
                    si = [(p[0] + ox, p[1] + oy) for p in inner]
                    # Subtle tight ambient occlusion offset underneath each stone
                    draw.polygon([(p[0] + 0.9, p[1] + 1.0) for p in sp], fill=ao_fill)
                    draw.polygon(sp, fill=edge_fill)
                    draw.polygon(si, fill=crown_fill)
                    hdraw.polygon(sp, fill=h_edge)
                    hdraw.polygon(si, fill=h_crown)

    albedo_img = downsample_seamless(img, size, ss=ss)
    height_down = downsample_seamless(h_img, size, ss=ss)
    albedo_arr = np.asarray(albedo_img, dtype=np.float32) / 255.0
    # Fine limestone crystal sand grain
    speck = rng.normal(0.0, 0.015, size=(size, size, 1)).astype(np.float32)
    albedo_arr = np.clip(albedo_arr + speck, 0.0, 1.0)

    height_arr = np.asarray(height_down, dtype=np.float32) / 255.0
    normal = height_to_normal(height_arr, strength=4.8)

    save_rgb(albedo_arr, TEX_DIR / "GravelApron_Albedo.png")
    save_rgb(normal, TEX_DIR / "GravelApron_Normal.png")


# ---------------------------------------------------------------------------
# A.2 RGBA Alpha-Cutout Botanical Textures & Particle / FX Sprites
# ---------------------------------------------------------------------------

def _draw_tapered_leaf(
    rgb_draw: ImageDraw.ImageDraw,
    alpha_draw: ImageDraw.ImageDraw,
    h_draw: ImageDraw.ImageDraw | None,
    base_xy: tuple[float, float],
    angle: float,
    length: float,
    width: float,
    curve: float,
    col_dark: np.ndarray,
    col_light: np.ndarray,
    vein_col: tuple[int, int, int],
    h_peak: float = 0.78,
    steps: int = 16,
    add_petiole: float = 0.0,
    stem_col: tuple[int, int, int] = (72, 58, 44),
    ss: int = 2,
) -> None:
    """Draw a botanical pointed elliptical leaf with midrib, lateral veins, and cushion height."""
    ca, sa = math.cos(angle), math.sin(angle)
    px_n, py_n = -sa, ca

    bx, by = base_xy
    if add_petiole > 0.0:
        nbx = bx + ca * add_petiole
        nby = by + sa * add_petiole
        pw = max(2, int(2.6 * ss))
        rgb_draw.line([(bx, by), (nbx, nby)], fill=stem_col, width=pw)
        alpha_draw.line([(bx, by), (nbx, nby)], fill=255, width=pw)
        if h_draw is not None:
            h_draw.line([(bx, by), (nbx, nby)], fill=int(h_peak * 0.52 * 255), width=pw)
        bx, by = nbx, nby

    left_pts = []
    right_pts = []
    spine_pts = []
    for i in range(steps + 1):
        t = i / steps
        # Natural pointed elliptical birch/olive leaf profile
        wf = math.sin(math.pi * t) ** 0.80 * (1.0 - 0.16 * t)
        lat_off = curve * (t * (1.0 - t) * 4.0)
        sx = bx + length * t * ca + lat_off * px_n
        sy = by + length * t * sa + lat_off * py_n
        spine_pts.append((sx, sy))
        hw = width * 0.5 * wf
        left_pts.append((sx - px_n * hw, sy - py_n * hw))
        right_pts.append((sx + px_n * hw, sy + py_n * hw))

    full_poly = left_pts + list(reversed(right_pts[1:-1]))
    # Sunlit half vs shaded half gives realistic 3D leaf fold
    half_l = left_pts + list(reversed(spine_pts[1:-1]))
    half_r = spine_pts + list(reversed(right_pts[1:-1]))

    rgb_l = tuple(int(np.clip(c * 255.0 + 0.5, 0, 255)) for c in col_light)
    rgb_d = tuple(int(np.clip(c * 255.0 + 0.5, 0, 255)) for c in col_dark)

    # Smooth multi-band longitudinal gradient along leaf (eliminates flat horizontal tip seam)
    for bi in range(steps):
        t_m = (bi + 0.5) / steps
        grad = 0.88 + 0.24 * t_m
        seg_l = [left_pts[bi], left_pts[bi + 1], spine_pts[bi + 1], spine_pts[bi]]
        seg_r = [spine_pts[bi], spine_pts[bi + 1], right_pts[bi + 1], right_pts[bi]]
        cl_b = tuple(int(np.clip(c * grad * 255.0 + 0.5, 0, 255)) for c in col_light)
        cd_b = tuple(int(np.clip(c * grad * 255.0 + 0.5, 0, 255)) for c in col_dark)
        rgb_draw.polygon(seg_l, fill=cl_b)
        rgb_draw.polygon(seg_r, fill=cd_b)
    alpha_draw.polygon(full_poly, fill=255)

    # Delicate softly curved lateral veins arching forward toward leaf apex
    for vi in (3, 5, 7, 9, 11, 13):
        sx, sy = spine_pts[vi]
        lx, ly = left_pts[min(vi + 2, len(left_pts) - 1)]
        rx, ry = right_pts[min(vi + 2, len(right_pts) - 1)]
        mlx, mly = (sx + lx) * 0.52 + ca * (length * 0.018), (sy + ly) * 0.52 + sa * (length * 0.018)
        mrx, mry = (sx + rx) * 0.52 + ca * (length * 0.018), (sy + ry) * 0.52 + sa * (length * 0.018)
        elx, ely = sx + (lx - sx) * 0.72, sy + (ly - sy) * 0.72
        erx, ery = sx + (rx - sx) * 0.72, sy + (ry - sy) * 0.72
        vw = max(1, ss // 2)
        rgb_draw.line([(sx, sy), (mlx, mly), (elx, ely)], fill=vein_col, width=vw)
        rgb_draw.line([(sx, sy), (mrx, mry), (erx, ery)], fill=vein_col, width=vw)

    # Crisp central midrib vein tapering gently toward tip
    rgb_draw.line(spine_pts[: steps // 2 + 1], fill=vein_col, width=max(1, ss))
    rgb_draw.line(spine_pts[steps // 2 : -1], fill=vein_col, width=max(1, ss // 2))

    # Rounded cushion heightfield for normal map (slightly recessed central midrib)
    if h_draw is not None:
        h_outer = int(np.clip(h_peak * 0.62 * 255.0, 0, 255))
        h_mid = int(np.clip(h_peak * 0.85 * 255.0, 0, 255))
        h_core = int(np.clip(h_peak * 0.96 * 255.0, 0, 255))
        h_groove = int(np.clip(h_peak * 0.70 * 255.0, 0, 255))
        h_draw.polygon(full_poly, fill=h_outer)
        # Inner raised lamina cushions
        for scale, hv in ((0.76, h_mid), (0.44, h_core)):
            lp = []
            rp = []
            for i in range(steps + 1):
                t = i / steps
                sx, sy = spine_pts[i]
                hw = width * 0.5 * (math.sin(math.pi * t) ** 0.80 * (1.0 - 0.16 * t)) * scale
                lp.append((sx - px_n * hw, sy - py_n * hw))
                rp.append((sx + px_n * hw, sy + py_n * hw))
            h_draw.polygon(lp + list(reversed(rp[1:-1])), fill=hv)
        h_draw.line(spine_pts[:-1], fill=h_groove, width=max(1, int(1.4 * ss)))


def gen_leaf_cluster(size: int = 512) -> None:
    """512x512 RGBA botanical birch/olive sprig (20 leaves) + matching tangent-space normal."""
    rng = np.random.default_rng(1313)
    ss = 2
    s = size * ss

    bg_fill = (72, 90, 52)  # neutral muted olive background avoids black/white edge bleed during resize
    rgb_img = Image.new("RGB", (s, s), bg_fill)
    alpha_img = Image.new("L", (s, s), 0)
    h_img = Image.new("L", (s, s), 128)  # flat neutral outside leaves

    rd = ImageDraw.Draw(rgb_img)
    ad = ImageDraw.Draw(alpha_img)
    hd = ImageDraw.Draw(h_img)

    stem_dark = (68, 55, 42)
    stem_hi = (94, 78, 60)

    def bezier(p0, p1, p2, n=28):
        pts = []
        for i in range(n + 1):
            t = i / n
            mt = 1.0 - t
            x = mt * mt * p0[0] + 2 * mt * t * p1[0] + t * t * p2[0]
            y = mt * mt * p0[1] + 2 * mt * t * p1[1] + t * t * p2[1]
            pts.append((x * s, y * s))
        return pts

    def draw_woody_stem(pts, w_start, w_end):
        for i in range(len(pts) - 1):
            t = i / max(1, len(pts) - 1)
            w = max(2, int((w_start * (1.0 - t) + w_end * t) * ss))
            rd.line([pts[i], pts[i + 1]], fill=stem_dark, width=w)
            ad.line([pts[i], pts[i + 1]], fill=255, width=w)
            hd.line([pts[i], pts[i + 1]], fill=int((0.68 - 0.14 * t) * 255), width=w)
            # Subtle sunlit bark highlight along left side
            off = max(1, w * 0.22)
            rd.line([(pts[i][0] - off, pts[i][1]), (pts[i + 1][0] - off, pts[i + 1][1])], fill=stem_hi, width=max(1, w // 3))

    # Central curved woody stem + 5 slender side twigs (with generous top/side margin!)
    main_stem = bezier((0.50, 0.93), (0.465, 0.58), (0.505, 0.22))
    twig_l1 = bezier((0.486, 0.74), (0.34, 0.68), (0.21, 0.59), 18)
    twig_r1 = bezier((0.489, 0.70), (0.63, 0.63), (0.78, 0.56), 18)
    twig_l2 = bezier((0.481, 0.54), (0.33, 0.45), (0.22, 0.37), 18)
    twig_r2 = bezier((0.488, 0.49), (0.64, 0.41), (0.77, 0.33), 18)
    twig_l3 = bezier((0.494, 0.34), (0.39, 0.27), (0.31, 0.21), 14)

    draw_woody_stem(main_stem, 6.4, 2.3)
    for tw in (twig_l1, twig_r1, twig_l2, twig_r2, twig_l3):
        draw_woody_stem(tw, 3.6, 1.5)

    # Palette spanning muted olive / sage / forest / warm-sunlit greens (#384D2E to #647746)
    palette = [
        (hex_to_arr("#384D2E"), hex_to_arr("#4B633D")),
        (hex_to_arr("#405633"), hex_to_arr("#536C41")),
        (hex_to_arr("#475E38"), hex_to_arr("#5D7346")),
        (hex_to_arr("#4E643B"), hex_to_arr("#647746")),
        (hex_to_arr("#435834"), hex_to_arr("#586E42")),
    ]

    # Exactly 20 lush, organically proportioned birch/olive leaves (zero edge clipping)
    # Format: (branch_pts, t_along_branch, angle_deg, len_frac, wid_frac, curve_frac, palette_idx, petiole_px)
    leaf_specs = [
        # Lower pair + inner leaves (darker shaded interior depth)
        (twig_l1, 0.34, 196, 0.185, 0.095, -0.013, 0, 6),
        (twig_r1, 0.31, -18, 0.188, 0.096, 0.013, 0, 6),
        (twig_l1, 0.68, 146, 0.194, 0.100, 0.014, 1, 5),
        (twig_r1, 0.65, 29, 0.188, 0.096, -0.014, 1, 5),
        (main_stem, 0.20, 146, 0.168, 0.088, 0.011, 0, 7),
        (main_stem, 0.24, 34, 0.166, 0.085, -0.011, 1, 7),
        # Lower outer tips
        (twig_l1, 0.99, -155, 0.178, 0.090, -0.010, 2, 5),
        (twig_r1, 0.99, -24, 0.182, 0.092, 0.010, 2, 5),
        # Mid canopy twigs
        (twig_l2, 0.36, -121, 0.184, 0.094, 0.012, 1, 5),
        (twig_r2, 0.37, -56, 0.188, 0.096, -0.012, 2, 5),
        (twig_l2, 0.72, 174, 0.186, 0.094, -0.011, 3, 5),
        (twig_r2, 0.70, 6, 0.184, 0.093, 0.011, 3, 5),
        (twig_l2, 0.99, -145, 0.172, 0.085, -0.009, 3, 4),
        (twig_r2, 0.99, -32, 0.175, 0.088, 0.009, 4, 4),
        # Upper canopy leaves (brighter sunlit outer tips, clear margin below top border)
        (main_stem, 0.56, -45, 0.178, 0.092, -0.010, 2, 6),
        (main_stem, 0.62, -138, 0.174, 0.089, 0.011, 2, 6),
        (twig_l3, 0.45, -108, 0.168, 0.085, 0.009, 3, 4),
        (twig_l3, 0.99, -140, 0.158, 0.080, -0.008, 4, 4),
        (main_stem, 0.80, -40, 0.168, 0.084, -0.008, 3, 5),
        (main_stem, 0.99, -90, 0.165, 0.084, 0.006, 3, 5),
    ]

    for idx, (pts, t_pos, ang_deg, lf, wf, cf, p_idx, pet) in enumerate(leaf_specs):
        p_idx_pt = min(len(pts) - 1, int(round(t_pos * (len(pts) - 1))))
        base_xy = pts[p_idx_pt]
        jitter = float(rng.uniform(-0.04, 0.05))
        c_d, c_l = palette[p_idx]
        c_d = np.clip(c_d * (1.0 + jitter), 0.0, 1.0)
        c_l = np.clip(c_l * (1.0 + jitter), 0.0, 1.0)
        vein = tuple(int(np.clip((c * 1.18 + 0.03) * 255.0, 0, 255)) for c in c_l)
        _draw_tapered_leaf(
            rd, ad, hd,
            base_xy=base_xy,
            angle=math.radians(ang_deg),
            length=lf * s,
            width=wf * s,
            curve=cf * s,
            col_dark=c_d,
            col_light=c_l,
            vein_col=vein,
            h_peak=0.72 + 0.22 * (idx / len(leaf_specs)),
            add_petiole=pet * ss,
            stem_col=stem_dark,
            ss=ss,
        )

    # Re-stroke tiny base of main stem cleanly so petiole joins look rooted
    draw_woody_stem(main_stem[:5], 6.4, 5.4)

    rgb_small = np.asarray(rgb_img.resize((size, size), Image.Resampling.LANCZOS), dtype=np.uint8).copy()
    alpha_small = np.asarray(alpha_img.resize((size, size), Image.Resampling.LANCZOS), dtype=np.uint8).copy()
    # Guarantee zero rectangular box touch on all 4 borders
    alpha_small[:3, :] = 0
    alpha_small[-3:, :] = 0
    alpha_small[:, :3] = 0
    alpha_small[:, -3:] = 0

    # Dilate leaf RGB outward into transparent pixels so mipmaps never produce halos
    rgb_clean = dilate_rgb_into_transparent(rgb_small, alpha_small, alpha_threshold=22, max_iters=140, fallback_rgb=bg_fill)
    rgba = np.dstack([rgb_clean, alpha_small])
    save_rgba(rgba, TEX_DIR / "LeafCluster_Albedo.png")

    h_small = np.asarray(h_img.resize((size, size), Image.Resampling.LANCZOS), dtype=np.float32) / 255.0
    # Smooth leaf cushion slopes slightly so normal map has velvety organic curvature
    h_smooth = np.asarray(
        Image.fromarray(np.clip(h_small * 255.0, 0, 255).astype(np.uint8), mode="L").filter(ImageFilter.GaussianBlur(radius=1.1)),
        dtype=np.float32,
    ) / 255.0
    normal = height_to_normal(h_smooth, strength=4.0)
    # Keep pixels well outside the leaf cutout cleanly neutral (128, 128, 255)
    bg_mask = alpha_small == 0
    normal = normal.copy()
    normal[bg_mask] = np.array([128, 128, 255], dtype=np.uint8)
    save_rgb(normal, TEX_DIR / "LeafCluster_Normal.png")


def gen_ornamental_grass(size: int = 512) -> None:
    """512x512 RGBA clump of 32 arcing meadow grass blades & delicate warm-golden seed plumes."""
    rng = np.random.default_rng(1414)
    ss = 2
    s = size * ss

    bg_fill = (76, 88, 56)
    rgb_img = Image.new("RGB", (s, s), bg_fill)
    alpha_img = Image.new("L", (s, s), 0)
    rd = ImageDraw.Draw(rgb_img)
    ad = ImageDraw.Draw(alpha_img)

    root_col = hex_to_arr("#334027")
    sage_mid = hex_to_arr("#4D5D3A")
    olive_lit = hex_to_arr("#69774D")
    wheat_dry = hex_to_arr("#9A8C61")
    plume_hi = hex_to_arr("#C2B387")
    plume_mid = hex_to_arr("#A29368")

    # 32 arcing grass blades emerging from bottom edge (y = s) with heights 45%–95%
    num_blades = 32
    blade_specs = []
    for i in range(num_blades):
        u = (i / (num_blades - 1)) * 2.0 - 1.0  # -1..1 fan
        bx = 0.50 + u * 0.135 + float(rng.uniform(-0.015, 0.015))
        height = float(rng.uniform(0.45, 0.91))
        # Natural fountain-like arching spread outward
        lean = u * float(rng.uniform(0.24, 0.39)) + float(rng.uniform(-0.05, 0.05))
        tip_x = float(np.clip(bx + lean, 0.05, 0.95))
        tip_y = float(np.clip(1.0 - height, 0.06, 0.56))
        width = float(rng.uniform(4.2, 7.0))
        is_dry = rng.random() < 0.28
        blade_specs.append((bx, tip_x, tip_y, width, is_dry, height))

    # Draw darker/shorter blades slightly behind taller sunlit blades
    blade_specs.sort(key=lambda b: b[5])

    for bx, tip_x, tip_y, base_w, is_dry, h_frac in blade_specs:
        # Rise nearly upright from base, then arc gracefully outward like real coastal meadow grass
        ctrl_x = bx + (tip_x - bx) * 0.22
        ctrl_y = 1.0 - (1.0 - tip_y) * 0.92
        segs = 24
        spine = []
        for k in range(segs + 1):
            t = k / segs
            mt = 1.0 - t
            x = (mt * mt * bx + 2 * mt * t * ctrl_x + t * t * tip_x) * s
            y = (mt * mt * 1.02 + 2 * mt * t * ctrl_y + t * t * tip_y) * s
            spine.append((x, y))

        # Draw tapered ribbon in small overlapping quads so color gradients smoothly from root to tip
        for k in range(segs):
            t0 = k / segs
            t1 = (k + 1) / segs
            x0, y0 = spine[k]
            x1, y1 = spine[k + 1]
            dx, dy = x1 - x0, y1 - y0
            ln = math.hypot(dx, dy) + 1e-6
            nx, ny = -dy / ln, dx / ln
            w0 = base_w * ss * (1.0 - t0 * 0.90) * 0.5
            w1 = base_w * ss * (1.0 - t1 * 0.90) * 0.5

            tm = 0.5 * (t0 + t1)
            if is_dry:
                c = blend_colors(root_col, sage_mid, np.array(smoothstep(0.0, 0.35, np.array(tm)), dtype=np.float32))
                c = blend_colors(c, wheat_dry, np.array(smoothstep(0.22, 0.85, np.array(tm)), dtype=np.float32))
            else:
                c = blend_colors(root_col, sage_mid, np.array(smoothstep(0.0, 0.42, np.array(tm)), dtype=np.float32))
                c = blend_colors(c, olive_lit, np.array(smoothstep(0.42, 0.88, np.array(tm)), dtype=np.float32))
                if tm > 0.78:
                    c = blend_colors(c, wheat_dry, np.array((tm - 0.78) / 0.22 * 0.55, dtype=np.float32))
            col = tuple(int(np.clip(v * 255.0 + 0.5, 0, 255)) for v in c)
            quad = [
                (x0 - nx * w0, y0 - ny * w0),
                (x0 + nx * w0, y0 + ny * w0),
                (x1 + nx * w1, y1 + ny * w1),
                (x1 - nx * w1, y1 - ny * w1),
            ]
            rd.polygon(quad, fill=col)
            ad.polygon(quad, fill=255)

    # 8 delicate slender stalks topped with soft tapering feathery golden-wheat seed plumes
    plume_configs = [
        (0.44, 0.17, 0.21, -0.05),
        (0.47, 0.31, 0.10, -0.03),
        (0.50, 0.48, 0.06, 0.01),
        (0.53, 0.63, 0.10, 0.03),
        (0.56, 0.80, 0.19, 0.05),
        (0.48, 0.40, 0.23, -0.02),
        (0.52, 0.71, 0.27, 0.04),
        (0.45, 0.25, 0.31, -0.04),
    ]
    plume_shade = hex_to_arr("#84754F")
    for bx, tip_x, tip_y, droop in plume_configs:
        ctrl_x = bx + (tip_x - bx) * 0.25
        ctrl_y = 1.0 - (1.0 - tip_y) * 0.90
        segs = 32
        pts = []
        for k in range(segs + 1):
            t = k / segs
            mt = 1.0 - t
            x = (mt * mt * bx + 2 * mt * t * ctrl_x + t * t * tip_x) * s
            # Gentle graceful nodding droop near the plume tip
            y = (mt * mt * 1.02 + 2 * mt * t * ctrl_y + t * t * tip_y + (t ** 4) * abs(droop) * 0.45) * s
            pts.append((x, y))
        for k in range(segs):
            t = k / segs
            c = blend_colors(sage_mid, wheat_dry, np.array(smoothstep(0.18, 0.76, np.array(t)), dtype=np.float32))
            col = tuple(int(np.clip(v * 255.0 + 0.5, 0, 255)) for v in c)
            sw = max(2, int((2.8 * (1.0 - t * 0.52)) * ss))
            rd.line([pts[k], pts[k + 1]], fill=col, width=sw)
            ad.line([pts[k], pts[k + 1]], fill=255, width=sw)

        # Soft feathery tapered panicle (dense slender almond-shaped awns hugging the curved stalk — zero dots!)
        for k in range(19, segs + 1):
            prog = (k - 19) / max(1, segs - 19)
            # Full plush middle, delicately tapered base and apex
            envelope = math.sin(math.pi * min(1.0, max(0.06, prog))) ** 0.85
            sx, sy = pts[k]
            dx = pts[min(k + 1, segs)][0] - pts[max(k - 1, 0)][0]
            dy = pts[min(k + 1, segs)][1] - pts[max(k - 1, 0)][1]
            ang = math.atan2(dy, dx)
            for side in (-1.0, 1.0):
                for sub in range(3):
                    sp_ang = ang + side * float(rng.uniform(0.14, 0.42))
                    sp_len = (14.0 + 32.0 * envelope) * ss * float(rng.uniform(0.55, 1.12))
                    sp_w = (2.2 + 3.8 * envelope) * ss * float(rng.uniform(0.75, 1.1))
                    ca, sa = math.cos(sp_ang), math.sin(sp_ang)
                    nx, ny = -sa, ca
                    mx = float(np.clip(sx + ca * sp_len * 0.48, 0.03 * s, 0.97 * s))
                    my = float(np.clip(sy + sa * sp_len * 0.48, 0.03 * s, 0.97 * s))
                    ex = float(np.clip(sx + ca * sp_len, 0.03 * s, 0.97 * s))
                    ey = float(np.clip(sy + sa * sp_len, 0.03 * s, 0.97 * s))
                    # Tapered soft wheat spikelet blade (base -> wide mid -> silky pointed awn tip)
                    spike_poly = [
                        (sx, sy),
                        (mx - nx * sp_w * 0.5, my - ny * sp_w * 0.5),
                        (ex, ey),
                        (mx + nx * sp_w * 0.5, my + ny * sp_w * 0.5),
                    ]
                    if sub == 0:
                        tcol = blend_colors(plume_shade, plume_mid, np.array(float(rng.uniform(0.25, 0.85)), dtype=np.float32))
                    else:
                        tcol = blend_colors(plume_mid, plume_hi, np.array(float(rng.uniform(0.15, 0.95)), dtype=np.float32))
                    pcol = tuple(int(np.clip(v * 255.0 + 0.5, 0, 255)) for v in tcol)
                    rd.polygon(spike_poly, fill=pcol)
                    ad.polygon(spike_poly, fill=int(215 + 35 * envelope))

    rgb_small = np.asarray(rgb_img.resize((size, size), Image.Resampling.LANCZOS), dtype=np.uint8).copy()
    alpha_small = np.asarray(alpha_img.resize((size, size), Image.Resampling.LANCZOS), dtype=np.uint8).copy()
    # Keep left, right, and top margins strictly transparent (roots emerge cleanly at bottom!)
    alpha_small[:3, :] = 0
    alpha_small[:, :3] = 0
    alpha_small[:, -3:] = 0

    rgb_clean = dilate_rgb_into_transparent(rgb_small, alpha_small, alpha_threshold=20, max_iters=160, fallback_rgb=bg_fill)
    save_rgba(np.dstack([rgb_clean, alpha_small]), TEX_DIR / "OrnamentalGrass_Albedo.png")


def gen_falling_leaf(size: int = 256) -> None:
    """256x256 RGBA single botanical olive / warm golden-amber falling leaf with midrib."""
    ss = 4
    s = size * ss
    yy, xx = np.mgrid[0:s, 0:s].astype(np.float32) / s

    # Transform to leaf-local coordinates centered at (0.50, 0.50), angled ~34 degrees
    ang = math.radians(-34.0)
    ca, sa = math.cos(ang), math.sin(ang)
    dx = xx - 0.51
    dy = yy - 0.50
    # u runs along leaf spine (-0.36 base .. +0.38 tip), v across width
    u = dx * ca + dy * sa
    v = -dx * sa + dy * ca
    # Gentle organic arch along the leaf spine
    v_curved = v - 0.042 * np.sin((u + 0.36) / 0.74 * math.pi)

    t = np.clip((u + 0.35) / 0.72, 0.0, 1.0)
    # Pointed elliptical silhouette with very faint organic edge ripple
    edge_ripple = 1.0 + 0.025 * np.sin(t * math.pi * 6.0)
    half_w = 0.168 * np.power(np.clip(np.sin(math.pi * t), 0.0, 1.0), 0.76) * (1.0 - 0.14 * t) * edge_ripple

    # Smooth signed anti-aliased leaf body alpha
    dist_body = np.where(
        (u >= -0.35) & (u <= 0.37),
        (half_w - np.abs(v_curved)),
        -0.1,
    )
    alpha_body = smoothstep(-0.0025, 0.0025, dist_body)

    # Slender petiole stem curving out from base (clipped safely to avoid RuntimeWarning)
    stem_t = np.clip((-0.33 - u) / 0.12, 0.0, 1.0)
    stem_mask = (u >= -0.45) & (u <= -0.33) & (np.abs(v_curved + 0.015 * np.power(stem_t, 1.5)) <= 0.011)
    alpha_stem = stem_mask.astype(np.float32)
    alpha_f = np.clip(np.maximum(alpha_body, alpha_stem), 0.0, 1.0)

    # Botanical olive transitioning warmly to golden-amber at sunlit outer edge and apex
    rng = np.random.default_rng(1515)
    mottle = periodic_fbm(s, 6, 6, octaves=3, persistence=0.55, rng=rng)
    olive_base = hex_to_arr("#596D3C")
    sage_mid = hex_to_arr("#7E8744")
    gold_amber = hex_to_arr("#C29542")
    warm_edge = hex_to_arr("#A86E34")
    vein_col = hex_to_arr("#4B4725")

    edge_ratio = np.clip(np.abs(v_curved) / (half_w + 1e-4), 0.0, 1.0)
    warm_mix = np.clip(0.56 * t + 0.28 * edge_ratio + 0.22 * (mottle - 0.35), 0.0, 1.0)

    rgb = blend_colors(olive_base, sage_mid, smoothstep(0.08, 0.48, warm_mix))
    rgb = blend_colors(rgb, gold_amber, smoothstep(0.38, 0.82, warm_mix))
    rgb = blend_colors(rgb, warm_edge, smoothstep(0.76, 1.0, edge_ratio * 0.7 + t * 0.45) * 0.42)

    # Subtle 3D fold shading across midrib (smoothly blended, zero hard seam)
    fold_shade = 0.96 + 0.06 * np.tanh(-v_curved * 35.0)
    rgb *= fold_shade[..., None]

    # Midrib vein + gently arching lateral veins
    midrib = 1.0 - smoothstep(0.0025, 0.0085 * (1.0 - 0.55 * t) + 0.002, np.abs(v_curved))
    midrib *= ((u >= -0.35) & (u <= 0.35)).astype(np.float32)

    lat_coord = t * 7.5 - 11.5 * np.power(np.abs(v_curved), 0.85)
    lat_phase = lat_coord % 1.0
    lat_vein = (1.0 - smoothstep(0.0, 0.095, np.minimum(lat_phase, 1.0 - lat_phase))) * 0.28
    lat_vein *= smoothstep(0.02, 0.08, np.abs(v_curved)) * (1.0 - smoothstep(0.78, 0.98, edge_ratio))
    lat_vein *= smoothstep(0.08, 0.20, t) * (1.0 - smoothstep(0.84, 0.96, t))

    vein_strength = np.clip(np.maximum(midrib * 0.78, lat_vein), 0.0, 1.0)
    rgb = blend_colors(rgb, vein_col, vein_strength)
    rgb = blend_colors(rgb, hex_to_arr("#54432B"), alpha_stem * 0.95)

    # Downsample cleanly with premult-safe separation
    rgb_img = Image.fromarray(np.clip(rgb * 255.0 + 0.5, 0, 255).astype(np.uint8), mode="RGB")
    a_img = Image.fromarray(np.clip(alpha_f * 255.0 + 0.5, 0, 255).astype(np.uint8), mode="L")
    rgb_small = np.asarray(rgb_img.resize((size, size), Image.Resampling.LANCZOS), dtype=np.uint8).copy()
    a_small = np.asarray(a_img.resize((size, size), Image.Resampling.LANCZOS), dtype=np.uint8).copy()
    a_small[:4, :] = 0
    a_small[-4:, :] = 0
    a_small[:, :4] = 0
    a_small[:, -4:] = 0

    rgb_clean = dilate_rgb_into_transparent(rgb_small, a_small, alpha_threshold=18, max_iters=96, fallback_rgb=(132, 128, 66))
    save_rgba(np.dstack([rgb_clean, a_small]), TEX_DIR / "FallingLeaf_Albedo.png")


def gen_dust_mote_sprite(size: int = 128) -> None:
    """128x128 RGBA pure-white dust mote with smooth radial Gaussian bokeh falling to 0 at r=0.48."""
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    cy = (size - 1) * 0.5
    cx = (size - 1) * 0.5
    r = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / float(size)

    # Soft Gaussian core multiplied by smooth quintic window guaranteed 0 for r >= 0.48
    gauss = np.exp(-0.5 * (r / 0.165) ** 2)
    window = 1.0 - smoothstep(0.24, 0.48, r)
    alpha = np.where(r >= 0.48, 0.0, gauss * window)
    alpha = np.clip(alpha * 255.0 + 0.5, 0, 255).astype(np.uint8)
    alpha[0, :] = 0
    alpha[-1, :] = 0
    alpha[:, 0] = 0
    alpha[:, -1] = 0

    rgb = np.full((size, size, 3), 255, dtype=np.uint8)
    save_rgba(np.dstack([rgb, alpha]), TEX_DIR / "DustMote_Sprite.png")


def gen_light_shaft_sprite(width: int = 256, height: int = 512) -> None:
    """256x512 RGBA warm-ivory volumetric light beam fading smoothly to 0 at all 4 borders."""
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    u = xx / float(width - 1)
    v = yy / float(height - 1)

    # Beam widens gently downward and peaks softly near top-center
    dx = u - 0.5
    sigma_x = 0.13 + 0.16 * v
    horiz = np.exp(-0.5 * (dx / sigma_x) ** 2)
    # Soft border window guarantees exact 0 along left/right edges
    x_win = smoothstep(0.02, 0.18, u) * (1.0 - smoothstep(0.82, 0.98, u))

    # Ultra-soft internal sunlit striations (barely perceptible, zero harsh lines)
    rays = 0.90 + 0.10 * np.cos(2.0 * math.pi * dx * 4.5 + 0.4) * np.exp(-0.5 * (dx / 0.22) ** 2)

    # Vertical envelope: soft fade-in near top, bright gently around v=0.14..0.24, tapering softly down
    v_in = smoothstep(0.015, 0.20, v)
    v_out = np.power(np.clip(1.0 - smoothstep(0.14, 0.985, v), 0.0, 1.0), 1.45)
    vert = v_in * v_out

    alpha = horiz * x_win * vert * rays
    alpha_u8 = np.clip(alpha * 255.0 + 0.5, 0, 255).astype(np.uint8)
    # Guarantee all 4 borders are strictly 0
    alpha_u8[0, :] = 0
    alpha_u8[-1, :] = 0
    alpha_u8[:, 0] = 0
    alpha_u8[:, -1] = 0

    rgb = np.empty((height, width, 3), dtype=np.uint8)
    rgb[..., 0] = 255
    rgb[..., 1] = 248
    rgb[..., 2] = 232
    save_rgba(np.dstack([rgb, alpha_u8]), TEX_DIR / "LightShaft_Sprite.png")


def gen_water_ripple_normal(size: int = 512) -> None:
    """512x512 RGB seamless multi-frequency capillary water ripple tangent-space normal map."""
    rng = np.random.default_rng(1616)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) / float(size)

    # Subtle periodic domain warp so ripples curve organically while remaining mathematically seamless
    warp_x = (periodic_fbm(size, 3, 3, octaves=3, persistence=0.50, rng=rng) - 0.5) * 0.14
    warp_y = (periodic_fbm(size, 3, 3, octaves=3, persistence=0.50, rng=rng) - 0.5) * 0.14
    wx = xx + warp_x
    wy = yy + warp_y

    # Exact integer periodic wave components across multiple directions & wavelengths
    waves = [
        (2, 1, 0.30, 0.4),
        (-1, 3, 0.24, 1.7),
        (3, -2, 0.20, 2.5),
        (4, 3, 0.14, 0.9),
        (-4, -2, 0.12, 3.1),
        (6, -3, 0.08, 1.2),
        (-3, 7, 0.07, 4.0),
        (8, 5, 0.05, 0.3),
        (-7, 6, 0.045, 2.1),
        (11, -5, 0.032, 1.5),
        (-9, -8, 0.028, 3.8),
        (14, 9, 0.020, 0.7),
    ]
    h = np.zeros((size, size), dtype=np.float32)
    for fx, fy, amp, phase in waves:
        h += amp * np.sin(math.tau * (fx * wx + fy * wy) + phase)

    # Add fine delicate capillary shimmer fBm
    cap = periodic_fbm(size, 18, 18, octaves=3, persistence=0.48, rng=rng)
    h += 0.22 * (cap - 0.5)

    h = (h - h.min()) / (h.max() - h.min() + 1e-6)
    normal = height_to_normal(h, strength=3.6)
    save_rgb(normal, TEX_DIR / "WaterRipple_Normal.png")


def gen_tree_bark(size: int = 512) -> None:
    rng = np.random.default_rng(909)
    base = hex_to_arr("#5B4B3E")
    ridge_col = hex_to_arr("#716052")
    fissure_col = hex_to_arr("#382C23")
    lichen_col = hex_to_arr("#6E7464")

    # Organic furrowed deciduous bark using anisotropic fBm (zero tiger-stripe sine waves!)
    furrow_macro = periodic_fbm(size, 6, 20, octaves=4, persistence=0.60, rng=rng)
    furrow_mid = periodic_fbm(size, 12, 36, octaves=4, persistence=0.58, rng=rng)
    plate_break = periodic_fbm(size, 22, 10, octaves=3, persistence=0.55, rng=rng)
    grain_fine = periodic_fbm(size, 64, 48, octaves=2, persistence=0.55, rng=rng)
    lichen = periodic_fbm(size, 10, 10, octaves=3, persistence=0.55, rng=rng)

    # Combine ridges and carve deep meandering vertical fissures where noise dips low
    raw = 0.50 * furrow_macro + 0.32 * furrow_mid + 0.18 * grain_fine
    ridges = smoothstep(0.26, 0.74, raw)
    fissures = 1.0 - smoothstep(0.20, 0.38, raw)
    cross_cracks = smoothstep(0.79, 0.96, plate_break) * smoothstep(0.30, 0.70, ridges)

    height = np.clip(0.18 + 0.68 * ridges + 0.14 * grain_fine - 0.32 * cross_cracks, 0.0, 1.0)

    albedo = blend_colors(fissure_col, base, smoothstep(0.14, 0.58, height))
    albedo = blend_colors(albedo, ridge_col, smoothstep(0.60, 0.95, height))
    albedo *= (1.0 - 0.18 * fissures)[..., None]

    # Delicate natural warm-gray lichen speckles on raised plates
    lichen_mask = smoothstep(0.80, 0.95, lichen) * smoothstep(0.55, 0.90, height) * 0.24
    albedo = blend_colors(albedo, lichen_col, lichen_mask)

    normal = height_to_normal(height, strength=4.2)

    save_rgb(albedo, TEX_DIR / "TreeBark_Albedo.png")
    save_rgb(normal, TEX_DIR / "TreeBark_Normal.png")


def gen_foliage(size: int = 512) -> None:
    """Organic mottled multi-tone botanical leaf texture, seamlessly tileable."""
    rng = np.random.default_rng(1010)
    mid = hex_to_arr("#4A6E3B")
    lit = hex_to_arr("#668C4E")
    deep = hex_to_arr("#355228")
    spark = hex_to_arr("#84A664")

    # Base mottled depth field
    macro = periodic_fbm(size, 6, 6, octaves=4, persistence=0.55, rng=rng)
    micro = periodic_fbm(size, 32, 32, octaves=3, persistence=0.60, rng=rng)
    canvas_arr = blend_colors(deep, mid, smoothstep(0.15, 0.72, macro * 0.7 + micro * 0.3))

    # Convert to PIL and stamp seamlessly wrapped elliptical botanical leaves
    img = Image.fromarray(np.clip(canvas_arr * 255.0 + 0.5, 0, 255).astype(np.uint8), mode="RGB")
    draw = ImageDraw.Draw(img)

    num_leaves = 1350
    for i in range(num_leaves):
        cx = float(rng.uniform(0, size))
        cy = float(rng.uniform(0, size))
        rx = float(rng.uniform(7.0, 20.0))
        ry = float(rng.uniform(4.5, 11.5))
        angle = float(rng.uniform(0.0, math.tau))

        # Back-to-front depth layering: darker inner leaves first, sunlit outer leaves last
        depth = i / num_leaves
        t = float(np.clip(depth * 0.75 + rng.uniform(-0.18, 0.25), 0.0, 1.0))
        if t < 0.45:
            col = blend_colors(deep, mid, np.array(t / 0.45, dtype=np.float32))
        elif t < 0.85:
            col = blend_colors(mid, lit, np.array((t - 0.45) / 0.40, dtype=np.float32))
        else:
            col = blend_colors(lit, spark, np.array((t - 0.85) / 0.15, dtype=np.float32))
        # Subtle warm/cool hue jitter
        col = np.clip(col * rng.uniform(0.92, 1.08), 0.0, 1.0)
        fill = tuple(int(c * 255.0 + 0.5) for c in col)

        # Build pointed almond leaf polygon
        pts = []
        steps = 10
        ca, sa = math.cos(angle), math.sin(angle)
        for s in range(steps):
            th = math.tau * s / steps
            lx = math.cos(th) * rx
            ly = math.sin(th) * ry * (1.0 - 0.25 * abs(math.cos(th)))
            px = cx + lx * ca - ly * sa
            py = cy + lx * sa + ly * ca
            pts.append((px, py))

        # Wrap across tile edges for seamless tiling
        for ox in (-size, 0, size):
            for oy in (-size, 0, size):
                shifted = [(px + ox, py + oy) for (px, py) in pts]
                xs = [p[0] for p in shifted]
                ys = [p[1] for p in shifted]
                if max(xs) < -2 or min(xs) > size + 2 or max(ys) < -2 or min(ys) > size + 2:
                    continue
                draw.polygon(shifted, fill=fill)

        # Subtle central midrib highlight on sunlit leaves
        if depth > 0.55 and rng.random() < 0.45:
            vein_col = tuple(min(255, int(c * 1.15)) for c in fill)
            x0 = cx - rx * 0.65 * ca
            y0 = cy - rx * 0.65 * sa
            x1 = cx + rx * 0.65 * ca
            y1 = cy + rx * 0.65 * sa
            for ox in (-size, 0, size):
                for oy in (-size, 0, size):
                    if -20 <= x0 + ox <= size + 20 and -20 <= y0 + oy <= size + 20:
                        draw.line([(x0 + ox, y0 + oy), (x1 + ox, y1 + oy)], fill=vein_col, width=1)

    save_rgb(np.asarray(img, dtype=np.uint8), TEX_DIR / "Foliage_Albedo.png")


# ---------------------------------------------------------------------------
# A.11 Minimalist Nordic/Bauhaus Architectural Wall Art (768x1024)
# ---------------------------------------------------------------------------

def _apply_canvas_weave(img: Image.Image, seed: int) -> np.ndarray:
    """Blend a delicate woven linen canvas texture and gallery paper warmth onto artwork."""
    rng = np.random.default_rng(seed)
    arr = np.asarray(img, dtype=np.float32) / 255.0
    h, w, _ = arr.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)

    warp = np.sin(2.0 * np.pi * xx / 4.0) * 0.5 + 0.5
    weft = np.sin(2.0 * np.pi * yy / 4.0) * 0.5 + 0.5
    weave = 0.5 * warp + 0.5 * weft
    grain = periodic_fbm(512, 24, 24, octaves=3, persistence=0.55, rng=rng, height=h, width=w)

    # Gentle organic matte canvas feel
    mod = 0.968 + 0.036 * weave + 0.034 * (grain - 0.5)
    arr = np.clip(arr * mod[..., None], 0.0, 1.0)
    return arr


def _make_art_base(w: int = 768, h: int = 1024, bg: str = "#F4EFE6") -> tuple[Image.Image, ImageDraw.ImageDraw, int]:
    ss = 2
    img = Image.new("RGB", (w * ss, h * ss), hex_to_rgb(bg))
    draw = ImageDraw.Draw(img)
    return img, draw, ss


def gen_art_canvases() -> None:
    w, h = 768, 1024

    # --- ArtCanvas_1: Terracotta Arch, Sage Horizon & Charcoal Sun (Nordic Warmth) ---
    img, d, s = _make_art_base(w, h, "#F3EDE2")
    cream = hex_to_rgb("#FAF6EF")
    terracotta = hex_to_rgb("#C45D3E")
    clay_soft = hex_to_rgb("#DCA282")
    sage = hex_to_rgb("#647F68")
    charcoal = hex_to_rgb("#232528")
    sand = hex_to_rgb("#DFD4C2")

    # Inner gallery mat rectangle
    d.rectangle([68 * s, 72 * s, (w - 68) * s, (h - 72) * s], fill=cream)
    # Soft sand upper backdrop block
    d.rectangle([118 * s, 128 * s, (w - 118) * s, 690 * s], fill=sand)
    # Tall terracotta arch
    arch_x0, arch_x1 = 176 * s, 514 * s
    arch_r = (arch_x1 - arch_x0) // 2
    d.pieslice([arch_x0, 224 * s, arch_x1, 224 * s + 2 * arch_r], 180, 360, fill=terracotta)
    d.rectangle([arch_x0, 224 * s + arch_r, arch_x1, 830 * s], fill=terracotta)
    # Recessed cream inner arch portal
    in_x0, in_x1 = 278 * s, 444 * s
    in_r = (in_x1 - in_x0) // 2
    d.pieslice([in_x0, 442 * s, in_x1, 442 * s + 2 * in_r], 180, 360, fill=cream)
    d.rectangle([in_x0, 442 * s + in_r, in_x1, 830 * s], fill=cream)
    # Balanced sage lower block overlapping base
    d.rectangle([384 * s, 588 * s, 650 * s, 830 * s], fill=sage)
    # Soft clay semicircle rising inside sage block
    d.pieslice([432 * s, 710 * s, 608 * s, 886 * s], 180, 360, fill=clay_soft)
    # Crisp charcoal floating sun disc
    d.ellipse([486 * s, 186 * s, 604 * s, 304 * s], fill=charcoal)
    # Minimal architectural hairline
    d.line([(118 * s, 886 * s), (650 * s, 886 * s)], fill=charcoal, width=3 * s)
    d.rectangle([68 * s, 72 * s, (w - 68) * s, (h - 72) * s], outline=hex_to_rgb("#DDD3C3"), width=2 * s)

    out1 = img.resize((w, h), Image.Resampling.LANCZOS)
    save_rgb(_apply_canvas_weave(out1, 1101), TEX_DIR / "ArtCanvas_1.png")

    # --- ArtCanvas_2: Deep Indigo Bauhaus Balance & Cream Curves ---
    img, d, s = _make_art_base(w, h, "#EFEBE3")
    indigo = hex_to_rgb("#243A57")
    slate_blue = hex_to_rgb("#546E85")
    ochre = hex_to_rgb("#CF9B55")
    charcoal = hex_to_rgb("#1F2329")
    cream = hex_to_rgb("#F7F3EB")

    d.rectangle([66 * s, 70 * s, (w - 66) * s, (h - 70) * s], fill=cream)
    # Top-left deep indigo quarter circle
    d.pieslice([-120 * s, 116 * s, 596 * s, 832 * s], 270, 360, fill=indigo)
    # Offset right vertical indigo monolith
    d.rectangle([450 * s, 118 * s, 646 * s, 514 * s], fill=indigo)
    # Soft ochre full circle counterweight
    d.ellipse([142 * s, 526 * s, 386 * s, 770 * s], fill=ochre)
    # Slate blue horizontal half-arch / capsule bar
    d.rounded_rectangle([264 * s, 616 * s, 646 * s, 796 * s], radius=90 * s, fill=slate_blue)
    # Clean charcoal geometric arc line
    d.arc([164 * s, 198 * s, 578 * s, 612 * s], 180, 315, fill=charcoal, width=6 * s)
    # Small cream moon cutout on monolith
    d.ellipse([498 * s, 168 * s, 598 * s, 268 * s], fill=cream)
    # Lower horizontal structural bar + hairline
    d.rectangle([122 * s, 846 * s, 646 * s, 868 * s], fill=charcoal)
    d.rectangle([66 * s, 70 * s, (w - 66) * s, (h - 70) * s], outline=hex_to_rgb("#D9D1C4"), width=2 * s)

    out2 = img.resize((w, h), Image.Resampling.LANCZOS)
    save_rgb(_apply_canvas_weave(out2, 1102), TEX_DIR / "ArtCanvas_2.png")

    # --- ArtCanvas_3: Organic Sage & Travertine Layered Forms ---
    img, d, s = _make_art_base(w, h, "#F4F0E9")
    sage_dark = hex_to_rgb("#3D5B47")
    sage_soft = hex_to_rgb("#88A08B")
    terracotta = hex_to_rgb("#C46C4E")
    linen = hex_to_rgb("#E3DACB")
    charcoal = hex_to_rgb("#26282B")

    d.rectangle([66 * s, 70 * s, (w - 66) * s, (h - 70) * s], fill=hex_to_rgb("#FAF7F1"))
    # Organic layered stone-like blob 1 (linen top-right)
    d.rounded_rectangle([240 * s, 130 * s, 644 * s, 560 * s], radius=190 * s, fill=linen)
    # Organic sage leaf/pebble form (left vertical)
    d.rounded_rectangle([122 * s, 264 * s, 434 * s, 844 * s], radius=156 * s, fill=sage_soft)
    # Deep sage lower curve sweeping right
    d.pieslice([210 * s, 492 * s, 790 * s, 1072 * s], 180, 270, fill=sage_dark)
    d.rectangle([500 * s, 492 * s, 646 * s, 782 * s], fill=sage_dark)
    # Refined terracotta oval accent floating at focal point
    d.ellipse([362 * s, 304 * s, 548 * s, 490 * s], fill=terracotta)
    # Delicate charcoal botanical stem arcs
    d.line([(278 * s, 844 * s), (278 * s, 396 * s)], fill=charcoal, width=4 * s)
    d.arc([204 * s, 456 * s, 352 * s, 604 * s], 195, 345, fill=charcoal, width=3 * s)
    d.arc([204 * s, 564 * s, 352 * s, 712 * s], 15, 165, fill=charcoal, width=3 * s)
    # Bottom minimal rule & framing
    d.line([(122 * s, 892 * s), (646 * s, 892 * s)], fill=hex_to_rgb("#C9BFAE"), width=3 * s)
    d.rectangle([66 * s, 70 * s, (w - 66) * s, (h - 70) * s], outline=hex_to_rgb("#DDD5C8"), width=2 * s)

    out3 = img.resize((w, h), Image.Resampling.LANCZOS)
    save_rgb(_apply_canvas_weave(out3, 1103), TEX_DIR / "ArtCanvas_3.png")


# ---------------------------------------------------------------------------
# B. Museum-Grade Architectural Signage PNGs (1600x1000, rendered at 2x)
# ---------------------------------------------------------------------------

SIGN_W, SIGN_H = 1600, 1000
SS = 2  # Supersampling factor for razor-sharp typography & rounded corners

PALETTE = {
    "bg": hex_to_rgb("#FAF8F4"),
    "panel": hex_to_rgb("#F2EFE8"),
    "panel_white": hex_to_rgb("#FFFFFF"),
    "border": hex_to_rgb("#DDD6C9"),
    "border_strong": hex_to_rgb("#C7BFAF"),
    "ink": hex_to_rgb("#1A1D21"),
    "slate": hex_to_rgb("#565C64"),
    "muted": hex_to_rgb("#7A7E85"),
    "terracotta": hex_to_rgb("#C85A3A"),
    "terracotta_soft": hex_to_rgb("#F5E7E1"),
    "sage": hex_to_rgb("#4C7560"),
    "sage_soft": hex_to_rgb("#E7EFEA"),
    "teal": hex_to_rgb("#355E6B"),
    "teal_soft": hex_to_rgb("#E4EDF0"),
}


class SignCanvas:
    """Museum placard helper with 2x supersampling and strict bounding-box verification."""

    def __init__(self, name: str, accent_hex: str) -> None:
        self.name = name
        self.accent = hex_to_rgb(accent_hex)
        self.img = Image.new("RGB", (SIGN_W * SS, SIGN_H * SS), PALETTE["bg"])
        self.draw = ImageDraw.Draw(self.img)
        self.text_boxes: list[tuple[str, tuple[int, int, int, int]]] = []

        # Outer refined archival double frame
        pad = 32
        self.draw.rounded_rectangle(
            [pad * SS, pad * SS, (SIGN_W - pad) * SS, (SIGN_H - pad) * SS],
            radius=22 * SS,
            outline=PALETTE["border"],
            width=3 * SS,
            fill=PALETTE["bg"],
        )
        # Subtle top accent bar inset within frame
        self.draw.rounded_rectangle(
            [(pad + 26) * SS, (pad + 2) * SS, (SIGN_W - pad - 26) * SS, (pad + 9) * SS],
            radius=4 * SS,
            fill=self.accent,
        )

    def _scaled_font(self, weight: str, size: int) -> ImageFont.FreeTypeFont:
        return load_font(weight, size * SS)

    def measure(self, text: str, weight: str, size: int) -> tuple[int, int]:
        f = self._scaled_font(weight, size)
        bb = self.draw.textbbox((0, 0), text, font=f)
        return (bb[2] - bb[0]) // SS, (bb[3] - bb[1]) // SS

    def wrap_text(self, text: str, weight: str, size: int, max_width: int) -> list[str]:
        words = text.split()
        lines: list[str] = []
        cur = ""
        for word in words:
            trial = word if not cur else f"{cur} {word}"
            tw, _ = self.measure(trial, weight, size)
            if tw <= max_width or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)
        return lines

    def _record_and_check(self, label: str, bbox_ss: tuple[int, int, int, int], bounds: tuple[int, int, int, int] | None = None) -> None:
        x0, y0, x1, y1 = (c // SS for c in bbox_ss)
        bx0, by0, bx1, by1 = bounds if bounds is not None else (48, 44, SIGN_W - 48, SIGN_H - 44)
        if x0 < bx0 or y0 < by0 or x1 > bx1 or y1 > by1:
            raise ValueError(
                f"[{self.name}] Text '{label}' overflows bounds {bounds or (bx0, by0, bx1, by1)}: got {(x0, y0, x1, y1)}"
            )
        self.text_boxes.append((label, (x0, y0, x1, y1)))

    def draw_text(
        self,
        xy: tuple[int, int],
        text: str,
        weight: str,
        size: int,
        color: tuple[int, int, int],
        anchor: str = "la",
        bounds: tuple[int, int, int, int] | None = None,
    ) -> tuple[int, int, int, int]:
        f = self._scaled_font(weight, size)
        pos = (xy[0] * SS, xy[1] * SS)
        bbox = self.draw.textbbox(pos, text, font=f, anchor=anchor)
        self.draw.text(pos, text, font=f, fill=color, anchor=anchor)
        self._record_and_check(text[:36], bbox, bounds=bounds)
        return tuple(c // SS for c in bbox)

    def draw_wrapped(
        self,
        x: int,
        y: int,
        text: str,
        weight: str,
        size: int,
        color: tuple[int, int, int],
        max_width: int,
        line_gap: int = 12,
        align: str = "left",
        bounds: tuple[int, int, int, int] | None = None,
    ) -> int:
        lines = self.wrap_text(text, weight, size, max_width)
        cy = y
        for line in lines:
            if align == "center":
                bb = self.draw_text((x + max_width // 2, cy), line, weight, size, color, anchor="ma", bounds=bounds)
            else:
                bb = self.draw_text((x, cy), line, weight, size, color, anchor="la", bounds=bounds)
            cy = bb[3] + line_gap
        return cy

    def draw_pill_badge(self, x: int, y: int, label: str, fill_hex: str, size: int = 23) -> tuple[int, int, int, int]:
        pad_x, pad_y = 26, 12
        tw, th = self.measure(label, "bold", size)
        box = (x, y, x + tw + pad_x * 2, y + th + pad_y * 2 + 4)
        self.draw.rounded_rectangle(
            [box[0] * SS, box[1] * SS, box[2] * SS, box[3] * SS],
            radius=((box[3] - box[1]) // 2) * SS,
            fill=hex_to_rgb(fill_hex),
        )
        cy = (box[1] + box[3]) // 2
        self.draw_text((box[0] + pad_x, cy), label, "bold", size, (255, 255, 255), anchor="lm", bounds=box)
        return box

    def draw_header(self, badge_text: str, badge_hex: str, title: str, title_size: int = 62, left: int = 96) -> int:
        badge_box = self.draw_pill_badge(left, 82, badge_text, badge_hex, size=22)
        ty = badge_box[3] + 28
        max_w = SIGN_W - left * 2
        bottom = self.draw_wrapped(left, ty, title, "bold", title_size, PALETTE["ink"], max_w, line_gap=10)
        rule_y = bottom + 24
        self.draw.line([(left * SS, rule_y * SS), ((SIGN_W - left) * SS, rule_y * SS)], fill=PALETTE["border"], width=2 * SS)
        return rule_y

    def draw_note_box(self, x: int, y: int, w: int, h: int, label: str, body: str, tone: str = "sage") -> None:
        bg = PALETTE["sage_soft"] if tone == "sage" else PALETTE["terracotta_soft"]
        fg = PALETTE["sage"] if tone == "sage" else PALETTE["terracotta"]
        box = (x, y, x + w, y + h)
        self.draw.rounded_rectangle(
            [x * SS, y * SS, (x + w) * SS, (y + h) * SS],
            radius=18 * SS,
            fill=bg,
            outline=fg,
            width=2 * SS,
        )
        # Left vertical bar accent
        self.draw.rounded_rectangle(
            [(x + 2) * SS, (y + 18) * SS, (x + 12) * SS, (y + h - 18) * SS],
            radius=5 * SS,
            fill=fg,
        )
        # Check circle icon
        cx, cy, r = x + 56, y + h // 2, 22
        self.draw.ellipse([(cx - r) * SS, (cy - r) * SS, (cx + r) * SS, (cy + r) * SS], fill=fg)
        self.draw.line(
            [(cx - 9) * SS, (cy + 1) * SS, (cx - 2) * SS, (cy + 8) * SS, (cx + 10) * SS, (cy - 7) * SS],
            fill=(255, 255, 255),
            width=4 * SS,
            joint="curve",
        )
        tx = x + 100
        # Label + body centered vertically
        self.draw_text((tx, y + h // 2 - 20), label, "bold", 21, fg, anchor="lm", bounds=box)
        self.draw_text((tx, y + h // 2 + 18), body, "demi", 34, PALETTE["ink"], anchor="lm", bounds=box)

    def finalize(self, path: Path, seed: int) -> None:
        # Verify zero pairwise unintended overlaps between text boxes
        n = len(self.text_boxes)
        for i in range(n):
            la, a = self.text_boxes[i]
            for j in range(i + 1, n):
                lb, b = self.text_boxes[j]
                ox = min(a[2], b[2]) - max(a[0], b[0])
                oy = min(a[3], b[3]) - max(a[1], b[1])
                if ox > 2 and oy > 2:
                    raise ValueError(f"[{self.name}] Overlapping text: '{la}' {a} vs '{lb}' {b}")

        down = self.img.resize((SIGN_W, SIGN_H), Image.Resampling.LANCZOS)
        # Extremely subtle archival cotton paper texture (±1.2 RGB levels)
        rng = np.random.default_rng(seed)
        arr = np.asarray(down, dtype=np.float32)
        grain = rng.normal(0.0, 0.9, size=(SIGN_H, SIGN_W, 1)).astype(np.float32)
        arr = np.clip(arr + grain, 0, 255).astype(np.uint8)
        save_rgb(arr, path)


def gen_sign_w0_welcome() -> None:
    s = SignCanvas("Sign_W0_Welcome", "#C85A3A")
    rule_y = s.draw_header(
        "GAZEVOICE STUDY",
        "#C85A3A",
        "Welcome to the 3D Editing Pavilion",
        title_size=60,
    )

    # Two balanced side-by-side control columns
    left = 96
    gap = 40
    col_w = (SIGN_W - left * 2 - gap) // 2
    col_y = rule_y + 38
    col_h = 468

    cols = [
        (
            "2D Desktop Mode",
            "#355E6B",
            [
                "Move mouse to look at object",
                "Just speak naturally (hands-free)",
                "Keys 0–4 jump between rooms",
                "Right-drag + WASD to walk",
            ],
        ),
        (
            "3D VR Mode",
            "#4C7560",
            [
                "Look at object in headset",
                "Just speak naturally (hands-free)",
                "Thumbstick / teleport to move",
                "Edits persist after Play stops",
            ],
        ),
    ]

    for idx, (heading, accent_hex, items) in enumerate(cols):
        cx = left + idx * (col_w + gap)
        box = (cx, col_y, cx + col_w, col_y + col_h)
        s.draw.rounded_rectangle(
            [cx * SS, col_y * SS, (cx + col_w) * SS, (col_y + col_h) * SS],
            radius=20 * SS,
            fill=PALETTE["panel_white"],
            outline=PALETTE["border"],
            width=2 * SS,
        )
        # Subtle colored top stripe inside card
        s.draw.rounded_rectangle(
            [(cx + 28) * SS, (col_y + 24) * SS, (cx + 120) * SS, (col_y + 31) * SS],
            radius=4 * SS,
            fill=hex_to_rgb(accent_hex),
        )
        s.draw_text((cx + 36, col_y + 52), heading, "bold", 38, PALETTE["ink"], anchor="la", bounds=box)
        s.draw.line(
            [(cx + 36) * SS, (col_y + 114) * SS, (cx + col_w - 36) * SS, (col_y + 114) * SS],
            fill=PALETTE["border"],
            width=2 * SS,
        )

        iy = col_y + 150
        for item in items:
            # Crisp bullet dot in card accent color
            bx, by, r = cx + 46, iy + 22, 7
            s.draw.ellipse([(bx - r) * SS, (by - r) * SS, (bx + r) * SS, (by + r) * SS], fill=hex_to_rgb(accent_hex))
            s.draw_text((cx + 72, iy), item, "medium", 32, PALETTE["ink"], anchor="la", bounds=box)
            iy += 76

    # Footer bar listing all 5 rooms
    fy, fh = 816, 102
    fbox = (left, fy, SIGN_W - left, fy + fh)
    s.draw.rounded_rectangle(
        [fbox[0] * SS, fbox[1] * SS, fbox[2] * SS, fbox[3] * SS],
        radius=16 * SS,
        fill=PALETTE["panel"],
        outline=PALETTE["border"],
        width=2 * SS,
    )
    footer = "5 Rooms:  W0 Warm-Up  ·  T1 Vases  ·  T2 Sofa  ·  T3 Chairs  ·  T4 Desk"
    s.draw_text((SIGN_W // 2, fy + fh // 2), footer, "demi", 31, PALETTE["slate"], anchor="mm", bounds=fbox)

    s.finalize(SIGN_DIR / "Sign_W0_Welcome.png", 2001)


def gen_sign_w0_task() -> None:
    s = SignCanvas("Sign_W0_Task", "#4C7560")
    rule_y = s.draw_header(
        "ROOM 0 · WARM-UP · NOT SCORED",
        "#4C7560",
        "Practice Selection & Undo",
        title_size=62,
    )

    left = 96
    steps = [
        ("1", "Look at any practice object on the plinth (Sphere, Sculpture, or Bowl)."),
        ("2", 'Speak naturally: "Make this blue."'),
        ("3", 'Speak naturally: "Undo" to restore it.'),
        ("4", "Walk out into the courtyard toward your first assigned room."),
    ]

    cy = rule_y + 44
    card_h = 128
    gap = 24
    for num, text in steps:
        box = (left, cy, SIGN_W - left, cy + card_h)
        s.draw.rounded_rectangle(
            [box[0] * SS, box[1] * SS, box[2] * SS, box[3] * SS],
            radius=18 * SS,
            fill=PALETTE["panel_white"],
            outline=PALETTE["border"],
            width=2 * SS,
        )
        # Number medallion
        mx, my, r = left + 56, cy + card_h // 2, 30
        s.draw.ellipse([(mx - r) * SS, (my - r) * SS, (mx + r) * SS, (my + r) * SS], fill=PALETTE["sage"])
        s.draw_text((mx, my + 1), num, "bold", 34, (255, 255, 255), anchor="mm", bounds=(mx - r, my - r, mx + r, my + r))

        # Step text (wrap cleanly if needed, vertically centered)
        lines = s.wrap_text(text, "demi", 36, SIGN_W - left * 2 - 140)
        if len(lines) == 1:
            s.draw_text((left + 114, my), lines[0], "demi", 36, PALETTE["ink"], anchor="lm", bounds=box)
        else:
            start_y = my - ((len(lines) - 1) * 46) // 2
            for k, line in enumerate(lines):
                s.draw_text((left + 114, start_y + k * 46), line, "demi", 35, PALETTE["ink"], anchor="lm", bounds=box)
        cy += card_h + gap

    # Subtle bottom reminder
    s.draw_text(
        (SIGN_W // 2, 916),
        "Take a moment to get comfortable — edits here do not affect scored tasks.",
        "medium",
        26,
        PALETTE["slate"],
        anchor="mm",
    )
    s.finalize(SIGN_DIR / "Sign_W0_Task.png", 2002)


def gen_sign_t1_task() -> None:
    s = SignCanvas("Sign_T1_Task", "#C85A3A")
    rule_y = s.draw_header(
        "ROOM 1 · TASK T1",
        "#C85A3A",
        "Resize & Rotate Only the Middle Vase",
        title_size=60,
    )

    left = 96
    # Spacious high-impact primary instruction card
    cy, ch = rule_y + 52, 340
    pbox = (left, cy, SIGN_W - left, cy + ch)
    s.draw.rounded_rectangle(
        [pbox[0] * SS, pbox[1] * SS, pbox[2] * SS, pbox[3] * SS],
        radius=22 * SS,
        fill=PALETTE["panel_white"],
        outline=PALETTE["border"],
        width=2 * SS,
    )
    s.draw_text((left + 56, cy + 50), "TASK INSTRUCTION", "bold", 23, PALETTE["terracotta"], anchor="la", bounds=pbox)

    instr = "Rotate ONLY the middle white vase 90 degrees and scale it 1.5x taller on the credenza."
    s.draw_wrapped(left + 56, cy + 108, instr, "demi", 49, PALETTE["ink"], SIGN_W - left * 2 - 112, line_gap=20, bounds=pbox)

    # Small minimalist icon cue (3 vases, middle highlighted) on right bottom of card? No, keep card serene and uncluttered!
    # Check / note box below
    s.draw_note_box(
        left,
        cy + ch + 44,
        SIGN_W - left * 2,
        140,
        "CHECK BEFORE LEAVING",
        "Leave the left and right vases untouched.",
        tone="sage",
    )

    s.draw_text(
        (left, 908),
        "Tip: Look directly at the center vase as you speak.",
        "medium",
        26,
        PALETTE["slate"],
        anchor="lm",
    )
    s.finalize(SIGN_DIR / "Sign_T1_Task.png", 2003)


def gen_sign_t2_task() -> None:
    s = SignCanvas("Sign_T2_Task", "#C85A3A")
    rule_y = s.draw_header(
        "ROOM 2 · TASK T2",
        "#C85A3A",
        "Recolor Modular Sofa Cushions & Frame",
        title_size=58,
    )

    left = 96
    # Primary instruction panel
    cy, ch = rule_y + 40, 272
    pbox = (left, cy, SIGN_W - left, cy + ch)
    s.draw.rounded_rectangle(
        [pbox[0] * SS, pbox[1] * SS, pbox[2] * SS, pbox[3] * SS],
        radius=22 * SS,
        fill=PALETTE["panel_white"],
        outline=PALETTE["border"],
        width=2 * SS,
    )
    s.draw_text((left + 54, cy + 40), "TASK INSTRUCTION", "bold", 22, PALETTE["terracotta"], anchor="la", bounds=pbox)
    instr = "Recolor the 3 seat cushions Red, Yellow, and Blue, and turn the outer frame Deep Green."
    s.draw_wrapped(left + 54, cy + 92, instr, "demi", 45, PALETTE["ink"], SIGN_W - left * 2 - 108, line_gap=18, bounds=pbox)

    # Compact visual swatch row (4 crisp labeled color chips)
    sy = cy + ch + 40
    s.draw_text((left, sy), "TARGET COLOR PALETTE", "bold", 22, PALETTE["slate"], anchor="la")

    swatches = [
        ("Red", "Seat Cushion 1", "#C63B32"),
        ("Yellow", "Seat Cushion 2", "#E3B634"),
        ("Blue", "Seat Cushion 3", "#2F63A8"),
        ("Deep Green", "Outer Frame", "#265942"),
    ]
    chip_y = sy + 42
    chip_gap = 28
    chip_w = (SIGN_W - left * 2 - chip_gap * 3) // 4
    chip_h = 250

    for i, (cname, part, hex_c) in enumerate(swatches):
        x0 = left + i * (chip_w + chip_gap)
        box = (x0, chip_y, x0 + chip_w, chip_y + chip_h)
        s.draw.rounded_rectangle(
            [box[0] * SS, box[1] * SS, box[2] * SS, box[3] * SS],
            radius=20 * SS,
            fill=PALETTE["panel_white"],
            outline=PALETTE["border"],
            width=2 * SS,
        )
        # Color chip fill inside top half
        pad = 16
        sw_h = 132
        s.draw.rounded_rectangle(
            [(x0 + pad) * SS, (chip_y + pad) * SS, (x0 + chip_w - pad) * SS, (chip_y + pad + sw_h) * SS],
            radius=14 * SS,
            fill=hex_to_rgb(hex_c),
        )
        if hex_c == "#E3B634":
            # Gentle border on yellow swatch for crispness
            s.draw.rounded_rectangle(
                [(x0 + pad) * SS, (chip_y + pad) * SS, (x0 + chip_w - pad) * SS, (chip_y + pad + sw_h) * SS],
                radius=14 * SS,
                outline=hex_to_rgb("#C89E22"),
                width=2 * SS,
            )
        s.draw_text((x0 + 24, chip_y + pad + sw_h + 24), cname, "bold", 34, PALETTE["ink"], anchor="la", bounds=box)
        s.draw_text((x0 + 24, chip_y + pad + sw_h + 68), part, "medium", 23, PALETTE["slate"], anchor="la", bounds=box)

    s.finalize(SIGN_DIR / "Sign_T2_Task.png", 2004)


def gen_sign_t3_task() -> None:
    s = SignCanvas("Sign_T3_Task", "#C85A3A")
    rule_y = s.draw_header(
        "ROOM 3 · TASK T3",
        "#C85A3A",
        "Move Both Beige Chairs to Coffee Table",
        title_size=58,
    )

    left = 96
    cy, ch = rule_y + 52, 340
    pbox = (left, cy, SIGN_W - left, cy + ch)
    s.draw.rounded_rectangle(
        [pbox[0] * SS, pbox[1] * SS, pbox[2] * SS, pbox[3] * SS],
        radius=22 * SS,
        fill=PALETTE["panel_white"],
        outline=PALETTE["border"],
        width=2 * SS,
    )
    s.draw_text((left + 56, cy + 50), "TASK INSTRUCTION", "bold", 23, PALETTE["terracotta"], anchor="la", bounds=pbox)
    instr = "Move ONLY the 2 warm-beige dining chairs so they flank and face the coffee table on the rug."
    s.draw_wrapped(left + 56, cy + 108, instr, "demi", 49, PALETTE["ink"], SIGN_W - left * 2 - 112, line_gap=20, bounds=pbox)

    s.draw_note_box(
        left,
        cy + ch + 44,
        SIGN_W - left * 2,
        140,
        "CHECK BEFORE LEAVING",
        "Leave the 2 dark-blue chairs untouched.",
        tone="sage",
    )

    s.draw_text(
        (left, 908),
        "Tip: Position both warm-beige chairs neatly opposite each other across the table.",
        "medium",
        26,
        PALETTE["slate"],
        anchor="lm",
    )
    s.finalize(SIGN_DIR / "Sign_T3_Task.png", 2005)


def gen_sign_t4_task() -> None:
    s = SignCanvas("Sign_T4_Task", "#C85A3A")
    rule_y = s.draw_header(
        "ROOM 4 · TASK T4",
        "#C85A3A",
        "Create & Place a Modern Desk Lamp",
        title_size=60,
    )

    left = 96
    cy, ch = rule_y + 52, 340
    pbox = (left, cy, SIGN_W - left, cy + ch)
    s.draw.rounded_rectangle(
        [pbox[0] * SS, pbox[1] * SS, pbox[2] * SS, pbox[3] * SS],
        radius=22 * SS,
        fill=PALETTE["panel_white"],
        outline=PALETTE["border"],
        width=2 * SS,
    )
    s.draw_text((left + 56, cy + 50), "TASK INSTRUCTION", "bold", 23, PALETTE["terracotta"], anchor="la", bounds=pbox)
    instr = "Create and place a small warm modern desk lamp flush on the empty right corner of the desk."
    s.draw_wrapped(left + 56, cy + 108, instr, "demi", 49, PALETTE["ink"], SIGN_W - left * 2 - 112, line_gap=20, bounds=pbox)

    s.draw_note_box(
        left,
        cy + ch + 44,
        SIGN_W - left * 2,
        140,
        "PLACEMENT QUALITY CHECK",
        "No floating gap above the desk and no clipping into the wood.",
        tone="terracotta",
    )

    s.draw_text(
        (left, 908),
        "Tip: Verify the lamp base sits cleanly on the walnut tabletop from multiple angles.",
        "medium",
        26,
        PALETTE["slate"],
        anchor="lm",
    )
    s.finalize(SIGN_DIR / "Sign_T4_Task.png", 2006)


def gen_sign_courtyard_map() -> None:
    s = SignCanvas("Sign_Courtyard_Map", "#355E6B")
    rule_y = s.draw_header(
        "PAVILION DIRECTORY",
        "#355E6B",
        "Courtyard Wayfinding Map",
        title_size=60,
    )

    # Map canvas framing matching the real U-shaped pavilion layout
    mx0, my0, mx1, my1 = 96, rule_y + 30, SIGN_W - 96, 876
    s.draw.rounded_rectangle(
        [mx0 * SS, my0 * SS, mx1 * SS, my1 * SS],
        radius=24 * SS,
        fill=hex_to_rgb("#F0ECE3"),
        outline=PALETTE["border"],
        width=2 * SS,
    )

    # Subtle architectural paver grid lines inside courtyard
    for gx in range(mx0 + 48, mx1, 64):
        s.draw.line([(gx * SS, (my0 + 16) * SS), (gx * SS, (my1 - 16) * SS)], fill=hex_to_rgb("#E5DFD3"), width=1 * SS)
    for gy in range(my0 + 48, my1, 64):
        s.draw.line([((mx0 + 16) * SS, gy * SS), ((mx1 - 16) * SS, gy * SS)], fill=hex_to_rgb("#E5DFD3"), width=1 * SS)

    # U-shaped architectural room layout geometry
    room_w, room_h = 344, 178
    lx0 = mx0 + 52
    rx0 = mx1 - 52 - room_w
    top_y = my0 + 44
    bot_y = top_y + room_h + 44

    # W0 Warm-Up bottom center
    w0_w, w0_h = 468, 128
    w0_x0 = (mx0 + mx1 - w0_w) // 2
    w0_y0 = my1 - w0_h - 32

    # Central sunlit courtyard + reflecting pool
    court_x0, court_x1 = lx0 + room_w + 46, rx0 - 46
    court_y0, court_y1 = top_y + 20, w0_y0 - 46
    s.draw.rounded_rectangle(
        [court_x0 * SS, court_y0 * SS, court_x1 * SS, court_y1 * SS],
        radius=22 * SS,
        fill=hex_to_rgb("#E5E9DF"),
        outline=hex_to_rgb("#BCC6B4"),
        width=3 * SS,
    )

    # Stylized reflecting pool in center of courtyard
    pool_w, pool_h = 286, 130
    px0 = (court_x0 + court_x1 - pool_w) // 2
    py0 = court_y0 + 56
    # Stone coping border
    s.draw.rounded_rectangle(
        [(px0 - 12) * SS, (py0 - 12) * SS, (px0 + pool_w + 12) * SS, (py0 + pool_h + 12) * SS],
        radius=16 * SS,
        fill=hex_to_rgb("#D5CEC0"),
    )
    # Pool water
    s.draw.rounded_rectangle(
        [px0 * SS, py0 * SS, (px0 + pool_w) * SS, (py0 + pool_h) * SS],
        radius=10 * SS,
        fill=hex_to_rgb("#7BA3AE"),
        outline=hex_to_rgb("#5D8490"),
        width=2 * SS,
    )
    # Delicate water ripples
    s.draw.line([((px0 + 48) * SS, (py0 + 44) * SS), ((px0 + 132) * SS, (py0 + 44) * SS)], fill=hex_to_rgb("#A6C7D0"), width=3 * SS)
    s.draw.line([((px0 + 148) * SS, (py0 + 82) * SS), ((px0 + 240) * SS, (py0 + 82) * SS)], fill=hex_to_rgb("#A6C7D0"), width=3 * SS)

    # Courtyard label below pool
    s.draw_text(
        ((court_x0 + court_x1) // 2, py0 + pool_h + 44),
        "Sunlit Courtyard",
        "bold",
        27,
        PALETTE["sage"],
        anchor="mm",
        bounds=(court_x0, court_y0, court_x1, court_y1),
    )
    s.draw_text(
        ((court_x0 + court_x1) // 2, py0 + pool_h + 78),
        "& Reflecting Pool",
        "medium",
        24,
        PALETTE["slate"],
        anchor="mm",
        bounds=(court_x0, court_y0, court_x1, court_y1),
    )

    # Small minimalist courtyard tree silhouettes in corners
    for tx, ty, tr in [
        (court_x0 + 44, court_y0 + 44, 24),
        (court_x1 - 44, court_y0 + 44, 24),
        (court_x0 + 46, court_y1 - 46, 22),
        (court_x1 - 46, court_y1 - 46, 22),
    ]:
        s.draw.ellipse([(tx - tr) * SS, (ty - tr) * SS, (tx + tr) * SS, (ty + tr) * SS], fill=hex_to_rgb("#7C9C64"))
        s.draw.ellipse([(tx - tr + 6) * SS, (ty - tr + 4) * SS, (tx + tr - 10) * SS, (ty + tr - 10) * SS], fill=hex_to_rgb("#96B47B"))

    # Connector doorway ticks leading into courtyard
    for dx0, dy0, dx1, dy1 in [
        (lx0 + room_w, top_y + room_h // 2 - 4, court_x0, top_y + room_h // 2 + 4),
        (lx0 + room_w, bot_y + room_h // 2 - 4, court_x0, bot_y + room_h // 2 + 4),
        (court_x1, top_y + room_h // 2 - 4, rx0, top_y + room_h // 2 + 4),
        (court_x1, bot_y + room_h // 2 - 4, rx0, bot_y + room_h // 2 + 4),
        ((w0_x0 + w0_w // 2) - 4, court_y1, (w0_x0 + w0_w // 2) + 4, w0_y0),
    ]:
        s.draw.rectangle([dx0 * SS, dy0 * SS, dx1 * SS, dy1 * SS], fill=hex_to_rgb("#C9BFAE"))

    # Draw 4 wing rooms (matching exact U-layout spec)
    rooms = [
        (lx0, top_y, "T2", "Recolor Sofa", "Left Wing · Upper", "#C85A3A"),
        (lx0, bot_y, "T1", "Resize Vase", "Left Wing · Lower", "#C85A3A"),
        (rx0, top_y, "T3", "Move Chairs", "Right Wing · Upper", "#C85A3A"),
        (rx0, bot_y, "T4", "Add Lamp", "Right Wing · Lower", "#C85A3A"),
    ]
    for rx, ry, code, label, sub, accent in rooms:
        box = (rx, ry, rx + room_w, ry + room_h)
        s.draw.rounded_rectangle(
            [rx * SS, ry * SS, (rx + room_w) * SS, (ry + room_h) * SS],
            radius=18 * SS,
            fill=PALETTE["panel_white"],
            outline=hex_to_rgb(accent),
            width=3 * SS,
        )
        # Code badge on top left inside room
        s.draw.rounded_rectangle(
            [(rx + 22) * SS, (ry + 22) * SS, (rx + 94) * SS, (ry + 68) * SS],
            radius=10 * SS,
            fill=hex_to_rgb(accent),
        )
        s.draw_text((rx + 58, ry + 45), code, "bold", 26, (255, 255, 255), anchor="mm", bounds=box)
        s.draw_text((rx + 24, ry + 90), label, "bold", 34, PALETTE["ink"], anchor="la", bounds=box)
        s.draw_text((rx + 24, ry + 135), sub, "medium", 22, PALETTE["slate"], anchor="la", bounds=box)

    # Bottom center W0 Warm-Up pavilion entrance
    wbox = (w0_x0, w0_y0, w0_x0 + w0_w, w0_y0 + w0_h)
    s.draw.rounded_rectangle(
        [wbox[0] * SS, wbox[1] * SS, wbox[2] * SS, wbox[3] * SS],
        radius=18 * SS,
        fill=PALETTE["panel_white"],
        outline=PALETTE["sage"],
        width=3 * SS,
    )
    s.draw.rounded_rectangle(
        [(w0_x0 + 24) * SS, (w0_y0 + 38) * SS, (w0_x0 + 104) * SS, (w0_y0 + 90) * SS],
        radius=10 * SS,
        fill=PALETTE["sage"],
    )
    s.draw_text((w0_x0 + 64, w0_y0 + 64), "W0", "bold", 27, (255, 255, 255), anchor="mm", bounds=wbox)
    s.draw_text((w0_x0 + 128, w0_y0 + 48), "Warm-Up", "bold", 36, PALETTE["ink"], anchor="lm", bounds=wbox)
    s.draw_text((w0_x0 + 128, w0_y0 + 88), "Start Here · Practice & Undo", "medium", 23, PALETTE["slate"], anchor="lm", bounds=wbox)

    # Small directional arrow from W0 into Courtyard
    ax, ay = w0_x0 + w0_w // 2, w0_y0 - 22
    s.draw.polygon(
        [(ax * SS, (ay - 12) * SS), ((ax - 11) * SS, (ay + 6) * SS), ((ax + 11) * SS, (ay + 6) * SS)],
        fill=PALETTE["sage"],
    )

    # Legend line below map frame
    s.draw_text(
        (SIGN_W // 2, 920),
        "Exit W0 straight north into the courtyard  ·  Scored rooms line the left and right wings",
        "medium",
        26,
        PALETTE["slate"],
        anchor="mm",
    )

    s.finalize(SIGN_DIR / "Sign_Courtyard_Map.png", 2007)


# ---------------------------------------------------------------------------
# Entry Point
# ---------------------------------------------------------------------------

def save_gray(arr: np.ndarray, path: Path) -> None:
    if arr.dtype != np.uint8:
        arr = np.clip(arr * 255.0 + 0.5, 0, 255).astype(np.uint8)
    Image.fromarray(arr, mode="L").save(path, format="PNG", optimize=True)


def normal_to_ao(normal_u8: np.ndarray, strength: float = 1.0, floor: float = 0.42) -> np.ndarray:
    """Derive seamless cavity AO directly from a tangent-space normal map via multi-scale divergence."""
    n = normal_u8.astype(np.float32) / 255.0 * 2.0 - 1.0
    nx, ny = n[..., 0], n[..., 1]

    # Periodic divergence: concave crevices show converging normals (positive div -> dark AO).
    ao = np.ones_like(nx)
    for step, weight in ((1, 0.35), (2, 0.40), (4, 0.25)):
        dnx = (np.roll(nx, -step, axis=1) - np.roll(nx, step, axis=1)) * 0.5
        dny = (np.roll(ny, step, axis=0) - np.roll(ny, -step, axis=0)) * 0.5
        cavity = np.clip(-(dnx + dny), 0.0, 1.5)
        ao -= cavity * weight * strength

    # Soft periodic smoothing using FFT or wrapped box blur
    pad = 8
    padded = np.pad(np.clip(ao, floor, 1.0), pad, mode="wrap")
    blurred = np.asarray(
        Image.fromarray(np.clip(padded * 255.0, 0, 255).astype(np.uint8), mode="L").filter(
            ImageFilter.GaussianBlur(radius=1.4)
        ),
        dtype=np.float32,
    ) / 255.0
    ao_smooth = blurred[pad:-pad, pad:-pad]
    return np.clip(0.55 * np.clip(ao, floor, 1.0) + 0.45 * ao_smooth, floor, 1.0)


def gen_ao_and_imperfection_maps(size: int = 512) -> None:
    """Generate pixel-aligned crevice AO maps, micro-imperfection detail maps, brushed metal, and ceramic glaze."""
    ao_specs = [
        ("Plaster", 0.55, 0.68),
        ("OakWood", 0.90, 0.52),
        ("WalnutWood", 0.85, 0.56),
        ("Travertine", 0.95, 0.48),
        ("Boucle", 1.05, 0.48),
        ("WoolRug", 1.10, 0.46),
        ("CourtyardPaver", 1.15, 0.40),
        ("GravelApron", 1.10, 0.42),
        ("TreeBark", 1.25, 0.36),
    ]
    for base, strength, floor in ao_specs:
        npath = TEX_DIR / f"{base}_Normal.png"
        if not npath.exists():
            continue
        normal_u8 = np.asarray(Image.open(npath).convert("RGB"), dtype=np.uint8)
        ao = normal_to_ao(normal_u8, strength=strength, floor=floor)
        save_gray(ao, TEX_DIR / f"{base}_AO.png")

    # Neutral mid-gray micro-imperfection detail albedo (dust/patina/subtle wear; 0.5 = neutral in URP detail multiply)
    rng = np.random.default_rng(9090)
    patina = periodic_fbm(size, 6, 6, octaves=4, persistence=0.55, rng=rng)
    smudge = periodic_fbm(size, 18, 18, octaves=3, persistence=0.58, rng=rng)
    speck = rng.normal(0.0, 0.018, size=(size, size)).astype(np.float32)
    detail_luma = np.clip(0.50 + (patina - 0.5) * 0.08 + (smudge - 0.5) * 0.06 + speck, 0.38, 0.62)
    detail_rgb = np.stack([detail_luma, detail_luma * 0.996, detail_luma * 0.988], axis=-1)
    save_rgb(detail_rgb, TEX_DIR / "Imperfection_Detail_Albedo.png")

    # Micro-scratches, faint hairline plaster fissures & mineral pin-pits for _DetailNormalMap
    h_imp = 0.50 + (patina - 0.5) * 0.08 + (smudge - 0.5) * 0.12
    scratch_img = Image.fromarray(np.clip(h_imp * 255.0, 0, 255).astype(np.uint8), mode="L")
    sdraw = ImageDraw.Draw(scratch_img)
    for _ in range(180):
        x0 = float(rng.uniform(0, size))
        y0 = float(rng.uniform(0, size))
        ang = float(rng.uniform(0.0, math.tau))
        ln = float(rng.uniform(14.0, 72.0))
        x1 = x0 + math.cos(ang) * ln
        y1 = y0 + math.sin(ang) * ln
        shade = int(rng.uniform(96, 122))
        for ox in (-size, 0, size):
            for oy in (-size, 0, size):
                sdraw.line([(x0 + ox, y0 + oy), (x1 + ox, y1 + oy)], fill=shade, width=1)
    # 12 faint organic hairline fissures
    for _ in range(12):
        cx = float(rng.uniform(0, size))
        cy = float(rng.uniform(0, size))
        ang = float(rng.uniform(0.0, math.tau))
        pts = [(cx, cy)]
        for _ in range(9):
            ang += float(rng.uniform(-0.45, 0.45))
            cx += math.cos(ang) * float(rng.uniform(10.0, 24.0))
            cy += math.sin(ang) * float(rng.uniform(10.0, 24.0))
            pts.append((cx, cy))
        for ox in (-size, 0, size):
            for oy in (-size, 0, size):
                sdraw.line([(px + ox, py + oy) for px, py in pts], fill=104, width=1)
    h_imp_arr = np.asarray(scratch_img, dtype=np.float32) / 255.0
    pits = periodic_value_noise(size, size, 96, 96, rng)
    h_imp_arr -= smoothstep(0.90, 0.99, pits) * 0.16
    save_rgb(height_to_normal(h_imp_arr, strength=1.9), TEX_DIR / "Imperfection_Detail_Normal.png")

    # Anisotropic brushed metal (for DarkBronze & SoftBrass)
    brushed = periodic_fbm(size, 6, 128, octaves=4, persistence=0.62, rng=rng)
    wear = periodic_fbm(size, 12, 12, octaves=3, persistence=0.52, rng=rng)
    metal_h = 0.50 + 0.34 * (brushed - 0.5) + 0.14 * (wear - 0.5)
    save_rgb(height_to_normal(metal_h, strength=1.45), TEX_DIR / "Metal_Brushed_Normal.png")
    metal_smooth = np.clip(0.56 + 0.24 * (brushed - 0.5) - 0.16 * (1.0 - wear), 0.34, 0.78)
    save_metallic_smoothness(metal_smooth, TEX_DIR / "Metal_Brushed_MetallicSmoothness.png", metallic_01=0.90)

    # Handmade stoneware ceramic glaze (subtle kiln speckles & gentle sheen variation)
    glaze = periodic_fbm(size, 10, 10, octaves=4, persistence=0.50, rng=rng)
    speckles = periodic_value_noise(size, size, 128, 128, rng)
    spec_mask = smoothstep(0.94, 0.995, speckles)
    ceramic_h = 0.60 + 0.12 * (glaze - 0.5) - 0.22 * spec_mask
    save_rgb(height_to_normal(ceramic_h, strength=1.1), TEX_DIR / "Ceramic_Glaze_Normal.png")
    ceramic_smooth = np.clip(0.76 + 0.16 * (glaze - 0.5) - 0.35 * spec_mask, 0.32, 0.92)
    save_metallic_smoothness(ceramic_smooth, TEX_DIR / "Ceramic_Glaze_MetallicSmoothness.png", metallic_01=0.02)

    # Matte wool/bouclé fiber micro-smoothness
    for name, lo, hi in (("Boucle", 0.05, 0.16), ("WoolRug", 0.03, 0.12)):
        ao_path = TEX_DIR / f"{name}_AO.png"
        if ao_path.exists():
            ao_arr = np.asarray(Image.open(ao_path).convert("L"), dtype=np.float32) / 255.0
            smooth = np.clip(lo + (hi - lo) * ao_arr, 0.02, 0.20)
            save_metallic_smoothness(smooth, TEX_DIR / f"{name}_MetallicSmoothness.png", metallic_01=0.0)


def main() -> None:
    TEX_DIR.mkdir(parents=True, exist_ok=True)
    SIGN_DIR.mkdir(parents=True, exist_ok=True)

    print("Generating seamless 512x512 PBR textures...")
    gen_plaster(512)
    gen_oak_wood(512)
    gen_walnut_wood(512)
    gen_travertine(512)
    gen_boucle(512)
    gen_wool_rug(512)
    gen_courtyard_paver(512)
    gen_grass_meadow(512)
    gen_gravel_apron(512)
    gen_tree_bark(512)
    gen_foliage(512)
    gen_water_ripple_normal(512)

    print("Generating RGBA botanical cutout & FX sprites...")
    gen_leaf_cluster(512)
    gen_ornamental_grass(512)
    gen_falling_leaf(256)
    gen_dust_mote_sprite(128)
    gen_light_shaft_sprite(256, 512)

    print("Generating ambient occlusion & surface imperfection maps...")
    gen_ao_and_imperfection_maps(512)

    print("Generating 768x1024 minimalist Nordic/Bauhaus art canvases...")
    gen_art_canvases()

    print("Generating 1600x1000 museum-grade signage PNGs...")
    gen_sign_w0_welcome()
    gen_sign_w0_task()
    gen_sign_t1_task()
    gen_sign_t2_task()
    gen_sign_t3_task()
    gen_sign_t4_task()
    gen_sign_courtyard_map()

    # Verify seamlessness on all tileable textures
    non_tileable = {
        "LeafCluster_Albedo.png",
        "LeafCluster_Normal.png",
        "OrnamentalGrass_Albedo.png",
        "FallingLeaf_Albedo.png",
        "DustMote_Sprite.png",
        "LightShaft_Sprite.png",
    }
    print("\nVerifying seamless edges on tileable textures:")
    tileable = sorted(
        p for p in TEX_DIR.glob("*.png")
        if not p.name.startswith("ArtCanvas_") and p.name not in non_tileable
    )
    for p in tileable:
        arr = np.asarray(Image.open(p))
        edge, interior = verify_seamless(arr, p.name)
        print(f"  {p.name:36s} {arr.shape[1]}x{arr.shape[0]}  edge={edge:5.2f}  int={interior:5.2f}")

    # Verify normal maps are roughly neutral average (~128, ~128, ~255)
    print("\nVerifying tangent-space normal map neutrality:")
    for p in sorted(TEX_DIR.glob("*_Normal.png")):
        arr = np.asarray(Image.open(p), dtype=np.float32)
        mean = arr.mean(axis=(0, 1))
        print(f"  {p.name:36s} mean RGB=({mean[0]:.1f}, {mean[1]:.1f}, {mean[2]:.1f})")

    # Verify MetallicSmoothness maps
    print("\nVerifying MetallicSmoothness maps (R=G=B metallic, A smoothness):")
    for p in sorted(TEX_DIR.glob("*_MetallicSmoothness.png")):
        arr = np.asarray(Image.open(p))
        print(
            f"  {p.name:36s} mode={Image.open(p).mode}  "
            f"R={arr[...,0].min()}-{arr[...,0].max()}  "
            f"A={arr[...,3].min()}-{arr[...,3].max()} (mean {arr[...,3].mean():.1f})"
        )

    # Verify RGBA alpha cutout & FX sprites
    print("\nVerifying RGBA cutout & FX sprites:")
    for name in (
        "LeafCluster_Albedo.png",
        "OrnamentalGrass_Albedo.png",
        "FallingLeaf_Albedo.png",
        "DustMote_Sprite.png",
        "LightShaft_Sprite.png",
    ):
        p = TEX_DIR / name
        im = Image.open(p)
        arr = np.asarray(im)
        a = arr[..., 3]
        trans = a == 0
        rgb_t = arr[..., :3][trans]
        min_t = int(rgb_t.min()) if rgb_t.size else -1
        max_t = int(rgb_t.max()) if rgb_t.size else -1
        top_b = int(a[0, :].max())
        bot_b = int(a[-1, :].max())
        left_b = int(a[:, 0].max())
        right_b = int(a[:, -1].max())
        print(
            f"  {name:30s} {arr.shape[1]}x{arr.shape[0]} {im.mode}  "
            f"opaque%={100.0*(a>200).mean():.1f}%  "
            f"borders(T/B/L/R)=({top_b}/{bot_b}/{left_b}/{right_b})  "
            f"transRGB={min_t}..{max_t}"
        )

    # Summary sizes
    all_pngs = sorted(TEX_DIR.rglob("*.png"))
    total_bytes = sum(p.stat().st_size for p in all_pngs)
    print(f"\nGenerated {len(all_pngs)} PNG files totaling {total_bytes / (1024 * 1024):.2f} MB")


if __name__ == "__main__":
    main()
