"""Client wrappers for Laya System 1 intent routing (local worker or remote /v1/systemone API)."""

from __future__ import annotations

import itertools
import json
import os
import queue
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from ..laya_worker import ROUTING_QUESTIONS, build_state, parse_laya_result
from ..platforms import process_options, spawn

START_TIMEOUT = 120.0  # first cold load of PyTorch + 644 MB mmBERT on CPU can take 10-30s
CLASSIFY_TIMEOUT = 8.0


class LayaError(Exception):
    """The Laya intent router could not start or answer."""


@dataclass(frozen=True)
class LayaVerdict:
    """Calibrated System 1 routing verdict from Laya or Jev (/v1/systemone)."""

    is_command: float  # calibrated P(intentional 3D edit or walk command)
    intent: str  # "ignore" | "simple_edit" | "walk" | "complex_llm"
    intent_confidence: float
    probabilities: dict[str, float] = field(default_factory=dict)
    action_probabilities: dict[str, float] = field(default_factory=dict)
    seconds: float = 0.0
    backend: str = "laya"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "backend": self.backend,
            "is_command": self.is_command,
            "intent": self.intent,
            "intent_confidence": self.intent_confidence,
            "probabilities": dict(self.probabilities),
            "seconds": self.seconds,
        }
        if self.action_probabilities:
            out["action_probabilities"] = dict(self.action_probabilities)
        return out


class LayaService:
    """Long-lived local `laya_worker.py --serve` subprocess (model stays loaded in memory)."""

    def __init__(
        self,
        python: Path,
        worker: Path,
        model: str,
        env: Mapping[str, str] | None = None,
    ):
        self.python = Path(python)
        self.worker = Path(worker)
        self.model = model
        self.env = dict(env or {})
        self.proc: subprocess.Popen | None = None
        self.device: str = ""
        self._lock = threading.Lock()
        self._replies: queue.Queue[dict | None] = queue.Queue()
        self._stderr: list[str] = []
        self._ids = itertools.count(1)
        self._threads: list[threading.Thread] = []

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, timeout: float = START_TIMEOUT) -> float:
        if self.alive:
            return 0.0
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "USE_TF": "0", **self.env}
        argv = [str(self.python), str(self.worker), "--serve", "--model", self.model]
        self._replies = queue.Queue()
        self._stderr = []
        self.proc = spawn(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            **process_options(),
        )
        self._threads = [
            threading.Thread(target=self._read_stdout, args=(self.proc.stdout,), daemon=True),
            threading.Thread(target=self._read_stderr, args=(self.proc.stderr,), daemon=True),
        ]
        for t in self._threads:
            t.start()
        try:
            ready = self._replies.get(timeout=timeout)
        except queue.Empty:
            self.stop()
            raise LayaError("Laya intent router took too long to load.") from None
        if not ready or not ready.get("ready"):
            detail = self._error_detail()
            self.stop()
            raise LayaError(f"Laya intent router couldn't start: {detail}")
        self.device = str(ready.get("device") or "")
        return float(ready.get("load_seconds") or 0.0)

    def _read_stdout(self, pipe) -> None:
        try:
            for line in pipe:
                line = line.strip()
                if not line:
                    continue
                try:
                    self._replies.put(json.loads(line))
                except ValueError:
                    self._stderr.append(line)
        finally:
            self._replies.put(None)

    def _read_stderr(self, pipe) -> None:
        for line in pipe:
            self._stderr.append(line.rstrip())
            if len(self._stderr) > 80:
                del self._stderr[:-80]

    def _error_detail(self) -> str:
        tail = " ".join(self._stderr[-8:]).strip()
        return tail[-300:] if tail else f"worker exited ({self.proc.poll() if self.proc else '?'})"

    def classify(
        self,
        text: str,
        *,
        scene_objects: Sequence[str] = (),
        gaze: str = "",
        hands_free: bool = True,
        timeout: float = CLASSIFY_TIMEOUT,
    ) -> LayaVerdict | None:
        """Run one System 1 forward pass. Returns None on transient error so voice never blocks."""
        with self._lock:
            if not self.alive or self.proc is None or self.proc.stdin is None:
                return None
            rid = next(self._ids)
            payload = {
                "id": rid,
                "text": text,
                "scene_objects": list(scene_objects)[:25],
                "gaze": gaze,
                "hands_free": hands_free,
            }
            try:
                self.proc.stdin.write(json.dumps(payload) + "\n")
                self.proc.stdin.flush()
            except OSError:
                return None
            deadline = time.monotonic() + timeout
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    return None
                try:
                    reply = self._replies.get(timeout=left)
                except queue.Empty:
                    return None
                if reply is None:
                    return None
                if reply.get("id") != rid:
                    continue
                if reply.get("error"):
                    return None
                return LayaVerdict(
                    is_command=float(reply.get("is_command", 0.5)),
                    intent=str(reply.get("intent") or "complex_llm"),
                    intent_confidence=float(reply.get("intent_confidence", 0.0)),
                    probabilities=dict(reply.get("probabilities") or {}),
                    action_probabilities=dict(reply.get("action_probabilities") or {}),
                    seconds=float(reply.get("seconds") or 0.0),
                    backend="laya",
                )

    def stop(self) -> None:
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            try:
                proc.close_tree()
            except Exception:  # noqa: BLE001
                proc.kill()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                pass
        for t in self._threads:
            t.join(timeout=1.0)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                if stream and not stream.closed:
                    stream.close()
            except OSError:
                pass


class SystemOneHttpClient:
    """Optional HTTP client for a remote Jev or `laya-serve` endpoint (`POST /v1/systemone`)."""

    alive = True

    def __init__(self, endpoint_url: str, api_key: str = "", timeout: float = 5.0):
        base = endpoint_url.strip().rstrip("/")
        self.url = base if base.endswith("/v1/systemone") else f"{base}/v1/systemone"
        self.api_key = api_key.strip()
        self.timeout = timeout
        self.device = "remote"

    def start(self, timeout: float = 5.0) -> float:
        return 0.0

    def stop(self) -> None:
        return None

    def classify(
        self,
        text: str,
        *,
        scene_objects: Sequence[str] = (),
        gaze: str = "",
        hands_free: bool = True,
        timeout: float | None = None,
    ) -> LayaVerdict | None:
        began = time.monotonic()
        body = json.dumps({
            "state": build_state(text, scene_objects=list(scene_objects), gaze=gaze, hands_free=hands_free),
            "questions": ROUTING_QUESTIONS,
        }).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(self.url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            parsed = parse_laya_result(data)
            return LayaVerdict(
                is_command=parsed["is_command"],
                intent=parsed["intent"],
                intent_confidence=parsed["intent_confidence"],
                probabilities=parsed["probabilities"],
                action_probabilities=dict(parsed.get("action_probabilities") or {}),
                seconds=round(time.monotonic() - began, 3),
                backend="systemone",
            )
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            return None
