#!/bin/bash

set -xuve

#
# Architecture
#

EXPID=%EXPID%
SDATE=%SDATE%
CURRENT_ROOTDIR=%CURRENT_ROOTDIR%
HPCUSER=%HPCUSER%
DT_USER=%DT_USER%
DT_HOST=%DT_HOST%

nChunks=%NUMCHUNKS%
nMembers=%NUMMEMBERS%

DT_EXP_DIR=/gpfs/scratch/bsc32/${DT_USER}/${EXPID}


#####################################################################################################################
# Globals:
#   None
# Arguments:
#   None
# Returns:
#   None
# Purpose: Get results from HPC arch and store them in the workstation
#####################################################################################################################

function send_results_from_hpc2020_to_bsc_dt01 () {
for ((mem=0; mem<${nMembers}; mem++));
do
  for ((chunk=1; chunk<=${nChunks}; chunk++));
  do
    src_dir=${CURRENT_ROOTDIR}/${SDATE}/$(printf 'fc%02d' ${mem})/runtime/log/$(printf '%03d' ${chunk})/
    dst_dir=${DT_EXP_DIR}/${SDATE}/$(printf 'fc%02d' ${mem})/runtime/log/$(printf '%03d' ${chunk})/
    # Remove lucia target dir only if it exists on remote and create a new one
    ssh ${DT_USER}@${DT_HOST} "if [ -d ${dst_dir} ]; then rm -rf ${dst_dir}; fi; mkdir -p ${dst_dir}"

    # Transfer files
    rsync -avz ${src_dir} ${DT_USER}@${DT_HOST}:${dst_dir}
  done
done
}

send_results_from_hpc2020_to_bsc_dt01
