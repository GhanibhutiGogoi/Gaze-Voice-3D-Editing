using System;
using UnityEditor;
using UnityEngine;

/// <summary>
/// Import settings scoped strictly to Assets/StudyScene/.
/// Ensures readable OBJ geometry for GazeVoice CPU triangle picking and VR gaze raycasting,
/// crisp uncompressed signage textures, proper normal maps, and high-anisotropy PBR textures.
/// </summary>
public class StudyTextureImporter : AssetPostprocessor
{
    private const string StudyRoot = "Assets/StudyScene/";

    void OnPreprocessTexture()
    {
        string path = assetPath.Replace('\\', '/');
        if (!path.StartsWith(StudyRoot, StringComparison.OrdinalIgnoreCase))
            return;

        var importer = assetImporter as TextureImporter;
        if (importer == null)
            return;

        if (path.EndsWith("_Normal.png", StringComparison.OrdinalIgnoreCase))
        {
            importer.textureType = TextureImporterType.NormalMap;
            importer.sRGBTexture = false;
            importer.anisoLevel = 4;
            importer.mipmapEnabled = true;
            importer.wrapMode = TextureWrapMode.Repeat;
        }
        else if (path.IndexOf("/Textures/Signs/", StringComparison.OrdinalIgnoreCase) >= 0)
        {
            importer.textureType = TextureImporterType.Default;
            importer.sRGBTexture = true;
            importer.npotScale = TextureImporterNPOTScale.None;
            importer.maxTextureSize = 2048;
            importer.textureCompression = TextureImporterCompression.Uncompressed;
            importer.filterMode = FilterMode.Trilinear;
            importer.anisoLevel = 8;
            importer.mipmapEnabled = true;
            importer.wrapMode = TextureWrapMode.Clamp;
        }
        else if (path.IndexOf("/Textures/ArtCanvas_", StringComparison.OrdinalIgnoreCase) >= 0)
        {
            importer.textureType = TextureImporterType.Default;
            importer.sRGBTexture = true;
            importer.npotScale = TextureImporterNPOTScale.None;
            importer.maxTextureSize = 1024;
            importer.textureCompression = TextureImporterCompression.CompressedHQ;
            importer.filterMode = FilterMode.Trilinear;
            importer.anisoLevel = 4;
            importer.mipmapEnabled = true;
            importer.wrapMode = TextureWrapMode.Clamp;
        }
        else if (path.IndexOf("/Textures/", StringComparison.OrdinalIgnoreCase) >= 0
                 && (path.EndsWith("_MetallicSmoothness.png", StringComparison.OrdinalIgnoreCase)
                     || path.EndsWith("_AO.png", StringComparison.OrdinalIgnoreCase)))
        {
            importer.textureType = TextureImporterType.Default;
            importer.sRGBTexture = false;
            importer.textureCompression = TextureImporterCompression.CompressedHQ;
            importer.wrapMode = TextureWrapMode.Repeat;
            importer.mipmapEnabled = true;
        }
        else if (IsAlphaCutoutBotanical(path))
        {
            importer.textureType = TextureImporterType.Default;
            importer.sRGBTexture = true;
            importer.alphaIsTransparency = true;
            importer.mipmapEnabled = true;
            importer.mipMapsPreserveCoverage = true;
            importer.alphaTestReferenceValue = 0.42f;
            importer.npotScale = TextureImporterNPOTScale.None;
            importer.wrapMode = TextureWrapMode.Clamp;
            importer.anisoLevel = 4;
            importer.maxTextureSize = 512;
        }
        else if (IsFxSprite(path))
        {
            importer.textureType = TextureImporterType.Default;
            importer.sRGBTexture = true;
            importer.alphaIsTransparency = true;
            importer.wrapMode = TextureWrapMode.Clamp;
            importer.mipmapEnabled = true;
        }
        else if (path.IndexOf("/Textures/", StringComparison.OrdinalIgnoreCase) >= 0
                 && path.EndsWith(".png", StringComparison.OrdinalIgnoreCase))
        {
            importer.textureType = TextureImporterType.Default;
            importer.sRGBTexture = true;
            importer.maxTextureSize = 1024;
            importer.anisoLevel = 8;
            importer.mipmapEnabled = true;
            importer.wrapMode = TextureWrapMode.Repeat;
        }
    }

    private static bool IsAlphaCutoutBotanical(string normalizedPath)
    {
        if (normalizedPath.IndexOf("/Textures/", StringComparison.OrdinalIgnoreCase) < 0)
            return false;

        return normalizedPath.EndsWith("/LeafCluster_Albedo.png", StringComparison.OrdinalIgnoreCase)
               || normalizedPath.EndsWith("/OrnamentalGrass_Albedo.png", StringComparison.OrdinalIgnoreCase)
               || normalizedPath.EndsWith("/FallingLeaf_Albedo.png", StringComparison.OrdinalIgnoreCase);
    }

    private static bool IsFxSprite(string normalizedPath)
    {
        if (normalizedPath.IndexOf("/Textures/", StringComparison.OrdinalIgnoreCase) < 0)
            return false;

        return normalizedPath.EndsWith("/DustMote_Sprite.png", StringComparison.OrdinalIgnoreCase)
               || normalizedPath.EndsWith("/LightShaft_Sprite.png", StringComparison.OrdinalIgnoreCase);
    }

    void OnPreprocessModel()
    {
        string path = assetPath.Replace('\\', '/');
        if (!path.StartsWith(StudyRoot + "Models/", StringComparison.OrdinalIgnoreCase)
            || !path.EndsWith(".obj", StringComparison.OrdinalIgnoreCase))
            return;

        var importer = assetImporter as ModelImporter;
        if (importer == null)
            return;

        // Required for GazeVoice CPU triangle picking and VR gaze raycasting.
        importer.isReadable = true;
        importer.importNormals = ModelImporterNormals.Import;
        importer.importTangents = ModelImporterTangents.CalculateMikk;
        importer.generateSecondaryUV = true;
        importer.materialImportMode = ModelImporterMaterialImportMode.None;
    }
}
