#!/usr/bin/env bash
set -euo pipefail

EXP_ROOTDIR="${EXP_ROOTDIR:-%CURRENT_ROOTDIR%}"
CURRENT_PLATFORM="$(echo "${HPCARCH:-%DEFAULT.HPCARCH%}" | tr [:upper:] [:lower:])"
PLATFORM_COMPILERS="${PLATFORM_COMPILERS:-%EXPERIMENT.PLATFORM_COMPILERS%}"
SOURCES_BRANCH="${SOURCES_BRANCH:-%GIT.SOURCES_BRANCH%}"
EXPID="${EXPID:-%DEFAULT.EXPID%}"
SE_PARAMETERS="${SE_PARAMETERS:-%SCRIPTENGINE.OPTIONS%}"
SE_ENV_VERSION="${SE_ENV_VERSION:-%SCRIPTENGINE.SE_ENV_VERSION%}"

# Match the upstream remote-setup template: the ScriptEngine conda
# environment is selected from the EC-Earth branch and MPI implementation.
if [[ -z "${SE_ENV_VERSION}" || "${SE_ENV_VERSION}" == "%SCRIPTENGINE.SE_ENV_VERSION%" ]]; then
    SE_ENV_VERSION="${SOURCES_BRANCH}_${PLATFORM_COMPILERS#*+}"
fi
TASKTYPE="${TASKTYPE:-%TASKTYPE%}"
STARTDATE="${STARTDATE:-%SDATE%}"
CHUNKSIZEUNIT="${CHUNKSIZEUNIT:-%EXPERIMENT.CHUNKSIZEUNIT%}"
CHUNKSIZE="${CHUNKSIZE:-%EXPERIMENT.CHUNKSIZE%}"
NUMCHUNKS="${NUMCHUNKS:-%EXPERIMENT.NUMCHUNKS%}"
MEMBER="${MEMBER:-%MEMBER%}"
HPCROOTDIR="${HPCROOTDIR:-%HPCROOTDIR%}"
AUTOLB_GROUPS="%AUTOLB_GROUPS%"

if [[ -z "${AUTOLB_GROUPS}" ]]; then
    dynamic_groups="${EXP_ROOTDIR}/auto_lb/packings/${TASKTYPE}.sh"
    if [[ ! -r "${dynamic_groups}" ]]; then
        echo "AutoLB packing was not materialized for ${TASKTYPE}" >&2
        exit 1
    fi
    source "${dynamic_groups}"
fi

create_config() {
    local startdate=$1 member=$2 tasktype=$3 chunksize=$4 chunksizeunit=$5 nchunks=$6
    local frequency enddate saveic_start
    case "${chunksizeunit}" in
        month) frequency=MONTHLY ;;
        day) frequency=DAILY ;;
        year) frequency=YEARLY ;;
        *) echo "Unsupported chunk unit: ${chunksizeunit}" >&2; return 2 ;;
    esac
    enddate=$(date -u -d "${startdate} + $(( nchunks * chunksize )) ${chunksizeunit}" +%Y%m%d)
    saveic_start="${startdate:0:4}-${startdate:4:2}-${startdate:6:2} 00:00:00"
    # ScriptEngine resets stocklist_ts to null before rendering NEMO, even when
    # SaveIC is disabled. A start-only schedule yields its valid zero-filled list
    # without producing an IC during this leg.
    printf '%b\n' "- base.context:\n    experiment:\n      base_dir: '\173\173se.cli.cwd\175\175/../..'\n      run_dir: '\173\173scratch\175\175/${startdate}/${member}/runtime_${tasktype}'\n      schedule:\n        all: !rrule >\n          DTSTART:${startdate}\n          RRULE:FREQ=${frequency};UNTIL=${enddate};INTERVAL=${chunksize}\n        nlegs: 1\n      saveic:\n        activate: true\n        schedule:\n          - ${saveic_start}\n    job:\n      cores_per_task:\n        oifs: %AUTOLB_OIFS_THREADS%\n        nemo: 1\n        xios: 1\n        rnfm: 1\n        lpjg: 1\n      oifs:\n        omp_num_threads: %AUTOLB_OIFS_THREADS%\n        omp_stacksize: \"64M\"\n      groups: ${AUTOLB_GROUPS}"
}

cd "${EXP_ROOTDIR}"
. "${CURRENT_PLATFORM}_environment.sh"
configure_environment
source "./LOG_${EXPID}/utils_SYNCHRONIZE"
cd ecearth4/scripts/runtime

# Reset prior SIM-local edits, then keep the taskset wrapper in this SIM's
# rundir. slurm-wrapper-taskset remains the sole geometry mechanism.
git -C ../.. checkout -- scripts/runtime/templates/slurm/wrapper-hostfile.j2 scripts/runtime/templates/slurm/wrapper-taskset.sh.j2
sed -i 's|dst: taskset.sh|dst: "{{experiment.run_dir}}/taskset.sh"|' scriptlib/setup-slurm-wrapper-taskset.yml

# ScriptEngine's base.command loses stdout from scontrol on MN5. Materialize
# the allocated hostnames in the setup context before ScriptEngine starts.
python - "${SLURM_JOB_NODELIST:?SLURM_JOB_NODELIST is required}" <<'PYHOSTS'
import json
import re
import subprocess
import sys
from pathlib import Path

hosts = subprocess.check_output(
    ["scontrol", "show", "hostnames", sys.argv[1]], text=True
).split()
if not hosts:
    raise SystemExit("scontrol returned no allocated hosts")
p = Path("scriptlib/setup-slurm-wrapper-taskset.yml")
s = p.read_text()
s, count = re.subn(
    r"- base\.command:\n    name: scontrol\n    args:.*\n    stdout: slurm_hostnames|- base\.context:\n    slurm_hostnames:.*",
    "- base.context:\n    slurm_hostnames: " + json.dumps(hosts),
    s,
    count=1,
)
if count != 1:
    raise SystemExit("could not replace ScriptEngine host discovery")
p.write_text(s)
PYHOSTS

config="${EXPID}_${STARTDATE}_${MEMBER}_${TASKTYPE}_SIM.yml"
base_config="${EXPID}_${STARTDATE}_${MEMBER}_${TASKTYPE}_base_SIM.yml"
python - "${EXPID}_experiment_SIM.yml" "${base_config}" <<'PYBASE'
import sys
from pathlib import Path

lines = Path(sys.argv[1]).read_text().splitlines(keepends=True)
out = []
i = 0
while i < len(lines):
    if lines[i] == "      groups:\n":
        i += 1
        while i < len(lines) and lines[i].startswith("      - "):
            i += 1
        continue
    out.append(lines[i])
    i += 1
Path(sys.argv[2]).write_text("".join(out))
PYBASE
create_config "${STARTDATE}" "${MEMBER}" "${TASKTYPE}" "${CHUNKSIZE}" "${CHUNKSIZEUNIT}" "${NUMCHUNKS}" > "${config}"
accounting_dir="${HPCROOTDIR}/${STARTDATE}/${MEMBER}/runtime_${TASKTYPE}"
record_simulation_status() {
    local simulation_exit=$?
    local autosubmit_exit=${simulation_exit}
    set +e
    mkdir -p "${accounting_dir}"
    printf 'job_id=%s\n' "${SLURM_JOB_ID:-}" > "${accounting_dir}/autolb-slurm-accounting"
    printf 'exit_code=%s\n' "${simulation_exit}" > "${accounting_dir}/autolb-simulation-status"
    # A single failed scalability point is recorded and intentionally omitted
    # from fitting; balancing candidates and all other failures remain strict.
    if (( simulation_exit != 0 )) && [[ "${TASKTYPE}" =~ ^SIM_SCALABILITY_[0-9]+$ ]]; then
        echo "AutoLB records failed scalability task ${TASKTYPE}; post-processing will skip it." >&2
        autosubmit_exit=0
    fi
    # Keep Autosubmit's own EXIT handler active so it writes the COMPLETED or
    # FAILED marker used by its scheduler monitor. The accounting file above
    # still preserves the real ScriptEngine exit code for AutoLB post-processing.
    if declare -F as_exit_handler >/dev/null 2>&1; then
        AS_EXIT_CODE=${autosubmit_exit}
        as_exit_handler
    else
        trap - EXIT
        exit "${autosubmit_exit}"
    fi
}
# Capture setup and ScriptEngine failures alike, before Autosubmit evaluates
# the task status.
trap record_simulation_status EXIT

# Autosubmit adds a tailer that can mask a backgrounded ScriptEngine failure
# with a later successful wait. Preserve the actual ScriptEngine status first.
simulation_status=0
se ${SE_PARAMETERS} "${base_config}" \
    "${EXPID}_${STARTDATE}_${MEMBER}_config_SIM.yml" \
    "../platforms/${CURRENT_PLATFORM}-${PLATFORM_COMPILERS}.yml" "${config}" scriptlib/main.yml || simulation_status=$?
exit "${simulation_status}"
