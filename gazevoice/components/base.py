"""What every component card is made of: a health check and some actions."""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import ClassVar, Iterable, Sequence

from ..jobs import Job, JobError
from ..mlagents import Training
from ..paths import AppPaths
from ..probes import ProbeCache
from ..runner import CommandResult, CommandRunner
from ..settings import Settings


class Health(str, Enum):
    MISSING = "missing"
    INSTALLED = "installed"
    READY = "ready"
    ERROR = "error"
    CHECKING = "checking"  # the check hasn't answered yet (a busy Mac); never a fault


@dataclass(frozen=True)
class ActionSpec:
    id: str
    label: str
    confirm: str | None = None
    uses_plan: bool = False  # spends some of the user's Claude/Codex usage
    href: str | None = None  # the key opens this page, and the action is started from there

    def to_dict(self) -> dict:
        return {"id": self.id, "label": self.label, "confirm": self.confirm, "uses_plan": self.uses_plan,
                "href": self.href}


@dataclass(frozen=True)
class ComponentState:
    id: str
    name: str
    role: str
    health: Health
    summary: str
    details: tuple[tuple[str, str], ...] = ()
    actions: tuple[ActionSpec, ...] = ()
    provider: dict | None = None  # API provider units: what the dashboard's key form needs (never the key)
    run: dict | None = None  # the ML-Agents unit: {"run_id", "serial", "state", "listening"} of its run, None when idle
    reports_run: bool = False  # the unit has runs, so `run` is in its dict even while it is None

    def offers(self, action_id: str) -> bool:
        return any(a.id == action_id for a in self.actions)

    def detail(self, key: str) -> str | None:
        return next((v for k, v in self.details if k == key), None)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "role": self.role,
            "health": self.health.value,
            "summary": self.summary,
            "details": [[k, v] for k, v in self.details],
            "actions": [a.to_dict() for a in self.actions],
            **({"provider": self.provider} if self.provider is not None else {}),
            **({"run": self.run} if self.reports_run else {}),
        }


class CameraClaim:
    """Who is using the camera right now, if anyone: "voice", or "gaze" while it calibrates or tests.

    Voice and gaze calibration both open the camera, and a camera can only be opened once. Whoever takes it
    first has it until they give it back, and the other is told plainly instead of failing in a muddle.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._holder: str | None = None

    @property
    def holder(self) -> str | None:
        return self._holder

    def take(self, who: str) -> str | None:
        """Claim the camera. None means it is yours now; otherwise the name of whoever has it already."""
        with self._lock:
            if self._holder is None:
                self._holder = who
                return None
            return self._holder

    def release(self, who: str) -> None:
        """Give the camera back. Only the one holding it can, so a user that was refused can clean up safely."""
        with self._lock:
            if self._holder == who:
                self._holder = None


@dataclass
class Context:
    runner: CommandRunner
    paths: AppPaths
    settings: Settings
    probes: ProbeCache = field(default_factory=ProbeCache)
    camera: CameraClaim = field(default_factory=CameraClaim)
    training: Training | None = None  # the one ML-Agents training run; made here when not given
    app_mode: str = "product"

    def __post_init__(self) -> None:
        if self.training is None:
            self.training = Training(self.paths.logs)


class Component(ABC):
    id: ClassVar[str]
    name: ClassVar[str]
    role: ClassVar[str]
    reports_run: ClassVar[bool] = False  # a unit that trains: its state names the run (see ComponentState.run)

    def __init__(self, ctx: Context):
        self.ctx = ctx

    @property
    def runner(self) -> CommandRunner:
        return self.ctx.runner

    @property
    def paths(self) -> AppPaths:
        return self.ctx.paths

    @property
    def settings(self) -> Settings:
        return self.ctx.settings

    @abstractmethod
    def check(self) -> ComponentState:
        """Inspect this Mac and report the component's state. Must not change anything."""

    def probe(self, argv: Sequence[str], timeout: float = 15.0, ttl: float = 30.0) -> CommandResult:
        """Run a read-only status command for check(), shared and cached briefly. Never use in actions.

        Raises ProbeTimedOut if the command doesn't answer in time; the control center
        shows that unit as "Still checking…" instead of guessing.
        """
        return self.ctx.probes.run(self.runner, argv, timeout=timeout, ttl=ttl, raise_on_timeout=True)

    def state(
        self,
        health: Health,
        summary: str,
        details: Iterable[tuple[str, object]] = (),
        actions: Iterable[ActionSpec] = (),
        provider: dict | None = None,
        run: dict | None = None,
    ) -> ComponentState:
        return ComponentState(
            id=self.id,
            name=self.name,
            role=self.role,
            health=health,
            summary=summary,
            details=tuple((str(k), str(v)) for k, v in details),
            actions=tuple(actions),
            provider=provider,
            run=run,
            reports_run=self.reports_run,
        )

    def run_action(self, action: str, job: Job) -> dict | None:
        method = getattr(self, f"action_{action}", None)
        if not callable(method):
            raise JobError(f"Unknown action {action}")
        return method(job)
