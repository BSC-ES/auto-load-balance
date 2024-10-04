import pandas as pd
import yaml

EXPID = "%EXPID%"

LUCIA = "%LUCIA%"
NCHUNKS = int("%NUMCHUNKS%")
NMEMBERS = int("%NUMMEMBERS%")
SDATE = "%DATELIST%"

HPCUSER = "%HPCUSER%"
HPCHOST = "%HPCHOST%"
DT_HOST = "%DT_HOST%"
DT_USER = "%DT_USER%"

HPCROOTDIR = "%HPCROOTDIR%"
ROOTDIR = "%CURRENT_ROOTDIR%"
PROJDEST = "%PROJECT_DESTINATION%"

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
    :ivar metrics: matrix with ni + 1 rows and nmem columns containg a the member metrics dictionary
    in each cell 
    :ivar fastest_config: (i, j) indexes of the metrics matrix containing the fastest configuration
    :ivar component_names: list of components run in the experiment
    """
    def __init__(self, nmem : int, nchunks: int, root_dir : str, ci : int):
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
        lucia_dir = f"{self.root_dir}/lucia_logs_lb"

        # Get components name to create the metrics dictionary
        components_config_0 = {}
        with open(f"{self.root_dir}/nproc_config_0.yml", encoding="utf8") as nproc_config_f:
            components_config_0 = yaml.safe_load(nproc_config_f)
        self.component_names = components_config_0.keys()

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
            with open(f"{self.root_dir}/nproc_config_{it}.yml", encoding="utf8") as nproc_config_f:
                components_config = yaml.safe_load(nproc_config_f)
                print(components_config)

            for component in components_config:
                for i, member_nproc in enumerate(components_config[component]):
                    self.metrics[it][i]["components"][component]["nproc"] = member_nproc

            for mem in range(self.nmem):
                max_cpl_cost = 0
                min_cpl_cost = float("inf")
                for chunk in range(self.nchunks):
                    table = pd.read_csv(f"{lucia_dir}/lucia_logs_{it}_{mem}_{chunk + 1}/lucia_lite_results/table.csv", delimiter=",", header=0)
                    for i, component in enumerate(table["component_name"]):
                        if component == "Coupled":
                            component_dict = dictionary_pointer(self.metrics[it][mem], ["coupled"])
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

    def history_match(self, cm: int) -> bool:
        """
        Checks if there is any match with the previous members of cm
        :param cm: Member to check with the previous
        :pre The metrics data structure must be setup
        :post None
        :return Returns True if there is a match, False otherwise
        """
        for mem in range(cm):
            same_it_match = True
            for component in self.metrics[self.ni][mem]["components"]:
                prev_component_nprocs = self.metrics[self.ni][mem]["components"][component]["nproc"]
                curr_component_nprocs = self.metrics[self.ni][cm]["components"][component]["nproc"]
                if prev_component_nprocs != curr_component_nprocs:
                    same_it_match = False
                    break
            if same_it_match:
                return True

        for it in range(self.ni):
            for mem in range(self.nmem):
                other_it_match = True
                for component in self.metrics[self.ni][mem]["components"]:
                    prev_component_nprocs = self.metrics[it][mem]["components"][component]["nproc"]
                    curr_component_nprocs = self.metrics[self.ni][cm]["components"][component]["nproc"]
                    if prev_component_nprocs != curr_component_nprocs:
                        other_it_match = False
                        break
                if other_it_match:
                    return True

        return False

    def min_max_lb(self, default_step = 20, min_step = 5) -> bool:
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
            step = default_step
            new_mem_config = False
            while (not new_mem_config) and (step >= min_step):
                for component in self.metrics[self.ni][mem]["components"]:
                    curr_it_nproc = self.metrics[self.ci][mem]["components"][component]["nproc"]
                    self.metrics[self.ni][mem]["components"][component]["nproc"] = curr_it_nproc
                    if component == self.metrics[self.ci][mem]["max_cpl_component"]:
                        self.metrics[self.ni][mem]["components"][component]["nproc"] -= step
                    if component == self.metrics[self.ci][mem]["min_cpl_component"]:
                        self.metrics[self.ni][mem]["components"][component]["nproc"] += step

                step /= 2
                step = int(step)
                new_mem_config = not self.history_match(mem)
                found_new_config = found_new_config or new_mem_config

            if not new_mem_config:
                print(f"Min step reached without any new configuartion for member {mem}")
                for component in self.metrics[self.ni][mem]["components"]:
                    curr_it_nproc = self.metrics[self.ci][mem]["components"][component]["nproc"]
                    self.metrics[self.ni][mem]["components"][component]["nproc"] = curr_it_nproc

        return found_new_config

    def create_plot(self) -> None:
        """
        Creates a plot of all tested configurations highlighting the best among them
        :pre The metrics data structure must be setup and the fitness computed
        :post Generates a plot called graph.png in the self.root_dir
        """
        try:
            import graphviz
        except ModuleNotFoundError:
            print("Module graphviz not installed, unable to create the plot")
            return

        gv = graphviz.Digraph()

        for it in range(self.ni):
            for mem in range(self.nmem):
                node_name = f"node_{it}_{mem}"

                curr_nproc = int(self.metrics[it][mem]["coupled"]["nproc"])
                curr_sypd = self.metrics[it][mem]["coupled"]["sypd"]
                curr_cpl_cost = self.metrics[it][mem]["coupled"]["cpl_cost"]
                curr_chsy = self.metrics[it][mem]["coupled"]["chsy"]
                curr_fitness = self.metrics[it][mem]["coupled"]["fitness"]

                if self.fastest_config == (it, mem):
                    gv.attr("node", shape="box", color="darkolivegreen2", style="filled")
                else:
                    gv.attr("node", shape="box", color="white", style="filled")
                label = f"lb-iter {it}, test {mem}\n{curr_nproc}\nSYPD={curr_sypd:.2f}\nCHSY={curr_chsy:.2f}\nCpl_cost={curr_cpl_cost:.2f}\nfitness={curr_fitness:.2f}"
                gv.node(node_name, label)
                if it < self.ci - 1:
                    gv.edge(f"node_{it}_{mem}" f"node_{it + 1}_{mem}")
        gv.render("graph", format="png", directory=self.root_dir)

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
            total_nproc = 0
            for component in self.component_names:
                component_next_nproc = self.metrics[self.ni][mem]["components"][component]["nproc"]
                jobs_content = jobs_content.replace(f"{component}_nprocs_{self.ni}_{mem}", f"{component_next_nproc}")
                total_nproc += component_next_nproc
            jobs_content = jobs_content.replace(f"total_nproc_{self.ni}_{mem}", f"{len(self.component_names) + 1}")

        with open(jobs_fn, "w", encoding="utf8") as jobs_f:
            jobs_f.write(jobs_content)

    def suspend_jobs(self, sdate : str, expid : str) -> None:
        """
        Suspends the AS jobs of the next iteration
        :param sdate: start date of the current experiment
        :param expid: AS experiment id
        :post ROOT_DIR/pkl/updated_list_EXPID.txt is created, and contains the jobs to suspend
        """
        with open(f"{self.root_dir}/pkl/updated_list_{expid}.txt", "w", encoding="utf8") as status_f:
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
        config_results = {}
        for component in self.metrics[self.ni][0]["components"]:
            config_results[component] = [0] * self.nmem
            for mem in range(self.nmem):
                config_results[component][mem] = self.metrics[self.ni][mem]["components"][component]["nproc"]

        with open(f"{self.root_dir}/nproc_config_{self.ni}.yml", "w", encoding="utf8") as nproc_f:
            yaml.dump(config_results, nproc_f)

        for it in range(self.ni):
            fitness_results = [0] * self.nmem
            for mem in range(self.nmem):
                mem_f = self.metrics[it][mem]["coupled"]["fitness"]
                fitness_results[mem] = f"{mem_f:02f}"
            with open(f"{self.root_dir}/fitness_results_{it}.yml", "w", encoding="utf8") as fitness_f:
                yaml.dump(fitness_results, fitness_f)

        with open(f"{self.root_dir}/current.lb.iteration", "w", encoding="utf8") as clbi_f:
            clbi_f.write(f"{self.ni}")

    def lb(self, method: str = "min_max", tts: float = 0.5, ets: float = 0.5) -> bool:
        """
        Runs the load balance method, computes the fitness and saves the results
        :param method: Load balance method to use, possible values: min_max
        :param tts: Time To Solution ratio
        :param ets: Energy To Solution ratio
        :post Modifies the AS jobs if a new configuration is found, if not creates the plot
        :return True if a new configuartion is found for any of the members, False otherwise
        and stops the workflow
        """
        balanced = False
        if method == "min_max":
            balanced = self.min_max_lb()
        else:
            raise NotValidMethod(f"{method} is not a valid lb method")

        self.compute_fitness(tts, ets)

        self.save_results()

        return balanced

if __name__ == "__main__":
    with open(f"{ROOTDIR}/current.lb.iteration", "r", encoding="utf8") as ci_f:
        CI = int(ci_f.read())

    lb = LB(NMEMBERS, NCHUNKS, ROOTDIR, CI)
    lb.load_metrics()
    new_config_found = lb.lb("min_max", 0.5, 0.5)
    if new_config_found:
        print("Found a new configuration")
        lb.create_new_jobs(EXPID)
    else:
        print("Not possible to find new configurations in any of the members")
        lb.suspend_jobs(SDATE, EXPID)
        lb.create_plot()

    lb.lb("min_max", 0.5, 0.5)
