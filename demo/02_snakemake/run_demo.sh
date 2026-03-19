#!/usr/bin/env bash
# run_demo.sh — end-to-end ephys Snakemake pipeline demo
#
# Prerequisites:
#   pip install -e ../..        (install labctl)
#   labctl serve                (in a separate terminal)
#   pip install scipy snakemake (if not already installed)
#
# Usage: bash run_demo.sh

set -euo pipefail
cd "$(dirname "$0")"

PROJECT="ephys-demo"

# ------------------------------------------------------------------
# Wipe previous run so pipeline always re-runs from scratch
echo "Cleaning previous outputs..."
rm -rf data results .snakemake

# ------------------------------------------------------------------
# Check labctl server
if ! curl -sf http://localhost:8450/tasks > /dev/null 2>&1; then
    echo "ERROR: labctl server not running. Start it with: labctl serve"
    exit 1
fi
echo "labctl server: OK"
echo ""

# ------------------------------------------------------------------
# Run Snakemake pipeline
echo "Running Snakemake pipeline (--cores 2)..."
echo "  Tuning curves and SNR analyses run in parallel."
echo ""
snakemake --cores 2

echo ""
echo "Pipeline complete."
echo ""

# ------------------------------------------------------------------
# Show task summary
echo "Tasks registered in labctl:"
labctl ls --project "$PROJECT"
echo ""
echo "Interpretation written to results/interpretation.txt"
echo "HTML report saved to ~/.labctl/reports/"
