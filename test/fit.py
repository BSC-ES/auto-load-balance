#!/shared/earth/easybuild/rocky/8.4/x86_64/software/ESMValTool/2.11.0/bin/python


from typing import List, Dict, Tuple, Optional
from pathlib import Path
from statistics import variance as var
from auto_lb_workflow.src.config.config_manager import ConfigManager
from auto_lb_workflow.src.config.models import Config, ToyModelConfig
from auto_lb_workflow.src.core.exceptions import NotValidMethod
from auto_lb_workflow.src.plotters.base import *


class LoadBalancer:
    """Main class to orchestrate load balancing for HPC models."""
    def __init__(self, nsamples: int, nchunks: int, root_dir: str, ci: int, component_names: list, autosubmit_version_major: int = 4, dataset = "auto_lb_workflow/test/simulation_data.csv"):
        self.dataset = dataset
        self.ci = ci
        self.ni = ci + 1
        self.root_dir = Path(root_dir)
        self.nsamples = nsamples
        self.nchunks = nchunks
        self.autosubmit_version_major = autosubmit_version_major
        self.metrics = [[{"components": {"COMP1": {"nproc": 0}, "COMP2": {"nproc": 0}, "COMP3": {"nproc": 0}}},{"components": {"COMP1": {"nproc": 0}, "COMP2": {"nproc": 0}, "COMP3": {"nproc": 0}}},{"components": {"COMP1": {"nproc": 0}, "COMP2": {"nproc": 0}, "COMP3": {"nproc": 0}}},{"components": {"COMP1": {"nproc": 0}, "COMP2": {"nproc": 0}, "COMP3": {"nproc": 0}}},{"components": {"COMP1": {"nproc": 0}, "COMP2": {"nproc": 0}, "COMP3": {"nproc": 0}}}],[{"components": {"COMP1": {"nproc": 0}, "COMP2": {"nproc": 0}, "COMP3": {"nproc": 0}}},{"components": {"COMP1": {"nproc": 0}, "COMP2": {"nproc": 0}, "COMP3": {"nproc": 0}}},{"components": {"COMP1": {"nproc": 0}, "COMP2": {"nproc": 0}, "COMP3": {"nproc": 0}}},{"components": {"COMP1": {"nproc": 0}, "COMP2": {"nproc": 0}, "COMP3": {"nproc": 0}}},{"components": {"COMP1": {"nproc": 0}, "COMP2": {"nproc": 0}, "COMP3": {"nproc": 0}}}]] # dummy metrics, not used
        self.component_names = component_names
        self.fastest_config: Optional[Tuple[int, int]] = None
    
    def _run_function_fit(self, config: Config) -> bool:
        from ..src.balancers.function_fit import FunctionFitLoadBalancer
        lb = FunctionFitLoadBalancer(self)
        return lb, lb.run(config.tts, 1 - config.tts, config.min_nproc, config.max_nproc, config.min_step, dataset = self.dataset)
    
    def _plot_function_fit(self, lb, config: Config) -> bool:
        from ..src.plotters.function_fit import FunctionFitPlotter
        plotter = FunctionFitPlotter(lb)
        plotter.plot_fitting_curves()
        plotter.plot_pareto_front()

    def run(self, config: Config, method: str) -> bool:
        """Run the load balancing process."""
        # optimize
        
        lb_methods = {
            "function_fit": self._run_function_fit,
        }
        
        if method not in lb_methods:
            raise NotValidMethod(f"{method} is not a valid load balancing method")
        
        print(f"\nStarting LB {method}")
        lb, balanced = lb_methods[method](config)
        print(f"Finished LB {method}\n")
        
        # plot
        plotter_methods = {
            "function_fit": self._plot_function_fit,
        }
        
        print(f"\nStarting plotting {method}")
        plotter_methods[method](lb, config)
        print(f"Finished plotting {method}\n")

        return balanced


if __name__ == "__main__":
    lb = LoadBalancer(
        nsamples = 5,
        nchunks = 2,
        root_dir = "/esarchive/autosubmit/a9bb/auto_lb_workflow/test",
        dataset = "simulation_data_1.csv",
        ci = 0,
        component_names = ['COMP1','COMP2','COMP3'],
        autosubmit_version_major = 3
        )
    
    config_fn = "/esarchive/autosubmit/a9bb/auto_lb_workflow/config.yml"
    config, toy_model = ConfigManager.load_config(config_fn)

    balanced = lb.run(
        config=config,
        method=config.lb_method
    )
