using System;
using System.Collections.Generic;
using System.Reflection;
using Newtonsoft.Json.Linq;
using UnityEditor;
using UnityEngine;

// SceneView (Edit mode) and desktop GameView (non-VR Play mode) coordinate conversion,
// triangle-accurate picking, liquid-glass gaze focus reticle, and live 3D focus highlight.
// All calls run on the Unity Editor main thread.
internal static class GazeVoiceGaze
{
    sealed class Job
    {
        public JObject Request;
        public Action<object> Reply;
        public double Deadline;
    }

    sealed class Geometry
    {
        public GameObject Object;
        public Bounds Bounds;
        public Matrix4x4 Matrix;
        public Renderer Renderer;
        public Collider Collider;
        public bool Loaded;
        public Vector3[] Vertices;
        public int[] Triangles;
    }

    static readonly Queue<Job> Jobs = new Queue<Job>();
    static readonly string Session = Guid.NewGuid().ToString("N");
    static SceneView view;
    static Rect content, desktop;
    static Matrix4x4 cameraMatrix, projection;
    static int revision;
    static string mode = "off", source = "mouse";
    static bool live, desktopOverlay;
    static Vector2? pointer, marker, smoothUV;
    static double pointerAt, markerAt, sampledAt, lastPaint, lastHoverPick, lastFrameAt;
    static float lockBlend;
    static JArray marks = new JArray();
    static List<Geometry> geometry;

    // Head/center Z-axis cast buffer (mirrors GazeVoiceVR.cs using UTC epoch seconds to match Python time.time())
    const double CastSampleSeconds = 1.0 / 30.0;
    const double CastKeepSeconds = 120.0;
    const int CastMaxReply = 3000;
    const double CastGeometrySeconds = 1.0;

    struct CastSample
    {
        public double T;
        public bool Hit;
        public long Id, RootId;
        public string Name, Parent, Path, Root, Material;
        public int Submesh, Submeshes;
        public Vector3 Point, Normal;
    }

    static readonly List<CastSample> CastSamples = new List<CastSample>();
    static readonly Dictionary<Mesh, int[]> SubmeshEndsOf = new Dictionary<Mesh, int[]>();
    static List<Geometry> castGeometry;
    static double lastCastSample, castGeometryAt = double.NegativeInfinity;

    // Live hover state (works identically for Camera gaze and Mouse gaze)
    static GameObject hoverObject;
    static string hoverName = "";
    static Vector3 hoverPoint;
    static Vector3 hoverNormal = Vector3.up;
    static bool hoverHasPoint;
    static Bounds hoverBounds;
    static bool hoverHasBounds;

    // Procedural liquid-glass UI assets (Edit mode IMGUI)
    static Texture2D liquidIdleTex, liquidListenTex, rippleTex, pillTex;
    static GUIStyle pillStyle, pillSubStyle, markTitleStyle, markItemStyle;

    // Play-mode desktop overlay (non-VR GameView: HideAndDontSave GameObjects, zero MonoBehaviour needed)
    static GameObject playRoot, playReticle, playRipple, playRing, playLabel, playLabelBack;
    static TextMesh playLabelText;
    static MeshRenderer playReticleRenderer, playRippleRenderer, playRingRenderer;
    static Material playReticleIdleMat, playReticleListenMat, playRippleMat, playRingMat, playLabelBackMat;
    static readonly List<Material> PlayMaterials = new List<Material>();
    static bool playViewActive;
    static Rect playScreenRect;
    static Matrix4x4 playCamMatrix, playProjMatrix;
    static string playLabelShown = "";
    static bool playStraysSwept;

    // Cached reflection for Play-mode desktop GameView & optional InputSystem mouse
    static readonly Type GameViewType = Type.GetType("UnityEditor.GameView,UnityEditor");
    static bool inputReflectChecked;
    static PropertyInfo mouseCurrentProp;
    static PropertyInfo mousePositionProp;
    static MethodInfo readValueMethod;

    static string Token => Session + ":" + revision;
    static double Now => EditorApplication.timeSinceStartup;
    static double UnixNow => DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000.0;

    internal static void Initialize()
    {
        SceneView.duringSceneGui += OnGUI;
        EditorApplication.hierarchyChanged += () => { castGeometry = null; Invalidate(false); };
        EditorApplication.playModeStateChanged += OnPlayModeChanged;
        AssemblyReloadEvents.beforeAssemblyReload += DestroyResources;
        EditorApplication.focusChanged += focused =>
        {
            // Keep camera gaze alive regardless of OS focus; only clear stale mouse if pointer left SceneView.
            if (!focused && source == "mouse" && EditorWindow.mouseOverWindow != view)
            {
                pointer = null;
                ClearHover();
                Repaint();
            }
        };
    }

    static void OnPlayModeChanged(PlayModeStateChange change)
    {
        if (change == PlayModeStateChange.EnteredPlayMode || change == PlayModeStateChange.EnteredEditMode)
            SweepPlayStrays();
        if (change == PlayModeStateChange.ExitingPlayMode || change == PlayModeStateChange.EnteredEditMode)
        {
            HidePlayOverlay(true);
            playViewActive = false;
            CastSamples.Clear();
            castGeometry = null;
            castGeometryAt = double.NegativeInfinity;
            SubmeshEndsOf.Clear();
            Invalidate(true);
        }
    }

    static void ClearHover()
    {
        hoverObject = null;
        hoverName = "";
        hoverHasPoint = false;
        hoverHasBounds = false;
    }

    static void Invalidate(bool viewportChanged = true)
    {
        if (viewportChanged)
        {
            revision++;
            pointer = null;
            marks.Clear();
        }
        Repaint();
    }

    internal static void Clear()
    {
        mode = "off";
        live = false;
        desktopOverlay = false;
        pointer = marker = smoothUV = null;
        marks.Clear();
        CastSamples.Clear();
        castGeometry = null;
        castGeometryAt = double.NegativeInfinity;
        SubmeshEndsOf.Clear();
        ClearHover();
        lockBlend = 0f;
        Invalidate();
        DestroyResources();
        while (Jobs.Count > 0) Jobs.Dequeue().Reply(new { ok = false, error = "gaze_stopped" });
    }

    static void DestroyResources()
    {
        HidePlayOverlay(true);
        DestroyObj(ref liquidIdleTex);
        DestroyObj(ref liquidListenTex);
        DestroyObj(ref rippleTex);
        DestroyObj(ref pillTex);
        pillStyle = pillSubStyle = markTitleStyle = markItemStyle = null;
    }

    static void DestroyObj<T>(ref T obj) where T : UnityEngine.Object
    {
        if (obj != null) UnityEngine.Object.DestroyImmediate(obj);
        obj = null;
    }

    internal static void Tick()
    {
        if (!playStraysSwept) { playStraysSwept = true; SweepPlayStrays(); }
        while (Jobs.Count > 0 && Jobs.Peek().Deadline < Now)
            Jobs.Dequeue().Reply(new { ok = false, error = "no_scene_view" });

        if (!GazeVoiceBridge.VoiceIsOn && (live || pointer.HasValue || marker.HasValue || marks.Count > 0 || playRoot != null))
        {
            live = false;
            CastSamples.Clear();
            HidePlayOverlay(false);
            Invalidate(false);
        }

        if (pointer.HasValue && !EditorApplication.isPlaying && (Now - pointerAt > 0.6 || EditorWindow.mouseOverWindow != view))
        {
            pointer = null;
            if (source == "mouse") ClearHover();
            Repaint();
        }
        if (marker.HasValue && Now - markerAt > 1.5)
        {
            marker = null;
            if (source == "camera") ClearHover();
            Repaint();
        }

        bool desktopPlay = EditorApplication.isPlaying && !GazeVoiceBridge.VoiceInVr;
        if (desktopPlay)
        {
            TickDesktopPlayMode();
            return;
        }
        if (playRoot != null) HidePlayOverlay(false);
        playViewActive = false;

        // Wake up SceneView even before the user moves the mouse over Unity so camera/head gaze initializes immediately.
        var targetView = view != null ? view : ActiveSceneView();
        if (targetView != null && GazeVoiceBridge.VoiceIsOn && live && mode != "off")
        {
            if (source == "head" && targetView.camera != null && UnixNow - lastCastSample >= CastSampleSeconds)
            {
                lastCastSample = UnixNow;
                SampleHeadCast(targetView.camera);
            }
            if (Now - lastPaint > 0.033)
            {
                lastPaint = Now;
                targetView.Repaint();
            }
        }
    }

    internal static void Poll(JObject request)
    {
        var nextMode = request.Value<string>("gaze_mode") ?? "off";
        var nextSource = request.Value<string>("gaze_source") ?? "mouse";
        var nextLive = request.Value<bool?>("gaze_live") ?? false;
        desktopOverlay = request.Value<bool?>("desktop_overlay") ?? false;
        if (nextMode != mode || nextSource != source || nextLive != live) Invalidate();
        mode = nextMode; source = nextSource; live = nextLive;
        if (mode == "off" || !live)
        {
            CastSamples.Clear();
            marker = smoothUV = null;
            ClearHover();
            lockBlend = 0f;
            HidePlayOverlay(false);
        }
        if (!request.ContainsKey("marker") && marker.HasValue && nextLive && nextSource == "camera") markerAt = Now;
        if (request.ContainsKey("marker"))
        {
            marker = UnitPoint(request["marker"]);
            markerAt = Now;
            Repaint();
        }
    }

    static SceneView ActiveSceneView()
    {
        if (SceneView.lastActiveSceneView != null) return SceneView.lastActiveSceneView;
        var views = SceneView.sceneViews;
        if (views != null)
        {
            for (int i = 0; i < views.Count; i++)
                if (views[i] is SceneView sv && sv != null) return sv;
        }
        return null;
    }

    internal static void Request(JObject request, Action<object> reply)
    {
        string cmd = request.Value<string>("cmd");
        if (cmd == "gaze_validate")
        {
            reply(Validate(request));
            return;
        }
        if (cmd == "gaze_cast")
        {
            double now = UnixNow;
            reply(CastReply(request.Value<double?>("t0") ?? now - 5.0, request.Value<double?>("t1") ?? now));
            return;
        }
        // Clearing an overlay does not need a live SceneView or a viewport token.
        if (cmd == "gaze_show" && request["marks"] is JArray empty && empty.Count == 0)
        {
            marks.Clear();
            marker = null;
            Repaint();
            reply(new { ok = true });
            return;
        }
        bool desktopPlay = EditorApplication.isPlaying && !GazeVoiceBridge.VoiceInVr;
        if (cmd == "gaze_view")
        {
            if (desktopPlay)
            {
                if (TryUpdatePlayCamera(out var cam)) reply(PlayViewReply());
                else reply(new { ok = false, error = "no_scene_view" });
                return;
            }
            if (view != null && content.width > 0 && content.height > 0)
            {
                reply(ViewReply());
                return;
            }
            // SceneView exists but hasn't painted once yet: queue and trigger repaint instead of failing immediately.
            var active = ActiveSceneView();
            if (active == null) { reply(new { ok = false, error = "no_scene_view" }); return; }
            if (Jobs.Count >= 16) { reply(new { ok = false, error = "gaze_busy" }); return; }
            Jobs.Enqueue(new Job { Request = request, Reply = reply, Deadline = Now + 1.5 });
            active.Repaint();
            return;
        }
        if (Jobs.Count >= 16) { reply(new { ok = false, error = "gaze_busy" }); return; }
        Jobs.Enqueue(new Job { Request = request, Reply = reply, Deadline = Now + 1.5 });
        if (!desktopPlay)
        {
            var current = ActiveSceneView();
            if (current != null) current.Repaint();
        }
    }

    static void Repaint()
    {
        var target = view != null ? view : SceneView.lastActiveSceneView;
        if (target != null) target.Repaint();
    }

    internal static bool TryChoose(Event ev)
    {
        if (ev.type != EventType.KeyDown || marks.Count == 0 || EditorGUIUtility.editingTextField) return false;
        int number = ChoiceNumber(ev);
        if (number < 1 || number > marks.Count) return false;
        GazeVoiceBridge.PushChoice(number, Token);
        ev.Use();
        return true;
    }

    internal static int ChoiceNumber(Event ev)
    {
        if (ev.keyCode >= KeyCode.Alpha1 && ev.keyCode <= KeyCode.Alpha3)
            return (int)ev.keyCode - (int)KeyCode.Alpha1 + 1;
        if (ev.keyCode >= KeyCode.Keypad1 && ev.keyCode <= KeyCode.Keypad3)
            return (int)ev.keyCode - (int)KeyCode.Keypad1 + 1;
        return ev.character >= '1' && ev.character <= '3' ? ev.character - '0' : 0;
    }

    static Vector2? UnitPoint(JToken token)
    {
        if (!(token is JArray a) || a.Count != 2) return null;
        for (int i = 0; i < 2; i++)
        {
            if (a[i].Type != JTokenType.Float && a[i].Type != JTokenType.Integer) return null;
            double n = a[i].Value<double>();
            if (double.IsNaN(n) || double.IsInfinity(n) || n < 0 || n > 1) return null;
        }
        return new Vector2(a[0].Value<float>(), a[1].Value<float>());
    }

    static Vector2 Local(Vector2 uv) => new Vector2(content.x + uv.x * content.width, content.y + uv.y * content.height);
    static Vector2 UV(Vector2 local) => new Vector2((local.x - content.x) / content.width, (local.y - content.y) / content.height);

    static bool Near(Rect a, Rect b) => (a.position - b.position).sqrMagnitude < .25f && (a.size - b.size).sqrMagnitude < .25f;

    static bool Near(Matrix4x4 a, Matrix4x4 b)
    {
        for (int i = 0; i < 16; i++) if (Mathf.Abs(a[i] - b[i]) > 0.001f) return false;
        return true;
    }

    // --- Edit-mode SceneView hook ----------------------------------------------------------------

    static void OnGUI(SceneView current)
    {
        if (current != SceneView.lastActiveSceneView || current.camera == null) return;
        if (EditorApplication.isPlaying && !GazeVoiceBridge.VoiceInVr) return;
        var camera = current.camera;
        // Project actual camera corners into GUI space; this excludes toolbars and respects Retina scaling.
        float depth = camera.nearClipPlane + 1f;
        var a = HandleUtility.WorldToGUIPoint(camera.ViewportToWorldPoint(new Vector3(0, 1, depth)));
        var b = HandleUtility.WorldToGUIPoint(camera.ViewportToWorldPoint(new Vector3(1, 0, depth)));
        var rect = Rect.MinMaxRect(a.x, a.y, b.x, b.y);
        if (rect.width <= 0 || rect.height <= 0) return;
        var screen = GUIUtility.GUIToScreenPoint(rect.position);
        var screenRect = new Rect(screen, rect.size);
        var ev = Event.current;
        if ((ev.type == EventType.Layout || view != current) &&
            (view != current || !Near(rect, content) || !Near(screenRect, desktop) ||
             !Near(cameraMatrix, camera.worldToCameraMatrix) || !Near(projection, camera.projectionMatrix)))
        {
            view = current; content = rect; desktop = screenRect;
            cameraMatrix = camera.worldToCameraMatrix; projection = camera.projectionMatrix;
            Invalidate();
        }
        TryChoose(ev);

        // Allow mouse hover tracking even if the browser dashboard briefly holds OS window focus.
        if (GazeVoiceBridge.VoiceIsOn && EditorWindow.mouseOverWindow == current
            && content.Contains(ev.mousePosition) && ev.type != EventType.MouseLeaveWindow
            && live && mode != "off" && source == "mouse")
        {
            pointer = UV(ev.mousePosition); pointerAt = Now;
            if (Now - sampledAt >= 0.04)
            {
                sampledAt = Now;
                GazeVoiceBridge.PushPointer(pointer.Value.x, pointer.Value.y, Token);
            }
        }
        else if (source == "mouse" && ev.type == EventType.MouseLeaveWindow)
        {
            pointer = null;
            ClearHover();
        }

        // CPU picking avoids nested GPU selection contexts during UI Toolkit repaint/layout.
        if (ev.type == EventType.Layout)
        {
            geometry = null;
            while (Jobs.Count > 0)
            {
                var job = Jobs.Dequeue();
                try { job.Reply(job.Deadline < Now ? new { ok = false, error = "gaze_timeout" } : Handle(job.Request, null)); }
                catch (Exception ex) { job.Reply(new { ok = false, error = ex.Message }); }
            }
            if (source == "head")
            {
                if (GazeVoiceBridge.VoiceIsOn && live && mode != "off" && UnixNow - lastCastSample >= CastSampleSeconds)
                {
                    lastCastSample = UnixNow;
                    SampleHeadCast(camera);
                }
            }
            else
            {
                Vector2? activeUV = source == "mouse" ? pointer : marker;
                if (GazeVoiceBridge.VoiceIsOn && live && mode != "off" && activeUV.HasValue && Now - lastHoverPick >= 0.05)
                {
                    lastHoverPick = Now;
                    UpdateHover(SceneRay(activeUV.Value), camera);
                }
                else if (!activeUV.HasValue)
                {
                    ClearHover();
                }
            }
            geometry = null;
        }

        if (ev.type == EventType.Repaint && GazeVoiceBridge.VoiceIsOn && live && mode != "off")
        {
            DrawSceneFocus3D();
            DrawSceneReticleGUI();
        }
    }

    static Ray SceneRay(Vector2 uv) => HandleUtility.GUIPointToWorldRay(Local(uv));
    static Ray PlayRay(Camera cam, Vector2 uv) => cam.ViewportPointToRay(new Vector3(uv.x, 1f - uv.y, 0f));

    // --- Play-mode desktop GameView support (non-VR) ---------------------------------------------

    static bool TryUpdatePlayCamera(out Camera cam)
    {
        cam = Camera.main;
        if (cam == null || !cam.isActiveAndEnabled) return false;
        var win = FindGameViewWindow();
        Rect sr = win != null
            ? new Rect(win.position.x, win.position.y + 22f, Mathf.Max(1f, win.position.width), Mathf.Max(1f, win.position.height - 22f))
            : new Rect(0f, 0f, Mathf.Max(1f, cam.pixelWidth), Mathf.Max(1f, cam.pixelHeight));
        if (!playViewActive || !Near(sr, playScreenRect) || !Near(playCamMatrix, cam.worldToCameraMatrix) || !Near(playProjMatrix, cam.projectionMatrix))
        {
            playViewActive = true;
            playScreenRect = sr;
            playCamMatrix = cam.worldToCameraMatrix;
            playProjMatrix = cam.projectionMatrix;
            revision++;
        }
        return true;
    }

    static EditorWindow FindGameViewWindow()
    {
        if (GameViewType == null) return null;
        var all = Resources.FindObjectsOfTypeAll(GameViewType);
        return all != null && all.Length > 0 ? all[0] as EditorWindow : null;
    }

    static bool TryReadPlayMouseUV(Camera cam, out Vector2 uv)
    {
        uv = default;
        if (cam == null || cam.pixelWidth <= 0 || cam.pixelHeight <= 0) return false;
        Vector2 px;
        if (!TryReadInputMousePixels(out px)) return false;
        float u = (px.x - cam.pixelRect.x) / cam.pixelRect.width;
        float v = 1f - (px.y - cam.pixelRect.y) / cam.pixelRect.height;
        if (float.IsNaN(u) || float.IsNaN(v) || u < 0f || u > 1f || v < 0f || v > 1f) return false;
        uv = new Vector2(u, v);
        return true;
    }

    static bool TryReadInputMousePixels(out Vector2 px)
    {
        px = default;
        if (!inputReflectChecked)
        {
            inputReflectChecked = true;
            try
            {
                var mouseType = Type.GetType("UnityEngine.InputSystem.Mouse, Unity.InputSystem");
                if (mouseType != null)
                {
                    mouseCurrentProp = mouseType.GetProperty("current", BindingFlags.Public | BindingFlags.Static);
                    mousePositionProp = mouseType.GetProperty("position", BindingFlags.Public | BindingFlags.Instance);
                    if (mousePositionProp != null)
                        readValueMethod = mousePositionProp.PropertyType.GetMethod("ReadValue", Type.EmptyTypes);
                }
            }
            catch { }
        }
        if (mouseCurrentProp != null && mousePositionProp != null && readValueMethod != null)
        {
            try
            {
                var mouse = mouseCurrentProp.GetValue(null);
                if (mouse != null)
                {
                    var posCtrl = mousePositionProp.GetValue(mouse);
                    if (posCtrl != null && readValueMethod.Invoke(posCtrl, null) is Vector2 v)
                    {
                        px = v;
                        return true;
                    }
                }
            }
            catch { }
        }
        try
        {
            var m = Input.mousePosition;
            px = new Vector2(m.x, m.y);
            return true;
        }
        catch { return false; }
    }

    static void TickDesktopPlayMode()
    {
        if (!TryUpdatePlayCamera(out var cam))
        {
            HidePlayOverlay(false);
            return;
        }

        if (GazeVoiceBridge.VoiceIsOn && live && mode != "off" && source == "mouse")
        {
            if (TryReadPlayMouseUV(cam, out var uv))
            {
                pointer = uv;
                pointerAt = Now;
                if (Now - sampledAt >= 0.04)
                {
                    sampledAt = Now;
                    GazeVoiceBridge.PushPointer(uv.x, uv.y, Token);
                }
            }
        }

        // Answer bridge gaze queries using Camera.main during desktop Play mode.
        if (Jobs.Count > 0)
        {
            geometry = null;
            while (Jobs.Count > 0)
            {
                var job = Jobs.Dequeue();
                try { job.Reply(job.Deadline < Now ? new { ok = false, error = "gaze_timeout" } : Handle(job.Request, cam)); }
                catch (Exception ex) { job.Reply(new { ok = false, error = ex.Message }); }
            }
            geometry = null;
        }

        if (!GazeVoiceBridge.VoiceIsOn || !live || mode == "off")
        {
            HidePlayOverlay(false);
            return;
        }

        if (source == "head")
        {
            if (UnixNow - lastCastSample >= CastSampleSeconds)
            {
                lastCastSample = UnixNow;
                SampleHeadCast(cam);
            }
            UpdatePlayOverlay(cam, new Vector2(0.5f, 0.5f));
            return;
        }

        Vector2? activeUV = source == "mouse" ? pointer : marker;
        if (!activeUV.HasValue)
        {
            HidePlayOverlay(false);
            ClearHover();
            return;
        }

        if (Now - lastHoverPick >= 0.05)
        {
            lastHoverPick = Now;
            geometry = null;
            UpdateHover(PlayRay(cam, activeUV.Value), cam);
            geometry = null;
        }

        UpdatePlayOverlay(cam, activeUV.Value);
    }

    // --- Bridge command handling -----------------------------------------------------------------

    static object ViewReply() => new { ok = true, viewport_id = Token,
        width = content.width, height = content.height,
        screen_area = new { left = desktop.x, top = desktop.y, width = desktop.width, height = desktop.height } };

    static object PlayViewReply() => new { ok = true, viewport_id = Token,
        width = playScreenRect.width, height = playScreenRect.height,
        screen_area = new { left = playScreenRect.x, top = playScreenRect.y, width = playScreenRect.width, height = playScreenRect.height } };

    static object Validate(JObject request)
    {
        if (!(request["uids"] is JArray ids) || ids.Count > 16)
            return new { ok = false, error = "invalid_ids" };
        foreach (var id in ids)
        {
            var go = GazeVoiceBridge.ObjectWithId(id.Value<long>()) as GameObject;
            if (go == null || !go.scene.IsValid() || !go.activeInHierarchy)
                return new { ok = false, error = "object_gone" };
        }
        return new { ok = true };
    }

    static object Handle(JObject request, Camera playCam)
    {
        string cmd = request.Value<string>("cmd");
        string expected = request.Value<string>("viewport_id");
        bool allowDrift = request.Value<bool?>("allow_revision_drift") ?? false;
        bool tokenOk = expected == null || expected == Token || (allowDrift && expected.StartsWith(Session + ":", StringComparison.Ordinal));
        if (!tokenOk) return new { ok = false, error = "stale_viewport" };
        if (cmd == "gaze_view") return playCam != null ? PlayViewReply() : ViewReply();
        if (cmd == "gaze_status") return new { ok = true, viewport_id = Token, mode, source, live,
            indicator = source == "head" ? ((live && mode != "off") ? new[] { 0.5f, 0.5f } : null)
                : source == "mouse" ? (pointer.HasValue ? new[] { pointer.Value.x, pointer.Value.y } : null)
                : (marker.HasValue ? new[] { marker.Value.x, marker.Value.y } : null),
            hover_name = hoverName, marks = marks.Count };
        if (expected == null && !(cmd == "gaze_ground" && source == "head"))
            return new { ok = false, error = "viewport_id_required" };
        if (cmd == "gaze_pick")
        {
            if (!(request["points"] is JArray points) || points.Count == 0 || points.Count > 64)
                return new { ok = false, error = "invalid_points" };
            var hits = new List<object>();
            var cam = playCam != null ? playCam : (view != null ? view.camera : null);
            foreach (var point in points)
            {
                var uv = UnitPoint(point);
                if (!uv.HasValue) return new { ok = false, error = "invalid_point" };
                var ray = playCam != null ? PlayRay(playCam, uv.Value) : SceneRay(uv.Value);
                hits.Add(PickRay(ray, cam));
            }
            return new { ok = true, viewport_id = Token, hits };
        }
        if (cmd == "gaze_ground")
        {
            var uv = UnitPoint(request["point"]);
            if (!uv.HasValue) return new { ok = false, error = "invalid_point" };
            Ray ray;
            if (source == "head")
            {
                var cam = playCam != null ? playCam : (view != null ? view.camera : (ActiveSceneView() != null ? ActiveSceneView().camera : null));
                if (cam == null) return new { ok = false, error = "no_scene_view" };
                ray = new Ray(cam.transform.position, cam.transform.forward);
            }
            else
            {
                ray = playCam != null ? PlayRay(playCam, uv.Value) : SceneRay(uv.Value);
            }
            var plane = new Plane(Vector3.up, Vector3.zero);
            if (!plane.Raycast(ray, out float distance) || distance <= 0.000001f || distance > 10000f)
                return new { ok = false, error = "no_forward_plane_intersection" };
            var point = ray.GetPoint(distance);
            return new { ok = true, viewport_id = Token, point = new[] { point.x, point.y, point.z }, plane = "y=0" };
        }
        if (cmd == "gaze_validate") return Validate(request);
        if (cmd == "gaze_piece")
        {
            var id = request.Value<long?>("uid");
            var go = id.HasValue ? GazeVoiceBridge.ObjectWithId(id.Value) as GameObject : null;
            if (go == null) return new { ok = false, error = "object_gone" };
            var info = new Dictionary<string, object>
            {
                ["ok"] = true,
                ["part"] = null,
                ["object_id"] = id.Value,
                ["scope"] = "object",
                ["path"] = HierarchyPath(go),
            };
            var parent = SemanticParent(go);
            if (parent != null)
            {
                info["object"] = parent.name;
                info["object_uid"] = GazeVoiceBridge.IdOf(parent);
            }
            var renderer = go.GetComponent<Renderer>();
            var materials = renderer != null ? renderer.sharedMaterials : null;
            if (materials != null && materials.Length > 0 && materials[0] != null)
            {
                info["material"] = materials[0].name;
                if (materials.Length > 1)
                {
                    info["submeshes"] = materials.Length;
                    info["submesh"] = 0;
                }
            }
            return info;
        }
        if (cmd == "gaze_show")
        {
            if (!(request["marks"] is JArray items) || items.Count > 3) return new { ok = false, error = "invalid_marks" };
            foreach (var item in items)
                if (!(item is JObject) || !UnitPoint(new JArray(item["u"], item["v"])).HasValue)
                    return new { ok = false, error = "invalid_mark" };
            marks = (JArray)items.DeepClone(); Repaint();
            return new { ok = true };
        }
        return new { ok = false, error = "unsupported_gaze_command" };
    }

    // --- Triangle-accurate picking ---------------------------------------------------------------

    static List<Geometry> SceneGeometry(Camera cam)
    {
        var result = new List<Geometry>();
        int mask = cam != null ? cam.cullingMask : ~0;
#if UNITY_6000_6_OR_NEWER
        foreach (var renderer in UnityEngine.Object.FindObjectsByType<Renderer>())
#else
        foreach (var renderer in UnityEngine.Object.FindObjectsByType<Renderer>(FindObjectsSortMode.None))
#endif
        {
            var go = renderer.gameObject;
            if (!go.scene.IsValid() || !renderer.enabled || !go.activeInHierarchy || renderer.forceRenderingOff
                || go.hideFlags == HideFlags.HideAndDontSave
                || (mask & (1 << go.layer)) == 0 || SceneVisibilityManager.instance.IsHidden(go)
                || SceneVisibilityManager.instance.IsPickingDisabled(go)) continue;
            result.Add(new Geometry { Object = go, Bounds = renderer.bounds,
                Matrix = go.transform.localToWorldMatrix, Renderer = renderer, Collider = go.GetComponent<Collider>() });
        }
        foreach (var terrain in Terrain.activeTerrains)
        {
            var go = terrain.gameObject;
            if (!terrain.enabled || !terrain.drawHeightmap || terrain.terrainData == null || !go.scene.IsValid()
                || (mask & (1 << go.layer)) == 0 || SceneVisibilityManager.instance.IsHidden(go)
                || SceneVisibilityManager.instance.IsPickingDisabled(go)) continue;
            var bounds = terrain.terrainData.bounds;
            bounds.center += terrain.GetPosition();
            result.Add(new Geometry { Object = go, Bounds = bounds, Collider = go.GetComponent<TerrainCollider>() });
        }
        return result;
    }

    static void LoadMesh(Geometry item)
    {
        if (item.Loaded) return;
        item.Loaded = true;
        Mesh baked = null;
        try
        {
            var skin = item.Renderer as SkinnedMeshRenderer;
            var filter = item.Object.GetComponent<MeshFilter>();
            Mesh mesh = filter != null ? filter.sharedMesh : null;
            if (skin != null) { baked = new Mesh(); skin.BakeMesh(baked, true); mesh = baked; }
            if (mesh != null) { item.Vertices = mesh.vertices; item.Triangles = mesh.triangles; }
        }
        catch (UnityException) { item.Vertices = null; item.Triangles = null; }
        finally { if (baked != null) UnityEngine.Object.DestroyImmediate(baked); }
    }

    static bool PickDetailed(Ray ray, Camera cam, out Geometry best, out Vector3 point, out Vector3 normal, out bool occluded)
    {
        if (geometry == null) geometry = SceneGeometry(cam);
        return PickDetailedIn(ray, geometry, out best, out point, out normal, out _, out occluded, false);
    }

    static bool PickDetailedIn(Ray ray, List<Geometry> list, out Geometry best, out Vector3 point, out Vector3 normal,
                               out int triangleIndex, out bool occluded, bool checkActive)
    {
        best = null;
        point = Vector3.zero;
        normal = Vector3.up;
        triangleIndex = -1;
        occluded = false;
        float nearest = float.PositiveInfinity, blocker = float.PositiveInfinity;
        foreach (var item in list)
        {
            if (checkActive)
            {
                if (item.Object == null || !item.Object.activeInHierarchy || !item.Object.scene.IsValid()) continue;
                if (item.Renderer != null)
                {
                    if (!item.Renderer.enabled || item.Renderer.forceRenderingOff) continue;
                    item.Bounds = item.Renderer.bounds;
                    item.Matrix = item.Object.transform.localToWorldMatrix;
                }
            }
            if (!item.Bounds.IntersectRay(ray)) continue;
            if (item.Renderer != null) LoadMesh(item);
            if (item.Vertices == null)
            {
                if (item.Collider != null && item.Collider.Raycast(ray, out var surface, 10000f))
                    blocker = Mathf.Min(blocker, surface.distance);
                continue;
            }
            if (!TriangleHit(ray, item.Vertices, item.Triangles, item.Matrix, out var hit, out var faceNormal, out int tri)) continue;
            float distance = Vector3.Dot(hit - ray.origin, ray.direction);
            if (distance >= nearest) continue;
            nearest = distance; best = item; point = hit; normal = faceNormal; triangleIndex = tri;
        }
        if (blocker < nearest && blocker < float.PositiveInfinity)
        {
            occluded = true;
            best = null;
            triangleIndex = -1;
            return false;
        }
        return best != null;
    }

    static int SubmeshOf(Mesh mesh, int triangle)
    {
        if (!SubmeshEndsOf.TryGetValue(mesh, out var ends))
        {
            ends = new int[mesh.subMeshCount];
            var total = 0;
            for (var i = 0; i < ends.Length; i++)
            {
                if (mesh.GetTopology(i) == MeshTopology.Triangles) total += (int)mesh.GetIndexCount(i) / 3;
                ends[i] = total;
            }
            SubmeshEndsOf[mesh] = ends;
        }
        for (var i = 0; i < ends.Length; i++)
            if (triangle < ends[i]) return i;
        return -1;
    }

    static void RefreshCastGeometry(Camera cam)
    {
        if (castGeometry != null && Now - castGeometryAt < CastGeometrySeconds) return;
        castGeometry = SceneGeometry(cam);
        castGeometryAt = Now;
    }

    static void SampleHeadCast(Camera cam)
    {
        if (cam == null) return;
        RefreshCastGeometry(cam);
        var ray = new Ray(cam.transform.position, cam.transform.forward);
        double now = UnixNow;
        var sample = new CastSample { T = now };
        if (PickDetailedIn(ray, castGeometry, out var best, out var pt, out var nrm, out int triIndex, out _, true))
        {
            hoverObject = best.Object;
            hoverName = DisplayNameOf(best.Object);
            hoverPoint = pt;
            hoverNormal = nrm;
            hoverHasPoint = true;
            hoverBounds = best.Bounds;
            hoverHasBounds = true;

            var semParent = SemanticParent(best.Object);
            sample.Hit = true;
            sample.Id = GazeVoiceBridge.IdOf(best.Object);
            sample.Name = hoverName;
            sample.Parent = semParent != null && !string.Equals(semParent.name, sample.Name, StringComparison.Ordinal) ? semParent.name : null;
            sample.Root = semParent != null ? semParent.name : null;
            sample.RootId = semParent != null ? GazeVoiceBridge.IdOf(semParent) : 0;
            sample.Path = HierarchyPath(best.Object);
            sample.Point = pt;
            sample.Normal = nrm;
            sample.Submesh = -1;
            var renderer = best.Renderer;
            var materials = renderer != null ? renderer.sharedMaterials : null;
            if (materials != null && materials.Length > 0)
            {
                var filter = best.Object.GetComponent<MeshFilter>();
                var mesh = filter != null ? filter.sharedMesh : null;
                var submesh = mesh != null && triIndex >= 0 ? SubmeshOf(mesh, triIndex) : -1;
                sample.Submeshes = mesh != null ? mesh.subMeshCount : materials.Length;
                sample.Submesh = sample.Submeshes > 1 ? submesh : -1;
                var material = submesh >= 0 && submesh < materials.Length ? materials[submesh] : materials.Length == 1 ? materials[0] : null;
                sample.Material = material != null ? material.name : null;
            }
        }
        else
        {
            hoverObject = null;
            hoverName = "Empty space";
            hoverHasPoint = false;
            hoverHasBounds = false;
        }
        CastSamples.Add(sample);
        double cutoff = now - CastKeepSeconds;
        int drop = 0;
        while (drop < CastSamples.Count && CastSamples[drop].T < cutoff) drop++;
        if (drop > 0) CastSamples.RemoveRange(0, drop);
    }

    static object CastReply(double t0, double t1)
    {
        var result = new List<object>();
        for (int i = 0; i < CastSamples.Count && result.Count < CastMaxReply; i++)
        {
            var s = CastSamples[i];
            if (s.T < t0 || s.T > t1) continue;
            result.Add(new
            {
                t = s.T,
                uid = s.Hit ? (long?)s.Id : null,
                name = s.Hit ? s.Name : null,
                parent = s.Hit ? s.Parent : null,
                path = s.Hit ? s.Path : null,
                root = s.Hit ? s.Root : null,
                root_uid = s.Hit && s.Root != null ? (long?)s.RootId : null,
                material = s.Hit ? s.Material : null,
                submesh = s.Hit && s.Submesh >= 0 ? (int?)s.Submesh : null,
                submeshes = s.Hit && s.Submeshes > 1 ? (int?)s.Submeshes : null,
                point = s.Hit ? new[] { s.Point.x, s.Point.y, s.Point.z } : null,
                normal = s.Hit ? new[] { s.Normal.x, s.Normal.y, s.Normal.z } : null,
                eyes = false,
            });
        }
        return new
        {
            ok = true,
            playing = EditorApplication.isPlaying,
            samples = result,
            oldest = CastSamples.Count > 0 ? CastSamples[0].T : (double?)null,
        };
    }

    static readonly HashSet<string> ContainerNames = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
    {
        "Rooms", "Environment", "Architecture", "Signage", "Lighting", "ExteriorFlora",
        "PerimeterTrees", "Floors", "Walls", "Ceilings", "Windows", "AtmosphereFX",
        "TrimAndAccents", "W0_WarmUp",
    };

    static bool IsGenericMeshName(string name)
    {
        if (string.IsNullOrWhiteSpace(name)) return true;
        var n = name.Trim();
        return string.Equals(n, "default", StringComparison.OrdinalIgnoreCase)
            || string.Equals(n, "mesh", StringComparison.OrdinalIgnoreCase)
            || string.Equals(n, "model", StringComparison.OrdinalIgnoreCase)
            || string.Equals(n, "object", StringComparison.OrdinalIgnoreCase)
            || string.Equals(n, "group", StringComparison.OrdinalIgnoreCase);
    }

    static bool IsContainerName(string name)
    {
        if (string.IsNullOrWhiteSpace(name)) return false;
        return ContainerNames.Contains(name)
            || name.StartsWith("T1_", StringComparison.OrdinalIgnoreCase)
            || name.StartsWith("T2_", StringComparison.OrdinalIgnoreCase)
            || name.StartsWith("T3_", StringComparison.OrdinalIgnoreCase)
            || name.StartsWith("T4_", StringComparison.OrdinalIgnoreCase);
    }

    static GameObject SemanticParent(GameObject go)
    {
        if (go == null) return null;
        for (var p = go.transform.parent; p != null; p = p.parent)
        {
            if (IsContainerName(p.name)) return null;
            if (IsGenericMeshName(p.name)) continue;
            return p.gameObject;
        }
        return null;
    }

    static string DisplayNameOf(GameObject go)
    {
        if (go == null) return "";
        if (IsGenericMeshName(go.name))
        {
            var parent = SemanticParent(go);
            if (parent != null) return parent.name;
        }
        return go.name;
    }

    static string HierarchyPath(GameObject go)
    {
        if (go == null) return "";
        var names = new List<string>();
        var root = go.transform.root;
        for (var at = go.transform; at != null && names.Count < 6; at = at.parent) names.Add(at.name);
        if (names.Count == 6 && root != go.transform) names[names.Count - 1] = "\u2026";
        names.Reverse();
        return string.Join("/", names);
    }

    static object PickRay(Ray ray, Camera cam)
    {
        if (PickDetailed(ray, cam, out var best, out var point, out _, out var occluded))
        {
            return new { uid = GazeVoiceBridge.IdOf(best.Object), name = DisplayNameOf(best.Object),
                faces = best.Triangles.Length / 3, point = new[] { point.x, point.y, point.z }, exact_surface = true };
        }
        if (occluded) return new { occluded = true, name = "Unpickable surface" };
        return null;
    }

    static void UpdateHover(Ray ray, Camera cam)
    {
        if (PickDetailed(ray, cam, out var best, out var pt, out var nrm, out _))
        {
            hoverObject = best.Object;
            hoverName = DisplayNameOf(best.Object);
            hoverPoint = pt;
            hoverNormal = nrm;
            hoverHasPoint = true;
            hoverBounds = best.Bounds;
            hoverHasBounds = true;
        }
        else
        {
            hoverObject = null;
            hoverName = "Empty space";
            hoverHasPoint = false;
            hoverHasBounds = false;
        }
    }

    // Triangle intersection avoids requiring scene colliders or adding temporary components to the user's scene.
    internal static bool MeshHit(Ray ray, Mesh mesh, Matrix4x4 matrix, out Vector3 point)
        => TriangleHit(ray, mesh.vertices, mesh.triangles, matrix, out point, out _);

    static bool TriangleHit(Ray ray, Vector3[] vertices, int[] triangles, Matrix4x4 matrix, out Vector3 point, out Vector3 normal)
        => TriangleHit(ray, vertices, triangles, matrix, out point, out normal, out _);

    static bool TriangleHit(Ray ray, Vector3[] vertices, int[] triangles, Matrix4x4 matrix, out Vector3 point, out Vector3 normal, out int triangleIndex)
    {
        var inverse = matrix.inverse;
        var origin = inverse.MultiplyPoint3x4(ray.origin);
        var direction = inverse.MultiplyVector(ray.direction);
        float nearest = float.PositiveInfinity;
        point = Vector3.zero;
        normal = Vector3.up;
        triangleIndex = -1;
        int hitIndex = -1;
        for (int i = 0; i + 2 < triangles.Length; i += 3)
        {
            var a = vertices[triangles[i]];
            var e1 = vertices[triangles[i + 1]] - a;
            var e2 = vertices[triangles[i + 2]] - a;
            var p = Vector3.Cross(direction, e2);
            float det = Vector3.Dot(e1, p);
            if (Mathf.Abs(det) < 1e-8f) continue;
            var t = origin - a;
            float u = Vector3.Dot(t, p) / det;
            var q = Vector3.Cross(t, e1);
            float v = Vector3.Dot(direction, q) / det;
            float d = Vector3.Dot(e2, q) / det;
            if (u < 0 || v < 0 || u + v > 1 || d < 0 || d >= nearest) continue;
            nearest = d; point = ray.GetPoint(d); hitIndex = i;
        }
        if (hitIndex < 0) return false;
        var face = Vector3.Cross(
            vertices[triangles[hitIndex + 1]] - vertices[triangles[hitIndex]],
            vertices[triangles[hitIndex + 2]] - vertices[triangles[hitIndex]]);
        normal = inverse.transpose.MultiplyVector(face).normalized;
        if (Vector3.Dot(normal, ray.direction) > 0f) normal = -normal;
        triangleIndex = hitIndex / 3;
        return true;
    }

    // --- Liquid-glass textures & fluid spring kinematics -----------------------------------------

    static Vector2 StepFluidUV(Vector2 target)
    {
        double now = Now;
        float dt = lastFrameAt > 0 ? Mathf.Clamp((float)(now - lastFrameAt), 0.004f, 0.1f) : 0.016f;
        lastFrameAt = now;
        if (source == "head")
        {
            smoothUV = new Vector2(0.5f, 0.5f);
        }
        else if (!smoothUV.HasValue)
        {
            smoothUV = target;
        }
        else
        {
            float speed = source == "mouse" ? 26f : 12f;
            float alpha = 1f - Mathf.Exp(-dt * speed);
            smoothUV = Vector2.Lerp(smoothUV.Value, target, alpha);
        }
        float desiredLock = hoverObject != null ? 1f : 0f;
        lockBlend = Mathf.Lerp(lockBlend, desiredLock, 1f - Mathf.Exp(-dt * 14f));
        return smoothUV.Value;
    }

    static void EnsureLiquidTextures()
    {
        if (liquidIdleTex == null)
            liquidIdleTex = BuildLiquidOrbTexture(new Color(0.22f, 0.94f, 0.90f, 1f), new Color(0.55f, 0.98f, 1f, 1f));
        if (liquidListenTex == null)
            liquidListenTex = BuildLiquidOrbTexture(new Color(0.14f, 1.0f, 0.66f, 1f), new Color(0.75f, 1.0f, 0.88f, 1f));
        if (rippleTex == null)
            rippleTex = BuildRippleRingTexture();
        if (pillTex == null)
            pillTex = BuildPillTexture();
    }

    static Texture2D BuildLiquidOrbTexture(Color tint, Color rimTint)
    {
        const int N = 128;
        var tex = new Texture2D(N, N, TextureFormat.RGBA32, false)
        {
            hideFlags = HideFlags.HideAndDontSave,
            wrapMode = TextureWrapMode.Clamp,
            filterMode = FilterMode.Bilinear,
        };
        var pixels = new Color[N * N];
        float half = N * 0.5f;
        for (int y = 0; y < N; y++)
        {
            for (int x = 0; x < N; x++)
            {
                float nx = (x + 0.5f - half) / half;
                float ny = (y + 0.5f - half) / half;
                float r = Mathf.Sqrt(nx * nx + ny * ny);
                if (r >= 1f) { pixels[y * N + x] = Color.clear; continue; }

                // Soft outer luminous liquid bloom
                float halo = 0.24f * Mathf.Exp(-Mathf.Pow((r - 0.72f) * 4.5f, 2f)) * Mathf.Clamp01((1f - r) * 5f);
                // Translucent glossy glass body inside r <= 0.74
                float inside = Mathf.Clamp01((0.74f - r) * 18f);
                float bodyAlpha = inside * (0.13f + 0.22f * Mathf.Pow(r / 0.74f, 2.2f));
                // Bright Fresnel liquid rim right around r = 0.72
                float rim = 0.88f * Mathf.Exp(-Mathf.Pow((r - 0.72f) * 24f, 2f));
                // Curved top-left specular crescent highlight (liquid-glass lens sheen)
                float sx = nx + 0.28f;
                float sy = ny - 0.28f;
                float spec = inside * 0.55f * Mathf.Exp(-(sx * sx * 9.5f + sy * sy * 16f));
                // Crisp glowing center focus dot
                float core = 0.96f * Mathf.Exp(-Mathf.Pow(r * 11.5f, 2f));

                float alpha = Mathf.Clamp01(halo + bodyAlpha + rim + spec * 0.65f + core);
                Color c = Color.Lerp(tint, rimTint, Mathf.Clamp01(rim * 0.65f + spec + core * 0.9f));
                c = Color.Lerp(c, Color.white, Mathf.Clamp01(spec * 0.75f + core * 0.7f));
                c.a = alpha;
                pixels[y * N + x] = c;
            }
        }
        tex.SetPixels(pixels);
        tex.Apply(false, false);
        return tex;
    }

    static Texture2D BuildRippleRingTexture()
    {
        const int N = 128;
        var tex = new Texture2D(N, N, TextureFormat.RGBA32, false)
        {
            hideFlags = HideFlags.HideAndDontSave,
            wrapMode = TextureWrapMode.Clamp,
            filterMode = FilterMode.Bilinear,
        };
        var pixels = new Color[N * N];
        float half = N * 0.5f;
        for (int y = 0; y < N; y++)
        {
            for (int x = 0; x < N; x++)
            {
                float nx = (x + 0.5f - half) / half;
                float ny = (y + 0.5f - half) / half;
                float r = Mathf.Sqrt(nx * nx + ny * ny);
                float ring = Mathf.Exp(-Mathf.Pow((r - 0.86f) * 20f, 2f)) * Mathf.Clamp01((1f - r) * 8f);
                pixels[y * N + x] = new Color(0.35f, 1f, 0.86f, ring * 0.75f);
            }
        }
        tex.SetPixels(pixels);
        tex.Apply(false, false);
        return tex;
    }

    static Texture2D BuildPillTexture()
    {
        const int W = 32, H = 32, R = 10;
        var tex = new Texture2D(W, H, TextureFormat.RGBA32, false)
        {
            hideFlags = HideFlags.HideAndDontSave,
            wrapMode = TextureWrapMode.Clamp,
            filterMode = FilterMode.Bilinear,
        };
        var pixels = new Color[W * H];
        for (int y = 0; y < H; y++)
        {
            for (int x = 0; x < W; x++)
            {
                float dx = Mathf.Max(0f, Mathf.Max(R - x, x - (W - 1 - R)));
                float dy = Mathf.Max(0f, Mathf.Max(R - y, y - (H - 1 - R)));
                float dist = Mathf.Sqrt(dx * dx + dy * dy);
                float fill = Mathf.Clamp01(R - dist + 0.5f);
                float border = Mathf.Clamp01(1.35f - Mathf.Abs(dist - (R - 0.75f))) * fill;
                Color bg = new Color(0.05f, 0.09f, 0.12f, 0.84f * fill);
                Color rim = new Color(0.28f, 0.94f, 0.88f, 0.60f * border);
                pixels[y * W + x] = new Color(
                    Mathf.Lerp(bg.r, rim.r, border * 0.65f),
                    Mathf.Lerp(bg.g, rim.g, border * 0.65f),
                    Mathf.Lerp(bg.b, rim.b, border * 0.65f),
                    Mathf.Clamp01(bg.a + rim.a * 0.4f));
            }
        }
        tex.SetPixels(pixels);
        tex.Apply(false, false);
        return tex;
    }

    static void EnsureStyles()
    {
        if (pillStyle == null)
        {
            pillStyle = new GUIStyle(EditorStyles.boldLabel)
            {
                fontSize = 12,
                alignment = TextAnchor.MiddleLeft,
                padding = new RectOffset(10, 10, 4, 4),
            };
            pillStyle.normal.textColor = new Color(0.95f, 0.99f, 1f, 1f);
        }
        if (pillSubStyle == null)
        {
            pillSubStyle = new GUIStyle(EditorStyles.miniLabel)
            {
                fontSize = 10,
                alignment = TextAnchor.MiddleLeft,
                padding = new RectOffset(10, 10, 0, 4),
            };
            pillSubStyle.normal.textColor = new Color(0.55f, 0.95f, 0.90f, 0.95f);
        }
        if (markTitleStyle == null)
        {
            markTitleStyle = new GUIStyle(EditorStyles.boldLabel) { fontSize = 12 };
            markTitleStyle.normal.textColor = new Color(0.95f, 0.99f, 1f, 1f);
        }
        if (markItemStyle == null)
        {
            markItemStyle = new GUIStyle(EditorStyles.label) { fontSize = 11 };
            markItemStyle.normal.textColor = new Color(0.85f, 0.97f, 0.96f, 1f);
        }
    }

    // --- Edit-mode SceneView 3D focus brackets + 2D liquid reticle -------------------------------

    static void DrawSceneFocus3D()
    {
        if (hoverObject == null || !hoverHasBounds) return;
        bool listening = GazeVoiceBridge.VoiceListening;
        Color accent = listening ? new Color(0.18f, 1f, 0.68f, 0.92f) : new Color(0.24f, 0.95f, 0.90f, 0.85f);
        float pulse = 0.5f + 0.5f * Mathf.Sin((float)(Now * 5.2));

        var prevColor = Handles.color;
        var prevZ = Handles.zTest;
        try
        {
            // Draw sleek glowing 3D corner brackets around the focused object's bounds.
            var b = hoverBounds;
            var ext = b.extents * (1.015f + 0.01f * pulse);
            var c = b.center;
            float arm = Mathf.Clamp(Mathf.Min(ext.x, Mathf.Min(ext.y, ext.z)) * 0.42f, 0.04f, 0.28f);
            Handles.zTest = UnityEngine.Rendering.CompareFunction.Always;
            Handles.color = new Color(accent.r, accent.g, accent.b, accent.a * 0.85f);
            for (int sx = -1; sx <= 1; sx += 2)
            for (int sy = -1; sy <= 1; sy += 2)
            for (int sz = -1; sz <= 1; sz += 2)
            {
                var corner = c + new Vector3(sx * ext.x, sy * ext.y, sz * ext.z);
                Handles.DrawAAPolyLine(2.8f, corner, corner - new Vector3(sx * Mathf.Min(arm, ext.x * 0.8f), 0f, 0f));
                Handles.DrawAAPolyLine(2.8f, corner, corner - new Vector3(0f, sy * Mathf.Min(arm, ext.y * 0.8f), 0f));
                Handles.DrawAAPolyLine(2.8f, corner, corner - new Vector3(0f, 0f, sz * Mathf.Min(arm, ext.z * 0.8f)));
            }

            // Glowing surface focus disc right where gaze touches the mesh.
            if (hoverHasPoint && view != null && view.camera != null)
            {
                float dist = Vector3.Distance(view.camera.transform.position, hoverPoint);
                float r = Mathf.Clamp(dist * 0.016f, 0.025f, 0.18f) * (1f + 0.12f * pulse);
                var pt = hoverPoint + hoverNormal * 0.004f;
                Handles.color = new Color(accent.r, accent.g, accent.b, 0.22f);
                Handles.DrawSolidDisc(pt, hoverNormal, r);
                Handles.color = new Color(accent.r, accent.g, accent.b, 0.95f);
                Handles.DrawWireDisc(pt, hoverNormal, r);
            }
        }
        finally
        {
            Handles.color = prevColor;
            Handles.zTest = prevZ;
        }
    }

    static void DrawSceneReticleGUI()
    {
        EnsureLiquidTextures();
        EnsureStyles();
        Handles.BeginGUI();
        var prevColor = GUI.color;
        try
        {
            Vector2? rawTarget = source == "head" ? new Vector2(0.5f, 0.5f) : (source == "mouse" ? pointer : marker);
            if (rawTarget.HasValue)
            {
                var uv = StepFluidUV(rawTarget.Value);
                var p = Local(uv);
                bool listening = GazeVoiceBridge.VoiceListening;
                float t = (float)Now;
                float breathe = 1f + 0.055f * Mathf.Sin(t * (listening ? 7.5f : 3.4f));
                float baseSize = source == "head"
                    ? Mathf.Lerp(46f, 38f, lockBlend)
                    : source == "mouse"
                        ? Mathf.Lerp(54f, 44f, lockBlend)
                        : Mathf.Lerp(104f, 82f, lockBlend);
                float size = baseSize * breathe;

                // Skip duplicate 2D orb when the whole-computer desktop overlay is already drawing it over Unity.
                bool drawOrb = !(source == "camera" && desktopOverlay);
                if (drawOrb)
                {
                    // Animated expanding liquid ripple wave when listening or locked onto a target.
                    if (listening || lockBlend > 0.2f)
                    {
                        float phase = (t * (listening ? 1.4f : 0.75f)) % 1f;
                        float rippleSize = size * (0.95f + phase * (listening ? 0.95f : 0.55f));
                        float rippleAlpha = (1f - phase) * (listening ? 0.85f : 0.42f * lockBlend);
                        GUI.color = listening
                            ? new Color(0.25f, 1f, 0.72f, rippleAlpha)
                            : new Color(0.28f, 0.95f, 0.92f, rippleAlpha);
                        GUI.DrawTexture(new Rect(p.x - rippleSize * 0.5f, p.y - rippleSize * 0.5f, rippleSize, rippleSize), rippleTex);
                        GUI.color = Color.white;
                    }

                    var orbTex = listening ? liquidListenTex : liquidIdleTex;
                    GUI.DrawTexture(new Rect(p.x - size * 0.5f, p.y - size * 0.5f, size, size), orbTex);
                }

                // Dark-frosted floating pill badge with focused target name + mode/listening indicator.
                string targetLabel = !string.IsNullOrEmpty(hoverName) && hoverName != "Empty space"
                    ? "\u25c9 " + hoverName
                    : "\u25ce Empty space";
                string subLabel = (listening ? "\u25cf Listening \u00b7 " : "")
                    + (source == "head" ? "2D Gaze (Center Z)" : source == "mouse" ? "2D Gaze (Mouse)" : "2D Gaze (Camera)");
                float textW = Mathf.Max(
                    pillStyle.CalcSize(new GUIContent(targetLabel)).x,
                    pillSubStyle.CalcSize(new GUIContent(subLabel)).x) + 12f;
                float pillW = Mathf.Clamp(textW, 130f, 290f);
                float pillH = 38f;
                float px = p.x + size * 0.5f + 10f;
                float py = p.y - pillH * 0.5f;
                if (px + pillW > content.xMax - 8f) px = p.x - size * 0.5f - pillW - 10f;
                py = Mathf.Clamp(py, content.y + 8f, content.yMax - pillH - 8f);
                var pillRect = new Rect(px, py, pillW, pillH);
                GUI.DrawTexture(pillRect, pillTex, ScaleMode.StretchToFill);
                GUI.Label(new Rect(pillRect.x, pillRect.y + 1f, pillRect.width, 21f), targetLabel, pillStyle);
                GUI.Label(new Rect(pillRect.x, pillRect.y + 19f, pillRect.width, 16f), subLabel, pillSubStyle);
            }

            foreach (var item in marks)
            {
                var p = Local(new Vector2(item.Value<float>("u"), item.Value<float>("v")));
                var r = new Rect(p.x, p.y, 220f, 26f);
                GUI.DrawTexture(r, pillTex, ScaleMode.StretchToFill);
                GUI.Label(r, item.Value<int>("n") + " \u00b7 " + item.Value<string>("name"), pillStyle);
            }
            if (marks.Count > 0)
            {
                float width = Mathf.Min(340f, Mathf.Max(180f, content.width - 24f));
                float height = 34f + marks.Count * 22f;
                var panel = new Rect(content.x + 12f, Mathf.Max(content.y + 12f, content.yMax - height - 12f), width, height);
                GUI.DrawTexture(panel, pillTex, ScaleMode.StretchToFill);
                GUI.Label(new Rect(panel.x + 10f, panel.y + 6f, width - 20f, 20f), "Which one? Say the number.", markTitleStyle);
                for (int i = 0; i < marks.Count; i++)
                {
                    var item = marks[i];
                    GUI.Label(new Rect(panel.x + 10f, panel.y + 28f + i * 22f, width - 20f, 20f),
                        item.Value<int>("n") + " \u00b7 " + item.Value<string>("name"), markItemStyle);
                }
            }
        }
        finally
        {
            GUI.color = prevColor;
            Handles.EndGUI();
        }
    }

    // --- Play-mode desktop GameView liquid reticle (zero MonoBehaviour, URP-safe) ----------------

    static Material MakeTransparentUnlit(Texture2D tex, Color tint)
    {
        var shader = Shader.Find("Universal Render Pipeline/Unlit") ?? Shader.Find("Unlit/Transparent") ?? Shader.Find("Sprites/Default");
        var mat = new Material(shader) { hideFlags = HideFlags.HideAndDontSave };
        PlayMaterials.Add(mat);
        if (mat.HasProperty("_Surface")) mat.SetFloat("_Surface", 1f);
        if (mat.HasProperty("_Blend")) mat.SetFloat("_Blend", 0f);
        if (mat.HasProperty("_SrcBlend")) mat.SetInt("_SrcBlend", (int)UnityEngine.Rendering.BlendMode.SrcAlpha);
        if (mat.HasProperty("_DstBlend")) mat.SetInt("_DstBlend", (int)UnityEngine.Rendering.BlendMode.OneMinusSrcAlpha);
        if (mat.HasProperty("_ZWrite")) mat.SetInt("_ZWrite", 0);
        mat.EnableKeyword("_SURFACE_TYPE_TRANSPARENT");
        mat.renderQueue = 3500;
        if (tex != null)
        {
            if (mat.HasProperty("_BaseMap")) mat.SetTexture("_BaseMap", tex);
            if (mat.HasProperty("_MainTex")) mat.SetTexture("_MainTex", tex);
        }
        if (mat.HasProperty("_BaseColor")) mat.SetColor("_BaseColor", tint);
        if (mat.HasProperty("_Color")) mat.SetColor("_Color", tint);
        return mat;
    }

    static Mesh BuiltinQuad()
    {
        var temp = GameObject.CreatePrimitive(PrimitiveType.Quad);
        var mesh = temp.GetComponent<MeshFilter>().sharedMesh;
        UnityEngine.Object.DestroyImmediate(temp);
        return mesh;
    }

    static GameObject MakePlayPart(string name, Transform parent, Mesh mesh, Material mat)
    {
        var go = new GameObject(name) { hideFlags = HideFlags.HideAndDontSave };
        if (parent != null) go.transform.SetParent(parent, false);
        if (mesh != null) go.AddComponent<MeshFilter>().sharedMesh = mesh;
        if (mat != null) go.AddComponent<MeshRenderer>().sharedMaterial = mat;
        return go;
    }

    static void EnsurePlayOverlay()
    {
        if (playRoot != null) return;
        EnsureLiquidTextures();
        SweepPlayStrays();
        var quad = BuiltinQuad();
        playReticleIdleMat = MakeTransparentUnlit(liquidIdleTex, Color.white);
        playReticleListenMat = MakeTransparentUnlit(liquidListenTex, Color.white);
        playRippleMat = MakeTransparentUnlit(rippleTex, new Color(0.28f, 0.98f, 0.90f, 0.65f));
        playRingMat = MakeTransparentUnlit(rippleTex, new Color(0.22f, 0.96f, 0.90f, 0.95f));
        playLabelBackMat = MakeTransparentUnlit(pillTex, Color.white);

        playRoot = MakePlayPart("GazeVoice Desktop Overlay", null, null, null);
        playReticle = MakePlayPart("Reticle", playRoot.transform, quad, playReticleIdleMat);
        playReticleRenderer = playReticle.GetComponent<MeshRenderer>();
        playRipple = MakePlayPart("Ripple", playRoot.transform, quad, playRippleMat);
        playRippleRenderer = playRipple.GetComponent<MeshRenderer>();
        playRing = MakePlayPart("SurfaceRing", playRoot.transform, quad, playRingMat);
        playRingRenderer = playRing.GetComponent<MeshRenderer>();

        playLabel = MakePlayPart("Label", playRoot.transform, null, null);
        var textGo = MakePlayPart("Text", playLabel.transform, null, null);
        playLabelText = textGo.AddComponent<TextMesh>();
        var font = Resources.GetBuiltinResource<Font>("LegacyRuntime.ttf");
        playLabelText.font = font;
        textGo.GetComponent<MeshRenderer>().sharedMaterial = font.material;
        playLabelText.fontSize = 56;
        playLabelText.characterSize = 0.0022f;
        playLabelText.anchor = TextAnchor.MiddleLeft;
        playLabelText.alignment = TextAlignment.Left;
        playLabelText.color = new Color(0.95f, 0.99f, 1f, 1f);
        playLabelBack = MakePlayPart("Back", playLabel.transform, quad, playLabelBackMat);
        playLabelBack.transform.localPosition = new Vector3(0f, 0f, 0.002f);
        playLabelShown = "";
    }

    static void UpdatePlayOverlay(Camera cam, Vector2 rawTarget)
    {
        EnsurePlayOverlay();
        var uv = StepFluidUV(rawTarget);
        bool listening = GazeVoiceBridge.VoiceListening;
        float t = (float)Now;
        float breathe = 1f + 0.055f * Mathf.Sin(t * (listening ? 7.5f : 3.4f));

        // Position liquid-glass reticle cleanly in front of Camera.main along the gaze ray.
        float dist = Mathf.Max(cam.nearClipPlane + 0.35f, 0.65f);
        var ray = PlayRay(cam, uv);
        float planeDist = dist / Mathf.Max(0.25f, Vector3.Dot(ray.direction, cam.transform.forward));
        var pos = ray.origin + ray.direction * planeDist;
        var facing = Quaternion.LookRotation(cam.transform.forward, cam.transform.up);
        float frustumH = 2f * dist * Mathf.Tan(cam.fieldOfView * 0.5f * Mathf.Deg2Rad);
        float baseFrac = source == "head"
            ? Mathf.Lerp(0.055f, 0.044f, lockBlend)
            : source == "mouse"
                ? Mathf.Lerp(0.065f, 0.052f, lockBlend)
                : Mathf.Lerp(0.115f, 0.092f, lockBlend);
        float worldSize = frustumH * baseFrac * breathe;

        bool drawOrb = !(source == "camera" && desktopOverlay);
        playRoot.SetActive(true);
        playReticle.SetActive(drawOrb);
        if (drawOrb)
        {
            playReticle.transform.SetPositionAndRotation(pos, facing);
            playReticle.transform.localScale = Vector3.one * worldSize;
            if (playReticleRenderer != null)
                playReticleRenderer.sharedMaterial = listening ? playReticleListenMat : playReticleIdleMat;
        }

        bool showRipple = drawOrb && (listening || lockBlend > 0.2f);
        playRipple.SetActive(showRipple);
        if (showRipple)
        {
            float phase = (t * (listening ? 1.4f : 0.75f)) % 1f;
            float rScale = worldSize * (0.95f + phase * (listening ? 0.95f : 0.55f));
            playRipple.transform.SetPositionAndRotation(pos + cam.transform.forward * 0.002f, facing);
            playRipple.transform.localScale = Vector3.one * rScale;
            var rc = listening
                ? new Color(0.25f, 1f, 0.72f, (1f - phase) * 0.85f)
                : new Color(0.28f, 0.95f, 0.92f, (1f - phase) * 0.45f * lockBlend);
            if (playRippleMat.HasProperty("_BaseColor")) playRippleMat.SetColor("_BaseColor", rc);
            if (playRippleMat.HasProperty("_Color")) playRippleMat.SetColor("_Color", rc);
        }

        // 3D contact highlight ring on the focused object's surface.
        playRing.SetActive(hoverObject != null && hoverHasPoint);
        if (hoverObject != null && hoverHasPoint)
        {
            float hitDist = Vector3.Distance(cam.transform.position, hoverPoint);
            float ringSize = Mathf.Clamp(hitDist * 0.048f, 0.06f, 0.42f) * (1f + 0.1f * Mathf.Sin(t * 5.2f));
            var ringRot = Quaternion.LookRotation(-hoverNormal, cam.transform.up);
            playRing.transform.SetPositionAndRotation(hoverPoint + hoverNormal * 0.008f, ringRot);
            playRing.transform.localScale = Vector3.one * ringSize;
        }

        // Floating frosted target pill beside the reticle.
        string text = (!string.IsNullOrEmpty(hoverName) && hoverName != "Empty space" ? "\u25c9 " + hoverName : "\u25ce Empty space")
            + (listening ? "  \u00b7  Listening" : "");
        if (text != playLabelShown)
        {
            playLabelShown = text;
            playLabelText.text = text;
            var prevRot = playLabel.transform.rotation;
            playLabel.transform.rotation = Quaternion.identity;
            var b = playLabelText.GetComponent<Renderer>().bounds.size;
            playLabel.transform.rotation = prevRot;
            float padX = 0.024f, padY = 0.014f;
            playLabelBack.transform.localScale = new Vector3(b.x + padX, b.y + padY, 1f);
            playLabelBack.transform.localPosition = new Vector3(b.x * 0.5f, 0f, 0.002f);
        }
        playLabel.SetActive(true);
        float sideSign = uv.x > 0.72f ? -1f : 1f;
        float offsetX = sideSign * (worldSize * 0.58f + (sideSign < 0f ? playLabelBack.transform.localScale.x : 0.012f));
        playLabel.transform.SetPositionAndRotation(pos + cam.transform.right * offsetX, facing);
    }

    static void HidePlayOverlay(bool destroy)
    {
        if (!destroy)
        {
            if (playRoot != null) playRoot.SetActive(false);
            return;
        }
        if (playRoot != null) UnityEngine.Object.DestroyImmediate(playRoot);
        foreach (var mat in PlayMaterials)
            if (mat != null) UnityEngine.Object.DestroyImmediate(mat);
        PlayMaterials.Clear();
        playRoot = playReticle = playRipple = playRing = playLabel = playLabelBack = null;
        playLabelText = null;
        playReticleRenderer = playRippleRenderer = playRingRenderer = null;
        playReticleIdleMat = playReticleListenMat = playRippleMat = playRingMat = playLabelBackMat = null;
        playLabelShown = "";
    }

    static void SweepPlayStrays()
    {
        foreach (var go in Resources.FindObjectsOfTypeAll<GameObject>())
        {
            if (go == null || go == playRoot || go.transform.parent != null || go.hideFlags != HideFlags.HideAndDontSave) continue;
            if (go.name != "GazeVoice Desktop Overlay") continue;
            UnityEngine.Object.DestroyImmediate(go);
        }
    }
}
