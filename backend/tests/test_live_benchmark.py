import pytest

from model_verification.benchmark_live_pipeline import summarize


def test_summary_keeps_invalid_frames_separate():
    rows = [
        dict(capture_ms=10, worker_ms=20, window_ms=5, total_ms=35, landmarks_detected=True),
        dict(capture_ms=10, worker_ms=10, window_ms=5, total_ms=25, landmarks_detected=False),
    ]
    result = summarize(rows, .1)
    assert result["completed_fps"] == 20
    assert result["valid_fps"] == 10
    assert result["valid_fraction"] == .5
    assert result["all_frame_latency_ms"]["total_ms"]["median"] == 30
    assert result["valid_frame_latency_ms"]["total_ms"]["median"] == 35


def test_empty_valid_subset_is_not_fabricated():
    result = summarize([dict(capture_ms=10, worker_ms=10, window_ms=5, total_ms=25,
                             landmarks_detected=False)], .1)
    assert result["valid_frame_latency_ms"] is None
    assert result["valid_fps"] == 0
    with pytest.raises(ValueError):
        summarize([], 1)
