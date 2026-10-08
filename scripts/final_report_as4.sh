#!/usr/bin/env bash
set -euo pipefail

ROOTDIR=%CURRENT_ROOTDIR%
AUTOLBWORKFLOWDIR="${ROOTDIR}/auto_lb_workflow"
CONFIG_PATH="${AUTOLBWORKFLOWDIR}/out/autosubmit/config.yml"
[[ -r "${CONFIG_PATH}" ]] || CONFIG_PATH="${AUTOLBWORKFLOWDIR}/config/ecearth4-as4.yml"
source "${AUTOLBWORKFLOWDIR}/scripts/load_environment.sh" "${CONFIG_PATH}"
cd "${AUTOLBWORKFLOWDIR}"
python -m src.cli.final_report_autosubmit \
    --case ece4-as4 --config "${CONFIG_PATH}" \
    --dataset "${AUTOLBWORKFLOWDIR}/out/measurements.csv" \
    --output "${AUTOLBWORKFLOWDIR}/out/final_report.yml"
