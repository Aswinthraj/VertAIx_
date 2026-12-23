# ICIACS 2027 reviewer follow-up (code)

The existing application defaults, classifier artifact, CSV files and frontend
are retained. The new tools are offline research utilities, not a new clinical
assessment capability. Run from the repository root using the existing
`fastapi_venv` Python environment (or equivalent).

## 1. Reproduce historical evidence

```powershell
.\fastapi_venv\Scripts\python.exe backend/model_verification/evaluate_iciacs.py --output output/iciacs_local_evaluation.json
.\fastapi_venv\Scripts\python.exe backend/model_verification/plot_iciacs.py --report output/iciacs_local_evaluation.json --dataset backend/model_verification/posture_dataset_real_2000.csv --output-dir output/iciacs_figures
```

Use fresh output paths on subsequent runs. The evaluation does not train or
replace the deployed model. It records input SHA-256, software/platform metadata,
class counts, five classifier comparisons, held-out confusion matrices,
shuffled/consecutive and exact-angle-group splits, feature ablation, row-order
control, near-transition errors and prediction-only timing. All model fitting
and scaling are restricted to training folds. Exact-angle grouping does **not**
establish participant independence. The historical row order is retained.
Calibration and parameter perturbations are separately labeled synthetic tests
that invoke the actual PSF code. Prediction latency excludes pose processing,
camera capture, scoring, display and alert delivery; it varies by machine.
Plotting requires matplotlib (already available in the local environment).

The original 2,000 observations have no participant IDs or independent labels.
Never assign invented IDs to historical rows. Report agreement with saved PSF
labels, not independently verified recognition accuracy.

### First local rerun (23 December 2026)

The report in `output/iciacs_local_evaluation.json` was calculated from the
existing real 2,000-row CSV using scikit-learn 1.7.2. It found 975 Bad and 1,025
Good labels, seven transitions, 158 exact duplicate test inputs, 90.75% holdout
agreement, 92.60% shuffled five-fold and 76.90% consecutive five-fold agreement.
The nearest-row diagnostic reproduced 99.60% shuffled and 78.65% consecutive
agreement. The ten-fold forest achieved **93.00% (1,860/2,000)**, not the
revision's 93.05%; the exact-angle-group result was 92.70%, not 92.75%.
The local confusion matrix (Bad, Good order) was [[871, 104], [36, 989]].
The three ablation agreements were 90.25%, 85.20% and 90.50% (neck, shoulder,
spine omissions). These small discrepancies remain unresolved; do not alter
outputs to agree with the manuscript. Prediction-only timing was 6.854 ms
median and 8.619 ms p95 on this run, not a real-time system benchmark.
If using the new report in the paper, update all affected tables and text
consistently. The files in `output/iciacs_figures` were generated using the
verified report and matching source CSV.

## 2. Collect prospective evidence

### Experimental rule version psf-v2

New research sessions and the default live rule use a seven-update rolling
mean. The original forest remains available in ML mode and has not been
retrained. The new rule measures nose height above the shoulder midpoint in
shoulder widths and penalizes decreases from the calibration median. It
preserves the original 75 and 55 score boundaries. The trial weights for
lateral offset, shoulder imbalance, relative drop, forward depth and ear tilt
are 150, 90, 200, 180 and 120. These are provisional engineering choices.
Hip measurements are recorded separately and have no effect on this score.

During neutral calibration the collector skips observations with nose height
below 0.15, lateral offset above 0.15, shoulder imbalance above 0.12 or ear
tilt above 0.10 (all normalized by shoulder width). A centered forward lean
can still enter the baseline. Confirm the starting pose before recording.
Deliberately displaced research starts bypass this screen. Both modes retain
the 30-update warmup for comparability. Standalone timing runs should identify
the rule version and observed sampling rate.

CSV and Excel retain the old rule on the same accepted sequence as legacy_pcs.
The prospective evaluator separates legacy and v2 sessions, and compares both
scores against available independent ratings on the same v2 rows. Compare
held-out participants using the same protocol. Keep the pilot used for
development separate from confirmatory testing. The original paper's
historical results and synthetic examples apply to v1 only.

### Multiple research laptops

Use a separate research branch instead of deploying research changes to the
production branch. Each collaborator can clone the branch and install the
standalone dependencies with Python 3.10:

```powershell
py -3.10 -m venv research_venv
.\research_venv\Scripts\python.exe -m pip install -r backend/model_verification/requirements-research.txt
.\research_venv\Scripts\python.exe backend/model_verification/research_window.py
```

Assign a different pseudonymous laptop code (e.g. L01, L02) and distinct
observer codes to actual observers. Each person should be enrolled by one
operator and tested on that laptop; never create two pseudonyms for the same
person on different machines. The registry uses random unique participant and
session IDs. Use consistent camera framing, distance, lighting, test sequence,
calibration conditions and observer rubric. Record actual device and resolution
differences, since device effects may otherwise confound comparisons.

Keep participant CSVs and SQLite registries private; do not commit them to
GitHub unless specifically authorized by the study protocol. Share only
pseudonymous research CSVs through an approved secure channel, merge the
separate unique session CSVs on the analysis laptop, and run prospective
evaluation across those files. Never copy one registry over another.
Calibration and timing results collected on different laptops must be
identified and reported by device, not assumed equivalent.

### Local research window (recommended)

Auto recording is enabled by default. Confirm consent, select or enroll the
participant, check the laptop ID and start. Each valid processed frame is
saved without waiting for a key or a timer. Q stops early. CSV is flushed
while recording and a companion Excel workbook is exported on normal stop.
Use only the CSV for analysis to avoid counting rows twice. Filter phase to
evaluation. Calibration scores are initialized to 100 and warmup scores still
include calibration history. The 30-update window spans less time at higher
frame rates. Report actual elapsed times and keep protocols separate.

The rolling PCS maps to Good (>=75), Neutral (55 to below 75, the dashboard
warning band), or Bad (<55). The original binary psf_label combines Neutral
and Bad. frame_pcs is the individual update before averaging. Coordinates
are pixels from the top left and relative Z is MediaPipe depth scaled by
frame width. The neck proxy is the shoulder midpoint. Auto sessions leave
observer fields empty. Disable Auto and enter an observer code for blinded
manual sessions. Only these independent ratings support observer comparisons.

From the project root:

```powershell
.\fastapi_venv\Scripts\python.exe backend/model_verification/research_window.py
```

The operator confirms consent and clicks **New participant** once per real
person. The window generates a pseudonym and retains it in the local registry
`output/research/research_registry.sqlite3`. On subsequent visits select
the same ID; do not create another identity for the same person. Select the
laptop code, condition, calibration duration, and evaluation target, then
start the session. A unique session ID and CSV filename are generated
automatically. Each row records both identifiers, UTC observation timestamp,
calibration metadata and scores/labels. Closing the camera window with Q
finalizes collection and updates the displayed actual contribution count,
including how many observations have independent ratings. No accounts,
passwords, email addresses or names are required; this is an operator-run
local research workflow, separate from the regular web application's login.
Do not treat enrolled participants or reserved sessions as experimental data
until observations have actually been collected.

### Command-line alternative

Obtain appropriate participant consent and a study protocol approved by your
institution before collection. Use stable, pseudonymous participant codes
across repeat visits, unique session codes and an independent observer code.
Do not include actual names. Restrict access to the resulting study files.
Each invocation constructs a fresh analyzer and writes a new CSV exclusively.
Example command (codes below are examples, not real participants):

```powershell
.\fastapi_venv\Scripts\python.exe backend/model_verification/collect_research_session.py --participant P01 --session S01 --rater R01 --condition neutral --calibration-updates 30 --target 100 --output output/research/S01.csv --consent-confirmed
```

Repeat for other participants and conditions. For within-person calibration
comparisons, use separate sessions with 15/30/60 calibration updates, neutral
and displaced starts, then a standardized test sequence, counterbalanced in
order where practical. Record protocol deviations; do not infer physical
posture truth from the condition name. The observer should apply a predefined
rubric (agree it before collection), without viewing PSF/ML predictions.
During evaluation press g or b for the current pose rating, or u for an
unrated observation; q ends the run. The collector hides PSF and ML scores.
Calibration and the next 30 valid warmup observations are stored but excluded
from evaluation; no observer labels are assigned during either phase.
Observer-mode sampling is at least 0.4 seconds apart.
The CSV stores angles, normalized PSF inputs, score, phase, label provenance
and timing fields; no photographs, video or identifying names are written.
Capture/pose/scoring timings are local stages, not end-to-end alert latency.
Keep the research CSVs in the ignored `output/research/` directory, and protect
any per-person reports rather than uploading them to public version control.

```powershell
.\fastapi_venv\Scripts\python.exe backend/model_verification/evaluate_iciacs.py --prospective --dataset output/research/S01.csv output/research/S02.csv --output output/iciacs_prospective.json
```

Prospective evaluation reports counts per person/session, direct PSF agreement
with observer labels, and leave-one-participant-out forest evaluation against
PSF and independent labels separately. It excludes calibration/warmup and
never fills missing independent labels from automatic scores. If a training
fold lacks a class, or too few people are present, it reports unavailable
instead of inventing scores. Inspect each held-out participant and the
unweighted mean fold agreement alongside observation-weighted measures.

For the full calibration comparison, use each of the six combinations of
15/30/60 calibration updates and neutral/displaced starts for each of the ten
participants if available. Use unique session names, e.g. P01_N15, P01_N30,
P01_N60, P01_D15, P01_D30, P01_D60. Counterbalance their order and record the
actual order. Aim for 60 evaluation observations per session, using the same
test sequence across conditions (e.g. 30 comfortable neutral, 30 controlled
displaced observations), and return to neutral during the preceding warmup.
This target is a proposed collection plan, not an existing dataset. The
observer should independently rate actual observed alignment, not simply copy
the instructed pose, and mark uncertain samples unrated. Avoid painful or
sustained extreme positions. Use a consistent camera position and agreed
visual rubric; document those choices before collecting data.

The evaluator also reports results by calibration condition and replays
complete recorded feature sequences using 21 prespecified parameter settings:
the current default, and +/-20% perturbations of each of five weights and
five tolerances one at a time. It checks that default replay reproduces saved
PCS and evaluates against observer labels only. It does not optimize weights
or select a best setting using test data.

To evaluate all newly collected sessions from the repository root:

```powershell
$files = @(Get-ChildItem output/research -Filter *.csv | ForEach-Object { $_.FullName })
.\fastapi_venv\Scripts\python.exe backend/model_verification/evaluate_iciacs.py --prospective --dataset $files --output output/iciacs_prospective.json
```

## Local live processing benchmark

Close any other program using the webcam. Sit in view with the head and
shoulders visible, confirm consent, and run the following separately:

```powershell
.\fastapi_venv\Scripts\python.exe backend/model_verification/benchmark_live_pipeline.py --mode rule --seconds 30 --output output/iciacs_timing_rule_1.json --consent-confirmed
.\fastapi_venv\Scripts\python.exe backend/model_verification/benchmark_live_pipeline.py --mode ml --seconds 30 --output output/iciacs_timing_ml_1.json --consent-confirmed
```

Repeat with distinct filenames ending in _2 and _3. Warmup requires 60 valid
frames before timing begins; stay naturally upright through warmup. The
benchmark uses the production CameraWorker in the local process, actual
webcam read, 320x240 resizing, MediaPipe, scoring/ML and an OpenCV feedback
window. It saves aggregate and per-frame timing numbers only, including
landmark detection coverage, actual FPS, and median and p95 latency. It does
not record frames, connect to the website, measure physical sensor-to-screen
latency, or include network/DB/alert delivery. Thus it supports only a local
software feedback performance claim, not the deployed browser's latency.
Report sustained valid-frame throughput and latency under the stated
conditions, not a universal real-time guarantee.

## 3. Reviewer issue mapping

| Issue | Implemented support | Evidence still needed |
|---|---|---|
| Unequal contributions and leakage | IDs, counts, participant-separated folds | New consented sessions |
| Calibration/reset | Configurable length, isolated analyzer, phase logging | Standardized repeated tests |
| Weight/tolerance justification | Actual algorithm sensitivity checks | Independent validation/parameter optimization |
| Automatic labels | Distinct PSF and observer fields, reference-specific reports | Independent observer ratings |
| Observation order and duplicate angles | Shuffled, blocked, exact-angle grouping and nearest-row diagnostic | Historical results are limited to file-order checks |
| Input ablation and latency | Three-angle ablation, prediction-only and stage timings | End-to-end capture-to-alert measurement |
| Figures | Data-linked label order and analytical sensitivity plots | Actual observed sessions for empirical calibration figures |

## 4. Verification

```powershell
cd backend
..\fastapi_venv\Scripts\python.exe -m pytest tests/test_research_protocol.py -q
..\fastapi_venv\Scripts\python.exe -m pytest tests -q
```

The research unit tests use synthetic fixtures only to validate code behavior.
They do not constitute experimental observations or independent validation.

Local verification: six research tests and eight focused camera/decoder
regression tests passed. A separate comparison of the old and new default
analyzers matched 500/500 synthetic sequence updates. All 25 frontend tests
passed. The original backend suite, started before the changes, had 94 passes
and two failures in WebSocket authentication tests
(`test_websocket_in_band_auth_handshake` and
`test_websocket_query_token_fallback`); authentication was not modified.
The live webcam collection workflow still requires a consented human operator
and observer; no new participant observations were collected here.
