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
1. **Experiment 1 — Without Refiner vs. With Refiner (`fig08_ab_refiner.pdf`):**
   - Runs 12 standardized spoken-style tasks (6 disfluent/self-corrected exact edits, 3 STT jargon tasks like *"rigid body"* / *"collide her"*, and 3 generative builds) × 2 conditions × `--reps` (default 2 = 48 paired trials).
   - Creates a fresh isolated scene (`__GazeVoiceBenchRoot__`) and fresh Editor session before every trial, verifies Transform/Color/Components/Build-Richness/Undo **programmatically**, and cleans up automatically.
2. **Experiment 2 — Out-of-Process Roslyn `execute_csharp` vs. `write_script` Domain Reload (`fig09_ab_csharp_vs_reload.pdf`):**
   - **Zero LLM tokens spent.** Runs 5 sequential Unity scene edits (`create`, `scale`, `rotate`, `color`, `move`) × `--csharp-reps` (default 5) via direct Roslyn execution vs. script-file compilation + full Unity domain reload, and deletes its temporary probe script afterward.
3. **Experiment 3 — Gaze-Grounded Focus vs. Selection-Only vs. Ungrounded Guard (`fig10_ab_focus_grounding.pdf`):**
   - Spawns 3 identically named `Pillar` objects with the *wrong* one stale-selected, and compares Selection-Only vs. Gaze-Grounded (target ID + empty-space `Y=0` placement) vs. Ungrounded Safety Refusal.
4. **Optional Experiment 4 — Multi-Backend Pareto Comparison (`fig11_ab_backends.pdf`):**
   - Add `--backends claude,deepseek` (or `claude,codex`) to benchmark multiple configured LLM backends on the same tasks.

## Useful Flags
```bash
# Quick 1-rep smoke run (~5–8 minutes)
python docs/report_figures/benchmarks/run_live_ab_benchmarks.py --reps 1 --csharp-reps 3

# Only run the zero-token C# vs. Domain Reload benchmark (~2 minutes)
python docs/report_figures/benchmarks/run_live_ab_benchmarks.py --experiments csharp --csharp-reps 5

# Compare multiple backends too
python docs/report_figures/benchmarks/run_live_ab_benchmarks.py --backends claude,deepseek

# Re-plot LaTeX figures later from saved results without re-running Unity
python docs/report_figures/benchmarks/run_live_ab_benchmarks.py --plot-only docs/report_figures/live_ab_outputs/<timestamp>/ab_results.json
```

## Outputs
Every run writes a self-contained folder `docs/report_figures/live_ab_outputs/<timestamp>/`:
- `trials.jsonl` (appended live after every single trial — crash-safe)
- `ab_results.json` & `ab_trials.csv` (raw reproducible data)
- `fig08_ab_refiner.{pdf,png,svg}`
- `fig09_ab_csharp_vs_reload.{pdf,png,svg}`
- `fig10_ab_focus_grounding.{pdf,png,svg}`
- `fig11_ab_backends.{pdf,png,svg}` *(when `--backends` is passed)*
- `ab_summary.md` (exact pass rates, medians, speedups, and Markdown tables)
