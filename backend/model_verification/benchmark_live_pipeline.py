"""Measure the local webcam-to-window software pipeline using the deployed worker.

No frames or personal identifiers are saved. This is not a browser/network or
physical display latency measurement. Run only with consent of the person visible.
"""
import argparse
import hashlib
import json
import platform
import sys
import time
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
from fastapi_app.core.camera_worker import CameraWorker


def summarize(rows, wall_seconds):
    """Report all completed attempts and separately the valid-landmark subset."""
    if not rows or wall_seconds <= 0:
        raise ValueError("No completed frames or invalid elapsed time")
    valid = [row for row in rows if row["landmarks_detected"]]

    def stats(samples):
        if not samples:
            return None
        return {name: {
            "median": float(np.median([row[name] for row in samples])),
            "p95": float(np.percentile([row[name] for row in samples], 95)),
        } for name in ("capture_ms", "worker_ms", "window_ms", "total_ms")}

    return {
        "completed_frames": len(rows), "valid_landmark_frames": len(valid),
        "valid_fraction": len(valid) / len(rows), "wall_seconds": wall_seconds,
        "completed_fps": len(rows) / wall_seconds,
        "valid_fps": len(valid) / wall_seconds,
        "all_frame_latency_ms": stats(rows),
        "valid_frame_latency_ms": stats(valid),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("rule", "ml"), required=True)
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--consent-confirmed", action="store_true")
    args = parser.parse_args()
    if not args.consent_confirmed or not np.isfinite(args.seconds) or args.seconds <= 0:
        parser.error("Confirmed consent and positive duration are required")
    if args.output.exists():
        parser.error("Use a new output file")
    worker = CameraWorker(default_mode=args.mode)
    if args.mode == "ml" and not worker.ml_model_loaded:
        raise RuntimeError("ML model failed to load; refusing to benchmark fallback as ML")
    camera = cv2.VideoCapture(args.camera)
    rows = []
    warmup_valid = 0
    warmup_limit = time.monotonic() + 90
    measure_start = None
    failures = 0
    stopped_early = False
    camera_shape = None
    try:
        if not camera.isOpened():
            raise RuntimeError("Webcam could not be opened")
        while True:
            if measure_start is None and time.monotonic() >= warmup_limit:
                raise RuntimeError("Insufficient valid landmarks during warmup; frame the head and shoulders")
            if measure_start is not None and time.monotonic() - measure_start >= args.seconds:
                break
            start = time.perf_counter()
            ok, frame = camera.read()
            captured = time.perf_counter()
            if not ok:
                failures += 1
                if failures >= 30:
                    raise RuntimeError("Repeated camera read failures; no benchmark saved")
                continue
            camera_shape = [int(frame.shape[1]), int(frame.shape[0])]
            # Same transmitted dimensions as CameraViewport.jsx.
            image = cv2.resize(frame, (320, 240))
            result = worker.process_frame(image, user_id="default_user")
            processed = time.perf_counter()
            phase = "MEASURING" if measure_start is not None else "WARMUP: sit upright"
            cv2.putText(image, phase, (5, 20), cv2.FONT_HERSHEY_SIMPLEX, .45, (0, 255, 255), 1)
            cv2.putText(image, f"{result['status']} | PCS: {result['pcs']}", (5, 45),
                        cv2.FONT_HERSHEY_SIMPLEX, .45, (0, 255, 0), 1)
            cv2.imshow(f"VertAIx timing ({args.mode}) - q to stop", image)
            key = cv2.waitKey(1) & 0xFF
            ended = time.perf_counter()
            if measure_start is None:
                if result["landmarks_detected"]:
                    warmup_valid += 1
                if warmup_valid >= 60:
                    measure_start = time.monotonic()
            else:
                rows.append({
                    "capture_ms": (captured - start) * 1000,
                    "worker_ms": (processed - captured) * 1000,
                    "window_ms": (ended - processed) * 1000,
                    "total_ms": (ended - start) * 1000,
                    "landmarks_detected": bool(result["landmarks_detected"]),
                })
            if key == ord("q"):
                stopped_early = True
                break
        measured_seconds = time.monotonic() - measure_start if measure_start is not None else 0
    finally:
        camera.release()
        cv2.destroyAllWindows()
        for pose in worker.pose_instances.values():
            pose.close()
    if not rows:
        raise RuntimeError("No post-warmup data collected")
    report = {
        "scope": "Local webcam read, resize, MediaPipe, PSF/ML worker, overlay and OpenCV window event processing",
        "exclusions": "Camera sensor exposure/buffering before read, screen scan-out, HTTP/WebSocket, DB persistence, browser and alert delivery",
        "mode": args.mode, "target_seconds": args.seconds, "stopped_early": stopped_early,
        "warmup_valid_frames": warmup_valid, "capture_failures_including_warmup": failures,
        "capture_resolution": camera_shape, "processing_resolution": [320, 240],
        "environment": {"platform": platform.platform(), "processor": platform.processor(),
                        "python": platform.python_version(), "opencv": cv2.__version__,
                        "mediapipe": mp.__version__},
        "model_sha256": hashlib.sha256(worker.model_path.read_bytes()).hexdigest()
                        if worker.ml_model_loaded else None,
        **summarize(rows, measured_seconds), "frame_timings": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
    print(json.dumps({k: v for k, v in report.items() if k != "frame_timings"}, indent=2))
    print(f"Saved timing report: {args.output}")


if __name__ == "__main__":
    main()
