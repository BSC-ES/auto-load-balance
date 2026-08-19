#!/bin/bash
set -euo pipefail

########################################################################################################################
# This job deals with the compilation of the EC-Earth4 sources in the remote platform
# For that, it runs Script Engine with the adequate configuration files provided by Autosubmit
########################################################################################################################

#
# Loading of Autosubmit variables
#
EXP_ROOTDIR="${EXP_ROOTDIR:-%CURRENT_ROOTDIR%}"
CURRENT_PLATFORM="$(echo "${HPCARCH:-%DEFAULT.HPCARCH%}" | tr '[:upper:]' '[:lower:]')"
PLATFORM_COMPILERS="${PLATFORM_COMPILERS:-%EXPERIMENT.PLATFORM_COMPILERS%}"
SOURCES_BRANCH="${SOURCES_BRANCH:-%GIT.SOURCES_BRANCH%}"
EXPID="${EXPID:-%DEFAULT.EXPID%}"
SE_PARAMETERS="${SE_PARAMETERS:-%SCRIPTENGINE.OPTIONS%}"
SE_ENV_VERSION="${SE_ENV_VERSION:-%SCRIPTENGINE.SE_ENV_VERSION%}"

# If SE_ENV_VERSION is not defined, it is enslaved to PLATFORM_COMPILERS and ECE4 branch version
if [[ -z "${SE_ENV_VERSION}" || "${SE_ENV_VERSION}" == "%SCRIPTENGINE.SE_ENV_VERSION%" ]]; then
  SE_ENV_VERSION="${SOURCES_BRANCH}_${PLATFORM_COMPILERS#*+}"
fi

#
# TEMPLATE FUNCTIONS
#

#
# MAIN
#

main() {

cd "${EXP_ROOTDIR}" || ( echo "ERROR: ${EXP_ROOTDIR} doesn't exist" && exit 1 )

# Load the platform environment file and activate the conda environment
. "${CURRENT_PLATFORM}"_environment.sh
configure_environment

# move to the proper path
cd ecearth4/scripts/build || exit 1

[[ -f "../../../LOG_${EXPID}/compilation_REMOTE_SETUP" ]] && mv -f "../../../LOG_${EXPID}/compilation_REMOTE_SETUP" "./compilation_user_settings.yml" || echo "compilation settings file not moved to LOG folder by autosubmit, check its logs for the possible error (ignore if this is a manual run)"
# run the compilation script with script engine
se ${SE_PARAMETERS} user-settings.yml compilation_user_settings.yml "../platforms/${CURRENT_PLATFORM}-${PLATFORM_COMPILERS}.yml" compile-components.yml

# ScriptEngine has historically returned zero after a failed nested build.
# Require every executable required by the abj9 C-cycle configuration.
for artifact in \
    "${EXP_ROOTDIR}/ecearth4/sources/oifs-48r1/install_gcm/bin/ifsMASTER.SP" \
    "${EXP_ROOTDIR}/ecearth4/sources/nemo-4.2/cfgs/COUPLED-TOP/BLD/bin/nemo.exe" \
    "${EXP_ROOTDIR}/ecearth4/sources/lpjg-4.1/build/guess_TL255" \
    "${EXP_ROOTDIR}/ecearth4/sources/xios-3.0/build_ecearth/bin/xios_server.exe"; do
    [[ -x "${artifact}" ]] || { echo "Missing required build artifact: ${artifact}" >&2; exit 1; }
done

}

if [ "${#EXPID}" -eq 4 ]; then
  echo "EXPID exists (variable has size 4), running the main"
  main "$@"
else
  echo "EXPID doesn't exist (variable has size different than 4), file is probably sourced for unit testing, not doing anything"
fi
