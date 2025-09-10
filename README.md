# Table of contents <!-- omit in toc -->
[TOC]

# Useful links
General wiki porting auto-ecearth3:
- [Running on MeluXina](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/Running-in-MeluXina)
- [Running on hpc2020](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/Running-on-ECMWF-HPC2020)

Work done for MareNostrum 5:
- [mn5_cores](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/mn5_cores)

Work done for MareNostrum 4:
- [MN4_cores](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/mn4_cores)
- [MN4_scalability](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/Scalability%20study%20for%20EC%20Earth%20components)
- [Old method to solve the load-balance](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/Balancing-EC-Earth-components)


Additional resources:
- [Autosubmit GUI](https://earth.bsc.es/autosubmitapp/)
- [Auto-lb-workflow](https://earth.bsc.es/gitlab/ces/hpc-for-es-team/auto_lb_workflow)
- [Lucia-alternative](https://earth.bsc.es/gitlab/es/lucia-alternative)
- [Prediction-script](https://earth.bsc.es/gitlab/ces/hpc-for-es-team/auto_lb_prediction_script)
- [Toy Model](https://earth.bsc.es/gitlab/ces/hpc-for-es-team/toy-model)
- [Coupling workshop presentation (Auto-lb)](https://docs.google.com/presentation/d/1-ntfqM1j_omgDtvXoXupXXEpHZJnckdjeXRO-b0vk98/edit?usp=sharing)

# Auto-Load Balance

## Overview

Auro Load-Balance Workflow is a Python tool designed to optimize processor allocation across multiple components on a coupled Earth System Model. The script implements a load balancing algorithm to optimize the coupled simulation performance metrics: maximize Simulated Years Per Day (SYPD) while  energy-related  Core Hours per Simulated Year (CHSY), minimizing coupling cost among the components, according to the user-defined time-to-solution or energy-to-solution requirements.

Compatible with Autosubmit 3 and 4, can be interfaced with other workflow managers.

AMIP Toy Model available for test and debug.

### Optimizers

As of now, two optimizers are available for use:
- Function Fit
- Min-Max

### Key Metrics

From Lucia:

- **SYPD**: Measures simulation speed, optimized to be uniform across components.
- **CHSY**: Represents energy efficiency.
- **Cpl_cost**: Coupling cost, reduced by balancing processor allocation.

## Instructions

These steps assume you are using Autosubmit 4 as the workflow manager, MareNostrum 5 as the HPC platform, and EC-Earth 4 as the model to be balanced.

### Copy the experiment

Choose an already existing experiment that you want to balance and create a copy:

```sh
ssh bsceshub03
module load autosubmit/4.1.15-conda
autosubmit expid --copy a8oo --HPC marenostrum5 --description "Test Auto-EC-Earth MN5"
```

### Clone Auto Load-Balance Workflow

We got `a9bb`. Save your **EXPID**.

Go to the experiment rootdir and clone the **auto_lb_workflow** repo with submodules.

```sh
cd /esarchive/autosubmit/<EXPID>
git clone --recurse-submodules https://earth.bsc.es/gitlab/ces/hpc-for-es-team/auto_lb_workflow.git
```

Inside this repo you will find:

- **assets/**: images and other assets for documentation.
- **deps/**: dependencies required by the program, imported as git submodules.
- **scripts/**: any script needed at any part of the execution, such as creating the job structure or launching the whole Auto-LB Workflow from the workflow manager.
- **src/**: source code (Python).
- **test/**: test scripts and sample data for testing specific parts, such as a balancer.
- **config.yml**: user-defined general configuration parameters for the balancer.

### Configure the experiment

Set the proper configuration parameters for the Auto-Scalability experiment on `auto_lb_workflow/config.yml`:


As an example:

```yml
# Global parameters
global:
  modules: ESMValTool pydantic NCO

toy-model:
  status: false
  job_id: 26543688

# List of components
components:
  - COMP1
  - COMP2
  - COMP3

# Define components with initial scalability configuration
scalability:
  COMP1:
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

# Auto Load-Balance configuration
auto_lb:
  # related_expid: a90u
  num_samples: 5
  max_lb_iterations: 15
  lb_method: function_fit
  min_nproc: 112
  max_nproc: 3360
  show_plots: true
  tts: 0.6
  min_step: 28
  default_step: 112
  step_fraction: 0.05
  sypd_variance_threshold: 0.01
```

### If using the Toy Model, decide the number of components

Generate the component data and communication template for the number of components that you need.

[Instructions](https://earth.bsc.es/gitlab/ces/hpc-for-es-team/toy-model#usage)

Set `config.yml` accordingly.

### If using the Toy Model, parameterize the individual components with real simulation conditions

To simulate the Toy Model with less-deterministic conditions similar to that of a real coupled model, change the value of `noise`, `irregular_ts_freq`, and `parallel_fraction`.

| Parameter           | Description                                                                                              | Range                 | Default value that deactivates condition | Recommended value |
|---------------------|----------------------------------------------------------------------------------------------------------|-----------------------|------------------------------------------|-------------------|
| `noise`             | Simulates variability by adding a ± random noise limit to the SYPD obtained from the scalability curve.    | `[0.0, 1.0]`          | `0.0`                                    | `0.1`             |
| `irregular_ts_freq` | Simulates synchronizations by adding the frequency at which a timestep will take x5 longer than usual.   | `[0, run_length_sec]` | `0`                                      | `5`               |
| `parallel_fraction` | Simulates Amdahl's Law by defining a parallel fraction to scale slower as number of processors increase. | `[0.0, 1.0]`          | `1.0`                                    | `0.9999`          |

Set these values for each component on `proj/toy-model/sources/ece3-toy-model/COMP*_toy_model.yaml`.

### Create the jobs

Run the script to create the jobs and dependencies for the auto-scalability workflow in MareNostrum 5.

```sh
chmod +x auto_lb_workflow/scripts/create_lb_jobs_mn5.py 
./auto_lb_workflow/scripts/create_lb_jobs_mn5.py 
```

### Set your model configuration

#### In `conf/expdef_*.conf`

- CHUNKS = 2
- PROJECT_BRANCH = 1991-Porting_to_MN5

...

#### In `conf/proj_*.conf`

- NEM_NUMPROC = ${MY_NEM_NPROC}
- IFS_NUMPROC = ${MY_IFS_NPROC}
- XIO_NUMPROC = 10

...

### Clone the sources

```sh
autosubmit create <EXPID>
```

At this point, you should see something like this in the Autosubmit GUI (the status of all jobs being WAITING):

https://earth.bsc.es/autosubmittest/experiment/a8oo/graph

### Run and monitor the experiment

```sh
nohup autosubmit run <EXPID> &
tail -f nohup.out
```

Additional info:

**Meluxina**

If you [followed the wiki](https://www.google.com/url?q=https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/Running-in-MeluXina%231st-login-to-meluxina&sa=D&source=editors&ust=1690458722794288&usg=AOvVaw2CC__vF5iMqTY5Md-NBSo9), you already have access to Meluxina passwordless and you should be able to run the experiment as usual.

**hpc2020**

You must follow what descrived in [the wiki](https://earth.bsc.es/gitlab/es/auto-ecearth3/-/wikis/Running-on-ECMWF-HPC2020). Then run normally.

### Check the results

When the experiment is finished, you will find the results in `auto_lb_workflow/out/`:

- `logs/` contains the fetched metrics from HPC scratch
- `{chsy, cp_cost, sypd}_results_N.yml` metrics
- `fitness_results_N.yml` computed fitness (optimality metric)
- `nproc_config_N.yml` process configuration tested at each iteration
- `current_iteration.yml` current LB iteration
- Graphs: depending on the chosen optimizer

![](assets/graph_lb_example.png)
![](assets/graph_metrics_example.png)

# Auto-Scalability

A particular case of Auto Load-Balance.

TODO