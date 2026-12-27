"""The two conversations behind a voice command: the refiner and the editor.

Claude Code runs as one long-lived headless process per role, fed one JSON line
per command (`--input-format stream-json`), so there's no startup cost per
command and the editor remembers what "it" was. Codex has no such mode, so each
command is one `codex exec` run that resumes the previous thread.
"""

from __future__ import annotations

from ..platforms import KILL, command_argv, process_options, signal_process_tree, spawn

import collections
import itertools
import json
import os
import queue
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping, Sequence

from ..components.brains import (
    CLAUDE_ISOLATION,
    agy_env,
    agy_stream_argv,
    codex_mcp_args,
    extract_agy_tool_name,
    write_agy_workspace,
)


INTERRUPT_GRACE = 8.0  # seconds a Claude turn gets to end after interrupt() before its process is stopped
_TURN_EVENTS = ("system", "assistant", "user", "stream_event")  # signs that Claude Code has begun a turn


class BrainError(Exception):
    """The brain process failed, stopped or timed out; the message says which."""


@dataclass
class TurnResult:
    text: str
    is_error: bool
    tools: list[str] = field(default_factory=list)
    seconds: float = 0.0
    interrupted: bool = False  # it ended early because interrupt() was called


def _end_process(proc: subprocess.Popen, grace: float = 2.0) -> None:
    """SIGINT the process group, then SIGKILL it if it's still running `grace` seconds later."""
    for sig in (signal.SIGINT, KILL):
        if proc.poll() is not None:
            return
        try:
            signal_process_tree(proc, sig)
        except (ProcessLookupError, PermissionError):
            return
        try:
            proc.wait(timeout=grace)
            return
        except subprocess.TimeoutExpired:
            continue


def short_tool(name: str) -> str:
    """`mcp__blender__execute_blender_code` → `execute_blender_code`."""
    return name.split("__")[-1] if name.startswith("mcp__") else name


def claude_session_argv(
    system_prompt_file: Path, model: str | None, mcp_config: Path | None, max_turns: int = 12,
    effort: str | None = None, mcp_server: str = "blender",
) -> list[str]:
    argv = [
        "claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
        *CLAUDE_ISOLATION,
        "--no-session-persistence",  # spoken commands stay out of Claude Code's saved sessions
        "--permission-prompts", "none",
        "--max-turns", str(max_turns),
        "--system-prompt-file", str(system_prompt_file),
    ]
    if model and model != "default":
        argv += ["--model", model]
    if effort and effort != "default":
        argv += ["--effort", effort]
    if mcp_config is not None:
        argv += ["--mcp-config", str(mcp_config), "--allowedTools", f"mcp__{mcp_server}"]
    return argv


class ClaudeSession:
    def __init__(self, argv: Sequence[str], cwd: str | os.PathLike, env: Mapping[str, str] | None = None):
        self.argv = [str(a) for a in argv]
        self.cwd = cwd
        self.env = dict(os.environ, **(env or {}))
        self.proc: subprocess.Popen | None = None
        self.init: dict | None = None
        self.turns = 0
        self._events: queue.Queue[dict] = queue.Queue()
        self._stderr: collections.deque[str] = collections.deque(maxlen=30)
        self.interrupt_grace = INTERRUPT_GRACE
        self._lock = threading.Lock()  # one turn at a time
        self._write_lock = threading.Lock()  # turns and interrupts both write to stdin
        self._in_turn = False
        self._turn_begun = False
        self._interrupted = False
        self._interrupt_sent = False
        self._interrupt_lock = threading.Lock()
        self._requests = itertools.count(1)
        self._threads: list[threading.Thread] = []

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _write(self, message: dict) -> None:
        assert self.proc and self.proc.stdin
        with self._write_lock:
            self.proc.stdin.write(json.dumps(message) + "\n")
            self.proc.stdin.flush()

    def _tail(self) -> str:
        return " | ".join(line for line in list(self._stderr)[-5:] if line) or "no output"

    def start(self, warmup: str | None = None, require_mcp: str | None = None, timeout: float = 90.0) -> None:
        try:
            self.proc = spawn(
                command_argv(self.argv), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                encoding="utf-8", errors="replace", bufsize=1, cwd=self.cwd, env=self.env, **process_options(),
            )
        except FileNotFoundError as exc:
            raise BrainError(f"{self.argv[0]} isn't installed.") from exc
        except OSError as exc:
            raise BrainError(f"{self.argv[0]} could not start: {exc}") from exc
        self._threads = [
            threading.Thread(target=self._read_stdout, daemon=True, name="brain-out"),
            threading.Thread(target=self._read_stderr, daemon=True, name="brain-err"),
        ]
        for thread in self._threads:
            thread.start()
        if warmup:
            turn = self.send(warmup, timeout=timeout)
            if turn.is_error:
                raise BrainError(f"The brain didn't answer its first question: {turn.text}")
        if require_mcp:
            servers = (self.init or {}).get("mcp_servers") or []
            status = next((s.get("status") for s in servers if s.get("name") == require_mcp), "missing")
            if status != "connected":
                raise BrainError(f"Claude Code couldn't reach the {require_mcp} MCP server ({status}).")

    def _read_stdout(self) -> None:
        assert self.proc and self.proc.stdout
        for line in self.proc.stdout:
            line = line.strip()
            if line.startswith("{"):
                try:
                    self._events.put(json.loads(line))
                except ValueError:
                    continue

    def _read_stderr(self) -> None:
        assert self.proc and self.proc.stderr
        for line in self.proc.stderr:
            self._stderr.append(line.rstrip())

    def _next_event(self, deadline: float) -> dict:
        while True:
            try:
                return self._events.get(timeout=0.1)
            except queue.Empty:
                if not self.alive:
                    self._threads[0].join(timeout=0.5)  # let the reader deliver what's left
                    if self._events.empty():
                        code = self.proc.returncode if self.proc else "?"
                        raise BrainError(f"The brain stopped mid-command (exit {code}): {self._tail()}") from None
                elif time.monotonic() > deadline:
                    if self.proc is not None:  # its late answer would become the next command's answer
                        _end_process(self.proc)
                    raise BrainError("The brain took too long to answer.") from None

    def send(
        self, text: str | Sequence[dict], on_tool: Callable[[str], None] | None = None, timeout: float = 180.0
    ) -> TurnResult:
        """One user turn. `text` is a string, or a list of content blocks (say, an image block and a text block)."""
        with self._lock:
            if not self.alive:
                raise BrainError(f"The brain isn't running: {self._tail()}")
            self._interrupted = self._interrupt_sent = self._turn_begun = False
            self._in_turn = True
            try:
                try:
                    self._write({"type": "user", "message": {"role": "user", "content": text}})
                except (OSError, ValueError) as exc:
                    raise BrainError(f"The brain stopped: {self._tail()}") from exc
                return self._read_turn(on_tool, timeout)
            finally:
                self._in_turn = False

    def _read_turn(self, on_tool: Callable[[str], None] | None, timeout: float) -> TurnResult:
        began = time.monotonic()
        deadline = began + timeout
        tools: list[str] = []
        texts: list[str] = []
        while True:
            event = self._next_event(deadline)
            kind = event.get("type")
            if kind in _TURN_EVENTS and not self._turn_begun:
                self._turn_begun = True
                if self._interrupted:
                    self._request_interrupt()
            if kind == "system" and event.get("subtype") == "init":
                self.init = event
            elif kind == "assistant":
                for block in (event.get("message") or {}).get("content") or []:
                    if block.get("type") == "tool_use":
                        name = short_tool(str(block.get("name", "?")))
                        tools.append(name)
                        if on_tool:
                            on_tool(name)
                    elif block.get("type") == "text":
                        texts.append(block.get("text", ""))
            elif kind == "result":
                self.turns += 1
                result = event.get("result")
                final = result if isinstance(result, str) else " ".join(texts)
                failed = bool(event.get("is_error")) or event.get("subtype") not in (None, "success")
                seconds = round(time.monotonic() - began, 2)
                return TurnResult(final.strip(), failed, tools, seconds, interrupted=failed and self._interrupted)

    def interrupt(self) -> None:
        """End the running turn, like pressing Esc: the session, and what it remembers, stay.

        Claude Code takes this as a stream-json control request. One that arrives before the
        turn has begun is dropped, so until then it waits for the turn's first event. SIGINT
        would end the whole process, so that's only the fallback for a turn still running
        `interrupt_grace` seconds later.
        """
        if not (self._in_turn and self.alive):
            return
        self._interrupted = True
        if self._turn_begun:
            self._request_interrupt()
        timer = threading.Timer(self.interrupt_grace, self._end_stuck_turn, args=(self.turns,))
        timer.daemon = True
        timer.start()

    def _request_interrupt(self) -> None:
        with self._interrupt_lock:
            if self._interrupt_sent:
                return
            self._interrupt_sent = True
        request = {"type": "control_request", "request_id": f"gazevoice-{next(self._requests)}",
                   "request": {"subtype": "interrupt"}}
        try:
            self._write(request)
        except (OSError, ValueError):
            pass

    def _end_stuck_turn(self, turn: int) -> None:
        proc = self.proc
        if proc is not None and self._in_turn and self.turns == turn:
            _end_process(proc)

    def kill(self) -> None:
        """End the process now, whatever it is doing, and everything it started. Safe from any thread, and twice."""
        proc = self.proc
        if proc is not None and proc.poll() is None:
            try:
                signal_process_tree(proc, KILL)
            except (ProcessLookupError, PermissionError):
                pass

    def close(self) -> None:
        proc = self.proc
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                signal_process_tree(proc, KILL)
            except (ProcessLookupError, PermissionError):
                proc.kill()
            proc.wait(timeout=3)
        self._drop_streams()

    def release(self, wait: float = 10.0, term_wait: float = 2.0) -> threading.Thread:
        """Let go of a session that has done its job: close its input and return at once.

        Claude Code tidies up as it exits (it rewrites a config file it shares with every other session), and has taken
        several seconds to do it, so it is given `wait` seconds to leave by itself. A thread waits for that and, if
        the process is still there, asks it to stop (SIGTERM to its whole group), and kills it `term_wait` seconds
        later. Returns that thread: join it to wait until the process is gone and its pipes are closed.

        The thread is not a daemon: the process has a session of its own, so nothing else would end it if the app quit
        before it left. Quitting waits for it (at most `wait` + `term_wait` + 3 seconds, and nearly always under one).
        """
        proc = self.proc
        try:
            if proc is not None and proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        thread = threading.Thread(target=self._leave, args=(wait, term_wait), name="brain-exit")
        thread.start()
        return thread

    def _leave(self, wait: float, term_wait: float) -> None:
        proc = self.proc
        if proc is None:
            return
        for sig, patience in ((None, wait), (signal.SIGTERM, term_wait), (KILL, 3.0)):
            if sig is not None:
                try:
                    signal_process_tree(proc, sig)
                except (ProcessLookupError, PermissionError):
                    proc.kill()
            try:
                proc.wait(timeout=patience)
                break
            except subprocess.TimeoutExpired:
                continue
        self._drop_streams()

    def _drop_streams(self) -> None:
        proc = self.proc
        if proc is None:
            return
        for thread in self._threads:
            thread.join(timeout=1)
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                stream.close()


class CodexSession:
    """One `codex exec --json` run per command, resuming the same thread (experimental)."""

    def __init__(
        self,
        cwd: str | os.PathLike,
        instructions: str,
        mcp_cmd: dict | None = None,
        command: Sequence[str] = ("codex",),
        env: Mapping[str, str] | None = None,
        mcp_server: str = "blender",
    ):
        self.cwd = cwd
        self.instructions = instructions
        self.mcp_cmd = mcp_cmd
        self.mcp_server = mcp_server
        self.command = [str(c) for c in command]
        self.env = dict(os.environ, **(env or {}))
        self.thread_id: str | None = None
        self.turns = 0
        self.proc: subprocess.Popen | None = None
        self._interrupted = False
        self._timed_out = False

    @property
    def alive(self) -> bool:
        return True  # nothing stays running between commands

    def start(self, **_ignored) -> None:
        return None

    def send(self, text: str, on_tool: Callable[[str], None] | None = None, timeout: float = 240.0) -> TurnResult:
        prompt = text if self.thread_id or not self.instructions else f"{self.instructions}\n\n{text}"
        argv = [*self.command, "exec", "--json", "--skip-git-repo-check", "--sandbox", "read-only"]
        if self.mcp_cmd:
            argv += codex_mcp_args(self.mcp_cmd, self.mcp_server)
        if self.thread_id:
            argv += ["resume", self.thread_id]
        argv.append(prompt)
        began = time.monotonic()
        self._interrupted = self._timed_out = False
        try:
            self.proc = spawn(
                command_argv(argv), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                encoding="utf-8", errors="replace", cwd=self.cwd, env=self.env, **process_options(),
            )
        except FileNotFoundError as exc:
            raise BrainError("codex isn't installed.") from exc
        except OSError as exc:
            raise BrainError(f"codex could not start: {exc}") from exc
        watchdog = threading.Timer(timeout, self._expire)
        watchdog.daemon = True
        watchdog.start()
        tools: list[str] = []
        texts: list[str] = []
        error = None
        try:
            assert self.proc.stdout
            for line in self.proc.stdout:
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                kind = event.get("type")
                item = event.get("item") if isinstance(event.get("item"), dict) else {}
                if kind == "thread.started" and event.get("thread_id"):
                    self.thread_id = event["thread_id"]
                elif kind == "item.completed" and item.get("type") == "mcp_tool_call":
                    name = str(item.get("tool") or "tool")
                    tools.append(name)
                    if on_tool:
                        on_tool(name)
                elif kind == "item.completed" and item.get("type") == "agent_message":
                    texts.append(str(item.get("text", "")))
                elif kind in ("turn.failed", "error"):
                    detail = event.get("error") if kind == "turn.failed" else event
                    error = (detail or {}).get("message") or json.dumps(detail)
            stderr = self.proc.stderr.read() if self.proc.stderr else ""
            self.proc.wait(timeout=10)
        finally:
            watchdog.cancel()
            for stream in (self.proc.stdout, self.proc.stderr):
                if stream is not None:
                    stream.close()
        self.turns += 1
        seconds = round(time.monotonic() - began, 2)
        if self._interrupted:
            return TurnResult((texts[-1] if texts else "").strip(), True, tools, seconds, interrupted=True)
        if self._timed_out:
            return TurnResult("Codex took too long to answer.", True, tools, seconds)
        if error or (self.proc.returncode != 0 and not texts):
            detail = error or " ".join(stderr.split())[-300:] or f"exit {self.proc.returncode}"
            return TurnResult(f"Codex failed: {detail}", True, tools, seconds)
        return TurnResult((texts[-1] if texts else "").strip(), False, tools, seconds)

    def interrupt(self) -> None:
        """End the running command; the next one still resumes the same thread."""
        proc = self.proc
        if proc is not None and proc.poll() is None:
            self._interrupted = True
            threading.Thread(target=_end_process, args=(proc,), daemon=True).start()

    def _expire(self) -> None:
        proc = self.proc
        if proc is not None and proc.poll() is None:
            self._timed_out = True
            _end_process(proc)

    def close(self) -> None:
        self.interrupt()


class GeminiSession:
    """Warm persistent Antigravity CLI (`agy`) session over `--input-format stream-json --output-format stream-json`."""

    def __init__(
        self,
        cwd: str | os.PathLike,
        system_prompt_file: Path | None = None,
        mcp_cmd: dict | None = None,
        model: str | None = None,
        command: Sequence[str] = ("agy",),
        env: Mapping[str, str] | None = None,
        mcp_server: str = "blender",
    ):
        self.cwd = Path(cwd)
        self.system_prompt_file = system_prompt_file
        self.mcp_cmd = mcp_cmd
        self.model = model
        self.mcp_server = mcp_server
        self.command = [str(c) for c in command]
        self.base_env = dict(env or {})
        self.conversation_id: str | None = None
        self.init: dict | None = None
        self.turns = 0
        self.proc: subprocess.Popen | None = None
        self._events: queue.Queue[dict] = queue.Queue()
        self._stderr: collections.deque[str] = collections.deque(maxlen=30)
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._in_turn = False
        self._interrupted = False
        self._timed_out = False

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _tail(self) -> str:
        return " | ".join(line for line in list(self._stderr)[-5:] if line) or "no output"

    @staticmethod
    def _read_stdout(proc: subprocess.Popen, events: queue.Queue[dict]) -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if line.startswith("{"):
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    events.put(event)

    @staticmethod
    def _read_stderr(proc: subprocess.Popen, stderr: collections.deque[str]) -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            stderr.append(line.rstrip())

    def _spawn(self, *, resume: bool = False) -> None:
        ws, settings_file = write_agy_workspace(
            self.cwd,
            system_prompt_file=self.system_prompt_file,
            mcp_cmd=self.mcp_cmd,
            server_name=self.mcp_server,
        )
        argv = agy_stream_argv(
            settings_file,
            model=self.model,
            allow_tools=self.mcp_cmd is not None,
            conversation_id=self.conversation_id if resume else None,
            command=self.command,
        )
        try:
            proc = spawn(
                command_argv(argv),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                cwd=ws,
                env=agy_env(self.base_env),
                **process_options(),
            )
        except FileNotFoundError as exc:
            raise BrainError("agy isn't installed.") from exc
        except OSError as exc:
            raise BrainError(f"agy could not start: {exc}") from exc
        events: queue.Queue[dict] = queue.Queue()
        stderr: collections.deque[str] = collections.deque(maxlen=30)
        threads = [
            threading.Thread(target=self._read_stdout, args=(proc, events), daemon=True, name="agy-out"),
            threading.Thread(target=self._read_stderr, args=(proc, stderr), daemon=True, name="agy-err"),
        ]
        for thread in threads:
            thread.start()
        self._close_streams(self.proc, self._threads)
        self.proc = proc
        self._events = events
        self._stderr = stderr
        self._threads = threads

    @staticmethod
    def _close_streams(proc: subprocess.Popen | None, threads: list[threading.Thread]) -> None:
        if proc is None:
            return
        for thread in threads:
            thread.join(timeout=1)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass

    def _write(self, proc: subprocess.Popen, message: dict) -> None:
        assert proc.stdin is not None
        with self._write_lock:
            proc.stdin.write(json.dumps(message) + "\n")
            proc.stdin.flush()

    def start(self, warmup: str | None = None, timeout: float = 150.0, **_ignored) -> None:
        self._spawn(resume=False)
        if warmup:
            turn = self.send(warmup, timeout=timeout)
            if turn.is_error:
                raise BrainError(f"Antigravity didn't answer its first question: {turn.text}")

    def send(self, text: str, on_tool: Callable[[str], None] | None = None, timeout: float = 240.0) -> TurnResult:
        with self._lock:
            if not self.alive:
                self._spawn(resume=bool(self.conversation_id))
            proc = self.proc
            events = self._events
            threads = self._threads
            assert proc is not None
            began = time.monotonic()
            deadline = began + timeout
            self._interrupted = self._timed_out = False
            self._in_turn = True
            tools: list[str] = []
            seen_steps: set[int] = set()
            deltas: list[str] = []
            try:
                try:
                    self._write(proc, {"event": "user", "message": {"content": text}})
                except (OSError, ValueError) as exc:
                    raise BrainError(f"Antigravity stopped: {self._tail()}") from exc

                while True:
                    event: dict | None = None
                    try:
                        event = events.get(timeout=0.1)
                    except queue.Empty:
                        if proc.poll() is not None:
                            threads[0].join(timeout=0.5)
                            try:
                                event = events.get_nowait()
                            except queue.Empty:
                                seconds = round(time.monotonic() - began, 2)
                                if self._interrupted:
                                    self.turns += 1
                                    return TurnResult("".join(deltas).strip(), True, tools, seconds, interrupted=True)
                                if self._timed_out:
                                    self.turns += 1
                                    return TurnResult("Antigravity took too long to answer.", True, tools, seconds)
                                raise BrainError(
                                    f"Antigravity stopped mid-command (exit {proc.returncode}): {self._tail()}"
                                ) from None
                        elif time.monotonic() > deadline:
                            self._timed_out = True
                            _end_process(proc)
                            self.turns += 1
                            return TurnResult(
                                "Antigravity took too long to answer.", True, tools, round(time.monotonic() - began, 2),
                            )
                    if event is None:
                        continue
                    kind = event.get("event")
                    if kind == "init":
                        cid = event.get("conversation_id")
                        if isinstance(cid, str) and cid:
                            self.conversation_id = cid
                        init_info = event.get("init") if isinstance(event.get("init"), dict) else {}
                        init_model = init_info.get("model")
                        fallback_model = self.model if self.model and self.model != "default" else "Antigravity"
                        self.init = {
                            "model": init_model if isinstance(init_model, str) and init_model else fallback_model,
                            "provider": "Antigravity",
                        }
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
                                if on_tool:
                                    on_tool(name)
                        elif step_type == "agent_response":
                            delta = update.get("text_delta")
                            if isinstance(delta, str):
                                deltas.append(delta)
                    elif kind == "result":
                        result = event.get("result") if isinstance(event.get("result"), dict) else {}
                        cid = result.get("conversation_id") or event.get("conversation_id")
                        if isinstance(cid, str) and cid:
                            self.conversation_id = cid
                        self.turns += 1
                        seconds = round(time.monotonic() - began, 2)
                        status = result.get("status")
                        if status == "SUCCESS":
                            res_text = result.get("response")
                            final = res_text if isinstance(res_text, str) and res_text.strip() else "".join(deltas)
                            return TurnResult(final.strip(), False, tools, seconds)
                        err_obj = result.get("error")
                        if isinstance(err_obj, str) and err_obj:
                            err_text = err_obj
                        elif err_obj:
                            err_text = json.dumps(err_obj)
                        else:
                            err_text = f"status {status}"
                        return TurnResult(
                            f"Antigravity failed: {err_text}", True, tools, seconds, interrupted=self._interrupted,
                        )
            finally:
                self._in_turn = False

    def interrupt(self) -> None:
        """End the running command; the next turn respawns and resumes the same conversation."""
        proc = self.proc
        if self._in_turn and proc is not None and proc.poll() is None:
            self._interrupted = True
            threading.Thread(target=_end_process, args=(proc,), daemon=True).start()

    def kill(self) -> None:
        """End the process now and everything it started. Safe from any thread, and twice."""
        proc = self.proc
        if proc is not None and proc.poll() is None:
            try:
                signal_process_tree(proc, KILL)
            except (ProcessLookupError, PermissionError):
                pass

    def close(self) -> None:
        proc = self.proc
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                signal_process_tree(proc, KILL)
            except (ProcessLookupError, PermissionError):
                proc.kill()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
        for thread in self._threads:
            thread.join(timeout=1)
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass
