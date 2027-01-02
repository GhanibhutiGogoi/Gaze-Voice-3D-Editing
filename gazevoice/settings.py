"""User settings, stored as JSON in the app folder."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from typing import Any, Mapping

from .providers import THINKING, ProviderConfig
from .platforms import is_windows

BUILTIN_SOURCES = ("auto", "claude", "codex", "gemini")  # "auto" = Claude Code, Codex, then Antigravity (agy)
API_THINKING = tuple(dict.fromkeys(value for values in THINKING.values() for value in values))
STT_ENGINES = ("sensevoice", "parakeet", "whisper")
STT_LANGUAGES = ("auto", "en", "zh")  # bilingual EN+中文 by default
GAZE_MODES = ("off", "shadow", "on")  # shadow = watch and record where you looked, but change nothing
GAZE_SOURCES = ("camera", "mouse", "head")  # mouse = pointer, head = Unity camera Z-axis center gaze
# Unity VR is Unity with the person in a headset: Unity plays the scene to it, and a controller talks and points.
VOICE_HOSTS = ("blender", "unity", "unity_vr")
# Claude Code models by full name; "default" leaves the choice to Claude Code.
CLAUDE_MODELS = ("default", "claude-fable-5-1", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")
EFFORTS = ("default", "low", "medium", "high", "xhigh", "max")  # how much Claude thinks (`claude --effort`)
_RENAMED_MODELS = {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5"}
_LEGACY_GEMINI_MODELS = frozenset({
    "gemini-2.5-pro",
    "gemini-2.5-flash",
    "gemini-3-pro-preview",
    "gemini-3-flash-preview",
})


@dataclass(frozen=True)
class Settings:
    voice_host: str = "blender"
    unity_mcp_command: str = ""
    unity_mcp_args: tuple = ()
    unity_project: str = ""  # "" = none yet; otherwise the absolute path of a Unity project
    unity_vr_project: str = ""  # Unity VR's own project, made from Unity's VR template; never the Unity one
    stt_engine: str = "parakeet"
    stt_language: str = "auto"  # "auto" = bilingual English + Chinese, "en" = English, "zh" = Chinese
    hands_free: bool = True  # always-on adaptive VAD listening (no button required)
    fast_router: bool = True  # System 1 classifier (Laya Multilingual / rules): drop chatter & run simple edits without LLM
    router_url: str = ""  # optional remote laya-serve or Jev /v1/systemone URL; "" = local Laya worker
    mic_device: str = ""  # "" = auto (prefer the built-in mic); otherwise an AVFoundation index
    camera_device: str = ""  # "" = auto (the Mac's own camera); otherwise the camera's name, since its number moves
    gaze_mode: str = "off"
    gaze_source: str = "camera"
    gaze_pictures: bool = False  # describe a big unnamed part from a picture of it; each one uses a little of the plan
    # Each step has a source (a built-in brain or a provider id) and remembers its choices for both kinds.
    editor_source: str = "auto"
    editor_model: str = "default"
    editor_effort: str = "default"
    editor_gemini_model: str = "default"
    editor_api_model: str = ""
    editor_api_thinking: str = "default"
    refiner_source: str = "auto"
    refiner_model: str = "claude-haiku-5-5"  # the cleanup step should be quick
    refiner_effort: str = "default"
    refiner_gemini_model: str = "default"
    refiner_api_model: str = ""
    refiner_api_thinking: str = "off"  # on DeepSeek the default is long reasoning; cleanup should be quick
    providers: tuple = ()  # ProviderConfig.to_dict() per saved provider; keys live in the Keychain

    def to_dict(self) -> dict:
        return asdict(self)


def editor_host(voice_host: str) -> str:
    """The editor that takes the edits: Unity VR edits Unity."""
    return "unity" if voice_host == "unity_vr" else voice_host


def project_key(voice_host: str) -> str:
    """The setting that holds the Unity project for this host: Unity VR keeps its own."""
    return "unity_vr_project" if voice_host == "unity_vr" else "unity_project"


def unity_project_of(settings: Settings) -> str:
    """The Unity project the host in use edits, or "" when there is none yet."""
    return getattr(settings, project_key(settings.voice_host))


def provider_ids(settings: Settings) -> set[str]:
    return {p["id"] for p in settings.providers}


def _providers(value: Any) -> tuple:
    if not isinstance(value, (list, tuple)):
        raise ValueError("providers must be a list")
    configs = tuple(ProviderConfig.from_dict(item).to_dict() for item in value)
    if len({c["id"] for c in configs}) != len(configs):
        raise ValueError("Two providers have the same id")
    return configs


def _check(key: str, value: Any) -> None:
    if key == "voice_host" and value not in VOICE_HOSTS:
        raise ValueError("voice_host must be blender, unity or unity_vr")
    if key == "unity_mcp_command" and not (isinstance(value, str) and len(value) <= 500 and value.isprintable()):
        raise ValueError("unity_mcp_command must be a command path")
    if key == "unity_mcp_args" and not (
        isinstance(value, (list, tuple)) and len(value) <= 64
        and all(isinstance(item, str) and len(item) <= 1000 and item.isprintable() for item in value)
    ):
        raise ValueError("unity_mcp_args must be a list of command arguments")
    if key in ("unity_project", "unity_vr_project") and not (
        isinstance(value, str) and len(value) <= 1024 and value.isprintable() and (value == "" or Path(value).is_absolute())
    ):
        raise ValueError(f"{key} must be an absolute folder path")
    if key in ("editor_source", "refiner_source") and not (isinstance(value, str) and value):
        raise ValueError(f"{key} must be a source name")
    if key in ("editor_api_model", "refiner_api_model") and not (
        isinstance(value, str) and len(value) <= 120 and value.isprintable()
    ):
        raise ValueError(f"{key} must be a model name")
    if key in ("editor_api_thinking", "refiner_api_thinking") and value not in API_THINKING:
        raise ValueError(f"{key} must be one of {', '.join(API_THINKING)}")
    if key == "stt_engine" and value not in STT_ENGINES:
        raise ValueError(f"stt_engine must be one of {', '.join(STT_ENGINES)}")
    if key == "stt_language" and value not in STT_LANGUAGES:
        raise ValueError(f"stt_language must be one of {', '.join(STT_LANGUAGES)}")
    if key == "hands_free" and not isinstance(value, bool):
        raise ValueError("hands_free must be true or false")
    if key == "fast_router" and not isinstance(value, bool):
        raise ValueError("fast_router must be true or false")
    if key == "router_url" and not (
        isinstance(value, str) and len(value) <= 500 and value.isprintable()
        and (value == "" or value.startswith(("http://", "https://")))
    ):
        raise ValueError('router_url must be "" (local Laya) or an http(s):// /v1/systemone URL')
    if key == "gaze_mode" and value not in GAZE_MODES:
        raise ValueError(f"gaze_mode must be one of {', '.join(GAZE_MODES)}")
    if key == "gaze_source" and value not in GAZE_SOURCES:
        raise ValueError(f"gaze_source must be one of {', '.join(GAZE_SOURCES)}")
    if key == "gaze_pictures" and not isinstance(value, bool):
        raise ValueError("gaze_pictures must be true or false")
    if key == "mic_device" and not (isinstance(value, str) and len(value) <= 1024 and
                                   (value == "" or value.isdigit() or (is_windows() and value.isprintable()))):
        raise ValueError('mic_device must be "" (auto) or a valid device identifier from Routing')
    if key == "camera_device" and not (isinstance(value, str) and len(value) <= 200 and value.isprintable()):
        raise ValueError('camera_device must be "" (auto) or a camera name')
    if key in ("editor_gemini_model", "refiner_gemini_model") and not (
        isinstance(value, str) and 1 <= len(value) <= 120 and value.isprintable()
    ):
        raise ValueError(f"{key} must be 'default' or a Gemini model name")
    if key in ("editor_model", "refiner_model") and value not in CLAUDE_MODELS:
        raise ValueError(f"{key} must be one of {', '.join(CLAUDE_MODELS)}")
    if key in ("editor_effort", "refiner_effort") and value not in EFFORTS:
        raise ValueError(f"{key} must be one of {', '.join(EFFORTS)}")


def update_settings(settings: Settings, changes: Mapping[str, Any]) -> Settings:
    known = {f.name for f in fields(Settings)}
    unknown = sorted(set(changes) - known)
    if unknown:
        raise ValueError(f"Unknown setting: {', '.join(unknown)}")
    changes = dict(changes)
    if "unity_mcp_args" in changes:
        changes["unity_mcp_args"] = tuple(changes["unity_mcp_args"])
    if "providers" in changes:
        changes["providers"] = _providers(changes["providers"])
    for key, value in changes.items():
        _check(key, value)
    updated = replace(settings, **changes)
    sources = set(BUILTIN_SOURCES) | provider_ids(updated)
    for key in ("editor_source", "refiner_source"):
        if getattr(updated, key) not in sources:
            raise ValueError(f"{key} must be one of {', '.join(sorted(sources))}")
    return updated


def load_settings(path: Path) -> Settings:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Settings()
    if not isinstance(raw, dict):
        return Settings()
    settings = Settings()
    if isinstance(raw.get("providers"), list):  # first, so sources can point at them; bad entries drop alone
        good = []
        for item in raw["providers"]:
            try:
                good.append(ProviderConfig.from_dict(item).to_dict())
            except ValueError:
                continue
        try:
            settings = replace(settings, providers=_providers(good))
        except ValueError:
            pass
    if raw.get("brain") in BUILTIN_SOURCES and "editor_source" not in raw and "refiner_source" not in raw:
        raw = {**raw, "editor_source": raw["brain"], "refiner_source": raw["brain"]}  # saved before per-step sources
    for f in fields(Settings):
        if f.name in raw and f.name != "providers":
            value = raw[f.name]
            if f.name == "unity_mcp_args" and isinstance(value, list):
                value = tuple(value)
            if f.name in ("editor_model", "refiner_model") and value in _RENAMED_MODELS:
                value = _RENAMED_MODELS[value]  # saved before models were chosen by full name
            if f.name in ("editor_gemini_model", "refiner_gemini_model") and value in _LEGACY_GEMINI_MODELS:
                value = "default"  # migrated from deprecated npm gemini-cli slugs to Antigravity (agy)
            try:
                settings = update_settings(settings, {f.name: value})
            except ValueError:
                continue
    return settings


def save_settings(path: Path, settings: Settings) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".settings-", suffix=".json")
    with os.fdopen(fd, "w") as handle:
        json.dump(settings.to_dict(), handle, indent=2)
    os.replace(tmp, path)
