import yaml
import pandas as pd
from pathlib import Path
from typing import List, Dict

import sys

def dictionary_pointer(dictionary, address):
    """
    Creates or retrieves a dictionary section based on the provided address.
    
    Args:
        dictionary: The dictionary to navigate or modify.
        address: List of keys to traverse or create.
    
    Returns:
        Dictionary section at the specified address.
    """
    def initialize_dictionary_section(d, section):
        if section not in d:
            d[section] = {}
        return d[section]
    
    for step in address:
        dictionary = initialize_dictionary_section(dictionary, step)
    
    return dictionary

class MetricsManager:
    """Loads performance metrics for the load balancer."""
    
    def __init__(self, root_dir: str, ci: int, ni: int, nsamples: int, nchunks: int, metrics: List[List[Dict]], component_names: List[str]):
        """Initialize with load balancer parameters."""
        self.root_dir = Path(root_dir)
        self.ci = ci
        self.ni = ni
        self.nsamples = nsamples
        self.nchunks = nchunks
        self.metrics = metrics
        self.component_names = component_names
    
    def load_metrics(self) -> None:
        """
        Loads metrics for all samples and iterations up to ci.
        
        Postcondition:
            The metrics data structure contains all data for all members and iterations.
        """
        lucia_dir = self.root_dir / "auto_lb_workflow/out/logs/load_balance"

        # Get component names from nproc_config_0.yml
        components_config_0 = {}
        config_file = self.root_dir / "auto_lb_workflow/out/nproc_config_0.yml"
        with config_file.open("r", encoding="utf8") as nproc_config_f:
            components_config_0 = yaml.safe_load(nproc_config_f)
        self.component_names = list(components_config_0.keys())

        # Initialize metrics structure
        self.metrics = [
            [{
                "components": {k: {"sypd": 0, "cpl_cost": 0, "chsy": 0, "nproc": 0} for k in self.component_names},
                "coupled": {"sypd": 0, "cpl_cost": 0, "chsy": 0, "nproc": 0, "fitness": 0},
                "max_cpl_component": "",
                "min_cpl_component": ""
            } for _ in range(self.nsamples)] for _ in range(self.ni + 1)]

        for it in range(self.ni):
            components_config = {}
            config_file = self.root_dir / f"auto_lb_workflow/out/nproc_config_{it}.yml"
            with config_file.open("r", encoding="utf8") as nproc_config_f:
                components_config = yaml.safe_load(nproc_config_f)
                print(f"Loaded nproc_config_{it}.yml: {components_config}")

            for mem in range(self.nsamples):
                for component in components_config:
                    member_nproc = components_config[component][mem]
                    self.metrics[it][mem]["components"][component]["nproc"] = member_nproc
                    self.metrics[it][mem]["coupled"]["nproc"] += member_nproc
            
            if self.ci > 0 and it < self.ci:
                variance_file = self.root_dir / f"auto_lb_workflow/out/variance_results_{it}.yml"
                with variance_file.open("r", encoding="utf8") as variance_f:
                    variance_results = yaml.safe_load(variance_f)
                    for mem in range(self.nsamples):
                        self.metrics[it][mem]["coupled"]["variance"] = variance_results[mem]

            for mem in range(self.nsamples):
                max_cpl_cost = 0
                min_cpl_cost = float("inf")
                for chunk in range(self.nchunks):
                    table_file = lucia_dir / f"lucia_logs_{it}_{mem}_{chunk + 1}/lucia_lite_results/table.csv"
                    if not table_file.exists():
                        print(f"Warning: Metrics file {table_file} not found")
                        continue
                    table = pd.read_csv(table_file, delimiter=",", header=0)
                    for i, component in enumerate(table["component_name"]):
                        if component == "Coupled":
                            component_dict = dictionary_pointer(self.metrics[it][mem], ["coupled"])
                        elif component not in self.component_names:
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

                # if it == self.ci:
                #     mem_max_component = self.metrics[it][mem]["max_cpl_component"]
                #     print(self.metrics)
                #     print(f"it {it}")
                #     print(f"mem {mem}")
                #     print(f"mem_max_component {mem_max_component}")
                #     print(f"mem_max_component = self.metrics[it][mem] {self.metrics[it][mem]}")
                #     sys.exit()
                #     mem_max_cpl_cost = self.metrics[it][mem]["components"][mem_max_component]["cpl_cost"]
                #     mem_min_component = self.metrics[it][mem]["min_cpl_component"]
                #     mem_min_cpl_cost = self.metrics[it][mem]["components"][mem_min_component]["cpl_cost"]
                #     print(f"{mem}: Max cpl cost component: {mem_max_component} with {mem_max_cpl_cost}")
                #     print(f"{mem}: Min cpl cost component: {mem_min_component} with {mem_min_cpl_cost}")

    def save_results(self, elements) -> None:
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
        
        with open(f"{self.root_dir}/auto_lb_workflow/out/nproc_config_{self.ni}.yml", "w", encoding="utf8") as nproc_f:
            yaml.dump(config_results, nproc_f)

        # Save coupled metrics
        for e in elements:
            for it in range(self.ni):
                results = [0] * self.nsamples
                for mem in range(self.nsamples):
                    mem_v = self.metrics[it][mem]["coupled"][str(e)]
                    results[mem] = float(f"{mem_v:02f}")
                filename = f"{self.root_dir}/auto_lb_workflow/out/{e}_results_{it}.yml"
                with open(filename, "w", encoding="utf8") as f:
                    yaml.dump(results, f)
