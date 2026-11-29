# Live-Host A/B Engineering Benchmark Summary

- **Timestamp:** `20261129-141329`
- **Host / Unity:** `unity` · Unity `6000.4.5f1` · Bridge `0.3.5`
- **Brain:** `deepseek` (editor: `default`, refiner: `claude-haiku-5-5`)
- **Total logged trials:** `12`

### Experiment 1: 3D Asset Quality Assessment — Without vs. With Refiner (`fig08_ab_refiner.pdf`)

| Asset | Without Refiner Q (0–100) | With Refiner Q (0–100) | Delta | Parts (No -> With) | Triangles (No -> With) | Materials (No -> With) |
|---|---:|---:|---:|---:|---:|---:|
| Desk Lamp | 95.0 | 94.9 | -0.1 | 9 -> 6 | 2,272 -> 2,048 | 5 -> 3 |
| Wooden Table | 90.5 | 92.7 | +2.2 | 9 -> 7 | 108 -> 8,064 | 2 -> 1 |
| Cozy Armchair | 88.3 | 93.8 | +5.5 | 14 -> 13 | 924 -> 572 | 2 -> 2 |
| Vintage Street Lamp | 97.0 | 99.8 | +2.8 | 30 -> 8 | 3,944 -> 3,192 | 3 -> 6 |
| Bookshelf w/ Books | 92.7 | 98.9 | +6.2 | 83 -> 78 | 996 -> 1,224 | 12 -> 17 |
| Computer Desk | 84.6 | 84.6 | +0.0 | 15 -> 11 | 936 -> 888 | 7 -> 5 |
| **Overall Mean** | **91.3** | **94.1** | **+2.8** | — | — | — |

#### Five-Axis Quality Breakdown (Mean, 0–20 pts per Dimension)

| Quality Dimension | Without Refiner | With Refiner | Delta |
|---|---:|---:|---:|
| Geometry & Detail | 13.4 / 20 | 17.2 / 20 | +3.8 |
| Materials & PBR Craft | 19.3 / 20 | 18.2 / 20 | -1.1 |
| Hierarchy & Naming | 20.0 / 20 | 20.0 / 20 | +0.0 |
| Scale & Grounding | 20.0 / 20 | 20.0 / 20 | +0.0 |
| Functional Spec | 18.7 / 20 | 18.7 / 20 | +0.0 |

> **What this graph means:** Panel (a) compares the composite 0–100 Unity scene-graph quality score per spoken prompt (Geometry, PBR Materials, Hierarchy/Naming, Scale/Grounding, and Functional Spec — 20 pts each). Panel (b) isolates each axis gain ($+\Delta$), and Panel (c) contrasts median mesh parts, materials, PBR-tuned materials, and triangle counts against the Refiner's Stage-1 latency cost. See `docs/report_figures/benchmarks/GRAPH_GUIDE.md` for full rubric details.

#### Live Unity Studio Renders (`fig08b_refiner_visual_gallery.pdf`)

| Asset | Spoken Prompt | Without Refiner | With Refiner |
|---|---|---|---|
| Desk Lamp | `uh build a warm desk lamp` | `Q=95.0` ([PNG](renders/Q1_desk_lamp_rep1_without_refiner.png)) | `Q=94.9` ([PNG](renders/Q1_desk_lamp_rep1_with_refiner.png)) |
| Wooden Table | `make a wooden dining table` | `Q=90.5` ([PNG](renders/Q2_wooden_table_rep1_without_refiner.png)) | `Q=92.7` ([PNG](renders/Q2_wooden_table_rep1_with_refiner.png)) |
| Cozy Armchair | `create a cozy wooden chair with a cushion` | `Q=88.3` ([PNG](renders/Q3_armchair_rep1_without_refiner.png)) | `Q=93.8` ([PNG](renders/Q3_armchair_rep1_with_refiner.png)) |
| Vintage Street Lamp | `build a vintage street lamp` | `Q=97.0` ([PNG](renders/Q4_street_lamp_rep1_without_refiner.png)) | `Q=99.8` ([PNG](renders/Q4_street_lamp_rep1_with_refiner.png)) |
| Bookshelf w/ Books | `make a wooden bookshelf with books on it` | `Q=92.7` ([PNG](renders/Q5_bookshelf_rep1_without_refiner.png)) | `Q=98.9` ([PNG](renders/Q5_bookshelf_rep1_with_refiner.png)) |
| Computer Desk | `set up a small computer desk with a monitor and keyboard` | `Q=84.6` ([PNG](renders/Q6_workstation_rep1_without_refiner.png)) | `Q=84.6` ([PNG](renders/Q6_workstation_rep1_with_refiner.png)) |

