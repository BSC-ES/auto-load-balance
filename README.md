# Table of contents <!-- omit in toc -->
[TOC]

# Useful links
General wiki porting auto-ecearth3
- [Running on MeluXina](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/Running-in-MeluXina)
- [Running on hpc2020](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/Running-on-ECMWF-HPC2020)

Work done for MareNostrum 4
- [MN4_cores](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/mn4_cores)
- [MN4_scalability](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/Scalability%20study%20for%20EC%20Earth%20components)
- [Old method to solve the load-balance](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/Balancing-EC-Earth-components)

Work done for MareNostrum 5
- [mn5_cores](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/mn5_cores)

[Autosubmit GUI](https://earth.bsc.es/autosubmitapp/)

[Auto-lb-workflow](https://earth.bsc.es/gitlab/ces/hpc-for-es-team/auto_lb_workflow)

[Lucia-alternative](https://earth.bsc.es/gitlab/es/lucia-alternative)

[Prediction-script](https://earth.bsc.es/gitlab/ces/hpc-for-es-team/auto_lb_prediction_script)

[Toy Model](https://earth.bsc.es/gitlab/ces/hpc-for-es-team/toy-model)

[Coupling workshop presentation (Auto-lb)](https://docs.google.com/presentation/d/1-ntfqM1j_omgDtvXoXupXXEpHZJnckdjeXRO-b0vk98/edit?usp=sharing)

# Auto-Scalability

## Copy the experiment

For now, let's take "a6az" as a reference. SSH connect to the Hub (`bsceshub02.bsc.es`) and load Autosubmit.

```sh
ssh bsceshub02
module load autosubmit/3.15.18-foss-2021b-Python-2.7.18
autosubmit expid --copy a6az --HPC marenostrum5 --description "Test Auto-EC-Earth MN5"
```

We got `a8og`. Save your **EXPID**.

Go to the experiment rootdir and clone the **auto_lb_workflow** repo with submodules.

```sh
cd /esarchive/autosubmit/EXPID
git clone --recurse-submodules https://earth.bsc.es/gitlab/ces/hpc-for-es-team/auto_lb_workflow.git
```

Inside this repo you will find:

- **AS_jobs**: has the scripts for the new Autosubmit jobs (POST_LUCIA, SCALABILITY, PREDICTION_SCRIPT and LOAD_BALANCE).
- **workflow-scripts**: useful scripts to create the jobs and their dependencies among other things (`create_scalability_jobs`, `crate_lb_jobs`).
- **lucia-alternative**: Python script to get the performance metrics of coupled ESMs using Oasis3-MCT.
- **prediction-script**: tool to predict the best combination of processes to use for each component in a coupled run given the individual scalability curves.
- **config.yml**: general parameters for auto-scalability and auto load-balance.

## Configure the experiment

Set the proper configuration parameters for the Auto-Scalability experiment on `auto_lb_workflow/config.yml`:


As an example:

```yml
# Global parameters
global:
  expid: a8og
  platform: marenostrum5 # Make sure it is consistent with your conf/platforms_*.conf
  transfer: mn5_transfer_node # Make sure it is consistent with your conf/platforms_*.conf
  modules: ESMValTool

toy-model:
  status: true
  nprocs: 3
  job_id: 17942580 # If using a toy model, make sure you have generated an interactive job id

# List of components
components:
  - COMP1
  - COMP2
  - COMP3

# Auto-Scalability configuration
autoscalability:
  COMP1: # Make sure it is consistent with the previously defined names of the components
    - 224
    - 448
    - 672
    - 896
    - 1120
  COMP2:
    - 224
    - 448
    - 672
    - 896
    - 1120
  COMP3:
    - 224
    - 448
    - 672
    - 896
    - 1120

# Prediction script configuration
prediction:
  num_configurations: 5 # Best N configurations the prediction script will produce
  tts_ratio: 0.5 # Prioritize Time-to-solution
  ets_ratio: 0.5 # Prioritize Energy-to-solution (must be 1-tts_ratio)
  max_nproc: 2000
  interpolation: quadratic
  show_plots: false
  nproc_step: 56
```

## If using the Toy Model, decide the number of components

The Toy Model currently supports two configurations: two and three components.

[Configure with 2 components](https://earth.bsc.es/gitlab/ces/hpc-for-es-team/toy-model#configuration-for-2-components)

[Configure with 3 components](https://earth.bsc.es/gitlab/ces/hpc-for-es-team/toy-model#configuration-for-3-components)

Set `config.yml` accordingly.

## If using the Toy Model, parameterize the individual components with real simulation conditions

To simulate the Toy Model with less-deterministic conditions similar to that of a real coupled model, change the value of `noise`, `irregular_ts_freq`, and `parallel_fraction`.

| Parameter           | Description                                                                                              | Range                 | Default value that deactivates condition | Recommended value |
|---------------------|----------------------------------------------------------------------------------------------------------|-----------------------|------------------------------------------|-------------------|
| `noise`             | Simulates variability by adding a ± random noise limit to the SYPD obtained from the scalability curve.    | `[0.0, 1.0]`          | `0.0`                                    | `0.1`             |
| `irregular_ts_freq` | Simulates synchronizations by adding the frequency at which a timestep will take x5 longer than usual.   | `[0, run_length_sec]` | `0`                                      | `5`               |
| `parallel_fraction` | Simulates Amdahl's Law by defining a parallel fraction to scale slower as number of processors increase. | `[0.0, 1.0]`          | `1.0`                                    | `0.9999`          |

Set these values for each component on `proj/toy-model/sources/ece3-toy-model/COMP*_toy_model.yaml`.

## Create the jobs

Run the script to create the jobs and dependencies for the auto-scalability workflow in MareNostrum 5.

```sh
chmod +x auto_lb_workflow/workflow-scripts/mn5/create_scalability_jobs_mn5.py
./auto_lb_workflow/workflow-scripts/mn5/create_scalability_jobs_mn5.py
```

## Set your model configuration

### In `conf/expdef_*.conf`

- CHUNKS = 2
- PROJECT_BRANCH = 1991-Porting_to_MN5

...

### In `conf/proj_*.conf`

- NEM_NUMPROC = ${MY_NEM_NPROC}
- IFS_NUMPROC = ${MY_IFS_NPROC}
- XIO_NUMPROC = 10

...

## Clone the sources

```sh
autosubmit create <EXPID> -np
```

The resulting job.conf should only contain the LOCAL_SETUP, SYNCHRONIZE, REMOTE_SETUP, SIM, POST_LUCIA, SCALABILITY and PREDICTION_SCRIPT jobs.

At this point, you should see something like this in the Autosubmit GUI (the status of all jobs being WAITING):

https://earth.bsc.es/autosubmittest/experiment/a8oo/graph

## Interactive Job

If you set `toy-model.status: true` you'll use [Python Toy Model](https://earth.bsc.es/gitlab/ces/hpc-for-es-team/toy-model) for development purposes, and you'll want to skip queues. An interactive session must be used. For this, open an SSH session on the HPC platform and create a Slurm interactive job.

For MareNostrum 5, use:

```
salloc -A bsc32 --time 02:00:00 --ntasks 32 --cpus-per-task 1 --nodes=1 --qos gp_debug --job-name auto-lb
```

and save your job_id on `toy-model.job_id` of the config file.

## Run and monitor the experiment

```sh
nohup autosubmit run <EXPID> &
tail -f nohup.out
```

Additional info:

### Meluxina
If you [followed the wiki](https://www.google.com/url?q=https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/Running-in-MeluXina%231st-login-to-meluxina&sa=D&source=editors&ust=1690458722794288&usg=AOvVaw2CC__vF5iMqTY5Md-NBSo9), you already have access to Meluxina passwordless and you should be able to run the experiment as usual.

### hpc2020
You must follow what descrived in [the wiki](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/Running-on-ECMWF-HPC2020). Then run normally.

## Check the results

When the experiment is finished, you will find the results in `auto_lb_workflow/data/`:

- `logs/` contains the fetched metrics from HPC scratch
- `scalability_{N, Coupled}.csv` has the computed scalability curves
- `prediction_script/nproc_config_0.yml` is the calculated optimal nprocs balance to be tested in the Load-Balance stage
- `prediction_script/img/` contains Prediction Script plots and visualization

# Auto-Load Balance

## Load Balance Overview

This document provides an overview of the `load_balance.py` script, a Python tool designed to optimize processor allocation across multiple components. The script implements a load balancing algorithm to maximize coupled simulation performance metrics: (SYPD - Simulated Years Per Day) while minimizing coupling costs (cpl_cost) and energy consumption (CHSY - Compute Hours per Simulated Year).

## Optimization Algorithm

- The script employs a **sypd_flattener load balancing (sypd_flattener_lb)** algorithm to redistribute processors dynamically:
  - **Objective**: Balance component simulation speeds by aligning SYPD values toward a target mean, reducing component waiting times and coupling costs.
  - **Methodology**: 
    - Sorts components by SYPD in descending order (faster components lose processors, slower ones gain).
    - Calculates the deviation (`sypd - target_sypd`) of each component’s coupling cost from the target (`target_sypd = sum(sypds) / len(sypds)`).
    - Adjusts processor counts using a step size computed dynamicaly as a fraction of total processors (`step_fraction`) or based on the previous iteration's change, scaled by SYPD deviation.
    - Ensures total processor count is preserved by adjusting the component with the largest absolute change.

## Stopping Condition

- **SYPD Variance Threshold**: The algorithm stops when the variance of SYPD across components for any member falls below a threshold (`sypd_variance_threshold * mean_sypd`). Changed from requiring all members to converge (previous version) to stopping if at least one member converges, reflecting a more flexible optimization strategy.
- **Minimum Step**: If no new configuration is found and the dynamic step size falls below `min_step`, the algorithm reverts to the current configuration.

## Key Metrics

From Lucia:

- **SYPD**: Measures simulation speed, optimized to be uniform across components.
- **CHSY**: Represents energy efficiency.
- **Cpl_cost**: Coupling cost, reduced by balancing processor allocation.

## Data Structures

- **Metrics**: A 2D matrix storing SYPD, CHSY, cpl_cost, nproc, fitness, and variance for each iteration and member.
- **Configuration Files**: `nproc_config_*.yml` logs processor counts; `variance_results_*.yml` tracks SYPD variance.

## Changes from the Previous Version

The current version introduces several scientific and practical enhancements over the initial version you shared:

- **Objective Function**:
  - **Previous**: Fitness, weighted combination of normalized SYPD and CHSY `(tts * sypd_f + ets * chsy_f)`, where `tts + ets = 1`. Did not allow to compare two different experiments.
  - **Current**: Variance, a more universal measurement that makes two experiments comparable. Does not rely on TTS or ETS anymore as this part was delegated to the Prediction Script.

- **Stopping Condition Adjustment**:
  - **Previous**: Stopped only when `min_step` was reached and no new configurations could be generated.
  - **Current**: Stops when at least one member converges, allowing earlier termination and resource savings. This shift improves efficiency in heterogeneous workloads where not all members need to optimize simultaneously.

- **Variance Tracking**:
  - **Previous**: No explicit variance computation or storage.
  - **Current**: Adds `variance` to the `coupled` dictionary in `metrics`, computed as SYPD variance per member, and saved in `variance_results_*.yml`. This enables monitoring convergence progress and refining the stopping condition.

- **Visualization Enhancements**:
  - **Previous**: Basic `create_lb_plot` showed configurations and fitness.
  - **Current**: 
    - `create_lb_plot` now includes variance display.
    - `create_metrics_plot` adds a row for variance alongside SYPD, CHSY, cpl_cost, and variance, using PCHIP interpolation for smoother trends. This provides a richer analysis of optimization dynamics.

- **Algorithm Robustness**:
  - **Previous**: Relied on a fixed `min_step` (14) and lacked detailed history matching feedback.
  - **Current**: Maintains `min_step` flexibility but integrates variance-based stopping, enhancing adaptability to varying workloads.

## Changelog

- **May 22, 2025**:
  - Added `sypd_variance_threshold` parameter. 
  - Variance saved in `variance_results_*.yml`.
  - Modified stopping condition in `lb` to halt if one member’s SYPD variance is below the threshold.
  - Updated `create_lb_plot` to display variance per configuration.
  - Enhanced `create_metrics_plot` with an additional row for variance visualization.
  - Removed commented-out `set_job_as_completed` calls in `min_max_lb` for cleaner code.
  - Removed `default_step` as it is now given as `step_fraction`, a fraction that adapts to the problem size.

- **Initial Version (Prior to May 22, 2025)**:
  - Implemented basic min-max load balancing with SYPD-based processor redistribution where only two components intervened.
  - Used all-members convergence for stopping, with `min_step` set to 14.
  - Included initial plotting and metric-saving functionality without variance tracking.

## Copy the experiment

For now, let's take the scalability experiment as a reference. SSH connect to the Hub (`bsceshub02.bsc.es`) and load Autosubmit.

```sh
ssh bsceshub02
module load autosubmit/3.15.18-foss-2021b-Python-2.7.18
autosubmit expid --copy a8oo --HPC marenostrum5 --description "Test Auto-EC-Earth MN5"
```

We got `a8oo`. Save your **EXPID**.

Go to the experiment rootdir and clone the **auto_lb_workflow** repo with submodules.

```sh
cd /esarchive/autosubmit/EXPID
git clone --recurse-submodules https://earth.bsc.es/gitlab/ces/hpc-for-es-team/auto_lb_workflow.git
```

Inside this repo you will find:

- **AS_jobs**: has the scripts for the new Autosubmit jobs (POST_LUCIA, SCALABILITY, PREDICTION_SCRIPT and LOAD_BALANCE).
- **workflow-scripts**: useful scripts to create the jobs and their dependencies among other things (`create_scalability_jobs`, `crate_lb_jobs`).
- **lucia-alternative**: Python script to get the performance metrics of coupled ESMs using Oasis3-MCT.
- **prediction-script**: tool to predict the best combination of processes to use for each component in a coupled run given the individual scalability curves.
- **config.yml**: general parameters for auto-scalability and auto load-balance.

## Configure the experiment

Set the proper configuration parameters for the Auto-Scalability experiment on `auto_lb_workflow/config.yml`:


As an example:

```yml
# Global parameters
global:
  expid: a8oo
  platform: marenostrum5 # Make sure it is consistent with your conf/platforms_*.conf
  transfer: mn5_transfer_node # Make sure it is consistent with your conf/platforms_*.conf
  modules: ESMValTool

toy-model:
  status: true
  nprocs: 3
  job_id: 17942580 # If using a toy model, make sure you have generated an interactive job id
  noise: 0.1
  irregular_ts_freq: 5
  parallel_fraction: 0.9999

# List of components
components:
  - COMP1
  - COMP2
  - COMP3

# Auto Load-Balance configuration
auto_lb:
  related_expid: a8og # The previously finished Salability experiment
  num_members: 5 # Make it consistent with the number of results generated by the Prediction Script
  max_lb_iterations: 40 # Limit iterations
  lb_method: min_max # LB method (for now only min_max)
  max_nproc: 8000
  show_plots: false
  tts: 0.8
  default_step: 56
  min_step: 14
```

## Create the jobs

Run the script to create the jobs and dependencies for the auto-scalability workflow in MareNostrum 5.

```sh
chmod +x auto_lb_workflow/workflow-scripts/mn5/create_lb_jobs_mn5.py
./auto_lb_workflow/workflow-scripts/mn5/create_lb_jobs_mn5.py
```

## Set your model configuration

### In `conf/expdef_*.conf`

- CHUNKS = 2
- PROJECT_BRANCH = 1991-Porting_to_MN5

...

### In `conf/proj_*.conf`

- NEM_NUMPROC = ${MY_NEM_NPROC}
- IFS_NUMPROC = ${MY_IFS_NPROC}
- XIO_NUMPROC = 10

...

## Clone the sources

```sh
autosubmit create <EXPID>
```

The resulting job.conf should only contain the LOCAL_SETUP, SYNCHRONIZE, REMOTE_SETUP, SIM, POST_LUCIA, SCALABILITY and PREDICTION_SCRIPT jobs.

At this point, you should see something like this in the Autosubmit GUI (the status of all jobs being WAITING):

https://earth.bsc.es/autosubmittest/experiment/a8oo/graph

## Run and monitor the experiment

```sh
nohup autosubmit run <EXPID> &
tail -f nohup.out
```

Additional info:

### Meluxina
If you [followed the wiki](https://www.google.com/url?q=https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/Running-in-MeluXina%231st-login-to-meluxina&sa=D&source=editors&ust=1690458722794288&usg=AOvVaw2CC__vF5iMqTY5Md-NBSo9), you already have access to Meluxina passwordless and you should be able to run the experiment as usual.

### hpc2020
You must follow what descrived in [the wiki](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/Running-on-ECMWF-HPC2020). Then run normally.

## Check the results

When the experiment is finished, you will find the results in `auto_lb_workflow/data/`:

- `logs/` contains the fetched metrics from HPC scratch
- `{chsy, cp_cost, sypd}_results_N.yml` metrics
- `fitness_results_N.yml` computed fitness (optimality metric)
- `nproc_config_N.yml` process configuration tested at each iteration
- `current_iteration.yml` current LB iteration
- `graph_lb_N.png` plots with the evolution of the metrics and process allocation
- `graph_metrics_N.png` table of the metrics and process allocation

![](graph_lb_example.png)
![](graph_metrics_example.png)
