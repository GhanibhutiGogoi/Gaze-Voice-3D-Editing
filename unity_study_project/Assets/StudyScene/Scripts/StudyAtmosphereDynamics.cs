using System.Collections.Generic;
using UnityEngine;

/// <summary>
/// Lightweight, zero-allocation runtime atmosphere dynamics for the study pavilion:
/// gently scrolls the reflecting pool ripple normal map and applies layered breeze sway
/// to all descendant Tree_Canopy transforms. Safe for desktop and VR.
/// </summary>
public class StudyAtmosphereDynamics : MonoBehaviour
{
    private static readonly int BumpMapId = Shader.PropertyToID("_BumpMap");

    private const float SwayAmplitudeDeg = 1.1f;
    private static readonly Vector2 WaterScrollSpeed = new Vector2(0.018f, 0.011f);

    public Material poolWaterMaterial;

    private struct CanopyEntry
    {
        public Transform transform;
        public Quaternion baseLocalRotation;
        public float phase;
    }

    private CanopyEntry[] _canopies;
    private Vector2 _initialWaterOffset;
    private bool _hasWaterBump;

    private void Start()
    {
        if (poolWaterMaterial != null && poolWaterMaterial.HasProperty(BumpMapId))
        {
            _hasWaterBump = true;
            _initialWaterOffset = poolWaterMaterial.GetTextureOffset(BumpMapId);
        }

        Transform[] allDescendants = GetComponentsInChildren<Transform>(true);
        List<CanopyEntry> found = new List<CanopyEntry>(24);
        int seedIndex = 0;

        for (int i = 0; i < allDescendants.Length; i++)
        {
            Transform tr = allDescendants[i];
            if (tr == transform || tr.name != "Tree_Canopy")
                continue;

            Vector3 p = tr.position;
            float phase = (p.x * 0.73f + p.z * 1.17f + seedIndex * 0.618f) * Mathf.PI;
            found.Add(new CanopyEntry
            {
                transform = tr,
                baseLocalRotation = tr.localRotation,
                phase = phase
            });
            seedIndex++;
        }

        _canopies = found.ToArray();
    }

    private void Update()
    {
        float t = Time.time;

        if (_hasWaterBump && poolWaterMaterial != null)
        {
            Vector2 offset = new Vector2(
                _initialWaterOffset.x + WaterScrollSpeed.x * t,
                _initialWaterOffset.y + WaterScrollSpeed.y * t);
            poolWaterMaterial.SetTextureOffset(BumpMapId, offset);
        }

        if (_canopies == null)
            return;

        for (int i = 0; i < _canopies.Length; i++)
        {
            Transform tr = _canopies[i].transform;
            if (tr == null)
                continue;

            float phase = _canopies[i].phase;
            float pitch = (Mathf.Sin(t * 0.72f + phase) * 0.72f
                         + Mathf.Sin(t * 1.37f + phase * 1.7f) * 0.28f) * SwayAmplitudeDeg;
            float roll = (Mathf.Cos(t * 0.61f + phase * 1.3f) * 0.70f
                        + Mathf.Sin(t * 1.19f + phase * 0.8f) * 0.30f) * SwayAmplitudeDeg;

            tr.localRotation = _canopies[i].baseLocalRotation * Quaternion.Euler(pitch, 0f, roll);
        }
    }

    private void OnDestroy()
    {
        if (_hasWaterBump && poolWaterMaterial != null)
            poolWaterMaterial.SetTextureOffset(BumpMapId, _initialWaterOffset);
    }
}
