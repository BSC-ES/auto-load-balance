#!/usr/bin/env bash
set -euo pipefail

ROOTDIR=%CURRENT_ROOTDIR%
HPCUSER=%HPCUSER%
HPCHOST=%HPCHOST%
HPCROOTDIR=%HPCROOTDIR%
TASKTYPE="${TASKTYPE:-%TASKTYPE%}"
AUTOLBWORKFLOWDIR="${ROOTDIR}/auto_lb_workflow"
if [[ ! "${TASKTYPE}" =~ ^LOAD_BALANCE_([0-9]+)$ ]]; then
    echo "Unsupported AutoLB load-balance task: ${TASKTYPE}" >&2
    exit 2
fi
ITERATION=${BASH_REMATCH[1]}
MODULE_LIST=$(python -c "import yaml; print(yaml.safe_load(open(/config.yml))[env][modules])")
module load ${MODULE_LIST}
cd "${AUTOLBWORKFLOWDIR}"
python -m src.cli.run_load_balancer_autosubmit \
    --rootdir "${ROOTDIR}" --iteration "${ITERATION}" \
    --hpc-user "${HPCUSER}" --hpc-host "${HPCHOST}" --hpc-root "${HPCROOTDIR}" \
    > "${AUTOLBWORKFLOWDIR}/out/lb_log_${ITERATION}.out" 2>&1
