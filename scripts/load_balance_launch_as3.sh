#!/usr/bin/env bash
set -euo pipefail

ROOTDIR=%CURRENT_ROOTDIR%
HPCUSER=%HPCUSER%
HPCHOST=%HPCHOST%
HPCROOTDIR=%HPCROOTDIR%
TASKTYPE="${TASKTYPE:-%TASKTYPE%}"
AUTOLB_ACTION=balance
AUTOLB_CASE=ece3-as3
AUTOLB_PROFILE=ecearth3-as3
AUTOLB_CONFIG_DIR=as3
source "${ROOTDIR}/auto_lb_workflow/scripts/autosubmit_job.sh"
