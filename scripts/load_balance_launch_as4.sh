#!/usr/bin/env bash
set -euo pipefail

ROOTDIR=%CURRENT_ROOTDIR%
HPCUSER=%HPCUSER%
HPCHOST=%HPCHOST%
HPCROOTDIR=%HPCROOTDIR%
TASKTYPE="${TASKTYPE:-%TASKTYPE%}"
AUTOLBWORKFLOWDIR="${ROOTDIR}/auto_lb_workflow"
CONFIG_PATH="${AUTOLBWORKFLOWDIR}/out/autosubmit/config.yml"
[[ -r "${CONFIG_PATH}" ]] || CONFIG_PATH="${AUTOLBWORKFLOWDIR}/config/ecearth4-as4.yml"
cd "${AUTOLBWORKFLOWDIR}"
if [[ ! "${TASKTYPE}" =~ ^LOAD_BALANCE_([0-9]+)$ ]]; then
    echo "Unsupported AutoLB load-balance task: ${TASKTYPE}" >&2
    exit 2
fi
ITERATION=${BASH_REMATCH[1]}
MODULE_LIST=$(python -c '''import sys, yaml; modules = yaml.safe_load(open(sys.argv[1]))["env"]["modules"]; print(modules if isinstance(modules, str) else " ".join(modules))''' "${CONFIG_PATH}")
module load ${MODULE_LIST}
cd "${AUTOLBWORKFLOWDIR}"
python -m src.cli.run_load_balancer_autosubmit \
    --rootdir "${ROOTDIR}" --iteration "${ITERATION}" --case ece4-as4 --config "${CONFIG_PATH}" \
    --hpc-user "${HPCUSER}" --hpc-host "${HPCHOST}" --hpc-root "${HPCROOTDIR}" \
    > "${AUTOLBWORKFLOWDIR}/out/lb_log_${ITERATION}.out" 2>&1
