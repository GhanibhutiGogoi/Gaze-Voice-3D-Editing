"""Pure-Python adaptive Voice Activity Detection (VAD) for hands-free speech."""

from __future__ import annotations

import array
import math
import sys
from dataclasses import dataclass, replace

from .audio import BYTES_PER_SAMPLE, RATE

FRAME_MS = 20
FRAME_SAMPLES = RATE * FRAME_MS // 1000
FRAME_BYTES = FRAME_SAMPLES * BYTES_PER_SAMPLE


@dataclass(frozen=True)
class VadConfig:
    min_speech_rms: float = 0.018
    start_ratio: float = 2.8
    keep_ratio: float = 1.8
    min_noise_rms: float = 0.003
    max_noise_rms: float = 0.08
    min_zcr: float = 0.010
    max_zcr: float = 0.38
    min_hf_ratio: float = 0.06  # first-difference RMS / frame RMS; filters sub-bass hums & desk thumps
    onset_ms: int = 140  # 7 voiced 20 ms frames to confirm real speech vs clicks/taps
    pending_gap_ms: int = 60
    min_voiced_ms: int = 220  # catches crisp "stop"/"undo"/"two", drops momentary vocalizations
    short_hangover_ms: int = 700  # for voiced duration < 700 ms
    long_hangover_ms: int = 1050  # for voiced duration >= 700 ms, allowing natural mid-sentence breaths
    busy_hangover_ms: int = 500  # snappy endpointing while an edit is running for fast "stop" barge-in
    max_utterance_s: float = 25.0


# Use the same detection sensitivity in Unity practice and scored trials.
# A laptop mic can be several feet away. Require speech above the room noise
# and at least 100 ms of voiced frames. Bridge a short gap between quiet
# syllables without accepting an isolated click.
UNITY_VAD = VadConfig(min_speech_rms=0.003, min_noise_rms=0.001, start_ratio=1.9,
                      keep_ratio=1.5, onset_ms=100, pending_gap_ms=140, min_voiced_ms=140)
PRACTICE_VAD = replace(UNITY_VAD, short_hangover_ms=480, long_hangover_ms=700)


@dataclass(frozen=True)
class SpeechStart:
    t0: float


@dataclass(frozen=True)
class SpeechEnd:
    t0: float
    t1: float
    voiced_ms: int


@dataclass(frozen=True)
class SpeechCancel:
    pass


VadEvent = SpeechStart | SpeechEnd | SpeechCancel


def frame_features(pcm: bytes) -> tuple[float, float, float]:
    """Return (normalized_rms, zero_crossing_rate, hf_ratio) for a 16-bit mono PCM frame."""
    usable = len(pcm) - len(pcm) % BYTES_PER_SAMPLE
    if usable < BYTES_PER_SAMPLE:
        return 0.0, 0.0, 0.0
    samples = array.array("h")
    samples.frombytes(pcm[:usable])
    if sys.byteorder != "little":
        samples.byteswap()
    n = len(samples)
    mean = sum(samples) / n
    sq_sum = 0.0
    diff_sq_sum = 0.0
    crossings = 0
    prev = samples[0] - mean
    sq_sum += prev * prev
    for i in range(1, n):
        cur = samples[i] - mean
        sq_sum += cur * cur
        diff = cur - prev
        diff_sq_sum += diff * diff
        if (prev < 0.0 <= cur) or (prev >= 0.0 > cur):
            crossings += 1
        prev = cur
    rms_raw = math.sqrt(sq_sum / n)
    diff_rms = math.sqrt(diff_sq_sum / max(1, n - 1))
    rms = rms_raw / 32768.0
    zcr = crossings / max(1, n - 1)
    hf_ratio = diff_rms / (rms_raw + 1e-9)
    return rms, zcr, hf_ratio


class SpeechSegmenter:
    """Adaptive streaming speech segmenter emitting start/end/cancel events from raw PCM."""

    def __init__(self, config: VadConfig | None = None, rate: int = RATE):
        self.config = config or VadConfig()
        self.rate = rate
        self.frame_samples = rate * FRAME_MS // 1000
        self.frame_bytes = self.frame_samples * BYTES_PER_SAMPLE
        self.state = "idle"
        self.noise_rms = 0.008
        self._carry = b""
        self._onset_t = 0.0
        self._last_voiced_t = 0.0
        self._voiced_ms = 0
        self._silence_ms = 0

    def prime(self, pcm: bytes) -> None:
        """Estimate the room floor from buffered startup audio without emitting commands."""
        levels = sorted(
            frame_features(pcm[i:i + self.frame_bytes])[0]
            for i in range(0, len(pcm) - self.frame_bytes + 1, self.frame_bytes)
        )
        if len(levels) >= 10:
            # Prefer quiet frames so a greeting during loading won't set the threshold.
            self.noise_rms = max(self.config.min_noise_rms, min(self.noise_rms, levels[len(levels) // 4]))

    def reset(self) -> list[SpeechCancel]:
        was_speaking = self.state == "speaking"
        self.state = "idle"
        self._carry = b""
        self._onset_t = 0.0
        self._last_voiced_t = 0.0
        self._voiced_ms = 0
        self._silence_ms = 0
        return [SpeechCancel()] if was_speaking else []

    def _update_noise(self, rms: float) -> None:
        cfg = self.config
        alpha = 0.08 if rms < self.noise_rms else 0.015
        updated = (1.0 - alpha) * self.noise_rms + alpha * rms
        self.noise_rms = min(cfg.max_noise_rms, max(cfg.min_noise_rms, updated))

    def _clear_utterance(self) -> None:
        self.state = "idle"
        self._onset_t = 0.0
        self._last_voiced_t = 0.0
        self._voiced_ms = 0
        self._silence_ms = 0

    def feed(self, pcm: bytes, end_time: float, *, busy: bool = False) -> list[VadEvent]:
        """Process a chunk of 16 kHz mono s16le PCM stamped with its trailing wall-clock `end_time`."""
        events: list[VadEvent] = []
        data = self._carry + pcm
        total_frames = len(data) // self.frame_bytes
        remainder = len(data) - total_frames * self.frame_bytes
        self._carry = data[total_frames * self.frame_bytes:]
        if total_frames == 0:
            return events

        cfg = self.config
        remainder_s = (remainder // BYTES_PER_SAMPLE) / self.rate
        frames_end_time = end_time - remainder_s
        frame_s = FRAME_MS / 1000.0

        for idx in range(total_frames):
            frame_end = frames_end_time - (total_frames - 1 - idx) * frame_s
            frame_start = frame_end - frame_s
            start_byte = idx * self.frame_bytes
            frame = data[start_byte:start_byte + self.frame_bytes]
            rms, zcr, hf_ratio = frame_features(frame)
            speech_band = cfg.min_zcr <= zcr <= cfg.max_zcr and hf_ratio >= cfg.min_hf_ratio
            start_thr = max(cfg.min_speech_rms, self.noise_rms * cfg.start_ratio)
            keep_thr = max(cfg.min_speech_rms * 0.65, self.noise_rms * cfg.keep_ratio)
            is_start = speech_band and rms >= start_thr
            is_keep = speech_band and rms >= keep_thr

            if self.state == "idle":
                if is_start:
                    self.state = "pending"
                    self._onset_t = frame_start
                    self._last_voiced_t = frame_end
                    self._voiced_ms = FRAME_MS
                    self._silence_ms = 0
                else:
                    self._update_noise(rms)
            elif self.state == "pending":
                if is_keep:
                    self._voiced_ms += FRAME_MS
                    self._silence_ms = 0
                    self._last_voiced_t = frame_end
                    if self._voiced_ms >= cfg.onset_ms:
                        self.state = "speaking"
                        events.append(SpeechStart(self._onset_t))
                else:
                    self._silence_ms += FRAME_MS
                    if self._silence_ms >= cfg.pending_gap_ms:
                        self._clear_utterance()
                        self._update_noise(rms)
            elif self.state == "speaking":
                if is_keep:
                    self._voiced_ms += FRAME_MS
                    self._silence_ms = 0
                    self._last_voiced_t = frame_end
                else:
                    self._silence_ms += FRAME_MS

                if busy and self._voiced_ms < 700:
                    hangover = cfg.busy_hangover_ms
                elif self._voiced_ms < 700:
                    hangover = cfg.short_hangover_ms
                else:
                    hangover = cfg.long_hangover_ms

                if self._silence_ms >= hangover or (frame_end - self._onset_t) >= cfg.max_utterance_s:
                    if self._voiced_ms >= cfg.min_voiced_ms:
                        events.append(SpeechEnd(self._onset_t, self._last_voiced_t, self._voiced_ms))
                    else:
                        events.append(SpeechCancel())
                    self._clear_utterance()

        return events
