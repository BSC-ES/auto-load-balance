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
EXPID=%EXPID%

# Globals
AUTOLBWORKFLOWDIR="${ROOTDIR}/auto_lb_workflow"
AUTOLBDATADIR="${ROOTDIR}/auto_lb_data"

# Post-process lucia logs if they exist, later CLEAN will transfer it to intermediate storage or esarchive
function post_process_logs() {
    if [ ${LUCIA} != -3 ]; then
        echo "Lucia variable is ${LUCIA}. And should be -3 to run lucia-lite.py for the scalability metrics. Check the you proj.conf."
        exit 1
    
    fi

    local member_n
    member_n=$(convert_to_int $MEMBER)

    # Case: Load-Balance
    if [ -f ${AUTOLBDATADIR}/current_iteration.yml ]; then
        logs_dir=${AUTOLBDATADIR}/logs/load_balance
        for ((chunk=1; chunk<=nChunks; chunk++)); do
            ci=$(grep 'ci:' "${AUTOLBDATADIR}/current_iteration.yml" | awk '{print $2}')
            echo "ci"
            echo "$ci"
            lucia_target_dir=${logs_dir}/lucia_logs_${ci}_${member_n}_${chunk}
            ear_target_dir=${logs_dir}/ear_logs_${ci}_${member_n}_${chunk}

            # Remove lucia target dir if it exists
            if [[ -d ${lucia_target_dir} ]]; then
                rm --recursive --force "${lucia_target_dir}"
            fi

            post_process_lucia_lite_logs "${lucia_target_dir}" "${chunk}" "${member_n}"
            # post_process_ear_logs "${ear_target_dir}" "${chunk}" "${member_n}"
        
        done

        # Post-process TALP (all chunks are contained in the same csv)
        talp_target_dir=${logs_dir}/talp_logs_${member_n}
        post_process_talp_logs "${talp_target_dir}""${member_n}"

    # Case: Scalability
    else
        logs_dir=${AUTOLBDATADIR}/logs/scalability
        for ((chunk=1; chunk<=nChunks; chunk++)); do
            lucia_target_dir=${logs_dir}/lucia_logs_${member_n}_${chunk}
            ear_target_dir=${logs_dir}/ear_logs_${member_n}_${chunk}

            # Remove lucia target dir if it exists
            if [[ -d ${lucia_target_dir} ]]; then
                rm --recursive --force "${lucia_target_dir}"
            fi

            # Post-process Lucia and EAR
            post_process_lucia_lite_logs "${lucia_target_dir}" "${chunk}" "${member_n}"
            # post_process_ear_logs "${ear_target_dir}" "${chunk}" "${member_n}"
        
        done

        # Post-process TALP (all chunks are contained in the same csv)
        # talp_target_dir=${logs_dir}/talp_logs_${member_n}
        # post_process_talp_logs "${talp_target_dir}""${member_n}"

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

# Run the lucia lite script to get the performance metrics from scratch (remote) and fetch results
function post_process_lucia_lite_logs() {
    # Get the lucia_target_dir from the argument
    lucia_target_dir=$1
    chunk=$2
    member_n=$3

    mkdir --parents "${lucia_target_dir}"
    remote_dir=${HPCROOTDIR}/${SDATE}/$(printf 'fc%02d' "${member_n}")/runtime/log/$(printf '%03d' ${chunk})/
    rsync --archive --verbose --compress ${HPCUSER}@${HPCHOST}:"${remote_dir}" "${lucia_target_dir}"
    
    toy_model=$(grep -Po '(?<=toy_model: )\w+' "${AUTOLBWORKFLOWDIR}/config.yml")
    if [ "$toy_model" == "true" ]; then
        inidata_target_dir=$lucia_target_dir/../inidata_${member_n}
        mkdir --parents "${inidata_target_dir}"
        remote_dir_inidata=${HPCROOTDIR}/${SDATE}/$(printf 'fc%02d' "${member_n}")/inidata/
        rsync --archive --verbose --compress ${HPCUSER}@${HPCHOST}:"${remote_dir_inidata}/COMP*_toy_model.yaml" "${inidata_target_dir}"
    fi
    
    #check if there are Lucia logs present (either timeline_*.nc or lucia.??.000000)
    if ls "${lucia_target_dir}"/timeline_*.nc > /dev/null 2>&1 || ls "${lucia_target_dir}"/lucia.??.?????? > /dev/null 2>&1; then
        cd "${lucia_target_dir}"
        lucia_script_file=${ROOTDIR}/auto_lb_workflow/lucia-alternative/lucia_lite_v2.py
        lucia_log=${lucia_target_dir}/lucia_logs.out
        data_path=${lucia_target_dir}
        method="average"
        ignore_init_ts=5 # Only for Toy Model
        ignore_end_ts=5 # Only for Toy Model
        num_ts_print=16 # Only for Toy Model
        # ignore_init_ts=30
        # ignore_end_ts=30
        # num_ts_print=128
        components_to_ignore="RNFMAP"
        # If in Toy Model, create dimension 'toy_nprocs' so that Lucia uses processes defined in YAML instead of reals
        if [ "$toy_model" == "true" ]; then
            # Check if there are any matching files
            shopt -s nullglob
            component_files=("$inidata_target_dir"/COMP*_toy_model.yaml)
            shopt -u nullglob
            # Loop through each matching file and print its name
            if [ ${#component_files[@]} -gt 0 ]; then
                for component_file in "${component_files[@]}"; do
                    component_nproc=$(grep -Po '(?<=model_nproc: ).*' "${component_file}")
                    component_name=$(grep -Po '(?<=model_name: ).*' "${component_file}")
                    timeline_file=${lucia_target_dir}/timeline_${component_name}.nc
                    echo "Injecting $component_nproc procs from $component_file into Toy Model $component_name on $timeline_file"
                    ncap2 -O -s "defdim(\"toy_nprocs\", $component_nproc)" "$timeline_file" "$timeline_file"
                    ncap2 -O -s 'dummy_var[$toy_nprocs]=0' "$timeline_file" "$timeline_file"
                done
            fi
        fi
        args=" --data_path ${data_path} ${method} ${ignore_init_ts} ${ignore_end_ts} ${num_ts_print} --components_to_ignore ${components_to_ignore} --toy_model ${toy_model}"
        echo "Starting lucia_lite analysis"
        # python ${lucia_script_file} ${args} > ${lucia_log}
        module list
        PYTHON_INTERPRETER=$(grep -Po '(?<=python_interpreter: ).*' "${AUTOLBWORKFLOWDIR}/config.yml")
        # $PYTHON_INTERPRETER ${lucia_script_file} ${args} > ${lucia_log}

        # module unload SciPy-bundle
        # module unload numpy
        # module unload matplotlib
        # chmod +x ${lucia_script_file}
        # ${lucia_script_file} ${args} > ${lucia_log}

        module purge
        module load ESMValTool
        python ${lucia_script_file} ${args} > ${lucia_log}
        
        # module load ESMValTool
        # python ${lucia_script_file} ${args} > ${lucia_log}
        # module unload ESMValTool
        
        cd ${ROOTDIR}
    else
        echo "No Lucia logs found in ${lucia_target_dir}"
        exit 1
    fi
}

# Generate and fetch EAR logs from scratch (remote)
function post_process_ear_logs() {
    ear_target_dir=$1
    chunk=$2
    member_n=$3
    mkdir --parents "${ear_target_dir}"
    # Set a start date to list all recent jobs with sacct (current date -1 month) and keep only last record (in case multiple runs have been made for the same JobName)
    start_date=$(date -d "$(date +%F) -1 month" +%F)
    # Build JobName
    job_name="${EXPID}_${SDATE}_${MEMBER}_${chunk}_SIM_${member_n}"
    # Obtain JobId from JobName
    job_id=$(ssh ${HPCUSER}@${HPCHOST} "sacct -n -X --format jobid -S ${start_date} --name ${job_name} | tail -n 1")
    # ssh ${HPCUSER}@${HPCHOST} "module load ear && eacct -j ${job_id}" > ${ear_target_dir}/ear.txt
    # Create EAR CSV on remote
    remote_dir=${HPCROOTDIR}/${SDATE}/$(printf 'fc%02d' "${member_n}")/runtime/log/$(printf '%03d' ${chunk})/
    ssh ${HPCUSER}@${HPCHOST} "module load ear && eacct -j ${job_id} -c ${remote_dir}/ear.csv"
    # Copy CSV to the experiment's archive
    rsync --archive --verbose --compress ${HPCUSER}@${HPCHOST}:"${remote_dir}/ear.csv" "${ear_target_dir}"
}

# Fetch TALP logs from scratch (remote)
function post_process_talp_logs() {
    talp_target_dir=$1
    member_n=$2
    mkdir --parents "${talp_target_dir}"
    # Copy CSV to the experiment's archive
    remote_dir=${HPCROOTDIR}/${SDATE}/$(printf 'fc%02d' "${member_n}")/runtime/
    rsync --archive --verbose --compress ${HPCUSER}@${HPCHOST}:"${remote_dir}/talp-*.csv" "${talp_target_dir}"
}

main() {
    # Load modules
    source $ROOTDIR/auto_lb_workflow/bsceshub02.env

    # Create auto_lb_data directory to contain all auto-lb generated files
    mkdir -p ${AUTOLBDATADIR}

    # Get results from remote and execute Lucia-lite
    post_process_logs
}

main "$@"

echo "POST_LUCIA done"
