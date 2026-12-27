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


def gen_walnut_wood(size: int = 512) -> None:
    rng = np.random.default_rng(303)
    base = hex_to_arr("#5C3E2A")
    light = hex_to_arr("#7E573D")
    dark = hex_to_arr("#2B1A11")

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


def gen_grass_meadow(size: int = 512) -> None:
    rng = np.random.default_rng(808)
    base = hex_to_arr("#5A7B40")
    olive = hex_to_arr("#6D8C48")
    moss = hex_to_arr("#446030")
    tip = hex_to_arr("#88A759")
    deep_soil = hex_to_arr("#364D26")

    # Soft organic sunlit/shaded meadow ground clumping
    clump = periodic_fbm(size, 5, 5, octaves=4, persistence=0.52, rng=rng)
    patch = periodic_fbm(size, 11, 11, octaves=3, persistence=0.55, rng=rng)
    tuft = 0.58 * clump + 0.42 * patch

    turf = blend_colors(deep_soil, moss, smoothstep(0.10, 0.45, tuft))
    turf = blend_colors(turf, base, smoothstep(0.32, 0.72, tuft))
    turf = blend_colors(turf, olive, smoothstep(0.62, 0.95, tuft))

    # Stamp seamlessly wrapped fine tapered grass blades for crisp natural meadow texture
    img = Image.fromarray(np.clip(turf * 255.0 + 0.5, 0, 255).astype(np.uint8), mode="RGB")
    draw = ImageDraw.Draw(img)
    height_img = Image.fromarray(np.clip((0.25 + 0.25 * tuft) * 255.0, 0, 255).astype(np.uint8), mode="L")
    hdraw = ImageDraw.Draw(height_img)

    num_blades = 5200
    for i in range(num_blades):
        bx = float(rng.uniform(0, size))
        by = float(rng.uniform(0, size))
        length = float(rng.uniform(10.0, 24.0))
        width = float(rng.uniform(1.5, 3.2))
        angle = float(rng.uniform(0.0, math.tau))
        bend = float(rng.uniform(-4.5, 4.5))

        depth = i / num_blades
        local_tuft = float(tuft[int(by) % size, int(bx) % size])
        tone = float(np.clip(depth * 0.65 + local_tuft * 0.45 + rng.uniform(-0.18, 0.18), 0.0, 1.0))

        if tone < 0.35:
            col = blend_colors(moss, base, np.array(tone / 0.35, dtype=np.float32))
        elif tone < 0.75:
            col = blend_colors(base, olive, np.array((tone - 0.35) / 0.40, dtype=np.float32))
        else:
            col = blend_colors(olive, tip, np.array((tone - 0.75) / 0.25, dtype=np.float32))
        col = np.clip(col * rng.uniform(0.92, 1.09), 0.0, 1.0)
        fill = tuple(int(c * 255.0 + 0.5) for c in col)
        hval = int(np.clip((0.35 + 0.60 * depth) * 255.0, 0, 255))

        ca, sa = math.cos(angle), math.sin(angle)
        px_n, py_n = -sa, ca
        tip_x = bx + length * ca + bend * px_n
        tip_y = by + length * sa + bend * py_n
        mid_x = bx + length * 0.52 * ca + bend * 0.4 * px_n
        mid_y = by + length * 0.52 * sa + bend * 0.4 * py_n

        poly = [
            (bx - px_n * width * 0.5, by - py_n * width * 0.5),
            (mid_x - px_n * width * 0.32, mid_y - py_n * width * 0.32),
            (tip_x, tip_y),
            (mid_x + px_n * width * 0.32, mid_y + py_n * width * 0.32),
            (bx + px_n * width * 0.5, by + py_n * width * 0.5),
        ]

        for ox in (-size, 0, size):
            for oy in (-size, 0, size):
                shifted = [(px + ox, py + oy) for (px, py) in poly]
                xs = [p[0] for p in shifted]
                ys = [p[1] for p in shifted]
                if max(xs) < -2 or min(xs) > size + 2 or max(ys) < -2 or min(ys) > size + 2:
                    continue
                draw.polygon(shifted, fill=fill)
                hdraw.polygon(shifted, fill=hval)

    albedo_arr = np.asarray(img, dtype=np.uint8)
    height_arr = np.asarray(height_img, dtype=np.float32) / 255.0
    normal = height_to_normal(height_arr, strength=3.0)

    save_rgb(albedo_arr, TEX_DIR / "GrassMeadow_Albedo.png")
    save_rgb(normal, TEX_DIR / "GrassMeadow_Normal.png")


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
                "Hold Option + Space to speak",
                "Keys 0–4 jump between rooms",
                "Right-drag + WASD to walk",
            ],
        ),
        (
            "3D VR Mode",
            "#4C7560",
            [
                "Look at object in headset",
                "Hold B or Y button to speak",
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
        ("2", 'Hold Talk and say: "Make this blue."'),
        ("3", 'Hold Talk and say: "Undo" to restore it.'),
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
        "Tip: Aim your gaze directly at the center vase before holding Talk.",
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
    gen_tree_bark(512)
    gen_foliage(512)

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
    print("\nVerifying seamless edges on tileable textures:")
    tileable = sorted(p for p in TEX_DIR.glob("*.png") if not p.name.startswith("ArtCanvas_"))
    for p in tileable:
        arr = np.asarray(Image.open(p))
        edge, interior = verify_seamless(arr, p.name)
        print(f"  {p.name:28s} {arr.shape[1]}x{arr.shape[0]}  edge={edge:5.2f}  int={interior:5.2f}")

    # Verify normal maps are roughly neutral average (~128, ~128, ~255)
    print("\nVerifying tangent-space normal map neutrality:")
    for p in sorted(TEX_DIR.glob("*_Normal.png")):
        arr = np.asarray(Image.open(p), dtype=np.float32)
        mean = arr.mean(axis=(0, 1))
        print(f"  {p.name:28s} mean RGB=({mean[0]:.1f}, {mean[1]:.1f}, {mean[2]:.1f})")

    # Summary sizes
    all_pngs = sorted(TEX_DIR.rglob("*.png"))
    total_bytes = sum(p.stat().st_size for p in all_pngs)
    print(f"\nGenerated {len(all_pngs)} PNG files totaling {total_bytes / (1024 * 1024):.2f} MB")


if __name__ == "__main__":
    main()
