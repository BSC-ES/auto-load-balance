#!/usr/bin/env bash

set -xuve

# Autosubmit environment variables
SDATE=%SDATE%
MEMBER=%MEMBER%
LUCIA=%LUCIA%
nChunks=%NUMCHUNKS%
HPCUSER=%HPCUSER%
HPCHOST=%HPCHOST%
HPCROOTDIR=%HPCROOTDIR%
ROOTDIR=%CURRENT_ROOTDIR%

# Globals
AUTOLBDATADIR="${ROOTDIR}/auto_lb_data"


# Post-process lucia logs if they exist, later CLEAN will transfer it to intermediate storage or esarchive
function post_process_logs() {
    if [ ${LUCIA} == -3 ]; then
        # post_process_lucia_lite_logs "${lucia_target_dir}"
        get_results_from_remote
    else
        echo "Lucia variable is ${LUCIA}. And should be -3 to run lucia-lite.py for the scalability metrics. Check the you proj.conf."
        exit 1
    fi
}

function convert_to_int () {
    # Converts strings such as "fc00", "fc04" to integers 0 and 4.
    local input=$1
    # Extract the numeric part from the input string
    local number
    number=$(echo "$input" | grep -o -E '[0-9]+')
    echo $((10#$number))
}

# Get results from HPC arch and store them in the archives workstation (such as bsceshub02)
function get_results_from_remote () {
    local member_n
    member_n=$(convert_to_int $MEMBER)
    for ((chunk=1; chunk<=nChunks; chunk++)); do
        # Setup lucia and target dir
        if [ -f ${AUTOLBDATADIR}/current_iteration.yml ]; then
            ci=$(grep 'ci:' "${AUTOLBDATADIR}/current_iteration.yml" | awk '{print $2}')
            echo "ci"
            echo "$ci"
            lucia_dir=${ROOTDIR}/lucia_logs_lb
            lucia_target_dir=${lucia_dir}/lucia_logs_${ci}_${member_n}_${chunk}
        else
            lucia_dir=${AUTOLBDATADIR}/lucia_logs_scalability
            lucia_target_dir=${lucia_dir}/lucia_logs_${member_n}_${chunk}
        fi

        # Remove lucia target dir if it exists
        if [[ -d ${lucia_target_dir} ]]; then
            rm --recursive --force "${lucia_target_dir}"
        fi

        mkdir --parents "${lucia_target_dir}"
        remote_dir=${HPCROOTDIR}/${SDATE}/$(printf 'fc%02d' "${member_n}")/runtime/log/$(printf '%03d' ${chunk})/
        rsync --archive --verbose --compress ${HPCUSER}@${HPCHOST}:"${remote_dir}" "${lucia_target_dir}"
        post_process_lucia_lite_logs "${lucia_target_dir}"

    done
}

# Run the lucia-lite.py script to get the performance metrics 
function post_process_lucia_lite_logs() {
    # Get the lucia_target_dir from the argument
    lucia_target_dir=$1
    #check if there are Lucia logs present (either timeline_*.nc or lucia.??.000000)
    if ls "${lucia_target_dir}"/timeline_*.nc > /dev/null 2>&1 || ls "${lucia_target_dir}"/lucia.??.?????? > /dev/null 2>&1; then
        cd "${lucia_target_dir}"
        lucia_script_file=${ROOTDIR}/auto_lb_workflow/lucia-alternative/lucia_lite_v2.py
        lucia_log=${lucia_target_dir}/lucia_logs.out
        data_path=${lucia_target_dir}
        method="average"
        ignore_init_ts=30
        ignore_end_ts=30
        num_ts_print=128
        components_to_ignore="RNFMAP"
        args=" --data_path ${data_path} ${method} ${ignore_init_ts} ${ignore_end_ts} ${num_ts_print} --components_to_ignore ${components_to_ignore}"
        echo "Starting lucia_lite analysis"
        python ${lucia_script_file} ${args} > ${lucia_log}
        cd ${ROOTDIR}
    else
        echo "No Lucia logs found in ${lucia_target_dir}"
        exit 1
    fi
}

main() {
    # Load modules
    source $ROOTDIR/auto_lb_workflow/dependencies/bsceshub02.env

    # Create auto_lb_data directory to contain all auto-lb generated files
    mkdir -p ${AUTOLBDATADIR}

    # Get results from remote and execute Lucia-lite
    post_process_logs
}

main "$@"

echo "POST_LUCIA done"
