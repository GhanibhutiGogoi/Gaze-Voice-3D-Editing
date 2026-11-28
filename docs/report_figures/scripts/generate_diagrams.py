"""Generate clean, minimal LaTeX-ready academic diagrams for GazeVoice.

Designed specifically for two-column research papers (ACM CHI / UIST / IEEE TVCG):
  - Minimal text per node (title + at most 1 short subtitle line) so text stays crisp at \\textwidth
  - Serif + Computer Modern math typography, print-safe muted palette, generous whitespace
  - Vector PDF (native for \\includegraphics), 300-DPI PNG, and SVG outputs

Outputs into docs/report_figures/:
  - fig01_system_architecture.{pdf,png,svg}
  - fig02_three_host_pipelines.{pdf,png,svg}
  - fig03_signal_chain_timing.{pdf,png,svg}
"""

from __future__ import annotations

from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Rectangle

OUT = Path(__file__).resolve().parents[1]

# Sober, print-safe academic palette
C_INK = "#111827"
C_SUB = "#4B5563"
C_LINE = "#334155"
C_BG_GRAY = "#F8F9FA"
C_BG_CORE = "#F1F5F9"

C_NAVY = "#1E3A5F"
C_TEAL = "#2B6CB0"
C_BLENDER = "#9C4221"
C_BLENDER_BG = "#FDF8F6"
C_UNITY = "#276749"
C_UNITY_BG = "#F5FAF7"
C_VR = "#553C9A"
C_VR_BG = "#F8F6FC"
C_ALERT = "#9B2C2C"
C_ALERT_BG = "#FDF5F5"

plt.rcParams.update({
    "font.family": "serif",
    "font.serif": ["DejaVu Serif", "Times New Roman", "Georgia"],
    "mathtext.fontset": "cm",
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "svg.fonttype": "none",
    "figure.facecolor": "white",
    "savefig.facecolor": "white",
})


def node(ax, x, y, w, h, title="", sub="", bg="#FFFFFF", edge=C_LINE,
         tcol=C_INK, scol=C_SUB, lw=0.95, ls="-", r=0.008,
         tsize=8.6, ssize=7.2, z=2):
    ax.add_patch(FancyBboxPatch(
        (x, y), w, h,
        boxstyle=f"round,pad=0.001,rounding_size={r}",
        facecolor=bg, edgecolor=edge, linewidth=lw, linestyle=ls, zorder=z
    ))
    if title and sub:
        ax.text(x + w / 2, y + h * 0.66, title, color=tcol, fontsize=tsize,
                fontweight="bold", ha="center", va="center", zorder=z + 0.5)
        ax.text(x + w / 2, y + h * 0.30, sub, color=scol, fontsize=ssize,
                ha="center", va="center", linespacing=1.18, zorder=z + 0.5)
    elif title:
        ax.text(x + w / 2, y + h / 2, title, color=tcol, fontsize=tsize,
                fontweight="bold", ha="center", va="center", linespacing=1.18, zorder=z + 0.5)


def arrow(ax, x1, y1, x2, y2, label="", color=C_LINE, lw=1.05, ls="-",
          rad=0.0, offset=(0.0, 0.018), lsize=7.0, style="-|>", z=4):
    ax.add_patch(FancyArrowPatch(
        (x1, y1), (x2, y2),
        arrowstyle=f"{style},head_length=4.8,head_width=3.0",
        connectionstyle=f"arc3,rad={rad}",
        color=color, linewidth=lw, linestyle=ls, zorder=z
    ))
    if label:
        mx = (x1 + x2) / 2 + offset[0]
        my = (y1 + y2) / 2 + offset[1]
        ax.text(mx, my, label, fontsize=lsize, color=color, style="italic",
                ha="center", va="center",
                bbox=dict(boxstyle="square,pad=0.12", facecolor="white", edgecolor="none", alpha=0.92),
                zorder=z + 1)


def save_all(fig, stem: str):
    fig.savefig(OUT / f"{stem}.pdf", bbox_inches="tight", pad_inches=0.05)
    fig.savefig(OUT / f"{stem}.png", dpi=300, bbox_inches="tight", pad_inches=0.05)
    fig.savefig(OUT / f"{stem}.svg", bbox_inches="tight", pad_inches=0.05)
    plt.close(fig)


# =============================================================================
# FIG 01: Clean Minimal System Architecture
# =============================================================================
def build_fig01():
    fig, ax = plt.subplots(figsize=(9.8, 5.2))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    # --- Tier 1: Local Control Plane ---
    ax.add_patch(FancyBboxPatch((0.01, 0.825), 0.98, 0.155,
                                boxstyle="round,pad=0.001,rounding_size=0.008",
                                facecolor=C_BG_GRAY, edgecolor=C_LINE, lw=0.85, ls="--", zorder=1))
    ax.text(0.022, 0.955, "LOCAL CONTROL PLANE (127.0.0.1)", fontsize=7.5, fontweight="bold",
            color=C_NAVY, ha="left", va="center", zorder=2)

    node(ax, 0.025, 0.842, 0.295, 0.090, "Web Console", "Live SSE · Routing · Calibration", edge=C_LINE)
    node(ax, 0.352, 0.842, 0.296, 0.090, "ControlCenter (:8977)", "Python stdlib · Probes · KeyStore", edge=C_NAVY, tcol=C_NAVY, lw=1.15)
    node(ax, 0.680, 0.842, 0.295, 0.090, "OS Abstraction", "macOS (ARM64) & Windows (x64)", edge=C_LINE)
    arrow(ax, 0.322, 0.887, 0.350, 0.887, color=C_NAVY, style="<|-|>")
    arrow(ax, 0.650, 0.887, 0.678, 0.887, color=C_LINE, style="<|-|>")

    # --- Tier 2: Shared Multimodal Pipeline ---
    ax.add_patch(FancyBboxPatch((0.01, 0.445), 0.98, 0.330,
                                boxstyle="round,pad=0.001,rounding_size=0.008",
                                facecolor=C_BG_CORE, edgecolor=C_NAVY, lw=1.05, zorder=1))
    ax.text(0.022, 0.750, "SHARED MULTIMODAL VOICE, GAZE & BRAIN PIPELINE", fontsize=7.6, fontweight="bold",
            color=C_NAVY, ha="left", va="center", zorder=2)

    # Top row inside pipeline: Mic -> Local STT -> Refiner LLM -> Editor LLM + MCP
    node(ax, 0.025, 0.615, 0.175, 0.105, "Mic Ring Buffer", "ffmpeg 16 kHz PCM", edge=C_LINE)
    node(ax, 0.238, 0.615, 0.185, 0.105, "Local STT", "MLX / faster-whisper", edge=C_NAVY)
    node(ax, 0.462, 0.615, 0.205, 0.105, "Stage 1: Refiner", "Clean edits · Expand builds", edge=C_NAVY)
    node(ax, 0.718, 0.540, 0.256, 0.180, "Stage 2: Editor + MCP",
         "Claude Code · Codex · APIs\nMulti-step tools · 1-step Undo", edge=C_NAVY, tcol=C_NAVY, lw=1.15)

    # Bottom row inside pipeline: Gaze -> Grounder -> Meta Guard
    node(ax, 0.025, 0.470, 0.175, 0.105, "Gaze Source", "Webcam · Mouse · XR", edge=C_LINE)
    node(ax, 0.238, 0.470, 0.185, 0.105, "Deictic Grounder", "[-0.6, +0.2] s window", edge=C_NAVY)
    node(ax, 0.462, 0.470, 0.205, 0.105, "Meta & Safety Guard", "Instant stop · Undo · Refusal",
         bg=C_ALERT_BG, edge=C_ALERT, tcol=C_ALERT)

    arrow(ax, 0.202, 0.668, 0.236, 0.668, color=C_LINE)
    arrow(ax, 0.425, 0.668, 0.460, 0.668, "words", C_NAVY, offset=(0, 0.022))
    arrow(ax, 0.669, 0.668, 0.716, 0.668, "brief", C_NAVY, offset=(0, 0.022))

    arrow(ax, 0.202, 0.522, 0.236, 0.522, color=C_LINE)
    arrow(ax, 0.330, 0.613, 0.330, 0.577, color=C_NAVY)
    arrow(ax, 0.425, 0.522, 0.460, 0.522, "focus", C_NAVY, offset=(0, 0.022))
    arrow(ax, 0.564, 0.577, 0.564, 0.613, color=C_NAVY, ls="--")
    arrow(ax, 0.669, 0.522, 0.716, 0.575, "stop", C_ALERT, ls="--", offset=(-0.005, -0.022))

    # Control Plane <-> Pipeline
    arrow(ax, 0.500, 0.823, 0.500, 0.777, "settings & SSE", C_NAVY, style="<|-|>", offset=(0.075, 0.0))

    # --- Tier 3: Three 3D Hosts ---
    hosts = [
        (0.010, C_BLENDER, C_BLENDER_BG, "HOST 1: BLENDER",
         "Bridge (:9877) + MCP (:9876)", "bpy · 24-ray · Z=0 · 1 Undo",
         "Zero-Disk Pictures", "512 px RAM crop → Haiku"),
        (0.344, C_UNITY, C_UNITY_BG, "HOST 2: UNITY DESKTOP",
         "Bridge (:9878) + Built-in MCP", "Roslyn C# · CPU pick · Y=0",
         "Voice ML-Agents (:5004)", "Local RL train & ONNX import"),
        (0.678, C_VR, C_VR_BG, "HOST 3: UNITY VR (QUEST PRO)",
         "OpenXR VR Bridge (:9878)", "B/Y PTT · 45 Hz eye/head · HUD",
         "Play-Mode Keep (VRKeep)", "Persists edits as 1 Undo"),
    ]
    for hx, col, bg, htitle, m1, s1, m2, s2 in hosts:
        ax.add_patch(FancyBboxPatch((hx, 0.020), 0.312, 0.355,
                                    boxstyle="round,pad=0.001,rounding_size=0.008",
                                    facecolor=bg, edgecolor=col, lw=1.1, zorder=1))
        ax.text(hx + 0.156, 0.348, htitle, fontsize=7.9, fontweight="bold", color=col,
                ha="center", va="center", zorder=2)
        ax.plot([hx, hx + 0.312], [0.322, 0.322], color=col, lw=0.8, zorder=2)
        node(ax, hx + 0.016, 0.185, 0.280, 0.115, m1, s1, edge=col, tsize=8.0, ssize=6.9)
        node(ax, hx + 0.016, 0.042, 0.280, 0.115, m2, s2, edge=col, ls="--", tcol=col, tsize=8.0, ssize=6.9)

    arrow(ax, 0.166, 0.443, 0.166, 0.378, "TCP + MCP", C_BLENDER, style="<|-|>", offset=(0.055, 0.0))
    arrow(ax, 0.500, 0.443, 0.500, 0.378, "TCP + stdio MCP", C_UNITY, style="<|-|>", offset=(0.075, 0.0))
    arrow(ax, 0.834, 0.443, 0.834, 0.378, "vr_* + stdio MCP", C_VR, style="<|-|>", offset=(0.075, 0.0))

    save_all(fig, "fig01_system_architecture")


# =============================================================================
# FIG 02: Clean 4-Stage Three-Host Pipeline Contrast
# =============================================================================
def build_fig02():
    fig, ax = plt.subplots(figsize=(9.8, 4.7))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    stage_ys = [0.73, 0.51, 0.29, 0.07]
    stage_h = 0.150
    stage_labels = ["1. Input\n& Trigger", "2. Gaze &\nPicking", "3. Execution\n& Feedback", "4. Undo &\nPersistence"]
    for sy, sl in zip(stage_ys, stage_labels):
        node(ax, 0.010, sy, 0.125, stage_h, sl, bg=C_BG_GRAY, edge=C_LINE, tcol=C_NAVY, tsize=8.1)

    cols = [
        (0.155, 0.268, "(a) Blender Desktop", C_BLENDER, C_BLENDER_BG, [
            ("Keyboard / Sidebar PTT", "Option+Space · System mic"),
            ("Webcam / Mouse (24-Ray)", "Object + part · Z=0 plane"),
            ("Official MCP (bpy)", "Aqua bubble · 1–3 marks · Crop"),
            ("Atomic Blender Undo", "1 named Undo step per edit"),
        ]),
        (0.440, 0.268, "(b) Unity Desktop", C_UNITY, C_UNITY_BG, [
            ("Editor Shortcut PTT", "Option+Space · System mic"),
            ("SceneView CPU Picking", "24-ray mesh hit · Y=0 plane"),
            ("Roslyn C# + ML-Agents", "No reload · 1–3 keys/speech"),
            ("Collapsed Undo Group", "Survives script domain reloads"),
        ]),
        (0.725, 0.265, "(c) Unity VR (Quest Pro)", C_VR, C_VR_BG, [
            ("Controller B / Y PTT", "Hands-free · Quest mic"),
            ("OpenXR 45 Hz Eye / Head", "3D part drill + surface hit"),
            ("In-Headset Diegetic UI", "Floating HUD · 3D gaze dot"),
            ("Play-Mode Keep (VRKeep)", "Replays Play edits as 1 Undo"),
        ]),
    ]

    for cx, cw, title, col, bg, items in cols:
        ax.add_patch(FancyBboxPatch((cx, 0.030), cw, 0.945,
                                    boxstyle="round,pad=0.001,rounding_size=0.008",
                                    facecolor=bg, edgecolor=col, lw=1.0, ls="--", zorder=1))
        ax.text(cx + cw / 2, 0.935, title, fontsize=8.8, fontweight="bold", color=col,
                ha="center", va="center", zorder=2)
        for i, (t, s) in enumerate(items):
            sy = stage_ys[i]
            node(ax, cx + 0.014, sy, cw - 0.028, stage_h, t, s, edge=col, tsize=8.0, ssize=7.0, z=2.5)
            if i < len(items) - 1:
                arrow(ax, cx + cw / 2, sy, cx + cw / 2, stage_ys[i + 1] + stage_h, color=col, lw=1.05, z=3)

    save_all(fig, "fig02_three_host_pipelines")


# =============================================================================
# FIG 03: Clean Concurrency & Multimodal Temporal Alignment
# =============================================================================
def build_fig03():
    fig, ax = plt.subplots(figsize=(9.8, 5.4))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    # --- Panel (a): 3-Thread Concurrency ---
    ax.add_patch(FancyBboxPatch((0.01, 0.495), 0.98, 0.490,
                                boxstyle="round,pad=0.001,rounding_size=0.008",
                                facecolor="white", edgecolor=C_LINE, lw=0.85, zorder=1))
    ax.text(0.022, 0.962, "(a)  Concurrent Three-Thread Runtime", fontsize=8.8, fontweight="bold",
            color=C_INK, ha="left", va="center")

    lanes = [
        (0.810, 0.125, "Poll\n(20 Hz)", C_BG_CORE, C_NAVY),
        (0.660, 0.125, "STT\n(async)", "#F4F9F9", C_TEAL),
        (0.510, 0.125, "Edit\n(serial)", C_VR_BG, C_VR),
    ]
    for ly, lh, lbl, bg, col in lanes:
        ax.add_patch(FancyBboxPatch((0.022, ly), 0.956, lh,
                                    boxstyle="round,pad=0.001,rounding_size=0.006",
                                    facecolor=bg, edgecolor=col, lw=0.8, ls="--", zorder=1.5))
        node(ax, 0.030, ly + 0.015, 0.095, lh - 0.030, lbl, edge=col, tcol=col, tsize=8.0, z=2)

    # Lane 1
    node(ax, 0.155, 0.825, 0.230, 0.095, "Bridge Poll (50 ms)", "PTT · pointer · gaze marker", edge=C_NAVY, tsize=7.9, ssize=6.9, z=2.5)
    node(ax, 0.425, 0.825, 0.235, 0.095, "Context Snapshot", "[t0, t1] · selection · names", edge=C_NAVY, tsize=7.9, ssize=6.9, z=2.5)
    node(ax, 0.700, 0.825, 0.262, 0.095, "audio_q (FIFO)", "Handoff (0.3–60 s holds)", edge=C_NAVY, ls=":", tsize=7.9, ssize=6.9, z=2.5)
    arrow(ax, 0.387, 0.872, 0.423, 0.872, color=C_NAVY)
    arrow(ax, 0.662, 0.872, 0.698, 0.872, color=C_NAVY)

    # Lane 2
    node(ax, 0.155, 0.675, 0.230, 0.095, "Slice & Transcribe", "Local STT + word timestamps", edge=C_TEAL, tsize=7.9, ssize=6.9, z=2.5)
    node(ax, 0.425, 0.675, 0.235, 0.095, "Fast Router", "Copy gaze · detect stop/undo", edge=C_TEAL, tsize=7.9, ssize=6.9, z=2.5)
    node(ax, 0.700, 0.675, 0.262, 0.095, "Instant Preemption", "Drain edit_q + interrupt LLM",
         bg=C_ALERT_BG, edge=C_ALERT, tcol=C_ALERT, lw=1.1, tsize=7.9, ssize=6.9, z=2.5)
    arrow(ax, 0.800, 0.824, 0.270, 0.772, "clip", C_NAVY, rad=-0.03, offset=(0.0, 0.012))
    arrow(ax, 0.387, 0.722, 0.423, 0.722, color=C_TEAL)
    arrow(ax, 0.662, 0.722, 0.698, 0.722, "stop", C_ALERT, lw=1.15, offset=(0, 0.018))

    # Lane 3
    node(ax, 0.155, 0.525, 0.175, 0.095, "1. Ground", "Ray hits / clarify", edge=C_VR, tsize=7.8, ssize=6.8, z=2.5)
    node(ax, 0.362, 0.525, 0.175, 0.095, "2. Refine", "Clean / brief", edge=C_VR, tsize=7.8, ssize=6.8, z=2.5)
    node(ax, 0.569, 0.525, 0.185, 0.095, "3. Edit (MCP)", "Tools in host", edge=C_VR, tsize=7.8, ssize=6.8, z=2.5)
    node(ax, 0.786, 0.525, 0.176, 0.095, "4. Atomic Undo", "1 step + log", edge=C_VR, tcol=C_VR, lw=1.05, tsize=7.8, ssize=6.8, z=2.5)
    arrow(ax, 0.542, 0.674, 0.242, 0.622, "edit_q", C_VR, rad=-0.03, offset=(0.03, 0.012))
    arrow(ax, 0.332, 0.572, 0.360, 0.572, color=C_VR)
    arrow(ax, 0.539, 0.572, 0.567, 0.572, color=C_VR)
    arrow(ax, 0.756, 0.572, 0.784, 0.572, color=C_VR)
    arrow(ax, 0.830, 0.674, 0.662, 0.622, "preempt", C_ALERT, ls="--", lw=1.1, rad=0.05, offset=(0.04, 0.008))

    # --- Panel (b): Temporal Alignment (Full-Width Clean Timeline) ---
    ax.add_patch(FancyBboxPatch((0.01, 0.015), 0.98, 0.450,
                                boxstyle="round,pad=0.001,rounding_size=0.008",
                                facecolor="white", edgecolor=C_LINE, lw=0.85, zorder=1))
    ax.text(0.022, 0.442, "(b)  Speech–Gaze Temporal Alignment (\"Move this over there\")",
            fontsize=8.8, fontweight="bold", color=C_INK, ha="left", va="center")

    x0, x1 = 0.165, 0.955
    t_max = 3.5
    t2x = lambda s: x0 + (s / t_max) * (x1 - x0)

    axis_y = 0.088
    ax.plot([x0, x1], [axis_y, axis_y], color=C_INK, lw=0.9, zorder=2)
    for sec in np.arange(0.0, 3.51, 0.5):
        tx = t2x(sec)
        ax.plot([tx, tx], [axis_y, axis_y - 0.012], color=C_INK, lw=0.85, zorder=2)
        ax.text(tx, axis_y - 0.028, f"{sec:.1f} s", fontsize=7.2, color=C_SUB, ha="center", va="center")
    ax.text((x0 + x1) / 2, 0.032, "Session Time (s)", fontsize=7.8, fontweight="bold", color=C_INK, ha="center", va="center")

    tracks = [
        (0.382, "PTT Hold", C_INK),
        (0.312, "Audio Clip", C_TEAL),
        (0.242, "STT Words", C_NAVY),
        (0.170, "Gaze Stream", C_VR),
    ]
    for ty, lbl, col in tracks:
        ax.text(0.150, ty, lbl, fontsize=7.8, fontweight="bold", color=col, ha="right", va="center")
        ax.plot([x0, x1], [ty, ty], color="#E2E8F0", lw=0.8, zorder=1.2)

    w1_0, w1_1 = 1.38, 1.66
    w2_0, w2_1 = 2.46, 2.78
    g1_0, g1_1 = w1_0 - 0.60, w1_1 + 0.20  # 0.78 .. 1.86
    g2_0, g2_1 = w2_0 - 0.60, w2_1 + 0.20  # 1.86 .. 2.98

    ax.add_patch(Rectangle((t2x(g1_0), 0.145), t2x(g1_1) - t2x(g1_0), 0.128,
                           facecolor=C_VR_BG, edgecolor=C_VR, lw=0.9, ls="--", zorder=1.6))
    ax.add_patch(Rectangle((t2x(g2_0), 0.145), t2x(g2_1) - t2x(g2_0), 0.128,
                           facecolor=C_BLENDER_BG, edgecolor=C_BLENDER, lw=0.9, ls="--", zorder=1.6))

    # PTT
    t0, t1 = 0.75, 3.00
    ax.add_patch(Rectangle((t2x(t0), 0.366), t2x(t1) - t2x(t0), 0.032,
                           facecolor="#334155", edgecolor=C_INK, lw=0.8, zorder=3))
    ax.text(t2x((t0 + t1) / 2), 0.382, r"PTT Active  [$t_0 = 0.75\,\mathrm{s} \rightarrow t_1 = 3.00\,\mathrm{s}$]",
            color="white", fontsize=7.6, ha="center", va="center", zorder=4)

    # Audio
    a0, a1 = t0 - 0.35, t1 + 0.15
    ax.add_patch(Rectangle((t2x(a0), 0.297), t2x(t0) - t2x(a0), 0.030,
                           facecolor="#E2E8F0", edgecolor=C_TEAL, lw=0.8, hatch="///", zorder=3))
    ax.text(t2x((a0 + t0) / 2), 0.312, "-0.35 s", color=C_INK, fontsize=6.8, ha="center", va="center",
            bbox=dict(boxstyle="square,pad=0.05", facecolor="white", edgecolor="none", alpha=0.85), zorder=4)
    ax.add_patch(Rectangle((t2x(t0), 0.297), t2x(t1) - t2x(t0), 0.030,
                           facecolor="#D1E7EA", edgecolor=C_TEAL, lw=0.8, zorder=3))
    ax.text(t2x((t0 + t1) / 2), 0.312, "Ring-Buffer PCM Slice", color=C_INK, fontsize=7.4, ha="center", va="center", zorder=4)
    ax.add_patch(Rectangle((t2x(t1), 0.297), t2x(a1) - t2x(t1), 0.030,
                           facecolor="#E2E8F0", edgecolor=C_TEAL, lw=0.8, hatch="///", zorder=3))
    ax.text(t2x((t1 + a1) / 2), 0.340, "+0.15 s", color=C_TEAL, fontsize=6.8, ha="center", va="center", zorder=4)

    # Words
    for ws, we, txt, deictic, col in [
        (0.92, 1.30, "Move", False, "#E2E8F0"),
        (w1_0, w1_1, "this", True, C_VR),
        (1.76, 2.20, "over", False, "#E2E8F0"),
        (w2_0, w2_1, "there", True, C_BLENDER),
    ]:
        ax.add_patch(Rectangle((t2x(ws), 0.226), t2x(we) - t2x(ws), 0.032,
                               facecolor=col, edgecolor=col if deictic else C_LINE, lw=0.8, zorder=3))
        ax.text(t2x((ws + we) / 2), 0.242, f'"{txt}"', color="white" if deictic else C_INK,
                fontsize=7.8, fontweight="bold" if deictic else "normal", ha="center", va="center", zorder=4)

    # Gaze samples
    for t in np.linspace(0.15, 3.35, 58):
        c, s = (C_VR, 22) if g1_0 <= t < g1_1 else ((C_BLENDER, 22) if g2_0 <= t <= g2_1 else ("#CBD5E1", 12))
        ax.scatter(t2x(t), 0.170, s=s, color=c, zorder=3.5)

    ax.text(t2x((g1_0 + g1_1) / 2), 0.118, r"Window 1: $[-0.6, +0.2]\,\mathrm{s}$" + "\n" + r"$\rightarrow$ Target Object ID",
            fontsize=7.0, fontweight="bold", color=C_VR, ha="center", va="center", linespacing=1.15)
    ax.text(t2x((g2_0 + g2_1) / 2), 0.118, r"Window 2: $[-0.6, +0.2]\,\mathrm{s}$" + "\n" + r"$\rightarrow$ Placement $(x, y, z)$",
            fontsize=7.0, fontweight="bold", color=C_BLENDER, ha="center", va="center", linespacing=1.15)

    save_all(fig, "fig03_signal_chain_timing")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    build_fig01()
    build_fig02()
    build_fig03()
    print("Generated clean minimal fig01, fig02, fig03 (PDF, PNG, SVG).")
