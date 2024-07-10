HPCUSER=%HPCUSER%
HPCHOST=%HPCHOST%
HPCROOTDIR=%HPCROOTDIR%
EXPID=%EXPID%
str=$(sed -n -e 's/^DATELIST* //p' conf/expdef_${EXPID}.conf)
# Remove spaces and '=' sign
SDATE=$(echo ${str#*=} | xargs)

# Get metrics from remote
set -xuve
for file in $(ssh ${HPCUSER}@${HPCHOST} "ls -rt ${HPCROOTDIR}/${SDATE}/fc*/runtime/log/*/lucia_lite_results/table.csv"); do
    tmp_filename=tmp_scalability_table.csv
    rsync -avz ${HPCUSER}@${HPCHOST}:${file} ${tmp_filename}
    {
        read
        while IFS=, read -r component_name nproc number_ts exec_time waiting_time interpo_time SYPD CHPSY cpl_cost
        do
            echo "${nproc},${SYPD}" >> ${component_name}_scalability.csv
        done
    } < ${tmp_filename}

    rm ${tmp_filename}
done


# Sort and average of the results
for f in *_scalability.csv; do

    sort -t"," -k1n,1 ${f} >  sorted_${f}
    awk -F, 'BEGIN { OFS=","} {if (!keys[$1]) {keys[$1] = 1}; for (i=2;i<=NF;i++){array[$1,i]+=$i}; count[$1]+=1}END{for (i in keys) {printf ("%s,", i); for (j=2;j<=NF;j++) {printf ("%.2f", array[i,j]/count[i])}; printf ("%s","\n")}}' sorted_${f} > ${f}

    rm  sorted_${f}
    sed -i '1s/^/nproc,SYPD\n/' ${f}
done


