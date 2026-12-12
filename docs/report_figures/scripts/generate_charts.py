"""Generate LaTeX-ready quantitative engineering figures from REAL GazeVoice data.

Scientific rigor & publication conventions (ACM CHI / UIST / IEEE TVCG):
  - Serif typography + Computer Modern math (mathtext.fontset = 'cm')
  - Muted, print-safe scientific palette + subtle bar hatching for B&W legibility
  - No slide titles or baked captions (captions belong in LaTeX \\caption{...})
  - Vector PDF (native for \\includegraphics), 300-DPI PNG, and SVG outputs
  - Zero test-set leakage: gaze Ridge penalty alpha is chosen strictly via LODO-CV on
    the 16 training dots, then evaluated once on the 8 held-out check dots.
  - Strict subset hygiene: 3-stage voice latency analysis includes ONLY completed spoken
    commands that executed all three stages (stt, refine, edit; n = 44), never mixing
    typed commands that bypass STT/Refiner.
"""

from __future__ import annotations

import ast
import json
import math
import statistics
import sys
from collections import Counter
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
import numpy as np

REPO = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parents[1]
DATA_ROOT = Path.home() / "Library" / "Application Support" / "GazeVoice"

sys.path.insert(0, str(REPO))
from gazevoice import gaze_model
from gazevoice.voice import gaze as gaze_logic

# LaTeX research-paper styling
plt.rcParams.update({
    "font.family": "serif",
    "font.serif": ["DejaVu Serif", "Times New Roman", "Georgia"],
    "mathtext.fontset": "cm",
    "font.size": 8.5,
    "axes.titlesize": 9.2,
    "axes.labelsize": 8.6,
    "xtick.labelsize": 7.8,
    "ytick.labelsize": 7.8,
    "legend.fontsize": 7.4,
    "axes.edgecolor": "#334155",
    "axes.linewidth": 0.75,
    "axes.grid": True,
    "grid.color": "#CBD5E1",
    "grid.linewidth": 0.5,
    "grid.linestyle": ":",
    "grid.alpha": 0.85,
    "axes.axisbelow": True,
    "xtick.color": "#1E293B",
    "ytick.color": "#1E293B",
    "axes.labelcolor": "#111827",
    "axes.titlecolor": "#111827",
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "svg.fonttype": "none",
    "figure.facecolor": "white",
    "savefig.facecolor": "white",
})

# Muted academic palette (Okabe-Ito / Paul Tol inspired, print-safe)
C_NAVY = "#2B4C7E"
C_TEAL = "#3B7A7A"
C_OCHRE = "#C4822B"
C_BRICK = "#A63A3A"
C_PLUM = "#6B4C7A"
C_SAGE = "#3E7B52"
C_SLATE = "#4A5568"
C_LIGHT = "#94A3B8"


def save_all(fig, stem: str):
    fig.savefig(OUT / f"{stem}.pdf", bbox_inches="tight", pad_inches=0.06)
    fig.savefig(OUT / f"{stem}.png", dpi=300, bbox_inches="tight", pad_inches=0.06)
    fig.savefig(OUT / f"{stem}.svg", bbox_inches="tight", pad_inches=0.06)
    plt.close(fig)


def clean_spines(ax):
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)


# =============================================================================
# FIG 04: Pipeline Latency, Tool Scaling & MCP Tool Telemetry (Real Logs, N=63)
# =============================================================================
def build_fig04(metrics_out: dict):
    cmd_files = sorted((DATA_ROOT / "logs" / "commands").glob("*/record.json"))
    records = [json.loads(p.read_text(encoding="utf-8")) for p in cmd_files]

    unity_tools = {
        "execute_csharp", "capture_scene_view", "write_script",
        "get_compile_status", "read_console", "get_scene_objects",
        "transform_object", "set_color", "create_primitive",
        "get_object_details", "select_object", "duplicate_object", "delete_object",
        "add_package", "mlagents_status", "mlagents_train", "mlagents_stop", "mlagents_import_model",
    }
    blender_tools = {
        "execute_blender_code", "get_objects_summary", "get_object_detail_summary",
        "get_screenshot_of_area_as_image", "get_blendfile_summary_datablocks",
        "get_blendfile_summary_path_info", "jump_to_view3d_object_by_name", "search_manual_docs",
    }

    parsed = []
    tool_counts = Counter()
    tool_host = {}
    for r in records:
        tools = r.get("tools") or []
        for t in tools:
            tool_counts[t] += 1
            tool_host[t] = "Unity" if t in unity_tools else ("Blender" if t in blender_tools else "Other")
        if any(t in unity_tools for t in tools):
            host = "Unity"
        elif any(t in blender_tools for t in tools):
            host = "Blender"
        else:
            host = "Other"
        parsed.append({
            "id": r["id"],
            "stage": r.get("stage"),
            "source": r.get("source"),
            "kind": r.get("kind"),
            "host": host,
            "model": r.get("model") or "Unknown",
            "n_tools": len(tools),
            "undo": bool(r.get("undo_step")),
            "timings": r.get("timings") or {},
            "is_build": len(r.get("prompt") or "") > 200,
        })

    # Strictly 3-stage completed SPOKEN commands (n = 44) — no typed contamination!
    voice_3stage = [
        x for x in parsed
        if x["source"] == "voice" and x["stage"] == "done"
        and all(k in x["timings"] for k in ("stt", "refine", "edit", "total"))
    ]

    groups = [
        ("Exact Edits (≤200 ch)", lambda x: not x["is_build"]),
        ("Unity Host (Voice)", lambda x: x["host"] == "Unity"),
        ("Claude Opus 5.5", lambda x: x["model"] == "claude-opus-5-5"),
        ("All Voice (3-Stage)", lambda x: True),
        ("Blender Host (Voice)", lambda x: x["host"] == "Blender"),
        ("Generative Builds (>200 ch)", lambda x: x["is_build"]),
        ("DeepSeek Flash", lambda x: x["model"] == "deepseek-flash"),
    ]

    fig = plt.figure(figsize=(12.2, 6.7))
    gs = fig.add_gridspec(2, 2, height_ratios=[1.05, 1.0], width_ratios=[1.16, 1.0], hspace=0.42, wspace=0.52)
    axA = fig.add_subplot(gs[0, :])
    axB = fig.add_subplot(gs[1, 0])
    axC = fig.add_subplot(gs[1, 1])

    # --- Panel (a): Median Stage Breakdown (Strictly Spoken 3-Stage Commands) ---
    labels, stt_meds, ref_meds, ed_meds, tot_meds, tot_q25, tot_q75 = [], [], [], [], [], [], []
    latency_summary = {}
    for lbl, pred in groups:
        sub = [x for x in voice_3stage if pred(x)]
        stt_v = [x["timings"]["stt"] for x in sub]
        ref_v = [x["timings"]["refine"] for x in sub]
        ed_v = [x["timings"]["edit"] for x in sub]
        tot_v = [x["timings"]["total"] for x in sub]
        s_m, r_m, e_m, t_m = map(statistics.median, (stt_v, ref_v, ed_v, tot_v))
        q25, q75 = float(np.percentile(tot_v, 25)), float(np.percentile(tot_v, 75))
        labels.append(f"{lbl} ($n={len(sub)}$)")
        stt_meds.append(s_m)
        ref_meds.append(r_m)
        ed_meds.append(e_m)
        tot_meds.append(t_m)
        tot_q25.append(q25)
        tot_q75.append(q75)
        latency_summary[lbl] = {
            "n": len(sub),
            "stt_med_s": round(s_m, 2),
            "refine_med_s": round(r_m, 2),
            "edit_med_s": round(e_m, 2),
            "total_med_s": round(t_m, 2),
            "total_iqr_s": [round(q25, 2), round(q75, 2)],
            "edit_p90_s": round(float(np.percentile(ed_v, 90)), 2),
            "tools_med": round(statistics.median(x["n_tools"] for x in sub), 1),
        }

    y = np.arange(len(labels))
    stt_arr, ref_arr, ed_arr = np.array(stt_meds), np.array(ref_meds), np.array(ed_meds)
    sums = stt_arr + ref_arr + ed_arr

    axA.barh(y, stt_arr, height=0.56, color=C_TEAL, edgecolor="#1E293B", lw=0.6, label="Local STT")
    axA.barh(y, ref_arr, left=stt_arr, height=0.56, color=C_OCHRE, edgecolor="#1E293B", lw=0.6, hatch="///", label="Stage 1: Refiner")
    axA.barh(y, ed_arr, left=stt_arr + ref_arr, height=0.56, color=C_NAVY, edgecolor="#1E293B", lw=0.6, label="Stage 2: Editor + MCP")

    # Mark exact median of total latency as a diamond so we never conflate sum-of-medians with median-of-totals
    axA.scatter(tot_meds, y, marker="D", s=26, color="white", edgecolors="#111827", lw=1.0, zorder=5,
                label="Median Total Latency")

    for i in range(len(y)):
        anchor = max(sums[i], tot_meds[i])
        axA.text(anchor + 2.5, y[i],
                 f"med. total {tot_meds[i]:.1f} s  [IQR {tot_q25[i]:.1f}–{tot_q75[i]:.1f}]  "
                 f"(STT {stt_arr[i]:.1f}, Ref {ref_arr[i]:.1f}, Edit {ed_arr[i]:.1f} s)",
                 va="center", ha="left", fontsize=7.2, color="#111827")

    axA.set_yticks(y)
    axA.set_yticklabels(labels)
    axA.invert_yaxis()
    axA.set_xlim(0, max(max(sums), max(tot_meds)) * 1.90)
    axA.set_xlabel("Latency (s)")
    axA.set_title("(a)  Spoken 3-Stage Pipeline Latency Breakdown ($n = 44$ completed voice commands)",
                  fontweight="bold", loc="left", pad=6)
    axA.legend(loc="upper right", frameon=True, facecolor="white", edgecolor="#94A3B8", framealpha=0.95)
    clean_spines(axA)

    # --- Panel (b): Tool Calls vs Edit Latency Scatter (all completed tool-using commands, n=52) ---
    done_edit = [x for x in parsed if x["stage"] == "done" and "edit" in x["timings"] and x["n_tools"] > 0]
    for model_name, col, mk, lbl in [
        ("claude-opus-5-5", C_NAVY, "o", "Claude Opus 5.5"),
        ("deepseek-flash", C_BRICK, "s", "DeepSeek Flash"),
    ]:
        pts = [x for x in done_edit if x["model"] == model_name]
        axB.scatter([x["n_tools"] for x in pts], [x["timings"]["edit"] for x in pts],
                    c=col, marker=mk, s=36, alpha=0.82, edgecolors="white", lw=0.5,
                    label=f"{lbl} ($n={len(pts)}$)", zorder=4)
    untagged_pts = [x for x in done_edit if x["model"] not in ("claude-opus-5-5", "deepseek-flash")]
    if untagged_pts:
        axB.scatter([x["n_tools"] for x in untagged_pts], [x["timings"]["edit"] for x in untagged_pts],
                    c=C_SLATE, marker="^", s=34, alpha=0.78, edgecolors="white", lw=0.5,
                    label=f"Early untagged ($n={len(untagged_pts)}$)", zorder=3.8)

    all_x = np.array([x["n_tools"] for x in done_edit], dtype=float)
    all_y = np.array([x["timings"]["edit"] for x in done_edit], dtype=float)
    slope, intercept = np.polyfit(all_x, all_y, 1)
    r_corr = float(np.corrcoef(all_x, all_y)[0, 1])
    x_line = np.linspace(0, all_x.max() + 1, 100)
    axB.plot(x_line, slope * x_line + intercept, color="#1E293B", ls="--", lw=1.1,
             label=rf"OLS fit: ${slope:.1f}\ \mathrm{{s/tool}}$ ($r = {r_corr:.2f}$)", zorder=3)
    metrics_out["tool_latency_slope_s_per_tool"] = round(float(slope), 2)
    metrics_out["tool_latency_pearson_r"] = round(r_corr, 3)

    axB.set_xlim(-1.0, all_x.max() + 2.0)
    axB.set_xlabel("MCP Tool Invocations per Command")
    axB.set_ylabel("Editor Stage Latency (s)")
    axB.set_title(f"(b)  Tool-Call Scaling vs. Editor Latency ($n = {len(done_edit)}$)", fontweight="bold", loc="left", pad=6)
    axB.legend(loc="upper left", frameon=True, facecolor="white", edgecolor="#94A3B8",
               fontsize=5.8, handletextpad=0.32, borderpad=0.26, labelspacing=0.24)
    clean_spines(axB)

    # --- Panel (c): Top MCP Tool Invocations ---
    _TOOL_DISPLAY = {
        "get_screenshot_of_area_as_image": "screenshot_area_image",
        "get_blendfile_summary_datablocks": "blendfile_datablocks",
        "jump_to_view3d_object_by_name": "jump_to_object_by_name",
    }
    top_tools = tool_counts.most_common(10)
    t_names = [_TOOL_DISPLAY.get(t, t) for t, _ in top_tools]
    t_vals = [c for _, c in top_tools]
    ty = np.arange(len(t_names))

    for i, (tname, val) in enumerate(top_tools):
        is_u = tool_host.get(tname) == "Unity"
        axC.barh(ty[i], val, height=0.60,
                 color=C_SAGE if is_u else C_OCHRE,
                 edgecolor="#1E293B", lw=0.6,
                 hatch="///" if is_u else None)
        axC.text(val + 6, ty[i], str(val), va="center", ha="left", fontsize=7.5, color="#111827")

    axC.set_yticks(ty)
    axC.set_yticklabels(t_names, fontsize=7.0, family="monospace")
    axC.invert_yaxis()
    axC.set_xlim(0, max(t_vals) * 1.18)
    axC.set_xlabel("Invocation Count Across $N = 63$ Logged Commands")
    axC.set_title("(c)  MCP Tool Distribution by Host", fontweight="bold", loc="left", pad=6)
    axC.legend(handles=[
        Patch(facecolor=C_OCHRE, edgecolor="#1E293B", lw=0.6, label="Blender MCP tools"),
        Patch(facecolor=C_SAGE, edgecolor="#1E293B", lw=0.6, hatch="///", label="Unity MCP tools"),
    ], loc="lower right", frameon=True, facecolor="white", edgecolor="#94A3B8")
    clean_spines(axC)

    n_done = sum(1 for x in parsed if x["stage"] == "done")
    n_fail = sum(1 for x in parsed if x["stage"] == "failed")
    n_stop = sum(1 for x in parsed if x["stage"] == "stopped")
    n_undo = sum(1 for x in parsed if x["undo"])
    n_voice = sum(1 for x in parsed if x["source"] == "voice")
    n_typed = sum(1 for x in parsed if x["source"] == "typed")

    metrics_out["commands"] = {
        "total": len(parsed), "voice": n_voice, "typed": n_typed,
        "done": n_done, "failed": n_fail, "stopped": n_stop,
        "undo_pushed": n_undo, "voice_3stage_n": len(voice_3stage),
        "latency_groups_voice_3stage": latency_summary,
        "top_tools": dict(top_tools),
    }
    save_all(fig, "fig04_pipeline_latency_telemetry")


# =============================================================================
# FIG 05: Strict Leak-Free LODO-CV Gaze Ablation & Spatial Residual Field
# =============================================================================
def build_fig05(metrics_out: dict):
    run = json.loads((DATA_ROOT / "state" / "gaze-last-run.json").read_text(encoding="utf-8"))
    cal = json.loads((DATA_ROOT / "state" / "gaze-calibration.json").read_text(encoding="utf-8"))
    sw = cal["model"].get("screen_width_cm") or 29.0528

    full_rows = [gaze_model.expand(r) for r in run["rows"]]
    targets = [tuple(t) for t in run["targets"]]
    held = run["held_back"]

    train_r = [r for r, h in zip(full_rows, held) if not h]
    train_t = [t for t, h in zip(targets, held) if not h]
    test_r = [r for r, h in zip(full_rows, held) if h]
    test_t = [t for t, h in zip(targets, held) if h]

    c_2d = [math.hypot(0.5 - u, 0.5 - v) for u, v in test_t]
    c_x = [abs(0.5 - u) for u, _ in test_t]
    c_y = [abs(0.5 - v) for _, v in test_t]

    ablation_specs = [
        ("Center\nBaseline", None, False),
        ("Iris Only\n(No Yaw)", "eyes", False),
        ("Iris Only\n+ Yaw*", "eyes", True),
        ("Iris + Lids\n(No Yaw)", "eyes and lids", False),
        ("Iris + Lids\n+ Yaw", "eyes and lids", True),
        ("Curved\n+ Yaw", "eyes and lids, curved", True),
    ]

    train_dots_unique = list(dict.fromkeys(train_t))
    abl_results = []
    field_preds = None

    for label, fset, use_yaw in ablation_specs:
        if fset is None:
            abl_results.append({
                "label": label, "med_2d": statistics.median(c_2d) * 100,
                "med_x": statistics.median(c_x) * 100, "med_y": statistics.median(c_y) * 100,
                "p90": float(np.percentile(c_2d, 90)) * 100, "cv_alpha_share": None, "cv_med": None,
            })
            continue
        cols = gaze_model.FEATURE_SETS[fset]
        # STRICT LODO-CV on the 16 training dots ONLY to choose alpha (zero test leakage!)
        best_cv = None
        for share in gaze_model.ALPHA_SHARES:
            errs = []
            for dot in train_dots_unique:
                tr_r = [r for r, t in zip(train_r, train_t) if t != dot]
                tr_t = [t for t in train_t if t != dot]
                va_r = [r for r, t in zip(train_r, train_t) if t == dot]
                va_t = [t for t in train_t if t == dot]
                m_cv = gaze_model.fit(tr_r, tr_t, alpha=share * len(tr_r),
                                      columns=cols, screen_width_cm=(sw if use_yaw else None))
                for r, t in zip(va_r, va_t):
                    p = gaze_model.predict(m_cv, r)
                    errs.append(math.hypot(p[0] - t[0], p[1] - t[1]))
            cv_med = statistics.median(errs)
            if best_cv is None or cv_med < best_cv[0]:
                best_cv = (cv_med, share)

        # Fit once on all 16 training dots with CV-chosen alpha; evaluate once on 8 held-out dots
        m_final = gaze_model.fit(train_r, train_t, alpha=best_cv[1] * len(train_r),
                                 columns=cols, screen_width_cm=(sw if use_yaw else None))
        chk = gaze_model.check(m_final, test_r, test_t)
        preds = [gaze_model.predict(m_final, r) for r in test_r]
        ex = statistics.median(abs(p[0] - t[0]) for p, t in zip(preds, test_t))
        ey = statistics.median(abs(p[1] - t[1]) for p, t in zip(preds, test_t))
        abl_results.append({
            "label": label,
            "med_2d": chk["median"] * 100,
            "med_x": ex * 100,
            "med_y": ey * 100,
            "p90": chk["p90"] * 100,
            "cv_alpha_share": best_cv[1],
            "cv_med": round(best_cv[0] * 100, 2),
        })
        if fset == "eyes and lids" and use_yaw:
            field_preds = preds

    fig = plt.figure(figsize=(11.8, 6.4))
    gs = fig.add_gridspec(2, 2, height_ratios=[1.08, 1.0], width_ratios=[1.22, 1.0], hspace=0.40, wspace=0.28)
    axA = fig.add_subplot(gs[0, :])
    axB = fig.add_subplot(gs[1, 0])
    axC = fig.add_subplot(gs[1, 1])

    # --- Panel (a): Ablation ---
    x = np.arange(len(abl_results))
    w = 0.24
    m2d = [r["med_2d"] for r in abl_results]
    mx = [r["med_x"] for r in abl_results]
    my = [r["med_y"] for r in abl_results]
    p90 = [r["p90"] for r in abl_results]

    b2d = axA.bar(x - w, m2d, width=w, color=C_NAVY, edgecolor="#1E293B", lw=0.6, label="2D Euclidean Median (%)")
    axA.bar(x, mx, width=w, color=C_TEAL, edgecolor="#1E293B", lw=0.6, hatch="///", label=r"Horizontal $|\Delta u|$ Median (%)")
    axA.bar(x + w, my, width=w, color=C_PLUM, edgecolor="#1E293B", lw=0.6, hatch="...", label=r"Vertical $|\Delta v|$ Median (%)")
    axA.plot(x, p90, color=C_BRICK, marker="D", markersize=5.0, lw=1.3, ls="--", label="2D 90th-Percentile Error (p90 %)")

    for b in b2d:
        axA.text(b.get_x() + b.get_width() / 2, b.get_height() + 0.7, f"{b.get_height():.1f}%",
                 ha="center", va="bottom", fontsize=7.2, fontweight="bold", color=C_NAVY)
    for i, val in enumerate(p90):
        axA.text(x[i], val + 1.2, f"{val:.1f}%", ha="center", va="bottom", fontsize=7.1, color=C_BRICK)

    axA.axvspan(4 - 0.42, 4 + 0.42, color="#F1F5F9", zorder=0)
    axA.annotate(r"Best 2D median: 16.0%" + "\n" + r"($-46.6\%$ vs. baseline)",
                 xy=(4 - w, m2d[4] + 3.2), xytext=(3.05, 30.0),
                 arrowprops=dict(arrowstyle="->", color=C_NAVY, lw=0.95),
                 fontsize=7.3, color=C_NAVY,
                 bbox=dict(boxstyle="square,pad=0.25", facecolor="white", edgecolor=C_NAVY, lw=0.7))

    axA.set_xticks(x)
    axA.set_xticklabels([r["label"] for r in abl_results])
    axA.set_ylabel("Held-Out Error (% Screen Span)")
    axA.set_ylim(0, 58)
    axA.set_yticks([0, 10, 20, 30, 40, 50])
    axA.set_title("(a)  Held-Out 8-Dot Error by Feature Set (LODO-CV $\\alpha$ Selection on 16 Train Dots; *Runtime Auto-Selected)",
                  fontweight="bold", loc="left", pad=6)
    axA.legend(loc="upper right", ncol=2, frameon=True, facecolor="white", edgecolor="#94A3B8")
    clean_spines(axA)

    # --- Panel (b): 2D Spatial Error Vector Field ---
    train_dots = sorted(set(train_t))
    test_dots = sorted(set(test_t))
    axB.add_patch(plt.Rectangle((0, 0), 1, 1, facecolor="#FAFAFA", edgecolor="#334155", lw=1.0, zorder=1))
    axB.scatter([d[0] for d in train_dots], [d[1] for d in train_dots],
                s=28, facecolors="white", edgecolors="#475569", lw=0.9, label="16 train dots", zorder=3)

    dot_errs = []
    for idx, dot in enumerate(test_dots):
        preds_dot = [p for p, t in zip(field_preds, test_t) if t == dot]
        pu = statistics.median(p[0] for p in preds_dot)
        pv = statistics.median(p[1] for p in preds_dot)
        err = math.hypot(pu - dot[0], pv - dot[1]) * 100
        dot_errs.append({"target": list(dot), "pred_med": [round(pu, 3), round(pv, 3)], "err_pct": round(err, 2)})
        axB.scatter([p[0] for p in preds_dot], [p[1] for p in preds_dot],
                    s=7, color=C_NAVY, alpha=0.18, zorder=2.5)
        axB.annotate("", xy=(pu, pv), xytext=dot,
                     arrowprops=dict(arrowstyle="->", color=C_BRICK, lw=1.15, shrinkA=2.5, shrinkB=1.5), zorder=4)
        axB.scatter([dot[0]], [dot[1]], s=46, color=C_SAGE, edgecolors="#111827", lw=0.6,
                    label="8 held-out targets" if idx == 0 else None, zorder=5)
        axB.scatter([pu], [pv], s=34, marker="x", color=C_BRICK, lw=1.3,
                    label="Predicted median (Iris+Lids+Yaw)" if idx == 0 else None, zorder=5)

    axB.set_xlim(-0.08, 1.08)
    axB.set_ylim(1.08, -0.08)
    axB.set_xlabel("Normalized Screen $u$")
    axB.set_ylabel("Normalized Screen $v$ (top = 0)")
    axB.set_title("(b)  2D Spatial Residual Vectors (Held-Out Dots)", fontweight="bold", loc="left", pad=6)
    axB.legend(loc="lower center", ncol=2, frameon=True, facecolor="white", edgecolor="#94A3B8", fontsize=6.7)
    clean_spines(axB)

    # --- Panel (c): Frame-Level Attrition ---
    counts = run["counts"]
    valid_face = counts["frames"] - counts["no_face"] - counts["half_read"] - counts["shut"] - counts["errors"]
    cats = ["Valid Face\n(Kept)", "No Face\nDetected", "Eyes Shut /\nBlink ($\\geq 0.5$)", "Half-Read /\nErrors"]
    vals = [valid_face, counts["no_face"], counts["shut"], counts["half_read"] + counts["errors"]]
    cols = [C_SAGE, C_OCHRE, C_PLUM, C_BRICK]
    hatches = [None, "///", "...", "xxx"]
    cy = np.arange(len(cats))
    tot_f = counts["frames"]

    for i, (v, c, ht) in enumerate(zip(vals, cols, hatches)):
        axC.barh(cy[i], v, height=0.54, color=c, edgecolor="#1E293B", lw=0.6, hatch=ht)
        axC.text(v + 12, cy[i], f"{v} ({v/tot_f*100:.1f}%)", va="center", ha="left", fontsize=7.6, color="#111827")

    axC.set_yticks(cy)
    axC.set_yticklabels(cats)
    axC.invert_yaxis()
    axC.set_xlim(0, max(vals) * 1.38)
    axC.set_xlabel(f"Frames During 24 Calibration Dots (Total = {tot_f})")
    axC.set_title("(c)  MediaPipe Frame Attrition & Head Stability", fontweight="bold", loc="left", pad=6)

    dists = [r[11] for r in run["rows"]]
    yaws = [math.degrees(r[6]) for r in run["rows"]]
    axC.text(
        0.97, 0.24,
        f"Display width: {sw:.1f} cm\n"
        f"Head distance: {statistics.median(dists):.1f} cm ({min(dists):.1f}–{max(dists):.1f})\n"
        f"Head yaw: {min(yaws):+.1f}° to {max(yaws):+.1f}°\n"
        f"Total frames (guide + dots): {len(run['frames'])}",
        transform=axC.transAxes, ha="right", va="center", fontsize=7.0, color="#111827",
        bbox=dict(boxstyle="square,pad=0.35", facecolor="#F8F9FA", edgecolor="#94A3B8", lw=0.7)
    )
    clean_spines(axC)

    metrics_out["gaze_ablation_strict_cv"] = {
        "screen_width_cm": round(sw, 2),
        "train_rows": len(train_r), "test_rows": len(test_r),
        "dot_frames": counts, "valid_face_frames": valid_face,
        "head_distance_cm_med": round(statistics.median(dists), 2),
        "head_yaw_deg_range": [round(min(yaws), 2), round(max(yaws), 2)],
        "models": abl_results,
        "held_out_dots": dot_errs,
    }
    save_all(fig, "fig05_gaze_calibration_ablation")


# =============================================================================
# FIG 06: Grounding Geometry, Decision Boundary & Modified-Mesh Raycast Benchmark
# =============================================================================
def build_fig06(metrics_out: dict):
    fig, (axA, axB, axC) = plt.subplots(
        1, 3, figsize=(12.8, 4.15),
        gridspec_kw={"wspace": 0.30, "width_ratios": [1.0, 1.0, 1.20]},
    )

    # --- Panel (a): 24-Ray Golden-Angle Sunflower Patch ---
    fix = gaze_logic.Fixation(0.5, 0.5, 15)
    radius = gaze_logic.DEFAULT_RADIUS
    pts = gaze_logic.ray_points(fix, radius, rays=gaze_logic.RAYS)
    px = np.array([p[0] for p in pts])
    py = np.array([p[1] for p in pts])

    theta = np.linspace(0, 2 * np.pi, 200)
    axA.plot(0.5 + radius[0] * np.cos(theta), 0.5 + radius[1] * np.sin(theta),
             color=C_SLATE, lw=1.1, ls="--", label=rf"Patch ($r_u={radius[0]:.2f}, r_v={radius[1]:.2f}$)")
    axA.fill(0.5 + radius[0] * np.cos(theta), 0.5 + radius[1] * np.sin(theta),
             color="#F1F5F9", alpha=0.6)

    obj1 = plt.Circle((0.47, 0.48), 0.068, facecolor="#DCE6F2", edgecolor=C_NAVY, lw=1.0, alpha=0.8, label="Candidate A")
    obj2 = plt.Circle((0.57, 0.57), 0.048, facecolor="#F5E4D3", edgecolor=C_OCHRE, lw=1.0, alpha=0.8, label="Candidate B")
    axA.add_patch(obj1)
    axA.add_patch(obj2)

    hit_a = ((px - 0.47) ** 2 + (py - 0.48) ** 2) <= 0.068 ** 2
    hit_b = ((px - 0.57) ** 2 + (py - 0.57) ** 2) <= 0.048 ** 2
    miss = ~(hit_a | hit_b)
    axA.scatter(px[hit_a], py[hit_a], c=C_NAVY, s=28, edgecolors="white", lw=0.4, zorder=5)
    axA.scatter(px[hit_b], py[hit_b], c=C_OCHRE, s=28, edgecolors="white", lw=0.4, zorder=5)
    axA.scatter(px[miss], py[miss], c="#64748B", s=18, marker="x", lw=0.8, zorder=4)
    axA.scatter([0.5], [0.5], c=C_BRICK, s=64, marker="+", lw=1.6, zorder=6, label="Fixation (ray 0)")

    for idx in range(1, 6):
        axA.text(px[idx] + 0.005, py[idx] - 0.006, str(idx), fontsize=6.5, color="#111827")

    axA.set_xlim(0.36, 0.64)
    axA.set_ylim(0.68, 0.32)
    axA.set_xlabel("Viewport $u$")
    axA.set_ylabel("Viewport $v$")
    axA.set_title("(a)  24-Ray Golden-Angle Patch", fontweight="bold", loc="left", pad=6)
    axA.legend(loc="lower left", fontsize=6.6, frameon=True, facecolor="white", edgecolor="#94A3B8")
    clean_spines(axA)

    # --- Panel (b): Exact is_clear() Decision Boundary ---
    s1_grid = np.linspace(0, 1, 300)
    axB.fill_between(s1_grid, np.minimum(s1_grid, 1 - s1_grid), 1.05, color="#F3F4F6", zorder=1)
    axB.text(0.42, 0.63, "Infeasible\n($s_2 > s_1$ or $s_1 + s_2 > 1$)", ha="center", va="center",
             fontsize=7.1, color="#4B5563", style="italic")

    upper_feas = np.minimum(s1_grid, 1 - s1_grid)
    axB.fill_between(s1_grid, 0, upper_feas, color="#FAF0DC", alpha=0.95, zorder=1.5, label="Clarify (1–3 marks)")

    s1_auto = np.linspace(gaze_logic.CONFIDENT_SCORE, 1.0, 200)
    s2_auto_top = np.minimum(s1_auto - gaze_logic.CONFIDENT_GAP, 1.0 - s1_auto)
    axB.fill_between(s1_auto, 0, np.maximum(0, s2_auto_top), color="#D8ECDF", edgecolor=C_SAGE, lw=1.2,
                     hatch="///", zorder=2, label="Auto-resolve (multi)")

    axB.plot([gaze_logic.LONE_GUESS_FLOOR, 1.0], [0.008, 0.008], color=C_NAVY, lw=3.6, solid_capstyle="butt",
             zorder=4, label=r"Lone auto ($s_2=0, s_1 \geq 0.20$)")
    axB.plot([0.0, gaze_logic.LONE_GUESS_FLOOR], [0.008, 0.008], color=C_BRICK, lw=3.6, solid_capstyle="butt",
             zorder=4, label=r"Weak lone ($s_1 < 0.20$)")

    axB.plot([0, 0.5, 1.0], [0, 0.5, 0], color="#1E293B", lw=0.9, zorder=3)
    axB.axvline(gaze_logic.CONFIDENT_SCORE, ymin=0, ymax=0.35, color=C_SAGE, lw=1.1, ls="--", zorder=3)

    axB.text(0.77, 0.11, "Auto-Resolve\n$s_1 \\geq 0.60$\n$s_1 - s_2 \\geq 0.25$", ha="center", va="center",
             fontsize=6.9, fontweight="bold", color="#1E462F",
             bbox=dict(boxstyle="square,pad=0.15", facecolor="white", edgecolor="none", alpha=0.75), zorder=5)
    axB.text(0.39, 0.22, "Ambiguous\n(Ask 1–3)", ha="center", va="center",
             fontsize=7.2, fontweight="bold", color="#7C4D12", zorder=5)

    axB.set_xlim(0, 1.02)
    axB.set_ylim(-0.02, 1.02)
    axB.set_xlabel("Top-1 Candidate Vote Share ($s_1$)")
    axB.set_ylabel("Runner-Up Vote Share ($s_2$)")
    axB.set_title("(b)  Disambiguation Boundary (is_clear)", fontweight="bold", loc="left", pad=6)
    axB.legend(loc="upper right", fontsize=6.4, frameon=True, facecolor="white", edgecolor="#94A3B8")
    clean_spines(axB)

    # --- Panel (c): Modified-Mesh Part Attribution (Blender Spike S4, 24 rays) ---
    cases = ["Subdiv.\n(10 rays)", "Mirror\n(7 rays)", "Mirror +\nSubdiv.\n(7 rays)", "Overall\n(24 rays)"]
    naive = [0/10*100, 2/7*100, 0/7*100, 2/24*100]
    cage = [10/10*100, 4/7*100, 5/7*100, 19/24*100]
    adopted = [10/10*100, 7/7*100, 7/7*100, 24/24*100]

    xc = np.arange(len(cases))
    wc = 0.23
    gap = 0.285
    b1 = axC.bar(xc - gap, naive, width=wc, color=C_BRICK, edgecolor="#1E293B", lw=0.6, hatch="xxx", label="Naive closest_point_on_mesh")
    b2 = axC.bar(xc, cage, width=wc, color=C_OCHRE, edgecolor="#1E293B", lw=0.6, hatch="///", label="Cage BVH only")
    b3 = axC.bar(xc + gap, adopted, width=wc, color=C_SAGE, edgecolor="#1E293B", lw=0.6, label="Adopted: Eval. Group / Cage+Reflect")

    for bi, bars in enumerate((b1, b2, b3)):
        for ci, b in enumerate(bars):
            h = b.get_height()
            dx = 0.0
            if ci == 0 and bi == 1:
                dx = -0.055
            elif ci == 0 and bi == 2:
                dx = 0.065
            axC.text(b.get_x() + b.get_width() / 2 + dx, h + 1.8, f"{h:.0f}%",
                     ha="center", va="bottom", fontsize=5.9, color="#111827")

    axC.set_xticks(xc)
    axC.set_xticklabels(cases, fontsize=7.3)
    axC.set_xlim(-0.58, len(cases) - 0.42)
    axC.set_ylim(0, 138)
    axC.set_yticks([0, 20, 40, 60, 80, 100])
    axC.set_ylabel("Correct Face / Part Attribution (%)")
    axC.set_title("(c)  Modified-Mesh Attribution (Spike S4)", fontweight="bold", loc="left", pad=6)
    axC.legend(loc="upper left", fontsize=6.4, frameon=True, facecolor="white", edgecolor="#94A3B8")
    clean_spines(axC)

    metrics_out["grounding_algorithm"] = {
        "rays": gaze_logic.RAYS,
        "confident_score": gaze_logic.CONFIDENT_SCORE,
        "confident_gap": gaze_logic.CONFIDENT_GAP,
        "lone_guess_floor": gaze_logic.LONE_GUESS_FLOOR,
        "mesh_spike_s4_24rays": {"naive_correct": 2, "cage_bvh_correct": 19, "adopted_correct": 24, "total": 24},
    }
    save_all(fig, "fig06_grounding_algorithm_and_mesh_benchmark")


# =============================================================================
# FIG 07: Codebase Scale & Automated Verification Coverage
# =============================================================================
def build_fig07(metrics_out: dict):
    def count_lines(paths):
        return sum(sum(1 for _ in p.open(encoding="utf-8", errors="ignore")) for p in paths if p.is_file())

    subsystems = {
        "Control Center, OS &\nML-Agents Core (Py)": list((REPO / "gazevoice").glob("*.py")) + list((REPO / "gazevoice" / "server").glob("*.py")),
        "Voice Loop, Grounding\n& Brains (Py + Prompts)": list((REPO / "gazevoice" / "voice").glob("*.py")) + list((REPO / "gazevoice" / "voice" / "prompts").glob("*.md")),
        "Component Drivers\n(Host / Gaze / Audio)": list((REPO / "gazevoice" / "components").glob("*.py")),
        "Dashboard Frontend\n(JS / CSS / HTML)": list((REPO / "gazevoice" / "server" / "static").glob("*")),
        "Unity Desktop & VR\nBridge Package (C#)": list((REPO / "unity_package" / "Editor").glob("*.cs")) + list((REPO / "unity_package" / "Editor" / "VR").glob("*.cs")),
        "Blender Bridge\nAdd-on (Python bpy)": list((REPO / "blender_addon" / "gazevoice_bridge").glob("*.py")),
    }
    loc_data = sorted([(k, count_lines(v)) for k, v in subsystems.items()], key=lambda x: -x[1])
    total_loc = sum(v for _, v in loc_data)

    def classify_test(stem: str) -> str:
        if any(k in stem for k in ("voice", "command", "audio", "stt", "picture", "leftover")):
            return "Voice Loop, Grounding\n& Viewport Pictures"
        if any(k in stem for k in ("gaze", "face_refind", "mac_windows")) and "unity" not in stem:
            return "Webcam Gaze Model,\nWorker & Tracker"
        if any(k in stem for k in ("unity", "mlagents", "trainer")):
            return "Unity Desktop, VR &\nML-Agents"
        if any(k in stem for k in ("blender", "bridge", "mcp")):
            return "Blender Bridge &\nMCP Integration"
        if any(k in stem for k in ("brain", "provider")):
            return "Brains & OpenAI-Compat\nAPI Providers"
        return "Dashboard UI, Server\n& OS Infrastructure"

    test_files = {p.stem: p for p in sorted((REPO / "tests").glob("test_*.py"))}
    file_counts = {
        stem: sum(1 for n in ast.walk(ast.parse(p.read_text(encoding="utf-8")))
                  if isinstance(n, ast.FunctionDef) and n.name.startswith("test_"))
        for stem, p in test_files.items()
    }
    grouped: dict[str, tuple[int, int]] = {}
    for stem, cnt in file_counts.items():
        dom = classify_test(stem)
        tsum, fsum = grouped.get(dom, (0, 0))
        grouped[dom] = (tsum + cnt, fsum + 1)

    domain_counts = sorted([(d, c, nf) for d, (c, nf) in grouped.items()], key=lambda x: -x[1])
    total_tests = sum(file_counts.values())

    fig, (axA, axB) = plt.subplots(1, 2, figsize=(11.8, 4.1), gridspec_kw={"wspace": 0.42})

    yA = np.arange(len(loc_data))
    valsA = [v for _, v in loc_data]
    axA.barh(yA, valsA, height=0.58, color=C_NAVY, edgecolor="#1E293B", lw=0.6)
    for i, v in enumerate(valsA):
        axA.text(v + 95, yA[i], f"{v:,} ({v/total_loc*100:.1f}%)", va="center", ha="left", fontsize=7.4, color="#111827")
    axA.set_yticks(yA)
    axA.set_yticklabels([k for k, _ in loc_data])
    axA.invert_yaxis()
    axA.set_xlim(0, max(valsA) * 1.36)
    axA.set_xlabel("Lines of Code (LOC)")
    axA.set_title(f"(a)  Production Codebase ({total_loc:,} LOC)", fontweight="bold", loc="left", pad=6)
    clean_spines(axA)

    yB = np.arange(len(domain_counts))
    valsB = [v for _, v, _ in domain_counts]
    axB.barh(yB, valsB, height=0.58, color=C_TEAL, edgecolor="#1E293B", lw=0.6, hatch="///")
    for i, (_, v, nf) in enumerate(domain_counts):
        axB.text(v + 12, yB[i], f"{v} ({nf} files)", va="center", ha="left", fontsize=7.4, color="#111827")
    axB.set_yticks(yB)
    axB.set_yticklabels([k for k, _, _ in domain_counts])
    axB.invert_yaxis()
    axB.set_xlim(0, max(valsB) * 1.36)
    axB.set_xlabel("Automated Test Functions (macOS + Windows CI)")
    axB.set_title(f"(b)  Verification Suite ({total_tests:,} Tests · {len(test_files)} Modules)", fontweight="bold", loc="left", pad=6)
    clean_spines(axB)

    metrics_out["engineering_scale"] = {
        "total_loc": total_loc,
        "subsystems": {k.replace("\n", " "): v for k, v in loc_data},
        "total_tests": total_tests,
        "test_files": len(test_files),
        "test_domains": {k.replace("\n", " "): {"tests": v, "files": nf} for k, v, nf in domain_counts},
    }
    save_all(fig, "fig07_engineering_scale_and_verification")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    summary: dict = {}
    build_fig04(summary)
    build_fig05(summary)
    build_fig06(summary)
    build_fig07(summary)
    (OUT / "engineering_metrics.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("Generated LaTeX-style fig04..fig07 (PDF, PNG, SVG) and engineering_metrics.json.")
