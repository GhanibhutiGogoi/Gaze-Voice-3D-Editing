# GazeVoice 5-Room Courtyard Study Project (`unity_study_project`)

This is the canonical **Unity 6 (`6000.7.1f1`, URP `17.7.0`)** experiment environment for the **GazeVoice Between-Subjects 2D vs. 3D Editing Study** (`N = 24`, `n = 12` per group). The **GazeVoice Bridge** package (`Packages/com.gazevoice.bridge`) and **OpenXR / XR Interaction Toolkit** are pre-installed and ready for both **2D Desktop** (`test-2d`) and **3D VR** (`test-3d`) testing.

## 5-Room Courtyard Pavilion Layout

All rooms open onto a sunlit central courtyard featuring a cedar pergola, reflecting pool, planters, bollard lights, and a rolling outdoor meadow framed by perimeter trees.

| Room | Task ID | Purpose | Key Target Objects |
| --- | --- | --- | --- |
| **W0 (South)** | `W0` | Welcome & Warm-Up (Not Scored) | `Practice_Pedestal`, `Practice_Sphere`, `Practice_Sculpture`, `Practice_Bowl`, `Sign_W0_Welcome`, `Sign_W0_Task` |
| **T1 (SW)** | `T1` | Rotate & Resize Only the Middle Vase | `Credenza`, `Vase_Left`, `Vase_Middle` (twin-handle porcelain), `Vase_Right`, `Sign_T1_Instructions` |
| **T2 (NW)** | `T2` | Recolor Modular Sofa Cushions & Frame | `ModularSofa` (`Sofa_Frame`, `Sofa_Cushion_Left`, `Sofa_Cushion_Middle`, `Sofa_Cushion_Right`), `Sign_T2_Instructions` |
| **T3 (NE)** | `T3` | Move Both Beige Chairs to Coffee Table | `CoffeeTable`, `LivingRug`, `Chair_Beige_1`, `Chair_Blue_1`, `Chair_Beige_2`, `Chair_Blue_2`, `Sign_T3_Instructions` |
| **T4 (SE)** | `T4` | Create & Place a Modern Desk Lamp | `StudyDesk` (props on left; empty right corner ready for lamp), `Desk_Chair`, `Sign_T4_Instructions` |

## Scenes

- `Assets/Scenes/GazeVoice VR.unity` — Active experiment scene (build index `0`).
- `Assets/Scenes/StudyExperiment_Pristine.unity` — Clean immutable snapshot used to reset the scene between participants.

## Running the Study

### 1. Open in Unity
1. Open **Unity Hub** → **Add** → select `unity_study_project/` (Unity `6000.7.1f1`).
2. Open `Assets/Scenes/GazeVoice VR.unity`.
3. In the Unity menu bar, **`GazeVoice Study`** provides quick utilities:
   - **Focus Room W0 / T1 / T2 / T3 / T4 / Courtyard Overview** — jump the SceneView camera straight to any room.
   - **Toggle Ceilings (2D Top-Down View)** — hide/show `Architecture/Ceilings` for unobstructed top-down inspection.
   - **Reset Scene to Initial Study State** — restore `GazeVoice VR.unity` from `StudyExperiment_Pristine.unity` between participants.
   - **Rebuild Experiment Scene** — regenerate geometry, lighting, materials, and post-processing from `Assets/StudyScene/Editor/StudySceneBuilder.cs`.

### 2. Run with GazeVoice
- **Group A — 2D Desktop (`test-2d`):** launch GazeVoice in 2D testing mode, select `unity_study_project`, use SceneView mouse gaze + hold `⌥ Space` (or `Ctrl+Alt+Space` on Windows) to speak.
- **Group B — 3D VR (`test-3d`):** launch GazeVoice in 3D testing mode (on Windows with Meta Quest Link / OpenXR), press **Play** in Unity, and hold **B or Y** on a controller to speak. Edits persist automatically after leaving Play mode.
- **Desktop Play-Mode Navigation (`StudyDesktopWalk`):** when no headset is active, use `WASD`/Arrows to walk, right-mouse-drag to look, and keys **`0`–`4`** to jump smoothly between rooms. It automatically yields to OpenXR when a headset is active.

## Regenerating Procedural Assets

- **3D Meshes (`.obj`):** `tools/generate_study_meshes.py` → `Assets/StudyScene/Models/` (`isReadable = true` enforced by `StudyTextureImporter.cs` for GazeVoice CPU triangle picking).
- **PBR Textures, Art Canvases & Signs (`.png`):** `tools/generate_study_textures.py` → `Assets/StudyScene/Textures/` and `Assets/StudyScene/Textures/Signs/` (`npotScale = None` enforced for exact `1600×1000` sign aspect ratio).
