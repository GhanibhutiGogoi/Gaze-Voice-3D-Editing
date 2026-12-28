"""Tests for Antigravity CLI (`agy`) integration across components, voice loop, settings, and platforms."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from gazevoice.components.base import Health
from gazevoice.components.brains import (
    BRAIN_ORDER,
    ClaudeCode,
    Codex,
    GeminiCLI,
    TEST_PROMPT,
    agy_env,
    agy_headless_argv,
    extract_agy_tool_name,
    parse_agy_login_status,
    parse_agy_stream_json,
    pick_brain,
    write_agy_workspace,
)
from gazevoice.events import EventBus
from gazevoice.jobs import JobError
from gazevoice.platforms import command_argv, find_executable
from gazevoice.settings import BUILTIN_SOURCES, Settings, load_settings, save_settings, update_settings
from gazevoice.voice.brains import GeminiSession
from gazevoice.voice.wiring import build_voice

from .helpers import TempCtx, make_job

FIXTURES = Path(__file__).parent / "fixtures"
FAKE_AGY = [sys.executable, str(FIXTURES / "fake_gemini.py")]
AGY_WHICH = {"agy": "/Users/test/.gemini/bin/agy"}


class AgyHelpersTest(unittest.TestCase):
    def test_agy_env_strips_api_keys(self):
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "secret1", "GOOGLE_API_KEY": "secret2", "KEEP": "ok"}, clear=False):
            env = agy_env({"EXTRA": "1"})
        self.assertNotIn("GEMINI_API_KEY", env)
        self.assertNotIn("GOOGLE_API_KEY", env)
        self.assertEqual(env["KEEP"], "ok")
        self.assertEqual(env["EXTRA"], "1")

    def test_write_agy_workspace_and_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            prompt = Path(tmp) / "editor.md"
            prompt.write_text("You are a Unity editor.\n", encoding="utf-8")
            ws, settings_file = write_agy_workspace(
                Path(tmp) / "ws",
                system_prompt_file=prompt,
                mcp_cmd={"command": "python3", "args": ["srv.py"]},
                server_name="unity",
            )
            self.assertEqual(ws, (Path(tmp) / "ws").resolve())
            agents_text = (ws / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("You are a Unity editor.", agents_text)
            self.assertIn("`unity` MCP server tools", agents_text)
            mcp = json.loads((ws / ".agents" / "mcp_config.json").read_text(encoding="utf-8"))
            self.assertEqual(mcp["mcpServers"]["unity"], {"command": "python3", "args": ["srv.py"]})
            cfg = json.loads(settings_file.read_text(encoding="utf-8"))
            self.assertEqual(cfg["trustedWorkspaces"], [str(ws)])
            self.assertEqual(cfg["modelProvider"], "")

            # Re-writing without prompt or MCP removes stale AGENTS.md and mcp_config.json.
            write_agy_workspace(ws, system_prompt_file=None, mcp_cmd=None, server_name="unity")
            self.assertFalse((ws / "AGENTS.md").exists())
            self.assertFalse((ws / ".agents" / "mcp_config.json").exists())

    def test_extract_agy_tool_name(self):
        self.assertIsNone(extract_agy_tool_name({"tool_name": "read_file"}))
        self.assertIsNone(extract_agy_tool_name({"tool_name": "view_file"}))
        self.assertIsNone(extract_agy_tool_name({"tool_name": "grep_search"}))
        self.assertEqual(
            extract_agy_tool_name({
                "tool_name": "call_mcp_tool",
                "tool_info": {"name": "call_mcp_tool", "parameters": {"ServerName": "unity", "ToolName": "run_csharp"}},
            }),
            "run_csharp",
        )
        self.assertEqual(extract_agy_tool_name({"tool_name": "mcp__blender__add_cube"}), "add_cube")
        self.assertEqual(extract_agy_tool_name({"tool_name": "custom_tool"}), "custom_tool")

    def test_parse_agy_stream_json_and_login_status(self):
        stream = "\n".join([
            "noise",
            json.dumps({"event": "init", "conversation_id": "conv-42"}),
            json.dumps({"event": "step_update", "step_update": {
                "step_index": 1, "state": "DONE", "step_type": "tool", "tool_name": "read_file",
            }}),
            json.dumps({"event": "step_update", "step_update": {
                "step_index": 2, "state": "ACTIVE", "step_type": "tool", "tool_name": "call_mcp_tool",
                "tool_info": {"name": "call_mcp_tool", "parameters": {"ToolName": "scene_info"}},
            }}),
            json.dumps({"event": "step_update", "step_update": {
                "step_index": 2, "state": "DONE", "step_type": "tool", "tool_name": "call_mcp_tool",
                "tool_info": {"name": "call_mcp_tool", "parameters": {"ToolName": "scene_info"}},
            }}),
            json.dumps({"event": "step_update", "step_update": {
                "step_index": 3, "state": "ACTIVE", "step_type": "agent_response", "text_delta": "All ",
            }}),
            json.dumps({"event": "step_update", "step_update": {
                "step_index": 3, "state": "DONE", "step_type": "agent_response", "text_delta": "done\n",
            }}),
            json.dumps({"event": "result", "result": {
                "conversation_id": "conv-42", "status": "SUCCESS", "response": "All done\n",
            }}),
        ])
        reply, cid, tools, err = parse_agy_stream_json(stream)
        self.assertEqual((reply, cid, tools, err), ("All done", "conv-42", ["scene_info"], None))

        delta_only = "\n".join([
            json.dumps({"event": "step_update", "step_update": {
                "step_index": 1, "state": "ACTIVE", "step_type": "agent_response", "text_delta": "Hel",
            }}),
            json.dumps({"event": "step_update", "step_update": {
                "step_index": 1, "state": "DONE", "step_type": "agent_response", "text_delta": "lo!",
            }}),
            json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": ""}}),
        ])
        self.assertEqual(parse_agy_stream_json(delta_only)[0], "Hello!")

        failed = json.dumps({"event": "result", "result": {"status": "ERROR", "error": "Auth expired"}})
        self.assertEqual(parse_agy_stream_json(failed)[3], "Auth expired")

        self.assertEqual(
            parse_agy_login_status("Signed in as alice@example.com (Google OAuth).\n"),
            ("alice@example.com", "Google OAuth"),
        )


class AgyComponentTest(unittest.TestCase):
    def setUp(self):
        self.t = TempCtx(which=AGY_WHICH)
        self.t.runner.add(["agy", "--version"], stdout="1.6.4\n")

    def tearDown(self):
        self.t.cleanup()

    def test_missing_cli(self):
        self.t.runner.set_which("agy", None)
        state = GeminiCLI(self.t.ctx).check()
        self.assertEqual(state.health, Health.MISSING)
        self.assertIn("agy login", state.summary)

    def test_signed_in_and_test_action(self):
        self.t.runner.add(["agy", "login", "--status"], stdout="Signed in as alice@example.com (Google OAuth).\n")
        comp = GeminiCLI(self.t.ctx)
        state = comp.check()
        self.assertEqual(state.health, Health.READY)
        self.assertEqual(state.summary, "Logged in · Google OAuth")
        self.assertIn(("Version", "1.6.4"), state.details)
        self.assertIn(("Account", "alice@example.com"), state.details)

        settings_file = (self.t.ctx.paths.work / "agy-check").resolve() / ".agy-settings.json"
        argv = agy_headless_argv(TEST_PROMPT, settings_file, allow_tools=False)
        ok_out = "\n".join([
            json.dumps({"event": "init", "conversation_id": "c1"}),
            json.dumps({"event": "result", "result": {"conversation_id": "c1", "status": "SUCCESS", "response": "ready\n"}}),
        ])
        self.t.runner.add(argv, stdout=ok_out)
        res = comp.run_action("test", make_job("gemini"))
        self.assertEqual(res["reply"], "ready")

        bad_out = json.dumps({"event": "result", "result": {"status": "ERROR", "error": "Sign in required"}})
        self.t.runner.add(argv, stdout=bad_out)
        with self.assertRaises(JobError):
            comp.run_action("test", make_job("gemini"))

    def test_transient_verify_error_and_logged_out(self):
        self.t.runner.add(
            ["agy", "login", "--status"],
            returncode=1,
            stderr='Error: could not verify saved credentials: Post "https://oauth2.googleapis.com/token": EOF\n',
        )
        state = GeminiCLI(self.t.ctx).check()
        self.assertEqual(state.health, Health.INSTALLED)
        self.assertIn("Refresh", state.summary)

        self.t.runner.add(["agy", "login", "--status"], returncode=1, stdout="Not signed in.\n")
        state = GeminiCLI(self.t.ctx).check()
        self.assertEqual(state.health, Health.INSTALLED)
        self.assertIn("agy login", state.summary)

    def test_usage_fallback_when_login_subcommand_removed(self):
        self.t.runner.add(
            ["agy", "login", "--status"],
            returncode=2,
            stderr='Error: unexpected argument "login".\n',
        )
        self.t.runner.add(
            ["agy", "usage"],
            returncode=0,
            stdout="Gemini Models\tWeekly Limit Remaining\t89%\t2027-01-03T02:46:24Z\n",
        )
        state = GeminiCLI(self.t.ctx).check()
        self.assertEqual(state.health, Health.READY)
        self.assertEqual(state.summary, "Logged in · Antigravity")
        self.assertIn(("Quota", "Gemini 89% weekly"), state.details)

        self.t.ctx.probes.clear()
        self.t.runner.add(["agy", "usage"], returncode=1, stderr="Not signed in.\n")
        state = GeminiCLI(self.t.ctx).check()
        self.assertEqual(state.health, Health.INSTALLED)
        self.assertIn("Not logged in", state.summary)


class GeminiSessionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.prompt = Path(self.tmp.name) / "editor.md"
        self.prompt.write_text("You are a Unity editor.\n", encoding="utf-8")

    def test_persistent_multi_turn_warmup_mcp_and_api_key_stripping(self):
        import re

        seen_tools: list[str] = []
        session = GeminiSession(
            Path(self.tmp.name) / "ws",
            system_prompt_file=self.prompt,
            mcp_cmd={"command": "python3", "args": ["srv.py"]},
            model="gemini-helium-low",
            command=FAKE_AGY,
            env={"GEMINI_API_KEY": "should-be-stripped", "GOOGLE_API_KEY": "also-stripped"},
            mcp_server="unity",
        )
        self.addCleanup(session.close)
        session.start(warmup="warmup")
        self.assertTrue(session.alive)
        self.assertEqual(session.conversation_id, "agy-conv-1")
        self.assertEqual(session.init, {"model": "gemini-helium-low", "provider": "Antigravity"})

        t1 = session.send("first", on_tool=seen_tools.append)
        self.assertFalse(t1.is_error)
        self.assertEqual(seen_tools, ["run_csharp"])
        self.assertEqual(t1.tools, ["run_csharp"])
        m = re.search(r"pid=(\d+)", t1.text)
        self.assertIsNotNone(m)
        worker_pid = m.group(1)
        self.assertIn("a=True|t=True|mp=''|tools=True", t1.text)

        t2 = session.send("second")
        self.assertFalse(t2.is_error)
        self.assertIn(f"pid={worker_pid}", t2.text)  # same warm process reused
        self.assertIn("reply:second|", t2.text)

    def test_delta_fallback_and_error_result(self):
        session = GeminiSession(Path(self.tmp.name) / "ws2", command=FAKE_AGY)
        self.addCleanup(session.close)
        session.start()
        self.assertEqual(session.send("delta_only").text, "Hello!")
        bad = session.send("fail")
        self.assertTrue(bad.is_error)
        self.assertIn("Quota exceeded", bad.text)

    def test_interrupt_ends_turn_and_next_turn_resumes_conversation(self):
        session = GeminiSession(Path(self.tmp.name) / "ws3", command=FAKE_AGY)
        self.addCleanup(session.close)
        session.start()
        self.assertFalse(session.send("hello").is_error)
        self.assertEqual(session.conversation_id, "agy-conv-1")

        out = []
        th = threading.Thread(target=lambda: out.append(session.send("slow", timeout=10)))
        th.start()
        time.sleep(0.25)
        session.interrupt()
        th.join(5)
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].interrupted)

        resumed = session.send("after")
        self.assertFalse(resumed.is_error)
        self.assertIn("r=True", resumed.text)
        self.assertIn("cid=agy-conv-1", resumed.text)


class AgyPlatformAndWiringTest(unittest.TestCase):
    def test_find_executable_and_command_argv_locate_agy_in_gemini_bin(self):
        with tempfile.TemporaryDirectory() as home:
            agy_dir = Path(home) / ".gemini" / "bin"
            agy_dir.mkdir(parents=True)
            is_win = sys.platform == "win32"
            agy_bin = agy_dir / ("agy.exe" if is_win else "agy")
            agy_bin.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
            agy_bin.chmod(0o755)
            with mock.patch("gazevoice.platforms.is_windows", return_value=is_win), \
                 mock.patch("gazevoice.platforms.Path.home", return_value=Path(home)), \
                 mock.patch("gazevoice.platforms.app_data", return_value=Path(home) / "AppData" / "Local"), \
                 mock.patch.dict(os.environ, {"PATH": "/nonexistent"}, clear=False):
                found = find_executable("agy")
                self.assertIsNotNone(found)
                self.assertEqual(found.lower() if is_win else found, str(agy_bin).lower() if is_win else str(agy_bin))
                resolved = command_argv(["agy", "--version"])
                self.assertEqual(resolved[0].lower() if is_win else resolved[0], str(agy_bin).lower() if is_win else str(agy_bin))
                self.assertEqual(resolved[1:], ["--version"])

    def test_settings_migration_and_brain_order(self):
        self.assertIn("gemini", BUILTIN_SOURCES)
        self.assertEqual(BRAIN_ORDER, ("claude", "codex", "gemini"))
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "settings.json"
            p.write_text(json.dumps({
                "editor_source": "gemini",
                "refiner_source": "gemini",
                "editor_gemini_model": "gemini-2.5-pro",
                "refiner_gemini_model": "gemini-3-flash-preview",
            }), encoding="utf-8")
            loaded = load_settings(p)
            self.assertEqual(loaded.editor_gemini_model, "default")
            self.assertEqual(loaded.refiner_gemini_model, "default")

            s = update_settings(Settings(), {
                "editor_source": "gemini",
                "refiner_source": "gemini",
                "editor_gemini_model": "gemini-4-neon-high",
                "refiner_gemini_model": "gemini-helium-low",
            })
            save_settings(p, s)
            self.assertEqual(load_settings(p), s)

    def test_pick_brain_falls_back_to_gemini_last(self):
        t = TempCtx()
        try:
            mk = lambda cls, h: cls(t.ctx).state(h, "")  # noqa: E731
            states = {
                "claude": mk(ClaudeCode, Health.MISSING),
                "codex": mk(Codex, Health.INSTALLED),
                "gemini": mk(GeminiCLI, Health.READY),
            }
            self.assertEqual(pick_brain(states, "auto"), "gemini")
            self.assertEqual(pick_brain({**states, "codex": mk(Codex, Health.READY)}, "auto"), "codex")
        finally:
            t.cleanup()

    def test_build_voice_wires_gemini_for_unity_with_warmup(self):
        t = TempCtx(which={"ffmpeg": "/usr/bin/ffmpeg", "uv": "/usr/bin/uv"})
        try:
            t.ctx.settings = update_settings(t.ctx.settings, {
                "voice_host": "unity",
                "editor_source": "gemini",
                "refiner_source": "gemini",
                "editor_gemini_model": "gemini-4-neon-high",
                "refiner_gemini_model": "gemini-helium-low",
            })
            voice = build_voice(t.ctx, EventBus(), {"refiner": "gemini", "editor": "gemini"})
            ed = voice.factories.editor()
            rf = voice.factories.refiner()
            self.assertIsInstance(ed, GeminiSession)
            self.assertIsInstance(rf, GeminiSession)
            self.assertEqual(ed.cwd.name, "agy-editor-unity")
            self.assertEqual(rf.cwd.name, "agy-refiner-unity")
            self.assertEqual(ed.model, "gemini-4-neon-high")
            self.assertEqual(rf.model, "gemini-helium-low")
            self.assertEqual(ed.mcp_server, "unity")
            self.assertIsNotNone(ed.mcp_cmd)
            self.assertIsNone(rf.mcp_cmd)
            self.assertIn("warmup", ed.start_kwargs)
            self.assertIn("warmup", rf.start_kwargs)
        finally:
            t.cleanup()


if __name__ == "__main__":
    unittest.main()
