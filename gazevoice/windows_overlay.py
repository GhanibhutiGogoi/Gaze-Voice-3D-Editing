"""Click-through whole-screen liquid-glass gaze overlay for Windows 10/11 (pure Win32 ctypes).

Reads NDJSON lines from stdin:
    {"x": 640, "y": 360, "r": 46, "listening": false, "visible": true, "label": ""}
and exits cleanly on stdin EOF.

Uses WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
plus WM_NCHITTEST -> HTTRANSPARENT and UpdateLayeredWindow (32-bit premultiplied BGRA DIB)
so the translucent liquid-glass reticle floats above Unity, browsers, and fullscreen windows
on 64-bit Windows with zero third-party packages and 100% click-through.
"""

from __future__ import annotations

import ctypes
import json
import math
import sys
import threading
import time
from typing import Any

from .gaze_overlay import build_liquid_orb_bgra

WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
DIB_RGB_COLORS = 0
BI_RGB = 0
PM_REMOVE = 0x0001
WM_QUIT = 0x0012
WM_NCHITTEST = 0x0084
WM_MOUSEACTIVATE = 0x0021
HTTRANSPARENT = -1
MA_NOACTIVATE = 3

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040


def configure_win32_apis(user32: Any, gdi32: Any, kernel32: Any) -> dict[str, Any]:
    """Bind explicit 64-bit-safe argtypes and restypes for every Win32 API used by the overlay."""
    from ctypes import wintypes

    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT),
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HICON),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
            ("hIconSm", wintypes.HICON),
        ]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class RGBQUAD(ctypes.Structure):
        _fields_ = [
            ("rgbBlue", ctypes.c_ubyte),
            ("rgbGreen", ctypes.c_ubyte),
            ("rgbRed", ctypes.c_ubyte),
            ("rgbReserved", ctypes.c_ubyte),
        ]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [
            ("bmiHeader", BITMAPINFOHEADER),
            ("bmiColors", RGBQUAD * 1),
        ]

    class BLENDFUNCTION(ctypes.Structure):
        _fields_ = [
            ("BlendOp", ctypes.c_ubyte),
            ("BlendFlags", ctypes.c_ubyte),
            ("SourceConstantAlpha", ctypes.c_ubyte),
            ("AlphaFormat", ctypes.c_ubyte),
        ]

    # kernel32
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE

    # user32 (every handle-returning function explicitly returns 64-bit pointer type)
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = LRESULT

    user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
    user32.RegisterClassExW.restype = wintypes.ATOM

    user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    user32.UnregisterClassW.restype = wintypes.BOOL

    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND

    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL

    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL

    user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.UINT,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL

    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC

    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.ReleaseDC.restype = ctypes.c_int

    user32.UpdateLayeredWindow.argtypes = [
        wintypes.HWND, wintypes.HDC,
        ctypes.POINTER(wintypes.POINT), ctypes.POINTER(wintypes.SIZE),
        wintypes.HDC, ctypes.POINTER(wintypes.POINT),
        wintypes.COLORREF, ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD,
    ]
    user32.UpdateLayeredWindow.restype = wintypes.BOOL

    user32.PeekMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT,
    ]
    user32.PeekMessageW.restype = wintypes.BOOL

    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL

    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = LRESULT

    if hasattr(user32, "GetDpiForSystem"):
        user32.GetDpiForSystem.argtypes = []
        user32.GetDpiForSystem.restype = wintypes.UINT

    if hasattr(user32, "SetProcessDpiAwarenessContext"):
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL

    # gdi32
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC

    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.DeleteDC.restype = wintypes.BOOL

    gdi32.CreateDIBSection.argtypes = [
        wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
    ]
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP

    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ

    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteObject.restype = wintypes.BOOL

    return {
        "WNDPROC": WNDPROC,
        "WNDCLASSEXW": WNDCLASSEXW,
        "BITMAPINFOHEADER": BITMAPINFOHEADER,
        "BITMAPINFO": BITMAPINFO,
        "BLENDFUNCTION": BLENDFUNCTION,
    }


def _dpi_scale(user32: Any) -> float:
    """Enable per-monitor DPI awareness and return logical-to-physical pixel scale."""
    try:
        if hasattr(user32, "SetProcessDpiAwarenessContext"):
            user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
    except Exception:
        pass
    try:
        if hasattr(user32, "GetDpiForSystem"):
            dpi = float(user32.GetDpiForSystem() or 96)
            if math.isfinite(dpi) and 48.0 <= dpi <= 480.0:
                return dpi / 96.0
    except Exception:
        pass
    return 1.0


def _size_for_radius(radius_logical: float, scale: float) -> int:
    """Convert logical orb radius to an even DIB texture dimension (with glow margin)."""
    r = max(16.0, min(90.0, float(radius_logical)))
    px = int(round(r * 2.8 * scale))
    px = max(72, min(320, px))
    return px + (px % 2)


def _run_windows() -> int:
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    types = configure_win32_apis(user32, gdi32, kernel32)
    scale = _dpi_scale(user32)

    WNDPROC = types["WNDPROC"]
    WNDCLASSEXW = types["WNDCLASSEXW"]
    BITMAPINFO = types["BITMAPINFO"]
    BLENDFUNCTION = types["BLENDFUNCTION"]

    def wndproc(hwnd, msg, wp, lp):
        if msg == WM_NCHITTEST:
            return HTTRANSPARENT
        if msg == WM_MOUSEACTIVATE:
            return MA_NOACTIVATE
        return user32.DefWindowProcW(hwnd, msg, wp, lp)

    cb = WNDPROC(wndproc)
    hinst = kernel32.GetModuleHandleW(None)
    cls_name = f"GazeVoiceLiquidOverlay_{int(time.time() * 1000) & 0xFFFFF}"
    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wc.lpfnWndProc = cb
    wc.hInstance = hinst
    wc.lpszClassName = cls_name
    if not user32.RegisterClassExW(ctypes.byref(wc)):
        return 1

    tex_size = _size_for_radius(46.0, scale)
    ex_style = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
    hwnd = user32.CreateWindowExW(
        ex_style, cls_name, "GazeVoice Gaze Overlay", WS_POPUP,
        0, 0, tex_size, tex_size, None, None, hinst, None,
    )
    if not hwnd:
        user32.UnregisterClassW(cls_name, hinst)
        return 1

    orb_cache: dict[tuple[int, bool], bytes] = {}

    def get_orb(size: int, listening: bool) -> bytes:
        key = (size, listening)
        buf = orb_cache.get(key)
        if buf is None:
            if len(orb_cache) > 12:
                orb_cache.clear()
            buf = (
                build_liquid_orb_bgra(size, (0.14, 1.00, 0.66), (0.72, 1.0, 0.88))
                if listening
                else build_liquid_orb_bgra(size, (0.20, 0.93, 0.90), (0.60, 0.99, 1.0))
            )
            orb_cache[key] = buf
        return buf

    # Warm initial textures before showing so first frame is instantaneous.
    get_orb(tex_size, False)
    get_orb(tex_size, True)

    screen_dc = user32.GetDC(None)
    mem_dc = gdi32.CreateCompatibleDC(screen_dc)
    dib = None
    old_bmp = None
    bits_ptr = ctypes.c_void_p()
    dib_size = 0

    def ensure_dib(size: int) -> bool:
        nonlocal dib, old_bmp, bits_ptr, dib_size
        if dib is not None and dib_size == size:
            return True
        if dib is not None:
            gdi32.SelectObject(mem_dc, old_bmp)
            gdi32.DeleteObject(dib)
            dib = None
            old_bmp = None
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(types["BITMAPINFOHEADER"])
        bmi.bmiHeader.biWidth = size
        bmi.bmiHeader.biHeight = -size  # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB
        new_ptr = ctypes.c_void_p()
        new_dib = gdi32.CreateDIBSection(mem_dc, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(new_ptr), None, 0)
        if not new_dib or not new_ptr.value:
            return False
        old_bmp = gdi32.SelectObject(mem_dc, new_dib)
        dib = new_dib
        bits_ptr = new_ptr
        dib_size = size
        return True

    if not ensure_dib(tex_size):
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(None, screen_dc)
        user32.DestroyWindow(hwnd)
        user32.UnregisterClassW(cls_name, hinst)
        return 1

    state = {
        "visible": False,
        "has_pos": False,
        "tx": 0.0,
        "ty": 0.0,
        "sx": 0.0,
        "sy": 0.0,
        "radius": 46.0,
        "listening": False,
        "done": False,
    }
    lock = threading.Lock()

    def reader() -> None:
        try:
            for raw in sys.stdin:
                line = raw.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                with lock:
                    if "visible" in msg:
                        state["visible"] = bool(msg["visible"])
                    if isinstance(msg.get("x"), (int, float)) and isinstance(msg.get("y"), (int, float)):
                        x, y = float(msg["x"]), float(msg["y"])
                        if math.isfinite(x) and math.isfinite(y):
                            state["tx"], state["ty"] = x * scale, y * scale
                            if not state["has_pos"]:
                                state["sx"], state["sy"] = state["tx"], state["ty"]
                                state["has_pos"] = True
                            if "visible" not in msg:
                                state["visible"] = True
                    if isinstance(msg.get("r"), (int, float)) and math.isfinite(float(msg["r"])):
                        state["radius"] = max(16.0, min(90.0, float(msg["r"])))
                    if "listening" in msg:
                        state["listening"] = bool(msg["listening"])
        finally:
            with lock:
                state["done"] = True

    threading.Thread(target=reader, daemon=True, name="win-gaze-overlay-stdin").start()

    shown = False
    drawn_key: tuple[int, bool] | None = None
    last_t = time.monotonic()
    last_topmost = 0.0
    pt_src = wintypes.POINT(0, 0)
    blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
    msg_struct = wintypes.MSG()
    hwnd_topmost = ctypes.c_void_p(-1)

    try:
        while True:
            while user32.PeekMessageW(ctypes.byref(msg_struct), None, 0, 0, PM_REMOVE):
                if msg_struct.message == WM_QUIT:
                    return 0
                user32.TranslateMessage(ctypes.byref(msg_struct))
                user32.DispatchMessageW(ctypes.byref(msg_struct))

            now = time.monotonic()
            dt = min(0.1, max(0.004, now - last_t))
            last_t = now
            with lock:
                if state["done"]:
                    break
                visible = state["visible"] and state["has_pos"]
                if state["has_pos"]:
                    dx = state["tx"] - state["sx"]
                    dy = state["ty"] - state["sy"]
                    dist = math.hypot(dx, dy)
                    if dist >= 1.5:
                        rate = 7.0 + 11.0 * min(1.0, max(0.0, (dist - 12.0) / 60.0))
                        alpha_step = 1.0 - math.exp(-dt * rate)
                        state["sx"] += dx * alpha_step
                        state["sy"] += dy * alpha_step
                sx, sy = state["sx"], state["sy"]
                radius = state["radius"]
                listening = state["listening"]

            if not visible:
                if shown:
                    user32.ShowWindow(hwnd, SW_HIDE)
                    shown = False
                time.sleep(0.016)
                continue

            cur_size = _size_for_radius(radius, scale)
            if cur_size != dib_size:
                if not ensure_dib(cur_size):
                    time.sleep(0.016)
                    continue
                drawn_key = None

            key = (cur_size, listening)
            if drawn_key != key:
                buf = get_orb(cur_size, listening)
                ctypes.memmove(bits_ptr, buf, len(buf))
                drawn_key = key

            pulse = 0.5 + 0.5 * math.sin(now * (7.5 if listening else 3.4))
            blend.SourceConstantAlpha = int(218 + 37 * pulse)
            sz = wintypes.SIZE(cur_size, cur_size)
            pt_dst = wintypes.POINT(int(round(sx - cur_size * 0.5)), int(round(sy - cur_size * 0.5)))

            user32.UpdateLayeredWindow(
                hwnd, screen_dc, ctypes.byref(pt_dst), ctypes.byref(sz),
                mem_dc, ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA,
            )

            if not shown:
                user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
                user32.SetWindowPos(
                    hwnd, hwnd_topmost, 0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
                )
                shown = True
                last_topmost = now
            elif now - last_topmost > 1.5:
                user32.SetWindowPos(
                    hwnd, hwnd_topmost, 0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
                )
                last_topmost = now
            time.sleep(0.016)
    finally:
        user32.ShowWindow(hwnd, SW_HIDE)
        if dib is not None:
            gdi32.SelectObject(mem_dc, old_bmp)
            gdi32.DeleteObject(dib)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(None, screen_dc)
        user32.DestroyWindow(hwnd)
        user32.UnregisterClassW(cls_name, hinst)
    return 0


if __name__ == "__main__":
    if sys.platform != "win32":
        raise SystemExit(0)
    raise SystemExit(_run_windows())
