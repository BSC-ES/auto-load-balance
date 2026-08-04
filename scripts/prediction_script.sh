#!/usr/bin/env bash

# Autosubmit environment variables
ROOTDIR=%CURRENT_ROOTDIR%
# ROOTDIR="/esarchive/autosubmit/a8gn"

# Globals
AUTOLBWORKFLOWDIR="${ROOTDIR}/auto_lb_workflow"

# Load modules
MODULE_LIST=$(grep -Po '(?<=modules: ).*' "${AUTOLBWORKFLOWDIR}/config/ecearth4-as4.yml")
module load $MODULE_LIST

# Extract values from the selected case configuration
config_file="${AUTOLBWORKFLOWDIR}/config/ecearth4-as4.yml"
components=($(awk '/^components:/{f=1;next} f && /^[[:space:]]*-/{gsub("- ", ""); print; next} f{f=0}' $config_file))

num_configurations=$(grep -A 7 "prediction:" $config_file | grep "num_configurations" | awk '{print $2}')
tts_ratio=$(grep -A 7 "prediction:" $config_file | grep "tts_ratio" | awk '{print $2}')
ets_ratio=$(grep -A 7 "prediction:" $config_file | grep "ets_ratio" | awk '{print $2}')
max_nproc=$(grep -A 7 "prediction:" $config_file | grep "max_nproc" | awk '{print $2}')
interpolation=$(grep -A 7 "prediction:" $config_file | grep "interpolation" | awk '{print $2}')
show_plots=$(grep -A 7 "prediction:" $config_file | grep "show_plots" | awk '{print $2}')
nproc_step=$(grep -A 7 "prediction:" $config_file | grep "nproc_step" | awk '{print $2}')

echo "components: "${components[@]}""
echo "num_configurations: $num_configurations"
echo "tts_ratio: $tts_ratio"
echo "ets_ratio: $ets_ratio"
echo "max_nproc: $max_nproc"
echo "interpolation: $interpolation"
echo "show_plots: $show_plots"
echo "nproc_step: $nproc_step"

# Create temporary config.yaml for prediction run
yaml_content="---
Components:"

for comp in "${components[@]}"; do
  yaml_content+="
- name: $comp
  file: ${AUTOLBWORKFLOWDIR}/data/scalability_${comp}.csv
  nproc_restriction: 
  timestep_info: 
  timestep_nproc: "
done

yaml_content+="

General:
  num_configurations: $num_configurations
  max_nproc: $max_nproc
  TTS_ratio: $tts_ratio
  interpo_method: $interpolation
  show_plots: $show_plots
  nproc_step: $nproc_step
"

mkdir -p ${AUTOLBWORKFLOWDIR}/data/prediction-script
echo "$yaml_content" > ${AUTOLBWORKFLOWDIR}/data/prediction-script/config.yaml

cd ${AUTOLBWORKFLOWDIR}/data/prediction-script

# Launch prediction
echo "Starting prediction script"

echo $(which python)
python ${AUTOLBWORKFLOWDIR}/prediction-script/main.py ${AUTOLBWORKFLOWDIR}/data/prediction-script/config.yaml > ${AUTOLBWORKFLOWDIR}/data/prediction-script/prediction.out 2>&1
# cd ${ROOTDIR}

# Remove config.yaml

# Move images to data