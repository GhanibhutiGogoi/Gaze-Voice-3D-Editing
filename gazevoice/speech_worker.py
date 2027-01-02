"""Transcribe speech with a local engine. Runs inside GazeVoice's own speech venv.

One-shot (the dashboard's Test key):
    python speech_worker.py --engine parakeet --model mlx-community/parakeet-tdt-0.6b-v2 --audio cmd.wav
Download only (the Install key):
    python speech_worker.py --engine whisper --model mlx-community/whisper-large-v3-turbo --download-only
Serve (the voice loop; the model stays loaded):
    python speech_worker.py --serve --engine parakeet --model …
    → prints {"ready": true, "load_seconds": …}
    ← reads {"id": 1, "audio": "/path/cmd.wav", "prompt": "optional vocabulary"} per line
    → prints {"id": 1, "text": "…", "words": [{"text", "start", "end"}], "seconds": …} or {"id": 1, "error": "…"}

Engines are imported lazily, so `--help` and the tests work anywhere.
GAZEVOICE_FAKE_ENGINE=1 swaps in a canned engine (tests); =fail makes loading fail.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import threading
import time
import wave
from pathlib import Path
from typing import Callable

_SENSEVOICE_ALLOW_PATTERNS = ["model.int8.onnx", "tokens.txt"]
_SENSEVOICE_TAG_RE = re.compile(r"<\|[^|>]+\|>")
_CJK_CHAR_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--engine", choices=["parakeet", "whisper", "faster-whisper", "sensevoice"], required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--audio")
    parser.add_argument("--download-only", action="store_true")
    parser.add_argument("--force-download", action="store_true")
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--language", choices=["auto", "en", "zh"], default="auto")
    args = parser.parse_args(argv)
    if not (args.download_only or args.serve or args.audio):
        parser.error("--audio is required unless --download-only or --serve")
    return args


def tokens_to_words(tokens: list[tuple[str, float, float]]) -> list[dict]:
    """Merge subword tokens into words. A token that starts with a space or "▁" starts a word."""
    words: list[dict] = []
    for text, start, end in tokens:
        starts_word = not words or text[:1].isspace() or text.startswith("▁")
        clean = text.replace("▁", " ").strip()
        if not clean:
            continue
        if starts_word:
            words.append({"text": clean, "start": round(start, 3), "end": round(end, 3)})
        else:
            words[-1]["text"] += clean
            words[-1]["end"] = round(end, 3)
    return words


def _megabytes(count: int) -> str:
    return f"{count / 1e6:,.0f} MB"


def _blob_bytes(folder: Path) -> int:
    blobs = folder / "blobs"
    return sum(f.stat().st_size for f in blobs.iterdir() if f.is_file()) if blobs.is_dir() else 0


def sensevoice_tokens_to_words(
    tokens: list[str],
    timestamps: list[float],
    duration: float = 0.0,
) -> list[dict]:
    """Convert SenseVoice tokens + per-token start timestamps into timed words.

    - Strips SenseVoice control/emotion tags like `<|zh|>`, `<|NEUTRAL|>`, `<|Speech|>`.
    - Emits each CJK character/token individually so Chinese gaze grounding keeps exact per-character timing.
    - Merges Latin/English SentencePiece subword pieces (`▁make`, `▁th`, `is` → `make`, `this`).
    """
    filtered: list[tuple[str, float]] = []
    for raw, ts in zip(tokens or [], timestamps or []):
        if not isinstance(raw, str):
            continue
        cleaned = _SENSEVOICE_TAG_RE.sub("", raw)
        if not cleaned or not cleaned.replace("▁", "").strip():
            continue
        try:
            start = max(0.0, float(ts))
        except (TypeError, ValueError):
            continue
        filtered.append((cleaned, start))

    words: list[dict] = []
    prev_is_cjk = False
    for idx, (token, start) in enumerate(filtered):
        if idx + 1 < len(filtered) and filtered[idx + 1][1] >= start:
            end = filtered[idx + 1][1]
        elif duration > start:
            end = min(duration, max(start + 0.08, start + 0.22))
        else:
            end = start + 0.10
        if end <= start:
            end = start + 0.05

        clean = token.replace("▁", " ").strip()
        if not clean:
            continue
        is_cjk = bool(_CJK_CHAR_RE.search(clean))
        if is_cjk:
            words.append({"text": clean, "start": round(start, 3), "end": round(end, 3)})
            prev_is_cjk = True
            continue
        starts_word = (
            not words
            or prev_is_cjk
            or token[:1].isspace()
            or token.startswith("▁")
        )
        if starts_word:
            words.append({"text": clean, "start": round(start, 3), "end": round(end, 3)})
        else:
            words[-1]["text"] += clean
            words[-1]["end"] = round(end, 3)
        prev_is_cjk = False
    return words


def _read_wav_float32(audio: str):
    """Read a PCM WAV file into (sample_rate, 1-D float32 numpy array in [-1, 1]) without PyAV/FFmpeg."""
    import numpy as np

    with wave.open(str(audio), "rb") as wf:
        sample_rate = wf.getframerate()
        channels = wf.getnchannels()
        width = wf.getsampwidth()
        frames = wf.readframes(wf.getnframes())
    if not frames:
        return sample_rate, np.zeros(0, dtype=np.float32)
    if width == 2:
        data = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 1:
        data = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif width == 3:
        raw = np.frombuffer(frames, dtype=np.uint8).reshape(-1, 3)
        signed = (
            raw[:, 0].astype(np.int32)
            | (raw[:, 1].astype(np.int32) << 8)
            | (raw[:, 2].astype(np.int32) << 16)
        )
        signed = np.where(signed >= 0x800000, signed - 0x1000000, signed)
        data = signed.astype(np.float32) / 8388608.0
    elif width == 4:
        data = np.frombuffer(frames, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"Unsupported WAV sample width: {width} bytes")
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    return sample_rate, np.clip(data, -1.0, 1.0)


def download(
    model: str,
    fetch: Callable[..., str] | None = None,
    folder: Path | None = None,
    total: int | None = None,
    attempts: int = 4,
    every: float = 5.0,
    pause: float = 5.0,
    force: bool = False,
    allow_patterns: list[str] | None = None,
) -> str:
    """Fetch a model into the Hugging Face cache, printing progress, and resume if it breaks off.

    Plain HTTPS only: Xet transfers have been seen to stall forever without timing out,
    while HTTPS times out on a stall and picks up where it left off.
    """
    os.environ["HF_HUB_DISABLE_XET"] = "1"
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "30")
    # The Hub's "set a token for higher rate limits" notice would read like GazeVoice asking for a key.
    os.environ.setdefault("HF_HUB_VERBOSITY", "error")
    # The models are public. A token saved by an earlier `hf auth login` would still be sent, and an expired one
    # makes the Hub refuse even a public model with 401 "Repository Not Found".
    os.environ.setdefault("HF_HUB_DISABLE_IMPLICIT_TOKEN", "1")
    if fetch is None:
        from huggingface_hub import constants, snapshot_download

        fetch = snapshot_download
        folder = Path(constants.HF_HUB_CACHE) / f"models--{model.replace('/', '--')}"
        try:
            dry_kwargs = {"dry_run": True}
            if allow_patterns:
                dry_kwargs["allow_patterns"] = allow_patterns
            total = sum(f.file_size or 0 for f in snapshot_download(model, **dry_kwargs))
        except Exception:  # noqa: BLE001 - without a total the progress lines just say how much so far
            total = None

    def progress() -> str:
        done = _blob_bytes(folder) if folder else 0
        return f"Downloaded {_megabytes(done)}" + (f" of {_megabytes(total)}" if total else "")

    print(f"Downloading {model}" + (f" ({_megabytes(total)})…" if total else "…"), flush=True)
    finished = threading.Event()

    def report() -> None:
        while not finished.wait(every):
            print(progress(), flush=True)

    threading.Thread(target=report, daemon=True).start()
    try:
        for attempt in range(1, attempts + 1):
            try:
                kwargs: dict = {}
                if force:
                    kwargs["force_download"] = True
                if allow_patterns:
                    kwargs["allow_patterns"] = allow_patterns
                path = fetch(model, **kwargs) if kwargs else fetch(model)
                break
            except Exception as exc:  # noqa: BLE001 - network errors come in many types
                if attempt == attempts:
                    raise
                print(f"The download was interrupted ({type(exc).__name__}: {exc}). "
                      f"Resuming ({attempt + 1} of {attempts})…", flush=True)
                time.sleep(pause * attempt)
    finally:
        finished.set()
    print(progress(), flush=True)
    return path


class ParakeetEngine:
    def __init__(self, model: str):
        from parakeet_mlx import from_pretrained

        self.model = from_pretrained(model)

    def transcribe(self, audio: str, prompt: str | None = None, language: str | None = None) -> dict:
        result = self.model.transcribe(audio)
        tokens = [(t.text, t.start, t.end) for sentence in result.sentences for t in sentence.tokens]
        return {"text": result.text.strip(), "words": tokens_to_words(tokens)}


class WhisperEngine:
    def __init__(self, model: str):
        import mlx_whisper
        import numpy as np

        self.mlx_whisper = mlx_whisper
        self.model = model
        # mlx_whisper caches the loaded model per repo; one silent second loads it now.
        mlx_whisper.transcribe(np.zeros(16000, dtype=np.float32), path_or_hf_repo=model)

    def transcribe(self, audio: str, prompt: str | None = None, language: str | None = None) -> dict:
        result = self.mlx_whisper.transcribe(
            audio,
            path_or_hf_repo=self.model,
            language=language or None,
            word_timestamps=True,
            initial_prompt=prompt or None,
            condition_on_previous_text=False,
            temperature=(0.0, 0.2),
            no_speech_threshold=0.6,
            compression_ratio_threshold=2.4,
        )
        words: list[dict] = []
        for segment in result.get("segments", []):
            seg_words = [
                {"text": w["word"].strip(), "start": round(w["start"], 3), "end": round(w["end"], 3)}
                for w in segment.get("words", [])
                if w.get("word", "").strip()
            ]
            if seg_words:
                words.extend(seg_words)
            else:
                seg_text = (segment.get("text") or "").strip()
                if seg_text:
                    words.append({
                        "text": seg_text,
                        "start": round(float(segment.get("start") or 0.0), 3),
                        "end": round(float(segment.get("end") or 0.0), 3),
                    })
        return {"text": result["text"].strip(), "words": words}


def _resolve_sensevoice_files(model: str) -> tuple[Path, Path]:
    """Locate SenseVoice ONNX + tokens files from a local dir or the Hugging Face cache.

    Matches `_SENSEVOICE_ALLOW_PATTERNS` (`model.int8.onnx`, `tokens.txt`) first so
    `huggingface_hub >= 1.x` never fails with `IncompleteSnapshotError` over the intentionally
    skipped float32 `model.onnx`, and prefers the local cache before attempting network access.
    """
    root = Path(model)
    if root.is_dir():
        model_path = root / "model.int8.onnx" if (root / "model.int8.onnx").is_file() else root / "model.onnx"
        tokens_path = root / "tokens.txt"
        if not model_path.is_file() or not tokens_path.is_file():
            raise FileNotFoundError(
                f"SenseVoice model files missing in {root} (expected model.int8.onnx and tokens.txt)."
            )
        return model_path, tokens_path

    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    os.environ.setdefault("HF_HUB_DISABLE_IMPLICIT_TOKEN", "1")
    from huggingface_hub import snapshot_download

    offline = os.environ.get("HF_HUB_OFFLINE") == "1"

    pattern_sets = (list(_SENSEVOICE_ALLOW_PATTERNS), ["model.onnx", "tokens.txt"])
    local_errors: list[Exception] = []
    for patterns in pattern_sets:
        try:
            snap = Path(snapshot_download(model, allow_patterns=patterns, local_files_only=True))
        except Exception as exc:  # noqa: BLE001 - try fallback pattern or online fetch
            local_errors.append(exc)
            continue
        model_path = snap / patterns[0]
        tokens_path = snap / "tokens.txt"
        if model_path.is_file() and tokens_path.is_file():
            return model_path, tokens_path

    if offline:
        if local_errors:
            raise local_errors[0]
        raise FileNotFoundError(
            f"SenseVoice model files missing in offline cache for {model} "
            "(expected model.int8.onnx and tokens.txt)."
        )

    last_error: Exception | None = None
    for patterns in pattern_sets:
        try:
            snap = Path(snapshot_download(model, allow_patterns=patterns, local_files_only=False))
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            continue
        model_path = snap / patterns[0]
        tokens_path = snap / "tokens.txt"
        if model_path.is_file() and tokens_path.is_file():
            return model_path, tokens_path

    if last_error is not None:
        raise last_error
    raise FileNotFoundError(
        f"SenseVoice model files missing for {model} (expected model.int8.onnx and tokens.txt)."
    )


class SenseVoiceEngine:
    """Fast non-autoregressive bilingual EN + 中文 (plus JA/KO/YUE) STT via sherpa-onnx SenseVoiceSmall INT8."""

    device = "cpu"

    def __init__(self, model: str, language: str = "auto"):
        import sherpa_onnx

        self.sherpa_onnx = sherpa_onnx
        model_path, tokens_path = _resolve_sensevoice_files(model)
        self._model_path = str(model_path)
        self._tokens_path = str(tokens_path)
        self._threads = min(4, max(1, os.cpu_count() or 2))
        self._recognizers: dict[str, object] = {}
        self._get_recognizer(language)

    def _get_recognizer(self, language: str):
        lang = language if language in ("auto", "en", "zh", "yue", "ja", "ko") else "auto"
        rec = self._recognizers.get(lang)
        if rec is None:
            rec = self.sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=self._model_path,
                tokens=self._tokens_path,
                num_threads=self._threads,
                provider="cpu",
                language=lang,
                use_itn=True,
            )
            self._recognizers[lang] = rec
        return rec

    def transcribe(self, audio: str, prompt: str | None = None, language: str | None = None) -> dict:
        sample_rate, samples = _read_wav_float32(audio) if isinstance(audio, (str, Path)) else (16000, audio)
        if len(samples) == 0:
            return {"text": "", "words": []}
        duration = float(len(samples)) / float(max(1, sample_rate))
        recognizer = self._get_recognizer(language or "auto")
        stream = recognizer.create_stream()
        stream.accept_waveform(sample_rate, samples)
        recognizer.decode_stream(stream)
        res = stream.result
        text = _SENSEVOICE_TAG_RE.sub("", (getattr(res, "text", "") or "")).strip()
        raw_tokens = list(getattr(res, "tokens", None) or [])
        raw_timestamps = list(getattr(res, "timestamps", None) or [])
        words = sensevoice_tokens_to_words(raw_tokens, raw_timestamps, duration=duration)
        if not words and text:
            words = [{"text": text, "start": 0.0, "end": round(duration, 3)}]
        return {"text": text, "words": words}


def _whisper_cuda_available() -> bool:
    """Check before loading a model. A visible GPU alone doesn't guarantee CUDA libraries."""
    if os.environ.get("GAZEVOICE_DEVICE", "").lower() == "cpu":
        return False
    if sys.platform == "win32":
        # The optional sibling PyTorch environment already bundles the CUDA 12
        # runtime. Expose it only to the speech subprocess, without importing torch.
        libs = Path(sys.prefix).parent / "laya-cuda" / "Lib" / "site-packages" / "torch" / "lib"
        if libs.is_dir():
            os.environ["PATH"] = str(libs) + os.pathsep + os.environ.get("PATH", "")
        # shutil.which uses PATHEXT on Windows and may skip non-executable DLLs.
        dirs = [Path(d.strip('"')) for d in os.environ.get("PATH", "").split(os.pathsep) if d]
        if not all(any((d / name).is_file() for d in dirs) for name in ("cublas64_12.dll", "cudnn64_9.dll")):
            return False
    try:
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0 and "float16" in ctranslate2.get_supported_compute_types("cuda")
    except (ImportError, OSError, RuntimeError, ValueError):
        return False


class FasterWhisperEngine:
    def __init__(self, model: str):
        self._source = model
        self.device = "cuda" if _whisper_cuda_available() else "cpu"
        try:
            self._load()
        except (RuntimeError, OSError, ValueError) as exc:
            self._fallback(exc)

    def _load(self):
        from faster_whisper import WhisperModel
        self.model = WhisperModel(self._source, device=self.device,
                                  compute_type="float16" if self.device == "cuda" else "int8",
                                  local_files_only=os.environ.get("HF_HUB_OFFLINE") == "1")

    def _fallback(self, exc: Exception):
        if self.device != "cuda":
            raise exc
        print(f"Whisper CUDA unavailable, continuing on CPU: {exc}", file=sys.stderr)
        self.device = "cpu"
        self._load()

    def transcribe(self, audio: str, prompt: str | None = None, language: str | None = None) -> dict:
        try:
            return self._decode(audio, prompt, language)
        except (RuntimeError, OSError) as exc:
            # Some native libraries are first used during lazy segment iteration.
            self._fallback(exc)
            return self._decode(audio, prompt, language)

    def _decode(self, audio, prompt, language) -> dict:
        segments, _ = self.model.transcribe(
            audio,
            language=language or None,
            initial_prompt=prompt or None,
            beam_size=1,
            best_of=1,
            word_timestamps=True,
            condition_on_previous_text=False,
            temperature=[0.0, 0.2],
            no_speech_threshold=0.6,
            compression_ratio_threshold=2.4,
            vad_filter=False,
        )
        segments = list(segments)
        words: list[dict] = []
        for s in segments:
            seg_words = [
                {"text": w.word.strip(), "start": round(w.start, 3), "end": round(w.end, 3)}
                for w in (s.words or [])
                if w.word.strip()
            ]
            if seg_words:
                words.extend(seg_words)
            else:
                seg_text = (s.text or "").strip()
                if seg_text:
                    words.append({
                        "text": seg_text,
                        "start": round(float(s.start or 0.0), 3),
                        "end": round(float(s.end or 0.0), 3),
                    })
        return {"text": "".join(s.text for s in segments).strip(), "words": words}


def failure_message(code: int, detail: str = "") -> str:
    if code & 0xFFFFFFFF == 0xC0000005:
        return ("Windows speech runtime crashed (0xC0000005: access violation). "
                "Use Repair speech on the Speech-to-text unit to rebuild its private Python environment.")
    explanation = " ".join(detail.split())[-300:]
    return f"Transcription failed: {explanation or f'exit {code}'}"


class FakeEngine:
    """Canned results so tests can drive the real protocol without MLX."""

    def __init__(self, model: str):
        if os.environ.get("GAZEVOICE_FAKE_ENGINE") == "fail":
            raise RuntimeError("could not load the model (fake failure)")

    def transcribe(self, audio: str, prompt: str | None = None, language: str | None = None) -> dict:
        if isinstance(audio, (str, Path)) and not Path(audio).exists():
            raise FileNotFoundError(f"No such audio file: {audio}")
        words = [("make", 0.1, 0.3), ("this", 0.4, 0.6), ("twice", 0.7, 0.9), ("as", 0.95, 1.0), ("tall", 1.05, 1.3)]
        return {"text": "make this twice as tall", "words": [{"text": w, "start": s, "end": e} for w, s, e in words]}


def load_engine(engine: str, model: str, language: str = "auto"):
    if os.environ.get("GAZEVOICE_FAKE_ENGINE"):
        return FakeEngine(model)
    if engine == "sensevoice":
        return SenseVoiceEngine(model, language)
    if engine == "faster-whisper":
        return FasterWhisperEngine(model)
    return ParakeetEngine(model) if engine == "parakeet" else WhisperEngine(model)


def serve(args: argparse.Namespace) -> int:
    # Our replies own the real stdout; anything a library prints goes to stderr instead.
    replies = os.fdopen(os.dup(sys.stdout.fileno()), "w", buffering=1, encoding="utf-8")
    sys.stdout = sys.stderr
    started = time.monotonic()
    engine = load_engine(args.engine, args.model, args.language)
    if isinstance(engine, FasterWhisperEngine):
        # Exercise the decoder (including CUDA kernels) before opening the mic.
        import numpy as np
        engine.transcribe(np.zeros(16000, dtype=np.float32), language="en")
    replies.write(json.dumps({"ready": True, "device": getattr(engine, "device", ""),
                              "load_seconds": round(time.monotonic() - started, 2)}) + "\n")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            rid = request.get("id")
        except ValueError:
            replies.write(json.dumps({"id": None, "error": "bad request"}) + "\n")
            continue
        began = time.monotonic()
        try:
            if "pcm16" in request:
                audio = base64.b64decode(request["pcm16"], validate=True)
                if not isinstance(engine, FakeEngine):
                    import numpy as np
                    audio = np.frombuffer(audio, dtype="<i2").astype(np.float32) / 32768.0
            else:
                audio = request["audio"]
            result = engine.transcribe(audio, request.get("prompt"), request.get("language"))
            reply = {"id": rid, **result, "device": getattr(engine, "device", ""),
                     "seconds": round(time.monotonic() - began, 2)}
        except Exception as exc:  # noqa: BLE001 - report, keep serving
            error = "Practice transcription failed" if "pcm16" in request else f"{type(exc).__name__}: {exc}"
            reply = {"id": rid, "error": error}
        replies.write(json.dumps(reply) + "\n")
        # Do not retain the last clip or result while waiting for more input.
        line = request = audio = result = reply = None
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.download_only:
        allow = _SENSEVOICE_ALLOW_PATTERNS if args.engine == "sensevoice" else None
        path = download(args.model, force=bool(args.force_download), allow_patterns=allow)
        print(json.dumps({"downloaded": path}))
        return 0
    if args.serve:
        return serve(args)

    started = time.monotonic()
    engine = load_engine(args.engine, args.model)
    loaded = time.monotonic()
    result = engine.transcribe(args.audio)
    done = time.monotonic()
    print(json.dumps({
        "text": result["text"],
        "words": result["words"],
        "device": getattr(engine, "device", ""),
        "seconds": round(done - loaded, 2),
        "load_seconds": round(loaded - started, 2),
    }))
    return 0


if __name__ == "__main__":
    sys.exit(main())
