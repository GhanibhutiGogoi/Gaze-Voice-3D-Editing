"""Coordinate study scene changes with Unity's asynchronous Play mode transitions."""

from __future__ import annotations

import time
from typing import Callable

from ..components.unity_bridge import BRIDGE_PORT


class StudyNotReady(RuntimeError):
    """The dashboard can retry preparation without starting a trial."""


class StudyUnity:
    def __init__(self, request: Callable, *, vr: bool, timeout: float = 60.0):
        self.request = request
        self.vr = vr
        self.timeout = timeout

    def _send(self, cmd: str, *, timeout: float = 3.0, **params) -> dict:
        reply = self.request({"cmd": cmd, **params}, port=BRIDGE_PORT, timeout=timeout)
        if not isinstance(reply, dict) or not reply.get("ok"):
            error = reply.get("error") if isinstance(reply, dict) else None
            raise StudyNotReady(error or f"Unity did not accept {cmd}.")
        return reply

    def _wait(self, *, scene: str = "", playing: bool | None = None,
              voice_ready: Callable[[], bool] | None = None) -> dict:
        deadline = time.monotonic() + self.timeout
        while True:
            voice_ok = voice_ready is None or voice_ready()
            try:
                ping = self._send("ping")
                reason = "Unity is still loading the scene or compiling scripts."
                if not (ping.get("compiling") or ping.get("transitioning")):
                    status = self._send("vr_status") if self.vr or ping.get("vr") else {}
                    if self.vr and (not status.get("xr") or not status.get("loaders")):
                        raise StudyNotReady("Enable OpenXR in the Unity study project before entering VR.")
                    path = status.get("scene", ping.get("scene"))
                    live = status.get("playing", ping.get("playing", False))
                    if ping.get("scene_loaded") is False or (scene and path != scene):
                        reason = f"Waiting for Unity to load {scene or 'the current scene'}."
                    elif playing is not None and live != playing:
                        reason = "Waiting for Unity to enter Play mode." if playing else "Waiting for Unity to stop Play mode."
                    elif not live and status.get("keeping"):
                        reason = "Unity is still saving edits from the previous room."
                    elif voice_ready and self.vr and (not live or not status.get("active")):
                        reason = "No active VR headset. Connect Quest Link, put on the headset and select the room again."
                    elif live and playing is not False and ping.get("paused"):
                        raise StudyNotReady("Unity is paused. Resume Play mode and retry.")
                    elif live and ping.get("rendered") is False:
                        reason = "Unity hasn't rendered a frame yet."
                    elif not voice_ok or (voice_ready is not None and not voice_ready()):
                        reason = "Voice isn't ready yet. Check the voice controls and retry."
                    else:
                        return {"scene": path, "playing": live, "active": status.get("active", False)}
            except (OSError, ValueError):
                # Unity reloads the bridge on Play mode changes. Only retry read-only probes.
                reason = "Waiting for the Unity bridge to reconnect. Check the Unity Editor."
            if time.monotonic() >= deadline:
                raise StudyNotReady(reason)
            time.sleep(0.15)

    def prepare(self, scene: str, *, reset: bool = False, reset_all: bool = False,
                reconnect: bool = False) -> dict:
        """Open a room and enter VR. Do not accept a queued switch as a loaded room."""
        state = self._wait()
        scene = scene or state["scene"]
        if not scene:
            raise StudyNotReady("Unity has no saved scene open.")
        change = reset or reset_all or state["scene"] != scene
        reply = {"ok": True, "scene": scene, "already_open": True, "queued": False}
        if state["playing"] and (change or (reconnect and self.vr and not state["active"])):
            self._send("vr_stop")
            state = self._wait(playing=False)
        if change:
            if reset_all:
                reply = self._send("reset_all_scenes", scene=scene, timeout=30.0)
            else:
                reply = self._send("open_scene", scene=scene, reset=reset, only_if_different=not reset, timeout=20.0)
            if reply.get("queued") and (reset or reset_all):
                raise StudyNotReady("Unity queued the reset. Wait for Play mode to stop, then retry the reset.")
            if reset and reply.get("reset_applied") is False:
                raise StudyNotReady("Unity could not restore the pristine scene. Check its backup.")
            state = self._wait(scene=scene, playing=False)
        if self.vr and not state["playing"]:
            self._send("vr_play")
            state = self._wait(scene=scene, playing=True)
        return {**reply, **state, "queued": False}

    def verify(self, scene: str, voice_ready: Callable[[], bool]) -> None:
        """Final check immediately before starting the clock or a manual recording."""
        self._wait(scene=scene, playing=True if self.vr else None, voice_ready=voice_ready)
