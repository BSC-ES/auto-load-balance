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

# Load modules
MODULE_LIST=$(grep -Po '(?<=modules: ).*' "${AUTOLBWORKFLOWDIR}/config.yml")
module load $MODULE_LIST

# Load number of samples (ex-members)
NSAMPLES=$(grep -Po '(?<=num_samples: ).*' "${AUTOLBWORKFLOWDIR}/config.yml")

# Load current iteration
CI=0

# Create output directory
mkdir -p "${AUTOLBWORKFLOWDIR}/test/auto_lb_workflow/out"

# Change to project root directory
# cd "${AUTOLBWORKFLOWDIR}"

# Launch prediction
echo "Starting Load-Balance"

echo $(which python)

cd "${AUTOLBWORKFLOWDIR}"/..

args=" --expid ${EXPID} --nchunks ${NCHUNKS} --nsamples ${NSAMPLES} --sdate ${SDATE} --hpcuser ${HPCUSER} --hpchost ${HPCHOST} --hpcrootdir ${HPCROOTDIR} --rootdir ${ROOTDIR} --model ${MODEL}"
# python .fit.py ${args} # > ${AUTOLBWORKFLOWDIR}/out/lb_log_${CI}.out 2>&1
# python -m test.fit ${args} # > ${AUTOLBWORKFLOWDIR}/out/lb_log_${CI}.out 2>&1
python -m auto_lb_workflow.test.fit ${args} # > ${AUTOLBWORKFLOWDIR}/out/lb_log_${CI}.out 2>&1

echo "Ended"
