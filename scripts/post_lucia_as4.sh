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
PACKING=%AUTOLB_PACKING%
AUTOLBWORKFLOWDIR="${ROOTDIR}/auto_lb_workflow"
CONFIG_PATH="${AUTOLBWORKFLOWDIR}/out/autosubmit/config.yml"
[[ -r "${CONFIG_PATH}" ]] || CONFIG_PATH="${AUTOLBWORKFLOWDIR}/config/ecearth4-as4.yml"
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
MODULE_LIST=$(python -c '''import sys, yaml; modules = yaml.safe_load(open(sys.argv[1]))["env"]["modules"]; print(modules if isinstance(modules, str) else " ".join(modules))''' "${CONFIG_PATH}")
module load ${MODULE_LIST}
LUCIA_COMPONENT_NTHREADS=()
while IFS= read -r value; do
    [[ -n "${value}" ]] && LUCIA_COMPONENT_NTHREADS+=("${value}")
done < <(PYTHONPATH="${AUTOLBWORKFLOWDIR}:${PYTHONPATH:-}" python -c 'import sys, yaml; from src.metrics.dataset import lucia_component_name; data = yaml.safe_load(open(sys.argv[1])) or {}; values = data.get("component_nthreads", {}) or {}; print("\n".join(f"{lucia_component_name(component)}={threads}" for component, threads in values.items()))' "${CONFIG_PATH}")
LUCIA_COMPONENT_NTHREADS_ARGS=()
if ((${#LUCIA_COMPONENT_NTHREADS[@]})); then
    LUCIA_COMPONENT_NTHREADS_ARGS=(--component-nthreads "${LUCIA_COMPONENT_NTHREADS[@]}")
fi

status_remote="${HPCROOTDIR}/${SDATE}/${MEMBER}/runtime_${SIM_TASKTYPE}/autolb-simulation-status"
status_local="${AUTOLBWORKFLOWDIR}/out/logs/${PHASE}/status_${ITERATION}_${INSTANCE}.txt"
mkdir -p "$(dirname "${status_local}")"
if rsync --archive --compress "${HPCUSER}@${HPCHOST}:${status_remote}" "${status_local}" 2>/dev/null \
    && grep -qv '^exit_code=0$' "${status_local}"; then
    python - "${AUTOLBWORKFLOWDIR}/out/skipped_simulations.yml" "${SIM_TASKTYPE}" "${PHASE}" "${ITERATION}" "${INSTANCE}" "${status_local}" <<'PY'
from pathlib import Path
import sys
import yaml
path = Path(sys.argv[1])
task, phase, iteration, member, status = sys.argv[2:]
entries = yaml.safe_load(path.read_text()) if path.exists() else []
entries = [entry for entry in entries if entry.get("task") != task]
entries.append({"task": task, "phase": phase, "iteration": int(iteration), "member": int(member), "status_file": status})
path.write_text(yaml.safe_dump(entries, sort_keys=False))
PY
    echo "Skipping failed AutoLB scalability simulation ${SIM_TASKTYPE}; status: $(tr "\n" " " < "${status_local}")" >&2
    exit 0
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
        --case ece4-as4 \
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
