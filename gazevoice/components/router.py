"""Optional local System 1 intent router: Laya Multilingual (322M mmBERT-base, EN + 中文) in its own venv."""

from __future__ import annotations

import json
import os
from pathlib import Path

from ..jobs import Job, JobError
from ..laya_worker import DEFAULT_MODEL
from ..paths import AppPaths
from ..platforms import is_windows, venv_executable
from ..python_tools import ensure_uv, find_uv
from .base import ActionSpec, Component, ComponentState, Health
from .speech import VENV_PYTHON, hf_cached

WORKER = Path(__file__).resolve().parents[1] / "laya_worker.py"
LAYA_MODEL = DEFAULT_MODEL
LAYA_PACKAGES = ("laya>=0.7,<1",)


def laya_installed(paths: AppPaths, hf_home: Path | None = None) -> bool:
    """Whether Laya's private Python environment and cached multilingual checkpoint are present."""
    return venv_executable(paths.venvs / "laya").exists() and hf_cached(LAYA_MODEL, hf_home)


class LayaRouter(Component):
    id = "router"
    name = "Laya Intent Router"
    role = "Classifies speech locally (ignore chatter vs. fast tool vs. LLM)"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.hf_home: Path | None = None

    @property
    def venv(self) -> Path:
        return self.paths.venvs / "laya"

    @property
    def python(self) -> Path:
        return venv_executable(self.venv)

    @property
    def runtime_python(self) -> Path:
        """Prefer the optional CUDA installation without replacing the standard environment."""
        cuda = self.paths.venvs / "laya-cuda"
        packages = cuda / "Lib" / "site-packages"
        if (is_windows() and os.environ.get("GAZEVOICE_DEVICE", "").lower() != "cpu"
                and venv_executable(cuda).is_file() and (packages / "laya").is_dir()
                and (packages / "torch" / "lib" / "torch_cuda.dll").is_file()):
            return venv_executable(cuda)
        return self.python

    def _install_action(self) -> ActionSpec:
        return ActionSpec(
            "install",
            "Install Laya",
            confirm=(
                "Install Laya Multilingual (convaiinnovations/laya-multilingual)? "
                "This creates a private Python 3.12 environment, installs laya, and downloads "
                "the 644 MB multilingual System 1 classifier (EN + 中文). Optional — voice works "
                "even without it."
            ),
        )

    def _repair_action(self) -> ActionSpec:
        return ActionSpec(
            "repair",
            "Repair Laya",
            confirm=(
                "Repair Laya's private Python environment and re-download the 644 MB "
                "convaiinnovations/laya-multilingual model?"
            ),
        )

    def _uses_conda(self) -> bool:
        if not is_windows():
            return False
        try:
            config = (self.venv / "pyvenv.cfg").read_text(encoding="utf-8")
        except OSError:
            return False
        for line in config.splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "home":
                home = Path(value.strip())
                conda_names = {
                    "conda", "miniconda", "miniconda3", "anaconda", "anaconda3",
                    "miniforge", "miniforge3", "mambaforge",
                }
                return any(part.lower() in conda_names for part in home.parts) or (home / "conda-meta").is_dir()
        return False

    def check(self) -> ComponentState:
        details = [("Model", LAYA_MODEL), ("Mode", "Local System 1 (EN + 中文)")]
        if self.settings.router_url:
            details.append(("Endpoint", self.settings.router_url))
            return self.state(
                Health.READY,
                "Using remote System 1 endpoint (/v1/systemone)",
                details,
            )
        if not find_uv(self.runner, self.paths):
            return self.state(
                Health.MISSING,
                "Optional. Press Install Laya to run the local 322M System 1 intent classifier (uses rules fallback until installed).",
                details,
                [self._install_action()],
            )
        if self.python.exists() and self._uses_conda():
            return self.state(
                Health.MISSING,
                "Laya uses a Conda Python runtime whose Windows DLLs may conflict. Press Repair Laya.",
                details,
                [self._repair_action()],
            )
        if not self.python.exists():
            return self.state(
                Health.MISSING,
                "Optional. Install Laya Multilingual (~644 MB) for semantic chatter filtering & fast tool routing (EN + 中文).",
                details,
                [self._install_action()],
            )
        if not self.probe([str(self.python), "-c", "import laya, torch, transformers"], timeout=25, ttl=60).ok:
            return self.state(
                Health.MISSING,
                "Laya's packages could not load. Press Repair Laya.",
                details,
                [self._repair_action()],
            )
        if not hf_cached(LAYA_MODEL, self.hf_home):
            return self.state(
                Health.INSTALLED,
                "Laya is installed, but its 644 MB multilingual model isn't downloaded yet.",
                details,
                [self._install_action()],
            )
        return self.state(
            Health.READY,
            "Laya Multilingual ready (EN + 中文 System 1 router)",
            details,
            [ActionSpec("test", "Test"), self._repair_action()],
        )

    def action_install(self, job: Job) -> dict:
        return self._install(job, repair=False)

    def action_repair(self, job: Job) -> dict:
        return self._install(job, repair=True)

    def _install(self, job: Job, *, repair: bool = False) -> dict:
        uv = ensure_uv(self.runner, self.paths, job)
        steps = []
        repair_conda = self._uses_conda()
        if repair or not self.python.exists() or repair_conda:
            if self.venv.exists():
                if not ((self.venv / "pyvenv.cfg").is_file() or (self.venv.is_dir() and not any(self.venv.iterdir()))):
                    raise JobError(
                        f"{self.venv} isn't a Python environment, so it's left alone. "
                        "Move or delete that folder, then press Install Laya again."
                    )
                job.log(
                    "Rebuilding Laya's environment and downloading fresh model files."
                    if repair
                    else "Replacing the Conda-based Laya environment with an independent Python runtime."
                )
            steps.append((
                "Creating a Python 3.12 environment for Laya…",
                [uv, "venv", "--clear", "--python", VENV_PYTHON, str(self.venv)],
                3600,
            ))
        steps.append((
            "Installing laya (System 1 classifier + PyTorch)…",
            [uv, "pip", "install", "--python", str(self.python), *LAYA_PACKAGES],
            3600,
        ))
        steps.append((
            f"Downloading {LAYA_MODEL} (~644 MB)…",
            [
                str(self.python), str(WORKER),
                "--model", LAYA_MODEL,
                "--download-only",
                *(["--force-download"] if repair else []),
            ],
            6 * 3600,
        ))
        for message, argv, timeout in steps:
            job.log(message)
            options = {"env": {"UV_PYTHON_PREFERENCE": "only-managed"}} if is_windows() else {}
            code = self.runner.stream(argv, job.log, timeout=timeout, **options)
            if code != 0:
                raise JobError(f"{message.rstrip('…')} failed (exit {code}). See the log above.")
        return {"installed": True, "model": LAYA_MODEL}

    def action_test(self, job: Job) -> dict:
        job.log(f"Running Laya Multilingual ({LAYA_MODEL}) on EN + 中文 test utterances…")
        result = self.runner.run(
            [str(self.runtime_python), str(WORKER), "--model", LAYA_MODEL, "--test"],
            timeout=180,
            env={"HF_HUB_OFFLINE": "1", "USE_TF": "0"},
        )
        if not result.ok:
            detail = " ".join((result.stderr or result.stdout).split())[-300:]
            raise JobError(f"Laya test failed: {detail or f'exit {result.returncode}'}")
        try:
            reply = json.loads(result.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            detail = " ".join((result.stderr or result.stdout).split())[-300:]
            raise JobError(f"Laya test returned unreadable output: {detail}") from None
        job.log(f"Loaded on {reply.get('device', 'cpu')} in {reply.get('load_seconds')} s")
        for case in reply.get("cases") or []:
            ok = case.get("predicted") == case.get("expected")
            mark = "✓" if ok else "✗"
            job.log(
                f"  {mark} “{case['text']}” → {case['predicted']} "
                f"(expected={case['expected']}, cmd={case['is_command']}, conf={case['confidence']}, {case['ms']} ms)"
            )
        return reply
