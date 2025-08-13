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

# Load modules
MODULE_LIST=$(grep -Po '(?<=modules: ).*' "${AUTOLBWORKFLOWDIR}/config.yml")
module load $MODULE_LIST

# Load number of samples (ex-members)
NSAMPLES=$(grep -Po '(?<=num_samples: ).*' "${AUTOLBWORKFLOWDIR}/config.yml")

# Load current iteration
CI=$(grep 'ci:' "${AUTOLBWORKFLOWDIR}/data/current_iteration.yml" | awk '{print $2}')

# Launch prediction
echo "Starting Load-Balance"

echo $(which python)


args=" --expid ${EXPID} --nchunks ${NCHUNKS} --nsamples ${NSAMPLES} --sdate ${SDATE} --hpcuser ${HPCUSER} --hpchost ${HPCHOST} --hpcrootdir ${HPCROOTDIR} --rootdir ${ROOTDIR} --model ${MODEL}"
python ${AUTOLBWORKFLOWDIR}/AS_jobs/mn5/load_balance.py ${args} > ${AUTOLBWORKFLOWDIR}/data/lb_log_${CI}.out 2>&1

echo "Ended"
