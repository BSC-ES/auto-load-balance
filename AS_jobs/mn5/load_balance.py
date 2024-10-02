#!/shared/earth/easybuild/rocky/8.4/x86_64/software/ESMValTool/2.11.0/bin/python

#
# TODO: Description
#

import yaml, csv, os, subprocess, re
import pandas as pd
# import numpy as np


# Autosubmit environment variables
EXPID = str("a7py")
NUMCHUNKS = int("2")
NUMMEMBERS = int("5")
DATELIST = str("20000101")
HPCUSER = str("bsc335617")
HPCHOST = str("glogin1.bsc.es")
HPCROOTDIR = str("/gpfs/scratch/bsc32/bsc335617/a7py")
ROOTDIR = str("/esarchive/autosubmit/a7py")

# Globals
AUTOLBDATADIR = f"{ROOTDIR}/auto_lb_data"
LUCIADIR = f"{ROOTDIR}/lucia_logs_lb"

# TODO: how to get this parameter
TOY_MODEL = True

class UnknownComponent(Exception):
    pass

def load_metrics(ci, member, components):
    acc_sypd = dict()
    acc_chsy = dict()
    acc_cpl_cost = dict()

    for chunk in range(1, NUMCHUNKS + 1):
        table_file = f"{LUCIADIR}/lucia_logs_{ci}_{member}_{chunk}/lucia_lite_results/table.csv"

        # Get the header of the table and convert it to an array with the column names
        with open(table_file, 'r') as file:
            reader = csv.reader(file)

            table_columns = next(reader)  # Get the header of the table
            lines = list(reader)
            num_lines = len(lines) + 1  # Total number of lines - 2 (header and Coupled)
        
        print(f"table_columns {table_columns}")
        print(f"num_lines {num_lines}")

        # Iterate through each component
        for line_number in range(1, num_lines):  # Skip header, keep the tail with the coupled run metrics
            values = lines[line_number - 1]
            print(f"values {values}")

            # Get the component name from the first column and store it in an array
            k = values[0]
            
            if k not in components:
                raise UnknownComponent(f""" Component "{k}" from lucia_logs is not defined in the configuration YAML. """)
            
            if chunk == 1:
                acc_sypd[k] = 0
                acc_chsy[k] = 0
                acc_cpl_cost[k] = 0
            
            # Get the SYPD, CHSY and cpl_cost (partial coupling cost) for each component and accumulate the value for each chunk
            acc_sypd[k] += float(values[7])
            acc_chsy[k] += float(values[8])
            acc_cpl_cost[k] += float(values[9])
    
    print(f"acc_sypd {acc_sypd}")
    print(f"acc_chsy {acc_chsy}")
    print(f"acc_cpl_cost {acc_cpl_cost}")

    first = True

    # Compute the average of the Chunks for each component
    components_sypd = dict()
    components_chsy = dict()
    components_cpl_cost = dict()

    min_cpl_component = str()
    max_cpl_component = str()
    min_cpl_cost = float()
    max_cpl_cost = float()


    for k in components:
        components_sypd[k] = acc_sypd[k] / NUMCHUNKS
        components_chsy[k] = acc_chsy[k] / NUMCHUNKS
        components_cpl_cost[k] = acc_cpl_cost[k] / NUMCHUNKS

        # Get the slowest and fastest components ignoring the Coupled stats
        if (k.lower() != "coupled") and (k.lower() != "rnfmap"):
            if first:
                min_cpl_component = k
                max_cpl_component = k
                min_cpl_cost = components_cpl_cost[k]
                max_cpl_cost = components_cpl_cost[k]
                first = False
            else:
                if components_cpl_cost[k] < min_cpl_cost:
                    min_cpl_component = k
                    min_cpl_cost = components_cpl_cost[k]
                elif components_cpl_cost[k] > max_cpl_cost:
                    max_cpl_component = k
                    max_cpl_cost = components_cpl_cost[k]

    print(f"FINAL load_metrics")
    print(f"Component with max cpl cost for member {member}: {max_cpl_component} {max_cpl_cost}")
    print(f"Component with min cpl cost for member {member}: {min_cpl_component} {min_cpl_cost}")
    return min_cpl_component, max_cpl_component, components_sypd, components_chsy, components_cpl_cost

def lookup_history(nprocs_data, member, ci, candidate_nproc_min_cpl, candidate_nproc_max_cpl, min_cpl_component, max_cpl_component):
    # Is match with previous nproc configuration?
    match = False

    # Check if the new candidate config was not assigned on the same iteration
    for m in range(member):
        if (candidate_nproc_min_cpl[m] == candidate_nproc_min_cpl[member]) and (candidate_nproc_max_cpl[m] == candidate_nproc_max_cpl[member]):
            match = True

    # Check that this config was not assigned in an old lb iteration
    # Loop on previous iterations
    for i in range(ci + 1):
        # Loop all members
        for m in range(NUMMEMBERS):
            # Check if the new coupled nproc config matches with any of the ones triied before    
            if (candidate_nproc_min_cpl[member] == nprocs_data[i][min_cpl_component][m]) and (candidate_nproc_max_cpl[member] == nprocs_data[i][max_cpl_component][m]):  
                match = True
    
    return match

def get_fitness(ci, performance_results, TTS_ratio, ETS_ratio):
    # Initialize variables
    min_sypd = 0
    max_sypd = 0
    min_chsy = 0
    max_chsy = 0

    # Loop on previous iterations
    for i in range(ci + 1):
        for m in range(NUMMEMBERS):
            sypd = performance_results[f"Coupled_SYPD_{i}"][m]
            chsy = performance_results[f"Coupled_CHSY_{i}"][m]
            print(f"sypd {sypd}")
            print(f"chsy {chsy}")
            if (i == 0) and (m == 0):
                min_sypd = max_sypd = sypd
                min_chsy = max_chsy = chsy
            else:
                min_sypd = min(min_sypd, sypd)
                max_sypd = max(max_sypd, sypd)
                min_chsy = min(min_chsy, chsy)
                max_chsy = max(max_chsy, chsy)

    # MinMax normalization for all tests and computing the fitness
    # Loop on previous iterations
    for i in range(ci + 1):
        str_fitness = []
        for m in range(NUMMEMBERS):
            sypd = performance_results[f"Coupled_SYPD_{i}"][m]
            chsy = performance_results[f"Coupled_CHSY_{i}"][m]
            sypd_n = (sypd - min_sypd) / (max_sypd - min_sypd)
            chsy_n = 1 - (chsy - min_chsy) / (max_chsy - min_chsy)
            f = sypd_n * TTS_ratio + chsy_n * ETS_ratio
            str_fitness.append((round(f, 4)))
        
        print(f"str_fitness {str_fitness}")

        fitness_dic = dict()
        fitness_dic[f"fitness_{i}"] = str_fitness
        
        # Save fitness results into a file
        with open(f"{AUTOLBDATADIR}/fitness_results_{i}.yaml", 'w') as file:
            yaml.dump(fitness_dic, file, default_flow_style = False)

    # Load the new fitness values
    fitness_results = dict()
    for i in range(ci + 1):
        with open(f"{AUTOLBDATADIR}/fitness_results_{i}.yaml", 'r') as file:
            fitness_results = fitness_results | yaml.safe_load(file) # Append dict to dict

    print(f"fitness_results {fitness_results}")
    
    return fitness_results

def load_configuration():
    """
    Load configuration parameters defined by the user.
    """
     # Get components name to create the metrics dictionary
    with open(f"{AUTOLBDATADIR}/components.yaml", encoding="utf8") as f:
        content = yaml.safe_load(f)
    
    return content["components"] + ["Coupled"], content["tts_ratio"], content["ets_ratio"], content["default_step"], content["min_step"]

def load_current_lb_iteration() -> int:
    """
    Load current lb iteration.
    """
    with open(f"{AUTOLBDATADIR}/current.lb.iteration", 'r', encoding="utf8") as f:
        ci = int(f.read())

    return ci, ci+1, ci-1

def load_nprocs_data(ci: int, ni: int) -> list:
    """
    Load number of processes.
    """
    # Create data structure to contain nprocs
    nprocs_data = list(range(ni + 1))

    # Load nproc values from all iterations
    for i in range(ci + 1):
        with open(f"{AUTOLBDATADIR}/nproc_config_{i}.yaml", 'r') as file:
            nprocs_data[i] = yaml.safe_load(file)

    # Define next iteration structure (fill with data that will be replaced)
    with open(f"{AUTOLBDATADIR}/nproc_config_{ci}.yaml", 'r') as file:
        nprocs_data[ni] = yaml.safe_load(file)

    return nprocs_data

def main():

    # Autosubmit environment variables
    print(f"EXPID: {EXPID}")
    print(f"NUMCHUNKS: {NUMCHUNKS}")
    print(f"NUMMEMBERS: {NUMMEMBERS}")
    print(f"DATELIST: {DATELIST}")
    print(f"HPCUSER: {HPCUSER}")
    print(f"HPCHOST: {HPCHOST}")
    print(f"HPCROOTDIR: {HPCROOTDIR}")
    print(f"ROOTDIR: {ROOTDIR}")
    print(f"AUTOLBDATA: {AUTOLBDATADIR}")

    # Get parameters
    components, tts_ratio, ets_ratio, default_step, min_step = load_configuration()
    print(f"components {components}")

    # Get current.lb.iteration (and next, previous iterations)
    ci, ni, pi = load_current_lb_iteration()

    # Get number of processes
    nprocs_data = load_nprocs_data(ci, ni)

    # Couter to store the number of members for which a new nproc configuration could not be found.
    # If equals to nMembers --> exit auto-lb method
    num_members_without_new_config = 0
    members_without_new_config = list()
    jobs_to_set_as_completed = str()

    candidate_nproc_min_cpl = list([0] * NUMMEMBERS)
    candidate_nproc_max_cpl = list([0] * NUMMEMBERS)
    coupled_sypd_ci = list([0] * NUMMEMBERS)
    coupled_chsy_ci = list([0] * NUMMEMBERS)
    coupled_cost_ci = list([0] * NUMMEMBERS)

    print(f"nprocs_data {nprocs_data}")

    # Main loop: Iterate over each one of the members
    for member in range(NUMMEMBERS):
        print(f"member {member}")
        
        min_cpl_component, max_cpl_component, components_sypd, components_chsy, components_cpl_cost = load_metrics(ci, member, components)

        # Set the step to use, based on the one used in the previous iteration by the same member from the first component
        step = default_step if ci == 0 else abs(nprocs_data[ci][components[0]][member] - nprocs_data[pi][components[0]][member])
        print(f"step {step}")

        candidate_nproc_min_cpl[member] = nprocs_data[ci][min_cpl_component][member]
        candidate_nproc_max_cpl[member] = nprocs_data[ci][max_cpl_component][member]

        # Get the SYPD and CHSY of the current iteration
        coupled_sypd_ci[member] = round(components_sypd["Coupled"], 2)
        coupled_chsy_ci[member] = round(components_chsy["Coupled"])
        coupled_cost_ci[member] = round(components_cpl_cost["Coupled"], 2)

        # While a new nproc configurations has not been assigned (done) and the step to use is greater than min_step, look for new configurations not used in the past (new_nproc_config_found)
        found = False

        # While to find the new nproc config for the current member
        while (found == False) and (step >= min_step):
            candidate_nproc_min_cpl[member] += step
            candidate_nproc_max_cpl[member] -= step

            print(f"candidate_nproc_min_cpl[member] {[member]} {candidate_nproc_min_cpl[member]}")
            print(f"candidate_nproc_max_cpl[member] {[member]} {candidate_nproc_max_cpl[member]}")

            # Check if the candidate nproc configuration has been already tested in the past
            match = lookup_history(nprocs_data, member, ci, candidate_nproc_min_cpl, candidate_nproc_max_cpl, min_cpl_component, max_cpl_component)
            print(f"match {match}")
            
            # If it is a new configuration, go on
            if match == False:
                print(nprocs_data[ni][min_cpl_component][member])


                nprocs_data[ni][min_cpl_component][member] = candidate_nproc_min_cpl[member]
                nprocs_data[ni][max_cpl_component][member] = candidate_nproc_max_cpl[member]
                found = True
            
            # If it is not a new configuration, reduce the step and try again
            else:
                step /= 2

        print(f"nprocs_data {nprocs_data}")
        print(f"nprocs_data[ni] {nprocs_data[ni]}")
        print(f"step {step}")

        # If could NOT find a new configuration for this member, use the previous nproc config and increment the num_members_without_new_config counter
        print(f"found {found}")
        if found == False:
            print(f"Could not find a new configuration for lb iteration {ni} member {member}")
            nprocs_data[ni][min_cpl_component][member] = candidate_nproc_min_cpl[member]
            nprocs_data[ni][max_cpl_component][member] = candidate_nproc_max_cpl[member]

            num_members_without_new_config += 1
            print(f"num_members_without_new_config {num_members_without_new_config}")

            members_without_new_config.append(member)
            print(f"members_without_new_config {members_without_new_config}")

            tmp_job_name = str()
            for chunk in range(1, NUMCHUNKS + 1):
                for sdate in DATELIST.split():
                    tmp_job_name = f"{EXPID}_{sdate}_fc{member:02d}_{chunk}_SIM_{ni}_{member}"
                
                jobs_to_set_as_completed += f"{tmp_job_name}   COMPLETED\n"

    # Save the current SYPD and CHSY to a file
    performance_metrics_yaml = {
        f"coupled_sypd_{ci}": coupled_sypd_ci,
        f"coupled_chsy_{ci}": coupled_chsy_ci,
        f"coupled_cost_{ci}": coupled_cost_ci
    }

    print(f"performance_metrics_yaml {performance_metrics_yaml}")

    with open(f"{AUTOLBDATADIR}/performance_results_{ci}.yaml", 'w') as file:
        yaml.dump(performance_metrics_yaml, file, default_flow_style = False)

    # Load all performance metrics before updating the fitness
    performance_results = dict()
    for i in range(ci + 1):
        with open(f"{AUTOLBDATADIR}/performance_results_{i}.yaml", 'r') as file:
            performance_results = performance_results | yaml.safe_load(file) # Append dict to dict

    print(f"performance_results {performance_results}")

    # Update the fitness results with the new performance metrics
    fitness_results = get_fitness(ci, performance_results, TTS_ratio, ETS_ratio)

    # If it was not possible to find at least 1 new configuration to test, print the best result and stop the workflow
    if num_members_without_new_config == NUMMEMBERS:
        print("""
            ################################
            Warning!! Not possible to find new configurations in any of the members. 
            Exiting the auto-lb method....\n
        """)

        # Get the best config (max fitness) id (lb_iter and member)
        max_fitness = fitness_results[f"fitness_0"][0]
        max_iter = 0
        max_mem = 0

        for i in range(ci + 1):
            for m in range(NUMMEMBERS):
                fitness = fitness_results[f"fitness_{i}"][m]
                if fitness > max_fitness:
                    max_fitness = fitness
                    max_iter = i
                    max_mem = m

        # Get the best configuration metrics
        best_sypd = performance_results[f"Coupled_SYPD_{max_iter}"][max_mem]
        best_chsy = performance_results[f"Coupled_CHSY_{max_iter}"][max_mem]
        best_cpl_c = performance_results[f"Coupled_cost_{max_iter}"][max_mem]
        
        print(f"best_sypd {best_sypd}")
        print(f"best_chsy {best_chsy}")
        print(f"best_cpl_c {best_cpl_c}")
        
        print(f"""
            ----------------------------------------------------------------------------"
            echo "The best configuration has been found (TTS={TTS_ratio}, ETS={ETS_ratio}):"
        """)

        c_best_nproc = 0

        for k in components:
            if (k == "Coupled") or (k == "RNFMAP"):
                continue
            
            c_best_nproc_key = f"{k}_NPROC_{ci}"
            print(f"c_best_nproc_key {c_best_nproc_key}")

            c_best_nproc = nprocs_data.get(c_best_nproc_key, [])[max_mem]
            print(f"c_best_nproc {c_best_nproc}")

        # Stop the workflow without stopping the experiment by setting the next iteration status to SUSPENDED
        for m in range(NUMMEMBERS):
            for sdate in DATELIST.split():
                tmp_job_name = f"{EXPID}_{sdate}_fc{m:02d}_1_SIM_{ni}_{m}"
                with open(f"pkl/updated_list_{EXPID}.txt", 'a') as file: # append
                    file.write(f"{tmp_job_name} SUSPENDED\n")

        # TODO: Create a plot using dot (graphviz)
        # create_plot
    
    # If a new configuration has been found print it to a file and replace the nprocs on the jobs.conf file
    else:
        # Save the next nproc configurations to a file
        # Filter keys by their ending value
        nproc_next_filtered = {k: v for k, v in nprocs_data.items() if int(k.split('_')[-1]) == ni}
        with open(f"{AUTOLBDATADIR}/nproc_config_{ni}.yaml", 'w') as file:
            yaml.dump(nproc_next_filtered, file, default_flow_style = False)
        
        jobs_conf_file = f"{ROOTDIR}/conf/jobs_{EXPID}.conf"
        
        # Replace the new nprocs to use in jobs.conf
        for m in range(NUMMEMBERS):
            total_nproc = 0
            for k in components:
                if (k == "Coupled") or (k == "RNFMAP"):
                    continue
                
                component_next_nproc = nprocs_data[f"{k}_NPROC_{ni}"][m]
                print(f"component_next_nproc {component_next_nproc}")

                # TODO: use Python's text replacement tools
                subprocess.Popen(f""" sed -i "s/{k}_nprocs_{ni}_{m}/{component_next_nproc}/g" {jobs_conf_file} """, shell = True, stdout = subprocess.PIPE, stderr = subprocess.PIPE).communicate()
                
                total_nproc += component_next_nproc

            # Set nprocs to allocate for the run
            # TODO: use Python's text replacement tools
            if TOY_MODEL:
                subprocess.Popen(f""" sed -i "s/total_nproc_{ni}_{m}/{10}/g" {jobs_conf_file} """, shell = True, stdout = subprocess.PIPE, stderr = subprocess.PIPE).communicate()
            else:
                subprocess.Popen(f""" sed -i "s/total_nproc_{ni}_{m}/{total_nproc}/g" {jobs_conf_file} """, shell = True, stdout = subprocess.PIPE, stderr = subprocess.PIPE).communicate()

        # Set jobs that whould repeat a configuration to completed
        with open(f"{ROOTDIR}/pkl/updated_list_{EXPID}.txt", 'w') as file:
            file.write(f"{jobs_to_set_as_completed}")
        
        print(f"jobs_to_set_as_completed {jobs_to_set_as_completed}")

        # Update the current iteration
        with open(f"{AUTOLBDATADIR}/current.lb.iteration", 'w') as file:
            file.write(f"{ni}")

    # Remove runtime directories
    for m in range(NUMMEMBERS):
        remove_runtime = True
        for member_as_completed in members_without_new_config:
            if m == member_as_completed:
                remove_runtime = False
        
        # TODO: use Python's ssh libs
        # TODO: fix: generalize SDATE
        if remove_runtime:
            subprocess.Popen(f""" ssh {HPCUSER}@{HPCHOST} "rm --recursive --force {HPCROOTDIR}/{DATELIST.split()[0]}/fc{int(m):02d}/runtime" """, shell = True, stdout = subprocess.PIPE, stderr = subprocess.PIPE).communicate()


    print("\nFINAL STATS")
    print(f"nprocs_data {nprocs_data}")
    print(f"performance_results {performance_results}")
    print(f"jobs_to_set_as_completed {jobs_to_set_as_completed}")
    print(f"candidate_nproc_min_cpl {candidate_nproc_min_cpl}")
    print(f"candidate_nproc_max_cpl {candidate_nproc_max_cpl}")
    print(f"coupled_sypd_ci {coupled_sypd_ci}")
    print(f"coupled_chsy_ci {coupled_chsy_ci}")
    print(f"coupled_cost_ci {coupled_cost_ci}")

    # 1/0


if __name__ == '__main__':
    main()


print("LOAD_BALANCE.py End")
