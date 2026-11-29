# Automated One-Command Live-Host A/B Benchmarks

Run controlled engineering A/B experiments **with zero human clicks** on your Unity PC (Windows or macOS) and automatically generate matching LaTeX-ready `.pdf`, `.png`, and `.svg` figures plus a Markdown summary table.

## Prerequisites (30 seconds)
1. Open Unity on a **disposable / isolated project** that has the GazeVoice Bridge package installed (listening on `127.0.0.1:9878`).
2. Make sure GazeVoice's brain login (`claude`, `codex`, or a configured API provider) works on that PC, and `matplotlib` + `numpy` are available in the Python you invoke (e.g., GazeVoice's gaze venv Python or `pip install matplotlib numpy`).

## Run Everything with One Command

### Windows (PowerShell)
```powershell
python docs/report_figures/benchmarks/run_live_ab_benchmarks.py --host unity
```
*(Or using GazeVoice's gaze venv Python that already has `matplotlib` + `numpy`:)*
```powershell
& "$env:LOCALAPPDATA\GazeVoice\venvs\gaze\Scripts\python.exe" docs/report_figures/benchmarks/run_live_ab_benchmarks.py --host unity
```

### macOS
```bash
~/Library/"Application Support"/GazeVoice/venvs/gaze/bin/python3 docs/report_figures/benchmarks/run_live_ab_benchmarks.py --host unity
```

## What That Single Command Automatically Does
1. **Experiment 1 — Without Refiner vs. With Refiner Quality Assessment (`fig08_ab_refiner.pdf` + `fig08b_refiner_visual_gallery.pdf`):**
   - Runs 6 diverse 3D asset build prompts (*Desk Lamp, Wooden Table, Cozy Armchair, Vintage Street Lamp, Bookshelf w/ Books, Computer Desk*) × 2 conditions × `--reps` (default 2).
   - Creates a fresh isolated scene, fresh Refiner session, and fresh Editor session for every trial (zero cross-trial leakage).
   - Evaluates each generated Unity asset on an **objective 0–100 5-axis quality rubric** (Geometry & Detail, Materials & PBR Craft, Hierarchy & Naming, Scale & Grounding, Functional Spec) directly from Unity's scene graph.
   - Captures an auto-framed `960×720` 3/4 studio PNG render directly from Unity (`renders/<task>_rep<r>_<cond>.png`) before tearing down the scene, and composes a side-by-side visual comparison gallery (`fig08b_refiner_visual_gallery.pdf`).
2. **Experiment 2 — Out-of-Process Roslyn `execute_csharp` vs. `write_script` Domain Reload (`fig09_ab_csharp_vs_reload.pdf`):**
   - **Zero LLM tokens spent.** Runs 5 sequential Unity scene edits (`create`, `scale`, `rotate`, `color`, `move`) × `--csharp-reps` (default 5) via direct Roslyn execution vs. script-file compilation + full Unity domain reload, and deletes its temporary probe script afterward.
3. **Experiment 3 — Gaze-Grounded Focus vs. Selection-Only vs. Ungrounded Guard (`fig10_ab_focus_grounding.pdf`):**
   - Spawns 3 identically named `Pillar` objects with the *wrong* one stale-selected, and compares Selection-Only vs. Gaze-Grounded (target ID + empty-space `Y=0` placement) vs. Ungrounded Safety Refusal.
4. **Optional Experiment 4 — Multi-Backend Pareto Comparison (`fig11_ab_backends.pdf`):**
   - Add `--backends claude,deepseek` (or `claude,codex`) to benchmark multiple configured LLM backends on the same tasks.

For a full panel-by-panel explanation of what each graph means and ready-to-use LaTeX captions, see [**`GRAPH_GUIDE.md`**](GRAPH_GUIDE.md).

## Useful Flags
```bash
# Run just the Refiner 3D Asset Quality Assessment + Unity studio renders (1 rep = 12 builds)
python docs/report_figures/benchmarks/run_live_ab_benchmarks.py --host unity --experiments refiner --reps 1

# Quick 1-rep full smoke run
python docs/report_figures/benchmarks/run_live_ab_benchmarks.py --reps 1 --csharp-reps 3

# Only run the zero-token C# vs. Domain Reload benchmark (~2 minutes)
python docs/report_figures/benchmarks/run_live_ab_benchmarks.py --experiments csharp --csharp-reps 5

# Resume an interrupted run without re-running completed trials
python docs/report_figures/benchmarks/run_live_ab_benchmarks.py --host unity --resume docs/report_figures/live_ab_outputs/<timestamp>

# Compare multiple backends too
python docs/report_figures/benchmarks/run_live_ab_benchmarks.py --backends claude,deepseek

# Re-plot LaTeX figures later from saved results without re-running Unity
python docs/report_figures/benchmarks/run_live_ab_benchmarks.py --plot-only docs/report_figures/live_ab_outputs/<timestamp>/ab_results.json
```

## Outputs
Every run writes a self-contained folder `docs/report_figures/live_ab_outputs/<timestamp>/`:
- `trials.jsonl` (appended live after every single trial — crash-safe and resumable via `--resume`)
- `ab_results.json` & `ab_trials.csv` (raw reproducible data + flattened quality dimensions)
- `renders/` (auto-framed `960×720` live Unity 3/4 studio PNGs for every `without_refiner` / `with_refiner` build)
- `fig08_ab_refiner.{pdf,png,svg}` (5-axis 3D asset quality assessment charts)
- `fig08b_refiner_visual_gallery.{pdf,png,svg}` (side-by-side live Unity visual render comparison plate)
- `fig09_ab_csharp_vs_reload.{pdf,png,svg}`
- `fig10_ab_focus_grounding.{pdf,png,svg}`
- `fig11_ab_backends.{pdf,png,svg}` *(when `--backends` is passed)*
- `ab_summary.md` (exact quality scores, medians, speedups, Markdown tables, and interpretations)
