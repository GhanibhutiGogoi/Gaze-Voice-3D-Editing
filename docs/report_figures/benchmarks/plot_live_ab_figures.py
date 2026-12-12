"""Plot publication-ready LaTeX PDF, PNG, and SVG figures from live A/B benchmark results.

Matches the exact visual system of fig01..fig07 (ACM CHI / UIST / IEEE TVCG style):
  - Serif typography + Computer Modern math (mathtext.fontset = 'cm')
  - Muted print-safe colors + bar hatching for B&W legibility
  - No slide titles or baked captions (captions emitted into ab_summary.md)

Produces (depending on which experiments exist in ab_results.json):
  - fig08_ab_refiner.{pdf,png,svg}
  - fig09_ab_csharp_vs_reload.{pdf,png,svg}
  - fig10_ab_focus_grounding.{pdf,png,svg}
  - fig11_ab_backends.{pdf,png,svg}
  - ab_summary.md (exact summary tables + LaTeX \\begin{figure*} snippets)
"""

from __future__ import annotations

import argparse
from decimal import Decimal, ROUND_HALF_UP
import json
import statistics
from pathlib import Path


def _rhu(val: float, digits: int = 1) -> str:
    q = Decimal("1") if digits == 0 else Decimal("1." + "0" * digits)
    return str(Decimal(str(val)).quantize(q, rounding=ROUND_HALF_UP))


def _rhu_signed(val: float, digits: int = 2) -> str:
    q = Decimal("1." + "0" * digits)
    d = Decimal(str(val)).quantize(q, rounding=ROUND_HALF_UP)
    return f"+{d}" if d >= 0 else str(d)

import matplotlib
matplotlib.use("Agg")
import matplotlib.gridspec as gridspec
import matplotlib.image as mpimg
import matplotlib.pyplot as plt
import numpy as np

plt.rcParams.update({
    "font.family": "serif",
    "font.serif": ["DejaVu Serif", "Times New Roman", "Georgia"],
    "mathtext.fontset": "cm",
    "font.size": 8.5,
    "axes.titlesize": 9.1,
    "axes.labelsize": 8.5,
    "xtick.labelsize": 7.8,
    "ytick.labelsize": 7.8,
    "legend.fontsize": 7.3,
    "axes.edgecolor": "#334155",
    "axes.linewidth": 0.75,
    "axes.grid": True,
    "grid.color": "#CBD5E1",
    "grid.linewidth": 0.5,
    "grid.linestyle": ":",
    "grid.alpha": 0.85,
    "axes.axisbelow": True,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "svg.fonttype": "none",
    "figure.facecolor": "white",
    "savefig.facecolor": "white",
})

C_NAVY = "#2B4C7E"
C_TEAL = "#3B7A7A"
C_OCHRE = "#C4822B"
C_BRICK = "#A63A3A"
C_SAGE = "#3E7B52"
C_PLUM = "#6B4C7A"
C_SLATE = "#4A5568"


def clean_spines(ax):
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)


def save_all(fig, out_dir: Path, stem: str):
    fig.savefig(out_dir / f"{stem}.pdf", bbox_inches="tight", pad_inches=0.06)
    fig.savefig(out_dir / f"{stem}.png", dpi=300, bbox_inches="tight", pad_inches=0.06)
    fig.savefig(out_dir / f"{stem}.svg", bbox_inches="tight", pad_inches=0.06)
    plt.close(fig)


# =============================================================================
# FIG 08 & 08b: With Refiner vs. Without Refiner — 3D Asset Quality Assessment
# =============================================================================
_DIM_SPECS = [
    ("geometry", "Geometry &\nDetail"),
    ("materials", "Materials &\nPBR Craft"),
    ("hierarchy", "Hierarchy &\nNaming"),
    ("scale_grounding", "Scale &\nGrounding"),
    ("functional", "Functional\nSpec"),
]


def _pick_representative_trial(rows: list[dict], base_dir: Path) -> dict | None:
    """Choose the best-rendered trial (preferring rep=1 with an existing PNG, else highest quality)."""
    if not rows:
        return None
    with_img = [r for r in rows if r.get("render_path") and (base_dir / r["render_path"]).exists()]
    pool = with_img or rows
    pool_sorted = sorted(pool, key=lambda r: (r.get("rep", 99), -float(r.get("quality_score", 0.0))))
    return pool_sorted[0]


def _plot_refiner_visual_gallery(sub: list[dict], res_dir: Path, out_dir: Path, md_lines: list[str]) -> None:
    """Render side-by-side Unity studio screenshots (Without Refiner vs. With Refiner)."""
    task_ids = list(dict.fromkeys(t["task_id"] for t in sub))
    pairs = []
    for tid in task_ids:
        no_rows = [t for t in sub if t["task_id"] == tid and t["condition"] == "without_refiner"]
        yes_rows = [t for t in sub if t["task_id"] == tid and t["condition"] == "with_refiner"]
        t_no = _pick_representative_trial(no_rows, res_dir)
        t_yes = _pick_representative_trial(yes_rows, res_dir)
        p_no = (res_dir / t_no["render_path"]) if (t_no and t_no.get("render_path")) else None
        p_yes = (res_dir / t_yes["render_path"]) if (t_yes and t_yes.get("render_path")) else None
        if (p_no and p_no.exists()) or (p_yes and p_yes.exists()):
            label = (t_yes or t_no).get("asset_label") or tid
            heard = (t_yes or t_no).get("heard") or ""
            pairs.append((tid, label, heard, t_no, p_no, t_yes, p_yes))

    if not pairs:
        return

    pair_cols = 2 if len(pairs) >= 4 else 1
    n_rows = int(np.ceil(len(pairs) / pair_cols))
    fig_w = 13.4 if pair_cols == 2 else 7.2
    fig_h = max(3.4, n_rows * 2.95)
    fig = plt.figure(figsize=(fig_w, fig_h))

    outer = gridspec.GridSpec(n_rows, pair_cols, figure=fig, wspace=0.14, hspace=0.34)

    md_lines.append("#### Live Unity Studio Renders (`fig08b_refiner_visual_gallery.pdf`)\n")
    md_lines.append("| Asset | Spoken Prompt | Without Refiner | With Refiner |")
    md_lines.append("|---|---|---|---|")

    for idx, (tid, label, heard, t_no, p_no, t_yes, p_yes) in enumerate(pairs):
        r_idx, c_idx = divmod(idx, pair_cols)
        inner = gridspec.GridSpecFromSubplotSpec(1, 2, subplot_spec=outer[r_idx, c_idx], wspace=0.06)

        # Shared pair header positioned cleanly above the two side-by-side renders
        ax_left = fig.add_subplot(inner[0, 0])
        ax_right = fig.add_subplot(inner[0, 1])

        for ax, trial, img_path, cond_lbl, border_col in [
            (ax_left, t_no, p_no, "Without Refiner", C_BRICK),
            (ax_right, t_yes, p_yes, "With Refiner", C_NAVY),
        ]:
            if img_path and img_path.exists():
                img = mpimg.imread(str(img_path))
                ax.imshow(img)
            else:
                ax.set_facecolor("#F1F5F9")
                ax.text(0.5, 0.5, "No asset rendered", ha="center", va="center",
                        transform=ax.transAxes, fontsize=8.0, color="#64748B")
            ax.set_xticks([])
            ax.set_yticks([])
            for sp in ax.spines.values():
                sp.set_visible(True)
                sp.set_edgecolor(border_col)
                sp.set_linewidth(1.3)

            if trial:
                q = float(trial.get("quality_score", 0.0))
                det = trial.get("details") or {}
                parts = det.get("parts", 0)
                tris = det.get("triangles", 0)
                mats = det.get("distinct_materials", 0)
                cap = f"{cond_lbl}  |  Q = {q:.1f}/100\n{parts} parts · {tris:,} tris · {mats} mats"
            else:
                cap = f"{cond_lbl}  |  N/A"
            ax.set_xlabel(cap, fontsize=6.9, labelpad=4, color="#1E293B")

        # Pair title centered above both left and right tiles
        pos_l = ax_left.get_position()
        pos_r = ax_right.get_position()
        mid_x = 0.5 * (pos_l.x0 + pos_r.x1)
        top_y = max(pos_l.y1, pos_r.y1) + 0.012
        title_str = f"{label}" + (f'  ("{heard}")' if heard else "")
        fig.text(mid_x, top_y, title_str, ha="center", va="bottom",
                 fontsize=8.2, fontweight="bold", color="#0F172A")

        no_md = f"`Q={t_no['quality_score']:.1f}` ([PNG]({t_no['render_path']}))" if (t_no and t_no.get("render_path")) else "—"
        yes_md = f"`Q={t_yes['quality_score']:.1f}` ([PNG]({t_yes['render_path']}))" if (t_yes and t_yes.get("render_path")) else "—"
        md_lines.append(f"| {label} | `{heard}` | {no_md} | {yes_md} |")

    md_lines.append("")
    save_all(fig, out_dir, "fig08b_refiner_visual_gallery")


_SHORT_LABELS = {
    "Q1_desk_lamp": "Desk\nLamp",
    "Q2_wooden_table": "Wooden\nTable",
    "Q3_armchair": "Cozy\nArmchair",
    "Q4_street_lamp": "Vintage\nStreet\nLamp",
    "Q5_bookshelf": "Bookshelf",
    "Q6_workstation": "Computer\nDesk",
}


def _plot_refiner_quality(sub: list[dict], res_dir: Path, out_dir: Path, md_lines: list[str]) -> None:
    """Publication-grade 3-panel quantitative Quality Assessment figure + visual gallery."""
    task_ids = list(dict.fromkeys(t["task_id"] for t in sub))
    task_labels = {}
    for t in sub:
        task_labels.setdefault(t["task_id"], t.get("asset_label") or t["task_id"])

    fig, (axA, axB, axC) = plt.subplots(
        1, 3, figsize=(14.2, 4.3),
        gridspec_kw={"wspace": 0.34, "width_ratios": [1.68, 1.18, 1.02]},
    )

    # Panel (a): Composite Quality Score (0–100) per Asset + Overall Mean
    md_lines.append("### Experiment 1: 3D Asset Quality Assessment — Without vs. With Refiner (`fig08_ab_refiner.pdf`)\n")
    md_lines.append("| Asset | Without Refiner Q (0–100) | With Refiner Q (0–100) | Delta | Parts (No -> With) | Triangles (No -> With) | Materials (No -> With) |")
    md_lines.append("|---|---:|---:|---:|---:|---:|---:|")

    x_labels, q_no_vals, q_yes_vals = [], [], []
    for tid in task_ids:
        r_no = [t for t in sub if t["task_id"] == tid and t["condition"] == "without_refiner"]
        r_yes = [t for t in sub if t["task_id"] == tid and t["condition"] == "with_refiner"]
        q_no = statistics.mean([float(t["quality_score"]) for t in r_no]) if r_no else 0.0
        q_yes = statistics.mean([float(t["quality_score"]) for t in r_yes]) if r_yes else 0.0
        p_no = statistics.median([t.get("details", {}).get("parts", 0) for t in r_no]) if r_no else 0
        p_yes = statistics.median([t.get("details", {}).get("parts", 0) for t in r_yes]) if r_yes else 0
        tr_no = statistics.median([t.get("details", {}).get("triangles", 0) for t in r_no]) if r_no else 0
        tr_yes = statistics.median([t.get("details", {}).get("triangles", 0) for t in r_yes]) if r_yes else 0
        m_no = statistics.median([t.get("details", {}).get("distinct_materials", 0) for t in r_no]) if r_no else 0
        m_yes = statistics.median([t.get("details", {}).get("distinct_materials", 0) for t in r_yes]) if r_yes else 0

        short_lbl = _SHORT_LABELS.get(tid, task_labels[tid].replace(" ", "\n", 1))
        x_labels.append(short_lbl)
        q_no_vals.append(q_no)
        q_yes_vals.append(q_yes)
        md_lines.append(
            f"| {task_labels[tid]} | {q_no:.1f} | {q_yes:.1f} | {q_yes - q_no:+.1f} | "
            f"{p_no:.0f} -> {p_yes:.0f} | {tr_no:,.0f} -> {tr_yes:,.0f} | {m_no:.0f} -> {m_yes:.0f} |"
        )

    r_no_all = [t for t in sub if t["condition"] == "without_refiner"]
    r_yes_all = [t for t in sub if t["condition"] == "with_refiner"]
    mean_no = statistics.mean([float(t["quality_score"]) for t in r_no_all]) if r_no_all else 0.0
    mean_yes = statistics.mean([float(t["quality_score"]) for t in r_yes_all]) if r_yes_all else 0.0
    x_labels.append("Mean")
    q_no_vals.append(mean_no)
    q_yes_vals.append(mean_yes)
    md_lines.append(f"| **Overall Mean** | **{mean_no:.1f}** | **{mean_yes:.1f}** | **{mean_yes - mean_no:+.1f}** | — | — | — |\n")

    x = np.arange(len(x_labels))
    w = 0.39
    b1 = axA.bar(x - w / 2, q_no_vals, width=w, color=C_BRICK, edgecolor="#1E293B", lw=0.6, hatch="///", label="Without Refiner")
    b2 = axA.bar(x + w / 2, q_yes_vals, width=w, color=C_NAVY, edgecolor="#1E293B", lw=0.6, label="With Refiner")
    for bars in (b1, b2):
        for b in bars:
            h = b.get_height()
            axA.text(b.get_x() + b.get_width() / 2, h + 1.8, _rhu(h, 1), ha="center", va="bottom", fontsize=5.8)
    if len(task_ids) >= 1:
        axA.axvline(len(task_ids) - 0.5, color="#94A3B8", ls="--", lw=0.8)
    axA.set_xticks(x)
    axA.set_xticklabels(x_labels, fontsize=6.9)
    axA.set_ylim(0, 122)
    axA.set_yticks([0, 20, 40, 60, 80, 100])
    axA.set_ylabel("Composite Quality Score (0–100)")
    axA.set_title("(a)  Asset Quality Score by Prompt", fontweight="bold", loc="left", pad=6)
    axA.legend(loc="upper left", ncol=2, frameon=True, facecolor="white", edgecolor="#94A3B8", fontsize=6.9)
    clean_spines(axA)

    # Panel (b): 5-Axis Quality Dimension Breakdown (0–20 pts each)
    md_lines.append("#### Five-Axis Quality Breakdown (Mean, 0–20 pts per Dimension)\n")
    md_lines.append("| Quality Dimension | Without Refiner | With Refiner | Delta |")
    md_lines.append("|---|---:|---:|---:|")

    dim_no_means, dim_yes_means = [], []
    for dk, dlbl in _DIM_SPECS:
        vn = [float((t.get("dimensions") or {}).get(dk, 0.0)) for t in r_no_all]
        vy = [float((t.get("dimensions") or {}).get(dk, 0.0)) for t in r_yes_all]
        mn = statistics.mean(vn) if vn else 0.0
        my = statistics.mean(vy) if vy else 0.0
        dim_no_means.append(mn)
        dim_yes_means.append(my)
        md_lines.append(f"| {dlbl.replace(chr(10), ' ')} | {mn:.1f} / 20 | {my:.1f} / 20 | {my - mn:+.1f} |")
    md_lines.append("")

    yb = np.arange(len(_DIM_SPECS))
    hb = 0.34
    axB.barh(yb + hb / 2, dim_no_means, height=hb, color=C_BRICK, edgecolor="#1E293B", lw=0.6, hatch="///", label="Without Refiner")
    axB.barh(yb - hb / 2, dim_yes_means, height=hb, color=C_TEAL, edgecolor="#1E293B", lw=0.6, label="With Refiner")
    for i in range(len(_DIM_SPECS)):
        delta = dim_yes_means[i] - dim_no_means[i]
        mx = max(dim_no_means[i], dim_yes_means[i])
        tx = 20.55 if mx >= 18.0 else (mx + 0.55)
        axB.text(tx, yb[i], _rhu_signed(delta, 2), va="center", ha="left", fontsize=6.8,
                 fontweight="bold", color=(C_SAGE if delta >= 0 else C_BRICK),
                 bbox=dict(boxstyle="square,pad=0.08", facecolor="white", edgecolor="none", alpha=0.92),
                 zorder=5)
    axB.set_yticks(yb)
    axB.set_yticklabels([lbl for _, lbl in _DIM_SPECS], fontsize=7.2)
    axB.set_ylim(len(_DIM_SPECS) - 0.35, -1.15)
    axB.set_xlim(0, 26.2)
    axB.set_xticks([0, 5, 10, 15, 20])
    axB.set_xlabel("Mean Sub-Score (0–20 pts)")
    axB.set_title("(b)  Quality Dimension Breakdown", fontweight="bold", loc="left", pad=6)
    axB.legend(loc="upper center", ncol=2, frameon=True, facecolor="white", edgecolor="#94A3B8", fontsize=6.7)
    clean_spines(axB)

    # Panel (c): Structural & Material Craft Richness + Triangle / Refiner Latency Callout
    def _med(rows, key):
        vals = [float((t.get("details") or {}).get(key, 0.0)) for t in rows]
        return statistics.median(vals) if vals else 0.0

    c_no = [_med(r_no_all, "parts"), _med(r_no_all, "distinct_materials"), _med(r_no_all, "pbr_materials")]
    c_yes = [_med(r_yes_all, "parts"), _med(r_yes_all, "distinct_materials"), _med(r_yes_all, "pbr_materials")]
    xc = np.arange(3)
    wc = 0.35
    cb1 = axC.bar(xc - wc / 2, c_no, width=wc, color=C_BRICK, edgecolor="#1E293B", lw=0.6, hatch="///", label="Without Refiner")
    cb2 = axC.bar(xc + wc / 2, c_yes, width=wc, color=C_SAGE, edgecolor="#1E293B", lw=0.6, label="With Refiner")
    for bars in (cb1, cb2):
        for b in bars:
            axC.text(b.get_x() + b.get_width() / 2, b.get_height() + 0.3, f"{b.get_height():.1f}",
                     ha="center", va="bottom", fontsize=7.0)
    tri_no = _med(r_no_all, "triangles")
    tri_yes = _med(r_yes_all, "triangles")
    ref_med = statistics.median([float(t.get("refine_s", 0.0)) for t in r_yes_all]) if r_yes_all else 0.0
    tot_no = statistics.median([float(t.get("total_s", 0.0)) for t in r_no_all]) if r_no_all else 0.0
    tot_yes = statistics.median([float(t.get("total_s", 0.0)) for t in r_yes_all]) if r_yes_all else 0.0
    tot_mult = tot_yes / max(tot_no, 1e-6)
    axC.text(
        0.97, 0.79,
        f"Med. tris: {tri_no:,.0f} → {tri_yes:,.0f}\n"
        f"Stage-1: +{ref_med:.1f} s\n"
        f"Total: {tot_no:.1f} → {tot_yes:.1f} s ({tot_mult:.1f}×)",
        transform=axC.transAxes, ha="right", va="top", fontsize=6.4, color="#1E293B",
        linespacing=1.25,
        bbox=dict(boxstyle="square,pad=0.30", facecolor="#F8FAFC", edgecolor="#94A3B8", lw=0.65),
    )
    axC.set_xticks(xc)
    axC.set_xticklabels(["Mesh\nParts", "Distinct\nMaterials", "PBR-Tuned\nMaterials"], fontsize=7.2)
    axC.set_ylim(0, max(c_no + c_yes + [4.0]) * 1.56)
    axC.set_ylabel("Median Count per Asset")
    axC.set_title("(c)  Structural & PBR Richness", fontweight="bold", loc="left", pad=6)
    axC.legend(loc="upper center", ncol=2, frameon=True, facecolor="white", edgecolor="#94A3B8", fontsize=6.6)
    clean_spines(axC)

    md_lines.append(
        "> **What this graph means:** Panel (a) compares the composite 0–100 Unity scene-graph quality score per spoken prompt "
        "(Geometry, PBR Materials, Hierarchy/Naming, Scale/Grounding, and Functional Spec — 20 pts each). Panel (b) isolates "
        "each axis gain ($+\\Delta$), and Panel (c) contrasts median mesh parts, materials, PBR-tuned materials, and triangle counts "
        "against the Refiner's Stage-1 latency cost. See `docs/report_figures/benchmarks/GRAPH_GUIDE.md` for full rubric details.\n"
    )
    save_all(fig, out_dir, "fig08_ab_refiner")
    _plot_refiner_visual_gallery(sub, res_dir, out_dir, md_lines)


def plot_refiner(trials: list[dict], out_dir: Path, md_lines: list[str], res_dir: Path | None = None):
    sub = [t for t in trials if t.get("experiment") == "refiner"]
    if not sub:
        return

    # Use new multi-dimensional Quality Assessment + Unity render gallery when quality_score is present
    if any("quality_score" in t for t in sub):
        _plot_refiner_quality(sub, res_dir or out_dir, out_dir, md_lines)
        return

    cats = [
        ("disfluent_edit", "Disfluent\nEdits"),
        ("jargon_fix", "3D Jargon\nFixes"),
        ("generative_build", "Generative\nBuilds"),
        ("__overall__", "Overall"),
    ]

    fig, (axA, axB, axC) = plt.subplots(1, 3, figsize=(12.2, 3.9), gridspec_kw={"wspace": 0.32})

    # Panel (a): Task Pass Rate (%)
    x = np.arange(len(cats))
    w = 0.34
    raw_rates, ref_rates = [], []
    md_lines.append("### Experiment 1: Without Refiner vs. With Refiner (`fig08_ab_refiner.pdf`)\n")
    md_lines.append("| Category | Without Refiner Pass | With Refiner Pass | Delta |")
    md_lines.append("|---|---:|---:|---:|")

    for cid, lbl in cats:
        r_no = [t for t in sub if t["condition"] == "without_refiner" and (cid == "__overall__" or t["category"] == cid)]
        r_yes = [t for t in sub if t["condition"] == "with_refiner" and (cid == "__overall__" or t["category"] == cid)]
        p_no = (sum(1 for t in r_no if t["success"]) / len(r_no) * 100) if r_no else 0.0
        p_yes = (sum(1 for t in r_yes if t["success"]) / len(r_yes) * 100) if r_yes else 0.0
        raw_rates.append(p_no)
        ref_rates.append(p_yes)
        md_lines.append(f"| {lbl.replace(chr(10), ' ')} | {p_no:.1f}% ({sum(t['success'] for t in r_no)}/{len(r_no)}) "
                        f"| {p_yes:.1f}% ({sum(t['success'] for t in r_yes)}/{len(r_yes)}) | {p_yes - p_no:+.1f} pp |")

    b1 = axA.bar(x - w / 2, raw_rates, width=w, color=C_BRICK, edgecolor="#1E293B", lw=0.6, hatch="///", label="Without Refiner")
    b2 = axA.bar(x + w / 2, ref_rates, width=w, color=C_NAVY, edgecolor="#1E293B", lw=0.6, label="With Refiner")
    for bars in (b1, b2):
        for b in bars:
            h = b.get_height()
            axA.text(b.get_x() + b.get_width() / 2, h + 2.0, f"{h:.0f}%", ha="center", va="bottom", fontsize=6.8)
    axA.set_xticks(x)
    axA.set_xticklabels([l for _, l in cats])
    axA.set_ylim(0, 122)
    axA.set_yticks([0, 20, 40, 60, 80, 100])
    axA.set_ylabel("Programmatic Pass Rate (%)")
    axA.set_title("(a)  Task Success by Category", fontweight="bold", loc="left", pad=6)
    axA.legend(loc="upper left", frameon=True, facecolor="white", edgecolor="#94A3B8")
    clean_spines(axA)

    # Panel (b): Median Stage Latency Breakdown
    cond_names = ["Without\nRefiner", "With\nRefiner"]
    r_no_all = [t for t in sub if t["condition"] == "without_refiner"]
    r_yes_all = [t for t in sub if t["condition"] == "with_refiner"]
    ref_meds = [0.0, statistics.median([t["refine_s"] for t in r_yes_all]) if r_yes_all else 0.0]
    ed_meds = [
        statistics.median([t["edit_s"] for t in r_no_all]) if r_no_all else 0.0,
        statistics.median([t["edit_s"] for t in r_yes_all]) if r_yes_all else 0.0,
    ]
    xb = np.arange(2)
    axB.bar(xb, ref_meds, width=0.46, color=C_OCHRE, edgecolor="#1E293B", lw=0.6, hatch="///", label="Stage 1: Refiner")
    axB.bar(xb, ed_meds, bottom=ref_meds, width=0.46, color=C_NAVY, edgecolor="#1E293B", lw=0.6, label="Stage 2: Editor + MCP")
    for i in range(2):
        tot = ref_meds[i] + ed_meds[i]
        axB.text(xb[i], tot + max(0.8, tot * 0.03), f"{tot:.1f} s", ha="center", va="bottom", fontsize=7.6, fontweight="bold")
    axB.set_xticks(xb)
    axB.set_xticklabels(cond_names)
    axB.set_ylim(0, max(r + e for r, e in zip(ref_meds, ed_meds)) * 1.32 + 1)
    axB.set_ylabel("Median Latency (s)")
    axB.set_title("(b)  Latency Cost vs. Editor Time", fontweight="bold", loc="left", pad=6)
    axB.legend(loc="upper left", frameon=True, facecolor="white", edgecolor="#94A3B8")
    clean_spines(axB)

    # Panel (c): Generative Build Structural Craft (Median Child Parts & Distinct Materials)
    b_no = [t for t in r_no_all if t["category"] == "generative_build" and t.get("details")]
    b_yes = [t for t in r_yes_all if t["category"] == "generative_build" and t.get("details")]
    p_no_med = statistics.median([t["details"].get("parts", 0) for t in b_no]) if b_no else 0.0
    p_yes_med = statistics.median([t["details"].get("parts", 0) for t in b_yes]) if b_yes else 0.0
    m_no_med = statistics.median([t["details"].get("distinct_materials", 0) for t in b_no]) if b_no else 0.0
    m_yes_med = statistics.median([t["details"].get("distinct_materials", 0) for t in b_yes]) if b_yes else 0.0

    xc = np.arange(2)
    wc = 0.34
    c1 = axC.bar(xc - wc / 2, [p_no_med, m_no_med], width=wc, color=C_BRICK, edgecolor="#1E293B", lw=0.6, hatch="///", label="Without Refiner")
    c2 = axC.bar(xc + wc / 2, [p_yes_med, m_yes_med], width=wc, color=C_SAGE, edgecolor="#1E293B", lw=0.6, label="With Refiner")
    for bars in (c1, c2):
        for b in bars:
            axC.text(b.get_x() + b.get_width() / 2, b.get_height() + 0.25, f"{b.get_height():.1f}",
                     ha="center", va="bottom", fontsize=7.3)
    axC.set_xticks(xc)
    axC.set_xticklabels(["Median Mesh\nParts / Build", "Median Distinct\nMaterials"])
    axC.set_ylim(0, max(p_no_med, p_yes_med, m_no_med, m_yes_med, 1.0) * 1.35)
    axC.set_ylabel("Count per Generated Asset")
    axC.set_title("(c)  Build Structural Richness", fontweight="bold", loc="left", pad=6)
    axC.legend(loc="upper right", frameon=True, facecolor="white", edgecolor="#94A3B8")
    clean_spines(axC)

    md_lines.append("")
    save_all(fig, out_dir, "fig08_ab_refiner")


# =============================================================================
# FIG 09: Out-of-Process Roslyn execute_csharp vs. write_script Domain Reload
# =============================================================================
def plot_csharp_vs_reload(trials: list[dict], out_dir: Path, md_lines: list[str]):
    sub = [t for t in trials if t.get("experiment") == "csharp_vs_reload" and t.get("success") and t.get("latency_s") is not None]
    if not sub:
        return

    direct = [t["latency_s"] for t in sub if t["condition"] == "execute_csharp"]
    reload = [t["latency_s"] for t in sub if t["condition"] == "write_script_reload"]
    if not direct or not reload:
        return

    fig, (axA, axB) = plt.subplots(1, 2, figsize=(9.8, 3.8), gridspec_kw={"wspace": 0.30})

    # Panel (a): Per-Edit Latency Box + Strip Plot
    bp = axA.boxplot([direct, reload], positions=[0, 1], widths=0.42, patch_artist=True,
                     medianprops=dict(color="#111827", lw=1.4),
                     whiskerprops=dict(color="#334155", lw=0.9),
                     capprops=dict(color="#334155", lw=0.9),
                     flierprops=dict(marker="o", markersize=3.5, alpha=0.5))
    bp["boxes"][0].set(facecolor="#DCE8DF", edgecolor=C_SAGE, lw=1.0)
    bp["boxes"][1].set(facecolor="#F4DFDF", edgecolor=C_BRICK, lw=1.0)

    rng = np.random.default_rng(7)
    axA.scatter(rng.normal(0, 0.04, len(direct)), direct, color=C_SAGE, s=18, alpha=0.75, zorder=4)
    axA.scatter(rng.normal(1, 0.04, len(reload)), reload, color=C_BRICK, s=18, alpha=0.75, zorder=4)

    med_d, med_r = statistics.median(direct), statistics.median(reload)
    speedup = med_r / max(med_d, 1e-6)
    axA.annotate(f"{speedup:.1f}$\\times$ faster\n({med_d:.2f} s vs. {med_r:.2f} s)",
                 xy=(0, med_d), xytext=(0.18, max(reload) * 0.72),
                 arrowprops=dict(arrowstyle="->", color=C_NAVY, lw=0.95),
                 fontsize=7.6, color=C_NAVY,
                 bbox=dict(boxstyle="square,pad=0.25", facecolor="white", edgecolor=C_NAVY, lw=0.7))

    axA.set_xticks([0, 1])
    axA.set_xticklabels(["Out-of-Process\nexecute_csharp", "Script Compile +\nDomain Reload"])
    axA.set_ylabel("Per-Edit Execution Latency (s)")
    axA.set_title("(a)  Per-Edit Latency Distribution", fontweight="bold", loc="left", pad=6)
    clean_spines(axA)

    # Panel (b): Cumulative Latency Across 5-Step Sequential Workflow
    steps = sorted({t["step"] for t in sub})
    for cond, col, mk, ls, lbl in [
        ("execute_csharp", C_SAGE, "o", "-", "execute_csharp (no reload)"),
        ("write_script_reload", C_BRICK, "s", "--", "write_script (full domain reload)"),
    ]:
        meds, q25s, q75s = [], [], []
        for s in steps:
            vals = [t["cumulative_s"] for t in sub if t["condition"] == cond and t["step"] == s]
            meds.append(statistics.median(vals))
            q25s.append(float(np.percentile(vals, 25)))
            q75s.append(float(np.percentile(vals, 75)))
        axB.plot(steps, meds, color=col, marker=mk, ls=ls, lw=1.6, markersize=5, label=lbl)
        axB.fill_between(steps, q25s, q75s, color=col, alpha=0.15)

    axB.set_xticks(steps)
    axB.set_xlabel("Sequential Scene Edit Step")
    axB.set_ylabel("Cumulative Elapsed Time (s)")
    axB.set_title("(b)  Cumulative 5-Edit Session Latency (Median + IQR)", fontweight="bold", loc="left", pad=6)
    axB.legend(loc="upper left", frameon=True, facecolor="white", edgecolor="#94A3B8")
    clean_spines(axB)

    md_lines.append("### Experiment 2: Out-of-Process Roslyn `execute_csharp` vs. `write_script` Domain Reload (`fig09_ab_csharp_vs_reload.pdf`)\n")
    md_lines.append(f"- **`execute_csharp` median:** {med_d:.2f} s (p95: {np.percentile(direct, 95):.2f} s, n={len(direct)})")
    md_lines.append(f"- **`write_script` + domain reload median:** {med_r:.2f} s (p95: {np.percentile(reload, 95):.2f} s, n={len(reload)})")
    md_lines.append(f"- **Speedup:** **{speedup:.1f}x** per scene edit.\n")
    md_lines.append(
        "> **What this graph means:** Panel (a) shows per-edit live Unity execution time with zero LLM calls: GazeVoice's "
        "out-of-process Roslyn compilation avoids Unity's full C# assembly recompile and AppDomain reload. Panel (b) shows how "
        "this saving compounds over a 5-edit session (median line + 25th–75th percentile IQR band).\n"
    )
    save_all(fig, out_dir, "fig09_ab_csharp_vs_reload")


# =============================================================================
# FIG 10: Gaze-Grounded vs. Selection-Only vs. Ungrounded Guard
# =============================================================================
def plot_grounding(trials: list[dict], out_dir: Path, md_lines: list[str]):
    sub = [t for t in trials if t.get("experiment") == "grounding"]
    if not sub:
        return

    conds = [
        ("selection_only", "Selection Only\n(Stale Focus)"),
        ("gaze_grounded", "Gaze-Grounded\n(ID + Coords)"),
        ("ungrounded_guard", "No Gaze / Empty\n(Safety Guard)"),
    ]
    correct, wrong, other = [], [], []
    md_lines.append("### Experiment 3: Gaze Focus Grounding on Duplicate-Name Clutter (`fig10_ab_focus_grounding.pdf`)\n")
    md_lines.append("| Condition | n | Correct / Safe Outcome | Silent Wrong-Object Edit |")
    md_lines.append("|---|---:|---:|---:|")

    for cid, lbl in conds:
        rows = [t for t in sub if t["condition"] == cid]
        n = len(rows)
        c_pct = (sum(1 for t in rows if t["success"]) / n * 100) if n else 0.0
        w_pct = (sum(1 for t in rows if t.get("wrong_object_edit")) / n * 100) if n else 0.0
        o_pct = max(0.0, 100.0 - c_pct - w_pct) if n else 0.0
        correct.append(c_pct)
        wrong.append(w_pct)
        other.append(o_pct)
        md_lines.append(f"| {lbl.replace(chr(10), ' ')} | {n} | {c_pct:.1f}% | {w_pct:.1f}% |")

    fig, ax = plt.subplots(figsize=(7.6, 3.8))
    x = np.arange(len(conds))
    w = 0.48
    c_arr, w_arr, o_arr = np.array(correct), np.array(wrong), np.array(other)
    ax.bar(x, c_arr, width=w, color=C_SAGE, edgecolor="#1E293B", lw=0.6, label="Correct Target / Safe Refusal")
    ax.bar(x, w_arr, bottom=c_arr, width=w, color=C_BRICK, edgecolor="#1E293B", lw=0.6, hatch="xxx", label="Silent Wrong-Object Edit")
    ax.bar(x, o_arr, bottom=c_arr + w_arr, width=w, color="#CBD5E1", edgecolor="#1E293B", lw=0.6, hatch="///", label="Other Failure / Miss")

    for i in range(len(conds)):
        if c_arr[i] >= 8:
            ax.text(x[i], c_arr[i] / 2, f"{c_arr[i]:.0f}%", ha="center", va="center", color="white", fontweight="bold", fontsize=8.0)
        if w_arr[i] >= 8:
            ax.text(x[i], c_arr[i] + w_arr[i] / 2, f"{w_arr[i]:.0f}%", ha="center", va="center", color="white", fontweight="bold", fontsize=8.0)
        if o_arr[i] >= 8:
            ax.text(x[i], c_arr[i] + w_arr[i] + o_arr[i] / 2, f"{o_arr[i]:.0f}%", ha="center", va="center",
                    color="#111827", fontweight="bold", fontsize=8.0,
                    bbox=dict(boxstyle="square,pad=0.14", facecolor="white", edgecolor="none", alpha=0.90))

    ax.set_xticks(x)
    ax.set_xticklabels([l for _, l in conds])
    ax.set_ylim(0, 122)
    ax.set_yticks([0, 20, 40, 60, 80, 100])
    ax.set_ylabel("Trial Outcome Share (%)")
    ax.set_title("Focus Grounding Outcome Breakdown on Duplicate-Name Scene", fontweight="bold", loc="left", pad=6)
    ax.legend(loc="upper center", ncol=3, frameon=True, facecolor="white", edgecolor="#94A3B8", fontsize=7.0)
    clean_spines(ax)

    md_lines.append("")
    md_lines.append(
        "> **What this graph means:** On a scene with three identically named `Pillar` objects where the wrong pillar is stale-selected, "
        "`Selection Only` silently corrupts the wrong object (red cross-hatched share). Passing GazeVoice's Unity instance ID and "
        "$Y=0$ empty-space placement point eliminates wrong-object edits (`Gaze-Grounded`), while `No Gaze / Empty` confirms the "
        "editor safely refuses ambiguous deictic commands instead of guessing.\n"
    )
    save_all(fig, out_dir, "fig10_ab_focus_grounding")


# =============================================================================
# FIG 11: Multi-Backend Pareto Comparison (Optional Exp 4)
# =============================================================================
def plot_backends(trials: list[dict], out_dir: Path, md_lines: list[str]):
    sub = [t for t in trials if t.get("experiment") == "backends"]
    if not sub:
        return
    backends = sorted({t["backend"] for t in sub})
    fig, ax = plt.subplots(figsize=(6.8, 3.8))
    palette = [C_NAVY, C_BRICK, C_SAGE, C_PLUM, C_OCHRE]

    md_lines.append("### Experiment 4: Multi-Backend Comparison (`fig11_ab_backends.pdf`)\n")
    md_lines.append("| Backend | n | Pass Rate | Median Latency (s) | Median Tools |")
    md_lines.append("|---|---:|---:|---:|---:|")
    for idx, b in enumerate(backends):
        rows = [t for t in sub if t["backend"] == b]
        rate = sum(1 for t in rows if t["success"]) / len(rows) * 100
        med_t = statistics.median(t["total_s"] for t in rows)
        med_tools = statistics.median(t["tool_calls"] for t in rows)
        col = palette[idx % len(palette)]
        ax.scatter([med_t], [rate], s=max(60, med_tools * 32), color=col, edgecolors="#111827", lw=0.9, alpha=0.88, zorder=4)
        ax.annotate(f"{b}\n({med_tools:.0f} tools)", (med_t, rate), xytext=(8, -4),
                    textcoords="offset points", fontsize=7.6, color=col, fontweight="bold")
        md_lines.append(f"| {b} | {len(rows)} | {rate:.1f}% | {med_t:.1f} | {med_tools:.1f} |")

    ax.set_xlabel("Median End-to-End Latency (s)")
    ax.set_ylabel("Programmatic Task Success Rate (%)")
    ax.set_ylim(-5, 112)
    ax.set_title("Backend Pareto Frontier (Marker Area $\\propto$ Median Tool Calls)", fontweight="bold", loc="left", pad=6)
    clean_spines(ax)
    md_lines.append("")
    save_all(fig, out_dir, "fig11_ab_backends")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Plot LaTeX-ready A/B figures from ab_results.json")
    parser.add_argument("results_json", help="Path to ab_results.json")
    parser.add_argument("--out-dir", default="", help="Output directory (defaults to results_json parent)")
    args = parser.parse_args(argv)

    res_path = Path(args.results_json).resolve()
    out_dir = Path(args.out_dir).resolve() if args.out_dir else res_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    payload = json.loads(res_path.read_text(encoding="utf-8"))
    trials = payload.get("trials") or []
    meta = payload.get("meta") or {}

    md_lines = [
        "# Live-Host A/B Engineering Benchmark Summary\n",
        f"- **Timestamp:** `{meta.get('timestamp', 'N/A')}`",
        f"- **Host / Unity:** `{meta.get('host', 'unity')}` · Unity `{meta.get('unity_version', 'N/A')}` · Bridge `{meta.get('bridge_version', 'N/A')}`",
        f"- **Brain:** `{meta.get('brain', 'N/A')}` (editor: `{meta.get('editor_model', 'N/A')}`, refiner: `{meta.get('refiner_model', 'N/A')}`)",
        f"- **Total logged trials:** `{len(trials)}`\n",
    ]

    plot_refiner(trials, out_dir, md_lines, res_dir=res_path.parent)
    plot_csharp_vs_reload(trials, out_dir, md_lines)
    plot_grounding(trials, out_dir, md_lines)
    plot_backends(trials, out_dir, md_lines)

    (out_dir / "ab_summary.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print(f"Plotted LaTeX A/B figures and ab_summary.md -> {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
