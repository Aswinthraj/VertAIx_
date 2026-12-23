"""Render review diagnostics from a completed historical evaluation JSON."""
import argparse
import hashlib
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    report = json.loads(args.report.read_text(encoding="utf-8"))
    if hashlib.sha256(args.dataset.read_bytes()).hexdigest() != report["datasets"][0]["sha256"]:
        raise ValueError("Dataset differs from the evaluated file")
    record = report["recorded"]
    labels = pd.read_csv(args.dataset).label
    args.output_dir.mkdir(parents=True, exist_ok=True)
    paths = [args.output_dir / name for name in ("file_order.png", "sensitivity.png")]
    if any(path.exists() for path in paths):
        raise FileExistsError("Use a new output directory to preserve existing figures")
    fig, (ax, bx) = plt.subplots(2, 1, figsize=(8, 5), layout="constrained")
    ax.step(np.arange(len(labels)), (labels == "Bad").astype(int), where="post")
    ax.set(yticks=[0, 1], yticklabels=["Good", "Bad"], xlabel="Recorded row (zero-based)",
           title="Recorded reference labels in file order")
    groups = np.array_split(np.arange(len(labels)), 5)
    for block in groups[1:]:
        ax.axvline(block[0], color="gray", linestyle=":")
    for name in ("forest", "tree"):
        values = [100 * fold["agreement"] for fold in record["consecutive_5"][name]["folds"]]
        bx.plot(range(1, 6), values, marker="o", label=name)
    bx.set(xlabel="Consecutive test block", ylabel="Agreement (%)", ylim=(0, 100), xticks=range(1, 6))
    bx.legend()
    fig.savefig(paths[0], dpi=180)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7, 4), layout="constrained")
    x = np.linspace(0, .4, 200)
    # These analytical curves are intentionally not drawn from recorded observations.
    for weight in (128, 160, 192):
        ax.plot(x, np.clip(100 - weight * np.maximum(0, x - .05), 0, 100), label=f"Weight {weight}")
    ax.axhline(75, color="gray", linestyle="--", label="Good threshold")
    ax.set(xlabel="Forward depth change (normalized)", ylabel="PCS",
           title="Analytical sensitivity (synthetic; tolerance 0.05)")
    ax.legend()
    fig.savefig(paths[1], dpi=180)
    plt.close(fig)
    print(f"Saved {len(paths)} diagnostic plots in {args.output_dir}")


if __name__ == "__main__":
    main()
