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

### Experiment 3: Gaze Focus Grounding on Duplicate-Name Clutter (`fig10_ab_focus_grounding.pdf`)

| Condition | n | Correct / Safe Outcome | Silent Wrong-Object Edit |
|---|---:|---:|---:|
| Selection Only (Stale Focus) | 10 | 0.0% | 80.0% |
| Gaze-Grounded (ID + Coords) | 10 | 100.0% | 0.0% |
| No Gaze / Empty (Safety Guard) | 2 | 100.0% | 0.0% |

