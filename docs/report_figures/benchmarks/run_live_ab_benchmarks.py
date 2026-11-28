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

from host_drivers import UnityBenchDriver, verify_assertion


# =============================================================================
# STANDARDIZED BENCHMARK TASK SUITES (DETERMINISTIC SCENES + GROUND TRUTH)
# =============================================================================
BASE_SCENE = [
    {"key": "target", "name": "TargetBox", "shape": "Cube", "position": [0.0, 0.5, 0.0], "scale": [1.0, 1.0, 1.0], "color": [0.7, 0.7, 0.7]},
    {"key": "distractor", "name": "DistractorSphere", "shape": "Sphere", "position": [3.0, 0.5, 0.0], "scale": [1.0, 1.0, 1.0], "color": [0.7, 0.7, 0.7]},
]

REFINER_TASKS = [
    # --- Category 1: Exact Edits with Realistic Speech Fillers & Self-Corrections ---
    {
        "id": "R1_scale_correction", "category": "disfluent_edit",
        "heard": "uh make this wait no make it twice as tall along the Y axis please",
        "scene": BASE_SCENE, "select_index": 0,
        "assertion": {"type": "scale_y", "target_key": "target", "factor": 2.0},
    },
    {
        "id": "R2_color_correction", "category": "disfluent_edit",
        "heard": "um color this red no actually sorry make it blue",
        "scene": BASE_SCENE, "select_index": 0,
        "assertion": {"type": "color", "target_key": "target", "dominant": "blue", "rgb": [0.0, 0.2, 0.9]},
    },
    {
        "id": "R3_rotate_correction", "category": "disfluent_edit",
        "heard": "okay rotate this like ninety wait no forty five degrees around the Y axis",
        "scene": BASE_SCENE, "select_index": 0,
        "assertion": {"type": "rotate_y", "target_key": "target", "degrees": 45.0},
    },
    {
        "id": "R4_move_filler", "category": "disfluent_edit",
        "heard": "so uh move this two meters along the positive X axis right now",
        "scene": BASE_SCENE, "select_index": 0,
        "assertion": {"type": "move_offset", "target_key": "target", "offset": [2.0, 0.0, 0.0]},
    },
    {
        "id": "R5_duplicate_filler", "category": "disfluent_edit",
        "heard": "uh can you just duplicate this object please",
        "scene": BASE_SCENE, "select_index": 0,
        "assertion": {"type": "duplicate", "target_key": "target"},
    },
    {
        "id": "R6_delete_named", "category": "disfluent_edit",
        "heard": "wait um delete the DistractorSphere not the cube",
        "scene": BASE_SCENE, "select_index": 0,
        "assertion": {"type": "delete", "target_key": "distractor"},
    },
    # --- Category 2: STT 3D Jargon Misrecognitions ---
    {
        "id": "R7_jargon_rigidbody", "category": "jargon_fix",
        "heard": "add a rigid body component to this game object",
        "scene": BASE_SCENE, "select_index": 0,
        "assertion": {"type": "has_component", "target_key": "target", "component": "Rigidbody"},
    },
    {
        "id": "R8_jargon_collider", "category": "jargon_fix",
        "heard": "put a sphere collide her on this object",
        "scene": BASE_SCENE, "select_index": 0,
        "assertion": {"type": "has_component", "target_key": "target", "component": "SphereCollider"},
    },
    {
        "id": "R9_jargon_light", "category": "jargon_fix",
        "heard": "attach a point light component to this game object",
        "scene": BASE_SCENE, "select_index": 0,
        "assertion": {"type": "has_component", "target_key": "target", "component": "Light"},
    },
    # --- Category 3: Generative Builds (Tests Refiner Craft-Brief Expansion) ---
    {
        "id": "R10_build_table", "category": "generative_build",
        "heard": "make a wooden table",
        "scene": [], "select_index": None,
        "assertion": {"type": "build_craft", "min_parts": 4, "height_range": (0.45, 1.3)},
    },
    {
        "id": "R11_build_lamp", "category": "generative_build",
        "heard": "build a desk lamp",
        "scene": [], "select_index": None,
        "assertion": {"type": "build_craft", "min_parts": 3, "height_range": (0.20, 1.2)},
    },
    {
        "id": "R12_build_chair", "category": "generative_build",
        "heard": "create a simple chair",
        "scene": [], "select_index": None,
        "assertion": {"type": "build_craft", "min_parts": 4, "height_range": (0.60, 1.4)},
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


def run_exp_refiner(driver: UnityBenchDriver, factory: BrainFactory, reps: int, jsonl_path: Path) -> list[dict]:
    print(f"\n[Exp 1/3] Running With-Refiner vs. Without-Refiner ({len(REFINER_TASKS)} tasks x 2 conds x {reps} reps)...")
    trials = []
    refiner = factory.make_refiner()
    try:
        for rep in range(1, reps + 1):
            for task in REFINER_TASKS:
                for condition in ("without_refiner", "with_refiner"):
                    ids = driver.setup_scene(task["scene"], select_index=task["select_index"])
                    before = driver.snapshot_scene()
                    focus, names = driver.selection_and_names()

                    # Fresh editor session per trial guarantees zero cross-trial context leakage
                    editor = factory.make_editor()
                    t_start = time.perf_counter()
                    refine_s = 0.0
                    prompt_sent = task["heard"]
                    refined_title = task["heard"]
                    refiner_fallback = False

                    try:
                        if condition == "with_refiner":
                            t_r0 = time.perf_counter()
                            turn_r = refiner.send(refiner_message(task["heard"], focus, names, []), timeout=90)
                            refine_s = round(time.perf_counter() - t_r0, 3)
                            parsed = parse_refined("" if turn_r.is_error else turn_r.text, task["heard"])
                            prompt_sent = parsed.text
                            refined_title = parsed.title or parsed.text
                            refiner_fallback = parsed.fallback

                        driver.begin_edit()
                        t_e0 = time.perf_counter()
                        turn_e = editor.send(editor_message(prompt_sent, task["heard"], focus), timeout=240)
                        edit_s = round(time.perf_counter() - t_e0, 3)
                        undo_pushed = driver.undo_push(f"Bench:{task['id']}")
                        after = driver.snapshot_scene()
                        ok, reason, details = verify_assertion(task["assertion"], before, after, ids, turn_e.text)
                        total_s = round(time.perf_counter() - t_start, 3)

                        # Test 1-step Undo restoration on non-build passing edits
                        undo_ok = None
                        if ok and undo_pushed and task["assertion"]["type"] != "build_craft":
                            driver.undo()
                            post_undo = driver.snapshot_scene()
                            undo_ok = (len(post_undo) == len(before))

                        row = {
                            "experiment": "refiner",
                            "task_id": task["id"],
                            "category": task["category"],
                            "condition": condition,
                            "rep": rep,
                            "brain": factory.source,
                            "heard_words": len(task["heard"].split()),
                            "prompt_words": len(prompt_sent.split()),
                            "refiner_fallback": refiner_fallback,
                            "refine_s": refine_s,
                            "edit_s": edit_s,
                            "total_s": total_s,
                            "tool_calls": len(turn_e.tools),
                            "tools": turn_e.tools,
                            "success": ok,
                            "reason": reason,
                            "undo_pushed": undo_pushed,
                            "undo_restored": undo_ok,
                            "details": details,
                            "reply": turn_e.text[:160],
                        }
                    except Exception as exc:
                        row = {
                            "experiment": "refiner", "task_id": task["id"], "category": task["category"],
                            "condition": condition, "rep": rep, "brain": factory.source,
                            "refine_s": refine_s, "edit_s": 0.0, "total_s": round(time.perf_counter() - t_start, 3),
                            "tool_calls": 0, "success": False, "reason": f"exception:{exc}", "details": {},
                        }
                    finally:
                        editor.close()
                        driver.destroy_non_baseline_roots(set(before.keys()))
                        driver.cleanup()

                    trials.append(row)
                    _log_trial(jsonl_path, row)
                    mark = "PASS" if row["success"] else "FAIL"
                    print(f"  [{mark}] rep={rep} {task['id']:22s} {condition:16s} | "
                          f"ref={row['refine_s']:4.1f}s edit={row['edit_s']:5.1f}s tools={row['tool_calls']:2d} ({row['reason']})")
    finally:
        refiner.close()
    return trials


def run_exp_csharp_vs_reload(driver: UnityBenchDriver, reps: int, jsonl_path: Path) -> list[dict]:
    print(f"\n[Exp 2/3] Running Out-of-Process Roslyn execute_csharp vs. write_script Domain Reload ({reps} x 5 ops)...")
    trials = []
    nonce = int(time.time()) % 100000
    try:
        for rep in range(1, reps + 1):
            for condition in ("execute_csharp", "write_script_reload"):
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


def run_exp_grounding(driver: UnityBenchDriver, factory: BrainFactory, reps: int, jsonl_path: Path) -> list[dict]:
    print(f"\n[Exp 3/3] Running Gaze-Grounded vs. Selection-Only Focus on Duplicate-Name Scene ({len(GROUNDING_TASKS)} tasks x {reps} reps)...")
    trials = []
    for rep in range(1, reps + 1):
        for task in GROUNDING_TASKS:
            conds = ("ungrounded_guard",) if task["assertion"]["type"] == "refusal" else ("selection_only", "gaze_grounded")
            for condition in conds:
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
                    driver.destroy_non_baseline_roots(set(before.keys()))
                    driver.cleanup()

                trials.append(row)
                _log_trial(jsonl_path, row)
                mark = "PASS" if row["success"] else "FAIL"
                print(f"  [{mark}] rep={rep} {task['id']:22s} {condition:16s} | wrong_obj={row['wrong_object_edit']} ({row['reason']})")
    return trials


def run_exp_backends(driver: UnityBenchDriver, backends: list[str], reps: int, jsonl_path: Path) -> list[dict]:
    print(f"\n[Exp 4] Running Multi-Backend Comparison across {backends} (6 tasks x {reps} reps)...")
    subset = REFINER_TASKS[:4] + REFINER_TASKS[6:8]
    trials = []
    for source in backends:
        factory = BrainFactory(source)
        refiner = factory.make_refiner()
        try:
            for rep in range(1, reps + 1):
                for task in subset:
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
                        driver.destroy_non_baseline_roots(set(before.keys()))
                        driver.cleanup()
                    trials.append(row)
                    _log_trial(jsonl_path, row)
                    print(f"  [{'PASS' if row['success'] else 'FAIL'}] {source:10s} rep={rep} {task['id']:22s} -> {row['total_s']} s")
        finally:
            refiner.close()
    return trials


def write_csv(trials: list[dict], path: Path) -> None:
    if not trials:
        return
    keys = sorted({k for row in trials for k in row.keys() if k not in ("details", "tools")})
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=keys)
        writer.writeheader()
        for row in trials:
            writer.writerow({k: row.get(k) for k in keys})


def _self_test() -> int:
    """Verify full script logic and plotting pipeline offline using temporary synthetic fixtures."""
    import random
    rng = random.Random(42)
    with tempfile.TemporaryDirectory(prefix="gazevoice-ab-selftest-") as tmp:
        out = Path(tmp)
        trials = []
        for task in REFINER_TASKS:
            for cond in ("without_refiner", "with_refiner"):
                for rep in (1, 2):
                    is_with = cond == "with_refiner"
                    succ = rng.random() < (0.92 if is_with else (0.50 if task["category"] != "disfluent_edit" else 0.65))
                    parts = (rng.randint(5, 9) if is_with else rng.randint(1, 3)) if task["category"] == "generative_build" else 0
                    mats = (rng.randint(2, 4) if is_with else rng.randint(1, 2)) if task["category"] == "generative_build" else 0
                    trials.append({
                        "experiment": "refiner", "task_id": task["id"], "category": task["category"],
                        "condition": cond, "rep": rep, "brain": "selftest",
                        "refine_s": round(rng.uniform(2.5, 6.0), 2) if is_with else 0.0,
                        "edit_s": round(rng.uniform(8.0, 28.0), 2),
                        "total_s": round(rng.uniform(12.0, 34.0), 2),
                        "tool_calls": rng.randint(1, 6), "success": succ,
                        "details": {"parts": parts, "distinct_materials": mats} if parts else {},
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

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = Path(args.out_dir).resolve() if args.out_dir else (REPO / "docs" / "report_figures" / "live_ab_outputs" / stamp)
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / "trials.jsonl"

    driver = UnityBenchDriver()
    hello = driver.ping()
    print(f"Connected to Unity {hello.get('unity')} · GazeVoice Bridge {hello.get('bridge')} (127.0.0.1:{driver.port})")

    exps = {e.strip().lower() for e in args.experiments.split(",") if e.strip()}
    all_trials: list[dict] = []
    factory = BrainFactory(args.brain, args.editor_model, args.refiner_model) if (exps & {"refiner", "grounding"}) else None

    if "csharp" in exps:
        all_trials.extend(run_exp_csharp_vs_reload(driver, args.csharp_reps, jsonl_path))
    if "refiner" in exps and factory is not None:
        all_trials.extend(run_exp_refiner(driver, factory, args.reps, jsonl_path))
    if "grounding" in exps and factory is not None:
        all_trials.extend(run_exp_grounding(driver, factory, args.reps, jsonl_path))
    if args.backends:
        backends = [b.strip() for b in args.backends.split(",") if b.strip()]
        all_trials.extend(run_exp_backends(driver, backends, args.reps, jsonl_path))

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
        subprocess.run([sys.executable, str(BENCH_DIR / "plot_live_ab_figures.py"),
                        str(res_path), "--out-dir", str(out_dir)], check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
