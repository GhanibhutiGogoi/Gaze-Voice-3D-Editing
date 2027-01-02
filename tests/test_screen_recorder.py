"""Tests for cross-platform (Windows + macOS) Unity screen recording and H.264 compression."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from gazevoice import platforms
from gazevoice.screen_recorder import (
    CompressionConfig,
    ScreenRecorder,
    _WindowsWindowCapturer,
    _graceful_stop_process,
    build_capture_argv,
    build_compress_argv,
    build_window_pipe_argv,
    compress_video,
    select_macos_screen_index,
)

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


class ScreenRecorderArgvTest(unittest.TestCase):
    def test_windows_capture_argv_uses_gdigrab_and_optional_dshow_audio(self):
        cfg_no_audio = CompressionConfig(audio="none")
        argv = build_capture_argv("ffmpeg.exe", r"C:\logs\T1_raw.mp4", windows=True, config=cfg_no_audio)
        self.assertIn("-f", argv)
        self.assertEqual(argv[argv.index("-f") + 1], "gdigrab")
        self.assertEqual(argv[argv.index("-i") + 1], "desktop")
        self.assertEqual(argv[argv.index("-draw_mouse") + 1], "1")
        self.assertEqual(argv[argv.index("-c:v") + 1], "libx264")
        self.assertEqual(argv[argv.index("-pix_fmt") + 1], "yuv420p")
        self.assertIn("-an", argv)
        self.assertNotIn("dshow", argv)
        self.assertIn("scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1", argv)
        self.assertEqual(argv[argv.index("-movflags") + 1], "+faststart")

        cfg_audio = CompressionConfig(audio="aac 64k")
        argv_a = build_capture_argv(
            "ffmpeg.exe", r"C:\logs\T1_raw.mp4", windows=True, config=cfg_audio, audio_device="Headset Mic"
        )
        self.assertIn("dshow", argv_a)
        self.assertIn("audio=Headset Mic", argv_a)
        self.assertEqual(argv_a[argv_a.index("-c:a") + 1], "aac")
        self.assertEqual(argv_a[argv_a.index("-b:a") + 1], "64k")
        self.assertNotIn("-an", argv_a)

    def test_macos_capture_argv_uses_avfoundation_and_dynamic_screen_index(self):
        cfg = CompressionConfig(audio="none")
        argv = build_capture_argv("/opt/homebrew/bin/ffmpeg", "/tmp/T1_raw.mp4", windows=False, config=cfg, screen_index="2")
        self.assertEqual(argv[argv.index("-f") + 1], "avfoundation")
        self.assertEqual(argv[argv.index("-capture_cursor") + 1], "1")
        self.assertEqual(argv[argv.index("-i") + 1], "2:none")
        self.assertIn("-an", argv)

        cfg_audio = CompressionConfig(audio="aac 64k")
        argv_a = build_capture_argv(
            "/opt/homebrew/bin/ffmpeg", "/tmp/T1_raw.mp4", windows=False, config=cfg_audio, screen_index="3", audio_device="1"
        )
        self.assertEqual(argv_a[argv_a.index("-i") + 1], "3:1")
        self.assertEqual(argv_a[argv_a.index("-c:a") + 1], "aac")
        self.assertEqual(argv_a[argv_a.index("-b:a") + 1], "64k")

    def test_select_macos_screen_index_handles_cameras_and_localized_names(self):
        listing = """
[AVFoundation indev @ 0x1] AVFoundation video devices:
[AVFoundation indev @ 0x1] [0] FaceTime HD相机
[AVFoundation indev @ 0x1] [1] iPhone Continuity Camera
[AVFoundation indev @ 0x1] [2] Capture screen 1
[AVFoundation indev @ 0x1] [3] Capture screen 0
[AVFoundation indev @ 0x1] AVFoundation audio devices:
[AVFoundation indev @ 0x1] [0] MacBook Pro Microphone
"""
        self.assertEqual(select_macos_screen_index(listing), "3")
        self.assertIsNone(select_macos_screen_index("no devices here"))

    def test_compress_argv_matches_exact_h264_spec(self):
        cfg = CompressionConfig()
        argv = build_compress_argv("ffmpeg", "raw.mp4", "out.mp4", config=cfg)
        self.assertEqual(argv[argv.index("-c:v") + 1], "libx264")
        self.assertEqual(argv[argv.index("-crf") + 1], "28")
        self.assertEqual(argv[argv.index("-preset") + 1], "medium")
        self.assertEqual(argv[argv.index("-r") + 1], "30")
        self.assertEqual(argv[argv.index("-pix_fmt") + 1], "yuv420p")
        self.assertEqual(argv[argv.index("-movflags") + 1], "+faststart")
        self.assertIn("-an", argv)
        self.assertIn("scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1", argv)

        cfg_audio = CompressionConfig(audio="aac 64k")
        argv_a = build_compress_argv("ffmpeg", "raw.mp4", "out.mp4", config=cfg_audio)
        self.assertEqual(argv_a[argv_a.index("-c:a") + 1], "aac")
        self.assertEqual(argv_a[argv_a.index("-b:a") + 1], "64k")

    def test_graceful_stop_sends_q_before_escalating(self):
        proc = mock.Mock()
        proc.poll.return_value = None
        proc.stdin = mock.Mock()
        proc.stdin.closed = False
        proc.wait.return_value = 0

        with mock.patch.object(platforms, "signal_process_tree") as sig_tree:
            _graceful_stop_process(proc, timeout=1.0)
        proc.stdin.write.assert_called_once_with(b"q\n")
        proc.stdin.flush.assert_called_once()
        proc.stdin.close.assert_called_once()
        sig_tree.assert_not_called()

        # Timeout on graceful quit escalates to signal_process_tree.
        proc2 = mock.Mock()
        proc2.poll.return_value = None
        proc2.stdin = mock.Mock()
        proc2.stdin.closed = False
        proc2.wait.side_effect = [subprocess.TimeoutExpired(cmd="ffmpeg", timeout=0.1), 0]
        with mock.patch.object(platforms, "signal_process_tree") as sig_tree:
            _graceful_stop_process(proc2, timeout=0.1)
        self.assertTrue(sig_tree.called)

    def test_missing_ffmpeg_returns_non_fatal_error(self):
        recorder = ScreenRecorder(ffmpeg_resolver=lambda: None)
        with tempfile.TemporaryDirectory() as tmp:
            res = recorder.start(Path(tmp), "P01_T1_1")
        self.assertEqual(res["status"], "error")
        self.assertIsNone(recorder.started_at)
        self.assertIn("ffmpeg", res["error"].lower())

    def test_windows_capture_argv_supports_unity_region_and_macos_crop(self):
        cfg = CompressionConfig(audio="none")
        argv_win = build_capture_argv(
            "ffmpeg.exe", r"C:\logs\T1_raw.mp4", windows=True, config=cfg,
            region=(100, 40, 1400, 900),
        )
        self.assertEqual(argv_win[argv_win.index("-offset_x") + 1], "100")
        self.assertEqual(argv_win[argv_win.index("-offset_y") + 1], "40")
        self.assertEqual(argv_win[argv_win.index("-video_size") + 1], "1400x900")
        self.assertEqual(argv_win[argv_win.index("-i") + 1], "desktop")

        argv_mac = build_capture_argv(
            "/opt/homebrew/bin/ffmpeg", "/tmp/T1_raw.mp4", windows=False, config=cfg,
            screen_index="2", crop=(100, 50, 1280, 720),
        )
        vf = argv_mac[argv_mac.index("-vf") + 1]
        self.assertTrue(vf.startswith("crop=1280:720:100:50,scale=1280:720:"))

    def test_windows_recorder_uses_unity_region_and_falls_back_to_desktop_on_immediate_exit(self):
        spawned = []
        now = [1000.0]

        def advance(seconds):
            now[0] += seconds

        class FakeProc:
            def __init__(self, fail_now):
                self._fail = fail_now
                self.stdin = mock.Mock(closed=False)
                self.stdout = mock.Mock()
                self.stderr = mock.Mock()
                self.stderr.read.return_value = b"bad region" if fail_now else b""

            def poll(self):
                if self._fail:
                    now[0] += 2.0  # time spent on the failed region capture
                return 1 if self._fail else None

            def wait(self, timeout=None):
                return 0

        def fake_spawn(argv, **kwargs):
            spawned.append(list(argv))
            return FakeProc(fail_now=len(spawned) == 1)

        recorder = ScreenRecorder(
            ffmpeg_resolver=lambda: "ffmpeg.exe",
            region_resolver=lambda: (100, 40, 1400, 900),
        )
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(platforms, "is_windows", return_value=True), \
             mock.patch.object(platforms, "spawn", side_effect=fake_spawn), \
             mock.patch("gazevoice.screen_recorder.time") as fake_time:
            fake_time.monotonic.side_effect = lambda: now[0]
            fake_time.sleep.side_effect = advance
            res = recorder.start(Path(tmp), "P01_T1_1", clock=lambda: now[0])
            self.assertEqual(res["status"], "recording")
            self.assertEqual(recorder.started_at, 1002.0)
            self.assertEqual(datetime.fromisoformat(res["unity_screen_recording_start_ts"]).timestamp(), 1002.0)
            self.assertGreater(now[0], recorder.started_at)
            self.assertEqual(len(spawned), 2)
            self.assertIn("-offset_x", spawned[0])
            self.assertIn("-video_size", spawned[0])
            self.assertNotIn("-offset_x", spawned[1])
            self.assertNotIn("-video_size", spawned[1])
            self.assertEqual(spawned[1][spawned[1].index("-i") + 1], "desktop")
            recorder.stop(compress=False, clock=lambda: now[0])
            self.assertIsNone(recorder.started_at)

    def test_window_capture_timeout_is_not_a_successful_start(self):
        cap = _WindowsWindowCapturer(123, 720, 480, 30, mock.Mock())
        with mock.patch("gazevoice.screen_recorder.threading.Thread"):
            self.assertFalse(cap.start(wait_seconds=0))
        self.assertIn("first Unity window frame", cap.error)

    def test_build_window_pipe_argv_with_and_without_audio(self):
        cfg = CompressionConfig(audio="none")
        argv = build_window_pipe_argv(
            "ffmpeg.exe", r"C:\logs\T1_raw.mp4", width=1196, height=720, config=cfg,
        )
        self.assertEqual(argv[argv.index("-f") + 1], "rawvideo")
        self.assertEqual(argv[argv.index("-pix_fmt") + 1], "bgr0")
        self.assertEqual(argv[argv.index("-video_size") + 1], "1196x720")
        self.assertEqual(argv[argv.index("-use_wallclock_as_timestamps") + 1], "1")
        self.assertEqual(argv[argv.index("-i") + 1], "pipe:0")
        self.assertEqual(argv[argv.index("-fps_mode") + 1], "cfr")
        self.assertIn("-an", argv)
        self.assertNotIn("dshow", argv)

        cfg_audio = CompressionConfig(audio="aac 64k")
        argv_a = build_window_pipe_argv(
            "ffmpeg.exe", r"C:\logs\T1_raw.mp4", width=1196, height=720, config=cfg_audio, audio_device="Mic",
        )
        self.assertIn("dshow", argv_a)
        self.assertIn("audio=Mic", argv_a)
        self.assertIn("-shortest", argv_a)
        self.assertEqual(argv_a[argv_a.index("-c:a") + 1], "aac")
        self.assertEqual(argv_a[argv_a.index("-b:a") + 1], "64k")
        self.assertNotIn("-an", argv_a)

    def test_graceful_stop_without_write_quit_waits_for_eof(self):
        proc = mock.Mock()
        proc.poll.return_value = None
        proc.stdin = mock.Mock(closed=False)
        proc.wait.return_value = 0

        with mock.patch.object(platforms, "signal_process_tree") as sig_tree:
            _graceful_stop_process(proc, timeout=1.0, write_quit=False)
        proc.stdin.write.assert_not_called()
        proc.wait.assert_called_once_with(timeout=1.0)
        sig_tree.assert_not_called()

    def test_windows_recorder_prefers_hwnd_pipe_capturer(self):
        spawned = []
        now = [2000.0]

        def advance(seconds):
            now[0] += seconds

        def first_frame():
            advance(1.0)
            return True

        class FakeProc:
            def __init__(self):
                self.stdin = mock.Mock(closed=False)
                self.stdout = mock.Mock()
                self.stderr = mock.Mock()
                self.stderr.read.return_value = b""

            def poll(self):
                return None

            def wait(self, timeout=None):
                return 0

        def fake_spawn(argv, **kwargs):
            spawned.append(list(argv))
            return FakeProc()

        fake_cap = mock.Mock()
        fake_cap.start.side_effect = first_frame
        fake_cap.stop.side_effect = lambda timeout: advance(3.0)
        fake_cap.error = ""

        recorder = ScreenRecorder(
            ffmpeg_resolver=lambda: "ffmpeg.exe",
            hwnd_resolver=lambda: (123456, (0, 0, 2560, 1540)),
        )
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(platforms, "is_windows", return_value=True), \
             mock.patch.object(platforms, "spawn", side_effect=fake_spawn), \
             mock.patch("gazevoice.screen_recorder.time") as fake_time, \
             mock.patch("gazevoice.screen_recorder._WindowsWindowCapturer", return_value=fake_cap) as cap_cls:
            fake_time.monotonic.side_effect = lambda: now[0]
            fake_time.sleep.side_effect = advance
            res = recorder.start(Path(tmp), "P01_T1_1", clock=lambda: now[0])
            self.assertEqual(res["status"], "recording")
            self.assertEqual(recorder.started_at, 2001.0)
            self.assertGreater(now[0], recorder.started_at)
            self.assertEqual(len(spawned), 1)
            self.assertEqual(spawned[0][spawned[0].index("-f") + 1], "rawvideo")
            self.assertEqual(spawned[0][spawned[0].index("-i") + 1], "pipe:0")
            self.assertEqual(spawned[0][spawned[0].index("-video_size") + 1], "1196x720")
            cap_cls.assert_called_once()
            now[0] = 2011.0
            stopped = recorder.stop(compress=False, clock=lambda: now[0])
            fake_cap.stop.assert_called_once()
            self.assertEqual(now[0], 2014.0)
            self.assertEqual(stopped["unity_screen_recording_duration_s"], 10.0)
            self.assertEqual(datetime.fromisoformat(stopped["unity_screen_recording_end_ts"]).timestamp(), 2011.0)
            self.assertIsNone(recorder.started_at)


@unittest.skipUnless(FFMPEG and FFPROBE, "ffmpeg/ffprobe not installed")
class ScreenRecorderLiveSmokeTest(unittest.TestCase):
    def test_live_compression_produces_valid_720p_30fps_h264_yuv420p(self):
        assert FFMPEG and FFPROBE
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            raw_path = tmp_dir / "sample_raw.mp4"
            out_path = tmp_dir / "sample.mp4"
            gen = subprocess.run(
                [
                    FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc=duration=1:size=640x360:rate=15",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(raw_path),
                ],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(gen.returncode, 0, gen.stderr)

            ok, err = compress_video(FFMPEG, raw_path, out_path, CompressionConfig())
            self.assertTrue(ok, err)
            self.assertTrue(out_path.is_file())
            self.assertGreater(out_path.stat().st_size, 0)

            probe = subprocess.run(
                [
                    FFPROBE, "-v", "error", "-select_streams", "v:0",
                    "-show_entries", "stream=codec_name,pix_fmt,width,height,r_frame_rate",
                    "-of", "json", str(out_path),
                ],
                capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(probe.returncode, 0, probe.stderr)
            stream = json.loads(probe.stdout)["streams"][0]
            self.assertEqual(stream["codec_name"], "h264")
            self.assertEqual(stream["pix_fmt"], "yuv420p")
            self.assertEqual(stream["width"], 1280)
            self.assertEqual(stream["height"], 720)
            self.assertEqual(stream["r_frame_rate"], "30/1")


if __name__ == "__main__":
    unittest.main()
