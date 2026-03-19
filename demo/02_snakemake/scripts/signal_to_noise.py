"""
Analysis B: Compute signal-to-noise ratio (SNR) from unit waveforms.

SNR = peak-to-peak waveform amplitude / (2 * noise std).
Plots a histogram of SNR values across all units and marks a quality threshold.

Emits labctl artifacts:
  - plot: SNR histogram
  - text: summary stats (median SNR, % units above threshold)

Usage: python signal_to_noise.py data/spikes.npz results/snr_histogram.png results/snr_stats.json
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
data_path, out_png, out_json = sys.argv[1], sys.argv[2], sys.argv[3]

log("Loading waveform data...")
time.sleep(1.2)

data = np.load(data_path)
waveforms = data["waveforms"]    # (n_units, n_waveform_samples)
n_units = waveforms.shape[0]

log(f"Loaded {n_units} unit waveforms")
time.sleep(0.5)

# Compute SNR: peak-to-peak / (2 * noise std)
# Noise estimated from the first 8 samples (pre-stimulus baseline)
log("Computing SNR per unit...")
time.sleep(2.5)

snr = np.zeros(n_units)
for u in range(n_units):
    wv = waveforms[u]
    noise_std = np.std(wv[:8]) + 1e-9
    pp_amp = wv.max() - wv.min()
    snr[u] = pp_amp / (2 * noise_std)

median_snr = float(np.median(snr))
pct_above = float(np.mean(snr >= SNR_THRESHOLD) * 100)

log(f"Median SNR: {median_snr:.2f}")
log(f"Units above SNR threshold ({SNR_THRESHOLD}): {pct_above:.0f}%")

# ------------------------------------------------------------------
# Plot SNR histogram
log("Generating SNR histogram...")
time.sleep(1.0)

fig, ax = plt.subplots(figsize=(7, 4.5))

bins = np.linspace(0, snr.max() * 1.1, 20)
counts_above = np.zeros(len(bins) - 1)
counts_below = np.zeros(len(bins) - 1)
for i in range(len(bins) - 1):
    mask = (snr >= bins[i]) & (snr < bins[i + 1])
    counts_above[i] = np.sum(mask & (snr >= SNR_THRESHOLD))
    counts_below[i] = np.sum(mask & (snr < SNR_THRESHOLD))

bin_centers = (bins[:-1] + bins[1:]) / 2
width = bins[1] - bins[0]
ax.bar(bin_centers, counts_below, width=width * 0.85, color="#adb5bd", label="Below threshold", align="center")
ax.bar(bin_centers, counts_above, width=width * 0.85, bottom=counts_below, color="#2d7dd2", label="Above threshold", align="center")

ax.axvline(SNR_THRESHOLD, color="#e84855", linewidth=2, linestyle="--", label=f"Threshold (SNR={SNR_THRESHOLD})")
ax.axvline(median_snr, color="#f18f01", linewidth=1.5, linestyle=":", label=f"Median (SNR={median_snr:.1f})")

ax.set_xlabel("Signal-to-Noise Ratio", fontsize=11)
ax.set_ylabel("Number of units", fontsize=11)
ax.set_title(f"Unit Quality: SNR Distribution\n{pct_above:.0f}% of units pass threshold (SNR ≥ {SNR_THRESHOLD})", fontsize=11)
ax.legend(fontsize=9)
ax.set_xlim(left=0)
ax.spines["top"].set_visible(False)
ax.spines["right"].set_visible(False)

plt.tight_layout()
Path(out_png).parent.mkdir(parents=True, exist_ok=True)
fig.savefig(out_png, dpi=120, bbox_inches="tight")
plt.close(fig)
log(f"Figure saved: {out_png}")

# ------------------------------------------------------------------
# Save stats JSON (for summarize.py)
stats = {
    "n_units": n_units,
    "snr_values": snr.tolist(),
    "median_snr": median_snr,
    "pct_above_threshold": pct_above,
    "threshold": SNR_THRESHOLD,
}
Path(out_json).parent.mkdir(parents=True, exist_ok=True)
with open(out_json, "w") as f:
    json.dump(stats, f, indent=2)

# ------------------------------------------------------------------
# Emit artifacts
attach_artifact("plot", out_png, f"SNR histogram — {pct_above:.0f}% of units above threshold")
attach_artifact(
    "text",
    f"SNR analysis: {n_units} units\n"
    f"Median SNR: {median_snr:.2f}\n"
    f"Units above threshold (SNR ≥ {SNR_THRESHOLD}): {pct_above:.0f}%",
    "SNR summary stats",
)

log("SNR analysis complete.")
