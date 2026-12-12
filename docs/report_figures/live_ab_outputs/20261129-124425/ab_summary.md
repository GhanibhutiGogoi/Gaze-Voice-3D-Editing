# Live-Host A/B Engineering Benchmark Summary

- **Timestamp:** `20261129-124425`
- **Host / Unity:** `unity` · Unity `6000.4.5f1` · Bridge `0.3.5`
- **Brain:** `deepseek` (editor: `default`, refiner: `claude-haiku-5-5`)
- **Total logged trials:** `120`

### Experiment 1: Without Refiner vs. With Refiner (`fig08_ab_refiner.pdf`)

| Category | Without Refiner Pass | With Refiner Pass | Delta |
|---|---:|---:|---:|
| Disfluent Edits | 100.0% (12/12) | 100.0% (12/12) | +0.0 pp |
| 3D Jargon Fixes | 100.0% (6/6) | 100.0% (6/6) | +0.0 pp |
| Generative Builds | 100.0% (6/6) | 100.0% (6/6) | +0.0 pp |
| Overall | 100.0% (24/24) | 100.0% (24/24) | +0.0 pp |

### Experiment 2: Out-of-Process Roslyn `execute_csharp` vs. `write_script` Domain Reload (`fig09_ab_csharp_vs_reload.pdf`)

- **`execute_csharp` median:** 2.47 s (p95: 3.49 s, n=25)
- **`write_script` + domain reload median:** 7.51 s (p95: 8.46 s, n=25)
- **Speedup:** **3.0x** per scene edit.

> **What this graph means:** Panel (a) shows per-edit live Unity execution time with zero LLM calls: GazeVoice's out-of-process Roslyn compilation avoids Unity's full C# assembly recompile and AppDomain reload. Panel (b) shows how this saving compounds over a 5-edit session (median line + 25th–75th percentile IQR band).

### Experiment 3: Gaze Focus Grounding on Duplicate-Name Clutter (`fig10_ab_focus_grounding.pdf`)

| Condition | n | Correct / Safe Outcome | Silent Wrong-Object Edit |
|---|---:|---:|---:|
| Selection Only (Stale Focus) | 10 | 0.0% | 80.0% |
| Gaze-Grounded (ID + Coords) | 10 | 100.0% | 0.0% |
| No Gaze / Empty (Safety Guard) | 2 | 100.0% | 0.0% |

> **What this graph means:** On a scene with three identically named `Pillar` objects where the wrong pillar is stale-selected, `Selection Only` silently corrupts the wrong object (red cross-hatched share). Passing GazeVoice's Unity instance ID and $Y=0$ empty-space placement point eliminates wrong-object edits (`Gaze-Grounded`), while `No Gaze / Empty` confirms the editor safely refuses ambiguous deictic commands instead of guessing.

