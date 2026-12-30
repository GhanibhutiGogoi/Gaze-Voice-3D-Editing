"""Start the GazeVoice control center: `python3 -m gazevoice [test-2d | test-3d]`."""

from __future__ import annotations

import argparse
import signal
import sys
import threading
import webbrowser

from .components import build_components
from .components.base import Context
from .paths import AppPaths, default_paths
from .runner import CommandRunner
from .server.app import ControlCenter, make_server
from .settings import load_settings
from .study import APP_MODES, MODE_SPECS, apply_mode_settings, normalize_cli_mode

DEFAULT_PORT = 8977


def build_center(paths: AppPaths | None = None, app_mode: str = "product") -> ControlCenter:
    if app_mode not in APP_MODES:
        raise ValueError(f"Unknown app mode: {app_mode}")
    paths = paths or default_paths()
    paths.ensure()
    persisted = load_settings(paths.settings_file)
    effective = apply_mode_settings(persisted, app_mode)
    ctx = Context(runner=CommandRunner(), paths=paths, settings=effective, app_mode=app_mode)
    return ControlCenter(ctx, build_components(ctx), app_mode=app_mode, persisted_settings=persisted)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gazevoice", description="GazeVoice control center")
    parser.add_argument(
        "mode_pos",
        nargs="?",
        choices=("product", "test-2d", "test-3d"),
        default=None,
        metavar="MODE",
        help="optional mode: product (default), test-2d (Unity Desktop), or test-3d (Unity VR)",
    )
    parser.add_argument(
        "--mode",
        choices=("product", "test-2d", "test-3d"),
        default=None,
        help="run in product, test-2d (Group A: Unity Desktop), or test-3d (Group B: Unity VR) mode",
    )
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"port to serve on (default {DEFAULT_PORT})")
    parser.add_argument("--no-browser", action="store_true", help="don't open the dashboard in a browser")
    args = parser.parse_args(argv)

    if args.mode_pos is not None and args.mode is not None and args.mode_pos != args.mode:
        parser.error(f"Conflicting modes: {args.mode_pos!r} vs --mode {args.mode!r}")
    app_mode = normalize_cli_mode(args.mode if args.mode is not None else args.mode_pos)

    center = build_center() if app_mode == "product" else build_center(app_mode=app_mode)
    try:
        server = make_server(center, port=args.port)
    except OSError as exc:
        print(f"Couldn't start on port {args.port}: {exc}. Is GazeVoice already running? Try --port.", file=sys.stderr)
        return 1
    url = f"http://127.0.0.1:{server.server_address[1]}"
    if app_mode == "product":
        print(f"GazeVoice control center → {url}   (Ctrl+C to stop)", flush=True)
    else:
        print(f"GazeVoice [{MODE_SPECS[app_mode]['label']}] → {url}   (Ctrl+C to stop)", flush=True)
        print(f"Study data → {center.study.studies_dir}", flush=True)
    if not args.no_browser:
        threading.Timer(0.4, webbrowser.open, args=(url,)).start()

    def _terminate(signum, frame):
        # Once is enough. A second hangup or terminate must not raise inside center.shutdown() and cut short the wait
        # for a training run to save its model.
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        if hasattr(signal, "SIGBREAK"):
            signal.signal(signal.SIGBREAK, signal.SIG_IGN)
        if hasattr(signal, "SIGHUP"):
            signal.signal(signal.SIGHUP, signal.SIG_IGN)
        raise KeyboardInterrupt

    try:
        # A signal can arrive as soon as its handler is installed, before serving starts.
        signal.signal(signal.SIGTERM, _terminate)
        if hasattr(signal, "SIGBREAK"):
            signal.signal(signal.SIGBREAK, _terminate)
        # Respect `nohup`, which deliberately starts with SIGHUP ignored.
        if hasattr(signal, "SIGHUP") and signal.getsignal(signal.SIGHUP) != signal.SIG_IGN:
            signal.signal(signal.SIGHUP, _terminate)
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping…", flush=True)
    finally:
        # The mic, speech worker and brain sessions run in their own process groups,
        # so Ctrl+C in this terminal doesn't reach them; stop them explicitly.
        center.shutdown()
        server.server_close()
    return 0


def main_test_2d(argv: list[str] | None = None) -> int:
    """Start GazeVoice in Group A 2D Testing Mode (Unity Desktop + Gaze & Voice)."""
    extra = sys.argv[1:] if argv is None else list(argv)
    return main(["--mode", "test-2d", *extra])


def main_test_3d(argv: list[str] | None = None) -> int:
    """Start GazeVoice in Group B 3D Testing Mode (Unity VR + Gaze & Voice)."""
    extra = sys.argv[1:] if argv is None else list(argv)
    return main(["--mode", "test-3d", *extra])


if __name__ == "__main__":
    raise SystemExit(main())
