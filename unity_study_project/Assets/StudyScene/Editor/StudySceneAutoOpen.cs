using System;
using System.IO;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

/// <summary>
/// Automatically opens the 5-room courtyard study scene on first Editor launch
/// when Unity starts on an empty Untitled scene or SampleScene (for example on a
/// fresh clone where Library/LastSceneManagerSetup.txt does not exist yet).
/// Never discards unsaved changes or overrides a custom scene chosen later.
/// </summary>
[InitializeOnLoad]
internal static class StudySceneAutoOpen
{
    const string StudyScenePath = "Assets/Scenes/GazeVoice VR.unity";
    const string SessionKey = "GazeVoice.StudySceneAutoOpened";

    static StudySceneAutoOpen()
    {
        if (Application.isBatchMode) return;
        EditorApplication.delayCall += EnsureStudySceneOpen;
    }

    static void EnsureStudySceneOpen()
    {
        if (Application.isBatchMode || EditorApplication.isPlayingOrWillChangePlaymode)
            return;
        if (SessionState.GetBool(SessionKey, false))
            return;
        SessionState.SetBool(SessionKey, true);

        var active = EditorSceneManager.GetActiveScene();
        if (active.isDirty)
            return;

        bool isEmptyOrSample = string.IsNullOrEmpty(active.path)
            || active.path.EndsWith("SampleScene.unity", StringComparison.OrdinalIgnoreCase);
        if (!isEmptyOrSample)
            return;

        if (!File.Exists(StudyScenePath))
            return;

        EditorSceneManager.OpenScene(StudyScenePath, OpenSceneMode.Single);
        if (!FrameRoomW0())
        {
            // On cold start SceneView may finish initializing one frame later.
            EditorApplication.delayCall += () => FrameRoomW0();
        }
    }

    static bool FrameRoomW0()
    {
        var sv = SceneView.lastActiveSceneView;
        if (sv == null)
            return false;
        var walk = UnityEngine.Object.FindAnyObjectByType<StudyDesktopWalk>();
        if (walk != null && walk.useHomeViewpoint)
        {
            Vector3 eye = walk.homePosition + new Vector3(0f, walk.eyeHeight, 0f);
            sv.LookAtDirect(walk.homeLookTarget, Quaternion.LookRotation(walk.homeLookTarget - eye), Vector3.Distance(eye, walk.homeLookTarget));
            sv.Repaint();
            return true;
        }
        if (StudyDesktopWalk.RoomViewpoints.Length == 0)
            return false;
        var vp = StudyDesktopWalk.RoomViewpoints[0];
        Vector3 fallbackEye = vp.Position + new Vector3(0f, 1.62f, 0f);
        sv.LookAtDirect(vp.LookTarget, Quaternion.LookRotation(vp.LookTarget - fallbackEye), Vector3.Distance(fallbackEye, vp.LookTarget));
        sv.Repaint();
        return true;
    }
}
