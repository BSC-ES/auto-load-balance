#
# TODO: Description
#

import yaml, csv, os, subprocess, re
# import pandas as pd
# import numpy as np


# Autosubmit environment variables
EXPID = str("%EXPID%")
NUMCHUNKS = int("%NUMCHUNKS%")
NUMMEMBERS = int("%NUMMEMBERS%")
DATELIST = str("%DATELIST%")
HPCUSER = str("%HPCUSER%")
HPCHOST = str("%HPCHOST%")
HPCROOTDIR = str("%HPCROOTDIR%")
ROOTDIR = str("%CURRENT_ROOTDIR%")

# Globals
AUTOLBDATADIR = f"{ROOTDIR}/auto_lb_data"

# TODO: passar a var entorn
TOY_MODEL = False


def get_performance_metrics(lucia_dir, ci, member, current_nproc_config_file):
    acc_sypd = dict()
    acc_chsy = dict()
    acc_cpl_cost = dict()

    # TODO: component names should not come from this csv
    components_name = list()

    for chunk in range(1, NUMCHUNKS + 1):
        table_file = f"{lucia_dir}/lucia_logs_{ci}_{member}_{chunk}/lucia_lite_results/table.csv"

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
                component_name = values[0]

                if chunk == 1:
                    components_name.append(component_name)
                    acc_sypd[component_name] = 0
                    acc_chsy[component_name] = 0
                    acc_cpl_cost[component_name] = 0
                
                print(f"component_name {component_name}")

                # Get the SYPD, CHSY and cpl_cost (partial coupling cost) for each component and accumulate the value for each chunk
                acc_sypd[component_name] += float(values[7])
                acc_chsy[component_name] += float(values[8])
                acc_cpl_cost[component_name] += float(values[9])
    
    print(f"components_name {components_name}")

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
    min_cpl_cost = str()
    max_cpl_cost = str()

    for component_name in components_name:
        components_sypd[component_name] = acc_sypd[component_name] / NUMCHUNKS
        components_chsy[component_name] = acc_chsy[component_name] / NUMCHUNKS
        components_cpl_cost[component_name] = acc_cpl_cost[component_name] / NUMCHUNKS

        # Get the slowest and fastest components ignoring the Coupled stats
        if (component_name != "Coupled") and (component_name != "RNFMAP"):
            if first:
                min_cpl_component = component_name
                max_cpl_component = component_name
                min_cpl_cost = components_cpl_cost[component_name]
                max_cpl_cost = components_cpl_cost[component_name]
                first = False
            else:
                if components_cpl_cost[component_name] < min_cpl_cost:
                    min_cpl_component = component_name
                    min_cpl_cost = components_cpl_cost[component_name]
                elif components_cpl_cost[component_name] > max_cpl_cost:
                    max_cpl_component = component_name
                    max_cpl_cost = components_cpl_cost[component_name]
                

    print(f"FINAL get_performance_metrics")
    print(f"Component with max cpl cost for member {member}: {max_cpl_component} {max_cpl_cost}")
    print(f"Component with min cpl cost for member {member}: {min_cpl_component} {min_cpl_cost}")

    return components_name, min_cpl_component, max_cpl_component, components_sypd, components_chsy, components_cpl_cost

    # TODO: not needed prob.
    # # Get the number of processes for each component by reading the nproc_config file
    # with open(current_nproc_config_file, 'r') as file:
    #     exec(file.read())

    # ?????
    # components_nproc = {}
    # for component_name in components_name:
    #     components_nproc[component_name] = eval(f"{component_name}_nprocs_{ci}")
    # /?????


def lookup_history(nprocs_data, member, ci, candidate_nproc_min_cpl, candidate_nproc_max_cpl, min_cpl_component, max_cpl_component):
    is_match_with_previous_nproc_configuration = False

    # Check if the new candidate config was not assigned on the same iteration
    for m in range(member):
        if (candidate_nproc_min_cpl[m] == candidate_nproc_min_cpl[member]) and (candidate_nproc_max_cpl[m] == candidate_nproc_max_cpl[member]):
            is_match_with_previous_nproc_configuration = True

    # Check that this config was not assigned in an old lb iteration
    # Loop on previous iterations
    for i in range(ci + 1):
        # Loop all members
        for m in range(NUMMEMBERS):
            previous_nproc_min_cpl = nprocs_data[f"{min_cpl_component}_NPROC_{i}"][m]
            previous_nproc_max_cpl = nprocs_data[f"{max_cpl_component}_NPROC_{i}"][m]
            print(f"previous_nproc_min_cpl: {previous_nproc_min_cpl}")
            print(f"previous_nproc_max_cpl: {previous_nproc_max_cpl}")
            # Check if the new coupled nproc config matches with any of the ones triied before    
            if (candidate_nproc_min_cpl[member] == previous_nproc_min_cpl) and (candidate_nproc_max_cpl[member] == previous_nproc_max_cpl):  
                is_match_with_previous_nproc_configuration = True
    
    return is_match_with_previous_nproc_configuration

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

    # Parameters
    TTS_ratio = 0.5
    ETS_ratio = 0.5
    default_step = 4
    min_step = 1
    processes_per_node = 112

    jobs_conf_file = f"{ROOTDIR}/conf/jobs_{EXPID}.conf"
    lucia_dir = f"{ROOTDIR}/lucia_logs_lb"

    # Get current.lb.iteration and the paths to the metrics
    ci = open(f"{AUTOLBDATADIR}/current.lb.iteration", 'r').read()
    ci = int(ci)
    current_nproc_config_file = f"{AUTOLBDATADIR}/nproc_config_{ci}.yaml"
    performance_metrics_file = f"performance_results_{ci}"

    print(f"ci: {ci}")
    print(f"current_nproc_config_file: {current_nproc_config_file}")
    print(f"performance_metrics_file: {performance_metrics_file}")

    # Next iteration
    ni = ci + 1
    new_nproc_config_file = f"nproc_config_{ni}"

    # Previous iteration
    pi = ci - 1
    
    # Create data structure to contain nprocs
    nprocs_data = dict()

    # Load nproc values from all iterations
    for i in range(ci + 1):
        with open(f"{AUTOLBDATADIR}/nproc_config_{i}.yaml", 'r') as file:
            nprocs_data = nprocs_data | yaml.safe_load(file) # Append dict to dict

    print(f"nprocs_data {nprocs_data}")

    # Get the number of components: extract the unique COMP prefixes
    components_set = set()
    for key in nprocs_data.keys():
        prefix = key.split('_')[0]
        components_set.add(prefix)

    # Get the number of unique COMP entries
    number_of_components = len(components_set)

    print(f"number_of_components: {number_of_components}")

    # Couter to store the number of members for which a new nproc configuration could not be found.
    # If equals to nMembers --> exit auto-lb method
    num_members_without_new_config = 0
    members_without_new_config = list()
    jobs_to_set_as_completed = str()

    candidate_nproc_min_cpl = list([0] * NUMMEMBERS)
    candidate_nproc_max_cpl = list([0] * NUMMEMBERS)
    Coupled_SYPD_ci = list([0] * NUMMEMBERS)
    Coupled_CHSY_ci = list([0] * NUMMEMBERS)
    Coupled_cost_ci = list([0] * NUMMEMBERS)

    # Main loop: Iterate over each one of the members
    for member in range(NUMMEMBERS):
        print(f"member {member}")
        
        components_name, min_cpl_component, max_cpl_component, components_sypd, components_chsy, components_cpl_cost = get_performance_metrics(lucia_dir=lucia_dir, ci=ci, member=member, current_nproc_config_file=current_nproc_config_file)
        step = 0

        # Set the step to use, based on the one used in the previous iteration by the same member
        if ci == 0:
            step = default_step
        
        else:
            # Get the current and previous nproc from the first componpent
            nproc_curr_config = nprocs_data[f"{components_name[0]}_NPROC_{ci}"][member]
            nproc_prev_config = nprocs_data[f"{components_name[0]}_NPROC_{pi}"][member]
            print(f"nproc_curr_config {nproc_curr_config}")
            print(f"nproc_prev_config {nproc_prev_config}")

            # Using eval to get the value of the dynamically named variables
            step = abs(nproc_curr_config - nproc_prev_config)
        
        print(f"step {step}")

        min_cpl_nproc = nprocs_data[f"{min_cpl_component}_NPROC_{ci}"][member]
        max_cpl_nproc = nprocs_data[f"{max_cpl_component}_NPROC_{ci}"][member]
        print(f"min_cpl_nproc {min_cpl_nproc}")
        print(f"max_cpl_nproc {max_cpl_nproc}")

        candidate_nproc_min_cpl[member] = min_cpl_nproc
        candidate_nproc_max_cpl[member] = max_cpl_nproc

         # Get the SYPD and CHSY of the current iteration
        Coupled_SYPD_ci[member] = round(components_sypd["Coupled"], 2)
        Coupled_CHSY_ci[member] = round(components_chsy["Coupled"])
        Coupled_cost_ci[member] = round(components_cpl_cost["Coupled"], 2)

        for component_name in components_name:
            if (component_name == "Coupled") or (component_name == "RNFMAP"):
                continue
            previous_nproc_key = f"{component_name}_NPROC_{ci}"
            print(f"previous_nproc_key {previous_nproc_key}")

            previous_nproc_value = nprocs_data.get(previous_nproc_key, [])[member]
            print(f"previous_nproc_value {previous_nproc_value}")

            new_nproc_key = f"{component_name}_NPROC_{ni}"
            if new_nproc_key not in nprocs_data:
                nprocs_data[new_nproc_key] = list([0] * NUMMEMBERS)
            
            nprocs_data[new_nproc_key][member] = previous_nproc_value

        print(f"CHECKPOINT: nprocs_data {nprocs_data}")

        #echo "cpl_cost comparison: $c1_cpl_cost >= $c2_cpl_cost ?"
        # While a new nproc configurations has not been assigned (done) and the step to use is greater than min_step,
        # look for new configurations not used in the past

        new_nproc_config_found = False

        # While to find the new nproc config for the current member
        while (new_nproc_config_found == False) and (step >= min_step):
            candidate_nproc_min_cpl[member] = min_cpl_nproc + step
            candidate_nproc_max_cpl[member] = max_cpl_nproc - step

            print(f"candidate_nproc_min_cpl[member] {[member]} {candidate_nproc_min_cpl[member]}")
            print(f"candidate_nproc_max_cpl[member] {[member]} {candidate_nproc_max_cpl[member]}")

            # Check if the candidate nproc configuration has been already tested in the past
            is_match_with_previous_nproc_configuration = lookup_history(nprocs_data, member, ci, candidate_nproc_min_cpl, candidate_nproc_max_cpl, min_cpl_component, max_cpl_component)
            print(f"is_match_with_previous_nproc_configuration {is_match_with_previous_nproc_configuration}")

            # If it is a new configuration, go on
            if is_match_with_previous_nproc_configuration == False:
                nprocs_data[f"{min_cpl_component}_NPROC_{ni}"][member] = candidate_nproc_min_cpl[member]
                nprocs_data[f"{max_cpl_component}_NPROC_{ni}"][member] = candidate_nproc_max_cpl[member]
                new_nproc_config_found = True
            
            # If it is not a new configuration, reduce the step and try again
            else:
                step /= 2

        # If could NOT find a new configuration for this member, use the previous nproc config and increment the num_members_without_new_config counter
        print(f"new_nproc_config_found {new_nproc_config_found}")
        if new_nproc_config_found == False:
            print(f"Could not find a new configuration for lb iteration {ni} member {member}")
            nprocs_data[f"{min_cpl_component}_NPROC_{ni}"][member] = min_cpl_nproc
            nprocs_data[f"{max_cpl_component}_NPROC_{ni}"][member] = max_cpl_nproc

            num_members_without_new_config += 1
            print(f"num_members_without_new_config {num_members_without_new_config}")

            members_without_new_config.append(member)
            print(f"members_without_new_config {members_without_new_config}")

            tmp_job_name = str()
            for chunk in range(1, NUMCHUNKS + 1):
                print('a')
                for sdate in DATELIST.split():
                    print('b')
                    tmp_job_name = f"{EXPID}_{sdate}_fc{member:02d}_{chunk}_SIM_{ni}_{member}"
                
                jobs_to_set_as_completed += f"{tmp_job_name}   COMPLETED\n"

    # Save the current SYPD and CHSY to a file
    performance_metrics_yaml = {
        f"Coupled_SYPD_{ci}": Coupled_SYPD_ci,
        f"Coupled_CHSY_{ci}": Coupled_CHSY_ci,
        f"Coupled_cost_{ci}": Coupled_cost_ci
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

        for component_name in components_name:
            if (component_name == "Coupled") or (component_name == "RNFMAP"):
                continue
            
            c_best_nproc_key = f"{component_name}_NPROC_{ci}"
            print(f"c_best_nproc_key {c_best_nproc_key}")

            c_best_nproc = nprocs_data.get(c_best_nproc_key, [])[max_mem]
            print(f"c_best_nproc {c_best_nproc}")

        # Stop the workflow without stopping the experiment by setting the next iteration status to SUSPENDED
        # tmp_job_name = str()
        # for m in range(NUMMEMBERS):
        #     for sdate in DATELIST.split():
        #         tmp_job_name += f"{EXPID}_{sdate}_fc{mem:02d}_1_SIM_{ni}_{mem}\n"

        # with open(f"{ROOTDIR}/pkl/updated_list_${EXPID}.txt", 'w') as file:
        #     file.write(f"{tmp_job_name}")

        for m in range(NUMMEMBERS):
            for sdate in DATELIST.split():
                tmp_job_name = f"{EXPID}_{sdate}_fc{m:02d}_1_SIM_{ni}_{m}"
                with open(f"pkl/updated_list_{EXPID}.txt", 'a') as file: # append
                    file.write(f"{tmp_job_name} SUSPENDED\n")


        # Create a plot using dot (graphviz)
        # create_plot
    
    # If a new configuration has been found print it to a file and replace the nprocs on the jobs.conf file
    else:
        # Save the next nproc configurations to a file
        # Filter keys by their ending value
        nproc_next_filtered = {k: v for k, v in nprocs_data.items() if int(k.split('_')[-1]) == ni}
        with open(f"{AUTOLBDATADIR}/nproc_config_{ni}.yaml", 'w') as file:
            yaml.dump(nproc_next_filtered, file, default_flow_style = False)
        
        # Replace the new nprocs to use in jobs.conf
        for m in range(NUMMEMBERS):
            total_nproc = 0
            for component_name in components_name:
                if (component_name == "Coupled") or (component_name == "RNFMAP"):
                    continue
                
                component_next_nproc = nprocs_data[f"{component_name}_NPROC_{ni}"][m]
                print(f"component_next_nproc {component_next_nproc}")

                # print("===== A DINS =====")
                # 1/0
                
                # TODO: use Python's text replacement tools
                subprocess.Popen(f""" sed -i "s/{component_name}_nprocs_{ni}_{m}/{component_next_nproc}/g" {jobs_conf_file} """, shell = True, stdout = subprocess.PIPE, stderr = subprocess.PIPE).communicate()
                
                
                # # Create the pattern to search for
                # pattern = f"{component_name}_NPROC{ni}_{m}"

                # # Read the file content as text
                # with open(jobs_conf_file, 'r', encoding='utf-8') as file:
                #     file_content = file.read()

                # # Perform the replacement
                # file_content = re.sub(pattern, component_next_nproc, file_content)

                # # Write the updated content back to the file as text
                # with open(jobs_conf_file, 'w', encoding='utf-8') as file:
                #     file.write(file_content)
                
                
                total_nproc += component_next_nproc

            # # Read the file content
            # with open(jobs_conf_file, 'r') as file:
            #     jobs_conf_content = file.read()

            # # Perform the substitution
            # pattern = re.escape(f"{component_name}_nprocs_{ni}_{mem}")
            # replacement = globals()[component_next_nproc]
            # jobs_conf_content = re.sub(pattern, replacement, jobs_conf_content)

            # # Write the modified content back to the file
            # with open(jobs_conf_file, 'w') as file:
            #     file.write(jobs_conf_content)

            # TODO: test with system subcall (bash, simplified)
            
            # Set nprocs to allocate for the run
            # TODO: use Python's text replacement tools
            if TOY_MODEL:
                subprocess.Popen(f""" sed -i "s/total_nproc_{ni}_{m}/{10}/g" {jobs_conf_file} """, shell = True, stdout = subprocess.PIPE, stderr = subprocess.PIPE).communicate()
            else:
                subprocess.Popen(f""" sed -i "s/total_nproc_{ni}_{m}/{total_nproc}/g" {jobs_conf_file} """, shell = True, stdout = subprocess.PIPE, stderr = subprocess.PIPE).communicate()

            # Set the number of nodes to allocate for the run
            # TODO: why do we specify nodes?
            # total_nnodes = (total_nproc + processes_per_node - 1) / processes_per_node
            # print(f"total_nnodes {total_nnodes}")
            # subprocess.call(f""" sed -i "s/total_nnodes_{ni}_{m}/{total_nnodes}/g" ${jobs_conf_file} """, shell = True)

        # Set jobs that whould repeat a configuration to completed
        with open(f"{ROOTDIR}/pkl/updated_list_{EXPID}.txt", 'w') as file:
            file.write(f"{jobs_to_set_as_completed}")
        
        print(f"jobs_to_set_as_completed {jobs_to_set_as_completed}")

        # Update the current iteration
        with open(f"{AUTOLBDATADIR}/current.lb.iteration", 'w') as file:
            file.write(f"{ni}")

    # Remove runtime directories
    # TODO: use Python's ssh libs
    for m in range(NUMMEMBERS):
        remove_runtime = True
        for member_as_completed in members_without_new_config:
            if m == member_as_completed:
                remove_runtime = False
        
        # TODO: fix: generalize SDATE
        if remove_runtime:
            subprocess.Popen(f""" ssh {HPCUSER}@{HPCHOST} "rm --recursive --force {HPCROOTDIR}/{DATELIST.split()[0]}/fc{int(m):02d}/runtime" """, shell = True, stdout = subprocess.PIPE, stderr = subprocess.PIPE).communicate()



    print("\nFINAL STATS")
    print(f"nprocs_data {nprocs_data}")
    print(f"performance_results {performance_results}")
    print(f"jobs_to_set_as_completed {jobs_to_set_as_completed}")
    print(f"candidate_nproc_min_cpl {candidate_nproc_min_cpl}")
    print(f"candidate_nproc_max_cpl {candidate_nproc_max_cpl}")
    print(f"Coupled_SYPD_ci {Coupled_SYPD_ci}")
    print(f"Coupled_CHSY_ci {Coupled_CHSY_ci}")
    print(f"Coupled_cost_ci {Coupled_cost_ci}")


    # 1/0


if __name__ == '__main__':
    main()


print("LOAD_BALANCE.py End")
