"""Tests for cross-platform (Windows + macOS) Unity screen recording and H.264 compression."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gazevoice import platforms
from gazevoice.screen_recorder import (
    CompressionConfig,
    ScreenRecorder,
    _graceful_stop_process,
    build_capture_argv,
    build_compress_argv,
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
        self.assertIn("ffmpeg", res["error"].lower())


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
