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
nChunks=%NUMCHUNKS%
nMembers=%NUMMEMBERS%
NUMPROC=%NUMPROC%
CHUNK=%CHUNK%
LUCIA=%LUCIA%

HPCUSER=%HPCUSER%
HPCHOST=%HPCHOST%
HPCROOTDIR=%HPCROOTDIR%
ROOTDIR=%CURRENT_ROOTDIR%
PROJDEST=%PROJECT_DESTINATION%
PROJDIR=${ROOTDIR}/proj/${PROJDEST}


#####################################################################################################################
# Globals:
#   None
# Arguments:
#   None
# Returns:
#   None
# Purpose: Get results from HPC arch and store them in the workstation
#####################################################################################################################

function get_results_from_remote () {
for ((mem=0; mem<${nMembers}; mem++));
do
  for ((chunk=1; chunk<=${nChunks}; chunk++));
  do
    # Setup lucia and target dir
    if [ -f ${ROOTDIR}/current.lb.iteration ]; then
      ci=$(cat ${ROOTDIR}/current.lb.iteration)
      lucia_dir=${ROOTDIR}/lucia_logs_lb
      lucia_target_dir=${lucia_dir}/lucia_logs_${ci}_${mem}_${chunk}
    else
      lucia_dir=${ROOTDIR}/lucia_logs_scalability
      lucia_target_dir=${lucia_dir}/lucia_logs_${mem}_${chunk}  
    fi

    # Remove lucia target dir if it exists
    if [[ -d ${lucia_target_dir} ]]; then
      rm -rf ${lucia_target_dir}
    fi
    mkdir -p ${lucia_target_dir}
    remote_dir=${HPCROOTDIR}/${SDATE}/${MEMBERS_name[${mem}]}/runtime/log/$(printf '%03d' ${chunk})/
    rsync -avz ${HPCUSER}@${HPCHOST}:${remote_dir} ${lucia_target_dir}
  done
done
}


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

  for run_logdir in ${lucia_dir}/*; do
    #check if there are Lucia logs present
    if ls ${run_logdir}/lucia.??.?????? > /dev/null 2>&1
    then
      cd ${run_logdir}
      lucia_log=lucia_logs.out
      #cp ${PROJDIR}/sources/sources/oasis3-mct/util/lucia/lucia_lite.py .
      cp ${ROOTDIR}/auto_lb_workflow/lucia-alternative/EC-Earth_integration/lucia_lite.py .
      method="average"
      ignore_init_ts=30
      ignore_end_ts=30
      num_ts_print=128
      args=" ${method} ${ignore_init_ts} ${ignore_end_ts} ${num_ts_print}"
      echo "Starting lucia_lite analysis"
      python lucia_lite.py ${args} > ${lucia_log}
      cd ${ROOTDIR}
    fi
  done
}

# Get info from expedf.conf file
# Get starting date
str=$(sed -n -e 's/^DATELIST* //p' conf/expdef_${EXPID}.conf)
# Remove spaces and '=' sign
SDATE=$(echo ${str#*=} | xargs)
# Get member names (fc0 or fc00)
str=$(sed -n -e 's/^MEMBERS* //p' conf/expdef_${EXPID}.conf)
MEMBERS_name=( $(echo ${str#*=} | xargs) )

get_results_from_remote

module purge
module add earthdiagnostics/3.3.0-foss-2015a-Python-3.7.3

LUCIA=-3
post_process_logs
