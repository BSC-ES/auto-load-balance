#!/usr/bin/env bash

set -xuve

# Autosubmit environment variables
EXPID=a9bb
NCHUNKS=2
NMEMBERS=5
SDATE=20000101
HPCUSER=bsc335617
HPCHOST=glogin2.bsc.es
HPCROOTDIR=/gpfs/scratch/bsc32/bsc335617/a9bb
ROOTDIR=/esarchive/autosubmit/a9bb
MODEL=ecearth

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
python -m src.cli.run_load_balancer_autosubmit --case ece4-as4 --config "${CONFIG_PATH}" ${args} # > ${AUTOLBWORKFLOWDIR}/out/lb_log_${CI}.out 2>&1

echo "Ended"
