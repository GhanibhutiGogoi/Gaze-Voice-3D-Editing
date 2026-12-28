"""The brain: the local Claude Code, Codex or Antigravity CLI (`agy`), on whatever subscription login it already has.

GazeVoice never asks for an API key. It only drives the `claude`, `codex` and `agy`
commands; for Antigravity, API key variables are stripped so it always uses the Google subscription login.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Mapping, Sequence

from ..blender_socket import port_open
from ..jobs import Job, JobError
from ..paths import AppPaths
from ..runner import CommandResult
from .base import ActionSpec, Component, ComponentState, Health
from .blender import find_blender
from .blender_mcp import ADDON_PORT, server_command, server_installed

TEST_PROMPT = "Reply with exactly the word: ready"
CONNECT_PROMPT = "Use the blender tools to count the objects in the open Blender scene. Reply with only the number."
BRAIN_ORDER = ("claude", "codex", "gemini")

# A headless Claude Code session that sees none of the user's global setup:
# no built-in tools, no plugins/hooks/skills from ~/.claude, no other MCP servers.
# Never `--bare`: it ignores the subscription login and wants an API key.
CLAUDE_ISOLATION = [
    "--tools", "",
    "--setting-sources", "project",
    "--disable-slash-commands",
    "--strict-mcp-config",
]

_CLAUDE_LOGINS = {
    "claude.ai": "Claude subscription",
    "oauth_token": "Claude subscription (token)",
    "api_key": "API key",
    "api_key_helper": "API key helper",
    "third_party": "cloud provider",
}
_CODEX_LOGIN = re.compile(r"^Logged in using (?P<method>.+?)(?:\s+-\s+.*)?$", re.MULTILINE)


def claude_headless_argv(prompt: str, extra: Sequence[str] = ()) -> list[str]:
    return ["claude", "-p", "--output-format", "json", *CLAUDE_ISOLATION, *extra, prompt]


_AGY_LOGIN = re.compile(r"Signed in as (?P<account>\S+)(?:\s+\((?P<method>[^)]+)\))?", re.IGNORECASE)
_AGY_INTERNAL_READ_TOOLS = frozenset({
    "read_file",
    "view_file",
    "list_dir",
    "find_by_name",
    "grep_search",
    "list_resources",
    "read_resource",
})


def agy_env(base: Mapping[str, str] | None = None) -> dict[str, str]:
    """Environment for Antigravity CLI (`agy`): strips API keys so it uses the Google subscription login only."""
    env = dict(os.environ)
    if base:
        env.update(base)
    env.pop("GEMINI_API_KEY", None)
    env.pop("GOOGLE_API_KEY", None)
    return env


def write_agy_workspace(
    work_dir: Path,
    system_prompt_file: Path | None = None,
    mcp_cmd: dict | None = None,
    server_name: str = "blender",
) -> tuple[Path, Path]:
    """Create an isolated Antigravity workspace with AGENTS.md, optional MCP config, and per-session settings."""
    work_dir = Path(work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    agents_md = work_dir / "AGENTS.md"
    if system_prompt_file is not None:
        instructions = Path(system_prompt_file).read_text(encoding="utf-8").strip()
        if mcp_cmd is not None:
            instructions += f"\n\nUse the `{server_name}` MCP server tools to inspect and edit the scene."
        else:
            instructions += "\n\nDo not call any tools. Reply directly in text."
        agents_md.write_text(instructions + "\n", encoding="utf-8")
    else:
        agents_md.unlink(missing_ok=True)

    mcp_path = work_dir / ".agents" / "mcp_config.json"
    if mcp_cmd is not None:
        mcp_path.parent.mkdir(parents=True, exist_ok=True)
        mcp_path.write_text(
            json.dumps({"mcpServers": {server_name: dict(mcp_cmd)}}, indent=2),
            encoding="utf-8",
        )
    else:
        mcp_path.unlink(missing_ok=True)

    settings_file = work_dir / ".agy-settings.json"
    settings_file.write_text(
        json.dumps({"trustedWorkspaces": [str(work_dir)], "modelProvider": ""}, indent=2),
        encoding="utf-8",
    )
    return work_dir, settings_file


def agy_headless_argv(
    prompt: str,
    settings_file: Path,
    *,
    model: str | None = None,
    allow_tools: bool = False,
    extra: Sequence[str] = (),
    command: Sequence[str] = ("agy",),
) -> list[str]:
    argv = [
        *command,
        "-p", prompt,
        "--output-format", "stream-json",
        "--disable-slash-commands",
        "--settings", str(settings_file),
    ]
    if allow_tools:
        argv.append("--dangerously-skip-permissions")
    if model and model != "default":
        argv += ["--model", model]
    if extra:
        argv += list(extra)
    return argv


def agy_stream_argv(
    settings_file: Path,
    *,
    model: str | None = None,
    allow_tools: bool = False,
    conversation_id: str | None = None,
    command: Sequence[str] = ("agy",),
) -> list[str]:
    argv = [
        *command,
        "--input-format", "stream-json",
        "--output-format", "stream-json",
        "--disable-slash-commands",
        "--settings", str(settings_file),
    ]
    if allow_tools:
        argv.append("--dangerously-skip-permissions")
    if model and model != "default":
        argv += ["--model", model]
    if conversation_id:
        argv += ["--conversation", conversation_id]
    return argv


def extract_agy_tool_name(update: Mapping[str, object]) -> str | None:
    """Return the normalized tool name for an `agy` tool step_update, ignoring internal schema/file reads."""
    tool_info = update.get("tool_info")
    info_dict = tool_info if isinstance(tool_info, dict) else {}
    raw = str(update.get("tool_name") or info_dict.get("name") or "")
    if not raw:
        return None
    if raw == "call_mcp_tool":
        params = info_dict.get("parameters")
        if isinstance(params, dict):
            unwrapped = params.get("ToolName") or params.get("tool_name")
            if isinstance(unwrapped, str) and unwrapped.strip():
                return unwrapped.strip()
        return "call_mcp_tool"
    if raw in _AGY_INTERNAL_READ_TOOLS:
        return None
    return raw.split("__")[-1] if raw.startswith("mcp__") else raw


def parse_agy_stream_json(text: str) -> tuple[str | None, str | None, list[str], str | None]:
    """Parse `agy --output-format stream-json` NDJSON -> (reply, conversation_id, tools, error)."""
    conversation_id: str | None = None
    tools: list[str] = []
    seen_steps: set[int] = set()
    deltas: list[str] = []
    response: str | None = None
    error: str | None = None

    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get("event")
        if kind == "init":
            cid = event.get("conversation_id")
            if isinstance(cid, str) and cid:
                conversation_id = cid
        elif kind == "step_update":
            update = event.get("step_update")
            if not isinstance(update, dict):
                continue
            step_type = update.get("step_type")
            if step_type == "tool":
                step_idx = update.get("step_index")
                if isinstance(step_idx, int) and step_idx in seen_steps:
                    continue
                name = extract_agy_tool_name(update)
                if name is not None:
                    if isinstance(step_idx, int):
                        seen_steps.add(step_idx)
                    tools.append(name)
            elif step_type == "agent_response":
                delta = update.get("text_delta")
                if isinstance(delta, str):
                    deltas.append(delta)
        elif kind == "result":
            result = event.get("result")
            if not isinstance(result, dict):
                continue
            cid = result.get("conversation_id") or event.get("conversation_id")
            if isinstance(cid, str) and cid:
                conversation_id = cid
            status = result.get("status")
            if status == "SUCCESS":
                res_text = result.get("response")
                if isinstance(res_text, str):
                    response = res_text
            else:
                err_obj = result.get("error")
                if isinstance(err_obj, str) and err_obj:
                    error = err_obj
                elif err_obj:
                    error = json.dumps(err_obj)
                elif error is None:
                    error = f"Antigravity failed with status {status}"
    final = response if response is not None and response.strip() else "".join(deltas)
    reply = final.strip() if final.strip() else None
    return reply, conversation_id, tools, error


_AGY_USAGE_PCT = re.compile(r"(?P<pct>\d{1,3})%")


def parse_agy_login_status(text: str) -> tuple[str | None, str | None]:
    """Parse `agy login --status` output -> (account, method)."""
    match = _AGY_LOGIN.search(text)
    if not match:
        return None, None
    return match.group("account"), match.group("method")


def parse_agy_usage_status(text: str) -> tuple[bool, str | None]:
    """Parse `agy usage` output (used by agy 1.5.25+) -> (signed_in, quota_summary)."""
    if not text or not text.strip():
        return False, None
    lower = text.lower()
    if any(tok in lower for tok in ("not signed in", "not logged in", "sign in required", "unauthenticated", "error:")):
        return False, None
    gemini_weekly = None
    any_quota = None
    for line in text.splitlines():
        ll = line.lower()
        if "limit remaining" not in ll and "gemini models" not in ll:
            continue
        m = _AGY_USAGE_PCT.search(line)
        if not m:
            continue
        pct = m.group("pct")
        if "gemini models" in ll and "weekly" in ll and gemini_weekly is None:
            gemini_weekly = f"Gemini {pct}% weekly"
        elif any_quota is None:
            any_quota = f"{pct}% remaining"
    if gemini_weekly or any_quota:
        return True, gemini_weekly or any_quota
    return False, None


def codex_exec_argv(prompt: str, extra: Sequence[str] = ()) -> list[str]:
    return ["codex", "exec", "--skip-git-repo-check", "--sandbox", "read-only", "--json", *extra, prompt]


def parse_codex_jsonl(text: str) -> str | None:
    """The last agent message in `codex exec --json` output."""
    reply = None
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        item = event.get("item")
        if event.get("type") == "item.completed" and isinstance(item, dict):
            if item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                reply = item["text"]
    return reply


def write_mcp_config(paths: AppPaths, server_cmd: dict, server_name: str = "blender") -> Path:
    """The --mcp-config file that gives a headless brain one host's MCP server."""
    path = paths.root / f"mcp-{server_name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"mcpServers": {server_name: server_cmd}}, indent=2))
    return path


def _toml(value) -> str:
    """A TOML literal for `codex -c key=value` (JSON strings and arrays are valid TOML)."""
    if isinstance(value, dict):
        return "{" + ", ".join(f"{k} = {_toml(v)}" for k, v in value.items()) + "}"
    return json.dumps(value)


def codex_mcp_args(cmd: dict, server_name: str = "blender") -> list[str]:
    """`-c` overrides that give one `codex exec` run one host's MCP server."""
    args = [
        "-c", f"mcp_servers.{server_name}.command={_toml(cmd['command'])}",
        "-c", f"mcp_servers.{server_name}.args={_toml(cmd['args'])}",
    ]
    if cmd.get("env"):
        args += ["-c", f"mcp_servers.{server_name}.env={_toml(cmd['env'])}"]
    return args


def pick_brain(states: Mapping[str, ComponentState], preference: str) -> str | None:
    """The first ready brain in preference order. A preferred brain that's still being
    checked blocks the fallback, so a slow Claude Code never flips the choice to Codex."""
    order = BRAIN_ORDER if preference == "auto" else (preference,)
    for brain in order:
        state = states.get(brain)
        if state is None:
            continue
        if state.health is Health.READY:
            return brain
        if state.health is Health.CHECKING:
            return None
    return None


def brain_pending(states: Mapping[str, ComponentState], preference: str) -> bool:
    """True when no brain is picked only because a preferred one hasn't answered yet."""
    order = BRAIN_ORDER if preference == "auto" else (preference,)
    for brain in order:
        state = states.get(brain)
        if state is None:
            continue
        if state.health is Health.READY:
            return False
        if state.health is Health.CHECKING:
            return True
    return False


STEPS = ("refiner", "editor")


def resolve_sources(states: Mapping[str, ComponentState], settings) -> dict[str, str | None]:
    """Each step's brain: "claude" or "codex", a provider id, or None when no built-in brain is ready.

    A provider id is returned whether or not it has a key; readiness says what's missing.
    """
    resolved: dict[str, str | None] = {}
    for step in STEPS:
        source = getattr(settings, f"{step}_source")
        resolved[step] = pick_brain(states, source) if source in ("auto", *BRAIN_ORDER) else source
    return resolved


def sources_pending(states: Mapping[str, ComponentState], settings) -> bool:
    """True when a step has no brain only because a preferred one hasn't answered yet."""
    sources = {getattr(settings, f"{step}_source") for step in STEPS}
    return any(brain_pending(states, source) for source in sources if source in ("auto", *BRAIN_ORDER))


def _tail(text: str, limit: int = 300) -> str:
    text = " ".join(text.split())
    return text[-limit:] if text else "no output"


def _first_token(text: str) -> str | None:
    parts = text.split()
    return parts[0] if parts else None


def claude_reply(result: CommandResult) -> str:
    """The text of a `claude -p --output-format json` run, or a JobError."""
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        raise JobError(f"Claude Code didn't answer: {_tail(result.stderr or result.stdout)}")
    if payload.get("is_error"):
        raise JobError(f"Claude Code reported an error: {payload.get('result') or 'unknown error'}")
    reply = payload.get("result")
    if not isinstance(reply, str):
        raise JobError("Claude Code returned no text")
    return reply.strip()


class _Brain(Component):
    """Shared by both CLIs: the Blender connection check is offered once MCP is reachable."""

    connect_label = "Connect to Blender"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.addon_port = ADDON_PORT

    def mcp_reachable(self) -> bool:
        return server_installed(self.paths) and port_open("127.0.0.1", self.addon_port)

    def brain_actions(self) -> list[ActionSpec]:
        actions = [ActionSpec("test", "Test", uses_plan=True)]
        if self.mcp_reachable():
            actions.append(ActionSpec("connect_blender", self.connect_label, uses_plan=True))
        return actions

    def server_cmd(self) -> dict:
        return server_command(self.paths, find_blender(self.runner))


class ClaudeCode(_Brain):
    id = "claude"
    name = "Claude Code"
    role = "Brain · first choice"

    def check(self) -> ComponentState:
        if not self.runner.which("claude"):
            return self.state(Health.MISSING, "Install Claude Code (claude.com/code), then log in once.")
        version = _first_token(self.probe(["claude", "--version"], ttl=600).stdout)
        details: list[tuple[str, str]] = [("Version", version or "unknown")]
        status = self.probe(["claude", "auth", "status"])
        try:
            method = json.loads(status.stdout).get("authMethod")
        except (ValueError, AttributeError):
            method = None
        if status.ok and method and method != "none":
            login = _CLAUDE_LOGINS.get(method, method)
            return self.state(Health.READY, f"Logged in · {login}", details, self.brain_actions())
        return self.state(Health.INSTALLED, "Not logged in. Run `claude auth login` in Terminal.", details)

    def _ask(self, job: Job, prompt: str, extra: Sequence[str] = (), timeout: float = 120) -> dict:
        started = time.monotonic()
        result = self.runner.run(claude_headless_argv(prompt, extra), timeout=timeout, cwd=self.paths.work)
        seconds = round(time.monotonic() - started, 2)
        reply = claude_reply(result)
        job.log(f"Claude Code replied {reply!r} in {seconds}s")
        return {"reply": reply, "seconds": seconds}

    def action_test(self, job: Job) -> dict:
        job.log('Asking Claude Code to reply "ready" (uses a little of your plan)…')
        return self._ask(job, TEST_PROMPT)

    def action_connect_blender(self, job: Job) -> dict:
        config = write_mcp_config(self.paths, self.server_cmd())
        job.log("Asking Claude Code to count the scene's objects through the Blender tools (uses a little of your plan)…")
        extra = ["--mcp-config", str(config), "--allowedTools", "mcp__blender", "--max-turns", "6"]
        return self._ask(job, CONNECT_PROMPT, extra, timeout=180)


class Codex(_Brain):
    id = "codex"
    name = "Codex"
    role = "Brain · fallback"
    connect_label = "Connect to Blender (experimental)"

    def check(self) -> ComponentState:
        if not self.runner.which("codex"):
            return self.state(Health.MISSING, "Install Codex (the CLI), then run `codex login` once.")
        version_text = self.probe(["codex", "--version"], ttl=600).stdout.split()
        details: list[tuple[str, str]] = [("Version", version_text[-1] if version_text else "unknown")]
        status = self.probe(["codex", "login", "status"])
        match = _CODEX_LOGIN.search(f"{status.stdout}\n{status.stderr}")
        if match:
            method = match.group("method")
            login = "ChatGPT plan" if "ChatGPT" in method else ("API key" if "API key" in method else method)
            return self.state(Health.READY, f"Logged in · {login}", details, self.brain_actions())
        return self.state(Health.INSTALLED, "Not logged in. Run `codex login` in Terminal.", details)

    def _ask(self, job: Job, prompt: str, extra: Sequence[str] = (), timeout: float = 180) -> dict:
        started = time.monotonic()
        result = self.runner.run(codex_exec_argv(prompt, extra), timeout=timeout, cwd=self.paths.work)
        seconds = round(time.monotonic() - started, 2)
        reply = parse_codex_jsonl(result.stdout)
        if reply is None:
            raise JobError(f"Codex didn't answer: {_tail(result.stderr or result.stdout)}")
        job.log(f"Codex replied {reply.strip()!r} in {seconds}s")
        return {"reply": reply.strip(), "seconds": seconds}

    def action_test(self, job: Job) -> dict:
        job.log('Asking Codex to reply "ready" (uses a little of your plan)…')
        return self._ask(job, TEST_PROMPT)

    def action_connect_blender(self, job: Job) -> dict:
        extra = codex_mcp_args(self.server_cmd())
        job.log("Asking Codex to count the scene's objects through the Blender tools (experimental)…")
        return self._ask(job, CONNECT_PROMPT, extra, timeout=240)


class GeminiCLI(_Brain):
    id = "gemini"
    name = "Gemini (Antigravity)"
    role = "Brain · Antigravity subscription"
    connect_label = "Connect to Blender (experimental)"

    def check(self) -> ComponentState:
        if not self.runner.which("agy"):
            return self.state(
                Health.MISSING,
                "Install Antigravity CLI (antigravity.google), then run `agy login` once.",
            )
        version = _first_token(self.probe(["agy", "--version"], ttl=600).stdout)
        details: list[tuple[str, str]] = [("Version", version or "unknown")]
        status = self.probe(["agy", "login", "--status"], timeout=15)
        combined = f"{status.stdout}\n{status.stderr}"
        account, method = parse_agy_login_status(combined)
        if status.ok and (account or "signed in" in combined.lower()):
            if account:
                details.append(("Account", account))
            summary = f"Logged in · {method}" if method else "Logged in · Antigravity"
            return self.state(Health.READY, summary, details, self.brain_actions())
        if not status.ok and any(tok in combined.lower() for tok in ("unexpected argument", "unknown command", "unknown subcommand")):
            usage = self.probe(["agy", "usage"], timeout=15)
            u_text = f"{usage.stdout}\n{usage.stderr}"
            signed_in, quota = parse_agy_usage_status(u_text)
            if usage.ok and signed_in:
                if quota:
                    details.append(("Quota", quota))
                return self.state(Health.READY, "Logged in · Antigravity", details, self.brain_actions())
            if "could not verify" in u_text.lower() or "eof" in u_text.lower():
                return self.state(
                    Health.INSTALLED,
                    "Couldn't verify Antigravity login right now. Click Refresh to retry, or run `agy` in Terminal.",
                    details,
                )
            return self.state(
                Health.INSTALLED,
                "Not logged in. Open Antigravity or run `agy` in Terminal to sign in with Google.",
                details,
            )
        if "could not verify" in combined.lower():
            return self.state(
                Health.INSTALLED,
                "Couldn't verify Antigravity login right now. Click Refresh to retry, or run `agy login` in Terminal.",
                details,
            )
        return self.state(
            Health.INSTALLED,
            "Not logged in. Run `agy login` in Terminal and choose Continue with Google.",
            details,
        )

    def _ask(self, job: Job, prompt: str, *, mcp_cmd: dict | None = None, server_name: str = "blender",
             timeout: float = 180) -> dict:
        ws, settings_file = write_agy_workspace(
            self.paths.work / "agy-check",
            mcp_cmd=mcp_cmd,
            server_name=server_name,
        )
        started = time.monotonic()
        result = self.runner.run(
            agy_headless_argv(prompt, settings_file, allow_tools=mcp_cmd is not None),
            timeout=timeout,
            cwd=ws,
            env=agy_env(),
        )
        seconds = round(time.monotonic() - started, 2)
        reply, _cid, _tools, error = parse_agy_stream_json(result.stdout)
        if error:
            raise JobError(f"Antigravity reported an error: {error}")
        if reply is None:
            raise JobError(f"Antigravity didn't answer: {_tail(result.stderr or result.stdout)}")
        job.log(f"Antigravity replied {reply!r} in {seconds}s")
        return {"reply": reply, "seconds": seconds}

    def action_test(self, job: Job) -> dict:
        job.log('Asking Antigravity to reply "ready" (uses your Google subscription)…')
        return self._ask(job, TEST_PROMPT)

    def action_connect_blender(self, job: Job) -> dict:
        job.log("Asking Antigravity to count the scene's objects through the Blender tools (experimental)…")
        return self._ask(job, CONNECT_PROMPT, mcp_cmd=self.server_cmd(), server_name="blender", timeout=240)
