"""Tests for 2D / 3D Unity testing modes, CLI flags, StudyTracker, HTTP API, and dashboard wiring."""

from __future__ import annotations

import contextlib
import csv
import http.client
import io
import json
import os
import re
import shutil
import subprocess
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from gazevoice import __main__ as entry
from gazevoice.components.base import Component, Health
from gazevoice.events import EventBus
from gazevoice.paths import AppPaths, default_paths
from gazevoice.server.app import ControlCenter, make_server
from gazevoice.server.study_unity import StudyNotReady, StudyUnity
from gazevoice.settings import Settings, load_settings, save_settings
from gazevoice.study import (
    CSV_COLUMNS,
    GOAL_CSV_COLUMNS,
    LATIN_SQUARE_ORDERS,
    STUDIES_DIR_ENV,
    StudyTracker,
    apply_mode_settings,
    bundled_study_project,
    default_studies_dir,
    normalize_cli_mode,
)

from .helpers import TempCtx

STATIC = Path(__file__).resolve().parents[1] / "gazevoice" / "server" / "static"
APP_JS = STATIC / "app.js"
INDEX_HTML = STATIC / "index.html"
NODE = shutil.which("node")


class _ReadyUnit(Component):
    def __init__(self, ctx, cid: str):
        super().__init__(ctx)
        self.id = cid
        self.name = cid
        self.role = "fake"

    def check(self):
        return self.state(Health.READY, "ready")


class CliModesTest(unittest.TestCase):
    def test_normalize_cli_mode(self):
        self.assertEqual(normalize_cli_mode(None), "product")
        self.assertEqual(normalize_cli_mode("product"), "product")
        self.assertEqual(normalize_cli_mode("test-2d"), "test_2d")
        self.assertEqual(normalize_cli_mode("test-3d"), "test_3d")
        with self.assertRaises(ValueError):
            normalize_cli_mode("blender-only")

    def test_main_dispatches_product_and_test_modes(self):
        center, server = mock.Mock(), mock.Mock()
        server.server_address = ("127.0.0.1", 8977)
        server.serve_forever.side_effect = KeyboardInterrupt

        with (mock.patch.object(entry, "build_center", return_value=center) as build,
              mock.patch.object(entry, "make_server", return_value=server),
              contextlib.redirect_stdout(io.StringIO()) as out):
            self.assertEqual(entry.main(["--port", "0", "--no-browser"]), 0)
        build.assert_called_once_with()
        self.assertIn("GazeVoice control center", out.getvalue())

        with (mock.patch.object(entry, "build_center", return_value=center) as build,
              mock.patch.object(entry, "make_server", return_value=server),
              contextlib.redirect_stdout(io.StringIO()) as out):
            self.assertEqual(entry.main_test_2d(["--port", "0", "--no-browser"]), 0)
        build.assert_called_once_with(app_mode="test_2d")
        self.assertIn("2D Testing", out.getvalue())

        with (mock.patch.object(entry, "build_center", return_value=center) as build,
              mock.patch.object(entry, "make_server", return_value=server),
              contextlib.redirect_stdout(io.StringIO()) as out):
            self.assertEqual(entry.main_test_3d(["--port", "0", "--no-browser"]), 0)
        build.assert_called_once_with(app_mode="test_3d")
        self.assertIn("3D Testing", out.getvalue())

        with (mock.patch.object(entry, "build_center", return_value=center) as build,
              mock.patch.object(entry, "make_server", return_value=server),
              contextlib.redirect_stdout(io.StringIO())):
            self.assertEqual(entry.main(["test-2d", "--port", "0", "--no-browser"]), 0)
        build.assert_called_once_with(app_mode="test_2d")

    def test_conflicting_positional_and_flag_mode_errors(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                entry.main(["test-2d", "--mode", "test-3d", "--no-browser"])
        self.assertEqual(raised.exception.code, 2)


class StudyTrackerTest(unittest.TestCase):
    def test_full_session_lifecycle_and_command_deduplication(self):
        now = [1000.0]
        bus = EventBus()
        t = TempCtx()
        try:
            tracker = StudyTracker(t.paths.logs / "studies", "test_2d", bus, clock=lambda: now[0])
            snap = tracker.start_session("P07", experience="experienced", order_index=2)
            self.assertEqual(snap["session"]["group"], "2d")
            self.assertEqual(snap["session"]["platform"], "2d_desktop")
            self.assertEqual(snap["session"]["modality_plan"], "both_voice_first")
            self.assertEqual(snap["session"]["modality_blocks"], ["voice_only", "voice_gaze"])
            self.assertEqual(snap["session"]["gaze_mode"], "off")
            self.assertEqual(snap["session"]["task_order"], list(LATIN_SQUARE_ORDERS[2]))

            # Block 1: Voice Only (Gaze OFF). Short task_id resolves to active modality block.
            tracker.task_action("start", "T3")
            now[0] = 1012.5
            # Same command ID published across stages should count ONCE with its final kind.
            bus.publish("voice.command", {"id": "c1", "stage": "refining"})
            bus.publish("voice.command", {"id": "c1", "stage": "done", "kind": "command"})
            bus.publish("voice.command", {"id": "c2", "stage": "done", "kind": "undo"})
            bus.publish("voice.command", {"id": "c3", "stage": "stopped", "kind": "stop"})
            bus.publish("voice.command", {"id": "c4", "stage": "ignored", "kind": "ignore"})
            tracker.task_action("adjust", "voice_only:T3", wrong_object_edits=2, notes="missed chair")
            now[0] = 1025.0
            tracker.task_action("complete", "voice_only:T3")

            # Starting another task fails if one is already running.
            tracker.task_action("start", "voice_only:T1")
            with self.assertRaises(ValueError):
                tracker.task_action("start", "voice_only:T2")
            now[0] = 1040.0
            tracker.task_action("fail", "voice_only:T1")

            # Block 2: Voice + Gaze (Gaze ON) logs separately for the same room T3.
            tracker.task_action("start", "voice_gaze:T3")
            now[0] = 1052.0
            bus.publish("voice.command", {"id": "c5", "stage": "done", "kind": "command"})
            tracker.task_action("complete", "voice_gaze:T3")

            with self.assertRaisesRegex(ValueError, "practice only"):
                tracker.task_action("start", "W0")

            ended = tracker.end_session()
            s = ended["session"]
            vo_t3 = s["trials"]["voice_only:T3"]
            vg_t3 = s["trials"]["voice_gaze:T3"]
            vo_t1 = s["trials"]["voice_only:T1"]
            self.assertEqual(vo_t3["modality"], "voice_only")
            self.assertEqual(vo_t3["block_index"], 1)
            self.assertFalse(vo_t3["gaze_enabled"])
            self.assertEqual(vo_t3["elapsed_s"], 25.0)
            self.assertEqual(vo_t3["command_count"], 3)
            self.assertEqual(vo_t3["undo_count"], 1)
            self.assertEqual(vo_t3["stop_count"], 1)
            self.assertEqual(vo_t3["wrong_object_edits"], 2)
            self.assertEqual(vo_t3["notes"], "missed chair")

            self.assertEqual(vg_t3["modality"], "voice_gaze")
            self.assertEqual(vg_t3["block_index"], 2)
            self.assertTrue(vg_t3["gaze_enabled"])
            self.assertEqual(vg_t3["status"], "passed")
            self.assertEqual(vg_t3["elapsed_s"], 12.0)
            self.assertEqual(vg_t3["command_count"], 1)

            self.assertEqual(vo_t1["status"], "failed")
            self.assertEqual(vo_t1["elapsed_s"], 15.0)
            self.assertNotIn("W0", s["trials"])
            self.assertNotIn("W0", s["trial_order"])
            self.assertEqual(s["summary"]["scored_total"], 8)
            self.assertEqual(s["summary"]["completed"], 3)
            self.assertEqual(s["summary"]["passed"], 2)
            self.assertEqual(s["block_summaries"]["voice_only"]["completed"], 2)
            self.assertEqual(s["block_summaries"]["voice_only"]["passed"], 1)
            self.assertEqual(s["block_summaries"]["voice_only"]["mean_time_s"], 20.0)
            self.assertEqual(s["block_summaries"]["voice_gaze"]["completed"], 1)
            self.assertEqual(s["block_summaries"]["voice_gaze"]["passed"], 1)
            self.assertEqual(s["block_summaries"]["voice_gaze"]["mean_time_s"], 12.0)

            self.assertTrue(Path(s["json_path"]).is_file())
            self.assertTrue(Path(s["csv_path"]).is_file())
            master = t.paths.logs / "studies" / "study_trials_master.csv"
            self.assertTrue(master.is_file())
            with master.open("r", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            # 4 voice_only + 4 voice_gaze scored trials (W0 excluded from master)
            self.assertEqual(len(rows), 8)
            self.assertEqual({r["modality"] for r in rows}, {"voice_only", "voice_gaze"})
            self.assertEqual({r["condition"] for r in rows}, {"2d_voice_only", "2d_voice_gaze"})
            vo_row = next(r for r in rows if r["trial_key"] == "voice_only:T3")
            vg_row = next(r for r in rows if r["trial_key"] == "voice_gaze:T3")
            self.assertEqual(vo_row["gaze_enabled"], "0")
            self.assertEqual(vo_row["block_index"], "1")
            self.assertEqual(vg_row["gaze_enabled"], "1")
            self.assertEqual(vg_row["block_index"], "2")
        finally:
            t.cleanup()

    def test_validation_rejects_bad_inputs(self):
        t = TempCtx()
        try:
            tracker = StudyTracker(t.paths.logs / "studies", "test_3d")
            with self.assertRaises(ValueError):
                tracker.start_session("../evil")
            with self.assertRaises(ValueError):
                tracker.start_session("P01", experience="wizard")
            with self.assertRaises(ValueError):
                tracker.start_session("P01", order_index=9)
            with self.assertRaises(ValueError):
                tracker.task_action("start", "T1")  # no session yet
        finally:
            t.cleanup()

    def test_extended_parameters_auto_metrics_goals_and_recording_lifecycle(self):
        class _FakeRecorder:
            def __init__(self):
                self.started = []
                self.stopped = []
                self.callback = None
                self.shutdown_called = False

            def start(self, out_dir, stem, *, config=None, clock=None):
                raw = Path(out_dir) / f"{stem}_raw.mp4"
                self.started.append((out_dir, stem, config))
                return {
                    "status": "recording",
                    "error": "",
                    "unity_screen_recording_path": str(raw),
                    "unity_screen_recording_start_ts": "2026-12-27T10:00:00.000+08:00",
                    "unity_screen_recording_end_ts": "",
                    "unity_screen_recording_duration_s": None,
                    "unity_screen_recording_size_mb": None,
                    "unity_screen_recording_compressed_path": "",
                    "unity_screen_recording_codec": "h264",
                    "compression": config.to_dict(),
                }

            def stop(self, *, on_compressed=None, compress=True, clock=None):
                self.stopped.append(compress)
                self.callback = on_compressed
                return {
                    "status": "compressing" if compress else "recorded",
                    "error": "",
                    "unity_screen_recording_path": str(self.started[-1][0] / f"{self.started[-1][1]}_raw.mp4"),
                    "unity_screen_recording_start_ts": "2026-12-27T10:00:00.000+08:00",
                    "unity_screen_recording_end_ts": "2026-12-27T10:01:00.000+08:00",
                    "unity_screen_recording_duration_s": 60.0,
                    "unity_screen_recording_size_mb": 12.5,
                    "unity_screen_recording_compressed_path": "",
                    "unity_screen_recording_codec": "h264",
                    "compression": self.started[-1][2].to_dict(),
                }

            def shutdown(self):
                self.shutdown_called = True

        fake_rec = _FakeRecorder()
        now = [2000.0]
        bus = EventBus()
        t = TempCtx()
        try:
            tracker = StudyTracker(
                t.paths.logs / "studies", "test_3d", bus, clock=lambda: now[0], recorder_factory=lambda: fake_rec
            )
            snap = tracker.start_session(
                "P12",
                experience="experienced",
                order_index=1,
                modality_plan="voice_gaze",
                experimenter_id="Ghan",
                observer_id="Siqi",
                device_3d="Meta Quest Pro (Link)",
                record_screen=True,
                record_audio=False,
            )
            s = snap["session"]
            self.assertEqual(s["platform"], "3d_vr")
            self.assertEqual(s["condition"], "3d_voice_gaze")
            self.assertEqual(s["modality_plan"], "voice_gaze")
            self.assertEqual(s["modality_blocks"], ["voice_gaze"])
            self.assertEqual(s["room_sequence"], "T2_Sofa->T3_Chairs->T4_Desk->T1_Vases")
            self.assertEqual(s["experimenter_id"], "Ghan")
            self.assertEqual(s["observer_id"], "Siqi")
            self.assertEqual(s["device_3d"], "Meta Quest Pro (Link)")
            self.assertEqual(s["recording_compression"]["video_codec"], "h264")
            self.assertEqual(s["recording_compression"]["crf"], 28)
            self.assertEqual(s["recording_compression"]["audio"], "none")
            self.assertEqual(s["recording_compression"]["movflags"], "+faststart")

            # Verify discarded fields are not emitted as CSV columns and new modality columns are present.
            self.assertNotIn("layout", CSV_COLUMNS)
            self.assertNotIn("room_order", CSV_COLUMNS)
            self.assertNotIn("head_gaze_validation_error_deg", CSV_COLUMNS)
            self.assertNotIn("time_limit_s", CSV_COLUMNS)
            self.assertNotIn("timeout", CSV_COLUMNS)
            for col in ("trial_key", "platform", "modality", "modality_plan", "block_index", "gaze_enabled"):
                self.assertIn(col, CSV_COLUMNS)

            # T2 has 4 sub-goals. Start triggers fake screen recording with Windows-safe stem (no ':').
            tracker.task_action("start", "T2")
            self.assertEqual(len(fake_rec.started), 1)
            self.assertNotIn(":", fake_rec.started[0][1])
            self.assertIn("voice_gaze_T2_1", fake_rec.started[0][1])
            now[0] = 2050.0
            bus.publish("voice.command", {
                "id": "cmd-1",
                "stage": "done",
                "kind": "command",
                "timings": {"stt": 1.0, "refine": 2.0, "edit": 7.0, "total": 10.0},
                "gaze": {"status": "resolved", "targets": [{"candidates": [{"uid": "u1"}]}], "misses": []},
            })
            bus.publish("voice.command", {
                "id": "cmd-2",
                "stage": "failed",
                "kind": "command",
                "fallback": True,
                "timings": {"stt": 1.5, "refine": 1.5, "edit": 2.0, "total": 5.0},
                "gaze": {"status": "none", "targets": [], "misses": []},
            })
            bus.publish("voice.command", {
                "id": "cmd-ign",
                "stage": "ignored",
                "kind": "ignore",
                "timings": {"total": 20.0},
            })

            # Score 3 of 4 goals -> partial_success, goal_accuracy = 0.75.
            tracker.task_action(
                "partial",
                "T2",
                goals={"T2_G1": True, "T2_G2": True, "T2_G3": True, "T2_G4": False},
                wrong_object_edit_count=1,
                unintended_change_count=2,
                wrong_attribute_or_value=1,
                repair_count=1,
                rescue=False,
                technical_failure=True,
                scored_by="Siqi",
                notes="frame stayed gray",
            )
            self.assertEqual(fake_rec.stopped, [True])

            # Simulate async H.264 compression callback finishing.
            compressed_state = {
                "status": "compressed",
                "error": "",
                "unity_screen_recording_path": str(t.paths.logs / "studies" / "recordings" / "T2_raw.mp4"),
                "unity_screen_recording_start_ts": "2026-12-27T10:00:00.000+08:00",
                "unity_screen_recording_end_ts": "2026-12-27T10:00:50.000+08:00",
                "unity_screen_recording_duration_s": 50.0,
                "unity_screen_recording_size_mb": 2.345,
                "unity_screen_recording_compressed_path": str(t.paths.logs / "studies" / "recordings" / "T2.mp4"),
                "unity_screen_recording_codec": "h264",
                "compression": s["recording_compression"],
            }
            assert fake_rec.callback is not None
            fake_rec.callback(compressed_state)

            # T1 completes cleanly on first attempt (0 errors, 0 retries, 0 undos, 0 stops).
            tracker.task_action("start", "T1")
            now[0] = 2080.0
            tracker.task_action("complete", "T1")

            # Session control update (interruption + withdrawal).
            tracker.update_session(
                interruption_text="Headset strap slipped",
                protocol_deviation=True,
                quality_issue=True,
                data_missing_flag=False,
                withdrawn=True,
                withdraw_stage="T3",
                withdraw_reason="Mild eye strain",
            )
            ended = tracker.end_session()["session"]

            t2 = ended["trials"]["voice_gaze:T2"]
            self.assertEqual(t2["completion_time_s"], 50.0)
            self.assertEqual(t2["ai_wait_time_s"], 15.0)
            self.assertEqual(t2["active_user_time_s"], 35.0)
            self.assertEqual(t2["message_count"], 2)  # ignored cmd excluded
            self.assertEqual(t2["latency_ms"], 7500.0)
            self.assertEqual(t2["model_retry_count"], 1)
            self.assertEqual(t2["retry_count"], 1)  # auto-incremented on failed cmd-2
            self.assertEqual(t2["gaze_fallback_count"], 1)
            self.assertEqual(t2["goal_total"], 4)
            self.assertEqual(t2["goal_success_count"], 3)
            self.assertEqual(t2["goal_accuracy"], 0.75)
            self.assertFalse(t2["task_success"])
            self.assertTrue(t2["partial_success"])
            self.assertFalse(t2["first_attempt_success"])
            self.assertTrue(t2["wrong_object_edit"])
            self.assertEqual(t2["error_events_total"], 4)
            self.assertTrue(t2["technical_failure"])
            self.assertEqual(t2["scored_by"], "Siqi")
            self.assertEqual(t2["recording"]["status"], "compressed")
            self.assertEqual(t2["recording"]["unity_screen_recording_size_mb"], 2.345)

            t1 = ended["trials"]["voice_gaze:T1"]
            self.assertTrue(t1["task_success"])
            self.assertTrue(t1["first_attempt_success"])
            self.assertEqual(t1["goal_accuracy"], 1.0)

            # Verify master trials & goals CSV exports.
            master_trials = t.paths.logs / "studies" / "study_trials_master.csv"
            master_goals = t.paths.logs / "studies" / "study_goals_master.csv"
            self.assertTrue(master_trials.is_file())
            self.assertTrue(master_goals.is_file())
            with master_trials.open("r", encoding="utf-8") as handle:
                trial_rows = list(csv.DictReader(handle))
            self.assertEqual(len(trial_rows), 4)
            t2_row = next(r for r in trial_rows if r["task_id"] == "T2")
            self.assertEqual(t2_row["platform"], "3d_vr")
            self.assertEqual(t2_row["modality"], "voice_gaze")
            self.assertEqual(t2_row["condition"], "3d_voice_gaze")
            self.assertEqual(t2_row["gaze_enabled"], "1")
            self.assertEqual(t2_row["active_user_time_s"], "35.00")
            self.assertEqual(t2_row["ai_wait_time_s"], "15.00")
            self.assertEqual(t2_row["goal_accuracy"], "0.7500")
            self.assertEqual(t2_row["error_events_total"], "4")
            self.assertEqual(t2_row["withdrawn"], "1")
            self.assertEqual(t2_row["withdraw_stage"], "T3")
            self.assertEqual(t2_row["video_codec"], "h264")
            self.assertEqual(t2_row["crf"], "28")
            self.assertEqual(t2_row["resolution"], "1280x720")

            with master_goals.open("r", encoding="utf-8") as handle:
                reader = csv.DictReader(handle)
                self.assertEqual(tuple(reader.fieldnames or ()), GOAL_CSV_COLUMNS)
                goal_rows = list(reader)
            # Scored tasks only: T1(3) + T2(4) + T3(3) + T4(3) = 13 goal rows
            self.assertEqual(len(goal_rows), 13)
            g4 = next(r for r in goal_rows if r["goal_id"] == "T2_G4")
            self.assertEqual(g4["goal_success"], "0")
            self.assertEqual(g4["target_part_id"], "Sofa_Frame")

            tracker.shutdown()
            self.assertTrue(fake_rec.shutdown_called)
        finally:
            t.cleanup()


class _FakeVoice:
    def __init__(self, *, vr: bool = False, host: str = "unity"):
        self.state = "off"
        self.vr = vr
        self.host = host
        self.hands_free = True
        self.key = "Option+Space"
        self.started_count = 0
        self.stopped_count = 0
        self.started_event = threading.Event()

    def start(self):
        self.started_count += 1
        self.state = "ready"
        self.started_event.set()

    def stop(self):
        self.stopped_count += 1
        self.state = "off"

    def snapshot(self):
        return {
            "state": self.state,
            "reason": "",
            "recent": [],
            "host": self.host,
            "vr": self.vr,
            "hands_free": self.hands_free,
        }


class _StudyBridge:
    """In-memory Unity for HTTP tests. Never address a researcher's open editor."""
    def __init__(self):
        self.scene = "Assets/Scenes/Study_T1_Vases.unity"
        self.playing = False
        self.connected = True
        self.moves = []
        self.probes = []
        self.opens = []

    def __call__(self, req, port=None, timeout=None):
        cmd = req["cmd"]
        if cmd in ("ping", "vr_status"):
            self.probes.append(cmd)
            return {"ok": True, "vr": True, "xr": True, "loaders": ["OpenXR"],
                    "playing": self.playing, "active": self.playing and self.connected,
                    "scene": self.scene, "scene_loaded": True, "rendered": True}
        self.moves.append(cmd)
        if cmd in ("vr_play", "vr_stop"):
            self.playing = cmd == "vr_play"
            return {"ok": True}
        if cmd == "open_scene":
            assert not self.playing
            self.opens.append(req)
            self.scene = req["scene"]
            return {"ok": True, "scene": self.scene, "queued": False, "reset_applied": req["reset"]}
        raise AssertionError(cmd)


class StudyReadinessTest(unittest.TestCase):
    def test_queued_scene_and_domain_reload_must_finish_before_play(self):
        scene = "Assets/Scenes/Study_T4_Desk.unity"
        bridge = _StudyBridge()
        bridge.playing = True
        pending = []

        def request(req, **kw):
            if req["cmd"] == "ping" and pending:
                step = pending.pop(0)
                if step == "reload":
                    raise ConnectionResetError()
                if step == "compile":
                    return {"ok": True, "compiling": True}
                if step == "old":
                    return bridge(req)
                if step == "loaded":
                    bridge.scene = scene
                if step == "no_frame":
                    return {**bridge(req), "rendered": False}
            if req["cmd"] == "open_scene":
                self.assertFalse(bridge.playing)
                pending.extend(["reload", "compile", "old", "loaded"])
                return {"ok": True, "scene": scene, "queued": True}
            if req["cmd"] == "vr_play":
                self.assertEqual(bridge.scene, scene)
                pending.extend(["reload", "no_frame"])
            return bridge(req)

        with mock.patch("gazevoice.server.study_unity.time.sleep") as sleep:
            reply = StudyUnity(request, vr=True).prepare(scene)
        self.assertEqual(sleep.call_count, 5)
        self.assertFalse(reply["queued"])
        self.assertTrue(reply["active"])
        self.assertEqual(bridge.moves, ["vr_stop", "vr_play"])

    def test_wrong_scene_or_unconfirmed_reset_cannot_be_recorded(self):
        bridge = _StudyBridge()
        unity = StudyUnity(bridge, vr=True, timeout=0)
        bridge.playing = True
        with self.assertRaisesRegex(StudyNotReady, "load"):
            unity.verify("Assets/Scenes/Study_T4_Desk.unity", lambda: True)
        bridge.playing = False
        def no_backup(req, **kw):
            if req["cmd"] == "open_scene":
                return {"ok": True, "scene": bridge.scene, "reset_applied": False}
            return bridge(req)
        with self.assertRaisesRegex(StudyNotReady, "pristine"):
            StudyUnity(no_backup, vr=True, timeout=0).prepare(bridge.scene, reset=True)


class StudyHttpApiTest(unittest.TestCase):
    def _serve(self, ctx, app_mode: str, persisted: Settings, *, voice_factory=None, units=None):
        self.bridge = _StudyBridge()
        self.enterContext(mock.patch("gazevoice.server.app.bridge_request", side_effect=self.bridge))
        self.enterContext(mock.patch("gazevoice.server.app.port_open", return_value=True))
        self.enterContext(mock.patch("gazevoice.blender_socket.port_open", return_value=True))
        self.enterContext(mock.patch("gazevoice.server.app.ScreenRecorder"))
        effective = apply_mode_settings(persisted, app_mode)
        ctx.settings = effective
        if units is None:
            units = [_ReadyUnit(ctx, cid) for cid in ("microphone", "speech", "claude", "unity_vr")]
        if voice_factory is None:
            voice_factory = lambda _sources: _FakeVoice(vr=(app_mode == "test_3d"), host="unity")
        center = ControlCenter(
            ctx,
            units,
            app_mode=app_mode,
            persisted_settings=persisted,
            voice_factory=voice_factory,
        )
        server = make_server(center, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return center, server, thread, server.server_address[1]

    def _req(self, port: int, method: str, path: str, body: dict | None = None, write_hdr: bool = True):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        headers = {}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if write_hdr:
            headers["X-GazeVoice"] = "1"
        conn.request(method, path, body=data, headers=headers)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8")
        conn.close()
        return resp.status, raw, dict(resp.getheaders())

    def _dashboard(self, mode="test_3d"):
        t = TempCtx()
        self.addCleanup(t.cleanup)
        center, server, thread, port = self._serve(t.ctx, mode, Settings())
        self.addCleanup(center.shutdown)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def post(route, **body):
            status, raw, _ = self._req(port, "POST", f"/api/study/{route}", body)
            return status, json.loads(raw)

        return center, post

    def test_practice_needs_no_participant_and_cannot_create_trial_or_recording(self):
        center, post = self._dashboard()
        center.study._recorder.start.return_value = {"status": "recording"}
        status, data = post("scene", task_id="W0", trial_key="W0")
        self.assertEqual(status, 200, data)
        self.assertTrue(center.practice)
        self.assertTrue(data["active"])
        self.assertTrue(self.bridge.scene.endswith("GazeVoice VR.unity"))
        self.assertIsNone(center.study.snapshot()["session"])
        self.assertFalse(any(center.study.studies_dir.glob("*")))
        status, data = post("session", participant_id="SIM", record_screen=True, record_audio=True)
        self.assertEqual(status, 200, data)
        self.assertFalse(center.practice)
        session = data["session"]
        self.assertNotIn("W0", Path(session["json_path"]).read_text(encoding="utf-8"))
        self.assertNotIn("W0", center.study.export_csv())
        self.assertNotIn("W0", center.study.export_goals_csv())
        before = Path(session["json_path"]).read_bytes()
        self.assertEqual(post("scene", task_id="W0")[0], 200)
        self.assertTrue(center.practice)
        for route in ("task", "recording"):
            self.assertEqual(post(route, action="start", trial_key="W0")[0], 400)
        center.study._recorder.start.assert_not_called()
        self.assertEqual(before, Path(session["json_path"]).read_bytes())
        self.assertEqual(post("scene", task_id="T1", trial_key="voice_only:T1")[0], 200)
        self.assertFalse(center.practice)
        self.assertEqual(post("task", action="start", trial_key="voice_only:T1")[0], 200)
        center.study._recorder.start.assert_called_once()

    def test_practice_input_never_echoes_or_reaches_a_later_trial(self):
        t = TempCtx()
        self.addCleanup(t.cleanup)
        center, server, _, port = self._serve(t.ctx, "test_3d", Settings())
        self.addCleanup(center.shutdown)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        center.voice = mock.Mock(practice=True)
        body = {"text": "Walk forward", "practice": True}
        status, raw, _ = self._req(port, "POST", "/api/voice/say", body)
        self.assertEqual(status, 202)
        self.assertEqual(json.loads(raw), {"ok": True})
        center.voice.say.assert_called_once_with(body["text"])
        center.voice = mock.Mock(practice=False)
        status, raw, _ = self._req(port, "POST", "/api/voice/say", body)
        self.assertEqual(status, 409)
        center.voice.say.assert_not_called()
        self.assertNotIn(body["text"], raw)

    def test_practice_works_without_configured_llm(self):
        t = TempCtx()
        self.addCleanup(t.cleanup)
        center, server, thread, port = self._serve(t.ctx, "test_3d", Settings(), units=[
            _ReadyUnit(t.ctx, name) for name in ("microphone", "speech", "unity_vr")
        ])
        self.addCleanup(center.shutdown)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        code, body, _ = self._req(port, "POST", "/api/study/scene", {"task_id": "W0"})
        self.assertEqual(code, 200, body)
        self.assertEqual(json.loads(body)["voice_auto"]["status"], "starting")
        self.assertIsNone(center.study.snapshot()["session"])

    def test_scene_selection_then_start_with_no_reloads_or_extra_time(self):
        center, post = self._dashboard()
        now = [1000.0]
        center.study.clock = lambda: now[0]
        rec = center.study._recorder
        rec.start.return_value = {"status": "recording"}
        rec.stop.return_value = {"status": "compressing"}
        status, data = post("session", participant_id="SIM", record_screen=True,
                            initial_trial_key="voice_gaze:T3")
        self.assertEqual(status, 200)
        self.assertEqual(data["session"]["gaze_mode"], "on")
        self.assertTrue(data["scene_auto"]["active"])
        self.assertTrue(self.bridge.scene.endswith("Study_T3_Chairs.unity"))
        status, _ = post("scene", task_id="T4", trial_key="voice_only:T4")
        self.assertEqual(status, 200)
        self.assertEqual(self.bridge.moves[-3:], ["vr_stop", "open_scene", "vr_play"])
        self.assertTrue(self.bridge.scene.endswith("Study_T4_Desk.unity"))
        self.assertIsNone(center.study.snapshot()["session"]["active_task_id"])
        rec.start.assert_not_called()
        self.bridge.moves.clear()
        now[0] += 90
        rec.started_at = now[0] + 0.5
        status, data = post("task", action="start", trial_key="voice_only:T4")
        self.assertEqual(status, 200, data)
        trial = data["session"]["trials"]["voice_only:T4"]
        self.assertEqual(trial["started_at"], 1090.5)
        self.assertFalse(trial["gaze_enabled"])
        self.assertEqual(self.bridge.moves, [])
        # The earlier utterance's last update arrived during this trial.
        center.study.record_voice_command({"id": "old", "created": 1001.0, "kind": "command", "stage": "done"})
        now[0] = 1094.0
        self.assertEqual(post("task", action="start", trial_key="voice_only:T4")[0], 400)
        self.assertEqual(post("scene", task_id="T1")[0], 400)
        self.assertEqual(post("recording", action="start", trial_key="voice_only:T1")[0], 400)
        self.assertEqual(self.bridge.moves, [])
        rec.start.assert_called_once()
        status, data = post("task", action="complete", trial_key="voice_only:T4")
        trial = data["session"]["trials"]["voice_only:T4"]
        self.assertEqual(trial["elapsed_s"], 3.5)
        self.assertEqual(trial["command_count"], 0)
        callback = rec.stop.call_args.kwargs["on_compressed"]
        self.assertEqual(post("task", action="reset", trial_key="voice_only:T4")[0], 200)
        callback({"status": "done"})
        self.assertEqual(center.study.snapshot()["session"]["trials"]["voice_only:T4"]["recording"]["status"], "idle")

    def test_loading_scene_and_voice_do_not_count_as_participant_time(self):
        center, post = self._dashboard()
        status, data = post("session", participant_id="SIM", record_screen=True)
        self.assertEqual(status, 200)
        self.assertEqual(center.jobs.wait(data["voice_auto"]["job_id"], timeout=2).state, "succeeded")
        voice = center.voice
        rec = center.study._recorder
        rec.start.return_value = {"status": "recording"}
        now = [100.0]
        center.study.clock = lambda: now[0]
        voice.state = "starting"
        self.bridge.connected = False
        self.bridge.moves.clear()

        def tick(_):
            rec.start.assert_not_called()
            self.assertIsNone(center.study.snapshot()["session"]["active_task_id"])
            now[0] += 10
            if now[0] == 110:
                voice.state = "ready"
            elif now[0] == 120:
                self.bridge.connected = True
                voice.state = "transcribing"
            else:
                voice.state = "ready"
                rec.started_at = now[0]

        with mock.patch("gazevoice.server.study_unity.time") as clock:
            clock.monotonic.side_effect = lambda: now[0]
            clock.sleep.side_effect = tick
            status, data = post("task", action="start", trial_key="voice_only:T1")
        self.assertEqual(status, 200, data)
        self.assertEqual(self.bridge.moves, [])
        self.assertEqual(data["session"]["trials"]["voice_only:T1"]["started_at"], 130.0)
        rec.start.assert_called_once()

    def test_offline_headset_timeout_and_voice_failure_leave_trial_pending(self):
        center, post = self._dashboard()
        status, data = post("session", participant_id="SIM", record_screen=True)
        self.assertEqual(status, 200)
        self.assertEqual(center.jobs.wait(data["voice_auto"]["job_id"], timeout=2).state, "succeeded")
        with mock.patch("gazevoice.server.app.port_open", return_value=False):
            self.assertEqual(post("task", action="start", trial_key="voice_only:T1")[0], 503)
        self.bridge.connected = False
        with mock.patch("gazevoice.server.app.StudyUnity", return_value=StudyUnity(self.bridge, vr=True, timeout=0)):
            for route in ("task", "recording"):
                status, error = post(route, action="start", trial_key="voice_only:T1")
                self.assertEqual(status, 503)
                self.assertIn("headset", error["error"])
        self.bridge.connected = True
        with mock.patch.object(center, "voice_snapshot", return_value={"state": "ready", "muted": True}):
            self.assertEqual(post("task", action="start", trial_key="voice_only:T1")[0], 503)
        with center.study_transition:
            self.assertEqual(post("task", action="start", trial_key="voice_only:T1")[0], 409)
        trial = center.study.snapshot()["session"]["trials"]["voice_only:T1"]
        self.assertEqual(trial["status"], "pending")
        self.assertIsNone(trial["started_at"])
        self.assertEqual(trial["attempt_count"], 0)
        center.study._recorder.start.assert_not_called()

    def test_2d_room_switch_never_enters_vr_and_waits_for_scene(self):
        center, post = self._dashboard("test_2d")
        self.assertEqual(post("session", participant_id="SIM")[0], 200)
        self.assertEqual(post("scene", task_id="T3", trial_key="voice_only:T3")[0], 200)
        self.assertEqual(post("task", action="start", trial_key="voice_only:T3")[0], 200)
        self.assertEqual(self.bridge.moves, ["open_scene"])
        self.assertFalse(self.bridge.playing)
        self.assertTrue(self.bridge.scene.endswith("Study_T3_Chairs.unity"))

    def test_test_2d_locks_host_and_gaze_without_overwriting_product_settings(self):
        t = TempCtx()
        try:
            persisted = Settings(voice_host="blender", gaze_mode="off", gaze_source="camera")
            save_settings(t.paths.settings_file, persisted)
            center, server, thread, port = self._serve(t.ctx, "test_2d", persisted)
            try:
                status, raw, _ = self._req(port, "GET", "/api/state", write_hdr=False)
                self.assertEqual(status, 200)
                state = json.loads(raw)
                self.assertEqual(state["app_mode"], "test_2d")
                self.assertEqual(state["settings"]["voice_host"], "unity")
                self.assertEqual(state["settings"]["gaze_mode"], "on")

                # Attempting to flip locked host fails cleanly with 400.
                status, _, _ = self._req(port, "PUT", "/api/settings", {"voice_host": "blender"})
                self.assertEqual(status, 400)

                # Gaze can be toggled freely between With Gaze ('on') and Without Gaze ('off') without touching disk!
                status, raw, _ = self._req(port, "PUT", "/api/settings", {"gaze_mode": "off"})
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(raw)["gaze_mode"], "off")
                self.assertEqual(load_settings(t.paths.settings_file).gaze_mode, "off")
                status, raw, _ = self._req(port, "PUT", "/api/settings", {"gaze_mode": "on"})
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(raw)["gaze_mode"], "on")
                self.assertEqual(load_settings(t.paths.settings_file).gaze_mode, "off")

                # Non-locked setting saves to disk while preserving original blender/off on disk!
                status, raw, _ = self._req(port, "PUT", "/api/settings", {"gaze_source": "mouse"})
                self.assertEqual(status, 200)
                updated = json.loads(raw)
                self.assertEqual(updated["gaze_source"], "mouse")
                self.assertEqual(updated["voice_host"], "unity")
                self.assertEqual(updated["gaze_mode"], "on")
                on_disk = load_settings(t.paths.settings_file)
                self.assertEqual(on_disk.voice_host, "blender")
                self.assertEqual(on_disk.gaze_mode, "off")
                self.assertEqual(on_disk.gaze_source, "mouse")

                # CSRF guard on study routes.
                status, _, _ = self._req(port, "POST", "/api/study/session", {"participant_id": "P01"}, write_hdr=False)
                self.assertEqual(status, 403)

                # Full API lifecycle + CSV export.
                status, raw, _ = self._req(port, "POST", "/api/study/session", {
                    "participant_id": "P01", "experience": "novice", "order_index": 0,
                })
                self.assertEqual(status, 200)
                status, _, _ = self._req(port, "POST", "/api/study/task", {"action": "start", "task_id": "T1"})
                self.assertEqual(status, 200)
                status, _, _ = self._req(port, "POST", "/api/study/task", {"action": "complete", "task_id": "T1"})
                self.assertEqual(status, 200)
                status, _, _ = self._req(port, "POST", "/api/study/session", {"action": "end"})
                self.assertEqual(status, 200)
                status, csv_text, hdrs = self._req(port, "GET", "/api/study/export.csv", write_hdr=False)
                self.assertEqual(status, 200)
                self.assertIn("text/csv", hdrs.get("Content-Type", ""))
                self.assertIn("P01,2d,novice,0,T1,1,passed", csv_text)

                # Update session_control & goal scoring via HTTP + download Goals CSV.
                status, raw, _ = self._req(port, "POST", "/api/study/session", {
                    "action": "update", "protocol_deviation": True, "interruption_text": "mic muted briefly",
                })
                self.assertEqual(status, 200)
                self.assertTrue(json.loads(raw)["session"]["session_control"]["protocol_deviation"])

                status, raw, _ = self._req(port, "POST", "/api/study/task", {
                    "action": "adjust", "trial_key": "voice_only:T2", "goals": {"T2_G1": True, "T2_G2": False},
                    "unintended_change_count": 2, "rescue": True,
                })
                self.assertEqual(status, 200)
                t2_api = json.loads(raw)["session"]["trials"]["voice_only:T2"]
                self.assertEqual(t2_api["goal_success_count"], 1)
                self.assertEqual(t2_api["unintended_change_count"], 2)
                self.assertTrue(t2_api["rescue"])

                status, goals_csv, ghdrs = self._req(port, "GET", "/api/study/export_goals.csv", write_hdr=False)
                self.assertEqual(status, 200)
                self.assertIn("text/csv", ghdrs.get("Content-Type", ""))
                self.assertIn("T2_G1", goals_csv)
                self.assertIn("Sofa_Cushion_Left", goals_csv)
            finally:
                server.shutdown()
                center.shutdown()
                server.server_close()
        finally:
            t.cleanup()

    def test_session_start_auto_starts_voice_and_end_stops_voice(self):
        t = TempCtx()
        try:
            persisted = Settings(voice_host="blender", gaze_mode="off")
            save_settings(t.paths.settings_file, persisted)
            created: list[_FakeVoice] = []

            def make_voice(_sources):
                v = _FakeVoice(vr=True, host="unity")
                created.append(v)
                return v

            center, server, thread, port = self._serve(t.ctx, "test_3d", persisted, voice_factory=make_voice)
            try:
                # Starting a session in test_3d automatically starts voice.
                status, raw, _ = self._req(port, "POST", "/api/study/session", {
                    "participant_id": "P21", "experience": "novice", "order_index": 0,
                })
                self.assertEqual(status, 200)
                data = json.loads(raw)
                self.assertEqual(data["voice_auto"]["status"], "starting")
                self.assertTrue(data["voice_auto"].get("job_id"))
                # Wait briefly for background voice start job to finish.
                deadline = time.monotonic() + 3.0
                while not created and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertEqual(len(created), 1)
                self.assertTrue(created[0].started_event.wait(timeout=3.0))
                self.assertEqual(created[0].state, "ready")

                # Ending the session automatically stops voice.
                status, raw, _ = self._req(port, "POST", "/api/study/session", {"action": "end"})
                self.assertEqual(status, 200)
                self.assertGreaterEqual(created[0].stopped_count, 1)
                self.assertEqual(created[0].state, "off")
            finally:
                server.shutdown()
                center.shutdown()
                server.server_close()
        finally:
            t.cleanup()

    def test_session_start_reports_voice_not_ready_without_failing_session(self):
        t = TempCtx()
        try:
            persisted = Settings(voice_host="blender", gaze_mode="off")
            save_settings(t.paths.settings_file, persisted)
            # Omit microphone & unity_vr so voice_readiness reports missing items.
            center, server, thread, port = self._serve(
                t.ctx,
                "test_3d",
                persisted,
                units=[_ReadyUnit(t.ctx, "claude")],
            )
            try:
                status, raw, _ = self._req(port, "POST", "/api/study/session", {
                    "participant_id": "P22", "experience": "novice", "order_index": 1,
                })
                self.assertEqual(status, 200)
                data = json.loads(raw)
                self.assertEqual(data["session"]["participant_id"], "P22")
                self.assertEqual(data["voice_auto"]["status"], "not_ready")
                self.assertTrue(data["voice_auto"]["missing"])
                self.assertIn("couldn't auto-start", data["voice_auto"]["error"])
            finally:
                server.shutdown()
                center.shutdown()
                server.server_close()
        finally:
            t.cleanup()

    def test_repo_studies_dir_default_and_voice_logs_routing(self):
        repo_root = Path(__file__).resolve().parents[1]
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(STUDIES_DIR_ENV, None)
            resolved = default_studies_dir()
            self.assertEqual(resolved, (repo_root / "study_data").resolve())

        t = TempCtx()
        try:
            custom_dir = t.root / "custom_study_data"
            with mock.patch.dict(os.environ, {STUDIES_DIR_ENV: str(custom_dir)}):
                self.assertEqual(default_studies_dir(), custom_dir.resolve())

            # Real default_paths() resolves study storage to <repo>/study_data.
            with mock.patch("gazevoice.server.app.default_paths", return_value=t.paths), \
                 mock.patch.dict(os.environ, {STUDIES_DIR_ENV: str(custom_dir)}):
                center_real = ControlCenter(t.ctx, [_ReadyUnit(t.ctx, "claude")], app_mode="test_2d")
                try:
                    self.assertEqual(center_real.study.studies_dir, custom_dir.resolve())
                    self.assertEqual(center_real.study.snapshot()["studies_dir"], str(custom_dir.resolve()))
                    # Voice command logs in test_2d/test_3d route into the same study_data folder.
                    with mock.patch("gazevoice.server.app.build_voice") as mock_bv:
                        center_real._voice_factory({"editor": "claude", "refiner": "claude"})
                        self.assertEqual(mock_bv.call_args.kwargs["logs_dir"], custom_dir.resolve())
                finally:
                    center_real.shutdown()

            # Product mode keeps voice command logs under ctx.paths.logs.
            center_prod = ControlCenter(t.ctx, [_ReadyUnit(t.ctx, "claude")], app_mode="product")
            try:
                with mock.patch("gazevoice.server.app.build_voice") as mock_bv:
                    center_prod._voice_factory({"editor": "claude", "refiner": "claude"})
                    self.assertEqual(mock_bv.call_args.kwargs["logs_dir"], t.ctx.paths.logs)
            finally:
                center_prod.shutdown()
        finally:
            t.cleanup()

    def test_with_gaze_and_without_gaze_toggle_live_and_logged_in_csv(self):
        t = TempCtx()
        try:
            persisted = Settings(voice_host="blender", gaze_mode="off", gaze_source="camera")
            save_settings(t.paths.settings_file, persisted)
            created: list[_FakeVoice] = []

            class _LiveGazeVoice(_FakeVoice):
                def __init__(self, **kwargs):
                    super().__init__(**kwargs)
                    self.gaze_mode = "on"
                    self.live_modes = []

                def set_gaze_mode(self, mode: str) -> bool:
                    self.gaze_mode = mode
                    self.live_modes.append(mode)
                    return True

            def make_voice(_sources):
                v = _LiveGazeVoice(vr=False, host="unity")
                created.append(v)
                return v

            # test_2d defaults cleanly in-memory to head (Z-axis center gaze) without overwriting disk.
            center, server, thread, port = self._serve(t.ctx, "test_2d", persisted, voice_factory=make_voice)
            try:
                status, raw, _ = self._req(port, "GET", "/api/state", write_hdr=False)
                self.assertEqual(status, 200)
                state = json.loads(raw)
                self.assertEqual(state["settings"]["gaze_mode"], "on")
                self.assertEqual(state["settings"]["gaze_source"], "head")
                self.assertEqual(load_settings(t.paths.settings_file).gaze_source, "camera")

                # Start a Without-Gaze session explicitly via gaze_mode="off".
                with mock.patch("gazevoice.blender_socket.port_open", return_value=True):
                    status, raw, _ = self._req(port, "POST", "/api/study/session", {
                        "participant_id": "P30", "experience": "novice", "order_index": 0, "gaze_mode": "off",
                    })
                self.assertEqual(status, 200)
                sess = json.loads(raw)["session"]
                self.assertEqual(sess["gaze_mode"], "off")
                deadline = time.monotonic() + 3.0
                while not created and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertEqual(len(created), 1)
                self.assertTrue(created[0].started_event.wait(timeout=3.0))

                # Toggle gaze live back ON during the active session.
                status, raw, _ = self._req(port, "PUT", "/api/settings", {"gaze_mode": "on"})
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(raw)["gaze_mode"], "on")
                self.assertIn("on", created[0].live_modes)

                # Starting a voice_only trial automatically forces live gaze OFF; voice_gaze forces gaze ON!
                status, raw, _ = self._req(port, "POST", "/api/study/task", {"action": "start", "trial_key": "voice_only:T1"})
                self.assertEqual(status, 200)
                self.assertEqual(created[0].gaze_mode, "off")
                status, raw, _ = self._req(port, "POST", "/api/study/task", {"action": "complete", "trial_key": "voice_only:T1"})
                self.assertEqual(status, 200)

                status, raw, _ = self._req(port, "POST", "/api/study/task", {"action": "start", "trial_key": "voice_gaze:T1"})
                self.assertEqual(status, 200)
                self.assertEqual(created[0].gaze_mode, "on")
                status, raw, _ = self._req(port, "POST", "/api/study/task", {"action": "complete", "trial_key": "voice_gaze:T1"})
                self.assertEqual(status, 200)

                status, csv_text, _ = self._req(port, "GET", "/api/study/export.csv", write_hdr=False)
                self.assertEqual(status, 200)
                rows = list(csv.DictReader(io.StringIO(csv_text)))
                self.assertNotIn("W0", [r["task_id"] for r in rows])
                vo_t1 = next(r for r in rows if r["trial_key"] == "voice_only:T1")
                vg_t1 = next(r for r in rows if r["trial_key"] == "voice_gaze:T1")
                self.assertEqual(vo_t1["gaze_mode"], "off")
                self.assertEqual(vo_t1["gaze_enabled"], "0")
                self.assertEqual(vo_t1["condition"], "2d_voice_only")
                self.assertEqual(vg_t1["gaze_mode"], "on")
                self.assertEqual(vg_t1["gaze_enabled"], "1")
                self.assertEqual(vg_t1["condition"], "2d_voice_gaze")
            finally:
                server.shutdown()
                center.shutdown()
                server.server_close()
        finally:
            t.cleanup()

    def test_test_3d_locks_unity_vr_and_gaze_on(self):
        t = TempCtx()
        try:
            persisted = Settings(voice_host="blender", gaze_mode="off")
            save_settings(t.paths.settings_file, persisted)
            center, server, thread, port = self._serve(t.ctx, "test_3d", persisted)
            try:
                status, raw, _ = self._req(port, "GET", "/api/state", write_hdr=False)
                self.assertEqual(status, 200)
                state = json.loads(raw)
                self.assertEqual(state["app_mode"], "test_3d")
                self.assertEqual(state["settings"]["voice_host"], "unity_vr")
                self.assertEqual(state["settings"]["gaze_mode"], "on")
                self.assertEqual(state["mode_info"]["badge"], "3D TEST · GROUP B")
                bundled = bundled_study_project()
                if bundled is not None:
                    self.assertEqual(state["settings"]["unity_vr_project"], str(bundled))
                    self.assertEqual(state["study"]["study_project"], str(bundled))
                    self.assertEqual(load_settings(t.paths.settings_file).unity_vr_project, "")
            finally:
                server.shutdown()
                center.shutdown()
                server.server_close()
        finally:
            t.cleanup()

    def test_test_2d_preselects_bundled_study_project_without_mutating_disk(self):
        t = TempCtx()
        try:
            persisted = Settings(voice_host="blender", gaze_mode="off")
            save_settings(t.paths.settings_file, persisted)
            effective = apply_mode_settings(persisted, "test_2d")
            bundled = bundled_study_project()
            if bundled is not None:
                self.assertEqual(effective.unity_project, str(bundled))
                self.assertEqual(load_settings(t.paths.settings_file).unity_project, "")
        finally:
            t.cleanup()

    def test_study_mode_unity_project_offers_direct_launch_and_same_major_fallback(self):
        from gazevoice.components.unity import Unity, UnityProject
        from gazevoice.runner import FakeRunner
        from .helpers import fake_unity_editor

        bundled = bundled_study_project()
        if bundled is None:
            self.skipTest("unity_study_project not present")

        t = TempCtx()
        try:
            runner = FakeRunner()
            runner.add(["pgrep", "-x", "Unity"], returncode=1)
            editors = t.root / "Editors"
            editors.mkdir()
            fake_unity_editor(editors, "6000.3.7f1")  # same major (6000) as study project (6000.7.1f1)
            t.ctx.runner = runner
            t.ctx.app_mode = "test_3d"
            t.ctx.settings = apply_mode_settings(Settings(), "test_3d")

            unity_unit = Unity(t.ctx)
            unity_unit.roots = (editors,)
            unity_unit.hub_app = t.root / "Unity Hub.app"
            unity_unit.hub_config = t.root / "UnityHub"
            proj_unit = UnityProject(t.ctx)
            proj_unit.roots = (editors,)

            # Patch editors() so mdfind isn't required in the fake env.
            found = [e for e in unity_unit.editors(fresh=True)]
            with mock.patch.object(Unity, "editors", return_value=found), \
                 mock.patch.object(UnityProject, "editors", return_value=found):
                u_state = unity_unit.check()
                p_state = proj_unit.check()

            self.assertEqual(u_state.health, Health.READY)
            self.assertTrue(u_state.offers("launch"))
            self.assertFalse(u_state.offers("setup"))  # no template setup detour needed!
            self.assertEqual(p_state.health, Health.READY)
            self.assertIn("Study scene", p_state.summary)
            self.assertTrue(p_state.offers("launch"))
            self.assertFalse(p_state.offers("create"))  # no blank New project detour!
            self.assertEqual(p_state.detail("Using Unity"), "6000.3.7f1")
        finally:
            t.cleanup()

    def test_ensure_study_scene_setup_seeds_empty_or_sample_only(self):
        from gazevoice.components.unity import _ensure_study_scene_setup

        t = TempCtx()
        try:
            proj = t.root / "study_proj"
            scenes = proj / "Assets" / "Scenes"
            scenes.mkdir(parents=True)
            (scenes / "GazeVoice VR.unity").write_text("%YAML 1.1\n", encoding="utf-8")
            setup = proj / "Library" / "LastSceneManagerSetup.txt"

            # Missing file -> seeded
            _ensure_study_scene_setup(proj)
            self.assertIn("Assets/Scenes/GazeVoice VR.unity", setup.read_text(encoding="utf-8"))

            # Empty sceneSetups: [] -> seeded
            setup.write_text("sceneSetups: []\n", encoding="utf-8")
            _ensure_study_scene_setup(proj)
            self.assertIn("Assets/Scenes/GazeVoice VR.unity", setup.read_text(encoding="utf-8"))

            # SampleScene.unity -> replaced with study scene
            setup.write_text("sceneSetups:\n- path: Assets/Scenes/SampleScene.unity\n", encoding="utf-8")
            _ensure_study_scene_setup(proj)
            self.assertIn("Assets/Scenes/GazeVoice VR.unity", setup.read_text(encoding="utf-8"))

            # Custom user scene -> preserved untouched
            custom = "sceneSetups:\n- path: Assets/Scenes/CustomRoom.unity\n  isActive: 1\n"
            setup.write_text(custom, encoding="utf-8")
            _ensure_study_scene_setup(proj)
            self.assertEqual(setup.read_text(encoding="utf-8"), custom)
        finally:
            t.cleanup()


@unittest.skipUnless(NODE, "node isn't installed")
class StudyDashboardTest(unittest.TestCase):
    def test_warmup_locks_gaze_and_language_then_restores_trial_controls(self):
        source = APP_JS.read_text(encoding="utf-8")
        helpers = source[source.index("function renderRouting("):source.index("function gazeRows(")]
        program = """
const assert = require("node:assert/strict");
const settings = {gaze_mode:"off", stt_language:"zh", voice_host:"unity_vr"};
const S = {state:{settings}};
let rows, mode;
const $ = () => ({replaceChildren(){rows=[];}, append(...items){rows.push(...items);}});
const appMode = () => mode, isTesting = () => true, component = () => null;
const h = (tag, attrs, ...children) => ({...attrs, children});
const stepRow = () => ({}), inputRow = stepRow, cameraRow = stepRow, unityMcpRows = () => [];
const routeRow = (label, name, value) => ({name, value});
""" + helpers + """
for (mode of ["test_3d", "test_2d"]) {
  S.studySelectedTask = "W0";
  renderRouting();
  assert.match(JSON.stringify(rows), /Always on/);
  assert.ok(!rows.some(r => ["gaze_mode", "gaze_source", "stt_language"].includes(r.name)));
  S.studySelectedTask = "voice_only:T1";
  renderRouting();
  assert.equal(rows.find(r => r.name === "gaze_mode").value, "off");
  assert.equal(rows.find(r => r.name === "stt_language").value, "zh");
}
"""
        result = subprocess.run([NODE, "-"], input=program, capture_output=True, text=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_warmup_voice_controls_show_mic_and_clear_input_without_null_or_history(self):
        source = APP_JS.read_text(encoding="utf-8")
        helpers = source[source.index("function voice()"):source.index("function commandList(")]
        program = """
const assert = require("node:assert/strict");
const S = {studySelectedTask:"W0", voice:{state:"ready", practice:true, hands_free:true,
  mic_name:"Laptop mic", vr:true, recent:[{heard:"private"}]}};
const VOICE_WORDS = {ready:["ready","Ready"]};
const jobRunning = () => false, isTesting = () => true, studySessionActive = () => false;
const preservingFocus = (fn) => fn(), muteKey = () => "Pause listening";
const elements = [], calls = [];
function voicePost(...args) { calls.push(args); }
function h(tag, props, ...children) {
  const el = {tag, props, children, querySelector:()=>null, replaceChildren:()=>{},
    append(...args) { assert.ok(!args.includes(null)); children.push(...args); }};
  elements.push(el);
  return el;
}
const box = h("div", {}), note = {};
const $ = id => id === "voice" ? box : note;
""" + helpers + """
renderVoice();
assert.ok(JSON.stringify(box).includes("Laptop mic"));
assert.ok(!JSON.stringify(box).includes("private"));
assert.ok(!JSON.stringify(box).includes("voice-undo"));
const input = elements.find(el => el.tag === "input");
assert.equal(input.props.autocomplete, "off");
input.value = "Walk forward";
elements.find(el => el.tag === "form").props.onsubmit({preventDefault(){}});
assert.equal(input.value, "");
assert.deepEqual(calls, [["say", {text:"Walk forward",practice:true}]]);
assert.ok(!JSON.stringify(S).includes("Walk forward"));
"""
        result = subprocess.run([NODE, "-"], input=program, capture_output=True, text=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_warmup_screen_has_no_registration_scoring_or_recording_controls(self):
        source = APP_JS.read_text(encoding="utf-8")
        helpers = source[source.index("function renderWarmup("):source.index("// ---------- header ----------")]
        program = """
const assert = require("node:assert/strict");
const S = {studySelectedBlock: "warmup", studyDraft:{order_index:0}, studySelectedTask:null};
const screen = new Map();
const panel = {replaceChildren:()=>screen.clear(), setAttribute:()=>{}, append:()=>{}};
const $ = () => panel, preservingFocus = fn => fn(), syncStudyTimer = () => {};
const isTesting = () => true, modeInfo = () => ({}), appMode = () => "test_3d";
const voice = () => ({state:"off"}), voiceOn = () => false, jobRunning = () => false;
const studyState = () => ({tasks:[{id:"W0",title:"Explore",goal:"Walk forward"}]});
function h(tag, props, ...children) {
  assert.ok(!["input","form","select"].includes(tag));
  if (tag === "button") screen.set(props["data-focus-key"], props.onclick);
  return {tag, props, children};
}
let selection;
function selectStudyTask(...args){selection = args;}
""" + helpers + """
renderStudy();
assert.deepEqual([...screen.keys()], ["study-practice", "study-continue"]);
screen.get("study-practice")();
assert.deepEqual(selection, ["warmup", "W0"]);
"""
        result = subprocess.run([NODE, "-"], input=program, capture_output=True, text=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_select_room_uses_bridge_and_ignores_double_clicks(self):
        source = APP_JS.read_text(encoding="utf-8")
        helpers = source[source.index("function showStudyRoom("):source.index("async function resetStudyScene(")]
        program = """
const assert = require("node:assert/strict");
const S = {studySelectedTask: "W0"};
const appMode = () => "test_3d", studyState = () => ({session: {}});
const renderVoice = () => {}, renderStudy = () => {};
let pending, calls = 0;
const send = (method, path, payload) => {
  assert.equal(method, "POST");
  assert.equal(path, "/api/study/scene");
  calls++;
  assert.equal(payload.task_id, calls === 1 ? "T3" : "T4");
  assert.equal(payload.trial_key, "voice_gaze:" + payload.task_id);
  return new Promise(resolve => { pending = resolve; });
};
""" + helpers + """
(async () => {
  const loading = selectStudyTask("voice_gaze", "voice_gaze:T3");
  assert.equal(S.studySceneBusy, true);
  await selectStudyTask("voice_gaze", "voice_gaze:T4");
  assert.equal(calls, 1);
  pending({ok:true, data:{scene:"T3", active:true}});
  await loading;
  assert.equal(S.studySelectedTask, "voice_gaze:T3");
  assert.equal(S.studySceneBusy, false);
  const failed = selectStudyTask("voice_gaze", "voice_gaze:T4");
  pending({ok:false, data:{error:"offline"}});
  await failed;
  assert.equal(S.studyError, "offline");
  assert.equal(S.studySelectedTask, "voice_gaze:T3");
})().catch(e => { console.error(e); process.exitCode = 1; });
"""
        result = subprocess.run([NODE, "-e", program], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_index_html_has_study_bench_and_mode_badge_hidden_by_default(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertIn('id="mode-badge" hidden', html)
        self.assertIn('id="study" aria-labelledby="study-h" hidden', html)
        self.assertIn('id="study-panel"', html)

    def test_js_helpers_format_elapsed_and_detect_testing_modes(self):
        source = APP_JS.read_text(encoding="utf-8")
        # Full syntax check on app.js
        chk = subprocess.run([NODE, "--check", str(APP_JS)], capture_output=True, text=True, encoding="utf-8", timeout=15)
        self.assertEqual(chk.returncode, 0, chk.stderr)
        self.assertIn("Start session & voice", source)
        self.assertIn("Voice starts automatically when you click Start session & voice above.", source)
        self.assertIn("Study data folder:", source)

        snippets = []
        for fn in ("fmtElapsed", "taskLed", "appMode", "isTesting", "studyState", "studySessionActive"):
            m = re.search(rf"^function {fn}\(.*?^\}}\n", source, re.DOTALL | re.MULTILINE)
            self.assertIsNotNone(m, fn)
            snippets.append(m.group(0))
        program = (
            "let S = { state: { app_mode: 'test_2d', study: { session: null } }, study: null };\n"
            + "\n".join(snippets)
            + "\nconst activeNone = studySessionActive();\n"
              "S.study = { session: { participant_id: 'P01', ended_at: null } };\n"
              "const activeLive = studySessionActive();\n"
              "S.study = { session: { participant_id: 'P01', ended_at: 123 } };\n"
              "const activeEnded = studySessionActive();\n"
              "console.log(JSON.stringify({"
              "t: fmtElapsed(75.34), ledRun: taskLed('running'), ledPass: taskLed('passed'), "
              "ledFail: taskLed('failed'), m1: isTesting(), m2: (S.state.app_mode='product', isTesting()), "
              "activeNone, activeLive, activeEnded"
              "}));\n"
        )
        done = subprocess.run([NODE, "-e", program], capture_output=True, text=True, encoding="utf-8", timeout=15)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {
            "t": "01:15.3", "ledRun": "rec", "ledPass": "live", "ledFail": "fault", "m1": True, "m2": False,
            "activeNone": False, "activeLive": True, "activeEnded": False,
        })


class SplitScenesTest(unittest.TestCase):
    def test_tasks_map_to_distinct_standalone_scenes(self):
        from gazevoice.study import STUDY_TASKS
        from gazevoice.unity_install import bridge_current

        expected = {
            "W0": "Assets/Scenes/GazeVoice VR.unity",
            "T1": "Assets/Scenes/Study_T1_Vases.unity",
            "T2": "Assets/Scenes/Study_T2_Sofa.unity",
            "T3": "Assets/Scenes/Study_T3_Chairs.unity",
            "T4": "Assets/Scenes/Study_T4_Desk.unity",
        }
        actual = {t["id"]: t["scene_path"] for t in STUDY_TASKS}
        self.assertEqual(actual, expected)
        self.assertEqual(len(set(actual.values())), 5)
        proj = bundled_study_project()
        if proj is not None:
            self.assertTrue(bridge_current(proj))

    def test_study_scene_endpoint_and_task_auto_switch(self):
        from gazevoice.server import app as server_app

        t = TempCtx()
        try:
            center = ControlCenter(t.ctx, [_ReadyUnit(t.ctx, cid) for cid in ("microphone", "speech", "claude", "unity_vr")],
                                   app_mode="test_3d", voice_factory=lambda _: _FakeVoice(vr=True))
            server = make_server(center, "127.0.0.1", 0)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                def post(path, payload):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    conn.request(
                        "POST",
                        path,
                        body=json.dumps(payload),
                        headers={"Content-Type": "application/json", "X-GazeVoice": "1"},
                    )
                    resp = conn.getresponse()
                    data = json.loads(resp.read().decode("utf-8"))
                    conn.close()
                    return resp.status, data

                # Invalid task_id rejected
                code, data = post("/api/study/scene", {"task_id": "T99"})
                self.assertEqual(code, 400)

                # Bridge offline returns 503 cleanly
                with mock.patch.object(server_app, "port_open", return_value=False):
                    code, data = post("/api/study/scene", {"task_id": "T1", "reset": True})
                    self.assertEqual(code, 503)
                    self.assertFalse(data["ok"])

                # Bridge online forwards open_scene payload
                fake_bridge = _StudyBridge()
                calls = fake_bridge.opens

                with mock.patch.object(server_app, "port_open", return_value=True), \
                     mock.patch.object(server_app, "bridge_request", side_effect=fake_bridge):
                    code, data = post("/api/study/scene", {"task_id": "T2", "reset": True})
                    self.assertEqual(code, 200)
                    self.assertEqual(data["scene_path"], "Assets/Scenes/Study_T2_Sofa.unity")
                    self.assertEqual(calls[-1], {
                        "cmd": "open_scene",
                        "scene": "Assets/Scenes/Study_T2_Sofa.unity",
                        "reset": True,
                        "only_if_different": False,
                    })

                    # Start session -> start Block 1 voice_only:T3 (only_if_different=True, reset=False) -> reset -> Block 2 voice_gaze:T3 (auto reset=True!)
                    code, _ = post("/api/study/session", {"participant_id": "P10", "experience": "novice", "order_index": 0})
                    self.assertEqual(code, 200)
                    self.assertEqual(calls[-1]["scene"], "Assets/Scenes/Study_T1_Vases.unity")
                    self.assertTrue(fake_bridge.playing)
                    code, snap = post("/api/study/task", {"action": "start", "trial_key": "voice_only:T3"})
                    self.assertEqual(code, 200)
                    self.assertEqual(snap["session"]["trials"]["voice_only:T3"]["scene_path"], "Assets/Scenes/Study_T3_Chairs.unity")
                    self.assertEqual(fake_bridge.moves[-3:], ["vr_stop", "open_scene", "vr_play"])
                    self.assertEqual(calls[-1], {
                        "cmd": "open_scene",
                        "scene": "Assets/Scenes/Study_T3_Chairs.unity",
                        "reset": False,
                        "only_if_different": True,
                    })
                    code, _ = post("/api/study/task", {"action": "reset", "trial_key": "voice_only:T3"})
                    self.assertEqual(code, 200)
                    self.assertEqual(calls[-1], {
                        "cmd": "open_scene",
                        "scene": "Assets/Scenes/Study_T3_Chairs.unity",
                        "reset": True,
                        "only_if_different": False,
                    })
                    code, snap = post("/api/study/task", {"action": "start", "trial_key": "voice_gaze:T3"})
                    self.assertEqual(code, 200)
                    self.assertEqual(snap["session"]["trials"]["voice_gaze:T3"]["block_index"], 2)
                    self.assertEqual(calls[-1], {
                        "cmd": "open_scene",
                        "scene": "Assets/Scenes/Study_T3_Chairs.unity",
                        "reset": True,
                        "only_if_different": False,
                    })
            finally:
                server.shutdown()
                server.server_close()
                center.shutdown()
        finally:
            t.cleanup()

    def test_reset_all_and_current_scene_endpoints(self):
        from gazevoice.server import app as server_app

        t = TempCtx()
        try:
            center = ControlCenter(t.ctx, [_ReadyUnit(t.ctx, "unity")], app_mode="test_2d")
            server = make_server(center, "127.0.0.1", 0)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                def post(path, payload, csrf=True):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    headers = {"Content-Type": "application/json"}
                    if csrf:
                        headers["X-GazeVoice"] = "1"
                    conn.request("POST", path, body=json.dumps(payload), headers=headers)
                    resp = conn.getresponse()
                    data = json.loads(resp.read().decode("utf-8"))
                    conn.close()
                    return resp.status, data

                # CSRF protection on reset_scenes
                code, _ = post("/api/study/reset_scenes", {}, csrf=False)
                self.assertEqual(code, 403)

                # Invalid open_task_id rejected
                code, _ = post("/api/study/reset_scenes", {"open_task_id": "T99"})
                self.assertEqual(code, 400)

                # Offline Unity returns 503
                with mock.patch.object(server_app, "port_open", return_value=False):
                    code, data = post("/api/study/reset_scenes", {})
                    self.assertEqual(code, 503)
                    self.assertFalse(data["ok"])

                # Online Unity forwards reset_all_scenes and current scene reset
                calls = []
                def fake_bridge(req, port=None, timeout=None):
                    calls.append(req)
                    if req["cmd"] == "reset_all_scenes":
                        return {"ok": True, "reset_count": 5, "scene": req["scene"], "scenes": [req["scene"]], "queued": False}
                    return {"ok": True, "scene": "Assets/Scenes/Study_T1_Vases.unity", "reset_applied": True, "queued": False}

                with mock.patch.object(server_app, "port_open", return_value=True), \
                     mock.patch.object(server_app, "bridge_request", side_effect=fake_bridge):
                    code, data = post("/api/study/reset_scenes", {"open_task_id": "W0"})
                    self.assertEqual(code, 200)
                    self.assertTrue(data["ok"])
                    self.assertEqual(data["reset_count"], 5)
                    self.assertEqual(calls[-1], {
                        "cmd": "reset_all_scenes",
                        "scene": "Assets/Scenes/GazeVoice VR.unity",
                    })

                    code, data = post("/api/study/scene", {"task_id": "current", "reset": True})
                    self.assertEqual(code, 200)
                    self.assertTrue(data["ok"])
                    self.assertEqual(calls[-1], {
                        "cmd": "open_scene",
                        "scene": "",
                        "reset": True,
                        "only_if_different": False,
                    })
            finally:
                server.shutdown()
                server.server_close()
                center.shutdown()
        finally:
            t.cleanup()


if __name__ == "__main__":
    unittest.main()
