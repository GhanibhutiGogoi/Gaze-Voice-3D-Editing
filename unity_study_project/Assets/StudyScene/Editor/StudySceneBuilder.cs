using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Rendering.Universal;
using UnityEngine.SceneManagement;
using Object = UnityEngine.Object;

/// <summary>
/// Builds and maintains the 5 standalone sunlit pavilion scenes (W0 warm-up + T1–T4 tasks)
/// for the Gaze-Voice 3D Editing user study.
/// </summary>
public static class StudySceneBuilder
{
    public const string ScenePath = "Assets/Scenes/GazeVoice VR.unity";
    public const string PristineScenePath = "Assets/Scenes/StudyExperiment_Pristine.unity";
    public const string PristineDir = "Assets/Scenes/Pristine";
    public const string SceneW0Path = "Assets/Scenes/GazeVoice VR.unity";
    public const string SceneT1Path = "Assets/Scenes/Study_T1_Vases.unity";
    public const string SceneT2Path = "Assets/Scenes/Study_T2_Sofa.unity";
    public const string SceneT3Path = "Assets/Scenes/Study_T3_Chairs.unity";
    public const string SceneT4Path = "Assets/Scenes/Study_T4_Desk.unity";
    public const string StudyRoot = "Assets/StudyScene";
    public const string ModelsDir = StudyRoot + "/Models";
    public const string TexturesDir = StudyRoot + "/Textures";
    public const string SignsDir = StudyRoot + "/Textures/Signs";
    public const string MaterialsDir = StudyRoot + "/Materials";
    public const string SettingsDir = StudyRoot + "/Settings";
    public const string PostProcessPath = SettingsDir + "/StudyPostProcessProfile.asset";
    public const string SkyboxMatPath = MaterialsDir + "/Mat_StudySkybox.mat";

    public static string GetQaOutputDir()
    {
        string env = Environment.GetEnvironmentVariable("GAZEVOICE_QA_DIR");
        return !string.IsNullOrWhiteSpace(env) ? env : Path.Combine(Path.GetTempPath(), "gazevoice_study_qa");
    }

    public readonly struct SceneSpec
    {
        public readonly string Id;
        public readonly string ScenePath;
        public readonly string PristinePath;
        public readonly float HalfX;
        public readonly float HalfZ;
        public readonly Vector3 SpawnPos;
        public readonly Vector3 LookTarget;
        public readonly string QaFileName;
        public readonly Vector3 QaCamPos;
        public readonly Vector3 QaCamTarget;
        public readonly float QaFov;

        public SceneSpec(string id, string scenePath, float halfX, float halfZ,
            Vector3 spawnPos, Vector3 lookTarget, string qaFileName,
            Vector3 qaCamPos, Vector3 qaCamTarget, float qaFov)
        {
            Id = id;
            ScenePath = scenePath;
            PristinePath = $"{PristineDir}/{Path.GetFileName(scenePath)}";
            HalfX = halfX;
            HalfZ = halfZ;
            SpawnPos = spawnPos;
            LookTarget = lookTarget;
            QaFileName = qaFileName;
            QaCamPos = qaCamPos;
            QaCamTarget = qaCamTarget;
            QaFov = qaFov;
        }
    }

    public static readonly SceneSpec[] StudyScenes =
    {
        new SceneSpec("W0", SceneW0Path, 3.4f, 3.2f,
            new Vector3(0.0f, 0f, -2.05f), new Vector3(0.0f, 0.95f, 1.15f),
            "qa_w0.png", new Vector3(0.0f, 1.56f, -2.25f), new Vector3(0.0f, 0.95f, 1.15f), 62f),
        new SceneSpec("T1", SceneT1Path, 4.1f, 4.1f,
            new Vector3(2.0f, 0f, 0.0f), new Vector3(-2.0f, 1.05f, 0.0f),
            "qa_t1.png", new Vector3(2.35f, 1.48f, 0.65f), new Vector3(-2.0f, 1.05f, 0.15f), 58f),
        new SceneSpec("T2", SceneT2Path, 4.1f, 4.1f,
            new Vector3(0.0f, 0f, -2.7f), new Vector3(0.0f, 0.72f, 1.0f),
            "qa_t2.png", new Vector3(0.55f, 1.54f, -3.15f), new Vector3(0.10f, 0.88f, 0.90f), 64f),
        new SceneSpec("T3", SceneT3Path, 4.1f, 4.1f,
            new Vector3(0.0f, 0f, -3.1f), new Vector3(0.0f, 0.65f, 1.0f),
            "qa_t3.png", new Vector3(0.0f, 1.78f, -3.55f), new Vector3(0.15f, 0.72f, 1.0f), 66f),
        new SceneSpec("T4", SceneT4Path, 4.1f, 4.1f,
            new Vector3(-1.6f, 0f, 0.0f), new Vector3(1.9f, 0.90f, 0.0f),
            "qa_t4.png", new Vector3(-1.75f, 1.52f, -0.55f), new Vector3(1.9f, 0.90f, -0.10f), 60f),
    };

    const float WallH = 3.60f;
    const float WallT = 0.24f;
    const float ArchH = 3.00f;
    const float FloorThickness = 0.12f;
    const float RoofThickness = 0.24f;
    const int IgnoreRaycastLayer = 2;

    static readonly Color WarmPlaster = new Color(0.93f, 0.91f, 0.87f);
    static readonly Color ExteriorStucco = new Color(0.89f, 0.86f, 0.80f);
    static readonly Color DarkBronze = new Color(0.14f, 0.13f, 0.12f);
    static readonly Color SoftBrass = new Color(0.76f, 0.63f, 0.40f);
    static readonly Color WarmOakTint = new Color(0.76f, 0.62f, 0.44f);
    static readonly Color CedarTint = new Color(0.62f, 0.40f, 0.24f);
    static readonly Color WalnutTint = new Color(0.36f, 0.25f, 0.17f);
    static readonly Color StoneTint = new Color(0.80f, 0.78f, 0.74f);
    static readonly Color SoilTint = new Color(0.20f, 0.15f, 0.11f);
    static readonly Color GlassTint = new Color(0.84f, 0.92f, 0.96f, 0.06f);
    static readonly Color PoolWaterTint = new Color(0.1098f, 0.2039f, 0.2392f, 1.0f); // #1C343D

    static Dictionary<string, Material> _matCache;
    static Shader _litShader;

    // -------------------------------------------------------------------------
    // Headless Batchmode Entrypoints
    // -------------------------------------------------------------------------

    public static void BuildAndRenderQABatch()
    {
        try
        {
            BuildAllScenesInternal(savePristine: true, qaOutputDir: GetQaOutputDir());
            InvokeGazeVoiceVRSetup();
            RegisterAllScenesInBuildSettings();
            AssetDatabase.SaveAssets();
            Debug.Log("[StudySceneBuilder] BuildAndRenderQABatch completed cleanly for all 5 standalone scenes.");
        }
        catch (Exception ex)
        {
            Debug.LogException(ex);
            if (Application.isBatchMode)
                EditorApplication.Exit(1);
        }
    }

    public static void RenderQABatch()
    {
        try
        {
            string outDir = GetQaOutputDir();
            foreach (var spec in StudyScenes)
            {
                if (!File.Exists(spec.ScenePath)) continue;
                EditorSceneManager.OpenScene(spec.ScenePath, OpenSceneMode.Single);
                RenderSingleRoomQA(spec, outDir);
            }
            if (File.Exists(SceneW0Path))
                EditorSceneManager.OpenScene(SceneW0Path, OpenSceneMode.Single);
            Debug.Log("[StudySceneBuilder] RenderQABatch completed cleanly.");
        }
        catch (Exception ex)
        {
            Debug.LogException(ex);
            if (Application.isBatchMode)
                EditorApplication.Exit(1);
        }
    }

    // -------------------------------------------------------------------------
    // Menu Items
    // -------------------------------------------------------------------------

    [MenuItem("GazeVoice Study/Rebuild All 5 Study Scenes", priority = 10)]
    public static void MenuRebuild()
    {
        if (!EditorSceneManager.SaveCurrentModifiedScenesIfUserWantsTo())
            return;
        BuildAllScenesInternal(savePristine: true, qaOutputDir: null);
        InvokeGazeVoiceVRSetup();
        RegisterAllScenesInBuildSettings();
        AssetDatabase.SaveAssets();
        FocusHomeViewpoint();
    }

    [MenuItem("GazeVoice Study/Reset Current Scene to Pristine", priority = 11)]
    public static void MenuResetCurrentToPristine()
    {
        string activePath = SceneManager.GetActiveScene().path.Replace('\\', '/');
        var spec = StudyScenes.FirstOrDefault(s => string.Equals(s.ScenePath, activePath, StringComparison.OrdinalIgnoreCase));
        if (string.IsNullOrEmpty(spec.ScenePath))
            spec = StudyScenes[0];
        if (!EditorSceneManager.SaveCurrentModifiedScenesIfUserWantsTo())
            return;
        RestoreSceneFromPristine(spec, openAfter: true);
    }

    [MenuItem("GazeVoice Study/Reset ALL Study Scenes to Pristine", priority = 12)]
    public static void MenuResetAllToPristine()
    {
        if (!EditorSceneManager.SaveCurrentModifiedScenesIfUserWantsTo())
            return;
        foreach (var spec in StudyScenes)
            RestoreSceneFromPristine(spec, openAfter: false);
        if (File.Exists(SceneW0Path))
            EditorSceneManager.OpenScene(SceneW0Path, OpenSceneMode.Single);
        RegisterAllScenesInBuildSettings();
        FocusHomeViewpoint();
    }

    [MenuItem("GazeVoice Study/Open W0 — Warm-Up", priority = 30)]
    public static void MenuOpenW0() => OpenStudySceneMenu(StudyScenes[0]);

    [MenuItem("GazeVoice Study/Open T1 — Vases", priority = 31)]
    public static void MenuOpenT1() => OpenStudySceneMenu(StudyScenes[1]);

    [MenuItem("GazeVoice Study/Open T2 — Sofa", priority = 32)]
    public static void MenuOpenT2() => OpenStudySceneMenu(StudyScenes[2]);

    [MenuItem("GazeVoice Study/Open T3 — Chairs", priority = 33)]
    public static void MenuOpenT3() => OpenStudySceneMenu(StudyScenes[3]);

    [MenuItem("GazeVoice Study/Open T4 — Desk", priority = 34)]
    public static void MenuOpenT4() => OpenStudySceneMenu(StudyScenes[4]);

    [MenuItem("GazeVoice Study/Toggle Ceilings (2D Top-Down View)", priority = 50)]
    public static void MenuToggleCeilings()
    {
        GameObject ceilings = GameObject.Find("Architecture/Ceilings");
        if (ceilings == null)
        {
            Transform arch = GameObject.Find("Architecture")?.transform;
            if (arch != null)
            {
                Transform child = arch.Find("Ceilings");
                if (child != null) ceilings = child.gameObject;
            }
        }
        if (ceilings == null)
        {
            Debug.LogWarning("[StudySceneBuilder] Could not find Architecture/Ceilings in the active scene.");
            return;
        }
        bool next = !ceilings.activeSelf;
        Undo.RecordObject(ceilings, "Toggle Ceilings");
        ceilings.SetActive(next);
        Debug.Log($"[StudySceneBuilder] Architecture/Ceilings active = {next}");
    }

    [MenuItem("GazeVoice Study/Render QA Previews (All 5 Scenes)", priority = 60)]
    public static void MenuRenderQA()
    {
        string outDir = GetQaOutputDir();
        foreach (var spec in StudyScenes)
        {
            if (!File.Exists(spec.ScenePath)) continue;
            EditorSceneManager.OpenScene(spec.ScenePath, OpenSceneMode.Single);
            RenderSingleRoomQA(spec, outDir);
        }
        if (File.Exists(SceneW0Path))
            EditorSceneManager.OpenScene(SceneW0Path, OpenSceneMode.Single);
        EditorUtility.RevealInFinder(outDir);
    }

    static void OpenStudySceneMenu(SceneSpec spec)
    {
        if (!File.Exists(spec.ScenePath))
        {
            EditorUtility.DisplayDialog("Scene Missing",
                $"{spec.ScenePath} does not exist yet. Run 'GazeVoice Study > Rebuild All 5 Study Scenes' first.", "OK");
            return;
        }
        if (!EditorSceneManager.SaveCurrentModifiedScenesIfUserWantsTo())
            return;
        EditorSceneManager.OpenScene(spec.ScenePath, OpenSceneMode.Single);
        FocusHomeViewpoint();
    }

    static void RestoreSceneFromPristine(SceneSpec spec, bool openAfter)
    {
        string src = File.Exists(spec.PristinePath) ? spec.PristinePath
            : (spec.Id == "W0" && File.Exists(PristineScenePath) ? PristineScenePath : null);
        if (src == null)
        {
            Debug.LogWarning($"[StudySceneBuilder] Pristine backup missing for {spec.ScenePath}.");
            return;
        }
        Directory.CreateDirectory(Path.GetDirectoryName(spec.ScenePath));
        File.Copy(src, spec.ScenePath, overwrite: true);
        AssetDatabase.ImportAsset(spec.ScenePath, ImportAssetOptions.ForceUpdate);
        if (openAfter)
        {
            EditorSceneManager.OpenScene(spec.ScenePath, OpenSceneMode.Single);
            FocusHomeViewpoint();
        }
        Debug.Log($"[StudySceneBuilder] Reset {spec.ScenePath} from pristine snapshot.");
    }

    static void FocusHomeViewpoint()
    {
        SceneView sv = SceneView.lastActiveSceneView;
        if (sv == null) return;
        var walk = Object.FindAnyObjectByType<StudyDesktopWalk>();
        if (walk != null && walk.useHomeViewpoint)
        {
            Vector3 eye = walk.homePosition + new Vector3(0f, walk.eyeHeight, 0f);
            sv.LookAtDirect(walk.homeLookTarget, Quaternion.LookRotation(walk.homeLookTarget - eye), Vector3.Distance(eye, walk.homeLookTarget));
            sv.Repaint();
            return;
        }
        if (StudyDesktopWalk.RoomViewpoints.Length > 0)
        {
            var vp = StudyDesktopWalk.RoomViewpoints[0];
            Vector3 eye = vp.Position + new Vector3(0f, 1.62f, 0f);
            sv.LookAtDirect(vp.LookTarget, Quaternion.LookRotation(vp.LookTarget - eye), Vector3.Distance(eye, vp.LookTarget));
            sv.Repaint();
        }
    }

    // -------------------------------------------------------------------------
    // Core Standalone Scene Construction (W0 + T1–T4)
    // -------------------------------------------------------------------------

    static void BuildAllScenesInternal(bool savePristine, string qaOutputDir)
    {
        EnsureFolder("Assets/Scenes");
        EnsureFolder(PristineDir);
        EnsureFolder(StudyRoot);
        EnsureFolder(MaterialsDir);
        EnsureFolder(SettingsDir);

        ReimportNpotTexturesIfNeeded();

        _matCache = new Dictionary<string, Material>(StringComparer.OrdinalIgnoreCase);
        _litShader = Shader.Find("Universal Render Pipeline/Lit") ?? Shader.Find("Standard");

        ConfigureURPAssets();
        VolumeProfile ppProfile = CreateOrUpdatePostProcessProfile();
        Material skyboxMat = CreateOrUpdateSkyboxMaterial();

        // Build shared single-room meadow mesh once (flat inside [-8.5, 8.5]^2, UV2 generated)
        Mesh meadowMesh = BuildSingleRoomMeadowMesh(120f, 120f, 80);
        string meadowPath = SettingsDir + "/MeadowTerrain_SingleRoom.asset";
        AssetDatabase.DeleteAsset(meadowPath);
        AssetDatabase.CreateAsset(meadowMesh, meadowPath);
        AssetDatabase.SaveAssets();

        foreach (var spec in StudyScenes)
        {
            BuildStandaloneScene(spec, skyboxMat, ppProfile, meadowMesh, savePristine, qaOutputDir);
        }

        RegisterAllScenesInBuildSettings();

        // Leave W0 open as the active default scene
        if (File.Exists(SceneW0Path))
            EditorSceneManager.OpenScene(SceneW0Path, OpenSceneMode.Single);

        AssetDatabase.SaveAssets();
        Debug.Log("[StudySceneBuilder] Built, baked GI, and saved all 5 standalone study scenes.");
    }

    static void BuildStandaloneScene(SceneSpec spec, Material skyboxMat, VolumeProfile ppProfile,
        Mesh meadowMesh, bool savePristine, string qaOutputDir)
    {
        Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);

        Transform envRoot = NewGroup("Environment");
        Transform archRoot = NewGroup("Architecture");
        Transform floorsRoot = NewGroup("Floors", archRoot);
        Transform wallsRoot = NewGroup("Walls", archRoot);
        Transform windowsRoot = NewGroup("Windows", archRoot);
        Transform ceilingsRoot = NewGroup("Ceilings", archRoot);
        Transform trimRoot = NewGroup("TrimAndAccents", archRoot);
        Transform lightingRoot = NewGroup("Lighting");
        Transform propsRoot = NewGroup("Rooms");
        Transform signageRoot = NewGroup("Signage");

        SetupAtmosphereAndLights(skyboxMat, ppProfile, lightingRoot);

        // Shared PBR materials
        Material matWall = GetOrMakeMat("Mat_WallPlaster", "Plaster", WarmPlaster, 0.14f, 0f, new Vector2(2.2f, 1.2f), 0.35f, imperfectionScale: 0.20f);
        Material matFloor = GetOrMakeMat("Mat_GalleryFloor", "Travertine", new Color(0.95f, 0.93f, 0.90f), 0.36f, 0f, new Vector2(3.0f, 3.0f), 0.46f, imperfectionScale: 0.22f);
        Material matOak = GetOrMakeMat("Mat_WarmOak", "OakWood", new Color(0.96f, 0.92f, 0.87f), 0.42f, 0f, new Vector2(1.4f, 1.4f), 0.45f, imperfectionScale: 0.18f);
        Material matWalnut = GetOrMakeMat("Mat_WalnutWood", "WalnutWood", new Color(0.98f, 0.95f, 0.92f), 0.48f, 0f, new Vector2(1.4f, 1.4f), 0.52f, imperfectionScale: 0.20f);
        Material matLimestone = GetOrMakeMat("Mat_Limestone", "Travertine", StoneTint, 0.26f, 0f, new Vector2(1.8f, 1.0f), 0.44f, imperfectionScale: 0.24f);
        Material matBronze = GetOrMakeMat("Mat_DarkBronze", "Metal_Brushed", DarkBronze, 0.58f, 0.86f, new Vector2(2f, 2f), 0.35f, imperfectionScale: 0.24f);
        Material matBrass = GetOrMakeMat("Mat_SoftBrass", "Metal_Brushed", SoftBrass, 0.72f, 0.90f, new Vector2(2f, 2f), 0.28f, imperfectionScale: 0.22f);
        Material matCeiling = GetOrMakeMat("Mat_CeilingPlaster", "Plaster", new Color(0.96f, 0.95f, 0.92f), 0.08f, 0f, new Vector2(3.0f, 3.0f), 0.20f, imperfectionScale: 0.14f);
        Material matRoofExt = GetOrMakeMat("Mat_RoofMembrane", null, new Color(0.42f, 0.41f, 0.39f), 0.14f, 0f, Vector2.one, 0f, imperfectionScale: 0.22f);
        Material matGlass = GetOrMakeGlassMat("Mat_WindowGlass", new Color(0.84f, 0.92f, 0.96f, 0.08f));
        Material matBark = GetOrMakeMat("Mat_TreeBark", "TreeBark", new Color(0.92f, 0.88f, 0.84f), 0.12f, 0f, new Vector2(2.0f, 4.0f), 0.70f);
        Material matFoliage = LoadTexture("LeafCluster") != null
            ? GetOrMakeCutoutMat("Mat_TreeLeaves", "LeafCluster", new Color(0.95f, 0.96f, 0.92f), 0.18f, 0.42f)
            : GetOrMakeMat("Mat_Foliage", "Foliage", new Color(0.94f, 0.96f, 0.92f), 0.18f, 0f, new Vector2(2.0f, 2.0f), 0.40f);
        Material matOrnamentalGrass = LoadTexture("OrnamentalGrass") != null
            ? GetOrMakeCutoutMat("Mat_OrnamentalGrass", "OrnamentalGrass", new Color(0.94f, 0.94f, 0.88f), 0.16f, 0.42f)
            : matFoliage;
        Material matGravel = LoadTexture("GravelApron") != null
            ? GetOrMakeMat("Mat_GravelApron", "GravelApron", new Color(0.95f, 0.93f, 0.89f), 0.10f, 0f, new Vector2(3.5f, 3.5f), 0.65f)
            : GetOrMakeMat("Mat_GravelApron", "CourtyardPaver", new Color(0.67f, 0.64f, 0.59f), 0.08f, 0f, new Vector2(4.0f, 4.0f), 0.60f);
        Material matBoulder = GetOrMakeMat("Mat_GardenBoulder", "Travertine", new Color(0.56f, 0.55f, 0.52f), 0.14f, 0f, new Vector2(1.5f, 1.5f), 0.55f);
        Material matGrass = GetOrMakeMat("Mat_GrassMeadow", "GrassMeadow", new Color(0.95f, 0.96f, 0.92f), 0.08f, 0f, new Vector2(18f, 18f), 0.45f);
        Material matLampEmit = GetOrMakeEmissiveMat("Mat_WarmDiffuser", new Color(1f, 0.95f, 0.86f), new Color(1.0f, 0.88f, 0.68f) * 2.8f);
        Material matRug = GetOrMakeMat("Mat_WoolRug", "WoolRug", new Color(0.95f, 0.93f, 0.90f), 0.06f, 0f, new Vector2(3.5f, 2.5f), 0.55f);

        float hx = spec.HalfX, hz = spec.HalfZ;

        // 1. Standalone landscape, exterior apron & flora (keep W0 serene & uncluttered)
        BuildSingleRoomLandscape(envRoot, meadowMesh, matGrass, matBark, matFoliage);
        BuildSingleRoomExteriorGrounding(envRoot, hx, hz, matGravel, matLimestone, matFoliage, matOrnamentalGrass, matBoulder);
        if (spec.Id != "W0")
            BuildSingleRoomAtmosphereFX(envRoot, spec.Id);

        StudyAtmosphereDynamics dynamics = envRoot.gameObject.GetComponent<StudyAtmosphereDynamics>();
        if (dynamics == null) dynamics = envRoot.gameObject.AddComponent<StudyAtmosphereDynamics>();
        dynamics.poolWaterMaterial = null;

        StudyInstancedFoliage instanced = envRoot.gameObject.GetComponent<StudyInstancedFoliage>();
        if (instanced == null) instanced = envRoot.gameObject.AddComponent<StudyInstancedFoliage>();
        instanced.singleRoomMode = true;
        instanced.roomExcludeHalfX = hx + 1.8f;
        instanced.roomExcludeHalfZ = hz + 1.8f;
        instanced.grassMaterial = GetOrMakeInstancedMat("Mat_InstancedGrass", new Color(0.95f, 0.96f, 0.90f), 0.16f);
        instanced.flowerMaterial = GetOrMakeInstancedMat("Mat_InstancedWildflower", new Color(0.98f, 0.94f, 0.84f), 0.22f);
        instanced.scatterMaterial = GetOrMakeInstancedMat("Mat_InstancedGroundcover", new Color(0.85f, 0.88f, 0.78f), 0.14f);
        instanced.Rebuild();

        // 2. Enclosed room shell (floor, 4 walls, windows, crown coves, roof with skylight)
        CreateFloorSlab($"Floor_{spec.Id}", -hx - 0.12f, hx + 0.12f, -hz - 0.12f, hz + 0.12f, matFloor, floorsRoot);
        CreateRoofWithSkylight($"Roof_{spec.Id}", -hx - 0.34f, hx + 0.34f, -hz - 0.34f, hz + 0.34f,
            0.0f, 0.0f, 2.6f, 2.0f, matCeiling, matRoofExt, matOak, matBronze, matGlass, ceilingsRoot);
        AddSingleRoomCrownCoves(spec.Id, -hx, hx, -hz, hz, trimRoot, matOak);

        Color skyBounce = new Color(0.86f, 0.93f, 1.0f);
        float skyIntensity = spec.Id == "T4" ? 2.15f : 2.00f;
        AddBakedAreaLight($"SkylightArea_{spec.Id}", new Vector3(0f, WallH + 0.06f, 0f),
            Quaternion.Euler(90f, 0f, 0f), new Vector2(2.4f, 1.8f), skyBounce, skyIntensity, 9.5f, lightingRoot);

        Color coveWarm = new Color(1.0f, 0.8745f, 0.7098f);

        switch (spec.Id)
        {
            case "W0":
                // Clean, minimalist warm-up studio: calm walls, one north panoramic window, zero distractions.
                BuildSolidWallX("Wall_W0_South", -hx - 0.12f, hx + 0.12f, -hz - WallT * 0.5f, matWall, wallsRoot);
                BuildSolidWallZ("Wall_W0_West", -hx - WallT * 0.5f, -hz - 0.12f, hz + 0.12f, matWall, wallsRoot);
                BuildSolidWallZ("Wall_W0_East", hx + WallT * 0.5f, -hz - 0.12f, hz + 0.12f, matWall, wallsRoot);
                BuildWallWithWindowX("Wall_W0_North", -hx - 0.12f, hx + 0.12f, hz + WallT * 0.5f, -2.0f, 2.0f, 0.85f, 2.85f, matWall, matBronze, matGlass, wallsRoot, windowsRoot, matLimestone);
                AddBaseboardZ("BB_W0_West", -hx + 0.02f, -hz, hz, matOak, trimRoot);
                AddBaseboardZ("BB_W0_East", hx - 0.02f, -hz, hz, matOak, trimRoot);
                AddBaseboardX("BB_W0_South", -hz + 0.02f, -hx, hx, matOak, trimRoot);
                PopulateStandaloneW0(NewGroup("W0_WarmUp", propsRoot), signageRoot, lightingRoot, matOak, matBrass, matBronze, matLampEmit, matRug);
                break;

            case "T1":
                BuildSolidWallZ("Wall_T1_West", -hx - WallT * 0.5f, -hz - 0.12f, hz + 0.12f, matWall, wallsRoot);
                BuildWallWithWindowX("Wall_T1_South", -hx, hx, -hz - WallT * 0.5f, -2.3f, 2.3f, 0.85f, 2.85f, matWall, matBronze, matGlass, wallsRoot, windowsRoot, matLimestone);
                BuildWallWithWindowZ("Wall_T1_East", hx + WallT * 0.5f, -hz, hz, -2.3f, 2.3f, 0.75f, 2.95f, matWall, matBronze, matGlass, wallsRoot, windowsRoot, matLimestone);
                BuildSolidWallX("Wall_T1_North", -hx - 0.12f, hx + 0.12f, hz + WallT * 0.5f, matWall, wallsRoot);
                AddBaseboardZ("BB_T1_West", -hx + 0.02f, -hz, hz, matOak, trimRoot);
                AddBaseboardX("BB_T1_North", hz - 0.02f, -hx, hx, matOak, trimRoot);
                BuildOakSlatPanelZ("OakSlats_T1_Credenza", new Vector3(-hx + 0.06f, 1.55f, 0.0f), lengthZ: 3.3f, height: 2.9f, facingX: 1f, matOak, trimRoot);
                AddBakedAreaLight("CoveLight_T1_Slat", new Vector3(-hx + 0.38f, 2.75f, 0.0f), Quaternion.Euler(28f, -90f, 0f), new Vector2(3.2f, 0.30f), coveWarm, 1.90f, 5.5f, lightingRoot);
                PopulateStandaloneT1(NewGroup("T1_Vases", propsRoot), signageRoot, lightingRoot, matWalnut, matBrass, matBronze, matLampEmit);
                break;

            case "T2":
                BuildSolidWallZ("Wall_T2_West", -hx - WallT * 0.5f, -hz - 0.12f, hz + 0.12f, matWall, wallsRoot);
                BuildSolidWallX("Wall_T2_South", -hx - 0.12f, hx + 0.12f, -hz - WallT * 0.5f, matWall, wallsRoot);
                BuildWallWithWindowX("Wall_T2_North", -hx, hx, hz + WallT * 0.5f, -2.5f, 2.5f, 0.70f, 2.95f, matWall, matBronze, matGlass, wallsRoot, windowsRoot, matLimestone);
                BuildWallWithWindowZ("Wall_T2_East", hx + WallT * 0.5f, -hz, hz, -2.0f, 2.0f, 0.75f, 2.95f, matWall, matBronze, matGlass, wallsRoot, windowsRoot, matLimestone);
                AddBaseboardZ("BB_T2_West", -hx + 0.02f, -hz, hz, matOak, trimRoot);
                AddBaseboardX("BB_T2_South", -hz + 0.02f, -hx, hx, matOak, trimRoot);
                PopulateStandaloneT2(NewGroup("T2_Sofa", propsRoot), signageRoot, lightingRoot, matRug, matBrass, matBronze, matLampEmit, matBark, matFoliage);
                break;

            case "T3":
                BuildSolidWallZ("Wall_T3_West", -hx - WallT * 0.5f, -hz - 0.12f, hz + 0.12f, matWall, wallsRoot);
                BuildSolidWallX("Wall_T3_South", -hx - 0.12f, hx + 0.12f, -hz - WallT * 0.5f, matWall, wallsRoot);
                BuildWallWithWindowX("Wall_T3_North", -hx, hx, hz + WallT * 0.5f, -2.5f, 2.5f, 0.70f, 2.95f, matWall, matBronze, matGlass, wallsRoot, windowsRoot, matLimestone);
                BuildWallWithWindowZ("Wall_T3_East", hx + WallT * 0.5f, -hz, hz, -2.0f, 2.0f, 0.75f, 2.95f, matWall, matBronze, matGlass, wallsRoot, windowsRoot, matLimestone);
                AddBaseboardZ("BB_T3_West", -hx + 0.02f, -hz, hz, matOak, trimRoot);
                AddBaseboardX("BB_T3_South", -hz + 0.02f, -hx, hx, matOak, trimRoot);
                PopulateStandaloneT3(NewGroup("T3_Chairs", propsRoot), signageRoot, lightingRoot, matRug, matWalnut, matBrass, matBronze, matLampEmit);
                break;

            case "T4":
                BuildSolidWallZ("Wall_T4_East", hx + WallT * 0.5f, -hz - 0.12f, hz + 0.12f, matWall, wallsRoot);
                BuildWallWithWindowX("Wall_T4_South", -hx, hx, -hz - WallT * 0.5f, -2.3f, 2.3f, 0.85f, 2.85f, matWall, matBronze, matGlass, wallsRoot, windowsRoot, matLimestone);
                BuildWallWithWindowZ("Wall_T4_West", -hx - WallT * 0.5f, -hz, hz, -2.3f, 2.3f, 0.75f, 2.95f, matWall, matBronze, matGlass, wallsRoot, windowsRoot, matLimestone);
                BuildSolidWallX("Wall_T4_North", -hx - 0.12f, hx + 0.12f, hz + WallT * 0.5f, matWall, wallsRoot);
                AddBaseboardZ("BB_T4_East", hx - 0.02f, -hz, hz, matOak, trimRoot);
                AddBaseboardX("BB_T4_North", hz - 0.02f, -hx, hx, matOak, trimRoot);
                BuildOakSlatPanelZ("OakSlats_T4_Desk", new Vector3(hx - 0.06f, 1.55f, 0.0f), lengthZ: 3.3f, height: 2.9f, facingX: -1f, matOak, trimRoot);
                AddBakedAreaLight("CoveLight_T4_Slat", new Vector3(hx - 0.40f, 2.75f, 0.0f), Quaternion.Euler(30f, 90f, 0f), new Vector2(3.4f, 0.32f), coveWarm, 2.60f, 6.0f, lightingRoot);
                PopulateStandaloneT4(NewGroup("T4_Desk", propsRoot), signageRoot, lightingRoot, matWalnut, matOak, matBrass, matBronze, matLampEmit);
                break;
        }

        // 3. Dense single-room Light Probes + HDR Box-Projected Reflection Probes
        BuildSingleRoomLightProbes(hx, hz, lightingRoot);
        CreateReflectionProbe($"Probe_{spec.Id}", new Vector3(0f, 1.8f, 0f), new Vector3(hx * 2f + 0.8f, 4.0f, hz * 2f + 0.8f), 256, lightingRoot);
        CreateReflectionProbe("Probe_Exterior", new Vector3(0f, 2.4f, hz + 5.5f), new Vector3(36f, 12f, 36f), 256, lightingRoot);

        // 4. XR Rig with StudyDesktopWalk home pose + floating ergonomic side task HUD
        SetupXRRig(spec.SpawnPos, spec.LookTarget, spec.Id);

        // 5. Save, clear any stale shadowmask artifacts, bake GI, save again
        if (!EditorSceneManager.SaveScene(scene, spec.ScenePath))
            throw new IOException("Failed to save " + spec.ScenePath);

        CleanStaleShadowmasks(spec.ScenePath);
        BakeGlobalIllumination(lightmapMaxSize: 1024);

        if (!EditorSceneManager.SaveScene(scene, spec.ScenePath))
            throw new IOException("Failed to save baked " + spec.ScenePath);

        if (savePristine)
        {
            Directory.CreateDirectory(PristineDir);
            File.Copy(spec.ScenePath, spec.PristinePath, overwrite: true);
            AssetDatabase.ImportAsset(spec.PristinePath, ImportAssetOptions.ForceUpdate);
            if (spec.Id == "W0")
            {
                File.Copy(spec.ScenePath, PristineScenePath, overwrite: true);
                AssetDatabase.ImportAsset(PristineScenePath, ImportAssetOptions.ForceUpdate);
            }
        }

        if (!string.IsNullOrEmpty(qaOutputDir))
            RenderSingleRoomQA(spec, qaOutputDir);

        Debug.Log($"[StudySceneBuilder] Built & baked standalone scene {spec.Id} -> {spec.ScenePath}");
    }

    static void PopulateStandaloneW0(Transform root, Transform signageRoot, Transform lightingRoot,
        Material matOak, Material matBrass, Material matBronze, Material matEmit, Material matRug)
    {
        AddPendantLight("Pendant_W0", new Vector3(0f, WallH, 0.2f), 0.72f, 4.4f, 9.0f, matBronze, matBrass, matEmit, lightingRoot);
        AddSpotLight("Spot_W0_Platform", new Vector3(0.45f, 3.25f, -0.55f), new Vector3(0f, 0.80f, 1.15f), 4.4f, 62f, 7.5f, lightingRoot, castShadows: true);

        // Clean floor zone in front so participants can comfortably test "walk there" / "走到那里".
        CreateSolidBox("Practice_FloorZone", new Vector3(0f, 0.008f, -0.35f), new Vector3(2.60f, 0.016f, 1.35f), matRug, root, true);

        // Simple, clean display bench with 3 unmistakable, generously spaced practice shapes (0.85 m spacing).
        Material matPlatform = GetOrMakeMat("Mat_Practice_Platform", "Travertine", new Color(0.90f, 0.88f, 0.84f), 0.24f, 0f, Vector2.one, 0.25f);
        GameObject platform = CreateSolidBox("Practice_Platform", new Vector3(0f, 0.36f, 1.15f), new Vector3(2.50f, 0.72f, 0.68f), matPlatform, root, true);
        float topY = GetTopY(platform);

        Material matCube = GetOrMakeMat("Mat_Practice_Cube", "Ceramic_Glaze", new Color(0.80f, 0.43f, 0.31f), 0.45f, 0f, Vector2.one, 0.16f);
        Material matSphere = GetOrMakeMat("Mat_Practice_Sphere", "Ceramic_Glaze", new Color(0.24f, 0.50f, 0.58f), 0.72f, 0.04f, Vector2.one, 0.14f);
        Material matCylinder = GetOrMakeMat("Mat_Practice_Cylinder", "Ceramic_Glaze", new Color(0.93f, 0.90f, 0.85f), 0.52f, 0f, Vector2.one, 0.14f);

        GameObject cube = GameObject.CreatePrimitive(PrimitiveType.Cube);
        cube.name = "Practice_Cube";
        cube.transform.SetParent(root, false);
        cube.transform.localScale = new Vector3(0.30f, 0.30f, 0.30f);
        cube.transform.position = new Vector3(-0.85f, topY + 0.15f, 1.15f);
        cube.GetComponent<Renderer>().sharedMaterial = matCube;

        GameObject sphere = GameObject.CreatePrimitive(PrimitiveType.Sphere);
        sphere.name = "Practice_Sphere";
        sphere.transform.SetParent(root, false);
        sphere.transform.localScale = new Vector3(0.32f, 0.32f, 0.32f);
        sphere.transform.position = new Vector3(0.0f, topY + 0.16f, 1.15f);
        sphere.GetComponent<Renderer>().sharedMaterial = matSphere;

        GameObject cylinder = GameObject.CreatePrimitive(PrimitiveType.Cylinder);
        cylinder.name = "Practice_Cylinder";
        cylinder.transform.SetParent(root, false);
        cylinder.transform.localScale = new Vector3(0.26f, 0.19f, 0.26f);
        cylinder.transform.position = new Vector3(0.85f, topY + 0.19f, 1.15f);
        cylinder.GetComponent<Renderer>().sharedMaterial = matCylinder;
    }

    static void PopulateStandaloneT1(Transform root, Transform signageRoot, Transform lightingRoot,
        Material matWalnut, Material matBrass, Material matBronze, Material matEmit)
    {
        AddPendantLight("Pendant_T1", new Vector3(0f, WallH, 0.0f), 0.72f, 4.5f, 9.5f, matBronze, matBrass, matEmit, lightingRoot);
        AddSpotLight("Spot_T1_Vases", new Vector3(0.4f, 3.25f, 0.4f), new Vector3(-2.0f, 0.95f, 0.0f), 5.0f, 56f, 7.5f, lightingRoot, castShadows: true);

        GameObject credenza = LoadOrFallbackModel("Credenza", "Credenza",
            new Vector3(-2.0f, 0f, 0.0f), Quaternion.Euler(0f, 90f, 0f),
            new Vector3(2.80f, 0.80f, 0.56f), matWalnut, root, boxCollider: true);
        float topY = GetTopY(credenza);

        Material matVaseL = GetOrMakeMat("Mat_Vase_Left", "Ceramic_Glaze", new Color(0.616f, 0.694f, 0.643f), 0.62f, 0.0f, Vector2.one, 0.22f, imperfectionScale: 0.18f);
        Material matVaseM = GetOrMakeMat("Mat_Vase_Middle", "Ceramic_Glaze", new Color(0.953f, 0.945f, 0.925f), 0.80f, 0.0f, Vector2.one, 0.20f, imperfectionScale: 0.15f);
        Material matVaseR = GetOrMakeMat("Mat_Vase_Right", "Plaster", new Color(0.780f, 0.600f, 0.478f), 0.34f, 0.0f, Vector2.one, 0.24f, imperfectionScale: 0.20f);

        PlaceFlushOnSurface(LoadOrFallbackModel("Vase_Left", "Vase_Left",
            new Vector3(-2.0f, topY, 0.95f), Quaternion.Euler(0f, 90f, 0f),
            new Vector3(0.24f, 0.42f, 0.24f), matVaseL, root, boxCollider: false, fallbackPrim: PrimitiveType.Cylinder), topY);
        GameObject vaseMiddle = LoadOrFallbackModel("Vase_Middle", "Vase_Middle",
            new Vector3(-2.0f, topY, 0.0f), Quaternion.Euler(0f, 90f, 0f),
            new Vector3(0.28f, 0.50f, 0.28f), matVaseM, root, boxCollider: false, fallbackPrim: PrimitiveType.Cylinder);
        PlaceFlushOnSurface(vaseMiddle, topY);
        EnsureVaseHandlesAlongZ(vaseMiddle);
        PlaceFlushOnSurface(LoadOrFallbackModel("Vase_Right", "Vase_Right",
            new Vector3(-2.0f, topY, -0.95f), Quaternion.Euler(0f, 90f, 0f),
            new Vector3(0.24f, 0.40f, 0.24f), matVaseR, root, boxCollider: false, fallbackPrim: PrimitiveType.Cylinder), topY);

        PlaceWallArt("ArtCanvas_2", new Vector3(1.6f, 1.72f, 4.10f), Vector3.back, Vector3.up, 1.30f, 0.95f, "ArtCanvas_2", root, matWalnut);
    }

    static void PopulateStandaloneT2(Transform root, Transform signageRoot, Transform lightingRoot,
        Material matRug, Material matBrass, Material matBronze, Material matEmit, Material matBark, Material matFoliage)
    {
        AddPendantLight("Pendant_T2", new Vector3(0f, WallH, 0.2f), 0.72f, 4.4f, 9.5f, matBronze, matBrass, matEmit, lightingRoot);
        AddSpotLight("Spot_T2_Sofa", new Vector3(0.4f, 3.25f, -1.9f), new Vector3(0f, 0.65f, 1.0f), 4.6f, 68f, 8.5f, lightingRoot, castShadows: true);

        CreateSolidBox("LoungeRug_T2", new Vector3(0f, 0.008f, 0.4f), new Vector3(4.2f, 0.016f, 2.6f), matRug, root, true);

        GameObject sofaRoot = new GameObject("ModularSofa");
        sofaRoot.transform.SetParent(root, false);
        sofaRoot.transform.localPosition = new Vector3(0f, 0f, 1.0f);
        sofaRoot.transform.localRotation = Quaternion.Euler(0f, 180f, 0f);

        Material matFrame = GetOrMakeMat("Mat_Sofa_Frame", "Boucle", new Color(0.741f, 0.722f, 0.686f), 0.14f, 0f, new Vector2(3.5f, 2.0f), 0.45f);
        Material matCushL = GetOrMakeMat("Mat_Sofa_Cushion_Left", "Boucle", new Color(0.914f, 0.894f, 0.851f), 0.12f, 0f, new Vector2(2.2f, 2.2f), 0.40f);
        Material matCushM = GetOrMakeMat("Mat_Sofa_Cushion_Middle", "Boucle", new Color(0.914f, 0.894f, 0.851f), 0.12f, 0f, new Vector2(2.2f, 2.2f), 0.40f);
        Material matCushR = GetOrMakeMat("Mat_Sofa_Cushion_Right", "Boucle", new Color(0.914f, 0.894f, 0.851f), 0.12f, 0f, new Vector2(2.2f, 2.2f), 0.40f);

        PlaceFlushOnSurface(LoadOrFallbackModel("Sofa_Frame", "Sofa_Frame",
            Vector3.zero, Quaternion.identity, new Vector3(2.60f, 0.78f, 0.92f),
            matFrame, sofaRoot.transform, boxCollider: false), 0.016f);

        GameObject cL = LoadOrFallbackModel("Sofa_Cushion_Left", "Sofa_Cushion",
            new Vector3(-0.80f, 0.28f, 0.12f), Quaternion.identity, new Vector3(0.78f, 0.20f, 0.72f),
            matCushL, sofaRoot.transform, boxCollider: false);
        GameObject cM = LoadOrFallbackModel("Sofa_Cushion_Middle", "Sofa_Cushion",
            new Vector3(0.0f, 0.28f, 0.12f), Quaternion.identity, new Vector3(0.78f, 0.20f, 0.72f),
            matCushM, sofaRoot.transform, boxCollider: false);
        GameObject cR = LoadOrFallbackModel("Sofa_Cushion_Right", "Sofa_Cushion",
            new Vector3(0.80f, 0.28f, 0.12f), Quaternion.identity, new Vector3(0.78f, 0.20f, 0.72f),
            matCushR, sofaRoot.transform, boxCollider: false);
        if (!ModelExists("Sofa_Cushion"))
        {
            cL.transform.localPosition = new Vector3(-0.80f, 0.36f, 0.08f);
            cM.transform.localPosition = new Vector3(0.00f, 0.36f, 0.08f);
            cR.transform.localPosition = new Vector3(0.80f, 0.36f, 0.08f);
        }

        GameObject lamp = LoadOrFallbackModel("FloorLamp_T2", "FloorLamp",
            new Vector3(-2.0f, 0f, 1.2f), Quaternion.identity, new Vector3(0.38f, 1.62f, 0.38f),
            matBrass, root, boxCollider: false, fallbackPrim: PrimitiveType.Cylinder);
        PlaceFlushOnSurface(lamp, 0.0f);
        AddMixedDownSpotLight("Light_FloorLamp_T2", new Vector3(-1.92f, 1.24f, 1.16f), new Vector3(-1.25f, 0f, 1.0f),
            new Color(1.0f, 0.86f, 0.66f), 2.8f, 116f, 45f, 5.5f, 0.85f, lightingRoot);

        PlaceIndoorPlant("IndoorPlant_T2", new Vector3(2.2f, 0f, 1.4f), root, matBark, matFoliage);
        PlaceWallArt("ArtCanvas_3", new Vector3(-4.10f, 1.72f, 0.2f), Vector3.right, Vector3.up, 1.50f, 1.05f, "ArtCanvas_3", root, matBronze);
    }

    static void PopulateStandaloneT3(Transform root, Transform signageRoot, Transform lightingRoot,
        Material matRug, Material matWalnut, Material matBrass, Material matBronze, Material matEmit)
    {
        AddPendantLight("Pendant_T3", new Vector3(0f, WallH, 0.4f), 0.72f, 4.8f, 9.8f, matBronze, matBrass, matEmit, lightingRoot);
        AddSpotLight("Spot_T3_Chairs", new Vector3(0f, 3.28f, -1.6f), new Vector3(0f, 0.45f, 1.5f), 5.0f, 82f, 9.5f, lightingRoot, castShadows: true);

        CreateSolidBox("LivingRug", new Vector3(0f, 0.008f, -0.7f), new Vector3(4.2f, 0.016f, 3.0f), matRug, root, true);

        GameObject coffeeTable = LoadOrFallbackModel("CoffeeTable", "CoffeeTable",
            new Vector3(0f, 0f, -0.7f), Quaternion.identity, new Vector3(1.50f, 0.42f, 0.85f),
            matWalnut, root, boxCollider: true);
        PlaceFlushOnSurface(coffeeTable, 0.016f);

        Material matBeige1 = GetOrMakeMat("Mat_Chair_Beige_1", "Boucle", new Color(0.824f, 0.737f, 0.600f), 0.18f, 0f, new Vector2(2f, 2f), 0.38f);
        Material matBlue1 = GetOrMakeMat("Mat_Chair_Blue_1", "Boucle", new Color(0.129f, 0.227f, 0.361f), 0.20f, 0f, new Vector2(2f, 2f), 0.38f);
        Material matBeige2 = GetOrMakeMat("Mat_Chair_Beige_2", "Boucle", new Color(0.824f, 0.737f, 0.600f), 0.18f, 0f, new Vector2(2f, 2f), 0.38f);
        Material matBlue2 = GetOrMakeMat("Mat_Chair_Blue_2", "Boucle", new Color(0.129f, 0.227f, 0.361f), 0.20f, 0f, new Vector2(2f, 2f), 0.38f);

        PlaceChair("Chair_Beige_1", new Vector3(-1.95f, 0f, 2.45f), 180f, matBeige1, root);
        PlaceChair("Chair_Blue_1",  new Vector3(-0.65f, 0f, 2.45f), 180f, matBlue1, root);
        PlaceChair("Chair_Beige_2", new Vector3( 0.65f, 0f, 2.45f), 180f, matBeige2, root);
        PlaceChair("Chair_Blue_2",  new Vector3( 1.95f, 0f, 2.45f), 180f, matBlue2, root);

        PlaceWallArt("ArtCanvas_1", new Vector3(-4.10f, 1.72f, 0.2f), Vector3.right, Vector3.up, 1.45f, 1.05f, "ArtCanvas_1", root, matWalnut);
    }

    static void PopulateStandaloneT4(Transform root, Transform signageRoot, Transform lightingRoot,
        Material matWalnut, Material matOak, Material matBrass, Material matBronze, Material matEmit)
    {
        AddPendantLight("Pendant_T4", new Vector3(0.2f, WallH, 0.0f), 0.72f, 5.0f, 9.8f, matBronze, matBrass, matEmit, lightingRoot);
        AddSpotLight("Spot_T4_DeskRight", new Vector3(0.0f, 3.25f, -0.35f), new Vector3(1.9f, 0.70f, 0.0f), 5.0f, 72f, 8.2f, lightingRoot, castShadows: true);

        GameObject desk = LoadOrFallbackModel("StudyDesk", "StudyDesk",
            new Vector3(1.9f, 0f, 0.0f), Quaternion.Euler(0f, -90f, 0f),
            new Vector3(1.85f, 0.75f, 0.82f), matWalnut, root, boxCollider: true);
        float topY = GetTopY(desk);

        Material matMonitorBody = GetOrMakeMat("Mat_MonitorBody", null, new Color(0.15f, 0.16f, 0.17f), 0.55f, 0.65f, Vector2.one, 0f);
        GameObject monitor = LoadOrFallbackModel("Desk_Monitor", "DeskMonitor",
            new Vector3(2.12f, topY, 0.35f), Quaternion.Euler(0f, -90f, 0f),
            new Vector3(0.61f, 0.46f, 0.17f), matMonitorBody, root, boxCollider: false);
        PlaceFlushOnSurface(monitor, topY);
        AddMonitorScreenGlow(monitor);

        Material matNotebook = GetOrMakeMat("Mat_DeskNotebook", null, new Color(0.24f, 0.34f, 0.42f), 0.22f, 0f, Vector2.one, 0f);
        PlaceFlushOnSurface(LoadOrFallbackModel("Desk_Notebook", "OpenNotebook",
            new Vector3(1.70f, topY, 0.40f), Quaternion.Euler(0f, -78f, 0f),
            new Vector3(0.34f, 0.026f, 0.24f), matNotebook, root, boxCollider: false), topY);

        Material matMug = GetOrMakeMat("Mat_DeskMug", "Ceramic_Glaze", new Color(0.92f, 0.88f, 0.81f), 0.76f, 0f, Vector2.one, 0.20f, imperfectionScale: 0.15f);
        PlaceFlushOnSurface(LoadOrFallbackModel("Desk_Mug", "DeskMug",
            new Vector3(1.72f, topY, 0.84f), Quaternion.Euler(0f, -35f, 0f),
            new Vector3(0.119f, 0.095f, 0.084f), matMug, root, boxCollider: false, fallbackPrim: PrimitiveType.Cylinder), topY);

        Material matDeskChair = GetOrMakeMat("Mat_DeskChair", "Boucle", new Color(0.32f, 0.30f, 0.28f), 0.28f, 0f, new Vector2(2f, 2f), 0.35f);
        PlaceChair("Desk_Chair", new Vector3(0.85f, 0f, 0.60f), 115f, matDeskChair, root);

        Material matBooksA = GetOrMakeMat("Mat_Books_A", null, new Color(0.60f, 0.45f, 0.34f), 0.22f, 0f, Vector2.one, 0f);
        Material matBooksB = GetOrMakeMat("Mat_Books_B", null, new Color(0.28f, 0.38f, 0.44f), 0.22f, 0f, Vector2.one, 0f);
        for (int s = 0; s < 2; s++)
        {
            float sy = 1.62f + s * 0.46f;
            CreateSolidBox($"WallShelf_T4_{s + 1}", new Vector3(3.80f, sy, 0.0f), new Vector3(0.28f, 0.04f, 1.95f), matWalnut, root, true);
            float shelfTop = sy + 0.02f;
            PlaceFlushOnSurface(LoadOrFallbackModel($"BookStack_T4_{s + 1}", "BookStack",
                new Vector3(3.80f, shelfTop, s == 0 ? -0.45f : 0.42f),
                Quaternion.Euler(0f, s == 0 ? -85f : -95f, 0f),
                new Vector3(0.26f, 0.18f, 0.22f), s == 0 ? matBooksA : matBooksB, root, boxCollider: false), shelfTop);
        }
    }

    static void BuildSolidWallX(string name, float x0, float x1, float z, Material mat, Transform parent)
    {
        CreateSolidBox(name, new Vector3((x0 + x1) * 0.5f, WallH * 0.5f, z), new Vector3(x1 - x0, WallH, WallT), mat, parent, true);
    }

    static void AddBaseboardX(string name, float z, float x0, float x1, Material mat, Transform parent)
    {
        CreateBeveledWorldBox(name, new Vector3((x0 + x1) * 0.5f, 0.055f, z), new Vector3(x1 - x0, 0.11f, 0.032f), mat, parent, false, 0.006f, 0.9f);
    }

    static void AddSingleRoomCrownCoves(string id, float x0, float x1, float z0, float z1, Transform trimParent, Material matTrim)
    {
        float y = WallH - 0.032f, h = 0.064f, d = 0.052f;
        float cx = (x0 + x1) * 0.5f, cz = (z0 + z1) * 0.5f;
        float w = x1 - x0, len = z1 - z0;
        Transform group = NewGroup("CeilingCrownCoves", trimParent);
        CreateBeveledWorldBox($"Crown_{id}_N", new Vector3(cx, y, z1 - d * 0.5f), new Vector3(w, h, d), matTrim, group, false, 0.008f, 0.9f);
        CreateBeveledWorldBox($"Crown_{id}_S", new Vector3(cx, y, z0 + d * 0.5f), new Vector3(w, h, d), matTrim, group, false, 0.008f, 0.9f);
        CreateBeveledWorldBox($"Crown_{id}_W", new Vector3(x0 + d * 0.5f, y, cz), new Vector3(d, h, len), matTrim, group, false, 0.008f, 0.9f);
        CreateBeveledWorldBox($"Crown_{id}_E", new Vector3(x1 - d * 0.5f, y, cz), new Vector3(d, h, len), matTrim, group, false, 0.008f, 0.9f);
    }

    static void BuildSingleRoomLandscape(Transform envRoot, Mesh meadowMesh, Material matGrass, Material matBark, Material matFoliage)
    {
        GameObject terrain = new GameObject("MeadowTerrain");
        terrain.transform.SetParent(envRoot, false);
        terrain.AddComponent<MeshFilter>().sharedMesh = meadowMesh;
        var mr = terrain.AddComponent<MeshRenderer>();
        mr.sharedMaterial = matGrass;
        mr.scaleInLightmap = 0.04f;
        terrain.AddComponent<MeshCollider>().sharedMesh = meadowMesh;
        GameObjectUtility.SetStaticEditorFlags(terrain, StaticEditorFlags.ContributeGI | StaticEditorFlags.BatchingStatic);

        Transform forest = NewGroup("PerimeterTrees", envRoot);
        Vector2[] treeCoords =
        {
            new Vector2(-10.5f, 11.5f), new Vector2(-3.2f, 13.8f), new Vector2(4.2f, 13.2f), new Vector2(11.0f, 11.0f),
            new Vector2(-13.2f, 3.2f),  new Vector2(-12.5f, -5.0f),
            new Vector2(13.0f, 3.6f),   new Vector2(12.2f, -4.8f),
            new Vector2(-9.8f, -12.0f), new Vector2(-2.5f, -13.6f), new Vector2(3.6f, -13.0f), new Vector2(10.2f, -11.8f),
        };
        for (int i = 0; i < treeCoords.Length; i++)
        {
            Vector2 tc = treeCoords[i];
            float y = SampleSingleRoomMeadowHeight(tc.x, tc.y);
            float scale = 0.92f + ((i * 37) % 45) * 0.01f;
            float yaw = (i * 53f) % 360f;
            PlaceTree($"Tree_{i + 1:00}", new Vector3(tc.x, y, tc.y), scale, yaw, forest, matBark, matFoliage);
        }
    }

    static float SampleSingleRoomMeadowHeight(float x, float z)
    {
        float dx = Mathf.Max(0f, Mathf.Abs(x) - 8.5f);
        float dz = Mathf.Max(0f, Mathf.Abs(z) - 8.5f);
        float dist = Mathf.Sqrt(dx * dx + dz * dz);
        float blend = Mathf.SmoothStep(0f, 1f, Mathf.Clamp01(dist / 22.0f));
        float hills = 3.2f * (Mathf.Sin(x * 0.055f + 0.4f) * 0.5f + 0.5f)
                    + 2.8f * (Mathf.Cos(z * 0.048f - 0.7f) * 0.5f + 0.5f)
                    + 2.6f * Mathf.PerlinNoise(x * 0.035f + 13.7f, z * 0.035f + 29.1f);
        return -0.05f + blend * hills;
    }

    static Mesh BuildSingleRoomMeadowMesh(float width, float depth, int segs)
    {
        int vertsPerSide = segs + 1;
        Vector3[] verts = new Vector3[vertsPerSide * vertsPerSide];
        Vector2[] uvs = new Vector2[verts.Length];
        int[] tris = new int[segs * segs * 6];
        for (int z = 0; z < vertsPerSide; z++)
        {
            float vz = (z / (float)segs - 0.5f) * depth;
            for (int x = 0; x < vertsPerSide; x++)
            {
                float vx = (x / (float)segs - 0.5f) * width;
                int idx = z * vertsPerSide + x;
                verts[idx] = new Vector3(vx, SampleSingleRoomMeadowHeight(vx, vz), vz);
                uvs[idx] = new Vector2(x / (float)segs, z / (float)segs);
            }
        }
        int ti = 0;
        for (int z = 0; z < segs; z++)
        {
            for (int x = 0; x < segs; x++)
            {
                int i0 = z * vertsPerSide + x;
                int i1 = i0 + 1;
                int i2 = i0 + vertsPerSide;
                int i3 = i2 + 1;
                tris[ti++] = i0; tris[ti++] = i2; tris[ti++] = i1;
                tris[ti++] = i1; tris[ti++] = i2; tris[ti++] = i3;
            }
        }
        Mesh m = new Mesh { name = "MeadowTerrain_SingleRoom" };
        m.vertices = verts;
        m.uv = uvs;
        m.triangles = tris;
        m.RecalculateNormals();
        m.RecalculateTangents();
        m.RecalculateBounds();
        Unwrapping.GenerateSecondaryUVSet(m);
        return m;
    }

    static void BuildSingleRoomExteriorGrounding(Transform envRoot, float hx, float hz,
        Material matGravel, Material matCurb, Material matShrubLeaves, Material matGrassTuft, Material matBoulder)
    {
        Transform apronGroup = NewGroup("ExteriorGravelApron", envRoot);
        const float topY = -0.02f, slabH = 0.06f, curbW = 0.14f, curbH = 0.06f;
        float slabCY = topY - slabH * 0.5f, curbCY = topY + curbH * 0.5f;
        float ax = hx + 1.64f, az = hz + 1.64f;
        float wx = hx + 0.24f, wz = hz + 0.24f;

        void AddApron(string name, float x0, float x1, float z0, float z1)
        {
            var go = CreateSolidBox(name, new Vector3((x0 + x1) * 0.5f, slabCY, (z0 + z1) * 0.5f),
                new Vector3(x1 - x0, slabH, z1 - z0), matGravel, apronGroup, false);
            go.GetComponent<MeshRenderer>().scaleInLightmap = 0.30f;
        }
        void AddCurb(string name, float x0, float x1, float z0, float z1)
        {
            CreateSolidBox(name, new Vector3((x0 + x1) * 0.5f, curbCY, (z0 + z1) * 0.5f),
                new Vector3(x1 - x0, curbH, z1 - z0), matCurb, apronGroup, false);
        }

        AddApron("Apron_N", -ax, ax, wz, az);
        AddApron("Apron_S", -ax, ax, -az, -wz);
        AddApron("Apron_W", -ax, -wx, -wz, wz);
        AddApron("Apron_E", wx, ax, -wz, wz);

        AddCurb("Curb_N", -ax, ax, az - curbW, az);
        AddCurb("Curb_S", -ax, ax, -az, -az + curbW);
        AddCurb("Curb_W", -ax, -ax + curbW, -az + curbW, az - curbW);
        AddCurb("Curb_E", ax - curbW, ax, -az + curbW, az - curbW);

        Transform floraGroup = NewGroup("ExteriorFlora", envRoot);
        if (ModelExists("GardenShrub"))
        {
            PlaceStaticGardenProp("GardenShrub_NW", "GardenShrub", new Vector3(-hx * 0.72f, topY, hz + 1.15f), 0.96f, 40f, matShrubLeaves, floraGroup);
            PlaceStaticGardenProp("GardenShrub_NE", "GardenShrub", new Vector3( hx * 0.72f, topY, hz + 1.15f), 1.04f, 165f, matShrubLeaves, floraGroup);
            PlaceStaticGardenProp("GardenShrub_SW", "GardenShrub", new Vector3(-hx * 0.72f, topY, -hz - 1.15f), 0.92f, 220f, matShrubLeaves, floraGroup);
            PlaceStaticGardenProp("GardenShrub_SE", "GardenShrub", new Vector3( hx * 0.72f, topY, -hz - 1.15f), 1.00f, 310f, matShrubLeaves, floraGroup);
            PlaceStaticGardenProp("GardenShrub_E",  "GardenShrub", new Vector3( hx + 1.15f, topY,  hz * 0.55f), 0.95f, 88f, matShrubLeaves, floraGroup);
            PlaceStaticGardenProp("GardenShrub_W",  "GardenShrub", new Vector3(-hx - 1.15f, topY, -hz * 0.55f), 0.95f, 250f, matShrubLeaves, floraGroup);
        }
        if (ModelExists("MeadowTuft"))
        {
            PlaceStaticGardenProp("MeadowTuft_N", "MeadowTuft", new Vector3(0.4f, topY, hz + 1.25f), 1.05f, 35f, matGrassTuft, floraGroup);
            PlaceStaticGardenProp("MeadowTuft_S", "MeadowTuft", new Vector3(-0.6f, topY, -hz - 1.25f), 1.00f, 130f, matGrassTuft, floraGroup);
            PlaceStaticGardenProp("MeadowTuft_E", "MeadowTuft", new Vector3(hx + 1.20f, topY, -0.8f), 1.02f, 210f, matGrassTuft, floraGroup);
            PlaceStaticGardenProp("MeadowTuft_W", "MeadowTuft", new Vector3(-hx - 1.20f, topY, 0.9f), 1.04f, 300f, matGrassTuft, floraGroup);
        }
        if (ModelExists("GardenBoulder"))
        {
            PlaceStaticGardenProp("GardenBoulder_NE", "GardenBoulder", new Vector3(hx * 0.45f, topY, hz + 1.15f), 0.78f, 65f, matBoulder, floraGroup);
            PlaceStaticGardenProp("GardenBoulder_SW", "GardenBoulder", new Vector3(-hx * 0.45f, topY, -hz - 1.15f), 0.72f, 195f, matBoulder, floraGroup);
            PlaceStaticGardenProp("GardenBoulder_E",  "GardenBoulder", new Vector3(hx + 1.15f, topY, 0.6f), 0.74f, 110f, matBoulder, floraGroup);
        }
    }

    static void BuildSingleRoomAtmosphereFX(Transform envRoot, string id)
    {
        Transform fxRoot = NewGroup("AtmosphereFX", envRoot);
        Material dustMat = GetOrMakeParticleMat("Mat_FX_DustMote", "DustMote_Sprite", new Color(1.0f, 0.92f, 0.72f, 0.36f), additive: true);
        Material shaftMat = GetOrMakeParticleMat("Mat_FX_Sunbeam", "LightShaft_Sprite", new Color(1.0f, 0.91f, 0.73f, 0.048f), additive: true);
        CreateDustMoteSystem($"FX_DustMotes_{id}", new Vector3(0f, 1.95f, 0f), new Vector3(2.8f, 2.2f, 2.2f), 45, dustMat, fxRoot);
        Vector3 sunRayDir = Quaternion.Euler(46f, -36f, 0f) * Vector3.forward;
        CreateSunbeamShaft($"Sunbeam_{id}", new Vector3(0f, WallH + 0.12f, 0f), sunRayDir, 2.35f, 4.1f, shaftMat, NewGroup("FX_Sunbeams", fxRoot));
    }

    static void BuildSingleRoomLightProbes(float hx, float hz, Transform lightingRoot)
    {
        GameObject go = new GameObject("StudyLightProbeGroup");
        go.transform.SetParent(lightingRoot, false);
        var lpg = go.AddComponent<LightProbeGroup>();
        var pts = new List<Vector3>(80);
        float[] heights = { 0.22f, 0.90f, 1.75f, 2.95f };
        float px = hx - 0.65f, pz = hz - 0.65f;
        for (int ix = 0; ix < 4; ix++)
        for (int iz = 0; iz < 4; iz++)
        {
            float x = Mathf.Lerp(-px, px, ix / 3f);
            float z = Mathf.Lerp(-pz, pz, iz / 3f);
            foreach (float y in heights)
                pts.Add(new Vector3(x, y, z));
        }
        foreach (float y in new[] { 0.9f, 2.6f })
        {
            pts.Add(new Vector3(0f, y, hz + 2.5f));
            pts.Add(new Vector3(0f, y, -hz - 2.5f));
            pts.Add(new Vector3(hx + 2.5f, y, 0f));
            pts.Add(new Vector3(-hx - 2.5f, y, 0f));
        }
        lpg.probePositions = pts.ToArray();
    }

    static void CleanStaleShadowmasks(string scenePath)
    {
        string folder = Path.Combine(Path.GetDirectoryName(scenePath) ?? "Assets/Scenes", Path.GetFileNameWithoutExtension(scenePath));
        if (!Directory.Exists(folder)) return;
        foreach (string file in Directory.GetFiles(folder, "*_shadowmask.png"))
        {
            string assetPath = file.Replace('\\', '/');
            AssetDatabase.DeleteAsset(assetPath);
        }
    }

    static void RegisterAllScenesInBuildSettings()
    {
        var studyPaths = StudyScenes.Select(s => s.ScenePath).ToList();
        var others = EditorBuildSettings.scenes.Where(s => !studyPaths.Contains(s.path)).ToList();
        var list = studyPaths.Select(p => new EditorBuildSettingsScene(p, true)).ToList();
        list.AddRange(others);
        EditorBuildSettings.scenes = list.ToArray();
    }

    static void RenderSingleRoomQA(SceneSpec spec, string outputDir)
    {
        Directory.CreateDirectory(outputDir);
        const int width = 1280, height = 720;

        GameObject camGo = new GameObject("__QA_Camera");
        camGo.hideFlags = HideFlags.HideAndDontSave;
        Camera cam = camGo.AddComponent<Camera>();
        cam.nearClipPlane = 0.05f;
        cam.farClipPlane = 200f;
        cam.allowHDR = true;
        var uacd = camGo.AddComponent<UniversalAdditionalCameraData>();
        uacd.renderPostProcessing = true;
        uacd.antialiasing = AntialiasingMode.SubpixelMorphologicalAntiAliasing;

        var rt = new RenderTexture(width, height, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
        rt.antiAliasing = 1;
        rt.Create();
        var tex = new Texture2D(width, height, TextureFormat.RGB24, false, false);
        cam.targetTexture = rt;

#if UNITY_6000_6_OR_NEWER
        var qaParticles = Object.FindObjectsByType<ParticleSystem>(FindObjectsInactive.Exclude);
#else
        var qaParticles = Object.FindObjectsByType<ParticleSystem>(FindObjectsSortMode.None);
#endif
        foreach (var ps in qaParticles)
        {
            ps.Clear(true);
            ps.Simulate(3.5f, true, true);
        }

        bool prevAsync = ShaderUtil.allowAsyncCompilation;
        ShaderUtil.allowAsyncCompilation = false;
        try
        {
            camGo.transform.position = spec.QaCamPos;
            camGo.transform.rotation = Quaternion.LookRotation((spec.QaCamTarget - spec.QaCamPos).normalized, Vector3.up);
            cam.fieldOfView = spec.QaFov;
            // Warm up shaders + first frame
            cam.Render();
            cam.Render();

            RenderTexture prev = RenderTexture.active;
            RenderTexture.active = rt;
            tex.ReadPixels(new Rect(0, 0, width, height), 0, 0, false);
            tex.Apply(false, false);
            RenderTexture.active = prev;

            string filePath = Path.Combine(outputDir, spec.QaFileName);
            File.WriteAllBytes(filePath, tex.EncodeToPNG());
            Debug.Log("[StudySceneBuilder] Saved QA shot: " + filePath);
        }
        finally
        {
            ShaderUtil.allowAsyncCompilation = prevAsync;
            cam.targetTexture = null;
            rt.Release();
            Object.DestroyImmediate(rt);
            Object.DestroyImmediate(tex);
            Object.DestroyImmediate(camGo);
        }
    }

    static void BuildSceneInternal(bool savePristine)
    {
        BuildAllScenesInternal(savePristine, qaOutputDir: null);
    }

    public static void RenderHudPreviewBatch()
    {
        string outDir = System.Environment.GetEnvironmentVariable("GAZEVOICE_QA_DIR");
        if (string.IsNullOrEmpty(outDir))
            outDir = "/tmp/gazevoice_qa";
        Directory.CreateDirectory(outDir);

        var targets = new (SceneSpec spec, bool gazeOn, string outName)[]
        {
            (StudyScenes[0], true,  "qa_w0_vr_hud.png"),
            (StudyScenes[1], false, "qa_t1_vr_hud.png"),
        };

        foreach (var item in targets)
        {
            EditorSceneManager.OpenScene(item.spec.ScenePath, OpenSceneMode.Single);
            var hud = Object.FindAnyObjectByType<StudyTaskSideHud>();
            if (hud == null)
            {
                Debug.LogError("[StudySceneBuilder] Missing StudyTaskSideHud in " + item.spec.ScenePath);
                continue;
            }
            Vector3 eyePos = item.spec.SpawnPos + new Vector3(0f, 1.55f, 0f);
            Vector3 lookDir = item.spec.LookTarget - eyePos;
            Vector3 flatFwd = new Vector3(lookDir.x, 0f, lookDir.z).normalized;
            float baseYaw = Mathf.Atan2(flatFwd.x, flatFwd.z) * Mathf.Rad2Deg;

            GameObject canvasGo = hud.BuildPreviewHud(eyePos, baseYaw, item.gazeOn, true);
            Canvas.ForceUpdateCanvases();

            // Render a slightly wider first-person VR POV angled ~12 deg left so both the floating side HUD
            // and the room props appear cleanly in frame.
            const int width = 1280, height = 720;
            GameObject camGo = new GameObject("__QA_HudPreviewCam");
            camGo.hideFlags = HideFlags.HideAndDontSave;
            Camera cam = camGo.AddComponent<Camera>();
            cam.nearClipPlane = 0.05f;
            cam.farClipPlane = 200f;
            cam.allowHDR = true;
            cam.fieldOfView = 66f;
            var uacd = camGo.AddComponent<UniversalAdditionalCameraData>();
            uacd.renderPostProcessing = true;
            uacd.antialiasing = AntialiasingMode.SubpixelMorphologicalAntiAliasing;

            var rt = new RenderTexture(width, height, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
            rt.antiAliasing = 1;
            rt.Create();
            var tex = new Texture2D(width, height, TextureFormat.RGB24, false, false);
            cam.targetTexture = rt;

            bool prevAsync = ShaderUtil.allowAsyncCompilation;
            ShaderUtil.allowAsyncCompilation = false;
            try
            {
                camGo.transform.position = eyePos;
                camGo.transform.rotation = Quaternion.Euler(7f, baseYaw - 13f, 0f);
                cam.Render();
                cam.Render();
                RenderTexture prev = RenderTexture.active;
                RenderTexture.active = rt;
                tex.ReadPixels(new Rect(0, 0, width, height), 0, 0, false);
                tex.Apply(false, false);
                RenderTexture.active = prev;

                string path = Path.Combine(outDir, item.outName);
                File.WriteAllBytes(path, tex.EncodeToPNG());
                Debug.Log("[StudySceneBuilder] Saved VR HUD preview: " + path);
            }
            finally
            {
                ShaderUtil.allowAsyncCompilation = prevAsync;
                cam.targetTexture = null;
                rt.Release();
                Object.DestroyImmediate(rt);
                Object.DestroyImmediate(tex);
                Object.DestroyImmediate(camGo);
                if (canvasGo != null)
                    Object.DestroyImmediate(canvasGo);
            }
        }
    }

    // Legacy combined pavilion builder retained below for reference only.
    static void BuildCombinedPavilionLegacy(bool savePristine)
    {
        EnsureFolder("Assets/Scenes");
        EnsureFolder(StudyRoot);
        EnsureFolder(MaterialsDir);
        EnsureFolder(SettingsDir);

        ReimportNpotTexturesIfNeeded();

        _matCache = new Dictionary<string, Material>(StringComparer.OrdinalIgnoreCase);
        _litShader = Shader.Find("Universal Render Pipeline/Lit") ?? Shader.Find("Standard");

        ConfigureURPAssets();
        VolumeProfile ppProfile = CreateOrUpdatePostProcessProfile();
        Material skyboxMat = CreateOrUpdateSkyboxMaterial();

        Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);

        // Root hierarchy
        Transform envRoot = NewGroup("Environment");
        Transform archRoot = NewGroup("Architecture");
        Transform floorsRoot = NewGroup("Floors", archRoot);
        Transform wallsRoot = NewGroup("Walls", archRoot);
        Transform windowsRoot = NewGroup("Windows", archRoot);
        Transform ceilingsRoot = NewGroup("Ceilings", archRoot);
        Transform trimRoot = NewGroup("TrimAndAccents", archRoot);
        Transform courtyardRoot = NewGroup("Courtyard", envRoot);
        Transform lightingRoot = NewGroup("Lighting");
        Transform propsRoot = NewGroup("Rooms");
        Transform signageRoot = NewGroup("Signage");

        // Atmosphere & Sky
        SetupAtmosphereAndLights(skyboxMat, ppProfile, lightingRoot);

        // Materials (exact names matching tools/generate_study_textures.py)
        Material matWall = GetOrMakeMat("Mat_WallPlaster", "Plaster", WarmPlaster, 0.14f, 0f, new Vector2(2.2f, 1.2f), 0.35f, imperfectionScale: 0.20f);
        Material matExterior = GetOrMakeMat("Mat_ExteriorStucco", "Plaster", ExteriorStucco, 0.10f, 0f, new Vector2(3.0f, 1.4f), 0.40f, imperfectionScale: 0.28f);
        Material matWoodFloor = GetOrMakeMat("Mat_GalleryFloor", "Travertine", new Color(0.95f, 0.93f, 0.90f), 0.36f, 0f, new Vector2(3.0f, 3.0f), 0.46f, imperfectionScale: 0.22f);
        Material matOak = GetOrMakeMat("Mat_WarmOak", "OakWood", new Color(0.96f, 0.92f, 0.87f), 0.42f, 0f, new Vector2(1.4f, 1.4f), 0.45f, imperfectionScale: 0.18f);
        Material matCedar = GetOrMakeMat("Mat_Cedar", "OakWood", CedarTint, 0.34f, 0f, new Vector2(1.6f, 1.0f), 0.50f, imperfectionScale: 0.22f);
        Material matWalnut = GetOrMakeMat("Mat_WalnutWood", "WalnutWood", new Color(0.98f, 0.95f, 0.92f), 0.48f, 0f, new Vector2(1.4f, 1.4f), 0.52f, imperfectionScale: 0.20f);
        Material matPaver = GetOrMakeMat("Mat_CourtyardPaver", "CourtyardPaver", new Color(0.95f, 0.93f, 0.90f), 0.26f, 0f, new Vector2(4.5f, 8.0f), 0.65f, imperfectionScale: 0.30f);
        Material matLimestone = GetOrMakeMat("Mat_Limestone", "Travertine", StoneTint, 0.26f, 0f, new Vector2(1.8f, 1.0f), 0.44f, imperfectionScale: 0.24f);
        Material matBronze = GetOrMakeMat("Mat_DarkBronze", "Metal_Brushed", DarkBronze, 0.58f, 0.86f, new Vector2(2f, 2f), 0.35f, imperfectionScale: 0.24f);
        Material matBrass = GetOrMakeMat("Mat_SoftBrass", "Metal_Brushed", SoftBrass, 0.72f, 0.90f, new Vector2(2f, 2f), 0.28f, imperfectionScale: 0.22f);
        Material matCeiling = GetOrMakeMat("Mat_CeilingPlaster", "Plaster", new Color(0.96f, 0.95f, 0.92f), 0.08f, 0f, new Vector2(3.0f, 3.0f), 0.20f, imperfectionScale: 0.14f);
        Material matRoofExt = GetOrMakeMat("Mat_RoofMembrane", null, new Color(0.42f, 0.41f, 0.39f), 0.14f, 0f, Vector2.one, 0f, imperfectionScale: 0.22f);
        Material matGlass = GetOrMakeGlassMat("Mat_WindowGlass", new Color(0.84f, 0.92f, 0.96f, 0.08f));
        Material matWater = GetOrMakeWaterMat("Mat_PoolWater", new Color(0.11f, 0.25f, 0.29f, 0.72f));
        Material matBasin = GetOrMakeMat("Mat_PoolBasin", "CourtyardPaver", new Color(0.24f, 0.30f, 0.32f), 0.35f, 0f, new Vector2(2f, 2f), 0.5f, imperfectionScale: 0.28f);
        Material matSoil = GetOrMakeMat("Mat_PlanterSoil", null, SoilTint, 0.06f, 0f, Vector2.one, 0f, imperfectionScale: 0.30f);
        Material matBark = GetOrMakeMat("Mat_TreeBark", "TreeBark", new Color(0.92f, 0.88f, 0.84f), 0.12f, 0f, new Vector2(2.0f, 4.0f), 0.70f);
        Material matFoliage = LoadTexture("LeafCluster") != null
            ? GetOrMakeCutoutMat("Mat_TreeLeaves", "LeafCluster", new Color(0.95f, 0.96f, 0.92f), 0.18f, 0.42f)
            : GetOrMakeMat("Mat_Foliage", "Foliage", new Color(0.94f, 0.96f, 0.92f), 0.18f, 0f, new Vector2(2.0f, 2.0f), 0.40f);
        Material matOrnamentalGrass = LoadTexture("OrnamentalGrass") != null
            ? GetOrMakeCutoutMat("Mat_OrnamentalGrass", "OrnamentalGrass", new Color(0.94f, 0.94f, 0.88f), 0.16f, 0.42f)
            : matFoliage;
        Material matGravel = LoadTexture("GravelApron") != null
            ? GetOrMakeMat("Mat_GravelApron", "GravelApron", new Color(0.95f, 0.93f, 0.89f), 0.10f, 0f, new Vector2(3.5f, 3.5f), 0.65f)
            : GetOrMakeMat("Mat_GravelApron", "CourtyardPaver", new Color(0.67f, 0.64f, 0.59f), 0.08f, 0f, new Vector2(4.0f, 4.0f), 0.60f);
        Material matBoulder = GetOrMakeMat("Mat_GardenBoulder", "Travertine", new Color(0.56f, 0.55f, 0.52f), 0.14f, 0f, new Vector2(1.5f, 1.5f), 0.55f);
        Material matGrass = GetOrMakeMat("Mat_GrassMeadow", "GrassMeadow", new Color(0.95f, 0.96f, 0.92f), 0.08f, 0f, new Vector2(22f, 22f), 0.45f);
        Material matLampEmit = GetOrMakeEmissiveMat("Mat_WarmDiffuser", new Color(1f, 0.95f, 0.86f), new Color(1.0f, 0.88f, 0.68f) * 2.8f);
        Material matRug = GetOrMakeMat("Mat_WoolRug", "WoolRug", new Color(0.95f, 0.93f, 0.90f), 0.06f, 0f, new Vector2(3.5f, 2.5f), 0.55f);

        // 1. Outdoor undulating meadow terrain & perimeter forest
        BuildLandscape(envRoot, matGrass, matBark, matFoliage);

        // 2. Pavilion Floors (exact top Y = 0.00f, TeleportationArea enabled)
        CreateFloorSlab("Floor_W0", -4.62f, 4.62f, -13.62f, -6.50f, matWoodFloor, floorsRoot);
        CreateFloorSlab("Floor_T1", -11.62f, -3.50f, -6.12f, 2.00f, matWoodFloor, floorsRoot);
        CreateFloorSlab("Floor_Corridor_W", -8.92f, -6.08f, 2.00f, 3.00f, matWoodFloor, floorsRoot);
        CreateFloorSlab("Floor_T2", -11.62f, -3.50f, 3.00f, 11.12f, matWoodFloor, floorsRoot);
        CreateFloorSlab("Floor_T4", 3.50f, 11.62f, -6.12f, 2.00f, matWoodFloor, floorsRoot);
        CreateFloorSlab("Floor_Corridor_E", 6.08f, 8.92f, 2.00f, 3.00f, matWoodFloor, floorsRoot);
        CreateFloorSlab("Floor_T3", 3.50f, 11.62f, 3.00f, 11.12f, matWoodFloor, floorsRoot);
        CreateFloorSlab("Floor_Courtyard", -3.50f, 3.50f, -6.50f, 11.12f, matPaver, floorsRoot);

        // Corner masonry returns joining W0 (Z=-6.5) seamlessly to T1/T4 (Z=-6.0)
        CreateSolidBox("CornerReturn_SW", new Vector3(-4.06f, WallH * 0.5f, -6.25f), new Vector3(1.12f, WallH, 0.50f), matExterior, wallsRoot, true);
        CreateSolidBox("CornerReturn_SE", new Vector3(4.06f, WallH * 0.5f, -6.25f), new Vector3(1.12f, WallH, 0.50f), matExterior, wallsRoot, true);

        // 3. Pavilion Walls, Archways, Mullioned Windows & Trim
        // --- W0 (X: [-4.5, 4.5], Z: [-13.5, -6.5]) ---
        BuildWallWithWindowX("Wall_W0_South", -4.5f, 4.5f, -13.5f - WallT * 0.5f, -3.2f, 3.2f, 0.75f, 2.95f, matWall, matBronze, matGlass, wallsRoot, windowsRoot, matLimestone);
        BuildSolidWallZ("Wall_W0_West", -4.5f - WallT * 0.5f, -13.62f, -6.38f, matWall, wallsRoot);
        BuildSolidWallZ("Wall_W0_East", 4.5f + WallT * 0.5f, -13.62f, -6.38f, matWall, wallsRoot);
        BuildWallWithOpeningX("Wall_W0_North", -4.62f, 4.62f, -6.5f + WallT * 0.5f, -1.8f, 1.8f, ArchH, matWall, matOak, wallsRoot, trimRoot);

        // --- T1 (X: [-11.5, -3.5], Z: [-6.0, 2.0]) ---
        BuildSolidWallZ("Wall_T1_West", -11.5f - WallT * 0.5f, -6.12f, 2.12f, matWall, wallsRoot);
        BuildWallWithWindowX("Wall_T1_South", -11.5f, -3.5f, -6.0f - WallT * 0.5f, -9.8f, -5.2f, 0.85f, 2.85f, matWall, matBronze, matGlass, wallsRoot, windowsRoot, matLimestone);
        BuildWallWithOpeningZ("Wall_T1_East", -3.5f + WallT * 0.5f, -6.12f, 2.12f, -3.4f, -0.6f, ArchH, matWall, matOak, wallsRoot, trimRoot);
        BuildWallWithOpeningX("Wall_T1_North", -11.62f, -3.38f, 2.0f + WallT * 0.5f, -8.8f, -6.2f, ArchH, matWall, matOak, wallsRoot, trimRoot);

        // --- West Corridor (X: [-8.8, -6.2], Z: [2.0, 3.0]) ---
        BuildSolidWallZ("Wall_CorrW_West", -8.8f - WallT * 0.5f, 2.0f, 3.0f, matWall, wallsRoot);
        BuildSolidWallZ("Wall_CorrW_East", -6.2f + WallT * 0.5f, 2.0f, 3.0f, matWall, wallsRoot);

        // --- T2 (X: [-11.5, -3.5], Z: [3.0, 11.0]) ---
        BuildSolidWallZ("Wall_T2_West", -11.5f - WallT * 0.5f, 2.88f, 11.12f, matWall, wallsRoot);
        BuildWallWithOpeningX("Wall_T2_South", -11.62f, -3.38f, 3.0f - WallT * 0.5f, -8.8f, -6.2f, ArchH, matWall, matOak, wallsRoot, trimRoot);
        BuildWallWithWindowX("Wall_T2_North", -11.5f, -3.5f, 11.0f + WallT * 0.5f, -10.0f, -5.0f, 0.70f, 2.95f, matWall, matBronze, matGlass, wallsRoot, windowsRoot, matLimestone);
        BuildWallWithOpeningZ("Wall_T2_East", -3.5f + WallT * 0.5f, 2.88f, 11.12f, 5.5f, 8.3f, ArchH, matWall, matOak, wallsRoot, trimRoot);

        // --- T4 (X: [3.5, 11.5], Z: [-6.0, 2.0]) ---
        BuildSolidWallZ("Wall_T4_East", 11.5f + WallT * 0.5f, -6.12f, 2.12f, matWall, wallsRoot);
        BuildWallWithWindowX("Wall_T4_South", 3.5f, 11.5f, -6.0f - WallT * 0.5f, 5.2f, 9.8f, 0.85f, 2.85f, matWall, matBronze, matGlass, wallsRoot, windowsRoot, matLimestone);
        BuildWallWithOpeningZ("Wall_T4_West", 3.5f - WallT * 0.5f, -6.12f, 2.12f, -3.4f, -0.6f, ArchH, matWall, matOak, wallsRoot, trimRoot);
        BuildWallWithOpeningX("Wall_T4_North", 3.38f, 11.62f, 2.0f + WallT * 0.5f, 6.2f, 8.8f, ArchH, matWall, matOak, wallsRoot, trimRoot);

        // --- East Corridor (X: [6.2, 8.8], Z: [2.0, 3.0]) ---
        BuildSolidWallZ("Wall_CorrE_West", 6.2f - WallT * 0.5f, 2.0f, 3.0f, matWall, wallsRoot);
        BuildSolidWallZ("Wall_CorrE_East", 8.8f + WallT * 0.5f, 2.0f, 3.0f, matWall, wallsRoot);

        // --- T3 (X: [3.5, 11.5], Z: [3.0, 11.0]) ---
        BuildWallWithOpeningX("Wall_T3_South", 3.38f, 11.62f, 3.0f - WallT * 0.5f, 6.2f, 8.8f, ArchH, matWall, matOak, wallsRoot, trimRoot);
        BuildWallWithOpeningZ("Wall_T3_West", 3.5f - WallT * 0.5f, 2.88f, 11.12f, 5.5f, 8.3f, ArchH, matWall, matOak, wallsRoot, trimRoot);
        BuildWallWithWindowX("Wall_T3_North", 3.5f, 11.5f, 11.0f + WallT * 0.5f, 5.0f, 10.0f, 0.70f, 2.95f, matWall, matBronze, matGlass, wallsRoot, windowsRoot, matLimestone);
        BuildWallWithWindowZ("Wall_T3_East", 11.5f + WallT * 0.5f, 3.0f, 11.0f, 5.0f, 9.0f, 0.75f, 2.95f, matWall, matBronze, matGlass, wallsRoot, windowsRoot, matLimestone);

        // Baseboards on solid interior walls & oak slat feature panels
        AddBaseboardZ("BB_W0_West", -4.48f, -13.5f, -6.5f, matOak, trimRoot);
        AddBaseboardZ("BB_W0_East", 4.48f, -13.5f, -6.5f, matOak, trimRoot);
        AddBaseboardZ("BB_T1_West", -11.48f, -6.0f, 2.0f, matOak, trimRoot);
        AddBaseboardZ("BB_T2_West", -11.48f, 3.0f, 11.0f, matOak, trimRoot);
        AddBaseboardZ("BB_T4_East", 11.48f, -6.0f, 2.0f, matOak, trimRoot);
        AddBaseboardZ("BB_CorrW_W", -8.78f, 2.0f, 3.0f, matOak, trimRoot);
        AddBaseboardZ("BB_CorrW_E", -6.22f, 2.0f, 3.0f, matOak, trimRoot);
        AddBaseboardZ("BB_CorrE_W", 6.22f, 2.0f, 3.0f, matOak, trimRoot);
        AddBaseboardZ("BB_CorrE_E", 8.78f, 2.0f, 3.0f, matOak, trimRoot);

        // Warm oak slat feature walls (flanking W0 archway — never blocking it!)
        BuildOakSlatPanel("OakSlats_W0_Left", new Vector3(-3.05f, 1.55f, -6.53f), width: 1.75f, height: 2.95f, facingZ: -1f, matOak, trimRoot);
        BuildOakSlatPanel("OakSlats_W0_Right", new Vector3(3.05f, 1.55f, -6.53f), width: 1.75f, height: 2.95f, facingZ: -1f, matOak, trimRoot);
        BuildOakSlatPanelZ("OakSlats_T1_Credenza", new Vector3(-11.44f, 1.55f, -2.0f), lengthZ: 3.3f, height: 2.9f, facingX: 1f, matOak, trimRoot);
        BuildOakSlatPanelZ("OakSlats_T4_Desk", new Vector3(11.44f, 1.55f, -2.0f), lengthZ: 3.3f, height: 2.9f, facingX: -1f, matOak, trimRoot);

        // Subtle warm cove graze Area lights tucked behind the oak slat strips (even wash, zero circular hotspot)
        Color coveWarm = new Color(1.0f, 0.8745f, 0.7098f); // #FFDFB5
        AddBakedAreaLight("CoveLight_W0_Left",  new Vector3(-3.05f, 2.75f, -6.74f), Quaternion.Euler(26f, 0f, 0f), new Vector2(1.65f, 0.28f), coveWarm, 1.45f, 5.0f, lightingRoot);
        AddBakedAreaLight("CoveLight_W0_Right", new Vector3( 3.05f, 2.75f, -6.74f), Quaternion.Euler(26f, 0f, 0f), new Vector2(1.65f, 0.28f), coveWarm, 1.45f, 5.0f, lightingRoot);
        AddBakedAreaLight("CoveLight_T1_Slat",  new Vector3(-11.12f, 2.75f, -2.0f), Quaternion.Euler(28f, -90f, 0f), new Vector2(3.2f, 0.30f), coveWarm, 1.85f, 5.5f, lightingRoot);
        AddBakedAreaLight("CoveLight_T4_Slat",  new Vector3( 11.10f, 2.75f, -2.0f), Quaternion.Euler(30f,  90f, 0f), new Vector2(3.4f, 0.32f), coveWarm, 2.60f, 6.0f, lightingRoot);

        // Baked Skylight Area Lights pouring soft natural cool sky bounce into every room (airy Scandinavian gallery feel while keeping real-time shadows crisp)
        Color skyBounce = new Color(0.86f, 0.93f, 1.0f);
        AddBakedAreaLight("SkylightArea_W0", new Vector3( 0.0f, WallH + 0.06f, -10.0f), Quaternion.Euler(90f, 0f, 0f), new Vector2(2.4f, 1.8f), skyBounce, 2.00f, 9.0f, lightingRoot);
        AddBakedAreaLight("SkylightArea_T1", new Vector3(-7.5f, WallH + 0.06f,  -2.0f), Quaternion.Euler(90f, 0f, 0f), new Vector2(2.4f, 1.8f), skyBounce, 2.00f, 9.0f, lightingRoot);
        AddBakedAreaLight("SkylightArea_T2", new Vector3(-7.5f, WallH + 0.06f,   7.0f), Quaternion.Euler(90f, 0f, 0f), new Vector2(2.4f, 1.8f), skyBounce, 2.00f, 9.0f, lightingRoot);
        AddBakedAreaLight("SkylightArea_T3", new Vector3( 7.5f, WallH + 0.06f,   7.0f), Quaternion.Euler(90f, 0f, 0f), new Vector2(2.4f, 1.8f), skyBounce, 2.00f, 9.0f, lightingRoot);
        AddBakedAreaLight("SkylightArea_T4", new Vector3( 7.5f, WallH + 0.06f,  -2.0f), Quaternion.Euler(90f, 0f, 0f), new Vector2(2.4f, 1.8f), skyBounce, 2.15f, 9.5f, lightingRoot);

        // Recessed ceiling perimeter crown coves in all 5 rooms for crisp architectural molding
        AddCeilingCrownCoves(trimRoot, matOak);

        // 4. Ceilings / Roof Slabs with Recessed Skylights (under Architecture/Ceilings for instant toggle)
        CreateRoofWithSkylight("Roof_W0", -4.84f, 4.84f, -13.84f, -6.26f, 0.0f, -10.0f, 2.6f, 2.0f, matCeiling, matRoofExt, matOak, matBronze, matGlass, ceilingsRoot);
        CreateRoofWithSkylight("Roof_T1", -11.84f, -3.26f, -6.34f, 2.24f, -7.5f, -2.0f, 2.6f, 2.0f, matCeiling, matRoofExt, matOak, matBronze, matGlass, ceilingsRoot);
        CreateRoofSlab("Roof_CorrW", -9.04f, -5.96f, 2.00f, 3.00f, matCeiling, matRoofExt, matOak, ceilingsRoot);
        CreateRoofWithSkylight("Roof_T2", -11.84f, -3.26f, 2.76f, 11.34f, -7.5f, 7.0f, 2.6f, 2.0f, matCeiling, matRoofExt, matOak, matBronze, matGlass, ceilingsRoot);
        CreateRoofWithSkylight("Roof_T4", 3.26f, 11.84f, -6.34f, 2.24f, 7.5f, -2.0f, 2.6f, 2.0f, matCeiling, matRoofExt, matOak, matBronze, matGlass, ceilingsRoot);
        CreateRoofSlab("Roof_CorrE", 5.96f, 9.04f, 2.00f, 3.00f, matCeiling, matRoofExt, matOak, ceilingsRoot);
        CreateRoofWithSkylight("Roof_T3", 3.26f, 11.84f, 2.76f, 11.34f, 7.5f, 7.0f, 2.6f, 2.0f, matCeiling, matRoofExt, matOak, matBronze, matGlass, ceilingsRoot);

        // 5. Central Sunlit Courtyard (Pergola, Reflecting Pool, Planters, Bollards, Map Sign)
        BuildCourtyard(courtyardRoot, signageRoot, lightingRoot, matCedar, matLimestone, matWater, matBasin, matSoil, matBark, matFoliage, matBronze, matLampEmit);

        // 5b. Exterior Grounding (gravel apron, travertine curb, shrubs, meadow tufts, boulders)
        BuildExteriorGrounding(envRoot, matGravel, matLimestone, matFoliage, matOrnamentalGrass, matBoulder);

        // 5c. Atmospheric Particles & Subtle Sunbeam Shafts
        BuildAtmosphereFX(envRoot);

        // 5d. Runtime Atmosphere Dynamics (rippling water + swaying canopies)
        StudyAtmosphereDynamics dynamics = envRoot.gameObject.GetComponent<StudyAtmosphereDynamics>();
        if (dynamics == null)
            dynamics = envRoot.gameObject.AddComponent<StudyAtmosphereDynamics>();
        dynamics.poolWaterMaterial = matWater;

        // 5e. GPU-Instanced Foliage (3,600 meadow grass clumps + 450 wildflowers + 180 groundcover scatter)
        StudyInstancedFoliage instanced = envRoot.gameObject.GetComponent<StudyInstancedFoliage>();
        if (instanced == null)
            instanced = envRoot.gameObject.AddComponent<StudyInstancedFoliage>();
        instanced.grassMaterial = GetOrMakeInstancedMat("Mat_InstancedGrass", new Color(0.95f, 0.96f, 0.90f), 0.16f);
        instanced.flowerMaterial = GetOrMakeInstancedMat("Mat_InstancedWildflower", new Color(0.98f, 0.94f, 0.84f), 0.22f);
        instanced.scatterMaterial = GetOrMakeInstancedMat("Mat_InstancedGroundcover", new Color(0.85f, 0.88f, 0.78f), 0.14f);
        instanced.Rebuild();

        // 6. Populate Rooms W0, T1, T2, T3, T4
        BuildRoomW0(NewGroup("W0_WarmUp", propsRoot), signageRoot, lightingRoot, matOak, matBrass, matBronze, matLampEmit, matBark, matFoliage);
        BuildRoomT1(NewGroup("T1_Vases", propsRoot), signageRoot, lightingRoot, matWalnut, matBrass, matBronze, matLampEmit);
        BuildRoomT2(NewGroup("T2_Sofa", propsRoot), signageRoot, lightingRoot, matRug, matBrass, matBronze, matLampEmit, matBark, matFoliage);
        BuildRoomT3(NewGroup("T3_Chairs", propsRoot), signageRoot, lightingRoot, matRug, matWalnut, matBrass, matBronze, matLampEmit);
        BuildRoomT4(NewGroup("T4_Desk", propsRoot), signageRoot, lightingRoot, matWalnut, matOak, matBrass, matBronze, matLampEmit);

        // 7. Light Probe Group + Per-Room Box-Projected Reflection Probes
        BuildLightProbeGroup(lightingRoot);
        CreateReflectionProbe("Probe_Courtyard", new Vector3(0f, 2.0f, 0.5f), new Vector3(12f, 6f, 20f), 512, lightingRoot);
        CreateReflectionProbe("Probe_W0", new Vector3(0f, 1.8f, -10.0f), new Vector3(9.5f, 4.0f, 7.5f), 256, lightingRoot);
        CreateReflectionProbe("Probe_T1", new Vector3(-7.5f, 1.8f, -2.0f), new Vector3(8.5f, 4.0f, 8.5f), 256, lightingRoot);
        CreateReflectionProbe("Probe_T2", new Vector3(-7.5f, 1.8f,  7.0f), new Vector3(8.5f, 4.0f, 8.5f), 256, lightingRoot);
        CreateReflectionProbe("Probe_T3", new Vector3( 7.5f, 1.8f,  7.0f), new Vector3(8.5f, 4.0f, 8.5f), 256, lightingRoot);
        CreateReflectionProbe("Probe_T4", new Vector3( 7.5f, 1.8f, -2.0f), new Vector3(8.5f, 4.0f, 8.5f), 256, lightingRoot);

        // 8. XR Interaction Manager + XR Origin (XR Rig) with StudyDesktopWalk
        SetupXRRig();

        // Save scene first, then bake Global Illumination + Light Probes + Reflection Probes into LightingData.asset
        if (!EditorSceneManager.SaveScene(scene, ScenePath))
            throw new IOException("Failed to save " + ScenePath);

        BakeGlobalIllumination();

        if (!EditorSceneManager.SaveScene(scene, ScenePath))
            throw new IOException("Failed to save baked " + ScenePath);

        if (savePristine)
        {
            File.Copy(ScenePath, PristineScenePath, overwrite: true);
            AssetDatabase.ImportAsset(PristineScenePath, ImportAssetOptions.ForceUpdate);
        }

        AddSceneToBuildSettings(ScenePath);
        AssetDatabase.SaveAssets();
        Debug.Log("[StudySceneBuilder] Built, baked GI, and saved 5-room courtyard pavilion scene to " + ScenePath);
    }

    // -------------------------------------------------------------------------
    // Room Builders
    // -------------------------------------------------------------------------

    static void BuildRoomW0(Transform root, Transform signageRoot, Transform lightingRoot,
        Material matOak, Material matBrass, Material matBronze, Material matEmit, Material matBark, Material matFoliage)
    {
        AddPendantLight("Pendant_W0", new Vector3(0f, WallH, -9.2f), 0.72f, 4.6f, 9.5f, matBronze, matBrass, matEmit, lightingRoot);
        AddSpotLight("Spot_W0_Pedestal", new Vector3(0.65f, 3.25f, -10.2f), new Vector3(0f, 0.75f, -8.3f), 4.6f, 58f, 8.0f, lightingRoot, castShadows: true);

        // Practice pedestal
        GameObject pedestal = LoadOrFallbackModel("Practice_Pedestal", "PracticePedestal",
            new Vector3(0f, 0f, -8.3f), Quaternion.identity,
            new Vector3(2.20f, 0.90f, 0.65f),
            GetOrMakeMat("Mat_Practice_Pedestal", "Travertine", new Color(0.88f, 0.86f, 0.82f), 0.25f, 0f, Vector2.one, 0.30f),
            root, boxCollider: true);
        float topY = GetTopY(pedestal);

        // Three distinct practice objects (ceramic glaze PBR sheen + non-static so edits leave no baked shadow ghost)
        Material matSphere = GetOrMakeMat("Mat_Practice_Sphere", "Ceramic_Glaze", new Color(0.29f, 0.49f, 0.56f), 0.78f, 0.04f, Vector2.one, 0.25f, imperfectionScale: 0.16f);
        Material matSculpt = GetOrMakeMat("Mat_Practice_Sculpture", "OakWood", new Color(0.86f, 0.72f, 0.54f), 0.48f, 0.0f, Vector2.one, 0.25f, imperfectionScale: 0.16f);
        Material matBowl = GetOrMakeMat("Mat_Practice_Bowl", "Ceramic_Glaze", new Color(0.79f, 0.50f, 0.36f), 0.42f, 0.0f, Vector2.one, 0.22f, imperfectionScale: 0.16f);

        GameObject sphere = LoadOrFallbackModel("Practice_Sphere", "PracticeSphere",
            new Vector3(-0.65f, topY, -8.3f), Quaternion.identity, new Vector3(0.28f, 0.28f, 0.28f),
            matSphere, root, boxCollider: false, fallbackPrim: PrimitiveType.Sphere);
        PlaceFlushOnSurface(sphere, topY);

        GameObject sculpture = LoadOrFallbackModel("Practice_Sculpture", "PracticeSculpture",
            new Vector3(0f, topY, -8.3f), Quaternion.identity, new Vector3(0.24f, 0.42f, 0.24f),
            matSculpt, root, boxCollider: false, fallbackPrim: PrimitiveType.Capsule);
        PlaceFlushOnSurface(sculpture, topY);

        GameObject bowl = LoadOrFallbackModel("Practice_Bowl", "PracticeBowl",
            new Vector3(0.65f, topY, -8.3f), Quaternion.identity, new Vector3(0.36f, 0.16f, 0.36f),
            matBowl, root, boxCollider: false, fallbackPrim: PrimitiveType.Cylinder);
        PlaceFlushOnSurface(bowl, topY);

        // Welcome & Task easels flanking the pedestal
        PlaceSignEasel("Sign_W0_Welcome", new Vector3(-2.85f, 0f, -8.55f), new Vector3(0f, 1.35f, -11.4f), "Sign_W0_Welcome", signageRoot, matOak, matBronze);
        PlaceSignEasel("Sign_W0_Task", new Vector3(2.85f, 0f, -8.55f), new Vector3(0f, 1.35f, -11.4f), "Sign_W0_Task", signageRoot, matOak, matBronze);

        // Framed art canvas on West wall
        PlaceWallArt("ArtCanvas_1", new Vector3(-4.50f, 1.72f, -10.0f), Vector3.right, Vector3.up, 1.45f, 1.05f, "ArtCanvas_1", root, matOak);

        // Corner indoor potted plant
        PlaceIndoorPlant("Plant_W0_NE", new Vector3(3.65f, 0f, -7.45f), root, matBark, matFoliage);
    }

    static void BuildRoomT1(Transform root, Transform signageRoot, Transform lightingRoot,
        Material matWalnut, Material matBrass, Material matBronze, Material matEmit)
    {
        AddPendantLight("Pendant_T1", new Vector3(-7.5f, WallH, -2.0f), 0.72f, 4.5f, 9.5f, matBronze, matBrass, matEmit, lightingRoot);
        AddSpotLight("Spot_T1_Vases", new Vector3(-7.1f, 3.25f, -1.6f), new Vector3(-9.4f, 0.95f, -2.0f), 5.0f, 56f, 7.5f, lightingRoot, castShadows: true);

        // Credenza against West wall facing East (+X, rot Y = 90)
        GameObject credenza = LoadOrFallbackModel("Credenza", "Credenza",
            new Vector3(-9.4f, 0f, -2.0f), Quaternion.Euler(0f, 90f, 0f),
            new Vector3(2.80f, 0.80f, 0.56f), matWalnut, root, boxCollider: true);
        float topY = GetTopY(credenza);

        // 3 distinct vases flush on credenza top (handmade ceramic glaze PBR maps)
        Material matVaseL = GetOrMakeMat("Mat_Vase_Left", "Ceramic_Glaze", new Color(0.616f, 0.694f, 0.643f), 0.62f, 0.0f, Vector2.one, 0.22f, imperfectionScale: 0.18f);   // sage-celadon #9DB1A4
        Material matVaseM = GetOrMakeMat("Mat_Vase_Middle", "Ceramic_Glaze", new Color(0.953f, 0.945f, 0.925f), 0.80f, 0.0f, Vector2.one, 0.20f, imperfectionScale: 0.15f); // warm porcelain #F3F1EC
        Material matVaseR = GetOrMakeMat("Mat_Vase_Right", "Plaster", new Color(0.780f, 0.600f, 0.478f), 0.34f, 0.0f, Vector2.one, 0.24f, imperfectionScale: 0.20f); // matte terracotta-sand #C7997A

        GameObject vaseLeft = LoadOrFallbackModel("Vase_Left", "Vase_Left",
            new Vector3(-9.4f, topY, -1.05f), Quaternion.Euler(0f, 90f, 0f),
            new Vector3(0.24f, 0.42f, 0.24f), matVaseL, root, boxCollider: false, fallbackPrim: PrimitiveType.Cylinder);
        PlaceFlushOnSurface(vaseLeft, topY);

        // Middle white vase rotated so twin handles extend unmistakably along Z when viewed from East
        GameObject vaseMiddle = LoadOrFallbackModel("Vase_Middle", "Vase_Middle",
            new Vector3(-9.4f, topY, -2.00f), Quaternion.Euler(0f, 90f, 0f),
            new Vector3(0.28f, 0.50f, 0.28f), matVaseM, root, boxCollider: false, fallbackPrim: PrimitiveType.Cylinder);
        PlaceFlushOnSurface(vaseMiddle, topY);
        EnsureVaseHandlesAlongZ(vaseMiddle);

        GameObject vaseRight = LoadOrFallbackModel("Vase_Right", "Vase_Right",
            new Vector3(-9.4f, topY, -2.95f), Quaternion.Euler(0f, 90f, 0f),
            new Vector3(0.24f, 0.40f, 0.24f), matVaseR, root, boxCollider: false, fallbackPrim: PrimitiveType.Cylinder);
        PlaceFlushOnSurface(vaseRight, topY);

        // Instruction easel cleanly visible beside credenza
        PlaceSignEasel("Sign_T1_Instructions", new Vector3(-9.0f, 0f, 0.15f), new Vector3(-5.6f, 1.35f, -2.0f),
            "Sign_T1_Task", signageRoot, matWalnut, matBronze);

        // Wall art on North wall beside corridor
        PlaceWallArt("ArtCanvas_2", new Vector3(-4.9f, 1.72f, 2.00f), Vector3.back, Vector3.up, 1.30f, 0.95f, "ArtCanvas_2", root, matWalnut);
    }

    static void BuildRoomT2(Transform root, Transform signageRoot, Transform lightingRoot,
        Material matRug, Material matBrass, Material matBronze, Material matEmit, Material matBark, Material matFoliage)
    {
        AddPendantLight("Pendant_T2", new Vector3(-7.5f, WallH, 7.0f), 0.72f, 4.4f, 9.5f, matBronze, matBrass, matEmit, lightingRoot);
        AddSpotLight("Spot_T2_Sofa", new Vector3(-7.1f, 3.25f, 4.9f), new Vector3(-7.5f, 0.65f, 7.8f), 4.6f, 68f, 8.5f, lightingRoot, castShadows: true);

        // Wool area rug
        GameObject rug = CreateSolidBox("LoungeRug_T2", new Vector3(-7.5f, 0.008f, 7.2f), new Vector3(4.2f, 0.016f, 2.6f), matRug, root, true);
        rug.transform.localPosition = new Vector3(-7.5f, 0.008f, 7.2f);

        // ModularSofa root (NO collider on root!) rotated Y=180 so it faces South (-Z) toward entry & viewer
        GameObject sofaRoot = new GameObject("ModularSofa");
        sofaRoot.transform.SetParent(root, false);
        sofaRoot.transform.localPosition = new Vector3(-7.5f, 0f, 7.8f);
        sofaRoot.transform.localRotation = Quaternion.Euler(0f, 180f, 0f);

        Material matFrame = GetOrMakeMat("Mat_Sofa_Frame", "Boucle", new Color(0.741f, 0.722f, 0.686f), 0.14f, 0f, new Vector2(3.5f, 2.0f), 0.45f);       // warm stone gray #BDB8AF
        Material matCushL = GetOrMakeMat("Mat_Sofa_Cushion_Left", "Boucle", new Color(0.914f, 0.894f, 0.851f), 0.12f, 0f, new Vector2(2.2f, 2.2f), 0.40f);
        Material matCushM = GetOrMakeMat("Mat_Sofa_Cushion_Middle", "Boucle", new Color(0.914f, 0.894f, 0.851f), 0.12f, 0f, new Vector2(2.2f, 2.2f), 0.40f);
        Material matCushR = GetOrMakeMat("Mat_Sofa_Cushion_Right", "Boucle", new Color(0.914f, 0.894f, 0.851f), 0.12f, 0f, new Vector2(2.2f, 2.2f), 0.40f);

        GameObject frame = LoadOrFallbackModel("Sofa_Frame", "Sofa_Frame",
            Vector3.zero, Quaternion.identity, new Vector3(2.60f, 0.78f, 0.92f),
            matFrame, sofaRoot.transform, boxCollider: false);
        PlaceFlushOnSurface(frame, 0.016f);

        GameObject cL = LoadOrFallbackModel("Sofa_Cushion_Left", "Sofa_Cushion",
            new Vector3(-0.80f, 0.28f, 0.12f), Quaternion.identity, new Vector3(0.78f, 0.20f, 0.72f),
            matCushL, sofaRoot.transform, boxCollider: false);
        GameObject cM = LoadOrFallbackModel("Sofa_Cushion_Middle", "Sofa_Cushion",
            new Vector3(0.0f, 0.28f, 0.12f), Quaternion.identity, new Vector3(0.78f, 0.20f, 0.72f),
            matCushM, sofaRoot.transform, boxCollider: false);
        GameObject cR = LoadOrFallbackModel("Sofa_Cushion_Right", "Sofa_Cushion",
            new Vector3(0.80f, 0.28f, 0.12f), Quaternion.identity, new Vector3(0.78f, 0.20f, 0.72f),
            matCushR, sofaRoot.transform, boxCollider: false);

        // Keep exact local cushion offset unless OBJ wasn't loaded (fallback cube sits centered)
        if (!ModelExists("Sofa_Cushion"))
        {
            cL.transform.localPosition = new Vector3(-0.80f, 0.36f, 0.08f);
            cM.transform.localPosition = new Vector3(0.00f, 0.36f, 0.08f);
            cR.transform.localPosition = new Vector3(0.80f, 0.36f, 0.08f);
        }

        // Floor lamp & indoor plant
        GameObject lamp = LoadOrFallbackModel("FloorLamp_T2", "FloorLamp",
            new Vector3(-9.5f, 0f, 8.0f), Quaternion.identity, new Vector3(0.38f, 1.62f, 0.38f),
            matBrass, root, boxCollider: false, fallbackPrim: PrimitiveType.Cylinder);
        PlaceFlushOnSurface(lamp, 0.0f);
        AddMixedDownSpotLight("Light_FloorLamp_T2", new Vector3(-9.42f, 1.24f, 7.96f), new Vector3(-8.75f, 0f, 7.8f),
            new Color(1.0f, 0.86f, 0.66f), 2.8f, 116f, 45f, 5.5f, 0.85f, lightingRoot);

        PlaceIndoorPlant("IndoorPlant_T2", new Vector3(-5.3f, 0f, 8.2f), root, matBark, matFoliage);

        // Wall art on West wall
        PlaceWallArt("ArtCanvas_3", new Vector3(-11.50f, 1.72f, 7.2f), Vector3.right, Vector3.up, 1.50f, 1.05f, "ArtCanvas_3", root, matBronze);

        // Instruction easel cleanly framed on East side facing viewer at (-7.2, 3.6)
        PlaceSignEasel("Sign_T2_Instructions", new Vector3(-5.25f, 0f, 6.75f), new Vector3(-7.2f, 1.35f, 3.6f),
            "Sign_T2_Task", signageRoot, matBrass, matBronze);
    }

    static void BuildRoomT3(Transform root, Transform signageRoot, Transform lightingRoot,
        Material matRug, Material matWalnut, Material matBrass, Material matBronze, Material matEmit)
    {
        AddPendantLight("Pendant_T3", new Vector3(7.5f, WallH, 7.2f), 0.72f, 4.8f, 9.8f, matBronze, matBrass, matEmit, lightingRoot);
        AddSpotLight("Spot_T3_Chairs", new Vector3(7.5f, 3.28f, 5.2f), new Vector3(7.5f, 0.45f, 8.2f), 5.0f, 82f, 9.5f, lightingRoot, castShadows: true);

        // Living rug & coffee table
        CreateSolidBox("LivingRug", new Vector3(7.5f, 0.008f, 6.0f), new Vector3(4.2f, 0.016f, 3.0f), matRug, root, true);

        GameObject coffeeTable = LoadOrFallbackModel("CoffeeTable", "CoffeeTable",
            new Vector3(7.5f, 0f, 6.0f), Quaternion.identity, new Vector3(1.50f, 0.42f, 0.85f),
            matWalnut, root, boxCollider: true);
        PlaceFlushOnSurface(coffeeTable, 0.016f);

        // 4 chairs interleaved [Beige, Blue, Beige, Blue] facing South (-Z)
        Material matBeige1 = GetOrMakeMat("Mat_Chair_Beige_1", "Boucle", new Color(0.824f, 0.737f, 0.600f), 0.18f, 0f, new Vector2(2f, 2f), 0.38f); // #D2BC99
        Material matBlue1 = GetOrMakeMat("Mat_Chair_Blue_1", "Boucle", new Color(0.129f, 0.227f, 0.361f), 0.20f, 0f, new Vector2(2f, 2f), 0.38f);   // #213A5C
        Material matBeige2 = GetOrMakeMat("Mat_Chair_Beige_2", "Boucle", new Color(0.824f, 0.737f, 0.600f), 0.18f, 0f, new Vector2(2f, 2f), 0.38f);
        Material matBlue2 = GetOrMakeMat("Mat_Chair_Blue_2", "Boucle", new Color(0.129f, 0.227f, 0.361f), 0.20f, 0f, new Vector2(2f, 2f), 0.38f);

        PlaceChair("Chair_Beige_1", new Vector3(5.55f, 0f, 9.15f), 180f, matBeige1, root);
        PlaceChair("Chair_Blue_1",  new Vector3(6.85f, 0f, 9.15f), 180f, matBlue1, root);
        PlaceChair("Chair_Beige_2", new Vector3(8.15f, 0f, 9.15f), 180f, matBeige2, root);
        PlaceChair("Chair_Blue_2",  new Vector3(9.45f, 0f, 9.15f), 180f, matBlue2, root);

        // Instruction easel cleanly framed on East side facing viewer at (7.5, 3.0)
        PlaceSignEasel("Sign_T3_Instructions", new Vector3(9.75f, 0f, 6.75f), new Vector3(7.5f, 1.35f, 3.0f),
            "Sign_T3_Task", signageRoot, matWalnut, matBronze);
    }

    static void BuildRoomT4(Transform root, Transform signageRoot, Transform lightingRoot,
        Material matWalnut, Material matOak, Material matBrass, Material matBronze, Material matEmit)
    {
        AddPendantLight("Pendant_T4", new Vector3(7.7f, WallH, -2.0f), 0.72f, 5.0f, 9.8f, matBronze, matBrass, matEmit, lightingRoot);
        AddSpotLight("Spot_T4_DeskRight", new Vector3(7.5f, 3.25f, -2.35f), new Vector3(9.5f, 0.70f, -2.0f), 5.0f, 72f, 8.2f, lightingRoot, castShadows: true);

        // StudyDesk at (9.5, 0, -2.0) rotated Y=-90 so front (+Z local) faces West (-X) and left (+X local) sits at North (+Z)
        GameObject desk = LoadOrFallbackModel("StudyDesk", "StudyDesk",
            new Vector3(9.5f, 0f, -2.0f), Quaternion.Euler(0f, -90f, 0f),
            new Vector3(1.85f, 0.75f, 0.82f), matWalnut, root, boxCollider: true);
        float topY = GetTopY(desk);

        // Desktop props grouped on viewer's LEFT (North, Z = -1.16..-1.65), leaving RIGHT corner (Z ≈ -2.70) open & clean
        Material matMonitorBody = GetOrMakeMat("Mat_MonitorBody", null, new Color(0.15f, 0.16f, 0.17f), 0.55f, 0.65f, Vector2.one, 0f);
        GameObject monitor = LoadOrFallbackModel("Desk_Monitor", "DeskMonitor",
            new Vector3(9.72f, topY, -1.65f), Quaternion.Euler(0f, -90f, 0f),
            new Vector3(0.61f, 0.46f, 0.17f), matMonitorBody, root, boxCollider: false);
        PlaceFlushOnSurface(monitor, topY);
        AddMonitorScreenGlow(monitor);

        Material matNotebook = GetOrMakeMat("Mat_DeskNotebook", null, new Color(0.24f, 0.34f, 0.42f), 0.22f, 0f, Vector2.one, 0f);
        GameObject notebook = LoadOrFallbackModel("Desk_Notebook", "OpenNotebook",
            new Vector3(9.30f, topY, -1.60f), Quaternion.Euler(0f, -78f, 0f),
            new Vector3(0.34f, 0.026f, 0.24f), matNotebook, root, boxCollider: false);
        PlaceFlushOnSurface(notebook, topY);

        Material matMug = GetOrMakeMat("Mat_DeskMug", "Ceramic_Glaze", new Color(0.92f, 0.88f, 0.81f), 0.76f, 0f, Vector2.one, 0.20f, imperfectionScale: 0.15f);
        GameObject mug = LoadOrFallbackModel("Desk_Mug", "DeskMug",
            new Vector3(9.32f, topY, -1.16f), Quaternion.Euler(0f, -35f, 0f),
            new Vector3(0.119f, 0.095f, 0.084f), matMug, root, boxCollider: false, fallbackPrim: PrimitiveType.Cylinder);
        PlaceFlushOnSurface(mug, topY);

        // Desk chair tucked slightly north so right corner stays wide open (warm charcoal so silhouette & weave read clearly)
        Material matDeskChair = GetOrMakeMat("Mat_DeskChair", "Boucle", new Color(0.32f, 0.30f, 0.28f), 0.28f, 0f, new Vector2(2f, 2f), 0.35f);
        PlaceChair("Desk_Chair", new Vector3(8.45f, 0f, -1.40f), 115f, matDeskChair, root);

        // Floating walnut wall shelves on East wall behind the desk with book stacks
        Material matBooksA = GetOrMakeMat("Mat_Books_A", null, new Color(0.60f, 0.45f, 0.34f), 0.22f, 0f, Vector2.one, 0f);
        Material matBooksB = GetOrMakeMat("Mat_Books_B", null, new Color(0.28f, 0.38f, 0.44f), 0.22f, 0f, Vector2.one, 0f);
        for (int s = 0; s < 2; s++)
        {
            float sy = 1.62f + s * 0.46f;
            CreateSolidBox($"WallShelf_T4_{s + 1}", new Vector3(11.20f, sy, -2.0f), new Vector3(0.28f, 0.04f, 1.95f), matWalnut, root, true);
            float shelfTop = sy + 0.02f;
            GameObject books = LoadOrFallbackModel($"BookStack_T4_{s + 1}", "BookStack",
                new Vector3(11.20f, shelfTop, -2.0f + (s == 0 ? -0.45f : 0.42f)),
                Quaternion.Euler(0f, s == 0 ? -85f : -95f, 0f),
                new Vector3(0.26f, 0.18f, 0.22f), s == 0 ? matBooksA : matBooksB, root, boxCollider: false);
            PlaceFlushOnSurface(books, shelfTop);
        }

        // Instruction easel cleanly framed on South side of desk facing NW toward (6.6, -2.0)
        PlaceSignEasel("Sign_T4_Instructions", new Vector3(9.0f, 0f, -4.15f), new Vector3(6.6f, 1.35f, -2.0f),
            "Sign_T4_Task", signageRoot, matOak, matBronze);
    }

    static void BuildCourtyard(Transform courtyardRoot, Transform signageRoot, Transform lightingRoot,
        Material matCedar, Material matLimestone, Material matWater, Material matBasin,
        Material matSoil, Material matBark, Material matFoliage, Material matBronze, Material matEmit)
    {
        // Overhead cedar pergola casting crisp architectural slatted shadows
        Transform pergola = NewGroup("Pergola", courtyardRoot);
        float py = WallH - 0.05f;
        // Main longitudinal edge beams
        CreateSolidBox("Pergola_Beam_W", new Vector3(-3.38f, py, 1.6f), new Vector3(0.16f, 0.22f, 15.6f), matCedar, pergola, false);
        CreateSolidBox("Pergola_Beam_E", new Vector3(3.38f, py, 1.6f), new Vector3(0.16f, 0.22f, 15.6f), matCedar, pergola, false);
        // Transverse cross beams
        float[] mainZ = { -5.8f, -0.5f, 5.2f, 9.2f };
        for (int i = 0; i < mainZ.Length; i++)
            CreateSolidBox($"Pergola_Cross_{i}", new Vector3(0f, py + 0.04f, mainZ[i]), new Vector3(7.10f, 0.18f, 0.14f), matCedar, pergola, false);
        // 16 slatted rafters
        const int rafterCount = 16;
        for (int i = 0; i < rafterCount; i++)
        {
            float z = Mathf.Lerp(-5.5f, 8.9f, i / (float)(rafterCount - 1));
            CreateSolidBox($"Pergola_Rafter_{i:00}", new Vector3(0f, py + 0.16f, z), new Vector3(7.00f, 0.10f, 0.08f), matCedar, pergola, false);
        }

        // Shallow reflecting pool (2.6m x 3.4m beveled limestone coping, translucent water over submerged river pebbles + bronze spout)
        Transform pool = NewGroup("ReflectingPool", courtyardRoot);
        Vector3 pc = new Vector3(0f, 0f, -0.5f);
        float pw = 2.6f, pd = 3.4f, rim = 0.18f, rimH = 0.18f;
        CreateBeveledWorldBox("Pool_Rim_N", new Vector3(pc.x, rimH * 0.5f, pc.z + (pd - rim) * 0.5f), new Vector3(pw, rimH, rim), matLimestone, pool, true, 0.015f, 0.75f);
        CreateBeveledWorldBox("Pool_Rim_S", new Vector3(pc.x, rimH * 0.5f, pc.z - (pd - rim) * 0.5f), new Vector3(pw, rimH, rim), matLimestone, pool, true, 0.015f, 0.75f);
        CreateBeveledWorldBox("Pool_Rim_W", new Vector3(pc.x - (pw - rim) * 0.5f, rimH * 0.5f, pc.z), new Vector3(rim, rimH, pd - rim * 2f), matLimestone, pool, true, 0.015f, 0.75f);
        CreateBeveledWorldBox("Pool_Rim_E", new Vector3(pc.x + (pw - rim) * 0.5f, rimH * 0.5f, pc.z), new Vector3(rim, rimH, pd - rim * 2f), matLimestone, pool, true, 0.015f, 0.75f);
        CreateSolidBox("Pool_Basin", new Vector3(pc.x, 0.01f, pc.z), new Vector3(pw - rim * 2f, 0.02f, pd - rim * 2f), matBasin, pool, false);
        CreateSolidBox("Pool_Water", new Vector3(pc.x, 0.13f, pc.z), new Vector3(pw - rim * 2f, 0.012f, pd - rim * 2f), matWater, pool, false);

        // Submerged river pebbles on the pool basin visible through translucent water
        Transform pebbles = NewGroup("Pool_Pebbles", pool);
        var prng = new System.Random(4242);
        Material matPebbleDark = GetOrMakeMat("Mat_RiverPebbleDark", "Travertine", new Color(0.24f, 0.27f, 0.28f), 0.72f, 0f, Vector2.one, 0.25f);
        Material matPebbleLight = GetOrMakeMat("Mat_RiverPebbleLight", "Travertine", new Color(0.46f, 0.48f, 0.46f), 0.65f, 0f, Vector2.one, 0.25f);
        for (int i = 0; i < 42; i++)
        {
            float px = pc.x + (float)(prng.NextDouble() * (pw - rim * 2.8f) - (pw - rim * 2.8f) * 0.5f);
            float pz = pc.z + (float)(prng.NextDouble() * (pd - rim * 2.8f) - (pd - rim * 2.8f) * 0.5f);
            float sx = 0.06f + (float)prng.NextDouble() * 0.09f;
            float sz = sx * (0.72f + (float)prng.NextDouble() * 0.42f);
            float sy = sx * 0.36f;
            GameObject peb = GameObject.CreatePrimitive(PrimitiveType.Sphere);
            peb.name = $"Pebble_{i:00}";
            peb.transform.SetParent(pebbles, false);
            peb.transform.position = new Vector3(px, 0.024f + sy * 0.25f, pz);
            peb.transform.rotation = Quaternion.Euler(0f, (float)prng.NextDouble() * 360f, 0f);
            peb.transform.localScale = new Vector3(sx, sy, sz);
            Object.DestroyImmediate(peb.GetComponent<Collider>());
            peb.GetComponent<MeshRenderer>().sharedMaterial = (i % 3 == 0) ? matPebbleLight : matPebbleDark;
        }
        // Minimalist brushed-bronze water spout on the north coping
        CreateBeveledWorldBox("Pool_Spout_Plate", new Vector3(pc.x, 0.21f, pc.z + pd * 0.5f - rim + 0.02f), new Vector3(0.22f, 0.07f, 0.03f), matBronze, pool, false, 0.006f, 2f);
        CreateBeveledWorldBox("Pool_Spout_Lip", new Vector3(pc.x, 0.195f, pc.z + pd * 0.5f - rim - 0.09f), new Vector3(0.08f, 0.022f, 0.22f), matBronze, pool, false, 0.004f, 2f);

        // 4 corner courtyard planter boxes with trees
        Vector2[] planters =
        {
            new Vector2(-2.55f, -4.6f),
            new Vector2(2.55f, -4.6f),
            new Vector2(-2.55f, 4.2f),
            new Vector2(2.55f, 4.2f),
        };
        for (int i = 0; i < planters.Length; i++)
        {
            Vector2 p = planters[i];
            Transform box = NewGroup($"Planter_{i + 1}", courtyardRoot);
            CreateSolidBox("Planter_Curb", new Vector3(p.x, 0.22f, p.y), new Vector3(1.15f, 0.44f, 1.15f), matLimestone, box, true);
            CreateSolidBox("Planter_Soil", new Vector3(p.x, 0.42f, p.y), new Vector3(0.95f, 0.06f, 0.95f), matSoil, box, false);
            PlaceTree($"CourtyardTree_{i + 1}", new Vector3(p.x, 0.43f, p.y), 0.72f + (i % 2) * 0.08f, i * 67f, box, matBark, matFoliage);
        }

        // Low warm bollard garden lights
        Vector2[] bollards =
        {
            new Vector2(-1.65f, -3.0f),
            new Vector2(1.65f, -3.0f),
            new Vector2(-1.65f, 2.0f),
            new Vector2(1.65f, 2.0f),
            new Vector2(-2.25f, 9.6f),
            new Vector2(2.25f, 9.6f),
        };
        for (int i = 0; i < bollards.Length; i++)
        {
            Vector2 b = bollards[i];
            Transform bol = NewGroup($"Bollard_{i + 1}", courtyardRoot);
            CreateSolidBox("Post", new Vector3(b.x, 0.30f, b.y), new Vector3(0.11f, 0.60f, 0.11f), matBronze, bol, true);
            GameObject glowCap = CreateSolidBox("GlowCap", new Vector3(b.x, 0.61f, b.y), new Vector3(0.10f, 0.07f, 0.10f), matEmit, bol, false);
            glowCap.GetComponent<MeshRenderer>().shadowCastingMode = ShadowCastingMode.Off;
            CreateSolidBox("TopCap", new Vector3(b.x, 0.66f, b.y), new Vector3(0.13f, 0.03f, 0.13f), matBronze, bol, false);
            AddPointLight($"BollardLight_{i + 1}", new Vector3(b.x, 0.62f, b.y), new Color(1.0f, 0.87f, 0.65f), 1.2f, 4.5f, lightingRoot);
        }

        // Subtle north stone curb framing the outdoor meadow vista
        CreateSolidBox("NorthTerrace_Curb_W", new Vector3(-2.65f, 0.07f, 11.12f), new Vector3(1.70f, 0.14f, 0.24f), matLimestone, courtyardRoot, true);
        CreateSolidBox("NorthTerrace_Curb_E", new Vector3(2.65f, 0.07f, 11.12f), new Vector3(1.70f, 0.14f, 0.24f), matLimestone, courtyardRoot, true);

        // Courtyard wayfinding map easel framing the left edge so the view straight down the reflecting pool stays open
        PlaceSignEasel("Sign_Courtyard_Map", new Vector3(-1.55f, 0f, -4.65f), new Vector3(0.4f, 1.35f, -7.2f),
            "Sign_Courtyard_Map", signageRoot, matCedar, matBronze);
    }

    // -------------------------------------------------------------------------
    // Landscape & Perimeter Forest
    // -------------------------------------------------------------------------

    static void BuildLandscape(Transform envRoot, Material matGrass, Material matBark, Material matFoliage)
    {
        // 150m x 150m undulating meadow terrain mesh, flat inside [-15, 15] x [-17, 15]
        Mesh mesh = BuildMeadowMesh(150f, 150f, 96);
        string meshPath = SettingsDir + "/MeadowTerrain.asset";
        AssetDatabase.DeleteAsset(meshPath);
        AssetDatabase.CreateAsset(mesh, meshPath);

        GameObject terrain = new GameObject("MeadowTerrain");
        terrain.transform.SetParent(envRoot, false);
        terrain.AddComponent<MeshFilter>().sharedMesh = mesh;
        var mr = terrain.AddComponent<MeshRenderer>();
        mr.sharedMaterial = matGrass;
        mr.scaleInLightmap = 0.06f;
        terrain.AddComponent<MeshCollider>().sharedMesh = mesh;
        GameObjectUtility.SetStaticEditorFlags(terrain, StaticEditorFlags.ContributeGI | StaticEditorFlags.BatchingStatic);

        // 20 organic perimeter trees outside every window sightline
        Transform forest = NewGroup("PerimeterTrees", envRoot);
        Vector2[] treeCoords =
        {
            // South vista (seen from W0, T1, T4)
            new Vector2(-9.5f, -20.5f), new Vector2(-3.2f, -23.0f), new Vector2(2.8f, -22.2f), new Vector2(8.8f, -20.0f),
            new Vector2(-15.5f, -15.0f), new Vector2(16.0f, -14.5f),
            // West vista
            new Vector2(-18.5f, -4.5f), new Vector2(-19.5f, 3.0f), new Vector2(-18.0f, 11.5f),
            // North vista (seen from T2, T3, courtyard)
            new Vector2(-12.5f, 20.5f), new Vector2(-6.2f, 21.8f), new Vector2(-1.2f, 19.8f), new Vector2(3.6f, 22.5f),
            new Vector2(8.8f, 20.2f), new Vector2(14.0f, 19.0f),
            // East vista (seen from T3, T4)
            new Vector2(18.8f, 9.5f), new Vector2(20.0f, 2.2f), new Vector2(18.5f, -5.8f),
            // Distant framing accents
            new Vector2(-24.0f, 18.0f), new Vector2(24.5f, 16.5f),
        };
        for (int i = 0; i < treeCoords.Length; i++)
        {
            Vector2 tc = treeCoords[i];
            float y = SampleMeadowHeight(tc.x, tc.y);
            float scale = 0.90f + (float)((i * 37) % 55) * 0.01f;
            float yaw = (i * 53f) % 360f;
            PlaceTree($"Tree_{i + 1:00}", new Vector3(tc.x, y, tc.y), scale, yaw, forest, matBark, matFoliage);
        }
    }

    static float SampleMeadowHeight(float x, float z)
    {
        float dx = Mathf.Max(0f, Mathf.Abs(x) - 15.0f);
        float dz = z < 0f ? Mathf.Max(0f, -z - 17.0f) : Mathf.Max(0f, z - 15.0f);
        float dist = Mathf.Sqrt(dx * dx + dz * dz);
        float blend = Mathf.SmoothStep(0f, 1f, Mathf.Clamp01(dist / 22.0f));
        float hills = 3.2f * (Mathf.Sin(x * 0.055f + 0.4f) * 0.5f + 0.5f)
                    + 2.8f * (Mathf.Cos(z * 0.048f - 0.7f) * 0.5f + 0.5f)
                    + 2.6f * Mathf.PerlinNoise(x * 0.035f + 13.7f, z * 0.035f + 29.1f);
        return -0.05f + blend * hills;
    }

    static Mesh BuildMeadowMesh(float width, float depth, int segs)
    {
        int vertsPerSide = segs + 1;
        Vector3[] verts = new Vector3[vertsPerSide * vertsPerSide];
        Vector2[] uvs = new Vector2[verts.Length];
        int[] tris = new int[segs * segs * 6];

        for (int z = 0; z < vertsPerSide; z++)
        {
            float vz = (z / (float)segs - 0.5f) * depth;
            for (int x = 0; x < vertsPerSide; x++)
            {
                float vx = (x / (float)segs - 0.5f) * width;
                int idx = z * vertsPerSide + x;
                verts[idx] = new Vector3(vx, SampleMeadowHeight(vx, vz), vz);
                uvs[idx] = new Vector2(x / (float)segs, z / (float)segs);
            }
        }

        int ti = 0;
        for (int z = 0; z < segs; z++)
        {
            for (int x = 0; x < segs; x++)
            {
                int i0 = z * vertsPerSide + x;
                int i1 = i0 + 1;
                int i2 = i0 + vertsPerSide;
                int i3 = i2 + 1;
                tris[ti++] = i0; tris[ti++] = i2; tris[ti++] = i1;
                tris[ti++] = i1; tris[ti++] = i2; tris[ti++] = i3;
            }
        }

        Mesh m = new Mesh { name = "MeadowTerrain" };
        m.vertices = verts;
        m.uv = uvs;
        m.triangles = tris;
        m.RecalculateNormals();
        m.RecalculateTangents();
        m.RecalculateBounds();
        Unwrapping.GenerateSecondaryUVSet(m);
        return m;
    }

    // -------------------------------------------------------------------------
    // Architecture Primitives
    // -------------------------------------------------------------------------

    static void CreateFloorSlab(string name, float x0, float x1, float z0, float z1, Material mat, Transform parent)
    {
        Vector3 center = new Vector3((x0 + x1) * 0.5f, -FloorThickness * 0.5f, (z0 + z1) * 0.5f);
        Vector3 size = new Vector3(x1 - x0, FloorThickness, z1 - z0);
        GameObject go = CreateSolidBox(name, center, size, mat, parent, true);
        AttachTeleportArea(go);
    }

    static void CreateRoofSlab(string name, float x0, float x1, float z0, float z1,
        Material matCeiling, Material matTop, Material matFascia, Transform parent)
    {
        Vector3 center = new Vector3((x0 + x1) * 0.5f, WallH + RoofThickness * 0.5f, (z0 + z1) * 0.5f);
        Vector3 size = new Vector3(x1 - x0, RoofThickness, z1 - z0);
        Transform roofGroup = NewGroup(name, parent);
        CreateSolidBox(name + "_Ceiling", center, size, matCeiling, roofGroup, false);

        // Crisp exterior roof cap & fascia trim (unit-scale parent prevents scale distortion)
        GameObject topSlab = CreateSolidBox(name + "_Top", new Vector3(center.x, WallH + RoofThickness + 0.015f, center.z),
            new Vector3(size.x + 0.02f, 0.03f, size.z + 0.02f), matTop, roofGroup, false);
        topSlab.GetComponent<MeshRenderer>().scaleInLightmap = 0.25f;
        CreateSolidBox(name + "_FasciaN", new Vector3(center.x, center.y, z1 + 0.015f), new Vector3(size.x + 0.04f, RoofThickness + 0.04f, 0.03f), matFascia, roofGroup, false);
        CreateSolidBox(name + "_FasciaS", new Vector3(center.x, center.y, z0 - 0.015f), new Vector3(size.x + 0.04f, RoofThickness + 0.04f, 0.03f), matFascia, roofGroup, false);
        CreateSolidBox(name + "_FasciaW", new Vector3(x0 - 0.015f, center.y, center.z), new Vector3(0.03f, RoofThickness + 0.04f, size.z + 0.04f), matFascia, roofGroup, false);
        CreateSolidBox(name + "_FasciaE", new Vector3(x1 + 0.015f, center.y, center.z), new Vector3(0.03f, RoofThickness + 0.04f, size.z + 0.04f), matFascia, roofGroup, false);
    }

    static void CreateRoofWithSkylight(string name, float x0, float x1, float z0, float z1,
        float wellCX, float wellCZ, float wellW, float wellD,
        Material matCeiling, Material matTop, Material matFascia, Material matBronze, Material matGlass, Transform parent)
    {
        float wx0 = wellCX - wellW * 0.5f;
        float wx1 = wellCX + wellW * 0.5f;
        float wz0 = wellCZ - wellD * 0.5f;
        float wz1 = wellCZ + wellD * 0.5f;
        float midY = WallH + RoofThickness * 0.5f;
        float topY = WallH + RoofThickness + 0.015f;
        float fullW = x1 - x0;
        float fullD = z1 - z0;
        float fullCX = (x0 + x1) * 0.5f;
        float fullCZ = (z0 + z1) * 0.5f;

        Transform roofGroup = NewGroup(name, parent);

        // 4 solid ceiling slabs + matching roof membrane caps around the open skylight well
        float sDepth = wz0 - z0;
        float nDepth = z1 - wz1;
        float wWidth = wx0 - x0;
        float eWidth = x1 - wx1;

        CreateSolidBox(name + "_Ceiling_S", new Vector3(fullCX, midY, (z0 + wz0) * 0.5f), new Vector3(fullW, RoofThickness, sDepth), matCeiling, roofGroup, false);
        CreateSolidBox(name + "_Ceiling_N", new Vector3(fullCX, midY, (wz1 + z1) * 0.5f), new Vector3(fullW, RoofThickness, nDepth), matCeiling, roofGroup, false);
        CreateSolidBox(name + "_Ceiling_W", new Vector3((x0 + wx0) * 0.5f, midY, wellCZ), new Vector3(wWidth, RoofThickness, wellD), matCeiling, roofGroup, false);
        CreateSolidBox(name + "_Ceiling_E", new Vector3((wx1 + x1) * 0.5f, midY, wellCZ), new Vector3(eWidth, RoofThickness, wellD), matCeiling, roofGroup, false);

        CreateSolidBox(name + "_Top_S", new Vector3(fullCX, topY, (z0 + wz0) * 0.5f), new Vector3(fullW + 0.02f, 0.03f, sDepth + 0.01f), matTop, roofGroup, false).GetComponent<MeshRenderer>().scaleInLightmap = 0.25f;
        CreateSolidBox(name + "_Top_N", new Vector3(fullCX, topY, (wz1 + z1) * 0.5f), new Vector3(fullW + 0.02f, 0.03f, nDepth + 0.01f), matTop, roofGroup, false).GetComponent<MeshRenderer>().scaleInLightmap = 0.25f;
        CreateSolidBox(name + "_Top_W", new Vector3((x0 + wx0) * 0.5f, topY, wellCZ), new Vector3(wWidth + 0.01f, 0.03f, wellD), matTop, roofGroup, false).GetComponent<MeshRenderer>().scaleInLightmap = 0.25f;
        CreateSolidBox(name + "_Top_E", new Vector3((wx1 + x1) * 0.5f, topY, wellCZ), new Vector3(eWidth + 0.01f, 0.03f, wellD), matTop, roofGroup, false).GetComponent<MeshRenderer>().scaleInLightmap = 0.25f;

        // Outer fascia trim
        CreateSolidBox(name + "_FasciaN", new Vector3(fullCX, midY, z1 + 0.015f), new Vector3(fullW + 0.04f, RoofThickness + 0.04f, 0.03f), matFascia, roofGroup, false);
        CreateSolidBox(name + "_FasciaS", new Vector3(fullCX, midY, z0 - 0.015f), new Vector3(fullW + 0.04f, RoofThickness + 0.04f, 0.03f), matFascia, roofGroup, false);
        CreateSolidBox(name + "_FasciaW", new Vector3(x0 - 0.015f, midY, fullCZ), new Vector3(0.03f, RoofThickness + 0.04f, fullD + 0.04f), matFascia, roofGroup, false);
        CreateSolidBox(name + "_FasciaE", new Vector3(x1 + 0.015f, midY, fullCZ), new Vector3(0.03f, RoofThickness + 0.04f, fullD + 0.04f), matFascia, roofGroup, false);

        // Crisp white plaster skylight shaft walls rising 0.32m above the roof deck
        const float shaftH = 0.32f;
        const float shaftT = 0.16f;
        float shaftBaseY = WallH + RoofThickness;
        float shaftMidY = shaftBaseY + shaftH * 0.5f;
        float shaftTopY = shaftBaseY + shaftH;

        CreateSolidBox(name + "_Shaft_N", new Vector3(wellCX, shaftMidY, wz1 + shaftT * 0.5f), new Vector3(wellW + shaftT * 2f, shaftH, shaftT), matCeiling, roofGroup, false);
        CreateSolidBox(name + "_Shaft_S", new Vector3(wellCX, shaftMidY, wz0 - shaftT * 0.5f), new Vector3(wellW + shaftT * 2f, shaftH, shaftT), matCeiling, roofGroup, false);
        CreateSolidBox(name + "_Shaft_W", new Vector3(wx0 - shaftT * 0.5f, shaftMidY, wellCZ), new Vector3(shaftT, shaftH, wellD), matCeiling, roofGroup, false);
        CreateSolidBox(name + "_Shaft_E", new Vector3(wx1 + shaftT * 0.5f, shaftMidY, wellCZ), new Vector3(shaftT, shaftH, wellD), matCeiling, roofGroup, false);

        // Dark-bronze coping frame atop the skylight shaft
        const float capH = 0.05f;
        const float capW = 0.22f;
        float capY = shaftTopY + capH * 0.5f;
        CreateSolidBox(name + "_Curb_N", new Vector3(wellCX, capY, wz1 + shaftT * 0.5f), new Vector3(wellW + shaftT * 2f + 0.06f, capH, capW), matBronze, roofGroup, false);
        CreateSolidBox(name + "_Curb_S", new Vector3(wellCX, capY, wz0 - shaftT * 0.5f), new Vector3(wellW + shaftT * 2f + 0.06f, capH, capW), matBronze, roofGroup, false);
        CreateSolidBox(name + "_Curb_W", new Vector3(wx0 - shaftT * 0.5f, capY, wellCZ), new Vector3(capW, capH, wellD + 0.06f), matBronze, roofGroup, false);
        CreateSolidBox(name + "_Curb_E", new Vector3(wx1 + shaftT * 0.5f, capY, wellCZ), new Vector3(capW, capH, wellD + 0.06f), matBronze, roofGroup, false);

        // Slim dark-bronze architectural mullion crossbars
        float mullionY = shaftTopY - 0.025f;
        CreateSolidBox(name + "_Mullion_CenterZ", new Vector3(wellCX, mullionY, wellCZ), new Vector3(0.045f, 0.055f, wellD), matBronze, roofGroup, false);
        CreateSolidBox(name + "_Mullion_CenterX", new Vector3(wellCX, mullionY, wellCZ), new Vector3(wellW, 0.055f, 0.045f), matBronze, roofGroup, false);
        CreateSolidBox(name + "_Mullion_SubL", new Vector3(wellCX - wellW * 0.25f, mullionY, wellCZ), new Vector3(0.032f, 0.045f, wellD), matBronze, roofGroup, false);
        CreateSolidBox(name + "_Mullion_SubR", new Vector3(wellCX + wellW * 0.25f, mullionY, wellCZ), new Vector3(0.032f, 0.045f, wellD), matBronze, roofGroup, false);

        // Clear skylight glass (Ignore Raycast, no shadow casting so sunlight pours into the room)
        GameObject skyGlass = CreateSolidBox(name + "_SkylightGlass", new Vector3(wellCX, shaftTopY, wellCZ), new Vector3(wellW, 0.02f, wellD), matGlass, roofGroup, false);
        skyGlass.layer = IgnoreRaycastLayer;
        skyGlass.GetComponent<Renderer>().shadowCastingMode = ShadowCastingMode.Off;
    }

    static void BuildSolidWallZ(string name, float x, float z0, float z1, Material mat, Transform parent)
    {
        CreateSolidBox(name, new Vector3(x, WallH * 0.5f, (z0 + z1) * 0.5f), new Vector3(WallT, WallH, z1 - z0), mat, parent, true);
    }

    static void BuildWallWithOpeningX(string name, float x0, float x1, float z, float openX0, float openX1, float openH,
        Material matWall, Material matTrim, Transform wallsParent, Transform trimParent)
    {
        if (openX0 > x0)
            CreateSolidBox(name + "_L", new Vector3((x0 + openX0) * 0.5f, WallH * 0.5f, z), new Vector3(openX0 - x0, WallH, WallT), matWall, wallsParent, true);
        if (x1 > openX1)
            CreateSolidBox(name + "_R", new Vector3((openX1 + x1) * 0.5f, WallH * 0.5f, z), new Vector3(x1 - openX1, WallH, WallT), matWall, wallsParent, true);
        if (WallH > openH)
            CreateSolidBox(name + "_Lintel", new Vector3((openX0 + openX1) * 0.5f, (openH + WallH) * 0.5f, z), new Vector3(openX1 - openX0, WallH - openH, WallT), matWall, wallsParent, true);

        // Beveled world-UV oak archway jamb trim (zero stretched wood grain!)
        float t = 0.045f;
        CreateBeveledWorldBox(name + "_JambL", new Vector3(openX0 + t * 0.5f, openH * 0.5f, z), new Vector3(t, openH, WallT + 0.032f), matTrim, trimParent, false, 0.008f, 0.85f);
        CreateBeveledWorldBox(name + "_JambR", new Vector3(openX1 - t * 0.5f, openH * 0.5f, z), new Vector3(t, openH, WallT + 0.032f), matTrim, trimParent, false, 0.008f, 0.85f);
        CreateBeveledWorldBox(name + "_Head", new Vector3((openX0 + openX1) * 0.5f, openH - t * 0.5f, z), new Vector3(openX1 - openX0, t, WallT + 0.032f), matTrim, trimParent, false, 0.008f, 0.85f);
    }

    static void BuildWallWithOpeningZ(string name, float x, float z0, float z1, float openZ0, float openZ1, float openH,
        Material matWall, Material matTrim, Transform wallsParent, Transform trimParent)
    {
        if (openZ0 > z0)
            CreateSolidBox(name + "_S", new Vector3(x, WallH * 0.5f, (z0 + openZ0) * 0.5f), new Vector3(WallT, WallH, openZ0 - z0), matWall, wallsParent, true);
        if (z1 > openZ1)
            CreateSolidBox(name + "_N", new Vector3(x, WallH * 0.5f, (openZ1 + z1) * 0.5f), new Vector3(WallT, WallH, z1 - openZ1), matWall, wallsParent, true);
        if (WallH > openH)
            CreateSolidBox(name + "_Lintel", new Vector3(x, (openH + WallH) * 0.5f, (openZ0 + openZ1) * 0.5f), new Vector3(WallT, WallH - openH, openZ1 - openZ0), matWall, wallsParent, true);

        float t = 0.045f;
        CreateBeveledWorldBox(name + "_JambS", new Vector3(x, openH * 0.5f, openZ0 + t * 0.5f), new Vector3(WallT + 0.032f, openH, t), matTrim, trimParent, false, 0.008f, 0.85f);
        CreateBeveledWorldBox(name + "_JambN", new Vector3(x, openH * 0.5f, openZ1 - t * 0.5f), new Vector3(WallT + 0.032f, openH, t), matTrim, trimParent, false, 0.008f, 0.85f);
        CreateBeveledWorldBox(name + "_Head", new Vector3(x, openH - t * 0.5f, (openZ0 + openZ1) * 0.5f), new Vector3(WallT + 0.032f, t, openZ1 - openZ0), matTrim, trimParent, false, 0.008f, 0.85f);
    }

    static void BuildWallWithWindowX(string name, float x0, float x1, float z, float winX0, float winX1, float sillY, float headY,
        Material matWall, Material matFrame, Material matGlass, Transform wallsParent, Transform windowsParent, Material matSill = null)
    {
        if (winX0 > x0)
            CreateSolidBox(name + "_L", new Vector3((x0 + winX0) * 0.5f, WallH * 0.5f, z), new Vector3(winX0 - x0, WallH, WallT), matWall, wallsParent, true);
        if (x1 > winX1)
            CreateSolidBox(name + "_R", new Vector3((winX1 + x1) * 0.5f, WallH * 0.5f, z), new Vector3(x1 - winX1, WallH, WallT), matWall, wallsParent, true);
        CreateSolidBox(name + "_Sill", new Vector3((winX0 + winX1) * 0.5f, sillY * 0.5f, z), new Vector3(winX1 - winX0, sillY, WallT), matWall, wallsParent, true);
        CreateSolidBox(name + "_Header", new Vector3((winX0 + winX1) * 0.5f, (headY + WallH) * 0.5f, z), new Vector3(winX1 - winX0, WallH - headY, WallT), matWall, wallsParent, true);

        Transform win = NewGroup(name + "_Window", windowsParent);
        float w = winX1 - winX0, h = headY - sillY, cx = (winX0 + winX1) * 0.5f, cy = (sillY + headY) * 0.5f;
        float ft = 0.055f, fd = WallT + 0.02f;
        if (matSill != null)
            CreateSolidBox("Travertine_Sill", new Vector3(cx, sillY - 0.012f, z), new Vector3(w + 0.08f, 0.045f, 0.30f), matSill, win, false);
        CreateSolidBox("Frame_Bot", new Vector3(cx, sillY + ft * 0.5f, z), new Vector3(w, ft, fd), matFrame, win, false);
        CreateSolidBox("Frame_Top", new Vector3(cx, headY - ft * 0.5f, z), new Vector3(w, ft, fd), matFrame, win, false);
        CreateSolidBox("Frame_L", new Vector3(winX0 + ft * 0.5f, cy, z), new Vector3(ft, h, fd), matFrame, win, false);
        CreateSolidBox("Frame_R", new Vector3(winX1 - ft * 0.5f, cy, z), new Vector3(ft, h, fd), matFrame, win, false);

        int mullions = Mathf.Max(1, Mathf.RoundToInt(w / 1.55f) - 1);
        for (int i = 1; i <= mullions; i++)
        {
            float mx = Mathf.Lerp(winX0, winX1, i / (float)(mullions + 1));
            CreateSolidBox($"Mullion_{i}", new Vector3(mx, cy, z), new Vector3(0.045f, h, 0.09f), matFrame, win, false);
        }

        GameObject glass = CreateSolidBox("Glass", new Vector3(cx, cy, z), new Vector3(w - ft * 2f, h - ft * 2f, 0.02f), matGlass, win, false);
        glass.layer = IgnoreRaycastLayer;
        glass.GetComponent<Renderer>().shadowCastingMode = ShadowCastingMode.Off;
    }

    static void BuildWallWithWindowZ(string name, float x, float z0, float z1, float winZ0, float winZ1, float sillY, float headY,
        Material matWall, Material matFrame, Material matGlass, Transform wallsParent, Transform windowsParent, Material matSill = null)
    {
        if (winZ0 > z0)
            CreateSolidBox(name + "_S", new Vector3(x, WallH * 0.5f, (z0 + winZ0) * 0.5f), new Vector3(WallT, WallH, winZ0 - z0), matWall, wallsParent, true);
        if (z1 > winZ1)
            CreateSolidBox(name + "_N", new Vector3(x, WallH * 0.5f, (winZ1 + z1) * 0.5f), new Vector3(WallT, WallH, z1 - winZ1), matWall, wallsParent, true);
        CreateSolidBox(name + "_Sill", new Vector3(x, sillY * 0.5f, (winZ0 + winZ1) * 0.5f), new Vector3(WallT, sillY, winZ1 - winZ0), matWall, wallsParent, true);
        CreateSolidBox(name + "_Header", new Vector3(x, (headY + WallH) * 0.5f, (winZ0 + winZ1) * 0.5f), new Vector3(WallT, WallH - headY, winZ1 - winZ0), matWall, wallsParent, true);

        Transform win = NewGroup(name + "_Window", windowsParent);
        float d = winZ1 - winZ0, h = headY - sillY, cz = (winZ0 + winZ1) * 0.5f, cy = (sillY + headY) * 0.5f;
        float ft = 0.055f, fw = WallT + 0.02f;
        if (matSill != null)
            CreateSolidBox("Travertine_Sill", new Vector3(x, sillY - 0.012f, cz), new Vector3(0.30f, 0.045f, d + 0.08f), matSill, win, false);
        CreateSolidBox("Frame_Bot", new Vector3(x, sillY + ft * 0.5f, cz), new Vector3(fw, ft, d), matFrame, win, false);
        CreateSolidBox("Frame_Top", new Vector3(x, headY - ft * 0.5f, cz), new Vector3(fw, ft, d), matFrame, win, false);
        CreateSolidBox("Frame_S", new Vector3(x, cy, winZ0 + ft * 0.5f), new Vector3(fw, h, ft), matFrame, win, false);
        CreateSolidBox("Frame_N", new Vector3(x, cy, winZ1 - ft * 0.5f), new Vector3(fw, h, ft), matFrame, win, false);

        int mullions = Mathf.Max(1, Mathf.RoundToInt(d / 1.55f) - 1);
        for (int i = 1; i <= mullions; i++)
        {
            float mz = Mathf.Lerp(winZ0, winZ1, i / (float)(mullions + 1));
            CreateSolidBox($"Mullion_{i}", new Vector3(x, cy, mz), new Vector3(0.09f, h, 0.045f), matFrame, win, false);
        }

        GameObject glass = CreateSolidBox("Glass", new Vector3(x, cy, cz), new Vector3(0.02f, h - ft * 2f, d - ft * 2f), matGlass, win, false);
        glass.layer = IgnoreRaycastLayer;
        glass.GetComponent<Renderer>().shadowCastingMode = ShadowCastingMode.Off;
    }

    static void AddBaseboardZ(string name, float x, float z0, float z1, Material mat, Transform parent)
    {
        CreateBeveledWorldBox(name, new Vector3(x, 0.055f, (z0 + z1) * 0.5f), new Vector3(0.032f, 0.11f, z1 - z0), mat, parent, false, 0.006f, 0.9f);
    }

    static void BuildOakSlatPanel(string name, Vector3 center, float width, float height, float facingZ, Material matOak, Transform parent)
    {
        Transform g = NewGroup(name, parent);
        int count = Mathf.Max(8, Mathf.RoundToInt(width / 0.095f));
        for (int i = 0; i < count; i++)
        {
            float x = center.x - width * 0.5f + width * (i + 0.5f) / count;
            CreateSolidBox($"Slat_{i:00}", new Vector3(x, center.y, center.z + facingZ * 0.025f), new Vector3(0.048f, height, 0.042f), matOak, g, false);
        }
    }

    static void BuildOakSlatPanelZ(string name, Vector3 center, float lengthZ, float height, float facingX, Material matOak, Transform parent)
    {
        Transform g = NewGroup(name, parent);
        int count = Mathf.Max(8, Mathf.RoundToInt(lengthZ / 0.095f));
        for (int i = 0; i < count; i++)
        {
            float z = center.z - lengthZ * 0.5f + lengthZ * (i + 0.5f) / count;
            CreateSolidBox($"Slat_{i:00}", new Vector3(center.x + facingX * 0.025f, center.y, z), new Vector3(0.042f, height, 0.048f), matOak, g, false);
        }
    }

    // -------------------------------------------------------------------------
    // Models, Furniture, Signs & Artwork
    // -------------------------------------------------------------------------

    static bool ModelExists(string modelName)
    {
        return AssetDatabase.LoadAssetAtPath<GameObject>($"{ModelsDir}/{modelName}.obj") != null;
    }

    static GameObject LoadOrFallbackModel(string goName, string objName, Vector3 pos, Quaternion rot,
        Vector3 fallbackSize, Material mat, Transform parent, bool boxCollider, PrimitiveType fallbackPrim = PrimitiveType.Cube)
    {
        GameObject prefab = AssetDatabase.LoadAssetAtPath<GameObject>($"{ModelsDir}/{objName}.obj");
        GameObject instance;
        if (prefab != null)
        {
            instance = Object.Instantiate(prefab, parent);
            instance.name = goName;
            instance.transform.localPosition = pos;
            instance.transform.localRotation = rot;
            instance.transform.localScale = Vector3.one;
        }
        else
        {
            Debug.LogWarning($"[StudySceneBuilder] Missing model '{ModelsDir}/{objName}.obj' — using clean primitive fallback for {goName}.");
            instance = GameObject.CreatePrimitive(fallbackPrim);
            instance.name = goName;
            instance.transform.SetParent(parent, false);
            instance.transform.localPosition = pos;
            instance.transform.localRotation = rot;
            instance.transform.localScale = fallbackSize;
            Collider existing = instance.GetComponent<Collider>();
            if (existing != null) Object.DestroyImmediate(existing);
        }

        // Apply material & colliders to mesh children
        foreach (MeshRenderer mr in instance.GetComponentsInChildren<MeshRenderer>(true))
        {
            mr.sharedMaterial = mat;
            mr.shadowCastingMode = ShadowCastingMode.On;
            mr.receiveShadows = true;
        }

        if (boxCollider)
        {
            EnsureFittingBoxCollider(instance);
        }
        else
        {
            foreach (MeshFilter mf in instance.GetComponentsInChildren<MeshFilter>(true))
            {
                if (mf.sharedMesh == null) continue;
                var mc = mf.gameObject.GetComponent<MeshCollider>();
                if (mc == null) mc = mf.gameObject.AddComponent<MeshCollider>();
                mc.sharedMesh = mf.sharedMesh;
            }
        }

        return instance;
    }

    static void EnsureFittingBoxCollider(GameObject go)
    {
        Bounds localBounds = ComputeLocalBounds(go);
        var bc = go.GetComponent<BoxCollider>();
        if (bc == null) bc = go.AddComponent<BoxCollider>();
        bc.center = localBounds.center;
        bc.size = localBounds.size;
    }

    static void EnsureVaseHandlesAlongZ(GameObject vase)
    {
        // Only add subtle ceramic handles when falling back to a primitive cylinder.
        if (ModelExists("Vase_Middle")) return;
        Material mat = vase.GetComponentInChildren<MeshRenderer>()?.sharedMaterial;
        for (int s = -1; s <= 1; s += 2)
        {
            GameObject handle = GameObject.CreatePrimitive(PrimitiveType.Cube);
            handle.name = s < 0 ? "Handle_S" : "Handle_N";
            handle.transform.SetParent(vase.transform, false);
            handle.transform.localPosition = new Vector3(s * 0.62f, 0.14f, 0f);
            handle.transform.localScale = new Vector3(0.32f, 0.36f, 0.14f);
            if (mat != null) handle.GetComponent<MeshRenderer>().sharedMaterial = mat;
        }
    }

    static void AddMonitorScreenGlow(GameObject monitor)
    {
        Bounds b = ComputeLocalBounds(monitor);
        GameObject screen = GameObject.CreatePrimitive(PrimitiveType.Quad);
        screen.name = "MonitorScreen";
        screen.transform.SetParent(monitor.transform, false);
        screen.transform.localPosition = new Vector3(b.center.x, b.center.y + b.size.y * 0.08f, b.max.z + 0.004f);
        screen.transform.localRotation = Quaternion.LookRotation(Vector3.back, Vector3.up);
        screen.transform.localScale = new Vector3(b.size.x * 0.90f, b.size.y * 0.60f, 1f);
        Object.DestroyImmediate(screen.GetComponent<Collider>());
        screen.GetComponent<MeshRenderer>().sharedMaterial =
            GetOrMakeEmissiveMat("Mat_MonitorScreen", new Color(0.10f, 0.14f, 0.19f), new Color(0.18f, 0.25f, 0.34f) * 0.75f);
    }

    static void PlaceChair(string name, Vector3 floorPos, float yaw, Material upholsteryMat, Transform parent)
    {
        GameObject chair = LoadOrFallbackModel(name, "DiningChair",
            floorPos, Quaternion.Euler(0f, yaw, 0f),
            new Vector3(0.56f, 0.84f, 0.56f), upholsteryMat, parent, boxCollider: false);
        PlaceFlushOnSurface(chair, 0f);
    }

    static void PlaceIndoorPlant(string name, Vector3 floorPos, Transform parent, Material matBark, Material matFoliage)
    {
        Transform group = NewGroup(name, parent);
        group.localPosition = floorPos;
        group.localRotation = Quaternion.Euler(0f, floorPos.x * 41f + floorPos.z * 19f, 0f);

        Material matPot = GetOrMakeMat("Mat_PlanterPot", "Plaster", new Color(0.84f, 0.80f, 0.74f), 0.28f, 0f, Vector2.one, 0.25f);
        GameObject pot = LoadOrFallbackModel("Pot", "IndoorPlant_Pot",
            Vector3.zero, Quaternion.identity, new Vector3(0.42f, 0.42f, 0.42f),
            matPot, group, boxCollider: false, fallbackPrim: PrimitiveType.Cylinder);
        PlaceFlushOnSurface(pot, floorPos.y);

        // Shared local origin with IndoorPlant_Pot.obj (leaves emerge at y ≈ 0.35m)
        LoadOrFallbackModel("Leaves", "IndoorPlant_Leaves",
            Vector3.zero, Quaternion.identity, new Vector3(0.85f, 0.80f, 0.85f),
            matFoliage, group, boxCollider: false, fallbackPrim: PrimitiveType.Sphere);
    }

    static void PlaceTree(string name, Vector3 groundPos, float scale, float yaw, Transform parent, Material matBark, Material matFoliage)
    {
        Transform tree = NewGroup(name, parent);
        tree.localPosition = groundPos;
        tree.localRotation = Quaternion.Euler(0f, yaw, 0f);
        tree.localScale = Vector3.one * scale;

        GameObject trunk = LoadOrFallbackModel("Tree_Trunk", "Tree_Trunk",
            Vector3.zero, Quaternion.identity, new Vector3(0.32f, 2.6f, 0.32f),
            matBark, tree, boxCollider: false, fallbackPrim: PrimitiveType.Cylinder);

        // Shared local origin with Tree_Trunk.obj (alternate regular and denser multi-tiered canopy for natural variety)
        bool useDense = ((int)Mathf.Abs(groundPos.x * 3f + groundPos.z * 7f)) % 2 == 1 && ModelExists("Tree_Canopy_Dense");
        string canopyObj = useDense ? "Tree_Canopy_Dense" : "Tree_Canopy";
        GameObject canopy = LoadOrFallbackModel("Tree_Canopy", canopyObj,
            Vector3.zero, Quaternion.identity, new Vector3(2.8f, 2.8f, 2.8f),
            matFoliage, tree, boxCollider: false, fallbackPrim: PrimitiveType.Sphere);

        // Subtle per-tree botanical foliage tint variation (deep olive, sunlit cypress green, warm sage)
        Color[] treeTints =
        {
            new Color(0.92f, 0.95f, 0.88f),
            new Color(0.84f, 0.92f, 0.80f),
            new Color(0.98f, 0.94f, 0.84f),
        };
        int tIdx = Mathf.Abs(Mathf.RoundToInt(yaw)) % treeTints.Length;
        var treeProps = new MaterialPropertyBlock();
        treeProps.SetColor("_BaseColor", treeTints[tIdx]);

        foreach (MeshRenderer r in trunk.GetComponentsInChildren<MeshRenderer>(true))
        {
            r.sharedMaterial = matBark;
            r.shadowCastingMode = ShadowCastingMode.On;
            r.receiveShadows = true;
        }
        foreach (MeshRenderer r in canopy.GetComponentsInChildren<MeshRenderer>(true))
        {
            r.sharedMaterial = matFoliage;
            r.SetPropertyBlock(treeProps);
            r.shadowCastingMode = ShadowCastingMode.On;
            r.receiveShadows = true;
        }
    }

    static void PlaceSignEasel(string name, Vector3 floorPos, Vector3 lookTarget, string signTexName,
        Transform parent, Material matWood, Material matMetal)
    {
        Vector3 flatDir = lookTarget - floorPos;
        flatDir.y = 0f;
        if (flatDir.sqrMagnitude < 0.0001f) flatDir = Vector3.back;
        // Easel front faces local +Z
        Quaternion yawRot = Quaternion.LookRotation(flatDir.normalized, Vector3.up);

        GameObject easel = new GameObject(name);
        easel.transform.SetParent(parent, false);
        easel.transform.localPosition = floorPos;
        easel.transform.localRotation = yawRot;

        Vector3 boardCenterLocal = new Vector3(0f, 1.38f, 0.06f);
        Vector2 boardSize = new Vector2(0.84f, 1.08f);
        Vector3 boardNormalLocal = new Vector3(0f, 0.14f, 0.99f).normalized;

        GameObject prefab = AssetDatabase.LoadAssetAtPath<GameObject>($"{ModelsDir}/InstructionEasel.obj");
        if (prefab != null)
        {
            GameObject model = Object.Instantiate(prefab, easel.transform);
            model.name = "EaselFrame";
            model.transform.localPosition = Vector3.zero;
            model.transform.localRotation = Quaternion.identity;
            foreach (MeshRenderer mr in model.GetComponentsInChildren<MeshRenderer>(true))
            {
                mr.sharedMaterial = matWood;
                mr.shadowCastingMode = ShadowCastingMode.On;
                mr.receiveShadows = true;
            }
            PlaceFlushOnSurface(model, floorPos.y);
            // Exact board face coordinates from tools/mesh_manifest.json (symmetric X=0, so OBJ X-flip leaves them exact)
            boardCenterLocal = new Vector3(0.0f, 1.321948f, 0.073864f);
            boardSize = new Vector2(1.26f, 0.7875f);
            boardNormalLocal = new Vector3(0.0f, 0.139173f, 0.990268f).normalized;
        }
        else
        {
            // Clean architectural A-frame gallery easel fallback
            float tiltDeg = 8f;
            boardNormalLocal = Quaternion.Euler(-tiltDeg, 0f, 0f) * Vector3.forward;
            boardCenterLocal = new Vector3(0f, 1.34f, 0.04f);
            boardSize = new Vector2(0.86f, 1.12f);

            GameObject board = CreateLocalBox("Board", boardCenterLocal, new Vector3(boardSize.x + 0.08f, boardSize.y + 0.08f, 0.04f), matWood, easel.transform, true);
            board.transform.localRotation = Quaternion.Euler(-tiltDeg, 0f, 0f);
            CreateLocalBox("Leg_L", new Vector3(-0.34f, 0.72f, 0.08f), new Vector3(0.05f, 1.48f, 0.05f), matMetal, easel.transform, false).transform.localRotation = Quaternion.Euler(-tiltDeg, 0f, 0f);
            CreateLocalBox("Leg_R", new Vector3(0.34f, 0.72f, 0.08f), new Vector3(0.05f, 1.48f, 0.05f), matMetal, easel.transform, false).transform.localRotation = Quaternion.Euler(-tiltDeg, 0f, 0f);
            CreateLocalBox("Leg_Back", new Vector3(0f, 0.72f, -0.32f), new Vector3(0.05f, 1.50f, 0.05f), matMetal, easel.transform, false).transform.localRotation = Quaternion.Euler(19f, 0f, 0f);
        }

        Texture2D signTex = AssetDatabase.LoadAssetAtPath<Texture2D>($"{SignsDir}/{signTexName}.png");
        Vector3 boardUpLocal = Vector3.Cross(boardNormalLocal, Vector3.right).normalized;
        if (boardUpLocal.y < 0f) boardUpLocal = -boardUpLocal;
        // Preserve aspect ratio if sign texture exists
        if (signTex != null && signTex.height > 0)
        {
            float texAspect = signTex.width / (float)signTex.height;
            float boardAspect = boardSize.x / Mathf.Max(0.01f, boardSize.y);
            if (texAspect > boardAspect)
                boardSize.y = boardSize.x / texAspect;
            else
                boardSize.x = boardSize.y * texAspect;
        }

        GameObject quad = GameObject.CreatePrimitive(PrimitiveType.Quad);
        quad.name = "SignGraphic";
        quad.transform.SetParent(easel.transform, false);
        quad.transform.localPosition = boardCenterLocal + boardNormalLocal * 0.008f;
        // Unity Quad textured front faces local -Z; LookRotation(-normal, up) makes text outward & LEFT-to-RIGHT.
        quad.transform.localRotation = Quaternion.LookRotation(-boardNormalLocal, boardUpLocal);
        // Force reimport of Signs so npotScale = None takes effect immediately before reading texture dimensions.
        quad.transform.localScale = new Vector3(boardSize.x * 0.985f, boardSize.y * 0.985f, 1f);
        Object.DestroyImmediate(quad.GetComponent<Collider>());
        var signMr = quad.GetComponent<MeshRenderer>();
        signMr.sharedMaterial = GetOrMakeSignMat("Mat_" + signTexName, signTex);
        signMr.shadowCastingMode = ShadowCastingMode.On;
        signMr.receiveShadows = true;
    }

    static void DetectEaselBoardPlane(GameObject model, Transform easelRoot,
        out Vector3 centerLocal, out Vector2 size, out Vector3 normalLocal)
    {
        Bounds bounds = ComputeBoundsRelativeTo(model, easelRoot);
        centerLocal = new Vector3(bounds.center.x, bounds.min.y + bounds.size.y * 0.66f, bounds.max.z);
        size = new Vector2(bounds.size.x * 0.88f, bounds.size.y * 0.56f);
        normalLocal = Vector3.forward;

        List<Vector3> boardPts = new List<Vector3>();
        Vector3 nSum = Vector3.zero;
        int nCount = 0;

        float minY = bounds.min.y + bounds.size.y * 0.36f;
        float maxY = bounds.max.y - bounds.size.y * 0.02f;

        foreach (MeshFilter mf in model.GetComponentsInChildren<MeshFilter>(true))
        {
            Mesh mesh = mf.sharedMesh;
            if (mesh == null || !mesh.isReadable) continue;
            Vector3[] verts = mesh.vertices;
            Vector3[] norms = mesh.normals;
            if (norms == null || norms.Length != verts.Length) continue;
            Matrix4x4 toEasel = easelRoot.worldToLocalMatrix * mf.transform.localToWorldMatrix;
            Matrix4x4 normToEasel = toEasel.inverse.transpose;
            for (int i = 0; i < verts.Length; i++)
            {
                Vector3 p = toEasel.MultiplyPoint3x4(verts[i]);
                if (p.y < minY || p.y > maxY) continue;
                Vector3 n = normToEasel.MultiplyVector(norms[i]).normalized;
                if (n.z > 0.65f)
                {
                    boardPts.Add(p);
                    nSum += n;
                    nCount++;
                }
            }
        }

        if (nCount >= 4)
        {
            normalLocal = nSum.normalized;
            float minX = float.MaxValue, maxX = float.MinValue;
            float minBY = float.MaxValue, maxBY = float.MinValue;
            float maxProj = float.MinValue;
            for (int i = 0; i < boardPts.Count; i++)
            {
                Vector3 p = boardPts[i];
                if (p.x < minX) minX = p.x;
                if (p.x > maxX) maxX = p.x;
                if (p.y < minBY) minBY = p.y;
                if (p.y > maxBY) maxBY = p.y;
                float proj = Vector3.Dot(p, normalLocal);
                if (proj > maxProj) maxProj = proj;
            }
            Vector3 mid = new Vector3((minX + maxX) * 0.5f, (minBY + maxBY) * 0.5f, 0f);
            float midProj = Vector3.Dot(mid, normalLocal);
            centerLocal = mid + normalLocal * (maxProj - midProj);
            float bw = maxX - minX;
            float bh = maxBY - minBY;
            if (bw > 0.25f && bh > 0.25f)
                size = new Vector2(bw, bh);
        }
    }

    static void PlaceWallArt(string name, Vector3 pos, Vector3 normal, Vector3 up, float width, float height,
        string texName, Transform parent, Material frameMat)
    {
        GameObject art = new GameObject(name);
        art.transform.SetParent(parent, false);
        art.transform.localPosition = pos;
        art.transform.localRotation = Quaternion.LookRotation(normal, up);

        CreateLocalBox("Frame", new Vector3(0f, 0f, 0.018f), new Vector3(width + 0.09f, height + 0.09f, 0.036f), frameMat, art.transform, false);

        Texture2D tex = AssetDatabase.LoadAssetAtPath<Texture2D>($"{TexturesDir}/{texName}.png");
        GameObject canvas = GameObject.CreatePrimitive(PrimitiveType.Quad);
        canvas.name = "Canvas";
        canvas.transform.SetParent(art.transform, false);
        canvas.transform.localPosition = new Vector3(0f, 0f, 0.040f);
        canvas.transform.localRotation = Quaternion.LookRotation(Vector3.back, Vector3.up);
        canvas.transform.localScale = new Vector3(width, height, 1f);
        Object.DestroyImmediate(canvas.GetComponent<Collider>());
        Material m = GetOrMakeMat("Mat_" + texName, null, Color.white, 0.14f, 0f, Vector2.one, 0f);
        if (tex != null) m.SetTexture("_BaseMap", tex);
        canvas.GetComponent<MeshRenderer>().sharedMaterial = m;
    }

    // -------------------------------------------------------------------------
    // Lighting, Atmosphere & URP Setup
    // -------------------------------------------------------------------------

    static void SetupAtmosphereAndLights(Material skyboxMat, VolumeProfile ppProfile, Transform lightingRoot)
    {
        RenderSettings.skybox = skyboxMat;
        RenderSettings.ambientMode = AmbientMode.Skybox;
        RenderSettings.ambientIntensity = 0.92f;
        RenderSettings.defaultReflectionResolution = 256;
        RenderSettings.reflectionBounces = 2;
        RenderSettings.fog = true;
        RenderSettings.fogMode = FogMode.ExponentialSquared;
        RenderSettings.fogColor = new Color(0.84f, 0.89f, 0.92f); // clean crisp daylight haze
        RenderSettings.fogDensity = 0.0038f;

        GameObject sunGo = new GameObject("Directional Light (Sun)");
        sunGo.transform.SetParent(lightingRoot, false);
        sunGo.transform.localRotation = Quaternion.Euler(46f, -36f, 0f);
        Light sun = sunGo.AddComponent<Light>();
        sun.type = LightType.Directional;
        sun.lightmapBakeType = LightmapBakeType.Mixed;
        sun.color = new Color(1.0f, 0.945f, 0.855f);
        sun.intensity = 2.75f;
        sun.shadows = LightShadows.Soft;
        sun.shadowStrength = 0.92f;
        sun.shadowBias = 0.015f;
        sun.shadowNormalBias = 0.10f;
        sun.shadowNearPlane = 0.15f;
        ConfigureURPLight(sun, usePipelineBias: false, shadowResTier: 2);
        RenderSettings.sun = sun;

        GameObject volGo = new GameObject("Global PostProcess Volume");
        volGo.transform.SetParent(lightingRoot, false);
        Volume vol = volGo.AddComponent<Volume>();
        vol.isGlobal = true;
        vol.priority = 1f;
        vol.profile = ppProfile;
        if (volGo.GetComponent<StudyURP17GTAO>() == null)
            volGo.AddComponent<StudyURP17GTAO>();
    }

    static void ConfigureURPLight(Light light, bool usePipelineBias, int shadowResTier)
    {
        var uald = light.GetUniversalAdditionalLightData();
        uald.usePipelineSettings = usePipelineBias;
        uald.softShadowQuality = SoftShadowQuality.High;
        var so = new SerializedObject(uald);
        var tierProp = so.FindProperty("m_AdditionalLightsShadowResolutionTier");
        if (tierProp != null) tierProp.intValue = shadowResTier;
        so.ApplyModifiedPropertiesWithoutUndo();
        EditorUtility.SetDirty(uald);
    }

    static void AddMixedDownSpotLight(string name, Vector3 pos, Vector3 target, Color color,
        float intensity, float spotAngle, float innerSpotAngle, float range, float shadowStrength, Transform parent)
    {
        GameObject go = new GameObject(name);
        go.transform.SetParent(parent, false);
        go.transform.position = pos;
        go.transform.rotation = Quaternion.LookRotation((target - pos).normalized, Vector3.up);
        Light l = go.AddComponent<Light>();
        l.type = LightType.Spot;
        l.lightmapBakeType = LightmapBakeType.Mixed;
        l.color = color;
        l.intensity = intensity;
        l.spotAngle = spotAngle;
        l.innerSpotAngle = innerSpotAngle;
        l.range = range;
        l.shadows = LightShadows.Soft;
        l.shadowStrength = shadowStrength;
        l.shadowBias = 0.012f;
        l.shadowNormalBias = 0.06f;
        l.shadowNearPlane = 0.15f;
        ConfigureURPLight(l, usePipelineBias: false, shadowResTier: 2);
    }

    static void AddPendantLight(string name, Vector3 ceilingPos, float drop, float intensity, float range,
        Material matCord, Material matShade, Material matEmit, Transform parent)
    {
        Transform g = NewGroup(name, parent);
        g.localPosition = ceilingPos;
        Color warmLight = new Color(1.0f, 0.935f, 0.825f);
        GameObject pendantPrefab = AssetDatabase.LoadAssetAtPath<GameObject>($"{ModelsDir}/PendantLight.obj");
        if (pendantPrefab != null)
        {
            GameObject pObj = Object.Instantiate(pendantPrefab, g);
            pObj.name = "Fixture";
            pObj.transform.localPosition = new Vector3(0f, -0.85f, 0f);
            pObj.transform.localRotation = Quaternion.identity;
            foreach (MeshRenderer mr in pObj.GetComponentsInChildren<MeshRenderer>(true))
            {
                mr.sharedMaterial = matShade;
                mr.shadowCastingMode = ShadowCastingMode.Off;
            }

            GameObject pBulb = GameObject.CreatePrimitive(PrimitiveType.Sphere);
            pBulb.name = "Diffuser";
            pBulb.transform.SetParent(g, false);
            pBulb.transform.localPosition = new Vector3(0f, -0.78f, 0f);
            pBulb.transform.localScale = new Vector3(0.14f, 0.14f, 0.14f);
            Object.DestroyImmediate(pBulb.GetComponent<Collider>());
            var pBulbMr = pBulb.GetComponent<MeshRenderer>();
            pBulbMr.sharedMaterial = matEmit;
            pBulbMr.shadowCastingMode = ShadowCastingMode.Off;
            GameObjectUtility.SetStaticEditorFlags(pBulb, StaticEditorFlags.ContributeGI);

            AddMixedDownSpotLight(name + "_Light", ceilingPos + new Vector3(0f, -0.92f, 0f),
                ceilingPos + new Vector3(0f, -2.5f, 0f), warmLight, intensity, 132f, 48f, range, 0.78f, parent);
            return;
        }
        CreateLocalBox("Canopy", new Vector3(0f, -0.02f, 0f), new Vector3(0.14f, 0.04f, 0.14f), matCord, g, false);
        CreateLocalBox("Cord", new Vector3(0f, -drop * 0.5f, 0f), new Vector3(0.018f, drop, 0.018f), matCord, g, false);

        GameObject shade = GameObject.CreatePrimitive(PrimitiveType.Cylinder);
        shade.name = "Shade";
        shade.transform.SetParent(g, false);
        shade.transform.localPosition = new Vector3(0f, -drop, 0f);
        shade.transform.localScale = new Vector3(0.36f, 0.10f, 0.36f);
        Object.DestroyImmediate(shade.GetComponent<Collider>());
        var shadeMr = shade.GetComponent<MeshRenderer>();
        shadeMr.sharedMaterial = matShade;
        shadeMr.shadowCastingMode = ShadowCastingMode.Off;

        GameObject bulb = GameObject.CreatePrimitive(PrimitiveType.Cylinder);
        bulb.name = "Diffuser";
        bulb.transform.SetParent(g, false);
        bulb.transform.localPosition = new Vector3(0f, -drop - 0.105f, 0f);
        bulb.transform.localScale = new Vector3(0.28f, 0.015f, 0.28f);
        Object.DestroyImmediate(bulb.GetComponent<Collider>());
        var bulbMr = bulb.GetComponent<MeshRenderer>();
        bulbMr.sharedMaterial = matEmit;
        bulbMr.shadowCastingMode = ShadowCastingMode.Off;
        GameObjectUtility.SetStaticEditorFlags(bulb, StaticEditorFlags.ContributeGI);

        AddMixedDownSpotLight(name + "_Light", ceilingPos + new Vector3(0f, -0.92f, 0f),
            ceilingPos + new Vector3(0f, -2.5f, 0f), warmLight, intensity, 132f, 48f, range, 0.78f, parent);
    }

    static void AddPointLight(string name, Vector3 pos, Color color, float intensity, float range, Transform parent)
    {
        GameObject go = new GameObject(name);
        go.transform.SetParent(parent, false);
        go.transform.position = pos;
        Light l = go.AddComponent<Light>();
        l.type = LightType.Point;
        l.lightmapBakeType = LightmapBakeType.Baked;
        l.color = color;
        l.intensity = intensity;
        l.range = range;
        l.shadows = LightShadows.None;
    }

    static void AddBakedAreaLight(string name, Vector3 pos, Quaternion rot, Vector2 areaSize, Color color, float intensity, float range, Transform parent)
    {
        GameObject go = new GameObject(name);
        go.transform.SetParent(parent, false);
        go.transform.position = pos;
        go.transform.rotation = rot;
        Light l = go.AddComponent<Light>();
        l.type = LightType.Rectangle;
        l.lightmapBakeType = LightmapBakeType.Baked;
        l.areaSize = areaSize;
        l.color = color;
        l.intensity = intensity;
        l.range = range;
        l.shadows = LightShadows.Soft;
    }

    static void AddCeilingCrownCoves(Transform trimParent, Material matTrim)
    {
        float y = WallH - 0.032f;
        float h = 0.064f;
        float d = 0.052f;
        var rooms = new[]
        {
            ("W0", -4.5f, 4.5f, -13.5f, -6.5f),
            ("T1", -11.5f, -3.5f, -6.0f, 2.0f),
            ("T2", -11.5f, -3.5f, 3.0f, 11.0f),
            ("T3", 3.5f, 11.5f, 3.0f, 11.0f),
            ("T4", 3.5f, 11.5f, -6.0f, 2.0f),
        };
        Transform group = NewGroup("CeilingCrownCoves", trimParent);
        foreach (var (id, x0, x1, z0, z1) in rooms)
        {
            float cx = (x0 + x1) * 0.5f, cz = (z0 + z1) * 0.5f;
            float w = x1 - x0, len = z1 - z0;
            CreateBeveledWorldBox($"Crown_{id}_N", new Vector3(cx, y, z1 - d * 0.5f), new Vector3(w, h, d), matTrim, group, false, 0.008f, 0.9f);
            CreateBeveledWorldBox($"Crown_{id}_S", new Vector3(cx, y, z0 + d * 0.5f), new Vector3(w, h, d), matTrim, group, false, 0.008f, 0.9f);
            CreateBeveledWorldBox($"Crown_{id}_W", new Vector3(x0 + d * 0.5f, y, cz), new Vector3(d, h, len), matTrim, group, false, 0.008f, 0.9f);
            CreateBeveledWorldBox($"Crown_{id}_E", new Vector3(x1 - d * 0.5f, y, cz), new Vector3(d, h, len), matTrim, group, false, 0.008f, 0.9f);
        }
    }

    static void BuildLightProbeGroup(Transform lightingRoot)
    {
        GameObject go = new GameObject("StudyLightProbeGroup");
        go.transform.SetParent(lightingRoot, false);
        var lpg = go.AddComponent<LightProbeGroup>();
        var pts = new List<Vector3>(450);
        float[] heights = { 0.22f, 0.90f, 1.75f, 2.95f };

        void AddRoomGrid(float x0, float x1, float z0, float z1, int nx, int nz)
        {
            for (int ix = 0; ix < nx; ix++)
            for (int iz = 0; iz < nz; iz++)
            {
                float x = Mathf.Lerp(x0, x1, nx == 1 ? 0.5f : ix / (float)(nx - 1));
                float z = Mathf.Lerp(z0, z1, nz == 1 ? 0.5f : iz / (float)(nz - 1));
                foreach (float y in heights)
                    pts.Add(new Vector3(x, y, z));
            }
        }

        AddRoomGrid(-3.8f,  3.8f, -12.8f, -7.2f, 4, 4); // W0
        AddRoomGrid(-10.8f, -4.2f, -5.3f,  1.3f, 4, 4); // T1
        AddRoomGrid(-10.8f, -4.2f,  3.7f, 10.3f, 4, 4); // T2
        AddRoomGrid(  4.2f, 10.8f,  3.7f, 10.3f, 4, 4); // T3
        AddRoomGrid(  4.2f, 10.8f, -5.3f,  1.3f, 4, 4); // T4
        AddRoomGrid( -2.6f,  2.6f, -5.6f,  9.8f, 3, 6); // Courtyard
        // Doorway/archway transitions & corridors
        Vector2[] transitions =
        {
            new Vector2(-3.5f, -2.0f),
            new Vector2(-3.5f,  6.9f),
            new Vector2( 3.5f, -2.0f),
            new Vector2( 3.5f,  6.9f),
            new Vector2( 0.0f, -6.5f),
            new Vector2(-7.5f,  2.5f),
            new Vector2( 7.5f,  2.5f),
        };
        foreach (var tp in transitions)
        {
            foreach (float y in new[] { 0.45f, 1.35f, 2.35f })
                pts.Add(new Vector3(tp.x, y, tp.y));
        }

        lpg.probePositions = pts.ToArray();
    }

    static void BakeGlobalIllumination(int lightmapMaxSize = 2048)
    {
        const string lsPath = SettingsDir + "/StudyLightingSettings.lighting";
        LightingSettings ls = AssetDatabase.LoadAssetAtPath<LightingSettings>(lsPath);
        if (ls == null)
        {
            ls = new LightingSettings { name = "StudyLightingSettings" };
            AssetDatabase.CreateAsset(ls, lsPath);
        }
        ls.bakedGI = true;
        ls.realtimeGI = false;
        ls.lightmapper = LightingSettings.Lightmapper.ProgressiveCPU;
        ls.mixedBakeMode = MixedLightingMode.IndirectOnly;
        ls.maxBounces = 4;
        ls.indirectScale = 1.45f;
        ls.albedoBoost = 1.08f;
        ls.ao = true;
        ls.aoMaxDistance = 0.42f;
        ls.aoExponentIndirect = 0.65f;
        ls.aoExponentDirect = 0.14f;
        ls.lightmapResolution = 22f;
        ls.lightmapMaxSize = lightmapMaxSize;
        ls.lightmapPadding = 4;
        ls.directSampleCount = 28;
        ls.indirectSampleCount = 128;
        ls.environmentSampleCount = 96;
        ls.denoiserTypeDirect = LightingSettings.DenoiserType.OpenImage;
        ls.denoiserTypeIndirect = LightingSettings.DenoiserType.OpenImage;
        ls.denoiserTypeAO = LightingSettings.DenoiserType.OpenImage;
        EditorUtility.SetDirty(ls);
        Lightmapping.lightingSettings = ls;
        Lightmapping.giWorkflowMode = Lightmapping.GIWorkflowMode.OnDemand;

        bool ok = Lightmapping.Bake();
        Debug.Log($"[StudySceneBuilder] Lightmapping.Bake() finished -> ok={ok}");
    }

    static void AddSpotLight(string name, Vector3 pos, Vector3 target, float intensity, float angle, float range, Transform parent, bool castShadows = false)
    {
        GameObject go = new GameObject(name);
        go.transform.SetParent(parent, false);
        go.transform.position = pos;
        go.transform.rotation = Quaternion.LookRotation((target - pos).normalized, Vector3.up);
        Light l = go.AddComponent<Light>();
        l.type = LightType.Spot;
        l.lightmapBakeType = LightmapBakeType.Mixed;
        l.color = new Color(1.0f, 0.955f, 0.88f);
        l.intensity = intensity;
        l.spotAngle = angle;
        l.innerSpotAngle = angle * 0.56f;
        l.range = range;
        if (castShadows)
        {
            l.shadows = LightShadows.Soft;
            l.shadowStrength = 0.86f;
            l.shadowBias = 0.012f;
            l.shadowNormalBias = 0.06f;
            l.shadowNearPlane = 0.15f;
            ConfigureURPLight(l, usePipelineBias: false, shadowResTier: 2);
        }
        else
        {
            l.shadows = LightShadows.None;
        }

        // Subtle recessed brushed-bronze ceiling bezel ring around each spotlight
        GameObject bezel = GameObject.CreatePrimitive(PrimitiveType.Cylinder);
        bezel.name = name + "_Bezel";
        bezel.transform.SetParent(parent, false);
        bezel.transform.position = new Vector3(pos.x, WallH - 0.006f, pos.z);
        bezel.transform.localScale = new Vector3(0.11f, 0.01f, 0.11f);
        Object.DestroyImmediate(bezel.GetComponent<Collider>());
        var bezelMr = bezel.GetComponent<MeshRenderer>();
        bezelMr.shadowCastingMode = ShadowCastingMode.Off;
        Material bronzeMat = AssetDatabase.LoadAssetAtPath<Material>($"{MaterialsDir}/Mat_DarkBronze.mat");
        if (bronzeMat != null) bezelMr.sharedMaterial = bronzeMat;
    }

    static void CreateReflectionProbe(string name, Vector3 pos, Vector3 size, int res, Transform parent)
    {
        GameObject go = new GameObject(name);
        go.transform.SetParent(parent, false);
        go.transform.position = pos;
        ReflectionProbe rp = go.AddComponent<ReflectionProbe>();
        rp.mode = ReflectionProbeMode.Baked;
        rp.refreshMode = ReflectionProbeRefreshMode.OnAwake;
        rp.timeSlicingMode = ReflectionProbeTimeSlicingMode.NoTimeSlicing;
        rp.resolution = res;
        rp.size = size;
        rp.boxProjection = true;
        rp.hdr = true;
        rp.blendDistance = 0.75f;
    }

    static void ConfigureURPAssets()
    {
        // Keep PC_Renderer.asset SSAO feature active (URP 17.7 drives GTAO/SSAO via VolumeProfile)
        const string rendererPath = "Assets/Settings/PC_Renderer.asset";
        var rendererAsset = AssetDatabase.LoadAssetAtPath<ScriptableObject>(rendererPath);
        if (rendererAsset != null)
        {
            var so = new SerializedObject(rendererAsset);
            var renderingMode = so.FindProperty("m_RenderingMode");
            if (renderingMode != null) renderingMode.intValue = 2; // Forward+
            var features = so.FindProperty("m_RendererFeatures");
            if (features != null && features.isArray)
            {
                for (int i = 0; i < features.arraySize; i++)
                {
                    Object featObj = features.GetArrayElementAtIndex(i).objectReferenceValue;
                    if (featObj == null) continue;
                    if (featObj.name.IndexOf("AmbientOcclusion", StringComparison.OrdinalIgnoreCase) >= 0)
                    {
                        var fso = new SerializedObject(featObj);
                        var activeProp = fso.FindProperty("m_Active");
                        if (activeProp != null) activeProp.boolValue = true;
                        // Tune legacy SSAO settings so Unity 6000.4 (Windows) gets crisp contact AO too.
                        SetBoolProp(fso, "m_Settings.Downsample", false);
                        SetIntProp(fso, "m_Settings.Source", 1); // DepthNormals
                        SetFloatProp(fso, "m_Settings.Intensity", 0.78f);
                        SetFloatProp(fso, "m_Settings.DirectLightingStrength", 0.36f);
                        SetFloatProp(fso, "m_Settings.Radius", 0.26f);
                        SetIntProp(fso, "m_Settings.Samples", 2);
                        SetIntProp(fso, "m_Settings.BlurQuality", 0);
                        fso.ApplyModifiedPropertiesWithoutUndo();
                        EditorUtility.SetDirty(featObj);
                    }
                }
            }
            so.ApplyModifiedPropertiesWithoutUndo();
            EditorUtility.SetDirty(rendererAsset);
        }

        // Tune PC_RPAsset.asset: true HDR ACES, 4x MSAA, 4096 shadow atlases, tight cascades, crisp non-detached biases
        const string rpPath = "Assets/Settings/PC_RPAsset.asset";
        var rpAsset = AssetDatabase.LoadAssetAtPath<ScriptableObject>(rpPath);
        if (rpAsset != null)
        {
            var so = new SerializedObject(rpAsset);
            SetBoolProp(so, "m_SupportsHDR", true);
            SetIntProp(so, "m_ColorGradingMode", 1); // High Dynamic Range (true HDR ACES)
            SetIntProp(so, "m_ColorGradingLutSize", 32);
            SetIntProp(so, "m_MSAA", 4);
            SetBoolProp(so, "m_MainLightShadowsSupported", true);
            SetIntProp(so, "m_MainLightShadowmapResolution", 4096);
            SetIntProp(so, "m_AdditionalLightsRenderingMode", 1); // PerPixel
            SetIntProp(so, "m_AdditionalLightsPerObjectLimit", 8);
            SetBoolProp(so, "m_AdditionalLightShadowsSupported", true);
            SetIntProp(so, "m_AdditionalLightsShadowmapResolution", 4096);
            SetIntProp(so, "m_AdditionalLightsShadowResolutionTierLow", 512);
            SetIntProp(so, "m_AdditionalLightsShadowResolutionTierMedium", 1024);
            SetIntProp(so, "m_AdditionalLightsShadowResolutionTierHigh", 2048);
            SetFloatProp(so, "m_ShadowDistance", 50f);
            SetIntProp(so, "m_ShadowCascadeCount", 4);
            var c4 = so.FindProperty("m_Cascade4Split");
            if (c4 != null) c4.vector3Value = new Vector3(0.07f, 0.20f, 0.46f);
            SetFloatProp(so, "m_CascadeBorder", 0.12f);
            SetFloatProp(so, "m_ShadowDepthBias", 0.02f);
            SetFloatProp(so, "m_ShadowNormalBias", 0.12f);
            SetBoolProp(so, "m_SoftShadowsSupported", true);
            SetIntProp(so, "m_SoftShadowQuality", 3); // High
            SetBoolProp(so, "m_MixedLightingSupported", true);
            SetBoolProp(so, "m_ReflectionProbeBlending", true);
            SetBoolProp(so, "m_ReflectionProbeBoxProjection", true);
            so.ApplyModifiedPropertiesWithoutUndo();
            EditorUtility.SetDirty(rpAsset);

            if (rpAsset is RenderPipelineAsset rpa)
            {
                GraphicsSettings.defaultRenderPipeline = rpa;
                QualitySettings.renderPipeline = rpa;
            }
        }

        // Sync active QualitySettings with high-density near-field shadows
        QualitySettings.shadowResolution = UnityEngine.ShadowResolution.VeryHigh;
        QualitySettings.shadowCascades = 4;
        QualitySettings.shadowDistance = 50f;
        QualitySettings.anisotropicFiltering = AnisotropicFiltering.ForceEnable;
    }

    static VolumeProfile CreateOrUpdatePostProcessProfile()
    {
        VolumeProfile profile = AssetDatabase.LoadAssetAtPath<VolumeProfile>(PostProcessPath);
        if (profile == null)
        {
            profile = ScriptableObject.CreateInstance<VolumeProfile>();
            AssetDatabase.CreateAsset(profile, PostProcessPath);
        }

        // Keep ScreenSpaceAmbientOcclusionVolumeOverride OUT of the serialized profile asset
        // so Unity 6000.4 (Windows) never logs "Missing Script". StudyURP17GTAO injects it at runtime on 6000.7+.
        bool stripped = false;
        foreach (Object sub in AssetDatabase.LoadAllAssetsAtPath(PostProcessPath))
        {
            if (sub == null || sub == profile) continue;
            if (sub.name.IndexOf("ScreenSpaceAmbientOcclusion", StringComparison.OrdinalIgnoreCase) >= 0
                || sub.GetType().Name.IndexOf("ScreenSpaceAmbientOcclusion", StringComparison.OrdinalIgnoreCase) >= 0)
            {
                AssetDatabase.RemoveObjectFromAsset(sub);
                Object.DestroyImmediate(sub, true);
                stripped = true;
            }
        }
        var profSo = new SerializedObject(profile);
        var compsProp = profSo.FindProperty("components");
        if (compsProp != null && compsProp.isArray)
        {
            for (int i = compsProp.arraySize - 1; i >= 0; i--)
            {
                if (compsProp.GetArrayElementAtIndex(i).objectReferenceValue == null)
                {
                    compsProp.DeleteArrayElementAtIndex(i);
                    stripped = true;
                }
            }
        }
        if (stripped)
        {
            profSo.ApplyModifiedPropertiesWithoutUndo();
            EditorUtility.SetDirty(profile);
        }

        // Tonemapping (HDR ACES Filmic)
        var tm = EnsureVolumeComponent<Tonemapping>(profile);
        tm.mode.Override(TonemappingMode.ACES);

        // Bloom
        var bloom = EnsureVolumeComponent<Bloom>(profile);
        bloom.threshold.Override(1.05f);
        bloom.intensity.Override(0.18f);
        bloom.scatter.Override(0.68f);
        bloom.tint.Override(new Color(1.0f, 0.96f, 0.90f));
        bloom.highQualityFiltering.Override(true);

        // ColorAdjustments
        var ca = EnsureVolumeComponent<ColorAdjustments>(profile);
        ca.postExposure.Override(0.24f);
        ca.contrast.Override(12f);
        ca.saturation.Override(4f);

        // WhiteBalance
        var wb = EnsureVolumeComponent<WhiteBalance>(profile);
        wb.temperature.Override(3f);
        wb.tint.Override(0f);

        // LiftGammaGain (cool subtle shadows, warm sunlit highlights)
        var lgg = EnsureVolumeComponent<LiftGammaGain>(profile);
        lgg.lift.Override(new Vector4(0.985f, 0.992f, 1.012f, -0.012f));
        lgg.gamma.Override(new Vector4(1.004f, 1.002f, 0.998f, 0f));
        lgg.gain.Override(new Vector4(1.028f, 1.012f, 0.982f, 0.015f));

        // FilmGrain
        var fg = EnsureVolumeComponent<FilmGrain>(profile);
        fg.type.Override(FilmGrainLookup.Thin1);
        fg.intensity.Override(0.025f);
        fg.response.Override(0.8f);

        // Vignette
        var vig = EnsureVolumeComponent<Vignette>(profile);
        vig.intensity.Override(0.10f);
        vig.smoothness.Override(0.55f);

        EditorUtility.SetDirty(profile);
        AssetDatabase.SaveAssets();
        return profile;
    }

    static T EnsureVolumeComponent<T>(VolumeProfile profile) where T : VolumeComponent
    {
        if (!profile.TryGet<T>(out var comp) || comp == null)
        {
            comp = profile.Add<T>(overrides: true);
            comp.name = typeof(T).Name;
            AssetDatabase.AddObjectToAsset(comp, profile);
        }
        comp.active = true;
        EditorUtility.SetDirty(comp);
        return comp;
    }

    static Material CreateOrUpdateSkyboxMaterial()
    {
        Material mat = AssetDatabase.LoadAssetAtPath<Material>(SkyboxMatPath);
        Shader shader = Shader.Find("Skybox/Procedural");
        if (mat == null)
        {
            mat = new Material(shader);
            AssetDatabase.CreateAsset(mat, SkyboxMatPath);
        }
        else if (shader != null && mat.shader != shader)
        {
            mat.shader = shader;
        }
        mat.SetFloat("_SunSize", 0.032f);
        mat.SetFloat("_SunSizeConvergence", 8f);
        mat.SetFloat("_AtmosphereThickness", 0.82f);
        mat.SetColor("_SkyTint", new Color(0.46f, 0.65f, 0.90f));
        mat.SetColor("_GroundColor", new Color(0.34f, 0.37f, 0.32f));
        mat.SetFloat("_Exposure", 1.22f);
        EditorUtility.SetDirty(mat);
        return mat;
    }

    // -------------------------------------------------------------------------
    // XR Origin & GazeVoice Integration (Reflection-Safe)
    // -------------------------------------------------------------------------

    static void SetupXRRig(Vector3? spawnPos = null, Vector3? lookTarget = null, string taskId = "")
    {
        // XR Interaction Manager
        Type managerType = FindType("UnityEngine.XR.Interaction.Toolkit.XRInteractionManager");
        if (managerType != null && Object.FindAnyObjectByType(managerType) == null)
            new GameObject("XR Interaction Manager").AddComponent(managerType);

        // Try Starter Assets XR Origin prefab first
        GameObject rigGo = null;
        string rigGuid = AssetDatabase.FindAssets("t:Prefab XR Origin")
            .FirstOrDefault(g => Path.GetFileNameWithoutExtension(AssetDatabase.GUIDToAssetPath(g)) == "XR Origin (XR Rig)");
        if (!string.IsNullOrEmpty(rigGuid))
        {
            var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(AssetDatabase.GUIDToAssetPath(rigGuid));
            if (prefab != null)
            {
                rigGo = PrefabUtility.InstantiatePrefab(prefab) as GameObject;
                rigGo.name = "XR Origin (XR Rig)";
            }
        }

        if (rigGo == null)
        {
            rigGo = new GameObject("XR Origin (XR Rig)");
            GameObject camOffset = new GameObject("Camera Offset");
            camOffset.transform.SetParent(rigGo.transform, false);
            camOffset.transform.localPosition = new Vector3(0f, 1.62f, 0f);

            GameObject mainCamGo = new GameObject("Main Camera");
            mainCamGo.tag = "MainCamera";
            mainCamGo.transform.SetParent(camOffset.transform, false);
            mainCamGo.transform.localPosition = Vector3.zero;
            Camera cam = mainCamGo.AddComponent<Camera>();
            cam.nearClipPlane = 0.05f;
            cam.farClipPlane = 200f;
            cam.fieldOfView = 62f;
            cam.allowHDR = true;
            mainCamGo.AddComponent<AudioListener>();

            Type tpdType = FindType("UnityEngine.InputSystem.XR.TrackedPoseDriver")
                           ?? FindType("UnityEngine.SpatialTracking.TrackedPoseDriver");
            if (tpdType != null)
            {
                Component tpd = mainCamGo.AddComponent(tpdType);
#if ENABLE_INPUT_SYSTEM
                if (tpd is UnityEngine.InputSystem.XR.TrackedPoseDriver isTpd)
                {
                    isTpd.trackingType = UnityEngine.InputSystem.XR.TrackedPoseDriver.TrackingType.RotationAndPosition;
                    isTpd.updateType = UnityEngine.InputSystem.XR.TrackedPoseDriver.UpdateType.UpdateAndBeforeRender;
                    isTpd.positionInput = new UnityEngine.InputSystem.InputActionProperty(
                        new UnityEngine.InputSystem.InputAction("Position", UnityEngine.InputSystem.InputActionType.Value, "<XRHMD>/centerEyePosition", expectedControlType: "Vector3"));
                    isTpd.rotationInput = new UnityEngine.InputSystem.InputActionProperty(
                        new UnityEngine.InputSystem.InputAction("Rotation", UnityEngine.InputSystem.InputActionType.Value, "<XRHMD>/centerEyeRotation", expectedControlType: "Quaternion"));
                    isTpd.trackingStateInput = new UnityEngine.InputSystem.InputActionProperty(
                        new UnityEngine.InputSystem.InputAction("Tracking State", UnityEngine.InputSystem.InputActionType.Value, "<XRHMD>/trackingState", expectedControlType: "Integer"));
                }
#endif
            }

            Type xrOriginType = FindType("Unity.XR.CoreUtils.XROrigin");
            if (xrOriginType != null)
            {
                Component origin = rigGo.AddComponent(xrOriginType);
                var so = new SerializedObject(origin);
                SetObjProp(so, "m_OriginBaseGameObject", rigGo);
                SetObjProp(so, "m_CameraFloorOffsetObject", camOffset);
                SetObjProp(so, "m_Camera", cam);
                var modeProp = so.FindProperty("m_RequestedTrackingOriginMode");
                if (modeProp != null) modeProp.intValue = 1; // Device
                var yOffProp = so.FindProperty("m_CameraYOffset");
                if (yOffProp != null) yOffProp.floatValue = 1.62f;
                so.ApplyModifiedPropertiesWithoutUndo();
            }
        }

        // Initial spawn facing the room task
        Vector3 pos = spawnPos ?? StudyDesktopWalk.RoomViewpoints[0].Position;
        Vector3 look = lookTarget ?? StudyDesktopWalk.RoomViewpoints[0].LookTarget;
        rigGo.transform.position = pos;
        Vector3 dir = look - (pos + new Vector3(0f, 1.62f, 0f));
        float yaw = Mathf.Atan2(dir.x, dir.z) * Mathf.Rad2Deg;
        rigGo.transform.rotation = Quaternion.Euler(0f, yaw, 0f);

        Camera mainCam = rigGo.GetComponentInChildren<Camera>(true);
        if (mainCam != null)
        {
            mainCam.allowHDR = true;
            mainCam.nearClipPlane = 0.05f;
            var uacd = mainCam.GetComponent<UniversalAdditionalCameraData>();
            if (uacd == null) uacd = mainCam.gameObject.AddComponent<UniversalAdditionalCameraData>();
            uacd.renderPostProcessing = true;
            uacd.antialiasing = AntialiasingMode.SubpixelMorphologicalAntiAliasing;
        }

        StudyDesktopWalk walk = rigGo.GetComponent<StudyDesktopWalk>();
        if (walk == null) walk = rigGo.AddComponent<StudyDesktopWalk>();
        if (spawnPos.HasValue && lookTarget.HasValue)
        {
            walk.useHomeViewpoint = true;
            walk.homePosition = pos;
            walk.homeLookTarget = look;
        }

        StudyTaskSideHud sideHud = rigGo.GetComponent<StudyTaskSideHud>();
        if (sideHud == null) sideHud = rigGo.AddComponent<StudyTaskSideHud>();
        sideHud.taskId = !string.IsNullOrEmpty(taskId) ? taskId : "W0";
    }

    static void AttachTeleportArea(GameObject floor)
    {
        if (floor.GetComponents<Component>().Any(c => c != null && c.GetType().Name == "TeleportationArea"))
            return;
        Type type = FindType("UnityEngine.XR.Interaction.Toolkit.Locomotion.Teleportation.TeleportationArea")
                    ?? FindType("UnityEngine.XR.Interaction.Toolkit.TeleportationArea");
        if (type == null) return;

        var so = new SerializedObject(floor.AddComponent(type));
        var colliders = so.FindProperty("m_Colliders");
        if (colliders != null) colliders.ClearArray();
        var bits = so.FindProperty("m_InteractionLayers.m_Bits");
        if (bits != null) bits.longValue = GetTeleportLayerMask();
        so.ApplyModifiedPropertiesWithoutUndo();
    }

    static long GetTeleportLayerMask()
    {
        Type mask = FindType("UnityEngine.XR.Interaction.Toolkit.InteractionLayerMask");
        MethodInfo getMask = mask?.GetMethod("GetMask", new[] { typeof(string[]) });
        long value = getMask != null ? Convert.ToInt64(getMask.Invoke(null, new object[] { new[] { "Teleport" } })) : 0;
        return value != 0 ? (uint)value : 1u << 31;
    }

    static void InvokeGazeVoiceVRSetup()
    {
        Type setupType = Type.GetType("GazeVoiceVRSetup, GazeVoice.Bridge.VR.Editor")
                         ?? FindType("GazeVoiceVRSetup");
        if (setupType == null)
        {
            Debug.Log("[StudySceneBuilder] GazeVoiceVRSetup not loaded (skipping OpenXR wiring; scene is still saved).");
            return;
        }
        MethodInfo prepare = setupType.GetMethod("Prepare", BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic);
        if (prepare == null)
        {
            Debug.LogWarning("[StudySceneBuilder] GazeVoiceVRSetup.Prepare(bool) method not found.");
            return;
        }
        object result = prepare.Invoke(null, new object[] { false });
        Debug.Log("[StudySceneBuilder] Invoked GazeVoiceVRSetup.Prepare(false) -> " + (result != null ? result.ToString() : "null"));
    }

    // -------------------------------------------------------------------------
    // QA Preview Rendering (1280x720 HDR -> sRGB PNGs)
    // -------------------------------------------------------------------------

    static void RenderQAShots(string outputDir)
    {
        Directory.CreateDirectory(outputDir);
        const int width = 1280;
        const int height = 720;

        GameObject camGo = new GameObject("__QA_Camera");
        camGo.hideFlags = HideFlags.HideAndDontSave;
        Camera cam = camGo.AddComponent<Camera>();
        cam.nearClipPlane = 0.05f;
        cam.farClipPlane = 200f;
        cam.allowHDR = true;
        var uacd = camGo.AddComponent<UniversalAdditionalCameraData>();
        uacd.renderPostProcessing = true;
        uacd.antialiasing = AntialiasingMode.SubpixelMorphologicalAntiAliasing;

        var rt = new RenderTexture(width, height, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
        rt.antiAliasing = 1;
        rt.Create();

        var tex = new Texture2D(width, height, TextureFormat.RGB24, false, false);
        cam.targetTexture = rt;

        GameObject ceilings = GameObject.Find("Architecture/Ceilings");
        bool ceilingsWereActive = ceilings != null && ceilings.activeSelf;

        var shots = new[]
        {
            ("qa_w0.png",        new Vector3(0f, 1.65f, -12.3f),   new Vector3(0f, 1.15f, -8.2f),   62f, false),
            ("qa_t1.png",        new Vector3(-5.2f, 1.48f, -1.35f), new Vector3(-9.4f, 1.05f, -1.85f), 58f, false),
            ("qa_t2.png",        new Vector3(-6.9f, 1.54f, 3.35f),  new Vector3(-7.4f, 0.90f, 7.5f),   64f, false),
            ("qa_t3.png",        new Vector3(7.4f, 1.85f, 2.55f),   new Vector3(7.7f, 0.72f, 7.6f),    66f, false),
            ("qa_t4.png",        new Vector3(6.0f, 1.52f, -2.5f),   new Vector3(9.5f, 0.90f, -2.1f),   60f, false),
            ("qa_courtyard.png", new Vector3(0.85f, 1.72f, -6.05f), new Vector3(-0.25f, 1.15f, 2.5f),  64f, false),
            ("qa_overview.png",  new Vector3(0f, 13.8f, -16.8f),    new Vector3(0f, 0.6f, 1.2f),     60f, true),
        };

#if UNITY_6000_6_OR_NEWER
        var qaParticles = Object.FindObjectsByType<ParticleSystem>(FindObjectsInactive.Exclude);
#else
        var qaParticles = Object.FindObjectsByType<ParticleSystem>(FindObjectsSortMode.None);
#endif
        foreach (var ps in qaParticles)
        {
            ps.Clear(true);
            ps.Simulate(3.5f, true, true);
        }

        bool prevAsync = ShaderUtil.allowAsyncCompilation;
        ShaderUtil.allowAsyncCompilation = false;

        try
        {
            // Warm up URP Metal shaders and texture uploads before capturing the first screenshot.
            camGo.transform.position = shots[0].Item2;
            camGo.transform.rotation = Quaternion.LookRotation((shots[0].Item3 - shots[0].Item2).normalized, Vector3.up);
            cam.fieldOfView = shots[0].Item4;
            cam.Render();
            cam.Render();

            foreach (var shot in shots)
            {
                if (ceilings != null)
                    ceilings.SetActive(shot.Item5 ? false : ceilingsWereActive);

                camGo.transform.position = shot.Item2;
                camGo.transform.rotation = Quaternion.LookRotation((shot.Item3 - shot.Item2).normalized, Vector3.up);
                cam.fieldOfView = shot.Item4;

                cam.Render();
                RenderTexture prev = RenderTexture.active;
                RenderTexture.active = rt;
                tex.ReadPixels(new Rect(0, 0, width, height), 0, 0, false);
                tex.Apply(false, false);
                RenderTexture.active = prev;

                string filePath = Path.Combine(outputDir, shot.Item1);
                File.WriteAllBytes(filePath, tex.EncodeToPNG());
                Debug.Log("[StudySceneBuilder] Saved QA shot: " + filePath);
            }
        }
        finally
        {
            ShaderUtil.allowAsyncCompilation = prevAsync;
            if (ceilings != null)
                ceilings.SetActive(ceilingsWereActive);
            cam.targetTexture = null;
            rt.Release();
            Object.DestroyImmediate(rt);
            Object.DestroyImmediate(tex);
            Object.DestroyImmediate(camGo);
        }
    }

    // -------------------------------------------------------------------------
    // Material Factory
    // -------------------------------------------------------------------------

    static Material GetOrMakeMat(string matName, string texBase, Color baseColor, float smoothness, float metallic,
        Vector2 tiling, float bumpScale, float imperfectionScale = 0f)
    {
        if (_matCache != null && _matCache.TryGetValue(matName, out Material cached) && cached != null)
            return cached;

        string path = $"{MaterialsDir}/{matName}.mat";
        Material mat = AssetDatabase.LoadAssetAtPath<Material>(path);
        if (mat == null)
        {
            mat = new Material(_litShader) { name = matName };
            AssetDatabase.CreateAsset(mat, path);
        }
        else if (mat.shader != _litShader)
        {
            mat.shader = _litShader;
        }

        mat.enableInstancing = true;
        mat.SetColor("_BaseColor", baseColor);
        mat.SetFloat("_Smoothness", smoothness);
        mat.SetFloat("_Metallic", metallic);
        mat.SetTextureScale("_BaseMap", tiling);

        if (!string.IsNullOrEmpty(texBase))
        {
            Texture2D albedo = LoadTexture(texBase);
            if (albedo != null) mat.SetTexture("_BaseMap", albedo);

            Texture2D normal = LoadTexture(texBase + "_Normal");
            if (normal != null)
            {
                mat.SetTexture("_BumpMap", normal);
                mat.SetFloat("_BumpScale", bumpScale);
                mat.SetTextureScale("_BumpMap", tiling);
                mat.EnableKeyword("_NORMALMAP");
            }

            Texture2D msMap = AssetDatabase.LoadAssetAtPath<Texture2D>($"{TexturesDir}/{texBase}_MetallicSmoothness.png");
            if (msMap != null)
            {
                mat.SetTexture("_MetallicGlossMap", msMap);
                mat.SetTextureScale("_MetallicGlossMap", tiling);
                mat.EnableKeyword("_METALLICSPECGLOSSMAP");
                mat.SetFloat("_Smoothness", 0.94f);
            }

            Texture2D aoMap = AssetDatabase.LoadAssetAtPath<Texture2D>($"{TexturesDir}/{texBase}_AO.png");
            if (aoMap != null)
            {
                mat.SetTexture("_OcclusionMap", aoMap);
                mat.SetTextureScale("_OcclusionMap", tiling);
                mat.SetFloat("_OcclusionStrength", 0.72f);
                mat.EnableKeyword("_OCCLUSIONMAP");
            }
        }

        if (imperfectionScale > 0f)
        {
            Texture2D detAlb = AssetDatabase.LoadAssetAtPath<Texture2D>($"{TexturesDir}/Imperfection_Detail_Albedo.png");
            Texture2D detNrm = AssetDatabase.LoadAssetAtPath<Texture2D>($"{TexturesDir}/Imperfection_Detail_Normal.png");
            if (detAlb != null || detNrm != null)
            {
                if (detAlb != null) mat.SetTexture("_DetailAlbedoMap", detAlb);
                if (detNrm != null) mat.SetTexture("_DetailNormalMap", detNrm);
                mat.SetFloat("_DetailAlbedoMapScale", imperfectionScale * 0.65f);
                mat.SetFloat("_DetailNormalMapScale", imperfectionScale);
                mat.SetTextureScale("_DetailAlbedoMap", tiling * 2.5f);
                mat.EnableKeyword("_DETAIL_MULX2");
            }
        }

        EditorUtility.SetDirty(mat);
        if (_matCache != null) _matCache[matName] = mat;
        return mat;
    }

    static Material GetOrMakeWaterMat(string matName, Color tint)
    {
        string path = $"{MaterialsDir}/{matName}.mat";
        Material mat = AssetDatabase.LoadAssetAtPath<Material>(path);
        if (mat == null)
        {
            mat = new Material(_litShader) { name = matName };
            AssetDatabase.CreateAsset(mat, path);
        }
        mat.SetFloat("_Surface", 1f);
        mat.SetFloat("_Blend", 0f);
        mat.SetInt("_SrcBlend", (int)BlendMode.SrcAlpha);
        mat.SetInt("_DstBlend", (int)BlendMode.OneMinusSrcAlpha);
        mat.SetInt("_ZWrite", 0);
        mat.EnableKeyword("_SURFACE_TYPE_TRANSPARENT");
        mat.renderQueue = (int)RenderQueue.Transparent;
        mat.SetColor("_BaseColor", tint);
        mat.SetFloat("_Smoothness", 0.96f);
        mat.SetFloat("_Metallic", 0.06f);
        mat.SetFloat("_SpecularHighlights", 1f);
        mat.DisableKeyword("_SPECULARHIGHLIGHTS_OFF");
        mat.SetFloat("_EnvironmentReflections", 1f);
        mat.DisableKeyword("_ENVIRONMENTREFLECTIONS_OFF");
        Texture2D waterRipple = AssetDatabase.LoadAssetAtPath<Texture2D>($"{TexturesDir}/WaterRipple_Normal.png");
        if (waterRipple != null)
        {
            mat.SetTexture("_BumpMap", waterRipple);
            mat.SetFloat("_BumpScale", 0.14f);
            mat.SetTextureScale("_BumpMap", new Vector2(3.5f, 4.5f));
            mat.EnableKeyword("_NORMALMAP");
        }
        EditorUtility.SetDirty(mat);
        return mat;
    }

    static Material GetOrMakeInstancedMat(string matName, Color color, float smoothness)
    {
        string path = $"{MaterialsDir}/{matName}.mat";
        Material mat = AssetDatabase.LoadAssetAtPath<Material>(path);
        if (mat == null)
        {
            mat = new Material(_litShader) { name = matName };
            AssetDatabase.CreateAsset(mat, path);
        }
        else if (mat.shader != _litShader)
        {
            mat.shader = _litShader;
        }
        mat.enableInstancing = true;
        mat.SetColor("_BaseColor", color);
        mat.SetFloat("_Smoothness", smoothness);
        mat.SetFloat("_Metallic", 0f);
        mat.SetInt("_Cull", 0); // double-sided grass blades & petals
        EditorUtility.SetDirty(mat);
        return mat;
    }

    static Material GetOrMakeCutoutMat(string matName, string texBase, Color tint, float smoothness = 0.18f, float cutoff = 0.42f)
    {
        if (_matCache != null && _matCache.TryGetValue(matName, out Material cached) && cached != null)
            return cached;

        string path = $"{MaterialsDir}/{matName}.mat";
        Material mat = AssetDatabase.LoadAssetAtPath<Material>(path);
        if (mat == null)
        {
            mat = new Material(_litShader) { name = matName };
            AssetDatabase.CreateAsset(mat, path);
        }
        else if (mat.shader != _litShader)
        {
            mat.shader = _litShader;
        }

        mat.SetColor("_BaseColor", tint);
        mat.SetFloat("_Smoothness", smoothness);
        mat.SetFloat("_Metallic", 0f);
        mat.SetFloat("_Surface", 0f);
        mat.SetFloat("_AlphaClip", 1f);
        mat.SetFloat("_Cutoff", cutoff);
        mat.SetInt("_Cull", 0); // double-sided foliage cards
        mat.EnableKeyword("_ALPHATEST_ON");
        mat.SetOverrideTag("RenderType", "TransparentCutout");
        mat.renderQueue = (int)RenderQueue.AlphaTest;

        if (!string.IsNullOrEmpty(texBase))
        {
            Texture2D albedo = LoadTexture(texBase);
            if (albedo != null)
                mat.SetTexture("_BaseMap", albedo);

            Texture2D normal = LoadTexture(texBase + "_Normal");
            if (normal != null)
            {
                mat.SetTexture("_BumpMap", normal);
                mat.SetFloat("_BumpScale", 0.45f);
                mat.EnableKeyword("_NORMALMAP");
            }
        }

        EditorUtility.SetDirty(mat);
        if (_matCache != null) _matCache[matName] = mat;
        return mat;
    }

    static Material GetOrMakeParticleMat(string matName, string texName, Color color, bool additive)
    {
        if (_matCache != null && _matCache.TryGetValue(matName, out Material cached) && cached != null)
            return cached;

        Shader pShader = Shader.Find("Universal Render Pipeline/Particles/Unlit") ?? Shader.Find("Particles/Standard Unlit");
        string path = $"{MaterialsDir}/{matName}.mat";
        Material mat = AssetDatabase.LoadAssetAtPath<Material>(path);
        if (mat == null)
        {
            mat = new Material(pShader) { name = matName };
            AssetDatabase.CreateAsset(mat, path);
        }
        else if (pShader != null && mat.shader != pShader)
        {
            mat.shader = pShader;
        }

        mat.SetFloat("_Surface", 1f);
        mat.SetFloat("_Blend", additive ? 2f : 0f);
        mat.SetInt("_SrcBlend", (int)BlendMode.SrcAlpha);
        mat.SetInt("_DstBlend", (int)(additive ? BlendMode.One : BlendMode.OneMinusSrcAlpha));
        mat.SetInt("_ZWrite", 0);
        mat.SetInt("_Cull", 0);
        mat.EnableKeyword("_SURFACE_TYPE_TRANSPARENT");
        if (additive)
            mat.EnableKeyword("_BLENDMODE_ADD");
        else
            mat.DisableKeyword("_BLENDMODE_ADD");
        mat.SetOverrideTag("RenderType", "Transparent");
        mat.renderQueue = (int)RenderQueue.Transparent;

        if (mat.HasProperty("_BaseColor")) mat.SetColor("_BaseColor", color);
        if (mat.HasProperty("_Color")) mat.SetColor("_Color", color);

        if (!string.IsNullOrEmpty(texName))
        {
            Texture2D spriteTex = AssetDatabase.LoadAssetAtPath<Texture2D>($"{TexturesDir}/{texName}.png");
            if (spriteTex == null)
                spriteTex = LoadTexture(texName);
            if (spriteTex != null)
            {
                if (mat.HasProperty("_BaseMap")) mat.SetTexture("_BaseMap", spriteTex);
                if (mat.HasProperty("_MainTex")) mat.SetTexture("_MainTex", spriteTex);
            }
        }

        EditorUtility.SetDirty(mat);
        if (_matCache != null) _matCache[matName] = mat;
        return mat;
    }

    static Material GetOrMakeGlassMat(string matName, Color tint)
    {
        string path = $"{MaterialsDir}/{matName}.mat";
        Material mat = AssetDatabase.LoadAssetAtPath<Material>(path);
        if (mat == null)
        {
            mat = new Material(_litShader) { name = matName };
            AssetDatabase.CreateAsset(mat, path);
        }
        mat.SetFloat("_Surface", 1f); // Transparent
        mat.SetFloat("_Blend", 0f);   // Alpha
        mat.SetInt("_SrcBlend", (int)BlendMode.SrcAlpha);
        mat.SetInt("_DstBlend", (int)BlendMode.OneMinusSrcAlpha);
        mat.SetInt("_ZWrite", 0);
        mat.EnableKeyword("_SURFACE_TYPE_TRANSPARENT");
        mat.renderQueue = (int)RenderQueue.Transparent;
        mat.SetColor("_BaseColor", tint);
        mat.SetFloat("_Smoothness", 0.92f);
        mat.SetFloat("_Metallic", 0f);
        mat.SetFloat("_SpecularHighlights", 1f);
        mat.DisableKeyword("_SPECULARHIGHLIGHTS_OFF");
        mat.SetFloat("_EnvironmentReflections", 1f);
        mat.DisableKeyword("_ENVIRONMENTREFLECTIONS_OFF");
        EditorUtility.SetDirty(mat);
        return mat;
    }

    static Material GetOrMakeEmissiveMat(string matName, Color baseColor, Color emission)
    {
        Material mat = GetOrMakeMat(matName, null, baseColor, 0.25f, 0f, Vector2.one, 0f);
        mat.EnableKeyword("_EMISSION");
        mat.SetColor("_EmissionColor", emission);
        EditorUtility.SetDirty(mat);
        return mat;
    }

    static Material GetOrMakeSignMat(string matName, Texture2D signTex)
    {
        Material mat = GetOrMakeMat(matName, null, new Color(0.82f, 0.81f, 0.79f), 0.06f, 0f, Vector2.one, 0f);
        if (signTex != null)
        {
            mat.SetTexture("_BaseMap", signTex);
            mat.EnableKeyword("_EMISSION");
            mat.SetTexture("_EmissionMap", signTex);
            mat.SetColor("_EmissionColor", new Color(0.16f, 0.16f, 0.15f));
        }
        EditorUtility.SetDirty(mat);
        return mat;
    }

    static void ReimportNpotTexturesIfNeeded()
    {
        if (Directory.Exists(SignsDir))
        {
            foreach (string file in Directory.GetFiles(SignsDir, "*.png"))
            {
                string path = file.Replace('\\', '/');
                var tex = AssetDatabase.LoadAssetAtPath<Texture2D>(path);
                if (tex == null || tex.width != 1600 || tex.height != 1000)
                    AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
            }
        }
        if (Directory.Exists(TexturesDir))
        {
            foreach (string file in Directory.GetFiles(TexturesDir, "ArtCanvas_*.png"))
            {
                string path = file.Replace('\\', '/');
                var tex = AssetDatabase.LoadAssetAtPath<Texture2D>(path);
                if (tex == null || tex.width != 768 || tex.height != 1024)
                    AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
            }

            string[] botanicalFiles = { "LeafCluster_Albedo.png", "OrnamentalGrass_Albedo.png", "FallingLeaf_Albedo.png" };
            foreach (string fileName in botanicalFiles)
            {
                string path = $"{TexturesDir}/{fileName}";
                if (!File.Exists(path)) continue;
                var imp = AssetImporter.GetAtPath(path) as TextureImporter;
                if (imp == null || !imp.alphaIsTransparency || !imp.mipMapsPreserveCoverage
                    || imp.npotScale != TextureImporterNPOTScale.None || imp.wrapMode != TextureWrapMode.Clamp
                    || imp.maxTextureSize != 512)
                {
                    AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
                }
            }

            string[] fxFiles = { "DustMote_Sprite.png", "LightShaft_Sprite.png" };
            foreach (string fileName in fxFiles)
            {
                string path = $"{TexturesDir}/{fileName}";
                if (!File.Exists(path)) continue;
                var imp = AssetImporter.GetAtPath(path) as TextureImporter;
                if (imp == null || !imp.alphaIsTransparency || imp.wrapMode != TextureWrapMode.Clamp)
                    AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
            }

            string waterRipplePath = $"{TexturesDir}/WaterRipple_Normal.png";
            if (File.Exists(waterRipplePath))
            {
                var imp = AssetImporter.GetAtPath(waterRipplePath) as TextureImporter;
                if (imp == null || imp.textureType != TextureImporterType.NormalMap || imp.sRGBTexture)
                    AssetDatabase.ImportAsset(waterRipplePath, ImportAssetOptions.ForceUpdate);
            }

            foreach (string file in Directory.GetFiles(TexturesDir, "*_MetallicSmoothness.png"))
            {
                string path = file.Replace('\\', '/');
                var imp = AssetImporter.GetAtPath(path) as TextureImporter;
                if (imp == null || imp.sRGBTexture || imp.textureCompression != TextureImporterCompression.CompressedHQ
                    || imp.wrapMode != TextureWrapMode.Repeat)
                {
                    AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceUpdate);
                }
            }
        }
    }

    // -------------------------------------------------------------------------
    // Exterior Grounding (Gravel Apron, Curbs, Shrubs, Tufts & Boulders)
    // -------------------------------------------------------------------------

    static void BuildExteriorGrounding(Transform envRoot, Material matGravel, Material matCurb,
        Material matShrubLeaves, Material matGrassTuft, Material matBoulder)
    {
        Transform apronGroup = NewGroup("ExteriorGravelApron", envRoot);
        const float topY = -0.02f;
        const float slabH = 0.06f;
        float slabCY = topY - slabH * 0.5f;
        const float curbW = 0.14f;
        const float curbH = 0.06f;
        float curbCY = topY + curbH * 0.5f;

        void AddApron(string name, float x0, float x1, float z0, float z1)
        {
            var apron = CreateSolidBox(name, new Vector3((x0 + x1) * 0.5f, slabCY, (z0 + z1) * 0.5f),
                new Vector3(x1 - x0, slabH, z1 - z0), matGravel, apronGroup, false);
            apron.GetComponent<MeshRenderer>().scaleInLightmap = 0.30f;
        }

        void AddCurb(string name, float x0, float x1, float z0, float z1)
        {
            CreateSolidBox(name, new Vector3((x0 + x1) * 0.5f, curbCY, (z0 + z1) * 0.5f),
                new Vector3(x1 - x0, curbH, z1 - z0), matCurb, apronGroup, false);
        }

        // 1.4m-wide crushed gravel strips hugging the exterior walls of W0, T1, T2, T4, T3
        AddApron("Apron_South_W0",   -6.14f,   6.14f, -15.14f, -13.74f);
        AddApron("Apron_West_W0",    -6.14f,  -4.74f, -13.74f,  -7.64f);
        AddApron("Apron_East_W0",     4.74f,   6.14f, -13.74f,  -7.64f);
        AddApron("Apron_South_T1",  -13.14f,  -4.74f,  -7.64f,  -6.24f);
        AddApron("Apron_South_T4",    4.74f,  13.14f,  -7.64f,  -6.24f);
        AddApron("Apron_West_Wing", -13.14f, -11.74f,  -6.24f,  12.64f);
        AddApron("Apron_East_Wing",  11.74f,  13.14f,  -6.24f,  12.64f);
        AddApron("Apron_North_All", -11.74f,  11.74f,  11.24f,  12.64f);
        AddApron("Apron_CorrW_Gap", -11.74f,  -9.04f,   2.24f,   2.76f);
        AddApron("Apron_CorrE_Gap",   9.04f,  11.74f,   2.24f,   2.76f);

        // Crisp low travertine perimeter curb framing the gravel apron
        AddCurb("Curb_South_W0",   -6.14f,   6.14f, -15.14f, -15.14f + curbW);
        AddCurb("Curb_West_W0",    -6.14f,  -6.14f + curbW, -15.00f,  -7.64f);
        AddCurb("Curb_East_W0",     6.14f - curbW,   6.14f, -15.00f,  -7.64f);
        AddCurb("Curb_South_T1",  -13.14f,  -6.14f,  -7.64f,  -7.64f + curbW);
        AddCurb("Curb_South_T4",    6.14f,  13.14f,  -7.64f,  -7.64f + curbW);
        AddCurb("Curb_West_Wing", -13.14f, -13.14f + curbW,  -7.50f,  12.64f);
        AddCurb("Curb_East_Wing",  13.14f - curbW,  13.14f,  -7.50f,  12.64f);
        AddCurb("Curb_North_All", -13.00f,  13.00f,  12.64f - curbW,  12.64f);

        // Organic plantings & boulders (gracefully skipped if OBJ assets aren't generated yet)
        Transform floraGroup = NewGroup("ExteriorFlora", envRoot);
        bool hasShrub = ModelExists("GardenShrub");
        bool hasTuft = ModelExists("MeadowTuft");
        bool hasBoulder = ModelExists("GardenBoulder");

        if (!hasShrub && !hasTuft && !hasBoulder)
        {
            Debug.LogWarning("[StudySceneBuilder] GardenShrub/MeadowTuft/GardenBoulder OBJ assets not found yet — skipping flora clusters.");
            return;
        }

        if (hasShrub)
        {
            (Vector3 pos, float scale, float yaw)[] shrubs =
            {
                // Outside W0 South window
                (new Vector3(-3.6f, topY, -14.7f), 0.95f, 22f),
                (new Vector3( 3.4f, topY, -14.8f), 1.05f, 148f),
                // Outside T1 & T4 South windows
                (new Vector3(-9.6f, topY, -7.25f), 0.85f, 65f),
                (new Vector3(-5.6f, topY, -7.30f), 0.92f, 210f),
                (new Vector3( 5.8f, topY, -7.25f), 0.88f, 34f),
                (new Vector3( 9.5f, topY, -7.30f), 1.02f, 185f),
                // Outside T2 & T3 North windows
                (new Vector3(-10.2f, topY, 12.35f), 1.05f, 112f),
                (new Vector3( -5.2f, topY, 12.40f), 0.90f, 290f),
                (new Vector3(  5.4f, topY, 12.30f), 0.96f, 48f),
                (new Vector3( 10.1f, topY, 12.35f), 1.12f, 174f),
                // Outside T3 East window
                (new Vector3(12.65f, topY, 4.9f), 0.95f, 82f),
                (new Vector3(12.70f, topY, 9.2f), 1.08f, 240f),
                // Courtyard planter corners (sitting inside/on planter soil at y = 0.43f)
                (new Vector3(-2.15f, 0.43f, -4.95f), 0.48f, 15f),
                (new Vector3( 2.15f, 0.43f, -4.95f), 0.45f, 130f),
                (new Vector3(-2.15f, 0.43f,  4.55f), 0.46f, 210f),
                (new Vector3( 2.15f, 0.43f,  4.55f), 0.50f, 300f),
            };
            for (int i = 0; i < shrubs.Length; i++)
                PlaceStaticGardenProp($"GardenShrub_{i + 1:00}", "GardenShrub", shrubs[i].pos, shrubs[i].scale, shrubs[i].yaw, matShrubLeaves, floraGroup);
        }

        if (hasTuft)
        {
            (Vector3 pos, float scale, float yaw)[] tufts =
            {
                // Courtyard pool corners & planters
                (new Vector3(-1.48f, 0.0f, -2.30f), 0.58f, 18f),
                (new Vector3( 1.48f, 0.0f, -2.30f), 0.54f, 112f),
                (new Vector3(-1.48f, 0.0f,  1.30f), 0.56f, 205f),
                (new Vector3( 1.48f, 0.0f,  1.30f), 0.60f, 315f),
                (new Vector3(-2.90f, 0.43f, -4.25f), 0.42f, 44f),
                (new Vector3( 2.90f, 0.43f, -4.25f), 0.44f, 165f),
                // North courtyard meadow edge
                (new Vector3(-2.8f, topY, 12.15f), 1.00f, 30f),
                (new Vector3( 0.2f, topY, 12.35f), 1.15f, 95f),
                (new Vector3( 2.7f, topY, 12.10f), 0.92f, 180f),
                // Outside W0, T1, T4, T2, T3 windows
                (new Vector3(-1.8f, topY, -14.85f), 1.05f, 70f),
                (new Vector3( 1.9f, topY, -14.95f), 0.95f, 220f),
                (new Vector3(-7.6f, topY,  -7.45f), 0.90f, 140f),
                (new Vector3( 7.6f, topY,  -7.45f), 0.95f, 25f),
                (new Vector3(-7.8f, topY,  12.45f), 1.10f, 60f),
                (new Vector3( 7.8f, topY,  12.45f), 1.08f, 255f),
                (new Vector3(12.85f, topY,  7.1f),  1.02f, 118f),
                (new Vector3(14.20f, -0.05f, 6.2f), 1.25f, 200f),
                (new Vector3(14.00f, -0.05f, 8.4f), 1.18f, 320f),
            };
            for (int i = 0; i < tufts.Length; i++)
                PlaceStaticGardenProp($"MeadowTuft_{i + 1:00}", "MeadowTuft", tufts[i].pos, tufts[i].scale, tufts[i].yaw, matGrassTuft, floraGroup);
        }

        if (hasBoulder)
        {
            (Vector3 pos, float scale, float yaw)[] boulders =
            {
                (new Vector3(-1.55f, 0.0f, -2.10f), 0.42f, 28f),
                (new Vector3( 1.56f, 0.0f,  1.15f), 0.38f, 145f),
                (new Vector3(-2.6f, topY, -14.65f), 0.85f, 60f),
                (new Vector3( 2.8f, topY, -14.60f), 0.72f, 195f),
                (new Vector3(-8.4f, topY,  -7.35f), 0.68f, 110f),
                (new Vector3( 8.2f, topY,  -7.38f), 0.74f, 250f),
                (new Vector3(-6.4f, topY,  12.35f), 0.90f, 35f),
                (new Vector3( 6.5f, topY,  12.38f), 0.82f, 160f),
                (new Vector3(12.60f, topY,  5.85f), 0.78f, 92f),
                (new Vector3(12.75f, topY,  8.35f), 0.66f, 285f),
            };
            for (int i = 0; i < boulders.Length; i++)
                PlaceStaticGardenProp($"GardenBoulder_{i + 1:00}", "GardenBoulder", boulders[i].pos, boulders[i].scale, boulders[i].yaw, matBoulder, floraGroup);
        }
    }

    static void PlaceStaticGardenProp(string goName, string objName, Vector3 pos, float scale, float yaw, Material mat, Transform parent)
    {
        GameObject prefab = AssetDatabase.LoadAssetAtPath<GameObject>($"{ModelsDir}/{objName}.obj");
        if (prefab == null) return;
        GameObject inst = Object.Instantiate(prefab, parent);
        inst.name = goName;
        inst.transform.localPosition = pos;
        inst.transform.localRotation = Quaternion.Euler(0f, yaw, 0f);
        inst.transform.localScale = Vector3.one * scale;
        foreach (MeshRenderer r in inst.GetComponentsInChildren<MeshRenderer>(true))
        {
            r.sharedMaterial = mat;
            r.shadowCastingMode = ShadowCastingMode.On;
            r.receiveShadows = true;
        }
        PlaceFlushOnSurface(inst, pos.y);
    }

    // -------------------------------------------------------------------------
    // Atmospheric Particles & Sunbeam Shafts
    // -------------------------------------------------------------------------

    static void BuildAtmosphereFX(Transform envRoot)
    {
        Transform fxRoot = NewGroup("AtmosphereFX", envRoot);

        Material dustMat = GetOrMakeParticleMat("Mat_FX_DustMote", "DustMote_Sprite", new Color(1.0f, 0.92f, 0.72f, 0.36f), additive: true);
        Material pollenMat = GetOrMakeParticleMat("Mat_FX_Pollen", "DustMote_Sprite", new Color(1.0f, 0.94f, 0.76f, 0.32f), additive: true);
        Material leafMat = GetOrMakeParticleMat("Mat_FX_FallingLeaf", "FallingLeaf_Albedo", new Color(1.0f, 0.96f, 0.90f, 0.92f), additive: false);
        Material shaftMat = GetOrMakeParticleMat("Mat_FX_Sunbeam", "LightShaft_Sprite", new Color(1.0f, 0.91f, 0.73f, 0.048f), additive: true);

        (string suffix, Vector3 center)[] rooms =
        {
            ("W0", new Vector3( 0.0f, 1.95f, -10.0f)),
            ("T1", new Vector3(-7.5f, 1.95f,  -2.0f)),
            ("T2", new Vector3(-7.5f, 1.95f,   7.0f)),
            ("T3", new Vector3( 7.5f, 1.95f,   7.0f)),
            ("T4", new Vector3( 7.5f, 1.95f,  -2.0f)),
        };

        // Sunlit interior dust motes under each room's skylight pool
        for (int i = 0; i < rooms.Length; i++)
        {
            CreateDustMoteSystem($"FX_DustMotes_{rooms[i].suffix}", rooms[i].center, new Vector3(2.8f, 2.2f, 2.2f), 45, dustMat, fxRoot);
        }

        // Courtyard floating golden pollen
        CreateCourtyardPollenSystem("FX_CourtyardPollen", new Vector3(0f, 2.0f, 1.8f), new Vector3(6.2f, 3.0f, 14.0f), 75, pollenMat, fxRoot);

        // Graceful falling leaves drifting beneath the cedar pergola
        CreateFallingLeavesSystem("FX_CourtyardLeaves", new Vector3(0f, 3.35f, 1.5f), new Vector3(5.6f, 0.25f, 12.0f), 14, leafMat, fxRoot);

        // Subtle volumetric sunbeam shafts aligned to the directional sun
        Transform beamsGroup = NewGroup("FX_Sunbeams", fxRoot);
        Vector3 sunRayDir = Quaternion.Euler(46f, -36f, 0f) * Vector3.forward;
        for (int i = 0; i < rooms.Length; i++)
        {
            Vector3 skylightOrigin = new Vector3(rooms[i].center.x, WallH + 0.12f, rooms[i].center.z);
            CreateSunbeamShaft($"Sunbeam_{rooms[i].suffix}", skylightOrigin, sunRayDir, 2.35f, 4.1f, shaftMat, beamsGroup);
        }
        CreateSunbeamShaft("Sunbeam_Courtyard_S", new Vector3(0.2f, WallH - 0.05f, -2.2f), sunRayDir, 3.6f, 4.6f, shaftMat, beamsGroup);
        CreateSunbeamShaft("Sunbeam_Courtyard_N", new Vector3(-0.3f, WallH - 0.05f, 3.4f), sunRayDir, 3.6f, 4.6f, shaftMat, beamsGroup);
    }

    static void CreateDustMoteSystem(string name, Vector3 pos, Vector3 boxSize, int maxParticles, Material mat, Transform parent)
    {
        GameObject go = new GameObject(name);
        go.transform.SetParent(parent, false);
        go.transform.position = pos;

        var ps = go.AddComponent<ParticleSystem>();
        var main = ps.main;
        main.maxParticles = maxParticles;
        main.startSize = new ParticleSystem.MinMaxCurve(0.012f, 0.028f);
        main.startLifetime = new ParticleSystem.MinMaxCurve(7f, 12f);
        main.startSpeed = new ParticleSystem.MinMaxCurve(0.02f, 0.05f);
        main.startColor = Color.white;
        main.simulationSpace = ParticleSystemSimulationSpace.World;
        main.prewarm = true;
        main.loop = true;

        var emission = ps.emission;
        emission.rateOverTime = maxParticles / 9f;

        var shape = ps.shape;
        shape.shapeType = ParticleSystemShapeType.Box;
        shape.scale = boxSize;

        var noise = ps.noise;
        noise.enabled = true;
        noise.strength = 0.08f;
        noise.frequency = 0.35f;
        noise.scrollSpeed = 0.12f;

        var col = ps.colorOverLifetime;
        col.enabled = true;
        Gradient grad = new Gradient();
        grad.SetKeys(
            new[] { new GradientColorKey(Color.white, 0f), new GradientColorKey(Color.white, 1f) },
            new[] { new GradientAlphaKey(0f, 0f), new GradientAlphaKey(1f, 0.25f), new GradientAlphaKey(1f, 0.75f), new GradientAlphaKey(0f, 1f) });
        col.color = grad;

        var psr = go.GetComponent<ParticleSystemRenderer>();
        psr.sharedMaterial = mat;
        psr.shadowCastingMode = ShadowCastingMode.Off;
        psr.receiveShadows = false;
    }

    static void CreateCourtyardPollenSystem(string name, Vector3 pos, Vector3 boxSize, int maxParticles, Material mat, Transform parent)
    {
        GameObject go = new GameObject(name);
        go.transform.SetParent(parent, false);
        go.transform.position = pos;

        var ps = go.AddComponent<ParticleSystem>();
        var main = ps.main;
        main.maxParticles = maxParticles;
        main.startSize = new ParticleSystem.MinMaxCurve(0.014f, 0.032f);
        main.startLifetime = new ParticleSystem.MinMaxCurve(8f, 14f);
        main.startSpeed = 0f;
        main.startColor = Color.white;
        main.simulationSpace = ParticleSystemSimulationSpace.World;
        main.prewarm = true;
        main.loop = true;

        var emission = ps.emission;
        emission.rateOverTime = maxParticles / 10f;

        var shape = ps.shape;
        shape.shapeType = ParticleSystemShapeType.Box;
        shape.scale = boxSize;

        var vel = ps.velocityOverLifetime;
        vel.enabled = true;
        vel.space = ParticleSystemSimulationSpace.World;
        vel.x = new ParticleSystem.MinMaxCurve(0.08f, 0.16f);
        vel.y = new ParticleSystem.MinMaxCurve(-0.04f, 0.0f);
        vel.z = new ParticleSystem.MinMaxCurve(0.04f, 0.12f);

        var noise = ps.noise;
        noise.enabled = true;
        noise.strength = 0.10f;
        noise.frequency = 0.25f;
        noise.scrollSpeed = 0.15f;

        var col = ps.colorOverLifetime;
        col.enabled = true;
        Gradient grad = new Gradient();
        grad.SetKeys(
            new[] { new GradientColorKey(Color.white, 0f), new GradientColorKey(Color.white, 1f) },
            new[] { new GradientAlphaKey(0f, 0f), new GradientAlphaKey(1f, 0.2f), new GradientAlphaKey(1f, 0.8f), new GradientAlphaKey(0f, 1f) });
        col.color = grad;

        var psr = go.GetComponent<ParticleSystemRenderer>();
        psr.sharedMaterial = mat;
        psr.shadowCastingMode = ShadowCastingMode.Off;
        psr.receiveShadows = false;
    }

    static void CreateFallingLeavesSystem(string name, Vector3 pos, Vector3 boxSize, int maxParticles, Material mat, Transform parent)
    {
        GameObject go = new GameObject(name);
        go.transform.SetParent(parent, false);
        go.transform.position = pos;

        var ps = go.AddComponent<ParticleSystem>();
        var main = ps.main;
        main.maxParticles = maxParticles;
        main.startSize = new ParticleSystem.MinMaxCurve(0.09f, 0.14f);
        main.startLifetime = new ParticleSystem.MinMaxCurve(9f, 14f);
        main.startSpeed = new ParticleSystem.MinMaxCurve(0.04f, 0.09f);
        main.startRotation = new ParticleSystem.MinMaxCurve(0f, Mathf.PI * 2f);
        main.startColor = Color.white;
        main.simulationSpace = ParticleSystemSimulationSpace.World;
        main.prewarm = true;
        main.loop = true;

        var emission = ps.emission;
        emission.rateOverTime = maxParticles / 11f;

        var shape = ps.shape;
        shape.shapeType = ParticleSystemShapeType.Box;
        shape.scale = boxSize;

        var vel = ps.velocityOverLifetime;
        vel.enabled = true;
        vel.space = ParticleSystemSimulationSpace.World;
        vel.x = new ParticleSystem.MinMaxCurve(0.04f, 0.12f);
        vel.y = new ParticleSystem.MinMaxCurve(-0.28f, -0.20f);
        vel.z = new ParticleSystem.MinMaxCurve(0.02f, 0.10f);

        var rot = ps.rotationOverLifetime;
        rot.enabled = true;
        rot.z = new ParticleSystem.MinMaxCurve(-0.85f, 0.85f);

        var noise = ps.noise;
        noise.enabled = true;
        noise.strength = 0.28f;
        noise.frequency = 0.40f;
        noise.scrollSpeed = 0.18f;

        var col = ps.colorOverLifetime;
        col.enabled = true;
        Gradient grad = new Gradient();
        grad.SetKeys(
            new[] { new GradientColorKey(Color.white, 0f), new GradientColorKey(Color.white, 1f) },
            new[] { new GradientAlphaKey(0f, 0f), new GradientAlphaKey(1f, 0.12f), new GradientAlphaKey(1f, 0.80f), new GradientAlphaKey(0f, 1f) });
        col.color = grad;

        var psr = go.GetComponent<ParticleSystemRenderer>();
        psr.renderMode = ParticleSystemRenderMode.Billboard;
        psr.sharedMaterial = mat;
        psr.shadowCastingMode = ShadowCastingMode.Off;
        psr.receiveShadows = false;
    }

    static void CreateSunbeamShaft(string name, Vector3 topOrigin, Vector3 sunRayDir, float width, float length, Material mat, Transform parent)
    {
        Vector3 dir = sunRayDir.normalized;
        GameObject root = new GameObject(name);
        root.layer = IgnoreRaycastLayer;
        root.transform.SetParent(parent, false);
        root.transform.position = topOrigin + dir * (length * 0.5f);
        // Align quad local -Y along sunRayDir so top of shaft starts at skylight opening
        root.transform.rotation = Quaternion.FromToRotation(Vector3.down, dir);

        for (int p = 0; p < 2; p++)
        {
            GameObject quad = GameObject.CreatePrimitive(PrimitiveType.Quad);
            quad.name = p == 0 ? "Plane_A" : "Plane_B";
            quad.layer = IgnoreRaycastLayer;
            quad.transform.SetParent(root.transform, false);
            quad.transform.localPosition = Vector3.zero;
            quad.transform.localRotation = Quaternion.Euler(0f, p * 90f, 0f);
            quad.transform.localScale = new Vector3(width, length, 1f);
            Collider c = quad.GetComponent<Collider>();
            if (c != null) Object.DestroyImmediate(c);
            MeshRenderer r = quad.GetComponent<MeshRenderer>();
            r.sharedMaterial = mat;
            r.shadowCastingMode = ShadowCastingMode.Off;
            r.receiveShadows = false;
        }
    }

    static Texture2D LoadTexture(string baseName)
    {
        return AssetDatabase.LoadAssetAtPath<Texture2D>($"{TexturesDir}/{baseName}.png")
               ?? AssetDatabase.LoadAssetAtPath<Texture2D>($"{TexturesDir}/{baseName}_Albedo.png");
    }

    // -------------------------------------------------------------------------
    // Geometry & Utility Helpers
    // -------------------------------------------------------------------------

    static Transform NewGroup(string name, Transform parent = null)
    {
        GameObject go = new GameObject(name);
        if (parent != null)
            go.transform.SetParent(parent, false);
        return go.transform;
    }

    static GameObject CreateBeveledWorldBox(string name, Vector3 center, Vector3 size, Material mat, Transform parent, bool addCollider, float bevel = 0.01f, float uvScale = 1.0f)
    {
        // Procedural chamfered box with true world-space UV mapping (zero texture stretching on trim/coping/archways)
        float b = Mathf.Min(bevel, Mathf.Min(size.x, Mathf.Min(size.y, size.z)) * 0.30f);
        GameObject go = new GameObject(name);
        go.transform.SetParent(parent, false);
        go.transform.position = center;
        Mesh mesh = BuildBeveledBoxMesh(size, b, uvScale);
        mesh.name = name + "_Beveled";
        go.AddComponent<MeshFilter>().sharedMesh = mesh;
        go.AddComponent<MeshRenderer>().sharedMaterial = mat;
        if (addCollider)
        {
            var bc = go.AddComponent<BoxCollider>();
            bc.size = size;
        }
        GameObjectUtility.SetStaticEditorFlags(go, StaticEditorFlags.ContributeGI | StaticEditorFlags.BatchingStatic);
        return go;
    }

    static Mesh BuildBeveledBoxMesh(Vector3 size, float b, float uvScale)
    {
        float hx = size.x * 0.5f, hy = size.y * 0.5f, hz = size.z * 0.5f;
        float ix = hx - b, iy = hy - b, iz = hz - b;
        var verts = new List<Vector3>(144);
        var uvs = new List<Vector2>(144);
        var tris = new List<int>(216);

        void AddQuad(Vector3 a, Vector3 bPt, Vector3 c, Vector3 d, Vector3 nrm)
        {
            int s = verts.Count;
            verts.Add(a); verts.Add(bPt); verts.Add(c); verts.Add(d);
            Vector3 absN = new Vector3(Mathf.Abs(nrm.x), Mathf.Abs(nrm.y), Mathf.Abs(nrm.z));
            for (int i = 0; i < 4; i++)
            {
                Vector3 p = verts[s + i];
                if (absN.y >= absN.x && absN.y >= absN.z) uvs.Add(new Vector2(p.x, p.z) * uvScale);
                else if (absN.x >= absN.z) uvs.Add(new Vector2(p.z, p.y) * uvScale);
                else uvs.Add(new Vector2(p.x, p.y) * uvScale);
            }
            tris.Add(s); tris.Add(s + 1); tris.Add(s + 2);
            tris.Add(s); tris.Add(s + 2); tris.Add(s + 3);
        }

        // 6 main inset faces
        AddQuad(new Vector3(-ix, -iy,  hz), new Vector3( ix, -iy,  hz), new Vector3( ix,  iy,  hz), new Vector3(-ix,  iy,  hz), Vector3.forward);
        AddQuad(new Vector3( ix, -iy, -hz), new Vector3(-ix, -iy, -hz), new Vector3(-ix,  iy, -hz), new Vector3( ix,  iy, -hz), Vector3.back);
        AddQuad(new Vector3( hx, -iy,  iz), new Vector3( hx, -iy, -iz), new Vector3( hx,  iy, -iz), new Vector3( hx,  iy,  iz), Vector3.right);
        AddQuad(new Vector3(-hx, -iy, -iz), new Vector3(-hx, -iy,  iz), new Vector3(-hx,  iy,  iz), new Vector3(-hx,  iy, -iz), Vector3.left);
        AddQuad(new Vector3(-ix,  hy,  iz), new Vector3( ix,  hy,  iz), new Vector3( ix,  hy, -iz), new Vector3(-ix,  hy, -iz), Vector3.up);
        AddQuad(new Vector3(-ix, -hy, -iz), new Vector3( ix, -hy, -iz), new Vector3( ix, -hy,  iz), new Vector3(-ix, -hy,  iz), Vector3.down);

        // 12 chamfered edges
        AddQuad(new Vector3(-ix,  iy,  hz), new Vector3( ix,  iy,  hz), new Vector3( ix,  hy,  iz), new Vector3(-ix,  hy,  iz), new Vector3(0, 1, 1).normalized);
        AddQuad(new Vector3( ix,  iy, -hz), new Vector3(-ix,  iy, -hz), new Vector3(-ix,  hy, -iz), new Vector3( ix,  hy, -iz), new Vector3(0, 1, -1).normalized);
        AddQuad(new Vector3( hx,  iy,  iz), new Vector3( hx,  iy, -iz), new Vector3( ix,  hy, -iz), new Vector3( ix,  hy,  iz), new Vector3(1, 1, 0).normalized);
        AddQuad(new Vector3(-hx,  iy, -iz), new Vector3(-hx,  iy,  iz), new Vector3(-ix,  hy,  iz), new Vector3(-ix,  hy, -iz), new Vector3(-1, 1, 0).normalized);

        AddQuad(new Vector3( ix, -iy,  hz), new Vector3(-ix, -iy,  hz), new Vector3(-ix, -hy,  iz), new Vector3( ix, -hy,  iz), new Vector3(0, -1, 1).normalized);
        AddQuad(new Vector3(-ix, -iy, -hz), new Vector3( ix, -iy, -hz), new Vector3( ix, -hy, -iz), new Vector3(-ix, -hy, -iz), new Vector3(0, -1, -1).normalized);
        AddQuad(new Vector3( hx, -iy, -iz), new Vector3( hx, -iy,  iz), new Vector3( ix, -hy,  iz), new Vector3( ix, -hy, -iz), new Vector3(1, -1, 0).normalized);
        AddQuad(new Vector3(-hx, -iy,  iz), new Vector3(-hx, -iy, -iz), new Vector3(-ix, -hy, -iz), new Vector3(-ix, -hy,  iz), new Vector3(-1, -1, 0).normalized);

        AddQuad(new Vector3( ix, -iy,  hz), new Vector3( hx, -iy,  iz), new Vector3( hx,  iy,  iz), new Vector3( ix,  iy,  hz), new Vector3(1, 0, 1).normalized);
        AddQuad(new Vector3(-hx, -iy,  iz), new Vector3(-ix, -iy,  hz), new Vector3(-ix,  iy,  hz), new Vector3(-hx,  iy,  iz), new Vector3(-1, 0, 1).normalized);
        AddQuad(new Vector3( hx, -iy, -iz), new Vector3( ix, -iy, -hz), new Vector3( ix,  iy, -hz), new Vector3( hx,  iy, -iz), new Vector3(1, 0, -1).normalized);
        AddQuad(new Vector3(-ix, -iy, -hz), new Vector3(-hx, -iy, -iz), new Vector3(-hx,  iy, -iz), new Vector3(-ix,  iy, -hz), new Vector3(-1, 0, -1).normalized);

        // 8 watertight corner triangles
        void AddTri(Vector3 a, Vector3 bPt, Vector3 c, Vector3 nrm)
        {
            int s = verts.Count;
            verts.Add(a); verts.Add(bPt); verts.Add(c);
            uvs.Add(new Vector2(a.x, a.z) * uvScale);
            uvs.Add(new Vector2(bPt.x, bPt.z) * uvScale);
            uvs.Add(new Vector2(c.x, c.z) * uvScale);
            tris.Add(s); tris.Add(s + 1); tris.Add(s + 2);
        }
        foreach (float sx in new[] { -1f, 1f })
        foreach (float sy in new[] { -1f, 1f })
        foreach (float sz in new[] { -1f, 1f })
        {
            Vector3 pX = new Vector3(sx * hx, sy * iy, sz * iz);
            Vector3 pY = new Vector3(sx * ix, sy * hy, sz * iz);
            Vector3 pZ = new Vector3(sx * ix, sy * iy, sz * hz);
            Vector3 outDir = new Vector3(sx, sy, sz).normalized;
            Vector3 cross = Vector3.Cross(pY - pX, pZ - pX);
            if (Vector3.Dot(cross, outDir) >= 0f) AddTri(pX, pY, pZ, outDir);
            else AddTri(pX, pZ, pY, outDir);
        }

        var m = new Mesh();
        m.SetVertices(verts);
        m.SetUVs(0, uvs);
        m.SetTriangles(tris, 0);
        m.RecalculateNormals();
        m.RecalculateTangents();
        m.RecalculateBounds();
        Unwrapping.GenerateSecondaryUVSet(m);
        return m;
    }

    static GameObject CreateSolidBox(string name, Vector3 center, Vector3 size, Material mat, Transform parent, bool addCollider)
    {
        GameObject go = GameObject.CreatePrimitive(PrimitiveType.Cube);
        go.name = name;
        go.transform.SetParent(parent, false);
        go.transform.position = center;
        go.transform.localScale = size;
        var mr = go.GetComponent<MeshRenderer>();
        mr.sharedMaterial = mat;
        if (!addCollider)
        {
            Collider c = go.GetComponent<Collider>();
            if (c != null) Object.DestroyImmediate(c);
        }
        GameObjectUtility.SetStaticEditorFlags(go, StaticEditorFlags.ContributeGI | StaticEditorFlags.BatchingStatic);
        return go;
    }

    static GameObject CreateLocalBox(string name, Vector3 localCenter, Vector3 size, Material mat, Transform parent, bool addCollider)
    {
        GameObject go = GameObject.CreatePrimitive(PrimitiveType.Cube);
        go.name = name;
        go.transform.SetParent(parent, false);
        go.transform.localPosition = localCenter;
        go.transform.localScale = size;
        var mr = go.GetComponent<MeshRenderer>();
        mr.sharedMaterial = mat;
        if (!addCollider)
        {
            Collider c = go.GetComponent<Collider>();
            if (c != null) Object.DestroyImmediate(c);
        }
        GameObjectUtility.SetStaticEditorFlags(go, StaticEditorFlags.ContributeGI | StaticEditorFlags.BatchingStatic);
        return go;
    }

    static Bounds ComputeWorldBounds(GameObject go)
    {
        bool hasAny = false;
        Bounds total = new Bounds();
        foreach (MeshFilter mf in go.GetComponentsInChildren<MeshFilter>(true))
        {
            Mesh m = mf.sharedMesh;
            if (m == null) continue;
            Bounds mb = m.bounds;
            Matrix4x4 ltw = mf.transform.localToWorldMatrix;
            Vector3 c = mb.center;
            Vector3 e = mb.extents;
            for (int sx = -1; sx <= 1; sx += 2)
                for (int sy = -1; sy <= 1; sy += 2)
                    for (int sz = -1; sz <= 1; sz += 2)
                    {
                        Vector3 wp = ltw.MultiplyPoint3x4(c + new Vector3(sx * e.x, sy * e.y, sz * e.z));
                        if (!hasAny) { total = new Bounds(wp, Vector3.zero); hasAny = true; }
                        else total.Encapsulate(wp);
                    }
        }
        if (!hasAny) return new Bounds(go.transform.position, Vector3.zero);
        return total;
    }

    static Bounds ComputeLocalBounds(GameObject go) => ComputeBoundsRelativeTo(go, go.transform);

    static Bounds ComputeBoundsRelativeTo(GameObject go, Transform targetSpace)
    {
        bool hasAny = false;
        Bounds total = new Bounds();
        Matrix4x4 wtl = targetSpace.worldToLocalMatrix;
        foreach (MeshFilter mf in go.GetComponentsInChildren<MeshFilter>(true))
        {
            Mesh m = mf.sharedMesh;
            if (m == null) continue;
            Bounds mb = m.bounds;
            Matrix4x4 mMat = wtl * mf.transform.localToWorldMatrix;
            Vector3 c = mb.center;
            Vector3 e = mb.extents;
            for (int sx = -1; sx <= 1; sx += 2)
                for (int sy = -1; sy <= 1; sy += 2)
                    for (int sz = -1; sz <= 1; sz += 2)
                    {
                        Vector3 lp = mMat.MultiplyPoint3x4(c + new Vector3(sx * e.x, sy * e.y, sz * e.z));
                        if (!hasAny) { total = new Bounds(lp, Vector3.zero); hasAny = true; }
                        else total.Encapsulate(lp);
                    }
        }
        return total;
    }

    static float GetTopY(GameObject go) => ComputeWorldBounds(go).max.y;

    static void PlaceFlushOnSurface(GameObject go, float surfaceY)
    {
        Bounds wb = ComputeWorldBounds(go);
        Vector3 p = go.transform.position;
        p.y += surfaceY - wb.min.y;
        go.transform.position = p;
    }

    static void EnsureFolder(string path)
    {
        path = path.Replace('\\', '/');
        if (AssetDatabase.IsValidFolder(path)) return;
        string parent = Path.GetDirectoryName(path).Replace('\\', '/');
        EnsureFolder(parent);
        AssetDatabase.CreateFolder(parent, Path.GetFileName(path));
    }

    static void AddSceneToBuildSettings(string scenePath)
    {
        var scenes = EditorBuildSettings.scenes.Where(s => s.path != scenePath).ToList();
        scenes.Insert(0, new EditorBuildSettingsScene(scenePath, true));
        EditorBuildSettings.scenes = scenes.ToArray();
    }

    static Type FindType(string fullName)
    {
        return AppDomain.CurrentDomain.GetAssemblies()
            .Select(a => a.GetType(fullName, false))
            .FirstOrDefault(t => t != null);
    }

    static void SetFloatProp(SerializedObject so, string path, float val)
    {
        var p = so.FindProperty(path);
        if (p != null) p.floatValue = val;
    }

    static void SetIntProp(SerializedObject so, string path, int val)
    {
        var p = so.FindProperty(path);
        if (p != null) p.intValue = val;
    }

    static void SetBoolProp(SerializedObject so, string path, bool val)
    {
        var p = so.FindProperty(path);
        if (p != null) p.boolValue = val;
    }

    static void SetVolFloat(SerializedObject so, string fieldName, float val)
    {
        var os = so.FindProperty(fieldName + ".m_OverrideState");
        var vp = so.FindProperty(fieldName + ".m_Value");
        if (os != null) os.boolValue = true;
        if (vp != null) vp.floatValue = val;
    }

    static void SetVolInt(SerializedObject so, string fieldName, int val)
    {
        var os = so.FindProperty(fieldName + ".m_OverrideState");
        var vp = so.FindProperty(fieldName + ".m_Value");
        if (os != null) os.boolValue = true;
        if (vp != null) vp.intValue = val;
    }

    static void SetVolBool(SerializedObject so, string fieldName, bool val)
    {
        var os = so.FindProperty(fieldName + ".m_OverrideState");
        var vp = so.FindProperty(fieldName + ".m_Value");
        if (os != null) os.boolValue = true;
        if (vp != null) vp.boolValue = val;
    }

    static void SetObjProp(SerializedObject so, string path, Object val)
    {
        var p = so.FindProperty(path);
        if (p != null) p.objectReferenceValue = val;
    }
}
