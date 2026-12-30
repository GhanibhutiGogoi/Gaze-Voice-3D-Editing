"""Replay pointer samples through Unity's Voice pipeline, including stale views and duplicate names."""
import json

from gazevoice.voice.gaze import Area
from gazevoice.voice.service import PointerTracker
from .test_voice_service import FakeBridge, FakeStt, FakeSession, VoiceTestBase, THERE_WORDS, THERE_REFINED, EAGLE, PERCH
from gazevoice.voice.brains import TurnResult


class UnityBridge(FakeBridge):
    def __init__(self):
        super().__init__()
        self.view = "scene-session:1"
        self.valid = True
        self.no_view = False
        self.requests = []

    def request(self, req, timeout=None):
        self.requests.append(dict(req))
        cmd = req["cmd"]
        if cmd == "ping":
            return {**super().request(req, timeout), "gaze": True, "unity": "2022.3"}
        if cmd == "selection":
            return {**super().request(req, timeout), "selected_ids": [999] if self.selected else []}
        if cmd == "gaze_view":
            return {"ok": not self.no_view, "viewport_id": self.view,
                    "screen_area": {"left": 100, "top": 80, "width": 800, "height": 600}}
        if cmd == "gaze_validate":
            return {"ok": self.valid}
        if cmd in ("gaze_pick", "gaze_piece", "gaze_validate", "gaze_ground") or (cmd == "gaze_show" and req.get("marks")):
            if req.get("viewport_id") != self.view:
                return {"ok": False, "error": "stale_viewport"}
            if cmd == "gaze_ground":
                return {"ok": True, "point": [2.0, 0.0, 3.0], "plane": "y=0"}
        return super().request(req, timeout)


class UnityGazeTest(VoiceTestBase):
    def setUp(self):
        super().setUp()
        self.bridge = UnityBridge()
        self.gaze = PointerTracker()
        self.stt = FakeStt(["add blue color there"], words=THERE_WORDS)
        self.refiner = FakeSession([TurnResult(THERE_REFINED, False)])
        self.editor = FakeSession([TurnResult("Made Eagle blue.", False, ["set_color"])])

    def start(self, mode="on"):
        self.build(host="unity", gaze_mode=mode, gaze_source="mouse").start()
        for i in range(8):
            self.gaze.feed(.5, .5, 1002.5 + i * .05, self.bridge.view)

    def test_mouse_replay_resolves_target_and_passes_id_to_both_brains(self):
        self.start()
        record = self.speak()
        self.assertEqual(record["stage"], "done", record["error"])
        self.assertEqual(record["focus"]["gaze"]["host"], "unity")
        self.assertIn("Unity target instance ID: 116", self.editor.sent[0])
        self.assertIn("Unity target instance ID: 116", json.loads(self.refiner.sent[0])["gaze"])
        self.assertTrue(record["undo_step"])
        self.assertFalse(self.bridge.crops)
        self.assertEqual(record["gaze"]["viewport_id"], self.bridge.view)
        self.assertFalse(record["gaze"]["matched_selection"])

    def test_empty_here_creates_at_work_plane_without_selection(self):
        self.bridge.selected = []
        self.bridge.pick_reply = lambda points: [None] * len(points)
        self.stt = FakeStt(["Make a sofa here"], words=[{"text": "here", "start": 1.0, "end": 1.2}])
        self.refiner = FakeSession([TurnResult('{"kind":"command","text":"Make a sofa here."}', False)])
        self.start()
        record = self.speak()
        self.assertEqual(record["stage"], "done", record["error"])
        self.assertEqual(record["gaze"]["status"], "resolved")
        self.assertEqual(record["gaze"]["misses"][0]["point"], [2.0, 0.0, 3.0])
        self.assertIn("placement point (2.00, 0.00, 3.00)", self.editor.sent[0])
        self.assertIn("placement point (2.00, 0.00, 3.00)", json.loads(self.refiner.sent[0])["gaze"])
        self.assertFalse([r for r in self.bridge.requests if r["cmd"] == "gaze_validate"])

    def test_polite_plural_creation_uses_empty_space_point(self):
        self.bridge.selected = []
        self.bridge.pick_reply = lambda points: [None] * len(points)
        self.stt = FakeStt(["Can you add two lamps there"], words=[{"text": "there", "start": 1.0, "end": 1.2}])
        self.start()
        record = self.speak()
        self.assertEqual(record["stage"], "done", record["error"])
        self.assertIn("placement point (2.00, 0.00, 3.00)", self.editor.sent[0])

    def test_named_object_move_uses_empty_space_destination(self):
        self.bridge.selected = []
        self.bridge.pick_reply = lambda points: [None] * len(points)
        self.stt = FakeStt(["Move the lamp there"], words=[{"text": "there", "start": 1.0, "end": 1.2}])
        self.refiner = FakeSession([TurnResult('{"kind":"command","text":"Move the lamp there."}', False)])
        self.start()
        record = self.speak()
        self.assertEqual(record["stage"], "done", record["error"])
        self.assertIn("placement point (2.00, 0.00, 3.00)", self.editor.sent[0])

    def test_typed_command_does_not_request_a_gaze_view(self):
        self.start()
        self.bridge.requests.clear()
        self.service.say("Make a cube")
        self.assertFalse([r for r in self.bridge.requests if r["cmd"] == "gaze_view"])

    def test_ordinary_creation_with_it_needs_no_gaze_target(self):
        self.bridge.selected = []
        self.bridge.no_view = True
        self.stt = FakeStt(["Add a red cube and call it Bob"], words=[{"text": "it", "start": 1.0, "end": 1.2}])
        self.start()
        record = self.speak()
        self.assertEqual(record["stage"], "done", record["error"])
        self.assertTrue(self.editor.sent)

    def test_unresolved_this_or_it_is_refused_without_selection_or_gaze_target(self):
        self.bridge.selected = []
        self.bridge.no_view = True
        for heard, refined in (("Make this red", "Make this red."), ("Make it bigger", "Make it bigger.")):
            with self.subTest(heard=heard):
                self.stt = FakeStt([heard], words=[{"text": heard.split()[1], "start": 1.0, "end": 1.2}])
                self.refiner = FakeSession([TurnResult(json.dumps({"kind": "command", "text": refined}), False)])
                self.editor = FakeSession([TurnResult("Changed it.", False, ["set_color"])])
                self.editors_made = 0
                self.start()
                try:
                    record = self.speak()
                    self.assertEqual(record["stage"], "failed")
                    self.assertIn("Couldn't tell what you meant", record["error"])
                    self.assertFalse(self.editor.sent)
                finally:
                    self.service.stop()

    def test_it_for_a_new_object_is_not_mistaken_for_a_missing_focus(self):
        from gazevoice.voice.service import VoiceService
        record = {"focus": None, "prompt": "Make a cube and put it there."}
        self.assertFalse(VoiceService._needs_unavailable_object(record))

    def test_empty_here_leaves_existing_object_decision_to_editor(self):
        self.bridge.selected = []
        self.bridge.pick_reply = lambda points: [None] * len(points)
        self.stt = FakeStt(["Make this yellow here"], words=[{"text": "here", "start": 1.0, "end": 1.2}])
        self.start()
        record = self.speak()
        self.assertEqual(record["stage"], "done")
        self.assertIn("placement point", self.editor.sent[0])

    def test_empty_here_has_no_target_to_validate(self):
        self.bridge.selected = []
        self.bridge.pick_reply = lambda points: [None] * len(points)
        self.stt = FakeStt(["Make a sofa here"], words=[{"text": "here", "start": 1.0, "end": 1.2}])
        self.refiner = FakeSession([TurnResult('{"kind":"command","text":"Make a sofa here."}', False)])
        self.start()
        self.bridge.valid = False
        record = self.speak()
        self.assertEqual(record["stage"], "done")
        self.assertFalse([r for r in self.bridge.requests if r["cmd"] == "gaze_validate"])

    def test_empty_here_without_forward_intersection_lets_editor_decide(self):
        self.bridge.selected = []
        self.bridge.pick_reply = lambda points: [None] * len(points)
        self.stt = FakeStt(["Make a sofa here"], words=[{"text": "here", "start": 1.0, "end": 1.2}])
        original = self.bridge.request
        def no_plane(req, timeout=None):
            if req["cmd"] == "gaze_ground":
                self.bridge.requests.append(dict(req))
                return {"ok": False, "error": "no_forward_plane_intersection"}
            return original(req, timeout)
        self.bridge.request = no_plane
        self.start()
        record = self.speak()
        self.assertEqual(record["stage"], "done")
        self.assertEqual(record["gaze"]["misses"], [{"word": "here", "at": record["gaze"]["misses"][0]["at"]}])
        self.assertTrue(self.editor.sent)

    def test_empty_here_near_neighbor_keeps_empty_destination(self):
        self.bridge.selected = []
        self.bridge.pick_reply = lambda points: [None] + [EAGLE] * (len(points) - 1)
        self.stt = FakeStt(["Make a sofa here"], words=[{"text": "here", "start": 1.0, "end": 1.2}])
        self.refiner = FakeSession([TurnResult('{"kind":"command","text":"Make a sofa here."}', False)])
        self.start()
        record = self.speak()
        self.assertEqual(record["stage"], "done", record["error"])
        self.assertEqual(record["gaze"]["targets"], [])
        self.assertEqual(record["gaze"]["misses"][0]["point"], [2.0, 0.0, 3.0])

    def test_unpickable_surface_does_not_become_empty_destination(self):
        self.bridge.selected = []
        self.bridge.pick_reply = lambda points: [{"occluded": True, "name": "Unpickable surface"}] * len(points)
        self.stt = FakeStt(["Make a sofa here"], words=[{"text": "here", "start": 1.0, "end": 1.2}])
        self.start()
        record = self.speak()
        self.assertEqual(record["stage"], "done")
        self.assertFalse([r for r in self.bridge.requests if r["cmd"] == "gaze_ground"])
        self.assertTrue(self.editor.sent)

    def test_view_changed_during_refinement_keeps_resolved_destination(self):
        self.bridge.selected = []
        self.bridge.pick_reply = lambda points: [None] * len(points)
        self.stt = FakeStt(["Make a sofa here"], words=[{"text": "here", "start": 1.0, "end": 1.2}])
        self.refiner = FakeSession([TurnResult('{"kind":"command","text":"Make a sofa here."}', False)])
        original = self.refiner.send
        def change_view(text, **kwargs):
            self.bridge.view = "scene-session:2"
            return original(text, **kwargs)
        self.refiner.send = change_view
        self.start()
        record = self.speak()
        self.assertEqual(record["stage"], "done", record["error"])
        self.assertIn("placement point", self.editor.sent[0])

    def test_watch_only_records_target_and_leaves_selection_in_the_command(self):
        self.start("shadow")
        record = self.speak()
        self.assertEqual(record["gaze"]["targets"][0]["candidates"][0]["uid"], 116)
        self.assertNotIn("gaze", record["focus"])
        self.assertIn("selected Chair", self.editor.sent[0])

    def test_old_view_samples_are_discarded_before_grounding(self):
        self.start()
        self.bridge.view = "scene-session:2"
        record = self.speak()
        self.assertFalse(record["gaze"]["targets"])
        self.assertNotIn("gaze", record["focus"])
        self.assertIn("selected Chair", self.editor.sent[0])

    def test_deleted_object_after_refining_prevents_the_edit(self):
        self.start()
        self.bridge.valid = False
        record = self.speak()
        self.assertEqual(record["stage"], "failed")
        self.assertIn("gone", record["error"])
        self.assertFalse(self.editor.sent)
        self.assertFalse(self.bridge.pushed)

    def test_no_scene_view_uses_the_explicit_selection(self):
        self.start()
        self.bridge.no_view = True
        record = self.speak()
        self.assertEqual(record["stage"], "done")
        self.assertEqual(record["gaze"]["reason"], "no_viewport")
        self.assertNotIn("gaze", record["focus"])

    def test_camera_coordinates_use_unity_gui_screen_rect_without_blender_window_lookup(self):
        self.build(host="unity")
        view = self.service._view_area(self.bridge.request({"cmd": "gaze_view"}))
        self.assertEqual(view, Area(100, 80, 800, 600))
        self.assertIsNone(self.service._view_area({"ok": False}))

    def test_same_named_object_keeps_distinct_instance_id_in_prompt(self):
        self.bridge.pick_reply = lambda points: [{**EAGLE, "name": "Cube", "uid": 222}] * len(points)
        self.start()
        record = self.speak()
        self.assertEqual(record["gaze"]["targets"][0]["candidates"][0]["uid"], 222)
        self.assertIn("Unity target instance ID: 222", self.editor.sent[0])

    def test_poll_declares_mode_source_and_liveness_to_the_scene_indicator(self):
        self.start("shadow")
        self.service._poll_once(self.service._run, 0, self.bridge.boot)
        polls = [r for r in self.bridge.requests if r["cmd"] == "poll" and "gaze_mode" in r]
        self.assertTrue(polls)
        self.assertEqual((polls[-1]["gaze_mode"], polls[-1]["gaze_source"], polls[-1]["gaze_live"]),
                         ("shadow", "mouse", True))

    def test_missing_pointer_and_no_selection_reaches_editor(self):
        self.bridge.selected = []
        self.start()
        self.bridge.no_view = True
        record = self.speak()
        self.assertEqual(record["stage"], "done")
        self.assertTrue(self.editor.sent)

    def test_number_key_choice_is_scoped_to_current_view(self):
        from gazevoice.voice.service import _Choice
        self.start()
        self.service._ground_view = self.bridge.view
        choice = _Choice(["Chair", "Eagle"])
        self.service._choice = choice
        self.bridge.add("gaze_choice", number=2, viewport_id="other-view")
        self.service._poll_once(self.service._run, 0, self.bridge.boot)
        self.assertIsNone(choice.number)
        self.bridge.add("gaze_choice", number=2, viewport_id=self.bridge.view)
        self.service._poll_once(self.service._run, 0, self.bridge.boot)
        self.assertEqual(choice.number, 2)
        self.assertTrue(choice.answered.is_set())

    def test_watch_only_missing_view_does_not_change_voice_behavior(self):
        self.bridge.selected = []
        self.start("shadow")
        self.bridge.no_view = True
        record = self.speak()
        self.assertEqual(record["stage"], "done", record["error"])
        self.assertTrue(self.editor.sent)

    def test_unavailable_camera_view_without_selection_reaches_editor(self):
        self.bridge.selected = []
        self.start()
        self.service._placed = lambda *_: None
        record = self.speak()
        self.assertEqual(record["stage"], "done")
        self.assertTrue(self.editor.sent)


class _FakeCameraGaze:
    def __init__(self, screen=Area(0, 0, 1000, 800), radius=(0.05, 0.08)):
        from gazevoice.voice.gaze import GazeTrack
        self.screen = screen
        self.radius = radius
        self.track = GazeTrack()
        self.alive = True

    def start(self):
        self.alive = True

    def stop(self):
        self.alive = False


class UnityCamera2DGazeTest(VoiceTestBase):
    def setUp(self):
        super().setUp()
        self.bridge = UnityBridge()
        self.gaze = _FakeCameraGaze()
        self.stt = FakeStt(["make this red"], words=[{"text": "this", "start": 1.0, "end": 1.2}])
        self.refiner = FakeSession([TurnResult('{"kind":"command","title":"Change Eagle to red","text":"Change this object (Eagle, Unity target instance ID 116) to red."}', False)])
        self.editor = FakeSession([TurnResult("Made Eagle red.", False, ["execute_csharp"])])

    def feed_camera(self, u=0.5, v=0.475, count=10, start_t=1002.0):
        from gazevoice.voice.gaze import GazeSample
        for i in range(count):
            self.gaze.track.add(GazeSample(start_t + i * 0.05, u, v, 0.95))

    def test_camera_gaze_this_survives_viewport_revision_change_during_stt(self):
        self.bridge.selected = []
        self.bridge.view = "scene-session:1"
        self.build(host="unity", gaze_mode="on", gaze_source="camera").start()
        self.feed_camera()
        orig_transcribe = self.stt.transcribe

        def bump_view(*args, **kwargs):
            # Simulate SceneView repaint/revision bump while STT runs (the real 20261230-140055-1 bug)
            self.bridge.view = "scene-session:2"
            return orig_transcribe(*args, **kwargs)

        self.stt.transcribe = bump_view
        record = self.speak()
        self.assertEqual(record["stage"], "done", record["error"])
        self.assertEqual(record["gaze"]["status"], "resolved")
        self.assertEqual(record["gaze"]["viewport_id"], "scene-session:2")
        self.assertEqual(record["gaze"]["targets"][0]["candidates"][0]["uid"], 116)
        self.assertIn("Unity target instance ID: 116", self.editor.sent[0])

    def test_camera_gaze_retries_pick_once_on_stale_viewport(self):
        self.bridge.selected = []
        self.bridge.view = "scene-session:10"
        self.build(host="unity", gaze_mode="on", gaze_source="camera").start()
        self.feed_camera()
        orig_request = self.bridge.request
        first_pick = {"done": False}

        def flaky_pick(req, timeout=None):
            if req["cmd"] == "gaze_pick" and not first_pick["done"]:
                first_pick["done"] = True
                self.bridge.view = "scene-session:11"
                return {"ok": False, "error": "stale_viewport"}
            return orig_request(req, timeout)

        self.bridge.request = flaky_pick
        record = self.speak()
        self.assertEqual(record["stage"], "done", record["error"])
        self.assertTrue(first_pick["done"])
        self.assertEqual(record["gaze"]["viewport_id"], "scene-session:11")
        self.assertEqual(record["gaze"]["targets"][0]["candidates"][0]["uid"], 116)

    def test_camera_gaze_two_pointing_words_resolve_both_targets(self):
        self.bridge.selected = []
        self.bridge.view = "scene-session:5"
        self.stt = FakeStt(
            ["move this to that"],
            words=[{"text": "this", "start": 0.4, "end": 0.6}, {"text": "that", "start": 1.8, "end": 2.0}],
        )
        self.refiner = FakeSession([TurnResult(
            '{"kind":"command","title":"Move Eagle to Perch","text":"Move this (Eagle) to that (Perch)."}', False
        )])
        self.build(host="unity", gaze_mode="on", gaze_source="camera").start()
        # clip_start = 1002.0 - 0.35 = 1001.65 -> "this" window [1001.45, 1002.45], "that" window [1002.85, 1003.85]
        self.feed_camera(u=0.3, v=0.475, count=12, start_t=1001.55)
        self.feed_camera(u=0.7, v=0.475, count=12, start_t=1002.95)
        self.bridge.pick_reply = lambda pts: ([EAGLE] if pts[0][0] < 0.5 else [PERCH]) * len(pts)
        record = self.speak(down=1002.0, up=1004.0)
        self.assertEqual(record["stage"], "done", record["error"])
        names = [t["candidates"][0]["name"] for t in record["gaze"]["targets"]]
        self.assertEqual(names, ["Eagle", "Perch"])

    def test_enriched_gaze_piece_flows_to_both_refiner_and_editor(self):
        self.bridge.selected = []
        self.bridge.view = "scene-session:7"
        orig_request = self.bridge.request

        def rich_piece(req, timeout=None):
            if req["cmd"] == "gaze_piece":
                return {
                    "ok": True,
                    "part": None,
                    "object_id": 116,
                    "scope": "object",
                    "object": "Practice_Bowl",
                    "object_uid": 100,
                    "path": "W0_WarmUp/Practice_Bowl/default",
                    "material": "Ceramic_Glaze",
                }
            return orig_request(req, timeout)

        self.bridge.request = rich_piece
        self.build(host="unity", gaze_mode="on", gaze_source="camera").start()
        self.feed_camera()
        record = self.speak()
        self.assertEqual(record["stage"], "done", record["error"])
        refiner_gaze = json.loads(self.refiner.sent[0])["gaze"]
        for text in (refiner_gaze, self.editor.sent[0]):
            self.assertIn("Practice_Bowl", text)
            self.assertIn("object's instance ID 100", text)
            self.assertIn("W0_WarmUp/Practice_Bowl/default", text)
            self.assertIn("material Ceramic_Glaze", text)


class UnityHeadGazeTest(VoiceTestBase):
    """Unity 2D desktop Z-axis head gaze reuses continuous cast samples like VR with no webcam or overlay."""

    def setUp(self):
        super().setUp()
        self.bridge = UnityBridge()
        self.cast_samples = []
        self.ground_reply = {"ok": True, "point": [1.5, 0.0, 2.5], "plane": "y=0"}
        orig = self.bridge.request

        def handle(req, timeout=None):
            if req["cmd"] == "gaze_cast":
                self.bridge.requests.append(dict(req))
                self.bridge.calls.append("gaze_cast")
                return {
                    "ok": True,
                    "playing": False,
                    "samples": [s for s in self.cast_samples if req["t0"] <= s["t"] <= req["t1"]],
                }
            if req["cmd"] == "gaze_ground" and req.get("viewport_id") is None:
                self.bridge.requests.append(dict(req))
                self.bridge.calls.append("gaze_ground")
                return dict(self.ground_reply)
            return orig(req, timeout)

        self.bridge.request = handle
        self.stt = FakeStt(["make this red"], words=[{"text": "this", "start": 0.4, "end": 0.6}])
        self.refiner = FakeSession([TurnResult('{"kind":"command","text":"Make this red."}', False)])
        self.editor = FakeSession([TurnResult("Made it red.", False, ["set_color"])])

    @staticmethod
    def _samples(uid, name, point, normal=(0.0, 0.0, 1.0), start=1001.0, end=1004.0, **extra):
        out, t = [], start
        while t <= end:
            out.append({
                "t": round(t, 4),
                "uid": uid,
                "name": name,
                "parent": None,
                "point": list(point) if uid is not None else None,
                "normal": list(normal) if uid is not None else None,
                "eyes": False,
                **extra,
            })
            t += 1.0 / 30.0
        return out

    def start(self, mode="on"):
        self.gaze = None
        self.build(host="unity", vr=False, gaze_mode=mode, gaze_source="head").start()

    def test_this_resolves_via_gaze_cast_with_center_source_and_piece_metadata(self):
        self.bridge.selected = []
        self.cast_samples = self._samples(
            116, "Practice_Bowl", (1.0, 0.5, 2.0),
            root="TableSet", root_uid=100, path="W0_WarmUp/TableSet/Practice_Bowl", material="Ceramic",
        )
        self.start()
        record = self.speak()
        self.assertEqual(record["stage"], "done", record["error"])
        self.assertEqual(record["gaze"]["host"], "unity")
        self.assertEqual(record["gaze"]["source"], "center")
        self.assertEqual(record["gaze"]["targets"][0]["candidates"][0]["uid"], 116)
        self.assertIn("gaze_cast", self.bridge.calls)
        self.assertTrue([r for r in self.bridge.requests if r["cmd"] == "gaze_validate"])
        for skipped in ("vr_gaze", "gaze_pick", "gaze_view"):
            self.assertNotIn(skipped, self.bridge.calls)
        self.assertIn("Unity camera Z-axis center gaze", self.editor.sent[0])
        self.assertIn("TableSet", self.editor.sent[0])
        self.assertIn("material Ceramic", self.editor.sent[0])

    def test_here_on_floor_resolves_as_surface_placement_point(self):
        self.bridge.selected = []
        self.cast_samples = self._samples(7, "Floor", (2.0, 0.0, 4.0), normal=(0.0, 1.0, 0.0))
        self.stt = FakeStt(["make a lamp here"], words=[{"text": "here", "start": 0.9, "end": 1.1}])
        self.refiner = FakeSession([TurnResult('{"kind":"command","text":"Make a lamp here."}', False)])
        self.start()
        record = self.speak()
        self.assertEqual(record["stage"], "done", record["error"])
        miss = record["gaze"]["misses"][0]
        self.assertEqual(miss["plane"], "surface")
        self.assertEqual(miss["on"], "Floor")
        self.assertEqual(miss["point"], [2.0, 0.0, 4.0])
        self.assertIn("placement point (2.00, 0.00, 4.00) on Floor", self.editor.sent[0])

    def test_here_in_empty_space_falls_back_to_center_gaze_ground(self):
        self.bridge.selected = []
        self.cast_samples = self._samples(None, None, (0.0, 0.0, 0.0))
        self.stt = FakeStt(["put a chair here"], words=[{"text": "here", "start": 0.9, "end": 1.1}])
        self.refiner = FakeSession([TurnResult('{"kind":"command","text":"Put a chair here."}', False)])
        self.start()
        record = self.speak()
        self.assertEqual(record["stage"], "done", record["error"])
        self.assertEqual(record["gaze"]["status"], "resolved")
        self.assertEqual(record["gaze"]["misses"][0]["point"], [1.5, 0.0, 2.5])
        ground_reqs = [r for r in self.bridge.requests if r["cmd"] == "gaze_ground"]
        self.assertEqual(len(ground_reqs), 1)
        self.assertEqual(ground_reqs[0]["point"], [0.5, 0.5])
        self.assertIn("placement point (1.50, 0.00, 2.50)", self.editor.sent[0])

    def test_poll_reports_live_head_gaze_without_desktop_overlay_and_toggles_mode(self):
        from .test_voice_service import wait_for
        self.start("on")
        self.assertTrue(self.service.snapshot()["gaze"]["live"])
        wait_for(lambda: self.bridge.polls)
        poll = self.bridge.polls[-1]
        self.assertTrue(poll["gaze_live"])
        self.assertEqual(poll["gaze_source"], "head")
        self.assertFalse(poll["desktop_overlay"])

        self.assertTrue(self.service.set_gaze_mode("off"))
        self.assertFalse(self.service.snapshot()["gaze"]["live"])
        self.assertTrue(self.service.set_gaze_mode("on"))
        self.assertTrue(self.service.snapshot()["gaze"]["live"])
