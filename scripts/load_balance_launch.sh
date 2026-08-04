#!/usr/bin/env bash

set -xuve

# Autosubmit environment variables
EXPID=%EXPID%
NCHUNKS=%NUMCHUNKS%
NMEMBERS=%NUMMEMBERS%
SDATE=%DATELIST%
HPCUSER=%HPCUSER%
HPCHOST=%HPCHOST%
HPCROOTDIR=%HPCROOTDIR%
ROOTDIR=%CURRENT_ROOTDIR%
MODEL=%MODEL%

# Globals
AUTOLBWORKFLOWDIR="${ROOTDIR}/auto_lb_workflow"
CONFIG_PATH="${AUTOLBWORKFLOWDIR}/config/ecearth4-as4.yml"

# Load modules
MODULE_LIST=$(grep -Po '(?<=modules: ).*' "${AUTOLBWORKFLOWDIR}/config/ecearth4-as4.yml")
module load $MODULE_LIST

# Load number of samples (ex-members)
NSAMPLES=$(grep -Po '(?<=num_samples: ).*' "${AUTOLBWORKFLOWDIR}/config/ecearth4-as4.yml")

# Load current iteration
CI=$(grep 'ci:' "${AUTOLBWORKFLOWDIR}/out/current_iteration.yml" | awk '{print $2}')

# Change to project root directory
cd "${AUTOLBWORKFLOWDIR}"

# Launch prediction
echo "Starting Load-Balance"

echo $(which python)


args=" --expid ${EXPID} --nchunks ${NCHUNKS} --nsamples ${NSAMPLES} --sdate ${SDATE} --hpcuser ${HPCUSER} --hpchost ${HPCHOST} --hpcrootdir ${HPCROOTDIR} --rootdir ${ROOTDIR} --model ${MODEL}"
python -m src.cli.run_load_balancer_autosubmit --case ece4-as4 --config "${CONFIG_PATH}" ${args} > ${AUTOLBWORKFLOWDIR}/out/lb_log_${CI}.out 2>&1

echo "Ended"
