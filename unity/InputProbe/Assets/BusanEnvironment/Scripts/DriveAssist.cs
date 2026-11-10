using Parkside.Core;
using Parkside.Vehicle;
using UnityEngine;

namespace BusanEnvironment
{
    /// <summary>
    /// Makes the drive demo usable without Unity knowledge: starts driving on Play,
    /// offers an auto-drive along the course, jump points, R to return to the course
    /// and a short on-screen guide. Runs before VehicleCamera so the camera sees the
    /// auto-driven pose.
    /// </summary>
    [DefaultExecutionOrder(-50)]
    public sealed class DriveAssist : MonoBehaviour
    {
        [SerializeField] private GameManager gameManager;
        [SerializeField] private VehicleController vehicle;
        [SerializeField] private Parkside.Cameras.VehicleCamera vehicleCamera;
        [SerializeField] private Vector3[] path;
        [SerializeField] private float[] laneOffsets;
        [SerializeField] private Bounds driveBounds = new Bounds(Vector3.zero, new Vector3(1e5f, 1e5f, 1e5f));
        [SerializeField] private float autoSpeed = 16f;
        [SerializeField] private float[] autoSpeeds;
        [SerializeField] private float rideHeight = 0f;
        [SerializeField] private string[] jumpNames;
        [SerializeField] private float[] jumpDistances;
        [SerializeField] private Behaviour[] postEffects;
        [SerializeField] private RouteTraffic traffic;
        [SerializeField] private float shadowDistance = 300f;

        private float[] cumulative;
        private float total;
        private float autoS;
        private float currentAutoSpeed;
        private bool autoDriving;
        private bool started;
        private bool wasRunning, resumeWhenReady;
        private bool viewSet;
        private bool showGuide;
        private GUIStyle guideStyle;
        private ShadowQuality savedShadows;
        private float savedShadowDistance;
        private bool shadowsApplied;
        private int savedAntiAliasing, savedCascades;
        private ShadowResolution savedShadowResolution;
        private ShadowProjection savedShadowProjection;

        public bool AutoDriving => autoDriving;

        private void Awake()
        {
            if (path != null && path.Length >= 2)
            {
                cumulative = new float[path.Length];
                for (int i = 1; i < path.Length; i++)
                    cumulative[i] = cumulative[i - 1] + Vector3.Distance(path[i - 1], path[i]);
                total = cumulative[cumulative.Length - 1];
            }
#if UNITY_ANDROID || UNITY_IOS
            // Mobile: no post-processing, and the quality level's shadow setting stays as authored.
            if (postEffects != null)
                foreach (var effect in postEffects)
                    if (effect != null) effect.enabled = false;
#else
            // Quality level ships with shadows off (parking scenes); the global value is restored
            // in OnDestroy so it cannot leak into other scenes.
            savedShadows = QualitySettings.shadows;
            savedShadowDistance = QualitySettings.shadowDistance;
            savedAntiAliasing = QualitySettings.antiAliasing;
            savedCascades = QualitySettings.shadowCascades;
            savedShadowResolution = QualitySettings.shadowResolution;
            savedShadowProjection = QualitySettings.shadowProjection;
            QualitySettings.shadows = ShadowQuality.All;
            QualitySettings.shadowDistance = shadowDistance;
            // desktop only: 4x MSAA and four cascades (restored in OnDestroy, so the parking scenes keep their quality level)
            QualitySettings.antiAliasing = 4;
            QualitySettings.shadowCascades = 4;
            QualitySettings.shadowResolution = ShadowResolution.High;
            QualitySettings.shadowProjection = ShadowProjection.StableFit;
            shadowsApplied = true;
#endif
        }

        private void OnDestroy()
        {
            if (!shadowsApplied) return;
            QualitySettings.shadows = savedShadows;
            QualitySettings.shadowDistance = savedShadowDistance;
            QualitySettings.antiAliasing = savedAntiAliasing;
            QualitySettings.shadowCascades = savedCascades;
            QualitySettings.shadowResolution = savedShadowResolution;
            QualitySettings.shadowProjection = savedShadowProjection;
        }

        private void Update()
        {
            if (gameManager == null || vehicle == null) return;
            if (!started && gameManager.InputReady)
            {
                gameManager.StartPractice();
                started = gameManager.IsRunning;
            }
            // GameManager pauses when the window loses focus or the input drops out. Neither is the driver's choice, so driving
            // resumes once both are back; a pause from the HUD button happens with focus and valid input and stays paused.
            if (wasRunning && !gameManager.IsRunning && !gameManager.InputReady) resumeWhenReady = true;
            if (gameManager.IsRunning) resumeWhenReady = false;
            else if (resumeWhenReady && gameManager.InputReady && Application.isFocused) gameManager.StartPractice();
            wasRunning = gameManager.IsRunning;
            if (!viewSet && vehicleCamera != null) { vehicleCamera.SetView(2); viewSet = true; } // driver view is the default
            UpdateSpeedCap();
            if (UnityEngine.Input.GetKeyDown(KeyCode.T)) { if (autoDriving) EndAutoDrive(); else BeginAutoDrive(); }
            if (UnityEngine.Input.GetKeyDown(KeyCode.V) && vehicleCamera != null) vehicleCamera.CycleView();
            if (UnityEngine.Input.GetKeyDown(KeyCode.G)) showGuide = !showGuide;
            if (UnityEngine.Input.GetKeyDown(KeyCode.R)) ReturnToCourse();
            if (jumpDistances != null)
                for (int i = 0; i < jumpDistances.Length && i < 9; i++)
                    if (UnityEngine.Input.GetKeyDown(KeyCode.Alpha1 + i)) JumpTo(jumpDistances[i]);
            // Runs before GameManager.Update, so leaving the area returns to the course instead of
            // GameManager pausing and resetting the practice to the spawn point.
            if (!autoDriving && !driveBounds.Contains(vehicle.transform.position)) ReturnToCourse();
        }

        // The window can lose focus between two Updates, and an unfocused player may not run Update at all: wasRunning is the state before it.
        private void OnApplicationFocus(bool focused) { if (!focused && wasRunning) resumeWhenReady = true; }
        private void OnApplicationPause(bool paused) { if (paused && wasRunning) resumeWhenReady = true; }

        private void LateUpdate()
        {
            if (!autoDriving || cumulative == null) return;
            float dt = Time.deltaTime;
            float bend = Vector3.Angle(TangentAt(autoS), TangentAt(autoS + 40f));
            float limit = autoSpeed;
            if (autoSpeeds != null && autoSpeeds.Length == cumulative.Length)
            {
                int lo = 0, hi = cumulative.Length - 1;
                while (lo + 1 < hi) { int mid = (lo + hi) / 2; if (cumulative[mid] <= autoS) lo = mid; else hi = mid; }
                limit = autoSpeeds[lo];
            }
            float wanted = Mathf.Lerp(limit, 8f, Mathf.Clamp01(bend / 35f));
            // auto-drive skips VehicleController.Simulate, so the car-ahead limit is applied to the wanted speed here
            wanted = Mathf.Min(wanted, AheadLimit(true));
            currentAutoSpeed = Mathf.MoveTowards(currentAutoSpeed, wanted, dt * (wanted < currentAutoSpeed ? 9f : 4f));
            autoS += currentAutoSpeed * dt;
            if (autoS >= total - 1f) { EndAutoDrive(); return; }
            Place(autoS);
        }

        // Manual driving: never run into the car ahead (same heading, within 2.5 m height, same lane, moving forward).
        private const float CarLength = 4.6f;
        private float blockedTime, bypassUntil;

        // Speed limit from the car ahead (same heading, within 2.5 m height, same lane). Bumper gap under 4 m means stop.
        // Never a deadlock: steering out of the lane releases it, and after 4 s of being held at a standstill
        // the limit is ignored for 3 s so the player can pass a car that is not going to move.
        private float AheadLimit(bool automatic)
        {
            float limit = float.PositiveInfinity;
            bool queued = false;
            if (traffic != null && Time.time >= bypassUntil
                && traffic.TryGetAhead(vehicle.transform.position, vehicle.transform.forward, 45f, out var gap, out var speed, out queued))
            {
                float bumper = gap - CarLength;
                limit = bumper < 4f ? 0f : Mathf.Max(2f, bumper < 12f ? speed * 0.6f : speed + (bumper - 12f) * 0.4f);
            }
            float own = automatic ? currentAutoSpeed : vehicle.SpeedMps;
            // a car waiting at a red light moves on green: do not drive through it (the bypass is for a car that will not move);
            // only after longer than any signal cycle (70 s) is a queue treated as stuck
            blockedTime = limit <= 0f && own < 0.5f ? blockedTime + Time.deltaTime : 0f;
            if (blockedTime > (queued ? 70f : 4f)) { bypassUntil = Time.time + 3f; blockedTime = 0f; }
            return limit;
        }

        // Manual driving: never run into the car ahead.
        private void UpdateSpeedCap()
        {
            if (autoDriving || traffic == null || vehicle.IsReversing) { vehicle.SpeedCap = float.PositiveInfinity; return; }
            vehicle.SpeedCap = AheadLimit(false);
        }

        /// <summary>Arc length of the course point nearest to a position (test and tooling helper).</summary>
        public float DistanceNearest(Vector3 position) => cumulative == null ? 0f : NearestDistance(position);

        /// <summary>Course length in metres (test helper).</summary>
        public float CourseLength => cumulative == null ? 0f : total;

        /// <summary>Point in the player's lane at arc length s (test helper for the steering bot).</summary>
        public Vector3 LanePointAt(float s)
        {
            if (cumulative == null) return Vector3.zero;
            Sample(Mathf.Clamp(s, 0f, total - 1f), out var position, out var tangent, out var lane);
            var right = Vector3.Cross(Vector3.up, new Vector3(tangent.x, 0f, tangent.z)).normalized;
            return position + right * lane;
        }

        // Leaves auto-drive without a hard stop: the car keeps the speed it had.
        private void EndAutoDrive()
        {
            autoDriving = false;
            vehicle.SetSpeed(currentAutoSpeed);
        }

        private void RecoverToForward()
        {
            if (vehicle.IsReversing) vehicle.ToggleDirection();
            vehicle.ResetSteering();
        }

        public void BeginAutoDrive()
        {
            if (cumulative == null) return;
            RecoverToForward(); // auto-drive hands its speed back through SetSpeed, which would otherwise be a reverse speed
            autoS = NearestDistance(vehicle.transform.position);
            currentAutoSpeed = Mathf.Max(vehicle.SpeedMps, 4f);
            autoDriving = true;
        }

        public void JumpTo(float distance)
        {
            if (cumulative == null) return;
            autoS = Mathf.Clamp(distance, 0f, total - 1f);
            RecoverToForward();
            vehicle.Stop();
            Place(autoS);
        }

        /// <summary>Escape hatch for dead ends and wrong turns: put the car on the nearest course point.</summary>
        public void ReturnToCourse()
        {
            if (cumulative == null || vehicle == null) return;
            autoS = Mathf.Clamp(NearestDistance(vehicle.transform.position), 0f, total - 1f);
            RecoverToForward();
            vehicle.Stop();
            Place(autoS);
            if (gameManager != null && !gameManager.IsRunning && gameManager.InputReady) gameManager.StartPractice();
        }

        private void Place(float s)
        {
            Sample(s, out var position, out var tangent, out var lane);
            var right = Vector3.Cross(Vector3.up, new Vector3(tangent.x, 0f, tangent.z)).normalized;
            vehicle.transform.SetPositionAndRotation(
                position + right * lane + Vector3.up * rideHeight,
                Quaternion.LookRotation(tangent));
        }

        private Vector3 TangentAt(float s)
        {
            Sample(s, out _, out var tangent, out _);
            return tangent;
        }

        private float NearestDistance(Vector3 position)
        {
            int best = 0;
            float bestScore = float.MaxValue;
            for (int i = 0; i < path.Length; i++)
            {
                var d = path[i] - position;
                // Height counts so that standing under the viaduct picks the road, not the deck above.
                var score = d.x * d.x + d.z * d.z + d.y * d.y * 4f;
                if (score < bestScore) { bestScore = score; best = i; }
            }
            return cumulative[best];
        }

        private void Sample(float s, out Vector3 position, out Vector3 tangent, out float lane)
        {
            s = Mathf.Clamp(s, 0f, total);
            int lo = 0, hi = cumulative.Length - 1;
            while (lo + 1 < hi)
            {
                int mid = (lo + hi) / 2;
                if (cumulative[mid] <= s) lo = mid; else hi = mid;
            }
            float segment = cumulative[hi] - cumulative[lo];
            float t = segment > 0.0001f ? (s - cumulative[lo]) / segment : 0f;
            position = Vector3.Lerp(path[lo], path[hi], t);
            tangent = (path[hi] - path[lo]).normalized;
            lane = laneOffsets != null && laneOffsets.Length == path.Length ? Mathf.Lerp(laneOffsets[lo], laneOffsets[hi], t) : 1.9f;
        }

#if UNITY_EDITOR || UNITY_STANDALONE
        private void OnGUI()
        {
            if (!showGuide) return;
            if (guideStyle == null)
                guideStyle = new GUIStyle(GUI.skin.box)
                {
                    alignment = TextAnchor.UpperLeft,
                    fontSize = Mathf.Max(13, Screen.height / 46),
                    wordWrap = false,
                    padding = new RectOffset(12, 12, 8, 8),
                };
            var text = "W 가속  Space 제동  ← → 조향  V 시점  R 코스 복귀\nT 자동주행" + (autoDriving ? " (켜짐)" : "") + "  G 안내 숨기기";
            if (jumpNames != null)
                for (int i = 0; i < jumpNames.Length; i++)
                    text += (i % 3 == 0 ? "\n" : "   ") + (i + 1) + " " + jumpNames[i];
            var content = new GUIContent(text);
            var size = guideStyle.CalcSize(content);
            GUI.Box(new Rect(12f, Screen.height - size.y - 12f, size.x, size.y), content, guideStyle);
        }
#endif
    }
}
