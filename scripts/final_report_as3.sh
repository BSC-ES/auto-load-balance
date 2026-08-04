#!/usr/bin/env bash
set -euo pipefail

ROOTDIR=%CURRENT_ROOTDIR%
AUTOLBWORKFLOWDIR="${ROOTDIR}/auto_lb_workflow"
MODULE_LIST=$(grep -Po '(?<=modules: ).*' "${AUTOLBWORKFLOWDIR}/config/ecearth3-as3.yml")
module load ${MODULE_LIST}
cd "${AUTOLBWORKFLOWDIR}"
python -m src.cli.final_report_autosubmit \
    --case ece3-as3 \
    --dataset "${AUTOLBWORKFLOWDIR}/out/measurements.csv" \
    --output "${AUTOLBWORKFLOWDIR}/out/final_report.yml"
