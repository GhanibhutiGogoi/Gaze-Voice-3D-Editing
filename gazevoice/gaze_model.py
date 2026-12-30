"""The maths behind gaze: a face in, a point on the viewport out. Standard library only.

    features(landmarks, transform)  one camera frame's face as a short list of numbers
    fit(rows, targets, alpha)       learn where those numbers point, from the dots the person looked at
    choose(rows, targets)           which of those numbers to learn from, by how well each choice does on a dot it never saw
    predict(model, row)             a row of features to (u, v) across the viewport
    check(model, rows, targets)     how far off it is on dots it was not fitted to

The approach (ridge regression from face-landmark features to a screen point, then a calibration of a few
dots) is the one EyeTrax (MIT, github.com/ck-zhang/EyeTrax) uses. This file is written fresh, not adapted
from it. Unlike EyeTrax's it can also read how open the eyes are, because the lids follow a look up and down
more than the iris does.

A fit learns only from the eyes. Where the head is (its x, y and distance) is measured but never learned from. A
calibration is made sitting still, so the head moves a few millimetres at most, and a fit can't learn what a head
that moves does. It would read a centimetre of shifting in your seat as a big change in where you look, and put
the look off the screen. A turn of the head is allowed for by a fixed sum instead of being learned (see
`turn_shift`): it moves the look by the head's distance over the screen's width, times the turn. That sum reads the
head's distance from each row, but only to size the turn, so a small shift in your seat changes it very little.

The feature list is the part most likely to change once the accuracy test has run: edit BASE_NAMES and
`_base`, which must agree, and nothing else needs to move. A calibration saved under another list, one that
reads where the head is, or one made before the turn was allowed for, fails `validate`, so the person is asked to
calibrate again instead of getting wrong positions.
"""

from __future__ import annotations

import math
import statistics
from typing import NamedTuple

CAMERA_ASPECT = 960 / 540  # width over height of the frames the worker reads; only the tests lean on the default
MIN_RADIUS = 0.02  # a patch smaller than this share of the viewport is a promise the camera can't keep
LANDMARKS = 478  # 468 for the face and 10 for the irises

# The 3D landmark numbers of MediaPipe's face model. "Right" and "left" are the person's own, so the
# right eye is on the left of an unmirrored picture. Each eye: the corner on the picture's left, the corner
# on its right, the upper lid, the lower lid, the middle of the iris.
_RIGHT_EYE = (33, 133, 159, 145, 468)
_LEFT_EYE = (362, 263, 386, 374, 473)

BASE_NAMES = [
    "right iris along",  # how far the iris sits along the eye from its middle, in eye widths; right is positive
    "right iris across",  # and across it, down is positive
    "left iris along",
    "left iris across",
    "right eye opening",  # the gap between the lids, in eye widths
    "left eye opening",
    "head yaw",  # turning left and right, radians
    "head pitch",  # nodding
    "head roll",  # tilting
    "head x",  # where the head is, centimetres from the camera's axis
    "head y",
    "head distance",  # and how far from the camera
]
# Every pair of the base values multiplied together, a value with itself included. A fit reads only some of them (see
# FEATURE_SETS). The rest stay in every row because the row's layout, FEATURE_COUNT numbers in this order, is fixed:
# saved calibrations and the worker's rows are both laid out by it, and changing it would stop them matching.
FEATURE_NAMES = BASE_NAMES + [
    f"{a} × {b}" for i, a in enumerate(BASE_NAMES) for b in BASE_NAMES[i:]
]
FEATURE_COUNT = len(FEATURE_NAMES)

_EYES = ["right iris along", "right iris across", "left iris along", "left iris across"]
# The iris hardly moves up and down, but the lids follow the eyes: on the run of 2026-11-09 how open the eyes were cut
# the miss up and down by about 40%.
_LIDS = ["right eye opening", "left eye opening"]
_EYE_PAIRS = [f"{a} × {b}" for i, a in enumerate(_EYES) for b in _EYES[i:]]
_EYE_BY_LIDS = [f"{a} × {b}" for a in _EYES for b in _LIDS]
# What a fit may read, as places in a full row. None of them reads where the head is (see the top of this file), or
# how it is turned: a turn is allowed for by a fixed sum instead (see `turn_shift`). Rows at one dot are near copies,
# so a run is really one piece of evidence per dot, and most of the 90 numbers are more than that can settle.
FEATURE_SETS = {
    name: [FEATURE_NAMES.index(feature) for feature in chosen]
    for name, chosen in {
        "eyes": _EYES,
        "eyes and lids": _EYES + _LIDS,
        "eyes, curved": _EYES + _EYE_PAIRS,
        "eyes and lids, curved": _EYES + _LIDS + _EYE_PAIRS + _EYE_BY_LIDS,
    }.items()
}
ALLOWED_COLUMNS = frozenset(column for columns in FEATURE_SETS.values() for column in columns)
_YAW = BASE_NAMES.index("head yaw")
_PITCH = BASE_NAMES.index("head pitch")
_DISTANCE = BASE_NAMES.index("head distance")
ALPHA_SHARES = (0.001, 0.01, 0.1, 1.0)  # alpha is this share of the rows being fitted
# Evenly spaced rows per dot, because the rest are near copies, and so a dot that gave more frames doesn't count for
# more. A dot of one second at 30 frames a second is under it and kept whole; it steps in for a faster camera.
KEEP_PER_DOT = 40
CLOSE_ENOUGH = 0.005  # candidates this near the best score count as level with it, and the simpler one is taken
EYE_CONTEXT_DIM = 10  # 6 pure-eye geometry scalars + 4 blendshape look diffs (never head x/y/distance)
APPEARANCE_MODES = ("rbf", "ridge")
RBF_GAMMA_MULTS = (0.05, 0.2, 0.5, 1.0, 2.0)
RBF_ALPHAS = (0.003, 0.02, 0.1, 0.5)
DEFAULT_EYE_WEIGHT = 0.35
DEFAULT_MAX_CENTERS_PER_DOT = 8
RAW_RBF_GAMMAS = (0.001, 0.003, 0.005, 0.01, 0.02)  # GazeFollower SVRCalibration uses 0.005 on raw features
APPEARANCE_DEAD_STD_RATIO = 0.02
APPEARANCE_MIN_STD_RATIO = 0.05
APPEARANCE_Z_CLIP = 6.0
APPEARANCE_HIGH_DIM_PENALTY = 0.012
_DEAD_SCALE = 1e6


def _eye(landmarks, eye: tuple[int, ...], aspect: float) -> tuple[float, float, float]:
    """(along, across, opening) of one eye. Lengths are measured with x stretched by `aspect`, so a unit
    along the picture is as long as a unit down it."""
    left, right, upper, lower, iris = eye
    (lx, ly), (rx, ry) = landmarks[left][:2], landmarks[right][:2]
    lx, rx = lx * aspect, rx * aspect
    width = math.hypot(rx - lx, ry - ly)
    if width < 1e-6:
        raise ValueError("an eye with no width can't be measured")
    ux, uy = (rx - lx) / width, (ry - ly) / width  # along the eye, from the picture's left corner
    dx, dy = landmarks[iris][0] * aspect - (lx + rx) / 2, landmarks[iris][1] - (ly + ry) / 2
    along = (dx * ux + dy * uy) / width
    across = (dy * ux - dx * uy) / width  # the way that is down when the eye is level
    gap = math.hypot((landmarks[upper][0] - landmarks[lower][0]) * aspect, landmarks[upper][1] - landmarks[lower][1])
    return along, across, gap / width


def _head(transform) -> tuple[float, ...]:
    """(yaw, pitch, roll, x, y, distance) from the 4x4 matrix that carries the canonical face onto this one."""
    turn = [[float(transform[row][col]) for col in range(3)] for row in range(3)]
    for col in range(3):  # the matrix may carry a scale as well as a turn
        size = math.hypot(turn[0][col], turn[1][col], turn[2][col]) or 1.0
        for row in range(3):
            turn[row][col] /= size
    yaw = math.atan2(turn[0][2], turn[2][2])
    pitch = math.atan2(-turn[1][2], math.hypot(turn[0][2], turn[2][2]))
    roll = math.atan2(turn[1][0], turn[1][1])
    x, y, z = (float(transform[row][3]) for row in range(3))
    return yaw, pitch, roll, x, y, math.sqrt(x * x + y * y + z * z)


def _base(landmarks, transform, aspect: float) -> list[float]:
    right_along, right_across, right_open = _eye(landmarks, _RIGHT_EYE, aspect)
    left_along, left_across, left_open = _eye(landmarks, _LEFT_EYE, aspect)
    return [right_along, right_across, left_along, left_across, right_open, left_open, *_head(transform)]


def expand(base: list[float]) -> list[float]:
    """A full row from the base values: them, then every pair of them multiplied, in the order of FEATURE_NAMES."""
    return base + [a * b for i, a in enumerate(base) for b in base[i:]]


def features(
    landmarks: list[tuple[float, float, float]], transform: list[list[float]], aspect: float = CAMERA_ASPECT
) -> list[float]:
    """One frame's face as FEATURE_COUNT numbers, always in the order of FEATURE_NAMES.

    `landmarks` are the 478 (x, y, z) points MediaPipe finds, x and y as shares of the picture. `transform` is
    its 4x4 facial transformation matrix. `aspect` is the picture's width over its height. Raises ValueError
    when the face can't be measured, which the caller treats as no face.
    """
    if len(landmarks) < LANDMARKS:
        raise ValueError(f"expected {LANDMARKS} landmarks, got {len(landmarks)}")
    try:
        base = [float(v) for v in _base(landmarks, transform, aspect)]
    except (IndexError, TypeError) as exc:
        raise ValueError(f"landmarks or transform in the wrong shape: {exc}") from exc
    if not all(math.isfinite(v) for v in base):
        raise ValueError("the face measured as not-a-number")
    return expand(base)


def _good_columns(columns: object, length: int) -> bool:
    return (
        isinstance(columns, list) and bool(columns) and all(type(c) is int and 0 <= c < length for c in columns)
        and len(set(columns)) == len(columns)
    )


def _spread(values) -> float:
    mean = math.fsum(values) / len(values)
    return math.sqrt(math.fsum((v - mean) ** 2 for v in values) / len(values))


def _solve(matrix: list[list[float]], rhs: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Solve matrix · w = rhs for two right-hand sides at once, by Gaussian elimination with pivoting."""
    size = len(matrix)
    rows = [row[:] + list(r) for row, r in zip(matrix, rhs)]
    for col in range(size):
        pivot = max(range(col, size), key=lambda r: abs(rows[r][col]))
        if abs(rows[pivot][col]) < 1e-12:
            raise ValueError("these readings don't settle on one fit; look at more places")
        rows[col], rows[pivot] = rows[pivot], rows[col]
        for r in range(col + 1, size):
            factor = rows[r][col] / rows[col][col]
            if factor:
                rows[r][col:] = [x - factor * y for x, y in zip(rows[r][col:], rows[col][col:])]
    solution: list[tuple[float, float]] = [(0.0, 0.0)] * size
    for i in range(size - 1, -1, -1):
        known = [sum(rows[i][j] * solution[j][k] for j in range(i + 1, size)) for k in (0, 1)]
        solution[i] = tuple((rows[i][size + k] - known[k]) / rows[i][i] for k in (0, 1))
    return solution


try:
    import numpy as _np  # optional speedup; pure-stdlib fallback keeps host tests dependency-free
except ImportError:  # pragma: no cover - exercised on stdlib-only Python
    _np = None


def _solve_fast(matrix: list[list[float]], rhs: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if _np is None:
        return _solve(matrix, rhs)
    try:
        sol = _np.linalg.solve(_np.asarray(matrix, dtype=_np.float64), _np.asarray(rhs, dtype=_np.float64))
    except _np.linalg.LinAlgError as exc:
        raise ValueError("these readings don't settle on one fit; look at more places") from exc
    if not _np.all(_np.isfinite(sol)):
        raise ValueError("these readings don't settle on one fit; look at more places")
    return [(float(r[0]), float(r[1])) for r in sol]


def _good_width(width: object) -> bool:
    return type(width) in (int, float) and math.isfinite(width) and width > 0


def turn_shift(row: list[float], screen_width_cm: float | None) -> float:
    """How far a turn of the head moves where the eyes point, across the screen, as a share of its width.

    Eyes that don't turn in the head point where the head does, so a turn of `yaw` radians moves the look about
    (head distance ÷ screen width) × yaw. MediaPipe's yaw is positive when the face turns toward the person's left,
    which is the screen's left, so the look moves toward u = 0. The study of the run of 2026-11-09 found that size and
    sign (-1.37 a radian, 39.6 cm from a 29.0 cm wide screen), and that it did better than learning the turn from a run.
    The head distance is the row's own. With no screen width there is nothing to allow for.
    """
    if screen_width_cm is None:
        return 0.0
    return -row[_DISTANCE] / screen_width_cm * row[_YAW]


def pitch_shift(row: list[float], screen_height_cm: float | None) -> float:
    """How far nodding the head moves where the eyes point down the screen, as a share of its height.

    Positive head pitch tilts the face down toward v = 1 (verified on the MacBook calibration run of 2026-11-13:
    r(v) = +0.469). With no screen height there is nothing to allow for.
    """
    if screen_height_cm is None:
        return 0.0
    return row[_DISTANCE] / screen_height_cm * row[_PITCH]


def fit(
    rows: list[list[float]], targets: list[tuple[float, float]], alpha: float = 1.0, columns: list[int] | None = None,
    screen_width_cm: float | None = None, screen_height_cm: float | None = None,
) -> dict:
    """Ridge regression from feature rows to (u, v), as a plain dict that survives JSON.

    `columns` says which places in a row to learn from, or None for all of them. `mean`, `scale` and each list of
    `weights` have one entry per column, and `features` is still the length of a whole row. Each column is first
    moved to mean 0 and spread 1, so `alpha` weighs every feature alike. A larger alpha pulls all the weights towards
    zero, which steadies a fit from few or noisy readings. A column that never changes is left out of the sum.

    With `screen_width_cm` (the width of the part of the screen the dots were on), the eyes learn where they point
    before the head's turn moves it, u minus `turn_shift`, and `predict` adds the shift back. With `screen_height_cm`,
    head pitch is likewise allowed for along v via `pitch_shift`. Its rows must be whole, because the turn and the
    distance are read from them. Raises ValueError when there is nothing to learn from.
    """
    count = len(rows)
    if count == 0 or count != len(targets):
        raise ValueError("fit needs one target for each row, and at least one row")
    length = len(rows[0])
    if length == 0 or any(len(row) != length for row in rows):
        raise ValueError("every row must have the same number of features")
    columns = list(range(length)) if columns is None else list(columns)
    if not _good_columns(columns, length):
        raise ValueError(f"these aren't places in a row of {length} features: {columns}")
    if screen_width_cm is not None:
        if not _good_width(screen_width_cm):
            raise ValueError(f"a screen's width has to be a number of centimetres, not {screen_width_cm!r}")
        if length != FEATURE_COUNT:
            raise ValueError("a turn of the head can only be allowed for from a whole row of features")
    if screen_height_cm is not None:
        if not _good_width(screen_height_cm):
            raise ValueError(f"a screen's height has to be a number of centimetres, not {screen_height_cm!r}")
        if length != FEATURE_COUNT:
            raise ValueError("a nod of the head can only be allowed for from a whole row of features")
    if screen_width_cm is not None or screen_height_cm is not None:
        targets = [(u - turn_shift(row, screen_width_cm), v - pitch_shift(row, screen_height_cm))
                   for row, (u, v) in zip(rows, targets)]
    size = len(columns)
    whole = list(zip(*rows))
    picked = [whole[at] for at in columns]
    mean = [math.fsum(col) / count for col in picked]
    scale = [s if s > 1e-9 else 1.0 for s in map(_spread, picked)]
    z = [[(v - m) / s for v in col] for col, m, s in zip(picked, mean, scale)]
    bias = [math.fsum(t[k] for t in targets) / count for k in (0, 1)]
    centred = [[t[k] - bias[k] for t in targets] for k in (0, 1)]
    gram = [[0.0] * size for _ in range(size)]
    for i in range(size):
        for j in range(i, size):
            gram[i][j] = gram[j][i] = math.sumprod(z[i], z[j])
        gram[i][i] += alpha
    weights = _solve(gram, [(math.sumprod(z[i], centred[0]), math.sumprod(z[i], centred[1])) for i in range(size)])
    model = {
        "kind": "ridge",
        "features": length,
        "columns": columns,
        "mean": mean,
        "scale": scale,
        "weights": [[w[0] for w in weights], [w[1] for w in weights]],
        "bias": bias,
        "alpha": alpha,
        "rows": count,
        "screen_width_cm": screen_width_cm,  # what the turn is allowed for with, or None for not at all
    }
    if screen_height_cm is not None:
        model["screen_height_cm"] = screen_height_cm
    return model


def eye_context(row: list[float], eye_scores: list[float | None] | None = None) -> list[float]:
    """10 pure-eye features: 6 iris/lid scalars plus 4 blendshape look diffs (never raw head x, y, or distance)."""
    geom = [float(v) for v in row[:6]]
    if eye_scores is None or len(eye_scores) < 8:
        return geom + [0.0, 0.0, 0.0, 0.0]

    def val(idx: int) -> float:
        v = eye_scores[idx]
        return float(v) if isinstance(v, (int, float)) and math.isfinite(v) else 0.0

    # EYE_SCORES order: 0 UpL, 1 UpR, 2 DownL, 3 DownR, 4 InL, 5 InR, 6 OutL, 7 OutR
    return geom + [val(4) - val(6), val(7) - val(5), val(2) - val(0), val(3) - val(1)]


def _finite_number(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _appearance_design_row(z: list[float], poly2: bool) -> list[float]:
    if not poly2 or len(z) < 2:
        return z
    return z + [z[0] * z[0], z[0] * z[1], z[1] * z[1]]


def _combine_appearance(appearance: list[float], eye_row: list[float] | None, eye_dim: int) -> list[float]:
    if eye_dim <= 0:
        return list(appearance)
    if eye_row is None or len(eye_row) != eye_dim:
        raise ValueError(f"expected {eye_dim} eye context features")
    return list(appearance) + list(eye_row)


def _validate_appearance(model: dict) -> None:
    try:
        mode = model["mode"]
        app_dim = model["app_dim"]
        eye_dim = model.get("eye_dim", 0)
        eye_weight = model.get("eye_weight", 1.0)
        mean, scale, bias = model["mean"], model["scale"], model["bias"]
        alpha = model["alpha"]
    except KeyError as exc:
        raise ValueError("this gaze calibration is damaged") from exc
    if mode not in APPEARANCE_MODES:
        raise ValueError("this gaze calibration is damaged")
    if type(app_dim) is not int or app_dim <= 0 or type(eye_dim) is not int or eye_dim < 0:
        raise ValueError("this gaze calibration is damaged")
    total_dim = app_dim + eye_dim
    if (
        not _finite_number(eye_weight) or eye_weight < 0
        or not _finite_number(alpha) or alpha <= 0
        or not isinstance(mean, list) or len(mean) != total_dim
        or not isinstance(scale, list) or len(scale) != total_dim
        or not isinstance(bias, list) or len(bias) != 2
        or not all(_finite_number(v) for v in [*mean, *scale, *bias])
        or not all(s != 0 for s in scale)
    ):
        raise ValueError("this gaze calibration is damaged")
    if mode == "ridge":
        poly2 = bool(model.get("poly2", False))
        expected = total_dim + (3 if poly2 and total_dim >= 2 else 0)
        weights = model.get("weights")
        sound = (
            isinstance(weights, list) and len(weights) == 2
            and all(isinstance(w, list) and len(w) == expected and all(_finite_number(v) for v in w) for w in weights)
        )
        if not sound:
            raise ValueError("this gaze calibration is damaged")
    else:
        gamma = model.get("gamma")
        centers = model.get("centers")
        dual = model.get("dual_weights")
        sound = (
            _finite_number(gamma) and gamma > 0
            and isinstance(centers, list) and bool(centers)
            and all(isinstance(c, list) and len(c) == total_dim and all(_finite_number(v) for v in c) for c in centers)
            and isinstance(dual, list) and len(dual) == 2
            and all(isinstance(w, list) and len(w) == len(centers) and all(_finite_number(v) for v in w) for w in dual)
        )
        if not sound:
            raise ValueError("this gaze calibration is damaged")


def validate(model: object) -> None:
    """Raise ValueError unless `model` is a fit made for the current feature list."""
    if not isinstance(model, dict):
        raise ValueError("this isn't a gaze calibration")
    if model.get("kind") == "appearance":
        _validate_appearance(model)
        return
    if model.get("kind") != "ridge":
        raise ValueError("this isn't a gaze calibration")
    if model.get("features") != FEATURE_COUNT:
        raise ValueError(
            f"this calibration was made with {model.get('features')} features and now there are {FEATURE_COUNT}"
        )
    if "screen_width_cm" not in model:
        raise ValueError("this calibration was made before gaze allowed for turning your head. Calibrate gaze again.")
    try:
        columns, mean, scale, weights, bias = (model[k] for k in ("columns", "mean", "scale", "weights", "bias"))
        width = model["screen_width_cm"]
        height = model.get("screen_height_cm")
        sound = (
            _good_columns(columns, FEATURE_COUNT)
            and len(mean) == len(scale) == len(columns) and len(weights) == 2 and len(bias) == 2
            and all(len(w) == len(columns) for w in weights)
            and all(math.isfinite(v) for v in [*mean, *scale, *bias, *weights[0], *weights[1]])
            and all(s != 0 for s in scale)
            and (width is None or _good_width(width))
            and (height is None or _good_width(height))
        )
    except (KeyError, TypeError) as exc:
        raise ValueError("this gaze calibration is damaged") from exc
    if not sound:
        raise ValueError("this gaze calibration is damaged")
    if not set(columns) <= ALLOWED_COLUMNS:
        raise ValueError(
            "this calibration reads numbers gaze no longer uses, such as where your head sits. Calibrate gaze again."
        )


def _clamp_z(value: float) -> float:
    return max(-APPEARANCE_Z_CLIP, min(APPEARANCE_Z_CLIP, value))


def _standardize_vector(raw: list[float], mean: list[float], scale: list[float], app_dim: int, eye_weight: float) -> list[float]:
    return [
        _clamp_z(((v - m) / s) * (1.0 if idx < app_dim else eye_weight))
        for idx, (v, m, s) in enumerate(zip(raw, mean, scale))
    ]


def _predict_appearance(model: dict, appearance: list[float] | None, eye_row: list[float] | None = None) -> tuple[float, float]:
    app_dim = model["app_dim"]
    eye_dim = model.get("eye_dim", 0)
    if appearance is None or len(appearance) != app_dim:
        raise ValueError(f"the appearance model takes {app_dim} features")
    raw = _combine_appearance(appearance, eye_row, eye_dim)
    z = _standardize_vector(raw, model["mean"], model["scale"], app_dim, model.get("eye_weight", 1.0))
    if model["mode"] == "ridge":
        feats = _appearance_design_row(z, bool(model.get("poly2", False)))
        return (
            model["bias"][0] + math.sumprod(model["weights"][0], feats),
            model["bias"][1] + math.sumprod(model["weights"][1], feats),
        )
    gamma = model["gamma"]
    centers = model["centers"]
    if _np is not None and len(centers) >= 16:
        diff = _np.asarray(centers, dtype=_np.float64) - _np.asarray(z, dtype=_np.float64)
        k_vec = _np.exp(-gamma * _np.sum(diff * diff, axis=1))
        w = _np.asarray(model["dual_weights"], dtype=_np.float64)
        return (model["bias"][0] + float(k_vec @ w[0]), model["bias"][1] + float(k_vec @ w[1]))
    k_list = [math.exp(-gamma * math.fsum((zi - ci) ** 2 for zi, ci in zip(z, c))) for c in centers]
    return (
        model["bias"][0] + math.sumprod(model["dual_weights"][0], k_list),
        model["bias"][1] + math.sumprod(model["dual_weights"][1], k_list),
    )


def predict(
    model: dict, row: list[float], appearance: list[float] | None = None, eye_row: list[float] | None = None
) -> tuple[float, float]:
    """Where the face in `row` is looking: (u, v), 0 to 1 across the viewport. Not clamped, so it can fall outside."""
    if model.get("kind") == "appearance":
        return _predict_appearance(model, appearance, eye_row)
    if len(row) != model["features"]:
        raise ValueError(f"the model takes {model['features']} features, not {len(row)}")
    z = [(row[c] - m) / s for c, m, s in zip(model["columns"], model["mean"], model["scale"])]
    return (
        model["bias"][0] + math.sumprod(model["weights"][0], z) + turn_shift(row, model.get("screen_width_cm")),
        model["bias"][1] + math.sumprod(model["weights"][1], z) + pitch_shift(row, model.get("screen_height_cm")),
    )


def _percentile(values: list[float], share: float) -> float:
    """The value `share` of the way up the sorted list, between neighbours the way spreadsheets do it."""
    ordered = sorted(values)
    place = share * (len(ordered) - 1)
    low = math.floor(place)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (place - low)


def check(
    model: dict, rows: list[list[float]], targets: list[tuple[float, float]],
    appearances: list[list[float]] | None = None, eye_rows: list[list[float]] | None = None,
) -> dict:
    """How far off `model` is on dots it was not fitted to.

    `median` and `p90` are the distance from the dot, in shares of the viewport. `radius` is [ru, rv]: the
    90th percentile of the miss to the side and of the miss up or down, never below MIN_RADIUS. That is the
    reach a patch of rays needs to catch where the person was really looking nine times in ten.
    """
    if not rows or len(rows) != len(targets):
        raise ValueError("check needs one target for each row, and at least one row")
    if model.get("kind") == "appearance":
        if appearances is None or len(appearances) != len(targets):
            raise ValueError("check needs one appearance vector for each row")
        if eye_rows is not None and len(eye_rows) != len(targets):
            raise ValueError("check needs one eye context vector for each row")
    across, down = [], []
    for idx, (row, (tu, tv)) in enumerate(zip(rows, targets)):
        app = appearances[idx] if appearances is not None else None
        eye = eye_rows[idx] if eye_rows is not None else None
        u, v = predict(model, row, appearance=app, eye_row=eye)
        across.append(abs(u - tu))
        down.append(abs(v - tv))
    misses = [math.hypot(a, d) for a, d in zip(across, down)]
    return {
        "median": _percentile(misses, 0.5),
        "p90": _percentile(misses, 0.9),
        "radius": [max(MIN_RADIUS, _percentile(across, 0.9)), max(MIN_RADIUS, _percentile(down, 0.9))],
    }


class Choice(NamedTuple):
    """What `choose` settled on, and `score`: its typical miss on a dot it was not fitted to, as a share of the viewport."""

    name: str
    columns: list[int]
    alpha_share: float
    score: float


class AppearanceChoice(NamedTuple):
    """What `choose_appearance` settled on (either a deep appearance fit or a fallback landmark Choice)."""

    name: str
    kind: str  # "appearance" or "ridge"
    mode: str  # "rbf", "ridge", or landmark set name
    alpha: float
    gamma: float | None
    poly2: bool
    use_eyes: bool
    score: float
    landmark_choice: Choice | None = None
    xy_only: bool = False
    uniform_scale: bool = False


def _by_dot(targets: list[tuple[float, float]]) -> dict[tuple[float, float], list[int]]:
    """Where each dot's rows are, in the order the dots came. Each dot is one target."""
    dots: dict[tuple[float, float], list[int]] = {}
    for at, target in enumerate(targets):
        dots.setdefault(tuple(target), []).append(at)
    return dots


def _evenly(places: list[int], limit: int = KEEP_PER_DOT) -> list[int]:
    if len(places) <= limit:
        return places
    return [places[i * len(places) // limit] for i in range(limit)]


def thin(rows: list[list[float]], targets: list[tuple[float, float]]) -> tuple[list[list[float]], list[tuple[float, float]]]:
    """At most KEEP_PER_DOT evenly spaced rows of each dot, with their targets."""
    kept = sorted(at for places in _by_dot(targets).values() for at in _evenly(places))
    return [rows[at] for at in kept], [targets[at] for at in kept]


def trim_dot_outliers(
    rows: list[list[float]], targets: list[tuple[float, float]],
    extras: list[list[float]] | None = None, mad_scale: float = 2.5, min_keep_share: float = 0.5,
) -> list[int]:
    """Return sorted indices after dropping saccade/glance outliers within each calibration dot.

    Uses robust MAD filtering around each dot's component-wise median in `extras` (or the 6 eye base features of
    `rows` when `extras` is None). Always keeps at least `ceil(n * min_keep_share)` closest frames per dot and leaves
    dots with fewer than 6 frames untouched.
    """
    source = extras if extras is not None else [r[:6] for r in rows]
    kept: list[int] = []
    for places in _by_dot(targets).values():
        if len(places) < 6:
            kept.extend(places)
            continue
        dim = len(source[places[0]])
        med = [statistics.median(source[i][d] for i in places) for d in range(dim)]
        dists = [(i, math.sqrt(math.fsum((source[i][d] - med[d]) ** 2 for d in range(dim)))) for i in places]
        med_dist = statistics.median(dist for _, dist in dists)
        mad = statistics.median(abs(dist - med_dist) for _, dist in dists)
        cutoff = med_dist + mad_scale * max(1.4826 * mad, 1e-6)
        inliers = [i for i, dist in dists if dist <= cutoff]
        min_keep = math.ceil(len(places) * min_keep_share)
        if len(inliers) < min_keep:
            inliers = [i for i, _ in sorted(dists, key=lambda pair: pair[1])[:min_keep]]
        kept.extend(inliers)
    return sorted(kept)


def _appearance_scales(
    stds: list[float], app_dim: int, *, xy_only: bool = False, uniform_scale: bool = False
) -> list[float]:
    """Compute safe standardization scales that mask dead LeakyReLU neurons instead of amplifying them."""
    max_app_std = max(stds[:app_dim]) if app_dim > 0 else 0.0
    if uniform_scale:
        uni = max(1.0, max_app_std)
        return [uni if idx < app_dim else (s if s > 1e-9 else 1.0) for idx, s in enumerate(stds)]
    dead_floor = max(1e-3, APPEARANCE_DEAD_STD_RATIO * max_app_std)
    min_floor = max(1e-3, APPEARANCE_MIN_STD_RATIO * max_app_std)
    scales: list[float] = []
    for idx, s in enumerate(stds):
        if idx < app_dim:
            if xy_only and app_dim > 2 and idx >= 2:
                scales.append(_DEAD_SCALE)
            elif app_dim > 2:
                scales.append(_DEAD_SCALE if s < dead_floor else max(s, min_floor))
            else:
                scales.append(s if s > 1e-6 else _DEAD_SCALE)
        else:
            scales.append(s if s > 1e-9 else 1.0)
    return scales


def _standardize_matrix(
    raw_rows: list[list[float]], eye_dim: int, eye_weight: float,
    *, xy_only: bool = False, uniform_scale: bool = False,
):
    count = len(raw_rows)
    dim = len(raw_rows[0])
    app_dim = dim - eye_dim
    if _np is not None:
        arr = _np.asarray(raw_rows, dtype=_np.float64)
        mean_arr = arr.mean(axis=0)
        std_arr = arr.std(axis=0)
        scales = _appearance_scales([float(v) for v in std_arr], app_dim, xy_only=xy_only, uniform_scale=uniform_scale)
        scale_arr = _np.asarray(scales, dtype=_np.float64)
        z = (arr - mean_arr) / scale_arr
        if eye_dim > 0:
            z[:, app_dim:] *= eye_weight
        z = _np.clip(z, -APPEARANCE_Z_CLIP, APPEARANCE_Z_CLIP)
        return [float(v) for v in mean_arr], scales, z
    whole = list(zip(*raw_rows))
    mean = [math.fsum(col) / count for col in whole]
    stds = [_spread(col) for col in whole]
    scale = _appearance_scales(stds, app_dim, xy_only=xy_only, uniform_scale=uniform_scale)
    z_rows = [
        [_clamp_z(((v - m) / s) * (1.0 if idx < app_dim else eye_weight)) for idx, (v, m, s) in enumerate(zip(row, mean, scale))]
        for row in raw_rows
    ]
    return mean, scale, z_rows


def _rbf_kernel(z_a, z_b, gamma: float):
    if _np is not None:
        a2 = _np.sum(z_a * z_a, axis=1, keepdims=True)
        b2 = _np.sum(z_b * z_b, axis=1, keepdims=True).T
        dist2 = _np.maximum(0.0, a2 + b2 - 2.0 * (z_a @ z_b.T))
        return _np.exp(-gamma * dist2)
    return [[math.exp(-gamma * math.fsum((xi - yj) ** 2 for xi, yj in zip(a, b))) for b in z_b] for a in z_a]


def fit_appearance(
    appearances: list[list[float]], targets: list[tuple[float, float]], *,
    mode: str = "rbf", alpha: float = 0.05, gamma: float | None = None, poly2: bool = False,
    eye_rows: list[list[float]] | None = None, eye_weight: float = DEFAULT_EYE_WEIGHT,
    max_centers_per_dot: int = DEFAULT_MAX_CENTERS_PER_DOT, backend: str = "mgazenet",
    xy_only: bool = False, uniform_scale: bool = False,
) -> dict:
    """Fit a deep appearance gaze calibration (`mode="rbf"` kernel ridge or `mode="ridge"` linear/poly2)."""
    count = len(appearances)
    if count == 0 or count != len(targets):
        raise ValueError("fit_appearance needs one target for each appearance vector, and at least one row")
    if mode not in APPEARANCE_MODES:
        raise ValueError(f"unknown appearance mode: {mode!r}")
    app_dim = len(appearances[0])
    if app_dim <= 0 or any(len(a) != app_dim for a in appearances):
        raise ValueError("every appearance vector must have the same non-zero length")
    eye_dim = 0
    if eye_rows is not None:
        if len(eye_rows) != count:
            raise ValueError("eye_rows must have the same length as appearances")
        eye_dim = len(eye_rows[0])
        if eye_dim <= 0 or any(len(e) != eye_dim for e in eye_rows):
            raise ValueError("every eye context row must have the same non-zero length")
    if not _finite_number(alpha) or alpha <= 0:
        raise ValueError(f"alpha must be positive and finite, got {alpha!r}")

    raw_rows = [_combine_appearance(a, eye_rows[i] if eye_rows is not None else None, eye_dim)
                for i, a in enumerate(appearances)]
    total_dim = app_dim + eye_dim
    mean, scale, z = _standardize_matrix(raw_rows, eye_dim, eye_weight, xy_only=xy_only, uniform_scale=uniform_scale)
    bias = [math.fsum(t[k] for t in targets) / count for k in (0, 1)]

    if mode == "ridge":
        if _np is not None:
            if poly2 and total_dim >= 2:
                extra = _np.column_stack([z[:, 0] * z[:, 0], z[:, 0] * z[:, 1], z[:, 1] * z[:, 1]])
                design = _np.hstack([z, extra])
            else:
                design = z
            y_arr = _np.asarray([[t[0] - bias[0], t[1] - bias[1]] for t in targets], dtype=_np.float64)
            gram = design.T @ design
            gram[_np.diag_indices_from(gram)] += alpha
            rhs = design.T @ y_arr
            sol = _np.linalg.solve(gram, rhs)
            weights = [[float(v) for v in sol[:, 0]], [float(v) for v in sol[:, 1]]]
        else:
            design = [_appearance_design_row(row, poly2) for row in z]
            cols = list(zip(*design))
            d_size = len(cols)
            centred = [[t[k] - bias[k] for t in targets] for k in (0, 1)]
            gram = [[0.0] * d_size for _ in range(d_size)]
            for i in range(d_size):
                for j in range(i, d_size):
                    gram[i][j] = gram[j][i] = math.sumprod(cols[i], cols[j])
                gram[i][i] += alpha
            sol = _solve(gram, [(math.sumprod(cols[i], centred[0]), math.sumprod(cols[i], centred[1]))
                                for i in range(d_size)])
            weights = [[w[0] for w in sol], [w[1] for w in sol]]
        return {
            "kind": "appearance",
            "backend": backend,
            "mode": "ridge",
            "app_dim": app_dim,
            "eye_dim": eye_dim,
            "eye_weight": float(eye_weight),
            "poly2": bool(poly2),
            "mean": mean,
            "scale": scale,
            "weights": weights,
            "bias": bias,
            "alpha": float(alpha),
            "rows": count,
        }

    # mode == "rbf": exact closed-form RBF Kernel Ridge Regression on thinned representative centers per dot.
    center_idx = sorted(
        at for places in _by_dot(targets).values() for at in _evenly(places, max_centers_per_dot)
    )
    eff_gamma = float(gamma) if gamma is not None else 1.0 / max(1, total_dim)
    if not _finite_number(eff_gamma) or eff_gamma <= 0:
        raise ValueError(f"gamma must be positive and finite, got {gamma!r}")

    if _np is not None:
        z_c = z[center_idx]
        centers_out = [[float(v) for v in row] for row in z_c]
        y_arr = _np.asarray([[t[0] - bias[0], t[1] - bias[1]] for t in targets], dtype=_np.float64)
        if len(center_idx) == count:
            k_mat = _rbf_kernel(z_c, z_c, eff_gamma)
            k_mat[_np.diag_indices_from(k_mat)] += alpha
            sol = _np.linalg.solve(k_mat, y_arr)
        else:
            k_nm = _rbf_kernel(z, z_c, eff_gamma)
            gram = k_nm.T @ k_nm
            gram[_np.diag_indices_from(gram)] += alpha
            sol = _np.linalg.solve(gram, k_nm.T @ y_arr)
        dual = [[float(v) for v in sol[:, 0]], [float(v) for v in sol[:, 1]]]
    else:
        z_c = [z[i] for i in center_idx]
        centers_out = [row[:] for row in z_c]
        m = len(z_c)
        centred = [[t[k] - bias[k] for t in targets] for k in (0, 1)]
        if m == count:
            k_mat = _rbf_kernel(z_c, z_c, eff_gamma)
            for i in range(m):
                k_mat[i][i] += alpha
            sol = _solve(k_mat, [(centred[0][i], centred[1][i]) for i in range(m)])
        else:
            k_nm = _rbf_kernel(z, z_c, eff_gamma)
            cols = list(zip(*k_nm))
            gram = [[0.0] * m for _ in range(m)]
            for i in range(m):
                for j in range(i, m):
                    gram[i][j] = gram[j][i] = math.sumprod(cols[i], cols[j])
                gram[i][i] += alpha
            sol = _solve(gram, [(math.sumprod(cols[i], centred[0]), math.sumprod(cols[i], centred[1]))
                                for i in range(m)])
        dual = [[w[0] for w in sol], [w[1] for w in sol]]

    return {
        "kind": "appearance",
        "backend": backend,
        "mode": "rbf",
        "app_dim": app_dim,
        "eye_dim": eye_dim,
        "eye_weight": float(eye_weight),
        "gamma": eff_gamma,
        "centers": centers_out,
        "dual_weights": dual,
        "mean": mean,
        "scale": scale,
        "bias": bias,
        "alpha": float(alpha),
        "rows": count,
    }


def _eval_rbf_fold(train_z, train_y, val_z, val_y, gamma: float, alpha: float) -> float:
    n = len(train_y)
    if _np is not None:
        k_tt = _rbf_kernel(train_z, train_z, gamma)
        k_tt[_np.diag_indices_from(k_tt)] += alpha
        bias = train_y.mean(axis=0)
        dual = _np.linalg.solve(k_tt, train_y - bias)
        k_vt = _rbf_kernel(val_z, train_z, gamma)
        pred = k_vt @ dual + bias
        diff = pred - val_y
        dists = _np.hypot(diff[:, 0], diff[:, 1])
        return float(_np.median(dists))
    bias = [math.fsum(t[k] for t in train_y) / n for k in (0, 1)]
    k_tt = _rbf_kernel(train_z, train_z, gamma)
    for i in range(n):
        k_tt[i][i] += alpha
    dual = _solve(k_tt, [(t[0] - bias[0], t[1] - bias[1]) for t in train_y])
    du, dv = [w[0] for w in dual], [w[1] for w in dual]
    k_vt = _rbf_kernel(val_z, train_z, gamma)
    errs = [
        math.hypot(bias[0] + math.sumprod(row, du) - t[0], bias[1] + math.sumprod(row, dv) - t[1])
        for row, t in zip(k_vt, val_y)
    ]
    return statistics.median(errs)


def _eval_ridge_fold(train_z, train_y, val_z, val_y, alpha: float, poly2: bool) -> float:
    if _np is not None:
        def expand_m(mat):
            if not poly2 or mat.shape[1] < 2:
                return mat
            return _np.hstack([mat, _np.column_stack([mat[:, 0] ** 2, mat[:, 0] * mat[:, 1], mat[:, 1] ** 2])])
        tr_d, va_d = expand_m(train_z), expand_m(val_z)
        bias = train_y.mean(axis=0)
        gram = tr_d.T @ tr_d
        gram[_np.diag_indices_from(gram)] += alpha
        w = _np.linalg.solve(gram, tr_d.T @ (train_y - bias))
        diff = va_d @ w + bias - val_y
        return float(_np.median(_np.hypot(diff[:, 0], diff[:, 1])))
    tr_d = [_appearance_design_row(row, poly2) for row in train_z]
    va_d = [_appearance_design_row(row, poly2) for row in val_z]
    cols = list(zip(*tr_d))
    d = len(cols)
    n = len(train_y)
    bias = [math.fsum(t[k] for t in train_y) / n for k in (0, 1)]
    c0 = [t[0] - bias[0] for t in train_y]
    c1 = [t[1] - bias[1] for t in train_y]
    gram = [[0.0] * d for _ in range(d)]
    for i in range(d):
        for j in range(i, d):
            gram[i][j] = gram[j][i] = math.sumprod(cols[i], cols[j])
        gram[i][i] += alpha
    sol = _solve(gram, [(math.sumprod(cols[i], c0), math.sumprod(cols[i], c1)) for i in range(d)])
    wu, wv = [w[0] for w in sol], [w[1] for w in sol]
    errs = [
        math.hypot(bias[0] + math.sumprod(row, wu) - t[0], bias[1] + math.sumprod(row, wv) - t[1])
        for row, t in zip(va_d, val_y)
    ]
    return statistics.median(errs)


def choose_appearance(
    rows: list[list[float]], appearances: list[list[float]], targets: list[tuple[float, float]], *,
    eye_rows: list[list[float]] | None = None,
    screen_width_cm: float | None = None, screen_height_cm: float | None = None,
    eye_weight: float = DEFAULT_EYE_WEIGHT,
    max_centers_per_dot: int = DEFAULT_MAX_CENTERS_PER_DOT,
) -> AppearanceChoice:
    """Select the best model (MGazeNet linear/poly2/RBF, MGazeNet+eyes RBF, or landmark ridge) by leave-one-dot-out CV."""
    dots = _by_dot(targets)
    landmark = choose(rows, targets, screen_width_cm, screen_height_cm)
    candidates: list[AppearanceChoice] = [
        AppearanceChoice(
            f"landmarks: {landmark.name}", "ridge", landmark.name,
            landmark.alpha_share, None, False, False, landmark.score, landmark,
        )
    ]
    if len(dots) < 2 or not appearances:
        return candidates[0]

    # Build thinned per-dot index list for fast, leak-free LODO-CV.
    dot_items = list(dots.items())
    cv_idx: list[int] = []
    dot_spans: list[tuple[int, int]] = []
    for _, places in dot_items:
        picked = _evenly(places, max_centers_per_dot)
        start = len(cv_idx)
        cv_idx.extend(picked)
        dot_spans.append((start, len(cv_idx)))

    full_app_dim = len(appearances[0])

    def eval_variant(use_eyes: bool, *, xy_only: bool = False, uniform_scale: bool = False) -> None:
        raw = [
            _combine_appearance(appearances[i], eye_rows[i] if use_eyes and eye_rows is not None else None,
                                len(eye_rows[0]) if use_eyes and eye_rows is not None else 0)
            for i in cv_idx
        ]
        dim = len(raw[0])
        eye_dim = len(eye_rows[0]) if use_eyes and eye_rows is not None else 0
        app_dim = dim - eye_dim
        mean_all, scale_all, z_all = _standardize_matrix(raw, eye_dim, eye_weight, xy_only=xy_only, uniform_scale=uniform_scale)
        y_all = _np.asarray([targets[i] for i in cv_idx], dtype=_np.float64) if _np is not None else [targets[i] for i in cv_idx]

        # Precompute fold splits
        folds = []
        n_total = len(cv_idx)
        for s, e in dot_spans:
            val_pos = list(range(s, e))
            tr_pos = [p for p in range(n_total) if p < s or p >= e]
            if not tr_pos or not val_pos:
                continue
            if _np is not None:
                folds.append((z_all[tr_pos], y_all[tr_pos], z_all[val_pos], y_all[val_pos]))
            else:
                folds.append(([z_all[p] for p in tr_pos], [y_all[p] for p in tr_pos],
                              [z_all[p] for p in val_pos], [y_all[p] for p in val_pos]))

        if uniform_scale:
            uni_s = scale_all[0] if scale_all else 1.0
            for g_raw in RAW_RBF_GAMMAS:
                gamma = g_raw * (uni_s * uni_s)
                for alpha in RBF_ALPHAS:
                    try:
                        misses = [_eval_rbf_fold(tr_z, tr_y, va_z, va_y, gamma, alpha) for tr_z, tr_y, va_z, va_y in folds]
                        score = statistics.median(misses)
                    except ValueError:
                        continue
                    candidates.append(AppearanceChoice(
                        "mgaze raw rbf", "appearance", "rbf", alpha, gamma, False, False, score,
                        xy_only=False, uniform_scale=True,
                    ))
            return

        if not use_eyes:
            for poly2 in (False, True):
                label = ("mgaze xy poly2" if poly2 else "mgaze xy linear") if xy_only else ("mgaze poly2" if poly2 else "mgaze linear")
                for share in ALPHA_SHARES:
                    # Ridge solves cleanly per fold using mean train size
                    alpha = share * max(1, len(folds[0][1]))
                    try:
                        misses = [_eval_ridge_fold(tr_z, tr_y, va_z, va_y, alpha, poly2) for tr_z, tr_y, va_z, va_y in folds]
                        score = statistics.median(misses)
                    except ValueError:
                        continue
                    candidates.append(AppearanceChoice(label, "appearance", "ridge", alpha, None, poly2, False, score, xy_only=xy_only))

        eff_dim = 2 if (xy_only and app_dim > 2) else (app_dim + (eye_dim if use_eyes else 0))
        rbf_label = "mgaze xy rbf" if xy_only else ("mgaze + eyes rbf" if use_eyes else "mgaze rbf")
        base_gamma = 1.0 / max(1, eff_dim)
        for g_mult in RBF_GAMMA_MULTS:
            gamma = base_gamma * g_mult
            for alpha in RBF_ALPHAS:
                try:
                    misses = [_eval_rbf_fold(tr_z, tr_y, va_z, va_y, gamma, alpha) for tr_z, tr_y, va_z, va_y in folds]
                    score = statistics.median(misses)
                except ValueError:
                    continue
                candidates.append(AppearanceChoice(rbf_label, "appearance", "rbf", alpha, gamma, False, use_eyes, score, xy_only=xy_only))

    if full_app_dim > 2:
        eval_variant(use_eyes=False, xy_only=True)
    eval_variant(use_eyes=False, xy_only=False, uniform_scale=True)
    eval_variant(use_eyes=False, xy_only=False)
    if eye_rows is not None and len(eye_rows) == len(appearances) and eye_rows[0]:
        eval_variant(use_eyes=True, xy_only=False)

    def effective_score(c: AppearanceChoice) -> float:
        high_dim_ridge = c.kind == "appearance" and c.mode == "ridge" and not c.xy_only and full_app_dim > 16
        return c.score + (APPEARANCE_HIGH_DIM_PENALTY if high_dim_ridge else 0.0)

    best = min(effective_score(c) for c in candidates)
    close = [c for c in candidates if effective_score(c) <= best + CLOSE_ENOUGH]

    def simplicity(c: AppearanceChoice) -> tuple[int, int, float]:
        # Prefer low-dim MGazeNet xy & GazeFollower uniform-scale raw RBF over per-dim standardized RBF / high-dim ridge
        if c.kind == "appearance" and c.xy_only and c.mode == "ridge":
            rank = 1 if c.poly2 else 0
        elif c.kind == "appearance" and (c.xy_only or c.uniform_scale) and c.mode == "rbf":
            rank = 2
        elif c.kind == "appearance" and c.mode == "rbf":
            rank = 4 if c.use_eyes else 3
        elif c.kind == "appearance" and c.mode == "ridge":
            rank = 6 if c.poly2 else 5
        else:
            rank = 0
        return (rank, 1 if c.use_eyes else 0, -c.alpha)

    return min(close, key=simplicity)


def fit_appearance_choice(
    rows: list[list[float]], appearances: list[list[float]], targets: list[tuple[float, float]],
    choice: AppearanceChoice, *,
    eye_rows: list[list[float]] | None = None,
    screen_width_cm: float | None = None, screen_height_cm: float | None = None,
    eye_weight: float = DEFAULT_EYE_WEIGHT,
    max_centers_per_dot: int = DEFAULT_MAX_CENTERS_PER_DOT,
) -> dict:
    """Fit what `choose_appearance` selected."""
    if choice.kind == "ridge" and choice.landmark_choice is not None:
        return fit_choice(rows, targets, choice.landmark_choice, screen_width_cm, screen_height_cm)
    kept_idx = sorted(at for places in _by_dot(targets).values() for at in _evenly(places))
    app_kept = [appearances[i] for i in kept_idx]
    tgt_kept = [targets[i] for i in kept_idx]
    eye_kept = [eye_rows[i] for i in kept_idx] if choice.use_eyes and eye_rows is not None else None
    return fit_appearance(
        app_kept, tgt_kept, mode=choice.mode, alpha=choice.alpha, gamma=choice.gamma,
        poly2=choice.poly2, eye_rows=eye_kept, eye_weight=eye_weight,
        max_centers_per_dot=max_centers_per_dot, xy_only=choice.xy_only,
        uniform_scale=choice.uniform_scale,
    )


def choose(
    rows: list[list[float]], targets: list[tuple[float, float]],
    screen_width_cm: float | None = None, screen_height_cm: float | None = None,
) -> Choice:
    """The set of features and the share of alpha that do best on a dot they were not fitted to.

    Rows at one dot are near copies, so leaving out single rows would only ask a fit about rows it has nearly seen.
    So each dot is left out whole in turn: a candidate fits the thinned rows of the other dots, then is marked on that
    dot's rows, and its score is the median over the dots. The lowest wins. Near enough to it, the fewest columns win,
    then the larger share. With only one dot there is nothing to leave out, so the simplest candidate stands. Every
    candidate allows for the head's turn with `screen_width_cm` (and nod with `screen_height_cm`), as the fit it
    stands for will (see `fit`).
    """
    dots = _by_dot(targets)
    turns = []
    for left_out, places in dots.items():
        kept = [at for dot, there in dots.items() if dot != left_out for at in _evenly(there)]
        if kept:
            turns.append(([rows[at] for at in kept], [targets[at] for at in kept],
                          [rows[at] for at in places], [targets[at] for at in places]))
    candidates = []
    for name, columns in FEATURE_SETS.items():
        for share in ALPHA_SHARES:
            misses = [
                check(fit(kept, kept_at, share * len(kept), columns, screen_width_cm, screen_height_cm),
                      seen, seen_at)["median"]
                for kept, kept_at, seen, seen_at in turns
            ]
            candidates.append(Choice(name, columns, share, statistics.median(misses) if misses else math.inf))
    best = min(candidate.score for candidate in candidates)
    close = [candidate for candidate in candidates if candidate.score <= best + CLOSE_ENOUGH]
    return min(close, key=lambda candidate: (len(candidate.columns), -candidate.alpha_share))


def fit_choice(
    rows: list[list[float]], targets: list[tuple[float, float]], choice: Choice,
    screen_width_cm: float | None = None, screen_height_cm: float | None = None,
) -> dict:
    """Fit what `choose` picked: on thinned rows, the way it was scored, with the same screen width and height."""
    kept, kept_at = thin(rows, targets)
    return fit(kept, kept_at, choice.alpha_share * len(kept), choice.columns, screen_width_cm, screen_height_cm)


def middle_miss(targets: list[tuple[float, float]], check_targets: list[tuple[float, float]]) -> float:
    """The median miss on `check_targets` of always saying the middle of the dots in `targets`.

    A model that learned nothing would score about this, so a real one has to beat it.
    """
    dots = list(_by_dot(targets))
    middle = (math.fsum(u for u, _ in dots) / len(dots), math.fsum(v for _, v in dots) / len(dots))
    return _percentile([math.dist(middle, target) for target in check_targets], 0.5)


def head_moved(rows: list[list[float]], targets: list[tuple[float, float]]) -> dict[str, float]:
    """How far the head went between the first dot and the last of a run: `cm`, and `degrees` it turned."""
    dots = list(_by_dot(targets).values())

    def middle(places: list[int], name: str) -> float:
        return statistics.median(rows[at][BASE_NAMES.index(name)] for at in places)

    def apart(names: tuple[str, ...]) -> float:
        return math.dist([middle(dots[0], name) for name in names], [middle(dots[-1], name) for name in names])

    return {"cm": apart(("head x", "head y", "head distance")), "degrees": math.degrees(apart(("head yaw", "head pitch")))}
