"""Operator-facing local VertAIx research window. No website account required."""
import subprocess
import sys
import re
import tkinter as tk
from tkinter import ttk, messagebox
from pathlib import Path

from research_registry import ResearchRegistry

ROOT = Path(__file__).resolve().parents[2]
COLLECTOR = Path(__file__).with_name("collect_research_session.py")


class ResearchWindow:
    def __init__(self, root, registry):
        self.root = root
        self.registry = registry
        self.process = None
        self.participant = tk.StringVar()
        self.rater = tk.StringVar()
        self.device = tk.StringVar()
        self.condition = tk.StringVar(value="neutral")
        self.calibration = tk.StringVar(value="30")
        self.target = tk.StringVar(value="60")
        self.consent = tk.BooleanVar()
        self.status = tk.StringVar(value="Enroll or select a participant to begin.")
        root.title("VertAIx | Research collection")
        root.geometry("760x620")
        root.minsize(680, 570)
        root.protocol("WM_DELETE_WINDOW", self.close)
        panel = ttk.Frame(root, padding=20)
        panel.pack(fill="both", expand=True)
        panel.columnconfigure(1, weight=1)
        ttk.Label(panel, text="VertAIx research collection", font=("Segoe UI", 18, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 15))
        ttk.Checkbutton(panel, text="Participant consent confirmed for this session",
                        variable=self.consent).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 12))
        ttk.Label(panel, text="Participant ID").grid(row=2, column=0, sticky="w", pady=5)
        self.participant_box = ttk.Combobox(panel, textvariable=self.participant, state="readonly")
        self.participant_box.grid(row=2, column=1, sticky="ew", padx=8)
        self.participant_box.bind("<<ComboboxSelected>>", self.select_participant)
        self.enroll_button = ttk.Button(panel, text="New participant", command=self.enroll)
        self.enroll_button.grid(row=2, column=2)
        ttk.Label(panel, text="Observer ID").grid(row=3, column=0, sticky="w", pady=5)
        ttk.Entry(panel, textvariable=self.rater).grid(row=3, column=1, sticky="ew", padx=8)
        ttk.Label(panel, text="Collection laptop ID").grid(row=3, column=2, sticky="w")
        ttk.Entry(panel, textvariable=self.device, width=12).grid(row=4, column=2, sticky="ew", padx=4)
        ttk.Label(panel, text="Starting posture").grid(row=4, column=0, sticky="w", pady=5)
        ttk.Combobox(panel, textvariable=self.condition, values=("neutral", "displaced"),
                     state="readonly").grid(row=4, column=1, sticky="ew", padx=8)
        ttk.Label(panel, text="Calibration observations").grid(row=5, column=0, sticky="w", pady=5)
        ttk.Combobox(panel, textvariable=self.calibration, values=("15", "30", "60"),
                     state="readonly").grid(row=5, column=1, sticky="ew", padx=8)
        ttk.Label(panel, text="Evaluation observations").grid(row=6, column=0, sticky="w", pady=5)
        ttk.Spinbox(panel, from_=1, to=10000, textvariable=self.target).grid(
            row=6, column=1, sticky="ew", padx=8)
        self.start_button = ttk.Button(panel, text="Start new research session", command=self.start)
        self.start_button.grid(row=7, column=0, columnspan=3, sticky="ew", pady=14)
        ttk.Label(panel, text="In camera window: G = Good, B = Bad, U = Unrated, Q = Stop",
                  wraplength=650).grid(row=8, column=0, columnspan=3, sticky="w")
        ttk.Label(panel, textvariable=self.status, wraplength=650).grid(
            row=9, column=0, columnspan=3, sticky="w", pady=(8, 12))
        self.history = ttk.Treeview(panel, columns=("session", "condition", "calibration", "samples", "rated", "status"),
                                    show="headings", height=7)
        for col, heading, width in (
            ("session", "Session ID", 145), ("condition", "Start", 80),
            ("calibration", "Calibration", 80), ("samples", "Samples", 65),
            ("rated", "Rated", 65), ("status", "Status", 90),
        ):
            self.history.heading(col, text=heading)
            self.history.column(col, width=width, anchor="center")
        self.history.grid(row=10, column=0, columnspan=3, sticky="nsew")
        panel.rowconfigure(10, weight=1)
        self.total = ttk.Label(panel, text="Participant contribution: 0 evaluation observations")
        self.total.grid(row=11, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self.refresh_participants()

    def refresh_participants(self):
        self.participant_box["values"] = self.registry.participants()
        self.refresh_history()

    def select_participant(self, _event=None):
        self.consent.set(False)
        self.refresh_history()

    def refresh_history(self):
        self.history.delete(*self.history.get_children())
        sessions = self.registry.sessions(self.participant.get())
        for s in sessions:
            self.history.insert("", "end", values=(
                s["id"], s["condition"], s["calibration_updates"],
                s["evaluation_count"], s["rated_count"], s["status"]))
        self.total.configure(text=(
            f"Participant contribution: {sum(s['evaluation_count'] for s in sessions)} evaluation observations "
            f"({sum(s['rated_count'] for s in sessions)} independently rated)"))

    def enroll(self):
        try:
            code = self.registry.enroll(consent_confirmed=self.consent.get())
            self.participant.set(code)
            self.refresh_participants()
            self.status.set(f"Enrolled {code}. Reuse this same ID for all future sessions of this person.")
        except Exception as exc:
            messagebox.showerror("Enrollment", str(exc), parent=self.root)

    def start(self):
        if self.process is not None:
            return
        session_id = None
        try:
            participant, rater, condition = self.participant.get(), self.rater.get(), self.condition.get()
            device = self.device.get().strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", device):
                raise ValueError("Enter a pseudonymous laptop ID, e.g. L01")
            calibration, target = int(self.calibration.get()), int(self.target.get())
            session_id = self.registry.reserve_session(participant, rater, condition, calibration, target,
                                                       consent_confirmed=self.consent.get())
            path = self.registry.csv_path(session_id)
            args = [sys.executable, str(COLLECTOR), "--participant", participant, "--session", session_id,
                    "--rater", rater, "--device-id", device, "--condition", condition, "--calibration-updates", str(calibration),
                    "--target", str(target), "--output", str(path), "--consent-confirmed"]
            self.process = subprocess.Popen(args, cwd=ROOT)
        except Exception as exc:
            if session_id is not None:
                self.registry.finalize(session_id)
            messagebox.showerror("Start session", str(exc), parent=self.root)
            return
        self.status.set(f"Collecting {participant} / {session_id}. Use the camera window; Q ends collection.")
        self.start_button.configure(state="disabled")
        self.enroll_button.configure(state="disabled")
        self.participant_box.configure(state="disabled")
        self.root.after(300, lambda: self.poll(session_id))

    def poll(self, session_id):
        if self.process.poll() is None:
            self.root.after(300, lambda: self.poll(session_id))
            return
        result = self.process.returncode
        self.process = None
        try:
            count, state = self.registry.finalize(session_id)
            self.status.set(f"{session_id}: {count} evaluation observations saved ({state}, exit {result}).")
        except Exception as exc:
            self.status.set(f"Check CSV for {session_id}: {exc}")
        self.consent.set(False)
        self.start_button.configure(state="normal")
        self.enroll_button.configure(state="normal")
        self.participant_box.configure(state="readonly")
        self.refresh_history()

    def close(self):
        if self.process is not None:
            messagebox.showinfo("Collection active", "Press Q in the camera window first to close the session safely.",
                                parent=self.root)
            return
        self.root.destroy()


def main():
    root = tk.Tk()
    ResearchWindow(root, ResearchRegistry(ROOT / "output" / "research"))
    root.mainloop()


if __name__ == "__main__":
    main()
