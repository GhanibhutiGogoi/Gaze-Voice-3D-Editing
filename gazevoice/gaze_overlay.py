"""Cross-platform whole-computer click-through liquid-glass gaze overlay.

Floats a smooth, translucent, click-through liquid-glass reticle across the entire
desktop (works over Unity, browser, desktop, or any other app — never confined to
Blender). Runs as a tiny child process communicating via NDJSON on stdin so it never
blocks Python threads and closes automatically if the parent exits.
"""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import platforms

MAC_SWIFT_SOURCE = Path(__file__).with_name("mac_overlay.swift")


def build_liquid_orb_bgra(
    size: int,
    tint: tuple[float, float, float],
    rim_tint: tuple[float, float, float],
) -> bytes:
    """Build a premultiplied 32-bit BGRA liquid-glass focus orb bitmap."""
    out = bytearray(size * size * 4)
    half = size * 0.5
    tr, tg, tb = tint
    rr, rg, rb = rim_tint
    idx = 0
    for y in range(size):
        ny = (y + 0.5 - half) / half
        for x in range(size):
            nx = (x + 0.5 - half) / half
            r = math.hypot(nx, ny)
            if r >= 1.0:
                idx += 4
                continue
            halo = 0.26 * math.exp(-((r - 0.68) * 4.2) ** 2) * max(0.0, min(1.0, (1.0 - r) * 5.0))
            inside = max(0.0, min(1.0, (0.70 - r) * 18.0))
            body = inside * (0.11 + 0.24 * ((r / 0.70) ** 2.2))
            rim = 0.90 * math.exp(-((r - 0.68) * 22.0) ** 2)
            sx, sy = nx + 0.26, ny + 0.26  # top-left in top-down DIB
            spec = inside * 0.58 * math.exp(-(sx * sx * 9.5 + sy * sy * 15.0))
            core = 0.96 * math.exp(-((r * 11.5) ** 2))

            alpha = min(1.0, halo + body + rim + spec * 0.65 + core)
            mix_rim = min(1.0, rim * 0.65 + spec + core * 0.9)
            cr = tr + (rr - tr) * mix_rim
            cg = tg + (rg - tg) * mix_rim
            cb = tb + (rb - tb) * mix_rim
            mix_white = min(1.0, spec * 0.75 + core * 0.72)
            cr = cr + (1.0 - cr) * mix_white
            cg = cg + (1.0 - cg) * mix_white
            cb = cb + (1.0 - cb) * mix_white

            # Premultiplied BGRA for Win32 UpdateLayeredWindow
            out[idx] = int(round(cb * alpha * 255))
            out[idx + 1] = int(round(cg * alpha * 255))
            out[idx + 2] = int(round(cr * alpha * 255))
            out[idx + 3] = int(round(alpha * 255))
            idx += 4
    return bytes(out)


def _ensure_mac_overlay_binary(cache_dir: Path) -> Path | None:
    """Compile mac_overlay.swift once into cache_dir keyed by content hash."""
    if not MAC_SWIFT_SOURCE.is_file():
        return None
    swiftc = platforms.find_executable("swiftc")
    if not swiftc:
        return None
    digest = hashlib.sha256(MAC_SWIFT_SOURCE.read_bytes()).hexdigest()[:12]
    cache_dir.mkdir(parents=True, exist_ok=True)
    binary = cache_dir / f"gaze-overlay-{digest}"
    if binary.is_file():
        return binary
    tmp = cache_dir / f".gaze-overlay-{digest}.tmp"
    try:
        done = subprocess.run(
            [swiftc, str(MAC_SWIFT_SOURCE), "-o", str(tmp)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if done.returncode != 0 or not tmp.is_file():
            tmp.unlink(missing_ok=True)
            return None
        tmp.replace(binary)
        return binary
    except (OSError, subprocess.TimeoutExpired):
        tmp.unlink(missing_ok=True)
        return None


class DesktopGazeOverlay:
    """Non-fatal controller for the system-wide click-through liquid-glass gaze reticle."""

    def __init__(self, cache_dir: Path | None = None):
        self.cache_dir = Path(cache_dir) if cache_dir is not None else platforms.app_data("GazeVoice", "state")
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self.last_error: str = ""

    @property
    def alive(self) -> bool:
        proc = self._proc
        return proc is not None and proc.poll() is None

    def _argv(self) -> list[str] | None:
        if sys.platform == "win32":
            return [sys.executable, "-m", "gazevoice.windows_overlay"]
        if sys.platform == "darwin":
            binary = _ensure_mac_overlay_binary(self.cache_dir)
            if binary is not None:
                return [str(binary)]
            swift = platforms.find_executable("swift")
            if swift and MAC_SWIFT_SOURCE.is_file():
                return [swift, str(MAC_SWIFT_SOURCE)]
            return None
        return None

    def start(self) -> bool:
        with self._lock:
            if self.alive:
                return True
            self.last_error = ""
            argv = self._argv()
            if not argv:
                self.last_error = f"Desktop overlay isn't supported on {sys.platform}."
                return False
            repo_root = Path(__file__).resolve().parents[1]
            kwargs: dict = {
                "stdin": subprocess.PIPE,
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.PIPE,
                **platforms.process_options(),
            }
            if repo_root.is_dir():
                kwargs["cwd"] = str(repo_root)
            if platforms.is_windows():
                no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                kwargs["creationflags"] = kwargs.get("creationflags", 0) | no_window
            try:
                proc = platforms.spawn(platforms.command_argv(argv), **kwargs)
            except OSError as exc:
                self._proc = None
                self.last_error = str(exc)
                return False
            # Confirm the overlay process did not exit immediately (e.g., Win32 window error).
            time.sleep(0.12)
            if proc.poll() is not None:
                err = ""
                try:
                    if proc.stderr is not None:
                        err = proc.stderr.read().decode("utf-8", errors="replace").strip()
                except OSError:
                    pass
                finally:
                    for pipe in (proc.stdin, proc.stderr):
                        if pipe is not None:
                            try:
                                pipe.close()
                            except OSError:
                                pass
                self.last_error = err or f"Overlay exited immediately (code {proc.returncode})."
                self._proc = None
                return False
            self._proc = proc
            return True

    def _send(self, payload: dict) -> None:
        with self._lock:
            proc = self._proc
            if proc is None or proc.poll() is not None or proc.stdin is None:
                return
            try:
                proc.stdin.write((json.dumps(payload) + "\n").encode("utf-8"))
                proc.stdin.flush()
            except OSError:
                pass

    def update(
        self,
        x: float | None,
        y: float | None,
        *,
        radius: float = 46.0,
        listening: bool = False,
        label: str = "",
    ) -> None:
        if x is None or y is None or not (math.isfinite(x) and math.isfinite(y)):
            self._send({"visible": False})
            return
        self._send({
            "visible": True,
            "x": round(float(x), 1),
            "y": round(float(y), 1),
            "r": round(float(radius), 1),
            "listening": bool(listening),
            "label": str(label or ""),
        })

    def hide(self) -> None:
        self._send({"visible": False})

    def stop(self) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            platforms.signal_process_tree(proc, platforms.KILL)
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                pass
        finally:
            if proc.stderr is not None:
                try:
                    proc.stderr.close()
                except OSError:
                    pass
