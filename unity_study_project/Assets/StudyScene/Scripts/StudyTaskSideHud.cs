using System;
using System.Reflection;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.UI;
using UnityEngine.XR;
#if ENABLE_INPUT_SYSTEM
using UnityEngine.InputSystem;
#endif

/// <summary>
/// Ergonomic floating side-of-character task instruction HUD for VR and 2D Play mode.
///
/// - In VR (headset active): spawns a crisp World-Space UI panel floating gently to the
///   user's left side (~30° left, 1.2 m away, slightly below eye level). Uses a lazy-follow
///   deadzone (42° yaw / 0.45 m translation) so the card stays rock-steady when you glance
///   left to read it, never blocks center gaze, and causes zero motion sickness.
/// - On 2D Desktop Play mode: docks cleanly as a compact translucent side card on the
///   top-left of the screen (click-through, press H to toggle).
/// - Zero colliders, Ignore Raycast layer, and UGUI-only components so gaze raycasts never hit it.
/// </summary>
public class StudyTaskSideHud : MonoBehaviour
{
    public readonly struct TaskCard
    {
        public readonly string Badge;
        public readonly string Title;
        public readonly string BodyEn;
        public readonly string BodyZh;
        public readonly string Footer;

        public TaskCard(string badge, string title, string bodyEn, string bodyZh, string footer)
        {
            Badge = badge;
            Title = title;
            BodyEn = bodyEn;
            BodyZh = bodyZh;
            Footer = footer;
        }
    }

    [Header("Task Identification")]
    public string taskId = "";

    [Header("VR Side Placement (Lazy Body-Locked)")]
    public float vrDistance = 1.22f;
    public float vrLeftAngleDeg = 31f;
    public float vrVerticalOffset = -0.10f;
    public float vrInwardTiltDeg = 0f;
    public float yawDeadzoneDeg = 42f;
    public float moveDeadzoneMeters = 0.45f;
    public float followSmoothTime = 0.22f;

    const int IgnoreRaycastLayer = 2;

    private GameObject _canvasGo;
    private Canvas _canvas;
    private Text _modeBadgeText;
    private Image _modeBadgeBg;
    private Image _accentBar;
    private bool _visible = true;
    private bool _isVrCanvas;
    private bool _anchorReady;
    private Vector3 _anchorPos;
    private float _anchorYaw;
    private Vector3 _velPos;
    private float _nextModePoll;

    // Optional reflection access to GazeVoiceBridge (Editor assembly) for live Gaze ON/OFF status.
    private static bool _bridgeLookedUp;
    private static PropertyInfo _propVoiceIsOn;
    private static PropertyInfo _propVoiceGazeOn;

    public static TaskCard GetCard(string rawTaskId, string sceneName = "")
    {
        string id = ResolveTaskId(rawTaskId, sceneName);
        switch (id)
        {
            case "T1":
                return new TaskCard(
                    "TASK 1 · VASES",
                    "Resize & Rotate the Middle Vase",
                    "• Rotate ONLY the middle white vase 90°\n" +
                    "• Scale it 1.5x taller\n" +
                    "• Leave the left and right vases unchanged",
                    "任务1：只将中间白色花瓶旋转90°并拉高1.5倍（左右花瓶不动）",
                    "Speak naturally · Say \"Undo\" anytime");
            case "T2":
                return new TaskCard(
                    "TASK 2 · SOFA",
                    "Recolor Cushions & Sofa Frame",
                    "• Left cushion → Red\n" +
                    "• Middle cushion → Yellow\n" +
                    "• Right cushion → Blue\n" +
                    "• Outer sofa frame → Deep Green",
                    "任务2：三个坐垫依次改为红、黄、蓝，沙发外框改为深绿色",
                    "Speak naturally · Say \"Undo\" anytime");
            case "T3":
                return new TaskCard(
                    "TASK 3 · CHAIRS",
                    "Move Beige Chairs to Coffee Table",
                    "• Move ONLY the 2 warm-beige chairs\n" +
                    "• Place them flanking & facing the coffee table\n" +
                    "• Leave the 2 dark-blue chairs unchanged",
                    "任务3：只将两把米色椅子移到咖啡桌两侧并面向桌子（蓝色椅子不动）",
                    "Speak naturally · Say \"Undo\" anytime");
            case "T4":
                return new TaskCard(
                    "TASK 4 · DESK",
                    "Create & Place a Desk Lamp",
                    "• Create a small warm modern desk lamp\n" +
                    "• Place it flush on the empty right corner\n" +
                    "  of the study desk (no gap or clipping)",
                    "任务4：创建一个现代小台灯，平整放在书桌右侧空角上",
                    "Speak naturally · Say \"Undo\" anytime");
            default:
                return new TaskCard(
                    "WARM-UP · PRACTICE",
                    "Try Voice Editing & Walking",
                    "1. Change the sphere color (\"Make this blue\")\n" +
                    "2. Rotate or scale the cube (\"Rotate 45°\")\n" +
                    "3. Say \"Undo\" to revert · Try \"Walk there\"",
                    "热身练习：改球颜色 · 旋转/缩放方块 · 说“撤销” · 试说“走到那里”",
                    "Not scored · Take your time to get comfortable");
        }
    }

    public static string ResolveTaskId(string rawTaskId, string sceneName = "")
    {
        string src = !string.IsNullOrWhiteSpace(rawTaskId) ? rawTaskId.Trim().ToUpperInvariant() : "";
        if (src == "W0" || src == "T1" || src == "T2" || src == "T3" || src == "T4")
            return src;
        string s = (sceneName ?? "").ToUpperInvariant();
        if (s.Contains("T1") || s.Contains("VASE")) return "T1";
        if (s.Contains("T2") || s.Contains("SOFA")) return "T2";
        if (s.Contains("T3") || s.Contains("CHAIR")) return "T3";
        if (s.Contains("T4") || s.Contains("DESK")) return "T4";
        return "W0";
    }

    void Start()
    {
        if (Application.isBatchMode)
            return;
        BuildHud(XRSettings.isDeviceActive);
    }

    void OnDestroy()
    {
        if (_canvasGo != null)
            Destroy(_canvasGo);
    }

    /// <summary>
    /// Instantiates the world-space VR side HUD at a given head pose for Editor/QA preview.
    /// Returns the created temporary Canvas GameObject so the caller can clean it up.
    /// </summary>
    public GameObject BuildPreviewHud(Vector3 headPos, float headYawDeg, bool gazeOn, bool voiceOn = true)
    {
        BuildHud(true);
        _anchorReady = true;
        _anchorPos = headPos;
        _anchorYaw = headYawDeg;
        ComputeSidePose(headPos, headYawDeg, out Vector3 pos, out Quaternion rot);
        _canvasGo.transform.position = pos;
        _canvasGo.transform.rotation = rot;
        ApplyModalityStyle(voiceOn, gazeOn);
        return _canvasGo;
    }

    void Update()
    {
        if (Application.isBatchMode)
            return;

        // Allow toggling the side panel on desktop with 'H'.
        if (!XRSettings.isDeviceActive && ToggleKeyPressed())
        {
            _visible = !_visible;
            if (_canvasGo != null)
                _canvasGo.SetActive(_visible);
        }

        // Rebuild cleanly if XR switches on after Start().
        bool xrNow = XRSettings.isDeviceActive;
        if (_canvasGo == null || _isVrCanvas != xrNow)
            BuildHud(xrNow);

        if (Time.unscaledTime >= _nextModePoll)
        {
            _nextModePoll = Time.unscaledTime + 0.35f;
            RefreshModalityBadge();
        }
    }

    void LateUpdate()
    {
        if (!_visible || !_isVrCanvas || _canvasGo == null)
            return;

        Camera head = ResolveHeadCamera();
        if (head == null)
            return;

        Transform eye = head.transform;
        Vector3 flatForward = new Vector3(eye.forward.x, 0f, eye.forward.z);
        if (flatForward.sqrMagnitude < 0.001f)
            flatForward = Vector3.forward;
        flatForward.Normalize();
        float headYaw = Mathf.Atan2(flatForward.x, flatForward.z) * Mathf.Rad2Deg;

        if (!_anchorReady)
        {
            _anchorReady = true;
            _anchorPos = eye.position;
            _anchorYaw = headYaw;
            PlacePanelInstant(eye);
            return;
        }

        float yawDelta = Mathf.Abs(Mathf.DeltaAngle(_anchorYaw, headYaw));
        float distDelta = Vector3.Distance(
            new Vector3(_anchorPos.x, 0f, _anchorPos.z),
            new Vector3(eye.position.x, 0f, eye.position.z));

        // Only re-anchor when the user turns or walks substantially — stays rock-steady while glancing left!
        if (yawDelta > yawDeadzoneDeg || distDelta > moveDeadzoneMeters)
        {
            _anchorYaw = Mathf.LerpAngle(_anchorYaw, headYaw, Mathf.Clamp01(Time.deltaTime * 4.5f));
            _anchorPos = Vector3.Lerp(_anchorPos, eye.position, Mathf.Clamp01(Time.deltaTime * 5.0f));
        }
        else
        {
            // Gently track vertical eye height without jittering horizontal reading position.
            _anchorPos.y = Mathf.Lerp(_anchorPos.y, eye.position.y, Mathf.Clamp01(Time.deltaTime * 3.0f));
        }

        ComputeSidePose(_anchorPos, _anchorYaw, out Vector3 targetPos, out Quaternion targetRot);
        _canvasGo.transform.position = Vector3.SmoothDamp(_canvasGo.transform.position, targetPos, ref _velPos, followSmoothTime);
        _canvasGo.transform.rotation = Quaternion.Slerp(_canvasGo.transform.rotation, targetRot, Mathf.Clamp01(Time.deltaTime * 7.0f));
    }

    private void PlacePanelInstant(Transform eye)
    {
        ComputeSidePose(_anchorPos, _anchorYaw, out Vector3 pos, out Quaternion rot);
        _canvasGo.transform.position = pos;
        _canvasGo.transform.rotation = rot;
    }

    private void ComputeSidePose(Vector3 originPos, float yawDeg, out Vector3 pos, out Quaternion rot)
    {
        Quaternion leftDir = Quaternion.Euler(0f, yawDeg - vrLeftAngleDeg, 0f);
        Vector3 dir = leftDir * Vector3.forward;
        pos = originPos + dir * vrDistance + new Vector3(0f, vrVerticalOffset, 0f);
        // LookRotation(pos - originPos) aligns UGUI's readable -Z face squarely toward the user's eyes.
        Quaternion faceUser = Quaternion.LookRotation(pos - originPos, Vector3.up);
        rot = faceUser * Quaternion.Euler(0f, vrInwardTiltDeg, 0f);
    }

    private Camera ResolveHeadCamera()
    {
        Camera cam = GetComponentInChildren<Camera>(true);
        if (cam != null && cam.isActiveAndEnabled)
            return cam;
        return Camera.main;
    }

    private void BuildHud(bool worldSpaceVr)
    {
        if (_canvasGo != null)
            Destroy(_canvasGo);

        _isVrCanvas = worldSpaceVr;
        _anchorReady = false;

        TaskCard card = GetCard(taskId, SceneManager.GetActiveScene().name);
        Font uiFont = LoadUiFont();

        _canvasGo = new GameObject("StudyTaskSideHud_Canvas");
        _canvasGo.hideFlags = HideFlags.DontSave;
        _canvasGo.layer = IgnoreRaycastLayer;
        // Parent under the XR Rig when in VR so GazeVoiceVR.Skip() always ignores it too.
        _canvasGo.transform.SetParent(transform, false);

        _canvas = _canvasGo.AddComponent<Canvas>();
        if (worldSpaceVr)
        {
            _canvas.renderMode = RenderMode.WorldSpace;
            RectTransform rt = _canvasGo.GetComponent<RectTransform>();
            rt.sizeDelta = new Vector2(560f, 390f);
            rt.localScale = Vector3.one * 0.00105f; // ~0.59 m x 0.41 m at 1.22 m distance
        }
        else
        {
            _canvas.renderMode = RenderMode.ScreenSpaceOverlay;
            _canvas.sortingOrder = 50;
            CanvasScaler scaler = _canvasGo.AddComponent<CanvasScaler>();
            scaler.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
            scaler.referenceResolution = new Vector2(1920f, 1080f);
            scaler.matchWidthOrHeight = 0.5f;
        }

        // Main card container
        GameObject panelGo = NewUiObject("Card", _canvasGo.transform);
        Image panelBg = panelGo.AddComponent<Image>();
        panelBg.color = new Color(0.055f, 0.075f, 0.110f, worldSpaceVr ? 0.92f : 0.86f);
        panelBg.raycastTarget = false;
        RectTransform panelRt = panelGo.GetComponent<RectTransform>();
        if (worldSpaceVr)
        {
            panelRt.anchorMin = Vector2.zero;
            panelRt.anchorMax = Vector2.one;
            panelRt.offsetMin = Vector2.zero;
            panelRt.offsetMax = Vector2.zero;
        }
        else
        {
            panelRt.anchorMin = new Vector2(0f, 1f);
            panelRt.anchorMax = new Vector2(0f, 1f);
            panelRt.pivot = new Vector2(0f, 1f);
            panelRt.anchoredPosition = new Vector2(22f, -22f);
            panelRt.sizeDelta = new Vector2(410f, 290f);
        }

        // Top accent bar
        GameObject accentGo = NewUiObject("AccentBar", panelGo.transform);
        _accentBar = accentGo.AddComponent<Image>();
        _accentBar.color = new Color(0.18f, 0.82f, 0.78f, 1f);
        _accentBar.raycastTarget = false;
        RectTransform accentRt = accentGo.GetComponent<RectTransform>();
        accentRt.anchorMin = new Vector2(0f, 1f);
        accentRt.anchorMax = new Vector2(1f, 1f);
        accentRt.pivot = new Vector2(0.5f, 1f);
        accentRt.anchoredPosition = Vector2.zero;
        accentRt.sizeDelta = new Vector2(0f, 6f);

        float pad = worldSpaceVr ? 26f : 18f;
        float topY = worldSpaceVr ? -22f : -16f;

        // Task badge (top-left)
        Text badge = AddLabel("TaskBadge", panelGo.transform, uiFont, card.Badge,
            worldSpaceVr ? 20 : 15, FontStyle.Bold, new Color(0.58f, 0.90f, 0.92f, 1f), TextAnchor.MiddleLeft);
        RectTransform badgeRt = badge.rectTransform;
        badgeRt.anchorMin = new Vector2(0f, 1f);
        badgeRt.anchorMax = new Vector2(0.62f, 1f);
        badgeRt.pivot = new Vector2(0f, 1f);
        badgeRt.anchoredPosition = new Vector2(pad, topY);
        badgeRt.sizeDelta = new Vector2(-pad, worldSpaceVr ? 30f : 24f);

        // Live Modality Pill (top-right: VOICE + GAZE vs VOICE ONLY)
        GameObject pillGo = NewUiObject("ModePill", panelGo.transform);
        _modeBadgeBg = pillGo.AddComponent<Image>();
        _modeBadgeBg.color = new Color(0.10f, 0.36f, 0.38f, 0.95f);
        _modeBadgeBg.raycastTarget = false;
        RectTransform pillRt = pillGo.GetComponent<RectTransform>();
        pillRt.anchorMin = new Vector2(1f, 1f);
        pillRt.anchorMax = new Vector2(1f, 1f);
        pillRt.pivot = new Vector2(1f, 1f);
        pillRt.anchoredPosition = new Vector2(-pad, topY + 2f);
        pillRt.sizeDelta = new Vector2(worldSpaceVr ? 176f : 134f, worldSpaceVr ? 32f : 24f);

        _modeBadgeText = AddLabel("ModeText", pillGo.transform, uiFont, "VOICE + GAZE",
            worldSpaceVr ? 17 : 13, FontStyle.Bold, Color.white, TextAnchor.MiddleCenter);
        StretchFill(_modeBadgeText.rectTransform);

        // Title
        Text title = AddLabel("Title", panelGo.transform, uiFont, card.Title,
            worldSpaceVr ? 30 : 21, FontStyle.Bold, new Color(0.97f, 0.98f, 1f, 1f), TextAnchor.UpperLeft);
        RectTransform titleRt = title.rectTransform;
        titleRt.anchorMin = new Vector2(0f, 1f);
        titleRt.anchorMax = new Vector2(1f, 1f);
        titleRt.pivot = new Vector2(0.5f, 1f);
        titleRt.anchoredPosition = new Vector2(0f, worldSpaceVr ? -62f : -46f);
        titleRt.sizeDelta = new Vector2(-pad * 2f, worldSpaceVr ? 44f : 32f);

        // English bullet body
        Text bodyEn = AddLabel("BodyEn", panelGo.transform, uiFont, card.BodyEn,
            worldSpaceVr ? 23 : 16, FontStyle.Normal, new Color(0.89f, 0.92f, 0.96f, 1f), TextAnchor.UpperLeft);
        bodyEn.lineSpacing = 1.22f;
        RectTransform bodyEnRt = bodyEn.rectTransform;
        bodyEnRt.anchorMin = new Vector2(0f, 1f);
        bodyEnRt.anchorMax = new Vector2(1f, 1f);
        bodyEnRt.pivot = new Vector2(0.5f, 1f);
        bodyEnRt.anchoredPosition = new Vector2(0f, worldSpaceVr ? -114f : -84f);
        bodyEnRt.sizeDelta = new Vector2(-pad * 2f, worldSpaceVr ? 148f : 108f);

        // Chinese subtitle line
        Text bodyZh = AddLabel("BodyZh", panelGo.transform, uiFont, card.BodyZh,
            worldSpaceVr ? 20 : 14, FontStyle.Normal, new Color(0.76f, 0.85f, 0.92f, 0.96f), TextAnchor.UpperLeft);
        bodyZh.lineSpacing = 1.18f;
        RectTransform bodyZhRt = bodyZh.rectTransform;
        bodyZhRt.anchorMin = new Vector2(0f, 0f);
        bodyZhRt.anchorMax = new Vector2(1f, 0f);
        bodyZhRt.pivot = new Vector2(0.5f, 0f);
        bodyZhRt.anchoredPosition = new Vector2(0f, worldSpaceVr ? 56f : 42f);
        bodyZhRt.sizeDelta = new Vector2(-pad * 2f, worldSpaceVr ? 62f : 46f);

        // Footer hint
        string footerStr = worldSpaceVr ? card.Footer : card.Footer + " · Press H to hide";
        Text footer = AddLabel("Footer", panelGo.transform, uiFont, footerStr,
            worldSpaceVr ? 16 : 12, FontStyle.Italic, new Color(0.58f, 0.66f, 0.74f, 0.92f), TextAnchor.LowerLeft);
        RectTransform footerRt = footer.rectTransform;
        footerRt.anchorMin = new Vector2(0f, 0f);
        footerRt.anchorMax = new Vector2(1f, 0f);
        footerRt.pivot = new Vector2(0.5f, 0f);
        footerRt.anchoredPosition = new Vector2(0f, worldSpaceVr ? 18f : 14f);
        footerRt.sizeDelta = new Vector2(-pad * 2f, worldSpaceVr ? 28f : 22f);

        _canvasGo.SetActive(_visible);
        RefreshModalityBadge();
    }

    private void RefreshModalityBadge()
    {
        if (_modeBadgeText == null || _modeBadgeBg == null)
            return;
        if (!TryReadBridgeVoiceState(out bool voiceOn, out bool gazeOn))
            return;
        ApplyModalityStyle(voiceOn, gazeOn);
    }

    private void ApplyModalityStyle(bool voiceOn, bool gazeOn)
    {
        if (_modeBadgeText == null || _modeBadgeBg == null)
            return;
        if (!voiceOn)
        {
            _modeBadgeText.text = "VOICE OFF";
            _modeBadgeBg.color = new Color(0.24f, 0.27f, 0.32f, 0.95f);
            if (_accentBar != null) _accentBar.color = new Color(0.45f, 0.52f, 0.60f, 1f);
        }
        else if (gazeOn)
        {
            _modeBadgeText.text = "VOICE + GAZE";
            _modeBadgeBg.color = new Color(0.08f, 0.44f, 0.46f, 0.96f);
            if (_accentBar != null) _accentBar.color = new Color(0.18f, 0.84f, 0.80f, 1f);
        }
        else
        {
            _modeBadgeText.text = "VOICE ONLY";
            _modeBadgeBg.color = new Color(0.56f, 0.35f, 0.10f, 0.96f);
            if (_accentBar != null) _accentBar.color = new Color(0.95f, 0.66f, 0.24f, 1f);
        }
    }

    public static bool TryReadBridgeVoiceState(out bool voiceOn, out bool gazeOn)
    {
        voiceOn = false;
        gazeOn = true;
        if (!_bridgeLookedUp)
        {
            _bridgeLookedUp = true;
            foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
            {
                Type t = asm.GetType("GazeVoiceBridge");
                if (t == null) continue;
                const BindingFlags flags = BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic;
                _propVoiceIsOn = t.GetProperty("VoiceIsOn", flags);
                _propVoiceGazeOn = t.GetProperty("VoiceGazeOn", flags);
                break;
            }
        }
        if (_propVoiceIsOn == null || _propVoiceGazeOn == null)
            return false;
        try
        {
            voiceOn = (bool)_propVoiceIsOn.GetValue(null);
            gazeOn = (bool)_propVoiceGazeOn.GetValue(null);
            return true;
        }
        catch
        {
            return false;
        }
    }

    private static Font LoadUiFont()
    {
        try
        {
            Font osFont = Font.CreateDynamicFontFromOSFont(
                new[] { "Microsoft YaHei", "PingFang SC", "Segoe UI", "Helvetica Neue", "Arial" },
                32);
            if (osFont != null)
                return osFont;
        }
        catch
        {
            // Fall back cleanly to Unity's built-in font on headless platforms.
        }
        return Resources.GetBuiltinResource<Font>("LegacyRuntime.ttf");
    }

    private static GameObject NewUiObject(string name, Transform parent)
    {
        var go = new GameObject(name);
        go.layer = IgnoreRaycastLayer;
        go.transform.SetParent(parent, false);
        go.AddComponent<RectTransform>();
        return go;
    }

    private static Text AddLabel(string name, Transform parent, Font font, string content,
        int fontSize, FontStyle style, Color color, TextAnchor align)
    {
        GameObject go = NewUiObject(name, parent);
        Text txt = go.AddComponent<Text>();
        txt.font = font;
        txt.text = content;
        txt.fontSize = fontSize;
        txt.fontStyle = style;
        txt.color = color;
        txt.alignment = align;
        txt.horizontalOverflow = HorizontalWrapMode.Wrap;
        txt.verticalOverflow = VerticalWrapMode.Overflow;
        txt.raycastTarget = false;
        return txt;
    }

    private static void StretchFill(RectTransform rt)
    {
        rt.anchorMin = Vector2.zero;
        rt.anchorMax = Vector2.one;
        rt.offsetMin = Vector2.zero;
        rt.offsetMax = Vector2.zero;
    }

    private static bool ToggleKeyPressed()
    {
#if ENABLE_INPUT_SYSTEM
        Keyboard kb = Keyboard.current;
        return kb != null && kb.hKey.wasPressedThisFrame;
#elif ENABLE_LEGACY_INPUT_MANAGER
        return Input.GetKeyDown(KeyCode.H);
#else
        return false;
#endif
    }
}
