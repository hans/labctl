# CLAUDE.md — Ephys Pipeline Post-Analysis

> **Note:** This runs automatically as the final Snakemake rule (`interpret`).
> The Snakefile invokes `claude -p '/ephys-report'` which expands to the skill
> at `.claude/commands/ephys-report.md`.

The Snakemake pipeline has finished. Three tasks are registered in labctl
under project `ephys-demo`:

1. **Tuning Curves** — von Mises tuning curves, selectivity indices
2. **Signal to Noise** — SNR histogram, unit quality metrics
3. **Summary** — selectivity vs SNR scatter, combined stats

## Steps (executed automatically)

1. `labctl ls --project ephys-demo` — find task IDs
2. `labctl show <id>` for each task — read text artifacts
3. `labctl report --project ephys-demo --format html` — generate the report
4. Write a 3–4 sentence interpretation (tuning selectivity, SNR yield, % passing both criteria)
5. `labctl artifact <summary-task-id> text "<interpretation>" -d "Claude interpretation"`
