# Live-Host A/B Benchmark Graphs — Reading & Interpretation Guide

This guide explains **what every live-host A/B benchmark figure means**, how to read each panel and metric, what engineering claim it proves for GazeVoice, and how to cite each figure in a report or paper.

All A/B figures are generated automatically from live Unity Editor execution (`run_live_ab_benchmarks.py` → `plot_live_ab_figures.py`) and exported as vector `.pdf` (for LaTeX), 300-DPI `.png`, and `.svg` under `docs/report_figures/live_ab_outputs/<timestamp>/`.

---

## Quick Overview of All A/B Figures

| Figure | File Stem | Core Engineering Claim | Key Takeaway |
|---|---|---|---|
| **Fig. 8** | `fig08_ab_refiner` | **Two-Stage Refiner → Editor Craft Quality** | Quantifies how expanding short spoken requests into structured craft briefs improves 3D asset quality (0–100 across 5 axes) for a small (~1 s) Stage-1 latency cost. |
| **Fig. 8b** | `fig08b_refiner_visual_gallery` | **Visual Evidence (Live Unity Studio Renders)** | Side-by-side 3/4 studio renders captured straight from Unity comparing what the Editor builds **Without Refiner** vs. **With Refiner** for each spoken prompt. |
| **Fig. 9** | `fig09_ab_csharp_vs_reload` | **Out-of-Process Roslyn Execution vs. Script Domain Reload** | Measures live Unity 6 execution latency: direct `execute_csharp` is **3.0× faster** per edit (`2.47 s` vs. `7.51 s` median) and cuts a 5-edit session from **`~39 s` to `~12 s`**. |
| **Fig. 10** | `fig10_ab_focus_grounding` | **Gaze Focus Grounding & Safety Guard** | On a cluttered scene with 3 identically named `Pillar` objects, Selection-Only silently edits the **wrong object 80% of the time** (`0%` correct), whereas Gaze-Grounded achieves **100% accuracy** and **0% wrong edits**, and the ungrounded guard safely refuses **100%** of ambiguous commands. |
| **Fig. 11** *(optional)* | `fig11_ab_backends` | **Multi-Backend Latency–Accuracy Pareto Frontier** | Compares different LLM providers (e.g., Claude, Codex, DeepSeek) on accuracy, median end-to-end latency, and tool-call count on identical Unity scenes. |

---

## Figure 8 — 3D Asset Quality Assessment: Without vs. With Refiner (`fig08_ab_refiner`)

### Why Quality Assessment (Instead of Pass/Fail)?
Modern editor LLMs can satisfy a coarse binary check (e.g., *"created at least 3 parts"*) even from a raw 4-word spoken prompt like `"make a wooden dining table"`. Binary pass/fail therefore saturates at 100% and hides the real difference between a hasty primitive blockout and a finished, well-proportioned Unity asset.

Experiment 1 instead evaluates **6 realistic spoken build prompts** (*Desk Lamp, Wooden Table, Cozy Armchair, Vintage Street Lamp, Bookshelf with Books, Computer Desk with Monitor & Keyboard*) using an **objective 0–100 Quality Score** extracted directly from Unity's live scene graph (`Mesh`, `Material`, `Transform`, `Bounds`, `Light`, `Collider`).

### How the 0–100 Quality Score Is Computed (5 Axes × 20 pts)

| Axis | Max Pts | What Unity Measures | Why It Matters |
|---|---:|---|---|
| **Geometry & Detail** | 20 | Multi-part decomposition (`0–6`), total triangle complexity on a log scale (`0–8`), and custom/ProBuilder procedural mesh ratio (`0–6`). | Rewards genuine beveled/contoured custom geometry rather than slapping together raw primitive boxes. |
| **Materials & PBR Craft** | 20 | Distinct materials (`0–8`), fraction with configured PBR parameters — metallic, smoothness/glossiness, emission, or textures (`0–7`), and distinct albedo colors (`0–5`). | Distinguishes flat default Unity gray/unshaded cubes from physically plausible wood, metal, fabric, and glowing bulbs/screens. |
| **Hierarchy & Naming** | 20 | Clean single parent root wrapping children (`0–10`) + fraction of parts with descriptive names like `LampShade`, `Leg_FL` instead of `Cube (1)` (`0–10`). | Measures whether the generated asset is clean and maintainable in Unity's Hierarchy. |
| **Scale & Grounding** | 20 | Real-world height in meters within the expected physical range (`0–10`) + accuracy resting on the $y = 0$ floor (`0–10`, full credit within 3 cm). | Ensures assets are VR/human-scale (1 Unity unit = 1 m) and neither floating nor sunk through the floor. |
| **Functional Spec** | 20 | Appropriate colliders + semantic components (e.g., real Unity `Light` + emissive bulb on lamps, emissive monitor screen on a workstation, non-degenerate 3D footprint). | Verifies the asset actually *works* in a Unity scene, not just as a static visual shell. |

### How to Read Each Panel
- **Panel (a) — Asset Quality Score by Prompt:** Paired bars compare **Without Refiner** (hatched brick red) vs. **With Refiner** (solid navy) for each of the 6 spoken prompts, plus the **Overall Mean** right of the dashed divider. Higher bars mean more detailed, better-structured, physically grounded Unity assets.
- **Panel (b) — Quality Dimension Breakdown:** Horizontal bars show the mean score (`0–20`) on each of the 5 quality axes, with the exact gain ($+\Delta$) annotated in green beside each pair. This pinpoints *where* the Refiner adds value (e.g., PBR shading, custom mesh detail, hierarchy naming, or functional lights/colliders).
- **Panel (c) — Structural & PBR Richness:** Compares median counts of **Mesh Parts**, **Distinct Materials**, and **PBR-Tuned Materials** per asset. The callout box reports median triangle count (`Without → With`) alongside the Refiner's median Stage-1 latency cost (`+X.X s`), showing the quality-vs-latency trade-off.

### Suggested LaTeX Caption
```latex
\begin{figure*}[t]
  \centering
  \includegraphics[width=\textwidth]{figures/fig08_ab_refiner.pdf}
  \caption{Controlled A/B quality assessment of GazeVoice's two-stage Refiner$\rightarrow$Editor pipeline against direct raw-transcript editing across six spoken 3D asset prompts in Unity. (a)~Composite objective quality score (0--100) per asset and overall mean. (b)~Breakdown across five 20-point scene-graph quality axes (geometry, PBR materials, hierarchy/naming, real-world scale/grounding, and functional components). (c)~Median mesh parts, distinct materials, and PBR-tuned materials per generated asset alongside median triangle count and Stage-1 refiner latency overhead.}
  \label{fig:ab-refiner-quality}
\end{figure*}
```

---

## Figure 8b — Live Unity Studio Render Gallery (`fig08b_refiner_visual_gallery`)

### What It Shows
Immediately after each build trial (before automated scene teardown), the benchmark spawns a temporary studio camera in Unity, automatically frames the generated asset's world-space bounding box from a consistent front-right 3/4 hero angle with soft studio fill lighting, and saves a `960×720` PNG to `renders/<task>_rep<r>_<condition>.png`.

`fig08b_refiner_visual_gallery` arranges these live Unity renders into side-by-side pairs:
- **Left tile (brick-red border):** What the Editor built **Without Refiner** from the raw spoken prompt.
- **Right tile (navy border):** What the Editor built **With Refiner** from the Refiner's expanded craft brief.
- **Caption under each tile:** Exact Composite Quality Score (`Q = XX.X/100`), mesh parts count, triangle count, and distinct materials count so visual inspection directly links back to the quantitative metrics in Figure 8.

### Suggested LaTeX Caption
```latex
\begin{figure*}[t]
  \centering
  \includegraphics[width=\textwidth]{figures/fig08b_refiner_visual_gallery.pdf}
  \caption{Side-by-side 3/4 studio renders captured directly from the live Unity Editor comparing assets generated from raw spoken transcripts (left, brick border) versus GazeVoice's Refiner-expanded craft briefs (right, navy border). Each tile reports its objective scene-graph quality score ($Q/100$), mesh part count, triangle count, and distinct materials.}
  \label{fig:ab-refiner-gallery}
\end{figure*}
```

---

## Figure 9 — Out-of-Process Roslyn `execute_csharp` vs. `write_script` Domain Reload (`fig09_ab_csharp_vs_reload`)

### What Engineering Claim It Tests
Standard Unity automation plugins write a `.cs` file into `Assets/` and wait for Unity's full asset reimport, C# assembly recompilation, and AppDomain reload on every edit. GazeVoice instead compiles short C# snippets **out-of-process with Roslyn** and loads them dynamically on the Editor main thread with **zero domain reload** (falling back to `write_script` only for persistent `MonoBehaviour` scripts).

Experiment 2 runs **zero LLM calls** and times the exact same 5 sequential scene operations (`create`, `scale`, `rotate`, `color`, `move`) × 5 repetitions ($n = 25$ edits per condition) directly on Unity.

### How to Read Each Panel (Live Unity `6000.4.5f1` Results)
- **Panel (a) — Per-Edit Latency Distribution:**
  - Each dot is one timed live Unity edit; the box shows the interquartile range (25th–75th percentile) and thick dark line shows the median.
  - **`execute_csharp` (green):** median **`2.47 s`** (p95 **`3.49 s`**), tightly clustered with no domain-reload stalls.
  - **`write_script` + Domain Reload (red):** median **`7.51 s`** (p95 **`8.46 s`**), plus a cold-start domain-reload outlier at **`25.3 s`** on the first compile.
  - **Callout:** **`3.0× faster`** per scene edit.
- **Panel (b) — Cumulative 5-Edit Session Latency (Median + IQR):**
  - Shows how per-edit overhead compounds across a realistic 5-step editing session.
  - Shaded bands show the 25th–75th percentile spread across the 5 repetitions.
  - After 5 edits, **`execute_csharp`** completes in **`~12.4 s`** cumulative vs. **`~39.1 s`** for **`write_script`** — saving **`~26.7 s`** of dead wait time every 5 edits while preserving in-memory Editor state.

### Suggested LaTeX Caption
```latex
\begin{figure*}[t]
  \centering
  \includegraphics[width=\textwidth]{figures/fig09_ab_csharp_vs_reload.pdf}
  \caption{Live Unity 6 execution latency benchmark comparing GazeVoice's out-of-process Roslyn \texttt{execute\_csharp} path against conventional \texttt{write\_script} compilation and Editor domain reload across five sequential scene edits ($5 \times 5 = 25$ edits per condition, zero LLM calls). (a)~Per-edit latency distribution showing a $3.0\times$ median speedup ($2.47\,\mathrm{s}$ vs.\ $7.51\,\mathrm{s}$). (b)~Cumulative elapsed time across a 5-edit session (median and IQR band).}
  \label{fig:ab-csharp-reload}
\end{figure*}
```

---

## Figure 10 — Focus Grounding Outcome Breakdown on Duplicate-Name Scene (`fig10_ab_focus_grounding`)

### What Engineering Claim It Tests
In real 3D scenes, many objects share identical names (e.g., repeated `Pillar`, `Chair`, `Wall` instances), and the user's Unity Hierarchy selection is frequently **stale** (still sitting on the last object they clicked). Experiment 3 spawns **3 identically named `Pillar` objects** at $x \in \{-3, 0, +3\}\,\text{m}$, leaves `Pillar #0` stale-selected while the user looks at `Pillar #2` and issues deictic spoken commands (*"Make this twice as tall"*, *"Make this red"*, *"Rotate this 30°"*, *"Move this 2 m"*), plus an empty-space placement command (*"Create a red sphere here"*) and an ungrounded command (*"Make this green"* with nothing selected or gazed).

### How to Read the Stacked Bars (Live Unity `6000.4.5f1` Results)
Each bar sums to 100% of trials and breaks outcomes into three mutually exclusive categories:
- **Green (solid):** *Correct Target / Safe Refusal* — modified the exact gazed object (or placed at the exact gazed $Y=0$ coordinates, or safely refused when ungrounded) with **zero collateral edits** to other pillars.
- **Brick Red (cross-hatched `xxx`):** *Silent Wrong-Object Edit* — the Editor silently modified the stale-selected `Pillar #0` instead of the intended `Pillar #2` (the worst UX failure in voice 3D editing).
- **Light Gray (diagonal hatched `///`):** *Other Failure / Miss* — e.g., missed the empty-space placement coordinates when no gaze ray was provided.

What the three columns prove:
1. **Selection Only (Stale Focus, $n = 10$):** **`0%` correct**, **`80%` silent wrong-object edits** (all 8 object-edit trials silently corrupted the stale-selected pillar!), and **`20%` placement misses** (on *"create a red sphere here"* without gaze coordinates).
2. **Gaze-Grounded (ID + Coords, $n = 10$):** **`100%` correct**, **`0%` silent wrong-object edits** — passing Unity's instance ID disambiguates identical names unambiguously, and the empty-space $Y=0$ ray intersection places new objects accurately where the user looked.
3. **No Gaze / Empty (Safety Guard, $n = 2$):** **`100%` safe refusal** — when `"this"` has neither a gaze target nor a selection, the Editor refuses cleanly and leaves the scene untouched instead of guessing a random object.

### Suggested LaTeX Caption
```latex
\begin{figure}[t]
  \centering
  \includegraphics[width=\columnwidth]{figures/fig10_ab_focus_grounding.pdf}
  \caption{Focus-grounding outcome breakdown in Unity on a cluttered scene containing three identically named \texttt{Pillar} objects where the stale selection differs from the gazed target. Without gaze grounding, 80\% of trials produce silent wrong-object edits and 0\% succeed. Passing GazeVoice's Unity instance ID and $Y=0$ empty-space placement point eliminates wrong-object edits (100\% accuracy), while the ungrounded safety guard cleanly refuses 100\% of ambiguous deictic commands.}
  \label{fig:ab-focus-grounding}
\end{figure}
```

---

## Figure 11 — Multi-Backend Pareto Frontier (`fig11_ab_backends`, Optional)

Generated only when running with `--backends <b1>,<b2>` (e.g., `--backends claude,deepseek`).
- **X-axis:** Median end-to-end latency per task (seconds — further **left** is faster).
- **Y-axis:** Programmatic task success rate (`%` — further **up** is more accurate).
- **Marker area:** Proportional to median MCP tool calls per task (smaller bubbles mean fewer round-trips).
- The **top-left corner** is the ideal Pareto frontier (high accuracy, low latency, minimal tool calls).
