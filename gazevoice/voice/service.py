"""The voice loop: hold to speak, then the selected 3D editor changes.

    Host key down/up ─► mic ring buffer ─► speech-to-text ─┬─► stop (instant)
                                                           └─► refiner ─► editor MCP ─► one undo step

Three threads keep it responsive:
- poll: fetches hold-to-talk events from the Bridge add-on 20 times a second.
- stt: cuts each command from the ring buffer and transcribes it. Because this runs
  apart from editing, "stop" is heard even while an edit is running.
- edit: refines and edits commands one at a time, in the order they were spoken.
  "Undo" and "redo" wait their turn here too, so they never land in the middle of an edit.

Each Start→Stop is one run with its own queues and stop signal, so a thread that
outlives its run can never pick up the next run's commands.

A fourth part is optional: gaze (the camera, or the mouse standing in for it). It only keeps a short track of
where the person looked. When a spoken command has a pointing word like "there", the edit thread asks the host
what was under that spot and, in "on" mode, tells the brains in the focus. When the guesses are too close to call,
or the only one is very weak, the edit thread puts numbers on them in the viewport and waits for the person to say
one; the stt thread keeps running, so the answer is heard. Gaze never edits anything, and whatever goes wrong with it,
the command runs on the selection. A target that is a big stretch of mesh with nothing to name it can also be looked
at closer, when the person has turned pictures on: a crop of the viewport, with the gaze bubble drawn on it, goes from
Blender's memory to one short-lived process that says in a few words what is inside the bubble (see picture.py). Only
that sentence joins the focus, and if anything about it fails or takes too long the command goes on without it. The
picture itself is also held in this service's memory, for the last 20 pictures sent and only while its command is on the
list of recent commands, so the dashboard can show what the AI was shown. It is never written to disk, and it is gone
when the dashboard stops.

Outside W0, a command's record is shown on the dashboard and saved to
logs/commands/<time>-<n>/record.json next to its audio. W0 uses only transient inputs.
"""

from __future__ import annotations

import base64
import collections
import itertools
import json
import math
import queue
import re
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, NoReturn

from ..events import EventBus
from ..mac_windows import window_frame
from .audio import SILENCE_HELP, MicError, is_digital_silence, write_wav
from .brains import BrainError
from .commands import (
    STOP_TRAINING,
    TRAINING_RUNNING,
    choice_number,
    editor_message,
    in_play_mode,
    is_ambient_noise,
    meta_command,
    parse_refined,
    refiner_message,
    stops_training,
    vocabulary_prompt,
)
from .fast_router import RouteDecision, classify_utterance, plan_direct_unity_action, practice_request
from .gaze import (
    AFTER_WORD,
    BEFORE_WORD,
    MARKER_WINDOW,
    MAX_CANDIDATES,
    Area,
    Candidate,
    GazeSample,
    GazeTrack,
    Grounding,
    PointingWord,
    Target,
    clean_description,
    ground,
    ground_cast,
    is_clear,
    is_place_word,
    marker_point,
    area_from,
    mostly_off_screen,
    pointing_words,
    reach_on_viewport,
    track_on_viewport,
    viewport_area,
)
from .picture import PICTURE_SECONDS, PICTURE_SIZE, SentPictures, needs_picture
from .stt import SpeechError
from .vad import PRACTICE_VAD, UNITY_VAD, SpeechCancel, SpeechEnd, SpeechSegmenter, SpeechStart

PREROLL = 0.35  # seconds of audio kept from before the key went down
TAIL = 0.15  # and after it came up
MIN_HOLD = 0.3
MAX_HOLD = 60.0  # a key held longer than this is stuck: the command is dropped, not sent
POLL_SECONDS = 0.05
PRACTICE_VOCABULARY = (
    "Walking directions in English or Mandarin. Walk forward, go back, step left, turn right, move there. "
    "往前走，往后退，向左转，向右转，走到那里。"
)
MARKER_PLACE_SECONDS = 1.0  # how often the live marker asks where Blender's viewport is, while someone is looking
MARKER_ASK_SECONDS = 0.25  # the longest it waits for Blender to answer that, so a busy Blender can't hold up the poll
MARKER_STOP_SECONDS = 0.5  # and for the last poll, the one that takes the marker away
OVERLAY_WINDOW = 0.35
OVERLAY_MIN_SAMPLES = 2
OVERLAY_HOLD_SECONDS = 0.85
OVERLAY_TICK_SECONDS = 0.033
IDLE_AFTER = 5.0  # seconds a result stays on the status line
JOIN_SECONDS = 10.0  # how long stop() waits for each loop (and for an interrupted start) to finish
BUSY_WAIT = 10.0  # how long an undo operation waits for the host to finish an edit
UNITY_BUSY_WAIT = 60.0  # Unity may have to finish compiling, then reload
DEFAULT_KEY = "Ctrl+Alt+Space" if sys.platform == "win32" else "⌥ Space"
STATUS_CHARS = 200  # the most of a status that is sent to the host
UNDO_NAME_BYTES = 63  # Blender keeps 64 bytes of an undo step's name, the closing NUL included
EDIT_SECONDS = 600.0  # a detailed build can take minutes; "stop" still ends it at once
REFINE_SECONDS = 90.0
REFINER_WARMUP = '{"heard": "hello", "focus": {}, "scene_objects": [], "previous_commands": []}'
EDITOR_WARMUP = "Warm-up, not a command: don't use any tools and don't change anything. Reply with exactly: ready"
READ_ONLY_TOOLS = ("get_", "search_", "render_viewport_to_path", "walk_to")
POINTER_RADIUS = (0.02, 0.03)  # a mouse is nearly exact: the rays cover this share of the viewport's width and height
GAZE_LOST = "Gaze lost, using your selection"
VR_KEY = "hands-free"  # Unity VR is always hands-free (no controller button required)
VR_GAZE_LOST = "Couldn't tell where you looked"
NO_VR = ("This Unity project can't play to a headset with GazeVoice. Open the Unity VR project (it has OpenXR), "
         "or update the GazeVoice Bridge on its unit.")
GAZE_OFF_SCREEN = "Gaze reads off the screen, using your selection. If you were looking at Blender, calibrate gaze again"
NOT_ON_SCREEN = "Blender isn't on your calibrated screen, using your selection"
CAMERA_BUSY = "Gaze is using the camera to calibrate or test. Wait for it to finish, then turn voice on."
CHOICE_SECONDS = 15.0  # how long numbers stay on screen waiting to be answered
CHOICE_LIMIT_SECONDS = 30.0  # and the most they stay, in all, for an answer that is still being said or heard
WHICH_ONE = "Which one? Say the number."
NO_ANSWER = "No answer, using your selection"
LOOKING_CLOSER = "Looking closer…"
NO_PICTURE = "GazeVoice: no picture, going on with text only"  # never says why: what failed may have held the picture
CROP_POLL_SECONDS = 0.05  # between asking Blender whether the crop is ready
BRIDGE_REPLY_SECONDS = 2.0  # the longest Blender is given to answer one crop request
COULDNT_TELL = "Couldn't tell what you meant. Select it or say its name."
_NO_NEWS = object()  # a poll that says nothing about the marker leaves it as it is
_UNKNOWN = object()  # what Blender was last told about the marker, when it may not have heard
_COULDNT = re.compile(
    r"(?:(?:could(?:n['’]t| not)|can(?:['’]t|not))\b|无法|不能|找不到|未能|没找到|没有找到)",
    re.IGNORECASE,
)  # the editor saying it failed
_UNRESOLVED_OBJECT = re.compile(
    r"\b(?:make|set|change|move|rotate|scale|resize|delete|remove|duplicate|rename|select|color|colour|paint|edit)"
    r"\s+(?:the\s+)?(?P<pronoun>this|that|these|those|it|them)\b",
    re.IGNORECASE,
)
_CREATE_THING = re.compile(r"\b(?:make|create|add|build|spawn)\s+(?:me\s+)?(?:a|an|some|new|two|three|four|five)\s+\w+", re.I)
_ZH_UNRESOLVED_OBJECT = re.compile(
    r"(?:把|将|给|让|使|放大|缩小|移动|旋转|缩放|变大|变小|变高|变矮|删除|删掉|移除|复制|重命名|选中|选择|改色|涂成|变成|修改|编辑)\s*(?:这个|那个|这些|那些|它|它们)"
)
_ZH_CREATE_THING = re.compile(r"(?:创建|新建|生成|添加|放一个|加一个|做一个|建一个)")


def changes_scene(tools: list[str]) -> bool:
    """Whether a tool may have changed the scene and might need an undo step."""
    return any(not tool.startswith(READ_ONLY_TOOLS) for tool in tools)


def undo_name(command: str, suffix: str = "") -> str:
    """ "GazeVoice: <command><suffix>" within Blender's limit; the command is cut, never the suffix."""
    head = "GazeVoice: "
    budget = UNDO_NAME_BYTES - len((head + suffix).encode())
    data = command.encode()
    if len(data) > budget:
        command = data[: budget - len("…".encode())].decode(errors="ignore").rstrip() + "…"
    return f"{head}{command}{suffix}"


class VoiceError(Exception):
    """Voice couldn't start or do what was asked; the message says why."""


class _Cancelled(Exception):
    """Voice was turned off while it was starting."""


@dataclass
class Factories:
    """How the service builds its parts. The control center passes real ones; tests pass fakes."""

    bridge: Callable[[], Any]
    mic: Callable[[], Any]
    stt: Callable[[], Any]
    refiner: Callable[[], Any]
    editor: Callable[[], Any]
    # Builds a gaze part: .start(), .stop(), .alive, .track (a GazeTrack), .radius and .screen (the Area its positions
    # are shares of, or None when they are shares of the viewport already). None means no gaze.
    gaze: Callable[[], Any] | None = None
    window_frame: Callable[[int, int, int], Any] = window_frame  # where macOS says a window is; see viewport_area
    # Builds the picture part, or returns None when pictures are off: .refresh() starts finding out in the background
    # whether pictures may be used, .ready() answers from what it last found without ever waiting, and
    # .describe(png_base64, word, object_name, timeout=…, cancelled=…) gives one clean sentence, or None.
    # It is called every time voice starts, so it is also where leftovers from a crash are swept. None means neither.
    pictures: Callable[[], Any] | None = None
    # Asked for each command: one more line for the editing AI (or None), such as that a training run has Unity in Play
    # mode. It is the host's wiring that knows; the service only passes the line on.
    editor_notice: Callable[[], str | None] | None = None
    # Optional whole-computer click-through liquid-glass gaze overlay for desktop camera gaze.
    desktop_overlay: Callable[[], Any] | None = None
    # Optional Laya System 1 intent classifier worker (or remote /v1/systemone client).
    router: Callable[[], Any] | None = None


class PointerTracker:
    """Gaze from the mouse: the pointer's place in the 3D viewport while the key is held.

    The poll loop feeds it the Bridge's pointer events. It needs no camera and no calibration.
    """

    radius = POINTER_RADIUS
    screen = None  # its positions are shares of the viewport already

    def __init__(self):
        self.track = GazeTrack()
        self.alive = False

    def start(self) -> None:
        self.alive = True

    def stop(self) -> None:
        self.alive = False

    def feed(self, u: float, v: float, t: float, viewport_id: str | None = None) -> None:
        self.track.add(GazeSample(t, u, v, 1.0, viewport_id=viewport_id))


@dataclass
class _Run:
    """One Start→Stop of voice: its stop signal, queues and threads."""

    stop: threading.Event = field(default_factory=threading.Event)
    started: threading.Event = field(default_factory=threading.Event)  # start() has finished, either way
    audio_q: queue.Queue = field(default_factory=queue.Queue)
    edit_q: queue.Queue = field(default_factory=queue.Queue)
    threads: list[threading.Thread] = field(default_factory=list)
    parts: list = field(default_factory=list)  # everything that was started for this run, for a start that is abandoned


@dataclass
class _Choice:
    """Numbers on screen, and the command waiting for the person to say one."""

    names: list[str]  # what each number stands for, number 1 first
    answered: threading.Event = field(default_factory=threading.Event)  # a number was said, or the wait was ended
    number: int | None = None  # the number that was said; None if the wait ended without one


def _end(part) -> None:
    """Close or stop a part, whichever it has. Safe to call twice."""
    for method in ("close", "stop"):
        if hasattr(part, method):
            try:
                getattr(part, method)()
            except Exception:  # noqa: BLE001 - best effort while shutting down
                pass
            return


class VoiceService:
    def __init__(
        self,
        logs_dir: Path,
        bus: EventBus,
        factories: Factories,
        engine: str = "parakeet",
        brain: str = "claude",
        clock: Callable[[], float] = time.time,
        host: str = "blender",
        gaze_mode: str = "off",
        gaze_source: str = "camera",
        camera=None,
        overlay=None,
        vr: bool = False,
        hands_free: bool | None = None,
        language: str = "auto",
        fast_router: bool = False,
        practice: bool = False,
    ):
        self.logs_dir = Path(logs_dir)
        self.bus = bus
        self.factories = factories
        self.engine = engine
        self.language = "auto" if practice else language
        self.practice = practice
        self._practice_feedback = ""
        self.fast_router = bool(fast_router) and not practice
        self.brain = brain
        self.host = host
        self.vr = vr  # Unity VR: Unity plays to a headset, hands-free voice and eye/head gaze
        self.hands_free = bool(vr) if hands_free is None else bool(hands_free)
        # W0 always uses Unity's live ray (headset in VR, view center on desktop).
        # The next scored run receives the original study preferences.
        self.gaze_mode = "on" if practice else gaze_mode
        self.gaze_source = "head" if practice else gaze_source
        # A CameraClaim shared with gaze calibration, passed only when voice opens the camera: held from start to stop.
        self.camera = None if practice else camera
        # The same claim, only ever read. Voice that doesn't open the camera can run beside a Calibrate or Test, and a
        # Test draws in the same viewport, so while one is running voice leaves the drawing alone.
        self.overlay = overlay
        self.host_label = "Unity" if host == "unity" else "Blender"
        self.busy_wait = UNITY_BUSY_WAIT if host == "unity" else BUSY_WAIT
        self.choice_seconds = CHOICE_SECONDS
        self.choice_limit = CHOICE_LIMIT_SECONDS
        self.clock = clock
        self.state = "off"
        self.reason = ""
        self.host_connected = False
        self.key = DEFAULT_KEY
        self.recent: collections.deque[dict] = collections.deque(maxlen=20)
        self._lock = threading.RLock()
        self._run: _Run | None = None
        self._listening = False
        self._muted = False
        self._vad_active = False
        self._down_t = 0.0
        self._stt_busy = False
        self._clips_coming = 0  # held long enough to be a command, and not heard to the end yet
        self._edit_stage: str | None = None
        self._current: dict | None = None  # the command being understood or edited
        self._choice: _Choice | None = None  # set while numbers are on screen
        self._reset_pending = False
        self._conversation_since = 0.0
        self._bridge = self._mic = self._stt = self._refiner = self._editor = self._gaze = self._router = None
        self._desktop_overlay = None
        self._router_problem = ""
        self._overlay_lock = threading.Lock()
        self._overlay_last_good_at = 0.0
        self._overlay_shown = False
        self._pictures = None  # describes big unnamed targets from a picture, when pictures are on
        # The pictures that went to the describer, in memory only, for the dashboard to show. A command's pictures go when
        # the command falls off the list of recent commands (see _new_record), or when twenty newer pictures have been
        # sent. Voice turning off leaves both to be looked at, and neither outlives this service.
        self._sent_pictures = SentPictures()
        self._gaze_problem = ""  # why gaze didn't start, if it didn't
        # The live gaze marker, all of it touched only by the poll loop. What Blender was last told about it: a point,
        # None, or _UNKNOWN. Whether it may be showing one. Where the viewport is on the screen, and when that was found.
        self._marker_told: Any = _UNKNOWN
        self._marker_shown = False
        self._marker_view: Area | None = None
        self._marker_placed_at = -math.inf  # when Blender was last asked, which paces the asking
        self._marker_view_at = -math.inf  # when it last answered well: how old the viewport it gave us is
        # Commands whose gaze could be compared with the selection, and how many of those agreed with it.
        self._gaze_checked = self._gaze_matched = 0
        self._numbers = itertools.count(1)
        self._status_seq = 0

    # --- what the dashboard sees ---------------------------------------------------
    def snapshot(self) -> dict:
        with self._lock:
            run = self._run
            return {
                "state": self.state,
                "reason": self.reason,
                "brain": self.brain,
                "engine": self.engine,
                "speech_device": getattr(self._stt, "device", ""),
                "mic_name": getattr(self._mic, "device_name", ""),
                "practice": self.practice,
                "practice_feedback": self._practice_feedback,
                "host": self.host,
                "vr": self.vr,
                "hands_free": self.hands_free,
                "fast_router": self.fast_router,
                "router": {
                    "enabled": self.fast_router,
                    "backend": (
                        "systemone" if getattr(self._router, "device", "") == "remote"
                        else ("laya" if (self._router is not None and bool(self._router.alive)) else "rules")
                    ),
                    "device": getattr(self._router, "device", "") if self._router is not None else "",
                    "problem": self._router_problem,
                },
                "muted": self._muted,
                "key": self.key,
                "listening": self._listening,
                "host_connected": self.host_connected,
                "blender_connected": self.host_connected,  # legacy dashboard clients
                "queued": run.edit_q.qsize() if run else 0,
                "gaze": {
                    "mode": self.gaze_mode,
                    "source": self.gaze_source,
                    "live": (self._uses_unity_cast() and self.gaze_mode != "off" and self.host_connected)
                            or (self._gaze is not None and bool(self._gaze.alive)),
                    "problem": self._gaze_sentence(),
                    "checked": self._gaze_checked,
                    "matched": self._gaze_matched,
                },
                "recent": [self._public(r) for r in reversed(self.recent)],
                "recent_limit": self.recent.maxlen,  # how many it keeps: the dashboard lists them all, and keeps as many
            }

    def _derived_state(self) -> str:
        if self.state in ("off", "starting", "error"):
            return self.state
        if self._listening:
            return "listening"
        if self._edit_stage:
            return self._edit_stage
        if self._stt_busy:
            return "transcribing"
        return "ready"

    def _publish_state(self) -> None:
        with self._lock:
            if self.state not in ("off", "starting", "error"):
                self.state = self._derived_state()
            payload = {k: v for k, v in self.snapshot().items() if k != "recent"}
        self.bus.publish("voice.state", payload)

    def _set(self, state: str, reason: str = "") -> None:
        with self._lock:
            self.state = state
            self.reason = reason
        self._publish_state()

    # --- host bridge -----------------------------------------------------------------------
    def _bridge_call(self, request: dict, timeout: float | None = None) -> dict | None:
        bridge = self._bridge
        if bridge is None:
            return None
        try:
            return bridge.request(request, timeout=timeout) if timeout else bridge.request(request)
        except (OSError, ValueError):
            return None

    def _host_op(self, request: dict, run: _Run) -> dict | None:
        """An undo operation. Retry while the host reports that an edit is in progress."""
        deadline = time.monotonic() + self.busy_wait
        while True:
            reply = self._bridge_call(request, timeout=self.busy_wait)
            busy = bool(reply) and reply.get("error") == "busy"
            reloading = reply is None and self.host == "unity"  # its socket is down while it reloads scripts
            if not (busy or reloading) or time.monotonic() > deadline or run.stop.wait(0.25):
                return reply

    def _uses_unity_cast(self) -> bool:
        """Whether Unity continuously casts 3D gaze rays itself (VR headset or 2D Unity Z-axis head gaze)."""
        return self.vr or (self.host == "unity" and self.gaze_source == "head")

    def _camera_on(self) -> bool:
        gaze = self._gaze
        return self.gaze_mode != "off" and self.gaze_source == "camera" and gaze is not None and bool(gaze.alive)

    def set_gaze_mode(self, mode: str) -> bool:
        """Toggle gaze_mode live when the active gaze backend supports it without restarting voice."""
        if self.practice:
            return mode == "on"
        if mode not in ("off", "shadow", "on"):
            raise ValueError("gaze_mode must be off, shadow or on")
        with self._lock:
            if self.state in ("off", "error"):
                self.gaze_mode = mode
                return True
            if mode == self.gaze_mode:
                return True
            if mode == "off":
                self.gaze_mode = "off"
                self._marker_told, self._marker_shown = _UNKNOWN, False
                applied = True
            elif self._uses_unity_cast():
                self.gaze_mode = mode
                applied = True
            elif self.gaze_source == "mouse":
                if self._gaze is None:
                    tracker = PointerTracker()
                    tracker.start()
                    self._gaze = tracker
                self.gaze_mode = mode
                applied = True
            elif self._gaze is not None and bool(self._gaze.alive):
                self.gaze_mode = mode
                applied = True
            else:
                return False
        if mode == "off":
            self._hide_gaze()
            with self._overlay_lock:
                self._overlay_last_good_at = 0.0
                self._overlay_shown = False
            if self._desktop_overlay is not None:
                try:
                    self._desktop_overlay.hide()
                except Exception:  # noqa: BLE001
                    pass
        self._publish_state()
        if self.state == "ready":
            self._status(self._idle_hint(), "idle")
        return applied

    def _idle_hint(self) -> str:
        if self.practice and not self._muted:
            return 'Practice · Look at the floor and say “Walk there”'
        if self.hands_free:
            if self._muted:
                return "Listening paused · resume in dashboard"
            if self._uses_unity_cast():
                return "Hands-free · just speak · look where you mean" if self.gaze_mode != "off" else "Hands-free · just speak"
            return "Hands-free · just speak · gaze on" if self._camera_on() else "Hands-free · just speak"
        hint = f"Ready · hold {self.key} to talk"
        if self._uses_unity_cast():
            return f"{hint} · look where you mean" if self.gaze_mode != "off" else hint
        return f"{hint} · gaze on" if self._camera_on() else hint

    def _status(self, text: str, state: str = "working", revert: bool = False) -> None:
        with self._lock:
            self._status_seq += 1
            seq = self._status_seq
        self._bridge_call({"cmd": "status", "text": text[:STATUS_CHARS], "state": state})
        if revert:
            timer = threading.Timer(IDLE_AFTER, self._revert_status, args=(seq,))
            timer.daemon = True
            timer.start()

    def _revert_status(self, seq: int) -> None:
        with self._lock:
            current = seq == self._status_seq and self.state == "ready"
        if current:
            self._status(self._idle_hint(), "idle")

    def _set_connected(self, connected: bool) -> None:
        with self._lock:
            if self.host_connected == connected:
                return
            self.host_connected = connected
            self.reason = "" if connected else f"{self.host_label} isn't connected. Voice picks up again when it's back."
            editing = self._edit_stage is not None
        self._publish_state()
        if connected and not editing:  # mid-edit, "Working…" is still the truth
            self._status(self._idle_hint(), "idle")

    # --- starting and stopping -------------------------------------------------------------
    def start(self) -> None:
        with self._lock:
            if self.state not in ("off", "error"):
                raise VoiceError("Voice is already on.")
            if self.camera is not None and self.camera.take("voice"):
                raise VoiceError(CAMERA_BUSY)
            run = self._run = _Run()
            self._reset_pending = False
            self._muted = False
            self._practice_feedback = ""
            self._vad_active = False
            self._conversation_since = self.clock()
            self._clips_coming = 0
            self._gaze_problem = ""
            self._router_problem = ""
            self._gaze_checked = self._gaze_matched = 0
            self._marker_told, self._marker_shown = _UNKNOWN, False
            self._marker_view, self._marker_placed_at, self._marker_view_at = None, -math.inf, -math.inf
            self.state, self.reason = "starting", f"Connecting to {self.host_label}…"
        self._publish_state()
        try:
            try:
                self._start_parts(run)
            except Exception as exc:  # noqa: BLE001 - whatever failed, nothing may be left running
                self._abort_start(run, exc)
            with self._lock:
                cancelled = run.stop.is_set()
                if not cancelled:
                    run.threads = [
                        threading.Thread(target=self._poll_loop, args=(run,), daemon=True, name="voice-poll"),
                        threading.Thread(target=self._stt_loop, args=(run,), daemon=True, name="voice-stt"),
                        threading.Thread(target=self._edit_loop, args=(run,), daemon=True, name="voice-edit"),
                    ]
                    if self.hands_free:
                        run.threads.append(
                            threading.Thread(target=self._vad_loop, args=(run,), daemon=True, name="voice-vad")
                        )
                    for thread in run.threads:
                        thread.start()
                    self.state, self.reason = "ready", ""
            if cancelled:
                self._abort_start(run, _Cancelled())
        finally:
            run.started.set()
        self._publish_state()
        self._status(self._idle_hint(), "idle")
        if self._gaze_problem:
            self._status(self._gaze_sentence(), "error", revert=True)

    def _start_parts(self, run: _Run) -> None:
        bridge = self.factories.bridge()
        self._bridge = bridge
        try:
            hello = bridge.request({"cmd": "ping"})
        except (OSError, ValueError) as exc:
            raise VoiceError(
                f"{self.host_label} isn't connected. Open a {self.host_label} project with the GazeVoice Bridge "
                "installed, then turn voice on."
            ) from exc
        if self.vr and not hello.get("vr"):
            raise VoiceError(NO_VR)
        self.key = "hands-free" if self.hands_free else (VR_KEY if self.vr else hello.get("key") or DEFAULT_KEY)
        self.host_connected = True
        self._step(run, "Opening the microphone…")
        mic = self._attach(run, "_mic", self.factories.mic())
        mic.start()
        self._step(run, "Loading speech-to-text (the first time takes a while)…")
        stt = self._attach(run, "_stt", self.factories.stt())
        stt.start()
        if not self.practice:
            self._step(run, f"Starting the brain and connecting it to {self.host_label}…")
            sessions = [self._attach(run, "_refiner", self.factories.refiner()),
                        self._attach(run, "_editor", self.factories.editor())]
            self._start_sessions(sessions)
        self._step(run, "Checking the microphone…")
        if mic.heard_only_silence():
            raise MicError(SILENCE_HELP)
        self._hide_gaze()  # nothing stale on screen
        if self.host == "unity" and self.gaze_mode != "off" and not hello.get("gaze"):
            self._gaze_unavailable(run, VoiceError("Update the Unity Bridge package to use gaze."))
        else:
            self._start_gaze(run)
        if self.host == "blender":
            self._start_pictures(run)
        if self.fast_router:
            self._start_router(run)
        # Drop queued keys without switching Unity's gaze mode off on the first poll.
        self._bridge_call(self._poll_request())

    def _start_router(self, run: _Run) -> None:
        """Laya System 1 classifier is an optional accelerator: if it can't start, voice falls back cleanly."""
        factory = self.factories.router
        if factory is None or not self.fast_router:
            return
        self._step(run, "Loading Laya intent classifier…")
        try:
            part = factory()
        except Exception as exc:  # noqa: BLE001 - router never blocks voice
            if run.stop.is_set():
                raise _Cancelled() from exc
            self._router_problem = str(exc) or type(exc).__name__
            return
        part = self._attach(run, "_router", part)
        try:
            part.start()
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                if self._router is part:
                    self._router = None
            _end(part)
            if run.stop.is_set():
                raise _Cancelled() from exc
            self._router_problem = str(exc) or type(exc).__name__

    def _start_gaze(self, run: _Run) -> None:
        """Gaze is an extra: if it can't start, voice goes on without it, using the selection."""
        factory = self.factories.gaze
        if factory is None or self.gaze_mode == "off" or self.practice:
            return
        self._step(run, "Starting gaze…")
        try:
            part = factory()
        except Exception as exc:  # noqa: BLE001 - gaze never stops voice
            self._gaze_unavailable(run, exc)
            return
        part = self._attach(run, "_gaze", part)
        try:
            part.start()
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                if self._gaze is part:
                    self._gaze = None
            _end(part)
            self._gaze_unavailable(run, exc)
            return
        if getattr(part, "screen", None) is not None and self.factories.desktop_overlay is not None:
            try:
                overlay = self._attach(run, "_desktop_overlay", self.factories.desktop_overlay())
                if not overlay.start():
                    with self._lock:
                        if self._desktop_overlay is overlay:
                            self._desktop_overlay = None
                else:
                    threading.Thread(
                        target=self._overlay_loop,
                        args=(run,),
                        daemon=True,
                        name="voice-desktop-overlay",
                    ).start()
            except Exception:  # noqa: BLE001 - overlay never interrupts voice
                with self._lock:
                    self._desktop_overlay = None

    def _start_pictures(self, run: _Run) -> None:
        """Pictures are an extra too: if they can't be set up, voice goes on without them."""
        factory = self.factories.pictures
        if factory is None:
            return
        try:
            part = factory()
            if part is not None:
                part.refresh()  # starts finding out, off this thread, whether pictures may be used; never waits for it
        except Exception:  # noqa: BLE001 - pictures never stop voice
            print(NO_PICTURE, file=sys.stderr)
            return
        with self._lock:
            if not run.stop.is_set():
                self._pictures = part

    def _gaze_sentence(self) -> str:
        """Why gaze didn't start, as the person reads it. Empty when it did, or wasn't asked to."""
        problem = self._gaze_problem
        return f"Gaze couldn't start ({problem}), so voice uses your selection." if problem else ""

    def _gaze_unavailable(self, run: _Run, exc: Exception) -> None:
        if run.stop.is_set():  # it was stopped while starting, which is why it failed
            raise _Cancelled() from exc
        self._gaze_problem = str(exc) or type(exc).__name__
        self._give_back_camera()  # nothing has it open now, so Calibrate mustn't be told voice is using it

    def _step(self, run: _Run, reason: str) -> None:
        with self._lock:
            if run.stop.is_set():
                raise _Cancelled()
            self.reason = reason
        self._publish_state()

    def _attach(self, run: _Run, name: str, part):
        """Make a part stop()-able before it starts, so stopping mid-start reaches it.

        A stop can still land before the part has anything to stop (say, before its process exists). The run keeps
        it too, so that _abort_start ends it once it has really started.
        """
        with self._lock:
            cancelled = run.stop.is_set()
            if not cancelled:
                setattr(self, name, part)
                run.parts.append(part)
        if cancelled:
            _end(part)
            raise _Cancelled()
        return part

    def _start_sessions(self, sessions: list) -> None:
        errors: list[Exception] = []

        def start(session) -> None:
            try:
                session.start(**getattr(session, "start_kwargs", {}))
            except Exception as exc:  # noqa: BLE001 - reported below
                errors.append(exc)

        threads = [threading.Thread(target=start, args=(s,)) for s in sessions]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        if errors:
            raise errors[0] if isinstance(errors[0], BrainError) else BrainError(str(errors[0]))

    def _give_back_camera(self) -> None:
        if self.camera is not None:
            self.camera.release("voice")

    def _abort_start(self, run: _Run, exc: Exception) -> NoReturn:
        self._teardown_parts()
        for part in reversed(run.parts):  # the ones a stop cleared before they had anything to stop
            _end(part)
        self._close_bridge()
        self._give_back_camera()  # the gaze worker, if there was one, has let go of it by now
        with self._lock:
            if self._run is run:
                self._run = None
            cancelled = run.stop.is_set()
        if cancelled:
            self._set("off", "")
            raise VoiceError("Voice was turned off before it finished starting.") from exc
        known = isinstance(exc, (VoiceError, MicError, SpeechError, BrainError))
        message = str(exc) if known else f"Voice couldn't start: {exc}"
        self._set("error", message)
        raise VoiceError(message) from exc

    def _teardown_parts(self) -> None:
        with self._lock:
            parts = [
                p for p in (self._desktop_overlay, self._gaze, self._router, self._editor, self._refiner, self._stt, self._mic)
                if p is not None
            ]
            self._mic = self._stt = self._refiner = self._editor = self._gaze = self._router = self._desktop_overlay = self._pictures = None
        with self._overlay_lock:
            self._overlay_last_good_at = 0.0
            self._overlay_shown = False
        for part in parts:
            _end(part)

    def _close_bridge(self) -> None:
        bridge, self._bridge = self._bridge, None
        if bridge is not None:
            _end(bridge)

    def stop(self) -> None:
        with self._lock:
            run = self._run
            if self.state == "off":
                return
            if run is None:  # a failed start: nothing is running, just clear the error
                self.state, self.reason = "off", ""
            else:
                run.stop.set()
                self._listening = False
                starting = self.state == "starting"
                if starting:
                    self.reason = "Stopping…"
        self._publish_state()
        if run is None:
            return
        if starting:
            self._teardown_parts()  # unblocks whatever start() is waiting on; start() then turns voice off
            run.started.wait(JOIN_SECONDS)
            return
        for q in (run.audio_q, run.edit_q):
            q.put(None)
        self._interrupt_current()
        self._teardown_parts()  # ends brain turns, speech and the mic, so the loops can finish
        for thread in run.threads:
            thread.join(timeout=JOIN_SECONDS)
        self._status("Voice is off", "idle")
        self._close_bridge()
        self._give_back_camera()  # teardown stopped the gaze worker above
        with self._lock:
            if self._run is run:
                self._run = None
            self._listening = self._stt_busy = False
            self._edit_stage = self._current = None
            self._practice_feedback = ""
            self.state, self.reason = "off", ""
            for record in self.recent:  # a command still queued never reaches _finish
                record["_look"] = None
        self._publish_state()

    @staticmethod
    def _drain(q: queue.Queue, keep_marker: bool = False) -> list:
        """Empty a queue and return its records. With keep_marker, a shutdown marker (None) stays queued."""
        items = []
        while True:
            try:
                items.append(q.get_nowait())
            except queue.Empty:
                break
        if keep_marker and any(i is None for i in items):
            q.put(None)
        return [i for i in items if i is not None]

    # --- hold to talk --------------------------------------------------------------------------
    def _require_on(self) -> _Run:
        with self._lock:
            run = self._run
            if run is None or self.state in ("off", "starting", "error"):
                raise VoiceError("Turn voice on first.")
            return run

    def ptt(self, state: str, t: float | None = None, via: str = "key", reason: str = "") -> None:
        t = t if t is not None else self.clock()
        with self._lock:
            run = self._run
            if run is None or self.state in ("off", "starting", "error"):
                return
            if state == "down":
                if self._listening:
                    return
                self._listening = True
                self._down_t = t
            elif state == "cancel":
                if not self._listening:
                    return
                self._listening = False
            elif state == "up":
                if not self._listening:
                    return
                self._listening = False
                held = t - self._down_t
                t0, t1 = self._down_t, min(t, self._down_t + MAX_HOLD)
                if held >= MIN_HOLD:  # counted now, so there is no moment after the key comes up when it's unaccounted for
                    self._clips_coming += 1
            else:
                return
        self._publish_state()
        if state == "down":
            self._refresh_pictures()  # speaking takes longer than finding out, so the answer is ready when it is needed
            if not self._ensure_mic(run):
                with self._lock:
                    self._listening = False
                self._publish_state()
                return
            how = "click Talk again" if via == "toggle" else "release the key"
            self._status(f"Listening… {how} to send", "listening")
        elif state == "cancel":
            if reason == "too_long":
                self._status("Held for over a minute, so that was dropped.", "error", revert=True)
            else:
                self._status(self._idle_hint(), "idle")
        elif held < MIN_HOLD:
            self._status("Too short: hold the key while you speak", "error", revert=True)
        else:
            record = self._new_record("voice")
            record["_t0"], record["_t1"] = t0, t1
            self._capture_context(record)
            run.audio_q.put(record)

    def _refresh_pictures(self) -> None:
        """At each key press, with pictures on, make sure the answer to "may pictures be used?" isn't going stale.

        The answer is looked up in the background and only read when a command needs a picture, which can be minutes
        apart, so without this the lookup would only start when it is already needed and that command would go
        without. The picture part does nothing unless its last answer is older than PROBE_TTL, so this costs a lock.
        It is not worth a command, so nothing here waits for anything, and nothing can stop the key press.
        """
        part = self._pictures
        if part is None or self.gaze_mode != "on":
            return
        try:
            part.refresh()
        except Exception:  # noqa: BLE001 - the press is more important than the picture
            pass

    def _ensure_mic(self, run: _Run) -> bool:
        """The mic is streaming, or was just restarted (ffmpeg exits when the device goes away)."""
        mic = self._mic
        if mic is not None and mic.alive:
            return True
        self._status("Restarting the microphone…", "working")
        try:
            fresh = self.factories.mic()
            fresh.start()
        except Exception as exc:  # noqa: BLE001 - reported on the host status line
            self._status(f"✗ The microphone stopped: {exc}", "error", revert=True)
            return False
        with self._lock:
            current = not run.stop.is_set()
            old = self._mic
            if current:
                self._mic = fresh
        if not current:
            _end(fresh)
            return False
        if old is not None and old is not fresh:
            _end(old)
        return True

    def set_muted(self, muted: bool) -> dict:
        """Pause or resume hands-free listening without stopping voice."""
        self._require_on()
        with self._lock:
            self._muted = bool(muted)
            if self._muted and self._vad_active:
                self._listening = False
                self._vad_active = False
            editing = self._edit_stage is not None
        self._publish_state()
        if not editing:
            self._status(self._idle_hint(), "idle")
        return self.snapshot()

    def say(self, text: str) -> dict:
        """A typed command: skips speech-to-text and the refiner."""
        run = self._require_on()
        text = text.strip()
        if not text:
            raise VoiceError("Type a command first.")
        record = self._new_record("typed")
        record["heard"] = text
        self._capture_context(record)
        self._update(record)
        self._route(record, run)
        return {"ok": True} if self.practice else self._public(record)

    def undo(self) -> None:
        run = self._require_on()
        record = self._new_record("button")
        record["heard"] = "undo"
        self._update(record)
        self._route(record, run)

    def reset_conversation(self) -> None:
        """Start fresh before the next command (a running edit finishes first)."""
        self._require_on()
        with self._lock:
            self._reset_pending = True
            self._conversation_since = self.clock()
        self._status("Started a new conversation", "done", revert=True)
        self._publish_state()

    def picture(self, command_id: object, number: object) -> bytes | None:
        """The PNG that was sent for pointing word `number` of command `command_id`, or None once it is gone.

        It is gone when twenty newer pictures have been sent since, when its command has fallen off the list of recent
        commands, or when this service has been replaced (the control center holds the only copy, in memory). Only a
        text id and a whole number can find one.
        """
        if not isinstance(command_id, str) or type(number) is not int:
            return None
        return self._sent_pictures.get(command_id, number)

    # --- records ------------------------------------------------------------------------------
    def _new_record(self, source: str) -> dict:
        number = next(self._numbers)
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(self.clock()))
        record = {  # every key exists from the start, so other threads can read it while it changes
            "id": f"{stamp}-{number}",
            "source": source,
            "created": self.clock(),
            "stage": "queued",
            "heard": "",
            "words": [],
            "refined": "",  # the short title shown everywhere
            "prompt": "",  # what the editor was asked: a detailed brief for builds
            "kind": "",
            "route": None,  # "laya_ignore" | "laya_direct" | "fast_ignore" | "fast_direct" | "llm"
            "route_reason": None,
            "laya": None,  # calibrated System 1 verdict when Laya classified this command
            "fallback": False,
            "focus": None,
            "names": [],
            "tools": [],
            "reply": "",
            "error": None,
            "undo_step": None,
            "model": None,  # the model that did the edit, as the brain reports it
            "provider": None,  # the API provider it ran on, if any
            "effort": None,
            "audio": None,
            "speech_device": "",
            "refine_error": None,
            "refiner_reply": None,
            "gaze": None,  # what the pointing words referred to, when gaze was asked
            "timings": {},
            "_gaze_note": "",  # shown beside the status when gaze didn't help
            "_gaze_view": None,
            "_look": None,  # the gaze for this clip while the command waits its turn; never saved (see _keep_look)
            "_cast": None,  # in VR, the same: the samples Unity cast into the scene during this clip
            "_notice": None,  # the host's extra line, asked for once when the command starts, for both brains
            "_laya": None,  # live LayaVerdict cached between Tier-0 and Tier-1, never serialized
            "_command": None,  # the command as the host understood it, when it needs neither gaze nor the refiner
            "_t0": 0.0,
            "_t1": 0.0,
            "_stop": False,
        }
        if self.practice:
            return record
        with self._lock:
            if len(self.recent) == self.recent.maxlen:  # this one pushes the oldest off the list, and its pictures go too
                self._sent_pictures.drop(self.recent[0]["id"])
            self.recent.append(record)
        return record

    @staticmethod
    def _copy(record: dict) -> dict:
        copy = {k: v for k, v in list(record.items()) if not k.startswith("_")}
        for key in ("timings", "tools", "words"):
            copy[key] = type(record[key])(record[key])
        return copy

    def _public(self, record: dict) -> dict:
        public = self._copy(record)
        public["objects"] = len(public.pop("names") or [])
        return public

    def _record_dir(self, record: dict) -> Path:
        return self.logs_dir / "commands" / record["id"]

    def _update(self, record: dict) -> None:
        if not self.practice:
            self.bus.publish("voice.command", self._public(record))

    def _save(self, record: dict) -> None:
        if self.practice:
            return
        try:
            folder = self._record_dir(record)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "record.json").write_text(json.dumps(self._copy(record), indent=2))
        except OSError as exc:  # a full disk mustn't stop voice
            print(f"GazeVoice: couldn't save command {record['id']}: {exc}", file=sys.stderr)

    def _capture_context(self, record: dict) -> None:
        """What was in focus when the command was spoken (selection now; gaze later)."""
        if self.practice:
            return
        if self.host == "unity" and record["source"] == "voice" and self._gaze is not None and self.gaze_mode != "off":
            view = self._bridge_call({"cmd": "gaze_view"})
            record["_gaze_view"] = view.get("viewport_id") if view and view.get("ok") else None
        selection = self._bridge_call({"cmd": "selection"})
        if selection and selection.get("ok"):
            record["focus"] = {k: selection.get(k) for k in ("active", "selected", "mode")}
            if "selected_ids" in selection:
                record["focus"]["selected_ids"] = selection["selected_ids"]
        names = self._bridge_call({"cmd": "scene_names"})
        if names and names.get("ok"):
            record["names"] = list(names.get("names") or [])

    def _finish(self, record: dict, stage: str) -> None:
        if self.practice:
            record.clear()
            return
        record["stage"] = stage
        record["_look"] = record["_cast"] = None
        record["_notice"] = None
        record["_laya"] = None
        record["timings"]["total"] = round(self.clock() - record["created"], 2)
        self._save(record)
        self._update(record)

    def _done(self, record: dict, line: str, state: str = "done") -> None:
        self._status(line, state, revert=True)
        self._finish(record, "done")

    def _editor_notice(self) -> str | None:
        """The host's extra line for the editing AI. If it can't be had, the command goes without it."""
        notice = self.factories.editor_notice
        if notice is None:
            return None
        try:
            return notice()
        except Exception as exc:  # noqa: BLE001 - a line that can't be had must not cost the command
            print(f"GazeVoice: couldn't add the host's note to the command: {exc!r}", file=sys.stderr)
            return None

    def _fail(self, record: dict, message: str) -> None:
        if self.practice:
            # Worker errors can include part of a request. Never echo one to the HUD.
            self._practice_feedback = "Couldn't process that input. Check the microphone or try typing."
            self._status(self._practice_feedback, "error", revert=True)
            self._finish(record, "failed")
            return
        record["error"] = message
        self._status(f"✗ {message}", "error", revert=True)
        self._finish(record, "failed")

    def _ignore_silently(self, record: dict, *, drop_from_recent: bool = False) -> None:
        """Discard ambient/non-command speech without flashing an error banner on the host HUD."""
        record["kind"] = "ignore"
        record["reply"] = "Ignored (not a command)."
        if drop_from_recent:
            with self._lock:
                try:
                    self.recent.remove(record)
                except ValueError:
                    pass
        self._finish(record, "ignored")
        with self._lock:
            restore = self._edit_stage is None and not self._listening
        if restore:
            self._status(self._idle_hint(), "idle")

    def _stopped(self, record: dict, reply: str, run: _Run) -> None:
        pushed = self._push_undo(record, run, " (stopped)") if self.host == "unity" or changes_scene(record["tools"]) else False
        if pushed:
            reply = f"{reply} Undo takes back what it changed so far."
            self._status("■ Stopped · undo takes back what it changed so far", "done", revert=True)
        record["reply"] = reply
        self._finish(record, "stopped")

    def _push_undo(self, record: dict, run: _Run, suffix: str = "") -> bool:
        """One undo step for this command, if the scene changed since it began."""
        request = {"cmd": "undo_push", "message": undo_name(record["refined"], suffix), "only_if_changed": True}
        reply = self._host_op(request, run)
        record["undo_step"] = bool(reply and reply.get("ok") and reply.get("pushed", True))
        return record["undo_step"]

    # --- the loops --------------------------------------------------------------------------------
    def _vad_loop(self, run: _Run) -> None:
        """Continuously watch the mic ring buffer for natural speech turns (hands-free mode)."""
        config = PRACTICE_VAD if self.practice else UNITY_VAD if self.host == "unity" else None
        segmenter = SpeechSegmenter(config)
        mic = self._mic
        cursor = mic.buffer.latest_time if mic is not None else 0.0
        if config is not None and mic is not None:
            # Use the second already collected while loading the models. The
            # first command can start as soon as the dashboard reports Ready.
            segmenter.prime(mic.buffer.capture(cursor - 1.0, cursor))
        while not run.stop.is_set():
            try:
                if self._muted or not self.host_connected:
                    for _ in segmenter.reset():
                        with self._lock:
                            if self._vad_active:
                                self._listening = False
                                self._vad_active = False
                        self._publish_state()
                    mic = self._mic
                    if mic is not None:
                        cursor = max(cursor, mic.buffer.latest_time)
                    run.stop.wait(0.05)
                    continue
                mic = self._mic
                if mic is None or not mic.alive:
                    if not self._ensure_mic(run):
                        run.stop.wait(0.5)
                        continue
                    segmenter.reset()
                    mic = self._mic
                    cursor = mic.buffer.latest_time if mic is not None else 0.0
                    run.stop.wait(0.05)
                    continue
                chunks = mic.buffer.read_since(cursor)
                for end_time, pcm in chunks:
                    if end_time <= cursor:
                        continue
                    cursor = end_time
                    busy = self._edit_stage is not None
                    for ev in segmenter.feed(pcm, end_time, busy=busy):
                        if isinstance(ev, SpeechStart):
                            with self._lock:
                                if self._listening:
                                    continue
                                self._listening = True
                                self._vad_active = True
                                self._down_t = ev.t0
                                editing = self._edit_stage is not None
                            self._publish_state()
                            self._refresh_pictures()
                            if not editing:
                                self._status("● Listening…", "listening")
                        elif isinstance(ev, SpeechCancel):
                            with self._lock:
                                if not self._vad_active:
                                    continue
                                self._listening = False
                                self._vad_active = False
                                editing = self._edit_stage is not None
                            self._publish_state()
                            if not editing:
                                self._status(self._idle_hint(), "idle")
                        elif isinstance(ev, SpeechEnd):
                            with self._lock:
                                self._listening = False
                                self._vad_active = False
                                self._clips_coming += 1
                            self._publish_state()
                            record = self._new_record("voice")
                            record["_t0"], record["_t1"] = ev.t0, ev.t1
                            record["_auto"] = True
                            self._capture_context(record)
                            run.audio_q.put(record)
            except Exception as exc:  # noqa: BLE001 - a bad audio chunk must not stop hands-free listening
                print(f"GazeVoice: VAD loop error: {exc!r}", file=sys.stderr)
                run.stop.wait(0.1)
                continue
            run.stop.wait(0.025)

    def _poll_loop(self, run: _Run) -> None:
        ack, boot = 0, None
        while not run.stop.is_set():
            try:
                ack, boot = self._poll_once(run, ack, boot)
                if self._listening and not self._vad_active and self.clock() - self._down_t > MAX_HOLD:
                    self.ptt("cancel", reason="too_long")
            except Exception as exc:  # noqa: BLE001 - host events only reach us through this loop
                print(f"GazeVoice: polling {self.host_label} failed: {exc!r}", file=sys.stderr)
                run.stop.wait(0.5)
                continue
            run.stop.wait(POLL_SECONDS)
        self._take_marker_away(ack, boot)

    def _poll_request(self) -> dict:
        request = {"cmd": "poll"}
        if self.host == "unity":
            request["gaze_mode"], request["gaze_source"] = self.gaze_mode, self.gaze_source
            request["gaze_live"] = self.gaze_mode != "off" and (
                self._uses_unity_cast() or (self._gaze is not None and bool(self._gaze.alive))
            )
            request["vr"] = self.vr
            request["listening"] = self._listening
            request["hands_free"] = self.hands_free
            request["desktop_overlay"] = bool(self._desktop_overlay is not None and self._desktop_overlay.alive)
        return request

    def _poll_once(self, run: _Run, ack: int, boot: str | None) -> tuple[int, str | None]:
        bridge = self._bridge
        if bridge is None:
            return ack, boot
        request = dict(self._poll_request(), ack=ack, boot=boot)
        self._update_desktop_overlay()
        news = self._marker_news()
        if news is not _NO_NEWS:  # the marker rides on this poll: there is no other request or thread for it
            request["marker"] = None if news is None else list(news)
            self._marker_told = _UNKNOWN  # until a reply says it arrived
            self._marker_shown = self._marker_shown or news is not None
        try:
            reply = bridge.request(request)
        except TimeoutError:  # host is busy; its events wait for the next poll
            return ack, boot
        except (OSError, ValueError):
            self._set_connected(False)
            run.stop.wait(1.0)
            return ack, boot
        self._set_connected(True)
        if news is not _NO_NEWS and reply.get("ok"):
            self._marker_told, self._marker_shown = news, news is not None
        if reply.get("boot") != boot:  # Blender restarted: its events count from 1 again
            ack, boot = 0, reply.get("boot")
            if news is _NO_NEWS:
                self._marker_told = _UNKNOWN  # and the new one has never heard of the marker
        for event in reply.get("events") or []:
            seq = event.get("seq")
            if isinstance(seq, int):
                if seq <= ack:
                    continue
                ack = seq
            if event.get("type") == "ptt":
                self.ptt(event.get("state", ""), event.get("t"))
            elif event.get("type") == "toggle":
                self.ptt("up" if self._listening else "down", event.get("t"), via="toggle")
            elif event.get("type") == "gaze_choice" and self.host == "unity":
                with self._lock:
                    choice = self._choice
                    number = event.get("number")
                    if (choice is not None and event.get("viewport_id") == getattr(self, "_ground_view", None)
                            and type(number) is int and 1 <= number <= len(choice.names)):
                        choice.number = number
                        choice.answered.set()
            elif event.get("type") == "pointer":
                self._pointer(event)
        self._find_blender()  # after the events, so that the talk key never waits for it
        return ack, boot

    # --- the live gaze marker ---------------------------------------------------------------------
    def _overlay_loop(self, run: _Run) -> None:
        """Drive the whole-screen desktop overlay independently of Unity bridge polling."""
        while not run.stop.is_set():
            overlay = self._desktop_overlay
            if overlay is None or not overlay.alive:
                return
            self._update_desktop_overlay()
            run.stop.wait(OVERLAY_TICK_SECONDS)

    def _update_desktop_overlay(self) -> None:
        """Keep the whole-screen click-through liquid-glass reticle aligned with live camera gaze."""
        overlay = self._desktop_overlay
        if overlay is None or not overlay.alive:
            return
        try:
            with self._overlay_lock:
                gaze = self._marker_gaze()
                if gaze is None or self.gaze_mode == "off":
                    if self._overlay_shown:
                        overlay.hide()
                        self._overlay_shown = False
                    return
                screen = gaze.screen
                now = self.clock()
                good = [s for s in gaze.track.between(now - OVERLAY_WINDOW, now) if s.confidence >= 0.5]
                min_needed = 1 if self._overlay_shown else OVERLAY_MIN_SAMPLES
                if len(good) >= min_needed:
                    mu = sorted(s.u for s in good)[len(good) // 2]
                    mv = sorted(s.v for s in good)[len(good) // 2]
                    sx = screen.left + min(1.0, max(0.0, mu)) * screen.width
                    sy = screen.top + min(1.0, max(0.0, mv)) * screen.height
                    rad = max(24.0, min(72.0, min(screen.width, screen.height) * min(getattr(gaze, "radius", (0.1, 0.1))) * 0.45))
                    self._overlay_last_good_at = now
                    self._overlay_shown = True
                    overlay.update(sx, sy, radius=rad, listening=bool(self._listening))
                elif self._overlay_shown and (now - self._overlay_last_good_at) >= OVERLAY_HOLD_SECONDS:
                    overlay.hide()
                    self._overlay_shown = False
        except Exception:  # noqa: BLE001 - overlay never breaks polling
            pass

    def _marker_gaze(self):
        """The gaze part the marker follows: the camera's, while it is alive and gaze isn't off. The mouse has none."""
        gaze = self._gaze
        try:
            screen = getattr(gaze, "screen", None)  # a part with a screen is the camera; the mouse has none
            if gaze is not None and self.gaze_mode != "off" and screen is not None and gaze.alive:
                return gaze
        except Exception:  # noqa: BLE001 - a marker is not worth a stopped poll loop
            pass
        return None

    def _marker_news(self):
        """What the next poll says about the marker: a (u, v), None to take it away, or _NO_NEWS.

        None is said once, not on every poll, and only if there is a marker to take away or this is the first poll of
        a camera run (so that nothing stale is left from an earlier one). Nothing here may raise: this runs in the
        loop that carries the talk key.
        """
        gaze = self._marker_gaze()
        point = None
        if gaze is not None:
            try:
                point = self._marker_point(gaze)
            except Exception:  # noqa: BLE001
                point = None
        elif not self._marker_shown:
            return _NO_NEWS
        return _NO_NEWS if point == self._marker_told else point

    def _marker_point(self, gaze) -> tuple[float, float] | None:
        """Where the eyes are on Blender's viewport, or None: not looking, or Blender isn't known to be on screen."""
        screen, view = gaze.screen, self._marker_view
        stale = time.monotonic() - self._marker_view_at >= 2 * MARKER_PLACE_SECONDS
        if view is None or stale or not screen.holds(view):
            return None
        point = marker_point(gaze.track, self.clock(), screen, view)
        return None if point is None else (round(point[0], 4), round(point[1], 4))

    def _find_blender(self) -> None:
        """Ask where Blender's viewport is on the screen, for the marker: at most every `MARKER_PLACE_SECONDS`, and
        only while someone is looking. It asks Blender and macOS, so it has a short deadline, and if either fails the
        last answer is kept, and used until it is twice `MARKER_PLACE_SECONDS` old. It runs after the poll was
        answered, so a Blender that isn't answering isn't asked as well."""
        try:
            gaze = self._marker_gaze()
            if gaze is None or time.monotonic() - self._marker_placed_at < MARKER_PLACE_SECONDS:
                return
            latest = gaze.track.latest_time
            if latest is None or self.clock() - latest > MARKER_WINDOW:
                return  # no one is looking, so there is nothing to place
            self._marker_placed_at = asked = time.monotonic()
            reply = self._bridge_call({"cmd": "gaze_view"}, timeout=MARKER_ASK_SECONDS)
            view = self._view_area(reply)
            if view is not None:  # a question that failed or ran late leaves the last answer standing, until it is too old
                self._marker_view, self._marker_view_at = view, asked
        except Exception:  # noqa: BLE001 - see _marker_news
            pass

    def _take_marker_away(self, ack: int, boot: str | None) -> None:
        """Voice is stopping and nothing will be left to clear the marker, so say so once. A poll like the others, so
        it drops no key presses."""
        if self._marker_shown or self.practice:
            # End Unity's in-memory practice gaze window immediately, including head gaze without a marker.
            self._bridge_call({"cmd": "poll", "ack": ack, "boot": boot, "marker": None,
                               "gaze_mode": "off", "gaze_live": False}, timeout=MARKER_STOP_SECONDS)
            self._marker_shown = False

    def _pointer(self, event: dict) -> None:
        """The mouse stands in for gaze. An odd event is skipped: this runs inside the poll loop."""
        gaze = self._gaze
        if not isinstance(gaze, PointerTracker):
            return
        try:
            t, u, v = (float(event[key]) for key in ("t", "u", "v"))
        except (KeyError, TypeError, ValueError, OverflowError):
            return
        if math.isfinite(t) and math.isfinite(u) and math.isfinite(v):
            view = event.get("viewport_id")
            gaze.feed(u, v, t, view if isinstance(view, str) else None)

    def _stt_loop(self, run: _Run) -> None:
        while True:
            record = run.audio_q.get()
            if record is None or run.stop.is_set():
                return
            with self._lock:
                self._stt_busy = self._run is run
            self._publish_state()
            try:
                self._transcribe(record, run)
            except Exception as exc:  # noqa: BLE001 - one bad command mustn't stop voice
                self._fail(record, f"Unexpected error: {exc}")
            finally:
                with self._lock:
                    if self._run is run:
                        self._stt_busy = False
                        self._clips_coming -= 1
                self._publish_state()

    def _transcribe(self, record: dict, run: _Run) -> None:
        mic = self._mic
        if mic is None:
            self._fail(record, "The microphone isn't running.")
            return
        t0, t1 = record["_t0"], record["_t1"]
        deadline = time.monotonic() + 1.0
        while mic.buffer.latest_time < t1 + TAIL and time.monotonic() < deadline:
            time.sleep(0.02)
        pcm = mic.buffer.capture(t0 - PREROLL, t1 + TAIL)
        if not pcm:
            self._fail(record, "No audio arrived from the microphone.")
            return
        if is_digital_silence(pcm):
            self._fail(record, SILENCE_HELP)
            return
        auto = bool(record.get("_auto"))
        if self.practice:
            audio = pcm
        else:
            audio = write_wav(self._record_dir(record) / "audio.wav", pcm)
            record["audio"] = str(audio)
        record["stage"] = "transcribing"
        self._update(record)
        if not (auto and self._edit_stage is not None):
            self._status("Transcribing…", "working")
        stt = self._speech(record, run)
        if stt is None:
            return
        prompt = None
        if self.engine in ("whisper", "faster-whisper"):
            prompt = PRACTICE_VOCABULARY if self.practice else vocabulary_prompt(
                record["names"], self.host, language=self.language
            )
        lang_arg = self.language if self.language in ("en", "zh") else None
        began = time.monotonic()
        try:
            if lang_arg is not None:
                result = stt.transcribe(audio, prompt=prompt, language=lang_arg)
            else:
                result = stt.transcribe(audio, prompt=prompt)
        except SpeechError as exc:
            self._fail(record, str(exc))
            return
        if self.practice:
            record["heard"] = (result.get("text") or "").strip()
            record["words"] = result.get("words") or []
            self._route(record, run)
            return
        record["timings"]["stt"] = round(time.monotonic() - began, 2)
        record["speech_device"] = getattr(stt, "device", "")
        record["heard"] = (result.get("text") or "").strip()
        record["words"] = result.get("words") or []
        if not record["heard"]:
            if auto:
                self._ignore_silently(record, drop_from_recent=True)
                return
            self._fail(record, "Didn't catch that. Hold the key while you speak.")
            return
        meta = meta_command(record["heard"], vr=self.vr)
        with self._lock:
            in_choice = self._choice is not None and choice_number(record["heard"]) is not None
        if not meta and not in_choice:
            if self.fast_router:
                route_began = time.monotonic()
                verdict = None
                pre_gate = classify_utterance(
                    record["heard"],
                    scene_names=record["names"],
                    hands_free=auto,
                    deterministic_only=True,
                )
                if pre_gate.tier == "ignore" or (self.host == "unity" and pre_gate.reason == "domain_signal"):
                    # No neural round trip when speech is clearly about the scene.
                    # The planner still has to resolve the entire request against fresh gaze.
                    gate = pre_gate
                else:
                    router = self._router
                    if router is not None and getattr(router, "alive", False):
                        verdict = router.classify(
                            record["heard"],
                            scene_objects=record["names"],
                            hands_free=auto,
                        )
                        if verdict is not None:
                            record["_laya"] = verdict
                            record["laya"] = verdict.to_dict()
                    gate = classify_utterance(
                        record["heard"],
                        scene_names=record["names"],
                        hands_free=auto,
                        laya_verdict=verdict,
                    )
                record["timings"]["route"] = round(time.monotonic() - route_began, 3)
                if gate.tier == "ignore":
                    record["route"] = "laya_ignore" if verdict is not None and gate.reason == "laya_ignore" else "fast_ignore"
                    record["route_reason"] = gate.reason
                    if auto:
                        self._ignore_silently(record)
                        return
                    record["kind"] = "ignore"
                    record["reply"] = f"That didn't sound like a {self.host_label} command, so nothing changed."
                    self._done(record, record["reply"])
                    return
            elif auto and is_ambient_noise(record["heard"]):
                self._ignore_silently(record)
                return
        if not (auto and self._edit_stage is not None):
            self._status(f"Heard: {record['heard']}", "working")
        self._update(record)
        self._route(record, run)

    def _speech(self, record: dict, run: _Run):
        """The speech worker, restarted if it died (it holds the model, so this takes a few seconds)."""
        stt = self._stt
        if stt is not None and stt.alive:
            return stt
        self._status("Restarting speech-to-text…", "working")
        try:
            fresh = self.factories.stt()
            fresh.start()
        except Exception as exc:  # noqa: BLE001 - reported on the command
            self._fail(record, f"Speech-to-text stopped and couldn't restart: {exc}")
            return None
        with self._lock:
            current = not run.stop.is_set()
            old = self._stt
            if current:
                self._stt = fresh
        if not current:
            _end(fresh)
            self._fail(record, "Voice is turning off.")
            return None
        if old is not None and old is not fresh:
            _end(old)
        return fresh

    def _practice_destination(self, record: dict) -> list[float] | None:
        """Use only a floor hit near the spoken destination or the current typed request."""
        words = pointing_words(record["words"], record["_t0"] - PREROLL)
        at = record["_t1"] or record["created"]
        word = words[-1] if words else PointingWord("there", at, at)
        reply = self._bridge_call({"cmd": "vr_gaze" if self.vr else "gaze_cast",
                                   "t0": word.start - BEFORE_WORD, "t1": word.end + AFTER_WORD})
        if not reply or not reply.get("ok"):
            return None
        hit = ground_cast([word], reply.get("samples") or [])
        return next((list(m.point) for m in hit.misses if m.point is not None), None)

    def _route(self, record: dict, run: _Run) -> None:
        if self.practice:
            # Only a validated movement can cross into the execution queue. No
            # transcripts, word timestamps, scene context, or command history.
            request = practice_request(record["heard"])
            if request == "walk there":
                point = self._practice_destination(record)
                if point is not None:
                    record["_move"] = {"position": point}
                else:
                    record["_missed_floor"] = True
            else:
                decision = plan_direct_unity_action(request, None)
                if decision.reason in ("direct:walk_dir", "direct:walk_turn"):
                    record["_move"] = decision.steps[0].arguments
            record["heard"], record["words"] = "", []
            run.edit_q.put(record)
            return
        meta = meta_command(record["heard"], vr=self.vr)
        if meta == "stop":
            self._meta("stop", record, run)
            return
        if meta:  # undo and redo wait their turn behind the commands before them
            record["kind"] = record["refined"] = meta
        elif self._answer_choice(record):  # a number only means something while numbers are on screen
            return
        else:
            self._keep_look(record)
        record["stage"] = "queued"
        self._update(record)
        run.edit_q.put(record)

    def _keep_look(self, record: dict) -> None:
        """Copy where the person looked during this clip, before the command waits its turn.

        Edits can run for minutes, so the track may have moved on by the time this command reaches the edit thread.
        The copy goes in a key that starts with an underscore, so it is never saved or shown, and it is dropped as soon
        as the command is over. Gaze never stops voice: with no copy, the command just has no gaze.
        """
        if self._uses_unity_cast():
            self._keep_cast(record)
            return
        gaze = self._gaze
        clip_start = record["_t0"] - PREROLL  # the clip _transcribe cut starts here
        if gaze is None or not pointing_words(record["words"], clip_start):
            return
        try:
            look = gaze.track.copy_between(clip_start - BEFORE_WORD, record["_t1"] + TAIL + AFTER_WORD)
            if self.host == "unity" and isinstance(gaze, PointerTracker):
                scoped = GazeTrack()
                for sample in look.between(clip_start - BEFORE_WORD, record["_t1"] + TAIL + AFTER_WORD):
                    if record["_gaze_view"] and sample.viewport_id == record["_gaze_view"]:
                        scoped.add(sample)
                look = scoped
            record["_look"] = look
        except Exception as exc:  # noqa: BLE001
            print(f"GazeVoice: gaze failed: {exc!r}", file=sys.stderr)

    def _keep_cast(self, record: dict) -> None:
        """In VR or Unity Z-axis head gaze, Unity keeps what the ray hit for a couple of minutes: copy this clip's part."""
        clip_start = record["_t0"] - PREROLL
        if self.gaze_mode == "off" or not pointing_words(record["words"], clip_start):
            return
        cmd = "vr_gaze" if self.vr else "gaze_cast"
        reply = self._bridge_call({"cmd": cmd, "t0": clip_start - BEFORE_WORD,
                                   "t1": record["_t1"] + TAIL + AFTER_WORD})
        samples = reply.get("samples") if reply and reply.get("ok") else None
        record["_cast"] = samples if isinstance(samples, list) else None

    def _answer_choice(self, record: dict) -> bool:
        """Give a spoken number to the command waiting for one. False when none is waiting: it's an ordinary command."""
        number = choice_number(record["heard"])
        if number is None:
            return False
        with self._lock:
            choice = self._choice
            if choice is None or choice.answered.is_set():
                return False
            count = len(choice.names)
            picked = 1 <= number <= count
            record["refined"] = f"Number {number}"
            record["reply"] = f"Picked {choice.names[number - 1]}." if picked else f"Say a number from 1 to {count}."
            if picked:
                choice.number = number
                choice.answered.set()
        if not picked:  # numbers stay on screen until the wait runs out
            self._status(record["reply"], "working")
        self._finish(record, "done")
        return True

    def _end_choice(self) -> None:
        """Stop waiting for a number: whoever is waiting goes on without one."""
        with self._lock:
            choice = self._choice
        if choice is not None:
            choice.answered.set()

    def _interrupt_current(self, skip: dict | None = None) -> dict | None:
        """Stop the command being understood or edited. Returns it, or None if nothing was running."""
        with self._lock:
            current = self._current
        if current is None or current is skip:
            return None
        current["_stop"] = True
        self._end_choice()  # after _stop is set, so a command about to ask sees it
        for session in (self._refiner, self._editor):
            if session is not None:
                session.interrupt()
        return current

    def _meta(self, kind: str, record: dict, run: _Run) -> None:
        record["kind"] = record["refined"] = kind
        if kind in ("undo", "redo") and in_play_mode(self._editor_notice()):
            # Undo in Play mode can scramble the undo history once Play ends, so nothing is undone or redone.
            record["reply"] = TRAINING_RUNNING
            self._fail(record, TRAINING_RUNNING)
            return
        if kind == "stop":
            queued = self._drain(run.edit_q, keep_marker=True)
            running = self._interrupt_current(skip=record)
            for waiting in queued:
                self._stopped(waiting, "Stopped before it started.", run)
            stopped = running is not None or bool(queued)
            if self.host == "unity":
                walk_reply = self._bridge_call({"cmd": "walk_stop"})
                if walk_reply and walk_reply.get("stopped"):
                    stopped = True
            if not stopped and stops_training(record["heard"], self._editor_notice()):
                self._send_on(record, run, STOP_TRAINING)  # nothing to cancel, and a run is going: "stop it" means that
                return
            if not stopped and record.get("_auto"):
                self._ignore_silently(record)
                return
            record["reply"] = "Stopped." if stopped else "Nothing was running."
            self._done(record, "■ Stopped" if stopped else record["reply"])
            return
        reply = self._host_op({"cmd": kind}, run)
        if reply and reply.get("ok"):
            record["reply"] = "Undid the last change." if kind == "undo" else "Redid the change."
            self._done(record, "↶ Undid the last change" if kind == "undo" else "↷ Redid the change")
        elif reply and reply.get("error") == "busy":
            self._fail(record, f"{self.host_label} is busy. Finish what you're doing, then say {kind} again.")
        else:
            self._fail(record, f"{self.host_label} couldn't {kind}.")

    def _send_on(self, record: dict, run: _Run, command: str) -> None:
        """Queue this utterance as `command`, which goes to the editing AI as it is."""
        record["kind"] = "command"
        record["_command"] = command
        record["stage"] = "queued"
        self._update(record)
        run.edit_q.put(record)

    def _edit_loop(self, run: _Run) -> None:
        while True:
            record = run.edit_q.get()
            if record is None or run.stop.is_set():
                return
            self._apply_reset()
            with self._lock:
                if self._run is run:
                    self._current = record
            try:
                self._edit(record, run)
            except Exception as exc:  # noqa: BLE001 - one bad command mustn't stop voice
                self._fail(record, f"Unexpected error: {exc}")
            finally:
                with self._lock:
                    if self._run is run:
                        self._edit_stage = None
                        self._current = None
                self._publish_state()

    def _apply_reset(self) -> None:
        with self._lock:
            pending, self._reset_pending = self._reset_pending, False
            sessions = [self._refiner, self._editor] if pending else []
            if pending:
                self._refiner = self._editor = None
        for session in sessions:
            if session is not None:
                _end(session)

    def _stage(self, stage: str, record: dict) -> None:
        with self._lock:
            self._edit_stage = stage
        record["stage"] = stage
        self._update(record)
        self._publish_state()

    def _session(self, name: str, factory: Callable[[], Any], run: _Run):
        session = getattr(self, name)
        if session is not None and session.alive:
            return session
        if run.stop.is_set():
            raise BrainError("Voice is turning off.")
        fresh = factory()
        try:
            fresh.start()  # a restart skips the warm-up: the next command does the talking
        except Exception:
            _end(fresh)
            raise
        with self._lock:
            current = not run.stop.is_set()
            old = getattr(self, name)
            if current:
                setattr(self, name, fresh)
        if not current:
            _end(fresh)
            raise BrainError("Voice is turning off.")
        if old is not None and old is not fresh:
            _end(old)
        return fresh

    def _discard(self, name: str, session) -> None:
        """A session whose turn failed may still answer later; it never gets another command."""
        with self._lock:
            if getattr(self, name) is session:
                setattr(self, name, None)
        _end(session)

    # --- gaze ---------------------------------------------------------------------------------------
    @staticmethod
    def _gaze_hint(record: dict) -> str:
        return f" · {record['_gaze_note']}" if record["_gaze_note"] else ""

    def _gaze_call(self, request: dict) -> dict | None:
        if self.host == "unity":
            request = {**request, "viewport_id": getattr(self, "_ground_view", None)}
        return self._bridge_call(request)

    def _view_area(self, reply: dict | None) -> Area | None:
        if self.host == "unity":
            return area_from(reply.get("screen_area")) if reply and reply.get("ok") else None
        return viewport_area(reply, self.factories.window_frame)

    def _refresh_ground_view(self) -> str | None:
        fresh = self._bridge_call({"cmd": "gaze_view"})
        if fresh and fresh.get("ok") and fresh.get("viewport_id"):
            self._ground_view = fresh["viewport_id"]
            return self._ground_view
        return None

    def _pick(self, points: list[list[float]]) -> list | None:
        """What is under each point of the viewport, or None when Blender couldn't say."""
        is_cam = self.host == "unity" and getattr(self._gaze, "screen", None) is not None
        req = {"cmd": "gaze_pick", "points": points}
        if is_cam:
            req["allow_revision_drift"] = True
        reply = self._gaze_call(req)
        if is_cam and reply and reply.get("error") == "stale_viewport":
            if self._refresh_ground_view():
                reply = self._gaze_call(req)
        hits = reply.get("hits") if reply and reply.get("ok") else None
        return hits if isinstance(hits, list) else None

    def _place(self, u: float, v: float) -> dict | None:
        """Ask the active editor for the forward work-plane intersection at a fixation."""
        is_cam = self.host == "unity" and getattr(self._gaze, "screen", None) is not None
        req = {"cmd": "gaze_ground", "point": [u, v]}
        if is_cam:
            req["allow_revision_drift"] = True
        reply = self._gaze_call(req)
        if is_cam and reply and reply.get("error") == "stale_viewport":
            if self._refresh_ground_view():
                reply = self._gaze_call(req)
        return reply if reply and reply.get("ok") else None

    def _piece(self, candidate) -> dict | None:
        """Which part of the model the best guess is, or None when Blender couldn't say."""
        if len(candidate.point) != 3:
            return None
        reply = self._gaze_call({"cmd": "gaze_piece", "uid": candidate.uid, "point": candidate.point})
        if not reply or not reply.get("ok"):
            return None
        return {k: v for k, v in reply.items() if k != "ok"}

    @staticmethod
    def _needs_unavailable_object(record: dict) -> bool:
        """Whether a refined command uses a demonstrative as an existing-object target without one in focus."""
        focus = record.get("focus") or {}
        gaze = focus.get("gaze") or {}
        if focus.get("selected") or gaze.get("targets"):
            return False
        command = record.get("prompt") or record.get("refined") or ""
        reference = _UNRESOLVED_OBJECT.search(command)
        if not reference:
            zh_ref = _ZH_UNRESOLVED_OBJECT.search(command)
            if not zh_ref:
                return False
            return not any(m.end() <= zh_ref.start() for m in _ZH_CREATE_THING.finditer(command))
        # "Make a cube and put it there" refers to the newly-created cube, not a missing focus object.
        if reference.group("pronoun").casefold() in {"it", "them"}:
            return not any(match.end() <= reference.start() for match in _CREATE_THING.finditer(command))
        return True

    def _calibration_drawing(self) -> bool:
        """Whether gaze's Test may be drawing on the viewport: what it draws there isn't voice's to cover or clear."""
        return self.overlay is not None and self.overlay.holder == "gaze"

    def _hide_gaze(self) -> None:
        """Take everything gaze drew (the dot, the ring and the numbers) off the viewport."""
        if not self._calibration_drawing():
            self._bridge_call({"cmd": "gaze_show", "dot": None, "ring": None, "marks": []})

    def _ask_which(self, record: dict, grounding: Grounding, run: _Run) -> Candidate | None:
        """Number the first target's guesses in the viewport and wait for the person to say which one.

        Returns the guess they picked. Returns None when they didn't: nothing said within `choice_seconds`, "stop",
        voice turning off, a Calibrate or Test using the viewport, or Blender unable to draw the numbers. The numbers
        always come down again.
        """
        candidates = grounding.targets[0].candidates[:MAX_CANDIDATES]
        marks = [{"n": n, "u": c.u, "v": c.v, "name": c.name} for n, c in enumerate(candidates, 1)]
        choice = _Choice([c.name for c in candidates])
        self._stage("refining", record)  # the command is still being understood
        with self._lock:
            self._choice = choice
        try:
            if record["_stop"] or run.stop.is_set():  # looked at after the choice is open, so a stop can't slip between
                return None
            if self._calibration_drawing():
                return None  # the numbers would go over its dot, and its next redraw would take them away
            shown = self._gaze_call({"cmd": "gaze_show", "dot": None, "ring": None, "marks": marks})
            if not (shown and shown.get("ok")):
                return None  # nobody can answer numbers they can't see
            self._status(WHICH_ONE, "working")
            self._wait_for_answer(choice)
            if choice.number is None or record["_stop"] or run.stop.is_set():
                return None
            return candidates[choice.number - 1]
        finally:
            with self._lock:
                self._choice = None
            self._hide_gaze()

    def _wait_for_answer(self, choice: _Choice) -> None:
        """Wait `choice_seconds` for a number, and past that while one may be on its way, up to `choice_limit` in all.

        A number said at the last moment is heard after the wait would have ended. By then the command has gone on
        without it, and the number would go to the brains as a new command. So the key being held, or a clip that
        hasn't been heard to the end, keeps the wait open.
        """
        began = time.monotonic()
        if choice.answered.wait(self.choice_seconds):
            return
        while self._answer_coming() and time.monotonic() - began < self.choice_limit:
            if choice.answered.wait(POLL_SECONDS):
                return

    def _answer_coming(self) -> bool:
        with self._lock:
            return self._listening or self._clips_coming > 0

    def _settle(self, record: dict, grounding: Grounding, run: _Run) -> bool:
        """Ask which one for each target that isn't clear, in order. False if one went unanswered.

        The guess the person picked moves to the front of its target, with the part of the model looked at closer.
        """
        for target in grounding.targets:
            if is_clear(target):
                continue
            picked = self._ask_which(record, Grounding("clarify", [target], grounding.radius), run)
            if picked is None:
                return False
            if target.candidates[0] is not picked:  # the first guess has been looked at already
                target.candidates.remove(picked)
                target.candidates.insert(0, picked)
                target.piece = self._piece(picked)
        grounding.status = "resolved"
        return True

    @staticmethod
    def _matches_selection(gaze: dict, focus: dict | None) -> bool | None:
        """Whether the first pointing word's best guess is selected. None when there is nothing to compare."""
        if "selected_ids" in (focus or {}) and gaze["targets"]:
            ids = focus.get("selected_ids") or []
            return gaze["targets"][0]["candidates"][0]["uid"] in ids if ids else None
        selected = (focus or {}).get("selected") or []
        if not selected or not gaze["targets"]:
            return None
        return gaze["targets"][0]["candidates"][0]["name"] in selected

    def _placed(self, gaze, look: GazeTrack) -> tuple[GazeTrack, tuple[float, float]] | None:
        """This command's gaze and its patch as shares of Blender's viewport; None when Blender can't be placed.

        Asked again for each command, because the person can move Blender at any time. The mouse needs none of this.
        """
        screen = getattr(gaze, "screen", None)
        if screen is None:
            return look, gaze.radius
        reply = self._bridge_call({"cmd": "gaze_view"}) if (self.host == "unity" and screen is not None) else self._gaze_call({"cmd": "gaze_view"})
        if self.host == "unity" and reply and reply.get("ok") and reply.get("viewport_id"):
            self._ground_view = reply["viewport_id"]
        view = self._view_area(reply)
        if self.host == "unity" and view is None:
            self._ground_view = None
        if view is None or not screen.holds(view):
            return None
        return track_on_viewport(look, screen, view), reach_on_viewport(gaze.radius, screen, view)

    def _crop_result(self, deadline: float, run: _Run, cancelled: Callable[[], bool]) -> str | None:
        """The picture Blender made, as base64, once it is ready. None on any error, or at the deadline or a stop."""
        while not cancelled():
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            reply = self._bridge_call({"cmd": "gaze_crop_result"}, timeout=max(0.2, min(BRIDGE_REPLY_SECONDS, left)))
            if not (reply and reply.get("ok")):
                return None
            if not reply.get("pending"):
                png = reply.get("png")
                return png if isinstance(png, str) and png else None
            run.stop.wait(CROP_POLL_SECONDS)
        return None

    def _picture_of(
        self, target: Target, radius: tuple[float, float], pictures, deadline: float, run: _Run,
        cancelled: Callable[[], bool], on_sent: Callable[[str], None] | None = None,
    ) -> str | None:
        """One sentence about what is inside the bubble around where the person looked, or None.

        Blender crops its viewport to the bubble's area, from memory, and hands the picture over once. It goes straight
        to the describer. It is not put in the record, the target or the bridge client. `on_sent` is told the picture
        (base64) just before the describer gets it, which is how the control center comes to hold a copy in memory for
        the dashboard (see _look_closer).
        """
        ru, rv = float(radius[0]), float(radius[1])
        u, v = target.fixation.u, target.fixation.v
        if not all(math.isfinite(x) and x > 0 for x in (ru, rv)) or not all(math.isfinite(x) for x in (u, v)):
            return None
        reach = [min(1.0, ru), min(1.0, rv)]
        started = self._bridge_call({"cmd": "gaze_crop", "u": min(1.0, max(0.0, u)), "v": min(1.0, max(0.0, v)),
                                     "radius": reach, "size": PICTURE_SIZE})
        if not (started and started.get("ok") and started.get("pending")):
            return None  # an add-on from before pictures says "unknown command", which is no picture and no error
        png = self._crop_result(deadline, run, cancelled)
        left = deadline - time.monotonic()
        if png is None or left <= 0 or cancelled():
            return None
        if on_sent is not None:
            on_sent(png)
        return clean_description(pictures.describe(png, target.word, target.candidates[0].name, timeout=left,
                                                   cancelled=cancelled))

    def _keep_picture(self, command_id: str, number: int, png_base64: str) -> bool:
        """Hold a picture that is being sent, in memory only, so the dashboard can show it. False if it isn't a PNG, or
        if its command is no longer on the list of recent commands (twenty newer ones arrived while it was being made):
        nothing would ever show it, and nothing would drop it."""
        try:
            png = base64.b64decode(png_base64, validate=True)
        except ValueError:  # not base64 at all
            return False
        with self._lock:  # one step with _new_record, which drops a command's pictures as it leaves the list
            if not any(record["id"] == command_id for record in self.recent):
                return False
            return self._sent_pictures.keep(command_id, number, png)

    def _look_closer(self, record: dict, grounding: Grounding, run: _Run, sent: list[int]) -> None:
        """For each settled target that is a big piece of mesh with no name, put a sentence from a picture in `picture`.

        All of it, the crops and the describers, shares one PICTURE_SECONDS. Nothing here can stop a command: pictures
        off, a check that hasn't passed for this Claude Code, an add-on that can't crop, an error, a describer that is
        slow or says "unclear", all leave `picture` None and the command goes on with the text it has. A stop, or voice
        turning off, ends the wait at once and kills the describer. Whether pictures may be used is only read, from
        what the picture part last found out (see Factories.pictures), so nothing about it can hold the command up.

        Each picture that goes to a describer is also held in memory, in this service, under the command and the number
        of its target, so the dashboard can show what the AI was shown (see picture()). Its number is added to `sent`.
        The record gets that number and nothing of the image.
        """
        pictures = self._pictures
        wanted = [(number, t) for number, t in enumerate(grounding.targets) if needs_picture(t)]
        if pictures is None or not wanted:
            return

        def cancelled() -> bool:
            return bool(record["_stop"] or run.stop.is_set())

        try:
            if cancelled() or not pictures.ready():
                return
        except Exception:  # noqa: BLE001 - not being able to tell is the same as not allowed
            print(NO_PICTURE, file=sys.stderr)
            return
        began = time.monotonic()
        deadline = began + PICTURE_SECONDS
        self._stage("refining", record)  # the command is still being understood
        self._status(LOOKING_CLOSER, "working")
        try:
            for number, target in wanted:
                if cancelled() or time.monotonic() >= deadline:
                    break

                def on_sent(png: str, number: int = number) -> None:
                    if self._keep_picture(record["id"], number, png):
                        sent.append(number)

                target.picture = self._picture_of(target, grounding.radius, pictures, deadline, run, cancelled, on_sent)
        except Exception:  # noqa: BLE001 - whatever went wrong, the person's command is not the place to say so
            print(NO_PICTURE, file=sys.stderr)
        finally:
            record["timings"]["picture"] = round(time.monotonic() - began, 2)

    def _ground(self, record: dict, run: _Run) -> bool:
        """Work out what the pointing words in a spoken command refer to, from where the person was looking.

        The answer goes in record["gaze"]. In "on" mode it also joins the focus the brains read, and guesses that aren't
        clear (see is_clear) are put to the person first (see _ask_which). If gaze is lost or breaks, or nobody says
        which one, the command runs with the available selection and the editor decides whether it needs a target. If Blender
        can't be found on the screen gaze was calibrated on, that is treated like lost gaze, and the status line says so.
        When gaze found nothing because nearly all the readings landed off the screen (a calibration that reads wrong),
        the status line says to calibrate again. The counts for each pointing word go in record["gaze"]["windows"].
        """
        if self._uses_unity_cast():
            return self._ground_cast(record)
        gaze = self._gaze  # there is none when gaze is off, can't start, or has no camera part yet
        if gaze is None:
            return True
        words, clip_start = record["words"], record["_t0"] - PREROLL  # the clip _transcribe cut starts here
        if not pointing_words(words, clip_start):
            return True
        self._ground_view = record.get("_gaze_view")
        if self.host == "unity" and isinstance(gaze, PointerTracker) and not self._ground_view:
            record["gaze"] = {"status": "none", "targets": [], "reason": "no_viewport"}
            record["_gaze_note"] = "No valid Scene view, using your selection"
            return True
        placed = self._placed(gaze, record["_look"] or GazeTrack())
        if self.host == "unity" and getattr(gaze, "screen", None) is not None and not self._ground_view:
            record["gaze"] = {"status": "none", "targets": [], "reason": "no_viewport"}
            record["_gaze_note"] = "No valid Scene view, using your selection"
            return True
        if placed is None:
            record["gaze"] = {"status": "none", "targets": [], "radius": [], "matched_selection": None, "asked": False,
                              "not_on_screen": True}
            record["_gaze_note"] = NOT_ON_SCREEN if self.host == "blender" else "Unity isn't on your calibrated screen, using your selection"
            return True
        look, radius = placed
        asked = settled = off_screen = False
        sent: list[int] = []  # which targets had a picture sent: the record says so, and holds nothing of the image
        try:
            grounding = ground(words, clip_start, look, radius, self._pick, self._piece, self._place,
                               prefer_empty_center=self.host == "unity")
            off_screen = not grounding.targets and mostly_off_screen(grounding.windows)
            if self.gaze_mode == "on" and grounding.status == "clarify":
                asked, settled = True, self._settle(record, grounding, run)
            if self.gaze_mode == "on" and grounding.status == "resolved":  # watching only never takes a picture
                self._look_closer(record, grounding, run, sent)
            found = grounding.to_dict()
        except Exception as exc:  # noqa: BLE001 - a dead socket or odd data from the host must not stop voice
            print(f"GazeVoice: gaze failed: {exc!r}", file=sys.stderr)
            found = {"status": "none", "targets": [], "radius": [], "error": repr(exc)}
        matched = self._matches_selection(found, record["focus"])
        if self.host == "unity":
            found["host"] = "unity"
            found["viewport_id"] = self._ground_view
        record["gaze"] = {**found, "matched_selection": matched, "asked": asked, "pictures_sent": sent}
        if matched is not None:
            with self._lock:
                self._gaze_checked += 1
                self._gaze_matched += matched
        if self.gaze_mode != "on":
            return True
        has_point = any(m.get("point") for m in found.get("misses", []))
        if not found["targets"] and not has_point:
            record["_gaze_note"] = (GAZE_OFF_SCREEN.replace("Blender", self.host_label) if off_screen else GAZE_LOST)
            return True
        if record["_stop"] or run.stop.is_set():  # "stop" was said while asking; _edit ends the command
            return True
        if asked and not settled:
            if not (record["focus"] or {}).get("selected"):
                self._fail(record, COULDNT_TELL)
                return False
            record["_gaze_note"] = NO_ANSWER
            return True
        # The brains read how long into the command each word was said, not the clock time.
        targets, misses = ([{**t, "at": t["at"] - clip_start} for t in found[key]] for key in ("targets", "misses"))
        record["focus"] = {**(record["focus"] or {}), "gaze": {**found, "targets": targets, "misses": misses}}
        return True

    def _ground_cast(self, record: dict) -> bool:
        """VR / Unity Z-axis head gaze: what the ray rested on while each pointing word was said. See ground_cast.

        Nothing is asked and no picture is taken.
        """
        clip_start = record["_t0"] - PREROLL
        words = pointing_words(record["words"], clip_start)
        if self.gaze_mode == "off" or not words:
            return True
        samples = record["_cast"]
        try:
            grounding = ground_cast(words, samples or [])
            if not self.vr:
                for miss in grounding.misses:
                    if miss.point is None and is_place_word(miss.word):
                        reply = self._bridge_call({"cmd": "gaze_ground", "point": [0.5, 0.5]})
                        pt = reply.get("point") if reply and reply.get("ok") else None
                        if isinstance(pt, (list, tuple)) and len(pt) == 3 and all(
                            isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in pt
                        ):
                            miss.point = [float(x) for x in pt]
                            miss.plane = str(reply.get("plane") or "y=0")
                            grounding.status = "resolved"
            found = grounding.to_dict()
        except Exception as exc:  # noqa: BLE001 - odd data from the host must not stop voice
            print(f"GazeVoice: gaze failed: {exc!r}", file=sys.stderr)
            found = {"status": "none", "targets": [], "radius": [], "misses": [], "error": repr(exc)}
        eyes = [sample.get("eyes") for sample in samples or [] if isinstance(sample, dict)]
        found["host"] = "unity"
        found["source"] = (
            ("eyes" if eyes and sum(map(bool, eyes)) * 2 > len(eyes) else "head")
            if self.vr
            else "center"
        )
        matched = self._matches_selection(found, record["focus"])
        record["gaze"] = {**found, "matched_selection": matched, "asked": False, "pictures_sent": []}
        if self.gaze_mode != "on":
            return True
        if not found["targets"] and not any(miss.get("point") for miss in found.get("misses", [])):
            record["_gaze_note"] = VR_GAZE_LOST if self.vr else GAZE_LOST
            return True
        targets, misses = ([{**t, "at": t["at"] - clip_start} for t in found[key]] for key in ("targets", "misses"))
        record["focus"] = {**(record["focus"] or {}), "gaze": {**found, "targets": targets, "misses": misses}}
        return True

    def _refine(self, record: dict, run: _Run):
        with self._lock:
            since = self._conversation_since
            recent = list(self.recent)
        previous = [r["refined"] for r in recent
                    if r["stage"] == "done" and r["kind"] == "command" and r["created"] >= since and r is not record]
        began = time.monotonic()
        refiner = None
        try:
            refiner = self._session("_refiner", self.factories.refiner, run)
            turn = refiner.send(refiner_message(record["heard"], record["focus"], record["names"], previous,
                                                record["_notice"], hands_free=bool(record.get("_auto"))),
                                timeout=REFINE_SECONDS)
            reply = "" if turn.is_error else turn.text
            if turn.interrupted:
                record["_stop"] = True
        except BrainError as exc:
            record["refine_error"] = str(exc)
            reply = ""
            if refiner is not None:
                self._discard("_refiner", refiner)
        record["timings"]["refine"] = round(time.monotonic() - began, 2)
        refined = parse_refined(reply, record["heard"])
        if refined.fallback and reply:
            record["refiner_reply"] = reply[:500]
        return refined

    def _execute_direct_unity(self, record: dict, decision: RouteDecision, run: _Run) -> bool:
        """Execute a Tier-1 direct Unity tool plan without invoking Refiner or Editor LLMs.

        Returns True if the command was completely handled (done or failed cleanly).
        Returns False if direct execution is unsafe or inapplicable (e.g. target prefab has no
        root Renderer, or a parented object needs world-space placement), so the caller
        transparently escalates to Tier-2 LLM with zero scene side effects.
        """
        target_uid = decision.target_uid
        target_name = decision.target_name
        target_parent: str | None = None
        needs_parent_check = any(step.kind == "move_to_point" for step in decision.steps)

        color_uid = None
        if decision.needs_target:
            if target_uid is not None:
                gaze_targets = ((record.get("focus") or {}).get("gaze") or {}).get("targets") or []
                if gaze_targets:
                    ids = [t["candidates"][0]["uid"] for t in gaze_targets]
                    if target_uid not in ids:
                        ids.append(target_uid)
                    valid = self._bridge_call({"cmd": "gaze_validate", "uids": ids})
                    if not valid or not valid.get("ok"):
                        self._fail(record, "The gaze target is gone. Point at it and speak again.")
                        return True
                    piece = gaze_targets[0].get("piece") or {}
                    path = str(piece.get("path") or "")
                    if "/" in path and not decision.use_whole_object:
                        target_parent = path.rsplit("/", 1)[0]
            elif decision.target_query:
                listed = self._bridge_call({"cmd": "tool", "name": "get_scene_objects", "arguments": {}})
                objects = listed.get("objects") if listed and listed.get("ok") else None
                if not isinstance(objects, list):
                    return False
                matches = [
                    obj for obj in objects
                    if isinstance(obj, dict) and str(obj.get("name") or "").lower() == decision.target_query.lower()
                ]
                if len(matches) != 1 or not isinstance(matches[0].get("id"), int):
                    return False
                target_uid = matches[0]["id"]
                target_name = str(matches[0].get("name") or target_name)
                target_parent = matches[0].get("parent")
                children = [o for o in objects if isinstance(o, dict) and o.get("parent") == target_name]
                if decision.use_whole_object:
                    # The parent was inferred from a hit on a generic child. It
                    # must still own that exact child when the queued edit runs.
                    targets = ((record.get("focus") or {}).get("gaze") or {}).get("targets") or []
                    child_ids = {o.get("id") for o in children}
                    if not targets or any(t["candidates"][0]["uid"] not in child_ids for t in targets):
                        self._fail(record, "The gaze target changed. Point at it and speak again.")
                        return True
                if any(s.kind == "set_color" for s in decision.steps) and children:
                    # In the study assets the named Transform owns one mesh called
                    # "default". Only descend through this unambiguous layout.
                    if len(children) != 1 or children[0].get("name") != "default":
                        return False
                    color_uid = children[0].get("id")
                    if not isinstance(color_uid, int):
                        return False
                    parent_info = self._bridge_call(
                        {"cmd": "tool", "name": "get_object_details", "arguments": {"target": target_uid}}
                    )
                    if not parent_info or parent_info.get("components") != ["Transform"]:
                        return False
            else:
                return False

        if needs_parent_check:
            if target_parent is not None:
                return False
            if target_uid is not None:
                listed = self._bridge_call({"cmd": "tool", "name": "get_scene_objects", "arguments": {}})
                objects = listed.get("objects") if listed and listed.get("ok") else None
                if not isinstance(objects, list):
                    return False
                obj = next((o for o in objects if isinstance(o, dict) and o.get("id") == target_uid), None)
                if obj is None or obj.get("parent") is not None:
                    return False

        needs_transform = any(step.kind in ("rotate", "scale", "move_rel", "move_to_point") for step in decision.steps)
        cur_pos: list[float] = [0.0, 0.0, 0.0]
        cur_rot: list[float] = [0.0, 0.0, 0.0]
        cur_scale: list[float] = [1.0, 1.0, 1.0]
        if needs_transform:
            if target_uid is None:
                return False
            details = self._bridge_call(
                {"cmd": "tool", "name": "get_object_details", "arguments": {"target": target_uid}}
            )
            if not details or not details.get("ok"):
                return False
            try:
                cur_pos = [float(x) for x in details["position"]]
                cur_rot = [float(x) for x in details["rotation"]]
                cur_scale = [float(x) for x in details["scale"]]
            except (KeyError, TypeError, ValueError):
                return False
            if len(cur_pos) != 3 or len(cur_rot) != 3 or len(cur_scale) != 3:
                return False

        laya_verdict = record.get("_laya")
        record["kind"] = "command"
        record["refined"] = record["prompt"] = decision.title or record["heard"]
        record["route"] = "laya_direct" if laya_verdict is not None else "fast_direct"
        record["route_reason"] = decision.reason
        record["model"] = "laya-multilingual" if laya_verdict is not None else "fast-router"
        record["provider"] = laya_verdict.backend if laya_verdict is not None else "local"
        self._stage("editing", record)
        self._status(f"Working: {record['refined']}{self._gaze_hint(record)}", "working")

        mutates = any(step.mutates for step in decision.steps)
        if mutates:
            self._bridge_call({"cmd": "begin_edit"})

        began = time.monotonic()
        any_mutated = False
        for step in decision.steps:
            if record["_stop"] or run.stop.is_set():
                record["timings"]["edit"] = round(time.monotonic() - began, 3)
                self._stopped(record, "Stopped.", run)
                return True

            if step.kind == "walk_to":
                tool_name = "walk_to"
                tool_args = dict(step.arguments)
                if decision.needs_target and "target" not in tool_args and "position" not in tool_args and target_uid is not None:
                    tool_args["target"] = target_uid
            elif step.kind == "set_color":
                tool_name = "set_color"
                tool_args = {"target": color_uid if color_uid is not None else target_uid, "color": step.arguments["color"]}
            elif step.kind == "rotate":
                dx, dy, dz = step.arguments["delta"]
                cur_rot = [
                    round((cur_rot[0] + dx) % 360.0, 4),
                    round((cur_rot[1] + dy) % 360.0, 4),
                    round((cur_rot[2] + dz) % 360.0, 4),
                ]
                tool_name = "transform_object"
                tool_args = {"target": target_uid, "rotation": list(cur_rot)}
            elif step.kind == "scale":
                fx, fy, fz = step.arguments["multiplier"]
                cur_scale = [
                    round(cur_scale[0] * fx, 4),
                    round(cur_scale[1] * fy, 4),
                    round(cur_scale[2] * fz, 4),
                ]
                tool_name = "transform_object"
                tool_args = {"target": target_uid, "scale": list(cur_scale)}
            elif step.kind == "move_rel":
                dx, dy, dz = step.arguments["delta"]
                cur_pos = [
                    round(cur_pos[0] + dx, 4),
                    round(cur_pos[1] + dy, 4),
                    round(cur_pos[2] + dz, 4),
                ]
                tool_name = "transform_object"
                tool_args = {"target": target_uid, "position": list(cur_pos)}
            elif step.kind == "move_to_point":
                px, py, pz = step.arguments["point"]
                new_y = cur_pos[1] if abs(py - cur_pos[1]) < 0.15 else py
                cur_pos = [round(px, 4), round(new_y, 4), round(pz, 4)]
                tool_name = "transform_object"
                tool_args = {"target": target_uid, "position": list(cur_pos)}
            elif step.kind in ("delete_object", "duplicate_object", "select_object"):
                tool_name = step.kind
                tool_args = {"target": target_uid}
            else:
                if mutates and not any_mutated:
                    self._bridge_call({"cmd": "end_edit"})
                return False

            record["tools"].append(tool_name)
            self._update(record)
            reply = self._bridge_call({"cmd": "tool", "name": tool_name, "arguments": tool_args})
            if not reply or not reply.get("ok"):
                err = (reply or {}).get("error") or "tool_failed"
                if not any_mutated:
                    if mutates:
                        self._bridge_call({"cmd": "end_edit"})
                    record["tools"].clear()
                    record["route"] = "llm"
                    record["route_reason"] = f"fallback:{err}"
                    record["model"] = None
                    record["provider"] = None
                    return False
                record["timings"]["edit"] = round(time.monotonic() - began, 3)
                if mutates:
                    self._push_undo(record, run, " (failed)")
                self._fail(record, str(err))
                return True
            if step.mutates:
                any_mutated = True

        record["timings"]["edit"] = round(time.monotonic() - began, 3)
        if mutates:
            self._push_undo(record, run)
        label = decision.title or "Done"
        if target_name and target_name not in label:
            reply_text = f"{label} ({target_name})."
        else:
            reply_text = label if label.endswith(".") else f"{label}."
        record["reply"] = reply_text
        hint = self._gaze_hint(record)
        self._done(record, f"✓ {reply_text[:STATUS_CHARS - len('✓ ') - len(hint)]}{hint}")
        return True

    def _edit(self, record: dict, run: _Run) -> None:
        if self.practice:
            move = record.pop("_move", None)
            if run.stop.is_set() or record["_stop"]:
                return
            if move is None:
                self._practice_feedback = ("Look at a clear spot on the floor and try again."
                                           if record.get("_missed_floor") else
                                           "Try asking to walk or turn in one direction.")
            else:
                self._stage("editing", record)
                reply = self._bridge_call({"cmd": "tool", "name": "walk_to", "arguments": dict(move)})
                if not reply or not reply.get("ok"):
                    self._practice_feedback = "Unity couldn't move. Check the scene and try again."
                    self._status(self._practice_feedback, "error", revert=True)
                    self._finish(record, "failed")
                    return
                self._practice_feedback = "Movement accepted."
            self._done(record, self._practice_feedback)
            return
        if record["kind"] in ("undo", "redo"):
            self._meta(record["kind"], record, run)
            return
        record["_notice"] = self._editor_notice()
        if record["_command"]:  # the host already knows what was meant: nothing to ground or to word again
            record["refined"] = record["prompt"] = record["_command"]
            record["kind"] = "command"
        elif record["source"] == "voice":
            if not self._ground(record, run):  # it asked which one, got no answer, and had no selection to fall back on
                return
            if record["_stop"] or run.stop.is_set():  # "stop" was said while Blender was being asked
                self._stopped(record, "Stopped.", run)
                return
            if self.fast_router and self.host == "unity":
                route_began = time.monotonic()
                decision = plan_direct_unity_action(
                    record["heard"],
                    record["focus"],
                    record["names"],
                    gaze_mode=self.gaze_mode,
                    notice=record["_notice"],
                    laya_verdict=record.get("_laya"),
                )
                record["timings"]["route"] = round(
                    float(record["timings"].get("route") or 0.0) + (time.monotonic() - route_began),
                    3,
                )
                if decision.tier == "direct":
                    if self._execute_direct_unity(record, decision, run):
                        return
                elif not record.get("route_reason"):
                    record["route_reason"] = decision.reason
            self._stage("refining", record)
            self._status(f"Understanding…{self._gaze_hint(record)}", "working")
            refined = self._refine(record, run)
            record["refined"], record["prompt"] = refined.title or refined.text, refined.text
            record["kind"], record["fallback"] = refined.kind, refined.fallback
            if record["_stop"] or run.stop.is_set():
                self._stopped(record, "Stopped.", run)
                return
            if refined.kind in ("undo", "redo", "stop"):
                self._meta(refined.kind, record, run)
                return
            if refined.kind == "ignore":
                if record.get("_auto"):
                    self._ignore_silently(record)
                    return
                record["reply"] = f"That didn't sound like a {self.host_label} command, so nothing changed."
                self._done(record, record["reply"])
                return
            if record.get("_auto") and refined.fallback and record.get("refine_error"):
                self._fail(record, f"Cleanup AI error: {record['refine_error']}")
                return
        else:
            if self.fast_router and self.host == "unity":
                route_began = time.monotonic()
                # Typed requests have no open-mic side talk to classify.
                decision = plan_direct_unity_action(
                    record["heard"],
                    record["focus"],
                    record["names"],
                    gaze_mode="off",
                    notice=record["_notice"],
                )
                record["timings"]["route"] = round(time.monotonic() - route_began, 3)
                if decision.tier == "direct":
                    if self._execute_direct_unity(record, decision, run):
                        return
                elif not record.get("route_reason"):
                    record["route_reason"] = decision.reason
            record["refined"] = record["prompt"] = record["heard"]
            record["kind"] = "command"
        if not record.get("route"):
            record["route"] = "llm"
        if record["_stop"] or run.stop.is_set():
            self._stopped(record, "Stopped.", run)
            return
        if self.host == "unity" and self.gaze_mode == "on" and self._needs_unavailable_object(record):
            self._fail(record, COULDNT_TELL)
            return
        if self.host == "unity" and (record["focus"] or {}).get("gaze"):
            ids = [t["candidates"][0]["uid"] for t in record["focus"]["gaze"]["targets"]]
            if ids:
                valid = self._bridge_call({"cmd": "gaze_validate", "uids": ids})
                if not valid or not valid.get("ok"):
                    self._fail(record, "The gaze target is gone. Point at it and speak again.")
                    return
        self._stage("editing", record)
        self._status(f"Working: {record['refined']}{self._gaze_hint(record)}", "working")
        self._bridge_call({"cmd": "begin_edit"})  # from here, the host tracks changes for undo

        def on_tool(name: str) -> None:
            record["tools"].append(name)
            self._update(record)
            self._status(f"Working: {name.replace('_', ' ')}…", "working")

        began = time.monotonic()
        editor = None
        try:
            editor = self._session("_editor", self.factories.editor, run)
            record["effort"] = getattr(editor, "effort", None)
            turn = editor.send(editor_message(record["prompt"] or record["refined"], record["heard"], record["focus"],
                                              record["_notice"]),
                               on_tool=on_tool, timeout=EDIT_SECONDS)
            init = getattr(editor, "init", None) or {}
            record["model"], record["provider"] = init.get("model"), init.get("provider")
        except BrainError as exc:
            record["timings"]["edit"] = round(time.monotonic() - began, 2)
            if editor is not None:
                self._discard("_editor", editor)
            if record["_stop"]:  # it had to be stopped the hard way; the next command starts a new one
                self._stopped(record, "Stopped.", run)
                return
            if self.host == "unity" or changes_scene(record["tools"]):
                self._push_undo(record, run, " (failed)")
            self._fail(record, str(exc))
            return
        record["timings"]["edit"] = round(time.monotonic() - began, 2)
        if turn.interrupted or (turn.is_error and record["_stop"]):
            self._stopped(record, "Stopped.", run)
            return
        record["reply"] = turn.text
        failed = turn.is_error or bool(_COULDNT.match(turn.text))
        if self.host == "unity" or changes_scene(turn.tools):
            self._push_undo(record, run, " (failed)" if failed else "")
        if failed:
            self._fail(record, turn.text or "The edit didn't finish.")
            return
        hint = self._gaze_hint(record)  # the tools' statuses have replaced it by now, and it mustn't be cut off here
        self._done(record, f"✓ {(turn.text or 'Done')[:STATUS_CHARS - len('✓ ') - len(hint)]}{hint}")
