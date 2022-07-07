#!/bin/bash

Help()
{
    # Display Help
    echo "Create the jobs for the load_balance workflow."
    echo
    echo "Syntax: ./create_lb_jobs.sh expid top5_candidates.txt"
    echo "  -h    Print this Help."
    echo "The starting 5 nproc candidates (from auto_lb_prediction_script) should look like this:
    ATMIFS_nprocs=( 528 528 480 480 480 )
    oceanx_nprocs=( 192 187 192 240 187 )"
    echo ""

    exit 1
}

proceed()
{
    echo "This will overwrite ${target_jobs_file}!!. Make a backup of this file if necessary."
    echo "Do you want to proceed? (y/n)"
    read -r response
    if [[ ! "$response" =~ ^([yY][eE][sS]|[yY])$ ]]
    then
        exit 0
    fi
}


if [ $# -eq 0  ]
then
    Help
    
elif [ "$1" == "-h" ]
then
    Help

elif [ $# -eq 3 ]
then
    EXPID=$1
    source $2
fi

proceed

rootdir=/esarchive/autosubmit/${EXPID}
target_jobs_file=${rootdir}/conf/jobs_${EXPID}.conf

# Set the current lb iteration to 0. Write into a local file
ci=0
echo $ci > current.lb.iteration

num_lb_iterations=8   # TODO: This should be a big number and the workflow should stop automatically once teh best soluction has been found
num_nproc_configurations=${#ATMIFS_nprocs_0[@]}  # Number of independent nporoc configurations to tests at each iteration

# Get xio_npocs from proj.conf file
str=$(sed -n -e 's/^XIO_NUMPROC=*//p' ${rootdir}/conf/proj_${EXPID}.conf)
xio_nprocs=$(echo ${str#*=} | xargs)

jobs_str="$(sed '/SIM/Q' $2)"

for ((it=0; it<${num_lb_iterations}; it++));
do 
    lb_dependencies=""
    for ((i=0; i<${num_nproc_configurations}; i++));
    do
      # Compute the total nproc to use in this job
      #total_nproc=$(( ${ATMIFS_nprocs[$i]} + ${oceanx_nprocs[$i]} + ${xio_nprocs[$i]} + 1 ))
      total_nproc="total_nproc_${it}_${i}"
        
      # Find the excluded members
      tmp=""
      for ((j=0; j<${num_nproc_configurations}; j++));
      do 
        if [ $j != $i ]; then 
          tmp="${tmp}${j},";
        fi
      done;
      excluded_members=${tmp::-1}
      if [ ${it} -eq 0 ]; then
        SIM_dependencies="INI SIM_${it}_${i}-1"
      elif [ ${it} -gt 0  ]; then
        SIM_dependencies="INI SIM_${it}_${i}-1 LOAD_BALANCE_$((${it}-1))"
      fi 

      # Create the SIM job
      sim_job=$(cat << EOF
[SIM_${it}_${i}]
FILE = sources/runtime/autosubmit/ece-esm.sh
DEPENDENCIES = ${SIM_dependencies}
RUNNING = chunk
WALLCLOCK = 02:00
PROCESSORS = ${total_nproc}
TASKS = 48
THREADS = 1
CHECK = on_submission
QUEUE = debug
CUSTOM_DIRECTIVES = [ "#SBATCH --export=MY_IFS_NPROC=ATMIFS_nprocs_${it}_${i},MY_NEM_NPROC=oceanx_nprocs_${it}_${i}" ] 
EXCLUDED_MEMBERS = ${excluded_members}
EOF
);

      # Create the POST job
      post_job=$(cat << EOF
[POST_LUCIA_${it}_${i}]
FILE = templates/post_lucia.tmpl.sh
PLATFORM = marenostrum4
DEPENDENCIES = SIM_${it}_${i}
RUNNING = member
WALLCLOCK = 00:15
QUEUE = debug
CHECK = true
EXCLUDED_MEMBERS = ${excluded_members}
EOF
);

      lb_dependencies="${lb_dependencies} POST_LUCIA_${it}_${i}"

      jobs_str="${jobs_str}"$'\n\n'"${sim_job}"$'\n\n'"${post_job}"

    done  # Resource configurations (members)

    lb_job=$(cat << EOF
[LOAD_BALANCE_${it}]
FILE = templates/load_balance.tmpl.sh
DEPENDENCIES = ${lb_dependencies}
RUNNING = once
SYNCHRONIZE = member
PROCESSORS = 1
PLATFORM = LOCAL
EOF
);

    #echo ""
    #echo "${lb_job}"
    jobs_str="${jobs_str}"$'\n\n'"${lb_job}"

done  # LB iterations

echo "${jobs_str}" > ${target_jobs_file}

# Substitute nproc configs in jobs.conf file
for ((i=0; i<${num_nproc_configurations}; i++));
do
    # Set nprocs for each component
    sed -i "s/ATMIFS_nprocs_${ci}_${i}/${ATMIFS_nprocs_0[$i]}/g" ${target_jobs_file}
    sed -i "s/oceanx_nprocs_${ci}_${i}/${oceanx_nprocs_0[$i]}/g" ${target_jobs_file}

    # Set nprocs to allocate for the run
    total_nproc=$(( ${ATMIFS_nprocs_0[$i]} + ${oceanx_nprocs_0[$i]} + ${xio_nprocs} + 1 ))
    sed -i "s/total_nproc_${ci}_${i}/${total_nproc}/g" ${target_jobs_file}
done

exit 0
