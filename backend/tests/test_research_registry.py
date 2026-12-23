import csv

import pytest

from model_verification.research_registry import ResearchRegistry


def test_enrollment_and_repeat_sessions(tmp_path):
    registry = ResearchRegistry(tmp_path)
    with pytest.raises(ValueError, match="consent"):
        registry.enroll(consent_confirmed=False)
    first = registry.enroll(consent_confirmed=True)
    second = registry.enroll(consent_confirmed=True)
    assert first != second
    # Reopening the application retains exactly the original pseudonyms.
    registry = ResearchRegistry(tmp_path)
    assert registry.participants() == [first, second]
    with pytest.raises(ValueError, match="existing"):
        registry.reserve_session("unknown", "R01", "neutral", 30, 60, consent_confirmed=True)
    session1 = registry.reserve_session(first, "R01", "neutral", 30, 2, consent_confirmed=True)
    session2 = registry.reserve_session(first, "R01", "displaced", 15, 2, consent_confirmed=True)
    assert session1 != session2
    assert registry.finalize(session2) == (0, "incomplete")
    assert registry.sessions(second) == []
    with registry.csv_path(session1).open("x", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=["participant_id", "session_id", "phase", "independent_label"])
        writer.writeheader()
        for phase, label in [("calibration", ""), ("warmup", ""), ("evaluation", "Good"), ("evaluation", "")]:
            writer.writerow(dict(participant_id=first, session_id=session1, phase=phase, independent_label=label))
    assert registry.finalize(session1) == (2, "completed")
    sessions = registry.sessions(first)
    assert sum(s["evaluation_count"] for s in sessions) == 2
    assert sum(s["rated_count"] for s in sessions) == 1


def test_registry_rejects_wrong_csv_identity(tmp_path):
    registry = ResearchRegistry(tmp_path)
    participant = registry.enroll(consent_confirmed=True)
    session = registry.reserve_session(participant, "R01", "neutral", 30, 1, consent_confirmed=True)
    registry.csv_path(session).write_text(
        f"participant_id,session_id,phase,independent_label\nwrong,{session},evaluation,Good\n",
        encoding="utf-8")
    with pytest.raises(ValueError, match="identity"):
        registry.finalize(session)
