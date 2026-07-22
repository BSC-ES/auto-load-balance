#!/usr/bin/env bash
set -euo pipefail

SDATE=%SDATE%
MEMBER=%MEMBER%
NCHUNKS=%EXPERIMENT.NUMCHUNKS%
HPCUSER=%HPCUSER%
HPCHOST=%HPCHOST%
HPCROOTDIR=%HPCROOTDIR%
ROOTDIR=%CURRENT_ROOTDIR%
TASKTYPE="${TASKTYPE:-%TASKTYPE%}"
PACKING=""
AUTOLBWORKFLOWDIR="${ROOTDIR}/auto_lb_workflow"
cd "${AUTOLBWORKFLOWDIR}"

if [[ "${TASKTYPE}" =~ ^POST_LUCIA_SCALABILITY_([0-9]+)$ ]]; then
    PHASE=scalability
    ITERATION=1
    INSTANCE=${BASH_REMATCH[1]}
elif [[ "${TASKTYPE}" =~ ^POST_LUCIA_BALANCING_([0-9]+)_([0-9]+)$ ]]; then
    PHASE=balancing
    ITERATION=${BASH_REMATCH[1]}
    INSTANCE=${BASH_REMATCH[2]}
else
    echo "Unsupported AutoLB post-processing task: ${TASKTYPE}" >&2
    exit 2
fi

SIM_TASKTYPE="${TASKTYPE/POST_LUCIA_/SIM_}"
if [[ "${PHASE}" == "scalability" ]]; then
    PACKING="${AUTOLBWORKFLOWDIR}/out/as3/packings/scalability_${INSTANCE}.yml"
else
    PACKING="${AUTOLBWORKFLOWDIR}/out/as3/packings/balancing_${ITERATION}_${INSTANCE}.yml"
fi
MODULE_LIST=$(python -c '''import sys, yaml; modules = yaml.safe_load(open(sys.argv[1]))["env"]["modules"]; print(modules if isinstance(modules, str) else " ".join(modules))''' "${AUTOLBWORKFLOWDIR}/config.yml")
module load ${MODULE_LIST}

for ((chunk=1; chunk<=NCHUNKS; chunk++)); do
    target="${AUTOLBWORKFLOWDIR}/out/logs/${PHASE}/lucia_logs_${ITERATION}_${INSTANCE}_${chunk}"
    remote="${HPCROOTDIR}/${SDATE}/${MEMBER}/runtime_${SIM_TASKTYPE}/log/$(printf %03d "${chunk}")/"
    rm -rf "${target}"
    mkdir -p "${target}"
    rsync --archive --verbose --compress "${HPCUSER}@${HPCHOST}:${remote}" "${target}"
    if ! compgen -G "${target}/timeline_*.nc" >/dev/null && ! compgen -G "${target}/lucia.??.??????" >/dev/null; then
        echo "No Lucia input logs found in ${target}" >&2
        exit 1
    fi
    (
        cd "${target}"
        python "${AUTOLBWORKFLOWDIR}/deps/lucia-lite/lucia_lite_v2.py" \
            --data_path "${target}" average 30 30 128 --components_to_ignore RNFMAP --toy_model false \
            > lucia_logs.out
    )
    python -m src.cli.collect_metrics_autosubmit \
        --config "${AUTOLBWORKFLOWDIR}/config.yml" \
        --packing "${PACKING}" \
        --table "${target}/lucia_lite_results/table.csv" \
        --dataset "${AUTOLBWORKFLOWDIR}/out/measurements.csv" \
        --phase "${PHASE}" --iteration "${ITERATION}" --member "${INSTANCE}" --chunk "${chunk}"
    if [[ "${PHASE}" == "balancing" ]]; then
        python -m src.cli.validate_predictions_autosubmit \
            --candidates "${AUTOLBWORKFLOWDIR}/out/candidates_${ITERATION}.yml" \
            --dataset "${AUTOLBWORKFLOWDIR}/out/measurements.csv" \
            --output "${AUTOLBWORKFLOWDIR}/out/prediction_validation_${ITERATION}.yml"
    fi
done

echo "POST_LUCIA done"
