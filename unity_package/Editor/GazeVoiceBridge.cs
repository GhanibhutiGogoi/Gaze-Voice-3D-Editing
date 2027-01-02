using System;
using System.Collections;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;

// Unity VR lives in its own assembly (Editor/VR), which only compiles in projects that have OpenXR.
[assembly: System.Runtime.CompilerServices.InternalsVisibleTo("GazeVoice.Bridge.VR.Editor")]

[InitializeOnLoad]
internal static class GazeVoiceBridge
{
    internal const int Port = 9878;
    internal const string Version = "0.3.7";
    const int MaxLine = 1024 * 1024;  // scripts and C# snippets arrive as one line
    const int MaxConsoleLines = 300;
    const int ShotWidth = 1280, ShotHeight = 720;
    const int ToolWaitSeconds = 300;  // execute_csharp can run this long; everything else answers at once
    const int RequestWaitSeconds = 5;
    const int VoiceOnSeconds = 3;  // polled this recently means the app's voice loop is on
#if UNITY_EDITOR_WIN
    const string DefaultKey = "Ctrl+Alt+Space";
#else
    const string DefaultKey = "⌥ Space";
#endif
    const string UndoGroupKey = "GazeVoice.UndoGroup";
    const string SnippetClass = "GazeVoiceSnippet";
    const string SnippetHeader =
        "using System;\nusing System.Collections;\nusing System.Collections.Generic;\nusing System.IO;\nusing System.Linq;\n" +
        "using UnityEditor;\nusing UnityEditor.SceneManagement;\nusing UnityEngine;\nusing UnityEngine.SceneManagement;\n" +
        "using Object = UnityEngine.Object;\nusing Random = UnityEngine.Random;\n" +
        "public static class " + SnippetClass + "\n{\n    public static object Run()\n    {\n#line 1 \"snippet\"\n";
    const string SnippetFooter = "\n#line default\n        return null;\n    }\n}\n";
    static readonly string Boot = Guid.NewGuid().ToString("N");
    static readonly ConcurrentQueue<Pending> Requests = new ConcurrentQueue<Pending>();
    static readonly ConcurrentQueue<Dictionary<string, object>> Events = new ConcurrentQueue<Dictionary<string, object>>();
    static readonly ConcurrentQueue<Action> MainThread = new ConcurrentQueue<Action>();
    static readonly ConcurrentDictionary<TcpClient, bool> Clients = new ConcurrentDictionary<TcpClient, bool>();
    static readonly List<string> CompileErrors = new List<string>();
    static readonly List<LogLine> ConsoleLines = new List<LogLine>();
    static readonly object CompilerLock = new object();
    static TcpListener listener;
    static Thread listenerThread;
    static int sequence;
    static string status = "Voice is off";
    static int undoGroup = -1;
    static Dictionary<long, string> beforeEdit;
    static bool editSurvivedReload;
    static int consoleCount;
    static DateTime scriptsPendingUntil = DateTime.MinValue;
    static DateTime retryListenAt = DateTime.MinValue;
    static DateTime lastPoll = DateTime.MinValue;
    static UnityEditor.PackageManager.Requests.AddRequest packageRequest;
    static bool voiceVr;
    static bool voiceListening;
    static bool voiceHandsFree;
    static string voiceGazeMode = "off";
    // Set by the VR assembly when it loads: it answers the vr_ commands and keeps edits made in Play mode.
    internal static Func<JObject, object> VrRequest;
    internal static Action EditBegan, EditEnded;
    static string packageError;
    static string cscPath;
    static string dotnetPath;
    static string pendingOpenScene;
    static bool pendingResetScene;
    static bool pendingResetAll;
    static bool openSceneHooked;

    sealed class LogLine
    {
        public string Text;
        public bool IsError;
    }

    sealed class Pending
    {
        public TcpClient Client;
        public string Line;
        public ManualResetEventSlim Done = new ManualResetEventSlim(false);
        public string Reply;
    }

    sealed class Request
    {
        public string cmd;
        public int? ack;
        public string boot;
        public string message;
        public string text;
        public string name;
        public JObject arguments;
        public bool? vr;
        public bool? listening;
        public bool? hands_free;
        public string gaze_mode;
        public string scene;
        public bool? reset;
        public bool? only_if_different;
    }

    static GazeVoiceBridge()
    {
        if (Application.isBatchMode) return;  // creating a project or running tests: no UI, no listener
        undoGroup = SessionState.GetInt(UndoGroupKey, -1);  // a command that reloaded scripts is still the same command
        editSurvivedReload = undoGroup >= 0;
        SessionState.EraseInt(UndoGroupKey);
        Application.logMessageReceivedThreaded += OnLog;
        UnityEditor.Compilation.CompilationPipeline.compilationStarted += OnCompilationStarted;
        UnityEditor.Compilation.CompilationPipeline.assemblyCompilationFinished += OnAssemblyCompiled;
        EditorApplication.update += Pump;
        GazeVoiceGaze.Initialize();
        StartListener();
        AssemblyReloadEvents.beforeAssemblyReload += BeforeReload;
        EditorApplication.quitting += StopListener;
    }

    static void BeforeReload()
    {
        SessionState.SetInt(UndoGroupKey, undoGroup);
        StopListener();
    }

    static void StartListener()
    {
        try
        {
            listener = new TcpListener(IPAddress.Loopback, Port);
            // Sockets from before a script reload can still hold the port for a moment.
            listener.Server.SetSocketOption(SocketOptionLevel.Socket, SocketOptionName.ReuseAddress, true);
            listener.Start();
            listenerThread = new Thread(AcceptLoop) { IsBackground = true, Name = "GazeVoice Unity bridge" };
            listenerThread.Start();
            retryListenAt = DateTime.MinValue;
        }
        catch (SocketException ex)
        {
            if (retryListenAt == DateTime.MinValue)
                Debug.LogWarning("GazeVoice bridge could not listen on 127.0.0.1:" + Port + ": " + ex.Message);
            listener = null;
            retryListenAt = DateTime.UtcNow.AddSeconds(2);
        }
    }

    static void StopListener()
    {
        GazeVoiceGaze.Clear();
        GazeVoiceMove.Stop();
        try { listener?.Stop(); } catch { }
        listener = null;
        retryListenAt = DateTime.MinValue;
        // A thread blocked reading a socket can hold up the domain reload, so close them all.
        foreach (var client in Clients.Keys)
        {
            try { client.Close(); } catch { }
        }
    }

    static void AcceptLoop()
    {
        var server = listener;
        while (server != null)
        {
            TcpClient client;
            try { client = server.AcceptTcpClient(); }
            catch (SocketException) { break; }
            catch (InvalidOperationException) { break; }  // Stop() landed between two accepts
            ThreadPool.QueueUserWorkItem(_ => Serve(client));
        }
    }

    static void Serve(TcpClient client)
    {
        Clients[client] = true;
        try { ServeClient(client); }
        catch (ObjectDisposedException) { }
        catch (InvalidOperationException) { }
        finally { Clients.TryRemove(client, out _); }
    }

    static void ServeClient(TcpClient client)
    {
        using (client)
        using (var stream = client.GetStream())
        {
            var bytes = new List<byte>();
            var one = new byte[1];
            while (client.Connected)
            {
                int count;
                try { count = stream.Read(one, 0, 1); }
                catch { return; }
                if (count == 0) return;
                if (one[0] != (byte)'\n')
                {
                    bytes.Add(one[0]);
                    if (bytes.Count > MaxLine) return;
                    continue;
                }

                var pending = new Pending { Client = client, Line = Encoding.UTF8.GetString(bytes.ToArray()) };
                bytes.Clear();
                Requests.Enqueue(pending);
                var wait = pending.Line.Contains("\"tool\"") ? ToolWaitSeconds : RequestWaitSeconds;
                if (!pending.Done.Wait(TimeSpan.FromSeconds(wait))) return;
                var reply = Encoding.UTF8.GetBytes(pending.Reply + "\n");
                try { stream.Write(reply, 0, reply.Length); }
                catch { return; }
            }
        }
    }

    static void Pump()
    {
        if (listener == null && retryListenAt != DateTime.MinValue && DateTime.UtcNow >= retryListenAt) StartListener();
        if (packageRequest != null && packageRequest.IsCompleted)
        {
            if (packageRequest.Status == UnityEditor.PackageManager.StatusCode.Failure)
                packageError = packageRequest.Error != null ? packageRequest.Error.message : "The package couldn't be added.";
            packageRequest = null;
        }
        GazeVoiceGaze.Tick();
        GazeVoiceMove.Tick();
        while (MainThread.TryDequeue(out var work)) work();
        while (Requests.TryDequeue(out var pending))
        {
            if (ClientGone(pending.Client))  // it timed out waiting, so running this now could run it twice
            {
                pending.Done.Set();
                continue;
            }
            var answerLater = false;
            try
            {
                var request = JsonConvert.DeserializeObject<Request>(pending.Line);
                if (request != null && request.cmd == "tool" && request.name == "execute_csharp")
                {
                    StartSnippet(request.arguments != null ? request.arguments.Value<string>("code") : null, pending);
                    answerLater = true;
                }
                else if (request != null && request.cmd.StartsWith("gaze_", StringComparison.Ordinal))
                {
                    GazeVoiceGaze.Request(JObject.Parse(pending.Line), reply =>
                    {
                        pending.Reply = JsonConvert.SerializeObject(reply);
                        pending.Done.Set();
                    });
                    answerLater = true;
                }
                else if (request != null && request.cmd.StartsWith("vr_", StringComparison.Ordinal))
                {
                    pending.Reply = JsonConvert.SerializeObject(VrRequest != null ? VrRequest(JObject.Parse(pending.Line))
                        : request.cmd == "vr_status" ? new { ok = true, xr = false } : (object)new { ok = false, error = "no_xr" });
                }
                else
                {
                    if (request != null && request.cmd == "poll") GazeVoiceGaze.Poll(JObject.Parse(pending.Line));
                    pending.Reply = JsonConvert.SerializeObject(Handle(request));
                }
            }
            catch (Exception ex)
            {
                pending.Reply = JsonConvert.SerializeObject(new { ok = false, error = ex.Message });
            }
            finally
            {
                if (!answerLater) pending.Done.Set();
            }
        }
    }

    static bool ClientGone(TcpClient client)
    {
        try
        {
            return client.Client == null
                || (client.Client.Poll(0, SelectMode.SelectRead) && client.Client.Available == 0);
        }
        catch (Exception) { return true; }
    }

    static bool IsCompiling()
    {
        return EditorApplication.isCompiling || EditorApplication.isUpdating || packageRequest != null
            || DateTime.UtcNow < scriptsPendingUntil;
    }

    static void OnCompilationStarted(object context)
    {
        CompileErrors.Clear();
        scriptsPendingUntil = DateTime.MinValue;
    }

    static void OnAssemblyCompiled(string assemblyPath, UnityEditor.Compilation.CompilerMessage[] messages)
    {
        foreach (var message in messages)
            if (message.type == UnityEditor.Compilation.CompilerMessageType.Error) CompileErrors.Add(message.message);
    }

    static void OnLog(string message, string stackTrace, LogType type)
    {
        lock (ConsoleLines)
        {
            ConsoleLines.Add(new LogLine {
                Text = type + ": " + message,
                IsError = type == LogType.Error || type == LogType.Exception || type == LogType.Assert
            });
            consoleCount++;
            if (ConsoleLines.Count > MaxConsoleLines) ConsoleLines.RemoveAt(0);
        }
    }

    static int ConsoleCount()
    {
        lock (ConsoleLines) return consoleCount;
    }

    static string[] LogsSince(int count)
    {
        lock (ConsoleLines)
        {
            var fresh = Math.Min(consoleCount - count, ConsoleLines.Count);
            return ConsoleLines.Skip(ConsoleLines.Count - fresh).Select(line => line.Text).ToArray();
        }
    }

    // --- running C# -------------------------------------------------------------------------
    // Unity's own compiler builds the snippet in a child process, so the Editor stays responsive and no
    // domain reload happens. The result is loaded from memory and run on the main thread.

    static void StartSnippet(string code, Pending pending)
    {
        if (String.IsNullOrWhiteSpace(code)) throw new ArgumentException("code is required");
        var references = ReferencePaths();
        var contents = EditorApplication.applicationContentsPath;
        ThreadPool.QueueUserWorkItem(_ =>
        {
            byte[] compiled = null;
            string errors = null;
            try { compiled = CompileSnippet(code, references, contents, out errors); }
            catch (Exception ex) { errors = ex.Message; }
            MainThread.Enqueue(() => FinishSnippet(compiled, errors, pending));
        });
    }

    // What Unity itself compiles Editor scripts against, plus the project's own compiled scripts.
    static string[] ReferencePaths()
    {
        var project = Directory.GetParent(Application.dataPath).FullName;
        var byName = new Dictionary<string, string>();
        foreach (var compiled in UnityEditor.Compilation.CompilationPipeline.GetAssemblies(UnityEditor.Compilation.AssembliesType.Editor))
        {
            foreach (var reference in compiled.allReferences.Append(compiled.outputPath))
            {
                var path = Path.GetFullPath(Path.Combine(project, reference));
                var name = Path.GetFileNameWithoutExtension(path);
                if (File.Exists(path) && !byName.ContainsKey(name)) byName[name] = path;
            }
        }
        return byName.Values.ToArray();
    }

    static void FindCompiler(string contents)
    {
        lock (CompilerLock)
        {
            if (cscPath != null && dotnetPath != null) return;
            cscPath = Directory.GetFiles(contents, "csc.dll", SearchOption.AllDirectories)
                .OrderByDescending(path => path.Contains("DotNetSdkRoslyn")).FirstOrDefault();
            // Unity 6 keeps these under Resources/Scripting; Unity 2022 keeps them at the top.
            string runtimeName = Application.platform == RuntimePlatform.WindowsEditor ? "dotnet.exe" : "dotnet";
            dotnetPath = new[] { Path.Combine(contents, "Resources", "Scripting"), contents }
                .Select(root => Path.Combine(root, "NetCoreRuntime", runtimeName))
                .FirstOrDefault(path => File.Exists(path))
                ?? Directory.GetFiles(contents, runtimeName, SearchOption.AllDirectories).FirstOrDefault();
            if (cscPath == null || dotnetPath == null)
                throw new InvalidOperationException("Couldn't find the C# compiler inside this Unity editor. Use write_script instead.");
        }
    }

    static byte[] CompileSnippet(string code, string[] references, string contents, out string errors)
    {
        errors = null;
        FindCompiler(contents);
        var folder = Path.Combine(Path.GetTempPath(), "gazevoice-csharp-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(folder);
        try
        {
            var source = Path.Combine(folder, "Snippet.cs");
            var output = Path.Combine(folder, "GazeVoiceSnippet" + Guid.NewGuid().ToString("N") + ".dll");
            var options = Path.Combine(folder, "options.rsp");
            File.WriteAllText(source, SnippetHeader + code + SnippetFooter);
            var lines = new List<string> {
                "/nologo", "/target:library", "/nostdlib+", "/langversion:latest", "/warn:0", "/debug-",
                "/out:\"" + output + "\"", "\"" + source + "\""
            };
            lines.AddRange(references.Select(path => "/reference:\"" + path + "\""));
            File.WriteAllLines(options, lines);
            var start = new System.Diagnostics.ProcessStartInfo(dotnetPath) {
                Arguments = "\"" + cscPath + "\" /noconfig \"@" + options + "\"",
                UseShellExecute = false,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                CreateNoWindow = true
            };
            using (var process = System.Diagnostics.Process.Start(start))
            {
                var problems = process.StandardError.ReadToEndAsync();
                var text = process.StandardOutput.ReadToEnd();
                process.WaitForExit();
                if (process.ExitCode != 0)
                {
                    var report = (text + "\n" + problems.Result).Split('\n').Where(line => line.Contains("error ")).Take(20);
                    errors = String.Join("\n", report.Select(line => line.Trim()));
                    if (errors.Length == 0) errors = "The compiler exited with code " + process.ExitCode + ": " + text + problems.Result;
                    return null;
                }
            }
            return File.ReadAllBytes(output);
        }
        finally
        {
            try { Directory.Delete(folder, true); } catch (IOException) { }
        }
    }

    static void FinishSnippet(byte[] compiled, string errors, Pending pending)
    {
        var logStart = ConsoleCount();
        object reply;
        try
        {
            if (compiled == null)
                reply = new { ok = false, error = "The C# didn't compile.", details = errors };
            else
            {
                var snippet = LoadCompiled(compiled).GetType(SnippetClass);
                var result = snippet.GetMethod("Run").Invoke(null, null);
                reply = new { ok = true, result = Describe(result, 0), logs = LogsSince(logStart) };
            }
        }
        catch (System.Reflection.TargetInvocationException ex)
        {
            var inner = ex.InnerException ?? ex;
            reply = new { ok = false, error = inner.GetType().Name + ": " + inner.Message, details = inner.StackTrace,
                logs = LogsSince(logStart) };
        }
        catch (Exception ex)
        {
            reply = new { ok = false, error = ex.Message };
        }
        pending.Reply = JsonConvert.SerializeObject(reply);
        pending.Done.Set();
    }

    static string Describe(object value, int depth)
    {
        if (value == null) return null;
        if (value is string text) return text;
        if (value is UnityEngine.Object unityObject)
            return unityObject != null ? unityObject.name + " (" + unityObject.GetType().Name + ")" : "destroyed object";
        if (value is IEnumerable items && depth < 3)
        {
            var parts = new List<string>();
            foreach (var item in items)
            {
                parts.Add(Describe(item, depth + 1) ?? "null");
                if (parts.Count >= 300) break;
            }
            return "[" + String.Join(", ", parts) + "]";
        }
        return value.ToString();
    }

    static object Handle(Request request)
    {
        if (request == null || String.IsNullOrEmpty(request.cmd)) return new { ok = false, error = "invalid request" };
        if ((request.cmd == "undo_push" || request.cmd == "undo" || request.cmd == "redo") && IsCompiling())
            return new { ok = false, error = "busy" };
        switch (request.cmd)
        {
            case "ping":
                var currentScene = SceneManager.GetActiveScene();
                var playing = EditorApplication.isPlaying;
                return new { ok = true, bridge = Version, unity = Application.unityVersion, key = TalkKey(),
                    scene = currentScene.path, scene_loaded = currentScene.isLoaded, playing,
                    transitioning = EditorApplication.isPlayingOrWillChangePlaymode != playing,
                    paused = playing && EditorApplication.isPaused,
                    rendered = !playing || UnityEngine.Time.renderedFrameCount > 0,
                    compiling = IsCompiling(), gaze = true, vr = VrRequest != null };
            case "selection":
                var selected = Selection.gameObjects.Where(go => go != null).Select(go => go.name).ToArray();
                return new { ok = true, active = Selection.activeGameObject != null ? Selection.activeGameObject.name : null,
                    selected, selected_ids = Selection.gameObjects.Where(go => go != null).Select(IdOf).ToArray(), mode = "editor" };
            case "scene_names":
                return new { ok = true, names = Resources.FindObjectsOfTypeAll<GameObject>()
                    .Where(go => go != null && go.scene.IsValid() && go.hideFlags == HideFlags.None)
                    .Select(go => go.name).Distinct().Take(300).ToArray() };
            case "status":
                status = request.text ?? "";
                return new { ok = true };
            case "poll":
                lastPoll = DateTime.UtcNow;
                voiceVr = request.vr ?? false;
                voiceListening = request.listening ?? false;
                voiceHandsFree = request.hands_free ?? false;
                voiceGazeMode = request.gaze_mode ?? "off";
                var events = new List<Dictionary<string, object>>();
                if (!request.ack.HasValue)
                {
                    while (Events.TryDequeue(out _)) { }
                    return new { ok = true, boot = Boot, events };
                }
                var ack = request.boot == null || request.boot == Boot ? request.ack.Value : 0;
                while (Events.TryPeek(out var evt) && Convert.ToInt32(evt["seq"]) <= ack)
                    Events.TryDequeue(out _);
                foreach (var evt in Events.ToArray())
                    if (Convert.ToInt32(evt["seq"]) > ack) events.Add(evt);
                return new { ok = true, boot = Boot, events };
            case "tool":
                return RunTool(request.name, request.arguments ?? new JObject());
            case "begin_edit":
                Undo.IncrementCurrentGroup();
                undoGroup = Undo.GetCurrentGroup();
                beforeEdit = SceneSnapshot();
                editSurvivedReload = false;
                EditBegan?.Invoke();
                return new { ok = true };
            case "undo_push":
                var changed = editSurvivedReload || (beforeEdit != null && !SnapshotsEqual(beforeEdit, SceneSnapshot()));
                if (undoGroup >= 0)
                {
                    if (changed)
                    {
                        Undo.SetCurrentGroupName(request.message ?? "GazeVoice");
                        Undo.CollapseUndoOperations(undoGroup);
                    }
                    undoGroup = -1;
                }
                beforeEdit = null;
                editSurvivedReload = false;
                EditEnded?.Invoke();
                return new { ok = true, pushed = changed };
            case "end_edit":
                undoGroup = -1;
                beforeEdit = null;
                editSurvivedReload = false;
                EditEnded?.Invoke();
                return new { ok = true };
            case "undo":
                EditBegan?.Invoke();
                Undo.PerformUndo();
                EditEnded?.Invoke();
                return new { ok = true };
            case "redo":
                EditBegan?.Invoke();
                Undo.PerformRedo();
                EditEnded?.Invoke();
                return new { ok = true };
            case "walk_stop":
                return GazeVoiceMove.Stop();
            case "open_scene":
                return OpenScene(request.scene, request.reset ?? false, request.only_if_different ?? false);
            case "reset_all_scenes":
                return ResetAllScenes(request.scene);
            default:
                return new { ok = false, error = "unknown command" };
        }
    }

    static object OpenScene(string rawPath, bool reset, bool onlyIfDifferent)
    {
        if (reset && String.IsNullOrWhiteSpace(rawPath))
        {
            rawPath = SceneManager.GetActiveScene().path;
            if (String.IsNullOrWhiteSpace(rawPath))
                return new { ok = false, error = "No active saved scene to reset." };
        }
        if (String.IsNullOrWhiteSpace(rawPath))
            return new { ok = false, error = "Missing scene path." };
        var scenePath = rawPath.Replace('\\', '/').Trim();
        if (!scenePath.StartsWith("Assets/Scenes/", StringComparison.OrdinalIgnoreCase)
            || !scenePath.EndsWith(".unity", StringComparison.OrdinalIgnoreCase)
            || scenePath.Contains(".."))
            return new { ok = false, error = "Scene path must be under Assets/Scenes/ and end with .unity." };
        if (!File.Exists(scenePath))
            return new { ok = false, error = "Scene not found: " + scenePath };

        var activePath = SceneManager.GetActiveScene().path.Replace('\\', '/');
        if (onlyIfDifferent && !reset && String.Equals(activePath, scenePath, StringComparison.OrdinalIgnoreCase))
            return new { ok = true, scene = scenePath, already_open = true, queued = false };

        if (EditorApplication.isPlayingOrWillChangePlaymode)
        {
            pendingOpenScene = scenePath;
            pendingResetScene = reset;
            pendingResetAll = false;
            if (!openSceneHooked)
            {
                openSceneHooked = true;
                EditorApplication.playModeStateChanged += OnPlayModeOpenScene;
            }
            EditorApplication.ExitPlaymode();
            return new { ok = true, scene = scenePath, already_open = false, queued = true };
        }

        return PerformOpenScene(scenePath, reset);
    }

    static object ResetAllScenes(string openAfterRaw)
    {
        var openAfter = "Assets/Scenes/GazeVoice VR.unity";
        if (!String.IsNullOrWhiteSpace(openAfterRaw))
        {
            var candidate = openAfterRaw.Replace('\\', '/').Trim();
            if (!candidate.StartsWith("Assets/Scenes/", StringComparison.OrdinalIgnoreCase)
                || !candidate.EndsWith(".unity", StringComparison.OrdinalIgnoreCase)
                || candidate.Contains(".."))
                return new { ok = false, error = "Scene path must be under Assets/Scenes/ and end with .unity." };
            openAfter = candidate;
        }

        if (EditorApplication.isPlayingOrWillChangePlaymode)
        {
            pendingOpenScene = openAfter;
            pendingResetScene = true;
            pendingResetAll = true;
            if (!openSceneHooked)
            {
                openSceneHooked = true;
                EditorApplication.playModeStateChanged += OnPlayModeOpenScene;
            }
            EditorApplication.ExitPlaymode();
            return new { ok = true, scene = openAfter, queued = true, reset_count = 0, scenes = new string[0] };
        }

        return PerformResetAllScenes(openAfter);
    }

    static void OnPlayModeOpenScene(PlayModeStateChange change)
    {
        if (change != PlayModeStateChange.EnteredEditMode) return;
        var scenePath = pendingOpenScene;
        var reset = pendingResetScene;
        var resetAll = pendingResetAll;
        pendingOpenScene = null;
        pendingResetScene = false;
        pendingResetAll = false;
        if (resetAll)
        {
            EditorApplication.delayCall += () => PerformResetAllScenes(scenePath);
            return;
        }
        if (String.IsNullOrEmpty(scenePath)) return;
        EditorApplication.delayCall += () => PerformOpenScene(scenePath, reset);
    }

    static object PerformResetAllScenes(string openAfter)
    {
        try
        {
            const string pendingVrFile = "Library/GazeVoice/vr-pending.json";
            if (File.Exists(pendingVrFile))
            {
                try { File.Delete(pendingVrFile); } catch { }
            }

            var restored = new List<string>();
            const string pristineDir = "Assets/Scenes/Pristine";
            if (Directory.Exists(pristineDir))
            {
                var files = Directory.GetFiles(pristineDir, "*.unity")
                    .OrderBy(p => p, StringComparer.OrdinalIgnoreCase)
                    .ToArray();
                foreach (var pristine in files)
                {
                    var target = "Assets/Scenes/" + Path.GetFileName(pristine);
                    Directory.CreateDirectory(Path.GetDirectoryName(target));
                    File.Copy(pristine, target, overwrite: true);
                    AssetDatabase.ImportAsset(target, ImportAssetOptions.ForceUpdate);
                    restored.Add(target);
                }
            }

            if (restored.Count == 0 && File.Exists("Assets/Scenes/StudyExperiment_Pristine.unity"))
            {
                const string target = "Assets/Scenes/GazeVoice VR.unity";
                Directory.CreateDirectory(Path.GetDirectoryName(target));
                File.Copy("Assets/Scenes/StudyExperiment_Pristine.unity", target, overwrite: true);
                AssetDatabase.ImportAsset(target, ImportAssetOptions.ForceUpdate);
                restored.Add(target);
            }

            if (restored.Count == 0)
                return new { ok = false, error = "No pristine backup scenes found in Assets/Scenes/Pristine/." };

            string sceneToOpen;
            if (!String.IsNullOrEmpty(openAfter) && File.Exists(openAfter)) sceneToOpen = openAfter;
            else if (File.Exists("Assets/Scenes/GazeVoice VR.unity")) sceneToOpen = "Assets/Scenes/GazeVoice VR.unity";
            else sceneToOpen = restored[0];

            EditorSceneManager.OpenScene(sceneToOpen, OpenSceneMode.Single);
            Undo.ClearAll();
            FrameLoadedSceneHome();
            return new { ok = true, reset_count = restored.Count, scenes = restored.ToArray(), scene = sceneToOpen, queued = false };
        }
        catch (Exception ex)
        {
            Debug.LogException(ex);
            return new { ok = false, error = ex.Message };
        }
    }

    static object PerformOpenScene(string scenePath, bool reset)
    {
        try
        {
            var resetApplied = false;
            if (reset)
            {
                var fileName = Path.GetFileName(scenePath);
                var pristine = "Assets/Scenes/Pristine/" + fileName;
                if (!File.Exists(pristine) && String.Equals(scenePath, "Assets/Scenes/GazeVoice VR.unity", StringComparison.OrdinalIgnoreCase))
                    pristine = "Assets/Scenes/StudyExperiment_Pristine.unity";
                if (File.Exists(pristine))
                {
                    // Avoid restoring stale VR Play-mode edits onto the freshly reset scene.
                    const string pendingVrFile = "Library/GazeVoice/vr-pending.json";
                    if (File.Exists(pendingVrFile))
                    {
                        try
                        {
                            var text = File.ReadAllText(pendingVrFile);
                            if (text.IndexOf(scenePath, StringComparison.OrdinalIgnoreCase) >= 0)
                                File.Delete(pendingVrFile);
                        }
                        catch { }
                    }
                    Directory.CreateDirectory(Path.GetDirectoryName(scenePath));
                    File.Copy(pristine, scenePath, overwrite: true);
                    AssetDatabase.ImportAsset(scenePath, ImportAssetOptions.ForceUpdate);
                    resetApplied = true;
                }
            }
            EditorSceneManager.OpenScene(scenePath, OpenSceneMode.Single);
            if (reset) Undo.ClearAll();
            FrameLoadedSceneHome();
            return new { ok = true, scene = scenePath, reset_applied = resetApplied, already_open = false, queued = false };
        }
        catch (Exception ex)
        {
            Debug.LogException(ex);
            return new { ok = false, error = ex.Message, scene = scenePath };
        }
    }

    static void FrameLoadedSceneHome()
    {
        var sv = SceneView.lastActiveSceneView;
        if (sv == null) return;
        foreach (var comp in Resources.FindObjectsOfTypeAll<MonoBehaviour>())
        {
            if (comp == null || !comp.gameObject.scene.IsValid()) continue;
            var t = comp.GetType();
            if (t.Name != "StudyDesktopWalk") continue;
            var useHomeField = t.GetField("useHomeViewpoint");
            if (useHomeField == null || !(useHomeField.GetValue(comp) is bool useHome) || !useHome) continue;
            var posObj = t.GetField("homePosition")?.GetValue(comp);
            var lookObj = t.GetField("homeLookTarget")?.GetValue(comp);
            var eyeObj = t.GetField("eyeHeight")?.GetValue(comp);
            if (!(posObj is Vector3 pos) || !(lookObj is Vector3 look)) continue;
            float eyeH = eyeObj is float f ? f : 1.62f;
            var eye = pos + new Vector3(0f, eyeH, 0f);
            sv.LookAtDirect(look, Quaternion.LookRotation(look - eye), Vector3.Distance(eye, look));
            sv.Repaint();
            return;
        }
    }

    static object RunTool(string name, JObject args)
    {
        try
        {
            if (name == "walk_to") return GazeVoiceMove.WalkTo(args);
            if (name == "write_script") return WriteScript(args);
            if (name == "read_console") return ReadConsole(args);
            if (name == "capture_scene_view") return CaptureSceneView();
            if (name == "add_package") return AddPackage(args);
            if (name == "get_compile_status")
                return new { ok = true, compiling = IsCompiling(), errors = CompileErrors.ToArray(), package_error = packageError };
            if (name == "get_scene_objects")
                return new { ok = true, objects = Resources.FindObjectsOfTypeAll<GameObject>()
                    .Where(go => go != null && go.scene.IsValid() && go.hideFlags == HideFlags.None)
                    .Take(300).Select(go => new { id = IdOf(go), go.name,
                        parent = go.transform.parent != null ? go.transform.parent.name : null,
                        selected = Selection.Contains(go) }).ToArray() };
            if (name == "create_primitive")
            {
                if (!Enum.TryParse(args.Value<string>("shape"), true, out PrimitiveType shape) ||
                    !new[] { PrimitiveType.Cube, PrimitiveType.Sphere, PrimitiveType.Capsule,
                        PrimitiveType.Cylinder, PrimitiveType.Plane, PrimitiveType.Quad }.Contains(shape))
                    return new { ok = false, error = "Unknown primitive shape" };
                var hasPosition = TryVector(args, "position", out var position);
                var created = GameObject.CreatePrimitive(shape);
                if (args.Value<string>("name") is string newName && !String.IsNullOrWhiteSpace(newName)) created.name = newName;
                if (hasPosition) created.transform.position = position;
                Undo.RegisterCreatedObjectUndo(created, "GazeVoice create primitive");
                return new { ok = true, id = IdOf(created), created.name };
            }
            if (!new[] { "get_object_details", "select_object", "transform_object", "set_color",
                    "duplicate_object", "delete_object" }.Contains(name))
                return new { ok = false, error = "Unknown Unity tool" };
            var target = Target(args);
            if (target == null) return new { ok = false, error = "Select a target or provide its instance ID" };
            switch (name)
            {
                case "get_object_details":
                    var renderer = target.GetComponent<Renderer>();
                    return new { ok = true, id = IdOf(target), target.name,
                        position = Vector(target.transform.localPosition), rotation = Vector(target.transform.localEulerAngles),
                        scale = Vector(target.transform.localScale),
                        components = target.GetComponents<Component>().Where(c => c != null).Select(c => c.GetType().Name).ToArray(),
                        color = renderer != null && renderer.sharedMaterial != null && renderer.sharedMaterial.HasProperty("_Color")
                            ? ColorUtility.ToHtmlStringRGBA(renderer.sharedMaterial.color) : null };
                case "select_object":
                    if (args.Value<long?>("target") == null) return new { ok = false, error = "target is required" };
                    Selection.activeGameObject = target;
                    return new { ok = true, id = IdOf(target), target.name };
                case "transform_object":
                    var didTransform = TryVector(args, "position", out var newPosition);
                    var didRotate = TryVector(args, "rotation", out var newRotation);
                    var didScale = TryVector(args, "scale", out var newScale);
                    if (!didTransform && !didRotate && !didScale)
                        return new { ok = false, error = "Provide position, rotation or scale" };
                    Undo.RecordObject(target.transform, "GazeVoice transform");
                    if (didTransform) target.transform.localPosition = newPosition;
                    if (didRotate) target.transform.localEulerAngles = newRotation;
                    if (didScale) target.transform.localScale = newScale;
                    EditorUtility.SetDirty(target.transform);
                    return new { ok = true, id = IdOf(target) };
                case "set_color":
                    var colorText = args.Value<string>("color");
                    if (!ColorUtility.TryParseHtmlString(colorText, out var color))
                        return new { ok = false, error = "Use a hex color such as #2E5BFF" };
                    var targetRenderer = target.GetComponent<Renderer>();
                    if (targetRenderer == null || targetRenderer.sharedMaterial == null)
                        return new { ok = false, error = "Target has no material renderer" };
                    var material = new Material(targetRenderer.sharedMaterial);
                    material.name = targetRenderer.sharedMaterial.name + " (GazeVoice)";
                    if (!material.HasProperty("_Color"))
                    {
                        UnityEngine.Object.DestroyImmediate(material);
                        return new { ok = false, error = "Material has no color property" };
                    }
                    material.color = color;
                    Undo.RegisterCreatedObjectUndo(material, "GazeVoice material");
                    Undo.RecordObject(targetRenderer, "GazeVoice color");
                    targetRenderer.sharedMaterial = material;
                    EditorUtility.SetDirty(targetRenderer);
                    return new { ok = true, id = IdOf(target), color = colorText };
                case "duplicate_object":
                    var duplicate = UnityEngine.Object.Instantiate(target, target.transform.parent);
                    duplicate.name = args.Value<string>("name") ?? target.name + " Copy";
                    Undo.RegisterCreatedObjectUndo(duplicate, "GazeVoice duplicate");
                    return new { ok = true, id = IdOf(duplicate), duplicate.name };
                case "delete_object":
                    if (args.Value<long?>("target") == null) return new { ok = false, error = "target is required" };
                    Undo.DestroyObjectImmediate(target);
                    return new { ok = true };
                default:
                    return new { ok = false, error = "Unknown Unity tool" };
            }
        }
        catch (Exception ex) { return new { ok = false, error = ex.Message }; }
    }

    static object WriteScript(JObject args)
    {
        var relative = (args.Value<string>("path") ?? "").Replace('\\', '/');
        var content = args.Value<string>("content");
        if (!relative.StartsWith("Assets/") || !relative.EndsWith(".cs") || relative.Contains(".."))
            return new { ok = false, error = "path must be a .cs file under Assets/" };
        if (content == null) return new { ok = false, error = "content is required" };
        var full = Path.Combine(Directory.GetParent(Application.dataPath).FullName, relative);
        Directory.CreateDirectory(Path.GetDirectoryName(full));
        if (File.Exists(full) && File.ReadAllText(full) == content)
            return new { ok = true, path = relative, changed = false };
        File.WriteAllText(full, content);
        scriptsPendingUntil = DateTime.UtcNow.AddSeconds(5);  // until Unity notices the file and starts compiling
        AssetDatabase.ImportAsset(relative, ImportAssetOptions.ForceUpdate);
        return new { ok = true, path = relative, changed = true };
    }

    static object ReadConsole(JObject args)
    {
        var limit = Math.Max(1, Math.Min(args.Value<int?>("limit") ?? 50, MaxConsoleLines));
        var errorsOnly = args.Value<bool?>("errors_only") ?? false;
        lock (ConsoleLines)
        {
            var lines = ConsoleLines.Where(line => !errorsOnly || line.IsError).Select(line => line.Text).ToArray();
            return new { ok = true, lines = lines.Skip(Math.Max(0, lines.Length - limit)).ToArray() };
        }
    }

    static object CaptureSceneView()
    {
        var view = SceneView.lastActiveSceneView;
        if (view == null || view.camera == null) return new { ok = false, error = "Open a Scene view first." };
        var camera = view.camera;
        var target = RenderTexture.GetTemporary(ShotWidth, ShotHeight, 24);
        var previousTarget = camera.targetTexture;
        var previousActive = RenderTexture.active;
        var picture = new Texture2D(ShotWidth, ShotHeight, TextureFormat.RGB24, false);
        try
        {
            camera.targetTexture = target;
            camera.Render();
            RenderTexture.active = target;
            picture.ReadPixels(new Rect(0, 0, ShotWidth, ShotHeight), 0, 0);
            picture.Apply();
            var path = Path.Combine(Path.GetTempPath(), "gazevoice-view-" + Guid.NewGuid().ToString("N") + ".png");
            File.WriteAllBytes(path, picture.EncodeToPNG());
            return new { ok = true, path };
        }
        finally
        {
            camera.targetTexture = previousTarget;
            RenderTexture.active = previousActive;
            RenderTexture.ReleaseTemporary(target);
            UnityEngine.Object.DestroyImmediate(picture);
        }
    }

    static object AddPackage(JObject args)
    {
        var identifier = args.Value<string>("package");
        if (String.IsNullOrWhiteSpace(identifier)) return new { ok = false, error = "package is required" };
        if (packageRequest != null) return new { ok = false, error = "Another package is still being added." };
        packageError = null;
        packageRequest = UnityEditor.PackageManager.Client.Add(identifier.Trim());
        return new { ok = true, started = identifier.Trim() };
    }

    // Unity 6000.5 replaced instance IDs with EntityId and made the old calls compile errors.
#if UNITY_6000_5_OR_NEWER
    internal static long IdOf(UnityEngine.Object item) => (long)EntityId.ToULong(item.GetEntityId());
    internal static UnityEngine.Object ObjectWithId(long id) => EditorUtility.EntityIdToObject(EntityId.FromULong((ulong)id));
    static System.Reflection.Assembly LoadCompiled(byte[] compiled) => UnityEngine.Assemblies.CurrentAssemblies.LoadFromBytes(compiled);
#else
    internal static long IdOf(UnityEngine.Object item) => item.GetInstanceID();
    internal static UnityEngine.Object ObjectWithId(long id) => EditorUtility.InstanceIDToObject((int)id);
    static System.Reflection.Assembly LoadCompiled(byte[] compiled) => System.Reflection.Assembly.Load(compiled);
#endif

    static GameObject Target(JObject args)
    {
        var id = args.Value<long?>("target");
        return id.HasValue ? ObjectWithId(id.Value) as GameObject : Selection.activeGameObject;
    }

    static float[] Vector(Vector3 value) => new[] { value.x, value.y, value.z };

    static bool TryVector(JObject args, string name, out Vector3 value)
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

    internal static bool VoiceIsOn => (DateTime.UtcNow - lastPoll).TotalSeconds < VoiceOnSeconds;
    internal static bool VoiceInVr => VoiceIsOn && voiceVr;
    internal static bool VoiceListening => VoiceIsOn && voiceListening;
    internal static bool VoiceHandsFree => VoiceIsOn && voiceHandsFree;
    internal static bool VoiceGazeOn => VoiceIsOn && !String.Equals(voiceGazeMode, "off", StringComparison.OrdinalIgnoreCase);

    static string TalkKey()
    {
        try
        {
            var binding = UnityEditor.ShortcutManagement.ShortcutManager.instance
                .GetShortcutBinding(GazeVoiceTalkKey.ShortcutId).ToString();
            return String.IsNullOrEmpty(binding) ? DefaultKey : binding;
        }
        catch (ArgumentException) { return DefaultKey; }
    }

    internal static void PushTalkEvent(string state)
    {
        Events.Enqueue(new Dictionary<string, object> {
            ["type"] = "ptt", ["state"] = state, ["t"] = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000.0,
            ["seq"] = Interlocked.Increment(ref sequence)
        });
        while (Events.Count > 256) Events.TryDequeue(out _);
    }

    internal static void PushChoice(int number, string viewportId)
    {
        Events.Enqueue(new Dictionary<string, object> {
            ["type"] = "gaze_choice", ["number"] = number, ["viewport_id"] = viewportId,
            ["seq"] = Interlocked.Increment(ref sequence)
        });
        while (Events.Count > 256) Events.TryDequeue(out _);
    }

    internal static void PushPointer(float u, float v, string viewportId)
    {
        Events.Enqueue(new Dictionary<string, object> {
            ["type"] = "pointer", ["t"] = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000.0,
            ["seq"] = Interlocked.Increment(ref sequence), ["u"] = u, ["v"] = v, ["viewport_id"] = viewportId
        });
        while (Events.Count > 256) Events.TryDequeue(out _);
    }

    internal static string Status => status;

    static Dictionary<long, string> SceneSnapshot()
    {
        var snapshot = new Dictionary<long, string>();
        foreach (var go in Resources.FindObjectsOfTypeAll<GameObject>()
                     .Where(item => item != null && item.scene.IsValid() && item.hideFlags == HideFlags.None))
        {
            var parts = new List<string> { EditorJsonUtility.ToJson(go) };
            foreach (var component in go.GetComponents<Component>())
                if (component != null) parts.Add(EditorJsonUtility.ToJson(component));
            snapshot[IdOf(go)] = String.Join("\n", parts);
        }
        return snapshot;
    }

    static bool SnapshotsEqual(Dictionary<long, string> first, Dictionary<long, string> second)
    {
        return first.Count == second.Count && first.All(pair => second.TryGetValue(pair.Key, out var value) && value == pair.Value);
    }
}

internal static class GazeVoiceTalkKey
{
    internal const string ShortcutId = "GazeVoice/Hold to Talk";
    const string VoiceOff = "Voice is off. Turn it on in the GazeVoice dashboard.";
    static bool held;

    [InitializeOnLoadMethod]
    static void WatchFocus()
    {
        EditorApplication.focusChanged += OnFocusChanged;
    }

#if UNITY_EDITOR_WIN
    [UnityEditor.ShortcutManagement.ClutchShortcut(ShortcutId, KeyCode.Space, UnityEditor.ShortcutManagement.ShortcutModifiers.Alt | UnityEditor.ShortcutManagement.ShortcutModifiers.Control)]
#else
    [UnityEditor.ShortcutManagement.ClutchShortcut(ShortcutId, KeyCode.Space, UnityEditor.ShortcutManagement.ShortcutModifiers.Alt)]
#endif
    static void Talk(UnityEditor.ShortcutManagement.ShortcutArguments args)
    {
        if (GazeVoiceBridge.VoiceHandsFree) return;
        if (args.stage == UnityEditor.ShortcutManagement.ShortcutStage.Begin)
        {
            if (!GazeVoiceBridge.VoiceIsOn)
            {
                var view = SceneView.lastActiveSceneView;
                if (view != null) view.ShowNotification(new GUIContent(VoiceOff));
                return;
            }
            held = true;
            GazeVoiceBridge.PushTalkEvent("down");
        }
        else if (held)
        {
            held = false;
            // Unity ends held shortcuts when it loses focus, and that isn't the person letting go.
            GazeVoiceBridge.PushTalkEvent(EditorApplication.isFocused ? "up" : "cancel");
        }
    }

    static void OnFocusChanged(bool focused)
    {
        if (focused || !held) return;
        held = false;
        GazeVoiceBridge.PushTalkEvent("cancel");
    }
}
