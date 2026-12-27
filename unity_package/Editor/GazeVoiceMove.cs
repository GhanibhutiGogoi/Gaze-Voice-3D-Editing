using System;
using System.Linq;
using System.Text.RegularExpressions;
using Newtonsoft.Json.Linq;
using UnityEditor;
using UnityEngine;
using UnityEngine.XR;

// Smooth, hands-free locomotion for GazeVoice across VR Play mode (XR Origin),
// Desktop Play mode (first-person rig), and Desktop Edit mode (SceneView camera).
// Never records Undo steps so walking never pollutes the scene edit history.
[InitializeOnLoad]
internal static class GazeVoiceMove
{
    const float DefaultSpeed = 2.2f;
    const float MinSpeed = 0.5f;
    const float MaxSpeed = 15.0f;
    const float DefaultDistance = 2.0f;
    const float MinDistance = 0.1f;
    const float MaxDistance = 50.0f;
    const float DefaultTurnDuration = 0.45f;
    const float MinDuration = 0.25f;
    const float MaxDuration = 12.0f;
    const float DefaultObjectStandoffPlay = 1.35f;
    const float DefaultTargetStandoffPlay = 1.2f;
    const float DefaultObjectStandoffEdit = 1.5f;
    const float DefaultTargetStandoffEdit = 1.6f;
    const float EyeHeight = 1.62f;

    static readonly Regex FloorNameRegex = new Regex(
        "floor|ground|terrain|plane|rug|carpet|paving|courtyard|path|grass|apron|lawn|deck|walkway",
        RegexOptions.IgnoreCase | RegexOptions.Compiled);

    sealed class WalkState
    {
        public bool Playing;
        public bool VrHeadset;
        public double StartTime;
        public double Duration;

        // Play mode
        public Transform Rig;
        public Camera Head;
        public Vector3 StartRigPos;
        public Vector3 EndRigPos;
        public bool RotateRig;
        public float StartYaw;
        public float EndYaw;
        public float TurnTotalDeg;
        public float TurnAppliedDeg;

        // Edit mode (SceneView)
        public SceneView View;
        public Vector3 StartEye;
        public Vector3 EndEye;
        public Quaternion StartRot;
        public Quaternion EndRot;
        public float StartDist;
        public float EndDist;
        public float SizeRatio;
    }

    static WalkState active;

    static GazeVoiceMove()
    {
        if (Application.isBatchMode) return;
        EditorApplication.playModeStateChanged += _ => Clear();
        AssemblyReloadEvents.beforeAssemblyReload += Clear;
    }

    static void Clear()
    {
        active = null;
    }

    internal static object Stop()
    {
        bool wasWalking = active != null;
        active = null;
        return new { ok = true, stopped = wasWalking };
    }

    internal static void Tick()
    {
        var state = active;
        if (state == null) return;

        if (state.Playing != EditorApplication.isPlaying)
        {
            active = null;
            return;
        }

        double elapsed = EditorApplication.timeSinceStartup - state.StartTime;
        float u = state.Duration > 0.001 ? Mathf.Clamp01((float)(elapsed / state.Duration)) : 1f;
        float s = u * u * (3f - 2f * u);

        if (state.Playing)
        {
            if (state.Rig == null)
            {
                active = null;
                return;
            }
            if (state.VrHeadset)
            {
                state.Rig.position = Vector3.Lerp(state.StartRigPos, state.EndRigPos, s);
                if (state.RotateRig && state.Head != null)
                {
                    float desiredDeg = state.TurnTotalDeg * s;
                    float deltaDeg = desiredDeg - state.TurnAppliedDeg;
                    if (Mathf.Abs(deltaDeg) > 0.0001f)
                    {
                        state.Rig.RotateAround(state.Head.transform.position, Vector3.up, deltaDeg);
                        state.TurnAppliedDeg = desiredDeg;
                    }
                }
            }
            else
            {
                state.Rig.position = Vector3.Lerp(state.StartRigPos, state.EndRigPos, s);
                if (state.RotateRig)
                {
                    float yaw = Mathf.LerpAngle(state.StartYaw, state.EndYaw, s);
                    state.Rig.rotation = Quaternion.Euler(0f, yaw, 0f);
                }
                state.Rig.gameObject.SendMessage("SyncFromTransform", SendMessageOptions.DontRequireReceiver);
            }
        }
        else
        {
            var view = state.View;
            if (view == null || view.camera == null)
            {
                active = null;
                return;
            }
            Vector3 eye = Vector3.Lerp(state.StartEye, state.EndEye, s);
            Quaternion rot = Quaternion.Slerp(state.StartRot, state.EndRot, s);
            float dist = Mathf.Lerp(state.StartDist, state.EndDist, s);
            ApplySceneView(view, eye, rot, dist, state.SizeRatio);
        }

        if (u >= 1f) active = null;
    }

    internal static object WalkTo(JObject args)
    {
        bool hasPos = TryReadVector(args, "position", out Vector3 rawPos);
        long? targetId = args.Value<long?>("target");
        bool hasTarget = targetId.HasValue;
        string direction = (args.Value<string>("direction") ?? "").Trim().ToLowerInvariant();
        bool hasDirection = !String.IsNullOrEmpty(direction);
        float? turnOpt = args.Value<float?>("turn_degrees");
        bool hasTurn = turnOpt.HasValue;

        if (!hasPos && !hasTarget && !hasDirection && !hasTurn)
            return new { ok = false, error = "Provide position, target, direction, or turn_degrees." };

        if (hasTurn && (float.IsNaN(turnOpt.Value) || float.IsInfinity(turnOpt.Value)))
            return new { ok = false, error = "turn_degrees must be a finite number." };

        float speed = Mathf.Clamp(args.Value<float?>("speed") ?? DefaultSpeed, MinSpeed, MaxSpeed);
        float distance = Mathf.Clamp(args.Value<float?>("distance") ?? DefaultDistance, MinDistance, MaxDistance);
        float turnDeg = hasTurn ? Mathf.Clamp(turnOpt.Value, -360f, 360f) : 0f;
        float? stopOpt = args.Value<float?>("stop_distance");
        if (stopOpt.HasValue && (float.IsNaN(stopOpt.Value) || float.IsInfinity(stopOpt.Value) || stopOpt.Value < 0f))
            return new { ok = false, error = "stop_distance must be a non-negative finite number." };
        bool? faceOpt = args.Value<bool?>("face_target");
        bool instant = args.Value<bool?>("instant") ?? false;

        GameObject targetObj = null;
        if (hasTarget)
        {
            targetObj = GazeVoiceBridge.ObjectWithId(targetId.Value) as GameObject;
            if (targetObj == null)
                return new { ok = false, error = "Target object not found." };
        }

        if (hasDirection && !new[] { "forward", "back", "backward", "left", "right", "up", "down" }.Contains(direction))
            return new { ok = false, error = "direction must be forward, back, left, right, up, or down." };

        if (direction == "backward") direction = "back";

        if (EditorApplication.isPlaying)
            return WalkPlayMode(hasPos, rawPos, targetObj, hasDirection, direction, distance, hasTurn, turnDeg, stopOpt, faceOpt, speed, instant);
        return WalkEditMode(hasPos, rawPos, targetObj, hasDirection, direction, distance, hasTurn, turnDeg, stopOpt, faceOpt, speed, instant);
    }

    static object WalkPlayMode(
        bool hasPos, Vector3 rawPos, GameObject targetObj,
        bool hasDirection, string direction, float distance,
        bool hasTurn, float turnDeg, float? stopOpt, bool? faceOpt,
        float speed, bool instant)
    {
        var head = Camera.main ?? Camera.allCameras.FirstOrDefault(c => c != null && c.isActiveAndEnabled);
        if (head == null)
            return new { ok = false, error = "No active camera found in Play mode." };

        var rig = head.transform.root;
        bool vrHeadset = XRSettings.isDeviceActive;
        Vector3 headPos = head.transform.position;
        Vector3 startRigPos = rig.position;
        Vector3 headOffsetXZ = new Vector3(headPos.x - startRigPos.x, 0f, headPos.z - startRigPos.z);

        Vector3 destHeadXZ = new Vector3(headPos.x, 0f, headPos.z);
        Vector3 lookPoint = Vector3.zero;
        bool hasLookPoint = false;

        if (hasPos)
        {
            bool isNonFloor = (targetObj != null && !IsFloorName(targetObj.name)) || rawPos.y > startRigPos.y + 0.45f;
            float standoff = stopOpt ?? (isNonFloor ? DefaultObjectStandoffPlay : 0f);
            destHeadXZ = ApplyHorizontalStandoff(rawPos, headPos, standoff);
            lookPoint = rawPos;
            hasLookPoint = true;
        }
        else if (targetObj != null)
        {
            Bounds bounds = ComputeBounds(targetObj);
            float horizRadius = Mathf.Max(bounds.extents.x, bounds.extents.z);
            float standoff = horizRadius + (stopOpt ?? DefaultTargetStandoffPlay);
            destHeadXZ = ApplyHorizontalStandoff(bounds.center, headPos, standoff);
            lookPoint = bounds.center;
            hasLookPoint = true;
        }
        else if (hasDirection)
        {
            Vector3 moveVec = HorizontalDirection(head.transform, direction) * distance;
            destHeadXZ = new Vector3(headPos.x + moveVec.x, 0f, headPos.z + moveVec.z);
        }

        float destRigY = startRigPos.y;
        if (hasPos || targetObj != null || hasDirection)
        {
            destRigY = SampleFloorY(destHeadXZ.x, destHeadXZ.z, startRigPos.y, rig);
        }
        Vector3 endRigPos = new Vector3(destHeadXZ.x - headOffsetXZ.x, destRigY, destHeadXZ.z - headOffsetXZ.z);
        if (hasDirection && (direction == "up" || direction == "down") && !vrHeadset)
        {
            endRigPos.y += (direction == "up" ? 1f : -1f) * distance;
        }

        // VR comfort: never force yaw rotation on walks unless turn_degrees or face_target: true was explicitly asked.
        bool shouldRotate = false;
        float startYaw = rig.eulerAngles.y;
        float endYaw = startYaw;
        float appliedTurnDeg = 0f;

        if (hasTurn)
        {
            shouldRotate = true;
            appliedTurnDeg = turnDeg;
            endYaw = startYaw + turnDeg;
        }
        else if (faceOpt == true && hasLookPoint)
        {
            Vector3 toTarget = new Vector3(lookPoint.x - destHeadXZ.x, 0f, lookPoint.z - destHeadXZ.z);
            if (toTarget.sqrMagnitude > 0.01f)
            {
                shouldRotate = true;
                float headWorldYaw = head.transform.eulerAngles.y;
                float targetYaw = Mathf.Atan2(toTarget.x, toTarget.z) * Mathf.Rad2Deg;
                appliedTurnDeg = Mathf.DeltaAngle(headWorldYaw, targetYaw);
                endYaw = vrHeadset ? startYaw + appliedTurnDeg : targetYaw;
            }
        }
        else if (!vrHeadset && !hasPos && targetObj != null && !faceOpt.HasValue && hasLookPoint)
        {
            Vector3 toTarget = new Vector3(lookPoint.x - destHeadXZ.x, 0f, lookPoint.z - destHeadXZ.z);
            if (toTarget.sqrMagnitude > 0.01f)
            {
                shouldRotate = true;
                endYaw = Mathf.Atan2(toTarget.x, toTarget.z) * Mathf.Rad2Deg;
            }
        }

        float travelDist = Vector3.Distance(startRigPos, endRigPos);
        double duration = travelDist > 0.05f
            ? Mathf.Clamp(travelDist / speed, MinDuration, MaxDuration)
            : (shouldRotate ? DefaultTurnDuration : MinDuration);

        if (instant || duration <= 0.001)
        {
            active = null;
            rig.position = endRigPos;
            if (shouldRotate)
            {
                if (vrHeadset) rig.RotateAround(head.transform.position, Vector3.up, appliedTurnDeg);
                else rig.rotation = Quaternion.Euler(0f, endYaw, 0f);
            }
            if (!vrHeadset)
                rig.gameObject.SendMessage("SyncFromTransform", SendMessageOptions.DontRequireReceiver);
            return new
            {
                ok = true,
                mode = vrHeadset ? "vr" : "desktop_play",
                instant = true,
                destination = new[] { endRigPos.x, endRigPos.y, endRigPos.z },
                distance = travelDist,
                duration = 0.0,
            };
        }

        active = new WalkState
        {
            Playing = true,
            VrHeadset = vrHeadset,
            StartTime = EditorApplication.timeSinceStartup,
            Duration = duration,
            Rig = rig,
            Head = head,
            StartRigPos = startRigPos,
            EndRigPos = endRigPos,
            RotateRig = shouldRotate,
            StartYaw = startYaw,
            EndYaw = endYaw,
            TurnTotalDeg = appliedTurnDeg,
            TurnAppliedDeg = 0f,
        };
        return new
        {
            ok = true,
            mode = vrHeadset ? "vr" : "desktop_play",
            instant = false,
            destination = new[] { endRigPos.x, endRigPos.y, endRigPos.z },
            distance = Math.Round(travelDist, 2),
            duration = Math.Round(duration, 2),
        };
    }

    static object WalkEditMode(
        bool hasPos, Vector3 rawPos, GameObject targetObj,
        bool hasDirection, string direction, float distance,
        bool hasTurn, float turnDeg, float? stopOpt, bool? faceOpt,
        float speed, bool instant)
    {
        var view = SceneView.lastActiveSceneView;
        if (view == null || view.camera == null)
            return new { ok = false, error = "Open a Scene view first." };

        Vector3 startEye = view.camera.transform.position;
        Quaternion startRot = view.rotation;
        float startDist = Mathf.Max(0.5f, view.cameraDistance);
        float sizeRatio = startDist / Mathf.Max(0.01f, view.size);

        Vector3 endEye = startEye;
        Quaternion endRot = startRot;
        float endDist = startDist;

        if (hasPos)
        {
            bool isNonFloor = (targetObj != null && !IsFloorName(targetObj.name)) || rawPos.y > 0.65f;
            if (isNonFloor)
            {
                float standoff = stopOpt ?? DefaultObjectStandoffEdit;
                Vector3 horiz = ApplyHorizontalStandoff(rawPos, startEye, standoff);
                endEye = new Vector3(horiz.x, Mathf.Max(rawPos.y + 0.35f, 1.55f), horiz.z);
                if (faceOpt == true)
                {
                    Vector3 look = rawPos - endEye;
                    if (look.sqrMagnitude > 0.01f)
                        endRot = Quaternion.LookRotation(look.normalized, Vector3.up);
                }
                endDist = Mathf.Max(0.8f, Vector3.Distance(endEye, rawPos));
            }
            else
            {
                float standoff = stopOpt ?? 0f;
                Vector3 horiz = ApplyHorizontalStandoff(rawPos, startEye, standoff);
                endEye = new Vector3(horiz.x, rawPos.y + EyeHeight, horiz.z);
                if (faceOpt == true)
                {
                    Vector3 travel = new Vector3(endEye.x - startEye.x, 0f, endEye.z - startEye.z);
                    if (travel.sqrMagnitude > 0.16f)
                        endRot = Quaternion.LookRotation(travel.normalized, Vector3.up);
                }
                endDist = Mathf.Clamp(startDist, 1.8f, 3.5f);
            }
        }
        else if (targetObj != null)
        {
            Bounds bounds = ComputeBounds(targetObj);
            float horizRadius = Mathf.Max(bounds.extents.x, bounds.extents.z);
            float standoff = horizRadius + (stopOpt ?? DefaultTargetStandoffEdit);
            Vector3 horiz = ApplyHorizontalStandoff(bounds.center, startEye, standoff);
            endEye = new Vector3(horiz.x, Mathf.Max(bounds.center.y + 0.35f, 1.55f), horiz.z);
            Vector3 look = bounds.center - endEye;
            if (look.sqrMagnitude > 0.01f)
                endRot = Quaternion.LookRotation(look.normalized, Vector3.up);
            endDist = Mathf.Max(0.8f, Vector3.Distance(endEye, bounds.center));
        }
        else if (hasDirection)
        {
            Vector3 delta = SceneViewDirection(startRot, direction) * distance;
            endEye = startEye + delta;
        }

        if (hasTurn)
        {
            endRot = Quaternion.AngleAxis(turnDeg, Vector3.up) * endRot;
        }

        float travelDist = Vector3.Distance(startEye, endEye);
        double duration = travelDist > 0.05f
            ? Mathf.Clamp(travelDist / speed, MinDuration, MaxDuration)
            : (hasTurn || Quaternion.Angle(startRot, endRot) > 1f ? DefaultTurnDuration : MinDuration);

        if (instant || duration <= 0.001)
        {
            active = null;
            ApplySceneView(view, endEye, endRot, endDist, sizeRatio);
            return new
            {
                ok = true,
                mode = "scene_view",
                instant = true,
                destination = new[] { endEye.x, endEye.y, endEye.z },
                distance = Math.Round(travelDist, 2),
                duration = 0.0,
            };
        }

        active = new WalkState
        {
            Playing = false,
            StartTime = EditorApplication.timeSinceStartup,
            Duration = duration,
            View = view,
            StartEye = startEye,
            EndEye = endEye,
            StartRot = startRot,
            EndRot = endRot,
            StartDist = startDist,
            EndDist = endDist,
            SizeRatio = sizeRatio,
        };
        return new
        {
            ok = true,
            mode = "scene_view",
            instant = false,
            destination = new[] { endEye.x, endEye.y, endEye.z },
            distance = Math.Round(travelDist, 2),
            duration = Math.Round(duration, 2),
        };
    }

    static void ApplySceneView(SceneView view, Vector3 eye, Quaternion rot, float dist, float sizeRatio)
    {
        if (sizeRatio > 0.001f)
            view.size = Mathf.Max(0.1f, dist / sizeRatio);
        view.rotation = rot;
        view.pivot = eye + (rot * Vector3.forward) * view.cameraDistance;
        view.Repaint();
    }

    static Vector3 ApplyHorizontalStandoff(Vector3 goal, Vector3 origin, float standoff)
    {
        if (standoff <= 0.001f) return new Vector3(goal.x, 0f, goal.z);
        Vector3 toOrigin = new Vector3(origin.x - goal.x, 0f, origin.z - goal.z);
        float dist = toOrigin.magnitude;
        if (dist <= 0.001f) return new Vector3(origin.x, 0f, origin.z);
        // Never push the person backward if they are already closer than the standoff distance.
        if (dist <= standoff) return new Vector3(origin.x, 0f, origin.z);
        return new Vector3(goal.x, 0f, goal.z) + (toOrigin / dist) * standoff;
    }

    static Vector3 HorizontalDirection(Transform head, string direction)
    {
        Vector3 fwd = new Vector3(head.forward.x, 0f, head.forward.z);
        if (fwd.sqrMagnitude < 0.0001f) fwd = Vector3.forward;
        fwd.Normalize();
        Vector3 right = Vector3.Cross(Vector3.up, fwd).normalized;
        switch (direction)
        {
            case "forward": return fwd;
            case "back": return -fwd;
            case "left": return -right;
            case "right": return right;
            default: return Vector3.zero;
        }
    }

    static Vector3 SceneViewDirection(Quaternion rot, string direction)
    {
        if (direction == "up") return Vector3.up;
        if (direction == "down") return Vector3.down;
        Vector3 fwd = rot * Vector3.forward;
        fwd.y = 0f;
        if (fwd.sqrMagnitude < 0.0001f) fwd = Vector3.forward;
        fwd.Normalize();
        Vector3 right = Vector3.Cross(Vector3.up, fwd).normalized;
        switch (direction)
        {
            case "forward": return fwd;
            case "back": return -fwd;
            case "left": return -right;
            case "right": return right;
            default: return Vector3.zero;
        }
    }

    static float SampleFloorY(float x, float z, float currentRigY, Transform rig)
    {
        var origin = new Vector3(x, currentRigY + 1.2f, z);
        var hits = Physics.RaycastAll(origin, Vector3.down, 2.7f, Physics.DefaultRaycastLayers, QueryTriggerInteraction.Ignore);
        float bestDist = float.PositiveInfinity;
        float bestY = currentRigY;
        foreach (var hit in hits)
        {
            if (hit.collider == null || (rig != null && hit.collider.transform.IsChildOf(rig))) continue;
            float y = hit.point.y;
            if (y < currentRigY - 1.5f || y > currentRigY + 0.45f) continue;
            if (hit.distance < bestDist)
            {
                bestDist = hit.distance;
                bestY = y;
            }
        }
        return bestY;
    }

    static Bounds ComputeBounds(GameObject go)
    {
        var renderers = go.GetComponentsInChildren<Renderer>(false);
        if (renderers.Length > 0)
        {
            var b = renderers[0].bounds;
            for (int i = 1; i < renderers.Length; i++) b.Encapsulate(renderers[i].bounds);
            return b;
        }
        var colliders = go.GetComponentsInChildren<Collider>(false);
        if (colliders.Length > 0)
        {
            var b = colliders[0].bounds;
            for (int i = 1; i < colliders.Length; i++) b.Encapsulate(colliders[i].bounds);
            return b;
        }
        return new Bounds(go.transform.position, Vector3.zero);
    }

    static bool IsFloorName(string name)
    {
        return !String.IsNullOrEmpty(name) && FloorNameRegex.IsMatch(name);
    }

    static bool TryReadVector(JObject args, string name, out Vector3 value)
    {
        value = default;
        if (!(args[name] is JArray items)) return false;
        if (items.Count != 3) throw new ArgumentException(name + " needs three numbers");
        value = new Vector3(items[0].Value<float>(), items[1].Value<float>(), items[2].Value<float>());
        if (float.IsNaN(value.x) || float.IsNaN(value.y) || float.IsNaN(value.z) ||
            float.IsInfinity(value.x) || float.IsInfinity(value.y) || float.IsInfinity(value.z))
            throw new ArgumentException(name + " needs finite numbers");
        return true;
    }
}
