"""Cross-platform Unity screen recording and H.264 compression via ffmpeg.

Works on both Windows (`gdigrab` + optional `dshow` audio) and macOS (`avfoundation`
with dynamically discovered Capture screen index). Capture uses low-CPU realtime
encoding so Unity VR does not drop frames; post-trial compression runs in a
background thread using libx264 (CRF 28, medium, 1280x720, 30 fps, yuv420p,
+faststart). Any missing binary, permission error, or encode error is reported
non-fatally and never interrupts a study trial.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from . import platforms
from .components.microphone import (
    parse_avfoundation_devices,
    parse_dshow_devices,
    parse_video_devices,
    pick_device,
)

_RES_RE = re.compile(r"^(\d{2,5})\s*[x×]\s*(\d{2,5})$", re.IGNORECASE)
_GRACEFUL_STOP_SECONDS = 8.0
_FORCE_STOP_SECONDS = 3.0
_STARTUP_CHECK_SECONDS = 0.25


def _iso_ts(ts: float | None) -> str:
    if ts is None:
        return ""
    return (datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=float(ts))).astimezone().isoformat(timespec="milliseconds")


@dataclass(frozen=True)
class CompressionConfig:
    """Target H.264 MP4 compression settings recorded alongside each trial."""

    video_codec: str = "h264"
    crf: int = 28
    preset: str = "medium"
    resolution: str = "1280x720"
    fps: int = 30
    pixel_format: str = "yuv420p"
    audio: str = "none"
    movflags: str = "+faststart"

    def to_dict(self) -> dict[str, Any]:
        return {
            "video_codec": self.video_codec,
            "crf": self.crf,
            "preset": self.preset,
            "resolution": self.resolution,
            "fps": self.fps,
            "pixel_format": self.pixel_format,
            "audio": self.audio,
            "movflags": self.movflags,
        }


def idle_recording_dict(config: CompressionConfig | None = None) -> dict[str, Any]:
    """Return an empty recording metadata record matching the study schema."""
    cfg = config or CompressionConfig()
    return {
        "status": "idle",
        "error": "",
        "unity_screen_recording_path": "",
        "unity_screen_recording_start_ts": "",
        "unity_screen_recording_end_ts": "",
        "unity_screen_recording_duration_s": None,
        "unity_screen_recording_size_mb": None,
        "unity_screen_recording_compressed_path": "",
        "unity_screen_recording_codec": cfg.video_codec,
        "compression": cfg.to_dict(),
    }


def _parse_resolution(resolution: str) -> tuple[int, int]:
    match = _RES_RE.match(str(resolution or "").strip())
    if not match:
        return (1280, 720)
    w, h = int(match.group(1)), int(match.group(2))
    # H.264 yuv420p requires even width and height.
    w = max(2, w - (w % 2))
    h = max(2, h - (h % 2))
    return (w, h)


def _scale_filter(resolution: str) -> str:
    w, h = _parse_resolution(resolution)
    return f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1"


def resolve_ffmpeg() -> str | None:
    """Locate ffmpeg on Windows or macOS, including common install directories."""
    found = platforms.find_executable("ffmpeg")
    if found:
        return found
    if platforms.is_windows():
        candidates: list[Path] = []
        for env_key in ("ProgramFiles", "ProgramFiles(x86)"):
            base = os.environ.get(env_key)
            if base:
                candidates.append(Path(base) / "ffmpeg" / "bin" / "ffmpeg.exe")
        winget_pkgs = platforms.app_data("Microsoft", "WinGet", "Packages")
        if winget_pkgs.is_dir():
            candidates.extend(winget_pkgs.glob("Gyan.FFmpeg*/*/bin/ffmpeg.exe"))
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)
        return None
    for path in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"):
        if Path(path).is_file():
            return path
    return None


def _spawn_kwargs(*, pipe_stdin: bool = False) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "stdin": subprocess.PIPE if pipe_stdin else subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        **platforms.process_options(),
    }
    if platforms.is_windows():
        no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | no_window
    return kwargs


def _list_avfoundation_output(ffmpeg_bin: str, timeout: float = 8.0) -> str:
    proc = platforms.spawn(
        platforms.command_argv([ffmpeg_bin, "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""]),
        **_spawn_kwargs(pipe_stdin=False),
    )
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        platforms.signal_process_tree(proc, platforms.KILL)
        stdout, stderr = proc.communicate()
    return (stderr or b"").decode("utf-8", errors="replace") + (stdout or b"").decode("utf-8", errors="replace")


def _list_dshow_output(ffmpeg_bin: str, timeout: float = 8.0) -> str:
    proc = platforms.spawn(
        platforms.command_argv([ffmpeg_bin, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"]),
        **_spawn_kwargs(pipe_stdin=False),
    )
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        platforms.signal_process_tree(proc, platforms.KILL)
        stdout, stderr = proc.communicate()
    return (stderr or b"").decode("utf-8", errors="replace") + (stdout or b"").decode("utf-8", errors="replace")


def select_macos_screen_index(listing: str) -> str | None:
    """Pick 'Capture screen 0' (or the first capture screen) from AVFoundation output."""
    devices = parse_video_devices(listing)
    for idx, name in devices:
        if name.strip().casefold() == "capture screen 0":
            return idx
    for idx, name in devices:
        if "capture screen" in name.casefold():
            return idx
    return None


def detect_macos_screen_index(ffmpeg_bin: str) -> str | None:
    """Query ffmpeg AVFoundation devices and return the primary screen index, or None."""
    try:
        listing = _list_avfoundation_output(ffmpeg_bin)
    except OSError:
        return None
    return select_macos_screen_index(listing)


def detect_audio_device(
    ffmpeg_bin: str,
    *,
    windows: bool | None = None,
    preferred: str = "",
    headset: bool = False,
) -> str | None:
    """Best-effort audio input identifier for optional recording audio tracks."""
    win = platforms.is_windows() if windows is None else windows
    try:
        listing = _list_dshow_output(ffmpeg_bin) if win else _list_avfoundation_output(ffmpeg_bin)
    except OSError:
        return None
    devices = parse_dshow_devices(listing, "audio") if win else parse_avfoundation_devices(listing)
    picked = pick_device(devices, preferred, headset=headset)
    return picked[0] if picked is not None else None


def find_unity_window_region() -> tuple[int, int, int, int] | None:
    """Return physical (x, y, w, h) rect for the largest visible Unity Editor window on Windows, or None.

    Uses DWM desktop-region coordinates rather than gdigrab 'title=...' because Unity 6 DX12 swapchains
    render blank dark frames under GDI per-window capture.
    """
    if not platforms.is_windows():
        return None
    try:
        import ctypes
        from ctypes import wintypes

        u32 = ctypes.WinDLL("user32", use_last_error=True)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        cb_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        u32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        u32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        u32.GetSystemMetrics.argtypes = [ctypes.c_int]
        u32.GetSystemMetrics.restype = ctypes.c_int
        u32.EnumWindows.argtypes = [cb_type, wintypes.LPARAM]
        u32.EnumWindows.restype = wintypes.BOOL
        u32.IsWindowVisible.argtypes = [wintypes.HWND]
        u32.IsWindowVisible.restype = wintypes.BOOL
        u32.IsIconic.argtypes = [wintypes.HWND]
        u32.IsIconic.restype = wintypes.BOOL
        u32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        u32.GetWindowTextLengthW.restype = ctypes.c_int
        u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u32.GetWindowTextW.restype = ctypes.c_int
        u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        u32.GetWindowRect.restype = wintypes.BOOL
        u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        u32.GetWindowThreadProcessId.restype = wintypes.DWORD

        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
        ]
        k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL

        excluded_titles = ("chrome", "edge", "firefox", "antigravity", "visual studio code", "vscode")
        candidates: list[tuple[int, tuple[int, int, int, int]]] = []

        def is_unity_pid(pid: int) -> bool | None:
            handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return None
            try:
                size = wintypes.DWORD(1024)
                buf = ctypes.create_unicode_buffer(size.value)
                if k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                    return Path(buf.value).name.casefold() == "unity.exe"
                return None
            finally:
                k32.CloseHandle(handle)

        prev_ctx = u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
        try:
            vx0 = int(u32.GetSystemMetrics(76))  # SM_XVIRTUALSCREEN
            vy0 = int(u32.GetSystemMetrics(77))  # SM_YVIRTUALSCREEN
            vx1 = vx0 + int(u32.GetSystemMetrics(78))  # SM_CXVIRTUALSCREEN
            vy1 = vy0 + int(u32.GetSystemMetrics(79))  # SM_CYVIRTUALSCREEN

            @cb_type
            def visit(hwnd, _):
                if not u32.IsWindowVisible(hwnd) or u32.IsIconic(hwnd):
                    return True
                length = u32.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(length + 1)
                u32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value.strip()
                if not title:
                    return True
                rect = wintypes.RECT()
                if not u32.GetWindowRect(hwnd, ctypes.byref(rect)):
                    return True
                x0 = max(vx0, int(rect.left))
                y0 = max(vy0, int(rect.top))
                x1 = min(vx1, int(rect.right))
                y1 = min(vy1, int(rect.bottom))
                w = (x1 - x0) & ~1
                h = (y1 - y0) & ~1
                if w < 200 or h < 200:
                    return True
                pid = wintypes.DWORD()
                u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                by_exe = is_unity_pid(pid.value) if pid.value else None
                if by_exe is True:
                    candidates.append((w * h, (x0, y0, w, h)))
                elif by_exe is None:
                    low = title.casefold()
                    if "unity" in low and not any(tok in low for tok in excluded_titles):
                        candidates.append((w * h, (x0, y0, w, h)))
                return True

            u32.EnumWindows(visit, 0)
        finally:
            if prev_ctx:
                u32.SetThreadDpiAwarenessContext(prev_ctx)

        if not candidates:
            return None
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1]
    except Exception:  # noqa: BLE001 - fall back to desktop capture non-fatally
        return None


def find_macos_unity_crop() -> tuple[int, int, int, int] | None:
    """Return even-aligned (x, y, w, h) crop for the largest layer-0 Unity window on macOS, or None."""
    if platforms.is_windows() or not platforms.is_macos():
        return None
    try:
        from .mac_windows import list_windows

        out = subprocess.run(["pgrep", "-x", "Unity"], capture_output=True, text=True, timeout=3.0)
        pids = {int(tok) for tok in out.stdout.split() if tok.isdigit()}
        if not pids:
            return None
        best: tuple[int, int, int, int, int] | None = None
        for win in list_windows():
            if win.get("pid") not in pids or win.get("layer") != 0:
                continue
            x = max(0, int(round(win["x"])))
            y = max(0, int(round(win["y"])))
            w = int(round(win["width"]))
            h = int(round(win["height"]))
            w -= w % 2
            h -= h % 2
            if w < 200 or h < 200:
                continue
            area = w * h
            if best is None or area > best[0]:
                best = (area, x, y, w, h)
        return None if best is None else (best[1], best[2], best[3], best[4])
    except Exception:  # noqa: BLE001 - fall back to full-screen capture non-fatally
        return None


def build_capture_argv(
    ffmpeg_bin: str,
    out_path: Path | str,
    *,
    windows: bool,
    config: CompressionConfig,
    screen_index: str = "0",
    audio_device: str | None = None,
    capture_target: str = "desktop",
    region: tuple[int, int, int, int] | None = None,
    crop: tuple[int, int, int, int] | None = None,
) -> list[str]:
    """Build low-CPU realtime screen capture ffmpeg argv for Windows or macOS."""
    wants_audio = config.audio != "none" and bool(audio_device)
    argv = [ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y"]
    if windows:
        argv.extend([
            "-f", "gdigrab",
            "-framerate", str(config.fps),
            "-draw_mouse", "1",
        ])
        if region is not None:
            rx, ry, rw, rh = region
            rw = max(2, int(rw) - (int(rw) % 2))
            rh = max(2, int(rh) - (int(rh) % 2))
            argv.extend([
                "-offset_x", str(int(rx)),
                "-offset_y", str(int(ry)),
                "-video_size", f"{rw}x{rh}",
            ])
        argv.extend(["-i", capture_target])
        if wants_audio:
            argv.extend(["-f", "dshow", "-i", f"audio={audio_device}"])
    else:
        audio_spec = audio_device if wants_audio else "none"
        argv.extend([
            "-f", "avfoundation",
            "-framerate", str(config.fps),
            "-capture_cursor", "1",
            "-i", f"{screen_index}:{audio_spec}",
        ])
    vf = _scale_filter(config.resolution)
    if not windows and crop is not None:
        cx, cy, cw, ch = crop
        cw = max(2, int(cw) - (int(cw) % 2))
        ch = max(2, int(ch) - (int(ch) % 2))
        vf = f"crop={cw}:{ch}:{max(0, int(cx))}:{max(0, int(cy))},{vf}"
    argv.extend([
        "-vf", vf,
        "-r", str(config.fps),
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "23",
        "-pix_fmt", config.pixel_format,
    ])
    if wants_audio:
        argv.extend(["-c:a", "aac", "-b:a", "64k"])
    else:
        argv.append("-an")
    argv.extend(["-movflags", config.movflags, str(out_path)])
    return argv


def build_compress_argv(
    ffmpeg_bin: str,
    raw_path: Path | str,
    compressed_path: Path | str,
    *,
    config: CompressionConfig,
) -> list[str]:
    """Build final H.264 compression argv matching the study recording spec."""
    argv = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel", "error",
        "-y",
        "-i", str(raw_path),
        "-vf", _scale_filter(config.resolution),
        "-r", str(config.fps),
        "-c:v", "libx264",
        "-crf", str(config.crf),
        "-preset", config.preset,
        "-pix_fmt", config.pixel_format,
    ]
    if config.audio != "none":
        argv.extend(["-c:a", "aac", "-b:a", "64k"])
    else:
        argv.append("-an")
    argv.extend(["-movflags", config.movflags, str(compressed_path)])
    return argv


def _friendly_capture_error(stderr_text: str, *, windows: bool) -> str:
    detail = " ".join((stderr_text or "").split())[-260:]
    if not windows and any(tok in detail.casefold() for tok in ("permission", "denied", "not authorized", "could not find")):
        return (
            f"Screen recording blocked ({detail}). Allow Screen Recording for Terminal/Python in "
            "System Settings > Privacy & Security > Screen Recording."
        )
    if windows and detail:
        return f"Windows screen recording failed ({detail})."
    return detail or "ffmpeg exited immediately."


def _graceful_stop_process(proc: subprocess.Popen, timeout: float = _GRACEFUL_STOP_SECONDS) -> None:
    """Ask ffmpeg to finalize the MP4 container cleanly via stdin 'q', then escalate only on timeout."""
    if proc.poll() is not None:
        return
    try:
        if proc.stdin is not None and not proc.stdin.closed:
            proc.stdin.write(b"q\n")
            proc.stdin.flush()
            proc.stdin.close()
    except OSError:
        pass
    try:
        proc.wait(timeout=timeout)
        return
    except subprocess.TimeoutExpired:
        pass
    platforms.signal_process_tree(proc, signal.SIGTERM)
    try:
        proc.wait(timeout=_FORCE_STOP_SECONDS)
        return
    except subprocess.TimeoutExpired:
        pass
    platforms.signal_process_tree(proc, platforms.KILL)
    try:
        proc.wait(timeout=_FORCE_STOP_SECONDS)
    except subprocess.TimeoutExpired:
        pass


def _close_pipes(proc: subprocess.Popen) -> None:
    for pipe in (proc.stdin, proc.stdout, proc.stderr):
        if pipe is not None:
            try:
                pipe.close()
            except OSError:
                pass


def _file_size_mb(path: Path) -> float | None:
    try:
        if path.is_file():
            return round(path.stat().st_size / (1024 * 1024), 3)
    except OSError:
        return None
    return None


def compress_video(
    ffmpeg_bin: str,
    raw_path: Path,
    compressed_path: Path,
    config: CompressionConfig,
    timeout: float = 600.0,
) -> tuple[bool, str]:
    """Run synchronous H.264 compression from raw_path to compressed_path."""
    argv = build_compress_argv(ffmpeg_bin, raw_path, compressed_path, config=config)
    try:
        proc = platforms.spawn(platforms.command_argv(argv), **_spawn_kwargs(pipe_stdin=False))
    except OSError as exc:
        return False, str(exc)
    try:
        _, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        platforms.signal_process_tree(proc, platforms.KILL)
        proc.communicate()
        return False, "Compression timed out."
    finally:
        _close_pipes(proc)
    if proc.returncode != 0 or not compressed_path.is_file() or compressed_path.stat().st_size == 0:
        detail = " ".join((stderr or b"").decode("utf-8", errors="replace").split())[-260:]
        return False, detail or f"ffmpeg compression exited with code {proc.returncode}."
    return True, ""


class ScreenRecorder:
    """Thread-safe ffmpeg screen recorder with background H.264 post-compression."""

    def __init__(
        self,
        ffmpeg_resolver: Callable[[], str | None] = resolve_ffmpeg,
        region_resolver: Callable[[], tuple[int, int, int, int] | None] | None = None,
    ) -> None:
        self._resolve_ffmpeg = ffmpeg_resolver
        self._resolve_region = region_resolver
        self._lock = threading.RLock()
        self._proc: subprocess.Popen | None = None
        self._raw_path: Path | None = None
        self._compressed_path: Path | None = None
        self._ffmpeg_bin: str | None = None
        self._config = CompressionConfig()
        self._start_t: float | None = None
        self._state: dict[str, Any] = idle_recording_dict(self._config)
        self._compress_threads: list[threading.Thread] = []

    def status(self) -> dict[str, Any]:
        with self._lock:
            out = dict(self._state)
            out["compression"] = dict(self._state.get("compression") or {})
            return out

    def start(
        self,
        out_dir: Path,
        stem: str,
        *,
        config: CompressionConfig | None = None,
        audio_device: str | None = None,
        clock: Callable[[], float] = time.time,
    ) -> dict[str, Any]:
        cfg = config or CompressionConfig()
        with self._lock:
            if self._proc is not None:
                self._stop_locked(on_compressed=None, compress=False, clock=clock)
            self._config = cfg
            self._state = idle_recording_dict(cfg)
            ffmpeg_bin = self._resolve_ffmpeg()
            if not ffmpeg_bin:
                self._state["status"] = "error"
                self._state["error"] = "ffmpeg not found. Install ffmpeg to enable Unity screen recording."
                return self.status()

            out_dir = Path(out_dir)
            try:
                out_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                self._state["status"] = "error"
                self._state["error"] = f"Couldn't create recordings directory: {exc}"
                return self.status()

            windows = platforms.is_windows()
            screen_index = "0"
            if not windows:
                detected = detect_macos_screen_index(ffmpeg_bin)
                if detected is None:
                    self._state["status"] = "error"
                    self._state["error"] = (
                        "No macOS screen capture device found in AVFoundation. "
                        "Allow Screen Recording permission in System Settings."
                    )
                    return self.status()
                screen_index = detected

            resolved_audio = audio_device
            if cfg.audio != "none" and not resolved_audio:
                resolved_audio = detect_audio_device(ffmpeg_bin, windows=windows)

            raw_path = out_dir / f"{stem}_raw.mp4"
            compressed_path = out_dir / f"{stem}.mp4"
            resolver = self._resolve_region or (find_unity_window_region if windows else find_macos_unity_crop)
            resolved_rect = resolver()
            win_region = resolved_rect if windows else None
            mac_crop = None if windows else resolved_rect

            def try_launch(
                region_rect: tuple[int, int, int, int] | None,
                win_crop: tuple[int, int, int, int] | None,
            ) -> tuple[subprocess.Popen | None, str]:
                argv = build_capture_argv(
                    ffmpeg_bin,
                    raw_path,
                    windows=windows,
                    config=cfg,
                    screen_index=screen_index,
                    audio_device=resolved_audio,
                    capture_target="desktop",
                    region=region_rect,
                    crop=win_crop,
                )
                try:
                    p = platforms.spawn(platforms.command_argv(argv), **_spawn_kwargs(pipe_stdin=True))
                except OSError as exc:
                    return None, f"Couldn't start ffmpeg screen recording: {exc}"
                deadline = time.monotonic() + _STARTUP_CHECK_SECONDS
                while time.monotonic() < deadline:
                    if p.poll() is not None:
                        stderr_bytes = p.stderr.read() if p.stderr is not None else b""
                        _close_pipes(p)
                        return None, _friendly_capture_error(
                            stderr_bytes.decode("utf-8", errors="replace"), windows=windows,
                        )
                    time.sleep(0.05)
                return p, ""

            proc, err = try_launch(win_region, mac_crop)
            if proc is None and (win_region is not None or mac_crop is not None):
                proc, err = try_launch(None, None)
            if proc is None:
                self._state["status"] = "error"
                self._state["error"] = err
                return self.status()

            start_t = clock()
            self._proc = proc
            self._ffmpeg_bin = ffmpeg_bin
            self._raw_path = raw_path
            self._compressed_path = compressed_path
            self._start_t = start_t
            self._state = {
                "status": "recording",
                "error": "",
                "unity_screen_recording_path": str(raw_path),
                "unity_screen_recording_start_ts": _iso_ts(start_t),
                "unity_screen_recording_end_ts": "",
                "unity_screen_recording_duration_s": None,
                "unity_screen_recording_size_mb": None,
                "unity_screen_recording_compressed_path": "",
                "unity_screen_recording_codec": cfg.video_codec,
                "compression": cfg.to_dict(),
            }
            return self.status()

    def stop(
        self,
        *,
        on_compressed: Callable[[dict[str, Any]], None] | None = None,
        compress: bool = True,
        clock: Callable[[], float] = time.time,
    ) -> dict[str, Any]:
        with self._lock:
            return self._stop_locked(on_compressed=on_compressed, compress=compress, clock=clock)

    def _stop_locked(
        self,
        *,
        on_compressed: Callable[[dict[str, Any]], None] | None,
        compress: bool,
        clock: Callable[[], float],
    ) -> dict[str, Any]:
        proc = self._proc
        if proc is None:
            return self.status()
        raw_path = self._raw_path
        compressed_path = self._compressed_path
        ffmpeg_bin = self._ffmpeg_bin
        cfg = self._config
        start_t = self._start_t
        self._proc = None

        _graceful_stop_process(proc)
        _close_pipes(proc)

        end_t = clock()
        duration_s = round(max(0.0, end_t - start_t), 2) if start_t is not None else None
        raw_size_mb = _file_size_mb(raw_path) if raw_path is not None else None
        self._state["unity_screen_recording_end_ts"] = _iso_ts(end_t)
        self._state["unity_screen_recording_duration_s"] = duration_s
        self._state["unity_screen_recording_size_mb"] = raw_size_mb
        self._state["unity_screen_recording_codec"] = cfg.video_codec

        can_compress = (
            compress
            and bool(ffmpeg_bin)
            and raw_path is not None
            and compressed_path is not None
            and raw_size_mb is not None
            and raw_size_mb > 0
        )
        if not can_compress:
            self._state["status"] = "recorded" if (raw_size_mb is not None and raw_size_mb > 0) else "error"
            if self._state["status"] == "error" and not self._state["error"]:
                self._state["error"] = "Recording file is missing or empty."
            return self.status()

        self._state["status"] = "compressing"
        snapshot = self.status()

        def _worker() -> None:
            assert ffmpeg_bin is not None and raw_path is not None and compressed_path is not None
            ok, err = compress_video(ffmpeg_bin, raw_path, compressed_path, cfg)
            result = dict(snapshot)
            result["compression"] = dict(snapshot["compression"])
            if ok:
                result["status"] = "compressed"
                result["error"] = ""
                result["unity_screen_recording_compressed_path"] = str(compressed_path)
                result["unity_screen_recording_size_mb"] = _file_size_mb(compressed_path)
                result["unity_screen_recording_codec"] = cfg.video_codec
            else:
                result["status"] = "recorded"
                result["error"] = f"Compression failed (raw kept): {err}"
            with self._lock:
                # Only update self._state if no newer recording has started since.
                if self._state.get("unity_screen_recording_path") == snapshot.get("unity_screen_recording_path"):
                    self._state = dict(result)
                    self._state["compression"] = dict(result["compression"])
            if on_compressed is not None:
                on_compressed(result)

        thread = threading.Thread(target=_worker, daemon=True, name="study-video-compress")
        self._compress_threads.append(thread)
        thread.start()
        return snapshot

    def shutdown(self) -> None:
        """Stop any active recording synchronously without spawning new compression work."""
        with self._lock:
            if self._proc is not None:
                self._stop_locked(on_compressed=None, compress=False, clock=time.time)
