"""Testing modes (2D Unity Desktop vs. 3D Unity VR) and between-subjects study session logging."""

from __future__ import annotations

import csv
import io
import json
import os
import re
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .events import EventBus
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
        "locked_settings": ("voice_host", "gaze_mode"),
        "subtitle": "Between-subjects Group A: Unity Desktop SceneView with 2D gaze + voice.",
    },
    "test_3d": {
        "id": "test_3d",
        "label": "3D Testing · Unity VR",
        "badge": "3D TEST · GROUP B",
        "testing": True,
        "group": "3d",
        "voice_host": "unity_vr",
        "gaze_mode": "on",
        "locked_settings": ("voice_host", "gaze_mode"),
        "subtitle": "Between-subjects Group B: Unity VR headset with 3D gaze + voice.",
    },
}

EXPERIENCES = ("novice", "experienced")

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
        "short": "Warm-Up",
        "title": "Practice Selection & Undo (Not Scored)",
        "scored": False,
        "goal": "Look at a non-test object, change its color by voice, then try saying 'Undo'.",
        "acceptance": "Confirm gaze focus and voice round-trip work comfortably before starting T1-T4.",
    },
    {
        "id": "T1",
        "short": "Resize Vase",
        "title": "Resize & Rotate Only the Middle Vase",
        "scored": True,
        "goal": "Rotate ONLY the middle white vase 90 degrees and scale it 1.5x taller on the credenza.",
        "acceptance": "Middle vase rotated ~90 deg & ~1.5x taller; left & right vases untouched.",
    },
    {
        "id": "T2",
        "short": "Recolor Sofa",
        "title": "Recolor Modular Sofa Cushions & Frame",
        "scored": True,
        "goal": "Recolor the 3 seat cushions red, yellow, and blue, and turn the outer frame deep green.",
        "acceptance": "Each cushion has its distinct target color; backrest/armrests/base are deep green.",
    },
    {
        "id": "T3",
        "short": "Move Chairs",
        "title": "Move Both Beige Chairs to Coffee Table",
        "scored": True,
        "goal": "Move ONLY the 2 warm-beige dining chairs to flank and face the coffee table on the rug.",
        "acceptance": "Both beige chairs placed flush facing coffee table; 2 dark-blue chairs untouched.",
    },
    {
        "id": "T4",
        "short": "Add Lamp",
        "title": "Create & Place a Modern Desk Lamp",
        "scored": True,
        "goal": "Create and place a small warm modern desk lamp flush on the empty right corner of the desk.",
        "acceptance": "Lamp rests flush on right desk corner with no floating gap or wood clipping.",
    },
)

TASK_BY_ID = {task["id"]: task for task in STUDY_TASKS}
CSV_COLUMNS = (
    "session_id",
    "participant_id",
    "group",
    "experience",
    "order_index",
    "task_id",
    "scored",
    "status",
    "elapsed_s",
    "command_count",
    "undo_count",
    "stop_count",
    "wrong_object_edits",
    "notes",
)
_PARTICIPANT_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_TRIAL_STATUSES = ("pending", "running", "passed", "failed")


def normalize_cli_mode(raw: str | None) -> str:
    """Turn CLI mode string ('test-2d', 'test-3d', 'product', or None) into an APP_MODES key."""
    if raw is None or raw == "product":
        return "product"
    mapping = {"test-2d": "test_2d", "test-3d": "test_3d", "test_2d": "test_2d", "test_3d": "test_3d"}
    if raw not in mapping:
        raise ValueError(f"Unknown mode: {raw}")
    return mapping[raw]


def apply_mode_settings(settings: Settings, app_mode: str) -> Settings:
    """Return effective Settings with testing-mode host & gaze locks applied (never mutating caller)."""
    if app_mode not in MODE_SPECS:
        raise ValueError(f"Unknown app mode: {app_mode}")
    spec = MODE_SPECS[app_mode]
    if not spec["testing"]:
        return settings
    return update_settings(settings, {
        "voice_host": spec["voice_host"],
        "gaze_mode": spec["gaze_mode"],
    })


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _fresh_trial(task: dict[str, Any]) -> dict[str, Any]:
    return {
        "task_id": task["id"],
        "scored": bool(task["scored"]),
        "status": "pending",
        "started_at": None,
        "finished_at": None,
        "elapsed_s": 0.0,
        "command_ids": [],
        "command_kinds": {},
        "command_count": 0,
        "undo_count": 0,
        "stop_count": 0,
        "wrong_object_edits": 0,
        "notes": "",
    }


def _recount_commands(trial: dict[str, Any]) -> None:
    kinds: dict[str, str] = trial["command_kinds"]
    trial["command_count"] = len(trial["command_ids"])
    trial["undo_count"] = sum(1 for kind in kinds.values() if kind == "undo")
    trial["stop_count"] = sum(1 for kind in kinds.values() if kind == "stop")


class StudyTracker:
    """In-memory + disk logger for one testing session in 2D or 3D mode."""

    def __init__(
        self,
        studies_dir: Path,
        app_mode: str = "product",
        bus: EventBus | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if app_mode not in MODE_SPECS:
            raise ValueError(f"Unknown app mode: {app_mode}")
        self.studies_dir = Path(studies_dir)
        self.app_mode = app_mode
        self.bus = bus
        self.clock = clock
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
        return {
            "task_id": trial["task_id"],
            "scored": trial["scored"],
            "status": trial["status"],
            "started_at": trial["started_at"],
            "finished_at": trial["finished_at"],
            "elapsed_s": round(elapsed, 2),
            "command_count": trial["command_count"],
            "undo_count": trial["undo_count"],
            "stop_count": trial["stop_count"],
            "wrong_object_edits": trial["wrong_object_edits"],
            "notes": trial["notes"],
        }

    def _summary(self, session: dict[str, Any], now: float) -> dict[str, Any]:
        scored_trials = [self._trial_view(session["trials"][tid], now) for tid in session["task_order"]]
        done = [t for t in scored_trials if t["status"] in ("passed", "failed")]
        passed = [t for t in scored_trials if t["status"] == "passed"]
        failed = [t for t in scored_trials if t["status"] == "failed"]
        mean_time = round(sum(t["elapsed_s"] for t in done) / len(done), 2) if done else None
        return {
            "scored_total": len(scored_trials),
            "completed": len(done),
            "passed": len(passed),
            "failed": len(failed),
            "mean_time_s": mean_time,
            "total_commands": sum(t["command_count"] for t in scored_trials),
            "total_undos": sum(t["undo_count"] for t in scored_trials),
            "total_stops": sum(t["stop_count"] for t in scored_trials),
            "total_wrong_edits": sum(t["wrong_object_edits"] for t in scored_trials),
        }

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
                    "participant_id": s["participant_id"],
                    "experience": s["experience"],
                    "order_index": s["order_index"],
                    "task_order": list(s["task_order"]),
                    "started_at": s["started_at"],
                    "ended_at": s["ended_at"],
                    "active_task_id": s["active_task_id"],
                    "json_path": str(s["json_path"]),
                    "csv_path": str(s["csv_path"]),
                    "trials": {tid: self._trial_view(t, now) for tid, t in s["trials"].items()},
                    "summary": self._summary(s, now),
                }
            return {
                "mode": dict(MODE_SPECS[self.app_mode]),
                "tasks": [dict(t) for t in STUDY_TASKS],
                "orders": [list(o) for o in LATIN_SQUARE_ORDERS],
                "session": session_view,
            }

    def start_session(self, participant_id: str, experience: str = "novice", order_index: int = 0) -> dict[str, Any]:
        pid = str(participant_id or "").strip()
        if not _PARTICIPANT_RE.fullmatch(pid):
            raise ValueError("Participant ID must be 1-32 letters, numbers, '-' or '_'.")
        if experience not in EXPERIENCES:
            raise ValueError(f"Experience must be one of {', '.join(EXPERIENCES)}.")
        if not isinstance(order_index, int) or isinstance(order_index, bool) or not (0 <= order_index < len(LATIN_SQUARE_ORDERS)):
            raise ValueError(f"order_index must be 0..{len(LATIN_SQUARE_ORDERS) - 1}.")
        with self._lock:
            now = self.clock()
            stamp = datetime.fromtimestamp(now).strftime("%Y%m%d-%H%M%S")
            group = MODE_SPECS[self.app_mode]["group"] or "product"
            session_id = f"{stamp}_{group}_{pid}"
            json_path = self.studies_dir / f"{session_id}.json"
            csv_path = self.studies_dir / f"{session_id}_trials.csv"
            self._session = {
                "id": session_id,
                "app_mode": self.app_mode,
                "group": group,
                "participant_id": pid,
                "experience": experience,
                "order_index": order_index,
                "task_order": list(LATIN_SQUARE_ORDERS[order_index]),
                "started_at": now,
                "ended_at": None,
                "active_task_id": None,
                "json_path": json_path,
                "csv_path": csv_path,
                "trials": {task["id"]: _fresh_trial(task) for task in STUDY_TASKS},
            }
            self._persist_locked(write_csv=True, update_master=False)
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
                s["active_task_id"] = None
            s["ended_at"] = now
            self._persist_locked(write_csv=True, update_master=True)
            snap = self.snapshot()
        self._publish()
        return snap

    def task_action(
        self,
        action: str,
        task_id: str,
        *,
        wrong_object_edits: int | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        if task_id not in TASK_BY_ID:
            raise ValueError(f"Unknown task_id: {task_id}")
        with self._lock:
            if self._session is None:
                raise ValueError("Start a participant session first.")
            s = self._session
            trial = s["trials"][task_id]
            now = self.clock()
            if action == "start":
                if s["active_task_id"] and s["active_task_id"] != task_id:
                    raise ValueError(f"Finish or reset {s['active_task_id']} before starting {task_id}.")
                trial["status"] = "running"
                trial["started_at"] = now
                trial["finished_at"] = None
                trial["elapsed_s"] = 0.0
                s["active_task_id"] = task_id
            elif action in ("complete", "fail"):
                if trial["status"] == "running" and trial["started_at"] is not None:
                    trial["elapsed_s"] = max(0.0, now - float(trial["started_at"]))
                trial["finished_at"] = now
                trial["status"] = "passed" if action == "complete" else "failed"
                if s["active_task_id"] == task_id:
                    s["active_task_id"] = None
            elif action == "reset":
                s["trials"][task_id] = _fresh_trial(TASK_BY_ID[task_id])
                if s["active_task_id"] == task_id:
                    s["active_task_id"] = None
                trial = s["trials"][task_id]
            elif action == "adjust":
                pass
            else:
                raise ValueError(f"Unknown task action: {action}")
            if wrong_object_edits is not None:
                if not isinstance(wrong_object_edits, int) or isinstance(wrong_object_edits, bool) or wrong_object_edits < 0:
                    raise ValueError("wrong_object_edits must be a non-negative integer.")
                trial["wrong_object_edits"] = wrong_object_edits
            if notes is not None:
                if not isinstance(notes, str) or len(notes) > 1000:
                    raise ValueError("notes must be text up to 1000 characters.")
                trial["notes"] = notes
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
            kind = record.get("kind")
            if isinstance(kind, str) and kind:
                trial["command_kinds"][cmd_id] = kind
            elif cmd_id not in trial["command_kinds"]:
                trial["command_kinds"][cmd_id] = ""
            _recount_commands(trial)
            self._persist_locked(write_csv=False, update_master=False)
        self._publish()

    def _rows_for_session(self, s: dict[str, Any], now: float, *, scored_only: bool = False) -> list[dict[str, Any]]:
        ordered_ids = list(s["task_order"]) if scored_only else ["W0", *s["task_order"]]
        rows = []
        for tid in ordered_ids:
            tv = self._trial_view(s["trials"][tid], now)
            rows.append({
                "session_id": s["id"],
                "participant_id": s["participant_id"],
                "group": s["group"],
                "experience": s["experience"],
                "order_index": s["order_index"],
                "task_id": tid,
                "scored": int(tv["scored"]),
                "status": tv["status"] if tv["status"] in _TRIAL_STATUSES else "pending",
                "elapsed_s": f"{tv['elapsed_s']:.2f}",
                "command_count": tv["command_count"],
                "undo_count": tv["undo_count"],
                "stop_count": tv["stop_count"],
                "wrong_object_edits": tv["wrong_object_edits"],
                "notes": tv["notes"],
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

    def _persist_locked(self, *, write_csv: bool, update_master: bool) -> None:
        s = self._session
        if s is None:
            return
        now = self.clock()
        payload = {
            "id": s["id"],
            "app_mode": s["app_mode"],
            "group": s["group"],
            "participant_id": s["participant_id"],
            "experience": s["experience"],
            "order_index": s["order_index"],
            "task_order": list(s["task_order"]),
            "started_at": s["started_at"],
            "ended_at": s["ended_at"],
            "active_task_id": s["active_task_id"],
            "trials": {tid: dict(t) for tid, t in s["trials"].items()},
            "summary": self._summary(s, now),
        }
        _atomic_write(s["json_path"], json.dumps(payload, indent=2))
        if write_csv:
            _atomic_write(s["csv_path"], self.export_csv())
        if update_master:
            self._write_master_csv_locked(s, now)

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
