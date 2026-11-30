#!/usr/bin/env bash
set -euo pipefail

ROOTDIR=%CURRENT_ROOTDIR%
HPCUSER=%HPCUSER%
HPCHOST=%HPCHOST%
HPCROOTDIR=%HPCROOTDIR%
TASKTYPE="${TASKTYPE:-%TASKTYPE%}"
AUTOLB_ACTION=balance
AUTOLB_CASE=ece4-as4
AUTOLB_PROFILE=ecearth4-as4
AUTOLB_CONFIG_DIR=autosubmit
source "${ROOTDIR}/auto_lb_workflow/scripts/autosubmit_job.sh"
