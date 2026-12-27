"""Appearance-based gaze feature extraction (MGazeNet via MNN) and 1-Euro filtering.

Pure standard library at import time so host tests run without MNN, OpenCV, or NumPy.
`MGazeExtractor` lazily imports `MNN`, `cv2`, and `numpy` only when constructed inside
the gaze worker's own Python environment.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Sequence

_LIP_INDICES = (61, 146, 91, 181, 84, 17, 314, 405, 321, 375, 291)
_FACE_SIZE = (224, 224)
_EYE_SIZE = (112, 112)
_MIN_DT = 1e-3
_MNN_PRECISION = "low"  # 19.8 ms/frame (51 fps) vs 25.5 ms/frame normal on Apple Silicon; agrees to ~0.001


def _smoothing_factor(dt: float, cutoff: float) -> float:
    r = 2.0 * math.pi * cutoff * dt
    return r / (r + 1.0)


class OneEuroFilter:
    """Casiez et al. (CHI 2012) speed-adaptive low-pass filter for fixed-length vectors.

    Smooths jitter during fixations while staying responsive during fast saccades.
    """

    def __init__(self, min_cutoff: float = 1.2, beta: float = 0.05, d_cutoff: float = 1.0) -> None:
        if min_cutoff <= 0 or d_cutoff <= 0 or beta < 0:
            raise ValueError("OneEuroFilter cutoffs must be positive and beta non-negative")
        self.min_cutoff = float(min_cutoff)
        self.beta = float(beta)
        self.d_cutoff = float(d_cutoff)
        self._x_prev: list[float] | None = None
        self._dx_prev: list[float] | None = None
        self._t_prev: float | None = None

    def reset(self) -> None:
        self._x_prev = None
        self._dx_prev = None
        self._t_prev = None

    def filter(self, values: Sequence[float], timestamp: float) -> list[float]:
        x = [float(v) for v in values]
        t = float(timestamp)
        if not x or not math.isfinite(t) or not all(math.isfinite(v) for v in x):
            return x
        if self._x_prev is None or self._dx_prev is None or self._t_prev is None or len(x) != len(self._x_prev):
            self._x_prev = x[:]
            self._dx_prev = [0.0] * len(x)
            self._t_prev = t
            return x[:]
        dt = max(t - self._t_prev, _MIN_DT)
        a_d = _smoothing_factor(dt, self.d_cutoff)
        out: list[float] = []
        dx_out: list[float] = []
        for xi, x_prev, dx_prev in zip(x, self._x_prev, self._dx_prev):
            dx = (xi - x_prev) / dt
            dx_hat = a_d * dx + (1.0 - a_d) * dx_prev
            cutoff = self.min_cutoff + self.beta * abs(dx_hat)
            a = _smoothing_factor(dt, cutoff)
            x_hat = a * xi + (1.0 - a) * x_prev
            out.append(x_hat)
            dx_out.append(dx_hat)
        self._x_prev = out
        self._dx_prev = dx_out
        self._t_prev = t
        return out[:]


def _clamp_rect(rect: Sequence[float], width: int, height: int) -> list[int] | None:
    x, y, w, h = rect
    if not all(math.isfinite(v) for v in (x, y, w, h)):
        return None
    x0 = max(0, min(width - 1, int(round(x))))
    y0 = max(0, min(height - 1, int(round(y))))
    x1 = max(x0, min(width, int(round(x + w))))
    y1 = max(y0, min(height, int(round(y + h))))
    if x1 <= x0 or y1 <= y0:
        return None
    return [x0, y0, x1 - x0, y1 - y0]


def extract_crop_rects(
    landmarks: Sequence[Sequence[float]], width: int, height: int
) -> tuple[list[int], list[int], list[int]] | None:
    """Compute (face_rect, left_eye_rect, right_eye_rect) as [x, y, w, h] pixel boxes.

    Matches GazeFollower's MediaPipeFaceAlignment crop geometry on unmirrored camera frames:
    `left_eye_rect` is the image-left eye (landmarks 33, 133; person's right eye) and
    `right_eye_rect` is the image-right eye (landmarks 362, 263; person's left eye).
    Returns None if the face or either eye falls outside the frame or cannot be measured.
    """
    if width <= 0 or height <= 0 or len(landmarks) < 468:
        return None
    try:
        px = [float(p[0]) * width for p in landmarks]
        py = [float(p[1]) * height for p in landmarks]
    except (IndexError, TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in px[:468]) or not all(math.isfinite(v) for v in py[:468]):
        return None

    lip_y = sum(py[i] for i in _LIP_INDICES) / len(_LIP_INDICES)
    if lip_y >= height:
        return None

    min_x = max(0.0, min(px))
    min_y = max(0.0, min(py))
    max_x = min(float(width), max(px))
    max_y = min(float(height), max(py))
    if max_x <= min_x or max_y <= min_y:
        return None

    face_w = max_x - min_x
    face_h = max_y - min_y
    delta = (face_w - face_h) / 4.0
    fx0 = max(0, int(min_x + delta))
    fy0 = max(0, int(min_y - delta))
    fx1 = min(width - 1, int(max_x - delta))
    fy1 = min(height - 1, int(max_y + delta))
    if fx1 <= fx0 or fy1 <= fy0:
        return None
    face_rect = [fx0, fy0, fx1 - fx0, fy1 - fy0]

    scale = abs(px[362] - px[133]) / 100.0
    if scale <= 1e-6:
        return None
    x_pad = 20.0 * scale

    def eye_box(c0: int, c1: int) -> list[int] | None:
        x_lo = px[c0] - x_pad
        x_hi = px[c1] + x_pad
        if x_hi < x_lo:
            x_lo, x_hi = x_hi, x_lo
        box_h = (x_hi - x_lo) * 0.75
        yc = (py[c0] + py[c1]) / 2.0
        y_lo = yc - box_h * 0.6
        y_hi = yc + box_h * 0.4
        ix0, iy0, ix1, iy1 = int(x_lo), int(y_lo), int(x_hi), int(y_hi)
        if ix0 <= 0 or iy0 <= 0 or ix1 >= width or iy1 >= height or ix1 <= ix0 or iy1 <= iy0:
            return None
        return [ix0, iy0, ix1 - ix0, iy1 - iy0]

    left_rect = eye_box(33, 133)
    right_rect = eye_box(362, 263)
    if left_rect is None or right_rect is None:
        return None
    return face_rect, left_rect, right_rect


def _clip_patch(frame, rect: Sequence[int]):
    x, y, w, h = rect
    if x < 0 or y < 0 or w <= 0 or h <= 0:
        return None
    fh, fw = frame.shape[:2]
    if x >= fw or y >= fh:
        return None
    x_end = min(x + w, fw)
    y_end = min(y + h, fh)
    if x_end <= x or y_end <= y:
        return None
    return frame[y:y_end, x:x_end]


class MGazeExtractor:
    """Extracts deep gaze appearance vectors from RGB frames using GazeFollower's MGazeNet (MNN)."""

    def __init__(self, model_path: Path | str, precision: str = _MNN_PRECISION, num_threads: int = 4) -> None:
        path = Path(model_path)
        if not path.is_file():
            raise FileNotFoundError(f"Appearance gaze model not found: {path}")
        import MNN
        import cv2
        import numpy as np

        self._mnn = MNN
        self._cv2 = cv2
        self._np = np
        config = {"precision": precision, "backend": 0, "numThread": int(num_threads)}
        rt = MNN.nn.create_runtime_manager((config,))
        self._module = MNN.nn.load_module_from_file(
            str(path),
            ["face", "left", "right", "rect"],
            ["output_0"],
            runtime_manager=rt,
        )
        self._face_var = MNN.expr.placeholder((1, _FACE_SIZE[1], _FACE_SIZE[0], 3), MNN.expr.NHWC)
        self._left_var = MNN.expr.placeholder((1, _EYE_SIZE[1], _EYE_SIZE[0], 3), MNN.expr.NHWC)
        self._right_var = MNN.expr.placeholder((1, _EYE_SIZE[1], _EYE_SIZE[0], 3), MNN.expr.NHWC)
        self._rect_var = MNN.expr.placeholder((1, 12))
        self._face_filter = OneEuroFilter(min_cutoff=1.0, beta=0.01)
        self._left_filter = OneEuroFilter(min_cutoff=1.0, beta=0.01)
        self._right_filter = OneEuroFilter(min_cutoff=1.0, beta=0.01)

    def reset(self) -> None:
        self._face_filter.reset()
        self._left_filter.reset()
        self._right_filter.reset()

    def extract(self, rgb_frame, landmarks: Sequence[Sequence[float]], timestamp: float) -> list[float] | None:
        height, width = rgb_frame.shape[:2]
        rects = extract_crop_rects(landmarks, width, height)
        if rects is None:
            self.reset()
            return None
        raw_face, raw_left, raw_right = rects
        face_rect = _clamp_rect(self._face_filter.filter(raw_face, timestamp), width, height)
        left_rect = _clamp_rect(self._left_filter.filter(raw_left, timestamp), width, height)
        right_rect = _clamp_rect(self._right_filter.filter(raw_right, timestamp), width, height)
        if face_rect is None or left_rect is None or right_rect is None:
            self.reset()
            return None

        face_patch = _clip_patch(rgb_frame, face_rect)
        left_patch = _clip_patch(rgb_frame, left_rect)
        right_patch = _clip_patch(rgb_frame, right_rect)
        if face_patch is None or left_patch is None or right_patch is None:
            self.reset()
            return None

        cv2 = self._cv2
        np = self._np
        face_in = (cv2.resize(face_patch, _FACE_SIZE).astype(np.float32) / 255.0)[None, ...]
        left_in = (cv2.resize(left_patch, _EYE_SIZE).astype(np.float32) / 255.0)[None, ...]
        right_in = cv2.flip(cv2.resize(right_patch, _EYE_SIZE).astype(np.float32) / 255.0, 1)[None, ...]

        fx, fy, fw, fh = face_rect
        lx, ly, lw, lh = left_rect
        rx, ry, rw, rh = right_rect
        rect_in = np.array(
            [
                fw / width, fh / height, fx / width, fy / height,
                lw / width, lh / height, lx / width, ly / height,
                rw / width, rh / height, rx / width, ry / height,
            ],
            dtype=np.float32,
        ).reshape(1, 12)

        self._face_var.write(face_in)
        self._left_var.write(left_in)
        self._right_var.write(right_in)
        self._rect_var.write(rect_in)
        outputs = self._module.onForward([self._face_var, self._left_var, self._right_var, self._rect_var])
        if not outputs:
            return None
        vec = outputs[0].read().copy().reshape(-1).astype(np.float32)
        result = [float(v) for v in vec]
        if not result or not all(math.isfinite(v) for v in result):
            return None
        return result
