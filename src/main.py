from typing import List, Dict, Tuple, Optional
from pathlib import Path
from statistics import variance as var
from .metrics.metrics_manager import MetricsManager
from .config.models import Config, ToyModelConfig
from .core.exceptions import NotValidMethod
from .plotters.base import *

class LoadBalancer:
    """Main class to orchestrate load balancing for HPC models."""
    def __init__(self, nsamples: int, nchunks: int, root_dir: str, ci: int, autosubmit_version_major: int = 4):
        self.ci = ci
        self.ni = ci + 1
        self.root_dir = Path(root_dir)
        self.nsamples = nsamples
        self.nchunks = nchunks
        self.autosubmit_version_major = autosubmit_version_major
        self.metrics = []
        self.component_names = []
        self.metrics_manager = MetricsManager(self.root_dir, self.ci, self.ni, self.nsamples, self.nchunks, self.metrics, self.component_names)
        self.metrics: List[List[Dict]] = self.metrics_manager.metrics
        self.component_names: List[str] = self.metrics_manager.component_names
        self.fastest_config: Optional[Tuple[int, int]] = None

    def _run_min_max(self, config: Config) -> bool:
        from .balancers.min_max import MinMaxLoadBalancer
        lb = MinMaxLoadBalancer(self)
        return lb, lb.run(config.default_step, config.min_step)
    
    def _run_function_fit(self, config: Config) -> bool:
        from .balancers.function_fit import FunctionFitLoadBalancer
        lb = FunctionFitLoadBalancer(self)
        return lb, lb.run(config.tts, 1 - config.tts, config.min_nproc, config.max_nproc, config.min_step)

    def _run_sypd_flattener(self, config: Config) -> bool:
        from .balancers.sypd_flattener import SypdFlattenerLoadBalancer
        lb = SypdFlattenerLoadBalancer(self)
        return lb, lb.run(config.step_fraction, config.min_step)

    def _run_cpl_cost_balancer(self, config: Config) -> bool:
        from .balancers.cpl_cost_balancer import CplCostBalancerLoadBalancer
        lb = CplCostBalancerLoadBalancer(self)
        return lb, lb.run(config.step_fraction, config.min_step)

    def _run_regressor(self, config: Config) -> bool:
        from .balancers.regressor import RegressorLoadBalancer
        lb = RegressorLoadBalancer(self)
        return lb, lb.run()

    def _plot_min_max(self, lb, config: Config) -> bool:
        from .plotters.min_max import MinMaxPlotter
        plotter = MinMaxPlotter(lb)
        plotter.run()
    
    def _plot_function_fit(self, lb, config: Config) -> bool:
        from .plotters.function_fit import FunctionFitPlotter
        plotter = FunctionFitPlotter(lb)
        plotter.run()

    def load_metrics(self) -> None:
        """Load metrics for all samples and iterations."""
        self.metrics_manager.load_metrics()
        self.metrics = self.metrics_manager.metrics
        self.component_names = self.metrics_manager.component_names

    def compute_fitness(self, tts: float = 0.5, ets: float = 0.5) -> None:
        """Compute fitness for all members and iterations."""
        max_chsy = max_sypd = 0
        min_chsy = min_sypd = float("inf")
        
        for it in range(self.ni):
            for mem in range(self.nsamples):
                max_chsy = max(self.metrics[it][mem]["coupled"]["chsy"], max_chsy)
                max_sypd = max(self.metrics[it][mem]["coupled"]["sypd"], max_sypd)
                min_chsy = min(self.metrics[it][mem]["coupled"]["chsy"], min_chsy)
                min_sypd = min(self.metrics[it][mem]["coupled"]["sypd"], min_sypd)
        
        max_fitness = 0.0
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

    def run(self, sdate: str, expid: str, config: Config, toy_model: ToyModelConfig, method: str) -> bool:
        """Run the load balancing process."""
        lb_methods = {
            "min_max": self._run_min_max,
            "function_fit": self._run_function_fit,
            "sypd_flattener": self._run_sypd_flattener,
            "cpl_cost_balancer": self._run_cpl_cost_balancer,
            "regressor": self._run_regressor,
        }
        
        if method not in lb_methods:
            raise NotValidMethod(f"{method} is not a valid load balancing method")
        
        print(f"\nStarting LB {method}")
        lb, balanced = lb_methods[method](config)
        print(f"Finished LB {method}\n")
        
        self.compute_fitness(config.tts, 1 - config.tts)

        

        # one_converged = False
        # compute variace (TODO: moure a funcio com fitness)
        for mem in range(self.nsamples):
            sypds = [self.metrics[self.ci][mem]["components"][comp]["sypd"] for comp in self.component_names]
            mean_sypd = sum(sypds) / len(sypds) if sypds else 0
            variance = var(sypds) if len(sypds) > 1 else 0
            threshold = config.sypd_variance_threshold * mean_sypd
            print(f"{mem}: SYPD variance = {variance:.2f}, threshold = {threshold:.2f}")
            self.metrics[self.ci][mem]["coupled"]["variance"] = variance
        
        self.metrics_manager.save_results([
            'variance',
            'fitness',
            'sypd',
            'chsy',
            'cpl_cost',
        ])
        
        # plot
        plotter_methods = {
            "min_max": self._plot_min_max,
            "function_fit": self._plot_function_fit,
        }
        
        print(f"\nStarting plotting {method}")
        plotter_methods[method](lb, config)
        print(f"Finished plotting {method}\n")

        # plotter = BasePlotter(self)
        # plotter.create_lb_plot()
        # plotter.create_metrics_plot()


        #     if variance < threshold:
        #         print(f"{mem}: SYPD converged (variance {variance:.2f} <= {threshold:.2f})")
        #         one_converged = True
        
        # if one_converged:
        #     print("One member's SYPDs reached ending condition, suspending jobs")
        #     self.job_manager.set_jobs_as_suspended(sdate, expid)
        #     self.metrics_manager.save_results()
        #     # self.metrics_plotter.create_lb_plot() # TODO
        #     # if self.ci > 0:
        #     #     self.metrics_plotter.create_metrics_plot()
        #     return False
        
        # self.metrics_plotter.create_lb_plot() # TODO
        # if self.ci > 0:
        #     self.metrics_plotter.create_metrics_plot()
        
        return balanced

