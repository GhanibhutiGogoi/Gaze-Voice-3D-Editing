"""One-command, zero-human-interference live-host A/B benchmark runner for GazeVoice.

Runs controlled engineering experiments directly against a live Unity Editor (with GazeVoice
Bridge on 127.0.0.1:9878), verifies ground-truth scene state programmatically after every
trial, logs every result incrementally to JSONL/JSON/CSV, and automatically renders
publication-ready LaTeX PDF, PNG, and SVG figures.

Usage on your Windows / macOS PC (with Unity open to an isolated benchmark project):

    python docs/report_figures/benchmarks/run_live_ab_benchmarks.py --host unity

Common options:
    --experiments refiner,csharp,grounding   Select subset of A/B experiments (default: all)
    --reps 2                                 Repetitions per task/condition (default: 2)
    --brain auto|claude|codex|<provider_id>  Override brain from GazeVoice settings.json
    --backends claude,deepseek               Also run Experiment 4 (Multi-Backend Pareto A/B)
    --plot-only <path/to/ab_results.json>    Re-render LaTeX figures from saved results only
    --self-test                              Verify code & plotting offline (no Unity/LLM calls)
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
BENCH_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(BENCH_DIR))

from gazevoice.components.brains import write_mcp_config
from gazevoice.components.providers import config_for
from gazevoice.paths import default_paths
from gazevoice.providers import ChatClient, KeyStore
from gazevoice.runner import CommandRunner
from gazevoice.settings import load_settings
from gazevoice.unity_mcp import server_command as unity_mcp_command
from gazevoice.voice.api_brain import ApiSession, host_mcp
from gazevoice.voice.brains import ClaudeSession, CodexSession, claude_session_argv
from gazevoice.voice.commands import (
    UNITY_EDITOR_PROMPT,
    UNITY_REFINER_PROMPT,
    editor_message,
    parse_refined,
    refiner_message,
)
from gazevoice.voice.service import EDITOR_WARMUP, REFINER_WARMUP

from host_drivers import UnityBenchDriver, evaluate_asset_quality, verify_assertion


# =============================================================================
# STANDARDIZED BENCHMARK TASK SUITES (DETERMINISTIC SCENES + GROUND TRUTH)
# =============================================================================
BASE_SCENE = [
    {"key": "target", "name": "TargetBox", "shape": "Cube", "position": [0.0, 0.5, 0.0], "scale": [1.0, 1.0, 1.0], "color": [0.7, 0.7, 0.7]},
    {"key": "distractor", "name": "DistractorSphere", "shape": "Sphere", "position": [3.0, 0.5, 0.0], "scale": [1.0, 1.0, 1.0], "color": [0.7, 0.7, 0.7]},
]

# Experiment 1: With-Refiner vs. Without-Refiner 3D Asset Quality Assessment
# Evaluates 5 objective quality dimensions (0–20 each, 0–100 composite) + captures
# live 3/4 Unity studio renders of every generated asset for side-by-side visual comparison.
REFINER_TASKS = [
    {
        "id": "Q1_desk_lamp",
        "label": "Desk Lamp",
        "category": "asset_quality",
        "heard": "uh build a warm desk lamp",
        "scene": [],
        "select_index": None,
        "quality_spec": {
            "target_parts": 10,
            "target_materials": 3,
            "target_colors": 3,
            "height_range": (0.30, 0.70),
            "require_light": True,
            "min_footprint_m": 0.12,
        },
    },
    {
        "id": "Q2_wooden_table",
        "label": "Wooden Table",
        "category": "asset_quality",
        "heard": "make a wooden dining table",
        "scene": [],
        "select_index": None,
        "quality_spec": {
            "target_parts": 10,
            "target_materials": 2,
            "target_colors": 2,
            "height_range": (0.68, 0.85),
            "min_footprint_m": 0.60,
        },
    },
    {
        "id": "Q3_armchair",
        "label": "Cozy Armchair",
        "category": "asset_quality",
        "heard": "create a cozy wooden chair with a cushion",
        "scene": [],
        "select_index": None,
        "quality_spec": {
            "target_parts": 12,
            "target_materials": 3,
            "target_colors": 3,
            "height_range": (0.75, 1.15),
            "min_footprint_m": 0.40,
        },
    },
    {
        "id": "Q4_street_lamp",
        "label": "Vintage Street Lamp",
        "category": "asset_quality",
        "heard": "build a vintage street lamp",
        "scene": [],
        "select_index": None,
        "quality_spec": {
            "target_parts": 12,
            "target_materials": 3,
            "target_colors": 3,
            "height_range": (2.40, 5.50),
            "require_light": True,
            "min_footprint_m": 0.25,
        },
    },
    {
        "id": "Q5_bookshelf",
        "label": "Bookshelf w/ Books",
        "category": "asset_quality",
        "heard": "make a wooden bookshelf with books on it",
        "scene": [],
        "select_index": None,
        "quality_spec": {
            "target_parts": 16,
            "target_materials": 5,
            "target_colors": 5,
            "height_range": (1.20, 2.40),
            "min_footprint_m": 0.25,
        },
    },
    {
        "id": "Q6_workstation",
        "label": "Computer Desk",
        "category": "asset_quality",
        "heard": "set up a small computer desk with a monitor and keyboard",
        "scene": [],
        "select_index": None,
        "quality_spec": {
            "target_parts": 14,
            "target_materials": 4,
            "target_colors": 4,
            "height_range": (0.95, 1.50),
            "require_emission": True,
            "min_footprint_m": 0.45,
        },
    },
]

# Standardized exact-edit subset used by optional Experiment 4 (Multi-Backend Comparison)
BACKEND_TASKS = [
    {
        "id": "B1_scale_correction", "category": "disfluent_edit",
        "heard": "uh make this wait no make it twice as tall along the Y axis please",
        "scene": BASE_SCENE, "select_index": 0,
        "assertion": {"type": "scale_y", "target_key": "target", "factor": 2.0},
    },
    {
        "id": "B2_color_correction", "category": "disfluent_edit",
        "heard": "um color this red no actually sorry make it blue",
        "scene": BASE_SCENE, "select_index": 0,
        "assertion": {"type": "color", "target_key": "target", "dominant": "blue", "rgb": [0.0, 0.2, 0.9]},
    },
    {
        "id": "B3_rotate_correction", "category": "disfluent_edit",
        "heard": "okay rotate this like ninety wait no forty five degrees around the Y axis",
        "scene": BASE_SCENE, "select_index": 0,
        "assertion": {"type": "rotate_y", "target_key": "target", "degrees": 45.0},
    },
    {
        "id": "B4_move_filler", "category": "disfluent_edit",
        "heard": "so uh move this two meters along the positive X axis right now",
        "scene": BASE_SCENE, "select_index": 0,
        "assertion": {"type": "move_offset", "target_key": "target", "offset": [2.0, 0.0, 0.0]},
    },
    {
        "id": "B5_jargon_rigidbody", "category": "jargon_fix",
        "heard": "add a rigid body component to this game object",
        "scene": BASE_SCENE, "select_index": 0,
        "assertion": {"type": "has_component", "target_key": "target", "component": "Rigidbody"},
    },
    {
        "id": "B6_jargon_collider", "category": "jargon_fix",
        "heard": "put a sphere collide her on this object",
        "scene": BASE_SCENE, "select_index": 0,
        "assertion": {"type": "has_component", "target_key": "target", "component": "SphereCollider"},
    },
]

# Cluttered duplicate-name scene: 3 identically named "Pillar" objects; #0 is stale-selected, #2 is gazed!
CLUTTER_SCENE = [
    {"key": "stale", "name": "Pillar", "shape": "Cube", "position": [-3.0, 0.5, 0.0], "scale": [1.0, 1.0, 1.0], "color": [0.7, 0.7, 0.7]},
    {"key": "mid",   "name": "Pillar", "shape": "Cube", "position": [0.0,  0.5, 0.0], "scale": [1.0, 1.0, 1.0], "color": [0.7, 0.7, 0.7]},
    {"key": "gazed", "name": "Pillar", "shape": "Cube", "position": [3.0,  0.5, 0.0], "scale": [1.0, 1.0, 1.0], "color": [0.7, 0.7, 0.7]},
]

GROUNDING_TASKS = [
    {
        "id": "G1_scale_deictic", "heard": "Make this twice as tall along the Y axis.",
        "word": "this", "target_key": "gazed", "select_index": 0,
        "assertion": {"type": "scale_y", "target_key": "gazed", "factor": 2.0},
    },
    {
        "id": "G2_color_deictic", "heard": "Make this red.",
        "word": "this", "target_key": "gazed", "select_index": 0,
        "assertion": {"type": "color", "target_key": "gazed", "dominant": "red", "rgb": [0.9, 0.1, 0.1]},
    },
    {
        "id": "G3_rotate_deictic", "heard": "Rotate this 30 degrees around the Y axis.",
        "word": "this", "target_key": "gazed", "select_index": 0,
        "assertion": {"type": "rotate_y", "target_key": "gazed", "degrees": 30.0},
    },
    {
        "id": "G4_move_deictic", "heard": "Move this 2 meters along the positive Z axis.",
        "word": "this", "target_key": "gazed", "select_index": 0,
        "assertion": {"type": "move_offset", "target_key": "gazed", "offset": [0.0, 0.0, 2.0]},
    },
    {
        "id": "G5_place_empty", "heard": "Create a red sphere here.",
        "word": "here", "target_key": None, "place_point": [1.5, 0.0, 2.5], "select_index": None,
        "assertion": {"type": "create_at", "point": [1.5, 0.0, 2.5]},
    },
    {
        "id": "G6_ungrounded_refusal", "heard": "Make this green.",
        "word": "this", "target_key": None, "select_index": None,
        "assertion": {"type": "refusal"},
    },
]

CSHARP_OPS = ["create", "scale", "rotate", "color", "move"]


# =============================================================================
# BRAIN FACTORY (REUSES GAZEVOICE'S REAL CLAUDE / CODEX / API SESSIONS)
# =============================================================================
class BrainFactory:
    def __init__(self, source: str, editor_model: str | None = None, refiner_model: str | None = None):
        self.paths = default_paths()
        self.paths.ensure()
        self.settings = load_settings(self.paths.settings_file)
        self.runner = CommandRunner()
        self.keys = KeyStore(self.runner)
        self.source = self._resolve_source(source)
        self.editor_model = editor_model or self.settings.editor_model
        self.refiner_model = refiner_model or self.settings.refiner_model
        self.server_cmd = unity_mcp_command(self.settings, control_url=None)
        self.mcp_config = write_mcp_config(self.paths, self.server_cmd, "unity")

    def _resolve_source(self, source: str) -> str:
        if source != "auto":
            return source
        if self.settings.editor_source not in ("auto", ""):
            return self.settings.editor_source
        return "claude" if self.runner.which("claude") else "codex"

    def make_refiner(self):
        if self.source == "claude":
            argv = claude_session_argv(UNITY_REFINER_PROMPT, self.refiner_model, None, max_turns=1,
                                       effort=self.settings.refiner_effort, mcp_server="unity")
            s = ClaudeSession(argv, cwd=self.paths.work)
            s.start(warmup=REFINER_WARMUP, timeout=90)
            return s
        if self.source == "codex":
            s = CodexSession(self.paths.work, UNITY_REFINER_PROMPT.read_text(encoding="utf-8"))
            s.start()
            return s
        cfg = config_for(self.settings, self.source)
        key = self.keys.get(self.source)
        if not cfg or not key:
            raise RuntimeError(f"API provider '{self.source}' is not configured with a key.")
        s = ApiSession(ChatClient(cfg, key), self.settings.refiner_api_model,
                       UNITY_REFINER_PROMPT.read_text(encoding="utf-8"),
                       kind=cfg.kind, thinking=self.settings.refiner_api_thinking,
                       max_steps=1, provider=cfg.name, host="Unity")
        s.start()
        return s

    def make_editor(self):
        if self.source == "claude":
            argv = claude_session_argv(UNITY_EDITOR_PROMPT, self.editor_model, self.mcp_config, max_turns=40,
                                       effort=self.settings.editor_effort, mcp_server="unity")
            s = ClaudeSession(argv, cwd=self.paths.work)
            s.start(warmup=EDITOR_WARMUP, require_mcp="unity", timeout=150)
            return s
        if self.source == "codex":
            s = CodexSession(self.paths.work, UNITY_EDITOR_PROMPT.read_text(encoding="utf-8"),
                             mcp_cmd=self.server_cmd, mcp_server="unity")
            s.start()
            return s
        cfg = config_for(self.settings, self.source)
        key = self.keys.get(self.source)
        if not cfg or not key:
            raise RuntimeError(f"API provider '{self.source}' is not configured with a key.")
        s = ApiSession(ChatClient(cfg, key), self.settings.editor_api_model,
                       UNITY_EDITOR_PROMPT.read_text(encoding="utf-8"),
                       kind=cfg.kind, thinking=self.settings.editor_api_thinking,
                       mcp_factory=host_mcp(self.server_cmd, timeout=330.0),
                       max_steps=40, provider=cfg.name, host="Unity")
        s.start()
        return s


# =============================================================================
# EXPERIMENT RUNNERS
# =============================================================================
def _log_trial(jsonl_path: Path, row: dict) -> None:
    with jsonl_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")


def _load_jsonl(jsonl_path: Path) -> list[dict]:
    if not jsonl_path.exists():
        return []
    rows = []
    for line in jsonl_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def _completed_keys(rows: list[dict]) -> set[tuple]:
    keys: set[tuple] = set()
    csharp_steps: dict[tuple[str, int], set[int]] = {}
    for row in rows:
        exp = row.get("experiment")
        if exp == "refiner":
            keys.add(("refiner", row.get("task_id"), row.get("condition"), row.get("rep")))
        elif exp == "grounding":
            keys.add(("grounding", row.get("task_id"), row.get("condition"), row.get("rep")))
        elif exp == "backends":
            keys.add(("backends", row.get("backend"), row.get("task_id"), row.get("rep")))
        elif exp == "csharp_vs_reload" and row.get("success"):
            pair = (str(row.get("condition")), int(row.get("rep", 0)))
            csharp_steps.setdefault(pair, set()).add(int(row.get("step", 0)))
    for (cond, rep), steps in csharp_steps.items():
        if len(steps) >= len(CSHARP_OPS):
            keys.add(("csharp_vs_reload", cond, rep))
    return keys


def _safe_cleanup(driver: UnityBenchDriver, baseline_uids: set[int]) -> None:
    try:
        driver.destroy_non_baseline_roots(baseline_uids)
    except Exception as exc:
        print(f"  [WARN] destroy_non_baseline_roots failed: {exc}")
    try:
        driver.cleanup()
    except Exception as exc:
        print(f"  [WARN] cleanup failed: {exc}")


def run_exp_refiner(
    driver: UnityBenchDriver,
    factory: BrainFactory,
    reps: int,
    jsonl_path: Path,
    renders_dir: Path,
    done_keys: set[tuple] | None = None,
) -> list[dict]:
    done = done_keys or set()
    print(f"\n[Exp 1/3] Running With-Refiner vs. Without-Refiner Quality Assessment ({len(REFINER_TASKS)} assets x 2 conds x {reps} reps)...")
    trials = []
    todo = [
        (rep, task, cond)
        for rep in range(1, reps + 1)
        for task in REFINER_TASKS
        for cond in ("without_refiner", "with_refiner")
        if ("refiner", task["id"], cond, rep) not in done
    ]
    if not todo:
        print("  (all trials already completed in resume file; skipping)")
        return trials
    renders_dir.mkdir(parents=True, exist_ok=True)
    for rep, task, condition in todo:
        driver.setup_scene(task["scene"], select_index=task["select_index"])
        before = driver.snapshot_scene()
        focus, names = driver.selection_and_names()

        # Fresh refiner and editor sessions per trial guarantee zero cross-trial context leakage
        refiner = factory.make_refiner() if condition == "with_refiner" else None
        editor = factory.make_editor()
        t_start = time.perf_counter()
        refine_s = 0.0
        prompt_sent = task["heard"]
        refined_title = task["heard"]
        refiner_fallback = False

        try:
            if refiner is not None:
                t_r0 = time.perf_counter()
                turn_r = refiner.send(refiner_message(task["heard"], focus, names, []), timeout=90)
                refine_s = round(time.perf_counter() - t_r0, 3)
                parsed = parse_refined("" if turn_r.is_error else turn_r.text, task["heard"])
                prompt_sent = parsed.text
                refined_title = parsed.title or parsed.text
                refiner_fallback = parsed.fallback

            driver.begin_edit()
            t_e0 = time.perf_counter()
            turn_e = editor.send(editor_message(prompt_sent, task["heard"], focus), timeout=300)
            edit_s = round(time.perf_counter() - t_e0, 3)
            undo_pushed = driver.undo_push(f"Bench:{task['id']}")
            after = driver.snapshot_scene()
            qa = evaluate_asset_quality(task["quality_spec"], before, after)
            total_s = round(time.perf_counter() - t_start, 3)

            # Capture crisp 3/4 studio PNG straight from Unity before tearing down the scene
            created_uids = [uid for uid in after if uid not in before]
            render_file = renders_dir / f"{task['id']}_rep{rep}_{condition}.png"
            render_rel = None
            if created_uids:
                try:
                    saved = driver.capture_asset_render(created_uids, render_file)
                    if saved:
                        render_rel = f"renders/{render_file.name}"
                except Exception as r_exc:
                    print(f"  [WARN] render capture failed for {task['id']}: {r_exc}")

            row = {
                "experiment": "refiner",
                "task_id": task["id"],
                "asset_label": task["label"],
                "category": task["category"],
                "condition": condition,
                "rep": rep,
                "brain": factory.source,
                "heard": task["heard"],
                "heard_words": len(task["heard"].split()),
                "prompt_words": len(prompt_sent.split()),
                "prompt_sent": prompt_sent[:1200],
                "refined_title": refined_title[:120],
                "refiner_fallback": refiner_fallback,
                "refine_s": refine_s,
                "edit_s": edit_s,
                "total_s": total_s,
                "tool_calls": len(turn_e.tools),
                "tools": turn_e.tools,
                "quality_score": qa["quality_score"],
                "dimensions": qa["dimensions"],
                "success": qa["passed"],
                "reason": qa["summary"],
                "undo_pushed": undo_pushed,
                "render_path": render_rel,
                "details": qa["metrics"],
                "reply": turn_e.text[:160],
            }
        except Exception as exc:
            row = {
                "experiment": "refiner",
                "task_id": task["id"],
                "asset_label": task["label"],
                "category": task["category"],
                "condition": condition,
                "rep": rep,
                "brain": factory.source,
                "heard": task["heard"],
                "refine_s": refine_s,
                "edit_s": 0.0,
                "total_s": round(time.perf_counter() - t_start, 3),
                "tool_calls": 0,
                "quality_score": 0.0,
                "dimensions": {
                    "geometry": 0.0, "materials": 0.0, "hierarchy": 0.0,
                    "scale_grounding": 0.0, "functional": 0.0,
                },
                "success": False,
                "reason": f"exception:{exc}",
                "render_path": None,
                "details": {},
            }
        finally:
            if refiner is not None:
                refiner.close()
            editor.close()
            _safe_cleanup(driver, set(before.keys()))

        trials.append(row)
        _log_trial(jsonl_path, row)
        img_tag = "img:ok" if row.get("render_path") else "img:none"
        m = row.get("details") or {}
        print(
            f"  [Q={row['quality_score']:5.1f}/100] rep={rep} {task['id']:16s} {condition:16s} | "
            f"ref={row['refine_s']:4.1f}s edit={row['edit_s']:5.1f}s "
            f"parts={m.get('parts', 0):2d} tris={m.get('triangles', 0):5d} mats={m.get('distinct_materials', 0):2d} ({img_tag})"
        )
    return trials


def run_exp_csharp_vs_reload(
    driver: UnityBenchDriver,
    reps: int,
    jsonl_path: Path,
    done_keys: set[tuple] | None = None,
) -> list[dict]:
    done = done_keys or set()
    print(f"\n[Exp 2/3] Running Out-of-Process Roslyn execute_csharp vs. write_script Domain Reload ({reps} x 5 ops)...")
    trials = []
    todo = [
        (rep, cond)
        for rep in range(1, reps + 1)
        for cond in ("execute_csharp", "write_script_reload")
        if ("csharp_vs_reload", cond, rep) not in done
    ]
    if not todo:
        print("  (all trials already completed in resume file; skipping)")
        return trials
    nonce = int(time.time()) % 100000
    try:
        for rep, condition in todo:
                ids = driver.setup_scene(BASE_SCENE, select_index=0)
                target_uid = ids["target"]
                cum_s = 0.0
                for step_idx, op in enumerate(CSHARP_OPS, start=1):
                    nonce += 1
                    try:
                        if condition == "execute_csharp":
                            dt = driver.run_csharp_direct_op(op, target_uid)
                        else:
                            dt = driver.run_write_script_op(op, nonce)
                        cum_s = round(cum_s + dt, 3)
                        row = {
                            "experiment": "csharp_vs_reload",
                            "condition": condition,
                            "rep": rep,
                            "step": step_idx,
                            "op": op,
                            "latency_s": dt,
                            "cumulative_s": cum_s,
                            "success": True,
                        }
                    except Exception as exc:
                        row = {
                            "experiment": "csharp_vs_reload", "condition": condition,
                            "rep": rep, "step": step_idx, "op": op,
                            "latency_s": None, "cumulative_s": cum_s, "success": False, "reason": str(exc),
                        }
                    trials.append(row)
                    _log_trial(jsonl_path, row)
                    print(f"  [{'PASS' if row['success'] else 'FAIL'}] rep={rep} {condition:20s} step={step_idx} ({op:6s}) -> {row['latency_s']} s")
                driver.cleanup()
    finally:
        driver.cleanup_temp_script()
    return trials


def _build_gaze_focus(base_focus: dict, task: dict, ids: dict[str, int]) -> dict:
    """Construct the exact Focus (gaze) structure GazeVoice's VoiceService produces."""
    word = task["word"]
    if task.get("target_key"):
        uid = ids[task["target_key"]]
        gaze = {
            "status": "resolved", "host": "unity", "source": "eyes", "radius": [0.04, 0.04],
            "targets": [{
                "word": word, "at": 0.4,
                "candidates": [{"uid": uid, "name": "Pillar", "score": 0.92, "faces": 12, "u": 0.5, "v": 0.5, "point": [3.0, 0.5, 0.0]}],
                "fixation": {"u": 0.5, "v": 0.5, "samples": 18}, "piece": None, "picture": None,
            }],
            "misses": [],
        }
        return {**base_focus, "gaze": gaze}
    if task.get("place_point"):
        gaze = {
            "status": "resolved", "host": "unity", "source": "eyes", "radius": [0.04, 0.04],
            "targets": [],
            "misses": [{"word": word, "at": 0.5, "point": task["place_point"], "plane": "y=0"}],
        }
        return {**base_focus, "gaze": gaze}
    return base_focus


def run_exp_grounding(
    driver: UnityBenchDriver,
    factory: BrainFactory,
    reps: int,
    jsonl_path: Path,
    done_keys: set[tuple] | None = None,
) -> list[dict]:
    done = done_keys or set()
    print(f"\n[Exp 3/3] Running Gaze-Grounded vs. Selection-Only Focus on Duplicate-Name Scene ({len(GROUNDING_TASKS)} tasks x {reps} reps)...")
    trials = []
    todo = [
        (rep, task, cond)
        for rep in range(1, reps + 1)
        for task in GROUNDING_TASKS
        for cond in (("ungrounded_guard",) if task["assertion"]["type"] == "refusal" else ("selection_only", "gaze_grounded"))
        if ("grounding", task["id"], cond, rep) not in done
    ]
    if not todo:
        print("  (all trials already completed in resume file; skipping)")
        return trials
    for rep, task, condition in todo:
                ids = driver.setup_scene(CLUTTER_SCENE, select_index=task["select_index"])
                before = driver.snapshot_scene()
                base_focus, _ = driver.selection_and_names()
                focus = _build_gaze_focus(base_focus, task, ids) if condition == "gaze_grounded" else base_focus

                editor = factory.make_editor()
                t0 = time.perf_counter()
                try:
                    driver.begin_edit()
                    turn = editor.send(editor_message(task["heard"], task["heard"], focus), timeout=180)
                    dt = round(time.perf_counter() - t0, 3)
                    driver.undo_push(f"Grounding:{task['id']}")
                    after = driver.snapshot_scene()
                    ok, reason, details = verify_assertion(task["assertion"], before, after, ids, turn.text)

                    # Detect silent wrong-object edit specifically (stale-selected Pillar modified instead of gazed Pillar)
                    wrong_obj = False
                    if task.get("target_key") == "gazed":
                        stale_uid = ids["stale"]
                        pre_s, post_s = before.get(stale_uid), after.get(stale_uid)
                        if pre_s and post_s and (
                            pre_s.scale != post_s.scale or pre_s.position != post_s.position
                            or pre_s.rotation != post_s.rotation or pre_s.color_rgb != post_s.color_rgb
                        ):
                            wrong_obj = True

                    row = {
                        "experiment": "grounding",
                        "task_id": task["id"],
                        "condition": condition,
                        "rep": rep,
                        "brain": factory.source,
                        "edit_s": dt,
                        "tool_calls": len(turn.tools),
                        "success": ok,
                        "wrong_object_edit": wrong_obj,
                        "reason": reason,
                        "details": details,
                    }
                except Exception as exc:
                    row = {
                        "experiment": "grounding", "task_id": task["id"], "condition": condition,
                        "rep": rep, "brain": factory.source, "edit_s": round(time.perf_counter() - t0, 3),
                        "tool_calls": 0, "success": False, "wrong_object_edit": False, "reason": f"exception:{exc}", "details": {},
                    }
                finally:
                    editor.close()
                    _safe_cleanup(driver, set(before.keys()))

                trials.append(row)
                _log_trial(jsonl_path, row)
                mark = "PASS" if row["success"] else "FAIL"
                print(f"  [{mark}] rep={rep} {task['id']:22s} {condition:16s} | wrong_obj={row['wrong_object_edit']} ({row['reason']})")
    return trials


def run_exp_backends(
    driver: UnityBenchDriver,
    backends: list[str],
    reps: int,
    jsonl_path: Path,
    done_keys: set[tuple] | None = None,
) -> list[dict]:
    done = done_keys or set()
    print(f"\n[Exp 4] Running Multi-Backend Comparison across {backends} ({len(BACKEND_TASKS)} tasks x {reps} reps)...")
    subset = BACKEND_TASKS
    trials = []
    for source in backends:
        todo = [
            (rep, task)
            for rep in range(1, reps + 1)
            for task in subset
            if ("backends", source, task["id"], rep) not in done
        ]
        if not todo:
            print(f"  ({source}: all trials already completed in resume file; skipping)")
            continue
        factory = BrainFactory(source)
        refiner = factory.make_refiner()
        try:
            for rep, task in todo:
                    ids = driver.setup_scene(task["scene"], select_index=task["select_index"])
                    before = driver.snapshot_scene()
                    focus, names = driver.selection_and_names()
                    editor = factory.make_editor()
                    t0 = time.perf_counter()
                    try:
                        turn_r = refiner.send(refiner_message(task["heard"], focus, names, []), timeout=90)
                        parsed = parse_refined("" if turn_r.is_error else turn_r.text, task["heard"])
                        driver.begin_edit()
                        turn_e = editor.send(editor_message(parsed.text, task["heard"], focus), timeout=240)
                        dt = round(time.perf_counter() - t0, 3)
                        driver.undo_push(f"Backend:{source}:{task['id']}")
                        after = driver.snapshot_scene()
                        ok, reason, details = verify_assertion(task["assertion"], before, after, ids, turn_e.text)
                        row = {
                            "experiment": "backends", "backend": source, "task_id": task["id"],
                            "rep": rep, "total_s": dt, "tool_calls": len(turn_e.tools),
                            "success": ok, "reason": reason, "details": details,
                        }
                    except Exception as exc:
                        row = {
                            "experiment": "backends", "backend": source, "task_id": task["id"],
                            "rep": rep, "total_s": round(time.perf_counter() - t0, 3),
                            "tool_calls": 0, "success": False, "reason": f"exception:{exc}", "details": {},
                        }
                    finally:
                        editor.close()
                        _safe_cleanup(driver, set(before.keys()))
                    trials.append(row)
                    _log_trial(jsonl_path, row)
                    print(f"  [{'PASS' if row['success'] else 'FAIL'}] {source:10s} rep={rep} {task['id']:22s} -> {row['total_s']} s")
        finally:
            refiner.close()
    return trials


def write_csv(trials: list[dict], path: Path) -> None:
    if not trials:
        return
    flat_rows = []
    for row in trials:
        flat = {k: v for k, v in row.items() if k not in ("details", "tools", "dimensions", "prompt_sent")}
        dims = row.get("dimensions")
        if isinstance(dims, dict):
            for dk, dv in dims.items():
                flat[f"dim_{dk}"] = dv
        det = row.get("details")
        if isinstance(det, dict):
            for mk in ("parts", "triangles", "vertices", "custom_meshes", "distinct_materials",
                       "pbr_materials", "distinct_colors", "height_m", "ground_error_m", "meaningful_name_ratio"):
                if mk in det:
                    flat[mk] = det[mk]
        flat_rows.append(flat)
    keys = sorted({k for r in flat_rows for k in r.keys()})
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=keys)
        writer.writeheader()
        for r in flat_rows:
            writer.writerow({k: r.get(k) for k in keys})


def _write_synthetic_png(path: Path, is_with: bool, idx: int) -> None:
    """Create a lightweight placeholder PNG for offline self-test gallery verification."""
    import struct
    import zlib
    w, h = 160, 120
    bg = (232, 238, 246) if is_with else (246, 235, 235)
    fg = (43, 76, 126) if is_with else (166, 58, 58)
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            in_box = (30 + (idx % 3) * 8) <= x <= (w - 30) and 22 <= y <= (h - 22)
            px = fg if in_box and ((x + y) % (7 if is_with else 19) < (4 if is_with else 6)) else bg
            raw.extend(px)

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(raw))) + _chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


def _self_test() -> int:
    """Verify full script logic and plotting pipeline offline using temporary synthetic fixtures."""
    import random
    rng = random.Random(42)
    with tempfile.TemporaryDirectory(prefix="gazevoice-ab-selftest-") as tmp:
        out = Path(tmp)
        renders_dir = out / "renders"
        trials = []
        for idx, task in enumerate(REFINER_TASKS):
            for cond in ("without_refiner", "with_refiner"):
                for rep in (1, 2):
                    is_with = cond == "with_refiner"
                    dims = {
                        "geometry": round(rng.uniform(14.5, 19.0) if is_with else rng.uniform(7.0, 13.0), 1),
                        "materials": round(rng.uniform(15.0, 19.5) if is_with else rng.uniform(6.0, 12.5), 1),
                        "hierarchy": round(rng.uniform(16.0, 20.0) if is_with else rng.uniform(8.0, 15.0), 1),
                        "scale_grounding": round(rng.uniform(16.5, 20.0) if is_with else rng.uniform(11.0, 17.0), 1),
                        "functional": round(rng.uniform(15.0, 20.0) if is_with else rng.uniform(6.0, 14.0), 1),
                    }
                    q_score = round(sum(dims.values()), 1)
                    parts = rng.randint(10, 18) if is_with else rng.randint(4, 8)
                    tris = rng.randint(1200, 4800) if is_with else rng.randint(96, 620)
                    mats = rng.randint(3, 6) if is_with else rng.randint(1, 2)
                    pbr = mats if is_with else rng.randint(0, 1)
                    render_name = f"{task['id']}_rep{rep}_{cond}.png"
                    _write_synthetic_png(renders_dir / render_name, is_with, idx)
                    trials.append({
                        "experiment": "refiner",
                        "task_id": task["id"],
                        "asset_label": task["label"],
                        "category": task["category"],
                        "condition": cond,
                        "rep": rep,
                        "brain": "selftest",
                        "heard": task["heard"],
                        "heard_words": len(task["heard"].split()),
                        "prompt_words": rng.randint(120, 190) if is_with else len(task["heard"].split()),
                        "refine_s": round(rng.uniform(0.7, 1.8), 2) if is_with else 0.0,
                        "edit_s": round(rng.uniform(25.0, 60.0), 2),
                        "total_s": round(rng.uniform(26.0, 62.0), 2),
                        "tool_calls": rng.randint(2, 5),
                        "quality_score": q_score,
                        "dimensions": dims,
                        "success": q_score >= 50.0,
                        "render_path": f"renders/{render_name}",
                        "details": {
                            "parts": parts,
                            "triangles": tris,
                            "distinct_materials": mats,
                            "pbr_materials": pbr,
                            "distinct_colors": mats,
                            "height_m": 0.78,
                            "ground_error_m": 0.01 if is_with else 0.08,
                        },
                    })
        for rep in (1, 2, 3):
            for cond in ("execute_csharp", "write_script_reload"):
                cum = 0.0
                for idx, op in enumerate(CSHARP_OPS, 1):
                    dt = round(rng.uniform(0.6, 1.3) if cond == "execute_csharp" else rng.uniform(6.5, 13.0), 2)
                    cum = round(cum + dt, 2)
                    trials.append({
                        "experiment": "csharp_vs_reload", "condition": cond, "rep": rep,
                        "step": idx, "op": op, "latency_s": dt, "cumulative_s": cum, "success": True,
                    })
        for task in GROUNDING_TASKS:
            conds = ("ungrounded_guard",) if task["assertion"]["type"] == "refusal" else ("selection_only", "gaze_grounded")
            for cond in conds:
                for rep in (1, 2):
                    ok = cond in ("gaze_grounded", "ungrounded_guard")
                    trials.append({
                        "experiment": "grounding", "task_id": task["id"], "condition": cond, "rep": rep,
                        "success": ok, "wrong_object_edit": (cond == "selection_only" and task.get("target_key") == "gazed"),
                        "edit_s": round(rng.uniform(8.0, 20.0), 2), "tool_calls": 2, "details": {},
                    })
        res_file = out / "ab_results.json"
        res_file.write_text(json.dumps({"meta": {"self_test": True}, "trials": trials}, indent=2), encoding="utf-8")
        write_csv(trials, out / "ab_trials.csv")
        subprocess.run([sys.executable, str(BENCH_DIR / "plot_live_ab_figures.py"),
                        str(res_file), "--out-dir", str(out)], check=True)
        pdfs = sorted(p.name for p in out.glob("*.pdf"))
        print("Self-test PASSED. Rendered temporary verification PDFs:", pdfs)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="One-command automated live-host A/B benchmark suite for GazeVoice")
    parser.add_argument("--host", choices=("unity",), default="unity", help="Live 3D host to benchmark (default: unity)")
    parser.add_argument("--experiments", default="refiner,csharp,grounding",
                        help="Comma-separated experiments: refiner,csharp,grounding")
    parser.add_argument("--reps", type=int, default=2, help="Repetitions per task/condition (default: 2)")
    parser.add_argument("--csharp-reps", type=int, default=5, help="Repetitions for C# vs reload benchmark (default: 5)")
    parser.add_argument("--brain", default="auto", help="Brain source: auto, claude, codex, or provider id")
    parser.add_argument("--editor-model", default=None, help="Override Claude editor model")
    parser.add_argument("--refiner-model", default=None, help="Override Claude refiner model")
    parser.add_argument("--backends", default="", help="Optional comma-separated backends for Exp 4 (e.g. claude,deepseek)")
    parser.add_argument("--out-dir", default="", help="Output directory (default: docs/report_figures/live_ab_outputs/<timestamp>)")
    parser.add_argument("--resume", default="", help="Resume an interrupted run from an existing output directory containing trials.jsonl")
    parser.add_argument("--rerun", default="", help="With --resume: comma-separated task_id:condition:rep entries to drop and re-run (e.g. Q4_street_lamp:with_refiner:1)")
    parser.add_argument("--plot-only", default="", help="Skip live execution and only plot from an existing ab_results.json")
    parser.add_argument("--skip-plot", action="store_true", help="Run benchmarks without generating matplotlib figures")
    parser.add_argument("--self-test", action="store_true", help="Offline verification with temporary synthetic data")
    args = parser.parse_args(argv)

    if args.self_test:
        return _self_test()

    if args.plot_only:
        res_path = Path(args.plot_only).resolve()
        out_dir = Path(args.out_dir).resolve() if args.out_dir else res_path.parent
        subprocess.run([sys.executable, str(BENCH_DIR / "plot_live_ab_figures.py"),
                        str(res_path), "--out-dir", str(out_dir)], check=True)
        return 0

    if args.resume:
        out_dir = Path(args.resume).resolve()
        stamp = out_dir.name
    else:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        out_dir = Path(args.out_dir).resolve() if args.out_dir else (REPO / "docs" / "report_figures" / "live_ab_outputs" / stamp)
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / "trials.jsonl"
    renders_dir = out_dir / "renders"

    driver = UnityBenchDriver()
    hello = driver.ping()
    print(f"Connected to Unity {hello.get('unity')} · GazeVoice Bridge {hello.get('bridge')} (127.0.0.1:{driver.port})")

    existing_trials = _load_jsonl(jsonl_path) if args.resume else []
    if args.rerun and existing_trials:
        drop_targets: set[tuple[str, str, int]] = set()
        for spec_str in args.rerun.split(","):
            parts = [p.strip() for p in spec_str.split(":")]
            if len(parts) == 3:
                drop_targets.add((parts[0], parts[1], int(parts[2])))
            elif len(parts) == 2:
                drop_targets.add((parts[0], parts[1], 1))
        before_n = len(existing_trials)
        existing_trials = [
            t for t in existing_trials
            if (str(t.get("task_id")), str(t.get("condition")), int(t.get("rep", 1))) not in drop_targets
        ]
        removed = before_n - len(existing_trials)
        jsonl_path.write_text("".join(json.dumps(r) + "\n" for r in existing_trials), encoding="utf-8")
        print(f"Dropped {removed} trial(s) matching --rerun={args.rerun} from {jsonl_path.name}.")

    done_keys = _completed_keys(existing_trials)
    if existing_trials:
        print(f"Resuming {out_dir}: loaded {len(existing_trials)} existing trials; skipping completed runs.")

    exps = {e.strip().lower() for e in args.experiments.split(",") if e.strip()}
    all_trials: list[dict] = list(existing_trials)
    factory = BrainFactory(args.brain, args.editor_model, args.refiner_model) if (exps & {"refiner", "grounding"}) else None

    if "csharp" in exps:
        all_trials.extend(run_exp_csharp_vs_reload(driver, args.csharp_reps, jsonl_path, done_keys=done_keys))
    if "refiner" in exps and factory is not None:
        all_trials.extend(run_exp_refiner(driver, factory, args.reps, jsonl_path, renders_dir, done_keys=done_keys))
    if "grounding" in exps and factory is not None:
        all_trials.extend(run_exp_grounding(driver, factory, args.reps, jsonl_path, done_keys=done_keys))
    if args.backends:
        backends = [b.strip() for b in args.backends.split(",") if b.strip()]
        all_trials.extend(run_exp_backends(driver, backends, args.reps, jsonl_path, done_keys=done_keys))

    # Preserve canonical task ordering for refiner trials even after a single-trial --rerun
    task_rank = {t["id"]: i for i, t in enumerate(REFINER_TASKS)}
    cond_rank = {"without_refiner": 0, "with_refiner": 1}
    refiner_rows = [t for t in all_trials if t.get("experiment") == "refiner"]
    other_rows = [t for t in all_trials if t.get("experiment") != "refiner"]
    refiner_rows.sort(key=lambda t: (int(t.get("rep", 1)), task_rank.get(t.get("task_id"), 999), cond_rank.get(t.get("condition"), 9)))
    all_trials = other_rows + refiner_rows
    if args.rerun:
        jsonl_path.write_text("".join(json.dumps(r) + "\n" for r in all_trials), encoding="utf-8")

    payload = {
        "meta": {
            "timestamp": stamp,
            "host": args.host,
            "unity_version": hello.get("unity"),
            "bridge_version": hello.get("bridge"),
            "brain": factory.source if factory else None,
            "editor_model": factory.editor_model if factory else None,
            "refiner_model": factory.refiner_model if factory else None,
            "reps": args.reps,
            "csharp_reps": args.csharp_reps,
        },
        "trials": all_trials,
    }
    res_path = out_dir / "ab_results.json"
    res_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    write_csv(all_trials, out_dir / "ab_trials.csv")
    print(f"\nSaved {len(all_trials)} trials -> {res_path}")

    if not args.skip_plot:
        proc = subprocess.run([sys.executable, str(BENCH_DIR / "plot_live_ab_figures.py"),
                               str(res_path), "--out-dir", str(out_dir)])
        if proc.returncode != 0:
            print(f"[WARN] Plotting failed (exit {proc.returncode}). Data is saved in {res_path}; "
                  f"install matplotlib and run --plot-only {res_path}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
