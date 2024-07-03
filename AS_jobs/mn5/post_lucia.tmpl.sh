#!/usr/bin/env bash
set -xuve

# This job performs the postprocessing of the simulation(s) output files.
# Saves last CHUNK's restart files.
# Saves output files to an outputs subdirectory, and rebuilds NEMO output.
# Postprocesses Ocean and Atmosphere files and performs the cmorization.
# It uses postprocessing.sh and atmospheric_nudging.sh plugins.

#
# Var instantiation & architecture
#

JOBNAME=%JOBNAME%
CURRENT_ARCH=%CURRENT_ARCH%
HPCARCH=%HPCARCH%
EXPID=%EXPID%

MEMBER=%MEMBER%
NUMPROC=%NUMPROC%
CHUNK=%CHUNK%
LUCIA=%LUCIA%
START_date=%SDATE%

HPCROOTDIR=%HPCROOTDIR%
ROOTDIR=%CURRENT_ROOTDIR%
PROJDEST=%PROJECT_DESTINATION%
PROJDIR=${ROOTDIR}/${PROJDEST}
SCRATCH_TMP_DIR=${ROOTDIR}/${START_date}/${MEMBER}/tmp/${JOBNAME}


#####################################################################################################################
# Globals:
#   None
# Arguments:
#   None
# Returns:
#   None
# Purpose: Post-process lucia logs if they exist, later CLEAN will transfer it to intermediate storage or esarchive
#####################################################################################################################

function post_process_logs() {
  if [ ${LUCIA} == -3 ]
  then
    post_process_lucia_lite_logs
  else
    echo "Lucia variable is ${LUCIA}. And should be -3 to run lucia-lite.py for the scalability metrics. Check
          the you proj.conf."
    exit 1
  fi
}

# Post process lucia logs with the lucia-lite tool (https://earth.bsc.es/gitlab/es/lucia-alternative)
function post_process_lucia_lite_logs() {

  for runsh_logdir in log/*; do
    #check if there are Lucia logs present
    if ls ${runsh_logdir}/lucia.??.?????? > /dev/null 2>&1
    then
      cd ${runsh_logdir}
      lucia_log=lucia_${MEMBER}_${CHUNK}.out
      cp ${PROJDIR}/sources/sources/oasis3-mct/util/lucia/lucia_lite.py .
      method="average"
      ignore_init_ts=30
      ignore_end_ts=30
      num_ts_print=128
      args=" ${method} ${ignore_init_ts} ${ignore_end_ts} ${num_ts_print}"
      echo "Starting lucia_lite analysis"
      python lucia_lite.py ${args} > ${lucia_log}
      cd ${RUN_dir}
    fi
  done
}

#####################################################################################################################
# Globals:
#   ROOTDIR, START_date, MEMBER, SCRATCH_TMP_DIR, HPCUSER, JOBNAME, MODEL_DIR
# Arguments:
#   None
# Returns:
#   None
# Purpose: prepare the paths for the postprocessing job
#####################################################################################################################
function setup_paths() {

  RUN_dir=${ROOTDIR}/${START_date}/${MEMBER}/runtime
  rm -rf ${SCRATCH_TMP_DIR}
  mkdir -p ${SCRATCH_TMP_DIR}
}

setup_paths
cd ${RUN_dir}
# module load python/3.6.1 # removed <MCF>
set +xuve # added <MCF>
module load intel/2023.2.0 # added <MCF>
module load mkl/2023.2.0 # added <MCF>
module load miniconda/24.1.2 # added <MCF>
source /apps/GPP/MINICONDA/24.1.2/etc/profile.d/conda.sh # added <MCF>
# export PYTHONPATH="/apps/GPP/MINICONDA/24.1.2/bin/python" # added <MCF>
conda activate /gpfs/projects/bsc32/repository/apps/conda_envs/cmor_env_trunk # added <MCF>
set -xuve # added <MCF>

LUCIA=-3
post_process_logs
