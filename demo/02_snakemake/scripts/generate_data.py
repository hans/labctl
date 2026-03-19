"""
Generate synthetic ephys spike data.

Outputs a .npz file with:
  - spikes: (n_units, n_trials, n_timepoints) bool array of spike times
  - directions: (n_trials,) stimulus directions in degrees [0, 45, ..., 315]
  - preferred_dirs: (n_units,) true preferred directions per unit (ground truth)
  - waveforms: (n_units, n_waveform_samples) mean waveform shapes

Usage: python generate_data.py data/spikes.npz
"""

import sys
import numpy as np

rng = np.random.default_rng(42)

N_UNITS = 20
N_DIRS = 8          # 0, 45, 90, ..., 315 degrees
N_TRIALS_PER_DIR = 15
N_TIMEPOINTS = 100  # 100 ms bins at 1 ms resolution
N_WAVEFORM = 32     # samples per waveform

directions = np.arange(N_DIRS) * (360 / N_DIRS)   # [0, 45, ..., 315]
trial_dirs = np.tile(directions, N_TRIALS_PER_DIR)  # (N_DIRS * N_TRIALS_PER_DIR,)
n_trials = len(trial_dirs)

preferred_dirs = rng.uniform(0, 360, N_UNITS)
kappas = rng.uniform(1.5, 4.0, N_UNITS)  # tuning sharpness

# Baseline and peak firing rates (spikes / ms per trial window)
baseline_rates = rng.uniform(0.002, 0.008, N_UNITS)
peak_rates = rng.uniform(0.03, 0.12, N_UNITS)

# Tuning: von Mises kernel on direction difference
def von_mises_kernel(theta_deg, pref_deg, kappa):
    theta = np.deg2rad(theta_deg)
    pref = np.deg2rad(pref_deg)
    return np.exp(kappa * (np.cos(theta - pref) - 1))

# Build spike array
spikes = np.zeros((N_UNITS, n_trials, N_TIMEPOINTS), dtype=bool)
for u in range(N_UNITS):
    for t, d in enumerate(trial_dirs):
        gain = von_mises_kernel(d, preferred_dirs[u], kappas[u])
        rate = baseline_rates[u] + peak_rates[u] * gain
        # Stimulus response window: bins 20-70
        p = np.full(N_TIMEPOINTS, baseline_rates[u])
        p[20:70] = rate
        p = np.clip(p, 0, 1)
        spikes[u, t] = rng.random(N_TIMEPOINTS) < p

# Synthetic waveforms (unit quality proxy)
# Good units: sharp, high-amplitude biphasic waveform
# Poor units: noisy, low-amplitude
t_wv = np.linspace(0, 1, N_WAVEFORM)
waveforms = np.zeros((N_UNITS, N_WAVEFORM))
snr_true = rng.uniform(1.5, 8.0, N_UNITS)  # true SNR for each unit
for u in range(N_UNITS):
    amp = snr_true[u]
    waveforms[u] = amp * (-np.sin(2 * np.pi * t_wv) * np.exp(-4 * t_wv))
    waveforms[u] += rng.normal(0, 0.5, N_WAVEFORM)  # noise

out_path = sys.argv[1]
np.savez(
    out_path,
    spikes=spikes,
    directions=trial_dirs,
    preferred_dirs=preferred_dirs,
    waveforms=waveforms,
    snr_true=snr_true,
)
print(f"Saved synthetic data: {N_UNITS} units, {n_trials} trials → {out_path}")
