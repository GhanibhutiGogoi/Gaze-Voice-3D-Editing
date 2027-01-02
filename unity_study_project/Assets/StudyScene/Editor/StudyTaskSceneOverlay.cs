using UnityEditor;
using UnityEngine;
using UnityEngine.SceneManagement;

/// <summary>
/// Clean, non-intrusive left-side task instruction overlay inside Unity's Scene View
/// for 2D Desktop Edit-mode testing (replaces the old bulky 3D floor easel boards).
/// </summary>
[InitializeOnLoad]
internal static class StudyTaskSceneOverlay
{
    private static bool _collapsed;
    private static GUIStyle _titleStyle;
    private static GUIStyle _badgeStyle;
    private static GUIStyle _bodyStyle;
    private static GUIStyle _zhStyle;
    private static GUIStyle _footerStyle;
    private static GUIStyle _btnStyle;

    static StudyTaskSceneOverlay()
    {
        if (Application.isBatchMode)
            return;
        SceneView.duringSceneGui += OnSceneGUI;
    }

    static void OnSceneGUI(SceneView view)
    {
        if (EditorApplication.isPlaying)
            return;

        string scenePath = SceneManager.GetActiveScene().path ?? "";
        if (!scenePath.Contains("GazeVoice VR") && !scenePath.Contains("Study_T"))
            return;

        var hudComp = Object.FindAnyObjectByType<StudyTaskSideHud>();
        string rawId = hudComp != null ? hudComp.taskId : "";
        var card = StudyTaskSideHud.GetCard(rawId, SceneManager.GetActiveScene().name);

        EnsureStyles();
        Handles.BeginGUI();

        float x = 14f;
        float y = 14f;
        if (_collapsed)
        {
            Rect pill = new Rect(x, y, 168f, 28f);
            EditorGUI.DrawRect(pill, new Color(0.06f, 0.08f, 0.12f, 0.88f));
            if (GUI.Button(pill, $"+ {card.Badge}", _btnStyle))
                _collapsed = false;
            Handles.EndGUI();
            return;
        }

        float w = 344f;
        float h = 228f;
        Rect box = new Rect(x, y, w, h);
        bool hasBridge = StudyTaskSideHud.TryReadBridgeVoiceState(out bool voiceOn, out bool gazeOn);
        Color accent = !hasBridge || !voiceOn
            ? new Color(0.45f, 0.52f, 0.60f, 1f)
            : (gazeOn ? new Color(0.18f, 0.84f, 0.80f, 1f) : new Color(0.95f, 0.66f, 0.24f, 1f));
        Color pillBg = !hasBridge || !voiceOn
            ? new Color(0.24f, 0.27f, 0.32f, 0.95f)
            : (gazeOn ? new Color(0.08f, 0.44f, 0.46f, 0.96f) : new Color(0.56f, 0.35f, 0.10f, 0.96f));
        string pillText = !hasBridge || !voiceOn ? "VOICE OFF" : (gazeOn ? "VOICE + GAZE" : "VOICE ONLY");

        EditorGUI.DrawRect(box, new Color(0.055f, 0.075f, 0.11f, 0.88f));
        EditorGUI.DrawRect(new Rect(x, y, w, 4f), accent);

        GUI.Label(new Rect(x + 12f, y + 10f, w - 152f, 18f), card.Badge, _badgeStyle);
        Rect modePill = new Rect(x + w - 134f, y + 8f, 94f, 20f);
        EditorGUI.DrawRect(modePill, pillBg);
        GUI.Label(modePill, pillText, _btnStyle);
        if (GUI.Button(new Rect(x + w - 34f, y + 8f, 24f, 20f), "−", _btnStyle))
            _collapsed = true;

        GUI.Label(new Rect(x + 12f, y + 30f, w - 24f, 24f), card.Title, _titleStyle);
        GUI.Label(new Rect(x + 12f, y + 58f, w - 24f, 88f), card.BodyEn, _bodyStyle);
        GUI.Label(new Rect(x + 12f, y + 146f, w - 24f, 44f), card.BodyZh, _zhStyle);
        GUI.Label(new Rect(x + 12f, y + 196f, w - 24f, 20f), card.Footer, _footerStyle);

        Handles.EndGUI();
    }

    static void EnsureStyles()
    {
        if (_titleStyle != null) return;
        _badgeStyle = new GUIStyle(EditorStyles.miniBoldLabel)
        {
            fontSize = 10,
            normal = { textColor = new Color(0.56f, 0.90f, 0.92f) }
        };
        _titleStyle = new GUIStyle(EditorStyles.boldLabel)
        {
            fontSize = 14,
            wordWrap = true,
            normal = { textColor = new Color(0.97f, 0.98f, 1f) }
        };
        _bodyStyle = new GUIStyle(EditorStyles.label)
        {
            fontSize = 12,
            wordWrap = true,
            normal = { textColor = new Color(0.89f, 0.92f, 0.96f) }
        };
        _zhStyle = new GUIStyle(EditorStyles.label)
        {
            fontSize = 11,
            wordWrap = true,
            normal = { textColor = new Color(0.76f, 0.85f, 0.92f) }
        };
        _footerStyle = new GUIStyle(EditorStyles.miniLabel)
        {
            fontSize = 10,
            fontStyle = FontStyle.Italic,
            normal = { textColor = new Color(0.58f, 0.66f, 0.74f) }
        };
        _btnStyle = new GUIStyle(EditorStyles.miniBoldLabel)
        {
            alignment = TextAnchor.MiddleCenter,
            normal = { textColor = Color.white }
        };
    }
}
