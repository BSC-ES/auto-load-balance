import pandas as pd
import yaml
import subprocess
import statistics
import argparse
import numpy as np
from itertools import product
from ruamel.yaml import YAML
import configparser
import random

# EXPID = "a9bb"
# NCHUNKS = int("2")
# NSAMPLES = int("5")
# SDATE = "20000101"
# HPCUSER = "bsc335617"
# HPCHOST = "glogin1.bsc.es"
# HPCROOTDIR = "/gpfs/scratch/bsc32/bsc335617/a9bb"
# ROOTDIR = "/esarchive/autosubmit/a9bb"
# MODEL = "ecearth"

def dictionary_pointer(dictionary, address):
    """
    It creates the proper dictionary structure according to an address provided.
    In case the proper structure already exists it only retrieves it.
    :param dictionary:
    :param address:
    :return: dictionary section
    """
    def initialize_dictionary_section(d, section):
        return d[section]
    
    for step in address:
        dictionary = initialize_dictionary_section(dictionary, step)
    
    return dictionary

class NotValidMethod(Exception):
    pass

class LB:
    """
    Class that contains different load balancing methods for multi-component applications.
    :ivar nsamples: number of workflow's samples (ex-members)  
    :ivar nchunks: number of workflow's chunks
    :ivar root_dir: current experiment root directory
    :ivar ci: current iteration, starting from 0
    :ivar ni: next iteration, ci + 1
    :ivar metrics: matrix with ni + 1 rows and nsamples columns containing a the member metrics dictionary
    in each cell 
    :ivar fastest_config: (i, j) indexes of the metrics matrix containing the fastest configuration
    :ivar component_names: list of components run in the experiment
    """
    def __init__(self, nsamples: int, nchunks: int, root_dir: str, ci: int, autosubmit_version_major: int = 4) -> None:
        self.ci = ci
        self.ni = ci + 1
        self.root_dir = root_dir
        self.nsamples = nsamples
        self.nchunks = nchunks
        self.metrics = None
        self.fastest_config = None
        self.component_names = None
        self.autosubmit_version_major = autosubmit_version_major

    def load_metrics(self) -> None:
        """
        Loads the metrics for all self.nsamples and all iterations up to self.ci
        :post The self.metrics data structure contains all data for all members and iterations
        :return None
        """
        lucia_dir = f"{self.root_dir}/auto_lb_workflow/data/logs/load_balance"

        # Get components name to create the metrics dictionary
        components_config_0 = {}
        with open(f"{self.root_dir}/auto_lb_workflow/data/nproc_config_0.yml", encoding="utf8") as nproc_config_f:
            components_config_0 = yaml.safe_load(nproc_config_f)
        self.component_names = list(components_config_0.keys())

        # Create the metrics dict with an extra element for the next iteration
        self.metrics = [
            [{
                "components": {k: {"sypd": 0, "cpl_cost": 0, "chsy": 0, "nproc": 0} for k in self.component_names},
                "coupled": {"sypd": 0, "cpl_cost": 0, "chsy": 0, "nproc": 0, "fitness": 0},
                "max_cpl_component": "",
                "min_cpl_component": "" 
            } for _ in range(self.nsamples)] for _ in range(self.ni + 1)]

        for it in range(self.ni):
            components_config = {}
            with open(f"{self.root_dir}/auto_lb_workflow/data/nproc_config_{it}.yml", encoding="utf8") as nproc_config_f:
                components_config = yaml.safe_load(nproc_config_f)
                print(components_config)

            for mem in range(self.nsamples):
                for component in components_config:
                    member_nproc = components_config[component][mem]
                    self.metrics[it][mem]["components"][component]["nproc"] = member_nproc
                    self.metrics[it][mem]["coupled"]["nproc"] += member_nproc
            
            if self.ci > 0 and it < self.ci:
                variance_fn = f"{self.root_dir}/auto_lb_workflow/data/variance_results_{it}.yml"
                with open(variance_fn, encoding="utf8") as variance_f:
                    variance_results = yaml.safe_load(variance_f)
                    for mem in range(self.nsamples):
                        self.metrics[it][mem]["coupled"]["variance"] = variance_results[mem]

            for mem in range(self.nsamples):
                max_cpl_cost = 0
                min_cpl_cost = float("inf")
                for chunk in range(self.nchunks):
                    table_fn = f"{lucia_dir}/lucia_logs_{it}_{mem}_{chunk + 1}/lucia_lite_results/table.csv"
                    table = pd.read_csv(table_fn, delimiter=",", header=0)
                    for i, component in enumerate(table["component_name"]):
                        if component == "Coupled":
                            component_dict = dictionary_pointer(self.metrics[it][mem], ["coupled"])
                        # Ignore component if it is not in the processors config file
                        elif not component in self.component_names:
                            continue
                        else:
                            component_dict = dictionary_pointer(self.metrics[it][mem], ["components", component])

                        component_dict["sypd"] += table["sypd"][i]
                        component_dict["cpl_cost"] += table["cpl_cost"][i]
                        component_dict["chsy"] += table["chsy"][i]

                        if chunk == self.nchunks - 1:
                            component_dict["sypd"] /= self.nchunks
                            component_dict["cpl_cost"] /= self.nchunks
                            component_dict["chsy"] /= self.nchunks
                            if component != "Coupled":
                                if component_dict["cpl_cost"] < min_cpl_cost:
                                    self.metrics[it][mem]["min_cpl_component"] = component
                                    min_cpl_cost = component_dict["cpl_cost"]
                                if component_dict["cpl_cost"] > max_cpl_cost:
                                    self.metrics[it][mem]["max_cpl_component"] = component
                                    max_cpl_cost = component_dict["cpl_cost"]

                if it == self.ci:
                    mem_max_component = self.metrics[it][mem]["max_cpl_component"]
                    mem_max_cpl_cost = self.metrics[it][mem]["components"][mem_max_component]["cpl_cost"]
                    mem_min_component = self.metrics[it][mem]["min_cpl_component"]
                    mem_min_cpl_cost = self.metrics[it][mem]["components"][mem_min_component]["cpl_cost"]

                    print(f"{mem}: Max cpl cost component: {mem_max_component} with {mem_max_cpl_cost}")
                    print(f"{mem}: Min cpl cost component: {mem_min_component} with {mem_min_cpl_cost}")


    def compute_fitness(self, tts: float = 0.5, ets: float = 0.5) -> None:
        """
        Computes the fitness for all members and iterations
        :param tts: Time To Solution ratio 
        :param ets: Energy To Solution ratio
        :pre The metrics data structure must be setup
        :post Each metrics[iteration][member]["coupled"]["fitness"] contains its fitness
        :return None
        """
        max_chsy = max_sypd = 0
        min_chsy = min_sypd = float("inf")
        
        for it in range(self.ni):
            for mem in range(self.nsamples):
                max_chsy = max(self.metrics[it][mem]["coupled"]["chsy"], max_chsy)
                max_sypd = max(self.metrics[it][mem]["coupled"]["sypd"], max_sypd)
                min_chsy = min(self.metrics[it][mem]["coupled"]["chsy"], min_chsy)
                min_sypd = min(self.metrics[it][mem]["coupled"]["sypd"], min_sypd)
        
        max_fitness = 0.
        for it in range(self.ni):
            for mem in range(self.nsamples):
                curr_sypd = self.metrics[it][mem]["coupled"]["sypd"]
                sypd_f = (curr_sypd - min_sypd) / (max_sypd - min_sypd) if max_sypd != min_sypd else 0
                curr_chsy = self.metrics[it][mem]["coupled"]["chsy"]
                chsy_f = 1 - (curr_chsy - min_chsy) / (max_chsy - min_chsy) if max_chsy != min_chsy else 0
                fitness = ets * chsy_f + tts * sypd_f
                if max_fitness < fitness:
                    self.fastest_config = (it, mem)
                    max_fitness = fitness
                self.metrics[it][mem]["coupled"]["fitness"] = fitness

    def history_match(self, cm: int, min_step: int, check_current: bool = False) -> bool:
        """
        Checks if the configuration for member cm matches any previous configuration.
        If check_current is True, checks the current iteration's configuration against previous iterations
        and earlier members in the same iteration. Otherwise, checks the next iteration's configuration.
        :param cm: Member to check
        :param min_step: Minimum processor difference to consider configurations distinct
        :param check_current: If True, check self.ci configuration; if False, check self.ni
        :pre The metrics data structure must be setup
        :post None
        :return Returns True if there is a match, False otherwise
        """
        check_it = self.ci if check_current else self.ni
        
        # Check earlier members in the same iteration
        for mem in range(cm):
            same_it_match = True
            for component in self.component_names:
                mem_nproc = self.metrics[check_it][mem]["components"][component]["nproc"]
                cm_nproc = self.metrics[check_it][cm]["components"][component]["nproc"]
                same_it_match = same_it_match and (abs(mem_nproc - cm_nproc) < min_step)
                if not same_it_match:
                    break
            if same_it_match:
                print(f"{cm}: Match in iteration {check_it}, member {mem}")
                return True
        
        # Check all members in previous iterations
        for it in range(self.ci if check_current else self.ni):
            for mem in range(self.nsamples):
                other_it_match = True
                for component in self.component_names:
                    mem_nproc = self.metrics[it][mem]["components"][component]["nproc"]
                    cm_nproc = self.metrics[check_it][cm]["components"][component]["nproc"]
                    other_it_match = other_it_match and (abs(mem_nproc - cm_nproc) < min_step)
                    if not other_it_match:
                        break
                if other_it_match:
                    print(f"{cm}: Match in iteration {it}, member {mem}")
                    return True
        
        return False

    def create_lb_plot(self) -> None:
        """
        Creates a plot of all tested configurations highlighting the best among them
        :pre The metrics data structure must be setup and the fitness computed
        :post Generates a plot called graph.png in the self.root_dir
        """
        try:
            import matplotlib.pyplot as plt
            import matplotlib.colors as mcolors
        except ModuleNotFoundError:
            print("matplotlib not installed, unable to create plot")
            return
        
        fig, axs = plt.subplots(self.ni, self.nsamples, figsize=(4*self.nsamples, 4*self.ni))
        plt.subplots_adjust(hspace=0.2, wspace=0.2)
        
        def get_gradient(fitness, min_fitness_global, max_fitness_global):
            normalized = (fitness - min_fitness_global) / (max_fitness_global - min_fitness_global)
            return plt.cm.Greens(normalized)
        
        fitnesses_global = [self.metrics[it][m]['coupled']['fitness'] for m in range(self.nsamples) for it in range(self.ni)]
        
        for it in range(self.ni):
            for mem in range(self.nsamples):
                ax = axs[it][mem] if self.ni > 1 else axs[mem]
                header = f"iter {it}, test {mem}"
                components = ""
                for comp in self.component_names:
                    nproc = self.metrics[it][mem]["components"][comp]["nproc"]
                    components += f"{comp}: {nproc}\n"
                total_nproc = f"Total nproc={self.metrics[it][mem]['coupled']['nproc']}"
                metrics = (
                    f"SYPD={self.metrics[it][mem]['coupled']['sypd']:.2f}\n"
                    f"CHSY={self.metrics[it][mem]['coupled']['chsy']:.2f}\n"
                    f"Cpl_cost={self.metrics[it][mem]['coupled']['cpl_cost']:.2f}"
                )
                variance = f"SYPD variance={self.metrics[it][mem]['coupled']['variance']:.4f}"
                fitness = f"fitness={self.metrics[it][mem]['coupled']['fitness']:.4f}"
                fitness_val = self.metrics[it][mem]['coupled']['fitness']
                bg_color = get_gradient(fitness_val, min(fitnesses_global), max(fitnesses_global))
                ax.set_facecolor(bg_color)
                color = 'white' if fitness_val > 0.7 else 'black'
                ax.text(0.5, 0.9, header, ha='center', va='center', color=color)
                ax.text(0.5, 0.65, components, ha='center', va='center', color=color)
                ax.text(0.5, 0.50, total_nproc, ha='center', va='center', color=color)
                ax.text(0.5, 0.35, metrics, ha='center', va='center', color=color)
                ax.text(0.5, 0.15, variance, ha='center', va='center', color=color)
                ax.text(0.5, 0.1, fitness, ha='center', va='center', color=color)
                
                if (it, mem) == self.fastest_config:
                    ax.spines['top'].set_color('orangered')
                    ax.spines['bottom'].set_color('orangered')
                    ax.spines['left'].set_color('orangered')
                    ax.spines['right'].set_color('orangered')
                    ax.spines['top'].set_linewidth(6)
                    ax.spines['bottom'].set_linewidth(6)
                    ax.spines['left'].set_linewidth(6)
                    ax.spines['right'].set_linewidth(6)
                
                ax.set_xticks([])
                ax.set_yticks([])
        
        plt.savefig(f"{self.root_dir}/auto_lb_workflow/data/graph_lb_{self.ci}.png")
        plt.close()

    def create_metrics_plot(self) -> None:
        """
        Creates separate subplots with metrics as rows and members as columns showing metric evolution with PCHIP interpolation,
        with processor counts displayed in the last row.
        Only after second iteraton.
        :pre The metrics data structure must be setup and the fitness computed 
        :post Generates a plot called graph_metrics_{ci}.png with smoothed subplots for each metric and member
        """
        try:
            import matplotlib.pyplot as plt
            from matplotlib.colors import LinearSegmentedColormap
            import numpy as np
            from scipy.interpolate import PchipInterpolator
        except ModuleNotFoundError:
            print("matplotlib not installed, unable to create plot")
            return
            
        # Increased figure width to accommodate axes decorations
        fig, axs = plt.subplots(6, self.nsamples, figsize=(1.0*self.ci*self.nsamples, 12))
        if self.nsamples == 1:
            axs = axs.reshape(-1, 1)
        
        colors = LinearSegmentedColormap.from_list('custom', ['#ff0000', '#c69c6c', '#008000'])
        iterations = np.array(list(range(self.ni)))
        x_smooth = np.linspace(min(iterations), max(iterations), 200)
        
        metric_names = ['SYPD', 'CHSY', 'CPL_COST', 'Fitness', 'Variance']
        metric_keys = ['sypd', 'chsy', 'cpl_cost', 'fitness', 'variance']
        better_higher = [True, False, False, True, False]
        y_labels = ['SYPD', 'CHSY', 'CPL_COST (%)', 'Fitness', 'Variance']
        
        for mem in range(self.nsamples):
            axs[0][mem].set_title(f'Member {mem}')
        
        for metric_idx, (name, key, higher, ylabel) in enumerate(zip(metric_names, metric_keys, better_higher, y_labels)):
            global_values = [self.metrics[it][mem]['coupled'][key] 
                   for mem in range(self.nsamples)
                   for it in range(self.ni)]
            global_min = min(global_values)
            global_max = max(global_values)
            
            for mem in range(self.nsamples):
                values = np.array([self.metrics[it][mem]['coupled'][key] for it in range(self.ni)])
                pchip = PchipInterpolator(iterations, values)
                smooth_values = pchip(x_smooth)
                norm_values = (smooth_values - global_min) / (max(global_values) - min(global_values) if max(global_values) != min(global_values) else 1)
                
                if not higher:
                    norm_values = 1 - norm_values
                
                for i in range(len(x_smooth)-1):
                    avg_color = colors(0.5 * (norm_values[i] + norm_values[i+1]))
                    axs[metric_idx][mem].plot(x_smooth[i:i+2], smooth_values[i:i+2], '-', c=avg_color, linewidth=2)
                    
                axs[metric_idx][mem].scatter(iterations, values, c='black', zorder=5)
                
                if mem == 0:
                    axs[metric_idx][mem].set_ylabel(f'{ylabel}\n({"higher" if higher else "lower"} is better)')
                
                axs[metric_idx][mem].grid(True)
        
        components = list(self.metrics[0][0]["components"].keys())
        width = 0.8 / len(components)
        
        for mem in range(self.nsamples):
            for i, comp in enumerate(components):
                proc_counts = [self.metrics[it][mem]["components"][comp]["nproc"] for it in range(self.ni)]
                x = np.array(range(self.ni)) + (i - len(components)/2 + 0.5) * width
                axs[5][mem].bar(x, proc_counts, width, label=comp)
            
            if mem == 0:
                axs[5][mem].legend()
                axs[5][mem].set_ylabel('Processor Count')
            axs[5][mem].set_xlabel('Iteration')
            axs[5][mem].grid(True)
        
        plt.tight_layout()
        plt.savefig(f"{self.root_dir}/auto_lb_workflow/data/graph_metrics_{self.ci}.png")
        plt.close()

    def create_new_jobs(self, expid, toy_model_status = False) -> None:
        """
        Modifies the AS jobs configuration to add the new processors configuration
        :param expid: AS experiment id
        :pre The lb algorithm has to had been run
        :post Generates a plot called graph.png in the experiment's root dir
        """
        match self.autosubmit_version_major:
            case 3: file_extension = "conf"
            case 4: file_extension = "yml"
        jobs_fn = f"{self.root_dir}/conf/jobs_{expid}.{file_extension}"
        with open(jobs_fn, "r", encoding="utf8") as jobs_f:
            jobs_content = jobs_f.read()
        
        for mem in range(self.nsamples):
            # if toy_model_status == True:
            #     total_nproc = len(self.component_names)
            # else:
            #     total_nproc = sum(self.metrics[self.ni][mem]["components"][k]["nproc"] for k in self.component_names) + 15 # TODO: offset
            total_nproc = sum(self.metrics[self.ni][mem]["components"][k]["nproc"] for k in self.component_names) + 15 # TODO: offset
            jobs_content = jobs_content.replace(f"total_nproc_{self.ni}_{mem}", f"{total_nproc}")
            for component in self.component_names:
                component_next_nproc = self.metrics[self.ni][mem]["components"][component]["nproc"]
                jobs_content = jobs_content.replace(f"{component}_{self.ni}_{mem}", f"{component_next_nproc}")
        
        with open(jobs_fn, "w", encoding="utf8") as jobs_f:
            jobs_f.write(jobs_content)
    
    # def create_new_jobs_v4(self, expid) -> None:
    #     """
    #     Modifies the AS jobs configuration to add the new processors configuration
    #     :param expid: AS experiment id
    #     :pre The lb algorithm has to had been run
    #     :post Generates a plot called graph.png in the experiment's root dir
    #     """
    #     yaml_formatting = YAML() # Use ruamel.yaml for better YAML handling
    #     yaml_formatting.preserve_quotes = True
    #     yaml_formatting.indent(mapping=2, sequence=4, offset=2)

    #     jobs_fn = f"{self.root_dir}/conf/jobs_{expid}.yml"
    #     with open(jobs_fn, 'r') as f:
    #         jobs_content = yaml_formatting.load(f)
        
    #     for mem in range(self.nsamples):
    #         for component in self.component_names:
    #             component_next_nproc = self.metrics[self.ni][mem]["components"][component]["nproc"]
    #             jobs_content = jobs_content.replace(f"{component}_{self.ni}_{mem}", f"{component_next_nproc}")
        
    #     with open(jobs_fn, 'w') as f:
    #         yaml_formatting.dump(jobs_content, f)
    
    def set_job_as_completed(self, sdate: str, expid: str, mem: str) -> None: # TODO: v3/v4
        """
        Set previously computed configurations as a completed branch in future iterations to avoid wasting resources.
        :param sdate: start date of the current experiment
        :param expid: AS experiment id
        :param mem: AS member
        :post ROOT_DIR/pkl/updated_list_EXPID.txt is created, and contains the jobs to mark as completed
        """
        job_list_fn = f"{self.root_dir}/pkl/updated_list_{expid}.txt"
        with open(job_list_fn, "w", encoding="utf8") as status_f:
            for chunk in range(1, self.nchunks + 1):
                complete_cmd = f"{expid}_{sdate}_fc{mem:02}_{chunk}_SIM_{self.ni}_{mem} COMPLETED\n"
                status_f.write(complete_cmd)
                print(f"set_job_as_completed: {sdate}, {expid}, {mem}, {chunk}")

    def set_jobs_as_suspended(self, sdate: str, expid: str) -> None:
        """
        Suspends the AS jobs of the next iteration
        :param sdate: start date of the current experiment
        :param expid: AS experiment id
        :post ROOT_DIR/pkl/updated_list_EXPID.txt is created, and contains the jobs to suspend
        """
        job_list_fn = f"{self.root_dir}/pkl/updated_list_{expid}.txt"
        with open(job_list_fn, "w", encoding="utf8") as status_f:
            for mem in range(self.nsamples):
                if self.autosubmit_version_major == 3:
                    suspend_cmd = f"{expid}_{sdate}_fc{mem:02}_1_SIM_{self.ni}_{mem} SUSPENDED\n"
                elif self.autosubmit_version_major == 4:
                    suspend_cmd = f"{expid}_{sdate}_fc00_1_SIM_{self.ni}_{mem} SUSPENDED\n"
                status_f.write(suspend_cmd)

    def save_results(self) -> None:
        """
        Saves the new processors configuration into a yaml file and all recomputed fitness
        into different yaml files for each iteration
        :pre The lb algorithm has to had been run and the fitness computed
        :post A new file with the new processors config is created and a file for each iteration
        containing the fitness of all the members
        """
        config_results = {}
        for component in self.metrics[self.ni][0]["components"]:
            config_results[component] = [0] * self.nsamples
            for mem in range(self.nsamples):
                config_results[component][mem] = self.metrics[self.ni][mem]["components"][component]["nproc"]
        
        with open(f"{self.root_dir}/auto_lb_workflow/data/nproc_config_{self.ni}.yml", "w", encoding="utf8") as nproc_f:
            yaml.dump(config_results, nproc_f)
        
        for it in range(self.ni):
            variance_results = [0] * self.nsamples
            for mem in range(self.nsamples):
                mem_v = self.metrics[it][mem]["coupled"]["variance"]
                variance_results[mem] = float(f"{mem_v:02f}")
            variance_fn = f"{self.root_dir}/auto_lb_workflow/data/variance_results_{it}.yml"
            with open(variance_fn, "w", encoding="utf8") as variance_f:
                yaml.dump(variance_results, variance_f)

        for it in range(self.ni):
            fitness_results = [0] * self.nsamples
            for mem in range(self.nsamples):
                mem_f = self.metrics[it][mem]["coupled"]["fitness"]
                fitness_results[mem] = float(f"{mem_f:02f}")
            fitness_fn = f"{self.root_dir}/auto_lb_workflow/data/fitness_results_{it}.yml"
            with open(fitness_fn, "w", encoding="utf8") as fitness_f:
                yaml.dump(fitness_results, fitness_f)
        
        for it in range(self.ni):
            sypd_results = [0] * self.nsamples
            for mem in range(self.nsamples):
                mem_sypd = self.metrics[it][mem]["coupled"]["sypd"]
                sypd_results[mem] = float(f"{mem_sypd:02f}")
            sypd_fn = f"{self.root_dir}/auto_lb_workflow/data/sypd_results_{it}.yml"
            with open(sypd_fn, "w", encoding="utf8") as sypd_f:
                yaml.dump(sypd_results, sypd_f)
        
        for it in range(self.ni):
            chsy_results = [0] * self.nsamples
            for mem in range(self.nsamples):
                mem_chsy = self.metrics[it][mem]["coupled"]["chsy"]
                chsy_results[mem] = float(f"{mem_chsy:02f}")
            chsy_fn = f"{self.root_dir}/auto_lb_workflow/data/chsy_results_{it}.yml"
            with open(chsy_fn, "w", encoding="utf8") as chsy_f:
                yaml.dump(chsy_results, chsy_f)
        
        for it in range(self.ni):
            cpl_cost_results = [0] * self.nsamples
            for mem in range(self.nsamples):
                mem_cpl_cost = self.metrics[it][mem]["coupled"]["cpl_cost"]
                cpl_cost_results[mem] = float(f"{mem_cpl_cost:02f}")
            cpl_cost_fn = f"{self.root_dir}/auto_lb_workflow/data/cpl_cost_results_{it}.yml"
            with open(cpl_cost_fn, "w", encoding="utf8") as cpl_cost_f:
                yaml.dump(cpl_cost_results, cpl_cost_f)

    def min_max_lb(self, default_step, min_step) -> bool:
        """
        Creates a new nproc configuration by removing processors from the fastest component and 
        adding processors to the slowest, if the configuration was already used it reduces the 
        amount of processors to add/remove until the minimum step is reached
        :param default_step: starting step of processors to add or remove
        :param min_step: minimum step of processors to add or remove
        :pre The metrics data structure must be setup
        :post The last iteration row contains a new configuration of processors, that might be
        repeated in the previous iterations
        :return Returns True if any of the members configuration is new, False otherwise
        """
        print(self.metrics)
        found_new_config = False
        for mem in range(self.nsamples):
            min_cpl_component = self.metrics[self.ci][mem]["min_cpl_component"]
            max_cpl_component = self.metrics[self.ci][mem]["max_cpl_component"]
            if self.ci == 0:
                step = default_step
            else:
                pi = self.ci - 1
                prev_max_cpl_component = self.metrics[pi][mem]["max_cpl_component"]
                curr_it_nproc = self.metrics[self.ci][mem]["components"][prev_max_cpl_component]["nproc"]
                prev_it_nproc = self.metrics[pi][mem]["components"][prev_max_cpl_component]["nproc"]
                step = abs(curr_it_nproc - prev_it_nproc)
            print(f"{mem}: Step {step}")

            new_mem_config = False
            while (not new_mem_config) and step >= min_step:
                for component in self.metrics[self.ni][mem]["components"]:
                    curr_it_nproc = self.metrics[self.ci][mem]["components"][component]["nproc"]
                    self.metrics[self.ni][mem]["components"][component]["nproc"] = curr_it_nproc
                    if component == max_cpl_component:
                        self.metrics[self.ni][mem]["components"][component]["nproc"] -= step
                        print(f"{mem}: Removed {step} processors to {component}")
                    if component == min_cpl_component:
                        self.metrics[self.ni][mem]["components"][component]["nproc"] += step
                        print(f"{mem}: Added {step} processors to {component}")

                step /= 2
                step = int(step)
                new_mem_config = not self.history_match(mem, min_step)

            found_new_config = found_new_config or new_mem_config

            if not new_mem_config or step < min_step:
                if step < min_step:
                    print(f"{mem}: Min step reached without any new configuartion")
                else:
                    print(f"{mem}: Match with a previous configuration")
                    # self.set_job_as_completed(SDATE, EXPID, mem)
                for component in self.metrics[self.ni][mem]["components"]:
                    curr_it_nproc = self.metrics[self.ci][mem]["components"][component]["nproc"]
                    self.metrics[self.ni][mem]["components"][component]["nproc"] = curr_it_nproc
        
        return found_new_config


    def sypd_flattener_lb(self, step_fraction: float, min_step: int) -> bool:
        """
        Creates a new processor configuration by redistributing processors across all components
        based on their SYPD, aiming to balance simulation speeds and minimize cpl_cost toward zero.
        Components with higher SYPD (faster, likely higher cpl_cost due to waiting) lose processors,
        and those with lower SYPD (slower, lower cpl_cost) gain processors. The step size is computed
        dynamically based on the total and component processor counts. If a configuration was already
        used, it reduces the step size until a new configuration is found or the minimum step is reached.
        :param step_fraction: Fraction of total processors to use for initial step size
        :param min_step: Minimum number of processors to adjust
        :pre The metrics data structure must be setup
        :post The last iteration row contains a new configuration of processors, which might
        match a previous configuration if no new one is found
        :return Returns True if any member's configuration is new, False otherwise
        """
        found_new_config = False
        for mem in range(self.nsamples):
            # Check if current configuration is repeated
            if self.history_match(mem, min_step, check_current=True):
                print(f"{mem}: Current configuration matches a previous one, using fastest config")
                # Copy fastest configuration
                fastest_it, fastest_mem = self.fastest_config if self.fastest_config else (self.ci, mem)
                for component in self.component_names:
                    fastest_nproc = self.metrics[fastest_it][fastest_mem]["components"][component]["nproc"]
                    self.metrics[self.ni][mem]["components"][component]["nproc"] = fastest_nproc
                # Mark as completed to avoid re-running
                # self.set_job_as_completed(SDATE, EXPID, mem)
                continue
            
            # Initialize next iteration with current iteration's processor counts
            for component in self.component_names:
                curr_it_nproc = self.metrics[self.ci][mem]["components"][component]["nproc"]
                self.metrics[self.ni][mem]["components"][component]["nproc"] = curr_it_nproc
            
            # Get SYPD values and sort components (descending, higher SYPD = faster)
            sypd_values = [
                (comp, self.metrics[self.ci][mem]["components"][comp]["sypd"])
                for comp in self.component_names
            ]
            sypd_values.sort(key=lambda x: x[1], reverse=True)  # Sort by SYPD, descending
            
            # Compute target SYPD (average to balance component speeds)
            sypds = [sypd for _, sypd in sypd_values]
            target_sypd = sum(sypds) / len(sypds) if sypds else 0
            print(f"{mem}: Target SYPD = {target_sypd:.2f}")
            
            # Compute dynamic step size
            total_nproc = self.metrics[self.ci][mem]["coupled"]["nproc"]
            if self.ci == 0:
                # Initial step: fraction of total processors, scaled by component share
                base_step = int(total_nproc * step_fraction)
                comp_steps = {
                    comp: max(1, int(base_step * (self.metrics[self.ci][mem]["components"][comp]["nproc"] / total_nproc)))
                    for comp in self.component_names
                }
                step = max(comp_steps.values())  # Use max to ensure significant adjustments
            else:
                # Use change in processor count for highest SYPD component
                pi = self.ci - 1
                fastest_component = sypd_values[0][0]  # Highest SYPD component
                curr_it_nproc = self.metrics[self.ci][mem]["components"][fastest_component]["nproc"]
                prev_it_nproc = self.metrics[pi][mem]["components"][fastest_component]["nproc"]
                step = abs(curr_it_nproc - prev_it_nproc)
                # Fallback to smaller fraction if previous step is too small
                if step < min_step:
                    base_step = int(total_nproc * (step_fraction / 2))
                    comp_steps = {
                        comp: max(1, int(base_step * (self.metrics[self.ci][mem]["components"][comp]["nproc"] / total_nproc)))
                        for comp in self.component_names
                    }
                    step = max(comp_steps.values())
            print(f"{mem}: Initial step = {step}")
            
            new_mem_config = False
            while not new_mem_config and step >= min_step:
                total_nproc = sum(
                    self.metrics[self.ci][mem]["components"][comp]["nproc"]
                    for comp in self.component_names
                )
                adjustments = {comp: 0 for comp in self.component_names}
                
                # Calculate processor adjustments proportional to SYPD deviation
                total_deviation = sum(
                    abs(self.metrics[self.ci][mem]["components"][comp]["sypd"] - target_sypd)
                    for comp in self.component_names
                )
                if total_deviation == 0:
                    total_deviation = 1  # Avoid division by zero
                
                for comp, sypd in sypd_values:
                    deviation = sypd - target_sypd
                    # Scale adjustment based on absolute deviation for magnitude
                    adjust = int(step * abs(deviation / total_deviation)) if total_deviation > 0 else 0
                    if deviation > 0:  # Faster component, reduce processors
                        adjustments[comp] = -min(adjust, self.metrics[self.ci][mem]["components"][comp]["nproc"] - 1)
                    else:  # Slower component, add processors
                        adjustments[comp] = adjust
                
                # Ensure total processor count is preserved
                total_adjust = sum(adjustments.values())
                if total_adjust != 0:
                    # Adjust the component with the largest absolute adjustment to balance
                    max_adjust_comp = max(adjustments, key=lambda x: abs(adjustments[x]))
                    adjustments[max_adjust_comp] -= total_adjust
                
                # Apply adjustments
                for comp in self.component_names:
                    curr_nproc = self.metrics[self.ci][mem]["components"][comp]["nproc"]
                    new_nproc = max(1, curr_nproc + adjustments[comp])  # Ensure at least 1 processor
                    self.metrics[self.ni][mem]["components"][comp]["nproc"] = new_nproc
                    if adjustments[comp] != 0:
                        print(f"{mem}: Adjusted {comp} by {adjustments[comp]} processors to {new_nproc}")
                
                # Verify total processor count
                new_total_nproc = sum(
                    self.metrics[self.ni][mem]["components"][comp]["nproc"]
                    for comp in self.component_names
                )
                if new_total_nproc != total_nproc:
                    print(f"{mem}: Warning: Total processors changed from {total_nproc} to {new_total_nproc}")
                
                # Check if the new configuration is unique
                new_mem_config = not self.history_match(mem, min_step, check_current=False)
                if not new_mem_config:
                    step = int(step / 2)
                    print(f"{mem}: Configuration matched, reducing step to {step}")
                    # Reset to current iteration's configuration
                    for comp in self.component_names:
                        self.metrics[self.ni][mem]["components"][comp]["nproc"] = \
                            self.metrics[self.ci][mem]["components"][comp]["nproc"]
            
            found_new_config = found_new_config or new_mem_config
            
            if not new_mem_config or step < min_step:
                if step < min_step:
                    print(f"{mem}: Min step reached without any new configuration")
                else:
                    print(f"{mem}: Match with a previous configuration")
                # self.set_job_as_completed(SDATE, EXPID, mem)
                for component in self.component_names:
                    curr_it_nproc = self.metrics[self.ci][mem]["components"][component]["nproc"]
                    self.metrics[self.ni][mem]["components"][component]["nproc"] = curr_it_nproc
        
        return found_new_config

    def cpl_cost_balancer_lb(self, step_fraction: float, min_step: int) -> bool:
        """
        Creates a new processor configuration by redistributing processors across components
        based on their individual cpl_cost values, aiming to minimize the coupled cpl_cost.
        Components with higher cpl_cost (faster, waiting on others) gain processors, and those
        with lower cpl_cost lose processors. The step size is computed dynamically based on
        total processors. If a configuration was already used, it reduces the step size until
        a new configuration is found or the minimum step is reached.
        :param step_fraction: Fraction of total processors to use for initial step size
        :param min_step: Minimum number of processors to adjust
        :pre The metrics data structure must be setup
        :post The last iteration row contains a new configuration of processors
        :return Returns True if any member's configuration is new, False otherwise
        """
        found_new_config = False

        for mem in range(self.nsamples):
            # Check if current configuration is repeated
            if self.history_match(mem, min_step, check_current=True):
                print(f"{mem}: Current configuration matches a previous one, using lowest cpl_cost config")
                min_cpl_cost = float("inf")
                best_it, best_mem = self.ci, mem
                for it in range(self.ni):
                    for m in range(self.nsamples):
                        cpl_cost = self.metrics[it][m]["coupled"]["cpl_cost"]
                        if cpl_cost < min_cpl_cost:
                            min_cpl_cost = cpl_cost
                            best_it, best_mem = it, m
                for component in self.component_names:
                    best_nproc = self.metrics[best_it][best_mem]["components"][component]["nproc"]
                    self.metrics[self.ni][mem]["components"][component]["nproc"] = best_nproc
                continue

            # Initialize next iteration with current iteration's processor counts
            for component in self.component_names:
                curr_it_nproc = self.metrics[self.ci][mem]["components"][component]["nproc"]
                self.metrics[self.ni][mem]["components"][component]["nproc"] = curr_it_nproc

            total_nproc = self.metrics[self.ci][mem]["coupled"]["nproc"]
            step = max(int(total_nproc * step_fraction), min_step)

            # Get cpl_cost values and sort components (descending, higher cpl_cost = faster)
            cpl_cost_values = [
                (comp, self.metrics[self.ci][mem]["components"][comp]["cpl_cost"])
                for comp in self.component_names
            ]
            cpl_cost_values.sort(key=lambda x: x[1], reverse=False)  # Sort ascending, lower cpl_cost first
            total_cpl_cost = sum(cpl_cost for _, cpl_cost in cpl_cost_values) if cpl_cost_values else 1.0

            new_mem_config = False
            while not new_mem_config and step >= min_step:
                adjustments = {comp: 0 for comp in self.component_names}
                
                # Calculate target nproc inversely proportional to cpl_cost
                target_nprocs = {}
                avg_cpl_cost = total_cpl_cost / len(self.component_names) if total_cpl_cost > 0 else 1.0
                for comp, cpl_cost in cpl_cost_values:
                    inverse_proportion = (avg_cpl_cost / cpl_cost) if cpl_cost > 0 else 1.0
                    target_nprocs[comp] = int(total_nproc * inverse_proportion / sum(avg_cpl_cost / c for _, c in cpl_cost_values if c > 0))
                                
                # Ensure at least 1 processor and adjust to match total_nproc
                total_target = sum(target_nprocs.values())
                if total_target != total_nproc:
                    diff = total_nproc - total_target
                    max_cpl_comp = cpl_cost_values[0][0]  # Adjust highest cpl_cost component
                    target_nprocs[max_cpl_comp] = max(1, target_nprocs[max_cpl_comp] + diff)

                # Compute adjustments within step constraints
                for comp in self.component_names:
                    curr_nproc = self.metrics[self.ci][mem]["components"][comp]["nproc"]
                    target = target_nprocs[comp]
                    delta = target - curr_nproc
                    # Limit adjustment to ±step and ensure at least 1 processor
                    adjustments[comp] = max(-curr_nproc + 1, min(delta, step))
                    if delta < 0:
                        adjustments[comp] = max(-step, adjustments[comp])

                # Ensure total processor count is preserved
                total_adjust = sum(adjustments.values())
                if total_adjust != 0:
                    max_cpl_comp = cpl_cost_values[0][0]
                    adjustments[max_cpl_comp] -= total_adjust
                    if adjustments[max_cpl_comp] + self.metrics[self.ci][mem]["components"][max_cpl_comp]["nproc"] < 1:
                        adjustments[max_cpl_comp] = 1 - self.metrics[self.ci][mem]["components"][max_cpl_comp]["nproc"]

                # Apply adjustments
                for comp in self.component_names:
                    curr_nproc = self.metrics[self.ci][mem]["components"][comp]["nproc"]
                    new_nproc = max(1, curr_nproc + adjustments[comp])
                    self.metrics[self.ni][mem]["components"][comp]["nproc"] = new_nproc
                    if adjustments[comp] != 0:
                        print(f"{mem}: Adjusted {comp} by {adjustments[comp]} processors to {new_nproc}")

                # Verify total processor count
                new_total_nproc = sum(
                    self.metrics[self.ni][mem]["components"][comp]["nproc"]
                    for comp in self.component_names
                )
                if new_total_nproc != total_nproc:
                    print(f"{mem}: Warning: Total processors changed from {total_nproc} to {new_total_nproc}")
                    # Adjust to fix total
                    diff = total_nproc - new_total_nproc
                    max_cpl_comp = cpl_cost_values[0][0]
                    self.metrics[self.ni][mem]["components"][max_cpl_comp]["nproc"] = max(
                        1, self.metrics[self.ni][mem]["components"][max_cpl_comp]["nproc"] + diff
                    )

                # Check if the new configuration is unique
                new_mem_config = not self.history_match(mem, min_step, check_current=False)
                if not new_mem_config:
                    step = max(int(step / 2), min_step)
                    print(f"{mem}: Configuration matched, reducing step to {step}")
                    # Reset to current iteration's configuration
                    for comp in self.component_names:
                        self.metrics[self.ni][mem]["components"][comp]["nproc"] = \
                            self.metrics[self.ci][mem]["components"][comp]["nproc"]
            
            found_new_config = found_new_config or new_mem_config
            
            if not new_mem_config:
                print(f"{mem}: No new configuration found, using lowest cpl_cost config")
                min_cpl_cost = float("inf")
                best_it, best_mem = self.ci, mem
                for it in range(self.ni):
                    for m in range(self.nsamples):
                        cpl_cost = self.metrics[it][m]["coupled"]["cpl_cost"]
                        if cpl_cost < min_cpl_cost:
                            min_cpl_cost = cpl_cost
                            best_it, best_mem = it, m
                for component in self.component_names:
                    best_nproc = self.metrics[best_it][best_mem]["components"][component]["nproc"]
                    self.metrics[self.ni][mem]["components"][component]["nproc"] = best_nproc
                found_new_config = found_new_config or not self.history_match(mem, min_step, check_current=False)

        return found_new_config

    def regressor_lb(self) -> bool:
        import numpy as np
        import pandas as pd
        from sklearn.ensemble import RandomForestRegressor
        from sklearn.preprocessing import StandardScaler
        from xgboost import XGBRegressor
        import glob

        DATASET = f"{self.root_dir}/auto_lb_workflow/data/simulation_data.csv"
        TARGET_VARIABLES = ["cpl_cost", "chsy", "sypd"]
        WEIGHTS = {
            "cpl_cost": 1.0,
            "chsy": 1.0,
            "sypd": -1.0    # Negative for sypd (maximize)
            } 
        MAX_NPROC = 18 * 112
        MIN_NPROC = 17 * 112
        # PREDICTOR = "rf"
        PREDICTOR = "xgboost"
        OPTIMIZATION_METHOD = "random_search"

        # Create the dataset
        def extract_data_from_logs():
            # Find all table.csv files
            log_pattern = f"{self.root_dir}/auto_lb_workflow/data/logs/load_balance/lucia_logs_*_*_*/lucia_lite_results/table.csv"
            csv_files = glob.glob(log_pattern)
            
            all_data = []
    
            for file_path in csv_files:
                try:
                    # Read the CSV file
                    df = pd.read_csv(file_path)
                    
                    # Get rows for components (exclude 'Coupled')
                    comp_df = df[df['component_name'].str.startswith('COMP')]
                    coupled_df = df[df['component_name'] == 'Coupled']
                    
                    if comp_df.empty or coupled_df.empty:
                        continue
                        
                    # Extract nprocs for all COMP rows
                    row_data = {}
                    for _, row in comp_df.iterrows():
                        comp_name = row['component_name'].lower()
                        row_data[f"nproc_{comp_name}"] = row['nproc']
                    
                    # Add target variables from Coupled row
                    for target in TARGET_VARIABLES:
                        row_data[target] = coupled_df[target].iloc[0]
                    
                    all_data.append(row_data)
                    
                except Exception as e:
                    print(f"Error processing {file_path}: {e}")
                    continue
            
            # Create final dataframe
            result_df = pd.DataFrame(all_data)
            result_df.to_csv(DATASET, index=False)
            
        extract_data_from_logs()

        # Load the dataset and Handle Duplicates by Averaging to reduce model confusion
        data = pd.read_csv(DATASET)
        data = data.groupby(["nproc_comp1", "nproc_comp2", "nproc_comp3"]).mean().reset_index()

        # Verify columns
        expected_columns = ["nproc_comp1", "nproc_comp2", "nproc_comp3", "cpl_cost", "chsy", "sypd"]
        if not all(col in data.columns for col in expected_columns):
            raise ValueError(f"Dataset missing required columns. Found: {data.columns}, Expected: {expected_columns}")

        X = data[["nproc_comp1", "nproc_comp2", "nproc_comp3"]].values
        y = {target: data[target].values for target in TARGET_VARIABLES}

        # Apply standardization to the targets to normalize their scales
        y_scalers = {}  # Store scalers for each target
        y_scaled = {}   # Store scaled response variables
        for target in TARGET_VARIABLES:
            scaler = StandardScaler()
            y_scaled[target] = scaler.fit_transform(y[target].reshape(-1, 1)).ravel()  # Standardize and flatten
            y_scalers[target] = scaler  # Save scaler for inverse transformation

        # Scale/standardize features
        scaler = StandardScaler()
        if X.shape[1] != 3:
            raise ValueError(f"Expected X to have 3 features, got {X.shape[1]}")
        X_scaled = scaler.fit_transform(X)

        # Predictor Factory
        predictors = {}
        match PREDICTOR:
            case "rf":
                for target in TARGET_VARIABLES:
                    predictor = RandomForestRegressor(
                    n_estimators=1000,
                    max_depth=15,
                    # verbose=1,
                    # min_samples_leaf=1,
                    # random_state=42
                    )
                predictor.fit(X_scaled, y_scaled[target])  # MODIFIED: Use scaled y
                predictors[target] = predictor
            
            case "xgboost":
                for target in TARGET_VARIABLES:
                    predictor = XGBRegressor(
                        # n_estimators=50,           # Fewer trees to prevent overfitting
                        # max_depth=15,              # Shallow trees for small dataset
                        # learning_rate=0.1,        # Moderate learning rate
                        # subsample=0.8,            # Use 80% of data per tree
                        # colsample_bytree=0.8,     # Use 80% of features per tree
                        # # random_state=42,          # For reproducibility
                        # objective='reg:squarederror'  # For regression

                        n_estimators=10,           # Fewer trees to prevent overfitting
                        max_depth=4,              # Shallow trees for small dataset
                        learning_rate=0.25,        # Moderate learning rate
                        subsample=0.8,            # Use 80% of data per tree
                        colsample_bytree=0.8,     # Use 80% of features per tree
                        objective='reg:squarederror'  # For regression

                        # n_estimators=1,
                        # max_depth=2,
                        # learning_rate=4,
                        # subsample=0.1,
                        # colsample_bytree=0.1,
                        # objective='reg:squarederror'
                        )
                    predictor.fit(X_scaled, y_scaled[target])
                    predictors[target] = predictor
            
            case _:
                raise ValueError(f"Unsupported predictor type: {PREDICTOR}")

        # Optimization Factory
        match OPTIMIZATION_METHOD:
            case "random_search":
                n_samples = 20000
                X_sample = np.zeros((n_samples, 3), dtype=int)
                ranges = [
                    (int(min(X[:,0])*.5), int(max(X[:,0])*2)),  # nproc_comp1
                    (int(min(X[:,1])*.5), int(max(X[:,1])*2)),   # nproc_comp2
                    (int(min(X[:,2])*.5), int(max(X[:,2])*2))    # nproc_comp3
                ]
                for i in range(n_samples):
                    valid = False
                    while not valid:
                        nproc = [np.random.randint(low, high + 1) for low, high in ranges]
                        if (sum(nproc) >= MIN_NPROC) and (sum(nproc) <= MAX_NPROC):
                            X_sample[i] = nproc
                            valid = True
                # print("X_sample shape:", X_sample.shape)
                X_sample_scaled = scaler.transform(X_sample)
                # Predict all targets and compute weighted sum
                y_samples = {target: predictors[target].predict(X_sample_scaled) for target in TARGET_VARIABLES}  # Scaled predictions
                objective = sum(WEIGHTS[target] * y_samples[target] for target in TARGET_VARIABLES)  # Use scaled predictions
                # Get top 5 configurations
                best_indices = np.argsort(objective)[:5]
                optimal_nproc = X_sample[best_indices]
                optimal_pred = {target: y_samples[target][best_indices] for target in TARGET_VARIABLES}  # Scaled predictions
                nproc_sum = np.sum(optimal_nproc, axis=1)

            case _:
                raise ValueError(f"Unsupported optimization method: {OPTIMIZATION_METHOD}")
        
        # Store optimal in metrics
        for mem in range(5):
            for i, (nproc, component) in enumerate(zip(optimal_nproc[mem], self.component_names)):
                # print(int(nproc), component)
                self.metrics[self.ni][mem]["components"][component]["nproc"] = int(nproc)

        # Print results
        print(f"\n{PREDICTOR} with {OPTIMIZATION_METHOD}")
        print("\nTop 5 Optimal nproc Configurations:")
        for i, (nproc, total) in enumerate(zip(optimal_nproc, nproc_sum), 1):
            preds = {target: float(y_scalers[target].inverse_transform(optimal_pred[target][i-1].reshape(-1, 1))[0, 0]) for target in TARGET_VARIABLES}
            preds_scaled = {target: float(optimal_pred[target][i-1]) for target in TARGET_VARIABLES} # Print without inverse transform
            print(f"Config {i}: nproc=[{nproc[0]}, {nproc[1]}, {nproc[2]}], sum={total} (≤ {MAX_NPROC}), "
                f"cpl_cost={preds['cpl_cost']:.3f}, chsy={preds['chsy']:.3f}, sypd={preds['sypd']:.3f}, f*_scaled={sum(preds_scaled[target] * WEIGHTS[target] for target in TARGET_VARIABLES):.6f}, f*={sum(preds[target] * WEIGHTS[target] for target in TARGET_VARIABLES):.3f}")
        
        return True

    def function_fit(self, tts, ets, max_nproc, min_step):
        """
        Use non-linear least squares to fit a function, f, to per-component data and interpolate.
        """
        import pandas as pd
        import numpy as np
        from scipy.optimize import curve_fit
        import matplotlib.pyplot as plt
        from sklearn.preprocessing import StandardScaler
        import glob

        DATASET = f"{self.root_dir}/auto_lb_workflow/data/simulation_data.csv"
        PLOTS = f"{self.root_dir}/auto_lb_workflow/data/function_fit_{self.ci}.png"
        PLOTS_PARETO = f"{self.root_dir}/auto_lb_workflow/data/pareto_front_{self.ci}.png"
        TARGET_VARIABLES = ["sypd", "chsy", "cpl_cost"]
        MAX_NPROC = max_nproc
        MIN_NPROC = 1 * 112

        # Create the dataset
        def extract_data_from_logs():
            # Find all table.csv files
            log_pattern = f"{self.root_dir}/auto_lb_workflow/data/logs/load_balance/lucia_logs_*_*_*/lucia_lite_results/table.csv"
            csv_files = glob.glob(log_pattern)
            
            all_data = []
    
            for file_path in csv_files:
                try:
                    # Read the CSV file
                    df = pd.read_csv(file_path)
                    
                    # Get rows for components (exclude 'Coupled')
                    comp_df = df[df['component_name'].str.startswith('COMP')]
                    coupled_df = df[df['component_name'] == 'Coupled']
                    
                    if comp_df.empty or coupled_df.empty:
                        continue
                        
                    # Extract data for all COMP rows
                    row_data = {}
                    for _, row in comp_df.iterrows():
                        comp_name = row['component_name'].lower()
                        row_data[f"nproc_{comp_name}"] = row['nproc']
                        row_data[f"sypd_{comp_name}"] = row['sypd']
                        row_data[f"chsy_{comp_name}"] = row['chsy']
                        row_data[f"cpl_cost_{comp_name}"] = row['cpl_cost']
                    
                    # Add target variables from Coupled row
                    for target in TARGET_VARIABLES:
                        row_data[target] = coupled_df[target].iloc[0]
                    
                    all_data.append(row_data)
                    
                except Exception as e:
                    print(f"Error processing {file_path}: {e}")
                    continue
            
            # Create final dataframe
            result_df = pd.DataFrame(all_data)
            result_df.to_csv(DATASET, index=False)
            
        extract_data_from_logs()

        # Step 1: Create individual tables for each component
        df = pd.read_csv(DATASET)

        # Identify component columns dynamically
        comp_columns = [col for col in df.columns if col.startswith('nproc_comp')]
        num_components = len(comp_columns)
        comp_dfs = []
        comp_names = [f'comp{i+1}' for i in range(num_components)]

        for i in range(num_components):
            comp_df = df[[f'nproc_comp{i+1}', f'sypd_comp{i+1}', f'chsy_comp{i+1}', f'cpl_cost_comp{i+1}']].rename(
                columns={
                    f'nproc_comp{i+1}': 'nproc',
                    f'sypd_comp{i+1}': 'sypd',
                    f'chsy_comp{i+1}': 'chsy',
                    f'cpl_cost_comp{i+1}': 'cpl_cost'
                })
            comp_dfs.append(comp_df)

        # Step 2: Define fitting functions
        log_fit = lambda x, a, b, c: a * np.log(b * x + 1)
        quadratic_fit = lambda x, a, b, c: a * x**2 + b * x + c
        linear_fit = lambda x, a, b: a * x + b
        amdahls_law = lambda n, ymax, p: ymax / ((1 - p) + (p / n))
        power_law = lambda n, a, b: a * (n ** b)
        exponential = lambda n, a, b: a * np.exp(b * n)

        # Step 3: Outlier detection using IQR with tolerance scaling on raw data
        def detect_outliers(comp_df, comp_name, fit_params):
            nproc = comp_df['nproc'].values
            sypd = comp_df['sypd'].values
            chsy = comp_df['chsy'].values
            
            # Predict expected values using fits
            sypd_expected = amdahls_law(nproc, *fit_params[comp_name]['sypd'])
            chsy_expected = exponential(nproc, *fit_params[comp_name]['chsy'])
            
            # Compute residuals
            sypd_residuals = sypd - sypd_expected
            chsy_residuals = chsy - chsy_expected
            
            # Calculate IQR for residuals
            sypd_q1, sypd_q3 = np.percentile(sypd_residuals, [25, 75]) # [25, 75] interquartile range
            chsy_q1, chsy_q3 = np.percentile(chsy_residuals, [25, 75])
            sypd_iqr = sypd_q3 - sypd_q1
            chsy_iqr = chsy_q3 - chsy_q1
            
            # Dynamic IQR multiplier (more tolerant for larger nproc)
            tolerance = 1.0 + 0.001 * nproc
            
            # Outlier thresholds (SYPD: low values, CHSY: high values)
            sypd_lower = sypd_expected + (sypd_q1 - tolerance * sypd_iqr)
            chsy_upper = chsy_expected + (chsy_q3 + tolerance * chsy_iqr)
            
            # Identify outliers
            sypd_outliers = sypd < sypd_lower
            chsy_outliers = chsy > chsy_upper
            outliers = sypd_outliers | chsy_outliers
            
            return outliers, sypd_lower, chsy_upper

        # Step 4: Initial fit on raw data to detect outliers
        fit_params = {}
        for comp_df, comp_name in zip(comp_dfs, comp_names):
            nproc = comp_df['nproc'].values
            sypd = comp_df['sypd'].values
            chsy = comp_df['chsy'].values
            
            popt_sypd, _ = curve_fit(amdahls_law, nproc, sypd, p0=[1e-6, 0.9])
            popt_chsy, _ = curve_fit(exponential, nproc, chsy, p0=[1, 0.001])
            
            fit_params[comp_name] = {
                'sypd': popt_sypd,
                'chsy': popt_chsy,
            }

        # Step 5: Remove outliers from raw data and aggregate
        def aggregate_component_data(comp_df):
            return comp_df.groupby('nproc').mean().reset_index()

        comp_dfs_cleaned = []
        for comp_df, comp_name in zip(comp_dfs, comp_names):
            # Detect outliers on raw data
            outliers, _, _ = detect_outliers(comp_df, comp_name, fit_params)
            # Remove outliers
            comp_df_cleaned = comp_df[~outliers].copy()
            # Aggregate after outlier removal
            comp_df_agg = aggregate_component_data(comp_df_cleaned)
            comp_dfs_cleaned.append(comp_df_agg)

        # Step 6: Refit on cleaned, aggregated data
        for comp_df, comp_name in zip(comp_dfs_cleaned, comp_names):
            nproc = comp_df['nproc'].values
            sypd = comp_df['sypd'].values
            chsy = comp_df['chsy'].values
            
            popt_sypd, _ = curve_fit(amdahls_law, nproc, sypd, p0=[1e-6, 0.9])
            popt_chsy, _ = curve_fit(exponential, nproc, chsy, p0=[1, 0.001])
            
            fit_params[comp_name] = {
                'sypd': popt_sypd,
                'chsy': popt_chsy,
            }

        # Step 7: Interpolation function
        def interpolate_metrics(comp_df, comp_name, target_nproc):
            sypd = amdahls_law(target_nproc, *fit_params[comp_name]['sypd'])
            chsy = exponential(target_nproc, *fit_params[comp_name]['chsy'])
            
            return {'sypd': float(sypd), 'chsy': float(chsy)}

        # Step 8: Plotting function with extended margins and outlier limits
        def plot_fits_combined(comp_dfs, comp_names, top_configs):
            plt.figure(figsize=(5 * num_components, 8))
            
            top_config_colors = ['purple', 'orange', 'cyan', 'magenta', 'lime']
            
            for i, (comp_df, comp_name) in enumerate(zip(comp_dfs, comp_names)):
                # Use original raw data to get all points including outliers
                orig_comp_df = comp_dfs[i]
                nproc = orig_comp_df['nproc'].values
                sypd = orig_comp_df['sypd'].values
                chsy = orig_comp_df['chsy'].values
                
                # Compute outliers on the original data
                outliers, sypd_lower, chsy_upper = detect_outliers(orig_comp_df, comp_name, fit_params)
                
                popt_sypd = fit_params[comp_name]['sypd']
                popt_chsy = fit_params[comp_name]['chsy']
                
                nproc_min, nproc_max = min(nproc), max(nproc)
                margin = (nproc_max - nproc_min) * 0.5
                nproc_range = np.linspace(max(100, nproc_min - margin), nproc_max + margin, 100)
                
                sypd_fit = amdahls_law(nproc_range, *popt_sypd)
                chsy_fit = exponential(nproc_range, *popt_chsy)
                
                # Compute outlier thresholds for the plotting range
                sypd_expected_range = amdahls_law(nproc_range, *popt_sypd)
                chsy_expected_range = exponential(nproc_range, *popt_chsy)
                sypd_residuals = orig_comp_df['sypd'].values - amdahls_law(orig_comp_df['nproc'].values, *popt_sypd)
                chsy_residuals = orig_comp_df['chsy'].values - exponential(orig_comp_df['nproc'].values, *popt_chsy)
                sypd_q1, sypd_q3 = np.percentile(sypd_residuals, [25, 75])
                chsy_q1, chsy_q3 = np.percentile(chsy_residuals, [25, 75])
                sypd_iqr = sypd_q3 - sypd_q1
                chsy_iqr = chsy_q3 - chsy_q1
                tolerance_range = 1.0 + 0.001 * nproc_range
                sypd_lower_range = sypd_expected_range + (sypd_q1 - tolerance_range * sypd_iqr)
                chsy_upper_range = chsy_expected_range + (chsy_q3 + tolerance_range * chsy_iqr)
                
                # Plot SYPD (top row)
                plt.subplot(2, num_components, i + 1)
                plt.scatter(nproc[~outliers], sypd[~outliers], color='black', label='Data (Clean)')
                if np.any(outliers):
                    plt.scatter(nproc[outliers], sypd[outliers], color='indianred', label='Outliers')
                plt.plot(nproc_range, sypd_fit, '#333333', label="Amdahl's Law Fit")
                plt.plot(nproc_range, sypd_lower_range, 'indianred', linestyle='dashed', label='Outlier Limit (SYPD)')
                
                # Plot top configs with colored X's but single legend entry for comp1
                for config_idx, (score, nprocs, _, _) in enumerate(top_configs):
                    nproc_config = nprocs[i]
                    sypd_config = interpolate_metrics(comp_df, comp_name, nproc_config)['sypd']
                    if i == 0:
                        label = 'Top Configs' if config_idx == 0 else None
                        if config_idx == 0:
                            plt.scatter([], [], color='purple', marker='x', label=label)
                        plt.scatter([nproc_config], [sypd_config], color=top_config_colors[config_idx], marker='x')
                    else:
                        plt.scatter([nproc_config], [sypd_config], color=top_config_colors[config_idx], marker='x')
                
                plt.xlabel('nproc')
                plt.ylabel('SYPD')
                plt.title(f'{comp_name} SYPD')
                plt.legend()
                plt.grid()
                
                # Plot CHSY (bottom row)
                plt.subplot(2, num_components, i + 1 + num_components)
                plt.scatter(nproc[~outliers], chsy[~outliers], color='black', label='Data (Clean)')
                if np.any(outliers):
                    plt.scatter(nproc[outliers], chsy[outliers], color='indianred', label='Outliers')
                plt.plot(nproc_range, chsy_fit, '#333333', label='Exponential Fit')
                plt.plot(nproc_range, chsy_upper_range, 'indianred', linestyle='dashed', label='Outlier Limit (CHSY)')
                
                # Plot top configs with colored X's but single legend entry for comp1
                for config_idx, (score, nprocs, _, _) in enumerate(top_configs):
                    nproc_config = nprocs[i]
                    chsy_config = interpolate_metrics(comp_df, comp_name, nproc_config)['chsy']
                    if i == 0:
                        label = 'Top Configs' if config_idx == 0 else None
                        if config_idx == 0:
                            plt.scatter([], [], color='purple', marker='x', label=label)
                        plt.scatter([nproc_config], [chsy_config], color=top_config_colors[config_idx], marker='x')
                    else:
                        plt.scatter([nproc_config], [chsy_config], color=top_config_colors[config_idx], marker='x')
                
                plt.xlabel('nproc')
                plt.ylabel('CHSY')
                plt.title(f'{comp_name} CHSY')
                plt.legend()
                plt.grid()
            
            plt.tight_layout()
            plt.savefig(PLOTS)
            plt.close()
        
        def plot_pareto(configs):
            pareto_configs = []
            sypd_values = [config[2] for config in configs]
            chsy_values = [config[3] for config in configs]
            
            # Identify Pareto front
            for i, (score, config, sypd, chsy) in enumerate(configs):
                dominated = False
                for j, (_, _, sypd2, chsy2) in enumerate(configs):
                    if i != j and sypd2 >= sypd and chsy2 <= chsy:
                        dominated = True
                        break
                if not dominated:
                    pareto_configs.append((score, config, sypd, chsy))
            
            plt.figure(figsize=(8, 6))
            plt.scatter(sypd_values, chsy_values, c='gray', alpha=0.5, label='All Configs')
            pareto_sypd = [config[2] for config in pareto_configs]
            pareto_chsy = [config[3] for config in pareto_configs]
            plt.scatter(pareto_sypd, pareto_chsy, c='blue', label='Pareto Front')
            
            # Plot top 5 configurations
            for config_idx, (score, nprocs, sypd, chsy) in enumerate(configs[:5]):
                    plt.scatter([sypd], [chsy], color='purple', marker='x', s=75, label='Top Configs' if config_idx == 0 else None)
            
            plt.xlabel('Global SYPD (to maximize)')
            plt.ylabel('Global CHSY (to minimize)')
            plt.title(f"Random Search (N={len(configs)}): Pareto Front")
            plt.legend()
            plt.grid()
            plt.savefig(PLOTS_PARETO)
            plt.close()

        # Step 9: Multi-objective optimization with random search
        sypd_columns = [col for col in df.columns if col.startswith('sypd_comp')]
        sypd_df = df[sypd_columns].min(axis=1)
        chsy_columns = [col for col in df.columns if col.startswith('chsy_comp')]
        chsy_df = df[chsy_columns].sum(axis=1)
        scalers = {
            'sypd': StandardScaler().fit(
                sypd_df.values.reshape(-1, 1)
                ),
            'chsy': StandardScaler().fit(
                chsy_df.values.reshape(-1, 1)
                )
        }

        def objective_function(nprocs):
            """
            Compute the objective function value for a given configuration of nprocs.
            Set weights for SYPD and CHSY, and apply scaling.
            SYPD to be maximized (+), CHSY to be minimized (-).
            """
            w = [+tts, -ets] # Weights for [sypd, chsy]
            if min(nprocs) < 100:
                return -np.inf
            
            metrics = [interpolate_metrics(comp_dfs_cleaned[i], comp_names[i], nproc)
                    for i, nproc in enumerate(nprocs)]
            
            sypd_obj = min(m['sypd'] for m in metrics)
            chsy_obj = sum(m['chsy'] for m in metrics)
            
            sypd_scaled = scalers['sypd'].transform([[sypd_obj]])[0, 0]
            chsy_scaled = scalers['chsy'].transform([[chsy_obj]])[0, 0]

            return w[0]*sypd_scaled + w[1]*chsy_scaled

        def random_search(n_samples=1000):
            total_nproc = MAX_NPROC
            min_nproc = MIN_NPROC
            configs = []

            np.random.seed(42)
            for _ in range(n_samples):
                nprocs = []
                remaining_nproc = total_nproc
                for i in range(num_components - 1):
                    nproc = np.random.randint(min_nproc, remaining_nproc - (num_components - i - 1) * min_nproc + 1)
                    nprocs.append(nproc)
                    remaining_nproc -= nproc
                nprocs.append(remaining_nproc)
                if min(nprocs) >= min_nproc:
                    score = objective_function(nprocs)
                    sypd = min(interpolate_metrics(comp_dfs_cleaned[i], comp_names[i], nproc)['sypd']
                            for i, nproc in enumerate(nprocs))
                    chsy = sum(interpolate_metrics(comp_dfs_cleaned[i], comp_names[i], nproc)['chsy']
                            for i, nproc in enumerate(nprocs))
                    configs.append((score, nprocs, sypd, chsy))

            configs.sort(reverse=True)
            return configs

        top_configs = random_search()

        # Step 10: Generate and save plots
        plot_pareto(top_configs)
        plot_fits_combined(
            comp_dfs_cleaned,
            comp_names,
            top_configs[:5]
        )
        
        # Step 11: Report results
        sypd_mean, sypd_std = df['sypd'].mean(), df['sypd'].std()
        chsy_mean, chsy_std = df['chsy'].mean(), df['chsy'].std()

        print(f"\nTop 5 Optimal Configurations:")
        for i, (score, nprocs, sypd, chsy) in enumerate(top_configs[:5], 1):
            metrics = [interpolate_metrics(comp_dfs_cleaned[j], comp_names[j], nproc)
                    for j, nproc in enumerate(nprocs)]
            global_sypd = min(m['sypd'] for m in metrics)
            global_chsy = sum(m['chsy'] for m in metrics)
            
            unnormalized_objective = (global_sypd - sypd_mean) - (global_chsy - chsy_mean)
            
            print(f"\nConfiguration {i} (nproc={nprocs}):")
            for j, comp_name in enumerate(comp_names):
                print(f"  Component {j+1}: sypd={metrics[j]['sypd']:.3f}, chsy={metrics[j]['chsy']:.3f}")
            print(f"  Global: sypd={global_sypd:.3f}, chsy={global_chsy:.3f}, Score={score:.3f}, f*_std={score:.3f}, f*={unnormalized_objective:.3f}")

        # Step 12: Create nprocs variations from optimal to better explore the space
        # def create_variations(top_configs, min_step=14, n_variations=5):
        #     """
        #     Randomly create variations of the top configurations by adjusting nprocs
        #     with a minimum step size. Keeps the total nprocs.
        #     """
        #     nprocs_variations = []
        #     _, top_config_nprocs, _, _ = top_configs[mem]
        #     for mem in range(n_variations):
        #         _, nprocs, _, _ = top_configs[mem]
        #     return
        # def generate_variations(top_config_nprocs, min_step = 28, num_variations = self.nsamples):
        #     _, top_config_nprocs, _, _ = top_configs[0] # Best candidate
        #     n = len(top_config_nprocs)
        #     if n < 2:
        #         return []
        #     total_procs = sum(top_config_nprocs)
        #     variations = set()
        #     original = tuple(top_config_nprocs)
        #     attempts = 0
        #     max_attempts = 1000  # safety to prevent infinite loop
        #     while len(variations) < num_variations and attempts < max_attempts:
        #         attempts += 1
        #         config = list(top_config_nprocs)
        #         i, j = random.randrange(n), random.randrange(n)
        #         while j == i:
        #             j = random.randrange(n)
        #         max_k = (config[j] - 1) // min_step
        #         if max_k < 1:
        #             continue
        #         k = random.randint(1, max_k)
        #         delta = k * min_step
        #         config[i] += delta
        #         config[j] -= delta
        #         if all(x >= 1 for x in config) and sum(config) == total_procs:
        #             tup = tuple(config)
        #             if tup != original:
        #                 variations.add(tup)
        #     return [list(t) for t in variations]
        
        # nprocs_variations = generate_variations(top_configs, min_step)
        # print(f"Generated variations from top configuration:")
        # print(nprocs_variations)

        # def generate_variations(top_config_nprocs, min_step = 28, num_variations = self.nsamples):
        #     n = len(top_config_nprocs)
        #     if n < 2:
        #         return []
        #     total_procs = sum(top_config_nprocs)
        #     variations = set()
        #     original = tuple(top_config_nprocs)
        #     attempts = 0
        #     max_attempts = 1000
        #     max_k_limit = 3
        #     while len(variations) < num_variations and attempts < max_attempts:
        #         attempts += 1
        #         config = list(top_config_nprocs)
        #         cum_deltas = [0] * n
        #         inner_attempts = 0
        #         max_inner = 50
        #         while any(d == 0 for d in cum_deltas) and inner_attempts < max_inner:
        #             inner_attempts += 1
        #             i, j = random.randrange(n), random.randrange(n)
        #             while j == i:
        #                 j = random.randrange(n)
        #             max_k_possible = (config[j] - 1) // min_step
        #             max_k = min(max_k_limit, max_k_possible)
        #             if max_k < 1:
        #                 continue
        #             k = random.randint(1, max_k)
        #             delta = k * min_step
        #             config[i] += delta
        #             config[j] -= delta
        #             cum_deltas[i] += delta
        #             cum_deltas[j] -= delta
        #         if all(d != 0 for d in cum_deltas):
        #             tup = tuple(config)
        #             if tup != original:
        #                 variations.add(tup)
        #     return [list(t) for t in variations]

        def generate_variations(loads, min_step = 28, num_variations = self.nsamples):
            """
            Generates five variations of a processor load distribution, maintaining the total sum.
    
            The first variation is the original load distribution. The next four variations modify
            at least half of the components by at least min_step processes, using randomized adjustments
            to stay close to min_step. Variations ensure fairness by avoiding significant
            decompensation, work in the integer domain, and prevent duplicates. The function
            is adaptable to any input vector size >= 2.
            
            Args:
                loads (list): List of integers representing processor loads.
                min_step (int): Minimum change in load for variations.
                num_variations (int): Number of variations to generate (members in Autosubmit).

            Returns:
                list: List of five load distribution variations, each preserving the total sum.
            """
            variations = [loads[:]]
            seen = {tuple(loads)}
            n = len(loads)
            if n < 2:
                return variations
            while len(variations) < num_variations:
                var = loads[:]
                num_to_modify = max(2, (n + 1) // 2)  # At least half of components
                indices = list(range(n))
                random.shuffle(indices)
                selected = indices[:num_to_modify]
                delta = random.randint(min_step, min_step + max(1, min_step // 5))
                # Ensure enough capacity to decrease
                if all(var[j] >= delta for j in selected[:num_to_modify//2 + 1]):
                    for j in selected[:num_to_modify//2 + 1]:
                        var[j] -= delta
                    for j in selected[num_to_modify//2 + 1:]:
                        var[j] += delta
                    t = tuple(var)
                if t not in seen:
                    seen.add(t)
                    variations.append(var)
            return variations
    
        _, top_config_nprocs, _, _ = top_configs[0] # Best candidate
        nprocs_variations = generate_variations(top_config_nprocs, min_step)
        print(f"Generated variations from top configuration:")
        print(nprocs_variations)

        # Store next test set in metrics
        for mem in range(self.nsamples):
            nprocs = nprocs_variations[mem]
            for i, (nproc, component) in enumerate(zip(nprocs, self.component_names)):
                self.metrics[self.ni][mem]["components"][component]["nproc"] = int(nproc)
                print(f"self.metrics[self.ni]: {self.metrics[self.ni]}")

    def lb(self, sdate: str, expid: str, method: str = "function_fit", tts: float = 0.5, ets: float = 0.5, default_step: int = 112, step_fraction: float = 0.05, min_step: int = 14, sypd_variance_threshold: float = 0.05, max_nproc: int = 32*112) -> bool:
        """
        Runs the load balance method, computes the fitness, checks for SYPD convergence, and saves the results.
        If SYPD variance across components is below the threshold for all members, suspends jobs and stops.
        :param method: Load balance method to use, possible values: min_max, sypd_flattener, cpl_cost_balancer
        :param tts: Time To Solution ratio
        :param ets: Energy To Solution ratio
        :param step_fraction: Fraction of total processors to use for initial step size
        :param min_step: Minimum number of processors to adjust
        :param sypd_variance_threshold: Variance threshold as a fraction of mean SYPD to stop optimization
        :return True if a new configuration is found for any of the members, False otherwise
        """
        balanced = False
        print(f"\nStarting LB {method}")
        if method == "min_max":
            balanced = self.min_max_lb(default_step, min_step)
        elif method == "function_fit":
            balanced = self.function_fit(tts, ets, max_nproc, min_step)
        elif method == "sypd_flattener":
            balanced = self.sypd_flattener_lb(step_fraction, min_step)
        elif method == "cpl_cost_balancer":
            balanced = self.cpl_cost_balancer_lb(step_fraction, min_step)
        elif method == "regressor":
            balanced = self.regressor_lb()
        else:
            raise NotValidMethod(f"{method} is not a valid lb method")
        print(f"Finished LB {method}\n")
        
        self.compute_fitness(tts, ets)
        
        # Check SYPD variance for convergence
        one_converged = False
        for mem in range(self.nsamples):
            sypds = [self.metrics[self.ci][mem]["components"][comp]["sypd"] for comp in self.component_names]
            mean_sypd = sum(sypds) / len(sypds) if sypds else 0
            variance = statistics.variance(sypds) if len(sypds) > 1 else 0
            threshold = sypd_variance_threshold * mean_sypd
            print(f"{mem}: SYPD variance = {variance:.2f}, threshold = {threshold:.2f}")
            self.metrics[self.ci][mem]["coupled"]["variance"] = variance
            if variance < threshold:
                # one_converged = True
                print(f"{mem}: SYPD converged (variance {variance:.2f} <= {threshold:.2f})")
        
        if one_converged:
            print("One members' SYPDs reached ending condition, suspending jobs")
            self.set_jobs_as_suspended(sdate, expid)
            self.save_results()
            self.create_lb_plot()
            if self.ci > 0:
                self.create_metrics_plot()
            return False
        
        self.save_results()
        self.create_lb_plot()
        # if self.ci > 0:
        #     self.create_metrics_plot()
        
        return balanced

def parse_args():
    parser = argparse.ArgumentParser(
        description = "Auto Load-Balance: A tool developed at BSC to balance coupled EC-Earth experiments"
        )
    parser.add_argument(
        '--expid',
        type=str,
        default='',
        help='Autosubmit EXPID'
        )
    parser.add_argument(
        '--nchunks',
        type=str,
        default='',
        help='Autosubmit NCHUNKS'
        )
    parser.add_argument(
        '--nsamples',
        type=str,
        default='',
        help='NSAMPLES (ex-members)'
        )
    parser.add_argument(
        '--sdate',
        type=str,
        default='',
        help='Autosubmit SDATE'
        )
    parser.add_argument(
        '--hpcuser',
        type=str,
        default='',
        help='Autosubmit HPCUSER'
        )
    parser.add_argument(
        '--hpchost',
        type=str,
        default='',
        help='Autosubmit HPCHOST'
        )
    parser.add_argument(
        '--hpcrootdir',
        type=str,
        default='',
        help='Autosubmit HPCROOTDIR'
        )
    parser.add_argument(
        '--rootdir',
        type=str,
        default='',
        help='Autosubmit ROOTDIR'
        )
    parser.add_argument(
        '--model',
        type=str,
        default='',
        help='Autosubmit MODEL'
        )

    # Parse the arguments
    args = parser.parse_args()

    return args

def get_autosubmit_version(expid):
    """
    Get the autosubmit version.
    """

    version_3 = None
    version_4 = None

    # Try with version 3
    try:
        autosubmit_configuration = configparser.ConfigParser()
        autosubmit_configuration.optionxform = str.lower # Make option names case-insensitive by converting them to lowercase
        autosubmit_configuration.read(f"conf/autosubmit_{expid}.conf")
        version_3 = autosubmit_configuration['config']['autosubmit_version']
        print(f"Autosubmit version 3 found: {version_3}")
    except:
        version_3 = False

    # Try with version 4
    try:
        with open("conf/version.yml", "r") as f:
            version_yaml = yaml.safe_load(f)
        version_4 = version_yaml.get("CONFIG", {}).get("AUTOSUBMIT_VERSION", None)
    except:
        version_4 = False

    if version_3 is None or version_4 is None:
        raise SystemExit('Autosubmit version not found. Please check the configuration files.')
    
    version_str = version_3 if version_3 is not False else version_4
    version_tuple = tuple(x for x in version_str.split('.'))

    return version_tuple


if __name__ == "__main__":
    # Get arguments
    args = parse_args()

    autosubmit_version = get_autosubmit_version(args.expid)
    print(f"Creating jobs for autosubmit version: {autosubmit_version}")

    autosubmit_version_major = int(autosubmit_version[0])

    current_lb_fn = f"{args.rootdir}/auto_lb_workflow/data/current_iteration.yml"
    with open(current_lb_fn, "r", encoding="utf8") as current_lb_f:
        ci = yaml.safe_load(current_lb_f)['ci']
    
    lb = LB(
        nsamples=int(args.nsamples),
        nchunks=int(args.nchunks),
        root_dir=args.rootdir,
        ci=ci,
        autosubmit_version_major=autosubmit_version_major,
        )
    lb.load_metrics()
    
    config_fn = f"{args.rootdir}/auto_lb_workflow/config.yml"
    with open(config_fn, encoding="utf8") as file:
        config_dt = yaml.safe_load(file)

    auto_lb_df = config_dt["auto_lb"]
    toy_model_df = config_dt["toy_model"]

    new_config_found = lb.lb(
        sdate=args.sdate,
        expid=args.expid,
        method=auto_lb_df["lb_method"], 
        tts=auto_lb_df["tts"], 
        ets=1-auto_lb_df["tts"], 
        max_nproc=auto_lb_df["max_nproc"],
        # default_step=auto_lb_df["default_step"],
        # step_fraction=auto_lb_df["step_fraction"], 
        min_step=auto_lb_df["min_step"],
        # sypd_variance_threshold=auto_lb_df["sypd_variance_threshold"],
        )
    
    # if new_config_found:
    if ci < 9:
        print("Found a new configuration")
        lb.create_new_jobs(args.expid, toy_model_status = toy_model_df["status"])
        with open(current_lb_fn, "w", encoding="utf8") as current_lb_f:
            yaml.dump({"ci": ci + 1}, current_lb_f)
    else:
        print("Not possible to find new configurations in any of the members")
        lb.set_jobs_as_suspended(args.sdate, args.expid)
    
    for mem in range(int(args.nsamples)):
        subprocess.Popen(
            f"""ssh { args.hpcuser }@{ args.hpchost } "rm --recursive --force { args.hpcrootdir }/{ args.sdate }/fc{int(mem):02d}/runtime" """,
            shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        ).communicate()