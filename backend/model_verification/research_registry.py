"""Local pseudonymous participant/session registry, separate from website accounts."""
import csv
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
import re
from contextlib import contextmanager


def utc_now():
    return datetime.now(timezone.utc).isoformat()


class ResearchRegistry:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.database = self.directory / "research_registry.sqlite3"
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS participants (
                    id TEXT PRIMARY KEY, enrolled_at_utc TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    participant_id TEXT NOT NULL REFERENCES participants(id),
                    rater_id TEXT NOT NULL,
                    condition TEXT NOT NULL,
                    calibration_updates INTEGER NOT NULL,
                    target INTEGER NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'reserved',
                    evaluation_count INTEGER NOT NULL DEFAULT 0,
                    rated_count INTEGER NOT NULL DEFAULT 0
                );
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.database)
        try:
            db.execute("PRAGMA foreign_keys = ON")
            db.row_factory = sqlite3.Row
            with db:
                yield db
        finally:
            db.close()

    def enroll(self, *, consent_confirmed):
        if not consent_confirmed:
            raise ValueError("Participant consent must be confirmed before enrollment")
        with self.connect() as db:
            # Random pseudonym; not an account, identity or access credential.
            code = "P-" + uuid.uuid4().hex[:12].upper()
            db.execute("INSERT INTO participants VALUES (?, ?)", (code, utc_now()))
        return code

    def participants(self):
        with self.connect() as db:
            return [row["id"] for row in db.execute(
                "SELECT id FROM participants ORDER BY enrolled_at_utc")]

    def reserve_session(self, participant_id, rater_id, condition, calibration_updates,
                        target, *, consent_confirmed):
        if not consent_confirmed:
            raise ValueError("Session consent must be confirmed")
        if rater_id != "" and not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", rater_id):
            raise ValueError("Use a pseudonymous observer code")
        if condition not in ("neutral", "displaced") or calibration_updates not in (15, 30, 60):
            raise ValueError("Select a valid calibration condition and duration")
        if not isinstance(target, int) or target < 1:
            raise ValueError("Choose a positive evaluation target")
        with self.connect() as db:
            if not db.execute("SELECT 1 FROM participants WHERE id = ?", (participant_id,)).fetchone():
                raise ValueError("Select an existing enrolled participant")
            session_id = "S-" + uuid.uuid4().hex[:12].upper()
            db.execute("""INSERT INTO sessions
                (id, participant_id, rater_id, condition, calibration_updates, target, created_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (session_id, participant_id, rater_id, condition, calibration_updates, target, utc_now()))
        return session_id

    def csv_path(self, session_id):
        if not re.fullmatch(r"S-[A-F0-9]{12}", session_id):
            raise ValueError("Invalid session ID")
        return self.directory / f"{session_id}.csv"

    def finalize(self, session_id):
        """Count real saved rows; never treat a reservation as collected data."""
        path = self.csv_path(session_id)
        with self.connect() as db:
            session = db.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
            if session is None:
                raise ValueError("Unknown session")
            count = 0
            rated = 0
            if path.exists():
                with path.open(newline="", encoding="utf-8") as stream:
                    for row in csv.DictReader(stream):
                        if row["participant_id"] != session["participant_id"] or row["session_id"] != session_id:
                            raise ValueError("CSV identity does not match reserved session")
                        count += row["phase"] == "evaluation"
                        rated += row["phase"] == "evaluation" and row["independent_label"] in ("Good", "Bad")
            status = "completed" if count >= session["target"] else "incomplete"
            db.execute("UPDATE sessions SET status = ?, evaluation_count = ?, rated_count = ? WHERE id = ?",
                       (status, count, rated, session_id))
        return count, status

    def sessions(self, participant_id):
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM sessions WHERE participant_id = ? ORDER BY created_at_utc", (participant_id,))]
