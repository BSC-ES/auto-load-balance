#!/bin/bash

# Displays the help message
Help() {
    echo "Create the jobs for the load_balance workflow."
    echo
    echo "Syntax: ./create_lb_jobs.sh expid top5_candidates.txt"
    echo "  -h    Print this Help."
    echo "The starting 5 nproc candidates (from auto_lb_prediction_script) should look like this:
    comp1_nprocs=( 528 528 480 480 480 )
    comp2_nprocs=( 192 187 192 240 187 )"
    echo ""

    exit 1
}

# Ask if the user wants to overwrite the jobs.conf file
Proceed() {
    echo "This will overwrite ${target_jobs_file}!!. Make a backup of this file if necessary."
    echo "Do you want to proceed? (y/n)"
    read -r response
    if [[ ! "$response" =~ ^([yY][eE][sS]|[yY])$ ]]
    then
        echo "The user does not want to proceed. Exiting..."
        exit 0
    fi
}

# Check that lenght of all arrays read from the file is the same
GetArrayLen() {
    for ((component=1; component<=${num_components}; component++));
    do
        # Get the name of the array to check
        eval "arr=(\${comp${component}_nprocs[@]})"
        arr_len=${#arr[@]}

        # Check the length of the array for each component
        if [ ${component} -gt 1 ] && [ ${arr_len} -ne ${prev_arr_len} ]; then
            echo "ERROR: All arrays should have the same size"
            exit 1
        fi
        prev_arr_len=${arr_len}
    done

    # If all arrays have the same size, return the length
    echo ${arr_len}
}

# Function to check the arguments passed to the script
CheckArguments() {
    if [ $# -eq 0  ] || [ "$1" == "-h" ]; then
        Help
    elif [ $# -eq 2 ]; then
        EXPID=$1
        source $2
    fi
}

CheckArguments "$@"
#Proceed

rootdir=/esarchive/autosubmit/${EXPID}
target_jobs_file=${rootdir}/conf/jobs_${EXPID}.conf

# Set the current lb iteration to 0. Write into a local file
current_iteration=0
echo ${current_iteration} > current.lb.iteration

num_lb_iterations=3   # TODO: This should be a big number and the workflow should stop automatically once teh best soluction has been found
num_components=$(grep -o "=" $2 | wc -l)
GetArrayLen
num_nproc_configurations=$(GetArrayLen)  # Number of independent nporoc configurations to tests at each iteration
echo "Number of components: ${num_components}"
echo "Number of nproc configurations (members): ${num_nproc_configurations}"

# Get the number of processes available per node
processes_per_node=48
echo "Processes per node: ${processes_per_node}"

jobs_str="$(sed '/SIM/Q' ${target_jobs_file})"

excluded_members=()
for ((lb_iteration=0; lb_iteration<${num_lb_iterations}; lb_iteration++));
do  
    post_lucia_dependencies=""
    for ((nproc_config_iteration=0; nproc_config_iteration<${num_nproc_configurations}; nproc_config_iteration++));
    do

        # Find the excluded members by creating an array from 0 to nproc_config_iteration-1 excluding the loop index
        if [ ${num_nproc_configurations} -eq 1 ]; then
            excluded_members=()
        else
            excluded_members=($(seq 0 $((nproc_config_iteration-1))) $(seq $((nproc_config_iteration+1)) $((num_nproc_configurations-1))))
        fi

        # Create the dependencies for the SIM jobs depending on the lb_iteration
        if [ ${lb_iteration} -eq 0 ]; then
            SIM_dependencies="INI SIM_${lb_iteration}_${nproc_config_iteration}-1"
        elif [ ${lb_iteration} -gt 0  ]; then
            SIM_dependencies="INI SIM_${lb_iteration}_${nproc_config_iteration}-1 LOAD_BALANCE_$((${lb_iteration}-1))"
        fi 

      # Create the SIM job
      sim_job=$(cat << EOF
[SIM_${lb_iteration}_${nproc_config_iteration}]
FILE = sources/runtime/autosubmit/ece-esm.sh
DEPENDENCIES = ${SIM_dependencies}
RUNNING = chunk
WALLCLOCK = 00:10
#PROCESSORS = total_nproc_${lb_iteration}_${nproc_config_iteration}
#TASKS = 48
#THREADS = 1
#QUEUE = debug
PROCESSORS = 4
CHECK = on_submission
CUSTOM_DIRECTIVES = [ "#SBATCH -p interactive", "#SBATCH --export=MY_COMP1_NPROC=comp1_nprocs_${lb_iteration}_${nproc_config_iteration},MY_COMP2_NPROC=comp2_nprocs_${lb_iteration}_${nproc_config_iteration}" ] 
EXCLUDED_MEMBERS = ${excluded_members[@]}
EOF
);
        # TODO: This should be ${excluded_members[@]} but it does not work

      jobs_str="${jobs_str}"$'\n\n'"${sim_job}"
      
      post_lucia_dependencies="${post_lucia_dependencies} SIM_${lb_iteration}_${nproc_config_iteration}"

    done  # Resource configurations (members)

      # Create the POST job
      post_job=$(cat << EOF
[POST_LUCIA_${lb_iteration}]
FILE = ${rootdir}/auto_lb_workflow/AS_jobs/meluxina/post_lucia_meluxina.tmpl.sh
DEPENDENCIES = ${post_lucia_dependencies}
RUNNING = once
SYNCHRONIZE = member
PROCESSORS = 1
PLATFORM = LOCAL
EOF
);

    jobs_str="${jobs_str}"$'\n\n'"${post_job}"

    lb_job=$(cat << EOF
[LOAD_BALANCE_${lb_iteration}]
FILE = templates/load_balance.tmpl.sh
DEPENDENCIES = POST_LUCIA_${lb_iteration}
RUNNING = once
SYNCHRONIZE = member
PROCESSORS = 1
PLATFORM = LOCAL
EOF
);

    jobs_str="${jobs_str}"$'\n\n'"${lb_job}"

done  # LB iterations

# Write into the jobs.conf file
echo "${jobs_str}" > ${target_jobs_file}

# Substitute nproc configs in jobs.conf file
# Loop throuth the nproc configurations (members)
for ((nproc_config_iteration=0; nproc_config_iteration<${num_nproc_configurations}; nproc_config_iteration++));
do
    total_nprocs=0
    # Loop through the components
    for ((component=1; component<=${num_components}; component++));
    do
        # Get the name of the array to check
        prefix="comp${component}_nprocs"
        # Store the array element in an intermediate variable
        temp_array_element="${prefix}[$nproc_config_iteration]"
        current_nproc=${!temp_array_element}

        # Set nprocs for each component
        sed -i "s/${prefix}_${current_iteration}_${nproc_config_iteration}/${current_nproc}/g" ${target_jobs_file}
        # Set nprocs to allocate for the run
        total_nprocs=$((total_nprocs + ${current_nproc}))
    done
    # Set the total number of processes to allocate for the run
    sed -i "s/total_nproc_${current_iteration}_${nproc_config_iteration}/${total_nprocs}/g" ${target_jobs_file}
done

# Do not exit when running from AS, otherwise the workflow will stop and think that the job has failed
#exit 0
