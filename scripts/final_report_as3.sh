#!/usr/bin/env bash
set -euo pipefail

ROOTDIR=%CURRENT_ROOTDIR%
AUTOLB_ACTION=report
AUTOLB_CASE=ece3-as3
AUTOLB_PROFILE=ecearth3-as3
AUTOLB_CONFIG_DIR=as3
source "${ROOTDIR}/auto_lb_workflow/scripts/autosubmit_job.sh"
