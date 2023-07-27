#!/bin/bash

nMembers=4

nIter=`cat current.lb.iteration`

# Load all metrics
for (( iter=0; iter<=${nIter}; iter++ ))
do
  source nproc_config_${iter}
  source performance_results_${iter}
  source fitness_results_${iter}
done

nodes=""
edges=""
for (( iter=0; iter<=${nIter}; iter++ ))
do
  for (( mem=0; mem<=${nMembers}; mem++ ))
  do
    declare o_np=oceanx_nprocs_${iter}[${mem}]
    declare a_np=ATMIFS_nprocs_${iter}[${mem}]
    declare sypd=Coupled_SYPD_${iter}[${mem}]
    declare chsy=Coupled_CHSY_${iter}[${mem}]
    declare fitness=fitness_${iter}[${mem}]
    new_metric=$(echo "scale=2; ${!sypd}*100/${!chsy}" | bc)
    node=$(cat << EOF
  node${iter}${mem} [label="{oceanx_nproc=${!o_np}\nATMIFS_nproc=${!a_np}\n|SYPD=${!sypd}\nCHSY=${!chsy}\n|fitness=${!fitness}}"];
EOF
);
    nodes="$nodes${node}"$'\n'

    if [[ ${iter} != ${nIter} ]]
    then
      edge="  node${iter}${mem} -> node$((iter+1))${mem}"
      edges="$edges${edge}"$'\n'
    fi
  done
done
echo "digraph G {" > lb_graph.gv
echo "  node [shape=record, fontsize=14];" >> lb_graph.gv
echo "$nodes" >> lb_graph.gv
echo "$edges" >> lb_graph.gv
echo "}" >> lb_graph.gv
