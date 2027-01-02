"""Testing modes (2D Unity Desktop vs. 3D Unity VR) and between-subjects study session logging."""

from __future__ import annotations

import csv
import io
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .events import EventBus
from .platforms import system_info
from .screen_recorder import CompressionConfig, idle_recording_dict
from .settings import Settings, update_settings

APP_MODES = ("product", "test_2d", "test_3d")

MODE_SPECS: dict[str, dict[str, Any]] = {
    "product": {
        "id": "product",
        "label": "Control center",
        "badge": "",
        "testing": False,
        "group": None,
        "voice_host": None,
        "gaze_mode": None,
        "locked_settings": (),
        "subtitle": "",
    },
    "test_2d": {
        "id": "test_2d",
        "label": "2D Testing · Unity Desktop",
        "badge": "2D TEST · GROUP A",
        "testing": True,
        "group": "2d",
        "voice_host": "unity",
        "gaze_mode": "on",
        "locked_settings": ("voice_host",),
        "subtitle": "Group A (2D Unity Desktop): supports With Gaze and Without Gaze + voice.",
    },
    "test_3d": {
        "id": "test_3d",
        "label": "3D Testing · Unity VR",
        "badge": "3D TEST · GROUP B",
        "testing": True,
        "group": "3d",
        "voice_host": "unity_vr",
        "gaze_mode": "on",
        "locked_settings": ("voice_host",),
        "subtitle": "Group B (3D Unity VR): supports With Gaze and Without Gaze + voice.",
    },
}

EXPERIENCES = ("novice", "experienced")
SCENE_VERSION = "split_scenes_v4_side_hud"
WITHDRAW_STAGES = ("", "consent", "warmup", "T1", "T2", "T3", "T4", "questionnaire", "other")
MODALITIES = ("voice_only", "voice_gaze")
MODALITY_PLANS: dict[str, dict[str, Any]] = {
    "both_voice_first": {
        "id": "both_voice_first",
        "label": "Both: Voice Only → Voice + Gaze (8 trials + W0)",
        "blocks": ("voice_only", "voice_gaze"),
    },
    "both_gaze_first": {
        "id": "both_gaze_first",
        "label": "Both: Voice + Gaze → Voice Only (8 trials + W0)",
        "blocks": ("voice_gaze", "voice_only"),
    },
    "voice_only": {
        "id": "voice_only",
        "label": "Voice Only run only (4 trials + W0)",
        "blocks": ("voice_only",),
    },
    "voice_gaze": {
        "id": "voice_gaze",
        "label": "Voice + Gaze run only (4 trials + W0)",
        "blocks": ("voice_gaze",),
    },
}
MODALITY_META: dict[str, dict[str, Any]] = {
    "warmup": {"id": "warmup", "label": "Warm-Up", "short": "Warm-Up", "gaze_mode": "on"},
    "voice_only": {"id": "voice_only", "label": "Voice Only (Gaze OFF)", "short": "Voice Only", "gaze_mode": "off"},
    "voice_gaze": {"id": "voice_gaze", "label": "Voice + Gaze (Gaze ON)", "short": "Voice + Gaze", "gaze_mode": "on"},
}


def trial_key_for(task_id: str, modality: str | None = None) -> str:
    """Stable unique key for a trial within a session (e.g. 'W0', 'voice_only:T1', 'voice_gaze:T1')."""
    if task_id == "W0" or modality in (None, "", "warmup"):
        return "W0" if task_id == "W0" else task_id
    return f"{modality}:{task_id}"


def split_trial_key(key: str) -> tuple[str | None, str]:
    """Split 'voice_only:T1' -> ('voice_only', 'T1'); 'W0' -> (None, 'W0')."""
    if ":" in key:
        mod, tid = key.split(":", 1)
        return mod, tid
    return None, key

# 4x4 balanced Latin Square so task order is counterbalanced within each n=12 group (3 people per order).
LATIN_SQUARE_ORDERS: tuple[tuple[str, ...], ...] = (
    ("T1", "T2", "T3", "T4"),
    ("T2", "T3", "T4", "T1"),
    ("T3", "T4", "T1", "T2"),
    ("T4", "T1", "T2", "T3"),
)

STUDY_TASKS: tuple[dict[str, Any], ...] = (
    {
        "id": "W0",
        "room_id": "W0_WarmUp",
        "scene_path": "Assets/Scenes/GazeVoice VR.unity",
        "short": "Warm-Up",
        "title": "Practice Color, Transform, Undo & Walking (Not Scored)",
        "scored": False,
        "goal": "Practice on the 3 clean shapes: change the sphere's color, rotate or resize the cube, say 'Undo', and try 'Walk there'.",
        "acceptance": "Confirm voice, gaze (when enabled), Undo, and walking feel comfortable before starting T1-T4.",
        "goals": (
            {
                "goal_id": "W0_G1",
                "goal_type": "color",
                "target_object_id": "Practice_Sphere",
                "target_part_id": "",
                "target_property": "material.color",
                "target_value": "requested_color",
                "tolerance": "qualitative",
            },
            {
                "goal_id": "W0_G2",
                "goal_type": "transform",
                "target_object_id": "Practice_Cube",
                "target_part_id": "",
                "target_property": "transform",
                "target_value": "rotated_or_scaled",
                "tolerance": "qualitative",
            },
            {
                "goal_id": "W0_G3",
                "goal_type": "undo",
                "target_object_id": "Practice_Sphere",
                "target_part_id": "",
                "target_property": "history.undo",
                "target_value": "reverted",
                "tolerance": "exact",
            },
        ),
    },
    {
        "id": "T1",
        "room_id": "T1_Vases",
        "scene_path": "Assets/Scenes/Study_T1_Vases.unity",
        "short": "Resize Vase",
        "title": "Resize & Rotate Only the Middle Vase",
        "scored": True,
        "goal": "Rotate ONLY the middle white vase 90 degrees and scale it 1.5x taller on the credenza.",
        "acceptance": "Middle vase rotated ~90 deg & ~1.5x taller; left & right vases untouched.",
        "goals": (
            {
                "goal_id": "T1_G1",
                "goal_type": "rotate",
                "target_object_id": "Vase_Middle",
                "target_part_id": "",
                "target_property": "transform.rotation.y",
                "target_value": "90 deg",
                "tolerance": "±10 deg",
            },
            {
                "goal_id": "T1_G2",
                "goal_type": "scale",
                "target_object_id": "Vase_Middle",
                "target_part_id": "",
                "target_property": "transform.localScale.y",
                "target_value": "1.5x",
                "tolerance": "±15%",
            },
            {
                "goal_id": "T1_G3",
                "goal_type": "preserve",
                "target_object_id": "Vase_Left,Vase_Right",
                "target_part_id": "",
                "target_property": "transform",
                "target_value": "unchanged",
                "tolerance": "exact",
            },
        ),
    },
    {
        "id": "T2",
        "room_id": "T2_Sofa",
        "scene_path": "Assets/Scenes/Study_T2_Sofa.unity",
        "short": "Recolor Sofa",
        "title": "Recolor Modular Sofa Cushions & Frame",
        "scored": True,
        "goal": "Recolor the 3 seat cushions red, yellow, and blue, and turn the outer frame deep green.",
        "acceptance": "Each cushion has its distinct target color; backrest/armrests/base are deep green.",
        "goals": (
            {
                "goal_id": "T2_G1",
                "goal_type": "color",
                "target_object_id": "ModularSofa",
                "target_part_id": "Sofa_Cushion_Left",
                "target_property": "material.color",
                "target_value": "red",
                "tolerance": "perceptual_hue",
            },
            {
                "goal_id": "T2_G2",
                "goal_type": "color",
                "target_object_id": "ModularSofa",
                "target_part_id": "Sofa_Cushion_Middle",
                "target_property": "material.color",
                "target_value": "yellow",
                "tolerance": "perceptual_hue",
            },
            {
                "goal_id": "T2_G3",
                "goal_type": "color",
                "target_object_id": "ModularSofa",
                "target_part_id": "Sofa_Cushion_Right",
                "target_property": "material.color",
                "target_value": "blue",
                "tolerance": "perceptual_hue",
            },
            {
                "goal_id": "T2_G4",
                "goal_type": "color",
                "target_object_id": "ModularSofa",
                "target_part_id": "Sofa_Frame",
                "target_property": "material.color",
                "target_value": "deep_green",
                "tolerance": "perceptual_hue",
            },
        ),
    },
    {
        "id": "T3",
        "room_id": "T3_Chairs",
        "scene_path": "Assets/Scenes/Study_T3_Chairs.unity",
        "short": "Move Chairs",
        "title": "Move Both Beige Chairs to Coffee Table",
        "scored": True,
        "goal": "Move ONLY the 2 warm-beige dining chairs to flank and face the coffee table on the rug.",
        "acceptance": "Both beige chairs placed flush facing coffee table; 2 dark-blue chairs untouched.",
        "goals": (
            {
                "goal_id": "T3_G1",
                "goal_type": "move_orient",
                "target_object_id": "Chair_Beige_1",
                "target_part_id": "",
                "target_property": "transform.position_rotation",
                "target_value": "flanking_facing_CoffeeTable",
                "tolerance": "±0.25m, ±20deg",
            },
            {
                "goal_id": "T3_G2",
                "goal_type": "move_orient",
                "target_object_id": "Chair_Beige_2",
                "target_part_id": "",
                "target_property": "transform.position_rotation",
                "target_value": "flanking_facing_CoffeeTable",
                "tolerance": "±0.25m, ±20deg",
            },
            {
                "goal_id": "T3_G3",
                "goal_type": "preserve",
                "target_object_id": "Chair_Blue_1,Chair_Blue_2",
                "target_part_id": "",
                "target_property": "transform",
                "target_value": "unchanged",
                "tolerance": "exact",
            },
        ),
    },
    {
        "id": "T4",
        "room_id": "T4_Desk",
        "scene_path": "Assets/Scenes/Study_T4_Desk.unity",
        "short": "Add Lamp",
        "title": "Create & Place a Modern Desk Lamp",
        "scored": True,
        "goal": "Create and place a small warm modern desk lamp flush on the empty right corner of the desk.",
        "acceptance": "Lamp rests flush on right desk corner with no floating gap or wood clipping.",
        "goals": (
            {
                "goal_id": "T4_G1",
                "goal_type": "create",
                "target_object_id": "DeskLamp",
                "target_part_id": "",
                "target_property": "object.exists",
                "target_value": "modern_desk_lamp",
                "tolerance": "recognizable_lamp",
            },
            {
                "goal_id": "T4_G2",
                "goal_type": "place",
                "target_object_id": "DeskLamp",
                "target_part_id": "StudyDesk.RightCorner",
                "target_property": "transform.position",
                "target_value": "empty_right_corner",
                "tolerance": "within_corner_quadrant",
            },
            {
                "goal_id": "T4_G3",
                "goal_type": "contact",
                "target_object_id": "DeskLamp",
                "target_part_id": "StudyDesk.TopSurface",
                "target_property": "bounds.min.y",
                "target_value": "flush_no_clip_no_float",
                "tolerance": "±0.02m",
            },
        ),
    },
)

TASK_BY_ID = {task["id"]: task for task in STUDY_TASKS}

# Keep the first 8 columns stable for backward compatibility with existing analyses/tests.
CSV_COLUMNS = (
    "session_id",
    "participant_id",
    "group",
    "experience",
    "order_index",
    "task_id",
    "scored",
    "status",
    # session / loaded metadata
    "trial_key",
    "platform",
    "modality",
    "modality_plan",
    "block_index",
    "gaze_enabled",
    "condition",
    "gaze_mode",
    "room_id",
    "room_sequence",
    "task_name",
    "task_order_index",
    "trial_index",
    "session_date",
    "build_version",
    "scene_version",
    "device_2d",
    "device_3d",
    "experimenter_id",
    "observer_id",
    # completion_time
    "elapsed_s",
    "completion_time_s",
    "trial_start_ts",
    "trial_end_ts",
    "completion_status",
    "active_user_time_s",
    "ai_wait_time_s",
    # task_success
    "task_success",
    "partial_success",
    "first_attempt_success",
    "goal_total",
    "goal_success_count",
    "goal_accuracy",
    # wrong_object_edits & error counts
    "wrong_object_edits",
    "wrong_object_edit",
    "wrong_object_edit_count",
    "unintended_change_count",
    "wrong_attribute_or_value",
    "error_events_total",
    # undo_stop & commands
    "command_count",
    "undo_count",
    "stop_count",
    "spoken_stop_count",
    "retry_count",
    "repair_count",
    # trial_quality
    "rescue",
    "technical_failure",
    "log_file",
    "scored_by",
    "notes",
    # session_control
    "interruption_text",
    "protocol_deviation",
    "quality_issue",
    "data_missing_flag",
    "withdrawn",
    "withdraw_stage",
    "withdraw_reason",
    # optional_system_logs
    "message_count",
    "model_retry_count",
    "gaze_fallback_count",
    "latency_ms",
    # unity_screen_recording
    "unity_screen_recording_path",
    "unity_screen_recording_start_ts",
    "unity_screen_recording_end_ts",
    "unity_screen_recording_duration_s",
    "unity_screen_recording_size_mb",
    "unity_screen_recording_compressed_path",
    "unity_screen_recording_codec",
    # recording_compression
    "video_codec",
    "crf",
    "preset",
    "resolution",
    "fps",
    "pixel_format",
    "audio",
    "movflags",
)

GOAL_CSV_COLUMNS = (
    "session_id",
    "participant_id",
    "trial_key",
    "platform",
    "modality",
    "block_index",
    "gaze_enabled",
    "condition",
    "room_id",
    "task_id",
    "task_order_index",
    "trial_index",
    "goal_id",
    "goal_type",
    "target_object_id",
    "target_part_id",
    "target_property",
    "target_value",
    "tolerance",
    "goal_success",
)

_PARTICIPANT_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_TRIAL_STATUSES = ("pending", "running", "passed", "partial", "failed")
_TERMINAL_STATUSES = ("passed", "partial", "failed")
_BUILD_VERSION_CACHE: str | None = None


def normalize_cli_mode(raw: str | None) -> str:
    """Turn CLI mode string ('test-2d', 'test-3d', 'product', or None) into an APP_MODES key."""
    if raw is None or raw == "product":
        return "product"
    mapping = {"test-2d": "test_2d", "test-3d": "test_3d", "test_2d": "test_2d", "test_3d": "test_3d"}
    if raw not in mapping:
        raise ValueError(f"Unknown mode: {raw}")
    return mapping[raw]


STUDIES_DIR_ENV = "GAZEVOICE_STUDIES_DIR"


def bundled_study_project(repo_root: Path | None = None) -> Path | None:
    """Return the pre-built study Unity project path if present in this checkout."""
    candidate = (repo_root or Path(__file__).resolve().parents[1]) / "unity_study_project"
    if (candidate / "Assets").is_dir() and (candidate / "ProjectSettings" / "ProjectVersion.txt").is_file():
        return candidate.resolve()
    return None


def default_studies_dir(fallback: Path | None = None, *, repo_root: Path | None = None) -> Path:
    """Return `<repo>/study_data` when running from a checkout so all study files live in the repo."""
    override = os.environ.get(STUDIES_DIR_ENV)
    if override:
        return Path(override).expanduser().resolve()
    root = (repo_root or Path(__file__).resolve().parents[1]).resolve()
    if (root / "pyproject.toml").is_file() or (root / ".git").exists():
        return (root / "study_data").resolve()
    if fallback is not None:
        return Path(fallback).resolve()
    return (Path.cwd() / "study_data").resolve()


def _is_valid_unity_project(path: Path) -> bool:
    return (path / "Assets").is_dir() and (path / "ProjectSettings" / "ProjectVersion.txt").is_file()


def apply_mode_settings(
    settings: Settings,
    app_mode: str,
    *,
    study_project: Path | None = None,
    gaze_mode: str | None = None,
    gaze_source: str | None = None,
) -> Settings:
    """Return effective Settings with testing-mode host lock, gaze default/override, and bundled study project."""
    if app_mode not in MODE_SPECS:
        raise ValueError(f"Unknown app mode: {app_mode}")
    spec = MODE_SPECS[app_mode]
    if not spec["testing"]:
        return settings
    updates: dict[str, Any] = {
        "voice_host": spec["voice_host"],
        "gaze_mode": gaze_mode if gaze_mode is not None else spec["gaze_mode"],
    }
    if gaze_source is not None:
        updates["gaze_source"] = gaze_source
    project = study_project if study_project is not None else bundled_study_project()
    if project is not None and _is_valid_unity_project(project):
        resolved = str(project.resolve())
        key = "unity_vr_project" if app_mode == "test_3d" else "unity_project"
        updates[key] = resolved
    return update_settings(settings, updates)


def detect_build_version() -> str:
    """Return GazeVoice version + short git SHA when available (cached once per process)."""
    global _BUILD_VERSION_CACHE
    if _BUILD_VERSION_CACHE is not None:
        return _BUILD_VERSION_CACHE
    version = __version__
    try:
        repo_root = Path(__file__).resolve().parents[1]
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=2,
        )
        sha = proc.stdout.strip()
        if proc.returncode == 0 and sha:
            version = f"{__version__}+{sha}"
    except (OSError, subprocess.TimeoutExpired):
        pass
    _BUILD_VERSION_CACHE = version
    return version


def default_devices(app_mode: str) -> tuple[str, str]:
    """Return platform-aware default (device_2d, device_3d) labels."""
    os_name = system_info()["name"]
    if app_mode == "test_2d":
        return (f"{os_name} Desktop · Mouse", "")
    if app_mode == "test_3d":
        return ("", f"{os_name} · Meta Quest VR (OpenXR Link)")
    return ("", "")


def condition_for_mode(app_mode: str, modality: str | None = None) -> str:
    prefix = "2d" if app_mode == "test_2d" else "3d" if app_mode == "test_3d" else "product"
    if modality in ("voice_only", "voice_gaze", "warmup"):
        return f"{prefix}_{modality}"
    if app_mode == "test_2d":
        return "2d_desktop"
    if app_mode == "test_3d":
        return "3d_vr"
    return "product"


def platform_for_mode(app_mode: str) -> str:
    if app_mode == "test_2d":
        return "2d_desktop"
    if app_mode == "test_3d":
        return "3d_vr"
    return "product"


def _iso_ts(ts: float | None) -> str:
    if ts is None:
        return ""
    return (datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=float(ts))).astimezone().isoformat(timespec="milliseconds")


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        last_exc: PermissionError | None = None
        for attempt in range(3):
            try:
                os.replace(tmp, path)
                return
            except PermissionError as exc:
                last_exc = exc
                time.sleep(0.05 * (attempt + 1))
        if last_exc is not None:
            raise last_exc
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _fresh_goals(task: dict[str, Any]) -> list[dict[str, Any]]:
    return [{**dict(g), "goal_success": False} for g in task.get("goals", ())]


def _fresh_trial(
    task: dict[str, Any],
    *,
    trial_key: str | None = None,
    modality: str = "warmup",
    block_index: int = 0,
    gaze_mode: str = "on",
    trial_index: int = 0,
    log_file: str = "",
    scored_by: str = "",
    compression: CompressionConfig | None = None,
) -> dict[str, Any]:
    key = trial_key or trial_key_for(task["id"], modality)
    return {
        "trial_key": key,
        "task_id": task["id"],
        "modality": modality,
        "block_index": int(block_index),
        "gaze_mode": gaze_mode,
        "gaze_enabled": gaze_mode != "off",
        "room_id": task.get("room_id", task["id"]),
        "scene_path": task.get("scene_path", ""),
        "task_name": task.get("title", task.get("short", task["id"])),
        "trial_index": trial_index,
        "scored": bool(task["scored"]),
        "status": "pending",
        "started_at": None,
        "finished_at": None,
        "elapsed_s": 0.0,
        "attempt_count": 0,
        "command_ids": [],
        "command_kinds": {},
        "command_ai_s": {},
        "command_latency_ms": {},
        "seen_failed_ids": [],
        "model_retry_ids": [],
        "gaze_fallback_ids": [],
        "command_count": 0,
        "undo_count": 0,
        "stop_count": 0,
        "wrong_object_edits": 0,
        "unintended_change_count": 0,
        "wrong_attribute_or_value": 0,
        "retry_count": 0,
        "repair_count": 0,
        "goals": _fresh_goals(task),
        "goals_touched": False,
        "rescue": False,
        "technical_failure": False,
        "log_file": log_file,
        "scored_by": scored_by,
        "notes": "",
        "recording": idle_recording_dict(compression),
    }


def _recount_commands(trial: dict[str, Any]) -> None:
    kinds: dict[str, str] = trial["command_kinds"]
    trial["command_count"] = sum(1 for cid in trial["command_ids"] if kinds.get(cid) != "ignore")
    trial["undo_count"] = sum(1 for kind in kinds.values() if kind == "undo")
    trial["stop_count"] = sum(1 for kind in kinds.values() if kind == "stop")


def _validate_nonneg_int(name: str, value: Any) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer.")
    return value


def _validate_bool(name: str, value: Any) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be true or false.")
    return value


def _validate_text(name: str, value: Any, max_len: int = 1000) -> str:
    if not isinstance(value, str) or len(value) > max_len:
        raise ValueError(f"{name} must be text up to {max_len} characters.")
    return value


def _is_gaze_fallback(gaze: Any) -> bool:
    if not isinstance(gaze, dict):
        return False
    if gaze.get("status") == "none" or gaze.get("not_on_screen") or gaze.get("error"):
        return True
    has_targets = bool(gaze.get("targets"))
    has_miss_point = any(isinstance(m, dict) and m.get("point") for m in (gaze.get("misses") or []))
    if not has_targets and not has_miss_point:
        return True
    if gaze.get("asked") and gaze.get("status") != "resolved":
        return True
    return False


def _session_compression(session: dict[str, Any]) -> CompressionConfig:
    raw = session.get("recording_compression") or {}
    return CompressionConfig(
        video_codec=str(raw.get("video_codec", "h264")),
        crf=int(raw.get("crf", 28)),
        preset=str(raw.get("preset", "medium")),
        resolution=str(raw.get("resolution", "1280x720")),
        fps=int(raw.get("fps", 30)),
        pixel_format=str(raw.get("pixel_format", "yuv420p")),
        audio=str(raw.get("audio", "none")),
        movflags=str(raw.get("movflags", "+faststart")),
    )


def _public_task(task: dict[str, Any]) -> dict[str, Any]:
    out = dict(task)
    out["goals"] = [dict(g) for g in task.get("goals", ())]
    return out


class StudyTracker:
    """In-memory + disk logger for one testing session in 2D or 3D mode."""

    def __init__(
        self,
        studies_dir: Path,
        app_mode: str = "product",
        bus: EventBus | None = None,
        clock: Callable[[], float] = time.time,
        recorder_factory: Callable[[], Any] | None = None,
    ) -> None:
        if app_mode not in MODE_SPECS:
            raise ValueError(f"Unknown app mode: {app_mode}")
        self.studies_dir = Path(studies_dir)
        self.app_mode = app_mode
        self.bus = bus
        self.clock = clock
        self._recorder = recorder_factory() if recorder_factory is not None else None
        self._recording_task_id: str | None = None
        self._lock = threading.RLock()
        self._session: dict[str, Any] | None = None
        if self.bus is not None:
            self.bus.add_listener(self._on_event)

    def _on_event(self, event) -> None:
        if event.kind == "voice.command" and isinstance(event.data, dict):
            self.record_voice_command(event.data)

    def _publish(self) -> None:
        if self.bus is not None:
            self.bus.publish("study.updated", self.snapshot())

    def _trial_view(self, trial: dict[str, Any], now: float) -> dict[str, Any]:
        elapsed = float(trial["elapsed_s"])
        if trial["status"] == "running" and trial["started_at"] is not None:
            elapsed = max(0.0, now - float(trial["started_at"]))
        completion_time_s = round(elapsed, 2)
        raw_ai_s = sum(float(v) for v in trial["command_ai_s"].values())
        ai_wait_time_s = round(min(completion_time_s, raw_ai_s) if completion_time_s > 0 else raw_ai_s, 2)
        active_user_time_s = round(max(0.0, completion_time_s - ai_wait_time_s), 2)
        goals = [dict(g) for g in trial["goals"]]
        goal_total = len(goals)
        goal_success_count = sum(1 for g in goals if g.get("goal_success"))
        goal_accuracy = round(goal_success_count / goal_total, 4) if goal_total else 0.0
        task_success = trial["status"] == "passed"
        partial_success = (trial["status"] == "partial") or (not task_success and 0 < goal_success_count < goal_total)
        wrong_count = int(trial["wrong_object_edits"])
        unintended = int(trial["unintended_change_count"])
        wrong_attr = int(trial["wrong_attribute_or_value"])
        error_events_total = wrong_count + unintended + wrong_attr
        first_attempt_success = bool(
            task_success
            and trial["undo_count"] == 0
            and trial["stop_count"] == 0
            and error_events_total == 0
            and trial["retry_count"] == 0
            and trial["repair_count"] == 0
            and not trial["rescue"]
        )
        lat_values = [float(v) for v in trial["command_latency_ms"].values()]
        latency_ms = round(sum(lat_values) / len(lat_values), 1) if lat_values else None
        rec = dict(trial["recording"])
        rec["compression"] = dict(rec.get("compression") or {})
        return {
            "trial_key": trial.get("trial_key", trial["task_id"]),
            "task_id": trial["task_id"],
            "modality": trial.get("modality", "warmup"),
            "block_index": int(trial.get("block_index", 0)),
            "gaze_mode": trial.get("gaze_mode", "on"),
            "gaze_enabled": bool(trial.get("gaze_enabled", trial.get("gaze_mode", "on") != "off")),
            "room_id": trial["room_id"],
            "scene_path": trial.get("scene_path", ""),
            "task_name": trial["task_name"],
            "trial_index": trial["trial_index"],
            "scored": trial["scored"],
            "status": trial["status"],
            "completion_status": trial["status"],
            "started_at": trial["started_at"],
            "finished_at": trial["finished_at"],
            "trial_start_ts": _iso_ts(trial["started_at"]),
            "trial_end_ts": _iso_ts(trial["finished_at"]),
            "elapsed_s": completion_time_s,
            "completion_time_s": completion_time_s,
            "active_user_time_s": active_user_time_s,
            "ai_wait_time_s": ai_wait_time_s,
            "task_success": task_success,
            "partial_success": partial_success,
            "first_attempt_success": first_attempt_success,
            "goals": goals,
            "goal_total": goal_total,
            "goal_success_count": goal_success_count,
            "goal_accuracy": goal_accuracy,
            "command_count": trial["command_count"],
            "message_count": trial["command_count"],
            "undo_count": trial["undo_count"],
            "stop_count": trial["stop_count"],
            "spoken_stop_count": trial["stop_count"],
            "retry_count": trial["retry_count"],
            "repair_count": trial["repair_count"],
            "wrong_object_edits": wrong_count,
            "wrong_object_edit": wrong_count > 0,
            "wrong_object_edit_count": wrong_count,
            "unintended_change_count": unintended,
            "wrong_attribute_or_value": wrong_attr,
            "error_events_total": error_events_total,
            "rescue": bool(trial["rescue"]),
            "technical_failure": bool(trial["technical_failure"]),
            "log_file": trial["log_file"],
            "scored_by": trial["scored_by"],
            "notes": trial["notes"],
            "model_retry_count": len(trial["model_retry_ids"]),
            "gaze_fallback_count": len(trial["gaze_fallback_ids"]),
            "latency_ms": latency_ms,
            "recording": rec,
        }

    def _summary_for_keys(self, session: dict[str, Any], keys: list[str], now: float) -> dict[str, Any]:
        scored_trials = [self._trial_view(session["trials"][k], now) for k in keys if k in session["trials"]]
        done = [t for t in scored_trials if t["status"] in _TERMINAL_STATUSES]
        passed = [t for t in scored_trials if t["status"] == "passed"]
        partial = [t for t in scored_trials if t["status"] == "partial"]
        failed = [t for t in scored_trials if t["status"] == "failed"]
        mean_time = round(sum(t["completion_time_s"] for t in done) / len(done), 2) if done else None
        mean_acc = round(sum(t["goal_accuracy"] for t in done) / len(done), 4) if done else None
        latencies = [t["latency_ms"] for t in scored_trials if t["latency_ms"] is not None]
        mean_latency = round(sum(latencies) / len(latencies), 1) if latencies else None
        return {
            "scored_total": len(scored_trials),
            "completed": len(done),
            "passed": len(passed),
            "partial": len(partial),
            "failed": len(failed),
            "mean_time_s": mean_time,
            "mean_goal_accuracy": mean_acc,
            "mean_latency_ms": mean_latency,
            "total_commands": sum(t["command_count"] for t in scored_trials),
            "total_undos": sum(t["undo_count"] for t in scored_trials),
            "total_stops": sum(t["stop_count"] for t in scored_trials),
            "total_wrong_edits": sum(t["wrong_object_edits"] for t in scored_trials),
            "total_errors": sum(t["error_events_total"] for t in scored_trials),
            "total_gaze_fallbacks": sum(t["gaze_fallback_count"] for t in scored_trials),
        }

    def _summary(self, session: dict[str, Any], now: float) -> dict[str, Any]:
        scored_keys = [k for k in session["trial_order"] if session["trials"][k]["scored"]]
        return self._summary_for_keys(session, scored_keys, now)

    def _block_summaries(self, session: dict[str, Any], now: float) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for mod in session.get("modality_blocks", ()):
            keys = [k for k in session["trial_order"] if session["trials"][k].get("modality") == mod]
            out[mod] = self._summary_for_keys(session, keys, now)
        return out

    def _resolve_trial_key_locked(self, key_or_task: str, modality: str | None = None) -> str:
        s = self._session
        assert s is not None
        if modality is not None:
            if modality not in ("warmup", *MODALITIES):
                raise ValueError(f"Unknown modality: {modality}")
            cand = trial_key_for(key_or_task, modality)
            if cand in s["trials"]:
                return cand
            raise ValueError(f"Trial '{cand}' is not part of this session's modality plan ({s['modality_plan']}).")
        if key_or_task in s["trials"]:
            return key_or_task
        mod, tid = split_trial_key(key_or_task)
        if tid not in TASK_BY_ID:
            raise ValueError(f"Unknown task_id: {key_or_task}")
        if mod is not None:
            cand = trial_key_for(tid, mod)
            if cand in s["trials"]:
                return cand
            raise ValueError(f"Trial '{cand}' is not part of this session's modality plan ({s['modality_plan']}).")
        active = s.get("active_task_id")
        if active and active in s["trials"] and s["trials"][active]["task_id"] == tid:
            return active
        # Match current gaze_mode if unambiguous, else first block in session order.
        want_mod = "voice_only" if s.get("gaze_mode") == "off" else "voice_gaze"
        preferred = trial_key_for(tid, want_mod)
        if preferred in s["trials"]:
            return preferred
        for block_mod in s.get("modality_blocks", ()):
            cand = trial_key_for(tid, block_mod)
            if cand in s["trials"]:
                return cand
        raise ValueError(f"Unknown task_id: {key_or_task}")

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            now = self.clock()
            session_view = None
            if self._session is not None:
                s = self._session
                session_view = {
                    "id": s["id"],
                    "app_mode": s["app_mode"],
                    "group": s["group"],
                    "platform": s["platform"],
                    "condition": s["condition"],
                    "modality_plan": s["modality_plan"],
                    "modality_blocks": list(s["modality_blocks"]),
                    "trial_order": list(s["trial_order"]),
                    "gaze_mode": s.get("gaze_mode", "on"),
                    "participant_id": s["participant_id"],
                    "experience": s["experience"],
                    "order_index": s["order_index"],
                    "task_order": list(s["task_order"]),
                    "room_sequence": s["room_sequence"],
                    "session_date": s["session_date"],
                    "build_version": s["build_version"],
                    "scene_version": s["scene_version"],
                    "device_2d": s["device_2d"],
                    "device_3d": s["device_3d"],
                    "experimenter_id": s["experimenter_id"],
                    "observer_id": s["observer_id"],
                    "record_screen": s["record_screen"],
                    "record_audio": s["record_audio"],
                    "recording_compression": dict(s["recording_compression"]),
                    "recording_task_id": self._recording_task_id,
                    "session_control": dict(s["session_control"]),
                    "started_at": s["started_at"],
                    "ended_at": s["ended_at"],
                    "active_task_id": s["active_task_id"],
                    "json_path": str(s["json_path"]),
                    "csv_path": str(s["csv_path"]),
                    "goals_csv_path": str(s["goals_csv_path"]),
                    "trials": {k: self._trial_view(t, now) for k, t in s["trials"].items()},
                    "summary": self._summary(s, now),
                    "block_summaries": self._block_summaries(s, now),
                }
            def_2d, def_3d = default_devices(self.app_mode)
            proj = bundled_study_project()
            return {
                "mode": dict(MODE_SPECS[self.app_mode]),
                "study_project": str(proj) if proj is not None else None,
                "studies_dir": str(self.studies_dir),
                "tasks": [_public_task(t) for t in STUDY_TASKS],
                "orders": [list(o) for o in LATIN_SQUARE_ORDERS],
                "modality_plans": [dict(p) for p in MODALITY_PLANS.values()],
                "modality_meta": {k: dict(v) for k, v in MODALITY_META.items()},
                "withdraw_stages": list(WITHDRAW_STAGES),
                "defaults": {
                    "scene_version": SCENE_VERSION,
                    "build_version": detect_build_version(),
                    "device_2d": def_2d,
                    "device_3d": def_3d,
                    "modality_plan": "both_voice_first",
                    "compression": CompressionConfig().to_dict(),
                },
                "recording_available": self._recorder is not None,
                "session": session_view,
            }

    def start_session(
        self,
        participant_id: str,
        experience: str = "novice",
        order_index: int = 0,
        *,
        modality_plan: str = "both_voice_first",
        experimenter_id: str = "",
        observer_id: str = "",
        device_2d: str | None = None,
        device_3d: str | None = None,
        scene_version: str = SCENE_VERSION,
        record_screen: bool = False,
        record_audio: bool = False,
        gaze_mode: str | None = None,
    ) -> dict[str, Any]:
        pid = str(participant_id or "").strip()
        if not _PARTICIPANT_RE.fullmatch(pid):
            raise ValueError("Participant ID must be 1-32 letters, numbers, '-' or '_'.")
        if experience not in EXPERIENCES:
            raise ValueError(f"Experience must be one of {', '.join(EXPERIENCES)}.")
        if not isinstance(order_index, int) or isinstance(order_index, bool) or not (0 <= order_index < len(LATIN_SQUARE_ORDERS)):
            raise ValueError(f"order_index must be 0..{len(LATIN_SQUARE_ORDERS) - 1}.")
        if modality_plan not in MODALITY_PLANS:
            raise ValueError(f"modality_plan must be one of {', '.join(MODALITY_PLANS)}.")
        plan_spec = MODALITY_PLANS[modality_plan]
        modality_blocks = tuple(plan_spec["blocks"])
        default_gaze = MODALITY_META[modality_blocks[0]]["gaze_mode"]
        eff_gaze_mode = default_gaze if gaze_mode is None else gaze_mode
        if eff_gaze_mode not in ("off", "shadow", "on"):
            raise ValueError("gaze_mode must be off, shadow or on.")
        exp_id = _validate_text("experimenter_id", str(experimenter_id or "").strip(), 64)
        obs_id = _validate_text("observer_id", str(observer_id or "").strip(), 64)
        scene_ver = _validate_text("scene_version", str(scene_version or SCENE_VERSION).strip(), 64) or SCENE_VERSION
        rec_screen = _validate_bool("record_screen", record_screen)
        rec_audio = _validate_bool("record_audio", record_audio)
        def_2d, def_3d = default_devices(self.app_mode)
        dev_2d = _validate_text("device_2d", def_2d if device_2d is None else str(device_2d).strip(), 120)
        dev_3d = _validate_text("device_3d", def_3d if device_3d is None else str(device_3d).strip(), 120)
        compression = CompressionConfig(audio="aac 64k" if rec_audio else "none")

        with self._lock:
            if self._recorder is not None and self._recording_task_id is not None:
                self._stop_recording_locked(self._recording_task_id, compress=False)
            now = self.clock()
            stamp = datetime.fromtimestamp(now).strftime("%Y%m%d-%H%M%S")
            group = MODE_SPECS[self.app_mode]["group"] or "product"
            plan_tag = modality_plan if modality_plan in ("voice_only", "voice_gaze") else "both"
            session_id = f"{stamp}_{group}_{plan_tag}_{pid}"
            json_path = self.studies_dir / f"{session_id}.json"
            csv_path = self.studies_dir / f"{session_id}_trials.csv"
            goals_csv_path = self.studies_dir / f"{session_id}_goals.csv"
            task_order = list(LATIN_SQUARE_ORDERS[order_index])
            ordered_rooms = ["W0", *task_order]
            room_sequence = "->".join(TASK_BY_ID[tid]["room_id"] for tid in ordered_rooms)

            trial_order: list[str] = ["W0"]
            trials: dict[str, dict[str, Any]] = {
                "W0": _fresh_trial(
                    TASK_BY_ID["W0"],
                    trial_key="W0",
                    modality="warmup",
                    block_index=0,
                    gaze_mode=eff_gaze_mode,
                    trial_index=0,
                    log_file=str(json_path),
                    scored_by=exp_id,
                    compression=compression,
                )
            }
            t_idx = 1
            for block_idx, mod in enumerate(modality_blocks, start=1):
                mod_gaze = MODALITY_META[mod]["gaze_mode"]
                for tid in task_order:
                    tkey = trial_key_for(tid, mod)
                    trial_order.append(tkey)
                    trials[tkey] = _fresh_trial(
                        TASK_BY_ID[tid],
                        trial_key=tkey,
                        modality=mod,
                        block_index=block_idx,
                        gaze_mode=mod_gaze,
                        trial_index=t_idx,
                        log_file=str(json_path),
                        scored_by=exp_id,
                        compression=compression,
                    )
                    t_idx += 1

            self._session = {
                "id": session_id,
                "app_mode": self.app_mode,
                "group": group,
                "platform": platform_for_mode(self.app_mode),
                "condition": condition_for_mode(self.app_mode, modality_blocks[0] if len(modality_blocks) == 1 else None),
                "modality_plan": modality_plan,
                "modality_blocks": list(modality_blocks),
                "trial_order": trial_order,
                "gaze_mode": eff_gaze_mode,
                "participant_id": pid,
                "experience": experience,
                "order_index": order_index,
                "task_order": task_order,
                "room_sequence": room_sequence,
                "session_date": datetime.fromtimestamp(now).strftime("%Y-%m-%d"),
                "build_version": detect_build_version(),
                "scene_version": scene_ver,
                "device_2d": dev_2d,
                "device_3d": dev_3d,
                "experimenter_id": exp_id,
                "observer_id": obs_id,
                "record_screen": rec_screen,
                "record_audio": rec_audio,
                "recording_compression": compression.to_dict(),
                "session_control": {
                    "interruption_text": "",
                    "protocol_deviation": False,
                    "quality_issue": False,
                    "data_missing_flag": False,
                    "withdrawn": False,
                    "withdraw_stage": "",
                    "withdraw_reason": "",
                },
                "started_at": now,
                "ended_at": None,
                "active_task_id": None,
                "json_path": json_path,
                "csv_path": csv_path,
                "goals_csv_path": goals_csv_path,
                "trials": trials,
            }
            self._persist_locked(write_csv=True, update_master=False)
            snap = self.snapshot()
        self._publish()
        return snap

    def update_session(
        self,
        *,
        interruption_text: str | None = None,
        protocol_deviation: bool | None = None,
        quality_issue: bool | None = None,
        data_missing_flag: bool | None = None,
        withdrawn: bool | None = None,
        withdraw_stage: str | None = None,
        withdraw_reason: str | None = None,
        experimenter_id: str | None = None,
        observer_id: str | None = None,
        device_2d: str | None = None,
        device_3d: str | None = None,
        record_screen: bool | None = None,
        record_audio: bool | None = None,
        gaze_mode: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if self._session is None:
                raise ValueError("Start a participant session first.")
            s = self._session
            ctrl = s["session_control"]
            if interruption_text is not None:
                ctrl["interruption_text"] = _validate_text("interruption_text", interruption_text, 1000)
            if protocol_deviation is not None:
                ctrl["protocol_deviation"] = _validate_bool("protocol_deviation", protocol_deviation)
            if quality_issue is not None:
                ctrl["quality_issue"] = _validate_bool("quality_issue", quality_issue)
            if data_missing_flag is not None:
                ctrl["data_missing_flag"] = _validate_bool("data_missing_flag", data_missing_flag)
            if withdrawn is not None:
                ctrl["withdrawn"] = _validate_bool("withdrawn", withdrawn)
            if withdraw_stage is not None:
                stage = _validate_text("withdraw_stage", withdraw_stage.strip(), 32)
                if stage not in WITHDRAW_STAGES:
                    raise ValueError(f"withdraw_stage must be one of {', '.join(w or 'none' for w in WITHDRAW_STAGES)}.")
                ctrl["withdraw_stage"] = stage
            if withdraw_reason is not None:
                ctrl["withdraw_reason"] = _validate_text("withdraw_reason", withdraw_reason, 500)
            if experimenter_id is not None:
                s["experimenter_id"] = _validate_text("experimenter_id", experimenter_id.strip(), 64)
            if observer_id is not None:
                s["observer_id"] = _validate_text("observer_id", observer_id.strip(), 64)
            if device_2d is not None:
                s["device_2d"] = _validate_text("device_2d", device_2d.strip(), 120)
            if device_3d is not None:
                s["device_3d"] = _validate_text("device_3d", device_3d.strip(), 120)
            if record_screen is not None:
                s["record_screen"] = _validate_bool("record_screen", record_screen)
            if record_audio is not None:
                rec_audio = _validate_bool("record_audio", record_audio)
                s["record_audio"] = rec_audio
                s["recording_compression"] = CompressionConfig(audio="aac 64k" if rec_audio else "none").to_dict()
            if gaze_mode is not None:
                if gaze_mode not in ("off", "shadow", "on"):
                    raise ValueError("gaze_mode must be off, shadow or on.")
                s["gaze_mode"] = gaze_mode
                w0 = s["trials"].get("W0")
                if w0 is not None and w0["status"] in ("pending", "running"):
                    w0["gaze_mode"] = gaze_mode
                    w0["gaze_enabled"] = gaze_mode != "off"
            self._persist_locked(write_csv=True, update_master=bool(s["ended_at"]))
            snap = self.snapshot()
        self._publish()
        return snap

    def end_session(self) -> dict[str, Any]:
        with self._lock:
            if self._session is None:
                raise ValueError("No study session is active.")
            s = self._session
            now = self.clock()
            active = s["active_task_id"]
            if active is not None:
                trial = s["trials"][active]
                if trial["status"] == "running" and trial["started_at"] is not None:
                    trial["elapsed_s"] = max(0.0, now - float(trial["started_at"]))
                    trial["finished_at"] = now
                    trial["status"] = "failed"
                if self._recording_task_id == active:
                    self._stop_recording_locked(active, compress=True)
                s["active_task_id"] = None
            elif self._recording_task_id is not None:
                self._stop_recording_locked(self._recording_task_id, compress=True)
            s["ended_at"] = now
            self._persist_locked(write_csv=True, update_master=True)
            snap = self.snapshot()
        self._publish()
        return snap

    def _start_recording_locked(self, trial_key: str) -> None:
        if self._recorder is None or self._session is None:
            return
        s = self._session
        trial = s["trials"][trial_key]
        attempt = max(1, int(trial["attempt_count"]))
        safe_key = trial_key.replace(":", "_")
        stem = f"{s['id']}_{safe_key}_{attempt}"
        out_dir = self.studies_dir / "recordings"
        try:
            rec_state = self._recorder.start(out_dir, stem, config=_session_compression(s), clock=self.clock)
        except Exception as exc:  # noqa: BLE001 - recording failures never abort a study trial
            rec_state = idle_recording_dict(_session_compression(s))
            rec_state["status"] = "error"
            rec_state["error"] = f"Screen recording error: {exc}"
        trial["recording"] = rec_state
        self._recording_task_id = trial_key if rec_state.get("status") == "recording" else None

    def _stop_recording_locked(self, task_id: str, *, compress: bool = True) -> None:
        if self._recorder is None or self._session is None:
            self._recording_task_id = None
            return
        s = self._session
        session_id = s["id"]
        trial = s["trials"][task_id]
        self._recording_task_id = None

        def _on_compressed(updated: dict[str, Any]) -> None:
            with self._lock:
                cur = self._session
                if cur is None or cur["id"] != session_id:
                    return
                cur["trials"][task_id]["recording"] = updated
                self._persist_locked(write_csv=True, update_master=bool(cur["ended_at"]))
            self._publish()

        try:
            rec_state = self._recorder.stop(
                on_compressed=_on_compressed if compress else None,
                compress=compress,
                clock=self.clock,
            )
        except Exception as exc:  # noqa: BLE001
            rec_state = dict(trial["recording"])
            rec_state["status"] = "error"
            rec_state["error"] = f"Couldn't stop screen recording: {exc}"
        trial["recording"] = rec_state

    def recording_action(self, action: str, task_id: str | None = None, *, modality: str | None = None) -> dict[str, Any]:
        """Manually start or stop screen recording for a trial without changing trial timing."""
        with self._lock:
            if self._session is None:
                raise ValueError("Start a participant session first.")
            raw_target = task_id or self._recording_task_id or self._session["active_task_id"]
            if not raw_target:
                raise ValueError("Specify a valid trial_key or task_id (W0, T1, T2, T3, or T4).")
            target = self._resolve_trial_key_locked(raw_target, modality=modality)
            if action == "start":
                if self._recorder is None:
                    raise ValueError("Screen recorder is unavailable in this environment.")
                if self._recording_task_id and self._recording_task_id != target:
                    self._stop_recording_locked(self._recording_task_id, compress=True)
                self._start_recording_locked(target)
            elif action == "stop":
                self._stop_recording_locked(self._recording_task_id or target, compress=True)
            else:
                raise ValueError("action must be 'start' or 'stop'.")
            self._persist_locked(write_csv=True, update_master=bool(self._session["ended_at"]))
            snap = self.snapshot()
        self._publish()
        return snap

    def shutdown(self) -> None:
        if self._recorder is not None:
            try:
                self._recorder.shutdown()
            except Exception:  # noqa: BLE001
                pass

    def _apply_goals(self, trial: dict[str, Any], goals_payload: Any) -> None:
        if isinstance(goals_payload, dict):
            mapping = goals_payload
        elif isinstance(goals_payload, list):
            mapping = {}
            for item in goals_payload:
                if not isinstance(item, dict) or not isinstance(item.get("goal_id"), str):
                    raise ValueError("Each goal update must include goal_id and goal_success.")
                mapping[item["goal_id"]] = item.get("goal_success")
        else:
            raise ValueError("goals must be an object or list of goal updates.")
        valid_ids = {g["goal_id"] for g in trial["goals"]}
        for gid, val in mapping.items():
            if gid not in valid_ids:
                raise ValueError(f"Unknown goal_id '{gid}' for task {trial['task_id']}.")
            _validate_bool(f"goal {gid}", val)
        for g in trial["goals"]:
            if g["goal_id"] in mapping:
                g["goal_success"] = bool(mapping[g["goal_id"]])
        trial["goals_touched"] = True

    def task_action(
        self,
        action: str,
        task_id: str,
        *,
        modality: str | None = None,
        wrong_object_edits: int | None = None,
        wrong_object_edit_count: int | None = None,
        unintended_change_count: int | None = None,
        wrong_attribute_or_value: int | None = None,
        retry_count: int | None = None,
        repair_count: int | None = None,
        rescue: bool | None = None,
        technical_failure: bool | None = None,
        scored_by: str | None = None,
        notes: str | None = None,
        goals: dict[str, bool] | list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if self._session is None:
                raise ValueError("Start a participant session first.")
            s = self._session
            tkey = self._resolve_trial_key_locked(task_id, modality=modality)
            trial = s["trials"][tkey]
            base_task_id = trial["task_id"]
            now = self.clock()
            if action == "start":
                if s["active_task_id"] and s["active_task_id"] != tkey:
                    raise ValueError(f"Finish or reset {s['active_task_id']} before starting {tkey}.")
                trial["status"] = "running"
                trial["started_at"] = now
                trial["finished_at"] = None
                trial["elapsed_s"] = 0.0
                trial["attempt_count"] = int(trial.get("attempt_count", 0)) + 1
                if trial["modality"] in ("voice_only", "voice_gaze"):
                    mod_gaze = MODALITY_META[trial["modality"]]["gaze_mode"]
                    trial["gaze_mode"] = mod_gaze
                    trial["gaze_enabled"] = mod_gaze != "off"
                    s["gaze_mode"] = mod_gaze
                else:
                    # Warm-up records whatever live gaze mode the experimenter currently chose.
                    trial["gaze_mode"] = s.get("gaze_mode", "on")
                    trial["gaze_enabled"] = trial["gaze_mode"] != "off"
                s["active_task_id"] = tkey
                if s["record_screen"] and self._recorder is not None:
                    self._start_recording_locked(tkey)
            elif action in ("complete", "partial", "fail"):
                if trial["status"] == "running" and trial["started_at"] is not None:
                    trial["elapsed_s"] = max(0.0, now - float(trial["started_at"]))
                trial["finished_at"] = now
                status_map = {"complete": "passed", "partial": "partial", "fail": "failed"}
                trial["status"] = status_map[action]
                if s["active_task_id"] == tkey:
                    s["active_task_id"] = None
                if self._recording_task_id == tkey:
                    self._stop_recording_locked(tkey, compress=True)
            elif action == "reset":
                if self._recording_task_id == tkey:
                    self._stop_recording_locked(tkey, compress=False)
                trial = _fresh_trial(
                    TASK_BY_ID[base_task_id],
                    trial_key=tkey,
                    modality=trial["modality"],
                    block_index=trial["block_index"],
                    gaze_mode=trial["gaze_mode"],
                    trial_index=trial["trial_index"],
                    log_file=str(s["json_path"]),
                    scored_by=s["experimenter_id"],
                    compression=_session_compression(s),
                )
                s["trials"][tkey] = trial
                if s["active_task_id"] == tkey:
                    s["active_task_id"] = None
            elif action == "adjust":
                pass
            else:
                raise ValueError(f"Unknown task action: {action}")

            if goals is not None:
                self._apply_goals(trial, goals)
            elif action == "complete" and not trial["goals_touched"] and not any(g["goal_success"] for g in trial["goals"]):
                # Convenience: passing a trial directly without toggling goals marks all sub-goals passed.
                for g in trial["goals"]:
                    g["goal_success"] = True

            eff_wrong = wrong_object_edit_count if wrong_object_edit_count is not None else wrong_object_edits
            if eff_wrong is not None:
                trial["wrong_object_edits"] = _validate_nonneg_int("wrong_object_edits", eff_wrong)
            if unintended_change_count is not None:
                trial["unintended_change_count"] = _validate_nonneg_int("unintended_change_count", unintended_change_count)
            if wrong_attribute_or_value is not None:
                trial["wrong_attribute_or_value"] = _validate_nonneg_int("wrong_attribute_or_value", wrong_attribute_or_value)
            if retry_count is not None:
                trial["retry_count"] = _validate_nonneg_int("retry_count", retry_count)
            if repair_count is not None:
                trial["repair_count"] = _validate_nonneg_int("repair_count", repair_count)
            if rescue is not None:
                trial["rescue"] = _validate_bool("rescue", rescue)
            if technical_failure is not None:
                trial["technical_failure"] = _validate_bool("technical_failure", technical_failure)
            if scored_by is not None:
                trial["scored_by"] = _validate_text("scored_by", scored_by.strip(), 64)
            if notes is not None:
                trial["notes"] = _validate_text("notes", notes, 1000)

            self._persist_locked(write_csv=True, update_master=bool(s["ended_at"]))
            snap = self.snapshot()
        self._publish()
        return snap

    def record_voice_command(self, record: dict[str, Any]) -> None:
        cmd_id = record.get("id")
        if not isinstance(cmd_id, str) or not cmd_id:
            return
        with self._lock:
            if self._session is None or self._session["active_task_id"] is None:
                return
            trial = self._session["trials"][self._session["active_task_id"]]
            if cmd_id not in trial["command_ids"]:
                trial["command_ids"].append(cmd_id)
            stage = record.get("stage")
            ignored = stage == "ignored" or record.get("kind") == "ignore"
            if ignored:
                trial["command_kinds"][cmd_id] = "ignore"
                trial["command_ai_s"].pop(cmd_id, None)
                trial["command_latency_ms"].pop(cmd_id, None)
            else:
                kind = record.get("kind")
                if isinstance(kind, str) and kind:
                    trial["command_kinds"][cmd_id] = kind
                elif cmd_id not in trial["command_kinds"]:
                    trial["command_kinds"][cmd_id] = ""

                timings = record.get("timings")
                if isinstance(timings, dict):
                    stage_sum = sum(
                        float(timings[k])
                        for k in ("stt", "route", "picture", "refine", "edit")
                        if isinstance(timings.get(k), (int, float)) and not isinstance(timings.get(k), bool)
                    )
                    total_v = timings.get("total")
                    has_total = isinstance(total_v, (int, float)) and not isinstance(total_v, bool)
                    if stage_sum > 0:
                        trial["command_ai_s"][cmd_id] = stage_sum
                    elif has_total:
                        trial["command_ai_s"][cmd_id] = float(total_v)
                    if has_total:
                        trial["command_latency_ms"][cmd_id] = float(total_v) * 1000.0

                if stage == "failed" or bool(record.get("fallback")) or bool(record.get("refine_error")):
                    if cmd_id not in trial["model_retry_ids"]:
                        trial["model_retry_ids"].append(cmd_id)
                if stage == "failed" and cmd_id not in trial["seen_failed_ids"]:
                    trial["seen_failed_ids"].append(cmd_id)
                    trial["retry_count"] = int(trial["retry_count"]) + 1
                if _is_gaze_fallback(record.get("gaze")) and cmd_id not in trial["gaze_fallback_ids"]:
                    trial["gaze_fallback_ids"].append(cmd_id)

            _recount_commands(trial)
            self._persist_locked(write_csv=False, update_master=False)
        self._publish()

    def _rows_for_session(self, s: dict[str, Any], now: float, *, scored_only: bool = False) -> list[dict[str, Any]]:
        ordered_keys = [
            k for k in s["trial_order"]
            if (not scored_only) or s["trials"][k]["scored"]
        ]
        ctrl = s["session_control"]
        rows = []
        for tkey in ordered_keys:
            tv = self._trial_view(s["trials"][tkey], now)
            rec = tv["recording"]
            comp = rec.get("compression") or s["recording_compression"]
            mod = tv["modality"]
            rows.append({
                "session_id": s["id"],
                "participant_id": s["participant_id"],
                "group": s["group"],
                "experience": s["experience"],
                "order_index": s["order_index"],
                "task_id": tv["task_id"],
                "scored": int(tv["scored"]),
                "status": tv["status"] if tv["status"] in _TRIAL_STATUSES else "pending",
                "trial_key": tv["trial_key"],
                "platform": s["platform"],
                "modality": mod,
                "modality_plan": s["modality_plan"],
                "block_index": tv["block_index"],
                "gaze_enabled": int(tv["gaze_enabled"]),
                "condition": condition_for_mode(s["app_mode"], mod),
                "gaze_mode": tv["gaze_mode"],
                "room_id": tv["room_id"],
                "room_sequence": s["room_sequence"],
                "task_name": tv["task_name"],
                "task_order_index": s["order_index"],
                "trial_index": tv["trial_index"],
                "session_date": s["session_date"],
                "build_version": s["build_version"],
                "scene_version": s["scene_version"],
                "device_2d": s["device_2d"],
                "device_3d": s["device_3d"],
                "experimenter_id": s["experimenter_id"],
                "observer_id": s["observer_id"],
                "elapsed_s": f"{tv['elapsed_s']:.2f}",
                "completion_time_s": f"{tv['completion_time_s']:.2f}",
                "trial_start_ts": tv["trial_start_ts"],
                "trial_end_ts": tv["trial_end_ts"],
                "completion_status": tv["completion_status"],
                "active_user_time_s": f"{tv['active_user_time_s']:.2f}",
                "ai_wait_time_s": f"{tv['ai_wait_time_s']:.2f}",
                "task_success": int(tv["task_success"]),
                "partial_success": int(tv["partial_success"]),
                "first_attempt_success": int(tv["first_attempt_success"]),
                "goal_total": tv["goal_total"],
                "goal_success_count": tv["goal_success_count"],
                "goal_accuracy": f"{tv['goal_accuracy']:.4f}",
                "wrong_object_edits": tv["wrong_object_edits"],
                "wrong_object_edit": int(tv["wrong_object_edit"]),
                "wrong_object_edit_count": tv["wrong_object_edit_count"],
                "unintended_change_count": tv["unintended_change_count"],
                "wrong_attribute_or_value": tv["wrong_attribute_or_value"],
                "error_events_total": tv["error_events_total"],
                "command_count": tv["command_count"],
                "undo_count": tv["undo_count"],
                "stop_count": tv["stop_count"],
                "spoken_stop_count": tv["spoken_stop_count"],
                "retry_count": tv["retry_count"],
                "repair_count": tv["repair_count"],
                "rescue": int(tv["rescue"]),
                "technical_failure": int(tv["technical_failure"]),
                "log_file": tv["log_file"],
                "scored_by": tv["scored_by"],
                "notes": tv["notes"],
                "interruption_text": ctrl["interruption_text"],
                "protocol_deviation": int(ctrl["protocol_deviation"]),
                "quality_issue": int(ctrl["quality_issue"]),
                "data_missing_flag": int(ctrl["data_missing_flag"]),
                "withdrawn": int(ctrl["withdrawn"]),
                "withdraw_stage": ctrl["withdraw_stage"],
                "withdraw_reason": ctrl["withdraw_reason"],
                "message_count": tv["message_count"],
                "model_retry_count": tv["model_retry_count"],
                "gaze_fallback_count": tv["gaze_fallback_count"],
                "latency_ms": "" if tv["latency_ms"] is None else f"{tv['latency_ms']:.1f}",
                "unity_screen_recording_path": rec.get("unity_screen_recording_path", ""),
                "unity_screen_recording_start_ts": rec.get("unity_screen_recording_start_ts", ""),
                "unity_screen_recording_end_ts": rec.get("unity_screen_recording_end_ts", ""),
                "unity_screen_recording_duration_s": (
                    "" if rec.get("unity_screen_recording_duration_s") is None
                    else f"{rec['unity_screen_recording_duration_s']:.2f}"
                ),
                "unity_screen_recording_size_mb": (
                    "" if rec.get("unity_screen_recording_size_mb") is None
                    else f"{rec['unity_screen_recording_size_mb']:.3f}"
                ),
                "unity_screen_recording_compressed_path": rec.get("unity_screen_recording_compressed_path", ""),
                "unity_screen_recording_codec": rec.get("unity_screen_recording_codec", ""),
                "video_codec": comp.get("video_codec", "h264"),
                "crf": comp.get("crf", 28),
                "preset": comp.get("preset", "medium"),
                "resolution": comp.get("resolution", "1280x720"),
                "fps": comp.get("fps", 30),
                "pixel_format": comp.get("pixel_format", "yuv420p"),
                "audio": comp.get("audio", "none"),
                "movflags": comp.get("movflags", "+faststart"),
            })
        return rows

    def _goal_rows_for_session(self, s: dict[str, Any], *, scored_only: bool = False) -> list[dict[str, Any]]:
        ordered_keys = [
            k for k in s["trial_order"]
            if (not scored_only) or s["trials"][k]["scored"]
        ]
        rows = []
        for tkey in ordered_keys:
            trial = s["trials"][tkey]
            mod = trial.get("modality", "warmup")
            for goal in trial["goals"]:
                rows.append({
                    "session_id": s["id"],
                    "participant_id": s["participant_id"],
                    "trial_key": tkey,
                    "platform": s["platform"],
                    "modality": mod,
                    "block_index": int(trial.get("block_index", 0)),
                    "gaze_enabled": int(bool(trial.get("gaze_enabled", True))),
                    "condition": condition_for_mode(s["app_mode"], mod),
                    "room_id": trial["room_id"],
                    "task_id": trial["task_id"],
                    "task_order_index": s["order_index"],
                    "trial_index": trial["trial_index"],
                    "goal_id": goal["goal_id"],
                    "goal_type": goal["goal_type"],
                    "target_object_id": goal["target_object_id"],
                    "target_part_id": goal["target_part_id"],
                    "target_property": goal["target_property"],
                    "target_value": goal["target_value"],
                    "tolerance": goal["tolerance"],
                    "goal_success": int(bool(goal.get("goal_success"))),
                })
        return rows

    def export_csv(self) -> str:
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, lineterminator="\n")
        writer.writeheader()
        with self._lock:
            if self._session is not None:
                for row in self._rows_for_session(self._session, self.clock(), scored_only=False):
                    writer.writerow(row)
        return buf.getvalue()

    def export_goals_csv(self) -> str:
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=GOAL_CSV_COLUMNS, lineterminator="\n")
        writer.writeheader()
        with self._lock:
            if self._session is not None:
                for row in self._goal_rows_for_session(self._session, scored_only=False):
                    writer.writerow(row)
        return buf.getvalue()

    def _persist_locked(self, *, write_csv: bool, update_master: bool) -> None:
        s = self._session
        if s is None:
            return
        now = self.clock()
        payload = {
            "id": s["id"],
            "app_mode": s["app_mode"],
            "group": s["group"],
            "platform": s["platform"],
            "condition": s["condition"],
            "modality_plan": s["modality_plan"],
            "modality_blocks": list(s["modality_blocks"]),
            "trial_order": list(s["trial_order"]),
            "gaze_mode": s.get("gaze_mode", "on"),
            "participant_id": s["participant_id"],
            "experience": s["experience"],
            "order_index": s["order_index"],
            "task_order": list(s["task_order"]),
            "room_sequence": s["room_sequence"],
            "session_date": s["session_date"],
            "build_version": s["build_version"],
            "scene_version": s["scene_version"],
            "device_2d": s["device_2d"],
            "device_3d": s["device_3d"],
            "experimenter_id": s["experimenter_id"],
            "observer_id": s["observer_id"],
            "record_screen": s["record_screen"],
            "record_audio": s["record_audio"],
            "recording_compression": dict(s["recording_compression"]),
            "session_control": dict(s["session_control"]),
            "started_at": s["started_at"],
            "ended_at": s["ended_at"],
            "active_task_id": s["active_task_id"],
            "trials": {tid: dict(t) for tid, t in s["trials"].items()},
            "summary": self._summary(s, now),
            "block_summaries": self._block_summaries(s, now),
        }
        _atomic_write(s["json_path"], json.dumps(payload, indent=2))
        if write_csv:
            _atomic_write(s["csv_path"], self.export_csv())
            _atomic_write(s["goals_csv_path"], self.export_goals_csv())
        if update_master:
            self._write_master_csv_locked(s, now)
            self._write_master_goals_csv_locked(s)

    def _write_master_csv_locked(self, s: dict[str, Any], now: float) -> None:
        master = self.studies_dir / "study_trials_master.csv"
        existing: list[dict[str, str]] = []
        if master.is_file():
            with master.open("r", encoding="utf-8", newline="") as handle:
                for row in csv.DictReader(handle):
                    if row.get("session_id") != s["id"]:
                        existing.append({col: row.get(col, "") for col in CSV_COLUMNS})
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for row in existing:
            writer.writerow(row)
        for row in self._rows_for_session(s, now, scored_only=True):
            writer.writerow(row)
        _atomic_write(master, buf.getvalue())

    def _write_master_goals_csv_locked(self, s: dict[str, Any]) -> None:
        master = self.studies_dir / "study_goals_master.csv"
        existing: list[dict[str, str]] = []
        if master.is_file():
            with master.open("r", encoding="utf-8", newline="") as handle:
                for row in csv.DictReader(handle):
                    if row.get("session_id") != s["id"]:
                        existing.append({col: row.get(col, "") for col in GOAL_CSV_COLUMNS})
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=GOAL_CSV_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for row in existing:
            writer.writerow(row)
        for row in self._goal_rows_for_session(s, scored_only=True):
            writer.writerow(row)
        _atomic_write(master, buf.getvalue())
