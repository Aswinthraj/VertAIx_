import json
import numpy as np
import pandas as pd
import pytest

from core.posture_analyzer import VertAIxPSF, ResponsivePSF
from model_verification.collect_research_session import ResearchSession
from model_verification.evaluate_iciacs import (
    nearest_row_control, prospective_evaluation, replay_parameter_sensitivity, synthetic_checks,
)


def landmarks(depth=0):
    return {"NOSE": (50, 20), "LEFT_SHOULDER": (0, 50), "RIGHT_SHOULDER": (100, 50),
            "LEFT_EAR": (40, 20), "RIGHT_EAR": (60, 20),
            "NOSE_DEPTH": -depth, "LEFT_SHOULDER_DEPTH": 0, "RIGHT_SHOULDER_DEPTH": 0}


@pytest.mark.parametrize("pose", [
    {**landmarks(), "NOSE": (50, 42)},
    {**landmarks(), "NOSE": (79, 20)},
    landmarks(30),
])
def test_responsive_displacement_and_recovery(pose):
    scorer = ResponsivePSF()
    for _ in range(30):
        scorer.update(landmarks())
    assert scorer.update(pose)[0] >= 75
    for _ in range(6):
        score, _ = scorer.update(pose)
    assert score < 75
    for _ in range(7):
        score, _ = scorer.update(landmarks())
    assert score == pytest.approx(100)
    scorer.reset()
    assert scorer.reference_height is None and not scorer.calibrated


def test_rejected_neutral_start_and_versioned_csv_replay():
    tilted = {**landmarks(), "NOSE": (95, 30)}
    session = ResearchSession("P01", "S01", "R01", "neutral", 2)
    assert session.record(tilted) is None and session.index == 0
    rows = [session.record(landmarks()) for _ in range(32)]
    rows.extend(session.record({**landmarks(), "NOSE": (50, 46)}, "Bad") for _ in range(8))
    assert rows[-1]["legacy_pcs"] == 100 and rows[-1]["pcs"] < 75
    assert rows[-1]["scoring_version"] == "psf-v2"
    report = prospective_evaluation(pd.DataFrame(rows))
    assert report["legacy_vs_independent"]["matches"] == 0
    assert report["psf_vs_independent"]["matches"] > 0
    displaced = ResearchSession("P01", "S02", "R01", "displaced", 2)
    assert displaced.record(tilted)["phase"] == "calibration"


def test_default_scoring_and_reset():
    analyzer = VertAIxPSF()
    for _ in range(30):
        assert analyzer.update(landmarks())[0] == 100
    assert analyzer.calibrated
    for _ in range(30):
        score, _ = analyzer.update(landmarks(25))
    assert score == pytest.approx(68)
    analyzer.reset()
    assert not analyzer.calibrated
    assert not analyzer.pcs_window and not analyzer.baseline_samples
    assert analyzer.bad_posture_frames == 0
    assert analyzer.update(landmarks(25))[0] == 100


def test_optional_hips_and_relative_drop():
    s = ResearchSession("P01", "S01", "", "neutral", 1, camera_index=1)
    assert "torso_lateral_deg" not in s.record(landmarks())
    row = s.record({**landmarks(), "NOSE": (50, 40),
                    "LEFT_HIP": (20, 150), "RIGHT_HIP": (80, 150)})
    assert row["camera_index"] == 1
    assert row["torso_lateral_deg"] == 0
    assert row["nose_drop_ratio"] == pytest.approx(.2)
    assert row["head_down"] == 0
    assert "torso_lateral_deg" not in s.record({**landmarks(), "LEFT_HIP": (20, 150)})


def test_synthetic_examples_use_real_analyzer():
    result = synthetic_checks()
    assert [r["pcs"] for r in result["calibration"]] == pytest.approx([100, 68, 68, 100])
    assert [r["pcs"] for r in result["forward_depth_sensitivity"]] == pytest.approx(
        [79.52, 74.4, 69.28, 72.8, 76.0])


def test_session_calibration_and_observer_label_separation():
    first = ResearchSession("P01", "S01", "R01", "neutral", 2)
    second = ResearchSession("P02", "S02", "R01", "displaced", 2)
    assert first.record({}) is None
    assert first.index == 0
    for _ in range(2):
        row = first.record(landmarks(), "Bad")
        assert row["phase"] == "calibration" and row["independent_label"] == ""
    for _ in range(30):
        assert first.record(landmarks(), "Bad")["phase"] == "warmup"
    row = first.record(landmarks(), "Bad")
    assert row["phase"] == "evaluation"
    assert row["psf_label"] == "Good" and row["independent_label"] == "Bad"
    assert row["participant_id"] == "P01" and row["sample_index"] == 33
    assert second.index == 0 and not second.analyzer.calibrated


def test_missing_metadata_is_not_inferred():
    with pytest.raises(ValueError, match="metadata"):
        prospective_evaluation(pd.DataFrame({"label": ["Good"]}))


def test_prospective_evaluation_holds_out_entire_participants():
    rows = []
    for participant in ("P01", "P02", "P03"):
        for index, label in enumerate(("Good", "Bad", "Good", "Bad")):
            rows.append(dict(participant_id=participant, session_id=participant + "S",
                             sample_index=index, phase="evaluation", psf_label=label,
                             independent_label=label, neck_angle=170 if label == "Good" else 90,
                             shoulder_angle=90, spine_angle=170))
    rows.append({**rows[0], "sample_index": 100, "phase": "calibration"})
    report = prospective_evaluation(pd.DataFrame(rows))
    assert report["rated_rows"] == 12
    assert report["participant_counts"] == {"P01": 4, "P02": 4, "P03": 4}
    assert [f["held_out_groups"] for f in report["independent_label"]["folds"]] == [
        ["P01"], ["P02"], ["P03"]]
    assert report["independent_label"]["rows"] == 12
    json.dumps(report, allow_nan=False)


def test_nearest_row_tie_uses_lower_index():
    y = np.array(["Good", "Good", "Bad"])
    splits = [(np.array([0, 2]), np.array([1])),
              (np.array([1]), np.array([0, 2]))]
    assert nearest_row_control(y, splits)["matches"] == 2


def test_parameter_replay_uses_full_session_history():
    session = ResearchSession("P01", "S01", "R01", "neutral", 2)
    rows = [session.record(landmarks(), "Good") for _ in range(32)]
    rows += [session.record(landmarks(25), "Bad") for _ in range(30)]
    data = pd.DataFrame(rows)
    report = replay_parameter_sensitivity(data)
    assert len(report["configurations"]) == 21
    assert report["configurations"][0]["rows"] == 30
    with pytest.raises(ValueError, match="contiguous"):
        replay_parameter_sensitivity(data.drop(index=0))


def test_auto_camera_loop_and_excel(tmp_path, monkeypatch):
    import csv
    import sys
    import cv2
    import mediapipe as mp
    from unittest.mock import MagicMock
    from xml.etree import ElementTree
    from zipfile import ZipFile
    from model_verification import collect_research_session as collector

    path = tmp_path / "test.csv"
    monkeypatch.setattr(sys, "argv", ["collect", "--participant", "P01", "--session", "S01",
        "--condition", "neutral", "--output", str(path), "--target", "60", "--consent-confirmed"])
    camera = MagicMock()
    camera.read.return_value = (True, np.zeros((120, 160, 3), dtype=np.uint8))
    monkeypatch.setattr(cv2, "VideoCapture", lambda i: camera)
    monkeypatch.setattr(mp.solutions.pose, "Pose", MagicMock())
    for name in ("imshow", "destroyAllWindows"):
        monkeypatch.setattr(cv2, name, MagicMock())
    monkeypatch.setattr(cv2, "waitKey", lambda ms: ord("g"))
    samples = iter([{}] + [landmarks()] * 60 + [landmarks(50)] * 60)
    monkeypatch.setattr(collector, "extract_required_landmarks", lambda *a: next(samples))
    collector.main()
    with path.open() as source:
        rows = list(csv.DictReader(source))
    assert len(rows) == 120 and camera.read.call_count == 121
    assert {row["posture_state"] for row in rows[60:]} == {"Good", "Neutral", "Bad"}
    assert all(row["independent_label"] == row["rater_id"] == "" for row in rows)
    assert rows[-1]["nose_x_px"] == "50" and float(rows[-1]["neck_proxy_y_px"]) == 50
    with ZipFile(path.with_suffix(".xlsx")) as book:
        assert book.testzip() is None
        for name in book.namelist():
            ElementTree.fromstring(book.read(name))
        sheet = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
        records = sheet.findall(".//{*}row")
        assert len(records) == 121
        assert records[-1][2].find(".//{*}t").text == "Bad"
        assert float(records[-1][1].find("{*}v").text) == float(rows[-1]["pcs"])
        assert all(row["agreement"] == "" for row in rows)
    assert prospective_evaluation(pd.read_csv(path))["rated_rows"] == 0


def test_observer_agreement_export(tmp_path):
    import csv
    from zipfile import ZipFile
    from xml.etree import ElementTree
    from model_verification.collect_research_session import FIELDS, export_session
    from model_verification.evaluate_iciacs import metrics
    session = ResearchSession("P01", "S01", "R01", "neutral", 2)
    rows = [session.record(landmarks(), "Good") for _ in range(32)]
    rows.extend(session.record(landmarks(), label) for label in ("Good", "Bad", ""))
    path = tmp_path / "rated.csv"
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    export_session(path)
    with path.open() as stream:
        assert [row["agreement"] for row in csv.DictReader(stream)] == [""] * 32 + ["Yes", "No", ""]
    with ZipFile(path.with_suffix(".xlsx")) as book:
        sheet = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
        records = sheet.findall(".//{*}row")
        assert [c.find(".//{*}t").text for c in records[0][:5]] == [
            "Participant", "PCS", "System label", "Human label", "Agreement"]
        assert [r[4].find(".//{*}t").text for r in records[-3:]] == ["Yes", "No", None]
    report = prospective_evaluation(pd.read_csv(path))["psf_vs_independent"]
    assert report["rows"] == 2 and report["agreement"] == .5 and report["cohen_kappa"] == 0
    assert metrics(np.array(["Good"]), np.array(["Good"]))["cohen_kappa"] is None
