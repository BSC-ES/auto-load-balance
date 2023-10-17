ROOTDIR=%CURRENT_ROOTDIR%

# Get metrics from remote
set -xuve
for file in ${ROOTDIR}/lucia_logs_scalability/lucia_logs*/lucia_lite_results/table.csv; do
    {
        read
        while IFS=, read -r component_name nproc number_ts exec_time waiting_time interpo_time SYPD CHPSY cpl_cost
        do
            echo "${nproc},${SYPD}" >> ${component_name}_scalability.csv
        done
    } < ${file}
done


# Sort and average of the results
for f in *_scalability.csv; do

    sort -t"," -k1n,1 ${f} >  sorted_${f}
    awk -F, 'BEGIN { OFS=","} {if (!keys[$1]) {keys[$1] = 1}; for (i=2;i<=NF;i++){array[$1,i]+=$i}; count[$1]+=1}END{for (i in keys) {printf ("%s,", i); for (j=2;j<=NF;j++) {printf ("%.2f", array[i,j]/count[i])}; printf ("%s","\n")}}' sorted_${f} > ${f}

    rm  sorted_${f}
    sed -i '1s/^/nproc,SYPD\n/' ${f}
done


