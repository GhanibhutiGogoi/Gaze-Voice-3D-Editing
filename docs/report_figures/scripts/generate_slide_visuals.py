#!/usr/bin/env python3
"""Generate ultra-clean, big-font, presentation-native visuals for the simplified GazeVoice deck.

Replaces dense multi-panel research-paper figures with scannable slide visuals:
  1. slide_fig_architecture.png      — Simple 4-step horizontal flow (Capture -> Sync -> AI -> 3 Hosts)
  2. slide_fig_grounding_simple.png  — Intuitive speech-gaze spotlight timeline + safety checks
  3. slide_fig_speed_simple.png      — Crisp single-focus Roslyn C# vs Domain Reload bar comparison
  4. slide_fig_refiner_4pairs.png    — Zoomed 2x2 live Unity render gallery (4 clearest before/after pairs)
"""
from __future__ import annotations

from pathlib import Path
import numpy as np
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Rectangle
from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = ROOT / "docs/report_figures"
RENDERS_DIR = ROOT / "docs/report_figures/live_ab_outputs/20261129-141329/renders"

NAVY = "#114CB7"
DARK_NAVY = "#0D337A"
GOLD = "#9A6B1E"
TEAL = "#1B7A78"
GREEN = "#2E7D52"
CRIMSON = "#B23A3A"
CHARCOAL = "#1F2937"
SLATE = "#475569"
BG_BLUE = "#EFF5FF"
BG_GOLD = "#FEF7E6"
BG_GREEN = "#ECFDF5"
BG_TEAL = "#F0FDFA"
BG_RED = "#FEF2F2"
BG_SLATE = "#F8FAFC"


def setup_rc() -> None:
    plt.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
            "figure.facecolor": "white",
            "axes.facecolor": "white",
            "savefig.facecolor": "white",
            "text.color": CHARCOAL,
        }
    )


def box(ax, x, y, w, h, fc, ec, lw=1.8, radius=0.03):
    p = FancyBboxPatch(
        (x, y),
        w,
        h,
        boxstyle=f"round,pad=0.008,rounding_size={radius}",
        facecolor=fc,
        edgecolor=ec,
        linewidth=lw,
        zorder=2,
    )
    ax.add_patch(p)
    return p


def arrow(ax, x1, y1, x2, y2, color=NAVY, lw=2.4):
    a = FancyArrowPatch(
        (x1, y1),
        (x2, y2),
        arrowstyle="-|>,head_length=8,head_width=5",
        color=color,
        linewidth=lw,
        zorder=4,
    )
    ax.add_patch(a)


def make_architecture() -> None:
    setup_rc()
    fig, ax = plt.subplots(figsize=(11.2, 3.9))
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 3.6)
    ax.axis("off")

    # Subtle top local-first banner
    box(ax, 0.15, 3.02, 9.70, 0.44, BG_SLATE, "#CBD5E1", lw=1.2, radius=0.08)
    ax.text(
        5.0,
        3.24,
        "Local-First Control Plane (127.0.0.1)   •   No External Server   •   macOS & Windows",
        ha="center",
        va="center",
        fontsize=11.5,
        fontweight="bold",
        color=SLATE,
    )

    # 3 shared pipeline stages on left/middle -> fan out to 3 hosts on right
    stages = [
        (0.15, "1. Capture", "Local Voice\n(Whisper STT)", "Gaze Focus\n(Webcam / VR)", NAVY, BG_BLUE),
        (2.55, "2. Align", "Speech–Gaze Sync\n[-0.6 s, +0.2 s]", "Safety Guard\n(Clarify / Refuse)", TEAL, BG_TEAL),
        (4.95, "3. Reason", "Stage-1 Refiner\n(Cleans & Specs)", "Stage-2 Editor\n(MCP Tools)", GOLD, BG_GOLD),
    ]
    sw = 2.05
    for x, title, sub1, sub2, col, fill in stages:
        box(ax, x, 0.28, sw, 2.48, fill, col, lw=2.0, radius=0.10)
        # Header pill
        box(ax, x + 0.12, 2.24, sw - 0.24, 0.40, col, col, lw=0.5, radius=0.06)
        ax.text(x + sw / 2, 2.44, title, ha="center", va="center", fontsize=12.5, fontweight="bold", color="white", zorder=5)
        # Two clean inner pills
        box(ax, x + 0.14, 1.34, sw - 0.28, 0.74, "white", "#CBD5E1", lw=1.1, radius=0.07)
        ax.text(x + sw / 2, 1.71, sub1, ha="center", va="center", fontsize=10.5, fontweight="bold", color=CHARCOAL, zorder=5)
        box(ax, x + 0.14, 0.44, sw - 0.28, 0.74, "white", "#CBD5E1", lw=1.1, radius=0.07)
        ax.text(x + sw / 2, 0.81, sub2, ha="center", va="center", fontsize=10.5, fontweight="bold", color=CHARCOAL, zorder=5)

    arrow(ax, 2.24, 1.52, 2.51, 1.52, color=NAVY)
    arrow(ax, 4.64, 1.52, 4.91, 1.52, color=TEAL)

    # Right column: 3 Live 3D Hosts
    hosts = [
        (2.06, "Blender Desktop", "Python Bridge  •  Accurate Mesh Picking", NAVY, BG_BLUE),
        (1.17, "Unity Desktop", "Direct C# Run (3× Faster)  •  ML-Agents", GREEN, BG_GREEN),
        (0.28, "Unity VR (Quest Pro)", "VR Gaze Tracking  •  HUD + Save Edits", GOLD, BG_GOLD),
    ]
    hx = 7.48
    hw = 2.37
    hh = 0.70
    for hy, htitle, hsub, hcol, hfill in hosts:
        box(ax, hx, hy, hw, hh, hfill, hcol, lw=2.0, radius=0.09)
        ax.text(hx + hw / 2, hy + 0.46, htitle, ha="center", va="center", fontsize=11.5, fontweight="bold", color=hcol, zorder=5)
        ax.text(hx + hw / 2, hy + 0.19, hsub, ha="center", va="center", fontsize=9.2, color=SLATE, zorder=5)
        arrow(ax, 7.04, 1.52, hx - 0.04, hy + hh / 2, color=hcol, lw=2.0)

    plt.tight_layout(pad=0.1)
    fig.savefig(OUT_DIR / "slide_fig_architecture.png", dpi=300, bbox_inches="tight")
    plt.close(fig)


def make_grounding_simple() -> None:
    setup_rc()
    fig, ax = plt.subplots(figsize=(10.8, 3.65))
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 3.7)
    ax.axis("off")

    # Title line inside visual
    ax.text(
        0.15,
        3.42,
        "How GazeVoice Resolves Multi-Target Speech:   “Move  this  over  there”",
        fontsize=13.5,
        fontweight="bold",
        color=DARK_NAVY,
        va="center",
    )

    # Timeline axis
    ax.plot([0.3, 9.7], [1.65, 1.65], color="#94A3B8", lw=2.5, zorder=1)
    ax.text(9.75, 1.65, "Time", va="center", ha="left", fontsize=10, fontweight="bold", color=SLATE)

    # Spoken words track (top)
    ax.text(0.15, 2.58, "Voice\n(STT)", ha="left", va="center", fontsize=11, fontweight="bold", color=SLATE)
    words = [
        (1.45, 1.25, "“Move”", "#F1F5F9", "#94A3B8", SLATE),
        (3.00, 1.35, "“this”", "#DBEAFE", NAVY, DARK_NAVY),
        (4.70, 1.25, "“over”", "#F1F5F9", "#94A3B8", SLATE),
        (6.30, 1.45, "“there”", "#FEF3C7", GOLD, GOLD),
    ]
    for wx, ww, wt, fc, ec, tc in words:
        box(ax, wx, 2.28, ww, 0.60, fc, ec, lw=2.0 if ec in (NAVY, GOLD) else 1.2, radius=0.09)
        ax.text(wx + ww / 2, 2.58, wt, ha="center", va="center", fontsize=12.5, fontweight="bold", color=tc, zorder=5)

    # Shaded alignment windows reaching slightly BEFORE each pointing word!
    w1 = Rectangle((2.15, 0.72), 2.45, 1.48, facecolor="#DBEAFE", edgecolor=NAVY, linestyle="--", lw=1.6, alpha=0.55, zorder=1)
    ax.add_patch(w1)
    w2 = Rectangle((5.45, 0.72), 2.55, 1.48, facecolor="#FEF3C7", edgecolor=GOLD, linestyle="--", lw=1.6, alpha=0.55, zorder=1)
    ax.add_patch(w2)

    # Gaze dots along the timeline
    ax.text(0.15, 1.15, "Gaze\nStream", ha="left", va="center", fontsize=11, fontweight="bold", color=SLATE)
    xs_all = np.linspace(1.2, 9.2, 34)
    for gx in xs_all:
        if 2.2 <= gx <= 4.55:
            c, sz = NAVY, 62
        elif 5.5 <= gx <= 7.95:
            c, sz = GOLD, 62
        else:
            c, sz = "#CBD5E1", 32
        ax.scatter(gx, 1.15, s=sz, color=c, zorder=4)

    # Window labels & outcomes
    ax.text(3.38, 1.92, "[-0.6 s, +0.2 s]", ha="center", va="center", fontsize=10, fontweight="bold", color=DARK_NAVY,
            bbox=dict(boxstyle="round,pad=0.2", fc="white", ec=NAVY, lw=1.0), zorder=5)
    ax.text(6.72, 1.92, "[-0.6 s, +0.2 s]", ha="center", va="center", fontsize=10, fontweight="bold", color=GOLD,
            bbox=dict(boxstyle="round,pad=0.2", fc="white", ec=GOLD, lw=1.0), zorder=5)

    # Bottom grounded result pills
    box(ax, 1.85, 0.08, 3.05, 0.52, BG_BLUE, NAVY, lw=1.8, radius=0.08)
    ax.text(3.38, 0.34, "Target 1: Exact Object Instance ID", ha="center", va="center", fontsize=10.8, fontweight="bold", color=DARK_NAVY, zorder=5)

    box(ax, 5.20, 0.08, 3.05, 0.52, BG_GOLD, GOLD, lw=1.8, radius=0.08)
    ax.text(6.72, 0.34, "Target 2: 3D Floor Point (x, y, z)", ha="center", va="center", fontsize=10.8, fontweight="bold", color=GOLD, zorder=5)

    arrow(ax, 3.38, 0.72, 3.38, 0.62, color=NAVY, lw=2.0)
    arrow(ax, 6.72, 0.72, 6.72, 0.62, color=GOLD, lw=2.0)

    # Annotation explaining human eye-lead
    ax.text(
        8.28,
        2.62,
        "Eyes arrive\nslightly before\nspoken words!",
        ha="left",
        va="center",
        fontsize=10.5,
        fontweight="bold",
        color=TEAL,
        bbox=dict(boxstyle="round,pad=0.35", fc=BG_TEAL, ec=TEAL, lw=1.3),
    )

    plt.tight_layout(pad=0.1)
    fig.savefig(OUT_DIR / "slide_fig_grounding_simple.png", dpi=300, bbox_inches="tight")
    plt.close(fig)


def make_speed_simple() -> None:
    setup_rc()
    fig, ax = plt.subplots(figsize=(5.4, 3.15))

    labels = ["Script Reload\n(Traditional)", "Direct C# Run\n(GazeVoice)"]
    medians = [7.51, 2.47]
    colors = ["#FEE2E2", "#D1FAE5"]
    edges = [CRIMSON, GREEN]
    y = np.array([1, 0])

    bars = ax.barh(y, medians, height=0.52, color=colors, edgecolor=edges, linewidth=2.0, zorder=3)
    ax.text(7.51 + 0.25, 1, "7.51 s\n(5 edits ≈ 39.1 s)", va="center", ha="left", fontsize=10.5, fontweight="bold", color=CRIMSON)
    ax.text(2.47 + 0.25, 0, "2.47 s\n(5 edits ≈ 12.4 s)", va="center", ha="left", fontsize=10.5, fontweight="bold", color=GREEN)

    # Big 3.0x Faster badge cleanly to the right with zero overlap
    ax.text(
        9.45,
        0.02,
        "3.0× Faster\nSaves ~27 s / 5 edits",
        ha="center",
        va="center",
        fontsize=10.5,
        fontweight="bold",
        color="white",
        bbox=dict(boxstyle="round,pad=0.45", fc=NAVY, ec=DARK_NAVY, lw=1.2),
        zorder=5,
    )

    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=11, fontweight="bold")
    ax.set_xlim(0, 12.8)
    ax.set_xlabel("Median Time per Scene Edit (seconds, n = 25 each)", fontsize=10, color=SLATE)
    ax.set_title("Unity 6 Execution Speed (Zero LLM Calls)", fontsize=12, fontweight="bold", color=CHARCOAL, pad=10)
    ax.grid(axis="x", linestyle=":", color="#E2E8F0", zorder=0)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    plt.tight_layout()
    fig.savefig(OUT_DIR / "slide_fig_speed_simple.png", dpi=300, bbox_inches="tight")
    plt.close(fig)


def make_refiner_4pairs() -> None:
    """Create a large, crystal-clear 2x2 visual proof gallery of the 4 most dramatic Refiner comparisons."""
    setup_rc()
    pairs = [
        (
            "Computer Desk  (Monitor: Floor → Desk!)",
            "Q6_workstation_rep1_without_refiner.png",
            "Q6_workstation_rep1_with_refiner.png",
            "Without Refiner",
            "With Refiner",
        ),
        (
            "Cozy Armchair  (Q: 88.3 → 93.8)",
            "Q3_armchair_rep1_without_refiner.png",
            "Q3_armchair_rep1_with_refiner.png",
            "Without Refiner",
            "With Refiner",
        ),
        (
            "Wooden Table  (108 → 8,064 tris)",
            "Q2_wooden_table_rep1_without_refiner.png",
            "Q2_wooden_table_rep1_with_refiner.png",
            "Without Refiner",
            "With Refiner",
        ),
        (
            "Vintage Street Lamp  (Q: 97.0 → 99.8)",
            "Q4_street_lamp_rep1_without_refiner.png",
            "Q4_street_lamp_rep1_with_refiner.png",
            "Without Refiner",
            "With Refiner",
        ),
    ]

    fig = plt.figure(figsize=(8.6, 4.7))
    outer = fig.add_gridspec(2, 2, wspace=0.14, hspace=0.22)

    for idx, (title, f_no, f_yes, cap_no, cap_yes) in enumerate(pairs):
        r, c = divmod(idx, 2)
        sub = outer[r, c].subgridspec(1, 2, wspace=0.06)
        ax_l = fig.add_subplot(sub[0, 0])
        ax_r = fig.add_subplot(sub[0, 1])

        im_l = Image.open(RENDERS_DIR / f_no)
        im_r = Image.open(RENDERS_DIR / f_yes)
        ax_l.imshow(im_l)
        ax_r.imshow(im_r)

        for ax, col, cap in [(ax_l, CRIMSON, cap_no), (ax_r, NAVY, cap_yes)]:
            ax.set_xticks([])
            ax.set_yticks([])
            for sp in ax.spines.values():
                sp.set_edgecolor(col)
                sp.set_linewidth(2.2)
            ax.set_xlabel(cap, fontsize=9.8, fontweight="bold", color=col, labelpad=4)

        # Shared pair title centered cleanly above the two tiles
        bbox_l = ax_l.get_position()
        bbox_r = ax_r.get_position()
        mid_x = (bbox_l.x0 + bbox_r.x1) / 2
        fig.text(mid_x, bbox_l.y1 + 0.014, title, ha="center", va="bottom", fontsize=10.8, fontweight="bold", color=CHARCOAL)

    fig.savefig(OUT_DIR / "slide_fig_refiner_4pairs.png", dpi=300, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    make_architecture()
    make_grounding_simple()
    make_speed_simple()
    make_refiner_4pairs()
    print("Generated all 4 simplified slide visuals in", OUT_DIR)


if __name__ == "__main__":
    main()
