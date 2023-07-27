#!/bin/bash

get_fitness (){
  # Loop on preevious iterations
  for (( iter=0; iter<=${ci}; iter++ )); do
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

  echo "max_sypd=" $max_sypd
  echo "min_sypd=" $min_sypd

  for (( iter=0; iter<=${ci}; iter++ )); do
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

export LC_NUMERIC="en_US.UTF-8"

TTS_ratio=0.5
ETS_ratio=0.5

nMembers=5
ci=`cat current.lb.iteration`


# Load all performance metrics before updating the fitness
for (( iter=0; iter<=${ci}; iter++ ))
do
  source performance_results_${iter}
done

# Update the fitness results with the new performance metrics
get_fitness

