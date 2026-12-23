"""Reproducible, read-only evaluation of recorded labels and synthetic PSF checks."""
import argparse
import hashlib
import json
import platform
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (accuracy_score, confusion_matrix, precision_recall_fscore_support,
                             roc_auc_score)
from sklearn.model_selection import (KFold, StratifiedKFold, StratifiedGroupKFold,
                                     LeaveOneGroupOut, train_test_split)
from sklearn.neighbors import KNeighborsClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC
from sklearn.tree import DecisionTreeClassifier
from sklearn.base import clone
from threadpoolctl import threadpool_limits

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent))
from core.posture_analyzer import VertAIxPSF, ResponsivePSF

FEATURES = ["neck_angle", "shoulder_angle", "spine_angle"]
LABELS = ["Bad", "Good"]
PSF_METRICS = ["head_lateral", "sbi", "head_down", "head_forward", "head_pitch", "htr"]
PSF_FEATURES = ["head_lateral", "sbi", "head_down", "head_forward", "htr"]


def models():
    return {
        "forest": RandomForestClassifier(n_estimators=300, random_state=42, n_jobs=1),
        "knn": make_pipeline(StandardScaler(), KNeighborsClassifier(n_neighbors=5)),
        "tree": DecisionTreeClassifier(max_depth=3, random_state=42),
        "svm": make_pipeline(StandardScaler(), SVC(C=1, gamma="scale")),
        "logistic": make_pipeline(StandardScaler(), LogisticRegression(random_state=42)),
    }


def metrics(y, pred):
    p, r, f, _ = precision_recall_fscore_support(y, pred, labels=LABELS, zero_division=0)
    cm = confusion_matrix(y, pred, labels=LABELS)
    # Chance-corrected agreement is undefined for identical single-class ratings.
    expected = int(cm.sum(axis=0) @ cm.sum(axis=1))
    denominator = len(y) ** 2 - expected
    kappa = (int(cm.trace()) * len(y) - expected) / denominator if denominator else None
    return {"matches": int(np.sum(y == pred)), "rows": len(y),
            "agreement": float(accuracy_score(y, pred)), "bad_precision": float(p[0]),
            "bad_recall": float(r[0]) if cm[0].sum() else None,
            "bad_f1": float(f[0]), "specificity": float(r[1]) if cm[1].sum() else None,
            "cohen_kappa": kappa, "confusion_bad_good": cm.tolist()}


def evaluate(model, X, y, splits, *, groups=None, timing=False):
    predictions = np.empty(len(y), dtype=object)
    folds, aucs, latencies = [], [], []
    for train, test in splits:
        if len(np.unique(y[train])) != 2:
            raise ValueError("Training split lacks one label; collect both classes before evaluation")
        if groups is not None and set(groups[train]) & set(groups[test]):
            raise ValueError("Group leakage")
        fitted = clone(model).fit(X[train], y[train])
        pred = fitted.predict(X[test])
        predictions[test] = pred
        fold = metrics(y[test], pred)
        fold["class_counts"] = {label: int(np.sum(y[test] == label)) for label in LABELS}
        if groups is not None:
            fold["held_out_groups"] = [g.item() if isinstance(g, np.generic) else g
                                       for g in sorted(set(groups[test]))]
        if len(np.unique(y[test])) == 2:
            if hasattr(fitted, "predict_proba"):
                scores = fitted.predict_proba(X[test])[:, list(fitted.classes_).index("Bad")]
            else:
                scores = -fitted.decision_function(X[test])  # Good is classes_[1].
            aucs.append(float(roc_auc_score(y[test] == "Bad", scores)))
        folds.append(fold)
        if timing:
            for i in range(35):
                sample = X[test[i % len(test)]:test[i % len(test)] + 1]
                start = time.perf_counter_ns()
                fitted.predict(sample)
                if i >= 5:
                    latencies.append((time.perf_counter_ns() - start) / 1e6)
    result = metrics(y, predictions)
    result.update(folds=folds, mean_fold_auc=float(np.mean(aucs)) if aucs else None,
                  auc_defined_folds=len(aucs),
                  mean_fold_agreement=float(np.mean([f["agreement"] for f in folds])),
                  std_fold_agreement=float(np.std([f["agreement"] for f in folds])))
    if timing:
        result["prediction_only_ms"] = {"median": float(np.median(latencies)),
                                       "p95": float(np.percentile(latencies, 95))}
    return result, predictions


def nearest_row_control(y, splits):
    """Deliberately non-deployable control; uses file position, not posture."""
    pred = np.empty(len(y), dtype=object)
    for train, test in splits:
        ordered = np.sort(train)
        nearest = np.abs(test[:, None] - ordered[None, :]).argmin(axis=1)
        pred[test] = y[ordered[nearest]]
    return metrics(y, pred)


def synthetic_checks():
    calibration = []
    for length, shifted in ((15, 10), (30, 10), (60, 10), (30, 20)):
        analyzer = VertAIxPSF(calibration_updates=length)
        for i in range(length):
            analyzer.update_metrics([0, 0, 0, .25 if i < shifted else 0, 0, 0])
        for _ in range(30):
            score, _ = analyzer.update_metrics([0, 0, 0, .25, 0, 0])
        calibration.append({"updates": length, "shifted_updates": shifted, "pcs": float(score)})
    sensitivity = []
    for weight, tol in ((128, .05), (160, .05), (192, .05), (160, .04), (160, .06)):
        analyzer = VertAIxPSF(weights=(30, 20, 200, weight, 20),
                              tolerances=(.05, .02, .05, tol, .02))
        for _ in range(30):
            analyzer.update_metrics([0] * 6)
        for _ in range(30):
            score, _ = analyzer.update_metrics([0, 0, 0, .21, 0, 0])
        sensitivity.append({"weight": weight, "tolerance": tol, "pcs": float(score),
                            "label": "Good" if score >= 75 else "Bad"})
    return {"kind": "synthetic controlled inputs; not participant observations",
            "calibration": calibration, "forward_depth_sensitivity": sensitivity}


def legacy_evaluation(data):
    X, y = data[FEATURES].to_numpy(float), data.label.to_numpy()
    if not set(y) == set(LABELS):
        raise ValueError("Expected both Good and Bad labels")
    m = models()
    shuffled10 = list(StratifiedKFold(10, shuffle=True, random_state=42).split(X, y))
    shuffled5 = list(StratifiedKFold(5, shuffle=True, random_state=42).split(X, y))
    blocks = list(KFold(5, shuffle=False).split(X, y))
    groups = np.unique(X, axis=0, return_inverse=True)[1]
    grouped = list(StratifiedGroupKFold(10, shuffle=True, random_state=42).split(X, y, groups))
    comparison, forest_pred = {}, None
    for name, model in m.items():
        comparison[name], pred = evaluate(model, X, y, shuffled10, timing=True)
        if name == "forest":
            forest_pred = pred
    transition_rows = np.flatnonzero(y[1:] != y[:-1]) + 1
    near = np.zeros(len(y), dtype=bool)
    for boundary in transition_rows:
        near[max(0, boundary - 30):min(len(y), boundary + 30)] = True
    train, test = train_test_split(np.arange(len(y)), test_size=.2, random_state=42, stratify=y)
    holdout = clone(m["forest"]).fit(X[train], y[train]).predict(X[test])
    return {
        "reference": "historical saved labels; reported as PSF agreement, not independent accuracy",
        "participant_separation": "unavailable; participant/session identifiers were not recorded",
        "class_counts": {label: int(np.sum(y == label)) for label in LABELS},
        "label_transitions": transition_rows.tolist(),
        "forest_holdout": metrics(y[test], holdout),
        "shuffled_10": comparison,
        "shuffled_5": {name: evaluate(m[name], X, y, shuffled5)[0] for name in ("forest", "tree")},
        "consecutive_5": {name: evaluate(m[name], X, y, blocks)[0] for name in ("forest", "tree")},
        "exact_angle_groups_10": {name: evaluate(m[name], X, y, grouped, groups=groups)[0]
                                  for name in ("forest", "tree")},
        "duplicate_test_rows": sum(int(np.isin(groups[test], groups[train]).sum())
                                   for train, test in shuffled10),
        "nearest_row_control": {name: nearest_row_control(y, split) for name, split in
                                (("shuffled_10", shuffled10), ("shuffled_5", shuffled5),
                                 ("consecutive_5", blocks))},
        "forest_ablation": {feature: evaluate(m["forest"], np.delete(X, i, axis=1), y, shuffled10)[0]
                            for i, feature in enumerate(FEATURES)},
        "near_transition": {"rows": int(near.sum()), "disagreements": int((forest_pred[near] != y[near]).sum())},
        "away_from_transition": {"rows": int((~near).sum()), "disagreements": int((forest_pred[~near] != y[~near]).sum())},
    }


def replay_parameter_sensitivity(data):
    """Prespecified, one-at-a-time +/-20% perturbations of recorded sessions.

    All observations update history, but only independently rated evaluation
    rows enter agreement. This is sensitivity, not parameter optimization.
    """
    required = set(PSF_METRICS + ["calibration_updates", "pcs"])
    if not required.issubset(data.columns):
        return {"unavailable": "Recorded raw PSF features or calibration settings absent"}
    sessions = []
    for _, rows in data.groupby("session_id", sort=False):
        rows = rows.sort_values("sample_index")
        if list(rows.sample_index) != list(range(1, len(rows) + 1)):
            raise ValueError("Replay requires complete, contiguous collection sessions")
        if rows.calibration_updates.nunique() != 1:
            raise ValueError("Calibration length must be constant within a session")
        length = int(rows.calibration_updates.iloc[0])
        if length < 1:
            raise ValueError("Invalid calibration length")
        expected_phases = (["calibration"] * min(length, len(rows)) +
                           ["warmup"] * min(30, max(0, len(rows) - length)) +
                           ["evaluation"] * max(0, len(rows) - length - 30))
        if rows.phase.tolist() != expected_phases:
            raise ValueError("Recorded phases do not match calibration and warmup protocol")
        sessions.append((length, rows))
    version = data["scoring_version"].iloc[0] if "scoring_version" in data else "psf-v1"
    scorer = ResponsivePSF if version == ResponsivePSF.version else VertAIxPSF
    default = scorer()
    configs = [("default", default.weights, default.tolerances)]
    for name, values in (("weight", default.weights), ("tolerance", default.tolerances)):
        for i, feature in enumerate(PSF_FEATURES):
            for factor in (.8, 1.2):
                change = values.copy()
                change[i] *= factor
                configs.append((f"{name}:{feature}:{factor:g}",
                                change if name == "weight" else default.weights,
                                change if name == "tolerance" else default.tolerances))
    report = []
    for name, weights, tolerances in configs:
        predicted, references = [], []
        for length, rows in sessions:
            analyzer = scorer(calibration_updates=length, weights=weights, tolerances=tolerances)
            for row in rows.to_dict("records"):
                inputs = [row[k] for k in PSF_METRICS]
                if scorer is ResponsivePSF:
                    pcs, _ = analyzer.observe(inputs, row["nose_height_ratio"], check_start=False)
                else:
                    pcs, _ = analyzer.update_metrics(inputs)
                if name == "default" and not np.isclose(pcs, row["pcs"], atol=1e-8, rtol=0):
                    raise ValueError("Default replay does not reproduce a recorded PCS; inspect provenance")
                if row["phase"] == "evaluation" and row["independent_label"] in LABELS:
                    predicted.append("Good" if pcs >= 75 else "Bad")
                    references.append(row["independent_label"])
        if not references:
            return {"unavailable": "No independent evaluation ratings"}
        report.append({"configuration": name, "weights": weights.tolist(),
                       "tolerances": tolerances.tolist(),
                       **metrics(np.array(references), np.array(predicted))})
    return {"kind": "Prespecified parameter sensitivity on recorded sessions; no optimization",
            "configurations": report}


def prospective_evaluation(data):
    required = ["participant_id", "session_id", "sample_index", "phase", "psf_label", "independent_label"]
    if any(col not in data for col in required):
        raise ValueError("Research metadata is incomplete")
    if data[required[:-1]].isna().any().any() or data.duplicated(["session_id", "sample_index"]).any():
        raise ValueError("Missing identifiers or duplicate session/sample keys")
    if data.groupby("session_id").participant_id.nunique().max() != 1:
        raise ValueError("Session IDs must be unique to one participant")
    if "scoring_version" in data:
        data = data.fillna({"scoring_version": "psf-v1"})
        versions = data.scoring_version.unique()
        if not set(versions) <= {"psf-v1", ResponsivePSF.version}:
            raise ValueError("Unknown scoring version")
        if data.groupby("session_id").scoring_version.nunique().max() > 1:
            raise ValueError("Scoring version changed within a session")
        if len(versions) > 1:
            return {"by_scoring_version": {v: prospective_evaluation(rows)
                                           for v, rows in data.groupby("scoring_version")}}
    test_data = data[data.phase == "evaluation"].copy()
    if test_data.empty:
        raise ValueError("No post-calibration evaluation observations")
    rated = test_data[test_data.independent_label.isin(LABELS)]
    if not test_data.psf_label.isin(LABELS).all():
        raise ValueError("Invalid PSF label")
    results = {"participant_counts": test_data.participant_id.value_counts().to_dict(),
               "session_counts": test_data.session_id.value_counts().to_dict(),
               "rated_rows": len(rated), "unrated_rows": len(test_data) - len(rated)}
    if "device_id" in test_data:
        results["device_counts"] = test_data.device_id.fillna("unknown").value_counts().to_dict()
    if len(rated):
        if "legacy_pcs" in rated and rated.legacy_pcs.notna().all():
            results["legacy_vs_independent"] = metrics(rated.independent_label.to_numpy(),
                                                      np.where(rated.legacy_pcs >= 75, "Good", "Bad"))
        results["psf_vs_independent"] = metrics(rated.independent_label.to_numpy(), rated.psf_label.to_numpy())
        results["psf_vs_independent_by_participant"] = {
            str(participant): metrics(rows.independent_label.to_numpy(), rows.psf_label.to_numpy())
            for participant, rows in rated.groupby("participant_id")}
        if {"calibration_condition", "calibration_updates"}.issubset(rated.columns):
            results["calibration_condition_results"] = [
                {"condition": str(condition), "calibration_updates": int(length),
                 "participants": int(rows.participant_id.nunique()),
                 "sessions": int(rows.session_id.nunique()),
                 **metrics(rows.independent_label.to_numpy(), rows.psf_label.to_numpy()),
                 "by_participant": {
                     str(person): metrics(group.independent_label.to_numpy(), group.psf_label.to_numpy())
                     for person, group in rows.groupby("participant_id")
                 }}
                for (condition, length), rows in rated.groupby(
                    ["calibration_condition", "calibration_updates"])
            ]
    for target in ("psf_label", "independent_label"):
        rows = test_data[test_data[target].isin(LABELS)]
        X, y, groups = rows[FEATURES].to_numpy(float), rows[target].to_numpy(), rows.participant_id.to_numpy()
        if len(set(groups)) < 2 or len(set(y)) < 2:
            results[target] = {"unavailable": "Need multiple participants and both classes"}
            continue
        splits = list(LeaveOneGroupOut().split(X, y, groups))
        if any(len(set(y[train])) < 2 for train, _ in splits):
            results[target] = {"unavailable": "At least one participant-separated training fold lacks a class"}
            continue
        results[target] = evaluate(models()["forest"], X, y, splits, groups=groups)[0]
    results["parameter_sensitivity"] = replay_parameter_sensitivity(data)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, nargs="+", default=[BASE / "posture_dataset_real_2000.csv"])
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--prospective", action="store_true")
    args = parser.parse_args()
    if not args.prospective and len(args.dataset) != 1:
        parser.error("Historical file order requires exactly one dataset")
    data = pd.concat([pd.read_csv(path) for path in args.dataset], ignore_index=True)
    if not np.isfinite(data[FEATURES].to_numpy(float)).all():
        raise ValueError("Missing or nonfinite input angles; no rows silently removed")
    with threadpool_limits(limits=1):
        result = {
            "datasets": [{"name": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in args.dataset],
            "environment": {"python": platform.python_version(), "sklearn": sklearn.__version__,
                            "platform": platform.platform(), "processor": platform.processor()},
            "recorded": prospective_evaluation(data) if args.prospective else legacy_evaluation(data),
            "synthetic": synthetic_checks(),
        }
    payload = json.dumps(result, indent=2, allow_nan=False)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(payload)
    print(f"Evaluation saved to {args.output}; no dataset or model modified")


if __name__ == "__main__":
    main()
