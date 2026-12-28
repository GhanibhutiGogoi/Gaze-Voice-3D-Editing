using UnityEngine;
using UnityEngine.Rendering;
#if UNITY_6000_7_OR_NEWER
using UnityEngine.Rendering.Universal;
#endif

/// <summary>
/// Runtime-only URP 17.7+ GTAO volume override injector.
/// Keeping ScreenSpaceAmbientOcclusionVolumeOverride out of the serialized
/// StudyPostProcessProfile.asset prevents "Missing Script" errors when the
/// study project is opened in Unity 6000.4 (Windows), where PC_Renderer.asset's
/// SSAO feature settings drive contact occlusion directly.
/// </summary>
[ExecuteAlways]
public class StudyURP17GTAO : MonoBehaviour
{
#if UNITY_6000_7_OR_NEWER
    private GameObject _childGo;
    private Volume _volume;
    private VolumeProfile _profile;

    private void OnEnable()
    {
        EnsureOverride();
    }

    private void OnDisable()
    {
        Cleanup();
    }

    private void OnDestroy()
    {
        Cleanup();
    }

    private void EnsureOverride()
    {
        if (_volume != null && _profile != null)
            return;

        Cleanup();

        _childGo = new GameObject("__URP17_GTAO_Override");
        _childGo.hideFlags = HideFlags.HideAndDontSave;
        _childGo.transform.SetParent(transform, false);

        _profile = ScriptableObject.CreateInstance<VolumeProfile>();
        _profile.hideFlags = HideFlags.HideAndDontSave;

        var ssao = _profile.Add<ScreenSpaceAmbientOcclusionVolumeOverride>(overrides: true);
        ssao.hideFlags = HideFlags.HideAndDontSave;
        ssao.active = true;
        ssao.mode = ScreenSpaceAmbientOcclusionMode.GTAO;
        ssao.quality = ScreenSpaceAmbientOcclusionQuality.High;
        ssao.intensity = 0.85f;
        ssao.radius = 0.26f;
        ssao.directLightingStrength = 0.38f;
        ssao.falloffDistance = 60f;
        ssao.minimumRadiusInPixels = 24;
        ssao.useComputeShader = false;

        _volume = _childGo.AddComponent<Volume>();
        _volume.isGlobal = true;
        _volume.priority = 2f;
        _volume.weight = 1f;
        _volume.sharedProfile = _profile;
    }

    private void Cleanup()
    {
        if (_volume != null)
            _volume.sharedProfile = null;
        if (_profile != null)
            DestroyImmediate(_profile);
        if (_childGo != null)
            DestroyImmediate(_childGo);
        _volume = null;
        _profile = null;
        _childGo = null;
    }
#endif
}
