"""Local web server for the control center: JSON API, live events, static UI.

It binds 127.0.0.1 only. Any web page the user visits can still try to send
requests to localhost, so writes need the `X-GazeVoice: 1` header (a cross-site
page can't add one without a CORS preflight we never answer). Requests with a
foreign Host (DNS rebinding) or a foreign Origin are refused.
"""

from __future__ import annotations

import json
import re
import socket
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from typing import Sequence
from urllib.parse import parse_qs, unquote, urlsplit

from .. import __version__
from ..blender_socket import bridge_request, port_open
from ..platforms import system_info
from ..components.speech import engine_choices, engine_for
from ..components.base import Component, ComponentState, Context, Health
from ..components.brains import resolve_sources, sources_pending
from ..components.gaze import camera_gaze_installed
from ..components.router import laya_installed
from ..components.unity_bridge import BRIDGE_PORT
from ..events import EventBus
from ..jobs import Job, JobAlreadyRunning, JobError, JobManager
from ..mlagents import TrainingError, recent_runs
from ..paths import default_paths
from ..probes import ProbeTimedOut
from ..providers import (
    ChatClient,
    KeyStore,
    ProviderConfig,
    ProviderError,
    clean_key,
    custom_id,
    preset,
)
from ..screen_recorder import ScreenRecorder
from ..settings import Settings, project_key, save_settings, update_settings
from ..study import (
    APP_MODES,
    MODE_SPECS,
    MODALITY_META,
    MODALITY_PLANS,
    TASK_BY_ID,
    StudyTracker,
    apply_mode_settings,
    bundled_study_project,
    default_studies_dir,
    split_trial_key,
)
from ..voice.service import VoiceError
from ..voice.wiring import build_voice, voice_readiness
from ..workflow import WorkflowCheck, workflow_stages
from .study_unity import StudyNotReady, StudyUnity

WORKFLOW_ID = WorkflowCheck.id
PTT_STATES = ("down", "up", "cancel")


class VoiceNotReady(Exception):
    def __init__(self, missing: list[str]):
        super().__init__("Voice can't start yet")
        self.missing = missing

STATIC_DIR = Path(__file__).parent / "static"
STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
}
_STATIC_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*")
_ACTION_PATH = re.compile(r"/api/components/([a-z0-9_]+)/actions/([a-z0-9_]+)")
_PROVIDER_PATH = re.compile(r"/api/providers/([a-z0-9_]+)(/remove|/models)?")
# A command's id (date, time, number) and which of its pointing words the picture was for: plain digits, no leading zero.
_PICTURE_PATH = re.compile(r"/api/voice/pictures/([0-9]{8}-[0-9]{6}-[0-9]{1,9})/(0|[1-9][0-9]{0,2})")
MODEL_LIST_SECONDS = 600
STOP_WAIT_SECONDS = 40.0  # how long Stop training waits for the model to be saved before it answers anyway
_MAX_BODY = 64 * 1024
_CSP = "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'"


def _after(query: str) -> int:
    """The `after` of a query string: a whole number of up to 12 digits, or 0 when it is missing or is anything else."""
    value = parse_qs(query).get("after", [""])[0]
    return int(value) if value.isascii() and value.isdigit() and len(value) <= 12 else 0


class ControlCenter:
    """Everything the HTTP layer needs: components, jobs, settings, events."""

    def __init__(
        self,
        ctx: Context,
        components: Sequence[Component],
        jobs: JobManager | None = None,
        bus: EventBus | None = None,
        check_timeout: float = 8.0,
        sse_ping: float = 15.0,
        voice_factory=None,
        keys: KeyStore | None = None,
        app_mode: str = "product",
        persisted_settings: Settings | None = None,
        studies_dir: Path | None = None,
    ):
        if app_mode not in APP_MODES:
            raise ValueError(f"Unknown app mode: {app_mode}")
        self.ctx = ctx
        self.app_mode = app_mode
        self.ctx.app_mode = app_mode
        self._persisted_settings = persisted_settings or ctx.settings
        self._study_gaze_mode: str | None = MODE_SPECS[app_mode]["gaze_mode"]
        self._study_gaze_source: str | None = (
            "head"
            if app_mode == "test_2d"
            and self._persisted_settings.gaze_source == "camera"
            else None
        )
        self.ctx.settings = apply_mode_settings(
            self._persisted_settings,
            app_mode,
            gaze_mode=self._study_gaze_mode,
            gaze_source=self._study_gaze_source,
        )
        self.components = {c.id: c for c in components}
        self.order = [c.id for c in components]
        self.bus = bus or EventBus()
        if studies_dir is not None:
            resolved_studies_dir = Path(studies_dir)
        elif ctx.paths.root.resolve() == default_paths().root.resolve():
            resolved_studies_dir = default_studies_dir(fallback=ctx.paths.logs / "studies")
        else:
            resolved_studies_dir = ctx.paths.logs / "studies"
        self.study = StudyTracker(
            resolved_studies_dir,
            app_mode,
            self.bus,
            recorder_factory=ScreenRecorder,
        )
        self.jobs = jobs or JobManager(self.bus)
        self.check_timeout = check_timeout
        self.sse_ping = sse_ping
        self._pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="check")
        self._last: dict[str, ComponentState] = {}
        self._start_lock = threading.Lock()
        # HTTP handlers run concurrently. Never interleave two room loads or two starts.
        self.study_transition = threading.Lock()
        # Before enrolment, voice can only run the local, unlogged navigation practice.
        self.practice = app_mode in ("test_2d", "test_3d")
        self.keys = keys or KeyStore(ctx.runner)
        self.url: str | None = None  # where this server is listening; make_server sets it
        voice_logs_dir = self.study.studies_dir if app_mode in ("test_2d", "test_3d") else self.ctx.paths.logs
        self._voice_factory = voice_factory or (
            lambda sources: build_voice(
                self.ctx,
                self.bus,
                sources,
                self.keys,
                control_url=self.url,
                logs_dir=voice_logs_dir,
                practice=self.practice,
            ))
        self._models: dict[str, tuple[float, list[str]]] = {}  # provider id → (when, model ids)
        self._provider_lock = threading.Lock()
        self.voice = None
        self._voice_config: tuple | None = None
        self._training_lock = threading.Lock()
        self._training_checking = False  # an ML-Agents re-check is queued or running
        self._training_again = False  # and training changed again meanwhile
        if "mlagents" in self.components and ctx.training is not None:
            ctx.training.subscribe(self._training_changed)
            ctx.training.subscribe_output(self._training_output)

    def _safe_check(self, component: Component) -> ComponentState:
        try:
            return component.check()
        except ProbeTimedOut:
            return component.state(Health.CHECKING, "Still checking…")
        except Exception as exc:  # noqa: BLE001 - a broken check must not break the page
            return component.state(Health.ERROR, f"Check failed: {exc}")

    def check_all(self) -> dict[str, ComponentState]:
        """Check every component in parallel, waiting at most check_timeout in total.

        A check that overruns keeps its last known state on the page (or shows
        "Still checking…" the first time; a busy Mac is not a fault). When it
        finishes later, its result is stored and published as `component.updated`.
        """
        components = dict(self.components)  # a provider added or removed meanwhile can't break this round
        futures = {cid: self._pool.submit(self._safe_check, comp) for cid, comp in components.items()}
        deadline = time.monotonic() + self.check_timeout
        previous = dict(self._last)
        states: dict[str, ComponentState] = {}
        for cid, future in futures.items():
            try:
                states[cid] = future.result(timeout=max(0.0, deadline - time.monotonic()))
            except FuturesTimeout:
                states[cid] = previous.get(cid) or components[cid].state(Health.CHECKING, "Still checking…")
                future.add_done_callback(lambda f, cid=cid: self._late_result(cid, f))
        self._last = states
        return states

    def _late_result(self, cid: str, future) -> None:
        state = future.result()  # _safe_check never raises
        self._last = {**self._last, cid: state}
        self.bus.publish("component.updated", state.to_dict())

    def _training_changed(self) -> None:
        """Training changed state (called from its threads): show the ML-Agents unit as it is now.

        The check runs on the pool, not here: it may probe, and the thread that reads training's output must not wait.
        Changes that arrive during a check are folded into one more check, so the newest state is published last.
        """
        with self._training_lock:
            if self._training_checking:
                self._training_again = True
                return
            self._training_checking = True
        try:
            self._pool.submit(self._recheck_training)
        except RuntimeError:  # the control center has closed
            with self._training_lock:
                self._training_checking = False

    def _training_output(self, run_id: str, serial: int, n: int, text: str) -> None:
        """One line of the trainer's output (called from the thread that reads it): show it in the dashboard's terminal.

        The serial tells the run from another that has the same name, so the page knows when lines begin again at 1.
        """
        self.bus.publish("training.output", {"run_id": run_id, "serial": serial, "n": n, "text": text})

    def _recheck_training(self) -> None:
        component = self.components["mlagents"]  # only subscribed to when there is one
        try:
            while True:
                state = self._safe_check(component)
                self._last = {**self._last, "mlagents": state}
                self.bus.publish("component.updated", state.to_dict())
                with self._training_lock:
                    if not self._training_again:
                        self._training_checking = False
                        return
                    self._training_again = False
        except BaseException:
            # Whatever went wrong, the next change must be able to start a check again. (Not a `finally`: after a normal
            # return another check may already have been started, and its flags must stay as they are.)
            traceback.print_exc(file=sys.stderr)
            with self._training_lock:
                self._training_checking = False
                self._training_again = False
            raise

    def sources(self, states: dict[str, ComponentState]) -> dict[str, str | None]:
        """Each step's brain: Claude Code, Codex or a provider id (None when none is ready)."""
        return resolve_sources(states, self.ctx.settings)

    def snapshot(self, fresh: bool = False) -> dict:
        if fresh:
            self.ctx.probes.clear()
        states = self.check_all()
        sources = self.sources(states)
        return {
            "version": __version__,
            "app_mode": self.app_mode,
            "mode_info": dict(MODE_SPECS[self.app_mode]),
            "study": self.study.snapshot(),
            "platform": system_info(),
            "speech_engine": engine_for(self.ctx.settings.stt_engine).__dict__,
            "speech_engines": engine_choices(),
            "components": [states[cid].to_dict() for cid in self.order if cid in states],
            "brain": sources["editor"],
            "sources": sources,
            "brain_pending": sources_pending(states, self.ctx.settings),
            "workflow": workflow_stages(states, sources, self.ctx.settings),
            "running": self.jobs.running(),
            "settings": self.ctx.settings.to_dict(),
            "voice": self.voice_snapshot(states, sources),
        }

    # --- voice ---------------------------------------------------------------------------
    def _voice_config_now(self, sources: dict[str, str | None]) -> tuple:
        s = self.ctx.settings
        if self.practice:
            # W0 always uses Unity gaze and automatic speech language detection.
            return (True, s.voice_host, s.mic_device, s.stt_engine, s.hands_free)
        # Only voice that would use the camera cares: a Calibrate beside any other voice needs no restart.
        wants_camera = s.gaze_mode != "off" and s.gaze_source == "camera"
        return (self.practice, s.voice_host, s.unity_mcp_command, s.unity_mcp_args,
                sources["refiner"], sources["editor"], s.stt_engine, s.stt_language, s.hands_free,
                s.fast_router, s.router_url, s.fast_router and laya_installed(self.ctx.paths),
                s.mic_device, s.gaze_mode, s.gaze_source,
                s.gaze_pictures, s.camera_device, wants_camera and camera_gaze_installed(self.ctx.paths),
                s.editor_model, s.editor_effort, s.editor_gemini_model, s.editor_api_model, s.editor_api_thinking,
                s.refiner_model, s.refiner_effort, s.refiner_gemini_model, s.refiner_api_model, s.refiner_api_thinking,
                json.dumps(s.providers, sort_keys=True))

    def voice_snapshot(self, states: dict[str, ComponentState] | None = None,
                       sources: dict[str, str | None] | None = None) -> dict:
        voice = self.voice
        snap = voice.snapshot() if voice is not None else {"state": "off", "reason": "", "recent": []}
        if snap.get("state") in ("off", "error"):
            snap["host"] = self.ctx.settings.voice_host
            snap["vr"] = self.ctx.settings.voice_host == "unity_vr"
        else:
            snap.setdefault("host", self.ctx.settings.voice_host)
        on = snap.get("state") not in ("off", "error")
        if states is not None:
            sources = sources or self.sources(states)
            snap["missing"] = [] if on else voice_readiness(states, sources, self.ctx.settings, practice=self.practice)
            snap["needs_restart"] = on and self._voice_config != self._voice_config_now(sources)
        return snap

    def voice_start(self) -> Job:
        states = self.check_all()
        sources = self.sources(states)
        missing = voice_readiness(states, sources, self.ctx.settings, practice=self.practice)
        if missing:
            raise VoiceNotReady(missing)
        config = self._voice_config_now(sources)

        def work(job: Job) -> dict:
            with self._start_lock:
                if self.voice is not None and self.voice.state not in ("off", "error"):
                    raise JobError("Voice is already on.")
                if self.voice is None or self._voice_config != config:
                    if self.voice is not None:
                        self.voice.stop()
                    job.log("Getting the microphone, speech engine and brain ready…")
                    try:
                        self.voice = self._voice_factory(sources)
                    except VoiceError as exc:
                        raise JobError(str(exc)) from exc
                    self._voice_config = config
                voice = self.voice
            job.log("Starting local navigation practice…" if self.practice else
                    "Starting voice: opening the mic, loading speech-to-text, warming up the brain…")
            try:
                voice.start()
            except VoiceError as exc:
                raise JobError(str(exc)) from exc
            host = ("Unity VR" if getattr(voice, "vr", False) else
                    "Unity" if getattr(voice, "host", self.ctx.settings.voice_host) == "unity" else "Blender")
            if getattr(voice, "hands_free", False):
                job.log(f"Voice is on (hands-free). In {host}, just speak naturally — no button needed.")
            else:
                job.log(f"Voice is on. In {host}, hold {voice.key}, speak, and let go.")
            return {"voice": "on"}

        with self._start_lock:
            # Like a unit's job, voice waits for "Check everything": both record from the mic and use the plan.
            running = self.jobs.running()
            if WORKFLOW_ID in running:
                raise JobAlreadyRunning(WORKFLOW_ID, running[WORKFLOW_ID])
            return self.jobs.start("voice", "start", work)

    def ensure_voice_started(self) -> dict:
        """Start voice if not already running/starting; never raise on missing prerequisites."""
        if self.voice is not None and self.voice.state not in ("off", "error"):
            return {"status": "already_on"}
        running = self.jobs.running()
        if "voice" in running:
            return {"status": "starting", "job_id": running["voice"]}
        try:
            job = self.voice_start()
        except VoiceNotReady as exc:
            return {
                "status": "not_ready",
                "missing": list(exc.missing),
                "error": "Voice couldn't auto-start yet: " + "; ".join(exc.missing),
            }
        except JobAlreadyRunning as exc:
            return {
                "status": "busy",
                "job_id": exc.job_id,
                "error": "Voice couldn't auto-start while another check is running.",
            }
        return {"status": "starting", "job_id": job.id}

    def voice_stop(self) -> dict:
        if self.voice is not None:
            self.voice.stop()
        return self.voice_snapshot()

    def switch_practice(self, practice: bool) -> None:
        """Use separate voice runs so queued clips and mic pre-roll never cross the W0 boundary."""
        if self.practice == practice:
            return
        starting = self.jobs.running().get("voice")
        if starting:
            self.jobs.wait(starting, timeout=30)
            if "voice" in self.jobs.running():
                raise StudyNotReady("Voice is still starting. Wait for it to finish and retry.")
        self.voice_stop()
        self.voice = None
        self._voice_config = None
        self.practice = practice

    def verify_study_ready(self, unity: StudyUnity, scene: str) -> None:
        """Check voice and Unity together, including when one finishes loading first."""
        # A webcam initially disabled for Voice Only needs a new service to open it.
        gaze = self.voice_snapshot().get("gaze") or {}
        expected_mode = "on" if self.practice else self.ctx.settings.gaze_mode
        if gaze.get("mode", expected_mode) != expected_mode:
            self.voice_stop()
        auto = self.ensure_voice_started()
        if auto.get("error"):
            raise StudyNotReady(auto["error"])

        def ready() -> bool:
            snap = self.voice_snapshot()
            state = snap["state"]
            job = self.jobs.get(auto["job_id"]) if auto.get("job_id") else None
            if job and job.error:
                raise StudyNotReady(job.error)
            if state in ("off", "error") and "voice" not in self.jobs.running():
                raise StudyNotReady(snap.get("reason") or "Voice stopped during setup. Retry Start.")
            if state == "ready" and snap.get("host_connected", True) and not snap.get("queued"):
                if snap.get("muted"):
                    raise StudyNotReady("Unmute voice before starting the trial.")
                gaze = snap.get("gaze") or {}
                mode = "on" if self.practice else self.ctx.settings.gaze_mode
                if gaze.get("mode", mode) != mode:
                    raise StudyNotReady("The gaze mode hasn't changed. Restart voice and retry.")
                if mode == "on" and gaze.get("live") is False:
                    raise StudyNotReady(gaze.get("problem") or "Gaze isn't ready. Check the selected gaze source.")
                return True
            return False

        unity.verify(scene, ready)

    def voice_call(self, method: str, *args):
        if self.voice is None:
            raise VoiceError("Turn voice on first.")
        return getattr(self.voice, method)(*args)

    def voice_picture(self, command_id: str, number: int) -> bytes | None:
        """A picture voice sent to the describer, from its memory; None if voice was never built or the picture is gone."""
        voice = self.voice
        return None if voice is None else voice.picture(command_id, number)

    def shutdown(self) -> None:
        """Stop everything this process started (ffmpeg, the speech worker, brain sessions, a training run)."""
        try:
            self.study.shutdown()
        finally:
            try:
                if self.voice is not None:
                    self.voice.stop()
            finally:
                try:
                    if self.ctx.training is not None:
                        self.ctx.training.shutdown()  # saves the model first; leaves no helper holding the Unity port
                finally:
                    self._pool.shutdown(wait=False, cancel_futures=True)

    def run_action(self, component_id: str, action: str, params: dict | None = None) -> Job:
        component = self.components.get(component_id)
        if component is None:
            raise KeyError(component_id)
        state = self._last.get(component_id)
        if state is None or not state.offers(action):
            state = self._safe_check(component)  # the page may be showing an older state
        if not state.offers(action):
            raise ValueError(f"{component.name} can't do “{action}” right now. Refresh and try again.")

        def work(job: Job) -> dict | None:
            job.params = params or {}
            try:
                return component.run_action(action, job)
            finally:
                self.ctx.probes.clear()  # whatever the job changed, the next look is fresh

        with self._start_lock:
            # "Check everything" drives every unit itself, so it and unit jobs exclude each other:
            # no second recording on the same mic, no second request spending the plan.
            running = self.jobs.running()
            if component_id == WORKFLOW_ID:
                busy = next((cid for cid in running if cid != WORKFLOW_ID), None)
                if busy is not None:
                    raise JobAlreadyRunning(busy, running[busy])
            elif WORKFLOW_ID in running:
                raise JobAlreadyRunning(WORKFLOW_ID, running[WORKFLOW_ID])
            return self.jobs.start(component_id, action, work)

    def gaze_page(self, body: dict) -> None:
        """What the calibration page says: that a dot is up, that it is still there during the head guide, that the
        person pressed Start anyway, or that it has gone. KeyError if there is no gaze unit."""
        page = self.components["gaze"].page
        job = body.get("job")
        if body.get("left"):
            page.left(job)
        elif body.get("skip"):
            page.skip(job)
        elif body.get("alive"):
            page.alive(job)
        else:
            page.shown(job, body.get("number"))

    # --- ML-Agents: what the Unity AI's training tools ask for -------------------------------
    # A refusal is a TrainingError whose message is a plain sentence. Nothing here installs anything: only the
    # ML-Agents unit's Install button does.
    def _mlagents_installed(self) -> bool:
        unit = self.components.get("mlagents")
        if unit is None:
            return False
        try:
            return unit.installed()
        except ProbeTimedOut:
            raise TrainingError("Still checking whether ML-Agents is installed. Try again in a moment.") from None

    def _unity_project(self) -> Path:
        project = self.ctx.settings.unity_project
        if not project:
            raise TrainingError("Pick your Unity project in the dashboard first.")
        return Path(project)

    def mlagents_status(self) -> dict:
        installed = self._mlagents_installed()
        status = self.ctx.training.status()
        # The run's own project once there is a run; until then, the one picked in the dashboard.
        project = status["project"] or self.ctx.settings.unity_project or None
        # The earlier runs with a model: after a restart there is no current run, and "use the trained model" needs an id.
        return {"ok": True, "installed": installed, **status, "project": project, "runs": recent_runs(project)}

    def mlagents_output(self, after: int = 0) -> dict:
        """What the trainer printed, from the line after `after`: the same lines the `training.output` events carry."""
        return self.ctx.training.output(after)

    def mlagents_train(self, run_id: str, config_yaml: str | None = None, resume: bool = False,
                       overwrite: bool = False) -> dict:
        if not self._mlagents_installed():
            raise TrainingError("ML-Agents' Python side isn't installed. Press Install on the ML-Agents unit in the dashboard.")
        project = self._unity_project()
        return self.ctx.training.start(self.components["mlagents"].mlagents_learn, project, run_id,
                                       config_yaml, resume, overwrite)

    def mlagents_stop(self) -> dict:
        """Stop the run. The model is saved first, which can outlast a tool's time limit, so this waits up to
        STOP_WAIT_SECONDS; after that it answers with the status ("stopping") and the stop carries on by itself."""
        training = self.ctx.training
        outcome: list = []
        finished = threading.Event()

        def work() -> None:
            try:
                outcome.append(training.stop())
            except BaseException as exc:  # noqa: BLE001 - handed to the request that is waiting for it
                outcome.append(exc)
            finally:
                finished.set()

        threading.Thread(target=work, daemon=True, name="mlagents-stop").start()
        finished.wait(STOP_WAIT_SECONDS)
        if not finished.is_set():  # asked after the wait, not taken from its answer: the stop may end just as it runs out
            return training.status()
        if isinstance(outcome[0], BaseException):
            raise outcome[0]
        return outcome[0]

    def mlagents_import(self, run_id: str, behavior: str | None = None) -> dict:
        return self.ctx.training.import_model(self._unity_project(), run_id, behavior)

    def settings_dict(self) -> dict:
        return self.ctx.settings.to_dict()

    # --- API providers ---------------------------------------------------------------------
    def _save_settings(self, updated) -> None:
        self._persisted_settings = updated
        save_settings(self.ctx.paths.settings_file, updated)
        study_override: Path | None = None
        if self.app_mode in ("test_2d", "test_3d"):
            key = project_key(self.ctx.settings.voice_host)
            current_proj = getattr(self.ctx.settings, key, "")
            bundled = bundled_study_project()
            if current_proj:
                cand = Path(current_proj)
                if cand.is_dir() and (bundled is None or cand.resolve() != bundled):
                    study_override = cand
        effective = apply_mode_settings(
            updated,
            self.app_mode,
            study_project=study_override,
            gaze_mode=self._study_gaze_mode,
            gaze_source=self._study_gaze_source,
        )
        self.ctx.settings = effective
        self.bus.publish("settings.updated", effective.to_dict())

    def reload_components(self) -> None:
        """Rebuild the provider units after one is added, changed or removed; other units stay as they are."""
        from ..components.providers import ApiProviderUnit, CustomProviderSetup, provider_units

        kept = [c for c in self.components.values() if not isinstance(c, (ApiProviderUnit, CustomProviderSetup))]
        workflow = [c for c in kept if c.id == WORKFLOW_ID]
        ordered = [c for c in kept if c.id != WORKFLOW_ID] + provider_units(self.ctx, self.keys) + workflow
        for check in workflow:
            check.components = {c.id: c for c in ordered if c.id != WORKFLOW_ID}
        self.components = {c.id: c for c in ordered}
        self.order = [c.id for c in ordered]
        self._last = {cid: state for cid, state in self._last.items() if cid in self.components}
        self.ctx.probes.clear()

    def _public_provider(self, provider_id: str) -> dict:
        component = self.components.get(provider_id)
        state = self._safe_check(component) if component is not None else None
        return (state.provider if state is not None else None) or {"id": provider_id}

    def save_provider(self, provider_id: str, body: dict) -> dict:
        """Add or change a provider. A key in the body goes straight to the Keychain and is never returned."""
        bad = [name for name, value in body.items() if value is not None and not isinstance(value, str)]
        if bad:
            raise ValueError(f"{', '.join(sorted(bad))} must be text.")
        with self._provider_lock:
            settings = self.ctx.settings
            saved = {p["id"]: p for p in settings.providers}
            if provider_id == "custom_new":
                provider_id = custom_id(str(body.get("name") or ""), set(saved) | {"deepseek", "qwen", "custom_new"})
                fields = {"id": provider_id, "kind": "custom"}
            elif provider_id in ("deepseek", "qwen"):
                fields = dict(saved.get(provider_id) or preset(provider_id).to_dict())
            elif saved.get(provider_id, {}).get("kind") == "custom":
                fields = dict(saved[provider_id])
            else:
                raise KeyError(provider_id)
            editable = ("name", "base_url") if fields["kind"] == "custom" else ("region", "workspace") if fields["kind"] == "qwen" else ()
            for name in editable:
                if name in body:
                    fields[name] = body[name]
            key = clean_key(body["key"]) if body.get("key") else None
            if key:
                fields["key_hint"] = key[-4:]
            config = ProviderConfig.from_dict(fields)
            config.endpoint()  # e.g. a Qwen region that needs a Workspace ID
            if key:
                try:
                    self.keys.set(provider_id, key)
                except ProviderError as exc:
                    raise ValueError(str(exc)) from None
            elif not self.keys.has(provider_id):
                raise ValueError("Paste your API key first.")
            providers = [config.to_dict() if p["id"] == provider_id else p for p in settings.providers]
            if provider_id not in saved:
                providers.append(config.to_dict())
            updated = update_settings(settings, {"providers": providers})
            self._save_settings(updated)
            self._models.pop(provider_id, None)
            self.reload_components()
        return {"provider": self._public_provider(provider_id), "settings": updated.to_dict()}

    def remove_provider(self, provider_id: str) -> dict:
        """Forget a provider and delete its key. Steps that used it go back to Auto."""
        with self._provider_lock:
            settings = self.ctx.settings
            if provider_id not in {p["id"] for p in settings.providers} and provider_id not in ("deepseek", "qwen"):
                raise KeyError(provider_id)
            moved = [step for step in ("refiner", "editor") if getattr(settings, f"{step}_source") == provider_id]
            changes = {f"{step}_source": "auto" for step in moved}
            changes["providers"] = [p for p in settings.providers if p["id"] != provider_id]
            updated = update_settings(settings, changes)
            self.keys.delete(provider_id)
            self._save_settings(updated)
            self._models.pop(provider_id, None)
            self.reload_components()
        return {"settings": updated.to_dict(), "moved_to_auto": moved}

    def provider_models(self, provider_id: str) -> dict:
        from ..components.providers import config_for

        config = config_for(self.ctx.settings, provider_id)
        if config is None:
            raise KeyError(provider_id)
        cached = self._models.get(provider_id)
        if cached and time.monotonic() - cached[0] < MODEL_LIST_SECONDS:
            return {"models": cached[1]}
        key = self.keys.get(provider_id)
        if not key:
            return {"models": [], "error": f"Add your {config.name} API key first."}
        try:
            models = ChatClient(config, key, timeout=20).models()
        except (ProviderError, ValueError) as exc:
            return {"models": [], "error": str(exc)}
        self._models[provider_id] = (time.monotonic(), models)
        return {"models": models}

    def update_settings(self, changes: dict) -> dict:
        spec = MODE_SPECS[self.app_mode]
        locked = set(spec["locked_settings"])
        prev_gaze_mode = self.ctx.settings.gaze_mode
        if spec["testing"]:
            for key in locked:
                if key in changes and changes[key] != spec[key]:
                    raise ValueError(f"{spec['label']} locks {key} to {spec[key]}.")
            base_changes = {k: v for k, v in changes.items() if k not in locked and k != "gaze_mode"}
            if "gaze_mode" in changes:
                validated = update_settings(Settings(), {"gaze_mode": changes["gaze_mode"]})
                self._study_gaze_mode = validated.gaze_mode
            if "gaze_source" in changes:
                self._study_gaze_source = None
            updated_persisted = update_settings(self._persisted_settings, base_changes) if base_changes else self._persisted_settings
            self._save_settings(updated_persisted)
            if "gaze_mode" in changes:
                snap = self.study.snapshot()
                sess = snap.get("session")
                if sess and not sess.get("ended_at"):
                    try:
                        self.study.update_session(gaze_mode=self.ctx.settings.gaze_mode)
                    except ValueError:
                        pass
            self._apply_live_gaze_change(prev_gaze_mode)
            return self.ctx.settings.to_dict()
        updated = update_settings(self.ctx.settings, changes)
        self._save_settings(updated)
        self._apply_live_gaze_change(prev_gaze_mode)
        return updated.to_dict()

    def _apply_live_gaze_change(self, prev_gaze_mode: str) -> None:
        voice = self.voice
        new_mode = self.ctx.settings.gaze_mode
        if voice is None or voice.state in ("off", "error") or new_mode == prev_gaze_mode:
            return
        if not hasattr(voice, "set_gaze_mode"):
            return
        if voice.set_gaze_mode(new_mode) and self._voice_config is not None:
            # Keep _voice_config in sync when only gaze_mode changed live so the UI doesn't ask for a restart.
            states = self._last or {}
            if states:
                sources = self.sources(states)
                self._voice_config = self._voice_config_now(sources)


class _Handler(BaseHTTPRequestHandler):
    center: ControlCenter
    protocol_version = "HTTP/1.1"
    server_version = "GazeVoice"

    def log_message(self, format, *args):  # noqa: A002 - keep the terminal quiet
        pass

    # --- guards -------------------------------------------------------------
    def _hosts(self) -> set[str]:
        port = self.server.server_address[1]
        return {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _host_ok(self) -> bool:
        return self.headers.get("Host", "") in self._hosts()

    def _write_ok(self) -> bool:
        if self.headers.get("X-GazeVoice") != "1":
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in {f"http://{h}" for h in self._hosts()}

    # --- responses ----------------------------------------------------------
    def _send(self, status: int, body: bytes, content_type: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict) -> None:
        self._send(status, json.dumps(payload).encode(), "application/json; charset=utf-8")

    def _error(self, status: int, message: str, **extra) -> None:
        self._json(status, {"error": message, **extra})

    def _reject_write(self) -> None:
        # Closing a Windows socket with unread input can reset it before the 403
        # reaches the browser. Discard only a bounded body, with a short deadline.
        self.close_connection = True
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if 0 < length <= _MAX_BODY:
            previous = self.connection.gettimeout()
            try:
                self.connection.settimeout(0.5)
                self.rfile.read(length)
            except OSError:
                pass
            finally:
                self.connection.settimeout(previous)
        self._error(403, "Forbidden")

    def _read_body(self) -> bytes | None:
        """The request body, or None after answering 400/413 and closing the connection
        (an unread body would otherwise be parsed as the next keep-alive request)."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self.close_connection = True
            self._error(400, "Bad Content-Length")
            return None
        if length < 0:
            self.close_connection = True
            self._error(400, "Bad Content-Length")
            return None
        if length > _MAX_BODY:
            self.close_connection = True
            self._error(413, "Request body too large")
            return None
        return self.rfile.read(length) if length > 0 else b""

    @staticmethod
    def _parse_json(body: bytes) -> dict | None:
        if not body:
            return {}
        try:
            payload = json.loads(body)
        except ValueError:
            return None
        return payload if isinstance(payload, dict) else None

    def _static(self, name: str) -> None:
        name = unquote(name)
        if not _STATIC_NAME.fullmatch(name):
            return self._error(404, "Not found")
        file = STATIC_DIR / name
        if not file.is_file():
            return self._error(404, "Not found")
        content_type = STATIC_TYPES.get(file.suffix, "application/octet-stream")
        self._send(200, file.read_bytes(), content_type, {"Content-Security-Policy": _CSP})

    def _events(self) -> None:
        subscription = self.center.bus.subscribe()
        self.close_connection = True
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            while True:
                event = subscription.get(timeout=self.center.sse_ping)
                if event is None:
                    self.wfile.write(b": ping\n\n")
                else:
                    data = json.dumps(event.data)
                    self.wfile.write(f"id: {event.seq}\nevent: {event.kind}\ndata: {data}\n\n".encode())
                self.wfile.flush()
        except OSError:
            pass  # the browser went away
        finally:
            subscription.close()

    # --- routes ---------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        if not self._host_ok():
            return self._error(403, "Forbidden")
        url = urlsplit(self.path)
        path = url.path
        if path == "/":
            return self._static("index.html")
        if path == "/calibrate":
            return self._static("calibrate.html")
        if path.startswith("/static/"):
            return self._static(path[len("/static/"):])
        if path == "/api/state":
            fresh = parse_qs(url.query).get("fresh") == ["1"]
            return self._json(200, self.center.snapshot(fresh=fresh))
        if path == "/api/settings":
            return self._json(200, self.center.settings_dict())
        if path == "/api/jobs":
            return self._json(200, {"jobs": [j.to_dict(tail=200) for j in self.center.jobs.recent(30)]})
        if path.startswith("/api/jobs/"):
            job = self.center.jobs.get(path.rsplit("/", 1)[1])
            return self._json(200, job.to_dict()) if job else self._error(404, "No such job")
        if path == "/api/events":
            return self._events()
        match = _PROVIDER_PATH.fullmatch(path)
        if match and match.group(2) == "/models":
            try:
                return self._json(200, self.center.provider_models(match.group(1)))
            except KeyError:
                return self._error(404, "Unknown provider")
        picture = _PICTURE_PATH.fullmatch(path)  # the path as sent: nothing is decoded, so there is no way round the pattern
        if picture:
            return self._picture(picture.group(1), int(picture.group(2)))
        if path == "/api/voice":
            return self._json(200, self.center.voice_snapshot())
        if path == "/api/study":
            return self._json(200, self.center.study.snapshot())
        if path == "/api/study/export.csv":
            csv_bytes = self.center.study.export_csv().encode("utf-8")
            return self._send(
                200,
                csv_bytes,
                "text/csv; charset=utf-8",
                {"Content-Disposition": 'attachment; filename="gazevoice_study_trials.csv"'},
            )
        if path == "/api/study/export_goals.csv":
            csv_bytes = self.center.study.export_goals_csv().encode("utf-8")
            return self._send(
                200,
                csv_bytes,
                "text/csv; charset=utf-8",
                {"Content-Disposition": 'attachment; filename="gazevoice_study_goals.csv"'},
            )
        if path == "/api/mlagents":
            try:
                return self._json(200, self.center.mlagents_status())
            except TrainingError as exc:
                return self._error(409, str(exc))
        if path == "/api/mlagents/output":
            return self._json(200, self.center.mlagents_output(_after(url.query)))
        return self._error(404, "Not found")

    def _picture(self, command_id: str, number: int) -> None:
        """A picture that went to the describer. It comes from memory, is never cached, and can't be embedded elsewhere.

        The answer for a picture that isn't there carries the same embedding rule, so that another site can't tell a
        picture that exists from one that doesn't by whether the browser blocked it.
        """
        same_site_only = {"Cross-Origin-Resource-Policy": "same-origin"}
        png = self.center.voice_picture(command_id, number)
        if png is None:
            body = json.dumps({"error": "That picture isn't kept any more"}).encode()
            return self._send(404, body, "application/json; charset=utf-8", same_site_only)
        self._send(200, png, "image/png", same_site_only)

    def _voice_post(self, path: str, body: dict) -> None:
        center = self.center
        try:
            if path == "/api/voice/start":
                try:
                    job = center.voice_start()
                except VoiceNotReady as exc:
                    return self._error(409, "Voice can't start yet", missing=exc.missing)
                return self._json(202, {"job": job.to_dict()})
            if path == "/api/voice/stop":
                return self._json(200, center.voice_stop())
            if path == "/api/voice/say":
                text = body.get("text")
                if not isinstance(text, str) or not text.strip():
                    return self._error(400, "Send {\"text\": \"…\"}")
                if body.get("practice"):
                    # A delayed form submission from W0 must never enter a scored
                    # service, even if another tab changed rooms during the request.
                    voice = center.voice
                    if voice is None or not getattr(voice, "practice", False):
                        return self._error(409, "Practice has ended.")
                    voice.say(text)
                    return self._json(202, {"ok": True})
                return self._json(202, {"record": center.voice_call("say", text)})
            if path == "/api/voice/ptt":
                state = body.get("state")
                if state not in PTT_STATES:
                    return self._error(400, f"state must be one of {', '.join(PTT_STATES)}")
                center.voice_call("ptt", state)
                return self._json(202, {"ok": True})
            if path == "/api/voice/mute":
                muted = body.get("muted")
                if not isinstance(muted, bool):
                    return self._error(400, "muted must be true or false")
                center.voice_call("set_muted", muted)
                return self._json(200, center.voice_snapshot())
            if path == "/api/voice/undo":
                center.voice_call("undo")
                return self._json(202, {"ok": True})
            if path == "/api/voice/reset":
                center.voice_call("reset_conversation")
                return self._json(202, {"ok": True})
        except VoiceError as exc:
            return self._error(409, str(exc))
        except JobAlreadyRunning as exc:
            return self._error(409, "Already running", job_id=exc.job_id)
        return self._error(404, "Not found")

    def _mlagents_post(self, path: str, body: dict) -> None:
        center = self.center
        run_id, config_yaml, behavior = body.get("run_id"), body.get("config_yaml"), body.get("behavior")
        resume, overwrite = body.get("resume", False), body.get("overwrite", False)
        try:
            if path == "/api/mlagents/stop":
                return self._json(200, center.mlagents_stop())
            if path in ("/api/mlagents/train", "/api/mlagents/import"):
                if not isinstance(run_id, str) or not run_id:
                    return self._error(400, "Send {\"run_id\": \"…\"}")
                if path == "/api/mlagents/import":
                    if behavior is not None and not isinstance(behavior, str):
                        return self._error(400, "behavior must be text")
                    return self._json(200, center.mlagents_import(run_id, behavior))
                if config_yaml is not None and not isinstance(config_yaml, str):
                    return self._error(400, "config_yaml must be text")
                if not isinstance(resume, bool) or not isinstance(overwrite, bool):
                    return self._error(400, "resume and overwrite must be true or false")
                return self._json(200, center.mlagents_train(run_id, config_yaml, resume, overwrite))
        except TrainingError as exc:
            return self._error(409, str(exc))
        return self._error(404, "Not found")

    def _open_study_scene(self, task_id: str, *, reset: bool = False, only_if_different: bool = False) -> dict:
        if task_id == "current":
            scene_path = ""
        else:
            _, base_id = split_trial_key(task_id)
            task = TASK_BY_ID.get(base_id)
            scene_path = (task or {}).get("scene_path") or ""
            if not scene_path:
                raise ValueError(f"Unknown task_id: {task_id}")
        if not port_open("127.0.0.1", BRIDGE_PORT):
            return {"ok": False, "offline": True, "error": "Unity isn't connected yet. Open the project in Unity first."}
        try:
            reply = bridge_request(
                {
                    "cmd": "open_scene",
                    "scene": scene_path,
                    "reset": bool(reset),
                    "only_if_different": bool(only_if_different),
                },
                port=BRIDGE_PORT,
                timeout=15.0,
            )
        except (OSError, ValueError) as exc:
            return {"ok": False, "offline": True, "error": f"Unity didn't answer: {exc}"}
        if not isinstance(reply, dict):
            return {"ok": False, "error": "Unexpected reply from Unity bridge."}
        return reply

    def _reset_all_study_scenes(self, open_task_id: str | None = "W0") -> dict:
        task = TASK_BY_ID.get(open_task_id or "W0") or TASK_BY_ID.get("W0") or {}
        scene_path = task.get("scene_path") or ""
        if not port_open("127.0.0.1", BRIDGE_PORT):
            return {"ok": False, "offline": True, "error": "Unity isn't connected yet. Open the project in Unity first."}
        try:
            reply = bridge_request(
                {
                    "cmd": "reset_all_scenes",
                    "scene": scene_path,
                },
                port=BRIDGE_PORT,
                timeout=25.0,
            )
        except (OSError, ValueError) as exc:
            return {"ok": False, "offline": True, "error": f"Unity didn't answer: {exc}"}
        if not isinstance(reply, dict):
            return {"ok": False, "error": "Unexpected reply from Unity bridge."}
        return reply

    def _study_unity(self) -> StudyUnity:
        if not port_open("127.0.0.1", BRIDGE_PORT):
            raise StudyNotReady("Unity isn't connected. Open the study project in Unity and retry.")
        return StudyUnity(bridge_request, vr=self.center.app_mode == "test_3d")

    def _prepare_study_room(self, trial: dict, *, start: bool = False, recording: bool = False) -> dict:
        unity = self._study_unity()
        scene = trial["scene_path"]
        # Manual recording in a running trial must never change its room or restart Play.
        if recording and trial["status"] == "running":
            self.center.verify_study_ready(unity, scene)
            return {"ok": True, "scene": scene}
        # Browsing the second block must not erase an earlier trial's work. Apply its
        # protocol reset only when actually starting the new attempt, before timing.
        reset = start and trial["block_index"] >= 2
        result = unity.prepare(scene, reset=reset, reconnect=not (start or recording))
        self.center.switch_practice(False)
        if trial["modality"] in ("voice_only", "voice_gaze"):
            mode = MODALITY_META[trial["modality"]]["gaze_mode"]
            if mode != self.center.ctx.settings.gaze_mode:
                self.center.update_settings({"gaze_mode": mode})
        if start or recording:
            self.center.verify_study_ready(unity, scene)
        return result

    def _study_post(self, path: str, body: dict) -> None:
        study = self.center.study
        testing = self.center.app_mode in ("test_2d", "test_3d")
        try:
            if path == "/api/study/scene":
                task_id = body.get("task_id")
                _, base_id = split_trial_key(task_id) if isinstance(task_id, str) else (None, "")
                if not isinstance(task_id, str) or (task_id != "current" and base_id not in TASK_BY_ID):
                    return self._error(400, "Send {\"task_id\": \"W0\"|\"T1\"|\"T2\"|\"T3\"|\"T4\"|\"current\"}")
                reset = bool(body.get("reset", False))
                only_if_different = bool(body.get("only_if_different", False))
                sess = study.snapshot()["session"]
                if testing and sess and (sess["active_task_id"] or sess["recording_task_id"]):
                    raise ValueError("Finish the running trial and stop recording before changing scenes.")
                if testing and base_id == "W0":
                    self.center.switch_practice(True)
                    reply = self._study_unity().prepare(TASK_BY_ID["W0"]["scene_path"], reset=reset, reconnect=True)
                    if not reset:
                        reply["voice_auto"] = self.center.ensure_voice_started()
                elif testing and sess and not sess["ended_at"]:
                    if reset:
                        scene = TASK_BY_ID[base_id]["scene_path"] if base_id in TASK_BY_ID else ""
                        reply = self._study_unity().prepare(scene, reset=True)
                    else:
                        selected = body.get("trial_key") or task_id
                        if not isinstance(selected, str):
                            raise ValueError("Choose a valid trial.")
                        trial = study.prepare_trial(selected)
                        if trial["task_id"] != base_id:
                            raise ValueError("The trial and room don't match.")
                        leaving_practice = self.center.practice
                        reply = self._prepare_study_room(trial)
                        if leaving_practice:
                            reply["voice_auto"] = self.center.ensure_voice_started()
                elif testing and not reset and base_id in TASK_BY_ID:
                    if self.center.practice and self.center.voice is not None:
                        self.center.voice_stop()
                    reply = self._study_unity().prepare(TASK_BY_ID[base_id]["scene_path"], reconnect=True)
                else:
                    reply = self._open_study_scene(task_id, reset=reset, only_if_different=only_if_different)
                scene_path = TASK_BY_ID[base_id]["scene_path"] if base_id in TASK_BY_ID else reply.get("scene", "")
                if not reply.get("ok"):
                    status = 503 if reply.get("offline") else 400
                    return self._json(status, {"ok": False, "task_id": task_id, "scene_path": scene_path, **reply})
                if reset and body.get("reset_voice", False):
                    try:
                        self.center.voice_call("reset_conversation")
                    except Exception:  # noqa: BLE001 - voice may be off
                        pass
                return self._json(200, {"ok": True, "task_id": task_id, "scene_path": scene_path, **reply})
            if path == "/api/study/reset_scenes":
                open_task_id = body.get("open_task_id") or "W0"
                if not isinstance(open_task_id, str) or open_task_id not in TASK_BY_ID:
                    return self._error(400, "open_task_id must be one of W0, T1, T2, T3, T4")
                sess = study.snapshot()["session"]
                if testing and sess and not sess["ended_at"]:
                    if sess["active_task_id"] or sess["recording_task_id"]:
                        raise ValueError("Finish the running trial and stop recording before resetting scenes.")
                    if open_task_id == "W0":
                        self.center.switch_practice(True)
                    reply = self._study_unity().prepare(TASK_BY_ID[open_task_id]["scene_path"], reset_all=True)
                else:
                    reply = self._reset_all_study_scenes(open_task_id)
                if not reply.get("ok"):
                    status = 503 if reply.get("offline") else 400
                    return self._json(status, {"ok": False, "open_task_id": open_task_id, **reply})
                voice_reset = False
                if body.get("reset_voice", True):
                    try:
                        self.center.voice_call("reset_conversation")
                        voice_reset = True
                    except Exception:  # noqa: BLE001 - voice may be off
                        pass
                return self._json(200, {"ok": True, "open_task_id": open_task_id, "voice_reset": voice_reset, **reply})
            if path == "/api/study/session":
                action = body.get("action")
                if action == "end":
                    snap = study.end_session()
                    if self.center.app_mode in ("test_2d", "test_3d"):
                        if self.center.practice:
                            self.center.voice_stop()
                        else:
                            self.center.switch_practice(True)
                    return self._json(200, snap)
                if action in ("update", "withdraw"):
                    update_kwargs = {
                        k: body[k]
                        for k in (
                            "interruption_text",
                            "protocol_deviation",
                            "quality_issue",
                            "data_missing_flag",
                            "withdrawn",
                            "withdraw_stage",
                            "withdraw_reason",
                            "experimenter_id",
                            "observer_id",
                            "device_2d",
                            "device_3d",
                            "record_screen",
                            "record_audio",
                        )
                        if k in body
                    }
                    if action == "withdraw" and "withdrawn" not in update_kwargs:
                        update_kwargs["withdrawn"] = True
                    return self._json(200, study.update_session(**update_kwargs))
                current = study.snapshot()["session"]
                if current and current["ended_at"] is None:
                    raise ValueError("End the current participant session before starting another.")
                initial = body.get("initial_trial_key")
                block, room = split_trial_key(initial) if isinstance(initial, str) else (None, "")
                plan = MODALITY_PLANS.get(body.get("modality_plan") or "both_voice_first", {})
                if initial is not None and (room not in TASK_BY_ID or not TASK_BY_ID[room]["scored"]
                                            or (block and block not in plan.get("blocks", ()))):
                    raise ValueError("Choose a valid initial study room.")
                start_kwargs: dict = {}
                for k in ("modality_plan", "experimenter_id", "observer_id", "device_2d", "device_3d", "scene_version"):
                    if k in body and body[k] is not None:
                        start_kwargs[k] = body[k]
                if "record_screen" in body:
                    start_kwargs["record_screen"] = body["record_screen"]
                if "record_audio" in body:
                    start_kwargs["record_audio"] = body["record_audio"]
                if "gaze_mode" in body and body["gaze_mode"] is not None:
                    self.center.update_settings({"gaze_mode": body["gaze_mode"]})
                    start_kwargs["gaze_mode"] = self.center.ctx.settings.gaze_mode
                snap = study.start_session(
                    participant_id=str(body.get("participant_id", "")),
                    experience=str(body.get("experience", "novice")),
                    order_index=body.get("order_index", 0),
                    **start_kwargs,
                )
                # Sync live gaze_mode to match the session's initial modality block.
                sess = snap.get("session") or {}
                if sess.get("gaze_mode") and sess["gaze_mode"] != self.center.ctx.settings.gaze_mode:
                    try:
                        self.center.update_settings({"gaze_mode": sess["gaze_mode"]})
                    except ValueError:
                        pass
                if testing:
                    # Start voice after Play reloads the bridge so its first ping is reliable.
                    # Keep the participant form recoverable if the headset isn't connected.
                    try:
                        scene_auto = self._prepare_study_room(study.prepare_trial(initial or sess["trial_order"][0]))
                    except (StudyNotReady, OSError, ValueError) as exc:
                        scene_auto = {"ok": False, "error": str(exc)}
                    snap = study.snapshot()
                    snap["scene_auto"] = scene_auto
                    snap["voice_auto"] = self.center.ensure_voice_started()
                return self._json(200, snap)
            if path == "/api/study/task":
                action = body.get("action")
                task_id = body.get("trial_key") or body.get("task_id")
                if not isinstance(action, str) or not isinstance(task_id, str):
                    return self._error(400, "Send {\"action\": \"…\", \"task_id\": \"…\"}")
                task_kwargs = {
                    k: body[k]
                    for k in (
                        "modality",
                        "wrong_object_edits",
                        "wrong_object_edit_count",
                        "unintended_change_count",
                        "wrong_attribute_or_value",
                        "retry_count",
                        "repair_count",
                        "rescue",
                        "technical_failure",
                        "scored_by",
                        "notes",
                        "goals",
                    )
                    if k in body
                }
                if testing and action in ("start", "reset"):
                    trial = study.prepare_trial(task_id, modality=task_kwargs.pop("modality", None), reset=action == "reset")
                    task_id = trial["trial_key"]
                    if action == "start":
                        self._prepare_study_room(trial, start=True)
                snap = study.task_action(action, task_id, **task_kwargs)
                if testing and action == "reset":
                    # Resetting a running trial stops its recorder before the scene changes.
                    self._study_unity().prepare(trial["scene_path"], reset=True)
                    snap = study.snapshot()
                return self._json(200, snap)
            if path == "/api/study/recording":
                action = body.get("action")
                task_id = body.get("trial_key") or body.get("task_id")
                modality = body.get("modality")
                if not isinstance(action, str):
                    return self._error(400, "Send {\"action\": \"start\"|\"stop\"}")
                if task_id is not None and not isinstance(task_id, str):
                    return self._error(400, "task_id must be text")
                if testing and action == "start":
                    trial = study.prepare_trial(task_id, modality=modality, recording=True)
                    self._prepare_study_room(trial, recording=True)
                    task_id, modality = trial["trial_key"], None
                return self._json(200, study.recording_action(action, task_id=task_id, modality=modality))
        except (StudyNotReady, OSError) as exc:
            return self._error(503, str(exc))
        except ValueError as exc:
            return self._error(400, str(exc))
        return self._error(404, "Not found")

    def do_POST(self) -> None:  # noqa: N802
        if not self._host_ok() or not self._write_ok():
            return self._reject_write()
        raw = self._read_body()
        if raw is None:  # answered already (bad or oversized body)
            return None
        path = urlsplit(self.path).path
        if path.startswith("/api/voice/"):
            body = self._parse_json(raw)
            if body is None:
                return self._error(400, "Send a JSON object")
            return self._voice_post(path, body)
        if path.startswith("/api/study/"):
            body = self._parse_json(raw)
            if body is None:
                return self._error(400, "Send a JSON object")
            # Notes and scoring can come from an input's blur just before a button click.
            # They are already serialized by StudyTracker and must not consume that click.
            if (path == "/api/study/task" and body.get("action") == "adjust") or (
                path == "/api/study/session" and body.get("action") == "update"
            ):
                return self._study_post(path, body)
            if not self.center.study_transition.acquire(blocking=False):
                return self._error(409, "A study operation is in progress. Wait for it to finish.")
            try:
                return self._study_post(path, body)
            finally:
                self.center.study_transition.release()
        if path.startswith("/api/mlagents/"):
            body = self._parse_json(raw)
            if body is None:
                return self._error(400, "Send a JSON object")
            return self._mlagents_post(path, body)
        provider = _PROVIDER_PATH.fullmatch(path)
        if provider and provider.group(2) != "/models":
            body = self._parse_json(raw) if raw.strip() else {}
            if body is None:
                return self._error(400, "Send a JSON object")
            try:
                if provider.group(2) == "/remove":
                    return self._json(200, self.center.remove_provider(provider.group(1)))
                return self._json(200, self.center.save_provider(provider.group(1), body))
            except KeyError:
                return self._error(404, "Unknown provider")
            except ValueError as exc:
                return self._error(400, str(exc))
        if path == "/api/gaze/page":
            body = self._parse_json(raw)
            if body is None:
                return self._error(400, "Send a JSON object")
            try:
                self.center.gaze_page(body)
            except KeyError:
                return self._error(404, "Not found")
            return self._json(202, {"ok": True})
        match = _ACTION_PATH.fullmatch(path)
        if not match:
            return self._error(404, "Not found")
        try:
            job = self.center.run_action(*match.groups(), self._parse_json(raw))
        except KeyError:
            return self._error(404, "Unknown component")
        except ValueError as exc:
            return self._error(400, str(exc))
        except JobAlreadyRunning as exc:
            return self._error(409, "Already running", job_id=exc.job_id)
        return self._json(202, {"job": job.to_dict()})

    def do_PUT(self) -> None:  # noqa: N802
        if not self._host_ok() or not self._write_ok():
            return self._reject_write()
        raw = self._read_body()
        if raw is None:
            return None
        if urlsplit(self.path).path != "/api/settings":
            return self._error(404, "Not found")
        body = self._parse_json(raw)
        if body is None:
            return self._error(400, "Send a JSON object")
        try:
            return self._json(200, self.center.update_settings(body))
        except ValueError as exc:
            return self._error(400, str(exc))


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows, address reuse can silently send warm-up and recording requests
    # to different dashboards listening on the very same port.
    allow_reuse_address = sys.platform != "win32"

    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # HTTPServer resolves the bound address with getfqdn(), which can block
        # on a machine's DNS configuration. This local API needs only its address.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address) -> None:
        # A browser closing a tab mid-request is routine; anything else is worth printing.
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def make_server(center: ControlCenter, host: str = "127.0.0.1", port: int = 8977) -> ThreadingHTTPServer:
    handler = type("GazeVoiceHandler", (_Handler,), {"center": center})
    server = _Server((host, port), handler)
    center.url = f"http://127.0.0.1:{server.server_address[1]}"  # the Unity MCP server voice starts calls back here
    return server
