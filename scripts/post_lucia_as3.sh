#!/usr/bin/env bash
set -euo pipefail

SDATE=%SDATE%
MEMBER=%MEMBER%
NCHUNKS=%EXPERIMENT.NUMCHUNKS%
CHUNKSIZE=%EXPERIMENT.CHUNKSIZE%
CHUNKSIZEUNIT=%EXPERIMENT.CHUNKSIZEUNIT%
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
CONFIG_PATH="${AUTOLBWORKFLOWDIR}/out/as3/config.yml"
[[ -r "${CONFIG_PATH}" ]] || CONFIG_PATH="${AUTOLBWORKFLOWDIR}/config/ecearth3-as3.yml"
source "${AUTOLBWORKFLOWDIR}/scripts/load_environment.sh" "${CONFIG_PATH}"
LUCIA_COMPONENT_NTHREADS=()
while IFS= read -r value; do
    [[ -n "${value}" ]] && LUCIA_COMPONENT_NTHREADS+=("${value}")
done < <(PYTHONPATH="${AUTOLBWORKFLOWDIR}:${PYTHONPATH:-}" python -c 'import sys; from src.config.config_manager import ConfigManager; from src.metrics.dataset import lucia_component_name; values = ConfigManager.load_config(sys.argv[1], case="ece3-as3").component_nthreads; print("\n".join(f"{lucia_component_name(component)}={threads}" for component, threads in values.items()))' "${CONFIG_PATH}")
LUCIA_COMPONENT_NTHREADS_ARGS=()
if ((${#LUCIA_COMPONENT_NTHREADS[@]})); then
    LUCIA_COMPONENT_NTHREADS_ARGS=(--component-nthreads "${LUCIA_COMPONENT_NTHREADS[@]}")
fi

edp_args=(--edp-unavailable-reason "Slurm job ID not available")
if (( NCHUNKS == 1 )); then
    accounting_remote="${HPCROOTDIR}/${SDATE}/${MEMBER}/runtime_${SIM_TASKTYPE}/autolb-slurm-accounting"
    accounting_local="${AUTOLBWORKFLOWDIR}/out/logs/${PHASE}/slurm_${ITERATION}_${INSTANCE}.txt"
    mkdir -p "$(dirname "${accounting_local}")"
    if rsync --archive --compress "${HPCUSER}@${HPCHOST}:${accounting_remote}" "${accounting_local}" 2>/dev/null; then
        slurm_job_id=$(sed -n 's/^job_id=//p' "${accounting_local}" | tail -1)
        if [[ "${slurm_job_id}" =~ ^[0-9]+$ ]]; then
            edp_args=(--slurm-job-id "${slurm_job_id}" --slurm-host "${HPCHOST}" --slurm-user "${HPCUSER}")
        fi
    fi
else
    edp_args=(--edp-unavailable-reason "one Slurm job may span multiple Lucia chunks")
fi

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
            "${LUCIA_COMPONENT_NTHREADS_ARGS[@]}" \
            > lucia_logs.out
    )
    python -m src.cli.collect_metrics_autosubmit \
        --case ece3-as3 --config "${CONFIG_PATH}" \
        --packing "${PACKING}" \
        --table "${target}/lucia_lite_results/table.csv" \
        --dataset "${AUTOLBWORKFLOWDIR}/out/measurements.csv" \
        --phase "${PHASE}" --iteration "${ITERATION}" --member "${INSTANCE}" --chunk "${chunk}" \
        --simulation-start "${SDATE}" --chunk-size "${CHUNKSIZE}" --chunk-unit "${CHUNKSIZEUNIT}" \
        "${edp_args[@]}"
    if [[ "${PHASE}" == "balancing" ]]; then
        python -m src.cli.validate_predictions_autosubmit \
            --candidates "${AUTOLBWORKFLOWDIR}/out/candidates_${ITERATION}.yml" \
            --dataset "${AUTOLBWORKFLOWDIR}/out/measurements.csv" \
            --output "${AUTOLBWORKFLOWDIR}/out/prediction_validation_${ITERATION}.yml"
    fi
done

echo "POST_LUCIA done"
