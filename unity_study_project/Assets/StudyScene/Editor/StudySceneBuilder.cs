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
/// Builds and maintains the realistic 5-room + sunlit courtyard pavilion experiment scene
/// for the Gaze-Voice 3D Editing VR user study.
/// </summary>
public static class StudySceneBuilder
{
    public const string ScenePath = "Assets/Scenes/GazeVoice VR.unity";
    public const string PristineScenePath = "Assets/Scenes/StudyExperiment_Pristine.unity";
    public const string StudyRoot = "Assets/StudyScene";
    public const string ModelsDir = StudyRoot + "/Models";
    public const string TexturesDir = StudyRoot + "/Textures";
    public const string SignsDir = StudyRoot + "/Textures/Signs";
    public const string MaterialsDir = StudyRoot + "/Materials";
    public const string SettingsDir = StudyRoot + "/Settings";
    public const string PostProcessPath = SettingsDir + "/StudyPostProcessProfile.asset";
    public const string SkyboxMatPath = MaterialsDir + "/Mat_StudySkybox.mat";
    public const string QaOutputDir = "/Users/ghanibhutigogoi/.gemini/antigravity/brain/407b2cdb-ae27-474a-a302-1d77e7aeb4c0/scratch/qa";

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
    static readonly Color PoolWaterTint = new Color(0.15f, 0.27f, 0.31f, 1.0f);

    static Dictionary<string, Material> _matCache;
    static Shader _litShader;

    // -------------------------------------------------------------------------
    // Headless Batchmode Entrypoints
    // -------------------------------------------------------------------------

    public static void BuildAndRenderQABatch()
    {
        try
        {
            BuildSceneInternal(savePristine: true);
            InvokeGazeVoiceVRSetup();
            AssetDatabase.SaveAssets();
            RenderQAShots(QaOutputDir);
            Debug.Log("[StudySceneBuilder] BuildAndRenderQABatch completed cleanly.");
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
            if (File.Exists(ScenePath))
                EditorSceneManager.OpenScene(ScenePath, OpenSceneMode.Single);
            RenderQAShots(QaOutputDir);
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

    [MenuItem("GazeVoice Study/Rebuild Experiment Scene", priority = 10)]
    public static void MenuRebuild()
    {
        if (!EditorSceneManager.SaveCurrentModifiedScenesIfUserWantsTo())
            return;
        BuildSceneInternal(savePristine: true);
        InvokeGazeVoiceVRSetup();
        AssetDatabase.SaveAssets();
        FocusViewpoint(0);
    }

    [MenuItem("GazeVoice Study/Reset Scene to Initial Study State", priority = 11)]
    public static void MenuResetToPristine()
    {
        if (!File.Exists(PristineScenePath))
        {
            EditorUtility.DisplayDialog("Pristine Scene Missing",
                "StudyExperiment_Pristine.unity does not exist yet. Run 'Rebuild Experiment Scene' first.", "OK");
            return;
        }
        if (!EditorSceneManager.SaveCurrentModifiedScenesIfUserWantsTo())
            return;
        Directory.CreateDirectory(Path.GetDirectoryName(ScenePath));
        File.Copy(PristineScenePath, ScenePath, overwrite: true);
        AssetDatabase.ImportAsset(ScenePath, ImportAssetOptions.ForceUpdate);
        EditorSceneManager.OpenScene(ScenePath, OpenSceneMode.Single);
        AddSceneToBuildSettings(ScenePath);
        Debug.Log("[StudySceneBuilder] Reset GazeVoice VR.unity from pristine snapshot.");
    }

    [MenuItem("GazeVoice Study/Focus Room W0 (Warm-Up)", priority = 30)]
    public static void MenuFocusW0() => FocusViewpoint(0);

    [MenuItem("GazeVoice Study/Focus Room T1 (Vases)", priority = 31)]
    public static void MenuFocusT1() => FocusViewpoint(1);

    [MenuItem("GazeVoice Study/Focus Room T2 (Sofa)", priority = 32)]
    public static void MenuFocusT2() => FocusViewpoint(2);

    [MenuItem("GazeVoice Study/Focus Room T3 (Chairs)", priority = 33)]
    public static void MenuFocusT3() => FocusViewpoint(3);

    [MenuItem("GazeVoice Study/Focus Room T4 (Desk)", priority = 34)]
    public static void MenuFocusT4() => FocusViewpoint(4);

    [MenuItem("GazeVoice Study/Focus Courtyard Overview", priority = 35)]
    public static void MenuFocusOverview()
    {
        SceneView sv = SceneView.lastActiveSceneView;
        if (sv == null) return;
        Vector3 pos = new Vector3(0f, 11.5f, -15.5f);
        Vector3 target = new Vector3(0f, 0.8f, 1.5f);
        sv.LookAtDirect(target, Quaternion.LookRotation(target - pos), Vector3.Distance(pos, target));
        sv.Repaint();
    }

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

    [MenuItem("GazeVoice Study/Render QA Previews", priority = 60)]
    public static void MenuRenderQA()
    {
        RenderQAShots(QaOutputDir);
        EditorUtility.RevealInFinder(QaOutputDir);
    }

    static void FocusViewpoint(int idx)
    {
        SceneView sv = SceneView.lastActiveSceneView;
        if (sv == null || idx < 0 || idx >= StudyDesktopWalk.RoomViewpoints.Length) return;
        var vp = StudyDesktopWalk.RoomViewpoints[idx];
        Vector3 eye = vp.Position + new Vector3(0f, 1.62f, 0f);
        sv.LookAtDirect(vp.LookTarget, Quaternion.LookRotation(vp.LookTarget - eye), Vector3.Distance(eye, vp.LookTarget));
        sv.Repaint();
    }

    // -------------------------------------------------------------------------
    // Core Scene Construction
    // -------------------------------------------------------------------------

    static void BuildSceneInternal(bool savePristine)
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
        Material matWall = GetOrMakeMat("Mat_WallPlaster", "Plaster", WarmPlaster, 0.14f, 0f, new Vector2(2.2f, 1.2f), 0.35f);
        Material matExterior = GetOrMakeMat("Mat_ExteriorStucco", "Plaster", ExteriorStucco, 0.10f, 0f, new Vector2(3.0f, 1.4f), 0.40f);
        Material matWoodFloor = GetOrMakeMat("Mat_GalleryFloor", "Travertine", new Color(0.95f, 0.93f, 0.90f), 0.32f, 0f, new Vector2(3.0f, 3.0f), 0.45f);
        Material matOak = GetOrMakeMat("Mat_WarmOak", "OakWood", new Color(0.96f, 0.92f, 0.87f), 0.38f, 0f, new Vector2(1.6f, 1.6f), 0.45f);
        Material matCedar = GetOrMakeMat("Mat_Cedar", "OakWood", CedarTint, 0.30f, 0f, new Vector2(2.0f, 1.0f), 0.50f);
        Material matWalnut = GetOrMakeMat("Mat_WalnutWood", "WalnutWood", new Color(0.94f, 0.90f, 0.86f), 0.44f, 0f, new Vector2(1.4f, 1.4f), 0.50f);
        Material matPaver = GetOrMakeMat("Mat_CourtyardPaver", "CourtyardPaver", new Color(0.95f, 0.93f, 0.90f), 0.22f, 0f, new Vector2(4.5f, 8.0f), 0.65f);
        Material matLimestone = GetOrMakeMat("Mat_Limestone", "Travertine", StoneTint, 0.24f, 0f, new Vector2(2.0f, 1.0f), 0.42f);
        Material matBronze = GetOrMakeMat("Mat_DarkBronze", null, DarkBronze, 0.52f, 0.78f, Vector2.one, 0f);
        Material matBrass = GetOrMakeMat("Mat_SoftBrass", null, SoftBrass, 0.68f, 0.88f, Vector2.one, 0f);
        Material matCeiling = GetOrMakeMat("Mat_CeilingPlaster", "Plaster", new Color(0.96f, 0.95f, 0.92f), 0.08f, 0f, new Vector2(3.0f, 3.0f), 0.20f);
        Material matRoofExt = GetOrMakeMat("Mat_RoofMembrane", null, new Color(0.42f, 0.41f, 0.39f), 0.14f, 0f, Vector2.one, 0f);
        Material matGlass = GetOrMakeGlassMat("Mat_WindowGlass", GlassTint);
        Material matWater = GetOrMakeMat("Mat_PoolWater", null, PoolWaterTint, 0.96f, 0.08f, Vector2.one, 0f);
        Material matBasin = GetOrMakeMat("Mat_PoolBasin", "CourtyardPaver", new Color(0.24f, 0.28f, 0.29f), 0.35f, 0f, new Vector2(2f, 2f), 0.5f);
        Material matSoil = GetOrMakeMat("Mat_PlanterSoil", null, SoilTint, 0.06f, 0f, Vector2.one, 0f);
        Material matBark = GetOrMakeMat("Mat_TreeBark", "TreeBark", new Color(0.92f, 0.88f, 0.84f), 0.12f, 0f, new Vector2(2.0f, 4.0f), 0.70f);
        Material matFoliage = GetOrMakeMat("Mat_Foliage", "Foliage", new Color(0.94f, 0.96f, 0.92f), 0.18f, 0f, new Vector2(2.0f, 2.0f), 0.40f);
        Material matGrass = GetOrMakeMat("Mat_GrassMeadow", "GrassMeadow", new Color(0.95f, 0.96f, 0.92f), 0.08f, 0f, new Vector2(22f, 22f), 0.45f);
        Material matLampEmit = GetOrMakeEmissiveMat("Mat_WarmDiffuser", new Color(1f, 0.95f, 0.86f), new Color(1.0f, 0.88f, 0.68f) * 2.2f);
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
        BuildWallWithWindowX("Wall_W0_South", -4.5f, 4.5f, -13.5f - WallT * 0.5f, -3.2f, 3.2f, 0.75f, 2.95f, matWall, matBronze, matGlass, wallsRoot, windowsRoot);
        BuildSolidWallZ("Wall_W0_West", -4.5f - WallT * 0.5f, -13.62f, -6.38f, matWall, wallsRoot);
        BuildSolidWallZ("Wall_W0_East", 4.5f + WallT * 0.5f, -13.62f, -6.38f, matWall, wallsRoot);
        BuildWallWithOpeningX("Wall_W0_North", -4.62f, 4.62f, -6.5f + WallT * 0.5f, -1.8f, 1.8f, ArchH, matWall, matOak, wallsRoot, trimRoot);

        // --- T1 (X: [-11.5, -3.5], Z: [-6.0, 2.0]) ---
        BuildSolidWallZ("Wall_T1_West", -11.5f - WallT * 0.5f, -6.12f, 2.12f, matWall, wallsRoot);
        BuildWallWithWindowX("Wall_T1_South", -11.5f, -3.5f, -6.0f - WallT * 0.5f, -9.8f, -5.2f, 0.85f, 2.85f, matWall, matBronze, matGlass, wallsRoot, windowsRoot);
        BuildWallWithOpeningZ("Wall_T1_East", -3.5f + WallT * 0.5f, -6.12f, 2.12f, -3.4f, -0.6f, ArchH, matWall, matOak, wallsRoot, trimRoot);
        BuildWallWithOpeningX("Wall_T1_North", -11.62f, -3.38f, 2.0f + WallT * 0.5f, -8.8f, -6.2f, ArchH, matWall, matOak, wallsRoot, trimRoot);

        // --- West Corridor (X: [-8.8, -6.2], Z: [2.0, 3.0]) ---
        BuildSolidWallZ("Wall_CorrW_West", -8.8f - WallT * 0.5f, 2.0f, 3.0f, matWall, wallsRoot);
        BuildSolidWallZ("Wall_CorrW_East", -6.2f + WallT * 0.5f, 2.0f, 3.0f, matWall, wallsRoot);

        // --- T2 (X: [-11.5, -3.5], Z: [3.0, 11.0]) ---
        BuildSolidWallZ("Wall_T2_West", -11.5f - WallT * 0.5f, 2.88f, 11.12f, matWall, wallsRoot);
        BuildWallWithOpeningX("Wall_T2_South", -11.62f, -3.38f, 3.0f - WallT * 0.5f, -8.8f, -6.2f, ArchH, matWall, matOak, wallsRoot, trimRoot);
        BuildWallWithWindowX("Wall_T2_North", -11.5f, -3.5f, 11.0f + WallT * 0.5f, -10.0f, -5.0f, 0.70f, 2.95f, matWall, matBronze, matGlass, wallsRoot, windowsRoot);
        BuildWallWithOpeningZ("Wall_T2_East", -3.5f + WallT * 0.5f, 2.88f, 11.12f, 5.5f, 8.3f, ArchH, matWall, matOak, wallsRoot, trimRoot);

        // --- T4 (X: [3.5, 11.5], Z: [-6.0, 2.0]) ---
        BuildSolidWallZ("Wall_T4_East", 11.5f + WallT * 0.5f, -6.12f, 2.12f, matWall, wallsRoot);
        BuildWallWithWindowX("Wall_T4_South", 3.5f, 11.5f, -6.0f - WallT * 0.5f, 5.2f, 9.8f, 0.85f, 2.85f, matWall, matBronze, matGlass, wallsRoot, windowsRoot);
        BuildWallWithOpeningZ("Wall_T4_West", 3.5f - WallT * 0.5f, -6.12f, 2.12f, -3.4f, -0.6f, ArchH, matWall, matOak, wallsRoot, trimRoot);
        BuildWallWithOpeningX("Wall_T4_North", 3.38f, 11.62f, 2.0f + WallT * 0.5f, 6.2f, 8.8f, ArchH, matWall, matOak, wallsRoot, trimRoot);

        // --- East Corridor (X: [6.2, 8.8], Z: [2.0, 3.0]) ---
        BuildSolidWallZ("Wall_CorrE_West", 6.2f - WallT * 0.5f, 2.0f, 3.0f, matWall, wallsRoot);
        BuildSolidWallZ("Wall_CorrE_East", 8.8f + WallT * 0.5f, 2.0f, 3.0f, matWall, wallsRoot);

        // --- T3 (X: [3.5, 11.5], Z: [3.0, 11.0]) ---
        BuildWallWithOpeningX("Wall_T3_South", 3.38f, 11.62f, 3.0f - WallT * 0.5f, 6.2f, 8.8f, ArchH, matWall, matOak, wallsRoot, trimRoot);
        BuildWallWithOpeningZ("Wall_T3_West", 3.5f - WallT * 0.5f, 2.88f, 11.12f, 5.5f, 8.3f, ArchH, matWall, matOak, wallsRoot, trimRoot);
        BuildWallWithWindowX("Wall_T3_North", 3.5f, 11.5f, 11.0f + WallT * 0.5f, 5.0f, 10.0f, 0.70f, 2.95f, matWall, matBronze, matGlass, wallsRoot, windowsRoot);
        BuildWallWithWindowZ("Wall_T3_East", 11.5f + WallT * 0.5f, 3.0f, 11.0f, 5.0f, 9.0f, 0.75f, 2.95f, matWall, matBronze, matGlass, wallsRoot, windowsRoot);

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

        // 4. Ceilings / Roof Slabs (under Architecture/Ceilings for instant toggle)
        CreateRoofSlab("Roof_W0", -4.84f, 4.84f, -13.84f, -6.26f, matCeiling, matRoofExt, matOak, ceilingsRoot);
        CreateRoofSlab("Roof_T1", -11.84f, -3.26f, -6.34f, 2.24f, matCeiling, matRoofExt, matOak, ceilingsRoot);
        CreateRoofSlab("Roof_CorrW", -9.04f, -5.96f, 2.00f, 3.00f, matCeiling, matRoofExt, matOak, ceilingsRoot);
        CreateRoofSlab("Roof_T2", -11.84f, -3.26f, 2.76f, 11.34f, matCeiling, matRoofExt, matOak, ceilingsRoot);
        CreateRoofSlab("Roof_T4", 3.26f, 11.84f, -6.34f, 2.24f, matCeiling, matRoofExt, matOak, ceilingsRoot);
        CreateRoofSlab("Roof_CorrE", 5.96f, 9.04f, 2.00f, 3.00f, matCeiling, matRoofExt, matOak, ceilingsRoot);
        CreateRoofSlab("Roof_T3", 3.26f, 11.84f, 2.76f, 11.34f, matCeiling, matRoofExt, matOak, ceilingsRoot);

        // 5. Central Sunlit Courtyard (Pergola, Reflecting Pool, Planters, Bollards, Map Sign)
        BuildCourtyard(courtyardRoot, signageRoot, lightingRoot, matCedar, matLimestone, matWater, matBasin, matSoil, matBark, matFoliage, matBronze, matLampEmit);

        // 6. Populate Rooms W0, T1, T2, T3, T4
        BuildRoomW0(NewGroup("W0_WarmUp", propsRoot), signageRoot, lightingRoot, matOak, matBrass, matBronze, matLampEmit, matBark, matFoliage);
        BuildRoomT1(NewGroup("T1_Vases", propsRoot), signageRoot, lightingRoot, matWalnut, matBrass, matBronze, matLampEmit);
        BuildRoomT2(NewGroup("T2_Sofa", propsRoot), signageRoot, lightingRoot, matRug, matBrass, matBronze, matLampEmit, matBark, matFoliage);
        BuildRoomT3(NewGroup("T3_Chairs", propsRoot), signageRoot, lightingRoot, matRug, matWalnut, matBrass, matBronze, matLampEmit);
        BuildRoomT4(NewGroup("T4_Desk", propsRoot), signageRoot, lightingRoot, matWalnut, matOak, matBrass, matBronze, matLampEmit);

        // 7. Reflection Probes
        CreateReflectionProbe("Probe_Courtyard", new Vector3(0f, 2.0f, 0.5f), new Vector3(12f, 6f, 20f), 256, lightingRoot);
        CreateReflectionProbe("Probe_W0", new Vector3(0f, 1.8f, -10.0f), new Vector3(9.5f, 4.0f, 7.5f), 128, lightingRoot);
        CreateReflectionProbe("Probe_WestWing", new Vector3(-7.5f, 1.8f, 2.5f), new Vector3(8.5f, 4.0f, 17.5f), 128, lightingRoot);
        CreateReflectionProbe("Probe_EastWing", new Vector3(7.5f, 1.8f, 2.5f), new Vector3(8.5f, 4.0f, 17.5f), 128, lightingRoot);

        // 8. XR Interaction Manager + XR Origin (XR Rig) with StudyDesktopWalk
        SetupXRRig();

        // Save primary & pristine scenes
        if (!EditorSceneManager.SaveScene(scene, ScenePath))
            throw new IOException("Failed to save " + ScenePath);

        if (savePristine)
        {
            File.Copy(ScenePath, PristineScenePath, overwrite: true);
            AssetDatabase.ImportAsset(PristineScenePath, ImportAssetOptions.ForceUpdate);
        }

        AddSceneToBuildSettings(ScenePath);
        AssetDatabase.SaveAssets();
        Debug.Log("[StudySceneBuilder] Built and saved 5-room courtyard pavilion scene to " + ScenePath);
    }

    // -------------------------------------------------------------------------
    // Room Builders
    // -------------------------------------------------------------------------

    static void BuildRoomW0(Transform root, Transform signageRoot, Transform lightingRoot,
        Material matOak, Material matBrass, Material matBronze, Material matEmit, Material matBark, Material matFoliage)
    {
        AddPendantLight("Pendant_W0", new Vector3(0f, WallH, -8.8f), 0.72f, 2.75f, 8.5f, matBronze, matBrass, matEmit, lightingRoot);
        AddSpotLight("Spot_W0_Pedestal", new Vector3(0f, 3.25f, -9.4f), new Vector3(0f, 0.9f, -8.3f), 3.2f, 52f, 7.5f, lightingRoot);
        AddPointLight("Fill_W0_Ambient", new Vector3(0f, 2.95f, -11.4f), new Color(1.0f, 0.96f, 0.89f), 1.65f, 9.0f, lightingRoot);

        // Practice pedestal
        GameObject pedestal = LoadOrFallbackModel("Practice_Pedestal", "PracticePedestal",
            new Vector3(0f, 0f, -8.3f), Quaternion.identity,
            new Vector3(2.20f, 0.90f, 0.65f),
            GetOrMakeMat("Mat_Practice_Pedestal", "Travertine", new Color(0.88f, 0.86f, 0.82f), 0.25f, 0f, Vector2.one, 0.30f),
            root, boxCollider: true);
        float topY = GetTopY(pedestal);

        // Three distinct practice objects
        Material matSphere = GetOrMakeMat("Mat_Practice_Sphere", null, new Color(0.29f, 0.49f, 0.56f), 0.78f, 0.05f, Vector2.one, 0f);
        Material matSculpt = GetOrMakeMat("Mat_Practice_Sculpture", "OakWood", new Color(0.86f, 0.72f, 0.54f), 0.48f, 0.0f, Vector2.one, 0.25f);
        Material matBowl = GetOrMakeMat("Mat_Practice_Bowl", "Plaster", new Color(0.79f, 0.50f, 0.36f), 0.32f, 0.0f, Vector2.one, 0.20f);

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
        AddPendantLight("Pendant_T1", new Vector3(-7.6f, WallH, -2.0f), 0.72f, 2.50f, 8.5f, matBronze, matBrass, matEmit, lightingRoot);
        AddSpotLight("Spot_T1_Vases", new Vector3(-7.4f, 3.25f, -2.0f), new Vector3(-9.4f, 1.05f, -2.0f), 3.8f, 48f, 7.0f, lightingRoot);
        AddPointLight("Fill_T1_Ambient", new Vector3(-5.8f, 2.85f, -2.0f), new Color(1.0f, 0.95f, 0.88f), 1.55f, 8.5f, lightingRoot);

        // Credenza against West wall facing East (+X, rot Y = 90)
        GameObject credenza = LoadOrFallbackModel("Credenza", "Credenza",
            new Vector3(-9.4f, 0f, -2.0f), Quaternion.Euler(0f, 90f, 0f),
            new Vector3(2.80f, 0.80f, 0.56f), matWalnut, root, boxCollider: true);
        float topY = GetTopY(credenza);

        // 3 distinct vases flush on credenza top
        Material matVaseL = GetOrMakeMat("Mat_Vase_Left", null, new Color(0.616f, 0.694f, 0.643f), 0.58f, 0.0f, Vector2.one, 0f);   // sage-celadon #9DB1A4
        Material matVaseM = GetOrMakeMat("Mat_Vase_Middle", null, new Color(0.953f, 0.945f, 0.925f), 0.78f, 0.0f, Vector2.one, 0f); // warm porcelain #F3F1EC
        Material matVaseR = GetOrMakeMat("Mat_Vase_Right", "Plaster", new Color(0.780f, 0.600f, 0.478f), 0.34f, 0.0f, Vector2.one, 0.22f); // matte terracotta-sand #C7997A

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
        AddPendantLight("Pendant_T2", new Vector3(-7.5f, WallH, 7.2f), 0.72f, 2.55f, 8.8f, matBronze, matBrass, matEmit, lightingRoot);
        AddSpotLight("Spot_T2_Sofa", new Vector3(-7.5f, 3.25f, 5.2f), new Vector3(-7.5f, 0.75f, 7.8f), 3.4f, 58f, 7.8f, lightingRoot);
        AddPointLight("Fill_T2_Ambient", new Vector3(-7.5f, 2.85f, 4.6f), new Color(1.0f, 0.95f, 0.88f), 1.50f, 8.5f, lightingRoot);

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
        AddPointLight("Light_FloorLamp_T2", new Vector3(-9.5f, 1.48f, 8.0f), new Color(1.0f, 0.89f, 0.72f), 1.45f, 5.2f, lightingRoot);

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
        AddPendantLight("Pendant_T3", new Vector3(7.5f, WallH, 7.4f), 0.72f, 2.75f, 9.0f, matBronze, matBrass, matEmit, lightingRoot);
        AddSpotLight("Spot_T3_Chairs", new Vector3(7.5f, 3.25f, 6.4f), new Vector3(7.5f, 0.65f, 8.9f), 3.4f, 64f, 8.5f, lightingRoot);
        AddPointLight("Fill_T3_Ambient", new Vector3(7.5f, 2.85f, 4.5f), new Color(1.0f, 0.96f, 0.90f), 1.60f, 9.0f, lightingRoot);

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
        AddPendantLight("Pendant_T4", new Vector3(7.8f, WallH, -2.0f), 0.72f, 2.55f, 8.5f, matBronze, matBrass, matEmit, lightingRoot);
        AddSpotLight("Spot_T4_DeskRight", new Vector3(8.6f, 3.20f, -2.55f), new Vector3(9.5f, 0.75f, -2.68f), 3.6f, 44f, 6.5f, lightingRoot);
        AddPointLight("Fill_T4_Ambient", new Vector3(6.0f, 2.85f, -2.0f), new Color(1.0f, 0.96f, 0.89f), 1.55f, 8.5f, lightingRoot);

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

        Material matMug = GetOrMakeMat("Mat_DeskMug", null, new Color(0.92f, 0.88f, 0.81f), 0.74f, 0f, Vector2.one, 0f);
        GameObject mug = LoadOrFallbackModel("Desk_Mug", "DeskMug",
            new Vector3(9.32f, topY, -1.16f), Quaternion.Euler(0f, -35f, 0f),
            new Vector3(0.119f, 0.095f, 0.084f), matMug, root, boxCollider: false, fallbackPrim: PrimitiveType.Cylinder);
        PlaceFlushOnSurface(mug, topY);

        // Desk chair tucked slightly north so right corner stays wide open
        Material matDeskChair = GetOrMakeMat("Mat_DeskChair", "Boucle", new Color(0.20f, 0.19f, 0.18f), 0.25f, 0f, new Vector2(2f, 2f), 0.35f);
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

        // Shallow reflecting pool (2.6m x 3.4m limestone coping, height 0.18m)
        Transform pool = NewGroup("ReflectingPool", courtyardRoot);
        Vector3 pc = new Vector3(0f, 0f, -0.5f);
        float pw = 2.6f, pd = 3.4f, rim = 0.18f, rimH = 0.18f;
        CreateSolidBox("Pool_Rim_N", new Vector3(pc.x, rimH * 0.5f, pc.z + (pd - rim) * 0.5f), new Vector3(pw, rimH, rim), matLimestone, pool, true);
        CreateSolidBox("Pool_Rim_S", new Vector3(pc.x, rimH * 0.5f, pc.z - (pd - rim) * 0.5f), new Vector3(pw, rimH, rim), matLimestone, pool, true);
        CreateSolidBox("Pool_Rim_W", new Vector3(pc.x - (pw - rim) * 0.5f, rimH * 0.5f, pc.z), new Vector3(rim, rimH, pd - rim * 2f), matLimestone, pool, true);
        CreateSolidBox("Pool_Rim_E", new Vector3(pc.x + (pw - rim) * 0.5f, rimH * 0.5f, pc.z), new Vector3(rim, rimH, pd - rim * 2f), matLimestone, pool, true);
        CreateSolidBox("Pool_Basin", new Vector3(pc.x, 0.01f, pc.z), new Vector3(pw - rim * 2f, 0.02f, pd - rim * 2f), matBasin, pool, false);
        CreateSolidBox("Pool_Water", new Vector3(pc.x, 0.13f, pc.z), new Vector3(pw - rim * 2f, 0.012f, pd - rim * 2f), matWater, pool, false);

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
            CreateSolidBox("GlowCap", new Vector3(b.x, 0.61f, b.y), new Vector3(0.10f, 0.07f, 0.10f), matEmit, bol, false);
            CreateSolidBox("TopCap", new Vector3(b.x, 0.66f, b.y), new Vector3(0.13f, 0.03f, 0.13f), matBronze, bol, false);
            AddPointLight($"BollardLight_{i + 1}", new Vector3(b.x, 0.62f, b.y), new Color(1.0f, 0.87f, 0.65f), 0.85f, 4.2f, lightingRoot);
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
        CreateSolidBox(name + "_Top", new Vector3(center.x, WallH + RoofThickness + 0.015f, center.z),
            new Vector3(size.x + 0.02f, 0.03f, size.z + 0.02f), matTop, roofGroup, false);
        CreateSolidBox(name + "_FasciaN", new Vector3(center.x, center.y, z1 + 0.015f), new Vector3(size.x + 0.04f, RoofThickness + 0.04f, 0.03f), matFascia, roofGroup, false);
        CreateSolidBox(name + "_FasciaS", new Vector3(center.x, center.y, z0 - 0.015f), new Vector3(size.x + 0.04f, RoofThickness + 0.04f, 0.03f), matFascia, roofGroup, false);
        CreateSolidBox(name + "_FasciaW", new Vector3(x0 - 0.015f, center.y, center.z), new Vector3(0.03f, RoofThickness + 0.04f, size.z + 0.04f), matFascia, roofGroup, false);
        CreateSolidBox(name + "_FasciaE", new Vector3(x1 + 0.015f, center.y, center.z), new Vector3(0.03f, RoofThickness + 0.04f, size.z + 0.04f), matFascia, roofGroup, false);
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

        // Oak archway jamb trim
        float t = 0.04f;
        CreateSolidBox(name + "_JambL", new Vector3(openX0 + t * 0.5f, openH * 0.5f, z), new Vector3(t, openH, WallT + 0.03f), matTrim, trimParent, false);
        CreateSolidBox(name + "_JambR", new Vector3(openX1 - t * 0.5f, openH * 0.5f, z), new Vector3(t, openH, WallT + 0.03f), matTrim, trimParent, false);
        CreateSolidBox(name + "_Head", new Vector3((openX0 + openX1) * 0.5f, openH - t * 0.5f, z), new Vector3(openX1 - openX0, t, WallT + 0.03f), matTrim, trimParent, false);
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

        float t = 0.04f;
        CreateSolidBox(name + "_JambS", new Vector3(x, openH * 0.5f, openZ0 + t * 0.5f), new Vector3(WallT + 0.03f, openH, t), matTrim, trimParent, false);
        CreateSolidBox(name + "_JambN", new Vector3(x, openH * 0.5f, openZ1 - t * 0.5f), new Vector3(WallT + 0.03f, openH, t), matTrim, trimParent, false);
        CreateSolidBox(name + "_Head", new Vector3(x, openH - t * 0.5f, (openZ0 + openZ1) * 0.5f), new Vector3(WallT + 0.03f, t, openZ1 - openZ0), matTrim, trimParent, false);
    }

    static void BuildWallWithWindowX(string name, float x0, float x1, float z, float winX0, float winX1, float sillY, float headY,
        Material matWall, Material matFrame, Material matGlass, Transform wallsParent, Transform windowsParent)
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
        Material matWall, Material matFrame, Material matGlass, Transform wallsParent, Transform windowsParent)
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
        CreateSolidBox(name, new Vector3(x, 0.055f, (z0 + z1) * 0.5f), new Vector3(0.03f, 0.11f, z1 - z0), mat, parent, false);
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

        LoadOrFallbackModel("Tree_Trunk", "Tree_Trunk",
            Vector3.zero, Quaternion.identity, new Vector3(0.32f, 2.6f, 0.32f),
            matBark, tree, boxCollider: false, fallbackPrim: PrimitiveType.Cylinder);

        // Shared local origin with Tree_Trunk.obj (canopy sits at y ≈ 2.47..4.67m)
        LoadOrFallbackModel("Tree_Canopy", "Tree_Canopy",
            Vector3.zero, Quaternion.identity, new Vector3(2.8f, 2.8f, 2.8f),
            matFoliage, tree, boxCollider: false, fallbackPrim: PrimitiveType.Sphere);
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
                mr.sharedMaterial = matWood;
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
        quad.GetComponent<MeshRenderer>().sharedMaterial = GetOrMakeSignMat("Mat_" + signTexName, signTex);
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
        RenderSettings.ambientIntensity = 1.15f;
        RenderSettings.fog = true;
        RenderSettings.fogMode = FogMode.ExponentialSquared;
        RenderSettings.fogColor = new Color(0.86f, 0.90f, 0.94f);
        RenderSettings.fogDensity = 0.0042f;

        GameObject sunGo = new GameObject("Directional Light (Sun)");
        sunGo.transform.SetParent(lightingRoot, false);
        sunGo.transform.localRotation = Quaternion.Euler(38f, -32f, 0f);
        Light sun = sunGo.AddComponent<Light>();
        sun.type = LightType.Directional;
        sun.color = new Color(1.0f, 0.953f, 0.878f); // #FFF3E0
        sun.intensity = 2.15f;
        sun.shadows = LightShadows.Soft;
        sun.shadowBias = 0.03f;
        sun.shadowNormalBias = 0.25f;
        sun.shadowStrength = 0.88f;
        RenderSettings.sun = sun;

        GameObject volGo = new GameObject("Global PostProcess Volume");
        volGo.transform.SetParent(lightingRoot, false);
        Volume vol = volGo.AddComponent<Volume>();
        vol.isGlobal = true;
        vol.priority = 1f;
        vol.profile = ppProfile;
    }

    static void AddPendantLight(string name, Vector3 ceilingPos, float drop, float intensity, float range,
        Material matCord, Material matShade, Material matEmit, Transform parent)
    {
        Transform g = NewGroup(name, parent);
        g.localPosition = ceilingPos;
        GameObject pendantPrefab = AssetDatabase.LoadAssetAtPath<GameObject>($"{ModelsDir}/PendantLight.obj");
        if (pendantPrefab != null)
        {
            GameObject pObj = Object.Instantiate(pendantPrefab, g);
            pObj.name = "Fixture";
            pObj.transform.localPosition = new Vector3(0f, -0.85f, 0f);
            pObj.transform.localRotation = Quaternion.identity;
            foreach (MeshRenderer mr in pObj.GetComponentsInChildren<MeshRenderer>(true))
                mr.sharedMaterial = matShade;

            GameObject pBulb = GameObject.CreatePrimitive(PrimitiveType.Sphere);
            pBulb.name = "Diffuser";
            pBulb.transform.SetParent(g, false);
            pBulb.transform.localPosition = new Vector3(0f, -0.78f, 0f);
            pBulb.transform.localScale = new Vector3(0.14f, 0.14f, 0.14f);
            Object.DestroyImmediate(pBulb.GetComponent<Collider>());
            pBulb.GetComponent<MeshRenderer>().sharedMaterial = matEmit;

            AddPointLight(name + "_Light", ceilingPos + new Vector3(0f, -1.05f, 0f),
                new Color(1.0f, 0.941f, 0.839f), intensity, range, parent);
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
        shade.GetComponent<MeshRenderer>().sharedMaterial = matShade;

        GameObject bulb = GameObject.CreatePrimitive(PrimitiveType.Cylinder);
        bulb.name = "Diffuser";
        bulb.transform.SetParent(g, false);
        bulb.transform.localPosition = new Vector3(0f, -drop - 0.105f, 0f);
        bulb.transform.localScale = new Vector3(0.28f, 0.015f, 0.28f);
        Object.DestroyImmediate(bulb.GetComponent<Collider>());
        bulb.GetComponent<MeshRenderer>().sharedMaterial = matEmit;

        AddPointLight(name + "_Light", ceilingPos + new Vector3(0f, -drop - 0.28f, 0f),
            new Color(1.0f, 0.941f, 0.839f), intensity, range, parent);
    }

    static void AddPointLight(string name, Vector3 pos, Color color, float intensity, float range, Transform parent)
    {
        GameObject go = new GameObject(name);
        go.transform.SetParent(parent, false);
        go.transform.position = pos;
        Light l = go.AddComponent<Light>();
        l.type = LightType.Point;
        l.color = color;
        l.intensity = intensity;
        l.range = range;
        l.shadows = LightShadows.None;
    }

    static void AddSpotLight(string name, Vector3 pos, Vector3 target, float intensity, float angle, float range, Transform parent)
    {
        GameObject go = new GameObject(name);
        go.transform.SetParent(parent, false);
        go.transform.position = pos;
        go.transform.rotation = Quaternion.LookRotation((target - pos).normalized, Vector3.up);
        Light l = go.AddComponent<Light>();
        l.type = LightType.Spot;
        l.color = new Color(1.0f, 0.955f, 0.88f);
        l.intensity = intensity;
        l.spotAngle = angle;
        l.innerSpotAngle = angle * 0.55f;
        l.range = range;
        l.shadows = LightShadows.None;
    }

    static void CreateReflectionProbe(string name, Vector3 pos, Vector3 size, int res, Transform parent)
    {
        GameObject go = new GameObject(name);
        go.transform.SetParent(parent, false);
        go.transform.position = pos;
        ReflectionProbe rp = go.AddComponent<ReflectionProbe>();
        rp.mode = ReflectionProbeMode.Realtime;
        rp.refreshMode = ReflectionProbeRefreshMode.OnAwake;
        rp.timeSlicingMode = ReflectionProbeTimeSlicingMode.NoTimeSlicing;
        rp.resolution = res;
        rp.size = size;
        rp.boxProjection = true;
    }

    static void ConfigureURPAssets()
    {
        // Tune PC_Renderer.asset SSAO
        const string rendererPath = "Assets/Settings/PC_Renderer.asset";
        var rendererAsset = AssetDatabase.LoadAssetAtPath<ScriptableObject>(rendererPath);
        if (rendererAsset != null)
        {
            var so = new SerializedObject(rendererAsset);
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
                        SetFloatProp(fso, "m_Settings.Intensity", 0.55f);
                        SetFloatProp(fso, "m_Settings.DirectLightingStrength", 0.30f);
                        SetFloatProp(fso, "m_Settings.Radius", 0.45f);
                        fso.ApplyModifiedPropertiesWithoutUndo();
                        EditorUtility.SetDirty(featObj);
                    }
                }
            }
            so.ApplyModifiedPropertiesWithoutUndo();
            EditorUtility.SetDirty(rendererAsset);
        }

        // Tune PC_RPAsset.asset HDR, MSAA, soft shadows
        const string rpPath = "Assets/Settings/PC_RPAsset.asset";
        var rpAsset = AssetDatabase.LoadAssetAtPath<ScriptableObject>(rpPath);
        if (rpAsset != null)
        {
            var so = new SerializedObject(rpAsset);
            var hdr = so.FindProperty("m_SupportsHDR");
            if (hdr != null) hdr.boolValue = true;
            var msaa = so.FindProperty("m_MSAA");
            if (msaa != null) msaa.intValue = 4;
            var softShadows = so.FindProperty("m_SoftShadowsSupported");
            if (softShadows != null) softShadows.boolValue = true;
            SetFloatProp(so, "m_ShadowDistance", 65f);
            var shadowRes = so.FindProperty("m_MainLightShadowmapResolution");
            if (shadowRes != null) shadowRes.intValue = 4096;
            so.ApplyModifiedPropertiesWithoutUndo();
            EditorUtility.SetDirty(rpAsset);
        }
    }

    static VolumeProfile CreateOrUpdatePostProcessProfile()
    {
        VolumeProfile profile = AssetDatabase.LoadAssetAtPath<VolumeProfile>(PostProcessPath);
        if (profile == null)
        {
            profile = ScriptableObject.CreateInstance<VolumeProfile>();
            AssetDatabase.CreateAsset(profile, PostProcessPath);
        }

        // Tonemapping (ACES)
        var tm = EnsureVolumeComponent<Tonemapping>(profile);
        tm.mode.Override(TonemappingMode.ACES);

        // Bloom
        var bloom = EnsureVolumeComponent<Bloom>(profile);
        bloom.threshold.Override(0.95f);
        bloom.intensity.Override(0.28f);
        bloom.scatter.Override(0.62f);
        bloom.highQualityFiltering.Override(true);

        // ColorAdjustments
        var ca = EnsureVolumeComponent<ColorAdjustments>(profile);
        ca.postExposure.Override(0.10f);
        ca.contrast.Override(8f);
        ca.saturation.Override(10f);

        // WhiteBalance
        var wb = EnsureVolumeComponent<WhiteBalance>(profile);
        wb.temperature.Override(5f);
        wb.tint.Override(1.2f);

        // Vignette
        var vig = EnsureVolumeComponent<Vignette>(profile);
        vig.intensity.Override(0.12f);
        vig.smoothness.Override(0.42f);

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
        mat.SetFloat("_SunSize", 0.042f);
        mat.SetFloat("_SunSizeConvergence", 6f);
        mat.SetFloat("_AtmosphereThickness", 1.05f);
        mat.SetColor("_SkyTint", new Color(0.49f, 0.70f, 0.91f));
        mat.SetColor("_GroundColor", new Color(0.43f, 0.46f, 0.39f));
        mat.SetFloat("_Exposure", 1.22f);
        EditorUtility.SetDirty(mat);
        return mat;
    }

    // -------------------------------------------------------------------------
    // XR Origin & GazeVoice Integration (Reflection-Safe)
    // -------------------------------------------------------------------------

    static void SetupXRRig()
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
                mainCamGo.AddComponent(tpdType);

            Type xrOriginType = FindType("Unity.XR.CoreUtils.XROrigin");
            if (xrOriginType != null)
            {
                Component origin = rigGo.AddComponent(xrOriginType);
                var so = new SerializedObject(origin);
                SetObjProp(so, "m_OriginBaseGameObject", rigGo);
                SetObjProp(so, "m_CameraFloorOffsetObject", camOffset);
                SetObjProp(so, "m_Camera", cam);
                var modeProp = so.FindProperty("m_RequestedTrackingOriginMode");
                if (modeProp != null) modeProp.intValue = 2; // Floor
                so.ApplyModifiedPropertiesWithoutUndo();
            }
        }

        // Initial spawn inside W0 facing the practice pedestal
        var vp0 = StudyDesktopWalk.RoomViewpoints[0];
        rigGo.transform.position = vp0.Position;
        Vector3 dir = vp0.LookTarget - (vp0.Position + new Vector3(0f, 1.62f, 0f));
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

        if (rigGo.GetComponent<StudyDesktopWalk>() == null)
            rigGo.AddComponent<StudyDesktopWalk>();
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
            ("qa_courtyard.png", new Vector3(0.45f, 1.72f, -6.10f), new Vector3(-0.15f, 1.15f, 2.8f),  64f, false),
            ("qa_overview.png",  new Vector3(0f, 13.8f, -16.8f),    new Vector3(0f, 0.6f, 1.2f),     60f, true),
        };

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
        Vector2 tiling, float bumpScale)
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
        mat.SetFloat("_Smoothness", 0.08f);
        mat.SetFloat("_Metallic", 0f);
        mat.SetFloat("_SpecularHighlights", 0f);
        mat.EnableKeyword("_SPECULARHIGHLIGHTS_OFF");
        mat.SetFloat("_EnvironmentReflections", 0f);
        mat.EnableKeyword("_ENVIRONMENTREFLECTIONS_OFF");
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
        Material mat = GetOrMakeMat(matName, null, Color.white, 0.08f, 0f, Vector2.one, 0f);
        if (signTex != null)
        {
            mat.SetTexture("_BaseMap", signTex);
            mat.EnableKeyword("_EMISSION");
            mat.SetTexture("_EmissionMap", signTex);
            mat.SetColor("_EmissionColor", new Color(0.18f, 0.18f, 0.17f));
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

    static void SetObjProp(SerializedObject so, string path, Object val)
    {
        var p = so.FindProperty(path);
        if (p != null) p.objectReferenceValue = val;
    }
}
