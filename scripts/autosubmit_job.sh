# Sourced by the Autosubmit case entry points after placeholder expansion.
AUTOLBWORKFLOWDIR="${ROOTDIR}/auto_lb_workflow"
CONFIG_PATH="${AUTOLBWORKFLOWDIR}/out/${AUTOLB_CONFIG_DIR}/config.yml"
[[ -r "${CONFIG_PATH}" ]] || CONFIG_PATH="${AUTOLBWORKFLOWDIR}/config/${AUTOLB_PROFILE}.yml"
source "${AUTOLBWORKFLOWDIR}/scripts/load_environment.sh" "${CONFIG_PATH}"
cd "${AUTOLBWORKFLOWDIR}"
if [[ "${AUTOLB_ACTION}" == balance ]]; then
    if [[ ! "${TASKTYPE}" =~ ^LOAD_BALANCE_([0-9]+)$ ]]; then
        echo "Unsupported AutoLB load-balance task: ${TASKTYPE}" >&2
        exit 2
    fi
    python -m src.cli.run_load_balancer_autosubmit \
        --rootdir "${ROOTDIR}" --iteration "${BASH_REMATCH[1]}" --case "${AUTOLB_CASE}" --config "${CONFIG_PATH}" \
        --hpc-user "${HPCUSER}" --hpc-host "${HPCHOST}" --hpc-root "${HPCROOTDIR}" \
        > "${AUTOLBWORKFLOWDIR}/out/lb_log_${BASH_REMATCH[1]}.out" 2>&1
else
    python -m src.cli.final_report_autosubmit \
        --case "${AUTOLB_CASE}" --config "${CONFIG_PATH}" \
        --dataset "${AUTOLBWORKFLOWDIR}/out/measurements.csv" \
        --output "${AUTOLBWORKFLOWDIR}/out/final_report.yml"
fi
