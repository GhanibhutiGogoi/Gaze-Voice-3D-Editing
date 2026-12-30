"""Tests for the Windows 10/11 Win32 click-through whole-screen liquid-glass gaze overlay."""

from __future__ import annotations

import ctypes
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

from gazevoice.gaze_overlay import DesktopGazeOverlay, build_liquid_orb_bgra
from gazevoice.windows_overlay import (
    HTTRANSPARENT,
    MA_NOACTIVATE,
    WS_EX_LAYERED,
    WS_EX_NOACTIVATE,
    WS_EX_TOOLWINDOW,
    WS_EX_TOPMOST,
    WS_EX_TRANSPARENT,
    _dpi_scale,
    _size_for_radius,
    configure_win32_apis,
)


class _StubFn:
    def __init__(self, return_value=None):
        self.argtypes = None
        self.restype = None
        self.calls = []
        self.return_value = return_value

    def __call__(self, *args):
        self.calls.append(args)
        return self.return_value


def _fake_wintypes():
    """Minimal ctypes.wintypes stand-in so Win32 binding tests also run on macOS/Linux."""
    mod = types.SimpleNamespace(
        HWND=ctypes.c_void_p,
        HINSTANCE=ctypes.c_void_p,
        HMODULE=ctypes.c_void_p,
        HICON=ctypes.c_void_p,
        HBRUSH=ctypes.c_void_p,
        HMENU=ctypes.c_void_p,
        HDC=ctypes.c_void_p,
        HBITMAP=ctypes.c_void_p,
        HGDIOBJ=ctypes.c_void_p,
        HANDLE=ctypes.c_void_p,
        LPVOID=ctypes.c_void_p,
        LPCWSTR=ctypes.c_wchar_p,
        WPARAM=ctypes.c_size_t,
        LPARAM=ctypes.c_ssize_t,
        UINT=ctypes.c_uint,
        DWORD=ctypes.c_uint32,
        WORD=ctypes.c_uint16,
        LONG=ctypes.c_int32,
        BOOL=ctypes.c_int,
        ATOM=ctypes.c_uint16,
        COLORREF=ctypes.c_uint32,
    )

    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_int32), ("y", ctypes.c_int32)]

    class SIZE(ctypes.Structure):
        _fields_ = [("cx", ctypes.c_int32), ("cy", ctypes.c_int32)]

    class MSG(ctypes.Structure):
        _fields_ = [("hwnd", ctypes.c_void_p), ("message", ctypes.c_uint)]

    mod.POINT = POINT
    mod.SIZE = SIZE
    mod.MSG = MSG
    return mod


class WindowsOverlayTest(unittest.TestCase):
    def test_windows_argv_launches_windows_overlay_module(self):
        ov = DesktopGazeOverlay(Path("/tmp"))
        with mock.patch.object(sys, "platform", "win32"):
            self.assertEqual(ov._argv(), [sys.executable, "-m", "gazevoice.windows_overlay"])

    def test_configure_win32_apis_binds_64bit_safe_handles_and_structs(self):
        user32 = types.SimpleNamespace(**{
            name: _StubFn()
            for name in (
                "DefWindowProcW",
                "RegisterClassExW",
                "UnregisterClassW",
                "CreateWindowExW",
                "DestroyWindow",
                "ShowWindow",
                "SetWindowPos",
                "GetDC",
                "ReleaseDC",
                "UpdateLayeredWindow",
                "PeekMessageW",
                "TranslateMessage",
                "DispatchMessageW",
                "GetDpiForSystem",
                "SetProcessDpiAwarenessContext",
            )
        })
        gdi32 = types.SimpleNamespace(**{
            name: _StubFn()
            for name in ("CreateCompatibleDC", "DeleteDC", "CreateDIBSection", "SelectObject", "DeleteObject")
        })
        kernel32 = types.SimpleNamespace(GetModuleHandleW=_StubFn())

        fake_wt = _fake_wintypes()
        with mock.patch.dict(sys.modules, {"ctypes.wintypes": fake_wt}), \
             mock.patch.object(ctypes, "wintypes", fake_wt, create=True), \
             mock.patch.object(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, create=True):
            bound = configure_win32_apis(user32, gdi32, kernel32)

        # Every single handle-returning Win32 function must return a pointer-width type (64-bit safe).
        for fn in (
            kernel32.GetModuleHandleW,
            user32.CreateWindowExW,
            user32.GetDC,
            gdi32.CreateCompatibleDC,
            gdi32.CreateDIBSection,
            gdi32.SelectObject,
        ):
            self.assertIsNotNone(fn.argtypes)
            self.assertEqual(fn.restype, fake_wt.HWND)

        # UpdateLayeredWindow and SetWindowPos must have full argtypes.
        self.assertEqual(len(user32.UpdateLayeredWindow.argtypes), 9)
        self.assertEqual(len(user32.SetWindowPos.argtypes), 7)
        self.assertEqual(len(user32.CreateWindowExW.argtypes), 12)
        self.assertIn("BITMAPINFO", bound)
        self.assertIn("BLENDFUNCTION", bound)
        # BITMAPINFO must include bmiColors (4 bytes beyond 40-byte BITMAPINFOHEADER).
        self.assertEqual(ctypes.sizeof(bound["BITMAPINFOHEADER"]), 40)
        self.assertEqual(ctypes.sizeof(bound["BITMAPINFO"]), 44)
        self.assertEqual(ctypes.sizeof(bound["BLENDFUNCTION"]), 4)

    def test_dpi_scale_and_size_helpers(self):
        for dpi, expected in ((96, 1.0), (120, 1.25), (144, 1.5), (192, 2.0)):
            u32 = types.SimpleNamespace(
                SetProcessDpiAwarenessContext=_StubFn(1),
                GetDpiForSystem=_StubFn(dpi),
            )
            self.assertAlmostEqual(_dpi_scale(u32), expected)
            self.assertEqual(len(u32.SetProcessDpiAwarenessContext.calls), 1)

        # Fallback to 1.0 when DPI API is absent or returns invalid value.
        self.assertEqual(_dpi_scale(types.SimpleNamespace()), 1.0)
        self.assertEqual(_dpi_scale(types.SimpleNamespace(GetDpiForSystem=_StubFn(0))), 1.0)

        # Texture sizes are always even and clamped safely.
        for r in (10.0, 46.0, 120.0):
            for s in (1.0, 1.25, 1.5, 2.0):
                sz = _size_for_radius(r, s)
                self.assertEqual(sz % 2, 0)
                self.assertGreaterEqual(sz, 72)
                self.assertLessEqual(sz, 320)

    def test_liquid_orb_bgra_satisfies_win32_premultiplied_alpha_invariant(self):
        # Win32 UpdateLayeredWindow (AC_SRC_ALPHA) requires B, G, R <= A for every pixel.
        size = 96
        for tint, rim in (
            ((0.20, 0.93, 0.90), (0.60, 0.99, 1.0)),
            ((0.14, 1.00, 0.66), (0.72, 1.00, 0.88)),
        ):
            buf = build_liquid_orb_bgra(size, tint, rim)
            self.assertEqual(len(buf), size * size * 4)
            nonzero = 0
            for i in range(0, len(buf), 4):
                b, g, r, a = buf[i], buf[i + 1], buf[i + 2], buf[i + 3]
                self.assertLessEqual(b, a)
                self.assertLessEqual(g, a)
                self.assertLessEqual(r, a)
                if a > 0:
                    nonzero += 1
            self.assertGreater(nonzero, size * size // 4)
            # Outer corners must be completely transparent.
            self.assertEqual(buf[3], 0)
            self.assertEqual(buf[-1], 0)

    def test_click_through_window_flags_and_constants(self):
        ex = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        self.assertTrue(ex & WS_EX_LAYERED)
        self.assertTrue(ex & WS_EX_TRANSPARENT)
        self.assertTrue(ex & WS_EX_TOPMOST)
        self.assertTrue(ex & WS_EX_NOACTIVATE)
        self.assertEqual(HTTRANSPARENT, -1)
        self.assertEqual(MA_NOACTIVATE, 3)

    def test_start_reports_immediate_child_exit_cleanly(self):
        ov = DesktopGazeOverlay(Path("/tmp"))
        with mock.patch.object(ov, "_argv", return_value=[sys.executable, "-c", "import sys; sys.stderr.write('win32 boom'); sys.exit(2)"]):
            ok = ov.start()
        self.assertFalse(ok)
        self.assertFalse(ov.alive)
        self.assertIn("win32 boom", ov.last_error)

    @unittest.skipUnless(sys.platform == "win32", "Windows-only")
    def test_real_win32_bindings_and_live_overlay_window(self):
        import time

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        bound = configure_win32_apis(user32, gdi32, kernel32)
        self.assertIn("WNDCLASSEXW", bound)
        self.assertEqual(ctypes.sizeof(bound["BITMAPINFO"]), 44)
        self.assertEqual(ctypes.sizeof(bound["BLENDFUNCTION"]), 4)

        user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        user32.FindWindowW.restype = ctypes.c_void_p
        user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
        user32.IsWindowVisible.restype = ctypes.c_int
        user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.GetWindowLongW.restype = ctypes.c_long

        ov = DesktopGazeOverlay()
        try:
            self.assertTrue(ov.start(), f"overlay failed to start: {ov.last_error}")
            ov.update(400.0, 300.0, radius=46.0, listening=False)
            time.sleep(0.25)
            self.assertTrue(ov.alive)
            ov.update(500.0, 350.0, radius=46.0, listening=True)
            time.sleep(0.25)
            self.assertTrue(ov.alive)

            hwnd = user32.FindWindowW(None, "GazeVoice Gaze Overlay")
            self.assertTrue(hwnd, "expected live Win32 overlay window")
            self.assertTrue(user32.IsWindowVisible(hwnd), "expected overlay window to be visible")
            ex_style = user32.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE
            want = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
            self.assertEqual(ex_style & want, want, f"missing flags: got=0x{ex_style:08x} want=0x{want:08x}")

            ov.hide()
            time.sleep(0.15)
            self.assertFalse(user32.IsWindowVisible(hwnd), "expected overlay window to hide")
        finally:
            ov.stop()
        self.assertFalse(ov.alive)

    def test_service_overlay_holds_across_brief_tracking_gaps_and_hides_after_hold(self):
        import tempfile
        from gazevoice.events import EventBus
        from gazevoice.voice.gaze import Area, GazeSample, GazeTrack
        from gazevoice.voice.service import Factories, OVERLAY_HOLD_SECONDS, VoiceService

        events = []

        class FakeOverlay:
            alive = True

            def update(self, x, y, **kw):
                events.append(("update", round(x, 1), round(y, 1)))

            def hide(self):
                events.append(("hide",))

        class FakeGaze:
            screen = Area(0, 0, 1000, 800)
            radius = (0.08, 0.08)
            alive = True

            def __init__(self):
                self.track = GazeTrack()

        now = [100.0]
        with tempfile.TemporaryDirectory() as tmp:
            svc = VoiceService(
                Path(tmp),
                EventBus(),
                Factories(
                    bridge=lambda: None,
                    mic=lambda: None,
                    stt=lambda: None,
                    refiner=lambda: None,
                    editor=lambda: None,
                ),
                host="unity",
                gaze_mode="on",
                gaze_source="camera",
                clock=lambda: now[0],
            )
            fake_gaze = FakeGaze()
            fake_overlay = FakeOverlay()
            svc._gaze = fake_gaze
            svc._desktop_overlay = fake_overlay

            # Seed two good samples -> overlay shows
            fake_gaze.track.add(GazeSample(99.90, 0.5, 0.5, 0.95))
            fake_gaze.track.add(GazeSample(99.95, 0.5, 0.5, 0.95))
            svc._update_desktop_overlay()
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0], ("update", 500.0, 400.0))

            # Advance past OVERLAY_WINDOW but below OVERLAY_HOLD_SECONDS -> must NOT hide (no blink!)
            now[0] = 100.60
            svc._update_desktop_overlay()
            self.assertEqual(len([e for e in events if e[0] == "hide"]), 0)

            # Advance past OVERLAY_HOLD_SECONDS -> hides cleanly
            now[0] = 100.0 + OVERLAY_HOLD_SECONDS + 0.05
            svc._update_desktop_overlay()
            self.assertEqual(events[-1], ("hide",))

            # Re-show, then turn gaze_mode off -> hides immediately
            fake_gaze.track.add(GazeSample(now[0] - 0.05, 0.25, 0.25, 0.95))
            fake_gaze.track.add(GazeSample(now[0], 0.25, 0.25, 0.95))
            svc._update_desktop_overlay()
            self.assertEqual(events[-1], ("update", 250.0, 200.0))
            svc.gaze_mode = "off"
            svc._update_desktop_overlay()
            self.assertEqual(events[-1], ("hide",))


if __name__ == "__main__":
    unittest.main()
