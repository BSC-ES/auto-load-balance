#!/usr/bin/env bash
set -euo pipefail

ROOTDIR=%CURRENT_ROOTDIR%
AUTOLBWORKFLOWDIR="${ROOTDIR}/auto_lb_workflow"
MODULE_LIST=$(python - "${AUTOLBWORKFLOWDIR}/config/ecearth4-as4.yml" <<'PYTHON'
import sys
import yaml
print(yaml.safe_load(open(sys.argv[1]))["env"]["modules"])
PYTHON
)
module load ${MODULE_LIST}
cd "${AUTOLBWORKFLOWDIR}"
python -m src.cli.final_report_autosubmit \
    --config "${AUTOLBWORKFLOWDIR}/config/ecearth4-as4.yml" \
    --dataset "${AUTOLBWORKFLOWDIR}/out/measurements.csv" \
    --output "${AUTOLBWORKFLOWDIR}/out/final_report.yml"
