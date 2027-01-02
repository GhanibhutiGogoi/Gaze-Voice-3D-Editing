"""The microphone: listed through ffmpeg's AVFoundation input, checked with a real recording.

Whether macOS lets us hear the mic can't be known without recording, so the
unit says Ready only after a test recording actually heard something.
"""

from __future__ import annotations

import array
import json
import math
import re
import time
import wave
from pathlib import Path

from ..jobs import Job, JobError
from ..platforms import audio_input, install_command, is_windows
from ..runner import TIMED_OUT
from .base import ActionSpec, Component, ComponentState, Health

LIST_DEVICES = (["ffmpeg", "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"]
                if is_windows() else
                ["ffmpeg", "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""])
TEST_SECONDS = 3
SILENCE_DBFS = -60.0
DEVICE_CACHE_SECONDS = 30.0  # listing devices takes ffmpeg ~2.5 s
_BUILT_IN = re.compile(r"\b(MacBook|iMac|Built-in)\b.*\bMicrophone\b", re.IGNORECASE)
_NOT_A_MIC = re.compile(
    r"aggregate|virtual|blackhole|loopback|soundflower|teams|zoom|wemeet|webex|discord|obs|screen", re.IGNORECASE
)
PERMISSION_HELP = (
    "Check System Settings › Privacy & Security › Microphone and allow the app GazeVoice was started from "
    "(Terminal or your editor), then try again."
)
_DEVICE = re.compile(r"\]\s*\[(\d+)\]\s+(.+?)\s*$")
_DEVICES_HEADER = re.compile(r"AVFoundation (audio|video) devices")
# AVFoundation localizes Apple camera names with the system language. Keep the Mac/FaceTime
# identity check, but accept localized camera words and exclude localized Desk View devices.
_BUILT_IN_CAMERA = re.compile(r"(?=.*(MacBook|FaceTime))(?=.*(Camera|HD|相机|相機|攝影機))", re.IGNORECASE)
_NOT_A_FACE_CAMERA = re.compile(r"desk view|桌上视角|桌上視角|capture screen", re.IGNORECASE)
_PHONE_OR_VIRTUAL_CAMERA = re.compile(r"iphone|ipad|android|phone|droidcam|iriun|epoccam|continuity|obs|virtual|手机|虛擬|虚拟", re.IGNORECASE)

if is_windows():
    PERMISSION_HELP = ("Allow microphone access for desktop apps in Windows Settings > Privacy & security > Microphone, "
                       "and check that the input is not muted.")


def parse_dshow_devices(listing: str, kind: str) -> list[tuple[str, str]]:
    """Use DirectShow's unique alternative names; friendly names can be duplicated."""
    devices = []
    pending = None
    for line in listing.splitlines():
        match = re.search(r'"(.+?)" \(([^)]+)\)', line)
        if match:
            if pending is not None:
                devices.append(pending)
            kinds = {value.strip() for value in match.group(2).split(",")}
            pending = (match.group(1), match.group(1)) if kind in kinds else None
        elif pending is not None:
            alternative = re.search(r'Alternative name "(.+)"', line)
            if alternative:
                devices.append((alternative.group(1), pending[1]))
                pending = None
    if pending is not None:
        devices.append(pending)
    return devices


def _devices_listed_under(listing: str, kind: str) -> list[tuple[str, str]]:
    """The (index, name) lines under "AVFoundation <kind> devices:" in ffmpeg's listing."""
    devices: list[tuple[str, str]] = []
    listing_kind = None
    for line in listing.splitlines():
        header = _DEVICES_HEADER.search(line)
        if header:
            listing_kind = header.group(1)
            continue
        if listing_kind == kind:
            match = _DEVICE.search(line)
            if match:
                devices.append((match.group(1), match.group(2)))
    return devices


def parse_avfoundation_devices(listing: str) -> list[tuple[str, str]]:
    """Audio inputs as (index, name), from `ffmpeg -f avfoundation -list_devices true` output."""
    return _devices_listed_under(listing, "audio")


def parse_video_devices(listing: str) -> list[tuple[str, str]]:
    """Cameras and screens as (index, name), from the same listing. The numbers are the ones `-i` takes."""
    return _devices_listed_under(listing, "video")


def _windows_default_mic_guid() -> str | None:
    """Endpoint GUID (e.g. '{804131ee-...}') of Windows's current default recording device, or None."""
    if not is_windows():
        return None
    try:
        import ctypes
        from ctypes import wintypes

        winmm = ctypes.WinDLL("winmm")
        winmm.waveInGetNumDevs.argtypes = []
        winmm.waveInGetNumDevs.restype = wintypes.UINT
        count = winmm.waveInGetNumDevs()
        if count == 0:
            return None
        winmm.waveInMessage.argtypes = [ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p]
        winmm.waveInMessage.restype = wintypes.UINT
        # Device zero need not be the user's preferred recording device. Ask the
        # Windows wave mapper for its index before resolving the DirectShow GUID.
        wave_mapper = -1
        drvm_mapper_preferred_get = 0x2000 + 21
        index, flags = wintypes.DWORD(), wintypes.DWORD()
        if winmm.waveInMessage(wave_mapper, drvm_mapper_preferred_get, ctypes.byref(index), ctypes.byref(flags)) != 0:
            return None
        if index.value >= count:
            return None
        drv_query_id = 0x0800 + 17
        drv_query_id_size = 0x0800 + 18
        size = wintypes.DWORD(0)
        if winmm.waveInMessage(index.value, drv_query_id_size, ctypes.byref(size), 0) != 0 or size.value < 4:
            return None
        buf = ctypes.create_unicode_buffer(size.value // 2 + 1)
        if winmm.waveInMessage(index.value, drv_query_id, buf, size.value) != 0 or not buf.value:
            return None
        guid = buf.value.rsplit(".", 1)[-1].strip().lower()
        return guid if guid.startswith("{") and guid.endswith("}") else None
    except (OSError, ValueError, AttributeError):
        return None


def pick_device(devices: list[tuple[str, str]], setting: str, headset: bool = False) -> tuple[str, str, bool] | None:
    """(index, name, chosen_automatically) for the setting; "" means auto. None if the index is gone.

    Auto follows the OS default microphone input on Windows (matched by WinMM endpoint GUID),
    then prefers the Mac's built-in microphone, then the first input that isn't a virtual or
    meeting-app device (those often come first in AVFoundation's list).
    """
    del headset  # kept for caller compatibility; auto always respects the default microphone input
    names = dict(devices)
    if setting:
        return (setting, names[setting], False) if setting in names else None
    default_guid = _windows_default_mic_guid()
    if default_guid:
        for index, name in devices:
            if default_guid in index.lower():
                return index, name, True
    for index, name in devices:
        if _BUILT_IN.search(name):
            return index, name, True
    for index, name in devices:
        if not _NOT_A_MIC.search(name):
            return index, name, True
    return (devices[0][0], devices[0][1], True) if devices else None


def face_cameras(devices: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """The video devices that could watch a face: not a Desk View camera, and not a screen being captured."""
    return [(index, name) for index, name in devices if not _NOT_A_FACE_CAMERA.search(name)]


def pick_camera(devices: list[tuple[str, str]], setting: str) -> tuple[str, str] | None:
    """(index, name) of the camera to watch the face with; "" means auto. None if there is no such camera.

    A setting is the camera's name, because plugging things in renumbers the cameras. If that camera is gone
    the answer is None, never another camera. Auto takes only the Mac's own camera (MacBook or FaceTime):
    a phone is often listed first, and nobody expects their phone's camera to be switched on.
    """
    usable = face_cameras(devices)
    if setting:
        return next(((index, name) for index, name in usable if name == setting), None)
    if is_windows():
        return next(((index, name) for index, name in usable if not _PHONE_OR_VIRTUAL_CAMERA.search(name)), None)
    return next(((index, name) for index, name in usable if _BUILT_IN_CAMERA.search(name)), None)


def wav_level_dbfs(path: Path) -> float:
    """RMS level of a 16-bit PCM WAV in dBFS; silence is -120."""
    with wave.open(str(path), "rb") as wav:
        if wav.getsampwidth() != 2:
            raise ValueError("expected 16-bit audio")
        samples = array.array("h", wav.readframes(wav.getnframes()))
    if not samples:
        return -120.0
    rms = math.sqrt(sum(s * s for s in samples) / len(samples))
    return round(20 * math.log10(rms / 32768), 1) if rms > 0 else -120.0


class Microphone(Component):
    id = "microphone"
    name = "Microphone"
    role = "Hears your commands"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.record = self._record_with_ffmpeg  # tests swap in a fake recorder

    @property
    def _verified_file(self) -> Path:
        return self.paths.root / "state" / "microphone.json"

    def _verified(self, index: str) -> dict | None:
        try:
            data = json.loads(self._verified_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or data.get("device") != index:
            return None
        return data if isinstance(data.get("level_dbfs"), (int, float)) else None

    def _listing(self, fresh: bool) -> str:
        if not fresh:
            listing = self.probe(LIST_DEVICES, timeout=10, ttl=DEVICE_CACHE_SECONDS)
        else:
            listing = self.runner.run(LIST_DEVICES, timeout=10)
            if listing.returncode == TIMED_OUT:
                raise JobError("The operating system didn't list the devices in time. Try again in a moment.")
        return listing.stderr + listing.stdout

    def devices(self, fresh: bool = False) -> list[tuple[str, str]]:
        listing = self._listing(fresh)
        return parse_dshow_devices(listing, "audio") if is_windows() else parse_avfoundation_devices(listing)

    def cameras(self, fresh: bool = False) -> list[tuple[str, str]]:
        """Every video device from the same listing as the microphones, so asking costs no second probe."""
        listing = self._listing(fresh)
        return parse_dshow_devices(listing, "video") if is_windows() else parse_video_devices(listing)

    def check(self) -> ComponentState:
        if not self.runner.which("ffmpeg"):
            install = [ActionSpec("install", "Install ffmpeg")] if self.runner.which("winget" if is_windows() else "brew") else []
            return self.state(Health.MISSING, "ffmpeg is needed to hear the microphone.", actions=install)
        devices = self.devices()
        if not devices:
            return self.state(Health.ERROR, "No microphones found. Plug one in, then refresh.")
        listing = " | ".join(f"{index}={name}" for index, name in devices)
        picked = pick_device(devices, self.settings.mic_device, headset=self._for_headset)
        if picked is None:
            return self.state(
                Health.ERROR,
                ("The selected microphone isn't connected. Pick another microphone in Routing." if is_windows() else
                 f"Input {self.settings.mic_device} isn't connected. Pick another microphone in Routing."),
                [("Devices", listing)],
            )
        index, name, auto = picked
        details = [("Using", f"{name} (auto)" if auto else name), ("Devices", listing)]
        test = ActionSpec("test", "Test", confirm=f"Record {TEST_SECONDS} seconds from “{name}” to check its level?")
        verified = self._verified(index)
        if verified:
            return self.state(
                Health.READY,
                f"{name} · last test {verified['level_dbfs']:.1f} dBFS",
                details,
                [test],
            )
        return self.state(
            Health.INSTALLED,
            f"Found {len(devices)} input{'s' if len(devices) != 1 else ''}. Run Test to check the level and permission.",
            details,
            [test],
        )

    @property
    def _for_headset(self) -> bool:
        return self.settings.voice_host == "unity_vr"

    def _record_with_ffmpeg(self, device: str, out: Path, seconds: int) -> None:
        argv = ["ffmpeg", "-hide_banner", "-loglevel", "error", *audio_input(device, windows=is_windows()),
                "-t", str(seconds), "-ac", "1", "-ar", "16000", "-y", str(out)]
        result = self.runner.run(argv, timeout=seconds + 15)
        if not result.ok:
            detail = " ".join((result.stderr or result.stdout).split())[-200:]
            raise JobError(f"Couldn't record from the microphone ({detail or result.returncode}). {PERMISSION_HELP}")

    def action_install(self, job: Job) -> dict:
        if not self.runner.which("winget" if is_windows() else "brew"):
            raise JobError("Install ffmpeg and add it to PATH, or install the system package manager (WinGet / Homebrew).")
        code = self.runner.stream(install_command("ffmpeg"), job.log, timeout=1800)
        if code != 0:
            raise JobError(f"Couldn't install ffmpeg (exit {code}). Restart GazeVoice after installing to refresh PATH.")
        return {"installed": True}

    def action_test(self, job: Job) -> dict:
        picked = pick_device(self.devices(fresh=True), self.settings.mic_device, headset=self._for_headset)
        if picked is None:
            raise JobError("That microphone isn't connected any more. Pick another in Routing.")
        device, name, _ = picked
        out = self.paths.work / "mic-test.wav"
        out.parent.mkdir(parents=True, exist_ok=True)
        job.log(f"Recording {TEST_SECONDS} s from {name}… say something.")
        self.record(device, out, TEST_SECONDS)
        try:
            level = wav_level_dbfs(out)
        except (OSError, ValueError, EOFError, wave.Error) as exc:
            raise JobError(f"The recording couldn't be read ({exc}). {PERMISSION_HELP}") from exc
        job.log(f"Level: {level:.1f} dBFS")
        if level < SILENCE_DBFS:
            self._verified_file.unlink(missing_ok=True)
            raise JobError(f"Heard only silence ({level:.1f} dBFS). {PERMISSION_HELP}")
        self._verified_file.parent.mkdir(parents=True, exist_ok=True)
        self._verified_file.write_text(json.dumps({"device": device, "level_dbfs": level, "at": time.time()}))
        return {"level_dbfs": level, "device": name}
