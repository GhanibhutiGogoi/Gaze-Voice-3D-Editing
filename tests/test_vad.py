"""Unit tests for pure-Python adaptive VAD and ambient filler pre-filtering."""

from __future__ import annotations

import math
import struct
import unittest

from gazevoice.voice.audio import RATE
from gazevoice.voice.commands import is_ambient_noise
from gazevoice.voice.vad import (
    FRAME_MS,
    FRAME_SAMPLES,
    PRACTICE_VAD,
    UNITY_VAD,
    SpeechCancel,
    SpeechEnd,
    SpeechSegmenter,
    SpeechStart,
    VadConfig,
    frame_features,
)


def _sine_pcm(freq_hz: float, amp: float, duration_ms: int, rate: int = RATE) -> bytes:
    count = rate * duration_ms // 1000
    samples = [max(-32767, min(32767, int(32767 * amp * math.sin(2.0 * math.pi * freq_hz * i / rate))))
               for i in range(count)]
    return struct.pack(f"<{count}h", *samples)


def _noise_pcm(amp: float, duration_ms: int, rate: int = RATE) -> bytes:
    """Deterministic pseudo-random white-ish noise for noise-floor adaptation tests."""
    count = rate * duration_ms // 1000
    x = 1234567
    samples = []
    for _ in range(count):
        x = (1103515245 * x + 12345) & 0x7FFFFFFF
        val = ((x / 0x3FFFFFFF) - 1.0) * amp * 32767
        samples.append(max(-32767, min(32767, int(val))))
    return struct.pack(f"<{count}h", *samples)


def _speech_burst(duration_ms: int, amp: float = 0.22) -> bytes:
    """Speech-like voiced waveform (rich harmonics around 220-1100 Hz)."""
    count = RATE * duration_ms // 1000
    samples = []
    for i in range(count):
        t = i / RATE
        wave = (
            0.50 * math.sin(2.0 * math.pi * 240.0 * t)
            + 0.30 * math.sin(2.0 * math.pi * 620.0 * t)
            + 0.20 * math.sin(2.0 * math.pi * 1180.0 * t)
        )
        samples.append(max(-32767, min(32767, int(32767 * amp * wave))))
    return struct.pack(f"<{count}h", *samples)


def _silence(duration_ms: int) -> bytes:
    return b"\x00\x00" * (RATE * duration_ms // 1000)


def _feed_chunks(seg: SpeechSegmenter, pcm: bytes, start_t: float, chunk_ms: int = 100, busy: bool = False):
    chunk_bytes = RATE * chunk_ms // 1000 * 2
    events = []
    t = start_t
    for offset in range(0, len(pcm), chunk_bytes):
        chunk = pcm[offset:offset + chunk_bytes]
        dur_s = (len(chunk) // 2) / RATE
        t += dur_s
        events.extend(seg.feed(chunk, t, busy=busy))
    return events, t


class VadTest(unittest.TestCase):
    def test_unity_detects_quiet_first_phrase_after_startup_in_both_modes(self):
        for cfg in (PRACTICE_VAD, UNITY_VAD):
            with self.subTest(config=cfg):
                seg = SpeechSegmenter(cfg)
                seg.prime(_silence(600) + _speech_burst(400))
                self.assertEqual(seg.state, "idle")
                self.assertEqual(seg.noise_rms, cfg.min_noise_rms)
                events, _ = _feed_chunks(seg, _speech_burst(240, amp=0.011) + _silence(1100), 10, chunk_ms=40)
                self.assertEqual([type(e) for e in events], [SpeechStart, SpeechEnd])
                self.assertAlmostEqual(events[0].t0, 10)
                self.assertAlmostEqual(events[1].t1, 10.24)

    def test_short_syllables_are_detected_after_an_earlier_command(self):
        room = _noise_pcm(0.0084, 1200)
        syllable = _speech_burst(80, amp=0.026)
        for cfg in (PRACTICE_VAD, UNITY_VAD):
            with self.subTest(config=cfg):
                seg = SpeechSegmenter(cfg)
                first = room + _speech_burst(360) + room
                second = syllable + _noise_pcm(0.0084, 120) + syllable + room
                events, _ = _feed_chunks(seg, first + second, 0, chunk_ms=40)
                self.assertEqual([type(e) for e in events], [SpeechStart, SpeechEnd] * 2)
                self.assertEqual(events[-1].voiced_ms, 160)

    def test_unity_ignores_room_noise_hum_and_transients(self):
        room = _noise_pcm(0.0084, 2000)
        for cfg in (PRACTICE_VAD, UNITY_VAD):
            with self.subTest(config=cfg):
                seg = SpeechSegmenter(cfg)
                seg.prime(room)
                noise = room + _sine_pcm(40, 0.25, 500) + room + _speech_burst(80) + room
                events, t = _feed_chunks(seg, noise, 0, chunk_ms=40)
                self.assertEqual(events, [])
                events, _ = _feed_chunks(seg, _speech_burst(300, amp=0.024) + room, t, chunk_ms=40)
                self.assertEqual([type(e) for e in events], [SpeechStart, SpeechEnd])

    def test_clean_speech_emits_start_and_end_with_accurate_timestamps(self):
        seg = SpeechSegmenter()
        pcm = _silence(300) + _speech_burst(500) + _silence(900)
        events, _ = _feed_chunks(seg, pcm, start_t=10.0)
        self.assertEqual([type(e) for e in events], [SpeechStart, SpeechEnd])
        start, end = events
        self.assertAlmostEqual(start.t0, 10.30, delta=0.04)
        self.assertAlmostEqual(end.t0, start.t0, delta=1e-6)
        self.assertAlmostEqual(end.t1, 10.80, delta=0.04)
        self.assertGreaterEqual(end.voiced_ms, 460)

    def test_brief_click_or_cough_is_rejected_without_emitting_end(self):
        seg = SpeechSegmenter()
        pcm = _silence(200) + _speech_burst(80) + _silence(500)
        events, _ = _feed_chunks(seg, pcm, start_t=1.0)
        self.assertEqual(events, [])

    def test_onset_just_above_threshold_but_below_min_voiced_cancels(self):
        cfg = VadConfig(onset_ms=100, min_voiced_ms=260)
        seg = SpeechSegmenter(cfg)
        pcm = _silence(200) + _speech_burst(140) + _silence(900)
        events, _ = _feed_chunks(seg, pcm, start_t=1.0)
        self.assertEqual([type(e) for e in events], [SpeechStart, SpeechCancel])

    def test_low_frequency_hum_is_rejected(self):
        seg = SpeechSegmenter()
        pcm = _silence(200) + _sine_pcm(40.0, 0.35, 800) + _silence(1000)
        events, _ = _feed_chunks(seg, pcm, start_t=2.0)
        self.assertEqual(events, [])
        # Sanity check frame_features returns low zcr/hf for 40 Hz hum
        rms, zcr, hf = frame_features(_sine_pcm(40.0, 0.35, FRAME_MS))
        self.assertGreater(rms, 0.1)
        self.assertLess(zcr, seg.config.min_zcr)
        self.assertLess(hf, seg.config.min_hf_ratio)

    def test_mid_sentence_pause_does_not_split_longer_utterance(self):
        seg = SpeechSegmenter()
        pcm = _silence(200) + _speech_burst(900) + _silence(600) + _speech_burst(600) + _silence(1200)
        events, _ = _feed_chunks(seg, pcm, start_t=5.0)
        self.assertEqual([type(e) for e in events], [SpeechStart, SpeechEnd])
        start, end = events
        self.assertAlmostEqual(start.t0, 5.20, delta=0.04)
        self.assertAlmostEqual(end.t1, 7.30, delta=0.04)

    def test_short_command_uses_busy_hangover_when_busy(self):
        seg_idle = SpeechSegmenter()
        seg_busy = SpeechSegmenter()
        pcm = _silence(200) + _speech_burst(360) + _silence(540)
        ev_idle, _ = _feed_chunks(seg_idle, pcm, start_t=0.0, busy=False)
        ev_busy, _ = _feed_chunks(seg_busy, pcm, start_t=0.0, busy=True)
        # Idle needs 700 ms hangover so only SpeechStart fired after 540 ms silence.
        self.assertEqual([type(e) for e in ev_idle], [SpeechStart])
        # Busy needs 500 ms hangover so it already finalized cleanly for fast barge-in.
        self.assertEqual([type(e) for e in ev_busy], [SpeechStart, SpeechEnd])

    def test_adaptive_noise_floor_tracks_steady_background_noise(self):
        seg = SpeechSegmenter()
        bg = _noise_pcm(0.05, 3000)
        events_bg, t = _feed_chunks(seg, bg, start_t=0.0)
        self.assertGreater(seg.noise_rms, 0.015)
        self.assertFalse(any(isinstance(e, SpeechEnd) for e in events_bg))
        # Loud speech clearly above adapted noise floor still triggers.
        speech = _speech_burst(500, amp=0.45) + _silence(900)
        events_sp, _ = _feed_chunks(seg, speech, start_t=t)
        self.assertEqual([type(e) for e in events_sp], [SpeechStart, SpeechEnd])

    def test_reset_cancels_active_speech_and_is_silent_when_idle(self):
        seg = SpeechSegmenter()
        self.assertEqual(seg.reset(), [])
        events, _ = _feed_chunks(seg, _silence(200) + _speech_burst(300), start_t=0.0)
        self.assertEqual([type(e) for e in events], [SpeechStart])
        self.assertEqual([type(e) for e in seg.reset()], [SpeechCancel])
        self.assertEqual(seg.state, "idle")


class AmbientNoiseFilterTest(unittest.TestCase):
    def test_filters_non_speech_tags_and_pure_fillers(self):
        for noisy in (
            "",
            "   ",
            "...",
            "a",
            "[BLANK_AUDIO]",
            "[inaudible]",
            "[music]",
            "(sighs)",
            "um",
            "Uh...",
            "hmm",
            "okay",
            "Thank you.",
            "thanks",
            "you",
            "yeah",
            "cool",
            "nice",
            "let's see",
            "one moment",
            "hello",
            "嗯",
            "好的",
            "谢谢观看",
            "请不吝点赞订阅",
            "字幕由志愿者提供",
        ):
            with self.subTest(noisy=noisy):
                self.assertTrue(is_ambient_noise(noisy))

    def test_never_filters_real_commands_or_meta_or_numbers(self):
        for valid in (
            "undo",
            "redo",
            "stop",
            "cancel",
            "wait",
            "hold on",
            "bigger",
            "smaller",
            "red",
            "blue",
            "green",
            "delete",
            "rotate",
            "reset",
            "duplicate",
            "make this taller",
            "2",
            "two",
            "放大",
            "变红",
            "撤销",
            "重做",
            "停止",
        ):
            with self.subTest(valid=valid):
                self.assertFalse(is_ambient_noise(valid))


if __name__ == "__main__":
    unittest.main()
