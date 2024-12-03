# Table of contents <!-- omit in toc -->
[TOC]

# Useful links
General wiki porting auto-ecearth3
- [Running on MeluXina](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/Running-in-MeluXina)
- [Running on hpc2020](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/Running-on-ECMWF-HPC2020)

Work done for MareNostrum4
- [MN4_cores](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/mn4_cores)
- [MN4_scalability](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/Scalability%20study%20for%20EC%20Earth%20components)
- [Old method to solve the load-balance](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/Balancing-EC-Earth-components)

[AS GUI](https://earth.bsc.es/autosubmitapp/)

[Auto-lb-workflow](https://earth.bsc.es/gitlab/ces/hpc-for-es-team/auto_lb_workflow)

[Lucia-alternative](https://earth.bsc.es/gitlab/es/lucia-alternative)

[Prediction-script](https://earth.bsc.es/gitlab/ces/hpc-for-es-team/auto_lb_prediction_script)

[Coupling workshop presentation (Auto-lb)](https://docs.google.com/presentation/d/1-ntfqM1j_omgDtvXoXupXXEpHZJnckdjeXRO-b0vk98/edit?usp=sharing)

# Auto-scalability

## Create the experiment

For now, let's take "a6az" as a reference. SSH connect to the Hub (bsceshub02.bsc.es) and load Autosubmit.

```sh
ssh bsceshub02
module load autosubmit/3.15.18-foss-2021b-Python-2.7.18
autosubmit expid --copy a6az --HPC marenostrum5 --description "Test Auto-EC-Earth MN5"
```

Save your **EXPID**

Go to the experiment rootdir and clone the **auto_lb_workflow** repo with submodules.

```sh
cd /esarchive/autosubmit/EXPID
git clone --recurse-submodules https://earth.bsc.es/gitlab/ces/hpc-for-es-team/auto_lb_workflow.git
```

Inside this repo you will find:

- **AS_jobs**: has the scripts for the new Autosubmit jobs (POST_LUCIA, SCALABILITY and LOAD_BALANCE).
- **workflow-scripts**: useful scripts to create the jobs and their dependencies among other things.
- **lucia-alternative**: Python script to get the performance metrics of coupled ESMs using Oasis3-MCT.
- **prediction-script**: tool to find the best combination of processes to use for each component in a coupled run given the individual scalability curves.
- **config.yml**: general parameters for auto-scalability and auto load-balance.

## Configure the experiment

Set ```conf/auto_lb_workflow/config.yml``` with the proper global parameters abd set different nproc configurations to run in the experiment rootdir. It should contain something like this:

```yaml
global:
  expid: a7py
```

```yaml
autoscalability:
  COMP1:
    - 112
    - 224
    - 336
  COMP2:
    - 224
    - 448
    - 672
  COMP3:
    - 56
    - 56
    - 56
```

### In `conf/expdef_*.conf`

- 1 single start date
  - DATELIST = 19900201

- Add as many members as resource configurations you want to try
  - MEMBERS = fc00 fc01 fc02 fc03 fc04 fc05

- Run at least a couple of chunks, depends on the variability of the HPC machine
  - CHUNKS = 2

- The branch must be this one for now. At some point Eric will merge it into trunk
  - PROJECT_BRANCH = 1991-Porting_to_MN5

### In `conf/proj_*.conf`
- We will use a placeholder for IFS and NEMO nproc:
  - NEM_NUMPROC = ${MY_NEM_NPROC}
  - IFS_NUMPROC = ${MY_IFS_NPROC}

- Depending on the run, you may want to change the number of IO servers:
  - XIO_NUMPROC = 10

- Set up the flag to remove the runtime directory when not using the restart files
  - FORCE_RUN_FROM_SCRATCH = TRUE

- We will normally use the Production compilation flags (NEMO is faster):
  - PRODUCTION_EXP = TRUE

- Here is where you change the outclass. And you may need to re-run the whole workflow for different outclasses:
  - BSC_OUTCLASS =
  - CMIP6_OUTCLASS = CMIP6/ScenarioMIP/EC-EARTH-CC/cmip6-experiment-ScenarioMIP-ssp245

- We keep the machinefiles to false for now, as it is still not working properly on both, Meluxina and HPC2020. But you should investigate this option specially for runs with LPJG:
  - USE_MACHINEFILE = FALSE

- LUCIA: This is the tool to get the performance metrics:
  - LUCIA = -3

- IFS initial conditions (IC). Points to an experiment and we will use the same IC for all members:
  - ATM_ini = t0nf
  - ATM_ini_member = fc00
  - ATM_ini_member_perturb = FALSE

- Same for NEMO IC:
  - OCEAN_ini = t0nf
  - OCEAN_ini_member = fc00

Remember to modify the **platforms.conf to add your credentials** and the usual stuff.
Check the auto-ecearth3 user guide for more info: 
https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/userguide

## Create the experiment

Run the script to create the jobs and dependencies for the auto-scalability workflow in MareNostrum 5.

```sh
chmod +x auto_lb_workflow/workflow-scripts/mn5/create_scalability_jobs_mn5.py
./auto_lb_workflow/workflow-scripts/mn5/create_scalability_jobs_mn5.py
```

Clone the sources.

```sh
autosubmit create <EXPID>
```

The resulting job.conf should only contain the LOCAL_SETUP, SYNCHRONIZE, REMOTE_SETUP, SIM, POST_LUCIA and SCALABILITY jobs.

At this point, you should see something like this in the AS GUI (the status of all jobs being WAITING):

https://earth.bsc.es/autosubmittest/experiment/a6az/graph

## Run the experiment

### Meluxina
If you [followed the wiki](https://www.google.com/url?q=https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/Running-in-MeluXina%231st-login-to-meluxina&sa=D&source=editors&ust=1690458722794288&usg=AOvVaw2CC__vF5iMqTY5Md-NBSo9), you already have access to Meluxina passwordless and you should be able to run the experiment as usual.

### hpc2020
You must follow what descrived in [the wiki](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/Running-on-ECMWF-HPC2020). Then run normally.

Regardless of the platform, you will end up submitting the job:

    nohup autosubmit run EXPID &

## Results
 In your experiment Rootdir you should find a directory called **lucia_logs_scalability** which contains the performance metrics for each simulation, and the scalability curve for each component in separate CSV files:

```sh
spalomas@bscearth349:/esarchive/autosubmit/a69v> for f in *scalability.csv; do echo $f; cat $f; echo ""; done
ATMIFS_scalability.csv
nproc,SYPD
64,4.51
128,7.69
192,10.07
256,10.89
384,13.85
576,15.93

Coupled_scalability.csv
nproc,SYPD
137,4.48
266,7.17
395,9.14
509,10.50
775,13.14
1150,11.86

oceanx_scalability.csv
nproc,SYPD
62,10.53
127,16.86
192,21.92
242,26.71
380,37.84
563,22.72

RNFMAP_scalability.csv
nproc,SYPD
1,1540.86

```

## Troubleshooting

### Local_setup fails:

They expect integers for the NUMPROC variables in proj.conf

`ERROR: Unhandled error occurred during the config validator run, it might be caused by another error printed above, if nothing is shown, then please report it and create an issue in https://earth.bsc.es/gitlab/es/auto-ecearth3/-/issues adding the next traceback error info: Traceback (most recent call last): File "/esarchive/autosubmit/a6az/proj/auto-ecearth3/plugins/config_validator/main.py", line 16, in main ret = config_validator.validate() File "/esarchive/autosubmit/a6az/proj/auto-ecearth3/plugins/config_validator/configValidator.py", line 106, in validate ret = Cores(None, self.variables).validate() and ret File "/esarchive/autosubmit/a6az/proj/auto-ecearth3/plugins/config_validator/validator.py", line 710, in validate ret) File "/esarchive/autosubmit/a6az/proj/auto-ecearth3/plugins/config_validator/validator.py", line 662, in total_cores_ecearth self.get_attribute("proj", "common", "xio_numproc")], ret) File "/esarchive/autosubmit/a6az/proj/auto-ecearth3/plugins/config_validator/validator.py", line 651, in sum_and_check_if_is_defined_and_positive ret = ret and int(numproc) > 0 ValueError: invalid literal for int() with base 10: '${MY_NEM_NPROC}'`


Comment the config validator call in the local_setup script (proj/auto-ecearth3/templates/localsetup.tmpl.sh, line ~244)


### Lucia_lite.py does not work

Try to run manually **in a new terminal/session** to avoid conflicts with AS Python environment):

```sh
module add earthdiagnostics/3.3.0-foss-2015a-Python-3.7.3
cd /esarchive/autosubmit/EXPID/lucia_logs_scalability/lucia_logs_MEMBER_CHUNK
python lucia_lite.py average 30 30 50
```
Substitute MEMBER and CHUNK for the directory you are interested to run on.


### First time running on Meluxina (/project/scratch/p200191/u100xxx does not exist)

`
23 of 23 checked
Autosubmit is running with v3.15.0b0
Checking the connection to all platforms in use
^[[32m[local] Correct user privileges for host localhost^[[0m^[[39m
^[[32m[local] Connection successful to host localhost^[[0m^[[39m
^[[38;5;214m[ERROR] Trace:
[meluxina] has configuration issues.
 Check that the connection is passwd-less.(ssh u100984@meluxina)
 Check the parameters that build the root_path are correct:{scratch_dir/project/user} = {/project/scratch/p200191/u100984}
[meluxina_data_transfer] has configuration issues.
 Check that the connection is passwd-less.(ssh u100984@meluxina)
 Check the parameters that build the root_path are correct:{scratch_dir/project/user} = {/project/scratch/p200191/u100984}
^[[0m^[[39m
^[[1m ^[[31m[CRITICAL] Issues while checking the connectivity of platforms. [eCode=7010]^[[0m^[[39m
More info at https://autosubmit.readthedocs.io/en/v3.15.0/faq.html
`

Manually create the directory on Meluxina

```sh
ssh meluxina
mkdir project/scratch/p200191/u100xxx/
```

### Error in prediction script whith scalability CSV files ending with a comma (',')

```
python main.py config.yaml

Using a limitation of 81 processes at most.
No information per timestep available. Assuming regular timestep lengths
Traceback (most recent call last):
  File "main.py", line 297, in <module>
    optimal_result = new_brute_force(num_components, list_components_class_interpolated, max_nproc, show_plots)
  File "/esarchive/autosubmit/a718/auto_lb_workflow/prediction-script/brute_force.py", line 277, in new_brute_force
    nproc_c1, nproc_c2 = final_fitness.stack().idxmax()
  File "/shared/earth/software/pandas/0.24.2-foss-2015a-Python-3.7.3/lib/python3.7/site-packages/pandas-0.24.2-py3.7-linux-x86_64.egg/pandas/core/series.py", line 1951, in idxmax
    i = nanops.nanargmax(com.values_from_object(self), skipna=skipna)
  File "/shared/earth/software/pandas/0.24.2-foss-2015a-Python-3.7.3/lib/python3.7/site-packages/pandas-0.24.2-py3.7-linux-x86_64.egg/pandas/core/nanops.py", line 76, in _f
    return f(*args, **kwargs)
  File "/shared/earth/software/pandas/0.24.2-foss-2015a-Python-3.7.3/lib/python3.7/site-packages/pandas-0.24.2-py3.7-linux-x86_64.egg/pandas/core/nanops.py", line 780, in nanargmax
    result = values.argmax(axis)
ValueError: attempt to get argmax of an empty sequence
```

Just **remove the comma** at the end of each line from the scalability CSV files


# Auto-loadbalance

You can reuse the experiment used for the auto-scalability or create a copy of it.

The first step will be to use the **prediction-script** to generate the top5 configurations based on the scalability curves obtained in the previous step.

## Prediction-script

You can find the main config file in **auto-lb-workflow/prediction-script/config.yaml**. It should look like something like this:

```yaml
---
Components:
- name: ATMIFS
  file: /esarchive/autosubmit/a6bw/scalability_curves/ATMIFS_scalability.csv
  nproc_restriction:  
  timestep_info: 
  timestep_nproc: 

- name: oceanx
  file: /esarchive/autosubmit/a6bw/scalability_curves/oceanx_scalability.csv
  nproc_restriction: 
  timestep_info: 
  timestep_nproc: 

General:
  max_nproc: 1152
  TTS_ratio: .5
  interpo_method: quadratic
  show_plots: False
  nproc_step: 64
```
First, we declare the configuration for each component:
- **name**: The name of the component can be obtained from the lucia.??.????? files, the nout.000000 Oasis log file, or from the output of the lucia-lite script (summary.txt). Here are some examples for ECE3: XIOS is xios.x, NEMO is oceanx, IFS is ATMIFS, runoffmapper is RNFMAP, LPJG is lpjg, TM5 is ctm5mp.

- **file**: This specifies the path to the scalability file in CSV format for that component (nproc, SYPD).

- (optional) **nproc_restriction**:  If you need to ensure that a component uses a predefined number of resources, you can specify that here as a list. For instance, if you want a component to run with either 400 or 600 cores, simply put: [400, 600].

- (optional) **timestep_info**: The prediction-script assumes that all components have regular timesteps. You can provide the time spent per timestep from a real execution (in CSV) here so that the prediction is more accurate. You can get that from the lucia_lite output (e.g., lucia_logs/lucia_lite_results/ATMIFS_ts.csv).

- (optional) **timestep_nproc**: If you use the timestep_info, then you should specify the parallelization used for that particular run.


Then, we set the General configuration:
- **max_nproc**: Maximum number of processes to use. Useful when there are limitation in the queue (e.g. 768 in MareNostrum4 debug)
- **TTS_ratio**: Weight of the Time-To-Solution (TTS) criteria. Note that the Energy-To-Solution weight is computed as _ETS_ratio = 1 - TTS_ratio_. Therefore, a TTS_ratio of 0 means that you don't care of the speed, and the prediction-script will maximize the energy (i.e. minimize the CHSY). If TTS_ratio == 1 then we maximize the speed no matter the cost.
- **interpo_method**: interpolation method used to get the scalability curve at points not provided in the original CSV file. Using _quadratic_ should be enough for the majority of cases.
- **show_plots**: True or False. Used for debug proposes mainly.
- **nproc_step**: Integer. 1 means that all nproc configurations will be tested. Usually having a step of half a node is samll enough, as going further makes no sense as the change in the performance of the model is negligible, or smaller than the machine variability. Using a value between 20-40 is reasonable, but depends it is model/machine dependent.

Once the script has been configured, we can run it:

```sh
module add earthdiagnostics/3.3.0-foss-2015a-Python-3.7.3
cd auto_lb_workflow/prediction-script
python main.py config.yaml
```
It will output some information and generate the nproc_config_0, which should look like this:
```sh
ATMIFS_nprocs_0=( 576 512 448 576 512 )
oceanx_nprocs_0=( 128 128 128 192 192 )
```
The **nproc_config_0 file contains the first top 5 combinations** that the workflow will submit. Let's copy this file to our experiment ROOTDIR:

```sh
cp nproc_config_0 /esarchive/autosubmit/EXPID
```

## Auto-lb workflow


### Create lb jobs

Simmilarly to what we did for the auto-scalability workflow, we will first generate the list of jobs and their dependencies. The SIM jobs will use the number of resources defined in nproc_config_0

```sh
bash auto_lb_workflow/workflow-scripts/mn5/create_lb_jobs_mn5.sh EXPID nproc_config_0
```

### Run the lb workflow

Before running the workflow, we must **ensure that the number of members defined in the expdef_EXPID.conf equals to 5** (the number of initial resource configurations in nproc_config_0). Thus, you should have this:

```sh
# Supply the list of members. LIST = fc0 fc1 fc2 fc3 fc4
MEMBERS = fc00 fc01 fc02 fc03 fc04
```
Everything else should remain as it was for the auto-scalability workflow.

We can run the experiment as usual:

```sh
module add autosubmit/3.15.0b-foss-2015a-Python-2.7.9
nohup autosubmit run EXPID &
```

### Results from auto-lb

Once finished, you will find some new files in your experiment ROOTDIR:
- nproc_config_? will have all the resource configurations used.
- fitness_results_? will have the fittingness values for each resource configuration
- performance_results_? will have the SYPD, CHSY and Cpl_cost of each resource configuration
- lucia_logs_lb will have all the lucia_lite logs
- graph.png will show all the information you need in a plot.

The resource combination with highest fittingness value (in green in graph.png) will be the optimal one.

I got this:

![](graph_lb_example.png)
￼
