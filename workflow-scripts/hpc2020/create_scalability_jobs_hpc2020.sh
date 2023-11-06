#!/bin/bash

Help() {
   # Display Help
   echo "Create the jobs for the scalability tests"
   echo
   echo "Syntax: ./create_scalability_jobs expid nproc_configurations.txt"
   echo "  -h    Print this Help."
   echo
   echo "The nproc configurations should be in a file that looks like this:
    ATMIFS_nprocs=( 48 144 240 528 624 720 816 912 1008 )
    oceanx_nprocs=( 48  96 144 192 229 285 331 385  480 )"

    exit 1
}

proceed()
{
    echo "This will overwrite $target_jobs_file!!. Make a backup of this file if necessary."
    echo "Do you want to proceed? (y/n)"
    read -r response
    if [[ ! "$response" =~ ^([yY][eE][sS]|[yY])$ ]]
    then
        exit 1
    fi
}

if [ $# -ne 2  ]
then
    Help
elif [ "$1" == "-h" ]
then
    Help
fi

if [ $# -eq 2 ]
then
    EXPID=$1
    source $2
fi

proceed

rootdir=/esarchive/autosubmit/${EXPID}
target_jobs_file=${rootdir}/conf/jobs_${EXPID}.conf

# Get XIOS processes defined in proj.conf
str=$(sed -n -e 's/^XIO_NUMPROC=*//p' conf/proj_${EXPID}.conf)
xio_nprocs=$(echo ${str#*=} | xargs)
rnf_nprocs=1

num_nproc_configurations=${#ATMIFS_nprocs[@]}  # Number of nporoc configurations
echo "Number of nproc configurations: ${num_nproc_configurations}. Remember to add as many members in the expdef.conf file"
# Get all the jobs prior to the SIM. As they will have to be executed before the scalability analysis can start
jobs_str="$(sed '/SIM/Q' ${target_jobs_file})"

# Variable to store the dependencies for the scalability job
post_lucia_dependencies=""

# Main loop. Set the jobs for each on of the configurations defined in nproc_configurations.txt file
for ((i=0; i<${num_nproc_configurations}; i++));
do
  # Find the excluded members
  tmp=""
  for ((j=0; j<${num_nproc_configurations}; j++));
  do
      if [ $j != $i ]; then
           tmp="${tmp}${j},";
      fi
  done;
  excluded_members=${tmp::-1}

  SIM_dependencies="INI SIM_${i}-1"

  # Create the SIM job
  sim_job=$(cat << EOF
[SIM_${i}]
FILE = sources/runtime/autosubmit/ece-esm.sh
EXECUTABLE = /bin/bash -l
DEPENDENCIES = ${SIM_dependencies}
RUNNING = chunk
WALLCLOCK = 01:00
PROCESSORS = total_nprocs_${i}
THREADS = 1
QUEUE = np
EC_QUEUE = hpc
CHECK = on_submission
CUSTOM_DIRECTIVES = [ "#SBATCH --export=ALL,MY_IFS_NPROC=ATMIFS_nprocs_${i},MY_NEM_NPROC=oceanx_nprocs_${i}" ]
EXCLUDED_MEMBERS = ${excluded_members}
EOF
);

  post_lucia_dependencies="${post_lucia_dependencies} SIM_${i}"
  jobs_str="${jobs_str}"$'\n\n'"${sim_job}"

done  # Resource configurations (members)

  # Create the TRANSFER job
  transfer_job=$(cat << EOF
[TRANSFER_LUCIA]
FILE = ${rootdir}/auto_lb_workflow/AS_jobs/hpc2020/get_lucia_jobs_hpc2020.sh
DEPENDENCIES = ${post_lucia_dependencies}
RUNNING = date
SYNCHRONIZE = member
WALLCLOCK = 00:30
EC_QUEUE = ecs
QUEUE = ef
EOF
);

  # Create the POST job
  post_job=$(cat << EOF
[POST_LUCIA]
FILE = ${rootdir}/auto_lb_workflow/AS_jobs/hpc2020/post_lucia_hpc2020.tmpl.sh
DEPENDENCIES = TRANSFER_LUCIA
RUNNING = date
SYNCHRONIZE = member
PROCESSORS = 1
PLATFORM = LOCAL
EOF
);

  scalability_job=$(cat << EOF
[SCALABILTY]
FILE = ${rootdir}/auto_lb_workflow/AS_jobs/hpc2020/scalability.tmpl.sh
DEPENDENCIES = POST_LUCIA
RUNNING = once
SYNCHRONIZE = member
PROCESSORS = 1
PLATFORM = LOCAL
EOF
);

jobs_str="${jobs_str}"$'\n\n'"${transfer_job}"$'\n\n'"${post_job}"$'\n\n'"${scalability_job}"

echo "${jobs_str}" > ${target_jobs_file}

# Substitute nproc configs in jobs.conf file
for ((i=0; i<${num_nproc_configurations}; i++));
do
  # Set nprocs for each component
  sed -i "s/\bATMIFS_nprocs_${i}\b/${ATMIFS_nprocs[${i}]}/g" ${target_jobs_file}
  sed -i "s/\boceanx_nprocs_${i}\b/${oceanx_nprocs[${i}]}/g" ${target_jobs_file}

  # Set nprocs to allocate for the run
  total_nprocs=$(( ${ATMIFS_nprocs[$i]} + ${oceanx_nprocs[$i]} + ${xio_nprocs} + ${rnf_nprocs} ))
  sed -i "s/\btotal_nprocs_${i}\b/${total_nprocs}/g" ${target_jobs_file}

  # Set the number of nodes needed for the run
  total_nnodes=$(( (${total_nprocs} + 128 - 1) / 128 ))
  sed -i "s/\btotal_nnodes_${i}\b/${total_nnodes}/g" ${target_jobs_file}
done

exit 0
