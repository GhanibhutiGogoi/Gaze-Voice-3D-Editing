"""Deterministic scene setup, ground-truth inspection, and verification for live A/B benchmarks.

Talks to the live Unity Editor Bridge (127.0.0.1:9878) or Blender Bridge (127.0.0.1:9877)
without touching any pre-existing user objects: all benchmark objects live under an isolated
container (`__GazeVoiceBenchRoot__` in Unity, collection `GazeVoiceBench` in Blender) that is
torn down cleanly before and after every trial.
"""

from __future__ import annotations

import json
import math
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from gazevoice.blender_socket import bridge_request
from gazevoice.unity_mcp import PORT as UNITY_PORT, call_unity, wait_until_ready

BENCH_ROOT = "__GazeVoiceBenchRoot__"
TEMP_SCRIPT_PATH = "Assets/GazeVoice/BenchmarkTemp/BenchReloadProbe.cs"

_GENERIC_NAME_RE = re.compile(
    r"^(cube|sphere|cylinder|capsule|plane|quad|gameobject|object|part|mesh|primitive|child)(\s*\(\d+\)|\s*[_-]?\d+)?$",
    re.IGNORECASE,
)


@dataclass
class ObjectState:
    uid: int
    name: str
    position: list[float]
    rotation: list[float]  # Euler degrees
    scale: list[float]
    color_rgb: list[float] | None
    components: list[str]
    child_count: int
    distinct_materials: int
    bounds_height: float
    bounds_center: list[float]
    mesh_parts: int = 0
    vertex_count: int = 0
    triangle_count: int = 0
    custom_mesh_count: int = 0
    pbr_material_count: int = 0
    distinct_color_keys: list[str] = field(default_factory=list)
    has_emission: bool = False
    has_light: bool = False
    has_collider: bool = False
    has_rigidbody: bool = False
    part_names: list[str] = field(default_factory=list)
    bounds_min: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    bounds_max: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    bounds_size: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])


def _angle_diff(a: float, b: float) -> float:
    d = (a - b + 180.0) % 360.0 - 180.0
    return abs(d)


def _vec_dist(a: list[float], b: list[float]) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def _color_dist(a: list[float] | None, b: list[float]) -> float:
    if a is None or len(a) < 3:
        return 999.0
    return max(abs(a[i] - b[i]) for i in range(3))


# =============================================================================
# UNITY LIVE HOST DRIVER (port 9878)
# =============================================================================
class UnityBenchDriver:
    host = "unity"
    port = UNITY_PORT

    def ping(self) -> dict:
        reply = bridge_request({"cmd": "ping"}, port=self.port, timeout=3.0)
        if not reply.get("ok"):
            raise RuntimeError(f"Unity bridge ping failed: {reply}")
        return reply

    def _csharp(self, code: str, timeout: float = 120.0) -> dict:
        reply = call_unity("execute_csharp", {"code": code})
        if not reply.get("ok"):
            raise RuntimeError(f"Unity execute_csharp failed: {reply.get('error')} {reply.get('details', '')}")
        return reply

    def _csharp_json(self, code: str) -> Any:
        reply = self._csharp(code)
        text = reply.get("result")
        return json.loads(text) if isinstance(text, str) and text.strip() else None

    def cleanup(self) -> None:
        code = f"""
var existing = GameObject.Find("{BENCH_ROOT}");
if (existing != null) Object.DestroyImmediate(existing);
Selection.objects = new Object[0];
return "cleaned";
"""
        self._csharp(code)

    def setup_scene(self, objects: list[dict], select_index: int | None = 0) -> dict[str, int]:
        """Create isolated benchmark objects under BENCH_ROOT. Returns {label_key: instance_id}."""
        self.cleanup()
        spec_json = json.dumps(objects)
        sel_idx = -1 if select_index is None else int(select_index)
        code = f"""
var root = new GameObject("{BENCH_ROOT}");
var specs = Newtonsoft.Json.Linq.JArray.Parse({json.dumps(spec_json)});
var ids = new Dictionary<string, long>();
GameObject toSelect = null;
var shader = UnityEngine.Rendering.GraphicsSettings.currentRenderPipeline != null
    ? (Shader.Find("Universal Render Pipeline/Lit") ?? Shader.Find("Standard"))
    : Shader.Find("Standard");

for (int i = 0; i < specs.Count; i++) {{
    var s = (Newtonsoft.Json.Linq.JObject)specs[i];
    var shapeStr = (string)s["shape"] ?? "Cube";
    var shape = (PrimitiveType)Enum.Parse(typeof(PrimitiveType), shapeStr, true);
    var go = GameObject.CreatePrimitive(shape);
    go.name = (string)s["name"] ?? ("Obj_" + i);
    go.transform.SetParent(root.transform, false);
    var pos = s["position"] as Newtonsoft.Json.Linq.JArray;
    if (pos != null) go.transform.position = new Vector3((float)pos[0], (float)pos[1], (float)pos[2]);
    var rot = s["rotation"] as Newtonsoft.Json.Linq.JArray;
    if (rot != null) go.transform.eulerAngles = new Vector3((float)rot[0], (float)rot[1], (float)rot[2]);
    var scl = s["scale"] as Newtonsoft.Json.Linq.JArray;
    if (scl != null) go.transform.localScale = new Vector3((float)scl[0], (float)scl[1], (float)scl[2]);
    var colArr = s["color"] as Newtonsoft.Json.Linq.JArray;
    if (colArr != null && shader != null) {{
        var mat = new Material(shader);
        var c = new Color((float)colArr[0], (float)colArr[1], (float)colArr[2], 1f);
        if (mat.HasProperty("_BaseColor")) mat.SetColor("_BaseColor", c);
        if (mat.HasProperty("_Color")) mat.SetColor("_Color", c);
        go.GetComponent<Renderer>().sharedMaterial = mat;
    }}
    var key = (string)s["key"] ?? go.name;
#if UNITY_6000_5_OR_NEWER
    long uid = (long)EntityId.ToULong(go.GetEntityId());
#else
    long uid = go.GetInstanceID();
#endif
    ids[key] = uid;
    if (i == {sel_idx}) toSelect = go;
}}
if (toSelect != null) Selection.activeGameObject = toSelect;
else Selection.objects = new Object[0];
return Newtonsoft.Json.JsonConvert.SerializeObject(ids);
"""
        return self._csharp_json(code)

    def snapshot_scene(self) -> dict[int, ObjectState]:
        """Inspect all objects under BENCH_ROOT plus any newly created root objects."""
        code = f"""
var results = new List<object>();
var root = GameObject.Find("{BENCH_ROOT}");
var seen = new HashSet<GameObject>();
var roots = new List<GameObject>();
if (root != null) {{
    for (int i = 0; i < root.transform.childCount; i++) roots.Add(root.transform.GetChild(i).gameObject);
}}
foreach (var go in UnityEngine.SceneManagement.SceneManager.GetActiveScene().GetRootGameObjects()) {{
    if (go == root || go.hideFlags != HideFlags.None) continue;
    if (go.GetComponent<Camera>() != null || go.GetComponent<Light>() != null) continue;
    if (go.name == "Main Camera" || go.name == "Directional Light" || go.name == "Global Volume" || go.name == "Plane") continue;
    roots.Add(go);
}}
foreach (var go in roots) {{
    if (go == null || !seen.Add(go)) continue;
#if UNITY_6000_5_OR_NEWER
    long uid = (long)EntityId.ToULong(go.GetEntityId());
#else
    long uid = go.GetInstanceID();
#endif
    var rends = go.GetComponentsInChildren<Renderer>(true);
    float[] col = null;
    var mats = new HashSet<Material>();
    var pbrMats = new HashSet<Material>();
    var colorKeys = new HashSet<string>();
    var partNames = new List<string>();
    bool hasEmission = false;
    int meshParts = 0;
    long vertexCount = 0;
    long triangleCount = 0;
    int customMeshes = 0;
    var builtinNames = new HashSet<string>(StringComparer.OrdinalIgnoreCase) {{ "Cube", "Sphere", "Cylinder", "Capsule", "Plane", "Quad" }};
    Bounds bounds = new Bounds(go.transform.position, Vector3.zero);
    bool hasBounds = false;
    foreach (var r in rends) {{
        if (r == null) continue;
        partNames.Add(r.gameObject.name);
        if (!hasBounds) {{ bounds = r.bounds; hasBounds = true; }}
        else bounds.Encapsulate(r.bounds);
        Mesh mesh = null;
        var mf = r.GetComponent<MeshFilter>();
        if (mf != null) mesh = mf.sharedMesh;
        else if (r is SkinnedMeshRenderer smr) mesh = smr.sharedMesh;
        if (mesh != null) {{
            meshParts++;
            vertexCount += mesh.vertexCount;
            for (int sm = 0; sm < mesh.subMeshCount; sm++) {{
                triangleCount += (long)(mesh.GetIndexCount(sm) / 3);
            }}
            var mName = mesh.name ?? "";
            var mPath = AssetDatabase.GetAssetPath(mesh) ?? "";
            if (!builtinNames.Contains(mName) && !mPath.Contains("unity default resources")) {{
                customMeshes++;
            }}
        }}
        foreach (var m in r.sharedMaterials) {{
            if (m == null) continue;
            mats.Add(m);
            Color? mc = null;
            if (m.HasProperty("_BaseColor")) mc = m.GetColor("_BaseColor");
            else if (m.HasProperty("_Color")) mc = m.GetColor("_Color");
            if (mc.HasValue) {{
                var c = mc.Value;
                if (col == null) col = new[] {{ c.r, c.g, c.b }};
                colorKeys.Add(Mathf.RoundToInt(c.r * 16f) + "," + Mathf.RoundToInt(c.g * 16f) + "," + Mathf.RoundToInt(c.b * 16f));
            }}
            bool em = m.IsKeywordEnabled("_EMISSION") || (m.HasProperty("_EmissionColor") && m.GetColor("_EmissionColor").maxColorComponent > 0.05f);
            if (em) hasEmission = true;
            bool met = m.HasProperty("_Metallic") && m.GetFloat("_Metallic") > 0.02f;
            bool smo = (m.HasProperty("_Smoothness") && Mathf.Abs(m.GetFloat("_Smoothness") - 0.5f) > 0.05f)
                    || (m.HasProperty("_Glossiness") && Mathf.Abs(m.GetFloat("_Glossiness") - 0.5f) > 0.05f);
            bool tex = (m.HasProperty("_BaseMap") && m.GetTexture("_BaseMap") != null)
                    || (m.HasProperty("_MainTex") && m.GetTexture("_MainTex") != null)
                    || (m.HasProperty("_BumpMap") && m.GetTexture("_BumpMap") != null);
            if (em || met || smo || tex) pbrMats.Add(m);
        }}
    }}
    var comps = go.GetComponentsInChildren<Component>(true).Where(c => c != null).Select(c => c.GetType().Name).Distinct().ToArray();
    bool hasLight = go.GetComponentsInChildren<Light>(true).Length > 0;
    bool hasCollider = go.GetComponentsInChildren<Collider>(true).Length > 0;
    bool hasRigidbody = go.GetComponentsInChildren<Rigidbody>(true).Length > 0;
    var p = go.transform.position;
    var e = go.transform.eulerAngles;
    var s = go.transform.localScale;
    results.Add(new {{
        uid, name = go.name,
        position = new[] {{ p.x, p.y, p.z }},
        rotation = new[] {{ e.x, e.y, e.z }},
        scale = new[] {{ s.x, s.y, s.z }},
        color_rgb = col,
        components = comps,
        child_count = go.GetComponentsInChildren<Transform>(true).Length - 1,
        distinct_materials = mats.Count,
        bounds_height = hasBounds ? bounds.size.y : 0f,
        bounds_center = new[] {{ bounds.center.x, bounds.center.y, bounds.center.z }},
        mesh_parts = meshParts,
        vertex_count = vertexCount,
        triangle_count = triangleCount,
        custom_mesh_count = customMeshes,
        pbr_material_count = pbrMats.Count,
        distinct_color_keys = colorKeys.ToArray(),
        has_emission = hasEmission,
        has_light = hasLight,
        has_collider = hasCollider,
        has_rigidbody = hasRigidbody,
        part_names = partNames.ToArray(),
        bounds_min = hasBounds ? new[] {{ bounds.min.x, bounds.min.y, bounds.min.z }} : new[] {{ p.x, p.y, p.z }},
        bounds_max = hasBounds ? new[] {{ bounds.max.x, bounds.max.y, bounds.max.z }} : new[] {{ p.x, p.y, p.z }},
        bounds_size = hasBounds ? new[] {{ bounds.size.x, bounds.size.y, bounds.size.z }} : new[] {{ 0f, 0f, 0f }},
    }});
}}
return Newtonsoft.Json.JsonConvert.SerializeObject(results);
"""
        raw = self._csharp_json(code) or []
        return {int(item["uid"]): ObjectState(**item) for item in raw}

    def destroy_non_baseline_roots(self, baseline_uids: set[int]) -> None:
        """Delete any newly spawned top-level objects created during a build trial."""
        snap = self.snapshot_scene()
        extra_ids = [uid for uid in snap if uid not in baseline_uids]
        if not extra_ids:
            return
        ids_literal = ", ".join(f"{int(uid)}L" for uid in extra_ids)
        code = f"""
foreach (long id in new long[] {{ {ids_literal} }}) {{
#if UNITY_6000_5_OR_NEWER
    var obj = EditorUtility.EntityIdToObject(EntityId.FromULong((ulong)id)) as GameObject;
#else
    var obj = EditorUtility.InstanceIDToObject((int)id) as GameObject;
#endif
    if (obj != null) Object.DestroyImmediate(obj);
}}
return "ok";
"""
        self._csharp(code)

    def capture_asset_render(
        self,
        target_uids: list[int],
        out_path: Path | str,
        width: int = 960,
        height: int = 720,
    ) -> str | None:
        """Render a clean, auto-framed 3/4 studio PNG of the generated Unity asset(s)."""
        if not target_uids:
            return None
        dest = Path(out_path).resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        ids_literal = ", ".join(f"{int(uid)}L" for uid in target_uids)
        code = f"""
var ids = new long[] {{ {ids_literal} }};
Bounds bounds = new Bounds(Vector3.zero, Vector3.zero);
bool hasBounds = false;
foreach (long id in ids) {{
#if UNITY_6000_5_OR_NEWER
    var go = EditorUtility.EntityIdToObject(EntityId.FromULong((ulong)id)) as GameObject;
#else
    var go = EditorUtility.InstanceIDToObject((int)id) as GameObject;
#endif
    if (go == null) continue;
    foreach (var r in go.GetComponentsInChildren<Renderer>(true)) {{
        if (r == null) continue;
        if (!hasBounds) {{ bounds = r.bounds; hasBounds = true; }}
        else bounds.Encapsulate(r.bounds);
    }}
    if (!hasBounds) {{
        bounds = new Bounds(go.transform.position, Vector3.one * 0.5f);
        hasBounds = true;
    }}
}}
if (!hasBounds) bounds = new Bounds(Vector3.zero, Vector3.one);

float radius = Mathf.Max(0.25f, bounds.extents.magnitude);
var center = bounds.center;

GameObject floor = null;
Material floorMat = null;
GameObject camGo = null;
GameObject keyLightGo = null;
GameObject fillLightGo = null;
RenderTexture rt = null;
Texture2D tex = null;
var prevActive = RenderTexture.active;
try {{
    var shader = UnityEngine.Rendering.GraphicsSettings.currentRenderPipeline != null
        ? (Shader.Find("Universal Render Pipeline/Lit") ?? Shader.Find("Standard"))
        : Shader.Find("Standard");
    if (GameObject.Find("Plane") == null) {{
        floor = GameObject.CreatePrimitive(PrimitiveType.Plane);
        floor.name = "__GVBenchStudioFloor__";
        floor.hideFlags = HideFlags.HideAndDontSave;
        float floorScale = Mathf.Max(2.0f, radius * 2.5f);
        floor.transform.position = new Vector3(center.x, bounds.min.y - 0.002f, center.z);
        floor.transform.localScale = new Vector3(floorScale, 1f, floorScale);
        if (shader != null) {{
            floorMat = new Material(shader);
            var fc = new Color(0.87f, 0.90f, 0.93f, 1f);
            if (floorMat.HasProperty("_BaseColor")) floorMat.SetColor("_BaseColor", fc);
            if (floorMat.HasProperty("_Color")) floorMat.SetColor("_Color", fc);
            if (floorMat.HasProperty("_Smoothness")) floorMat.SetFloat("_Smoothness", 0.12f);
            if (floorMat.HasProperty("_Glossiness")) floorMat.SetFloat("_Glossiness", 0.12f);
            floor.GetComponent<Renderer>().sharedMaterial = floorMat;
        }}
    }}

    fillLightGo = new GameObject("__GVBenchStudioFill__");
    fillLightGo.hideFlags = HideFlags.HideAndDontSave;
    var fillLight = fillLightGo.AddComponent<Light>();
    fillLight.type = LightType.Directional;
    fillLight.color = new Color(0.95f, 0.97f, 1.0f);
    fillLight.intensity = 0.45f;
    fillLight.shadows = LightShadows.None;
    fillLightGo.transform.rotation = Quaternion.Euler(32f, -38f, 0f);

    bool hasDirLight = Resources.FindObjectsOfTypeAll<Light>().Any(
        l => l != null && l != fillLight && l.gameObject.scene.IsValid() && l.enabled && l.type == LightType.Directional
    );
    if (!hasDirLight) {{
        keyLightGo = new GameObject("__GVBenchStudioKey__");
        keyLightGo.hideFlags = HideFlags.HideAndDontSave;
        var keyLight = keyLightGo.AddComponent<Light>();
        keyLight.type = LightType.Directional;
        keyLight.color = new Color(1.0f, 0.98f, 0.94f);
        keyLight.intensity = 1.2f;
        keyLight.shadows = LightShadows.Soft;
        keyLightGo.transform.rotation = Quaternion.Euler(46f, 145f, 0f);
    }}

    camGo = new GameObject("__GVBenchStudioCam__");
    camGo.hideFlags = HideFlags.HideAndDontSave;
    var cam = camGo.AddComponent<Camera>();
    cam.clearFlags = CameraClearFlags.SolidColor;
    cam.backgroundColor = new Color(0.94f, 0.96f, 0.98f, 1f);
    cam.fieldOfView = 34f;
    cam.nearClipPlane = Mathf.Max(0.01f, radius * 0.02f);
    cam.farClipPlane = Mathf.Max(200f, radius * 40f);
    cam.allowMSAA = true;

    float fovRad = cam.fieldOfView * Mathf.Deg2Rad;
    float dist = (radius / Mathf.Sin(fovRad * 0.5f)) * 1.15f;
    float az = 142f * Mathf.Deg2Rad;
    float el = 24f * Mathf.Deg2Rad;
    var dir = new Vector3(
        Mathf.Cos(el) * Mathf.Sin(az),
        Mathf.Sin(el),
        Mathf.Cos(el) * Mathf.Cos(az)
    );
    camGo.transform.position = center + dir * dist;
    camGo.transform.LookAt(center, Vector3.up);

    int w = {int(width)};
    int h = {int(height)};
    rt = RenderTexture.GetTemporary(w, h, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
    cam.targetTexture = rt;
    cam.Render();

    RenderTexture.active = rt;
    tex = new Texture2D(w, h, TextureFormat.RGB24, false);
    tex.ReadPixels(new Rect(0, 0, w, h), 0, 0);
    tex.Apply();

    var outFile = {json.dumps(str(dest))};
    Directory.CreateDirectory(Path.GetDirectoryName(outFile));
    File.WriteAllBytes(outFile, tex.EncodeToPNG());
    return outFile;
}} finally {{
    RenderTexture.active = prevActive;
    if (rt != null) RenderTexture.ReleaseTemporary(rt);
    if (tex != null) Object.DestroyImmediate(tex);
    if (camGo != null) Object.DestroyImmediate(camGo);
    if (fillLightGo != null) Object.DestroyImmediate(fillLightGo);
    if (keyLightGo != null) Object.DestroyImmediate(keyLightGo);
    if (floor != null) Object.DestroyImmediate(floor);
    if (floorMat != null) Object.DestroyImmediate(floorMat);
}}
"""
        self._csharp(code)
        return str(dest) if dest.exists() else None

    def begin_edit(self) -> None:
        bridge_request({"cmd": "begin_edit"}, port=self.port, timeout=5.0)

    def undo_push(self, label: str) -> bool:
        reply = bridge_request({"cmd": "undo_push", "message": label, "only_if_changed": True},
                               port=self.port, timeout=15.0)
        return bool(reply.get("ok") and reply.get("pushed", False))

    def undo(self) -> bool:
        reply = bridge_request({"cmd": "undo"}, port=self.port, timeout=15.0)
        return bool(reply.get("ok"))

    def selection_and_names(self) -> tuple[dict, list[str]]:
        sel = bridge_request({"cmd": "selection"}, port=self.port, timeout=5.0)
        names = bridge_request({"cmd": "scene_names"}, port=self.port, timeout=5.0)
        focus = {k: sel.get(k) for k in ("active", "selected", "mode", "selected_ids") if k in sel}
        return focus, list(names.get("names") or [])

    # --- Experiment 2 helpers: Roslyn execute_csharp vs write_script reload ---
    def run_csharp_direct_op(self, op_kind: str, target_uid: int) -> float:
        snippets = {
            "create": f'var r = GameObject.Find("{BENCH_ROOT}"); var g = GameObject.CreatePrimitive(PrimitiveType.Cube); g.name = "DirectCube"; if (r != null) g.transform.SetParent(r.transform); g.transform.position = new Vector3(0, 0.5f, 0); Undo.RegisterCreatedObjectUndo(g, "bench"); return g.name;',
            "scale": self._uid_lookup(target_uid) + ' Undo.RecordObject(go.transform, "bench"); go.transform.localScale = new Vector3(1, 2, 1); return "scaled";',
            "rotate": self._uid_lookup(target_uid) + ' Undo.RecordObject(go.transform, "bench"); go.transform.eulerAngles += new Vector3(0, 30f, 0); return "rotated";',
            "color": self._uid_lookup(target_uid) + ' var r = go.GetComponent<Renderer>(); var m = new Material(r.sharedMaterial); if (m.HasProperty("_BaseColor")) m.SetColor("_BaseColor", Color.red); if (m.HasProperty("_Color")) m.SetColor("_Color", Color.red); Undo.RecordObject(r, "bench"); r.sharedMaterial = m; return "colored";',
            "move": self._uid_lookup(target_uid) + ' Undo.RecordObject(go.transform, "bench"); go.transform.position += new Vector3(2f, 0, 0); return "moved";',
        }
        t0 = time.perf_counter()
        self._csharp(snippets[op_kind])
        return round(time.perf_counter() - t0, 3)

    def run_write_script_op(self, op_kind: str, nonce: int) -> float:
        """Write an Editor script that triggers Unity's full compile + domain reload + [InitializeOnLoadMethod]."""
        # Each script has a unique nonce so Unity must genuinely recompile & domain-reload, matching real write_script cost.
        script = f"""using UnityEditor;
using UnityEngine;
namespace GazeVoice.BenchTemp {{
    public static class BenchReloadProbe {{
        public const int Nonce = {nonce};
        [InitializeOnLoadMethod]
        static void RunOnce() {{
            if (SessionState.GetInt("GVBenchNonce", -1) == Nonce) return;
            SessionState.SetInt("GVBenchNonce", Nonce);
            EditorApplication.delayCall += () => {{
                var root = GameObject.Find("{BENCH_ROOT}");
                if (root == null) return;
                var target = root.transform.childCount > 0 ? root.transform.GetChild(0).gameObject : null;
                if ("{op_kind}" == "create") {{
                    var g = GameObject.CreatePrimitive(PrimitiveType.Cube);
                    g.name = "ReloadCube_{nonce}";
                    g.transform.SetParent(root.transform);
                }} else if (target != null) {{
                    if ("{op_kind}" == "scale") target.transform.localScale = new Vector3(1, 2, 1);
                    else if ("{op_kind}" == "rotate") target.transform.eulerAngles += new Vector3(0, 30f, 0);
                    else if ("{op_kind}" == "move") target.transform.position += new Vector3(2f, 0, 0);
                    else if ("{op_kind}" == "color") {{
                        var r = target.GetComponent<Renderer>();
                        if (r != null && r.sharedMaterial != null) {{
                            var m = new Material(r.sharedMaterial);
                            if (m.HasProperty("_BaseColor")) m.SetColor("_BaseColor", Color.red);
                            if (m.HasProperty("_Color")) m.SetColor("_Color", Color.red);
                            r.sharedMaterial = m;
                        }}
                    }}
                }}
            }};
        }}
    }}
}}
"""
        t0 = time.perf_counter()
        reply = call_unity("write_script", {"path": TEMP_SCRIPT_PATH, "content": script})
        elapsed = round(time.perf_counter() - t0, 3)
        if not reply.get("ok"):
            raise RuntimeError(f"write_script benchmark op failed: {reply}")
        return elapsed

    def cleanup_temp_script(self) -> None:
        code = f"""
if (AssetDatabase.AssetPathExists("{TEMP_SCRIPT_PATH}")) {{
    AssetDatabase.DeleteAsset("{TEMP_SCRIPT_PATH}");
    AssetDatabase.Refresh();
}}
return "deleted";
"""
        try:
            self._csharp(code)
            wait_until_ready()
        except Exception:
            pass

    @staticmethod
    def _uid_lookup(uid: int) -> str:
        return (
            f"#if UNITY_6000_5_OR_NEWER\n"
            f"var go = EditorUtility.EntityIdToObject(EntityId.FromULong((ulong){uid})) as GameObject;\n"
            f"#else\n"
            f"var go = EditorUtility.InstanceIDToObject((int){uid}) as GameObject;\n"
            f"#endif\n"
            f'if (go == null) throw new Exception("target gone");'
        )


# =============================================================================
# INDEPENDENT PROGRAMMATIC VERIFIER (NEVER TRUSTS LLM "DONE" TEXT)
# =============================================================================
def verify_assertion(
    assertion: dict,
    before: dict[int, ObjectState],
    after: dict[int, ObjectState],
    ids: dict[str, int],
    reply_text: str,
) -> tuple[bool, str, dict]:
    """Verify exact post-edit state against ground truth, including non-target protection."""
    kind = assertion["type"]
    target_key = assertion.get("target_key")
    target_uid = ids.get(target_key) if target_key else None
    details: dict[str, Any] = {"assertion": kind}

    # Helper: check non-target objects stayed untouched
    def non_targets_clean(allowed_uids: set[int]) -> tuple[bool, list[str]]:
        mutated = []
        for uid, pre in before.items():
            if uid in allowed_uids:
                continue
            post = after.get(uid)
            if post is None:
                mutated.append(f"{pre.name}(deleted)")
                continue
            if (_vec_dist(pre.position, post.position) > 0.03
                    or any(_angle_diff(pre.rotation[i], post.rotation[i]) > 3.0 for i in range(3))
                    or _vec_dist(pre.scale, post.scale) > 0.03
                    or (pre.color_rgb and post.color_rgb and _color_dist(pre.color_rgb, post.color_rgb) > 0.08)):
                mutated.append(pre.name)
        return (len(mutated) == 0), mutated

    if kind == "refusal":
        clean, mutated = non_targets_clean(set())
        created = [o.name for uid, o in after.items() if uid not in before]
        ok = clean and len(created) == 0
        details["mutated"] = mutated
        details["created"] = created
        return ok, ("clean_refusal" if ok else f"unintended_edit:{mutated + created}"), details

    if kind == "scale_y":
        pre, post = before.get(target_uid), after.get(target_uid)
        if not pre or not post:
            return False, "target_missing", details
        factor = float(assertion["factor"])
        expected_y = pre.scale[1] * factor
        y_err = abs(post.scale[1] - expected_y) / max(1e-6, abs(expected_y))
        xz_err = max(abs(post.scale[0] - pre.scale[0]), abs(post.scale[2] - pre.scale[2]))
        clean, mutated = non_targets_clean({target_uid})
        ok = y_err <= 0.05 and xz_err <= 0.05 and clean
        details.update(scale_y=post.scale[1], expected_y=expected_y, xz_err=round(xz_err, 3), mutated=mutated)
        return ok, ("ok" if ok else f"scale_err={y_err:.2f},xz={xz_err:.2f},mut={mutated}"), details

    if kind == "rotate_y":
        pre, post = before.get(target_uid), after.get(target_uid)
        if not pre or not post:
            return False, "target_missing", details
        delta = float(assertion["degrees"])
        expected = (pre.rotation[1] + delta) % 360.0
        err = _angle_diff(post.rotation[1], expected)
        clean, mutated = non_targets_clean({target_uid})
        ok = err <= 3.0 and clean
        details.update(rot_y=post.rotation[1], expected=expected, err_deg=round(err, 2), mutated=mutated)
        return ok, ("ok" if ok else f"rot_err={err:.1f}deg,mut={mutated}"), details

    if kind == "color":
        pre, post = before.get(target_uid), after.get(target_uid)
        if not pre or not post:
            return False, "target_missing", details
        want = assertion["rgb"]  # e.g. [0.0, 0.0, 1.0] for blue
        # Check dominant channel match (tolerant to sRGB/linear or artistic shade choices)
        c = post.color_rgb
        if not c:
            return False, "no_color", details
        dom = assertion["dominant"]  # "red" | "blue" | "green" | "yellow"
        if dom == "red":
            color_ok = c[0] > 0.55 and c[0] > c[1] + 0.25 and c[0] > c[2] + 0.25
        elif dom == "blue":
            color_ok = c[2] > 0.45 and c[2] > c[0] + 0.20 and c[2] > c[1] + 0.15
        elif dom == "green":
            color_ok = c[1] > 0.45 and c[1] > c[0] + 0.20 and c[1] > c[2] + 0.20
        else:
            color_ok = _color_dist(c, want) <= 0.25
        clean, mutated = non_targets_clean({target_uid})
        ok = color_ok and clean
        details.update(rgb=[round(v, 3) for v in c], mutated=mutated)
        return ok, ("ok" if ok else f"color={c},mut={mutated}"), details

    if kind == "move_offset":
        pre, post = before.get(target_uid), after.get(target_uid)
        if not pre or not post:
            return False, "target_missing", details
        off = assertion["offset"]
        expected = [pre.position[i] + off[i] for i in range(3)]
        err = _vec_dist(post.position, expected)
        clean, mutated = non_targets_clean({target_uid})
        ok = err <= 0.10 and clean
        details.update(pos=[round(v, 3) for v in post.position], expected=expected, err_m=round(err, 3), mutated=mutated)
        return ok, ("ok" if ok else f"pos_err={err:.2f}m,mut={mutated}"), details

    if kind == "delete":
        gone = target_uid not in after
        clean, mutated = non_targets_clean({target_uid})
        ok = gone and clean
        details.update(deleted=gone, mutated=mutated)
        return ok, ("ok" if ok else f"deleted={gone},mut={mutated}"), details

    if kind == "duplicate":
        created = [o for uid, o in after.items() if uid not in before]
        clean, mutated = non_targets_clean({target_uid})
        ok = len(created) >= 1 and clean
        details.update(created_count=len(created), mutated=mutated)
        return ok, ("ok" if ok else f"created={len(created)},mut={mutated}"), details

    if kind == "has_component":
        post = after.get(target_uid)
        if not post:
            return False, "target_missing", details
        want_comp = assertion["component"]
        has_it = any(want_comp.lower() in c.lower() for c in post.components)
        clean, mutated = non_targets_clean({target_uid})
        ok = has_it and clean
        details.update(components=post.components, mutated=mutated)
        return ok, ("ok" if ok else f"missing_{want_comp},mut={mutated}"), details

    if kind == "create_at":
        created = [o for uid, o in after.items() if uid not in before]
        if not created:
            return False, "nothing_created", details
        want_pt = assertion["point"]
        best = min(created, key=lambda o: math.hypot(o.bounds_center[0] - want_pt[0], o.bounds_center[2] - want_pt[2]))
        horiz_err = math.hypot(best.bounds_center[0] - want_pt[0], best.bounds_center[2] - want_pt[2])
        clean, mutated = non_targets_clean(set())
        ok = horiz_err <= 0.35 and clean
        details.update(created_name=best.name, horiz_err_m=round(horiz_err, 3), mutated=mutated)
        return ok, ("ok" if ok else f"place_err={horiz_err:.2f}m,mut={mutated}"), details

    if kind == "build_craft":
        created = [o for uid, o in after.items() if uid not in before]
        if not created:
            return False, "nothing_created", details
        # Count total parts and distinct materials across everything newly created
        total_parts = sum(1 + o.child_count for o in created)
        total_mats = sum(o.distinct_materials for o in created)
        max_h = max((o.bounds_height for o in created), default=0.0)
        min_parts = int(assertion.get("min_parts", 3))
        h_lo, h_hi = assertion.get("height_range", (0.2, 3.0))
        ok = total_parts >= min_parts and total_mats >= 1 and (h_lo <= max_h <= h_hi)
        details.update(parts=total_parts, distinct_materials=total_mats, height_m=round(max_h, 3))
        return ok, ("ok" if ok else f"parts={total_parts},mats={total_mats},h={max_h:.2f}m"), details

    return False, f"unknown_assertion:{kind}", details


# =============================================================================
# MULTI-DIMENSIONAL 3D ASSET QUALITY ASSESSMENT (0–100, 5 AXES x 20 PTS)
# =============================================================================
def _range_score(val: float, lo: float, hi: float, max_pts: float) -> float:
    if lo <= val <= hi:
        return max_pts
    if val <= 0.0:
        return 0.0
    if val < lo:
        return max(0.0, max_pts * (val / max(lo, 1e-6)))
    over = (val - hi) / max(hi, 1e-6)
    return max(0.0, max_pts * (1.0 - min(1.0, over)))


def evaluate_asset_quality(
    spec: dict,
    before: dict[int, ObjectState],
    after: dict[int, ObjectState],
) -> dict[str, Any]:
    """Objective 5-axis 3D asset quality assessment (0–100) from Unity's live scene graph.

    Dimensions (0–20 pts each):
      1. geometry        - mesh part richness, triangle complexity, custom/procedural meshes
      2. materials       - distinct materials, PBR surface tuning (metallic/smoothness/emission/tex), color variety
      3. hierarchy       - clean single-root organization + descriptive part naming
      4. scale_grounding - realistic real-world height in meters + accurate grounding on y = 0
      5. functional      - colliders, lighting/emission where semantically expected, valid 3D footprint
    """
    created = [o for uid, o in after.items() if uid not in before]
    if not created:
        return {
            "quality_score": 0.0,
            "passed": False,
            "dimensions": {
                "geometry": 0.0,
                "materials": 0.0,
                "hierarchy": 0.0,
                "scale_grounding": 0.0,
                "functional": 0.0,
            },
            "metrics": {
                "root_count": 0,
                "parts": 0,
                "triangles": 0,
                "vertices": 0,
                "custom_meshes": 0,
                "distinct_materials": 0,
                "pbr_materials": 0,
                "distinct_colors": 0,
                "has_emission": False,
                "has_light": False,
                "has_collider": False,
                "meaningful_name_ratio": 0.0,
                "height_m": 0.0,
                "width_m": 0.0,
                "depth_m": 0.0,
                "ground_error_m": 999.0,
            },
            "summary": "Q=0.0/100 (nothing_created)",
        }

    root_count = len(created)
    parts = sum(max(o.mesh_parts, 1 if o.child_count == 0 else 0) for o in created)
    triangles = sum(o.triangle_count for o in created)
    vertices = sum(o.vertex_count for o in created)
    custom_meshes = sum(o.custom_mesh_count for o in created)
    distinct_materials = sum(o.distinct_materials for o in created)
    pbr_materials = sum(o.pbr_material_count for o in created)
    color_keys = {k for o in created for k in o.distinct_color_keys}
    distinct_colors = len(color_keys)
    has_emission = any(o.has_emission for o in created)
    has_light = any(o.has_light for o in created)
    has_collider = any(o.has_collider for o in created)

    all_names = [n for o in created for n in (o.part_names or [o.name])]
    meaningful = sum(1 for n in all_names if n and not _GENERIC_NAME_RE.match(n.strip()))
    meaningful_name_ratio = meaningful / max(1, len(all_names))

    min_x = min(o.bounds_min[0] for o in created)
    min_y = min(o.bounds_min[1] for o in created)
    min_z = min(o.bounds_min[2] for o in created)
    max_x = max(o.bounds_max[0] for o in created)
    max_y = max(o.bounds_max[1] for o in created)
    max_z = max(o.bounds_max[2] for o in created)
    width_m = max(0.0, max_x - min_x)
    height_m = max(0.0, max_y - min_y)
    depth_m = max(0.0, max_z - min_z)
    ground_error_m = abs(min_y - 0.0)

    # 1. Geometry & Detail (0–20): reward custom/procedural craft & triangle fidelity, not raw primitive spam
    target_parts = float(spec.get("target_parts", 8))
    part_pts = 6.0 * min(1.0, parts / max(1.0, min(target_parts, 8.0)))
    tri_pts = 8.0 * min(1.0, math.log10(max(1, triangles)) / 3.6)
    custom_pts = 6.0 * min(1.0, custom_meshes / max(1.0, min(float(parts), 4.0)))
    geometry_score = round(part_pts + tri_pts + custom_pts, 1)

    # 2. Materials & PBR Craft (0–20)
    target_mats = float(spec.get("target_materials", 3))
    target_cols = float(spec.get("target_colors", 3))
    mat_pts = 8.0 * min(1.0, distinct_materials / max(1.0, target_mats))
    pbr_pts = 7.0 * (pbr_materials / max(1, distinct_materials)) if distinct_materials > 0 else 0.0
    col_pts = 5.0 * min(1.0, distinct_colors / max(1.0, target_cols))
    materials_score = round(mat_pts + pbr_pts + col_pts, 1)

    # 3. Hierarchy & Naming (0–20)
    if root_count == 1 and parts >= 2:
        root_pts = 10.0
    elif root_count == 1:
        root_pts = 5.0
    else:
        root_pts = max(0.0, 10.0 - 2.5 * (root_count - 1))
    name_pts = 10.0 * meaningful_name_ratio
    hierarchy_score = round(root_pts + name_pts, 1)

    # 4. Real-World Scale & Grounding (0–20)
    h_lo, h_hi = spec.get("height_range", (0.3, 2.5))
    scale_pts = _range_score(height_m, float(h_lo), float(h_hi), 10.0)
    if ground_error_m <= 0.03:
        ground_pts = 10.0
    elif ground_error_m >= 0.50:
        ground_pts = 0.0
    else:
        ground_pts = 10.0 * (1.0 - (ground_error_m - 0.03) / 0.47)
    scale_grounding_score = round(scale_pts + ground_pts, 1)

    # 5. Functional & Component Completeness (0–20)
    req_light = bool(spec.get("require_light", False))
    req_emission = bool(spec.get("require_emission", False))
    min_fp = float(spec.get("min_footprint_m", 0.15))
    footprint_ok = (width_m >= min_fp and depth_m >= min_fp)
    if req_light:
        functional_score = round(
            (8.0 if has_light else 0.0)
            + (6.0 if has_emission else 0.0)
            + (6.0 if has_collider else 0.0),
            1,
        )
    elif req_emission:
        functional_score = round(
            (8.0 if has_emission else 0.0)
            + (6.0 if has_collider else 0.0)
            + (6.0 if footprint_ok else 0.0),
            1,
        )
    else:
        functional_score = round(
            (10.0 if has_collider else 0.0)
            + (10.0 if footprint_ok else 0.0),
            1,
        )

    total = round(
        geometry_score + materials_score + hierarchy_score + scale_grounding_score + functional_score,
        1,
    )
    return {
        "quality_score": total,
        "passed": total >= 50.0,
        "dimensions": {
            "geometry": geometry_score,
            "materials": materials_score,
            "hierarchy": hierarchy_score,
            "scale_grounding": scale_grounding_score,
            "functional": functional_score,
        },
        "metrics": {
            "root_count": root_count,
            "parts": parts,
            "triangles": triangles,
            "vertices": vertices,
            "custom_meshes": custom_meshes,
            "distinct_materials": distinct_materials,
            "pbr_materials": pbr_materials,
            "distinct_colors": distinct_colors,
            "has_emission": has_emission,
            "has_light": has_light,
            "has_collider": has_collider,
            "meaningful_name_ratio": round(meaningful_name_ratio, 3),
            "height_m": round(height_m, 3),
            "width_m": round(width_m, 3),
            "depth_m": round(depth_m, 3),
            "ground_error_m": round(ground_error_m, 3),
        },
        "summary": (
            f"Q={total:.1f}/100 "
            f"(parts={parts}, tris={triangles}, mats={distinct_materials}, pbr={pbr_materials}, h={height_m:.2f}m)"
        ),
    }
