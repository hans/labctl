"""
Analysis A: Compute and plot direction tuning curves.

For each unit, fits a von Mises tuning curve to mean firing rates across
stimulus directions. Plots polar tuning curves for the 6 most selective units.

Emits labctl artifacts:
  - plot: polar tuning curve figure
  - text: summary stats (mean selectivity index, % tuned units)

Usage: python tuning_curves.py data/spikes.npz results/tuning_curves.png results/tuning_stats.json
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
from scipy.optimize import curve_fit

TASK_ID = os.environ.get("LABCTL_TASK_ID")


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


def von_mises(theta, pref, kappa, baseline, amp):
    return baseline + amp * np.exp(kappa * (np.cos(theta - pref) - 1))


def selectivity_index(rates):
    """Circular variance-based selectivity: 1 = perfectly tuned, 0 = flat."""
    dirs = np.deg2rad(np.arange(len(rates)) * (360 / len(rates)))
    r = np.abs(np.sum(rates * np.exp(1j * dirs))) / np.sum(rates + 1e-9)
    return float(r)


# ------------------------------------------------------------------
data_path, out_png, out_json = sys.argv[1], sys.argv[2], sys.argv[3]

log("Loading spike data...")
time.sleep(1.5)  # simulate IO

data = np.load(data_path)
spikes = data["spikes"]       # (n_units, n_trials, n_timepoints)
directions = data["directions"]  # (n_trials,) degrees

n_units, n_trials, n_timepoints = spikes.shape
unique_dirs = np.unique(directions)
n_dirs = len(unique_dirs)

log(f"Data loaded: {n_units} units, {n_trials} trials, {n_dirs} directions")
time.sleep(0.5)

# Compute mean firing rate per unit per direction (spikes / trial)
log("Computing mean firing rates per direction...")
time.sleep(2.0)

mean_rates = np.zeros((n_units, n_dirs))
for i, d in enumerate(unique_dirs):
    mask = directions == d
    mean_rates[:, i] = spikes[:, mask, :].sum(axis=(1, 2)).mean(axis=0)

# Selectivity index per unit
log("Computing selectivity indices...")
sel_indices = np.array([selectivity_index(mean_rates[u]) for u in range(n_units)])

# Fit von Mises to each unit
log("Fitting tuning curves...")
time.sleep(1.5)

theta = np.deg2rad(unique_dirs)
fitted_pref = np.zeros(n_units)
fit_ok = np.zeros(n_units, dtype=bool)
for u in range(n_units):
    try:
        p0 = [theta[np.argmax(mean_rates[u])], 2.0, mean_rates[u].min(), mean_rates[u].ptp()]
        popt, _ = curve_fit(von_mises, theta, mean_rates[u], p0=p0, maxfev=2000)
        fitted_pref[u] = np.rad2deg(popt[0]) % 360
        fit_ok[u] = True
    except Exception:
        fitted_pref[u] = unique_dirs[np.argmax(mean_rates[u])]

pct_tuned = float(np.mean(sel_indices > 0.3) * 100)
mean_sel = float(np.mean(sel_indices))

log(f"Mean selectivity index: {mean_sel:.3f}")
log(f"Units with SI > 0.3: {pct_tuned:.0f}%")

# ------------------------------------------------------------------
# Plot: polar tuning curves for 6 most selective units
log("Generating tuning curve figure...")
time.sleep(1.0)

top6 = np.argsort(sel_indices)[-6:][::-1]

fig, axes = plt.subplots(2, 3, figsize=(10, 7), subplot_kw={"projection": "polar"})
fig.suptitle("Direction Tuning Curves — Top 6 Selective Units", fontsize=13, y=1.01)

theta_full = np.linspace(0, 2 * np.pi, 200)

for ax, u in zip(axes.flat, top6):
    rates = mean_rates[u]
    # Polar plot of mean rates
    t_plot = np.append(theta, theta[0])
    r_plot = np.append(rates, rates[0])
    ax.plot(t_plot, r_plot, "o-", color="#2d7dd2", linewidth=1.5, markersize=4)

    # Fit curve
    if fit_ok[u]:
        try:
            p0 = [theta[np.argmax(rates)], 2.0, rates.min(), rates.ptp()]
            popt, _ = curve_fit(von_mises, theta, rates, p0=p0, maxfev=2000)
            ax.plot(theta_full, von_mises(theta_full, *popt), color="#e84855", linewidth=1.5, alpha=0.8)
        except Exception:
            pass

    ax.set_title(f"Unit {u+1}\nSI={sel_indices[u]:.2f}", fontsize=9, pad=8)
    ax.set_xticks(np.deg2rad([0, 45, 90, 135, 180, 225, 270, 315]))
    ax.set_xticklabels(["0°", "45°", "90°", "135°", "180°", "225°", "270°", "315°"], fontsize=7)
    ax.tick_params(labelsize=7)

plt.tight_layout()
Path(out_png).parent.mkdir(parents=True, exist_ok=True)
fig.savefig(out_png, dpi=120, bbox_inches="tight")
plt.close(fig)
log(f"Figure saved: {out_png}")

# ------------------------------------------------------------------
# Save stats JSON (for summarize.py)
stats = {
    "n_units": n_units,
    "mean_selectivity_index": mean_sel,
    "pct_tuned": pct_tuned,
    "selectivity_indices": sel_indices.tolist(),
    "preferred_dirs": fitted_pref.tolist(),
}
Path(out_json).parent.mkdir(parents=True, exist_ok=True)
with open(out_json, "w") as f:
    json.dump(stats, f, indent=2)

# ------------------------------------------------------------------
# Emit artifacts
attach_artifact("plot", out_png, "Polar tuning curves for top 6 selective units")
attach_artifact(
    "text",
    f"Tuning analysis: {n_units} units\n"
    f"Mean selectivity index: {mean_sel:.3f}\n"
    f"Units significantly tuned (SI > 0.3): {pct_tuned:.0f}%",
    "Tuning curve summary stats",
)

log("Tuning curve analysis complete.")
