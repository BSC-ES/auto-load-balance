"""
TODO: Description
"""

import yaml, csv, subprocess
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
LUCIADIR = f"{ROOTDIR}/lucia_logs_lb"

# TODO: passar a var entorn
TOY_MODEL = True


class LB:
    """
    Class that contains different load balancing methods for multi-component applications.
    """
    def __init__(self):
        self.components = list()
        self.nprocs_data = dict()
        self.performance_results = dict()
        self.fitness_results = dict()
        self.ci = 0
        self.ni = 0
        self.pi = 0
    
    # TODO: rethink how to get component names
    def load_component_names(self):
        """
        Get component names from 'nproc_config_0.yaml'
        """
        with open(f"{AUTOLBDATADIR}/nproc_config_0.yaml", 'r') as file:
            yaml_content = yaml.safe_load(file)

        self.components = [key.split('_')[0] for key in yaml_content.keys()]
    
    def load_nprocs_data(self, ci : int) -> None:
        """
        Load nproc values from all iterations.
        """
        nprocs_data = dict()
        for i in range(ci + 1):
            with open(f"{AUTOLBDATADIR}/nproc_config_{i}.yaml", 'r') as file:
                nprocs_data = nprocs_data | yaml.safe_load(file) # Append dict to dict

        print(f"nprocs_data {nprocs_data}")
        self.nprocs_data = nprocs_data
    
    def load_performance_results(self, ci : int) -> None:
        """
        Load all performance metrics before updating the fitness.
        """
        performance_results = dict()
        for i in range(ci + 1):
            with open(f"{AUTOLBDATADIR}/performance_results_{i}.yaml", 'r') as file:
                performance_results = performance_results | yaml.safe_load(file) # Append dict to dict

        print(f"performance_results {performance_results}")
        self.performance_results = performance_results
    
    def save_performance_metrics(self, ci : int, Coupled_SYPD_ci, Coupled_CHSY_ci, Coupled_cost_ci) -> None:
        """
        Save the current SYPD and CHSY to a file.
        """
        performance_metrics_yaml = {
            f"Coupled_SYPD_{ci}": Coupled_SYPD_ci,
            f"Coupled_CHSY_{ci}": Coupled_CHSY_ci,
            f"Coupled_cost_{ci}": Coupled_cost_ci
        }

        with open(f"{AUTOLBDATADIR}/performance_results_{ci}.yaml", 'w') as file:
            yaml.dump(performance_metrics_yaml, file, default_flow_style = False)
        
        print(f"performance_metrics_yaml {performance_metrics_yaml}")

    def save_nprocs_data(self, iteration, data) -> None:
        """
        Save nprocs data to a file.
        """
        with open(f"{AUTOLBDATADIR}/nproc_config_{iteration}.yaml", 'w') as file:
            yaml.dump(data, file, default_flow_style = False)

    def get_performance_metrics(self, ci : int, member : int):
        """
        Read performance metrics from lucia results.
        """
        acc_sypd = dict()
        acc_chsy = dict()
        acc_cpl_cost = dict()

        # TODO: fix how chunks are saved on the dictionaries (only last chunk is saved)
        for chunk in range(1, NUMCHUNKS + 1):
            table_file = f"{LUCIADIR}/lucia_logs_{ci}_{member}_{chunk}/lucia_lite_results/table.csv"

            # Get the header of the table and convert it to an array with the column names
            with open(table_file, 'r') as file:
                reader = csv.reader(file)
                lines = list(reader)

                # Iterate through each component
                for component in self.components:
                    for line in lines[1:]:  # Skip header, keep the tail with the coupled run metrics
                        # Get the SYPD, CHSY and cpl_cost (partial coupling cost) for each component and accumulate the value for each chunk
                        acc_sypd[component] = float(line[7])
                        acc_chsy[component] = float(line[8])
                        acc_cpl_cost[component] = float(line[9])
        
        print(f"acc_sypd {acc_sypd}")
        print(f"acc_chsy {acc_chsy}")
        print(f"acc_cpl_cost {acc_cpl_cost}")

        first = True

        # Compute the average of the chunks for each component
        components_sypd = dict()
        components_chsy = dict()
        components_cpl_cost = dict()

        min_cpl_component = str()
        max_cpl_component = str()
        min_cpl_cost = str()
        max_cpl_cost = str()

        for component in self.components:
            components_sypd[component] = acc_sypd[component] / NUMCHUNKS
            components_chsy[component] = acc_chsy[component] / NUMCHUNKS
            components_cpl_cost[component] = acc_cpl_cost[component] / NUMCHUNKS

            # Get the slowest and fastest components ignoring the Coupled stats
            if first:
                min_cpl_component = component
                max_cpl_component = component
                min_cpl_cost = components_cpl_cost[component]
                max_cpl_cost = components_cpl_cost[component]
                first = False
            else:
                if components_cpl_cost[component] < min_cpl_cost:
                    min_cpl_component = component
                    min_cpl_cost = components_cpl_cost[component]
                elif components_cpl_cost[component] > max_cpl_cost:
                    max_cpl_component = component
                    max_cpl_cost = components_cpl_cost[component]
                    

        print(f"FINAL get_performance_metrics")
        print(f"Component with max cpl cost for member {member}: {max_cpl_component} {max_cpl_cost}")
        print(f"Component with min cpl cost for member {member}: {min_cpl_component} {min_cpl_cost}")

        return min_cpl_component, max_cpl_component, components_sypd, components_chsy, components_cpl_cost

    def lookup_history(self, nprocs_data, member, ci, candidate_nproc_min_cpl, candidate_nproc_max_cpl, min_cpl_component, max_cpl_component):
        """
        Check that this config was not assigned in an old lb iteration.
        """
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

    def compute_fitness(self, ci, TTS_ratio, ETS_ratio) -> None:
        """
        Compute fitness.
        """
        fitness_results = dict()
        
        # Initialize variables
        min_sypd = 0
        max_sypd = 0
        min_chsy = 0
        max_chsy = 0

        # Loop on previous iterations
        for i in range(ci + 1):
            for m in range(NUMMEMBERS):
                sypd = self.performance_results[f"Coupled_SYPD_{i}"][m]
                chsy = self.performance_results[f"Coupled_CHSY_{i}"][m]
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
            fitness_results[f"fitness_{i}"] = list()

            for m in range(NUMMEMBERS):
                sypd = self.performance_results[f"Coupled_SYPD_{i}"][m]
                chsy = self.performance_results[f"Coupled_CHSY_{i}"][m]
                sypd_n = (sypd - min_sypd) / (max_sypd - min_sypd)
                chsy_n = 1 - (chsy - min_chsy) / (max_chsy - min_chsy)
                f = sypd_n * TTS_ratio + chsy_n * ETS_ratio
                fitness_results[f"fitness_{i}"].append(round(f, 4))
            
            # Save fitness results to a file
            with open(f"{AUTOLBDATADIR}/fitness_results_{i}.yaml", 'w') as file:
                yaml.dump(fitness_results, file, default_flow_style = False)

    def create_new_jobs(self) -> None:
        """
        Modifies the AS jobs configuration to add the new processors configuration.
        :pre The lb algorithm has to had been run
        :post Generates a plot called graph.png in the experiment root dir
        """
        jobs_fn = f"{ROOTDIR}/conf/jobs_{EXPID}.conf"
        with open(jobs_fn, 'r', encoding="utf8") as jobs_f:
            jobs_content = jobs_f.read()

        for m in range(NUMMEMBERS):
            total_nproc = 0
            for component in self.components:
                component_next_nproc = self.nprocs_data[f"{component}_NPROC_{self.ni}"][m]
                jobs_content = jobs_content.replace(f"{component}_NPROC_{self.ni}_{m}", f"{component_next_nproc}")
                total_nproc += component_next_nproc

            # Set total nprocs to allocate for the run
            if TOY_MODEL:
                jobs_content = jobs_content.replace(f"TOTAL_NPROC_{self.ni}_{m}", f"{10}")
            else:
                jobs_content = jobs_content.replace(f"TOTAL_NPROC_{self.ni}_{m}", f"{total_nproc}")

        with open(jobs_fn, 'w', encoding="utf8") as jobs_f:
            jobs_f.write(jobs_content)
    
    def suspend_jobs(self) -> None:
        """
        Suspends the AS jobs of the next iteration.
        :post ROOT_DIR/pkl/updated_list_EXPID.txt is created, and contains the jobs to suspend
        """
        with open(f"{ROOTDIR}/pkl/updated_list_{EXPID}.txt", 'w', encoding="utf8") as status_f:
            for m in range(NUMMEMBERS):
                for sdate in DATELIST.split():
                    suspend_cmd = f"{EXPID}_{sdate}_fc{m:02}_1_SIM_{self.ni}_{m} SUSPENDED\n"
                    status_f.write(suspend_cmd)

    def remove_runtime(self, members_without_new_config) -> None:
        """
        Remove runtime directories.
        """
        remove_command = "rm --recursive --force "

        for m in range(NUMMEMBERS):
            remove_runtime = True
            for sdate in DATELIST.split():
                for member_as_completed in members_without_new_config:
                    if m == member_as_completed:
                        remove_runtime = False
                
                if remove_runtime:
                    remove_command += f"{HPCROOTDIR}/{sdate}/fc{int(m):02d}/runtime "

        print(f"remove_command {remove_command}")   
        subprocess.Popen(f""" ssh {HPCUSER}@{HPCHOST} {remove_command} """, shell = True, stdout = subprocess.PIPE, stderr = subprocess.PIPE).communicate()

    def main(self):
        """
        Main Workflow.
        """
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

        # Load component names
        self.load_component_names()

        # Get current.lb.iteration and the paths to the metrics
        ci = open(f"{AUTOLBDATADIR}/current.lb.iteration", 'r').read()
        ci = int(ci)

        # Next iteration
        self.ni = ci + 1

        # Previous iteration
        self.pi = ci - 1

        # Load processes data for the current iteration
        self.load_nprocs_data(ci)

        # Counter to store the number of members for which a new nproc configuration could not be found.
        # If equals to nMembers --> exit auto-lb method
        num_members_without_new_config = 0
        members_without_new_config = list()
        jobs_to_set_as_completed = str()

        candidate_nproc_min_cpl = list([0] * NUMMEMBERS)
        candidate_nproc_max_cpl = list([0] * NUMMEMBERS)
        coupled_sypd_ci = list([0] * NUMMEMBERS)
        coupled_chsy_ci = list([0] * NUMMEMBERS)
        coupled_cost_ci = list([0] * NUMMEMBERS)

        # Main loop: iterate over all members
        for member in range(NUMMEMBERS):
            print(f"member {member}")
            
            min_cpl_component, max_cpl_component, components_sypd, components_chsy, components_cpl_cost = self.get_performance_metrics(ci=ci, member=member)
            step = 0

            # Set the step to use, based on the one used in the previous iteration by the same member
            if ci == 0:
                step = default_step
            
            else:
                # Get the current and previous nproc from the first componpent
                nproc_curr_config = self.nprocs_data[f"{self.components[0]}_NPROC_{ci}"][member]
                nproc_prev_config = self.nprocs_data[f"{self.components[0]}_NPROC_{pi}"][member]
                print(f"nproc_curr_config {nproc_curr_config}")
                print(f"nproc_prev_config {nproc_prev_config}")

                # Using eval to get the value of the dynamically named variables
                step = abs(nproc_curr_config - nproc_prev_config)
            
            print(f"step {step}")

            min_cpl_nproc = self.nprocs_data[f"{min_cpl_component}_NPROC_{ci}"][member]
            max_cpl_nproc = self.nprocs_data[f"{max_cpl_component}_NPROC_{ci}"][member]
            print(f"min_cpl_nproc {min_cpl_nproc}")
            print(f"max_cpl_nproc {max_cpl_nproc}")

            candidate_nproc_min_cpl[member] = min_cpl_nproc
            candidate_nproc_max_cpl[member] = max_cpl_nproc

            # Get the SYPD and CHSY of the current iteration
            coupled_sypd_ci[member] = round(components_sypd["Coupled"], 2)
            coupled_chsy_ci[member] = round(components_chsy["Coupled"])
            coupled_cost_ci[member] = round(components_cpl_cost["Coupled"], 2)

            for component in self.components:
                previous_nproc = self.nprocs_data.get(f"{component}_NPROC_{ci}", [])[member]
                print(f"previous_nproc {previous_nproc}")

                new_nproc_key = f"{component}_NPROC_{self.ni}"
                if new_nproc_key not in self.nprocs_data:
                    self.nprocs_data[new_nproc_key] = list([0] * NUMMEMBERS)
                
                self.nprocs_data[new_nproc_key][member] = previous_nproc

            print(f"CHECKPOINT: nprocs_data {self.nprocs_data}")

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
                is_match_with_previous_nproc_configuration = self.lookup_history(self.nprocs_data, member, ci, candidate_nproc_min_cpl, candidate_nproc_max_cpl, min_cpl_component, max_cpl_component)
                print(f"is_match_with_previous_nproc_configuration {is_match_with_previous_nproc_configuration}")

                # If it is a new configuration, go on
                if is_match_with_previous_nproc_configuration == False:
                    self.nprocs_data[f"{min_cpl_component}_NPROC_{self.ni}"][member] = candidate_nproc_min_cpl[member]
                    self.nprocs_data[f"{max_cpl_component}_NPROC_{self.ni}"][member] = candidate_nproc_max_cpl[member]
                    new_nproc_config_found = True
                
                # If it is not a new configuration, reduce the step and try again
                else:
                    step /= 2

            # If could NOT find a new configuration for this member, use the previous nproc config and increment the num_members_without_new_config counter
            print(f"new_nproc_config_found {new_nproc_config_found}")
            if new_nproc_config_found == False:
                print(f"Could not find a new configuration for lb iteration {self.ni} member {member}")
                self.nprocs_data[f"{min_cpl_component}_NPROC_{self.ni}"][member] = min_cpl_nproc
                self.nprocs_data[f"{max_cpl_component}_NPROC_{self.ni}"][member] = max_cpl_nproc

                num_members_without_new_config += 1
                print(f"num_members_without_new_config {num_members_without_new_config}")

                members_without_new_config.append(member)
                print(f"members_without_new_config {members_without_new_config}")

                tmp_job_name = str()
                for chunk in range(1, NUMCHUNKS + 1):
                    for sdate in DATELIST.split():
                        tmp_job_name = f"{EXPID}_{sdate}_fc{member:02d}_{chunk}_SIM_{self.ni}_{member}"
                    
                    jobs_to_set_as_completed += f"{tmp_job_name}   COMPLETED\n"

        # Save the current SYPD and CHSY to a file
        self.save_performance_metrics(ci, coupled_sypd_ci, coupled_chsy_ci, coupled_cost_ci)

        # Load processes data for the current iteration
        self.load_performance_results(ci)

        # Update the fitness results with the new performance metrics
        self.compute_fitness(ci, TTS_ratio, ETS_ratio)

        # If it was not possible to find at least 1 new configuration to test, print the best result and stop the workflow
        if num_members_without_new_config == NUMMEMBERS:
            print(f"""
    ################################
    Warning!! Not possible to find new configurations in any of the members. 
    Exiting the auto-lb method....\n
            """)

            # Get the best config (max fitness) id (lb_iter and member)
            max_fitness = self.fitness_results[f"fitness_0"][0]
            max_iter = 0
            max_mem = 0

            for i in range(ci + 1):
                for m in range(NUMMEMBERS):
                    fitness = self.fitness_results[f"fitness_{i}"][m]
                    if fitness > max_fitness:
                        max_fitness = fitness
                        max_iter = i
                        max_mem = m

            # Get the best configuration metrics
            best_sypd = self.performance_results[f"Coupled_SYPD_{max_iter}"][max_mem]
            best_chsy = self.performance_results[f"Coupled_CHSY_{max_iter}"][max_mem]
            best_cpl_c = self.performance_results[f"Coupled_cost_{max_iter}"][max_mem]
            
            print(f"best_sypd {best_sypd}")
            print(f"best_chsy {best_chsy}")
            print(f"best_cpl_c {best_cpl_c}")
            
            print(f"""
    ----------------------------------------------------------------------------"
    echo "The best configuration has been found (TTS={TTS_ratio}, ETS={ETS_ratio}):"
            """)

            c_best_nproc = 0

            for component in self.components:
                c_best_nproc = self.nprocs_data.get(f"{component}_NPROC_{ci}", [])[max_mem]
                print(f"c_best_nproc {c_best_nproc}")

            # Stop the workflow without stopping the experiment by setting the next iteration status to SUSPENDED
            self.suspend_jobs()

            # TODO: create plot
            # Create a plot using dot (graphviz)
            # create_plot
        
        # If a new configuration has been found print it to a file and replace the nprocs on the jobs.conf file
        else:
            # Filter keys by their ending value
            nproc_next = {k: v for k, v in self.nprocs_data.items() if int(k.split('_')[-1]) == self.ni}
            
            # Save the next nproc configurations to a file
            self.save_nprocs_data(self.ni, nproc_next)
            
            # Replace the new nprocs to use in jobs.conf
            self.create_new_jobs()

            # Set jobs that should repeat a configuration to completed
            with open(f"{ROOTDIR}/pkl/updated_list_{EXPID}.txt", 'w') as file:
                file.write(f"{jobs_to_set_as_completed}")

            # Update the current iteration
            with open(f"{AUTOLBDATADIR}/current.lb.iteration", 'w') as file:
                file.write(f"{self.ni}")

        # Remove runtime directories
        self.remove_runtime(members_without_new_config)

        print("\nFINAL STATS")
        print(f"nprocs_data {self.nprocs_data}")
        print(f"performance_results {self.performance_results}")
        print(f"fitness_results {self.fitness_results}")
        print(f"jobs_to_set_as_completed {jobs_to_set_as_completed}")
        print(f"candidate_nproc_min_cpl {candidate_nproc_min_cpl}")
        print(f"candidate_nproc_max_cpl {candidate_nproc_max_cpl}")
        print(f"Coupled_SYPD_ci {coupled_sypd_ci}")
        print(f"Coupled_CHSY_ci {coupled_chsy_ci}")
        print(f"Coupled_cost_ci {coupled_cost_ci}")


if __name__ == '__main__':
    lb = LB()
    lb.main()

print("LOAD_BALANCE.py End")

