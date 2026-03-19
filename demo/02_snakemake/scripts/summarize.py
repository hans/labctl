"""
Final stage: Merge tuning and SNR results into a summary scatter plot.

Plots selectivity index vs SNR for each unit, colored by whether the unit
passes both quality criteria. Writes a brief stats JSON for downstream use.

Emits labctl artifacts:
  - plot: selectivity vs SNR scatter
  - text: combined summary paragraph

Usage: python summarize.py results/tuning_stats.json results/snr_stats.json results/summary.png results/summary_stats.json
"""

import json
import os
import subprocess
import sys
import time
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from pathlib import Path

TASK_ID = os.environ.get("LABCTL_TASK_ID")
SNR_THRESHOLD = 3.0
SI_THRESHOLD = 0.3


def log(msg: str) -> None:
    print(msg, flush=True)
    if TASK_ID:
        subprocess.run(["labctl", "log", TASK_ID, msg], capture_output=True)


def attach_artifact(kind: str, path_or_text: str, description: str) -> None:
    if TASK_ID:
        subprocess.run(
            ["labctl", "artifact", TASK_ID, kind, path_or_text, "-d", description],
            capture_output=True,
        )


# ------------------------------------------------------------------
tuning_json, snr_json, out_png, out_stats = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]

log("Loading tuning and SNR stats...")
time.sleep(1.0)

with open(tuning_json) as f:
    tuning = json.load(f)
with open(snr_json) as f:
    snr_data = json.load(f)

sel = np.array(tuning["selectivity_indices"])
snr = np.array(snr_data["snr_values"])
n_units = len(sel)

assert len(sel) == len(snr), "Unit count mismatch between analyses"
log(f"Merging {n_units} units from both analyses...")
time.sleep(1.5)

# Classify units
good = (sel >= SI_THRESHOLD) & (snr >= SNR_THRESHOLD)
tuned_only = (sel >= SI_THRESHOLD) & (snr < SNR_THRESHOLD)
snr_only = (sel < SI_THRESHOLD) & (snr >= SNR_THRESHOLD)
neither = ~good & ~tuned_only & ~snr_only

n_good = int(good.sum())
pct_good = n_good / n_units * 100

log(f"Units passing both criteria: {n_good}/{n_units} ({pct_good:.0f}%)")

# ------------------------------------------------------------------
log("Generating summary scatter plot...")
time.sleep(1.0)

fig, ax = plt.subplots(figsize=(7, 5.5))

scatter_kwargs = dict(s=60, linewidths=0.5, edgecolors="white", zorder=3)
ax.scatter(snr[good], sel[good], color="#2d7dd2", label=f"Pass both (n={good.sum()})", **scatter_kwargs)
ax.scatter(snr[tuned_only], sel[tuned_only], color="#f18f01", label=f"Tuned, low SNR (n={tuned_only.sum()})", **scatter_kwargs)
ax.scatter(snr[snr_only], sel[snr_only], color="#06d6a0", label=f"High SNR, untuned (n={snr_only.sum()})", **scatter_kwargs)
ax.scatter(snr[neither], sel[neither], color="#adb5bd", label=f"Neither (n={neither.sum()})", **scatter_kwargs)

ax.axvline(SNR_THRESHOLD, color="#e84855", linewidth=1.2, linestyle="--", alpha=0.7, label=f"SNR threshold ({SNR_THRESHOLD})")
ax.axhline(SI_THRESHOLD, color="#e84855", linewidth=1.2, linestyle=":", alpha=0.7, label=f"SI threshold ({SI_THRESHOLD})")

ax.set_xlabel("Signal-to-Noise Ratio", fontsize=11)
ax.set_ylabel("Selectivity Index", fontsize=11)
ax.set_title(
    f"Unit Quality Summary: Selectivity vs SNR\n"
    f"{n_good}/{n_units} units pass both criteria ({pct_good:.0f}%)",
    fontsize=11,
)
ax.legend(fontsize=8, loc="upper left")
ax.spines["top"].set_visible(False)
ax.spines["right"].set_visible(False)
ax.set_xlim(left=0)
ax.set_ylim(0, 1.05)

plt.tight_layout()
Path(out_png).parent.mkdir(parents=True, exist_ok=True)
fig.savefig(out_png, dpi=120, bbox_inches="tight")
plt.close(fig)
log(f"Figure saved: {out_png}")

# ------------------------------------------------------------------
summary_stats = {
    "n_units": n_units,
    "n_pass_both": n_good,
    "pct_pass_both": pct_good,
    "mean_selectivity": float(np.mean(sel)),
    "median_snr": float(np.median(snr)),
    "tuning_stats": tuning,
    "snr_stats": snr_data,
}
Path(out_stats).parent.mkdir(parents=True, exist_ok=True)
with open(out_stats, "w") as f:
    json.dump(summary_stats, f, indent=2)

# ------------------------------------------------------------------
summary_text = (
    f"Pipeline summary: {n_units} units analyzed.\n"
    f"Tuning: mean selectivity index = {tuning['mean_selectivity_index']:.3f}, "
    f"{tuning['pct_tuned']:.0f}% significantly tuned (SI > {SI_THRESHOLD}).\n"
    f"Quality: median SNR = {snr_data['median_snr']:.2f}, "
    f"{snr_data['pct_above_threshold']:.0f}% above threshold (SNR ≥ {SNR_THRESHOLD}).\n"
    f"Units passing both criteria: {n_good}/{n_units} ({pct_good:.0f}%)."
)

attach_artifact("plot", out_png, "Selectivity index vs SNR — unit quality summary")
attach_artifact("text", summary_text, "Pipeline summary stats")

log("Summary complete. Ready for report generation.")
