"""Tests for 2D / 3D Unity testing modes, CLI flags, StudyTracker, HTTP API, and dashboard wiring."""

from __future__ import annotations

import contextlib
import csv
import http.client
import io
import json
import re
import shutil
import subprocess
import threading
import unittest
from pathlib import Path
from unittest import mock

from gazevoice import __main__ as entry
from gazevoice.components.base import Component, Health
from gazevoice.events import EventBus
from gazevoice.paths import AppPaths
from gazevoice.server.app import ControlCenter, make_server
from gazevoice.settings import Settings, load_settings, save_settings
from gazevoice.study import LATIN_SQUARE_ORDERS, StudyTracker, apply_mode_settings, normalize_cli_mode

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
            self.assertEqual(snap["session"]["task_order"], list(LATIN_SQUARE_ORDERS[2]))

            tracker.task_action("start", "T3")
            now[0] = 1012.5
            # Same command ID published across stages should count ONCE with its final kind.
            bus.publish("voice.command", {"id": "c1", "stage": "refining"})
            bus.publish("voice.command", {"id": "c1", "stage": "done", "kind": "command"})
            bus.publish("voice.command", {"id": "c2", "stage": "done", "kind": "undo"})
            bus.publish("voice.command", {"id": "c3", "stage": "stopped", "kind": "stop"})
            tracker.task_action("adjust", "T3", wrong_object_edits=2, notes="missed chair")
            now[0] = 1025.0
            tracker.task_action("complete", "T3")

            # Starting another task fails if one is already running.
            tracker.task_action("start", "T1")
            with self.assertRaises(ValueError):
                tracker.task_action("start", "T2")
            now[0] = 1040.0
            tracker.task_action("fail", "T1")

            # Reset clears a trial cleanly.
            tracker.task_action("start", "W0")
            tracker.task_action("reset", "W0")

            ended = tracker.end_session()
            s = ended["session"]
            self.assertEqual(s["trials"]["T3"]["elapsed_s"], 25.0)
            self.assertEqual(s["trials"]["T3"]["command_count"], 3)
            self.assertEqual(s["trials"]["T3"]["undo_count"], 1)
            self.assertEqual(s["trials"]["T3"]["stop_count"], 1)
            self.assertEqual(s["trials"]["T3"]["wrong_object_edits"], 2)
            self.assertEqual(s["trials"]["T3"]["notes"], "missed chair")
            self.assertEqual(s["trials"]["T1"]["status"], "failed")
            self.assertEqual(s["trials"]["T1"]["elapsed_s"], 15.0)
            self.assertEqual(s["trials"]["W0"]["status"], "pending")
            self.assertEqual(s["summary"]["completed"], 2)
            self.assertEqual(s["summary"]["passed"], 1)
            self.assertEqual(s["summary"]["mean_time_s"], 20.0)

            self.assertTrue(Path(s["json_path"]).is_file())
            self.assertTrue(Path(s["csv_path"]).is_file())
            master = t.paths.logs / "studies" / "study_trials_master.csv"
            self.assertTrue(master.is_file())
            with master.open("r", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 4)  # scored tasks only (T1-T4)
            self.assertEqual({r["task_id"] for r in rows}, {"T1", "T2", "T3", "T4"})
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


class StudyHttpApiTest(unittest.TestCase):
    def _serve(self, ctx, app_mode: str, persisted: Settings):
        effective = apply_mode_settings(persisted, app_mode)
        ctx.settings = effective
        units = [_ReadyUnit(ctx, cid) for cid in ("microphone", "speech", "claude", "unity_vr")]
        center = ControlCenter(ctx, units, app_mode=app_mode, persisted_settings=persisted)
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

                # Attempting to flip locked keys fails cleanly with 400.
                status, _, _ = self._req(port, "PUT", "/api/settings", {"voice_host": "blender"})
                self.assertEqual(status, 400)
                status, _, _ = self._req(port, "PUT", "/api/settings", {"gaze_mode": "off"})
                self.assertEqual(status, 400)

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
            finally:
                server.shutdown()
                center.shutdown()
                server.server_close()
        finally:
            t.cleanup()


@unittest.skipUnless(NODE, "node isn't installed")
class StudyDashboardTest(unittest.TestCase):
    def test_index_html_has_study_bench_and_mode_badge_hidden_by_default(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertIn('id="mode-badge" hidden', html)
        self.assertIn('id="study" aria-labelledby="study-h" hidden', html)
        self.assertIn('id="study-panel"', html)

    def test_js_helpers_format_elapsed_and_detect_testing_modes(self):
        source = APP_JS.read_text(encoding="utf-8")
        snippets = []
        for fn in ("fmtElapsed", "taskLed", "appMode", "isTesting"):
            m = re.search(rf"^function {fn}\(.*?^\}}\n", source, re.DOTALL | re.MULTILINE)
            self.assertIsNotNone(m, fn)
            snippets.append(m.group(0))
        program = (
            "let S = { state: { app_mode: 'test_2d' } };\n"
            + "\n".join(snippets)
            + "\nconsole.log(JSON.stringify({"
              "t: fmtElapsed(75.34), ledRun: taskLed('running'), ledPass: taskLed('passed'), "
              "ledFail: taskLed('failed'), m1: isTesting(), m2: (S.state.app_mode='product', isTesting())"
              "}));\n"
        )
        done = subprocess.run([NODE, "-e", program], capture_output=True, text=True, encoding="utf-8", timeout=15)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {
            "t": "01:15.3", "ledRun": "rec", "ledPass": "live", "ledFail": "fault", "m1": True, "m2": False,
        })


if __name__ == "__main__":
    unittest.main()
