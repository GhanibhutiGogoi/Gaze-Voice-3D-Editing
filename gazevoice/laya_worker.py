"""Local System 1 intent classifier worker powered by Laya (convaiinnovations/laya-multilingual).

Runs inside GazeVoice's isolated `venvs/laya` environment so PyTorch / transformers never
pollute the main GazeVoice environment or speech venv.

Download only (dashboard Install button):
    python laya_worker.py --model convaiinnovations/laya-multilingual --download-only

Test (dashboard Test button):
    python laya_worker.py --model convaiinnovations/laya-multilingual --test

Serve (voice loop; model stays loaded in memory):
    python laya_worker.py --serve --model convaiinnovations/laya-multilingual
    -> prints {"ready": true, "device": "cuda|mps|cpu", "load_seconds": ...}
    <- reads  {"id": 1, "text": "...", "scene_objects": [...], "gaze": "...", "hands_free": true}
    -> prints {"id": 1, "is_command": 0.94, "intent": "simple_edit", "intent_confidence": 0.91,
               "probabilities": {...}, "seconds": 0.03}

GAZEVOICE_FAKE_LAYA=1 swaps in a fast deterministic fake for protocol tests; =fail makes loading fail.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

# Tell transformers never to touch TensorFlow (avoids native crashes when TF is absent/broken).
os.environ.setdefault("USE_TF", "0")

DEFAULT_MODEL = "convaiinnovations/laya-multilingual"

# Typed System 1 questions evaluated in a SINGLE bidirectional forward pass per utterance.
# Uses two-option `choice` for `is_command` (the `laya-multilingual` card warns `noul`
# under-reports positive probabilities) and references the state field `` `request` `` in backticks.
ROUTING_QUESTIONS: dict[str, dict[str, Any]] = {
    "is_command": {
        "type": "choice",
        "instructions": "Is `request` an intentional command to edit a 3D scene or move/walk in it?",
        "criteria": {
            "yes": "a command to edit, move, color, resize, rotate, delete, undo, create, or walk in the 3D scene",
            "no": "casual chat, thinking aloud, filler words, questions to a person, or comments about hardware",
        },
    },
    "action": {
        "type": "choice",
        "instructions": "Which kind of 3D action does `request` ask for?",
        "criteria": {
            "basic_edit": "recolor, rotate, resize/scale/taller/smaller, move, delete, duplicate, or select one existing object",
            "walk": "walk, step forward/back, go there, or turn left/right/around",
            "complex_task": "create/add/build a new object, arrange/align several objects, realistic style/texture/lighting, or script",
        },
    },
}

_ACTION_TO_INTENT: dict[str, str] = {
    "basic_edit": "simple_edit",
    "simple_edit": "simple_edit",
    "walk": "walk",
    "complex_task": "complex_llm",
    "complex_llm": "complex_llm",
    "ignore": "ignore",
}

TEST_CASES = (
    ("This headset is a bit heavy, can you hear me?", "ignore"),
    ("make this deep green", "simple_edit"),
    ("change material to red", "simple_edit"),
    ("把这个变成红色", "simple_edit"),
    ("walk forward two meters", "walk"),
    ("create a modern desk lamp on the desk", "complex_llm"),
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--download-only", action="store_true")
    parser.add_argument("--force-download", action="store_true")
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--text", default="")
    args = parser.parse_args(argv)
    if not (args.download_only or args.serve or args.test or args.text):
        parser.error("Provide --serve, --download-only, --test, or --text")
    return args


def build_state(
    text: str,
    scene_objects: list[str] | None = None,
    gaze: str = "",
    hands_free: bool = True,
) -> dict[str, Any]:
    """Structured state passed to Laya's encoder (field name matches `` `request` `` in ROUTING_QUESTIONS).

    Keep the state focused on `request` (and optional `gaze_target`): dumping raw scene object
    lists into mmBERT's encoder adds tokens and degrades zero-shot intent calibration.
    """
    state: dict[str, Any] = {
        "request": (text or "").strip(),
    }
    if gaze:
        state["gaze_target"] = gaze
    return state


def parse_laya_result(result: dict[str, Any]) -> dict[str, Any]:
    """Normalize a Laya `agent.predict()` or `/v1/systemone` response into our flat verdict dict.

    Supports both the current 2-choice schema (`is_command` choice + `action` 3-way choice)
    and legacy `noul` + 4-way `intent` responses from older `/v1/systemone` servers.
    """
    answers = result.get("answers") if isinstance(result, dict) else None
    if not isinstance(answers, dict):
        raise ValueError("Laya returned no answers dict")
    is_cmd_ans = answers.get("is_command") or {}
    if isinstance(is_cmd_ans.get("probabilities"), dict):
        cmd_probs = is_cmd_ans["probabilities"]
        if "yes" in cmd_probs:
            is_cmd = float(cmd_probs["yes"])
        elif "command" in cmd_probs:
            is_cmd = float(cmd_probs["command"])
        elif "no" in cmd_probs:
            is_cmd = 1.0 - float(cmd_probs["no"])
        else:
            is_cmd = float(is_cmd_ans.get("noul", 0.5))
    else:
        is_cmd = float(is_cmd_ans.get("noul", 0.5))
    is_cmd = max(0.0, min(1.0, is_cmd))
    is_cmd_conf = float(is_cmd_ans.get("answer_confidence", is_cmd_ans.get("confidence", max(is_cmd, 1.0 - is_cmd))))

    # New 2-stage schema: `is_command` (yes/no) + `action` (basic_edit/walk/complex_task).
    if "action" in answers and isinstance(answers.get("action"), dict):
        action_ans = answers["action"]
        raw_probs = action_ans.get("probabilities") or {}
        cond = {"simple_edit": 0.0, "walk": 0.0, "complex_llm": 0.0}
        for key, val in raw_probs.items():
            mapped = _ACTION_TO_INTENT.get(str(key))
            if mapped in cond and isinstance(val, (int, float)):
                cond[mapped] += float(val)
        total = sum(cond.values())
        if total > 0.0:
            cond = {k: v / total for k, v in cond.items()}
        else:
            raw_choice = _ACTION_TO_INTENT.get(str(action_ans.get("choice") or ""), "complex_llm")
            cond[raw_choice if raw_choice in cond else "complex_llm"] = 1.0

        action_probs = {k: round(v, 4) for k, v in cond.items()}
        probs = {
            "ignore": round(1.0 - is_cmd, 4),
            "simple_edit": round(is_cmd * cond["simple_edit"], 4),
            "walk": round(is_cmd * cond["walk"], 4),
            "complex_llm": round(is_cmd * cond["complex_llm"], 4),
        }
        if is_cmd < 0.5:
            intent = "ignore"
            intent_conf = round(1.0 - is_cmd, 4)
        else:
            intent = max(cond, key=cond.__getitem__)
            intent_conf = round(cond[intent], 4)
        return {
            "is_command": round(is_cmd, 4),
            "is_command_confidence": round(is_cmd_conf, 4),
            "intent": intent,
            "intent_confidence": round(intent_conf, 4),
            "probabilities": probs,
            "action_probabilities": action_probs,
        }

    # Legacy 4-way `intent` schema fallback.
    intent_ans = answers.get("intent") or {}
    intent = _ACTION_TO_INTENT.get(str(intent_ans.get("choice") or "complex_llm"), "complex_llm")
    probs_raw = intent_ans.get("probabilities") or {}
    probs = {str(k): round(float(v), 4) for k, v in probs_raw.items() if isinstance(v, (int, float))}
    intent_conf = float(
        intent_ans.get("answer_confidence", probs.get(intent, intent_ans.get("confidence", 0.0)))
    )
    return {
        "is_command": round(is_cmd, 4),
        "is_command_confidence": round(is_cmd_conf, 4),
        "intent": intent,
        "intent_confidence": round(intent_conf, 4),
        "probabilities": probs,
    }


def _pick_device() -> str:
    if os.environ.get("GAZEVOICE_DEVICE", "").lower() == "cpu":
        return "cpu"
    import torch

    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


class LayaEngine:
    """In-process wrapper around convaiinnovations/laya-multilingual (classic encoder, non-autoregressive)."""

    def __init__(self, model: str):
        import laya

        self.device = _pick_device()
        source = model
        root = Path(model)
        if not root.is_dir():
            from huggingface_hub import snapshot_download

            offline = os.environ.get("HF_HUB_OFFLINE") == "1"
            source = snapshot_download(model, local_files_only=offline)
        # Use the classic non-autoregressive encoder checkpoint (`vegaml=False`) for ~30-100ms single-pass routing.
        self.agent = laya.load(source, device=self.device, vegaml=False)
        # Warm up tokenizer + model kernels once during startup so the first user command is instant.
        self.classify("make this red")
        self.device = str(getattr(self.agent, "device", self.device)).split(":")[0]

    def classify(
        self,
        text: str,
        scene_objects: list[str] | None = None,
        gaze: str = "",
        hands_free: bool = True,
    ) -> dict[str, Any]:
        state = build_state(text, scene_objects=scene_objects, gaze=gaze, hands_free=hands_free)
        raw = self.agent.predict(state, ROUTING_QUESTIONS)
        return parse_laya_result(raw)


class FakeLayaEngine:
    """Fast deterministic stand-in for protocol & integration tests (GAZEVOICE_FAKE_LAYA=1)."""

    device = "cpu-fake"

    def __init__(self, model: str):
        if os.environ.get("GAZEVOICE_FAKE_LAYA") == "fail":
            raise RuntimeError("could not load Laya model (fake failure)")

    def classify(
        self,
        text: str,
        scene_objects: list[str] | None = None,
        gaze: str = "",
        hands_free: bool = True,
    ) -> dict[str, Any]:
        low = (text or "").strip().lower()
        if any(k in low for k in ("headset", "hear me", "thanks for watching", "blah", "头显", "听见", "让我想想")):
            return {
                "is_command": 0.04,
                "is_command_confidence": 0.96,
                "intent": "ignore",
                "intent_confidence": 0.95,
                "probabilities": {"ignore": 0.95, "simple_edit": 0.02, "walk": 0.01, "complex_llm": 0.02},
            }
        if any(k in low for k in ("create", "build", "flank", "arrange", "antique", "创建", "两侧", "脚本")):
            return {
                "is_command": 0.96,
                "is_command_confidence": 0.96,
                "intent": "complex_llm",
                "intent_confidence": 0.93,
                "probabilities": {"ignore": 0.01, "simple_edit": 0.05, "walk": 0.01, "complex_llm": 0.93},
            }
        if any(k in low for k in ("walk", "turn left", "turn right", "turn around", "走", "转身", "左转", "右转")):
            return {
                "is_command": 0.95,
                "is_command_confidence": 0.95,
                "intent": "walk",
                "intent_confidence": 0.92,
                "probabilities": {"ignore": 0.01, "simple_edit": 0.04, "walk": 0.92, "complex_llm": 0.03},
            }
        return {
            "is_command": 0.94,
            "is_command_confidence": 0.94,
            "intent": "simple_edit",
            "intent_confidence": 0.91,
            "probabilities": {"ignore": 0.02, "simple_edit": 0.91, "walk": 0.01, "complex_llm": 0.06},
        }


def load_engine(model: str):
    if os.environ.get("GAZEVOICE_FAKE_LAYA"):
        return FakeLayaEngine(model)
    return LayaEngine(model)


def download_model(model: str, force: bool = False) -> str:
    """Download the Laya checkpoint using GazeVoice's resilient HTTPS downloader."""
    repo_root = str(Path(__file__).resolve().parents[1])
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    from gazevoice.speech_worker import download

    return download(model, force=force)


def serve(args: argparse.Namespace) -> int:
    replies = os.fdopen(os.dup(sys.stdout.fileno()), "w", buffering=1, encoding="utf-8")
    sys.stdout = sys.stderr
    started = time.monotonic()
    engine = load_engine(args.model)
    replies.write(
        json.dumps({
            "ready": True,
            "device": getattr(engine, "device", "cpu"),
            "load_seconds": round(time.monotonic() - started, 2),
        }) + "\n"
    )
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            rid = req.get("id")
        except ValueError:
            replies.write(json.dumps({"id": None, "error": "bad request"}) + "\n")
            continue
        began = time.monotonic()
        try:
            result = engine.classify(
                req.get("text", ""),
                scene_objects=req.get("scene_objects"),
                gaze=req.get("gaze", ""),
                hands_free=bool(req.get("hands_free", True)),
            )
            reply = {"id": rid, **result, "seconds": round(time.monotonic() - began, 3)}
        except Exception as exc:  # noqa: BLE001 - report, keep serving
            reply = {"id": rid, "error": f"{type(exc).__name__}: {exc}"}
        replies.write(json.dumps(reply) + "\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.download_only:
        path = download_model(args.model, force=bool(args.force_download))
        print(json.dumps({"downloaded": path}))
        return 0
    if args.serve:
        return serve(args)

    started = time.monotonic()
    engine = load_engine(args.model)
    loaded = time.monotonic()
    if args.text:
        began = time.monotonic()
        res = engine.classify(args.text)
        print(json.dumps({
            **res,
            "device": getattr(engine, "device", "cpu"),
            "seconds": round(time.monotonic() - began, 3),
            "load_seconds": round(loaded - started, 2),
        }))
        return 0

    results = []
    for sample, expected in TEST_CASES:
        began = time.monotonic()
        res = engine.classify(sample)
        results.append({
            "text": sample,
            "expected": expected,
            "predicted": res["intent"],
            "is_command": res["is_command"],
            "confidence": res["intent_confidence"],
            "ms": round((time.monotonic() - began) * 1000.0, 1),
        })
    print(json.dumps({
        "device": getattr(engine, "device", "cpu"),
        "load_seconds": round(loaded - started, 2),
        "cases": results,
    }))
    return 0


if __name__ == "__main__":
    sys.exit(main())
