#!/usr/bin/env python3
"""Generate publication- and slide-ready charts from the GazeVoice N=12 user feedback survey.

Reads directly from:
  docs/evaluation/final_product_user_feedback/400989281_按文本_GAZEVOICE-用户使用反馈问卷_12_12.xlsx

Outputs (300 DPI PNG + vector PDF):
  docs/report_figures/fig12_user_survey_ratings.{png,pdf}
  docs/report_figures/fig13_user_qualitative_themes.{png,pdf}
"""
from __future__ import annotations

import json
from pathlib import Path
import numpy as np
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parents[3]
XLSX_PATH = (
    ROOT
    / "docs/evaluation/final_product_user_feedback"
    / "400989281_按文本_GAZEVOICE-用户使用反馈问卷_12_12.xlsx"
)
OUT_DIR = ROOT / "docs/report_figures"

# HKUST-aligned clean academic palette matching the presentation template
NAVY = "#114CB7"
GOLD = "#B07D2B"
TEAL = "#1B7A78"
GREEN = "#2E7D52"
CRIMSON = "#B23A3A"
SLATE = "#374151"
MUTED = "#6B7280"
LIGHT_BG = "#F8FAFC"
GRID = "#E5E7EB"


def load_survey_rows() -> list[dict]:
    """Read raw N=12 survey rows using zipfile+xml (no external openpyxl needed)."""
    import zipfile
    import xml.etree.ElementTree as ET

    ns = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(XLSX_PATH, "r") as zf:
        shared = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall("main:si", ns):
                texts = [t.text or "" for t in si.findall(".//main:t", ns)]
                shared.append("".join(texts))
        sheet = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
        rows_raw = []
        for row in sheet.findall(".//main:sheetData/main:row", ns):
            vals = {}
            for c in row.findall("main:c", ns):
                ref = c.attrib.get("r", "")
                col_letters = "".join(ch for ch in ref if ch.isalpha())
                col_idx = 0
                for ch in col_letters:
                    col_idx = col_idx * 26 + (ord(ch.upper()) - ord("A") + 1)
                col_idx -= 1
                t = c.attrib.get("t", "")
                v_el = c.find("main:v", ns)
                is_el = c.find("main:is", ns)
                if t == "s" and v_el is not None:
                    val = shared[int(v_el.text)]
                elif t == "inlineStr" and is_el is not None:
                    val = "".join(el.text or "" for el in is_el.findall(".//main:t", ns))
                elif v_el is not None:
                    val = v_el.text
                else:
                    val = ""
                vals[col_idx] = val
            max_col = max(vals.keys(), default=-1)
            rows_raw.append([vals.get(i, "") for i in range(max_col + 1)])

    parsed = []
    for idx, r in enumerate(rows_raw[1:], 1):
        parsed.append(
            {
                "id": f"P{idx}",
                "unity_exp": str(r[7]).startswith("是"),
                "vr_uses": str(r[8]),
                "past_vr_discomf": float(r[9]),
                "overall_burden": float(r[10]),
                "curr_discomf": float(r[11]),
                "use_freq": float(r[12]),
                "easy_to_use": float(r[13]),
                "need_tech": float(r[14]),
                "well_integ": float(r[15]),
                "learn_lot": float(r[16]),
                "q6": str(r[17]),
                "q7": str(r[18]),
                "q8": str(r[19]),
                "q9": str(r[20]) if len(r) > 20 else "",
            }
        )
    assert len(parsed) == 12, f"Expected 12 responses, got {len(parsed)}"
    return parsed


def setup_style() -> None:
    plt.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
            "axes.edgecolor": "#CBD5E1",
            "axes.linewidth": 0.9,
            "axes.labelcolor": SLATE,
            "xtick.color": SLATE,
            "ytick.color": SLATE,
            "text.color": "#111827",
            "figure.facecolor": "white",
            "axes.facecolor": "white",
            "savefig.facecolor": "white",
        }
    )


def plot_fig12_ratings(rows: list[dict]) -> dict:
    setup_style()
    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(11.2, 4.4), gridspec_kw={"width_ratios": [1.38, 1.0]}
    )
    rng = np.random.default_rng(42)

    # --- Panel (a): Usability & Acceptance (0-5 slider) ---
    items = [
        ("Easy to Use (↑)", "easy_to_use", True),
        ("Well Integrated (↑)", "well_integ", True),
        ("Would Use Frequently (↑)", "use_freq", True),
        ("Need Tech Support (↓)", "need_tech", False),
        ("High Learning Curve (↓)", "learn_lot", False),
    ]
    y_pos = np.arange(len(items))[::-1]

    for y, (label, key, higher_better) in zip(y_pos, items):
        vals = np.array([r[key] for r in rows])
        exp_vals = np.array([r[key] for r in rows if r["unity_exp"]])
        nov_vals = np.array([r[key] for r in rows if not r["unity_exp"]])
        mean_v = float(np.mean(vals))
        bar_col = "#DCE8FA" if higher_better else "#FBE9E7"
        edge_col = NAVY if higher_better else CRIMSON
        ax1.barh(
            y,
            mean_v,
            height=0.56,
            color=bar_col,
            edgecolor=edge_col,
            linewidth=1.3,
            zorder=2,
        )
        # Jittered participant dots split by Unity experience
        j_exp = rng.uniform(-0.15, 0.15, size=len(exp_vals))
        j_nov = rng.uniform(-0.15, 0.15, size=len(nov_vals))
        ax1.scatter(
            exp_vals,
            y + j_exp,
            color=NAVY,
            edgecolors="white",
            linewidths=0.6,
            s=42,
            zorder=4,
        )
        ax1.scatter(
            nov_vals,
            y + j_nov,
            color=GOLD,
            marker="D",
            edgecolors="white",
            linewidths=0.6,
            s=38,
            zorder=4,
        )
        # Mean annotation
        txt_x = min(mean_v + 0.16, 4.65) if mean_v < 4.2 else mean_v - 0.15
        ha = "left" if mean_v < 4.2 else "right"
        if key == "easy_to_use":
            ax1.text(
                5.12,
                y,
                f"{mean_v:.2f}",
                va="center",
                ha="left",
                fontsize=10.5,
                fontweight="bold",
                color=edge_col,
            )
        else:
            ax1.text(
                5.12,
                y,
                f"{mean_v:.2f}",
                va="center",
                ha="left",
                fontsize=10.5,
                fontweight="bold",
                color=edge_col,
            )

    ax1.axhline(1.5, color="#CBD5E1", linestyle="--", linewidth=0.9, zorder=1)
    ax1.set_yticks(y_pos)
    ax1.set_yticklabels([it[0] for it in items], fontsize=10.5)
    ax1.set_xlim(-0.2, 5.85)
    ax1.set_xticks([0, 1, 2, 3, 4, 5])
    ax1.set_xlabel("Rating (0–5 Slider Scale; Mean Shown at Right)", fontsize=10)
    ax1.set_title("(a) Usability & Acceptance (N = 12)", fontsize=11.5, fontweight="bold", pad=24)
    ax1.grid(axis="x", color=GRID, linestyle=":", linewidth=0.8, zorder=0)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    # Legend cleanly above Panel (a) so it never touches any data or labels
    legend_handles = [
        Line2D([0], [0], marker="o", color="w", markerfacecolor=NAVY, markersize=7, label="Unity Experienced (n=7)"),
        Line2D([0], [0], marker="D", color="w", markerfacecolor=GOLD, markersize=6.5, label="Unity Novice (n=5)"),
    ]
    ax1.legend(
        handles=legend_handles,
        loc="upper center",
        bbox_to_anchor=(0.48, 1.09),
        ncol=2,
        frameon=False,
        fontsize=9.0,
    )

    # --- Panel (b): Workload & VR Comfort (0=None, 5=Extreme) ---
    c_items = [
        ("Past VR\nDiscomfort", "past_vr_discomf", "#E2E8F0", "#475569"),
        ("GazeVoice\nDiscomfort", "curr_discomf", "#D1FAE5", GREEN),
        ("Overall\nUsage Burden", "overall_burden", "#DCE8FA", NAVY),
    ]
    x_pos = np.arange(len(c_items))
    for x, (label, key, fill_col, edge_col) in zip(x_pos, c_items):
        vals = np.array([r[key] for r in rows])
        exp_vals = np.array([r[key] for r in rows if r["unity_exp"]])
        nov_vals = np.array([r[key] for r in rows if not r["unity_exp"]])
        mean_v = float(np.mean(vals))
        med_v = float(np.median(vals))
        ax2.bar(
            x,
            mean_v,
            width=0.52,
            color=fill_col,
            edgecolor=edge_col,
            linewidth=1.4,
            zorder=2,
        )
        ax2.scatter(
            x + rng.uniform(-0.14, 0.14, size=len(exp_vals)),
            exp_vals,
            color=NAVY,
            edgecolors="white",
            linewidths=0.6,
            s=40,
            zorder=4,
        )
        ax2.scatter(
            x + rng.uniform(-0.14, 0.14, size=len(nov_vals)),
            nov_vals,
            color=GOLD,
            marker="D",
            edgecolors="white",
            linewidths=0.6,
            s=36,
            zorder=4,
        )
        # Put summary pill cleanly at the top of each column so scatter points stay 100% visible
        ax2.text(
            x,
            5.05,
            f"Mean {mean_v:.2f}\nMed {med_v:.2f}",
            ha="center",
            va="top",
            fontsize=8.6,
            fontweight="bold",
            color=edge_col,
            bbox=dict(boxstyle="round,pad=0.28", fc=fill_col, ec=edge_col, lw=0.9, alpha=0.92),
            zorder=5,
        )

    # Annotate P4 motion-sensitive outlier cleanly in open middle space
    ax2.annotate(
        "P4 (baseline VR\nmotion sensitivity)",
        xy=(1.04, 4.1),
        xytext=(1.55, 3.55),
        fontsize=8.0,
        color=MUTED,
        ha="center",
        arrowprops=dict(arrowstyle="->", color=MUTED, lw=0.9, connectionstyle="arc3,rad=0.15"),
    )

    ax2.set_xticks(x_pos)
    ax2.set_xticklabels([it[0] for it in c_items], fontsize=10)
    ax2.set_ylim(-0.2, 5.45)
    ax2.set_yticks([0, 1, 2, 3, 4, 5])
    ax2.set_ylabel("Score (0 = None, 5 = Extremely High)", fontsize=10)
    ax2.set_title("(b) Comfort & Workload (↓ Lower Better)", fontsize=11.5, fontweight="bold", pad=24)
    ax2.grid(axis="y", color=GRID, linestyle=":", linewidth=0.8, zorder=0)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    plt.tight_layout(w_pad=2.4)
    fig.savefig(OUT_DIR / "fig12_user_survey_ratings.png", dpi=300, bbox_inches="tight")
    fig.savefig(OUT_DIR / "fig12_user_survey_ratings.pdf", bbox_inches="tight")
    plt.close(fig)

    summary = {}
    for _, key, _ in items:
        vals = [r[key] for r in rows]
        summary[key] = {"mean": round(float(np.mean(vals)), 2), "median": round(float(np.median(vals)), 2)}
    for _, key, _, _ in c_items:
        vals = [r[key] for r in rows]
        summary[key] = {"mean": round(float(np.mean(vals)), 2), "median": round(float(np.median(vals)), 2)}
    return summary


def plot_fig13_qualitative() -> None:
    setup_style()
    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(11.2, 3.85), gridspec_kw={"width_ratios": [0.95, 1.35]}
    )

    # Panel (a): Positive UX Validation
    pos_labels = [
        "Clear System Status\nin HUD (Q7, N=12)",
        "Easier / Faster than\nManual Unity (Q9, n=7*)",
        "Rated Easy to Use\n≥ 4.0 / 5 (Q5, N=12)",
    ]
    pos_pcts = [100.0, 100.0, 100.0]
    pos_counts = ["12 / 12 (100%)", "7 / 7 (100%)", "12 / 12 (100%)"]
    y1 = np.arange(len(pos_labels))[::-1]
    ax1.barh(y1, pos_pcts, height=0.52, color="#D1FAE5", edgecolor=GREEN, linewidth=1.4, zorder=2)
    for y, txt in zip(y1, pos_counts):
        ax1.text(50, y, txt, ha="center", va="center", fontsize=10, fontweight="bold", color="#14532D")
    ax1.set_yticks(y1)
    ax1.set_yticklabels(pos_labels, fontsize=9.8, fontweight="medium")
    ax1.set_xlim(0, 112)
    ax1.set_xticks([0, 25, 50, 75, 100])
    ax1.set_xticklabels(["0%", "25%", "50%", "75%", "100%"])
    ax1.set_title("(a) Core User Validation", fontsize=11.5, fontweight="bold", pad=10)
    ax1.text(
        0,
        -0.82,
        "*Q9 answered by the 7 Unity-experienced participants; 5 novices skipped.",
        fontsize=8.2,
        color=MUTED,
        style="italic",
    )
    ax1.grid(axis="x", color=GRID, linestyle=":", linewidth=0.8, zorder=0)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    # Panel (b): Top Pain Points & Improvement Requests (Q6 & Q8, N=12)
    pain_labels = [
        "LLM Wait Time &\nProgress Indicator",
        "Prompt Specificity &\nAsset Detail",
        "Speech Recognition\nSlips (e.g. green/grey)",
        "VR Sensitivity /\nEye–Head Mismatch",
    ]
    pain_counts = [6, 6, 2, 2]
    pain_pcts = [c / 12 * 100 for c in pain_counts]
    colors = [CRIMSON, GOLD, NAVY, TEAL]
    fills = ["#FBE9E7", "#FEF3C7", "#DCE8FA", "#CCFBF1"]
    y2 = np.arange(len(pain_labels))[::-1]
    ax2.barh(y2, pain_pcts, height=0.55, color=fills, edgecolor=colors, linewidth=1.4, zorder=2)
    for y, cnt, pct, col in zip(y2, pain_counts, pain_pcts, colors):
        ax2.text(
            pct + 1.8,
            y,
            f"{cnt}/12 ({pct:.0f}%)",
            va="center",
            ha="left",
            fontsize=10,
            fontweight="bold",
            color=col,
        )
    ax2.set_yticks(y2)
    ax2.set_yticklabels(pain_labels, fontsize=9.8, fontweight="medium")
    ax2.set_xlim(0, 68)
    ax2.set_xticks([0, 20, 40, 60])
    ax2.set_xticklabels(["0%", "20%", "40%", "60%"])
    ax2.set_xlabel("Share of Participants Mentioning Theme (N = 12)", fontsize=9.8)
    ax2.set_title("(b) User-Reported Challenges & Requests (Q6–Q8)", fontsize=11.5, fontweight="bold", pad=10)
    ax2.grid(axis="x", color=GRID, linestyle=":", linewidth=0.8, zorder=0)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    plt.tight_layout(w_pad=2.4)
    fig.savefig(OUT_DIR / "fig13_user_qualitative_themes.png", dpi=300, bbox_inches="tight")
    fig.savefig(OUT_DIR / "fig13_user_qualitative_themes.pdf", bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    rows = load_survey_rows()
    summary = plot_fig12_ratings(rows)
    plot_fig13_qualitative()
    print("Generated fig12_user_survey_ratings and fig13_user_qualitative_themes.")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
