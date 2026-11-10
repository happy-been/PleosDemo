using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace BusanEnvironment.Editor
{
    // Dev-only bridge: lets tools drive an already open Editor, because Unity allows
    // one Editor per project. Idle unless Temp/BusanBridge/command.txt exists.
    // Commands, one per line: refresh | build | sweep | treecard | capture <dir> | sheet <png> | play <seconds> <dir> [auto]
    [InitializeOnLoad]
    public static class BusanSliceAutomation
    {
        const string PlayStateKey = "BusanBridge.Play";
        const string PlayStartKey = "BusanBridge.PlayStart";
        const string ScenePath = "Assets/_Parkside/Scenes/BusanDrive.unity";
        static double nextTick;
        static int playErrors, driveStep, shotsTaken;
        static float driveStepStart;
        static int driveLastSecond = -1;
        static string driveLog = "";
        static Vector3 driveMouth, driveMouthDir, driveStart;
        static Transform stoppedCar;
        static float stopMin, stopPassedAt, stopHeldAt, stopGapAtHold;
        static void OnPlayLog(string message, string stack, LogType type)
        {
            // The play session reloads the domain, so the count lives in SessionState and the handler is registered in the static constructor.
            if (type != LogType.Error && type != LogType.Exception && type != LogType.Assert) return;
            if (string.IsNullOrEmpty(SessionState.GetString(PlayStateKey, ""))) return;
            SessionState.SetInt("BusanBridge.PlayErrors", SessionState.GetInt("BusanBridge.PlayErrors", 0) + 1);
            try { File.AppendAllText(Path.Combine(Dir, "play-errors.txt"), type + ": " + message + Environment.NewLine + stack + Environment.NewLine); } catch (Exception) { }
        }
        static double nextHeartbeat;
        static bool awaitingCompile;
        static bool midSampleTaken, camSet;
        static bool gameViewShotTaken;
        static string midSample = "", statsSample = "";

        static string Dir => Path.GetFullPath(Path.Combine(Application.dataPath, "../Temp/BusanBridge"));
        static string CommandPath => Path.Combine(Dir, "command.txt");
        static string ResultPath => Path.Combine(Dir, "result.txt");

        [Serializable] class View { public string name; public float px, py, pz, tx, ty, tz, fov = 60f; }
        [Serializable] class ViewSet { public int width = 1280, height = 720; public List<View> views; }

        static BusanSliceAutomation()
        {
            EditorApplication.update += Tick;
            EditorApplication.update -= TraceTick;
            EditorApplication.update += TraceTick;
            EditorApplication.playModeStateChanged -= OnPlayMode;
            EditorApplication.playModeStateChanged += OnPlayMode;
            Application.logMessageReceived -= OnPlayLog;
            Application.logMessageReceived += OnPlayLog;
            // A play request whose play mode never started (compile errors block it) would otherwise leave the bridge waiting forever.
            if (!EditorApplication.isPlayingOrWillChangePlaymode && !string.IsNullOrEmpty(SessionState.GetString(PlayStateKey, "")))
            {
                SessionState.EraseString(PlayStateKey);
                SessionState.EraseFloat(PlayStartKey);
            }
            if (!EditorApplication.isPlayingOrWillChangePlaymode) RestoreSettingsFromDisk(); // heals a leak left by an earlier run
        }

        static void Tick()
        {
            var now = EditorApplication.timeSinceStartup;
            if (now < nextTick) return;
            nextTick = now + 0.25;
            try
            {
                // Tooling opt-in: with no Temp/BusanBridge folder the bridge stays silent and creates nothing.
                if (!Directory.Exists(Dir)) return;
                if (now >= nextHeartbeat)
                {
                    nextHeartbeat = now + 2.0;
                    File.WriteAllText(Path.Combine(Dir, "heartbeat.txt"),
                        $"{DateTime.Now:O} playing={EditorApplication.isPlaying} compiling={EditorApplication.isCompiling} failed={EditorUtility.scriptCompilationFailed}");
                }
                if (!string.IsNullOrEmpty(SessionState.GetString(PlayStateKey, "")))
                {
                    // A started play that ended without reporting (stopped from outside) would block the bridge for good.
                    if (SessionState.GetFloat(PlayStartKey, -1f) >= 0f && !EditorApplication.isPlayingOrWillChangePlaymode)
                    {
                        SessionState.EraseString(PlayStateKey);
                        SessionState.EraseFloat(PlayStartKey);
                        RestoreSettingsFromDisk();
                        Report("ERR play ended before its report");
                        return;
                    }
                    TickPlay(now);
                    return;
                }
                if (EditorApplication.isCompiling || EditorApplication.isUpdating) return;
                if (awaitingCompile)
                {
                    awaitingCompile = false;
                    if (EditorUtility.scriptCompilationFailed)
                    {
                        File.Delete(CommandPath);
                        Report("ERR compile failed; see Editor.log");
                        return;
                    }
                }
                if (EditorApplication.isPlayingOrWillChangePlaymode || !File.Exists(CommandPath)) return;
                var lines = File.ReadAllLines(CommandPath).Where(l => l.Trim().Length > 0).ToList();
                if (lines.Count == 0) { File.Delete(CommandPath); return; }
                var command = lines[0].Trim();
                lines.RemoveAt(0);
                if (lines.Count > 0) File.WriteAllLines(CommandPath, lines); else File.Delete(CommandPath);
                Run(command);
            }
            catch (Exception ex)
            {
                if (File.Exists(CommandPath)) File.Delete(CommandPath);
                Report("ERR " + ex);
            }
        }

        static void Run(string command)
        {
            var parts = command.Split(new[] { ' ' }, 2);
            var argument = parts.Length > 1 ? parts[1].Trim() : "";
            switch (parts[0])
            {
                case "refresh":
                    AssetDatabase.Refresh();
                    awaitingCompile = true;
                    Report("OK refresh");
                    break;
                case "build":
                    RefuseIfOtherSceneDirty();
                    var summary = BusanSliceBuilder.BuildUnattended();
                    Report("OK build " + summary + " " + BuildStats());
                    break;
                case "sweep":
                    if (EditorSceneManager.GetActiveScene().path != ScenePath) EditorSceneManager.OpenScene(ScenePath, OpenSceneMode.Single);
                    Report("OK sweep " + BusanSliceBuilder.SweepCommand());
                    break;
                case "probe": // probe <x> <z> [halfSize] [step]: ASCII map of the road collider layer around a point (diagnostics)
                    if (EditorSceneManager.GetActiveScene().path != ScenePath) EditorSceneManager.OpenScene(ScenePath, OpenSceneMode.Single);
                    Report("OK probe\n" + Probe(argument));
                    break;
                case "playerbuild": // playerbuild <outDir>: Windows player of BusanDrive alone, outside the project; the build settings list is not touched
                    Directory.CreateDirectory(argument);
                    var built = BuildPipeline.BuildPlayer(new BuildPlayerOptions
                    {
                        scenes = new[] { ScenePath },
                        locationPathName = Path.Combine(argument, "BusanDrive.exe"),
                        target = BuildTarget.StandaloneWindows64,
                        targetGroup = BuildTargetGroup.Standalone,
                        options = BuildOptions.None
                    }).summary;
                    Report($"{(built.result == UnityEditor.Build.Reporting.BuildResult.Succeeded ? "OK" : "ERR")} playerbuild result={built.result} seconds={built.totalTime.TotalSeconds:0} sizeMB={built.totalSize / (1024f * 1024f):0.0} errors={built.totalErrors} warnings={built.totalWarnings}");
                    break;
                case "carfront": // where the named front and rear parts of every source car model sit along Z (diagnostics)
                    Report("OK carfront\n" + BusanSliceBuilder.CarFrontReport());
                    break;
                case "prefabinfo": // prefabinfo <asset path>: renderers, triangles and material values (diagnostics)
                    Report("OK prefabinfo\n" + PrefabInfo(argument));
                    break;
                case "meshinfo": // meshinfo <GameObject name>: vertices of a generated mesh with its collider state (diagnostics)
                    if (EditorSceneManager.GetActiveScene().path != ScenePath) EditorSceneManager.OpenScene(ScenePath, OpenSceneMode.Single);
                    {
                        var go = GameObject.Find(argument);
                        var mf = go != null ? go.GetComponent<MeshFilter>() : null;
                        var mc = go != null ? go.GetComponent<MeshCollider>() : null;
                        var info = new StringBuilder();
                        if (mf == null) info.Append("not found");
                        else
                        {
                            var mesh = mf.sharedMesh;
                            info.Append($"verts={mesh.vertexCount} tris={mesh.triangles.Length / 3} bounds={mesh.bounds} collider={(mc != null ? mc.enabled + " mesh=" + (mc.sharedMesh != null) : "none")} layer={go.layer} activeInHierarchy={go.activeInHierarchy}\n");
                            if (mc != null)
                            {
                                var c0 = mesh.bounds.center + go.transform.position;
                                bool direct = mc.Raycast(new Ray(new Vector3(c0.x, 200f, c0.z), Vector3.down), out var dh, 400f);
                                bool world = Physics.Raycast(new Vector3(c0.x, 200f, c0.z), Vector3.down, out var wh, 400f, 1 << 30);
                                info.Append($"rayAtCentre direct={direct} {(direct ? dh.point.y.ToString("0.0") : "")} world={world} {(world ? wh.collider.name + " y=" + wh.point.y.ToString("0.0") : "")} colliderBounds={mc.bounds} readable={mesh.isReadable} cooking={mc.cookingOptions}\n");
                                var temp = new GameObject("tempProbeCollider");
                                temp.layer = 30;
                                var tc = temp.AddComponent<MeshCollider>();
                                tc.sharedMesh = mesh;
                                Physics.SyncTransforms();
                                bool tw = Physics.Raycast(new Vector3(c0.x, 200f, c0.z), Vector3.down, out var th, 400f, 1 << 30);
                                info.Append($"freshCollider bounds={tc.bounds} worldHit={tw} {(tw ? th.collider.name + " y=" + th.point.y.ToString("0.0") : "")}\n");
                                UnityEngine.Object.DestroyImmediate(temp);
                            }
                            var vs = mesh.vertices; var ts = mesh.triangles;
                            for (int i = 0; i < ts.Length; i += 3) info.Append($"tri {vs[ts[i]]:0.0} {vs[ts[i + 1]]:0.0} {vs[ts[i + 2]]:0.0}\n");
                        }
                        Report("OK meshinfo " + info);
                    }
                    break;
                case "lineup": // lineup <outDir>: cars from Temp/BusanBridge/lineup.txt placed in the open scene for the views in views.json, then removed
                    if (EditorSceneManager.GetActiveScene().path != ScenePath) EditorSceneManager.OpenScene(ScenePath, OpenSceneMode.Single);
                    {
                        var spawned = new List<GameObject>();
                        var inv = System.Globalization.CultureInfo.InvariantCulture;
                        foreach (var line in File.ReadAllLines(Path.Combine(Dir, "lineup.txt")).Where(l => l.Trim().Length > 0))
                        {
                            var f = line.Split(' ');
                            var prefab = AssetDatabase.LoadAssetAtPath<GameObject>("Assets/BusanEnvironment/GeneratedSlice/TrafficCars/" + f[0] + ".prefab");
                            var go = (GameObject)PrefabUtility.InstantiatePrefab(prefab);
                            go.transform.SetPositionAndRotation(new Vector3(float.Parse(f[1], inv), float.Parse(f[2], inv), float.Parse(f[3], inv)), Quaternion.Euler(0f, float.Parse(f[4], inv), 0f));
                            var model = go.GetComponent<CarModel>();
                            if (!model.fixedPaint) model.SetPaint(AssetDatabase.LoadAssetAtPath<Material>("Assets/BusanEnvironment/GeneratedSlice/mat-car-" + f[5] + ".mat"));
                            spawned.Add(go);
                        }
                        Physics.SyncTransforms();
                        Capture(argument);
                        foreach (var go in spawned) UnityEngine.Object.DestroyImmediate(go);
                        EditorSceneManager.SaveScene(EditorSceneManager.GetActiveScene());
                    }
                    Report("OK lineup " + argument);
                    break;
                case "treecard":
                    var cardPath = "Assets/BusanEnvironment/GeneratedSlice/tex/tree_card.png";
                    if (File.Exists(cardPath)) File.Delete(cardPath);
                    Report("OK treecard " + BusanSliceTrees.Bake(cardPath));
                    break;
                case "capture":
                    if (EditorSceneManager.GetActiveScene().path != ScenePath) EditorSceneManager.OpenScene(ScenePath, OpenSceneMode.Single);
                    Capture(argument);
                    Report("OK capture " + argument);
                    break;
                case "sheet":
                    PrefabSheet(argument);
                    Report("OK sheet " + argument);
                    break;
                case "settingscheck":
                    Report($"OK settingscheck runInBackground={Application.runInBackground} vSyncCount={QualitySettings.vSyncCount} targetFrameRate={Application.targetFrameRate} qualityLevel={QualitySettings.GetQualityLevel()} shadows={QualitySettings.shadows} antiAliasing={QualitySettings.antiAliasing}");
                    break;
                case "savecheck":
                    AssetDatabase.SaveAssets();
                    Report("OK savecheck");
                    break;
                case "play":
                    RefuseIfOtherSceneDirty();
                    var wanted = ScenePath;
                    foreach (var token in argument.Split(' ')) if (token.StartsWith("scene=")) wanted = token.Substring(6);
                    if (EditorSceneManager.GetActiveScene().path != wanted)
                        EditorSceneManager.OpenScene(wanted, OpenSceneMode.Single);
                    SessionState.SetInt("BusanBridge.PlayErrors", 0);
                    if (File.Exists(Path.Combine(Dir, "play-errors.txt"))) File.Delete(Path.Combine(Dir, "play-errors.txt"));
                    driveStep = -1;
                    shotsTaken = 0;
                    SessionState.SetString(PlayStateKey, argument);
                    SessionState.SetFloat(PlayStartKey, -1f);
                    EditorApplication.isPlaying = true;
                    break;
                default:
                    Report("ERR unknown command " + command);
                    break;
            }
        }


        // ---------- unfocused play, trace, uncapped fps ----------

        static bool PlayHas(string token) => SessionState.GetString(PlayStateKey, "").Split(' ').Contains(token);

        static void OnPlayMode(PlayModeStateChange change)
        {
            if (change == PlayModeStateChange.EnteredPlayMode)
            {
                // Runtime setter only (never PlayerSettings): lets the player loop run while the editor window is not focused.
                if (!string.IsNullOrEmpty(SessionState.GetString(PlayStateKey, ""))) Application.runInBackground = true;
            }
            else if (change == PlayModeStateChange.ExitingPlayMode || change == PlayModeStateChange.EnteredEditMode)
            {
                // Independent of PlayStateKey (erased before the run ends) and of any remembered value (it may have captured a leak).
                RestoreSettingsFromDisk();
            }
        }

        // The editor writes these runtime setters through to ProjectSettings / QualitySettings on save, so the files on disk are the truth.
        static void RestoreSettingsFromDisk()
        {
            try
            {
                var root = Path.GetFullPath(Path.Combine(Application.dataPath, "../ProjectSettings"));
                foreach (var line in File.ReadLines(Path.Combine(root, "ProjectSettings.asset")))
                {
                    var t = line.Trim();
                    if (t.StartsWith("runInBackground:")) { Application.runInBackground = t.Substring(16).Trim() != "0"; break; }
                }
                int level = QualitySettings.GetQualityLevel(), seen = 0;
                foreach (var line in File.ReadLines(Path.Combine(root, "QualitySettings.asset")))
                {
                    var t = line.Trim();
                    if (!t.StartsWith("vSyncCount:")) continue;
                    if (seen++ == level) { QualitySettings.vSyncCount = int.Parse(t.Substring(11).Trim()); break; }
                }
                Application.targetFrameRate = -1; // runtime only, default value
            }
            catch (Exception ex) { Debug.LogWarning("BusanBridge: settings restore failed " + ex.Message); }
        }

        static StringBuilder traceBuffer = new StringBuilder();
        static double nextTrace, lastFrameTime;
        static int lastFrameCount = -1;
        static readonly List<float> frameTimes = new List<float>();
        static readonly List<(float at, float ms)> spikes = new List<(float, float)>();
        static float measureFrom;

        static void TraceTick()
        {
            if (!EditorApplication.isPlaying || string.IsNullOrEmpty(SessionState.GetString(PlayStateKey, ""))) return;
            if (SessionState.GetFloat(PlayStartKey, -1f) < 0f) return;
            bool uncapped = PlayHas("uncapped"), trace = PlayHas("trace");
            if (uncapped)
            {
                Application.targetFrameRate = -1;
                QualitySettings.vSyncCount = 0;
                double nowT = Time.realtimeSinceStartup;
                if (Time.frameCount != lastFrameCount)
                {
                    if (lastFrameCount >= 0 && nowT - SessionState.GetFloat(PlayStartKey, 0f) > measureFrom)
                    {
                        frameTimes.Add((float)(nowT - lastFrameTime));
                        if (nowT - lastFrameTime > 0.04) spikes.Add(((float)(nowT - SessionState.GetFloat(PlayStartKey, 0f)), (float)(nowT - lastFrameTime) * 1000f));
                    }
                    lastFrameCount = Time.frameCount; lastFrameTime = nowT;
                }
            }
            if (!trace) return;
            double now = Time.realtimeSinceStartup;
            if (now < nextTrace) return;
            nextTrace = now + 0.1;
            var vc = UnityEngine.Object.FindObjectOfType<Parkside.Vehicle.VehicleController>();
            var rx = UnityEngine.Object.FindObjectOfType<Parkside.Input.VehicleInputReceiver>();
            var gm = UnityEngine.Object.FindObjectOfType<Parkside.Core.GameManager>();
            if (vc == null) return;
            var inv = System.Globalization.CultureInfo.InvariantCulture;
            float thr = rx != null ? rx.Controls.Throttle : 0f, brk = rx != null ? rx.Controls.Brake : 0f;
            float t = (float)(now - SessionState.GetFloat(PlayStartKey, 0f));
            float pitch = vc.transform.eulerAngles.x; if (pitch > 180f) pitch -= 360f;
            traceBuffer.Append(string.Format(inv, "{0:0.00},{1:0.0},{2},{3:0.00},{4:0.00},{5:0.0},{6:0.0},{7},{8:0.000},{9:0.00}\n", t, vc.SpeedKph, vc.IsReversing ? 1 : 0, thr, brk, vc.transform.position.x, vc.transform.position.z, gm != null && gm.IsRunning ? 1 : 0, vc.transform.position.y, pitch));
            if (traceBuffer.Length > 1500) FlushTrace();
        }

        static void FlushTrace()
        {
            if (traceBuffer.Length == 0) return;
            File.AppendAllText(Path.Combine(Dir, "play-trace.csv"), traceBuffer.ToString());
            traceBuffer.Clear();
        }

        static string FpsSummary()
        {
            if (frameTimes.Count < 5) return "fpsSamples=" + frameTimes.Count;
            var sorted = frameTimes.OrderBy(x => x).ToList();
            float avg = frameTimes.Count / frameTimes.Sum();
            int worst = Mathf.Max(1, sorted.Count / 100);
            float low1 = 1f / sorted.Skip(sorted.Count - worst).Average();
            return $"uncapped[frames={frameTimes.Count} avgFps={avg:0.0} low1pct={low1:0.0} medianMs={sorted[sorted.Count / 2] * 1000f:0.0} p99Ms={sorted[Mathf.Min(sorted.Count - 1, sorted.Count * 99 / 100)] * 1000f:0.0} maxMs={sorted[sorted.Count - 1] * 1000f:0} over40ms={spikes.Count} spikes={string.Join(";", spikes.OrderByDescending(x => x.ms).Take(8).Select(x => x.at.ToString("0.0") + "s:" + x.ms.ToString("0")))}]";
        }

        // play debug tokens: noao, nograde, nofxaa, noshadow, nofog, msaa=<0|2|4|8>: isolate the cause of an artefact in the real Game view
        static void ApplyPlayDebugTokens(string[] state)
        {
            var camMain = Camera.main;
            if (camMain != null)
                foreach (var b in camMain.GetComponents<Behaviour>())
                {
                    string n = b.GetType().Name;
                    if ((state.Contains("noao") && n == "Obscurance") || (state.Contains("nograde") && n == "MapDaylightGrade") || (state.Contains("nofxaa") && n == "MapCameraFXAA")) b.enabled = false;
                }
            if (state.Contains("noshadow")) QualitySettings.shadows = ShadowQuality.Disable;
            if (state.Contains("nofog")) RenderSettings.fog = false;
            // notrees: hide every foliage renderer (finds out whether a screen artefact comes from trees)
            if (state.Contains("notrees"))
                foreach (var mr in UnityEngine.Object.FindObjectsOfType<MeshRenderer>())
                    if (mr.sharedMaterial != null && mr.sharedMaterial.name.Contains("tree")) mr.enabled = false;
            foreach (var token in state) if (token.StartsWith("msaa=")) QualitySettings.antiAliasing = int.Parse(token.Substring(5));
        }

        static string PrefabInfo(string path)
        {
            var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(path);
            if (prefab == null) return "missing " + path;
            var sb = new StringBuilder();
            var rs = prefab.GetComponentsInChildren<Renderer>(true);
            long tris = 0;
            var b = new Bounds(); bool first = true;
            foreach (var r in rs)
            {
                Mesh mesh = null;
                var mf = r.GetComponent<MeshFilter>();
                if (mf != null) mesh = mf.sharedMesh; else if (r is SkinnedMeshRenderer sk) mesh = sk.sharedMesh;
                int t = mesh != null ? mesh.triangles.Length / 3 : 0;
                tris += t;
                var rb = r.bounds; if (first) { b = rb; first = false; } else b.Encapsulate(rb);
                var mats = r.sharedMaterials;
                for (int m = 0; m < mats.Length; m++)
                {
                    var mat = mats[m];
                    if (mat == null) { sb.Append($"{r.name} tris={t} mat=NULL\n"); continue; }
                    string tex = mat.HasProperty("_MainTex") && mat.GetTexture("_MainTex") != null ? mat.GetTexture("_MainTex").name : "-";
                    string col = mat.HasProperty("_Color") ? ColorUtility.ToHtmlStringRGBA(mat.color) : "?";
                    float sm = mat.HasProperty("_Glossiness") ? mat.GetFloat("_Glossiness") : -1f, me = mat.HasProperty("_Metallic") ? mat.GetFloat("_Metallic") : -1f;
                    sb.Append($"{GetPath(r.transform, prefab.transform)} tris={t} sub{m} mat={mat.name} shader={mat.shader.name} color={col} sm={sm:0.00} met={me:0.00} tex={tex} q={mat.renderQueue} mesh={(mesh != null ? mesh.name : "-")} loc={r.transform.localPosition.ToString("0.00")}\n");
                }
            }
            sb.Append($"TOTAL tris={tris} renderers={rs.Length} bounds center={b.center.ToString("0.00")} size={b.size.ToString("0.00")} lods={prefab.GetComponentsInChildren<LODGroup>(true).Length}\n");
            return sb.ToString();
        }

        static string GetPath(Transform t, Transform root)
        {
            var parts = new List<string>();
            for (var c = t; c != null && c != root; c = c.parent) parts.Add(c.name);
            parts.Reverse();
            return string.Join("/", parts);
        }

        static string Probe(string argument)
        {
            var f = argument.Split(' ');
            var inv = System.Globalization.CultureInfo.InvariantCulture;
            float x = float.Parse(f[0], inv), z = float.Parse(f[1], inv);
            float half = f.Length > 2 ? float.Parse(f[2], inv) : 6f, step = f.Length > 3 ? float.Parse(f[3], inv) : 1f;
            Physics.SyncTransforms();
            var sb = new StringBuilder();
            sb.AppendLine($"probe ({x:0.0},{z:0.0}) half={half} step={step}; rows north to south, columns west to east; each cell = heights of every road collider hit");
            for (float dz = half; dz >= -half - 1e-3f; dz -= step)
            {
                for (float dx = -half; dx <= half + 1e-3f; dx += step)
                {
                    var hits = Physics.RaycastAll(new Vector3(x + dx, 200f, z + dz), Vector3.down, 400f, 1 << 30).OrderByDescending(h => h.point.y).ToArray();
                    sb.Append(hits.Length == 0 ? "  .  " : string.Join("/", hits.Select(h => h.point.y.ToString("0.0") + (h.collider.transform.parent.name == "Roads" ? "" : "L" + h.collider.transform.parent.name.Substring(5))))).Append(' ');
                }
                sb.AppendLine();
            }
            return sb.ToString();
        }

        static void RefuseIfOtherSceneDirty()
        {
            for (int i = 0; i < EditorSceneManager.sceneCount; i++)
            {
                var scene = EditorSceneManager.GetSceneAt(i);
                if (scene.isDirty && scene.path != ScenePath)
                    throw new InvalidOperationException("Unsaved changes in " + scene.path + "; not touching them");
            }
        }

        // ---------- play-mode measurement ----------

        static void TickPlay(double now)
        {
            var state = SessionState.GetString(PlayStateKey, "").Split(' ');
            float seconds = float.Parse(state[0], System.Globalization.CultureInfo.InvariantCulture);
            string outDir = state[1];
            bool auto = state.Contains("auto");
            bool driveTest = state.Contains("drivetest");
            int shots = 0;
            foreach (var token in state) if (token.StartsWith("shots=")) shots = int.Parse(token.Substring(6));
            if (!EditorApplication.isPlaying) return;
            float start = SessionState.GetFloat(PlayStartKey, -1f);
            if (start < 0f)
            {
                SessionState.SetFloat(PlayStartKey, Time.realtimeSinceStartup);
                Application.runInBackground = true;
                frameTimes.Clear(); spikes.Clear(); lastFrameCount = -1; measureFrom = 2f; nextTrace = 0; traceBuffer.Clear(); statsSample = "";
                if (File.Exists(Path.Combine(Dir, "play-trace.csv"))) File.Delete(Path.Combine(Dir, "play-trace.csv"));
                if (state.Contains("trace")) File.WriteAllText(Path.Combine(Dir, "play-trace.csv"), "seconds,kph,reversing,throttle,brake,x,z,running,y,pitch\n");
                midSampleTaken = false;
                camSet = false;
                var tour = UnityEngine.Object.FindObjectOfType<DriveAssist>();
                float jumpTo = -1f;
                foreach (var token in state) if (token.StartsWith("jump=")) jumpTo = float.Parse(token.Substring(5), System.Globalization.CultureInfo.InvariantCulture);
                if (jumpTo >= 0f && tour != null) tour.JumpTo(jumpTo);
                if (auto)
                {
                    if (tour == null)
                    {
                        Report("ERR play auto: DriveAssist missing in the scene");
                        SessionState.EraseString(PlayStateKey);
                        SessionState.EraseFloat(PlayStartKey);
                        EditorApplication.isPlaying = false;
                        return;
                    }
                    tour.BeginAutoDrive();
                }
                if (driveTest) BeginDriveTest();
                if (state.Contains("courserun")) BeginCourseRun(state);
                ApplyPlayDebugTokens(state);
                return;
            }
            float elapsed = Time.realtimeSinceStartup - start;
            // cam=<0..2>: switch the vehicle camera after DriveAssist has chosen the driver view (screenshots of the outside of the car)
            if (!camSet && elapsed >= 1.5f)
            {
                camSet = true;
                foreach (var token in state)
                    if (token.StartsWith("cam="))
                    {
                        var vcam = UnityEngine.Object.FindObjectOfType<Parkside.Cameras.VehicleCamera>();
                        if (vcam != null) vcam.SetView(int.Parse(token.Substring(4)));
                    }
            }
            if (driveTest) StepDriveTest(elapsed);
            if (state.Contains("courserun")) StepCourseRun(elapsed);
            if (state.Contains("pausetest")) StepPauseTest(elapsed);
            if (shots > 0 && elapsed >= (shotsTaken + 1) * seconds / (shots + 1))
            {
                shotsTaken++;
                var shotCam = Camera.main;
                Directory.CreateDirectory(outDir);
                if (shotCam != null)
                {
                    // aerial=<metres>: oblique view from above and behind the player, to see several cars of the traffic at once
                    float aerial = 0f;
                    foreach (var token in state) if (token.StartsWith("aerial=")) aerial = float.Parse(token.Substring(7), System.Globalization.CultureInfo.InvariantCulture);
                    var shotPlayer = UnityEngine.Object.FindObjectOfType<Parkside.Vehicle.VehicleController>();
                    var camT = shotCam.transform;
                    var keepPos = camT.position; var keepRot = camT.rotation; var keepFov = shotCam.fieldOfView;
                    if (aerial > 0f && shotPlayer != null)
                    {
                        var fwd = shotPlayer.transform.forward; fwd.y = 0f; fwd.Normalize();
                        camT.position = shotPlayer.transform.position - fwd * aerial * 0.5f + Vector3.up * aerial;
                        camT.LookAt(shotPlayer.transform.position + fwd * aerial * 1.2f);
                        shotCam.fieldOfView = 55f;
                    }
                    // followporter: chase view of an active Porter II of the traffic (nearest to the player), to see a real one in the scene
                    if ((state.Contains("followporter") || state.Contains("followbox")) && shotPlayer != null)
                    {
                        Transform best = null; float bd = 1e9f;
                        foreach (var cm in UnityEngine.Object.FindObjectsOfType<CarModel>())
                            if (cm.modelName == (state.Contains("followbox") ? "BoxTruck" : "PorterII") && cm.gameObject.activeInHierarchy && cm.GetComponentInParent<RouteTraffic>() != null)
                            {
                                float d = (cm.transform.position - shotPlayer.transform.position).magnitude;
                                if (d < bd) { bd = d; best = cm.transform; }
                            }
                        if (best != null)
                        {
                            camT.position = best.position - best.forward * 8f + Vector3.up * 3.2f;
                            camT.LookAt(best.position + Vector3.up * 1.2f);
                            shotCam.fieldOfView = 50f;
                            Debug.Log("BUSAN_BRIDGE porter at " + best.position.ToString("0.0") + " distToPlayer=" + bd.ToString("0"));
                        }
                    }
                    RenderToPng(shotCam, Path.Combine(outDir, $"play-{shotsTaken:00}.png"), 1280, 720);
                    camT.SetPositionAndRotation(keepPos, keepRot); shotCam.fieldOfView = keepFov;
                }
            }
            if (!midSampleTaken && elapsed >= seconds * 0.4f)
            {
                midSampleTaken = true;
                midSample = SampleTraffic();
                statsSample = $"triangles={UnityEditor.UnityStats.triangles} batches={UnityEditor.UnityStats.batches} drawCalls={UnityEditor.UnityStats.drawCalls} shadowCasters={UnityEditor.UnityStats.shadowCasters} setPass={UnityEditor.UnityStats.setPassCalls}";
            }
            // The Game view path includes overlay UI and OnGUI, which Camera.Render leaves out.
            if (!gameViewShotTaken && elapsed >= seconds * 0.7f)
            {
                gameViewShotTaken = true;
                Directory.CreateDirectory(outDir);
                ScreenCapture.CaptureScreenshot(Path.Combine(outDir, "game-view.png"));
            }
            if (elapsed < seconds) return;
            string end = SampleTraffic();
            Directory.CreateDirectory(outDir);
            var cam = Camera.main;
            if (cam != null) RenderToPng(cam, Path.Combine(outDir, "play-end.png"), 1280, 720);
            var report = new StringBuilder();
            report.Append("OK play seconds=").Append(seconds).Append(" fps=").Append((1f / Mathf.Max(Time.smoothDeltaTime, 0.0001f)).ToString("0")).Append(" frames=").Append(Time.frameCount).Append(" gameTime=").Append(Time.timeSinceLevelLoad.ToString("0.0")).Append(" focused=").Append(UnityEditorInternal.InternalEditorUtility.isApplicationActive).Append(" paused=").Append(EditorApplication.isPaused);
            FlushTrace();
            if (state.Contains("uncapped")) report.Append(' ').Append(FpsSummary()).Append(" stats[").Append(statsSample).Append(']');
            report.Append(" runInBackground=").Append(Application.runInBackground);
            report.Append(" traffic[").Append(CompareTraffic(midSample, end)).Append("]");
            var trafficNow = UnityEngine.Object.FindObjectOfType<RouteTraffic>();
            if (trafficNow != null) report.Append(" trafficStats[").Append(trafficNow.StatsLine()).Append("]");
            var player = UnityEngine.Object.FindObjectOfType<Parkside.Vehicle.VehicleController>();
            if (player != null) report.Append(" player=").Append(player.transform.position.ToString("0.0")).Append(" kph=").Append(player.SpeedKph.ToString("0"));
            report.Append(" scene=").Append(EditorSceneManager.GetActiveScene().name).Append(" logErrors=").Append(SessionState.GetInt("BusanBridge.PlayErrors", 0));
            if (driveTest) report.Append(" driveTest[").Append(driveLog).Append("]");
            if (state.Contains("courserun")) report.Append(" courseRun[").Append(CourseRunReport()).Append("]");
            if (state.Contains("pausetest")) report.Append(" pauseTest[").Append(pauseLog).Append("]");
            var manager = UnityEngine.Object.FindObjectOfType<Parkside.Core.GameManager>();
            if (manager != null) report.Append(" running=").Append(manager.IsRunning).Append(" inputReady=").Append(manager.InputReady);
            Report(report.ToString());
            SessionState.EraseString(PlayStateKey);
            SessionState.EraseFloat(PlayStartKey);
            EditorApplication.isPlaying = false;
        }

        // ---------- course run: a steering bot drives the player's own controller along the course ----------
        // courserun [from=<m>] [warp=<n>]: pure pursuit toward the player's lane 9 m + 0.6 s ahead, 50 km/h, slower in bends. Records what a
        // driver would feel: height jumps in one 20 ms step (bumps), pitch jumps, seconds without road under the car, stalls (held at a
        // standstill for 3 s, then moved 15 m on), and the distance from the lane centre. warp runs n fixed steps per real step.

        static float runClock, runS0, runStuckFor, runMaxLat, runSumLat, runOffRoadFor, runQueuedSeconds;
        static int runSteps, runBumps, runPitchJumps, runStalls, runOffRoad, runWarp, runLatSamples, runLat3;
        static Vector3 runLast; static float runLastPitch; static bool runStarted, runDone, runWasOff;
        static readonly List<string> runEvents = new List<string>();

        static void BeginCourseRun(string[] state)
        {
            var gm = UnityEngine.Object.FindObjectOfType<Parkside.Core.GameManager>();
            if (gm != null) gm.enabled = false;
            var receiver = UnityEngine.Object.FindObjectOfType<Parkside.Input.VehicleInputReceiver>();
            if (receiver != null) receiver.enabled = false;
            runS0 = 0f; runWarp = 1;
            foreach (var token in state)
            {
                if (token.StartsWith("from=")) runS0 = float.Parse(token.Substring(5), System.Globalization.CultureInfo.InvariantCulture);
                if (token.StartsWith("warp=")) runWarp = Mathf.Clamp(int.Parse(token.Substring(5)), 1, 6);
            }
            runClock = 0f; runStuckFor = 0f; runMaxLat = 0f; runSumLat = 0f; runOffRoadFor = 0f; runQueuedSeconds = 0f;
            runSteps = runBumps = runPitchJumps = runStalls = runOffRoad = runLatSamples = runLat3 = 0;
            runStarted = false; runDone = false; runWasOff = false; runEvents.Clear();
        }

        static void StepCourseRun(float t)
        {
            while (runClock < t * runWarp && !runDone) { runClock += 0.02f; CourseRunOnce(0.02f); }
        }

        static void CourseRunOnce(float dt)
        {
            var vc = UnityEngine.Object.FindObjectOfType<Parkside.Vehicle.VehicleController>();
            var assist = UnityEngine.Object.FindObjectOfType<DriveAssist>();
            if (vc == null || assist == null) return;
            if (!runStarted)
            {
                assist.JumpTo(runS0);
                runLast = vc.transform.position; runLastPitch = 0f; runStarted = true;
                return;
            }
            var pos = vc.transform.position;
            float s = assist.DistanceNearest(pos);
            if (s >= assist.CourseLength - 40f) { runDone = true; runEvents.Add($"finished s={s:0}"); return; }
            float speed = vc.SpeedMps;
            var target = assist.LanePointAt(s + 9f + speed * 0.6f) - pos; target.y = 0f;
            var fwd = vc.transform.forward; fwd.y = 0f;
            float angle = Vector3.SignedAngle(fwd, target, Vector3.up);
            float steer = Mathf.Clamp(angle * 1.4f, -30f, 30f);
            float wanted = Mathf.Lerp(13.9f, 5f, Mathf.Clamp01(Mathf.Abs(angle) / 25f));
            float throttle = speed < wanted ? 0.85f : 0f, brake = speed > wanted + 2f ? 1f : 0f;
            vc.Simulate(new Parkside.Input.VehicleControlInput(steer, throttle, brake), true, dt);
            runSteps++;
            var now = vc.transform.position;
            float dy = Mathf.Abs(now.y - runLast.y);
            float pitch = vc.transform.eulerAngles.x; if (pitch > 180f) pitch -= 360f;
            if (dy > 0.06f) { runBumps++; if (runEvents.Count < 40) runEvents.Add($"bump s={s:0} ({now.x:0},{now.z:0}) dy={dy:0.00}"); }
            if (Mathf.Abs(pitch - runLastPitch) > 2.5f) { runPitchJumps++; if (runEvents.Count < 40) runEvents.Add($"pitch s={s:0} ({now.x:0},{now.z:0}) {runLastPitch:0.0}->{pitch:0.0}"); }
            bool road = OnRoad(now);
            if (!road) { runOffRoadFor += dt; if (runOffRoadFor >= 0.5f && runOffRoadFor - dt < 0.5f) { runOffRoad++; if (runEvents.Count < 40) runEvents.Add($"offroad s={s:0} ({now.x:0},{now.z:0})"); } }
            else runOffRoadFor = 0f;
            // held behind a car of the traffic (speed cap 0) is queueing, not a stall of the road surface
            bool queued = vc.SpeedCap <= 0.01f;
            if (queued) runQueuedSeconds += dt;
            if (speed < 0.5f && wanted > 2f && !queued) runStuckFor += dt; else runStuckFor = 0f;
            if (runStuckFor > 3f)
            {
                runStalls++; runStuckFor = 0f;
                if (runEvents.Count < 40) runEvents.Add($"stall s={s:0} ({now.x:0},{now.z:0})");
                assist.JumpTo(s + 15f);
                now = vc.transform.position;
                pitch = vc.transform.eulerAngles.x; if (pitch > 180f) pitch -= 360f;
            }
            if (runSteps % 25 == 0)
            {
                // the nearest course point is up to ~6 m off along the road (points ~12 m apart): measure across the lane line instead
                var la = assist.LanePointAt(s - 12f); var lb = assist.LanePointAt(s + 12f);
                var lane = assist.LanePointAt(s); lane.y = now.y;
                var ab = new Vector2(lb.x - la.x, lb.z - la.z); var ap = new Vector2(now.x - la.x, now.z - la.z);
                float lat = ab.sqrMagnitude > 1f ? Mathf.Abs(ab.x * ap.y - ab.y * ap.x) / ab.magnitude : Vector3.Distance(lane, now);
                runMaxLat = Mathf.Max(runMaxLat, lat); runSumLat += lat; runLatSamples++;
                if (lat > 3f)
                {
                    runLat3++;
                    if (!runWasOff && runEvents.Count < 40) runEvents.Add($"laneOff s={s:0} ({now.x:0},{now.z:0}) dev={lat:0.0} roadUnderLane={OnRoad(lane)}");
                    runWasOff = true;
                }
                else runWasOff = false;
            }
            runLast = now; runLastPitch = pitch;
        }

        static string CourseRunReport()
        {
            var vc = UnityEngine.Object.FindObjectOfType<Parkside.Vehicle.VehicleController>();
            var assist = UnityEngine.Object.FindObjectOfType<DriveAssist>();
            float s = vc != null && assist != null ? assist.DistanceNearest(vc.transform.position) : -1f;
            return $"from={runS0:0} reached={s:0} of {(assist != null ? assist.CourseLength : 0f):0} simSeconds={runSteps * 0.02f:0} queuedBehindTraffic={runQueuedSeconds:0}s bumps={runBumps} pitchJumps={runPitchJumps} offRoad={runOffRoad} stalls={runStalls} " +
                   $"laneDevMean={(runLatSamples > 0 ? runSumLat / runLatSamples : 0f):0.00} laneDevMax={runMaxLat:0.0} laneDevOver3m={runLat3}/{runLatSamples} events: {string.Join("; ", runEvents)}";
        }

        // ---------- fixed-input driving test (keyboard cannot be simulated, so Simulate is called directly) ----------

        static void BeginDriveTest()
        {
            var gm = UnityEngine.Object.FindObjectOfType<Parkside.Core.GameManager>();
            if (gm != null) gm.enabled = false;           // otherwise GameManager.Update also simulates with real input
            var receiver = UnityEngine.Object.FindObjectOfType<Parkside.Input.VehicleInputReceiver>();
            if (receiver != null) receiver.enabled = false; // the test feeds DriveKeyboardSource.Evaluate directly
            driveLog = "";
            driveStep = 0;
            driveStepStart = -1f;
            driveClock = 0f;
            driveLastSecond = -1;
        }

        static bool OnRoad(Vector3 p) => Physics.Raycast(p + Vector3.up * 1.5f, Vector3.down, 4f, 1 << 30);

        static float driveClock;

        // The bridge ticks at 4 Hz, so the test advances its own fixed 50 Hz clock to cover the elapsed real time.
        static void StepDriveTest(float t)
        {
            if (driveStep == 0 && driveStepStart < 0f && driveClock > t) driveClock = 0f;
            while (driveClock < t) { driveClock += 0.02f; DriveOnce(driveClock, 0.02f); }
        }

        // pausetest: a pause from the HUD button must hold, a pause from losing focus must end when focus is back.
        // DriveAssist only resumes with the application focused, so "focused" in the report says whether the run counts.
        static int pauseStep;
        static string pauseLog = "";

        static void StepPauseTest(float t)
        {
            var manager = UnityEngine.Object.FindObjectOfType<Parkside.Core.GameManager>();
            var assist = UnityEngine.Object.FindObjectOfType<DriveAssist>();
            if (manager == null || assist == null) return;
            switch (pauseStep)
            {
                case 0:
                    if (t < 4f) return;
                    pauseLog += $"focused={Application.isFocused} runningBefore={manager.IsRunning} ";
                    manager.TogglePractice();
                    pauseStep = 1;
                    break;
                case 1:
                    if (t < 6f) return;
                    pauseLog += $"hudPauseHolds={!manager.IsRunning} ";
                    manager.TogglePractice();
                    pauseStep = 2;
                    break;
                case 2:
                    if (t < 7f) return;
                    pauseLog += $"hudStartRuns={manager.IsRunning} ";
                    manager.SendMessage("OnApplicationFocus", false);
                    assist.SendMessage("OnApplicationFocus", false);
                    pauseLog += $"pausedByFocus={!manager.IsRunning} ";
                    pauseStep = 3;
                    break;
                case 3:
                    if (t < 8f) return;
                    pauseLog += $"resumedAfterFocus={manager.IsRunning} focusedAtEnd={Application.isFocused} ";
                    pauseStep = 4;
                    break;
            }
        }

        static void DriveOnce(float t, float dt)
        {
            var vc = UnityEngine.Object.FindObjectOfType<Parkside.Vehicle.VehicleController>();
            var assist = UnityEngine.Object.FindObjectOfType<DriveAssist>();
            if (vc == null || assist == null || driveStep < 0) return;
            if (driveStepStart < 0f) driveStepStart = t;
            float local = t - driveStepStart;
            Parkside.Input.VehicleControlInput Input(float steer, float throttle, float brake) => new Parkside.Input.VehicleControlInput(steer, throttle, brake);
            switch (driveStep)
            {
                case 0: // road edge: aim 25 degrees off the carriageway and hold the throttle; the car must slide along or stop on the road
                    if (local < 0.05f)
                    {
                        assist.JumpTo(1500f);
                        vc.transform.Rotate(0f, 25f, 0f);
                        driveStart = vc.transform.position;
                        vc.Simulate(Input(0f, 0f, 0f), true, dt);
                        return;
                    }
                    vc.Simulate(Input(0f, 0.7f, 0f), true, dt);
                    if ((int)local != driveLastSecond) { driveLastSecond = (int)local; driveLog += $"t{driveLastSecond}:({vc.transform.position.x:0},{vc.transform.position.z:0})@{vc.SpeedKph:0} "; }
                    if (local > 6f)
                    {
                        driveLog += $"edge[start={driveStart.ToString("0.0")} end={vc.transform.position.ToString("0.0")} moved={Vector3.Distance(driveStart, vc.transform.position):0}m kph={vc.SpeedKph:0} onRoad={OnRoad(vc.transform.position)}] ";
                        driveStep = 1; driveStepStart = -1f;
                    }
                    break;
                case 1: // side street entry: straight approach, then pure pursuit toward a point 20 m inside the side street
                    if (local < 0.05f)
                    {
                        var lines = File.ReadAllLines(Path.Combine(Dir, "mouths.txt")).Where(l => l.Trim().Length > 0).ToArray();
                        var f = lines[Mathf.Min(lines.Length - 1, lines.Length / 3)].Split(' ');
                        var inv = System.Globalization.CultureInfo.InvariantCulture;
                        driveMouth = new Vector3(float.Parse(f[0], inv), float.Parse(f[1], inv), float.Parse(f[2], inv));
                        driveMouthDir = new Vector3(float.Parse(f[3], inv), 0f, float.Parse(f[4], inv));
                        assist.JumpTo(assist.DistanceNearest(driveMouth) - 22f);
                        vc.Simulate(Input(0f, 0f, 0f), true, dt);
                        return;
                    }
                    {
                        var to = driveMouth - vc.transform.position; to.y = 0f;
                        float along = Vector3.Dot(to, vc.transform.forward);
                        var aim = driveMouth + driveMouthDir * 20f - vc.transform.position; aim.y = 0f;
                        float steer = along < 10f ? Mathf.Clamp(Vector3.SignedAngle(vc.transform.forward, aim, Vector3.up) * 1.2f, -30f, 30f) : 0f;
                        vc.Simulate(Input(steer, 0.3f, 0f), true, dt);
                    }
                    if (local > 9f)
                    {
                        var rel = vc.transform.position - driveMouth; rel.y = 0f;
                        bool inside = Vector3.Dot(rel, driveMouthDir) > 5f && rel.magnitude < 60f;
                        driveLog += $"sidestreet[mouth={driveMouth.ToString("0")} car={vc.transform.position.ToString("0.0")} enteredSideStreet={inside} onRoad={OnRoad(vc.transform.position)} kph={vc.SpeedKph:0}] ";
                        driveStep = 2; driveStepStart = -1f;
                    }
                    break;
                case 2: // return with R
                    assist.ReturnToCourse();
                    {
                        driveLog += $"returnR[car={vc.transform.position.ToString("0.0")} onRoad={OnRoad(vc.transform.position)} kph={vc.SpeedKph:0}] ";
                    }
                    driveStep = 3; driveStepStart = -1f;
                    break;
                case 3: // approach a car standing still in the player's lane
                    if (local < 0.05f)
                    {
                        assist.JumpTo(700f);
                        var tr = UnityEngine.Object.FindObjectOfType<RouteTraffic>();
                        stoppedCar = tr != null ? tr.TestPlaceStoppedAhead(vc.transform.position, vc.transform.forward, 45f) : null;
                        stopMin = 999f; stopPassedAt = -1f; stopHeldAt = -1f; stopGapAtHold = -1f;
                        vc.Simulate(Input(0f, 0f, 0f), true, dt);
                        return;
                    }
                    vc.Simulate(Input(0f, 0.7f, 0f), true, dt);
                    if (stoppedCar != null)
                    {
                        var rel = stoppedCar.position - vc.transform.position; rel.y = 0f;
                        float ahead = Vector3.Dot(rel, vc.transform.forward);
                        stopMin = Mathf.Min(stopMin, ahead - 4.6f);
                        if ((int)local != driveLastSecond && (int)local % 3 == 0) { driveLastSecond = (int)local; driveLog += $"[t{(int)local} gap={ahead - 4.6f:0.0} v={vc.SpeedMps:0.0} cap={vc.SpeedCap:0.0} rev={vc.IsReversing} carActive={stoppedCar.gameObject.activeSelf} fwd={Vector3.Dot(stoppedCar.forward, vc.transform.forward):0.00}] "; }
                        if (stopHeldAt < 0f && local > 3f && vc.SpeedMps < 0.3f) { stopHeldAt = local; stopGapAtHold = ahead - 4.6f; }
                        if (stopPassedAt < 0f && ahead < -1f) stopPassedAt = local;
                    }
                    if (local > 20f)
                    {
                        driveLog += $"stoppedCarAhead[heldAtT={stopHeldAt:0.0} bumperGapWhenHeld={stopGapAtHold:0.0}m minBumperGap={stopMin:0.0}m passedAtT={stopPassedAt:0.0} (bypass after 4 s held) endKph={vc.SpeedKph:0}] ";
                        driveStep = 4; driveStepStart = -1f;
                    }
                    break;
                case 4: // reversing, then R: must come back facing forward with the steering cleared
                    if (local < 0.05f) { assist.JumpTo(2000f); vc.ToggleDirection(); vc.Simulate(Input(0f, 0f, 0f), true, dt); return; }
                    if (local < 1.5f) { vc.Simulate(Input(20f, 0.5f, 0f), true, dt); return; }
                    {
                        bool wasReversing = vc.IsReversing;
                        assist.ReturnToCourse();
                        driveLog += $"reverseThenR[reversingBefore={wasReversing} reversingAfter={vc.IsReversing}] ";
                        driveStep = 5; driveStepStart = -1f;
                    }
                    break;
                case 5: // DriveKeyboardSource rules, called through Evaluate at the receiver's 10 Hz
                    if (local < 0.05f)
                    {
                        assist.JumpTo(2000f);
                        keySrc = UnityEngine.Object.FindObjectOfType<BusanEnvironment.DriveKeyboardSource>();
                        if (keySrc == null) { driveLog += "keys[ERROR no DriveKeyboardSource] "; driveStep = 6; driveStepStart = -1f; return; }
                        keySrc.IgnoreRunState = true;
                        keyStart = vc.transform.position; keyForward = vc.transform.forward;
                        keyPhase = 0; keyT0 = 0f; keyTick = 0; keyResult = ""; keyStopAt = -1f; keyPressAt = -1f;
                        vc.Simulate(Input(0f, 0f, 0f), true, dt);
                        return;
                    }
                    KeyTest(vc, local, dt);
                    if (keyPhase >= 99 || local > 45f)
                    {
                        driveLog += $"keys[{keyResult}{(keyPhase >= 99 ? "" : " TIMEOUT phase=" + keyPhase)}] ";
                        driveStep = 6; driveStepStart = -1f;
                    }
                    break;
                case 6: // 15 km/h from the course into a class 6 alley and to its end
                    AlleyDrive(vc, assist, local, dt);
                    break;

            }
        }

        // ---------- keyboard rule test ----------

        static BusanEnvironment.DriveKeyboardSource keySrc;
        static Vector3 keyStart, keyForward;
        static int keyPhase, keyTick;
        static float keyT0, keyStopAt, keyPressAt;
        static string keyResult = "";
        static Parkside.Input.InputSnapshot keySnap;
        static float keyRevAt = -1f, keyHold1, keyHold2, keyNewW, keyRevKph, keyRevBack, keyFwdKph;
        static bool keySpaceReversed;

        static void KeyPress(Parkside.Vehicle.VehicleController vc, bool accel, bool brake, bool brakeOnly, float dt)
        {
            // the receiver polls at 10 Hz: evaluate every fifth 20 ms tick and hold the snapshot in between
            if (keyTick++ % 5 == 0) keySnap = keySrc.Evaluate(accel, brake, brakeOnly, false, false, 0.1f);
            vc.Simulate(new Parkside.Input.VehicleControlInput(keySnap.steeringDegrees, keySnap.throttle, keySnap.brake), true, dt);
        }

        static void KeyTest(Parkside.Vehicle.VehicleController vc, float local, float dt)
        {
            float t = local - keyT0;
            switch (keyPhase)
            {
                case 0: // standstill, no key
                    KeyPress(vc, false, false, false, dt);
                    if (t > 0.3f) { keyPhase = 1; keyT0 = local; keyPressAt = local; keyRevAt = -1f; }
                    break;
                case 1: // S pressed anew at a standstill: must reverse at once; hold 3 s
                    KeyPress(vc, false, true, true, dt);
                    if (keyRevAt < 0f && vc.IsReversing) keyRevAt = local - keyPressAt;
                    if (t > 3f)
                    {
                        keyRevKph = vc.SpeedKph;
                        keyRevBack = -Vector3.Dot(vc.transform.position - keyStart, keyForward);
                        keyPhase = 2; keyT0 = local; keyStopAt = -1f;
                    }
                    break;
                case 2: // W while reversing: brakes, then after 0.8 s at a standstill the car turns forward
                    KeyPress(vc, true, false, false, dt);
                    if (keyStopAt < 0f && vc.SpeedMps < 0.3f) keyStopAt = local;
                    if (keyStopAt >= 0f && !vc.IsReversing) { keyHold1 = local - keyStopAt; keyPhase = 3; keyT0 = local; }
                    if (t > 12f) keyPhase = 99;
                    break;
                case 3: // W is throttle again going forward
                    KeyPress(vc, true, false, false, dt);
                    if (t > 2.5f) { keyFwdKph = vc.SpeedKph; keyPhase = 4; keyT0 = local; keyStopAt = -1f; }
                    break;
                case 4: // S while rolling forward: brake to a stop, keep holding: reverse after 0.8 s
                    KeyPress(vc, false, true, true, dt);
                    if (keyStopAt < 0f && vc.SpeedMps < 0.3f) keyStopAt = local;
                    if (keyStopAt >= 0f && vc.IsReversing) { keyHold2 = local - keyStopAt; keyPhase = 5; keyT0 = local; }
                    if (t > 12f) keyPhase = 99;
                    break;
                case 5: // keys up, car stops (reversing, standing)
                    KeyPress(vc, false, false, false, dt);
                    if (t > 1.5f) { keyPhase = 6; keyT0 = local; keyPressAt = local; keyNewW = -1f; }
                    break;
                case 6: // W pressed anew while reversing and standing: forward at once
                    KeyPress(vc, true, false, false, dt);
                    if (keyNewW < 0f && !vc.IsReversing) keyNewW = local - keyPressAt;
                    if (t > 1f) { keyPhase = 7; keyT0 = local; }
                    break;
                case 7: // keys up until stopped, forward
                    KeyPress(vc, false, false, false, dt);
                    if (t > 4f) { keyPhase = 8; keyT0 = local; }
                    break;
                case 8: // Space only, 2.5 s: must never reverse
                    KeyPress(vc, false, true, false, dt);
                    if (t > 2.5f)
                    {
                        keySpaceReversed = vc.IsReversing;
                        keyResult = $"immediateReverse={keyRevAt:0.00}s reverseKph={keyRevKph:0.0} movedBack={keyRevBack:0.0}m wBrakesThenForward={keyHold1:0.00}s forwardKph={keyFwdKph:0} sHoldThenReverse={keyHold2:0.00}s newWForward={keyNewW:0.00}s spaceReversed={keySpaceReversed}";
                        keyPhase = 99;
                    }
                    break;
            }
        }

        // ---------- 15 km/h alley entry ----------

        static Vector3[] alleyPath;
        static float alleyLength, alleyHalf, alleyMaxDev, alleyMaxKph, alleyStartedAt;
        static int alleyWay, alleyOffRoad, alleyFrames;
        static Vector3 alleyMouth, alleyDir;
        static bool alleyEntered, alleyDone;

        static void AlleyDrive(Parkside.Vehicle.VehicleController vc, DriveAssist assist, float local, float dt)
        {
            var inv = System.Globalization.CultureInfo.InvariantCulture;
            if (local < 0.05f)
            {
                var file = Path.Combine(Dir, "alleys.txt");
                var best = new List<Vector3>(); int bestWay = 0; float bestHalf = 0f; float bestLen = 0f;
                foreach (var line in File.ReadAllLines(file).Where(l => l.Trim().Length > 0))
                {
                    var f = line.Split(' ');
                    var pts = f.Skip(3).Select(q => { var c = q.Split(','); return new Vector3(float.Parse(c[0], inv), float.Parse(c[1], inv), float.Parse(c[2], inv)); }).ToList();
                    float len = 0f; for (int i = 0; i < pts.Count - 1; i++) len += Vector3.Distance(pts[i], pts[i + 1]);
                    // a gentle first 15 m is needed for a 90 degree entry from the course; prefer the longest alley beyond that
                    if (pts.Count >= 3 && len > bestLen && len < 220f) { best = pts; bestWay = int.Parse(f[0]); bestHalf = float.Parse(f[1], inv); bestLen = len; }
                }
                if (best.Count < 2) { driveLog += "alley[ERROR no alley mouth on the course] "; driveStep = 7; return; }
                alleyWay = bestWay; alleyHalf = bestHalf; alleyLength = bestLen; alleyMouth = best[0];
                alleyDir = best[1] - best[0]; alleyDir.y = 0f; alleyDir.Normalize();
                assist.JumpTo(assist.DistanceNearest(alleyMouth) - 26f);
                var p0 = vc.transform.position; var tan = vc.transform.forward; tan.y = 0f; tan.Normalize();
                // human line: lane -> corner -> alley centre (quadratic bezier through the lane/alley centre lines' crossing)
                float cross = tan.x * alleyDir.z - tan.z * alleyDir.x;
                var m2 = alleyMouth - p0;
                var corner = Mathf.Abs(cross) > 0.2f ? p0 + tan * ((m2.x * alleyDir.z - m2.z * alleyDir.x) / cross) : alleyMouth;
                var inside = new List<Vector3>(); float acc = 0f;
                for (int i = 0; i < best.Count - 1; i++)
                {
                    float seg = Vector3.Distance(best[i], best[i + 1]);
                    if (acc + seg >= 9f) { inside.Add(Vector3.Lerp(best[i], best[i + 1], (9f - acc) / seg)); inside.AddRange(best.Skip(i + 1)); break; }
                    acc += seg;
                }
                var path = new List<Vector3> { p0 };
                var q0 = p0 + tan * Mathf.Max(0f, Vector3.Dot(corner - p0, tan) - 12f);
                for (int k = 0; k <= 16; k++)
                {
                    float u = k / 16f;
                    path.Add((1 - u) * (1 - u) * q0 + 2 * (1 - u) * u * corner + u * u * inside[0]);
                }
                path.AddRange(inside.Skip(1));
                alleyPath = path.ToArray();
                alleyMaxDev = 0f; alleyMaxKph = 0f; alleyOffRoad = 0; alleyFrames = 0; alleyEntered = false; alleyDone = false; alleyStartedAt = local;
                vc.Simulate(new Parkside.Input.VehicleControlInput(0f, 0f, 0f), true, dt);
                return;
            }
            if (alleyDone) return;
            // pure pursuit, 5 m look-ahead, held at 15 km/h
            var pos = vc.transform.position;
            int near = 0; float nearD = float.MaxValue; float along = 0f, nearAlong = 0f;
            for (int i = 0; i < alleyPath.Length - 1; i++)
            {
                var a = alleyPath[i]; var b = alleyPath[i + 1]; var ab = b - a; ab.y = 0f;
                float l2 = Mathf.Max(ab.sqrMagnitude, 1e-4f);
                float t = Mathf.Clamp01(Vector3.Dot(new Vector3(pos.x - a.x, 0f, pos.z - a.z), ab) / l2);
                var c = a + (b - a) * t;
                float d = Vector2.Distance(new Vector2(pos.x, pos.z), new Vector2(c.x, c.z));
                if (d < nearD) { nearD = d; near = i; nearAlong = along + Mathf.Sqrt(l2) * t; }
                along += Mathf.Sqrt(l2);
            }
            float target = nearAlong + 5f, walk = 0f; var aim = alleyPath[alleyPath.Length - 1];
            for (int i = 0; i < alleyPath.Length - 1; i++)
            {
                float seg = Vector3.Distance(alleyPath[i], alleyPath[i + 1]);
                if (walk + seg >= target) { aim = Vector3.Lerp(alleyPath[i], alleyPath[i + 1], (target - walk) / seg); break; }
                walk += seg;
            }
            var toAim = aim - pos; toAim.y = 0f;
            float alpha = Vector3.SignedAngle(vc.transform.forward, toAim, Vector3.up) * Mathf.Deg2Rad;
            float steer = Mathf.Clamp(Mathf.Atan2(2f * 2.7f * Mathf.Sin(alpha), 5f) * Mathf.Rad2Deg, -30f, 30f);
            float throttle = Mathf.Clamp01(0.19f + (4.17f - vc.SpeedMps) * 0.5f);
            bool finalStretch = nearAlong > along - 3f;
            vc.Simulate(new Parkside.Input.VehicleControlInput(steer, finalStretch ? 0f : throttle, finalStretch ? 1f : 0f), true, dt);
            alleyFrames++;
            if (nearAlong > 26f) alleyMaxDev = Mathf.Max(alleyMaxDev, nearD);
            alleyMaxKph = Mathf.Max(alleyMaxKph, vc.SpeedKph);
            if (!OnRoad(pos)) alleyOffRoad++;
            if (Vector3.Dot(new Vector3(pos.x - alleyMouth.x, 0f, pos.z - alleyMouth.z), alleyDir) > 5f) alleyEntered = true;
            float sinceStart = local - alleyStartedAt;
            bool atEnd = Vector2.Distance(new Vector2(pos.x, pos.z), new Vector2(alleyPath[alleyPath.Length - 1].x, alleyPath[alleyPath.Length - 1].z)) < 4f;
            bool stalled = sinceStart > 6f && vc.SpeedMps < 0.15f && !finalStretch;
            if (atEnd || stalled || sinceStart > 90f)
            {
                alleyDone = true;
                driveLog += $"alley[way={alleyWay} length={alleyLength:0}m halfWidth={alleyHalf:0.0} entered={alleyEntered} reachedEnd={atEnd} progress={nearAlong:0}/{along:0}m maxDevFromLine={alleyMaxDev:0.0}m offRoadFrames={alleyOffRoad}/{alleyFrames} maxKph={alleyMaxKph:0.0} seconds={sinceStart:0}{(stalled ? " STALLED at " + pos.ToString("0") : "")}] ";
                driveStep = 7;
            }
        }

        static string SampleTraffic()
        {
            var traffic = UnityEngine.Object.FindObjectOfType<RouteTraffic>();
            if (traffic == null) return "";
            var sb = new StringBuilder();
            for (int i = 0; i < traffic.transform.childCount; i++)
            {
                var p = traffic.transform.GetChild(i).position;
                sb.Append(p.x.ToString("0.0")).Append(',').Append(p.y.ToString("0.0")).Append(',').Append(p.z.ToString("0.0")).Append(';');
            }
            return sb.ToString();
        }

        static string CompareTraffic(string a, string b)
        {
            var pa = a.Split(new[] { ';' }, StringSplitOptions.RemoveEmptyEntries);
            var pb = b.Split(new[] { ';' }, StringSplitOptions.RemoveEmptyEntries);
            if (pa.Length == 0 || pa.Length != pb.Length) return "cars=" + pb.Length + " nocompare";
            int moved = 0;
            float total = 0f;
            for (int i = 0; i < pa.Length; i++)
            {
                float d = Vector3.Distance(Parse(pa[i]), Parse(pb[i]));
                total += d;
                if (d > 1f) moved++;
            }
            return "cars=" + pa.Length + " moved=" + moved + " meanMetres=" + (total / pa.Length).ToString("0");
        }

        static Vector3 Parse(string s)
        {
            var v = s.Split(',');
            var c = System.Globalization.CultureInfo.InvariantCulture;
            return new Vector3(float.Parse(v[0], c), float.Parse(v[1], c), float.Parse(v[2], c));
        }

        // ---------- offscreen capture ----------

        // Renders through the scene's main camera so post-processing is included, then puts the
        // camera back. Shadows are switched on only for the duration (the quality level ships with
        // shadows off; DriveAssist does the same at runtime).
        static void Capture(string argument)
        {
            var flags = argument.Split(' ');
            string outDir = flags[0];
            var set = JsonUtility.FromJson<ViewSet>(File.ReadAllText(Path.Combine(Dir, "views.json")));
            Directory.CreateDirectory(outDir);
            var cam = Camera.main;
            if (cam == null) throw new InvalidOperationException("No main camera in the open scene");
            var t = cam.transform;
            var savedPos = t.position; var savedRot = t.rotation; var savedFov = cam.fieldOfView;
            var savedTarget = cam.targetTexture; var savedOrtho = cam.orthographic;
            var savedShadows = QualitySettings.shadows; var savedDistance = QualitySettings.shadowDistance;
            int savedCascades = QualitySettings.shadowCascades; var savedResolution = QualitySettings.shadowResolution; var savedProjection = QualitySettings.shadowProjection;
            // debug flags after the directory: noao (Kino AO off), nofx (all post effects off), nofog
            var disabled = new List<Behaviour>();
            bool savedFog = RenderSettings.fog;
            if (flags.Contains("noao") || flags.Contains("nofx"))
                foreach (var b in cam.GetComponents<Behaviour>())
                    if (b.enabled && (flags.Contains("nofx") ? b.GetType().Namespace != "UnityEngine" && !(b is Camera) : b.GetType().Name == "Obscurance")) { b.enabled = false; disabled.Add(b); }
            if (flags.Contains("nofog")) RenderSettings.fog = false;
            // mask: foliage rendered flat magenta (use with nofx nofog) so tools can measure leaf pixels
            var maskMat = flags.Contains("mask") ? AssetDatabase.LoadAssetAtPath<Material>("Assets/BusanEnvironment/GeneratedSlice/mat-tree.mat") : null;
            if (maskMat != null) maskMat.SetFloat("_Mask", 1f);
            try
            {
                QualitySettings.shadows = ShadowQuality.All;
                QualitySettings.shadowDistance = 300f;
                QualitySettings.shadowCascades = 4;                    // same shadow set-up as DriveAssist applies at runtime
                QualitySettings.shadowResolution = ShadowResolution.High;
                QualitySettings.shadowProjection = ShadowProjection.StableFit;
                cam.orthographic = false;
                foreach (var view in set.views)
                {
                    cam.fieldOfView = view.fov;
                    t.position = new Vector3(view.px, view.py, view.pz);
                    t.LookAt(new Vector3(view.tx, view.ty, view.tz));
                    RenderToPng(cam, Path.Combine(outDir, view.name + ".png"), set.width, set.height);
                }
            }
            finally
            {
                t.SetPositionAndRotation(savedPos, savedRot);
                cam.fieldOfView = savedFov;
                cam.orthographic = savedOrtho;
                cam.targetTexture = savedTarget;
                QualitySettings.shadows = savedShadows;
                QualitySettings.shadowDistance = savedDistance;
                QualitySettings.shadowCascades = savedCascades; QualitySettings.shadowResolution = savedResolution; QualitySettings.shadowProjection = savedProjection;
                foreach (var b in disabled) b.enabled = true;
                RenderSettings.fog = savedFog;
                if (maskMat != null) maskMat.SetFloat("_Mask", 0f);
            }
        }

        static string BuildStats()
        {
            var scene = Path.GetFullPath(Path.Combine(Application.dataPath, "../Assets/_Parkside/Scenes/BusanDrive.unity"));
            long size = File.Exists(scene) ? new FileInfo(scene).Length : -1;
            var root = Path.GetFullPath(Path.Combine(Application.dataPath, "BusanEnvironment/GeneratedSlice"));
            int assets = Directory.Exists(root) ? Directory.GetFiles(root, "*", SearchOption.AllDirectories).Count(f => !f.EndsWith(".meta")) : 0;
            return $"sceneBytes={size} generatedFiles={assets}";
        }

        // Contact sheet of prefabs in an isolated preview scene, so nothing touches the
        // open scene. Reads prefab paths from Temp/BusanBridge/sheet.txt.
        static void PrefabSheet(string outPng)
        {
            var paths = File.ReadAllLines(Path.Combine(Dir, "sheet.txt")).Where(l => l.Trim().Length > 0).ToArray();
            const int cell = 320, columns = 6;
            int rows = Mathf.CeilToInt(paths.Length / (float)columns);
            var sheet = new Texture2D(cell * columns, cell * rows, TextureFormat.RGB24, false);
            var preview = EditorSceneManager.NewPreviewScene();
            var index = new StringBuilder();
            try
            {
                var lightGo = new GameObject("Sun");
                UnityEngine.SceneManagement.SceneManager.MoveGameObjectToScene(lightGo, preview);
                var light = lightGo.AddComponent<Light>();
                light.type = LightType.Directional;
                light.intensity = 1.3f;
                lightGo.transform.rotation = Quaternion.Euler(45f, 35f, 0f);
                var camGo = new GameObject("Camera");
                UnityEngine.SceneManagement.SceneManager.MoveGameObjectToScene(camGo, preview);
                var cam = camGo.AddComponent<Camera>();
                cam.scene = preview;
                cam.clearFlags = CameraClearFlags.SolidColor;
                cam.backgroundColor = new Color(0.72f, 0.78f, 0.84f);
                cam.farClipPlane = 5000f;
                var rt = new RenderTexture(cell, cell, 24) { antiAliasing = 4 };
                cam.targetTexture = rt;
                for (int i = 0; i < paths.Length; i++)
                {
                    var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(paths[i].Trim());
                    if (prefab == null) { index.AppendLine(i + " MISSING " + paths[i]); continue; }
                    var instance = (GameObject)PrefabUtility.InstantiatePrefab(prefab, preview);
                    var renderers = instance.GetComponentsInChildren<Renderer>();
                    long tris = instance.GetComponentsInChildren<MeshFilter>().Where(f => f.sharedMesh != null).Sum(f => (long)f.sharedMesh.triangles.Length / 3);
                    if (renderers.Length > 0)
                    {
                        var bounds = renderers[0].bounds;
                        foreach (var r in renderers) bounds.Encapsulate(r.bounds);
                        float radius = Mathf.Max(bounds.extents.magnitude, 0.5f);
                        cam.transform.position = bounds.center + new Vector3(0.75f, 0.45f, -0.9f).normalized * radius * 2.7f;
                        cam.transform.LookAt(bounds.center);
                        cam.Render();
                        RenderTexture.active = rt;
                        sheet.ReadPixels(new Rect(0, 0, cell, cell), (i % columns) * cell, (rows - 1 - i / columns) * cell);
                        index.AppendLine($"{i} size={bounds.size.x:0.0}x{bounds.size.y:0.0}x{bounds.size.z:0.0} tris={tris} renderers={renderers.Length} {Path.GetFileNameWithoutExtension(paths[i])}");
                    }
                    else index.AppendLine(i + " NO_RENDERER " + paths[i]);
                    UnityEngine.Object.DestroyImmediate(instance);
                }
                RenderTexture.active = null;
                cam.targetTexture = null;
                UnityEngine.Object.DestroyImmediate(rt);
                sheet.Apply();
                Directory.CreateDirectory(Path.GetDirectoryName(outPng));
                File.WriteAllBytes(outPng, sheet.EncodeToPNG());
                File.WriteAllText(outPng + ".txt", index.ToString());
            }
            finally
            {
                EditorSceneManager.ClosePreviewScene(preview);
                UnityEngine.Object.DestroyImmediate(sheet);
            }
        }

        static void RenderToPng(Camera cam, string path, int width, int height)
        {
            var rt = new RenderTexture(width, height, 24) { antiAliasing = 4 };
            var previousTarget = cam.targetTexture;
            var previousActive = RenderTexture.active;
            cam.targetTexture = rt;
            cam.Render();
            RenderTexture.active = rt;
            var image = new Texture2D(width, height, TextureFormat.RGB24, false);
            image.ReadPixels(new Rect(0, 0, width, height), 0, 0);
            image.Apply();
            File.WriteAllBytes(path, image.EncodeToPNG());
            cam.targetTexture = previousTarget;
            RenderTexture.active = previousActive;
            UnityEngine.Object.DestroyImmediate(rt);
            UnityEngine.Object.DestroyImmediate(image);
        }

        static void Report(string line)
        {
            Directory.CreateDirectory(Dir);
            File.AppendAllText(ResultPath, $"{DateTime.Now:HH:mm:ss} {line}\n");
            Debug.Log("BUSAN_BRIDGE " + line);
        }
    }
}
