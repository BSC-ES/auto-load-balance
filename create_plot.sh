#!/bin/bash

ci=`cat current.lb.iteration`

nMembers=5
c1_name="ATMIFS"
c2_name="oceanx"
# Load all metrics
for (( iter=0; iter<=${ci}; iter++ ))
do
  source nproc_config_${iter}
  source performance_results_${iter}
  source fitness_results_${iter}
done

# Get the best config (max fitness) id (lb_iter and member)
max_fitness=${fitness_0[0]}
max_iter=0
max_mem=0
for ((iter=0; iter<=${ci}; iter++ )); do
  for ((mem=0; mem<${nMembers}; mem++)); do
    declare fitness=fitness_${iter}[${mem}]
    if (( $(echo "${!fitness} > ${max_fitness}" | bc -l) )); then
      max_fitness=${!fitness}
      max_iter=${iter}
      max_mem=${mem}
    fi
  done
done


nodes=""
edges=""
for (( iter=0; iter<=${ci}; iter++ ))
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

    if [[ ${iter} -lt ${ci} ]]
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

