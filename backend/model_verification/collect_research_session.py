"""Prospective, consented collection; never rewrites historical observations."""
import argparse
import csv
import math
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from core.posture_analyzer import VertAIxPSF, ResponsivePSF
from services.posture_service import classify_posture
from model_verification.collect_real_dataset import calculate_features
from core.landmark_utils import extract_required_landmarks
from model_verification.session_excel import export_session

FEATURES = ["neck_angle", "shoulder_angle", "spine_angle"]
METRICS = ["head_lateral", "sbi", "head_down", "head_forward", "head_pitch", "htr"]
POINTS = ("nose", "left_ear", "right_ear", "left_shoulder", "right_shoulder")
POSITIONS = [f"{point}_{axis}" for point in POINTS for axis in ("x_px", "y_px", "relative_z")]
FIELDS = [
    "participant_id", "pcs", "psf_label", "independent_label", "agreement",
    "session_id", "rater_id", "device_id", "calibration_condition",
    "calibration_updates", "sample_index", "recorded_at_utc", "elapsed_seconds", "phase",
    "collection_mode", "posture_state", "frame_pcs", *FEATURES,
    "neck_proxy_x_px", "neck_proxy_y_px", *POSITIONS, *METRICS,
    "scoring_version", "legacy_pcs", "camera_index", "left_hip_x_px", "left_hip_y_px", "right_hip_x_px", "right_hip_y_px",
    "torso_lateral_deg", "nose_height_ratio", "nose_drop_ratio",
    "capture_ms", "pose_ms", "processing_ms", "frame_width", "frame_height",
]


class ResearchSession:
    """One fresh analyzer per explicitly identified collection session."""

    def __init__(self, participant_id, session_id, rater_id, condition, calibration_updates,
                 device_id="local", camera_index=0):
        self.auto = rater_id == ""
        for code in (participant_id, session_id, device_id) + (() if self.auto else (rater_id,)):
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", code):
                raise ValueError("Use short pseudonymous codes, not names or email addresses")
        self.identifiers = dict(participant_id=participant_id, session_id=session_id,
                                rater_id=rater_id, device_id=device_id, calibration_condition=condition,
                                calibration_updates=calibration_updates)
        self.identifiers["camera_index"] = camera_index
        self.legacy = VertAIxPSF(calibration_updates=calibration_updates)
        self.analyzer = ResponsivePSF(calibration_updates=calibration_updates)
        self.index = 0
        self.start = time.monotonic()

    def record(self, landmarks, independent_label="", capture_ms=0.0, pose_ms=0.0,
               frame_width=None, frame_height=None):
        # Require all five landmarks and the depth inputs for research only.
        # Do not silently treat missing features as neutral.
        begin = time.perf_counter()
        required = ("NOSE", "LEFT_SHOULDER", "RIGHT_SHOULDER", "LEFT_EAR", "RIGHT_EAR",
                    "NOSE_DEPTH", "LEFT_SHOULDER_DEPTH", "RIGHT_SHOULDER_DEPTH")
        if any(landmarks.get(key) is None for key in required):
            return None
        if landmarks["LEFT_SHOULDER"] == landmarks["RIGHT_SHOULDER"]:
            return None
        if independent_label not in ("", "Good", "Bad"):
            raise ValueError("Independent label must be Good, Bad or blank")
        if self.auto and independent_label:
            raise ValueError("Automatic sessions cannot supply observer ratings")
        positions = {}
        for point in POINTS:
            x, y = landmarks[point.upper()]
            positions[point + "_x_px"] = x
            positions[point + "_y_px"] = y
            positions[point + "_relative_z"] = landmarks.get(point.upper() + "_DEPTH")
        for axis in ("x_px", "y_px"):
            positions["neck_proxy_" + axis] = (
                positions["left_shoulder_" + axis] + positions["right_shoulder_" + axis]) / 2
        # Additional research measurements do not change the historical PSF label.
        cx, cy = positions["neck_proxy_x_px"], positions["neck_proxy_y_px"]
        width = math.dist(landmarks["LEFT_SHOULDER"], landmarks["RIGHT_SHOULDER"])
        height = (cy - landmarks["NOSE"][1]) / width
        positions["nose_height_ratio"] = height
        left, right = landmarks.get("LEFT_HIP"), landmarks.get("RIGHT_HIP")
        if left is not None and right is not None and left != right:
            hx, hy = (left[0] + right[0]) / 2, (left[1] + right[1]) / 2
            if hy > cy:
                positions.update(left_hip_x_px=left[0], left_hip_y_px=left[1],
                                 right_hip_x_px=right[0], right_hip_y_px=right[1],
                                 torso_lateral_deg=math.degrees(math.atan2(cx - hx, hy - cy)))
        features = calculate_features(landmarks)
        metrics = self.analyzer._compute_metrics(landmarks)
        phase = ("calibration" if not self.analyzer.calibrated else
                 "warmup" if self.index < self.analyzer.calibration_updates + 30
                 else "evaluation")
        pcs, _ = self.analyzer.observe(metrics, height,
            check_start=self.identifiers["calibration_condition"] == "neutral")
        if self.analyzer.rejected:
            return None
        legacy_pcs, _ = self.legacy.update_metrics(metrics)
        positions["nose_drop_ratio"] = self.analyzer.drop
        system = "Good" if classify_posture(pcs) == "Good Posture" else "Bad"
        human = independent_label if phase == "evaluation" else ""
        self.index += 1
        return {
            **self.identifiers, "sample_index": self.index,
            "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
            "elapsed_seconds": round(time.monotonic() - self.start, 6),
            "phase": phase, **dict(zip(FEATURES, features)), **dict(zip(METRICS, metrics)),
            "pcs": float(pcs), "legacy_pcs": float(legacy_pcs), "scoring_version": self.analyzer.version,
            "frame_pcs": float(self.analyzer.pcs_window[-1]),
            "collection_mode": "auto" if self.auto else "observer",
            "posture_state": {"Good Posture": "Good", "Posture Warning": "Neutral",
                              "Bad Posture": "Bad"}[classify_posture(pcs)],
            **positions,
            "psf_label": system,
            "independent_label": human,
            "agreement": ("Yes" if system == human else "No") if human else "",
            "capture_ms": capture_ms, "pose_ms": pose_ms,
            "processing_ms": (time.perf_counter() - begin) * 1000,
            "frame_width": frame_width, "frame_height": frame_height,
        }


def main():
    import cv2
    import mediapipe as mp

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--participant", required=True, help="Stable pseudonymous participant code")
    parser.add_argument("--session", required=True, help="Unique session code")
    parser.add_argument("--rater", default="", help="Enable manual observer mode by supplying a rater code")
    parser.add_argument("--device-id", default="local", help="Pseudonym for the collection laptop")
    parser.add_argument("--condition", choices=("neutral", "displaced"), required=True)
    parser.add_argument("--calibration-updates", type=int, default=30)
    parser.add_argument("--target", type=int, default=100, help="Evaluation observations, not calibration")
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--consent-confirmed", action="store_true")
    args = parser.parse_args()
    if not args.consent_confirmed or args.target < 1:
        parser.error("Confirmed consent and a positive target are required")
    session = ResearchSession(args.participant, args.session, args.rater,
                              args.condition, args.calibration_updates, args.device_id, args.camera)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.output.suffix.lower() != ".csv" or args.output.with_suffix(".xlsx").exists():
        parser.error("Choose a fresh .csv path with no existing Excel companion")
    # Exclusive creation avoids accidental loss of existing data.
    with args.output.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        camera = cv2.VideoCapture(args.camera)
        try:
            if not camera.isOpened():
                raise RuntimeError("Webcam could not be opened")
            with mp.solutions.pose.Pose(model_complexity=1, smooth_landmarks=True) as pose:
                count = 0
                last_saved = float("-inf")
                failures = 0
                feedback = "Keep nose, ears and shoulders visible"
                while count < args.target:
                    begin = time.perf_counter()
                    success, frame = camera.read()
                    capture_ms = (time.perf_counter() - begin) * 1000
                    if not success:
                        failures += 1
                        if failures >= 30:
                            raise RuntimeError("Webcam stopped returning frames")
                        continue
                    failures = 0
                    begin = time.perf_counter()
                    results = pose.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                    pose_ms = (time.perf_counter() - begin) * 1000
                    h, w = frame.shape[:2]
                    landmarks = extract_required_landmarks(
                        results.pose_landmarks.landmark if results.pose_landmarks else None, w, h)
                    ready = session.index >= args.calibration_updates + 30
                    phase = ("Auto evaluation" if session.auto else "Evaluation: g=Good b=Bad u=Unrated") if ready else (
                        "Warmup: follow test protocol" if session.analyzer.calibrated else
                        f"Calibration: hold {args.condition} position")
                    cv2.putText(frame, phase, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 0), 2)
                    cv2.putText(frame, f"Evaluation samples: {count}/{args.target}  q=Quit",
                                (10, 60), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 0), 2)
                    if session.auto or not session.analyzer.calibrated:
                        cv2.putText(frame, feedback, (10, 90), cv2.FONT_HERSHEY_SIMPLEX, .6, (0, 255, 255), 2)
                    cv2.imshow("VertAIx research", frame)
                    key = cv2.waitKey(1) & 0xFF
                    if key == ord("q"):
                        break
                    if not session.auto and time.monotonic() - last_saved < 0.4:
                        continue
                    if not session.auto and ready and key not in (ord("g"), ord("b"), ord("u")):
                        continue
                    rating = "" if session.auto else {ord("g"): "Good", ord("b"): "Bad"}.get(key, "")
                    row = session.record(landmarks, rating,
                                         capture_ms, pose_ms, w, h)
                    if row is not None:
                        writer.writerow(row)
                        stream.flush()
                        last_saved = time.monotonic()
                        count += row["phase"] == "evaluation"
                        feedback = (f"Frame {row['frame_pcs']:.0f} | Avg {row['pcs']:.0f} {row['posture_state']}"
                                    if ready else f"Preparing: {session.index}/{args.calibration_updates + 30}")
                    else:
                        feedback = ("Center head and level shoulders" if session.analyzer.rejected else "Paused: keep nose, ears and shoulders visible")
        finally:
            camera.release()
            cv2.destroyAllWindows()
    if session.index:
        export_session(args.output)
    print(f"Saved {session.index} observations (including calibration/warmup) to {args.output}")


if __name__ == "__main__":
    main()
