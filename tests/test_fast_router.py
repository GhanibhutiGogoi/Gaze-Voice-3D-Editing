"""Tests for SenseVoiceSmall ONNX STT and the 3-tier fast intent classifier / direct Unity router."""

from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from gazevoice import laya_worker, speech_worker
from gazevoice.components import build_components, router as router_comp, speech
from gazevoice.components.base import Health
from gazevoice.events import EventBus
from gazevoice.settings import Settings, update_settings
from gazevoice.voice.brains import TurnResult
from gazevoice.voice.fast_router import (
    PrototypeClassifier,
    classify_utterance,
    plan_direct_unity_action,
    practice_request,
)
from gazevoice.voice.gaze import pointing_words
from gazevoice.voice.laya_client import LayaError, LayaService, LayaVerdict, SystemOneHttpClient
from gazevoice.voice.wiring import build_voice

from .helpers import TempCtx, make_job
from .test_unity_vr import VRBridge, looking
from .test_voice_service import FakeSession, FakeStt, VoiceTestBase, wait_for


def _write_pcm_wav(path: Path, samples: list[int], rate: int = 16000, channels: int = 1) -> Path:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return path


class SenseVoiceWorkerTest(unittest.TestCase):
    def test_parse_args_accepts_sensevoice(self):
        args = speech_worker.parse_args([
            "--engine", "sensevoice", "--model", speech.SENSEVOICE_MODEL, "--download-only"
        ])
        self.assertEqual(args.engine, "sensevoice")
        self.assertTrue(args.download_only)

    def test_selected_language_is_loaded_before_first_command(self):
        with mock.patch.dict(sys.modules, {"sherpa_onnx": mock.Mock()}), \
                mock.patch.object(speech_worker, "_resolve_sensevoice_files", return_value=("model", "tokens")), \
                mock.patch.object(speech_worker.SenseVoiceEngine, "_get_recognizer") as load:
            speech_worker.SenseVoiceEngine("cached-model", language="en")
            load.assert_called_once_with("en")

    def test_whisper_finds_dlls_in_optional_cuda_environment_without_pathext(self):
        runtime = SimpleNamespace(get_cuda_device_count=lambda: 1, get_supported_compute_types=lambda device: {"float16"})
        with tempfile.TemporaryDirectory() as tmp:
            libs = Path(tmp) / "laya-cuda" / "Lib" / "site-packages" / "torch" / "lib"
            libs.mkdir(parents=True)
            (libs / "cublas64_12.dll").touch()
            with mock.patch.dict(sys.modules, {"ctranslate2": runtime}), mock.patch.object(sys, "platform", "win32"), \
                    mock.patch.object(sys, "prefix", str(Path(tmp) / "speech")), \
                    mock.patch.dict(os.environ, {"PATH": "", "GAZEVOICE_DEVICE": "auto", "PATHEXT": ".EXE"}):
                self.assertFalse(speech_worker._whisper_cuda_available())
                (libs / "cudnn64_9.dll").touch()
                self.assertTrue(speech_worker._whisper_cuda_available())
                os.environ["GAZEVOICE_DEVICE"] = "cpu"
                self.assertFalse(speech_worker._whisper_cuda_available())

    def test_sensevoice_tokens_to_words_merges_english_and_preserves_cjk_timestamps(self):
        tokens = ["<|zh|>", "<|NEUTRAL|>", "<|Speech|>", "<|withitn|>", "把", "这", "个", "变", "成", "▁red"]
        timestamps = [0.0, 0.0, 0.0, 0.0, 0.10, 0.25, 0.40, 0.55, 0.70, 0.90]
        words = speech_worker.sensevoice_tokens_to_words(tokens, timestamps, duration=1.30)
        self.assertEqual([w["text"] for w in words], ["把", "这", "个", "变", "成", "red"])
        self.assertEqual(words[1], {"text": "这", "start": 0.25, "end": 0.4})
        self.assertEqual(words[2], {"text": "个", "start": 0.4, "end": 0.55})
        # Verify Chinese pointing_words resolves exact timestamp for "这个" (0.25s..0.55s, not entire clip).
        pts = pointing_words(words, clip_start=100.0)
        self.assertEqual(len(pts), 1)
        self.assertEqual(pts[0].text, "这个")
        self.assertAlmostEqual(pts[0].start, 100.25, places=2)
        self.assertAlmostEqual(pts[0].end, 100.55, places=2)

    def test_sensevoice_tokens_to_words_merges_english_subwords(self):
        tokens = ["▁make", "▁th", "is", "▁big", "ger"]
        timestamps = [0.10, 0.30, 0.42, 0.60, 0.75]
        words = speech_worker.sensevoice_tokens_to_words(tokens, timestamps, duration=1.10)
        self.assertEqual([w["text"] for w in words], ["make", "this", "bigger"])
        self.assertEqual((words[1]["start"], words[1]["end"]), (0.3, 0.6))

    def test_sensevoice_engine_loads_local_snapshot_and_transcribes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "model.int8.onnx").write_bytes(b"onnx")
            (root / "tokens.txt").write_text("0 <blk>\n", encoding="utf-8")
            wav_path = _write_pcm_wav(root / "cmd.wav", [0, 16384, -16384, 8192] * 400)

            fake_result = SimpleNamespace(
                text="<|en|><|NEUTRAL|><|Speech|>make this red",
                tokens=["<|en|>", "▁make", "▁this", "▁red"],
                timestamps=[0.0, 0.02, 0.05, 0.08],
            )
            fake_stream = mock.Mock()
            fake_stream.result = fake_result
            fake_rec = mock.Mock()
            fake_rec.create_stream.return_value = fake_stream
            from_sv = mock.Mock(return_value=fake_rec)
            fake_module = SimpleNamespace(OfflineRecognizer=SimpleNamespace(from_sense_voice=from_sv))

            with mock.patch.dict(sys.modules, {"sherpa_onnx": fake_module}), mock.patch.object(
                speech_worker, "_read_wav_float32", return_value=(16000, [0.0, 0.5, -0.5, 0.25] * 400)
            ):
                engine = speech_worker.SenseVoiceEngine(str(root))
                out = engine.transcribe(str(wav_path), language="en")

            self.assertEqual(out["text"], "make this red")
            self.assertEqual([w["text"] for w in out["words"]], ["make", "this", "red"])
            # Initialized with "auto", then cached "en" on explicit language request.
            self.assertEqual(from_sv.call_count, 2)
            self.assertEqual(from_sv.call_args_list[0].kwargs["language"], "auto")
            self.assertEqual(from_sv.call_args_list[1].kwargs["language"], "en")
            self.assertTrue(from_sv.call_args_list[0].kwargs["use_itn"])

    def test_sensevoice_hf_lookup_uses_int8_allow_patterns_without_requiring_fp32_onnx(self):
        with tempfile.TemporaryDirectory() as tmp:
            snap = Path(tmp)
            (snap / "model.int8.onnx").write_bytes(b"int8-onnx")
            (snap / "tokens.txt").write_text("0 <blk>\n", encoding="utf-8")
            calls = []

            def fake_snapshot_download(repo_id, **kwargs):
                calls.append((repo_id, kwargs))
                if "model.onnx" in (kwargs.get("allow_patterns") or []):
                    raise RuntimeError("IncompleteSnapshotError: 1 file(s) are missing (model.onnx)")
                return str(snap)

            fake_hf = SimpleNamespace(snapshot_download=fake_snapshot_download)
            with mock.patch.dict(sys.modules, {"huggingface_hub": fake_hf}), mock.patch.dict(
                os.environ, {"HF_HUB_OFFLINE": "1"}
            ):
                model_path, tokens_path = speech_worker._resolve_sensevoice_files(speech.SENSEVOICE_MODEL)

            self.assertEqual(model_path, snap / "model.int8.onnx")
            self.assertEqual(tokens_path, snap / "tokens.txt")
            self.assertEqual(
                calls,
                [(speech.SENSEVOICE_MODEL, {"allow_patterns": ["model.int8.onnx", "tokens.txt"], "local_files_only": True})],
            )

    def test_sensevoice_hf_lookup_falls_back_to_fp32_when_int8_absent(self):
        with tempfile.TemporaryDirectory() as tmp:
            snap = Path(tmp)
            (snap / "model.onnx").write_bytes(b"fp32-onnx")
            (snap / "tokens.txt").write_text("0 <blk>\n", encoding="utf-8")
            calls = []

            def fake_snapshot_download(repo_id, **kwargs):
                calls.append((repo_id, kwargs))
                if kwargs.get("allow_patterns") == ["model.int8.onnx", "tokens.txt"]:
                    raise RuntimeError("IncompleteSnapshotError: model.int8.onnx missing")
                return str(snap)

            fake_hf = SimpleNamespace(snapshot_download=fake_snapshot_download)
            with mock.patch.dict(sys.modules, {"huggingface_hub": fake_hf}), mock.patch.dict(
                os.environ, {"HF_HUB_OFFLINE": "1"}
            ):
                model_path, tokens_path = speech_worker._resolve_sensevoice_files("custom/fp32-only-sensevoice")

            self.assertEqual(model_path, snap / "model.onnx")
            self.assertEqual(tokens_path, snap / "tokens.txt")
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0][1]["allow_patterns"], ["model.int8.onnx", "tokens.txt"])
            self.assertEqual(calls[1][1]["allow_patterns"], ["model.onnx", "tokens.txt"])

    def test_read_wav_float32_pure_pcm_if_numpy_available_or_mocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav_path = _write_pcm_wav(Path(tmp) / "stereo.wav", [16384, 16384, -16384, -16384], rate=16000, channels=2)
            try:
                import numpy as np  # noqa: F401
            except ImportError:
                # Verify wave header parsing path directly without external numpy.
                with wave.open(str(wav_path), "rb") as wf:
                    self.assertEqual((wf.getframerate(), wf.getnchannels(), wf.getsampwidth()), (16000, 2, 2))
                return
            sr, samples = speech_worker._read_wav_float32(str(wav_path))
            self.assertEqual(sr, 16000)
            self.assertEqual(len(samples), 2)
            self.assertAlmostEqual(float(samples[0]), 0.5, places=3)
            self.assertAlmostEqual(float(samples[1]), -0.5, places=3)

    def test_download_passes_allow_patterns_for_sensevoice(self):
        captured = {}

        def fetch(model, **kwargs):
            captured["model"] = model
            captured["kwargs"] = kwargs
            return "/cache/sv"

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "blobs").mkdir()
            path = speech_worker.download(
                speech.SENSEVOICE_MODEL,
                fetch=fetch,
                folder=folder,
                total=239_000_000,
                pause=0,
                allow_patterns=["model.int8.onnx", "tokens.txt"],
            )
        self.assertEqual(path, "/cache/sv")
        self.assertEqual(captured["kwargs"], {"allow_patterns": ["model.int8.onnx", "tokens.txt"]})


class Tier0GateTest(unittest.TestCase):
    """Tier 0: fast gibberish, hallucination, and conversational chatter filter."""

    def test_ignores_hallucinations_gibberish_and_chatter_en_and_zh(self):
        should_ignore = [
            "Thanks for watching!",
            "Please like and subscribe to my channel",
            "Subtitles by Amara.org",
            "谢谢观看",
            "请不吝点赞订阅",
            "字幕由优优独播提供",
            "[Music]",
            "uh um okay yeah",
            "la la la la",
            "brrrrr",
            "xkcdq",
            "啊啊啊啊",
            "嗯嗯嗯",
            "这个这个这个",
            "Can you hear me?",
            "Is the microphone working?",
            "This headset is heavy",
            "Wait let me think about this",
            "Ready for the next task",
            "你能听见我说话吗",
            "这个头显有点重",
            "等一下让我想想",
            "可以下一个了吗",
            "What time is it?",
        ]
        for text in should_ignore:
            with self.subTest(text=text):
                decision = classify_utterance(text, scene_names=["Vase_Middle", "ModularSofa"], hands_free=True)
                self.assertEqual(decision.tier, "ignore", f"Expected ignore for {text!r}, got {decision}")

    def test_never_ignores_valid_3d_commands_meta_or_scene_objects(self):
        must_keep = [
            "make this red",
            "change it to deep green",
            "rotate this 90 degrees and make it 1.5x taller",
            "I want to walk there",
            "create a modern desk lamp on the desk",
            "arrange the two chairs flanking and facing the coffee table",
            "make Vase_Middle pretty",
            "把这个变成红色",
            "把中间的花瓶改成黄色",
            "把这个旋转90度并拉高1.5倍",
            "我想走到那里",
            "在书桌上创建一个台灯",
            "undo",
            "stop",
            "撤销",
            "2",
            "第二个",
        ]
        for text in must_keep:
            with self.subTest(text=text):
                decision = classify_utterance(text, scene_names=["Vase_Middle", "ModularSofa"], hands_free=True)
                self.assertNotEqual(decision.tier, "ignore", f"False-ignored valid command {text!r}: {decision}")

    def test_prototype_classifier_separates_intents(self):
        clf = PrototypeClassifier()
        chatter = clf.score("can you hear me is the mic working")
        self.assertGreater(chatter["ignore"], chatter["simple_edit"])
        simple = clf.score("make this deep green")
        self.assertGreater(simple["simple_edit"], simple["ignore"])
        zh_chatter = clf.score("你能听见我说话吗麦克风开了吗")
        self.assertGreater(zh_chatter["ignore"], zh_chatter["simple_edit"])

    def test_uncertain_side_talk_and_domain_commands_are_never_silently_dropped(self):
        uncertain = LayaVerdict(0.29, "ignore", 0.71, {"ignore": 0.71})
        ignore = LayaVerdict(0.01, "ignore", 0.99, {"ignore": 0.99})
        self.assertEqual(classify_utterance("a little more please", laya_verdict=uncertain).tier, "llm")
        self.assertEqual(classify_utterance("a little more please", hands_free=False, laya_verdict=ignore).tier, "llm")
        self.assertEqual(classify_utterance("Can you undo your changes?", laya_verdict=ignore).reason, "meta_or_choice")
        for text in ("把这个变蓝", "turn left", "create a lamp"):
            self.assertEqual(classify_utterance(text, laya_verdict=ignore).reason, "domain_signal")


class Tier1DirectPlannerTest(unittest.TestCase):
    """Tier 1: deterministic direct tool planner for simple repetitive Unity commands."""

    @staticmethod
    def _gaze_focus(uid=42, name="Vase_Middle", point=None, piece=None, misses=()):
        target = {
            "word": "this",
            "at": 0.4,
            "candidates": [{"uid": uid, "name": name, "score": 0.95, "point": point or [1.0, 0.8, 2.0]}],
            "piece": piece or {},
        }
        return {
            "selected": [],
            "selected_ids": [],
            "mode": "editor",
            "gaze": {
                "status": "resolved",
                "host": "unity",
                "source": "head",
                "targets": [target] if uid is not None else [],
                "misses": list(misses),
            },
        }

    def test_color_commands_en_and_zh(self):
        focus = self._gaze_focus(uid=42, name="Vase_Middle")
        for text, expected_hex in [
            ("make this red", "#D32F2F"),
            ("change this to deep green", "#1B5E20"),
            ("change material to red", "#D32F2F"),
            ("change the material color to deep green", "#1B5E20"),
            ("change this material to #2E5BFF", "#2E5BFF"),
            ("turn it warm beige", "#E8DCC8"),
            ("set this color to #2E5BFF", "#2E5BFF"),
            ("把这个变成深绿色", "#1B5E20"),
            ("把材质改成红色", "#D32F2F"),
            ("把这个材质颜色改成深绿色", "#1B5E20"),
            ("改成浅米色", "#EFE6D5"),
            ("这个涂成黄色", "#FBC02D"),
        ]:
            with self.subTest(text=text):
                d = plan_direct_unity_action(text, focus, ["Vase_Middle"], gaze_mode="on")
                self.assertEqual(d.tier, "direct", d)
                self.assertEqual(d.target_uid, 42)
                self.assertEqual(d.steps[0].kind, "set_color")
                self.assertEqual(d.steps[0].arguments["color"], expected_hex)

    def test_named_object_color_without_gaze_requires_unique_match(self):
        names = ["Vase_Left", "Vase_Middle", "Vase_Right", "CoffeeTable"]
        # Unique match succeeds without gaze
        d = plan_direct_unity_action("make the middle vase red", None, names, gaze_mode="off")
        self.assertEqual(d.tier, "direct")
        self.assertEqual(d.target_query, "Vase_Middle")
        self.assertEqual(d.steps[0].arguments["color"], "#D32F2F")

        zh = plan_direct_unity_action("把中间的花瓶改成黄色", None, names, gaze_mode="off")
        self.assertEqual(zh.tier, "direct")
        self.assertEqual(zh.target_query, "Vase_Middle")
        self.assertEqual(zh.steps[0].arguments["color"], "#FBC02D")

        # Ambiguous "the vase" (3 matches) escalates safely to Tier 2 LLM
        amb = plan_direct_unity_action("make the vase red", None, names, gaze_mode="off")
        self.assertEqual(amb.tier, "llm")

    def test_rotate_and_scale_single_and_compound_task2(self):
        focus = self._gaze_focus(uid=77, name="Sculpture")
        rot = plan_direct_unity_action("rotate this 90 degrees", focus, gaze_mode="on")
        self.assertEqual(rot.tier, "direct")
        self.assertEqual(rot.steps[0].kind, "rotate")
        self.assertEqual(rot.steps[0].arguments["delta"], [0.0, 90.0, 0.0])

        zh_rot = plan_direct_unity_action("把这个逆时针旋转四十五度", focus, gaze_mode="on")
        self.assertEqual(zh_rot.tier, "direct")
        self.assertEqual(zh_rot.steps[0].arguments["delta"], [0.0, -45.0, 0.0])

        tall = plan_direct_unity_action("make this 1.5x taller", focus, gaze_mode="on")
        self.assertEqual(tall.tier, "direct")
        self.assertEqual(tall.steps[0].arguments["multiplier"], [1.0, 1.5, 1.0])

        zh_tall = plan_direct_unity_action("把这个拉高1.5倍", focus, gaze_mode="on")
        self.assertEqual(zh_tall.tier, "direct")
        self.assertEqual(zh_tall.steps[0].arguments["multiplier"], [1.0, 1.5, 1.0])

        # Task 2 style compound on the same object
        combo = plan_direct_unity_action("rotate this 90 degrees and make it 1.5x taller", focus, gaze_mode="on")
        self.assertEqual(combo.tier, "direct", combo)
        self.assertEqual([s.kind for s in combo.steps], ["rotate", "scale"])
        self.assertEqual(combo.steps[0].arguments["delta"], [0.0, 90.0, 0.0])
        self.assertEqual(combo.steps[1].arguments["multiplier"], [1.0, 1.5, 1.0])

        zh_combo = plan_direct_unity_action("把这个旋转90度并拉高1.5倍", focus, gaze_mode="on")
        self.assertEqual(zh_combo.tier, "direct", zh_combo)
        self.assertEqual([s.kind for s in zh_combo.steps], ["rotate", "scale"])

    def test_walk_commands_en_and_zh(self):
        floor_focus = self._gaze_focus(
            uid=None,
            misses=[{"word": "there", "at": 0.9, "point": [2.0, 0.0, 5.0], "plane": "surface", "on": "Floor"}],
        )
        w1 = plan_direct_unity_action("I want to walk there", floor_focus, gaze_mode="on")
        self.assertEqual(w1.tier, "direct")
        self.assertEqual(w1.steps[0].kind, "walk_to")
        self.assertEqual(w1.steps[0].arguments, {"position": [2.0, 0.0, 5.0]})
        self.assertFalse(w1.steps[0].mutates)

        w2 = plan_direct_unity_action("我想走到那里", floor_focus, gaze_mode="on")
        self.assertEqual(w2.tier, "direct")
        self.assertEqual(w2.steps[0].arguments, {"position": [2.0, 0.0, 5.0]})

        w3 = plan_direct_unity_action("walk forward 2 meters", None, gaze_mode="off")
        self.assertEqual(w3.tier, "direct")
        self.assertEqual(w3.steps[0].arguments, {"direction": "forward", "distance": 2.0})

        w4 = plan_direct_unity_action("往前走两米", None, gaze_mode="off")
        self.assertEqual(w4.tier, "direct")
        self.assertEqual(w4.steps[0].arguments, {"direction": "forward", "distance": 2.0})

        w5 = plan_direct_unity_action("turn left 90 degrees", None, gaze_mode="off")
        self.assertEqual(w5.tier, "direct")
        self.assertEqual(w5.steps[0].arguments, {"turn_degrees": -90.0})

        w6 = plan_direct_unity_action("转身", None, gaze_mode="off")
        self.assertEqual(w6.tier, "direct")
        self.assertEqual(w6.steps[0].arguments, {"turn_degrees": 180.0})

        # Natural / polite EN & 中文 walk and turn phrasings
        for text, expected_args in [
            ("can you please walk to the right", {"direction": "right", "distance": 2.0}),
            ("could you walk to the right a little bit", {"direction": "right", "distance": 1.0}),
            ("walk to the right two meters", {"direction": "right", "distance": 2.0}),
            ("go straight", {"direction": "forward", "distance": 2.0}),
            ("walk straight ahead", {"direction": "forward", "distance": 2.0}),
            ("please turn around", {"turn_degrees": 180.0}),
            ("can you turn to the right", {"turn_degrees": 90.0}),
            ("look to the left", {"turn_degrees": -90.0}),
            ("往右边走", {"direction": "right", "distance": 2.0}),
            ("往左边走一点", {"direction": "left", "distance": 1.0}),
            ("可以往右走两米吗", {"direction": "right", "distance": 2.0}),
        ]:
            with self.subTest(text=text):
                d = plan_direct_unity_action(text, floor_focus, gaze_mode="on")
                self.assertEqual(d.tier, "direct", d)
                self.assertEqual(d.steps[0].kind, "walk_to")
                self.assertEqual(d.steps[0].arguments, expected_args)

        for text, expected_pos in [
            ("let's walk over there", [2.0, 0.0, 5.0]),
            ("take me over there", [2.0, 0.0, 5.0]),
        ]:
            with self.subTest(text=text):
                d = plan_direct_unity_action(text, floor_focus, gaze_mode="on")
                self.assertEqual(d.tier, "direct", d)
                self.assertEqual(d.steps[0].arguments, {"position": expected_pos})

    def test_natural_scale_rotate_and_move_phrasings(self):
        focus = self._gaze_focus(
            uid=42,
            name="Vase_Middle",
            misses=[{"word": "there", "at": 0.8, "point": [2.0, 0.0, 5.0], "plane": "surface", "on": "Floor"}],
        )
        for text, expected_kind in [
            ("scale it up", "scale"),
            ("scale it down", "scale"),
            ("shrink this", "scale"),
            ("enlarge this", "scale"),
            ("double this", "scale"),
            ("make this two times bigger", "scale"),
            ("please rotate it to the right", "rotate"),
            ("turn this 45 degrees to the left", "rotate"),
            ("rotate this a little bit", "rotate"),
            ("帮我把这个转一下", "rotate"),
            ("put this down", "move_rel"),
            ("let's make this yellow", "set_color"),
            ("能不能把这个变成绿色", "set_color"),
        ]:
            with self.subTest(text=text):
                d = plan_direct_unity_action(text, focus, ["Vase_Middle"], gaze_mode="on")
                self.assertEqual(d.tier, "direct", d)
                self.assertEqual(d.steps[0].kind, expected_kind)

        # When Laya tags an object move ("can you move this up" / "can you move this over there") as walk,
        # Tier 1 must fall through from `_parse_walk` to `_parse_move` instead of escalating to LLM.
        walk_verdict = LayaVerdict(
            is_command=0.82,
            intent="walk",
            intent_confidence=0.93,
            probabilities={"ignore": 0.18, "simple_edit": 0.03, "walk": 0.77, "complex_llm": 0.02},
            action_probabilities={"simple_edit": 0.04, "walk": 0.93, "complex_llm": 0.03},
        )
        mv_up = plan_direct_unity_action("can you move this up", focus, gaze_mode="on", laya_verdict=walk_verdict)
        self.assertEqual(mv_up.tier, "direct")
        self.assertEqual(mv_up.steps[0].kind, "move_rel")

        mv_there = plan_direct_unity_action("can you move this over there", focus, gaze_mode="on", laya_verdict=walk_verdict)
        self.assertEqual(mv_there.tier, "direct")
        self.assertEqual(mv_there.steps[0].kind, "move_to_point")

    def test_complex_multi_object_and_creation_escalate_to_llm(self):
        focus = self._gaze_focus(uid=42, name="Desk")
        must_escalate = [
            "create a modern desk lamp here",
            "add a wooden chair next to the desk",
            "move both chairs to flank and face the coffee table",
            "align all vases evenly",
            "make this look like brushed metallic gold",
            "can you make this look like brushed gold",
            "please arrange the two chairs around the table",
            "change material to wood",
            "write a script to spin this continuously",
            "在书桌上创建一个现代台灯",
            "把两把椅子摆在咖啡桌两侧并面向桌子",
            "把材质改成木头",
            "修改材质粗糙度",
        ]
        for text in must_escalate:
            with self.subTest(text=text):
                d = plan_direct_unity_action(text, focus, ["Desk", "Chair_1", "Chair_2"], gaze_mode="on")
                self.assertEqual(d.tier, "llm", f"Should escalate to LLM: {text!r}, got {d}")

    def test_multi_submesh_color_escalates_to_llm(self):
        focus = self._gaze_focus(
            uid=50,
            name="Sofa",
            piece={"material": "Cushion_Fabric", "submesh": 1, "submeshes": 3},
        )
        d = plan_direct_unity_action("make this warm beige", focus, gaze_mode="on")
        self.assertEqual(d.tier, "llm")
        self.assertIn("multi_submesh", d.reason)

    def test_incomplete_or_contradictory_requests_never_partially_execute(self):
        focus = self._gaze_focus()
        for text in (
            "delete this and move the other one", "delete this if you can", "select this or that",
            "make this red and that chair blue", "make this light dusty red", "make this not red",
            "make this red and make that blue", "make this red and rotate that 90 degrees",
            "walk forward three steps", "往前走两步",
            "make this bigger and then delete it", "make this bigger and turn it red and rotate it 90 degrees",
            "rotate this left vase 90 degrees", "delete this sofa", "rotate this vase to 90 degrees",
            "rotate this counterclockwise 90 degrees clockwise", "turn left 0 degrees",
            "把这个椅子改成蓝色", "删除这个和那个", "把左边的花瓶和椅子改成蓝色", "不要把这个改成红色",
        ):
            with self.subTest(text=text):
                plan = plan_direct_unity_action(text, focus, ["Vase_Middle", "Chair"], gaze_mode="on")
                self.assertEqual(plan.tier, "llm", plan)
                self.assertFalse(plan.steps)

    def test_study_phrasings_preserve_amount_and_target(self):
        for text in ("make this vase one point five times taller", "make this 1.5 x taller",
                     "make this one and a half times taller", "make this 50% taller", "把这个花瓶拉高一点五倍"):
            with self.subTest(text=text):
                d = plan_direct_unity_action(text, self._gaze_focus(), gaze_mode="on")
                self.assertEqual(d.tier, "direct", d)
                self.assertEqual(d.steps[0].arguments["multiplier"], [1, 1.5, 1])
        d = plan_direct_unity_action("rotate this around 90 degrees", self._gaze_focus(), gaze_mode="on")
        self.assertEqual(d.steps[0].arguments["delta"], [0, 90, 0])
        for text in ("back up", "go back", "move me back"):
            d = plan_direct_unity_action(text, None)
            self.assertEqual(d.steps[0].arguments["direction"], "back")
        focus = self._gaze_focus(name="default (in Sofa_Cushion_Left)", piece={
            "object": "Rooms", "object_uid": 99,
            "path": "Rooms/T2_Sofa/ModularSofa/Sofa_Cushion_Left/default",
        })
        self.assertEqual(plan_direct_unity_action("make this sofa yellow", focus, gaze_mode="on").tier, "llm")
        for text in ("make this seat cushion yellow", "把这个坐垫改成黄色"):
            d = plan_direct_unity_action(text, focus, gaze_mode="on")
            self.assertEqual(d.tier, "direct", d)
            self.assertEqual(d.target_uid, 42)

    def test_weak_gaze_and_containers_never_get_direct_edits(self):
        focus = self._gaze_focus()
        top = focus["gaze"]["targets"][0]["candidates"]
        top[0]["score"] = 0.2
        self.assertEqual(plan_direct_unity_action("delete this", focus, gaze_mode="on").tier, "llm")
        top[0]["score"] = 0.61
        top.append({"uid": 22, "name": "Vase_Left", "score": 0.39})
        self.assertEqual(plan_direct_unity_action("rotate this 90 degrees", focus, gaze_mode="on").tier, "llm")
        for name in ("Rooms", "T1_Vases", "Architecture"):
            self.assertEqual(plan_direct_unity_action("delete this", self._gaze_focus(name=name), gaze_mode="on").tier, "llm")
            self.assertEqual(plan_direct_unity_action("delete this", {"selected_ids": [42], "selected": [name]}).tier, "llm")
            self.assertEqual(plan_direct_unity_action(f"delete {name}", None, [name]).tier, "llm")

    def test_nested_room_container_never_promotes_transform_to_rooms_root(self):
        # Regression: looking at Rooms/T1_Vases/Vase_Middle/default must rotate Vase_Middle, NEVER Rooms!
        focus = self._gaze_focus(
            uid=5497558171609,
            name="default (in Vase_Middle)",
            piece={
                "object": "Rooms",
                "object_uid": 5497558171986,
                "path": "Rooms/T1_Vases/Vase_Middle/default",
                "material": "Mat_Vase_Middle",
            },
        )
        d = plan_direct_unity_action(
            "Can you rotate this vase for like 90 degrees.",
            focus,
            ["Rooms", "T1_Vases", "Vase_Middle", "Vase_Left", "default"],
            gaze_mode="on",
        )
        self.assertEqual(d.tier, "direct", d)
        self.assertIsNone(d.target_uid)
        self.assertEqual(d.target_query, "Vase_Middle")
        self.assertEqual(d.target_name, "Vase_Middle")
        self.assertEqual(d.steps[0].kind, "rotate")
        self.assertEqual(d.steps[0].arguments["delta"], [0.0, 90.0, 0.0])

        # If immediate parent isn't uniquely resolvable in scene_names, escalate safely instead of touching Rooms.
        esc = plan_direct_unity_action(
            "rotate this 90 degrees",
            focus,
            ["Rooms", "Vase_Middle", "Vase_Middle"],
            gaze_mode="on",
        )
        self.assertEqual(esc.tier, "llm")
        self.assertIn("nested_prefab_target", esc.reason)


class DirectUnityBridge(VRBridge):
    """VRBridge extended with real Unity fixed-tool handlers for direct execution tests."""

    def __init__(self, samples=()):
        super().__init__(samples=samples)
        self.tool_calls: list[tuple[str, dict]] = []
        self.objects = [
            {"id": 42, "name": "Vase_Middle", "parent": None, "selected": False},
            {"id": 88, "name": "ChildMesh", "parent": "Room_T1", "selected": False},
        ]
        self.details = {
            42: {"ok": True, "id": 42, "name": "Vase_Middle", "position": [1.0, 0.8, 2.0], "rotation": [0.0, 10.0, 0.0], "scale": [1.0, 1.0, 1.0]},
            88: {"ok": True, "id": 88, "name": "ChildMesh", "position": [0.0, 0.5, 0.0], "rotation": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
        }
        self.fail_color_error: str | None = None

    def request(self, req, timeout=None):
        if req["cmd"] == "scene_names":
            return {"ok": True, "names": list(dict.fromkeys(o["name"] for o in self.objects))}
        if req["cmd"] == "tool":
            name, args = req["name"], dict(req.get("arguments") or {})
            self.tool_calls.append((name, args))
            if name == "get_scene_objects":
                return {"ok": True, "objects": list(self.objects)}
            if name == "get_object_details":
                return dict(self.details.get(args.get("target"), {"ok": False, "error": "not found"}))
            if name == "set_color":
                if self.fail_color_error:
                    return {"ok": False, "error": self.fail_color_error}
                return {"ok": True, "id": args.get("target"), "color": args.get("color")}
            if name in ("transform_object", "delete_object", "duplicate_object", "select_object", "walk_to"):
                return {"ok": True, "id": args.get("target")}
        if req["cmd"] == "end_edit":
            self.calls.append("end_edit")
            return {"ok": True}
        return super().request(req, timeout)


class PracticeNavigationTest(unittest.TestCase):
    def test_conversational_requests(self):
        for phrase, direction, distance in (
            ("Can you please walk forward?", "forward", 2),
            ("Hey, can you please, walk forwards for me?", "forward", 2),
            ("Could you take a step back, please?", "back", 1),
            ("I would like to go forward.", "forward", 2),
            ("I'd like you to take two steps to the right.", "right", 2),
            ("Could we walk backwards a bit?", "back", 1),
            ("你可以帮我往前走吗？", "forward", 2),
            ("请你往后走一步。", "back", 1),
        ):
            with self.subTest(phrase=phrase):
                result = plan_direct_unity_action(practice_request(phrase), None)
                self.assertEqual(result.reason, "direct:walk_dir")
                self.assertEqual(result.steps[0].arguments, {"direction": direction, "distance": distance})
        turn = plan_direct_unity_action(practice_request("Would you mind turning left?"), None)
        self.assertEqual(turn.steps[0].arguments, {"turn_degrees": -90})
        for phrase in ("Please go where I’m looking.", "Can you walk over there?", "请走到那里。"):
            self.assertEqual(practice_request(phrase), "walk there")

    def test_negations_chatter_and_edits_are_not_navigation(self):
        for phrase in ("Don't walk forward", "Can you please not walk forward?", "不要往前走",
                       "I said walk there earlier", "Walk forward and paint that blue", "Move that forward"):
            with self.subTest(phrase=phrase):
                request = practice_request(phrase)
                self.assertNotEqual(request, "walk there")
                self.assertNotIn(plan_direct_unity_action(request, None).reason,
                                 ("direct:walk_dir", "direct:walk_turn"))

    def test_practice_does_not_change_trial_language_or_gaze(self):
        t = TempCtx(settings=Settings(voice_host="unity_vr", stt_language="zh", gaze_mode="off"))
        self.addCleanup(t.cleanup)
        for practice, language, mode in ((True, "auto", "on"), (False, "zh", "off")):
            voice = build_voice(t.ctx, EventBus(), {"refiner": "claude", "editor": "claude"}, practice=practice)
            self.assertEqual(voice.gaze_mode, mode)
            self.assertEqual(voice.language, language)
            self.assertEqual(voice.factories.stt().argv[-2:], ["--language", language])


class FastRouterVoiceServiceTest(VoiceTestBase):
    """End-to-end VoiceService integration tests with fast_router=True."""

    def setUp(self):
        super().setUp()
        self.bridge = DirectUnityBridge(looking(42, "Vase_Middle", (1.0, 0.8, 2.0), normal=(0, 0, 1)))
        self.refiner = FakeSession([TurnResult(json.dumps({"kind": "command", "text": "Fallback edit."}), False)])
        self.editor = FakeSession([TurnResult("Fallback editor done.", False, ["execute_csharp"])])

    def test_hands_free_gibberish_and_chatter_skip_both_llms(self):
        self.stt = FakeStt(["this headset is heavy"], words=[{"text": "this", "start": 0.1, "end": 0.3}])
        self.build(host="unity", vr=True, gaze_mode="on", hands_free=True, fast_router=True).start()
        self.service.ptt("down", 1002.0)
        self.service.ptt("up", 1003.0)
        # Note: PTT record has _auto=False; simulate hands-free record directly via _transcribe path
        wait_for(lambda: self.service.recent and self.last_record()["stage"] in ("done", "ignored", "failed"))
        rec = self.last_record()
        self.assertEqual(rec["kind"], "ignore")
        self.assertEqual(rec["route"], "fast_ignore")
        self.assertEqual(self.refiner.sent, [])
        self.assertEqual(self.editor.sent, [])

    def test_direct_color_and_task2_compound_skip_both_llms_and_push_one_undo(self):
        words = [
            {"text": "rotate", "start": 0.1, "end": 0.3},
            {"text": "this", "start": 0.4, "end": 0.6},
            {"text": "90", "start": 0.6, "end": 0.8},
            {"text": "degrees", "start": 0.8, "end": 1.0},
            {"text": "and", "start": 1.0, "end": 1.1},
            {"text": "make", "start": 1.1, "end": 1.2},
            {"text": "it", "start": 1.2, "end": 1.3},
            {"text": "1.5x", "start": 1.3, "end": 1.5},
            {"text": "taller", "start": 1.5, "end": 1.8},
        ]
        self.stt = FakeStt(["rotate this 90 degrees and make it 1.5x taller"], words=words)
        self.build(host="unity", vr=True, gaze_mode="on", fast_router=True).start()
        rec = self.speak()
        self.assertEqual(rec["stage"], "done", rec["error"])
        self.assertEqual(rec["route"], "fast_direct")
        self.assertEqual(self.refiner.sent, [])
        self.assertEqual(self.editor.sent, [])
        self.assertTrue(rec["undo_step"])
        self.assertEqual(len(self.bridge.pushed), 1)
        # Verify exact Unity bridge calls: get_object_details -> rotate (+90 on Y: 10->100) -> scale (1.5x Y)
        self.assertEqual([name for name, _ in self.bridge.tool_calls], ["get_object_details", "transform_object", "transform_object"])
        self.assertEqual(self.bridge.tool_calls[1][1], {"target": 42, "rotation": [0.0, 100.0, 0.0]})
        self.assertEqual(self.bridge.tool_calls[2][1], {"target": 42, "scale": [1.0, 1.5, 1.0]})

    def test_practice_walk_there_uses_live_vr_gaze_without_saving_inputs(self):
        self.bridge.samples = looking(7, "Floor", (2.5, 0, 4))
        self.stt = FakeStt(["Could you please walk over there?"], words=[{"text": "there", "start": 0.7, "end": 1.0}])
        service = self.build(host="unity", vr=True, practice=True, gaze_mode="off", language="zh")
        events = []
        service.bus.add_listener(events.append)
        service.start()
        service.ptt("down", 1002.0)
        service.ptt("up", 1003.0)
        wait_for(lambda: len(self.bridge.tool_calls) == 1 and service.state == "ready")
        self.assertTrue(self.bridge.asked)
        self.assertTrue(all(p["gaze_mode"] == "on" and p["gaze_live"] and p["vr"] for p in self.bridge.polls))
        self.assertEqual(self.bridge.tool_calls, [("walk_to", {"position": [2.5, 0, 4]})])
        self.bridge.samples = []
        service.say("Walk there")
        wait_for(lambda: "floor" in service.snapshot()["practice_feedback"])
        self.assertEqual(len(self.bridge.tool_calls), 1)
        self.assertFalse(self.bridge.pushed or self.refiner.sent or self.editor.sent)
        self.assertFalse(any(e.kind == "voice.command" for e in events))
        self.assertFalse(service.recent)
        self.assertFalse(any(Path(self.tmp.name).iterdir()))

    def test_direct_walk_runs_without_undo_or_llm(self):
        self.bridge.samples = looking(7, "Floor", (2.5, 0.0, 4.0), normal=(0.0, 1.0, 0.0))
        words = [{"text": "走", "start": 0.1, "end": 0.2}, {"text": "到", "start": 0.2, "end": 0.3},
                 {"text": "那", "start": 0.4, "end": 0.55}, {"text": "里", "start": 0.55, "end": 0.7}]
        self.stt = FakeStt(["走到那里"], words=words)
        self.build(host="unity", vr=True, gaze_mode="on", fast_router=True).start()
        rec = self.speak()
        self.assertEqual(rec["stage"], "done", rec["error"])
        self.assertEqual(rec["route"], "fast_direct")
        self.assertEqual(self.refiner.sent, [])
        self.assertEqual(self.editor.sent, [])
        self.assertEqual(self.bridge.tool_calls, [("walk_to", {"position": [2.5, 0.0, 4.0]})])
        self.assertEqual(self.bridge.pushed, [])  # walking must never touch Undo

    def test_direct_set_color_falls_back_cleanly_to_llm_when_target_has_no_renderer(self):
        self.bridge.fail_color_error = "Target has no material renderer"
        words = [{"text": "make", "start": 0.1, "end": 0.3}, {"text": "this", "start": 0.4, "end": 0.6}, {"text": "red", "start": 0.7, "end": 0.9}]
        self.stt = FakeStt(["make this red"], words=words)
        self.build(host="unity", vr=True, gaze_mode="on", fast_router=True).start()
        rec = self.speak()
        self.assertEqual(rec["stage"], "done", rec["error"])
        self.assertEqual(rec["route"], "llm")
        self.assertIn("fallback:Target has no material renderer", rec["route_reason"])
        self.assertIn("end_edit", self.bridge.calls)
        self.assertEqual(len(self.refiner.sent), 1)
        self.assertEqual(len(self.editor.sent), 1)

    def test_settings_and_wiring_enable_fast_router_by_default(self):
        s = Settings()
        self.assertTrue(s.fast_router)
        self.assertFalse(update_settings(s, {"fast_router": False}).fast_router)
        self.assertEqual(update_settings(s, {"stt_engine": "sensevoice"}).stt_engine, "sensevoice")

    def test_nested_vase_and_undo_rehearsal(self):
        self.bridge.samples = looking(88, "default", (1, 1, 1), parent="Vase_Middle", root="Rooms", root_uid=99,
                                      path="Rooms/T1_Vases/Vase_Middle/default")
        self.bridge.objects[1].update(name="default", parent="Vase_Middle")
        self.stt = FakeStt(["Can you rotate this vase for like 90 degrees.", "Go back.", "Do your changes, it's wrong."],
                           words=[{"text": "this", "start": 0.4, "end": 0.6}])
        self.build(host="unity", vr=True, gaze_mode="on", fast_router=True).start()
        self.assertEqual(self.speak()["route"], "fast_direct")
        self.assertEqual(self.bridge.tool_calls[-1], ("transform_object", {"target": 42, "rotation": [0, 100, 0]}))
        self.assertEqual(self.speak()["route_reason"], "direct:walk_dir")
        self.assertEqual(self.bridge.undos, 0)
        self.assertEqual(self.speak()["kind"], "undo")
        self.assertEqual(self.bridge.undos, 1)
        self.assertFalse(self.refiner.sent or self.editor.sent)

    def test_named_cushion_without_gaze_colors_only_its_renderer(self):
        self.bridge.objects[0].update(name="Sofa_Cushion_Left", parent="ModularSofa")
        self.bridge.objects[1].update(name="default", parent="Sofa_Cushion_Left")
        self.bridge.details[42].update(name="Sofa_Cushion_Left", components=["Transform"])
        self.stt = FakeStt(["paint the left cushion red"])
        self.build(host="unity", vr=True, gaze_mode="off", fast_router=True).start()
        self.assertEqual(self.speak()["route"], "fast_direct")
        self.assertEqual(self.bridge.tool_calls[-1], ("set_color", {"target": 88, "color": "#D32F2F"}))
        self.assertFalse(self.refiner.sent or self.editor.sent)

    def test_stale_nested_gaze_does_not_transform_a_replacement_parent(self):
        self.bridge.samples = looking(1234, "default", (1, 1, 1), parent="Vase_Middle", root="Rooms", root_uid=99,
                                      path="Rooms/T1_Vases/Vase_Middle/default")
        self.stt = FakeStt(["rotate this vase 90 degrees"], words=[{"text": "this", "start": 0.4, "end": 0.6}])
        self.build(host="unity", vr=True, gaze_mode="on", fast_router=True).start()
        rec = self.speak()
        self.assertEqual(rec["stage"], "failed")
        self.assertEqual(self.bridge.tool_calls, [("get_scene_objects", {})])
        self.assertFalse(self.refiner.sent or self.editor.sent)

        t = TempCtx(which={"ffmpeg": "/usr/bin/ffmpeg", "uv": "/usr/bin/uv"})
        self.addCleanup(t.cleanup)
        voice = build_voice(t.ctx, EventBus(), {"refiner": "claude", "editor": "claude"})
        self.assertTrue(voice.fast_router)
        t.ctx.settings = update_settings(t.ctx.settings, {"fast_router": False})
        voice_off = build_voice(t.ctx, EventBus(), {"refiner": "claude", "editor": "claude"})
        self.assertFalse(voice_off.fast_router)


class LayaIntegrationTest(unittest.TestCase):
    """Real Laya worker protocol, rack component, System 1 veto, and wiring tests."""

    def test_laya_service_real_subprocess_protocol_and_failure(self):
        worker = Path(laya_worker.__file__)
        svc = LayaService(Path(sys.executable), worker, router_comp.LAYA_MODEL, env={"GAZEVOICE_FAKE_LAYA": "1"})
        try:
            load_s = svc.start(timeout=20)
            self.assertGreaterEqual(load_s, 0.0)
            self.assertTrue(svc.alive)
            self.assertEqual(svc.device, "cpu-fake")

            v_ignore = svc.classify("This headset is heavy")
            self.assertIsNotNone(v_ignore)
            self.assertEqual(v_ignore.intent, "ignore")
            self.assertLess(v_ignore.is_command, 0.2)

            v_edit = svc.classify("把这个变成红色", scene_objects=["Vase_Middle"])
            self.assertEqual(v_edit.intent, "simple_edit")
            self.assertGreater(v_edit.is_command, 0.8)

            v_walk = svc.classify("walk forward 2 meters")
            self.assertEqual(v_walk.intent, "walk")

            v_complex = svc.classify("make this look antique red")
            self.assertEqual(v_complex.intent, "complex_llm")
        finally:
            svc.stop()
        self.assertFalse(svc.alive)

        broken = LayaService(Path(sys.executable), worker, router_comp.LAYA_MODEL, env={"GAZEVOICE_FAKE_LAYA": "fail"})
        with self.assertRaisesRegex(LayaError, "could not load Laya"):
            broken.start(timeout=20)

    def test_parse_laya_result_matches_real_laya_agent_output_shape(self):
        raw = {
            "model": "laya-rl-agent",
            "answers": {
                "is_command": {"type": "noul", "noul": 0.9312, "confidence": 0.9312, "answer_confidence": 0.9312},
                "intent": {
                    "type": "choice",
                    "choice": "simple_edit",
                    "probabilities": {"ignore": 0.02, "simple_edit": 0.89, "walk": 0.01, "complex_llm": 0.08},
                    "confidence": 0.84,
                    "answer_confidence": 0.89,
                },
            },
        }
        parsed = laya_worker.parse_laya_result(raw)
        self.assertEqual(parsed["is_command"], 0.9312)
        self.assertEqual(parsed["intent"], "simple_edit")
        self.assertEqual(parsed["intent_confidence"], 0.89)
        self.assertEqual(parsed["probabilities"]["simple_edit"], 0.89)

    def test_parse_laya_result_two_choice_schema_and_build_state_request_key(self):
        state = laya_worker.build_state("create a modern desk lamp on the desk", scene_objects=["Desk", "Lamp"])
        self.assertEqual(state, {"request": "create a modern desk lamp on the desk"})

        raw_complex = {
            "answers": {
                "is_command": {"type": "choice", "choice": "yes", "probabilities": {"yes": 0.922, "no": 0.078}},
                "action": {
                    "type": "choice",
                    "choice": "complex_task",
                    "probabilities": {"basic_edit": 0.002, "walk": 0.0, "complex_task": 0.998},
                },
            }
        }
        parsed = laya_worker.parse_laya_result(raw_complex)
        self.assertEqual(parsed["is_command"], 0.922)
        self.assertEqual(parsed["intent"], "complex_llm")
        self.assertEqual(parsed["intent_confidence"], 0.998)
        self.assertEqual(parsed["action_probabilities"]["complex_llm"], 0.998)
        self.assertAlmostEqual(sum(parsed["probabilities"].values()), 1.0, places=3)

        raw_ignore = {
            "answers": {
                "is_command": {"type": "choice", "choice": "no", "probabilities": {"yes": 0.369, "no": 0.631}},
                "action": {
                    "type": "choice",
                    "choice": "basic_edit",
                    "probabilities": {"basic_edit": 0.937, "walk": 0.005, "complex_task": 0.058},
                },
            }
        }
        ignored = laya_worker.parse_laya_result(raw_ignore)
        self.assertEqual(ignored["intent"], "ignore")
        self.assertEqual(ignored["intent_confidence"], 0.631)
        self.assertEqual(ignored["probabilities"]["ignore"], 0.631)

    def test_compound_chatter_and_domain_walk_and_turn_gating(self):
        # Compound hardware chatter is dropped in Tier 0 even if Laya returned simple_edit.
        noisy_verdict = LayaVerdict(
            is_command=0.77,
            intent="simple_edit",
            intent_confidence=0.94,
            probabilities={"ignore": 0.23, "simple_edit": 0.72, "walk": 0.01, "complex_llm": 0.04},
            action_probabilities={"simple_edit": 0.94, "walk": 0.01, "complex_llm": 0.05},
        )
        gate = classify_utterance(
            "This headset is a bit heavy, can you hear me?",
            hands_free=True,
            laya_verdict=noisy_verdict,
        )
        self.assertEqual(gate.tier, "ignore")
        self.assertEqual(gate.reason, "chatter_pattern")

        # Explicit 3D walk command with strong action_probabilities={"walk": 0.999} is NOT falsely ignored
        # and still runs direct walk_to even if Laya's is_command score dipped.
        dip_walk = LayaVerdict(
            is_command=0.137,
            intent="ignore",
            intent_confidence=0.863,
            probabilities={"ignore": 0.863, "simple_edit": 0.0, "walk": 0.137, "complex_llm": 0.0},
            action_probabilities={"simple_edit": 0.0, "walk": 0.999, "complex_llm": 0.001},
        )
        self.assertNotEqual(classify_utterance("我想走到那里", hands_free=True, laya_verdict=dip_walk).tier, "ignore")
        floor_focus = Tier1DirectPlannerTest._gaze_focus(
            uid=None,
            misses=[{"word": "那里", "at": 0.6, "point": [2.0, 0.0, 5.0], "plane": "surface", "on": "Floor"}],
        )
        walk_plan = plan_direct_unity_action("我想走到那里", floor_focus, gaze_mode="on", laya_verdict=dip_walk)
        self.assertEqual(walk_plan.tier, "direct")
        self.assertEqual(walk_plan.steps[0].kind, "walk_to")

        # Camera turn labeled simple_edit by Laya still parses as direct walk_to.
        turn_verdict = LayaVerdict(
            is_command=0.969,
            intent="simple_edit",
            intent_confidence=0.999,
            probabilities={"ignore": 0.031, "simple_edit": 0.968, "walk": 0.001, "complex_llm": 0.0},
            action_probabilities={"simple_edit": 0.999, "walk": 0.001, "complex_llm": 0.0},
        )
        turn_plan = plan_direct_unity_action("turn left 90 degrees", None, gaze_mode="off", laya_verdict=turn_verdict)
        self.assertEqual(turn_plan.tier, "direct")
        self.assertEqual(turn_plan.steps[0].arguments, {"turn_degrees": -90.0})

    def test_laya_verdict_overrides_heuristics_and_vetoes_nuanced_edits(self):
        # Unseen conversational sentence NOT in regexes: Laya catches it cleanly!
        v_ignore = LayaVerdict(
            is_command=0.05,
            intent="ignore",
            intent_confidence=0.94,
            probabilities={"ignore": 0.94, "simple_edit": 0.02, "walk": 0.01, "complex_llm": 0.03},
        )
        gate = classify_utterance("I wonder if we should grab coffee after this", hands_free=True, laya_verdict=v_ignore)
        self.assertEqual(gate.tier, "ignore")
        self.assertEqual(gate.reason, "laya_ignore")

        # Nuanced utterance that a naive color regex might match: Laya VETOES direct tool & escalates to LLM!
        v_complex = LayaVerdict(
            is_command=0.93,
            intent="complex_llm",
            intent_confidence=0.88,
            probabilities={"ignore": 0.01, "simple_edit": 0.10, "walk": 0.01, "complex_llm": 0.88},
        )
        focus = Tier1DirectPlannerTest._gaze_focus(uid=42, name="Vase_Middle")
        plan = plan_direct_unity_action("make this red", focus, ["Vase_Middle"], gaze_mode="on", laya_verdict=v_complex)
        self.assertEqual(plan.tier, "llm")
        self.assertEqual(plan.reason, "laya_escalate:complex_llm")

    def test_laya_rack_component_lifecycle_and_windows_install(self):
        t = TempCtx(which={"uv": "uv"})
        self.addCleanup(t.cleanup)
        ids = [c.id for c in build_components(t.ctx)]
        self.assertEqual(ids[ids.index("gaze") + 1], "router")

        unit = router_comp.LayaRouter(t.ctx)
        unit.hf_home = t.root / "hf"
        self.assertEqual(unit.check().health, Health.MISSING)
        self.assertTrue(unit.check().offers("install"))

        with mock.patch.object(router_comp, "is_windows", return_value=True), mock.patch.object(
            t.runner, "stream", return_value=0
        ) as stream:
            unit.action_install(make_job("router", "install"))
        create, install, download = [call.args[0] for call in stream.call_args_list]
        self.assertEqual(stream.call_args_list[0].kwargs["env"]["UV_PYTHON_PREFERENCE"], "only-managed")
        self.assertIn("laya>=0.7,<1", install)
        self.assertIn(router_comp.LAYA_MODEL, download)
        self.assertIn("--download-only", download)

        # Remote /v1/systemone URL marks router READY without local venv
        t.ctx.settings = update_settings(t.ctx.settings, {"router_url": "http://127.0.0.1:8000"})
        self.assertEqual(unit.check().health, Health.READY)
        voice_remote = build_voice(t.ctx, EventBus(), {"refiner": "claude", "editor": "claude"})
        self.assertIsInstance(voice_remote.factories.router(), SystemOneHttpClient)
        self.assertEqual(voice_remote.factories.router().url, "http://127.0.0.1:8000/v1/systemone")


class LayaEndToEndVoiceTest(VoiceTestBase):
    """VoiceService driven end-to-end with the real LayaService subprocess (fake backend)."""

    def setUp(self):
        super().setUp()
        self.bridge = DirectUnityBridge(looking(42, "Vase_Middle", (1.0, 0.8, 2.0), normal=(0, 0, 1)))
        self.refiner = FakeSession([TurnResult(json.dumps({"kind": "command", "text": "Complex edit."}), False)])
        self.editor = FakeSession([TurnResult("Complex editor done.", False, ["execute_csharp"])])

    def _start_with_laya(self):
        worker = Path(laya_worker.__file__)
        svc = self.build(host="unity", vr=True, gaze_mode="on", hands_free=True, fast_router=True)
        svc.factories.router = lambda: LayaService(
            Path(sys.executable), worker, router_comp.LAYA_MODEL, env={"GAZEVOICE_FAKE_LAYA": "1"}
        )
        svc.start()
        self.assertEqual(svc.snapshot()["router"]["backend"], "laya")
        return svc

    def test_rules_handle_clear_edits_and_laya_checks_unfamiliar_speech(self):
        words = [{"text": "make", "start": 0.1, "end": 0.3}, {"text": "this", "start": 0.4, "end": 0.6}, {"text": "red", "start": 0.7, "end": 0.9}]
        self.stt = FakeStt(["make this red", "make this antique red", "antique patina please"], words=words)
        svc = self._start_with_laya()

        # No neural inference on a known command.
        rec1 = self.speak()
        self.assertEqual(rec1["stage"], "done", rec1["error"])
        self.assertEqual(rec1["route"], "fast_direct")
        self.assertEqual(rec1["model"], "fast-router")
        self.assertIsNone(rec1["laya"])
        self.assertEqual(self.refiner.sent, [])
        self.assertEqual(self.editor.sent, [])
        self.assertEqual(self.bridge.tool_calls, [("set_color", {"target": 42, "color": "#D32F2F"})])

        # The complex guard routes directly to the full pipeline.
        rec2 = self.speak()
        self.assertEqual(rec2["stage"], "done", rec2["error"])
        self.assertEqual(rec2["route"], "llm")
        self.assertIsNone(rec2["laya"])
        self.assertEqual(rec2["route_reason"], "complex_guard")
        self.assertEqual(len(self.refiner.sent), 1)
        self.assertEqual(len(self.editor.sent), 1)
        self.assertEqual(svc.snapshot()["router"]["device"], "cpu-fake")
        rec3 = self.speak()
        self.assertEqual(rec3["laya"]["intent"], "complex_llm")
        self.assertEqual(rec3["route"], "llm")


if __name__ == "__main__":
    unittest.main()
