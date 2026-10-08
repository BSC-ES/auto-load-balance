#!/usr/bin/env bash
set -euo pipefail

ROOTDIR=%CURRENT_ROOTDIR%
AUTOLBWORKFLOWDIR="${ROOTDIR}/auto_lb_workflow"
CONFIG_PATH="${AUTOLBWORKFLOWDIR}/config/ecearth3-as3.yml"
source "${AUTOLBWORKFLOWDIR}/scripts/load_environment.sh" "${CONFIG_PATH}"
cd "${AUTOLBWORKFLOWDIR}"
python -m src.cli.final_report_autosubmit \
    --case ece3-as3 \
    --dataset "${AUTOLBWORKFLOWDIR}/out/measurements.csv" \
    --output "${AUTOLBWORKFLOWDIR}/out/final_report.yml"
