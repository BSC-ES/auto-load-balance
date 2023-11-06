#!/bin/bash

function Help()
{
   # Display Help
   echo "Create the jobs for the load_balance workflow."
   echo
   echo "Syntax: ./create_lb_jobs.sh a4e0 nproc_config_0"
   echo "  -h    Print this Help."
   echo
   echo "You have to provide the starting nproc candidates (from auto-lb script). Which should look like this: cat nproc_config_0
    ATMIFS_nprocs=( 528 528 480 480 480 )
    oceanx_nprocs=( 192 187 192 240 187 )"
}

function proceed()
{
  echo "This will overwrite your EXPID/jobs.conf file!!. Make a backup of this file if necessary."
  echo "Do you want to proceed? (y/n)"
  read -r response
  if [[ ! "$response" =~ ^([yY][eE][sS]|[yY])$ ]]
  then
    echo "Aborting..."
    exit 1
  fi
}

# If no input provided or first argument is -h or first argument has not 4 characters, print help and exit
function get_user_input()
{
  if [[ $# -ne 2 ]] || [[ ${#1} -ne 4 ]] || [[ "$1" == "-h" ]]
  then
    Help
    exit 1   
  elif [ $# -eq 2 ]
  then
    proceed
    EXPID=$1
    source $2
  fi
}

# Get user input and ask if proceed
get_user_input $1 $2

# Set rootdir and target_jobs_file
rootdir=/esarchive/autosubmit/${EXPID}
cd ${rootdir}
target_jobs_file=${rootdir}/conf/jobs_${EXPID}.conf


# Set the current lb iteration to 0. Write into a local file
ci=0
echo $ci > current.lb.iteration

num_lb_iterations=12   # TODO: This should be a big number and the workflow should stop automatically once teh best soluction has been found
num_nproc_configurations=${#ATMIFS_nprocs_0[@]}  # Number of independent nporoc configurations to tests at each iteration

# Get the number of processes available per node
processes_per_node=128

# Get XIOS processes defined in proj.conf
str=$(sed -n -e 's/^XIO_NUMPROC=*//p' conf/proj_${EXPID}.conf)
xio_nprocs=$(echo ${str#*=} | xargs)
rnf_nprocs=1

jobs_str="$(sed '/SIM/Q' ${target_jobs_file})"

for ((it=0; it<${num_lb_iterations}; it++));
do 
  post_lucia_dependencies=""
  for ((i=0; i<${num_nproc_configurations}; i++));
  do  
    # Find the excluded members
    tmp=""
    for ((j=0; j<${num_nproc_configurations}; j++));
    do 
      if [ $j != $i ]; then 
        tmp="${tmp}${j},"
      fi
    done
    if [ ! -z "${tmp}" ]; then
      excluded_members=${tmp::-1}
    else
      excluded_members=""
    fi
    if [ ${it} -eq 0 ]; then
      SIM_dependencies="INI SIM_${it}_${i}-1"
    elif [ ${it} -gt 0  ]; then
      SIM_dependencies="INI SIM_${it}_${i}-1 LOAD_BALANCE_$((${it}-1))"
    fi 

    # Create the SIM job
    sim_job=$(cat << EOF
[SIM_${it}_${i}]
FILE = sources/runtime/autosubmit/ece-esm.sh
EXECUTABLE = /bin/bash -l
DEPENDENCIES = ${SIM_dependencies}
RUNNING = chunk
WALLCLOCK = 02:00
PROCESSORS = total_nproc_${it}_${i}
THREADS = 1
QUEUE = np
EC_QUEUE = hpc
CHECK = on_submission
CUSTOM_DIRECTIVES = [ "#SBATCH --export=ALL,MY_IFS_NPROC=ATMIFS_nprocs_${it}_${i},MY_NEM_NPROC=oceanx_nprocs_${it}_${i}" ] 
EXCLUDED_MEMBERS = ${excluded_members}
EOF
);

    jobs_str="${jobs_str}"$'\n\n'"${sim_job}"
     
    post_lucia_dependencies="${post_lucia_dependencies} SIM_${it}_${i}"

  done  # Resource configurations (members)


  # Create the TRANSFER job
  transfer_job=$(cat << EOF
[TRANSFER_LUCIA_${it}]
FILE = ${rootdir}/auto_lb_workflow/AS_jobs/hpc2020/get_lucia_jobs_hpc2020.sh
DEPENDENCIES = ${post_lucia_dependencies}
RUNNING = date
SYNCHRONIZE = member
WALLCLOCK = 00:30
QUEUE = ef
EC_QUEUE = ecs
EOF
);

  # Create the POST job
  post_job=$(cat << EOF
[POST_LUCIA_${it}]
FILE = ${rootdir}/auto_lb_workflow/AS_jobs/hpc2020/post_lucia_hpc2020.tmpl.sh
DEPENDENCIES = TRANSFER_LUCIA_${it}
RUNNING = date
SYNCHRONIZE = member
PROCESSORS = 1
PLATFORM = LOCAL
EOF
);


  lb_job=$(cat << EOF
[LOAD_BALANCE_${it}]
FILE = ${rootdir}/auto_lb_workflow/AS_jobs/hpc2020/load_balance_hpc2020.tmpl.sh
DEPENDENCIES = POST_LUCIA_${it}
RUNNING = date
SYNCHRONIZE = member
PROCESSORS = 1
PLATFORM = LOCAL
EOF
);

  jobs_str="${jobs_str}"$'\n\n'"${transfer_job}"$'\n\n'"${post_job}"$'\n\n'"${lb_job}"

done  # LB iterations

echo "${jobs_str}" > ${target_jobs_file}

# Substitute nproc configs in jobs.conf file
for ((i=0; i<${num_nproc_configurations}; i++));
do
    # Set nprocs for each component
    sed -i "s/ATMIFS_nprocs_${ci}_${i}/${ATMIFS_nprocs_0[$i]}/g" ${target_jobs_file}
    sed -i "s/oceanx_nprocs_${ci}_${i}/${oceanx_nprocs_0[$i]}/g" ${target_jobs_file}

    # Set nprocs to allocate for the run
    total_nproc=$(( ${ATMIFS_nprocs_0[$i]} + ${oceanx_nprocs_0[$i]} + ${xio_nprocs} + ${rnf_nprocs} ))
    # Calculate the minimum number of nodes to allocate
    total_nnodes=$(( (total_nproc + processes_per_node - 1) / processes_per_node ))
    # Substitute the total number of nodes and nprocs in the SIM jobs
    sed -i "s/total_nproc_${ci}_${i}/${total_nproc}/g" ${target_jobs_file}
    sed -i "s/total_nnodes_${ci}_${i}/${total_nnodes}/g" ${target_jobs_file}
done

echo "Jobs created in ${target_jobs_file} successfully."
exit 0
