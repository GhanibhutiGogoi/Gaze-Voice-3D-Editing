"""Tests for MGazeNet appearance calibration, 1-Euro filtering, outlier trimming, and head-pitch compensation."""

from __future__ import annotations

import json
import math
import random
import statistics
import unittest
from unittest.mock import patch

from gazevoice import gaze_appearance, gaze_model, gaze_worker
from gazevoice.components.gaze import CALIBRATION_DOTS, CHECK_DOTS


def _synth_landmarks(offset_x: float = 0.0, offset_y: float = 0.0) -> list[tuple[float, float, float]]:
    pts = [(0.5 + offset_x, 0.5 + offset_y, 0.0)] * 478
    # Face span
    pts[10] = (0.5 + offset_x, 0.25 + offset_y, 0.0)
    pts[152] = (0.5 + offset_x, 0.75 + offset_y, 0.0)
    pts[234] = (0.35 + offset_x, 0.50 + offset_y, 0.0)
    pts[454] = (0.65 + offset_x, 0.50 + offset_y, 0.0)
    # Eyes (image-left 33/133, image-right 362/263)
    pts[33] = (0.40 + offset_x, 0.42 + offset_y, 0.0)
    pts[133] = (0.46 + offset_x, 0.42 + offset_y, 0.0)
    pts[362] = (0.54 + offset_x, 0.42 + offset_y, 0.0)
    pts[263] = (0.60 + offset_x, 0.42 + offset_y, 0.0)
    # Lips well inside frame
    for idx in gaze_appearance._LIP_INDICES:
        pts[idx] = (0.5 + offset_x, 0.62 + offset_y, 0.0)
    return pts


def _synth_appearance_surface(seed: int = 17, frames: int = 6):
    rng = random.Random(seed)
    def sample(u: float, v: float):
        # Smooth nonlinear screen mapping mimicking MGazeNet's 2D raw + deep features
        a0 = 2.0 * (u - 0.5) + 0.35 * (v - 0.5) ** 2 + rng.gauss(0, 0.02)
        a1 = 1.8 * (v - 0.5) - 0.30 * (u - 0.5) ** 2 + 0.25 * math.sin(2.5 * (u - 0.5)) + rng.gauss(0, 0.02)
        a2 = math.tanh(2.0 * (u - 0.5) + 0.8 * (v - 0.5)) + rng.gauss(0, 0.025)
        a3 = math.tanh(-0.7 * (u - 0.5) + 2.1 * (v - 0.5)) + rng.gauss(0, 0.025)
        a4 = (u - 0.5) * (v - 0.5) + rng.gauss(0, 0.02)
        a5 = max(0.0, a0 * 0.5 + a1 * 0.5) + rng.gauss(0, 0.02)
        # Realistic noisy landmark baseline (vertical iris motion on a laptop webcam is noisy)
        row = gaze_model.expand([
            0.1 * (u - 0.5) + rng.gauss(0, 0.015), 0.1 * (v - 0.5) + rng.gauss(0, 0.03),
            0.1 * (u - 0.5) + rng.gauss(0, 0.015), 0.1 * (v - 0.5) + rng.gauss(0, 0.03),
            0.2 + rng.gauss(0, 0.02), 0.2 + rng.gauss(0, 0.02), 0.0, 0.0, 0.0, 0.0, 0.0, 35.0,
        ])
        return row, [a0, a1, a2, a3, a4, a5], gaze_model.eye_context(row)

    tr_r, tr_a, tr_t, tr_e = [], [], [], []
    ck_r, ck_a, ck_t, ck_e = [], [], [], []
    for dot in CALIBRATION_DOTS:
        for _ in range(frames):
            r, a, e = sample(*dot)
            tr_r.append(r); tr_a.append(a); tr_t.append(dot); tr_e.append(e)
    for dot in CHECK_DOTS:
        for _ in range(frames):
            r, a, e = sample(*dot)
            ck_r.append(r); ck_a.append(a); ck_t.append(dot); ck_e.append(e)
    return (tr_r, tr_a, tr_t, tr_e), (ck_r, ck_a, ck_t, ck_e)


class OneEuroFilterTest(unittest.TestCase):
    def test_smooths_jitter_while_tracking_saccades(self):
        rng = random.Random(4)
        filt = gaze_appearance.OneEuroFilter(min_cutoff=1.2, beta=0.05, d_cutoff=1.0)
        # Steady fixation with noise
        raw_fix = [(0.5 + rng.gauss(0, 0.02), 0.4 + rng.gauss(0, 0.02)) for _ in range(40)]
        smooth_fix = [filt.filter(p, i / 30.0) for i, p in enumerate(raw_fix)]
        raw_std = statistics.stdev(p[0] for p in raw_fix[10:])
        smooth_std = statistics.stdev(p[0] for p in smooth_fix[10:])
        self.assertLess(smooth_std, raw_std * 0.65)
        # Sudden saccade to right edge
        for k in range(10):
            last = filt.filter((0.9, 0.8), (40 + k) / 30.0)
        self.assertGreater(last[0], 0.85)
        self.assertGreater(last[1], 0.75)

    def test_reset_clears_history(self):
        filt = gaze_appearance.OneEuroFilter()
        filt.filter((0.1, 0.1), 0.0)
        filt.reset()
        self.assertEqual(filt.filter((0.9, 0.8), 0.03), [0.9, 0.8])


class CropRectsTest(unittest.TestCase):
    def test_valid_face_produces_in_bounds_face_and_eye_rects(self):
        rects = gaze_appearance.extract_crop_rects(_synth_landmarks(), 960, 540)
        self.assertIsNotNone(rects)
        face_r, left_r, right_r = rects
        for x, y, w, h in (face_r, left_r, right_r):
            self.assertGreaterEqual(x, 0)
            self.assertGreaterEqual(y, 0)
            self.assertGreater(w, 0)
            self.assertGreater(h, 0)
            self.assertLessEqual(x + w, 960)
            self.assertLessEqual(y + h, 540)
        # Image-left eye lies to the left of image-right eye
        self.assertLess(left_r[0], right_r[0])

    def test_face_cut_off_at_edge_returns_none(self):
        self.assertIsNone(gaze_appearance.extract_crop_rects(_synth_landmarks(offset_y=0.5), 960, 540))
        self.assertIsNone(gaze_appearance.extract_crop_rects([], 960, 540))


class OutlierAndPitchTest(unittest.TestCase):
    def test_trim_dot_outliers_drops_glances_and_keeps_clean_frames(self):
        rows = []
        targets = []
        for _ in range(18):
            rows.append(gaze_model.expand([0.05, 0.02, 0.05, 0.02, 0.2, 0.2, 0, 0, 0, 0, 0, 35]))
            targets.append((0.5, 0.5))
        # Inject 2 glance outliers
        for bad in (0.9, -0.8):
            rows.append(gaze_model.expand([bad, bad, bad, bad, 0.2, 0.2, 0, 0, 0, 0, 0, 35]))
            targets.append((0.5, 0.5))
        kept = gaze_model.trim_dot_outliers(rows, targets)
        self.assertNotIn(18, kept)
        self.assertNotIn(19, kept)
        self.assertEqual(len(kept), 18)

    def test_pitch_shift_compensates_vertical_head_nod(self):
        rng = random.Random(9)
        sw, sh, away = 29.0, 18.25, 32.0
        rows, targets = [], []
        for dot in CALIBRATION_DOTS:
            for _ in range(15):
                pitch = rng.gauss(0, 0.015)
                look_v = (dot[1] - 0.5) * sh / away - pitch
                look_u = (dot[0] - 0.5) * sw / away
                base = [look_u * 0.4, look_v * 0.3, look_u * 0.4, look_v * 0.3, 0.2, 0.2,
                        0.0, pitch, 0.0, 0.0, 0.0, away]
                rows.append(gaze_model.expand(base))
                targets.append(dot)
        model = gaze_model.fit(rows, targets, alpha=0.01 * len(rows), columns=gaze_model.FEATURE_SETS["eyes"],
                               screen_width_cm=sw, screen_height_cm=sh)
        gaze_model.validate(model)
        straight = gaze_model.expand([0.0, 0.0, 0.0, 0.0, 0.2, 0.2, 0.0, 0.0, 0.0, 0.0, 0.0, away])
        # Nod down by 0.1 rad while eyes compensate upward by 0.1 rad -> screen point stays put
        nodded = gaze_model.expand([0.0, -0.03, 0.0, -0.03, 0.2, 0.2, 0.0, 0.1, 0.0, 0.0, 0.0, away])
        u0, v0 = gaze_model.predict(model, straight)
        u1, v1 = gaze_model.predict(model, nodded)
        self.assertLess(abs(v1 - v0), 0.04)
        self.assertAlmostEqual(u1, u0, places=5)


class AppearanceModelTest(unittest.TestCase):
    def test_rbf_and_ridge_roundtrip_and_nonlinear_accuracy(self):
        (tr_r, tr_a, tr_t, tr_e), (ck_r, ck_a, ck_t, ck_e) = _synth_appearance_surface()
        rbf = gaze_model.fit_appearance(tr_a, tr_t, mode="rbf", alpha=0.02, eye_rows=tr_e)
        gaze_model.validate(json.loads(json.dumps(rbf)))
        ridge = gaze_model.fit_appearance(tr_a, tr_t, mode="ridge", alpha=0.1, poly2=True)
        gaze_model.validate(json.loads(json.dumps(ridge)))
        ck_rbf = gaze_model.check(rbf, ck_r, ck_t, appearances=ck_a, eye_rows=ck_e)
        self.assertLess(ck_rbf["median"], 0.035)
        self.assertEqual(gaze_model.predict(json.loads(json.dumps(rbf)), ck_r[0], ck_a[0], ck_e[0]),
                         gaze_model.predict(rbf, ck_r[0], ck_a[0], ck_e[0]))

    def test_choose_appearance_selects_and_beats_landmarks(self):
        (tr_r, tr_a, tr_t, tr_e), (ck_r, ck_a, ck_t, ck_e) = _synth_appearance_surface()
        choice = gaze_model.choose_appearance(tr_r, tr_a, tr_t, eye_rows=tr_e, screen_width_cm=29.0, screen_height_cm=18.25)
        self.assertEqual(choice.kind, "appearance")
        model = gaze_model.fit_appearance_choice(tr_r, tr_a, tr_t, choice, eye_rows=tr_e,
                                                 screen_width_cm=29.0, screen_height_cm=18.25)
        gaze_model.validate(model)
        marks = gaze_model.check(model, ck_r, ck_t, appearances=ck_a, eye_rows=ck_e)
        self.assertLess(marks["median"], 0.04)

    def test_validate_rejects_corrupted_appearance_models(self):
        (tr_r, tr_a, tr_t, _), _ = _synth_appearance_surface(frames=4)
        good = gaze_model.fit_appearance(tr_a, tr_t, mode="rbf", alpha=0.05)
        for bad in (
            {**good, "mode": "magic"},
            {**good, "gamma": -1.0},
            {**good, "scale": [0.0] * len(good["scale"])},
            {**good, "centers": []},
            {**good, "dual_weights": [[0.0], [0.0]]},
            {**good, "app_dim": 0},
        ):
            with self.subTest(bad=bad.get("mode", "mod")), self.assertRaises(ValueError):
                gaze_model.validate(bad)


class SessionAppearanceAndCameraTest(unittest.TestCase):
    def test_session_fits_and_streams_smoothed_appearance_predictions(self):
        (tr_r, tr_a, tr_t, _), (ck_r, ck_a, ck_t, _) = _synth_appearance_surface(frames=6)
        sent = []
        session = gaze_worker.Session(sent.append, has_appearance=True)
        t = 10.0
        for rows, apps, targets, is_check in ((tr_r, tr_a, tr_t, False), (ck_r, ck_a, ck_t, True)):
            prev = None
            for r, a, tg in zip(rows, apps, targets):
                if tg != prev:
                    session.handle({"cmd": "collect", "uv": list(tg), "check": is_check})
                    prev = tg
                session.see(t, gaze_worker.Observation(r, 0.9, appearance=a))
                t += 1 / 30.0
        session.handle({"cmd": "stop_collect"})
        session.handle({"cmd": "fit", "screen_width_cm": 29.0, "screen_height_cm": 18.25})
        reply = sent[-1]
        self.assertIn("fit", reply)
        self.assertEqual(reply["backend"], "mgazenet")
        self.assertLess(reply["check"]["median"], 0.05)
        session.handle({"cmd": "load", "model": reply["fit"]})
        self.assertTrue(sent[-1].get("loaded"))
        # Worker without MGazeNet refuses appearance model cleanly
        plain = gaze_worker.Session(sent.append, has_appearance=False)
        plain.handle({"cmd": "load", "model": reply["fit"]})
        self.assertIn("error", sent[-1])

    def test_camera_fallback_retries_without_video_size_when_first_attempt_sends_nothing(self):
        calls = []

        class StubSource:
            def __init__(self, argv, width, height, on_camera=None):
                calls.append(argv)
                self.attempt = len(calls)
                self.returned = False

            def read(self):
                if self.attempt == 1:
                    return None
                if not self.returned:
                    self.returned = True
                    return bytes(960 * 540 * 3)
                return None

            def close(self):
                pass

            @property
            def exit_code(self):
                return 0

        class StubDetector:
            has_appearance = False

            def look(self, frame):
                return gaze_worker.Observation(None, 0.0, why="no face")

        args = gaze_worker.parse_args(["--serve", "--camera", "0", "--model-file", "/tmp/does-not-matter.task"])
        with patch.object(gaze_worker, "FaceDetector", return_value=StubDetector()), \
             patch.object(gaze_worker, "FrameSource", StubSource):
            gaze_worker.serve(args)
        self.assertEqual(len(calls), 2)
        self.assertIn("-video_size", calls[0])
        self.assertNotIn("-video_size", calls[1])
        self.assertIn("force_original_aspect_ratio=increase", " ".join(calls[1]))


class DeadNeuronStabilityTest(unittest.TestCase):
    def _synth_mgazenet_like(self, n_hidden: int = 256, seed: int = 23):
        rng = random.Random(seed)

        def sample(u: float, v: float):
            a0 = 6.0 * (u - 0.5) + rng.gauss(0, 0.12)
            a1 = 10.0 * (v - 0.5) + rng.gauss(0, 0.20)
            hidden = []
            for j in range(n_hidden):
                if j < 140:
                    # Dead LeakyReLU neuron with ~1e-9 variance (matches real mgazenet_base.mnn)
                    hidden.append(-0.0001 + rng.gauss(0, 1e-8))
                else:
                    hidden.append(0.1 * (u - 0.5) - 0.08 * (v - 0.5) + rng.gauss(0, 0.08))
            row = gaze_model.expand([
                0.08 * (u - 0.5) + rng.gauss(0, 0.015), 0.06 * (v - 0.5) + rng.gauss(0, 0.025),
                0.08 * (u - 0.5) + rng.gauss(0, 0.015), 0.06 * (v - 0.5) + rng.gauss(0, 0.025),
                0.2 + rng.gauss(0, 0.01), 0.2 + rng.gauss(0, 0.01), 0.0, 0.0, 0.0, 0.0, 0.0, 35.0,
            ])
            return row, [a0, a1] + hidden, gaze_model.eye_context(row)

        tr_r, tr_a, tr_t, tr_e = [], [], [], []
        ck_r, ck_a, ck_t, ck_e = [], [], [], []
        for dot in CALIBRATION_DOTS:
            for _ in range(8):
                r, a, e = sample(*dot)
                tr_r.append(r); tr_a.append(a); tr_t.append(dot); tr_e.append(e)
        for dot in CHECK_DOTS:
            for _ in range(8):
                r, a, e = sample(*dot)
                ck_r.append(r); ck_a.append(a); ck_t.append(dot); ck_e.append(e)
        return (tr_r, tr_a, tr_t, tr_e), (ck_r, ck_a, ck_t, ck_e)

    def test_dead_neurons_are_masked_and_cannot_explode_predictions(self):
        (tr_r, tr_a, tr_t, tr_e), (ck_r, ck_a, ck_t, ck_e) = self._synth_mgazenet_like()
        model = gaze_model.fit_appearance(tr_a, tr_t, mode="ridge", alpha=1.0, poly2=True)
        gaze_model.validate(model)

        # Amplification |w|/scale must stay bounded (previously reached 542,000x!)
        for weights in model["weights"]:
            for idx in range(2, len(model["scale"])):
                self.assertLess(abs(weights[idx]) / model["scale"][idx], 1.0)

        # When dead neurons wake up to 0.5 after posture/lighting shift, prediction stays stable
        base_u, base_v = gaze_model.predict(model, ck_r[0], ck_a[0], ck_e[0])
        shifted = list(ck_a[0])
        for j in range(2, 142):
            shifted[j] = 0.5
        shift_u, shift_v = gaze_model.predict(model, ck_r[0], shifted, ck_e[0])
        self.assertLess(abs(shift_u - base_u), 0.05)
        self.assertLess(abs(shift_v - base_v), 0.05)

    def test_choose_appearance_prefers_low_dim_xy_or_rbf_over_high_dim_ridge(self):
        (tr_r, tr_a, tr_t, tr_e), (ck_r, ck_a, ck_t, ck_e) = self._synth_mgazenet_like()
        choice = gaze_model.choose_appearance(
            tr_r, tr_a, tr_t, eye_rows=tr_e, screen_width_cm=29.0, screen_height_cm=18.25,
        )
        self.assertTrue(
            choice.xy_only or choice.mode == "rbf",
            f"expected low-dim xy or bounded rbf, got {choice}",
        )
        model = gaze_model.fit_appearance_choice(
            tr_r, tr_a, tr_t, choice, eye_rows=tr_e, screen_width_cm=29.0, screen_height_cm=18.25,
        )
        gaze_model.validate(model)
        marks = gaze_model.check(model, ck_r, ck_t, appearances=ck_a, eye_rows=ck_e)
        self.assertLess(marks["median"], 0.06)

    def test_uniform_scale_raw_rbf_matches_gazefollower_and_ignores_dead_neurons(self):
        (tr_r, tr_a, tr_t, tr_e), (ck_r, ck_a, ck_t, ck_e) = self._synth_mgazenet_like()
        app_dim = len(tr_a[0])
        # Compute max std matching _appearance_scales(uniform_scale=True)
        cols = list(zip(*tr_a))
        max_std = max(gaze_model._spread(c) for c in cols)
        uni_s = max(1.0, max_std)
        model = gaze_model.fit_appearance(
            tr_a, tr_t, mode="rbf", alpha=0.02, gamma=0.005 * (uni_s * uni_s), uniform_scale=True,
        )
        gaze_model.validate(model)
        # All appearance dimensions share identical uniform scale
        self.assertEqual(len(set(model["scale"][:app_dim])), 1)
        self.assertAlmostEqual(model["scale"][0], uni_s, places=6)
        marks = gaze_model.check(model, ck_r, ck_t, appearances=ck_a, eye_rows=ck_e)
        self.assertLess(marks["median"], 0.05)

        # Even if 140 dead LeakyReLU neurons suddenly wake up to 0.5 (huge OOD shift), prediction stays bounded
        base_u, base_v = gaze_model.predict(model, ck_r[0], ck_a[0], ck_e[0])
        shifted = list(ck_a[0])
        for j in range(2, 142):
            shifted[j] = 0.5
        shift_u, shift_v = gaze_model.predict(model, ck_r[0], shifted, ck_e[0])
        self.assertLess(abs(shift_u - base_u), 0.08)
        self.assertLess(abs(shift_v - base_v), 0.08)
        # Under a realistic 0.05 drift on dead neurons, prediction barely moves at all
        mild = list(ck_a[0])
        for j in range(2, 142):
            mild[j] = 0.05
        mild_u, mild_v = gaze_model.predict(model, ck_r[0], mild, ck_e[0])
        self.assertLess(abs(mild_u - base_u), 0.01)
        self.assertLess(abs(mild_v - base_v), 0.01)


if __name__ == "__main__":
    unittest.main()
