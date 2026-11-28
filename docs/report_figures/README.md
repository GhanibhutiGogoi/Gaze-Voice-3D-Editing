# GazeVoice Research Paper Figures & Engineering Evaluation Guide

This directory contains **7 LaTeX-ready research figures** (exported in vector **`.pdf`** for `\includegraphics`, 300-DPI **`.png`**, and **`.svg`**) styled for ACM CHI / UIST / IEEE TVCG papers:
- **Serif + Computer Modern math typography** (`DejaVu Serif` + `mathtext.fontset = 'cm'`) with embedded TrueType fonts (`pdf.fonttype = 42`).
- **Print-safe muted scientific palette + bar hatching** so all figures remain distinguishable in grayscale print.
- **No baked-in slide titles or captions** — use the LaTeX `\caption{...}` blocks below so numbering and typography match your paper template.
- **Zero fabricated numbers** — every quantitative plot is computed directly from real local telemetry logs, real calibration data, documented engineering spikes, and static AST/LOC analysis of the repository (archived in [`engineering_metrics.json`](engineering_metrics.json)).

---

## Quick Map: Where Each Figure Belongs in the Paper

| Figure | Vector PDF (for LaTeX) | Recommended Paper Section | Role in the Paper |
|---|---|---|---|
| **Fig. 1** | [`fig01_system_architecture.pdf`](fig01_system_architecture.pdf) | **Section 3: System Architecture** | Establishes the full software/hardware architecture: local zero-dependency control plane, shared multimodal voice+gaze+dual-LLM core, and host adapters for Blender, Unity Desktop, and Unity VR. |
| **Fig. 2** | [`fig02_three_host_pipelines.pdf`](fig02_three_host_pipelines.pdf) | **Section 3: Cross-Host Design (3 Aspects)** | Visually contrasts how the exact same 5-stage interaction loop adapts across Blender Desktop, Unity Desktop, and Unity VR (Quest Pro / OpenXR). Pair with **Table 1** below. |
| **Fig. 3** | [`fig03_signal_chain_timing.pdf`](fig03_signal_chain_timing.pdf) | **Section 4: Multimodal Grounding & Concurrency** | Explains the 3-thread runtime concurrency model (`voice-poll`, `voice-stt`, `voice-edit`) that guarantees instant `"stop"` preemption, plus the temporal alignment window (`[-0.60 s, +0.20 s]`) for multi-deictic speech. |
| **Fig. 4** | [`fig04_pipeline_latency_telemetry.pdf`](fig04_pipeline_latency_telemetry.pdf) | **Section 5: System Performance & Latency** | Reports real end-to-end latency breakdown (`n = 44` completed spoken commands), tool-call scaling (`10.6 s/tool`, $r = 0.89$), and MCP tool distribution across `N = 63` logged sessions. |
| **Fig. 5** | [`fig05_gaze_calibration_ablation.pdf`](fig05_gaze_calibration_ablation.pdf) | **Section 5: Desktop Webcam Gaze Evaluation** | Presents a strictly leak-free LODO-CV ablation of Ridge-regression features and analytical head-yaw compensation on a real 24-dot run (`509` valid frames), 2D spatial residual vectors, and MediaPipe frame attrition. |
| **Fig. 6** | [`fig06_grounding_algorithm_and_mesh_benchmark.pdf`](fig06_grounding_algorithm_and_mesh_benchmark.pdf) | **Section 4 / 5: Grounding Algorithm & Raycast Verification** | Formally illustrates the 24-ray golden-angle patch, exact `is_clear()` disambiguation boundary in $(s_1, s_2)$ space, and the 24-ray Blender modified-mesh attribution benchmark (`8% → 100%`). |
| **Fig. 7** | [`fig07_engineering_scale_and_verification.pdf`](fig07_engineering_scale_and_verification.pdf) | **Section 3 / Appendix: Implementation & Reliability** | Documents engineering maturity: `22,470 LOC` across 6 subsystems and `2,196` automated tests across `52` modules running on macOS + Windows CI. |

---

## Detailed Explanation, Data Provenance & LaTeX Snippets

### Figure 1 — Unified System Architecture (`fig01_system_architecture.pdf`)
- **What it is for:** Gives reviewers an immediate systems-level blueprint of GazeVoice before diving into individual modalities. Highlights three architectural claims: (1) everything runs locally on `127.0.0.1` using Python's standard library with no external server, (2) one shared voice, deictic grounding, and dual-LLM pipeline drives all three hosts, and (3) each host attaches via a lightweight local bridge + MCP server with domain-specific extensions (zero-disk viewport Pictures in Blender, ML-Agents training in Unity Desktop, and Play-mode persistence in Unity VR).
- **Verified against:** `gazevoice/server/app.py`, `gazevoice/voice/wiring.py`, `blender_addon/gazevoice_bridge/protocol.py`, `gazevoice/unity_mcp.py`, `unity_package/Editor/GazeVoiceBridge.cs`, `unity_package/Editor/VR/GazeVoiceVR*.cs`.

```latex
\begin{figure*}[t]
  \centering
  \includegraphics[width=\textwidth]{figures/fig01_system_architecture.pdf}
  \caption{Unified GazeVoice system architecture. A zero-dependency local control plane (\texttt{127.0.0.1:8977}) and shared multimodal pipeline (local speech-to-text, deictic gaze grounding, and two-stage Refiner/Editor LLM loop) drive three 3D editing hosts: Blender Desktop (\texttt{:9876}/\texttt{:9877}), Unity Desktop (\texttt{:9878} with built-in stdio MCP and ML-Agents on \texttt{:5004}), and Unity VR on Meta Quest Pro over Windows OpenXR.}
  \label{fig:architecture}
\end{figure*}
```

---

### Figure 2 — Three-Host Pipeline Contrast (`fig02_three_host_pipelines.pdf`)
- **What it is for:** Directly illustrates the "three aspects" of the project — **Blender Desktop**, **Unity Desktop**, and **Unity VR** — showing how each stage (*Trigger → Gaze Sensing → Spatial Raycast → Execution/Feedback → Undo/Persistence*) is specialized for its environment rather than forcing one desktop interaction metaphor onto VR.
- **Verified against:** `gazevoice/voice/service.py`, `gazevoice/voice/gaze.py`, `blender_addon/gazevoice_bridge/`, `unity_package/Editor/GazeVoiceGaze.cs`, `unity_package/Editor/VR/GazeVoiceVR.cs`, `unity_package/Editor/VR/GazeVoiceVRKeep.cs`.

```latex
\begin{figure*}[t]
  \centering
  \includegraphics[width=\textwidth]{figures/fig02_three_host_pipelines.pdf}
  \caption{End-to-end interaction pipeline comparison across GazeVoice's three supported hosts: (a)~Blender Desktop, (b)~Unity Desktop, and (c)~Unity VR (Meta Quest Pro over OpenXR Link). All three share the same speech and LLM core while specializing input capture, gaze coordinate mapping, scene picking, visual feedback, and atomic Undo/persistence.}
  \label{fig:three-hosts}
\end{figure*}
```

#### Companion LaTeX Table (Table 1 — Three-Host Technical Matrix)
Use this `booktabs` table alongside Fig. 2 if you want compact exact specifications in the text:

```latex
\begin{table*}[t]
\centering
\caption{Technical comparison of GazeVoice's three 3D editing hosts.}
\label{tab:host-comparison}
\small
\begin{tabular}{@{}llll@{}}
\toprule
\textbf{Dimension} & \textbf{Blender Desktop (5.1+)} & \textbf{Unity Desktop (2022.3+ / 6)} & \textbf{Unity VR (Quest Pro / OpenXR)} \\
\midrule
PTT Trigger & Option+Space / Ctrl+Alt+Space & Option+Space / Ctrl+Alt+Space & Controller B / Y (\texttt{secondaryButton}) \\
Gaze Source & Webcam Ridge model; mouse fallback & SceneView mouse; shared webcam & OpenXR 45\,Hz eye ray; head fallback \\
Spatial Picking & 24-ray sunflower; obj. + vertex grp./mat. & 24-ray CPU M\"oller--Trumbore; obj. ID & Direct 3D ray votes; child part + submesh \\
Empty Placement & Forward ray $\cap$ $Z=0$ plane & Forward ray $\cap$ $Y=0$ plane & Upward-normal surface hit ($n_y \ge 0.7$) \\
Feedback / Clarify & Aqua bubble; 1--3 spoken marks & Aqua bubble; 1--3 speech or keys & Floating world-space HUD + 3D gaze dot \\
Execution Engine & Official MCP (\texttt{:9876}) + \texttt{bpy} & Built-in MCP + out-of-proc Roslyn C\# & Shared Unity MCP (blocks script reload) \\
Undo / Persistence & 1 Blender Undo step (\texttt{undo\_push}) & Collapsed Unity Undo across reloads & \texttt{GazeVoiceVRKeep} replays Play edits \\
Unique Extension & Zero-disk 512\,px RAM Pictures & Voice-driven ML-Agents (\texttt{:5004}) & Automatic OpenXR setup \& asset repair \\
\bottomrule
\end{tabular}
\end{table*}
```

---

### Figure 3 — Concurrent Three-Thread Signal Chain & Temporal Alignment (`fig03_signal_chain_timing.pdf`)
- **What it is for:** Demonstrates two critical real-time systems properties:
  1. **Interruptibility (Panel a):** Separating `voice-poll` (20 Hz), `voice-stt` (async), and `voice-edit` (serialized) ensures a spoken `"stop"` is transcribed and sends a `stream-json` control interrupt immediately even while a long multi-step edit is in flight, whereas `"undo"` and `"redo"` wait safely in `edit_q` so they never interleave mid-edit.
  2. **Temporal Speech–Gaze Alignment (Panel b):** Because speakers naturally fixate on an object *before* uttering a demonstrative (`"this"`, `"that"`, `"here"`, `"there"`), GazeVoice aligns each word's STT timestamp with a `[-0.60 s, +0.20 s]` gaze window (`BEFORE_WORD = 0.6`, `AFTER_WORD = 0.2`), enabling multi-deictic commands like *"Move this over there"* to ground two distinct 3D targets in one utterance.
- **Verified against:** Constants and loops in `gazevoice/voice/service.py` (`PREROLL=0.35`, `TAIL=0.15`, `POLL_SECONDS=0.05`) and `gazevoice/voice/gaze.py` (`BEFORE_WORD=0.6`, `AFTER_WORD=0.2`).

```latex
\begin{figure*}[t]
  \centering
  \includegraphics[width=\textwidth]{figures/fig03_signal_chain_timing.pdf}
  \caption{Runtime concurrency and multimodal temporal alignment. (a)~Three threads decouple host polling, asynchronous local transcription, and serialized editing so spoken \emph{``stop''} commands preempt running LLM turns immediately while \emph{``undo''}/\emph{``redo''} execute atomically. (b)~Audio capture uses a $-0.35\,\mathrm{s}$ pre-roll and $+0.15\,\mathrm{s}$ tail; each spoken deictic word aligns with a $[-0.60, +0.20]\,\mathrm{s}$ gaze window to ground multi-target commands.}
  \label{fig:signal-chain}
\end{figure*}
```

---

### Figure 4 — End-to-End Pipeline Latency & Tool Scaling Telemetry (`fig04_pipeline_latency_telemetry.pdf`)
- **What it is for:** Provides empirical systems evidence of *where time is actually spent* in an LLM-backed voice 3D editing pipeline.
- **Data provenance & methodological hygiene:**
  - Computed from all **63 real logged commands** in `~/Library/Application Support/GazeVoice/logs/commands/*/record.json` (Oct 19 – Nov 12, 2026): **55 spoken** (`46` done, `8` failed, `1` stopped) and **8 typed** (`8` done). Overall completion: **54/63 (85.7%)**, with **51** single-step Undo commits.
  - **Panel (a)** strictly filters to the **`n = 44` completed spoken commands that executed all three pipeline stages** (`stt`, `refine`, `edit`), excluding typed commands (which bypass STT and Refiner) and 2 `ignore` utterances. Both per-stage medians (stacked bars) and the true median + IQR of `total` latency (white diamond + text) are reported explicitly so the sum of medians is never conflated with the median of totals.
  - **Panel (b)** plots all **`n = 48` completed tool-using commands** (spoken + typed) and shows a strong linear scaling relationship between MCP tool invocations and Editor latency: **10.6 s/tool** (Pearson **$r = 0.89$**).
  - **Panel (c)** reports exact invocation counts of the top 10 MCP tools across all 63 sessions (`execute_blender_code`: 409, `execute_csharp`: 83, viewport/scene captures: 51 combined).
- **Exact numbers (Voice 3-stage, `n = 44`):**
  - *Exact Edits (`prompt ≤ 200 ch`, `n = 21`)*: STT **0.84 s**, Refiner **3.19 s**, Editor **13.25 s**, Total median **20.02 s** (IQR 13.84–33.21 s), median **1** tool call.
  - *Generative Builds (`prompt > 200 ch`, `n = 23`)*: STT **1.46 s**, Refiner **7.42 s**, Editor **83.17 s**, Total median **90.65 s** (IQR 44.04–238.94 s), median **8** tool calls.
  - *All Voice (`n = 44`)*: STT **1.16 s**, Refiner **5.53 s**, Editor **33.89 s**, Total median **42.01 s** (IQR 19.18–107.72 s).
  - *Unity Voice (`n = 8`)*: Total median **27.38 s** (IQR 20.52–48.32 s); *Blender Voice (`n = 36`)*: Total median **48.09 s** (IQR 19.18–161.92 s).
  - *Claude Opus 5.5 (`n = 27`)*: Total median **33.53 s** (4 tools med.); *DeepSeek Flash (`n = 13`)*: Total median **158.94 s** (12 tools med.).
  - *Failure breakdown (`8` failed)*: `5` DeepSeek Flash runs hitting an earlier 30-step turn cap, `1` Blender response timeout, and `2` intentional safety refusals by Claude Opus 5.5 (missing target selection / missing trained model).
- **Caveat to state in paper:** These logs capture interactive desktop development sessions (not controlled user-study trials); Unity VR headset latency will be reported separately with the user study.

```latex
\begin{figure*}[t]
  \centering
  \includegraphics[width=\textwidth]{figures/fig04_pipeline_latency_telemetry.pdf}
  \caption{Empirical execution telemetry from $N=63$ logged GazeVoice desktop sessions (55 spoken, 8 typed; 54 completed, 51 single-step Undo commits). (a)~Stage latency breakdown across the $n=44$ completed three-stage spoken commands: local STT takes $1.2\,\mathrm{s}$ median while multi-step MCP execution dominates end-to-end time (exact edits $20.0\,\mathrm{s}$ vs.\ generative builds $90.7\,\mathrm{s}$ median). (b)~Editor latency scales linearly with MCP tool invocations ($10.6\,\mathrm{s/tool}$, Pearson $r=0.89$, $n=48$). (c)~MCP tool usage distribution across Blender and Unity hosts.}
  \label{fig:latency}
\end{figure*}
```

---

### Figure 5 — Webcam Gaze Ridge-Regression Ablation & Spatial Residuals (`fig05_gaze_calibration_ablation.pdf`)
- **What it is for:** Provides a rigorous ML/vision ablation justifying GazeVoice's desktop webcam gaze design (why eyelid aperture and analytical head-yaw compensation are included, why head translation is excluded, and why webcam gaze requires probabilistic patch grounding rather than single-point cursor replacement).
- **Data provenance & zero-leakage evaluation:**
  - Evaluated directly with `gazevoice/gaze_model.py` on the real calibration log `~/Library/Application Support/GazeVoice/state/gaze-last-run.json` (Nov 13, 2026; 29.05 cm display, head distance median **27.9 cm** [27.1–30.0 cm], head yaw **−0.8° to +5.7°**).
  - Protocol: 24 interleaved screen dots — **16 training dots** (`326` valid frames) and **8 held-out check dots** (`183` valid frames). For every feature set, Ridge regularization $\alpha$ was selected **strictly via Leave-One-Dot-Out Cross-Validation (LODO-CV) on the 16 training dots only**, then fitted once on all 16 training dots and evaluated once on the 8 held-out dots (zero test-set leakage).
- **Exact held-out 8-dot numbers:**
  - *Center Baseline `(0.5, 0.5)`*: 2D median **30.00%**, p90 **42.43%**
  - *Iris Only (No Yaw)*: 2D **18.34%** ($|\Delta u|$ 14.06%, $|\Delta v|$ 10.35%, p90 41.02%)
  - *Iris Only + Yaw\** (auto-selected at runtime by `gaze_model.choose()`): 2D **17.77%** ($|\Delta u|$ 12.93%, $|\Delta v|$ 10.35%, p90 40.22%)
  - *Iris + Lids (No Yaw)*: 2D **17.13%** ($|\Delta u|$ 12.36%, $|\Delta v|$ 9.39%, p90 39.91%)
  - **Iris + Lids + Yaw**: **2D 16.02%** (−46.6% vs. baseline; $|\Delta u|$ 11.17%, $|\Delta v|$ 9.39%, p90 38.69%)
  - *Curved (Iris + Lids + interactions) + Yaw*: 2D **17.47%** ($|\Delta u|$ 10.96%, $|\Delta v|$ 10.02%, **lowest p90 36.01%**)
- **Frame attrition (Panel c):** Out of `720` frames captured during the 24 dots, `509` (**70.7%**) yielded valid face features, `106` (**14.7%**) had no face detected, `105` (**14.6%**) were filtered for blinks/eyes shut ($\text{eyeBlink} \ge 0.5$), and `0` (**0.0%**) had half-read or runtime errors.
- **Caveat to state in paper:** This ablation characterizes single-session laptop webcam gaze and directly motivates why GazeVoice combines probabilistic 24-ray patch voting on desktop and upgrades to native OpenXR eye tracking on Meta Quest Pro in VR.

```latex
\begin{figure*}[t]
  \centering
  \includegraphics[width=\textwidth]{figures/fig05_gaze_calibration_ablation.pdf}
  \caption{Desktop webcam gaze Ridge-regression ablation on a real 24-dot calibration run ($29.1\,\mathrm{cm}$ display, $509$ usable frames across 16 training and 8 held-out check dots). (a)~Held-out error with $\alpha$ selected strictly via leave-one-dot-out cross-validation on training dots only: combining eyelid aperture with analytical head-yaw compensation (\texttt{turn\_shift}) reduces 2D median error from $30.0\%$ (center baseline) and $18.3\%$ (iris only) to $16.0\%$ ($-46.6\%$), while quadratic terms minimize tail error ($\mathrm{p90}=36.0\%$). (b)~2D spatial residual vectors on the 8 held-out targets. (c)~MediaPipe frame attrition during the 720 calibration-dot frames ($0\%$ runtime errors).}
  \label{fig:gaze-ablation}
\end{figure*}
```

---

### Figure 6 — Grounding Geometry, Decision Boundary & Modified-Mesh Attribution (`fig06_grounding_algorithm_and_mesh_benchmark.pdf`)
- **What it is for:** Formalizes the mathematical core of GazeVoice's uncertainty-aware deictic grounding and validates a subtle 3D geometry bug fixed during engineering.
  - **Panel (a):** Exact 24-ray golden-angle sunflower spiral (`ray_points()` in `gazevoice/voice/gaze.py`), distributing raycast samples uniformly across the calibration-derived uncertainty ellipse $(r_u, r_v)$ with ray `#0` at the fixation median.
  - **Panel (b):** Exact decision regions of `is_clear()` in $(s_1, s_2)$ candidate vote-share space: multi-object auto-resolution requires $s_1 \ge 0.60 \land s_1 - s_2 \ge 0.25$; lone candidates against empty space resolve at $s_1 \ge 0.20$; all other feasible outcomes trigger numbered clarification (`1–3` viewport marks) rather than silently editing the wrong object.
  - **Panel (c):** Empirical 24-ray modified-mesh attribution benchmark from `docs/superpowers/specs/2026-11-06-gaze-spike.md` (Spike S4) on Blender Subdivision (10 rays), Mirror (7 rays), and Mirror+Subdivision (7 rays) meshes. Naive `obj.original.closest_point_on_mesh` fails on **22/24 rays (8.3% accuracy)** due to evaluated face renumbering; Cage BVH reaches **19/24 (79.2%)**; the adopted evaluated-mesh vertex-group lookup / reflected Cage BVH reaches **24/24 (100%)** at **0.01 ms** lookup cost.

```latex
\begin{figure*}[t]
  \centering
  \includegraphics[width=\textwidth]{figures/fig06_grounding_algorithm_and_mesh_benchmark.pdf}
  \caption{Probabilistic gaze grounding and modified-mesh attribution verification. (a)~Exact 24-ray golden-angle sunflower sampling (\texttt{ray\_points}) across a fixation uncertainty patch. (b)~Analytical decision boundary of \texttt{is\_clear} in top-1 ($s_1$) vs.\ runner-up ($s_2$) vote-share space separating automatic resolution from numbered clarification. (c)~Empirical 24-ray Blender modified-mesh attribution benchmark (Spike S4): evaluated-mesh group lookup and reflected cage BVH raise accuracy from $8\%$ (2/24) to $100\%$ (24/24).}
  \label{fig:grounding}
\end{figure*}
```

---

### Figure 7 — Software Engineering Scale & Automated Verification Coverage (`fig07_engineering_scale_and_verification.pdf`)
- **What it is for:** Quantifies implementation scope and engineering rigor (suitable for an Implementation section or Appendix). Explicitly note in the paper that automated CI regression tests verify protocol contracts, grounding logic, UI state, and cross-platform behavior without replacing real-hardware or human-participant validation.
- **Exact counts (static repository audit):**
  - **Production codebase:** **22,470 LOC** across 6 subsystems (Control Center/OS/ML-Agents core: 5,856; Voice/Grounding/Brains + prompts: 5,254; Component drivers: 3,469; Dashboard JS/CSS/HTML: 3,343; Unity & VR C# bridge: 2,892; Blender Bridge add-on: 1,656).
  - **Automated verification suite:** **2,196 test functions** across **52 test modules** running on macOS + Windows CI (Voice/Grounding/Pictures: 584 tests / 9 files; Dashboard/Server/OS: 479 / 18; Webcam Gaze: 478 / 6; Unity/VR/ML-Agents: 397 / 9; Blender Bridge/MCP: 183 / 5; Brains/API Providers: 75 / 5).

```latex
\begin{figure*}[t]
  \centering
  \includegraphics[width=\textwidth]{figures/fig07_engineering_scale_and_verification.pdf}
  \caption{Implementation scale and automated verification coverage of GazeVoice. (a)~Distribution of $22{,}470$ production lines of code across six Python, C\#, and web subsystems. (b)~Distribution of $2{,}196$ automated unit and integration tests across $52$ modules executed on macOS and Windows CI.}
  \label{fig:engineering-scale}
\end{figure*}
```

---

## Reproducing All Figures

### Static Architecture Diagrams & Offline Telemetry Charts (`fig01`–`fig07`)
Run both scripts with GazeVoice's gaze environment (no Blender, Unity, or camera required):

```bash
~/Library/"Application Support"/GazeVoice/venvs/gaze/bin/python3 docs/report_figures/scripts/generate_diagrams.py
~/Library/"Application Support"/GazeVoice/venvs/gaze/bin/python3 docs/report_figures/scripts/generate_charts.py
```

### Automated One-Command Live-Host A/B Benchmarks & Graphs (`fig08`–`fig11`)
On a PC with an isolated Unity project open (GazeVoice Bridge listening on `127.0.0.1:9878`), run one command to execute all paired A/B benchmarks (**Without vs. With Refiner**, **Roslyn `execute_csharp` vs. `write_script` Domain Reload**, and **Gaze-Grounded vs. Selection-Only Focus**) and automatically render LaTeX `.pdf`, `.png`, and `.svg` figures:

**Windows (PowerShell):**
```powershell
& "$env:LOCALAPPDATA\GazeVoice\venvs\gaze\Scripts\python.exe" docs/report_figures/benchmarks/run_live_ab_benchmarks.py --host unity
```

**macOS:**
```bash
~/Library/"Application Support"/GazeVoice/venvs/gaze/bin/python3 docs/report_figures/benchmarks/run_live_ab_benchmarks.py --host unity
```

See [`benchmarks/README.md`](benchmarks/README.md) for all flags (`--reps`, `--experiments`, `--backends`, `--plot-only`).
