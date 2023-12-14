# Need this to use dot "." separated floating points
export LC_NUMERIC="en_US.UTF-8"

nChunks=%NUMCHUNKS%
nMembers=%NUMMEMBERS%
EXPID=%EXPID%
HPCUSER=%HPCUSER%
HPCHOST=%HPCHOST%
HPCROOTDIR=%HPCROOTDIR%
ROOTDIR=%CURRENT_ROOTDIR%
XIO_NUMPROC=%XIO_NUMPROC%

SDATE=%SDATE%

cd /esarchive/autosubmit/${EXPID}

# Create array to store the members names
memberNames=()
for ((mem = 0; mem <= nMembers; mem++)); do
  memberNames+=("fc$(printf "%02d" $mem)")
done
# Create array to store the chunk names
chunkNames=()
for ((chunk = 1; chunk <= nChunks; chunk++)); do
  chunkNames+=("$(printf "%03d" $chunk)")
done

# Function to get results from remote HPC platform
# It loops over the number of members and chunks and rsync the results from the runtime directory (log files only)
get_results_from_remote () {
for ((mem=0; mem<${nMembers}; mem++));
do
  for ((chunk=1; chunk<=${nChunks}; chunk++));
  do
    lucia_target_dir=${lucia_dir}/lucia_logs_${current_iteration}_${mem}_${chunk}
    if [[ -d ${lucia_target_dir} ]]; then
      rm -rf ${lucia_target_dir}
    fi
    mkdir ${lucia_target_dir}
    remote_dir=${EXPID}/${SDATE}/${memberNames[${mem}]}/runtime/log/${chunkNames[${chunk}]}/
    rsync -avz ${HPCUSER}@${HPCHOST}:${remote_dir} ${lucia_target_dir} || {
      echo "Error: Failed to rsync from ${HPCHOST}:${remote_dir} to ${lucia_target_dir}"
      exit 1
    }
  done
done
}

# Function to get performance metrics from the results
# Does the average over the number of chunks by reading the table.csv files
get_performance_metrics () {
  acc_c1_sypd=0
  acc_c1_chsy=0
  acc_c1_cpl_cost=0
  acc_c2_sypd=0
  acc_c2_chsy=0
  acc_c2_cpl_cost=0
  acc_cpl_sypd=0
  acc_cpl_chsy=0
  acc_cpl_cpl_cost=0

  for (( chunk=1; chunk<=${nChunks}; chunk++ )); do
    table_file="${lucia_dir}/lucia_logs_${current_iteration}_${mem}_${chunk}/lucia_lite_results/table.csv"
    # Get row from CSV file TODO: Select the line to read from (table.csv)
    l1=$(sed '2q;d' ${table_file})
    l2=$(sed '3q;d' ${table_file})
    l3=$(sed '5q;d' ${table_file})
  
    # Get column values from each row
    IFS=',' read -r c1_name c1_nproc c1_number_ts c1_exec_time c1_waiting_time c1_interpo_time c1_SYPD c1_CHSY c1_cpl_cost <<< "$l1"
    IFS=',' read -r c2_name c2_nproc c2_number_ts c2_exec_time c2_waiting_time c2_interpo_time c2_SYPD c2_CHSY c2_cpl_cost <<< "$l2"
    IFS=',' read -r cpl_name cpl_nproc cpl_number_ts cpl_exec_time cpl_waiting_time cpl_interpo_time cpl_SYPD cpl_CHSY cpl_cpl_cost <<< "$l3"

    # Accumulative variables to store the SYPD, CHSY and cpl_cost (partial coupling cost) for each component
    acc_c1_sypd=$(echo "${acc_c1_sypd} + ${c1_SYPD}" | bc -l )
    acc_c1_chsy=$(echo "${acc_c1_chsy} + ${c1_CHSY}" | bc -l )
    acc_c1_cpl_cost=$(echo "${acc_c1_cpl_cost} + ${c1_cpl_cost}" | bc -l )
    acc_c2_sypd=$(echo "${acc_c2_sypd} + ${c2_SYPD}" | bc -l )
    acc_c2_chsy=$(echo "${acc_c2_chsy} + ${c2_CHSY}" | bc -l )
    acc_c2_cpl_cost=$(echo "${acc_c2_cpl_cost} + ${c2_cpl_cost}" | bc -l )
    acc_cpl_sypd=$(echo "${acc_cpl_sypd} + ${cpl_SYPD}" | bc -l )
    acc_cpl_chsy=$(echo "${acc_cpl_chsy} + ${cpl_CHSY}" | bc -l )
    acc_cpl_cpl_cost=$(echo "${acc_cpl_cpl_cost} + ${cpl_cpl_cost}" | bc -l )

  done

  # Compute the average of the Chunks
  c1_SYPD=$(echo "${acc_c1_sypd} / ${nChunks}" | bc -l )
  c1_CHSY=$(echo "${acc_c1_chsy} / ${nChunks}" | bc -l )
  c1_cpl_cost=$(echo "${acc_c1_cpl_cost} / ${nChunks}" | bc -l )
  c2_SYPD=$(echo "${acc_c2_sypd} / ${nChunks}" | bc -l )
  c2_CHSY=$(echo "${acc_c2_chsy} / ${nChunks}" | bc -l )
  c2_cpl_cost=$(echo "${acc_c2_cpl_cost} / ${nChunks}" | bc -l )
  cpl_SYPD=$(echo "${acc_cpl_sypd} / ${nChunks}" | bc -l )
  cpl_CHSY=$(echo "${acc_cpl_chsy} / ${nChunks}" | bc -l )
  cpl_cpl_cost=$(echo "${acc_cpl_cpl_cost} / ${nChunks}" | bc -l )
}

# Function to get the fitness of each test (member)
# The fitness is computed as the weightened sum of the SYPD and CHSY achieved by the coupled model
# The weights are defined by the user (TTS_ratio and ETS_ratio) 
get_fitness (){
  # Loop on preevious iterations
  for (( iter=0; iter<=${current_iteration}; iter++ )); do
    # Loop on all members
    for (( m=0; m<${nMembers}; m++ )); do  
      declare sypd=Coupled_SYPD_${iter}[${m}]
      declare chsy=Coupled_CHSY_${iter}[${m}]
      if [[ ${iter} -eq 0 ]] && [[ ${m} -eq 0 ]]; then
        max_sypd=${!sypd}
        min_sypd=${!sypd}
        max_chsy=${!chsy}
        min_chsy=${!chsy}
      else
        if (( $(echo "${!sypd} > ${max_sypd}" | bc -l) )); then
          max_sypd=${!sypd}
        fi 
        if (( $(echo "${!sypd} < ${min_sypd}" | bc -l) )); then
          min_sypd=${!sypd}
        fi
        if (( $(echo "${!chsy} > ${max_chsy}" | bc -l) )); then
          max_chsy=${!chsy}
        fi
        if (( $(echo "${!chsy} < ${min_chsy}" | bc -l) )); then
          min_chsy=${!chsy}
        fi
      fi
    done
  done

  # MinMax normalization for all tests and compute of the fitness
  # Loop on preevious iterations
  for (( iter=0; iter<=${current_iteration}; iter++ )); do
    str_fitness=""
    # Loop on all members
    for (( m=0; m<${nMembers}; m++ )); do
      declare sypd=Coupled_SYPD_${iter}[${m}]
      declare chsy=Coupled_CHSY_${iter}[${m}]
      sypd_n=$(echo "(${!sypd} - ${min_sypd}) / (${max_sypd} - ${min_sypd})" | bc -l)
      chsy_n=$(echo "1 - (${!chsy} - ${min_chsy}) / (${max_chsy} - ${min_chsy})" | bc -l)
      f=$(echo "${sypd_n}*${TTS_ratio} + ${chsy_n}*${ETS_ratio}" | bc -l)
      str_fitness+="$(printf '%.2f' ${f}) "
    done
    # Save fitoness results into a file
    printf "fitness_${iter}=( ${str_fitness} )\n" > fitness_results_${iter}
    # Load the new fitness values
    source fitness_results_${iter}
  done
}

# Function to know if the new candidate configuration was already tested
# The function checks if the new candidate configuration was already assigned in a previous iteration
lookup_history () {
  is_match_with_previous_nproc_configuration=false

  # Check if the new candidate config was not assigned on the same iteration
  for (( m=0; m<${mem}; m++ )); do
    if [[ ${candidates_nproc_c1[$m]} -eq ${candidates_nproc_c1[$mem]} ]] && [[ ${candidates_nproc_c2[$m]} -eq ${candidates_nproc_c2[$mem]} ]]; then
      is_match_with_previous_nproc_configuration=true
    fi
  done

  # Check that this config was not assigned in an old lb iteration
  # Loop preevious iterations
  for (( iter=0; iter<=${current_iteration}; iter++ )); do
    # Loop all members
    for (( m=0; m<${nMembers}; m++ )); do  
      previous_nproc_c1=${c1_name}_nprocs_${iter}[${m}]
      previous_nproc_c2=${c2_name}_nprocs_${iter}[${m}]
      # Check if the new coupled nproc config matches with any of the ones tryied before      
      if [[ ${candidates_nproc_c1[$mem]} -eq ${!previous_nproc_c1} ]] && [[ ${candidates_nproc_c2[$mem]} -eq ${!previous_nproc_c2} ]]; then
        is_match_with_previous_nproc_configuration=true
      fi
    done
  done
}

# Function to update the jobs.conf file with the new candidate configuration
# The function updates the nprocs for each component and the total nproc and nnodes to allocate for each member
update_jobs_conf() {
  for ((mem=0; mem<${nMembers}; mem++));
  do
    next_c1_nproc=${c1_name}_nprocs_${ni}[${mem}]
    next_c2_nproc=${c2_name}_nprocs_${ni}[${mem}]

    # Set nprocs for each component
    sed -i "s/${c1_name}_nprocs_${ni}_${mem}/${!next_c1_nproc}/g" ${jobs_conf_file}
    sed -i "s/${c2_name}_nprocs_${ni}_${mem}/${!next_c2_nproc}/g" ${jobs_conf_file}

    # Set nprocs to allocate for the run
    total_nproc=$(( ${!next_c1_nproc} + ${!next_c2_nproc} + ${XIO_NUMPROC} + 1 ))
    sed -i "s/total_nproc_${ni}_${mem}/${total_nproc}/g" ${jobs_conf_file}

    # Set the number of nodes to allocate for the run
    total_nnodes=$(( (total_nproc + processes_per_node - 1) / processes_per_node ))
    sed -i "s/total_nnodes_${ni}_${mem}/${total_nnodes}/g" ${jobs_conf_file}
  done
}

# Function to create the final plot with all the results (i.e. SYPD, CHSY, Coupled cost and fitness at each member and iteration)
create_plot () {
  # Check if dot tool is available
  if ! command -v dot &> /dev/null; then
    echo "dot tool is not available. Please install graphviz to create the plot"
    exit 1
  fi

  # Load all metrics
  for (( iter=0; iter<=${current_iteration}; iter++ ))
  do
    source nproc_config_${iter}
    source performance_results_${iter}
    source fitness_results_${iter}
  done

  nodes=""
  edges=""
  for (( iter=0; iter<=${current_iteration}; iter++ ))
  do
    for (( mem=0; mem<${nMembers}; mem++ ))
    do
      declare c1_np=${c1_name}_nprocs_${iter}[${mem}]
      declare c2_np=${c2_name}_nprocs_${iter}[${mem}]
      declare sypd=Coupled_SYPD_${iter}[${mem}]
      declare chsy=Coupled_CHSY_${iter}[${mem}]
      declare cpl_cost=Coupled_cost_${iter}[${mem}]
      declare fitness=fitness_${iter}[${mem}]
      if [[ ${iter} -eq ${max_iter} ]] && [[ ${mem} -eq ${max_mem} ]]; then
        node=$(cat << EOF
  node${iter}${mem} [label="{lb-iter ${iter}, test ${mem}|${c1_name}_nproc=${!c1_np}\n${c2_name}_nproc=${!c2_np}\n|SYPD=${!sypd}\nCHSY=${!chsy}\nCpl_cost=${!cpl_cost}\n|fitness=${!fitness}}", style=filled, color=darkolivegreen2];
EOF
        );
      else
        node=$(cat << EOF
  node${iter}${mem} [label="{lb-iter ${iter}, test ${mem}|${c1_name}_nproc=${!c1_np}\n${c2_name}_nproc=${!c2_np}\n|SYPD=${!sypd}\nCHSY=${!chsy}\nCpl_cost=${!cpl_cost}\n|fitness=${!fitness}}"];
EOF
        );
      fi

      nodes="$nodes${node}"$'\n'

      if [[ ${iter} -lt ${current_iteration} ]]
      then
        edge="  node${iter}${mem} -> node$((iter+1))${mem}"
        edges="${edges}${edge}"$'\n'
      fi
    done
  done

  echo "digraph G {" > lb_graph.gv
  echo "  node [shape=record, fontsize=14];" >> lb_graph.gv
  echo "$nodes" >> lb_graph.gv
  echo "$edges" >> lb_graph.gv
  echo "}" >> lb_graph.gv

  dot -Tpng lb_graph.gv > graph.png
}


################################   MAIN   ##########################################

TTS_ratio=0.5
ETS_ratio=0.5
processes_per_node=128

#Set the starting (default) and min step used to create the new configurations on the next lb iteration
default_step=64
min_step=16
 
cd ${ROOTDIR}
jobs_conf_file=${ROOTDIR}/conf/jobs_${EXPID}.conf
lucia_dir=${ROOTDIR}/lucia_logs_lb

# Get current.lb.iteration and the paths to the metrics
current_iteration=`cat current.lb.iteration`
current_nproc_config_file="nproc_config_${current_iteration}"
performance_metrics_file="performance_results_${current_iteration}"

# Next iteration
ni=$((current_iteration+1))
new_nproc_config_file="nproc_config_${ni}"

# Previous iteration
previous_iteration=$((current_iteration-1))

# Create lucia_dir directory on the first lb iteration (already done in POST_LUCIA)
#if [[ ${current_iteration} -eq 0 ]]; then
#  mkdir ${lucia_dir}
#fi
 
# Get results from remote
# get_results_from_remote

# Load performance values from previous iteration
for (( iter=0; iter<=${current_iteration}; iter++ ))
do
  source nproc_config_${iter}
done

# Couter to store the number of members for which a new nproc configuration could not be found.
# If equals to nMembers --> exit auto-lb method
num_members_without_new_config=0
members_without_new_config=""
jobs_to_set_as_completed=""

# Main loop: Iterate over each one of the members
for (( mem=0; mem<${nMembers}; mem++ )); do

  get_performance_metrics

  # Set the step to use, based on the one used in the previous iteration by the same member
  if [[ $current_iteration -eq 0 ]]; then
    step=${default_step}
  else
    nproc_curr_config=${c1_name}_nprocs_${current_iteration}[$mem]
    nproc_prev_config=${c1_name}_nprocs_${previous_iteration}[$mem]
    diff=$((${!nproc_curr_config} - ${!nproc_prev_config}))
    step=${diff#-}
  fi

  # Load nproc values from the current iteration, overwriting what we get from the table_file
  # Some processes are loss due to ElPin otherwise! (table values come from the MPI comm size)
  c1_nproc=${c1_name}_nprocs_${current_iteration}[$mem]
  c2_nproc=${c2_name}_nprocs_${current_iteration}[$mem]

  # Get the SYPD and CHSY of the current iteration
  declare Coupled_SYPD_${current_iteration}[$mem]=$(printf '%.2f' ${cpl_SYPD})
  declare Coupled_CHSY_${current_iteration}[$mem]=$(printf '%.0f' ${cpl_CHSY})
  declare Coupled_cost_${current_iteration}[$mem]=$(printf '%.2f' ${cpl_cpl_cost})

  # Set the candidates to be the same as the previous iteration. This value is modifyied if a new nproc config has to be found
  candidates_nproc_c1[$mem]=${!c1_nproc}
  candidates_nproc_c2[$mem]=${!c2_nproc}

  #echo "cpl_cost comparison: $c1_cpl_cost >= $c2_cpl_cost ?"
  # While a new nproc configurations has not been assigned (done) and the step to use is greater than min_step,
  # look for new configurations not used in the past
  new_nproc_config_found=false
  while [[ "${new_nproc_config_found}" = false ]] && [[ ${step} -ge ${min_step} ]]; do
   #echo "c1_nproc form current iteration: "${!c1_nproc}
   #echo "c2_nproc form current iteration: "${!c2_nproc}
   if (( $(echo "${c1_cpl_cost} >= ${c2_cpl_cost}" | bc -l) )); then
      # Give resources from C1 to C2
      candidates_nproc_c1[$mem]=$((${!c1_nproc} - ${step}))
      candidates_nproc_c2[$mem]=$((${!c2_nproc} + ${step}))
    else
      # Give resources from C2 to C1
      candidates_nproc_c1[$mem]=$((${!c1_nproc} + ${step}))
      candidates_nproc_c2[$mem]=$((${!c2_nproc} - ${step}))
    fi

    # Check if the candidate nproc configuration has been already tested in the past
    lookup_history

    # If it is a new configuration, go on
    if [ "${is_match_with_previous_nproc_configuration}" = false ]; then
      declare ${c1_name}_nprocs_${ni}[$mem]=${candidates_nproc_c1[$mem]}
      declare ${c2_name}_nprocs_${ni}[$mem]=${candidates_nproc_c2[$mem]}
      new_nproc_config_found=true
    # If it is not a new configuration, reduce the step and try again
    else
      step=$(($step/2))
    fi
  done # While to find the new nproc config for the current member

  # If could NOT find a new configuration for this member, use the previous nproc config and increment the num_members_without_new_config counter
  if [[ "${new_nproc_config_found}" = false ]]; then
    echo "Could not find a new configuration for lb iteration $ni member $mem"
    declare ${c1_name}_nprocs_${ni}[$mem]=${!c1_nproc}
    declare ${c2_name}_nprocs_${ni}[$mem]=${!c2_nproc}
    num_members_without_new_config=$((num_members_without_new_config+1))
    members_without_new_config+="$mem "
    for ((chunk=1; chunk<=${nChunks}; chunk++)); do
      tmp_job_name=${EXPID}_${SDATE}_${memberNames[${mem}]}_${chunk}_SIM_${ni}_${mem} 
      jobs_to_set_as_completed="${jobs_to_set_as_completed}${tmp_job_name}   COMPLETED\n"
    done
    
  fi
done # Iterate over each one of the members


# Save the current SYPD and CHSY to a file
current_cpl_TTS=Coupled_SYPD_${current_iteration}[@]
current_cpl_ETS=Coupled_CHSY_${current_iteration}[@]
current_cpl_cost=Coupled_cost_${current_iteration}[@]
current_performance_metrics_TTS="Coupled_SYPD_${current_iteration}=( ${!current_cpl_TTS} )"
current_performance_metrics_ETS="Coupled_CHSY_${current_iteration}=( ${!current_cpl_ETS} )"
current_performance_metrics_cpl_cost="Coupled_cost_${current_iteration}=( ${!current_cpl_cost} )"
printf "${current_performance_metrics_TTS}\n${current_performance_metrics_ETS}\n${current_performance_metrics_cpl_cost}\n" > ${performance_metrics_file}


# Load all performance metrics before updating the fitness
for (( iter=0; iter<=${current_iteration}; iter++ ))
do
  source performance_results_${iter}
done

# Update the fitness results with the new performance metrics
get_fitness

# If it was not possible to find at least 1 new configuration to test, print the best restult and stop the workflow
if [[ ${num_members_without_new_config} -eq ${nMembers} ]]; then
  echo ""
  echo "      ################################        "
  echo "Warning!! Not possible to find new configurations in any of the members. 
        Exiting the auto-lb method...."
  echo ""
  # Get the best config (max fitness) id (lb_iter and member)
  max_fitness=${fitness_0[0]}
  max_iter=0
  max_mem=0
  for ((iter=0; iter<=${current_iteration}; iter++ )); do
    for ((mem=0; mem<${nMembers}; mem++)); do
      declare fitness=fitness_${iter}[${mem}]
      if (( $(echo "${!fitness} > ${max_fitness}" | bc -l) )); then
        max_fitness=${!fitness}
        max_iter=${iter}
        max_mem=${mem}
      fi
    done
  done

  # Get the best configuration metrics
  c1_best_nproc=${c1_name}_nprocs_${max_iter}[${max_mem}]
  c2_best_nproc=${c2_name}_nprocs_${max_iter}[${max_mem}]
  best_sypd=Coupled_SYPD_${max_iter}[${max_mem}]
  best_chsy=Coupled_CHSY_${max_iter}[${max_mem}]
  best_cpl_c=Coupled_cost_${max_iter}[${max_mem}]
  echo "----------------------------------------------------------------------------"
  echo "The best configuration has been found (TTS=${TTS_ratio}, ETS=${ETS_ratio}):"
  echo "${c1_name} nproc: ${!c1_best_nproc}" 
  echo "${c2_name} nproc: ${!c2_best_nproc}"
  echo "SYPD: ${!best_sypd}"
  echo "CHSY: ${!best_chsy}"
  echo "Cpl_cost: ${!best_cpl_c}"

  # Stop the workflow without stopping the experiment by setting the next iteration status to SUSPENDED
  for ((mem=0; mem<${nMembers}; mem++ )); do
    tmp_job_name=${EXPID}_${SDATE}_${memberNames[${mem}]}_1_SIM_${ni}_${mem}
    echo ${tmp_job_name} "SUSPENDED" >> pkl/updated_list_${EXPID}.txt
  done

  # Create a plot using dot (graphviz)
  create_plot

# If a new configuration has been found print it to a file and substitute the nprocs on the jobs.conf file
else
  # Save the next nproc configurations to a file
  next_c1_nprocs_arr=${c1_name}_nprocs_${ni}[@]
  next_c2_nprocs_arr=${c2_name}_nprocs_${ni}[@]
  new_nproc_config_c1="${c1_name}_nprocs_${ni}=( ${!next_c1_nprocs_arr} )"
  new_nproc_config_c2="${c2_name}_nprocs_${ni}=( ${!next_c2_nprocs_arr} )"
  printf "${new_nproc_config_c1}\n${new_nproc_config_c2}\n" > ${new_nproc_config_file}

  # Substitute the new nprocs to use in jobs.conf
  update_jobs_conf

  # Set jobs that whould repeat a configuration to completed
  printf "${jobs_to_set_as_completed}" > /esarchive/autosubmit/${EXPID}/pkl/updated_list_${EXPID}.txt

fi

# Remove runtime directories
for ((mem=0; mem<${nMembers}; mem++));
do
  remove_runtime=true
  for member_as_completed in ${members_without_new_config[@]};
  do
    if [[ ${mem} -eq ${member_as_completed} ]];
    then
      remove_runtime=false
    fi
  done

  if ${remove_runtime};
  then
    module load ecaccess-webtoolkit/6.3.1 
    ecaccess-file-delete -force ${HPCHOST}:${HPCROOTDIR}/${SDATE}/${memberNames[${mem}]}/runtime/ece.info
  fi
done

### Update the current iteration ###
echo $ni > current.lb.iteration
