HPCUSER=%HPCUSER%
HPCHOST=%HPCHOST%
HPCROOTDIR=%HPCROOTDIR%
ROOTDIR=%CURRENT_ROOTDIR%
EXPID=%EXPID%

# Globals
AUTOLBWORKFLOWDIR="${ROOTDIR}/auto_lb_workflow"

cd ${AUTOLBWORKFLOWDIR}/data

# Get metrics from remote
set -xuve
for file in $(ls -rt logs/scalability/lucia_logs_*/lucia_lite_results/table.csv); do
    tmp_filename=tmp_scalability_table.csv
    rsync -avz ${file} ${tmp_filename}
    {
        read
        while IFS=, read -r component_name nproc number_ts exec_time waiting_time interpo_time sending_time sypd chsy cpl_cost
        do
            echo "${nproc},${sypd}" >> scalability_${component_name}.csv
        done
    } < ${tmp_filename}

    rm ${tmp_filename}
done


# Sort and average of the results
for f in scalability_*.csv; do

    sort -t"," -k1n,1 ${f} >  sorted_${f}
    awk -F, 'BEGIN { OFS=","} {if (!keys[$1]) {keys[$1] = 1}; for (i=2;i<=NF;i++){array[$1,i]+=$i}; count[$1]+=1}END{for (i in keys) {printf ("%s,", i); for (j=2;j<=NF;j++) {printf ("%.2f", array[i,j]/count[i])}; printf ("%s","\n")}}' sorted_${f} > ${f}

    rm  sorted_${f}
    sed -i '1s/^/nproc,sypd\n/' ${f}
done

cd ${ROOTDIR}
