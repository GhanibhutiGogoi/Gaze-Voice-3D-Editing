using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;

/// <summary>
/// GPU-instanced procedural foliage (meadow grass clumps, wildflowers, courtyard moss/leaf scatter).
/// Uses RenderPipelineManager.beginCameraRendering so instances appear in SceneView, VR headsets,
/// and batchmode QA cameras alike in only a handful of draw calls.
/// </summary>
[ExecuteAlways]
public class StudyInstancedFoliage : MonoBehaviour
{
    private const int BatchSize = 1023;
    private static readonly int BaseColorId = Shader.PropertyToID("_BaseColor");
    private static readonly int ColorId = Shader.PropertyToID("_Color");

    public Material grassMaterial;
    public Material flowerMaterial;
    public Material scatterMaterial;

    [Header("Standalone Single-Room Mode")]
    public bool singleRoomMode = false;
    public float roomExcludeHalfX = 6.2f;
    public float roomExcludeHalfZ = 6.2f;

    private struct Batch
    {
        public Mesh mesh;
        public Material material;
        public Matrix4x4[] matrices;
        public MaterialPropertyBlock props;
        public ShadowCastingMode castShadows;
    }

    private readonly List<Batch> _batches = new List<Batch>(12);
    private readonly List<Mesh> _ownedMeshes = new List<Mesh>(3);
    private bool _built;

    private void OnEnable()
    {
        EnsureBuilt();
        RenderPipelineManager.beginCameraRendering += OnBeginCameraRendering;
    }

    private void OnDisable()
    {
        RenderPipelineManager.beginCameraRendering -= OnBeginCameraRendering;
        ClearMeshes();
        _batches.Clear();
        _built = false;
    }

    private void OnBeginCameraRendering(ScriptableRenderContext context, Camera cam)
    {
        if (cam == null) return;
        RenderNow(cam);
    }

    public void Rebuild()
    {
        ClearMeshes();
        _batches.Clear();
        _built = false;
        EnsureBuilt();
    }

    public void RenderNow(Camera cam)
    {
        if (!_built)
            EnsureBuilt();
        if (_batches.Count == 0)
            return;

        for (int i = 0; i < _batches.Count; i++)
        {
            Batch b = _batches[i];
            if (b.mesh == null || b.material == null || b.matrices == null || b.matrices.Length == 0)
                continue;
            Graphics.DrawMeshInstanced(
                b.mesh,
                0,
                b.material,
                b.matrices,
                b.matrices.Length,
                b.props,
                b.castShadows,
                true,
                0,
                cam);
        }
    }

    private float SampleMeadowHeight(float x, float z)
    {
        float dx, dz;
        if (singleRoomMode)
        {
            dx = Mathf.Max(0f, Mathf.Abs(x) - 8.5f);
            dz = Mathf.Max(0f, Mathf.Abs(z) - 8.5f);
        }
        else
        {
            dx = Mathf.Max(0f, Mathf.Abs(x) - 15.0f);
            dz = z < 0f ? Mathf.Max(0f, -z - 17.0f) : Mathf.Max(0f, z - 15.0f);
        }
        float dist = Mathf.Sqrt(dx * dx + dz * dz);
        float blend = Mathf.SmoothStep(0f, 1f, Mathf.Clamp01(dist / 22.0f));
        float hills = 3.2f * (Mathf.Sin(x * 0.055f + 0.4f) * 0.5f + 0.5f)
                    + 2.8f * (Mathf.Cos(z * 0.048f - 0.7f) * 0.5f + 0.5f)
                    + 2.6f * Mathf.PerlinNoise(x * 0.035f + 13.7f, z * 0.035f + 29.1f);
        return -0.05f + blend * hills;
    }

    private bool InsidePavilionOrApron(float x, float z)
    {
        if (singleRoomMode)
            return Mathf.Abs(x) < roomExcludeHalfX && Mathf.Abs(z) < roomExcludeHalfZ;
        if (Mathf.Abs(x) < 13.4f && z > -7.9f && z < 12.9f) return true;
        if (Mathf.Abs(x) < 6.4f && z > -15.4f && z <= -7.9f) return true;
        return false;
    }

    private void EnsureBuilt()
    {
        if (_built) return;
        _built = true;

        if (grassMaterial != null) grassMaterial.enableInstancing = true;
        if (flowerMaterial != null) flowerMaterial.enableInstancing = true;
        if (scatterMaterial != null) scatterMaterial.enableInstancing = true;

        Mesh grassMesh = BuildMeadowGrassClumpMesh();
        Mesh flowerMesh = BuildWildflowerStalkMesh();
        Mesh scatterMesh = BuildGroundcoverScatterMesh();
        _ownedMeshes.Add(grassMesh);
        _ownedMeshes.Add(flowerMesh);
        _ownedMeshes.Add(scatterMesh);

        var rng = new System.Random(20261227);

        // 3 natural meadow grass color bands (3,600 total clumps across ~6 draw calls)
        var grassBands = new[]
        {
            new List<Matrix4x4>(1300),
            new List<Matrix4x4>(1300),
            new List<Matrix4x4>(1300),
        };
        Color[] grassTints =
        {
            new Color(0.32f, 0.44f, 0.23f), // deep sunlit meadow green
            new Color(0.42f, 0.50f, 0.29f), // warm olive-sage
            new Color(0.55f, 0.54f, 0.34f), // golden dry meadow tip
        };

        int targetGrass = 3600;
        int attempts = 0;
        while (attempts < 40000 && (grassBands[0].Count + grassBands[1].Count + grassBands[2].Count) < targetGrass)
        {
            attempts++;
            float x = (float)(rng.NextDouble() * 88.0 - 44.0);
            float z = (float)(rng.NextDouble() * 84.0 - 38.0);
            if (InsidePavilionOrApron(x, z)) continue;

            // Favor denser tufts in the 13..32m window sightline ring around the pavilion
            float distFromCenter = Mathf.Sqrt(x * x + z * z);
            if (distFromCenter > 34f && rng.NextDouble() > 0.48) continue;

            float y = SampleMeadowHeight(x, z) - 0.01f;
            float yaw = (float)(rng.NextDouble() * 360.0);
            float scaleXZ = 0.78f + (float)rng.NextDouble() * 0.75f;
            float scaleY = 0.72f + (float)rng.NextDouble() * 0.88f;
            float tiltX = (float)(rng.NextDouble() * 8.0 - 4.0);
            float tiltZ = (float)(rng.NextDouble() * 8.0 - 4.0);
            int band = Mathf.PerlinNoise(x * 0.09f + 7.1f, z * 0.09f + 3.4f) < 0.38f ? 0
                     : Mathf.PerlinNoise(x * 0.09f + 7.1f, z * 0.09f + 3.4f) < 0.70f ? 1 : 2;
            grassBands[band].Add(Matrix4x4.TRS(
                new Vector3(x, y, z),
                Quaternion.Euler(tiltX, yaw, tiltZ),
                new Vector3(scaleXZ, scaleY, scaleXZ)));
        }

        if (grassMaterial != null)
        {
            for (int b = 0; b < grassBands.Length; b++)
                AddChunkedBatches(grassMesh, grassMaterial, grassBands[b], grassTints[b], ShadowCastingMode.Off);
        }

        // 450 wildflower clusters around the sunny meadow edges
        var flowerMats = new List<Matrix4x4>(460);
        attempts = 0;
        while (attempts < 12000 && flowerMats.Count < 450)
        {
            attempts++;
            float x = (float)(rng.NextDouble() * 72.0 - 36.0);
            float z = (float)(rng.NextDouble() * 68.0 - 32.0);
            if (InsidePavilionOrApron(x, z)) continue;
            float y = SampleMeadowHeight(x, z) - 0.01f;
            float yaw = (float)(rng.NextDouble() * 360.0);
            float s = 0.75f + (float)rng.NextDouble() * 0.58f;
            flowerMats.Add(Matrix4x4.TRS(new Vector3(x, y, z), Quaternion.Euler(0f, yaw, 0f), new Vector3(s, s, s)));
        }
        if (flowerMaterial != null)
            AddChunkedBatches(flowerMesh, flowerMaterial, flowerMats, new Color(0.96f, 0.92f, 0.80f), ShadowCastingMode.Off);

        // Groundcover / clover / fallen-leaf scatter strictly outside building footprints
        var scatterMats = new List<Matrix4x4>(200);
        if (singleRoomMode)
        {
            float padX = roomExcludeHalfX + 0.25f;
            float padZ = roomExcludeHalfZ + 0.25f;
            for (int i = 0; i < 96; i++)
            {
                int side = i % 4;
                float u = (float)(rng.NextDouble() * 2.0 - 1.0);
                float off = (float)rng.NextDouble() * 0.95f;
                float x, z;
                if (side == 0) { x = u * padX; z = padZ + off; }
                else if (side == 1) { x = u * padX; z = -padZ - off; }
                else if (side == 2) { x = padX + off; z = u * padZ; }
                else { x = -padX - off; z = u * padZ; }
                scatterMats.Add(Matrix4x4.TRS(
                    new Vector3(x, SampleMeadowHeight(x, z) + 0.01f, z),
                    Quaternion.Euler(0f, (float)rng.NextDouble() * 360f, 0f),
                    Vector3.one * (0.65f + (float)rng.NextDouble() * 0.70f)));
            }
        }
        else
        {
            Vector2[] planterCenters =
            {
                new Vector2(-2.55f, -4.6f), new Vector2(2.55f, -4.6f),
                new Vector2(-2.55f, 4.2f),  new Vector2(2.55f, 4.2f),
            };
            for (int p = 0; p < planterCenters.Length; p++)
            {
                Vector2 c = planterCenters[p];
                for (int i = 0; i < 18; i++)
                {
                    float r = 0.14f + (float)rng.NextDouble() * 0.34f;
                    float a = (float)(rng.NextDouble() * Mathf.PI * 2f);
                    scatterMats.Add(Matrix4x4.TRS(
                        new Vector3(c.x + Mathf.Cos(a) * r, 0.435f, c.y + Mathf.Sin(a) * r),
                        Quaternion.Euler(0f, (float)rng.NextDouble() * 360f, 0f),
                        Vector3.one * (0.55f + (float)rng.NextDouble() * 0.55f)));
                }
            }
            for (int i = 0; i < 108; i++)
            {
                // Keep courtyard flagstones spotless — place scatter strictly along the outer gravel curb blending into meadow.
                float x = (float)(rng.NextDouble() * 26.8 - 13.4);
                float z = (i % 2 == 0) ? (12.68f + (float)rng.NextDouble() * 0.65f) : (-7.85f - (float)rng.NextDouble() * 0.45f);
                if (Mathf.Abs(x) < 6.4f && z < -7.5f) z = -15.25f - (float)rng.NextDouble() * 0.45f;
                scatterMats.Add(Matrix4x4.TRS(
                    new Vector3(x, -0.025f, z),
                    Quaternion.Euler(0f, (float)rng.NextDouble() * 360f, 0f),
                    Vector3.one * (0.65f + (float)rng.NextDouble() * 0.70f)));
            }
        }
        if (scatterMaterial != null)
            AddChunkedBatches(scatterMesh, scatterMaterial, scatterMats, new Color(0.45f, 0.49f, 0.31f), ShadowCastingMode.Off);
    }

    private void AddChunkedBatches(Mesh mesh, Material mat, List<Matrix4x4> all, Color tint, ShadowCastingMode cast)
    {
        for (int i = 0; i < all.Count; i += BatchSize)
        {
            int count = Mathf.Min(BatchSize, all.Count - i);
            var arr = new Matrix4x4[count];
            all.CopyTo(i, arr, 0, count);
            var props = new MaterialPropertyBlock();
            props.SetColor(BaseColorId, tint);
            props.SetColor(ColorId, tint);
            _batches.Add(new Batch
            {
                mesh = mesh,
                material = mat,
                matrices = arr,
                props = props,
                castShadows = cast,
            });
        }
    }

    private void ClearMeshes()
    {
        for (int i = 0; i < _ownedMeshes.Count; i++)
        {
            if (_ownedMeshes[i] != null)
                DestroyImmediate(_ownedMeshes[i]);
        }
        _ownedMeshes.Clear();
    }

    private static Mesh BuildMeadowGrassClumpMesh()
    {
        const int blades = 12;
        const int segs = 3;
        var verts = new List<Vector3>(blades * (segs + 1) * 2);
        var norms = new List<Vector3>(blades * (segs + 1) * 2);
        var uvs = new List<Vector2>(blades * (segs + 1) * 2);
        var tris = new List<int>(blades * segs * 12); // double-sided

        var rng = new System.Random(101);
        for (int b = 0; b < blades; b++)
        {
            float ang = b * (Mathf.PI * 2f / blades) + (float)(rng.NextDouble() * 0.45 - 0.22);
            float rad = 0.04f + (float)rng.NextDouble() * 0.16f;
            Vector3 root = new Vector3(Mathf.Cos(ang) * rad, 0f, Mathf.Sin(ang) * rad);
            Vector3 dir = new Vector3(Mathf.Cos(ang), 0f, Mathf.Sin(ang));
            Vector3 side = new Vector3(-dir.z, 0f, dir.x);
            float h = 0.28f + (float)rng.NextDouble() * 0.24f;
            float baseW = 0.026f + (float)rng.NextDouble() * 0.016f;
            float bend = 0.10f + (float)rng.NextDouble() * 0.14f;

            int vStart = verts.Count;
            for (int s = 0; s <= segs; s++)
            {
                float t = s / (float)segs;
                float w = baseW * (1f - t * 0.90f);
                Vector3 spine = root + Vector3.up * (h * t) + dir * (bend * t * t);
                Vector3 n = (Vector3.up * 0.85f + dir * 0.25f).normalized;
                verts.Add(spine - side * w);
                verts.Add(spine + side * w);
                norms.Add(n);
                norms.Add(n);
                uvs.Add(new Vector2(0f, t));
                uvs.Add(new Vector2(1f, t));
            }

            for (int s = 0; s < segs; s++)
            {
                int i0 = vStart + s * 2;
                int i1 = i0 + 1;
                int i2 = i0 + 2;
                int i3 = i0 + 3;
                tris.Add(i0); tris.Add(i2); tris.Add(i1);
                tris.Add(i1); tris.Add(i2); tris.Add(i3);
                tris.Add(i0); tris.Add(i1); tris.Add(i2);
                tris.Add(i1); tris.Add(i3); tris.Add(i2);
            }
        }

        var m = new Mesh { name = "MeadowGrassClump_Instanced" };
        m.SetVertices(verts);
        m.SetNormals(norms);
        m.SetUVs(0, uvs);
        m.SetTriangles(tris, 0);
        m.RecalculateBounds();
        return m;
    }

    private static Mesh BuildWildflowerStalkMesh()
    {
        var verts = new List<Vector3>(160);
        var norms = new List<Vector3>(160);
        var tris = new List<int>(240);
        var rng = new System.Random(202);

        for (int f = 0; f < 5; f++)
        {
            float ang = f * (Mathf.PI * 2f / 5f) + (float)(rng.NextDouble() * 0.5);
            float r = 0.05f + (float)rng.NextDouble() * 0.14f;
            float h = 0.34f + (float)rng.NextDouble() * 0.16f;
            Vector3 head = new Vector3(Mathf.Cos(ang) * (r + 0.06f), h, Mathf.Sin(ang) * (r + 0.06f));
            Vector3 root = new Vector3(Mathf.Cos(ang) * r, 0f, Mathf.Sin(ang) * r);
            Vector3 side = new Vector3(-Mathf.Sin(ang), 0f, Mathf.Cos(ang));

            // Slender crossed stem quad
            int st = verts.Count;
            verts.Add(root - side * 0.008f); verts.Add(root + side * 0.008f);
            verts.Add(head - side * 0.005f); verts.Add(head + side * 0.005f);
            for (int k = 0; k < 4; k++) norms.Add(Vector3.up);
            tris.Add(st); tris.Add(st + 2); tris.Add(st + 1);
            tris.Add(st + 1); tris.Add(st + 2); tris.Add(st + 3);
            tris.Add(st); tris.Add(st + 1); tris.Add(st + 2);
            tris.Add(st + 1); tris.Add(st + 3); tris.Add(st + 2);

            // Delicate upward-facing 5-petal blossom disc
            int center = verts.Count;
            verts.Add(head + Vector3.up * 0.006f);
            norms.Add(Vector3.up);
            float petalR = 0.036f + (float)rng.NextDouble() * 0.016f;
            for (int p = 0; p < 5; p++)
            {
                float pa = p * Mathf.PI * 2f / 5f;
                verts.Add(head + new Vector3(Mathf.Cos(pa) * petalR, 0f, Mathf.Sin(pa) * petalR));
                norms.Add(Vector3.up);
            }
            for (int p = 0; p < 5; p++)
            {
                int a = center + 1 + p;
                int b = center + 1 + (p + 1) % 5;
                tris.Add(center); tris.Add(b); tris.Add(a);
                tris.Add(center); tris.Add(a); tris.Add(b);
            }
        }

        var m = new Mesh { name = "WildflowerStalk_Instanced" };
        m.SetVertices(verts);
        m.SetNormals(norms);
        m.SetTriangles(tris, 0);
        m.RecalculateBounds();
        return m;
    }

    private static Mesh BuildGroundcoverScatterMesh()
    {
        var verts = new List<Vector3>(80);
        var norms = new List<Vector3>(80);
        var tris = new List<int>(120);
        var rng = new System.Random(303);

        for (int c = 0; c < 6; c++)
        {
            float ang = c * (Mathf.PI * 2f / 6f) + (float)(rng.NextDouble() * 0.4);
            float r = 0.02f + (float)rng.NextDouble() * 0.14f;
            Vector3 p = new Vector3(Mathf.Cos(ang) * r, 0.008f + (float)rng.NextDouble() * 0.02f, Mathf.Sin(ang) * r);
            float sz = 0.04f + (float)rng.NextDouble() * 0.035f;
            Vector3 right = new Vector3(Mathf.Cos(ang), 0.12f, Mathf.Sin(ang)).normalized * sz;
            Vector3 fwd = new Vector3(-Mathf.Sin(ang), 0.08f, Mathf.Cos(ang)).normalized * sz;

            int v0 = verts.Count;
            verts.Add(p - right - fwd);
            verts.Add(p + right - fwd);
            verts.Add(p + right + fwd);
            verts.Add(p - right + fwd);
            for (int k = 0; k < 4; k++) norms.Add(Vector3.up);
            tris.Add(v0); tris.Add(v0 + 2); tris.Add(v0 + 1);
            tris.Add(v0); tris.Add(v0 + 3); tris.Add(v0 + 2);
            tris.Add(v0); tris.Add(v0 + 1); tris.Add(v0 + 2);
            tris.Add(v0); tris.Add(v0 + 2); tris.Add(v0 + 3);
        }

        var m = new Mesh { name = "GroundcoverScatter_Instanced" };
        m.SetVertices(verts);
        m.SetNormals(norms);
        m.SetTriangles(tris, 0);
        m.RecalculateBounds();
        return m;
    }
}
