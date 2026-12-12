#!/usr/bin/env python3
"""Generate crisp two-panel side-by-side VR live demo figure for the AIAA4435 report.

Outputs into docs/report_figures/ and docs/report/figures/:
  - fig11_vr_live_demo.pdf
  - fig11_vr_live_demo.png

Does NOT touch anything under submission/.
"""
from __future__ import annotations

from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image

REPO = Path(__file__).resolve().parents[3]
OUT_FIGURES = REPO / "docs/report_figures"
REPORT_FIGURES = REPO / "docs/report/figures"
FRAMES_DIR = Path(
    "/Users/ghanibhutigogoi/.gemini/antigravity/brain/1a648e90-7316-4f05-bbef-010b1e0f2206/scratch/paper_frames"
)

NAVY = "#1E3A5F"
TEAL = "#137A7F"
GREEN = "#276749"
INK = "#111827"

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "text.color": INK,
    "figure.facecolor": "white",
    "axes.facecolor": "white",
})


def apply_face_mosaic(
    img: np.ndarray,
    box_frac: tuple[float, float, float, float],
    block_px: int = 28,
) -> np.ndarray:
    """Apply an elliptical pixel mosaic over a normalized (x0, y0, x1, y1) face region."""
    out = img.copy()
    h, w = out.shape[:2]
    x0 = max(0, int(w * box_frac[0]))
    y0 = max(0, int(h * box_frac[1]))
    x1 = min(w, int(w * box_frac[2]))
    y1 = min(h, int(h * box_frac[3]))
    roi = out[y0:y1, x0:x1]
    rh, rw = roi.shape[:2]
    if rh < 2 or rw < 2:
        return out
    sw = max(2, rw // block_px)
    sh = max(2, rh // block_px)
    mosaic_roi = np.asarray(
        Image.fromarray(roi).resize((sw, sh), Image.Resampling.BILINEAR).resize(
            (rw, rh), Image.Resampling.NEAREST
        )
    )
    yy, xx = np.ogrid[:rh, :rw]
    cy, cx = (rh - 1) / 2.0, (rw - 1) / 2.0
    ry, rx = max(1.0, rh / 2.0), max(1.0, rw / 2.0)
    mask = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2 <= 1.0
    out[y0:y1, x0:x1][mask] = mosaic_roi[mask]
    return out


def crop_pil(path: Path, box_frac: tuple[float, float, float, float]) -> np.ndarray:
    img = Image.open(path).convert("RGB")
    w, h = img.size
    x0, y0, x1, y1 = box_frac
    return np.asarray(img.crop((int(w * x0), int(h * y0), int(w * x1), int(h * y1))))


def build_fig11() -> None:
    fig = plt.figure(figsize=(9.8, 3.05), dpi=300)

    # --- Left Panel (a): Live VR Aiming + IRL Quest Pro Inset + Zoomed Aiming HUD ---
    ax_l = fig.add_axes([0.008, 0.025, 0.474, 0.95])
    vr_aim = crop_pil(FRAMES_DIR / "vr_aiming_cushion2.png", (0.34, 0.0, 1.0, 0.68))
    ax_l.imshow(vr_aim, aspect="auto")
    ax_l.set_xticks([])
    ax_l.set_yticks([])
    for sp in ax_l.spines.values():
        sp.set_edgecolor(NAVY)
        sp.set_linewidth(1.3)

    ax_l.text(
        0.50, 0.965,
        "(a) “Color this red, this yellow, this blue, & the rest green.”",
        transform=ax_l.transAxes, ha="center", va="top",
        fontsize=7.3, fontweight="bold", color="white",
        bbox=dict(boxstyle="round,pad=0.22", fc="#0F172A", ec="none", alpha=0.92),
        zorder=8,
    )
    # 3D Gaze Dot sits at original x≈0.696, y≈0.118 -> in crop (0.34..1.0, 0..0.68):
    # u = (0.696 - 0.34)/0.66 ≈ 0.539; v_from_bottom = 1 - (0.118/0.68) ≈ 0.826
    ax_l.annotate(
        "3D Gaze Dot",
        xy=(0.538, 0.825),
        xytext=(0.13, 0.72),
        xycoords="axes fraction",
        textcoords="axes fraction",
        fontsize=7.1, fontweight="bold", color="#0F172A",
        bbox=dict(boxstyle="round,pad=0.18", fc="#CCFBF1", ec=TEAL, lw=0.85),
        arrowprops=dict(arrowstyle="->", color=TEAL, lw=1.2, shrinkA=2, shrinkB=3),
        zorder=9,
    )

    # IRL Quest Pro inset (bottom-left of Panel a)
    ax_irl = fig.add_axes([0.018, 0.115, 0.145, 0.415])
    irl_img = crop_pil(FRAMES_DIR / "irl_speaking.png", (0.14, 0.25, 0.65, 0.96))
    irl_img = apply_face_mosaic(irl_img, (0.31, 0.28, 0.64, 0.56), block_px=28)
    ax_irl.imshow(irl_img, aspect="auto")
    ax_irl.set_xticks([])
    ax_irl.set_yticks([])
    for sp in ax_irl.spines.values():
        sp.set_edgecolor("white")
        sp.set_linewidth(1.3)
    ax_irl.text(
        0.04, 0.95, "Quest Pro · Hold B/Y",
        transform=ax_irl.transAxes, ha="left", va="top",
        fontsize=5.8, fontweight="bold", color="white",
        bbox=dict(boxstyle="square,pad=0.16", fc=NAVY, ec="none", alpha=0.94),
    )

    # Crisp Zoomed Aiming HUD inset cleanly covering original small HUD & aligning with Panel (b)
    aim_hud_img = crop_pil(FRAMES_DIR / "vr_aiming_cushion2.png", (0.588, 0.360, 0.816, 0.468))
    ax_ahud = fig.add_axes([0.173, 0.165, 0.300, 0.285])
    ax_ahud.imshow(aim_hud_img, aspect="auto")
    ax_ahud.set_xticks([])
    ax_ahud.set_yticks([])
    for sp in ax_ahud.spines.values():
        sp.set_edgecolor("white")
        sp.set_linewidth(1.2)
    ax_l.text(
        0.349, 0.460, "Live Aiming HUD (Zoomed)",
        transform=ax_l.transAxes, ha="left", va="bottom",
        fontsize=6.2, fontweight="bold", color="white",
        bbox=dict(boxstyle="square,pad=0.16", fc=NAVY, ec="none", alpha=0.95),
        zorder=10,
    )
    ax_l.text(
        0.50, 0.028,
        "Per-word [-0.60, +0.20] s gaze window · 98–100% cushion vote share",
        transform=ax_l.transAxes, ha="center", va="bottom",
        fontsize=6.7, fontweight="bold", color="#F8FAFC",
        bbox=dict(boxstyle="round,pad=0.20", fc="#0F172A", ec="none", alpha=0.90),
        zorder=8,
    )

    # Center workflow arrow between Panel (a) and Panel (b)
    fig.text(
        0.500, 0.50, "▶", ha="center", va="center",
        fontsize=15.0, fontweight="bold", color=NAVY,
    )

    # --- Right Panel (b): Live Multi-Part Recoloring Result + Zoomed Completion HUD ---
    ax_r = fig.add_axes([0.518, 0.025, 0.474, 0.95])
    vr_res = crop_pil(FRAMES_DIR / "vr_result_97.05.png", (0.38, 0.0, 1.0, 0.66))
    ax_r.imshow(vr_res, aspect="auto")
    ax_r.set_xticks([])
    ax_r.set_yticks([])
    for sp in ax_r.spines.values():
        sp.set_edgecolor(GREEN)
        sp.set_linewidth(1.3)

    ax_r.text(
        0.50, 0.965,
        "(b) Live Multi-Part Edit in Unity 6 Play Mode (No Reload)",
        transform=ax_r.transAxes, ha="center", va="top",
        fontsize=7.3, fontweight="bold", color="white",
        bbox=dict(boxstyle="round,pad=0.22", fc=GREEN, ec="none", alpha=0.92),
        zorder=8,
    )

    toast_img = np.asarray(Image.open(FRAMES_DIR / "vr_toast_complete.png").convert("RGB"))
    ax_toast = fig.add_axes([0.546, 0.145, 0.418, 0.285])
    ax_toast.imshow(toast_img, aspect="auto")
    ax_toast.set_xticks([])
    ax_toast.set_yticks([])
    for sp in ax_toast.spines.values():
        sp.set_edgecolor("white")
        sp.set_linewidth(1.2)

    ax_r.text(
        0.058, 0.440, "VR Completion HUD (Zoomed)",
        transform=ax_r.transAxes, ha="left", va="bottom",
        fontsize=6.2, fontweight="bold", color="white",
        bbox=dict(boxstyle="square,pad=0.16", fc=GREEN, ec="none", alpha=0.95),
        zorder=10,
    )
    ax_r.text(
        0.50, 0.028,
        "Independent materials live · Persisted on exit as 1 Edit-mode Undo step",
        transform=ax_r.transAxes, ha="center", va="bottom",
        fontsize=6.7, fontweight="bold", color="#F8FAFC",
        bbox=dict(boxstyle="round,pad=0.20", fc="#0F172A", ec="none", alpha=0.90),
        zorder=8,
    )

    OUT_FIGURES.mkdir(parents=True, exist_ok=True)
    REPORT_FIGURES.mkdir(parents=True, exist_ok=True)
    for target_dir in (OUT_FIGURES, REPORT_FIGURES):
        fig.savefig(target_dir / "fig11_vr_live_demo.pdf")
    fig.savefig(OUT_FIGURES / "fig11_vr_live_demo.png", dpi=300)
    plt.close(fig)
    print("Generated side-by-side fig11_vr_live_demo.{pdf,png}")


if __name__ == "__main__":
    build_fig11()
