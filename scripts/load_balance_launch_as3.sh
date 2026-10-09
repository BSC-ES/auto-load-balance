#!/usr/bin/env bash
set -euo pipefail

ROOTDIR=%CURRENT_ROOTDIR%
HPCUSER=%HPCUSER%
HPCHOST=%HPCHOST%
HPCROOTDIR=%HPCROOTDIR%
TASKTYPE="${TASKTYPE:-%TASKTYPE%}"
AUTOLBWORKFLOWDIR="${ROOTDIR}/auto_lb_workflow"
CONFIG_PATH="${AUTOLBWORKFLOWDIR}/out/as3/config.yml"
[[ -r "${CONFIG_PATH}" ]] || CONFIG_PATH="${AUTOLBWORKFLOWDIR}/config/ecearth3-as3.yml"
cd "${AUTOLBWORKFLOWDIR}"
if [[ ! "${TASKTYPE}" =~ ^LOAD_BALANCE_([0-9]+)$ ]]; then
    echo "Unsupported AutoLB load-balance task: ${TASKTYPE}" >&2
    exit 2
fi
ITERATION=${BASH_REMATCH[1]}
source "${AUTOLBWORKFLOWDIR}/scripts/load_environment.sh" "${CONFIG_PATH}"
cd "${AUTOLBWORKFLOWDIR}"
python -m src.cli.run_load_balancer_autosubmit \
    --rootdir "${ROOTDIR}" --iteration "${ITERATION}" --case ece3-as3 --config "${CONFIG_PATH}" \
    --hpc-user "${HPCUSER}" --hpc-host "${HPCHOST}" --hpc-root "${HPCROOTDIR}" \
    > "${AUTOLBWORKFLOWDIR}/out/lb_log_${ITERATION}.out" 2>&1
