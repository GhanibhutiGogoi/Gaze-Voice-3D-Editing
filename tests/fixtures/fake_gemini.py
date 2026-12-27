"""Fake `agy` (Antigravity CLI) speaking `stream-json` in both headless (`-p`) and persistent stdin modes."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path


def emit(event: dict) -> None:
    print(json.dumps(event), flush=True)


def _arg_value(args: list[str], flag: str) -> str | None:
    if flag in args:
        idx = args.index(flag)
        if idx + 1 < len(args):
            return args[idx + 1]
    return None


def _run_turn(prompt: str, cid: str, model: str, allow_tools: bool, settings_path: str | None, resumed: bool,
              turn_num: int) -> int:
    if "GEMINI_API_KEY" in os.environ or "GOOGLE_API_KEY" in os.environ:
        emit({"event": "result", "result": {
            "conversation_id": cid,
            "status": "ERROR",
            "response": "",
            "error": "API key env var leaked into agy!",
            "num_turns": turn_num,
        }})
        return 1

    if prompt == "slow":
        time.sleep(30)
        return 0

    if prompt == "fail":
        emit({"event": "result", "result": {
            "conversation_id": cid,
            "status": "ERROR",
            "response": "",
            "error": "Quota exceeded",
            "num_turns": turn_num,
        }})
        return 1

    agents_ok = Path("AGENTS.md").is_file()
    trusted_ok = False
    model_provider = None
    if settings_path and Path(settings_path).is_file():
        cfg = json.loads(Path(settings_path).read_text(encoding="utf-8"))
        cwd_resolved = str(Path.cwd().resolve())
        trusted_ok = cwd_resolved in (cfg.get("trustedWorkspaces") or [])
        model_provider = cfg.get("modelProvider")

    if prompt == "delta_only":
        emit({"event": "step_update", "step_update": {
            "conversation_id": cid, "step_index": turn_num * 10 + 1,
            "state": "ACTIVE", "step_type": "agent_response", "text_delta": "Hel",
        }})
        emit({"event": "step_update", "step_update": {
            "conversation_id": cid, "step_index": turn_num * 10 + 1,
            "state": "DONE", "step_type": "agent_response", "text_delta": "lo!",
        }})
        emit({"event": "result", "result": {
            "conversation_id": cid, "status": "SUCCESS", "response": "", "num_turns": turn_num,
        }})
        return 0

    # Emit an internal schema read step that must be ignored, plus ACTIVE+DONE call_mcp_tool steps (deduplicated).
    emit({"event": "step_update", "step_update": {
        "conversation_id": cid,
        "step_index": turn_num * 10 + 1,
        "state": "DONE",
        "step_type": "tool",
        "tool_name": "read_file",
        "tool_info": {"name": "read_file", "parameters": {"Path": "/tmp/schema.json"}},
    }})
    if allow_tools:
        for state in ("ACTIVE", "DONE"):
            emit({"event": "step_update", "step_update": {
                "conversation_id": cid,
                "step_index": turn_num * 10 + 2,
                "state": state,
                "step_type": "tool",
                "tool_name": "call_mcp_tool",
                "tool_info": {
                    "name": "call_mcp_tool",
                    "parameters": {"ServerName": "unity", "ToolName": "run_csharp", "Arguments": {}},
                },
            }})

    text = (
        f"reply:{prompt}|pid={os.getpid()}|cid={cid}|r={resumed}|m={model}"
        f"|a={agents_ok}|t={trusted_ok}|mp={model_provider!r}|tools={allow_tools}"
    )
    emit({"event": "step_update", "step_update": {
        "conversation_id": cid,
        "step_index": turn_num * 10 + 3,
        "state": "DONE",
        "step_type": "agent_response",
        "text_delta": text + "\n",
    }})
    emit({"event": "result", "result": {
        "conversation_id": cid,
        "status": "SUCCESS",
        "response": text + "\n",
        "num_turns": turn_num,
    }})
    return 0


def main() -> int:
    args = sys.argv[1:]
    prompt = _arg_value(args, "-p")
    in_fmt = _arg_value(args, "--input-format") or "text"
    model = _arg_value(args, "--model") or "gemini-helium-low"
    resume_cid = _arg_value(args, "--conversation")
    settings_path = _arg_value(args, "--settings")
    allow_tools = "--dangerously-skip-permissions" in args
    cid = resume_cid or "agy-conv-1"

    emit({
        "event": "init",
        "conversation_id": cid,
        "init": {"cwd": str(Path.cwd()), "model": model, "tools": ["read_file", "call_mcp_tool"]},
    })

    if in_fmt == "stream-json":
        turn_num = 0
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            msg = json.loads(line)
            if msg.get("event") != "user":
                continue
            turn_num += 1
            content = (msg.get("message") or {}).get("content", "")
            text = content if isinstance(content, str) else "".join(b.get("text", "") for b in content)
            _run_turn(text, cid, model, allow_tools, settings_path, bool(resume_cid), turn_num)
        return 0

    return _run_turn(prompt or "", cid, model, allow_tools, settings_path, bool(resume_cid), 1)


if __name__ == "__main__":
    raise SystemExit(main())
