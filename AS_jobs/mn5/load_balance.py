import pandas as pd
import yaml
import subprocess

EXPID = "%EXPID%"
NCHUNKS = int("%NUMCHUNKS%")
NMEMBERS = int("%NUMMEMBERS%")
SDATE = "%DATELIST%"
HPCUSER = "%HPCUSER%"
HPCHOST = "%HPCHOST%"
HPCROOTDIR = "%HPCROOTDIR%"
ROOTDIR = "%CURRENT_ROOTDIR%"
MODEL = "%MODEL%"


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

    :ivar nmem: number of workflow's members  
    :ivar nchunks: number of workflow's chunks
    :ivar root_dir: current experiment root directory
    :ivar ci: current iteration, starting from 0
    :ivar ni: next iteration, ci + 1
    :ivar metrics: matrix with ni + 1 rows and nmem columns containing a the member metrics dictionary
    in each cell 
    :ivar fastest_config: (i, j) indexes of the metrics matrix containing the fastest configuration
    :ivar component_names: list of components run in the experiment
    """
    def __init__(self, nmem : int, nchunks: int, root_dir : str, ci: int):
        self.ci = ci
        self.ni = ci + 1
        self.root_dir = root_dir
        self.nmem = nmem
        self.nchunks = nchunks
        self.metrics = None
        self.fastest_config = None
        self.component_names = None


    def load_metrics(self) -> None:
        """
        Loads the metrics for all self.nmembers and all iterations up to self.ci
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
            } for _ in range(self.nmem)] for _ in range(self.ni + 1)]

        for it in range(self.ni):
            components_config = {}
            with open(f"{self.root_dir}/auto_lb_workflow/data/nproc_config_{it}.yml", encoding="utf8") as nproc_config_f:
                components_config = yaml.safe_load(nproc_config_f)
                print(components_config)

            for mem in range(self.nmem):
                for component in components_config:
                    member_nproc = components_config[component][mem]
                    self.metrics[it][mem]["components"][component]["nproc"] = member_nproc
                    self.metrics[it][mem]["coupled"]["nproc"] += member_nproc

            for mem in range(self.nmem):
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
            for mem in range(self.nmem):
                max_chsy = max(self.metrics[it][mem]["coupled"]["chsy"], max_chsy)
                max_sypd = max(self.metrics[it][mem]["coupled"]["sypd"], max_sypd)
                min_chsy = min(self.metrics[it][mem]["coupled"]["chsy"], min_chsy)
                min_sypd = min(self.metrics[it][mem]["coupled"]["sypd"], min_sypd)

        max_fitness = 0.
        for it in range(self.ni):
            for mem in range(self.nmem):
                curr_sypd = self.metrics[it][mem]["coupled"]["sypd"]
                sypd_f = (curr_sypd - min_sypd) / (max_sypd - min_sypd)

                curr_chsy = self.metrics[it][mem]["coupled"]["chsy"]
                chsy_f = 1 - (curr_chsy - min_chsy) / (max_chsy - min_chsy)

                fitness = ets * chsy_f + tts * sypd_f
                if max_fitness < fitness:
                    self.fastest_config = (it, mem)
                    max_fitness = fitness
                self.metrics[it][mem]["coupled"]["fitness"] = fitness

    def history_match(self, cm: int, min_step: int) -> bool:
        """
        Checks if there is any match with the previous members of cm
        :param cm: Member to check with the previous
        :pre The metrics data structure must be setup
        :post None
        :return Returns True if there is a match, False otherwise
        """
        for mem in range(cm):
            same_it_match = True
            for component in self.component_names:
                mem_component_nproc = self.metrics[self.ni][mem]["components"][component]["nproc"]
                cm_component_nproc = self.metrics[self.ni][cm]["components"][component]["nproc"]
                same_it_match = same_it_match and (abs(mem_component_nproc - cm_component_nproc) < min_step) 
                if not same_it_match:
                    break      
            if same_it_match:
                print(f"{mem}: Match in the same iteration {self.ni}, member {mem}")
                return True

        for it in range(self.ni):
            for mem in range(self.nmem):
                other_it_match = True
                for component in self.component_names:
                    mem_component_nproc = self.metrics[it][mem]["components"][component]["nproc"]
                    cm_component_nproc = self.metrics[self.ni][cm]["components"][component]["nproc"]
                    other_it_match = other_it_match and (abs(mem_component_nproc - cm_component_nproc) < min_step) 
                    if not other_it_match:
                        break
                if other_it_match:
                    print(f"{mem}: Match in iteration {it}, member {mem}")
                    return True

        return False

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
        found_new_config = False
        for mem in range(self.nmem):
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
                    self.set_job_as_completed(SDATE, EXPID, mem)
                for component in self.metrics[self.ni][mem]["components"]:
                    curr_it_nproc = self.metrics[self.ci][mem]["components"][component]["nproc"]
                    self.metrics[self.ni][mem]["components"][component]["nproc"] = curr_it_nproc
        
        return found_new_config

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

        fig, axs = plt.subplots(self.ni, self.nmem, figsize=(4*self.nmem, 4*self.ni))
        plt.subplots_adjust(hspace=0.2, wspace=0.2)

        def get_gradient(fitness, min_fitness_global, max_fitness_global):
            normalized = (fitness - min_fitness_global) / (max_fitness_global - min_fitness_global)
            return plt.cm.Greens(normalized)

        # Find min/max fitness for each iteration
        # Pre-compute global fitnesses matrix
        fitnesses_global = [self.metrics[it][m]['coupled']['fitness'] for m in range(self.nmem) for it in range(self.ni)]

        for it in range(self.ni):
            for mem in range(self.nmem):
                ax = axs[it][mem] if self.ni > 1 else axs[mem]
                
                # Create text for each section
                header = f"iter {it}, test {mem}"
                
                components = ""
                for comp in self.component_names:
                    nproc = self.metrics[it][mem]["components"][comp]["nproc"]
                    components += f"{comp}: {nproc}\n"
                
                metrics = (
                    f"SYPD={self.metrics[it][mem]['coupled']['sypd']:.2f}\n"
                    f"CHSY={self.metrics[it][mem]['coupled']['chsy']:.2f}\n"
                    f"Cpl_cost={self.metrics[it][mem]['coupled']['cpl_cost']:.2f}"
                    )
                
                fitness = f"fitness={self.metrics[it][mem]['coupled']['fitness']:.4f}"
                
                # Color background based on fitness
                fitness_val = self.metrics[it][mem]['coupled']['fitness']

                bg_color = get_gradient(fitness_val, min(fitnesses_global), max(fitnesses_global))
                ax.set_facecolor(bg_color)
                
                # Add text with black color for readability
                color = 'white' if fitness_val > 0.7 else 'black'
                ax.text(0.5, 0.9, header, ha='center', va='center', color=color)
                ax.text(0.5, 0.65, components, ha='center', va='center', color=color)
                ax.text(0.5, 0.35, metrics, ha='center', va='center', color=color)
                ax.text(0.5, 0.1, fitness, ha='center', va='center', color=color)
                
                # Add border to best configuration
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
            
        # Create figure with metrics + proc counts as rows and members as columns
        fig, axs = plt.subplots(5, self.nmem, figsize=(.7*self.ci*self.nmem, 10))
        if self.nmem == 1:
            axs = axs.reshape(-1, 1)

        # Create custom colormap from light red to light green
        colors = LinearSegmentedColormap.from_list('custom', ['#ff0000', '#c69c6c', '#008000'])

        # Create smooth x values for interpolation
        iterations = np.array(list(range(self.ni)))
        x_smooth = np.linspace(min(iterations), max(iterations), 200)

        metric_names = ['SYPD', 'CHSY', 'CPL_COST', 'Fitness']
        metric_keys = ['sypd', 'chsy', 'cpl_cost', 'fitness']
        better_higher = [True, False, False, True]
        y_labels = ['SYPD', 'CHSY', 'CPL_COST (%)', 'Fitness']

        # Add column titles
        for mem in range(self.nmem):
            axs[0][mem].set_title(f'Member {mem}')

        # For each metric (first 4 rows)
        for metric_idx, (name, key, higher, ylabel) in enumerate(zip(metric_names, metric_keys, better_higher, y_labels)):
            # Find global min/max for this metric across all members
            global_values = [self.metrics[it][mem]['coupled'][key] 
                   for mem in range(self.nmem)
                   for it in range(self.ni)]
            global_min = min(global_values)
            global_max = max(global_values)
            
            # For each member (columns)
            for mem in range(self.nmem):
                values = np.array([self.metrics[it][mem]['coupled'][key] for it in range(self.ni)])
                pchip = PchipInterpolator(iterations, values)
                smooth_values = pchip(x_smooth)
                
                # Normalize using global min/max
                norm_values = (smooth_values - global_min) / (global_max - global_min if global_max != global_min else 1)
                
                if not higher:
                    norm_values = 1 - norm_values
                
                for i in range(len(x_smooth)-1):
                    avg_color = colors(0.5 * (norm_values[i] + norm_values[i+1]))
                    axs[metric_idx][mem].plot(x_smooth[i:i+2], smooth_values[i:i+2], '-', c=avg_color, linewidth=2)
                    
                axs[metric_idx][mem].scatter(iterations, values, c='black', zorder=5)
                
                if mem == 0:
                    axs[metric_idx][mem].set_ylabel(f'{ylabel}\n({"higher" if higher else "lower"} is better)')
                
                axs[metric_idx][mem].grid(True)

        # Add processor count bars in last row
        components = list(self.metrics[0][0]["components"].keys())
        width = 0.8 / len(components)
        
        for mem in range(self.nmem):
            for i, comp in enumerate(components):
                proc_counts = [self.metrics[it][mem]["components"][comp]["nproc"] for it in range(self.ni)]
                x = np.array(range(self.ni)) + (i - len(components)/2 + 0.5) * width
                axs[4][mem].bar(x, proc_counts, width, label=comp)
            
            if mem == 0:
                axs[4][mem].legend()
                axs[4][mem].set_ylabel('Processor Count')
            axs[4][mem].set_xlabel('Iteration')
            axs[4][mem].grid(True)

        # Adjust layout
        plt.tight_layout()

        # Save plot
        plt.savefig(f"{self.root_dir}/auto_lb_workflow/data/graph_metrics_{self.ci}.png")
        plt.close()


    def create_new_jobs(self, expid) -> None:
        """
        Modifies the AS jobs configuration to add the new processors configuration
        :param expid: AS experiment id
        :pre The lb algorithm has to had been run
        :post Generates a plot called graph.png in the experiment's root dir
        """
        jobs_fn = f"{self.root_dir}/conf/jobs_{expid}.conf"
        with open(jobs_fn, "r", encoding="utf8") as jobs_f:
            jobs_content = jobs_f.read()

        for mem in range(self.nmem):
            # TODO: casos no-toy model
            # total_nproc = 0
            for component in self.component_names:
                component_next_nproc = self.metrics[self.ni][mem]["components"][component]["nproc"]
                jobs_content = jobs_content.replace(f"{component}_{self.ni}_{mem}", f"{component_next_nproc}")
                # if MODEL == "toy_model":
                #     total_nproc += 1
                # else:
                #     total_nproc += component_next_nproc

            # jobs_content = jobs_content.replace(f"total_nproc_{self.ni}_{mem}", f"{total_nproc}")

        with open(jobs_fn, "w", encoding="utf8") as jobs_f:
            jobs_f.write(jobs_content)
    
    def set_job_as_completed(self, sdate : str, expid : str, mem : str) -> None:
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

    def set_jobs_as_suspended(self, sdate : str, expid : str) -> None:
        """
        Suspends the AS jobs of the next iteration
        :param sdate: start date of the current experiment
        :param expid: AS experiment id
        :post ROOT_DIR/pkl/updated_list_EXPID.txt is created, and contains the jobs to suspend
        """
        job_list_fn = f"{self.root_dir}/pkl/updated_list_{expid}.txt"
        with open(job_list_fn, "w", encoding="utf8") as status_f:
            for mem in range(self.nmem):
                suspend_cmd = f"{expid}_{sdate}_fc{mem:02}_1_SIM_{self.ni}_{mem} SUSPENDED\n"
                status_f.write(suspend_cmd)

    def save_results(self) -> None:
        """
        Saves the new processors configuration into a yaml file and all recomputed fitness
        into different yaml files for each iteration
        :pre The lb algorithm has to had been run and the fitness computed
        :post A new file with the new processors config is created and a file for each iteration
        containing the fitness of all the members
        """
        # New processors configuration
        config_results = {}
        for component in self.metrics[self.ni][0]["components"]:
            config_results[component] = [0] * self.nmem
            for mem in range(self.nmem):
                config_results[component][mem] = self.metrics[self.ni][mem]["components"][component]["nproc"]

        with open(f"{self.root_dir}/auto_lb_workflow/data/nproc_config_{self.ni}.yml", "w", encoding="utf8") as nproc_f:
            yaml.dump(config_results, nproc_f)

        # Fitness results
        for it in range(self.ni):
            fitness_results = [0] * self.nmem
            for mem in range(self.nmem):
                mem_f = self.metrics[it][mem]["coupled"]["fitness"]
                fitness_results[mem] = float(f"{mem_f:02f}")
            fitness_fn = f"{self.root_dir}/auto_lb_workflow/data/fitness_results_{it}.yml"
            with open(fitness_fn, "w", encoding="utf8") as fitness_f:
                yaml.dump(fitness_results, fitness_f)

        # SYPD
        for it in range(self.ni):
            sypd_results = [0] * self.nmem
            for mem in range(self.nmem):
                mem_sypd = self.metrics[it][mem]["coupled"]["sypd"]
                sypd_results[mem] = float(f"{mem_sypd:02f}")
            sypd_fn = f"{self.root_dir}/auto_lb_workflow/data/sypd_results_{it}.yml"
            with open(sypd_fn, "w", encoding="utf8") as sypd_f:
                yaml.dump(sypd_results, sypd_f)

        # CHSY
        for it in range(self.ni):
            chsy_results = [0] * self.nmem
            for mem in range(self.nmem):
                mem_chsy = self.metrics[it][mem]["coupled"]["chsy"]
                chsy_results[mem] = float(f"{mem_chsy:02f}")
            chsy_fn = f"{self.root_dir}/auto_lb_workflow/data/chsy_results_{it}.yml"
            with open(chsy_fn, "w", encoding="utf8") as chsy_f:
                yaml.dump(chsy_results, chsy_f)
        
        # Cpl_cost
        for it in range(self.ni):
            cpl_cost_results = [0] * self.nmem
            for mem in range(self.nmem):
                mem_cpl_cost = self.metrics[it][mem]["coupled"]["cpl_cost"]
                cpl_cost_results[mem] = float(f"{mem_cpl_cost:02f}")
            cpl_cost_fn = f"{self.root_dir}/auto_lb_workflow/data/cpl_cost_results_{it}.yml"
            with open(cpl_cost_fn, "w", encoding="utf8") as cpl_cost_f:
                yaml.dump(cpl_cost_results, cpl_cost_f)

    def lb(self, method: str = "min_max", tts: float = 0.5, ets: float = 0.5, default_step: int = 56, min_step: int = 14) -> bool:
        """
        Runs the load balance method, computes the fitness and saves the results
        :param method: Load balance method to use, possible values: min_max
        :param tts: Time To Solution ratio
        :param ets: Energy To Solution ratio
        :return True if a new configuartion is found for any of the members, False otherwise
        and stops the workflow
        """
        balanced = False
        print(f"\nStarting LB {method}")
        if method == "min_max":
            balanced = self.min_max_lb(default_step, min_step)
        else:
            raise NotValidMethod(f"{method} is not a valid lb method")
        print(f"Finished LB {method}\n")

        self.compute_fitness(tts, ets)
        self.save_results()
        lb.create_lb_plot()
        if self.ci > 0:
            lb.create_metrics_plot()

        return balanced

if __name__ == "__main__":
    current_lb_fn = f"{ROOTDIR}/auto_lb_workflow/data/current_iteration.yml"
    with open(current_lb_fn, "r", encoding="utf8") as current_lb_f:
        CI = yaml.safe_load(current_lb_f)['ci']

    lb = LB(NMEMBERS, NCHUNKS, ROOTDIR, CI)
    lb.load_metrics()

    config_fn = f"{ROOTDIR}/auto_lb_workflow/config.yml"
    with open(config_fn, encoding="utf8") as config_f:
        config_df = yaml.safe_load(config_f)["auto_lb"]

    LB_METHOD = config_df["lb_method"]
    NUM_MEMBERS = config_df["num_members"]
    TTS = config_df["tts"]
    ETS = 1 - TTS
    STEP = config_df["default_step"]
    MIN_STEP = config_df["min_step"]
    new_config_found = lb.lb(LB_METHOD, TTS, ETS, STEP, MIN_STEP)
    if new_config_found:
        print("Found a new configuration")
        lb.create_new_jobs(EXPID)
        with open(current_lb_fn, "w", encoding="utf8") as current_lb_f:
            yaml.dump({"ci": CI + 1}, current_lb_f)
    else:
        print("Not possible to find new configurations in any of the members")
        lb.set_jobs_as_suspended(SDATE, EXPID)

    for mem in range(NMEMBERS):
        subprocess.Popen(f""" ssh {HPCUSER}@{HPCHOST} "rm --recursive --force {HPCROOTDIR}/{SDATE}/fc{int(mem):02d}/runtime" """, shell = True, stdout = subprocess.PIPE, stderr = subprocess.PIPE).communicate()