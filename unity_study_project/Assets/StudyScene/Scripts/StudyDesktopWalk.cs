using UnityEngine;
#if ENABLE_INPUT_SYSTEM
using UnityEngine.InputSystem;
#endif
using UnityEngine.XR;

/// <summary>
/// Desktop exploration controller attached to the XR Origin (XR Rig).
/// Yields 100% control to OpenXR whenever a headset is active.
/// On desktop (no active headset):
/// - WASD / Arrow keys move horizontally relative to camera yaw (Shift sprints)
/// - Right-mouse-button drag rotates yaw/pitch
/// - Keys 0..4 smoothly teleport to ideal viewpoints facing each study room
/// </summary>
public class StudyDesktopWalk : MonoBehaviour
{
    public struct Viewpoint
    {
        public readonly Vector3 Position;
        public readonly Vector3 LookTarget;
        public readonly string Label;

        public Viewpoint(Vector3 position, Vector3 lookTarget, string label)
        {
            Position = position;
            LookTarget = lookTarget;
            Label = label;
        }
    }

    public static readonly Viewpoint[] RoomViewpoints =
    {
        new Viewpoint(new Vector3(0f, 0f, -11.4f),  new Vector3(0f, 1.15f, -7.8f),  "W0 Warm-Up"),
        new Viewpoint(new Vector3(-5.6f, 0f, -2.0f), new Vector3(-9.4f, 1.05f, -2.0f), "T1 Vases"),
        new Viewpoint(new Vector3(-7.5f, 0f, 4.1f),  new Vector3(-7.5f, 0.72f, 7.6f),  "T2 Sofa"),
        new Viewpoint(new Vector3(7.5f, 0f, 3.6f),   new Vector3(7.5f, 0.65f, 7.6f),   "T3 Chairs"),
        new Viewpoint(new Vector3(6.6f, 0f, -2.0f),  new Vector3(9.5f, 0.90f, -2.0f),  "T4 Desk"),
    };

    [Header("Movement")]
    public float moveSpeed = 3.2f;
    public float sprintSpeed = 6.0f;
    public float mouseSensitivity = 0.18f;
    public float minPitch = -75f;
    public float maxPitch = 75f;
    public float eyeHeight = 1.62f;
    public float teleportDuration = 0.35f;

    [Header("Rig References (auto-resolved if empty)")]
    public Transform cameraOffset;
    public Transform headCamera;

    [Header("Single-Scene Home Viewpoint")]
    public bool useHomeViewpoint = false;
    public Vector3 homePosition = Vector3.zero;
    public Vector3 homeLookTarget = new Vector3(0f, 1.15f, 3.0f);

    private bool _desktopInitialized;
    private float _yaw;
    private float _pitch;

    private bool _isTeleporting;
    private float _teleportElapsed;
    private Vector3 _teleportStartPos;
    private Vector3 _teleportEndPos;
    private float _teleportStartYaw;
    private float _teleportEndYaw;
    private float _teleportStartPitch;
    private float _teleportEndPitch;

    void Start()
    {
        if (XRSettings.isDeviceActive)
        {
            EnsureTrackedPoseDriverBindings();
            return;
        }

        InitializeDesktopRig();
    }

    private void EnsureTrackedPoseDriverBindings()
    {
#if ENABLE_INPUT_SYSTEM
        Camera childCam = GetComponentInChildren<Camera>(true);
        if (childCam == null)
            return;

        UnityEngine.InputSystem.XR.TrackedPoseDriver tpd = childCam.GetComponent<UnityEngine.InputSystem.XR.TrackedPoseDriver>();
        if (tpd == null)
            return;

        bool changed = false;
        if (tpd.positionInput.action == null || tpd.positionInput.action.bindings.Count == 0)
        {
            var posAction = new UnityEngine.InputSystem.InputAction("Position", UnityEngine.InputSystem.InputActionType.Value, "<XRHMD>/centerEyePosition", expectedControlType: "Vector3");
            tpd.positionInput = new UnityEngine.InputSystem.InputActionProperty(posAction);
            changed = true;
        }
        if (tpd.rotationInput.action == null || tpd.rotationInput.action.bindings.Count == 0)
        {
            var rotAction = new UnityEngine.InputSystem.InputAction("Rotation", UnityEngine.InputSystem.InputActionType.Value, "<XRHMD>/centerEyeRotation", expectedControlType: "Quaternion");
            tpd.rotationInput = new UnityEngine.InputSystem.InputActionProperty(rotAction);
            changed = true;
        }
        if (tpd.trackingStateInput.action == null || tpd.trackingStateInput.action.bindings.Count == 0)
        {
            var stateAction = new UnityEngine.InputSystem.InputAction("Tracking State", UnityEngine.InputSystem.InputActionType.Value, "<XRHMD>/trackingState", expectedControlType: "Integer");
            tpd.trackingStateInput = new UnityEngine.InputSystem.InputActionProperty(stateAction);
            changed = true;
        }

        if (changed)
        {
            tpd.trackingType = UnityEngine.InputSystem.XR.TrackedPoseDriver.TrackingType.RotationAndPosition;
            tpd.updateType = UnityEngine.InputSystem.XR.TrackedPoseDriver.UpdateType.UpdateAndBeforeRender;
            tpd.enabled = false;
            tpd.enabled = true;
        }
#endif
    }

    void Update()
    {
        if (XRSettings.isDeviceActive)
            return;

        if (!_desktopInitialized)
            InitializeDesktopRig();

        HandleTeleportHotkeys();

        if (_isTeleporting)
        {
            _teleportElapsed += Time.deltaTime;
            float u = teleportDuration > 0.001f ? Mathf.Clamp01(_teleportElapsed / teleportDuration) : 1f;
            float s = u * u * (3f - 2f * u);
            transform.position = Vector3.Lerp(_teleportStartPos, _teleportEndPos, s);
            _yaw = Mathf.LerpAngle(_teleportStartYaw, _teleportEndYaw, s);
            _pitch = Mathf.Lerp(_teleportStartPitch, _teleportEndPitch, s);
            if (u >= 1f)
                _isTeleporting = false;
        }

        if (ReadLookDelta(out Vector2 lookDelta))
        {
            _isTeleporting = false;
            _yaw += lookDelta.x * mouseSensitivity;
            _pitch = Mathf.Clamp(_pitch - lookDelta.y * mouseSensitivity, minPitch, maxPitch);
        }

        Vector2 moveInput = ReadMoveInput();
        if (moveInput.sqrMagnitude > 0.0001f)
        {
            _isTeleporting = false;
            float speed = IsSprintHeld() ? sprintSpeed : moveSpeed;
            Vector3 forward = Quaternion.Euler(0f, _yaw, 0f) * Vector3.forward;
            Vector3 right = Quaternion.Euler(0f, _yaw, 0f) * Vector3.right;
            Vector3 delta = (forward * moveInput.y + right * moveInput.x);
            if (delta.sqrMagnitude > 1f)
                delta.Normalize();
            transform.position += delta * (speed * Time.deltaTime);
        }

        ApplyOrientation();
    }

    void LateUpdate()
    {
        if (XRSettings.isDeviceActive || !_desktopInitialized)
            return;

        // Re-apply pitch after any TrackedPoseDriver update when running purely on desktop.
        if (cameraOffset != null)
        {
            Vector3 offsetPos = cameraOffset.localPosition;
            if (!Mathf.Approximately(offsetPos.y, eyeHeight))
            {
                offsetPos.y = eyeHeight;
                cameraOffset.localPosition = offsetPos;
            }
        }
        ApplyOrientation();
    }

    public void TeleportToRoom(int index, bool instant = false)
    {
        if (index < 0 || index >= RoomViewpoints.Length)
            return;

        Viewpoint vp = RoomViewpoints[index];
        TeleportToPose(vp.Position, vp.LookTarget, instant);
    }

    public void TeleportToHome(bool instant = false)
    {
        TeleportToPose(homePosition, homeLookTarget, instant);
    }

    private void TeleportToPose(Vector3 targetPos, Vector3 lookTarget, bool instant)
    {
        Vector3 eyePos = targetPos + new Vector3(0f, eyeHeight, 0f);
        Vector3 dir = (lookTarget - eyePos).normalized;
        float targetYaw = Mathf.Atan2(dir.x, dir.z) * Mathf.Rad2Deg;
        float targetPitch = Mathf.Clamp(-Mathf.Asin(Mathf.Clamp(dir.y, -1f, 1f)) * Mathf.Rad2Deg, minPitch, maxPitch);

        if (instant || teleportDuration <= 0.001f)
        {
            _isTeleporting = false;
            transform.position = targetPos;
            _yaw = targetYaw;
            _pitch = targetPitch;
            ApplyOrientation();
            return;
        }

        _isTeleporting = true;
        _teleportElapsed = 0f;
        _teleportStartPos = transform.position;
        _teleportEndPos = targetPos;
        _teleportStartYaw = _yaw;
        _teleportEndYaw = targetYaw;
        _teleportStartPitch = _pitch;
        _teleportEndPitch = targetPitch;
    }

    public void SyncFromTransform()
    {
        _isTeleporting = false;
        _yaw = transform.eulerAngles.y;
    }

    private void InitializeDesktopRig()
    {
        if (cameraOffset == null)
        {
            Transform found = transform.Find("Camera Offset");
            cameraOffset = found != null ? found : null;
        }

        if (headCamera == null)
        {
            Camera childCam = GetComponentInChildren<Camera>(true);
            if (childCam != null)
                headCamera = childCam.transform;
            else if (Camera.main != null)
                headCamera = Camera.main.transform;
        }

        if (cameraOffset != null)
        {
            Vector3 p = cameraOffset.localPosition;
            cameraOffset.localPosition = new Vector3(p.x, eyeHeight, p.z);
        }

        _yaw = transform.eulerAngles.y;
        if (headCamera != null)
        {
            float rawPitch = headCamera.localEulerAngles.x;
            if (rawPitch > 180f)
                rawPitch -= 360f;
            _pitch = Mathf.Clamp(rawPitch, minPitch, maxPitch);
        }

        _desktopInitialized = true;
    }

    private void ApplyOrientation()
    {
        transform.rotation = Quaternion.Euler(0f, _yaw, 0f);
        if (headCamera != null)
        {
            headCamera.localRotation = Quaternion.Euler(_pitch, 0f, 0f);
            headCamera.localPosition = Vector3.zero;
        }
    }

    private void HandleTeleportHotkeys()
    {
#if ENABLE_INPUT_SYSTEM
        Keyboard kb = Keyboard.current;
        if (kb == null)
            return;

        if (useHomeViewpoint)
        {
            if (kb.rKey.wasPressedThisFrame || kb.digit0Key.wasPressedThisFrame || kb.numpad0Key.wasPressedThisFrame)
                TeleportToHome();
            return;
        }

        if (kb.digit0Key.wasPressedThisFrame || kb.numpad0Key.wasPressedThisFrame) TeleportToRoom(0);
        else if (kb.digit1Key.wasPressedThisFrame || kb.numpad1Key.wasPressedThisFrame) TeleportToRoom(1);
        else if (kb.digit2Key.wasPressedThisFrame || kb.numpad2Key.wasPressedThisFrame) TeleportToRoom(2);
        else if (kb.digit3Key.wasPressedThisFrame || kb.numpad3Key.wasPressedThisFrame) TeleportToRoom(3);
        else if (kb.digit4Key.wasPressedThisFrame || kb.numpad4Key.wasPressedThisFrame) TeleportToRoom(4);
#elif ENABLE_LEGACY_INPUT_MANAGER
        if (useHomeViewpoint)
        {
            if (Input.GetKeyDown(KeyCode.R) || Input.GetKeyDown(KeyCode.Alpha0) || Input.GetKeyDown(KeyCode.Keypad0))
                TeleportToHome();
            return;
        }

        if (Input.GetKeyDown(KeyCode.Alpha0) || Input.GetKeyDown(KeyCode.Keypad0)) TeleportToRoom(0);
        else if (Input.GetKeyDown(KeyCode.Alpha1) || Input.GetKeyDown(KeyCode.Keypad1)) TeleportToRoom(1);
        else if (Input.GetKeyDown(KeyCode.Alpha2) || Input.GetKeyDown(KeyCode.Keypad2)) TeleportToRoom(2);
        else if (Input.GetKeyDown(KeyCode.Alpha3) || Input.GetKeyDown(KeyCode.Keypad3)) TeleportToRoom(3);
        else if (Input.GetKeyDown(KeyCode.Alpha4) || Input.GetKeyDown(KeyCode.Keypad4)) TeleportToRoom(4);
#endif
    }

    private Vector2 ReadMoveInput()
    {
#if ENABLE_INPUT_SYSTEM
        Keyboard kb = Keyboard.current;
        if (kb == null)
            return Vector2.zero;

        float x = 0f;
        float y = 0f;
        if (kb.aKey.isPressed || kb.leftArrowKey.isPressed) x -= 1f;
        if (kb.dKey.isPressed || kb.rightArrowKey.isPressed) x += 1f;
        if (kb.sKey.isPressed || kb.downArrowKey.isPressed) y -= 1f;
        if (kb.wKey.isPressed || kb.upArrowKey.isPressed) y += 1f;
        return new Vector2(x, y);
#elif ENABLE_LEGACY_INPUT_MANAGER
        float x = 0f;
        float y = 0f;
        if (Input.GetKey(KeyCode.A) || Input.GetKey(KeyCode.LeftArrow)) x -= 1f;
        if (Input.GetKey(KeyCode.D) || Input.GetKey(KeyCode.RightArrow)) x += 1f;
        if (Input.GetKey(KeyCode.S) || Input.GetKey(KeyCode.DownArrow)) y -= 1f;
        if (Input.GetKey(KeyCode.W) || Input.GetKey(KeyCode.UpArrow)) y += 1f;
        return new Vector2(x, y);
#else
        return Vector2.zero;
#endif
    }

    private bool IsSprintHeld()
    {
#if ENABLE_INPUT_SYSTEM
        Keyboard kb = Keyboard.current;
        return kb != null && (kb.leftShiftKey.isPressed || kb.rightShiftKey.isPressed);
#elif ENABLE_LEGACY_INPUT_MANAGER
        return Input.GetKey(KeyCode.LeftShift) || Input.GetKey(KeyCode.RightShift);
#else
        return false;
#endif
    }

    private bool ReadLookDelta(out Vector2 delta)
    {
#if ENABLE_INPUT_SYSTEM
        Mouse mouse = Mouse.current;
        if (mouse != null && mouse.rightButton.isPressed)
        {
            delta = mouse.delta.ReadValue();
            return true;
        }
        delta = Vector2.zero;
        return false;
#elif ENABLE_LEGACY_INPUT_MANAGER
        if (Input.GetMouseButton(1))
        {
            delta = new Vector2(Input.GetAxis("Mouse X") * 10f, Input.GetAxis("Mouse Y") * 10f);
            return true;
        }
        delta = Vector2.zero;
        return false;
#else
        delta = Vector2.zero;
        return false;
#endif
    }
}
