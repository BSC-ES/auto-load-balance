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
}


if [ $# -ne 2  ]
then
    Help
    exit 1
elif [ "$1" == "-h" ]
then
    Help
    exit 1
fi

if [ $# -eq 2 ]
then
    EXPID=$1
    source $2
fi

rootdir=/esarchive/autosubmit/${EXPID}
target_jobs_file=${rootdir}/conf/jobs_${EXPID}.conf

# Get XIOS processes defined in proj.conf
str=$(sed -n -e 's/^XIO_NUMPROC=*//p' conf/proj_${EXPID}.conf)
xio_nprocs=$(echo ${str#*=} | xargs)
rnf_nprocs=1

num_nproc_configurations=${#ATMIFS_nprocs[@]}  # Number of nporoc configurations

# Get all the jobs prior to the SIM. As they will have to be executed before the scalability analysis can start
jobs_str="$(sed '/SIM/Q' ${target_jobs_file})"

# Variable to store the dependencies for the scalability job
scalability_dependencies=""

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

  declare ocean_np=oceanx_nprocs[${i}]
  declare atmos_np=ATMIFS_nprocs[${i}]

  # Create the SIM job
  sim_job=$(cat << EOF
[SIM_${i}]
FILE = sources/runtime/autosubmit/ece-esm.sh
DEPENDENCIES = ${SIM_dependencies}
RUNNING = chunk
WALLCLOCK = 00:30
PROCESSORS = ${xio_nprocs}:${!ocean_np}:${!atmos_np}:${rnf_nprocs}
TASKS = 1:36:36:1
THREADS = 1
CHECK = on_submission
#QUEUE = debug
CUSTOM_DIRECTIVES = [ "#PBS -v MY_IFS_NPROC=${!atmos_np},MY_NEM_NPROC=${!ocean_np}" ]
EXCLUDED_MEMBERS = ${excluded_members}
EOF
);

  # Create the POST job
  post_job=$(cat << EOF
[POST_LUCIA_${i}]
FILE = templates/post_lucia.tmpl.sh
#PLATFORM = marenostrum4
DEPENDENCIES = SIM_${i}
RUNNING = member
WALLCLOCK = 00:05
#QUEUE = debug
CHECK = true
EXCLUDED_MEMBERS = ${excluded_members}
EOF
);

  scalability_dependencies="${scalability_dependencies} POST_LUCIA_${i}"
  jobs_str="${jobs_str}"$'\n\n'"${sim_job}"$'\n\n'"${post_job}"

done  # Resource configurations (members)

scalability_job=$(cat << EOF
[SCALABILTY]
FILE = templates/scalability.tmpl.sh
DEPENDENCIES = ${scalability_dependencies}
RUNNING = once
SYNCHRONIZE = member
PROCESSORS = 1
PLATFORM = LOCAL
EOF
);

jobs_str="${jobs_str}"$'\n\n'"${scalability_job}"

echo "${jobs_str}" > ${target_jobs_file}

exit 0
