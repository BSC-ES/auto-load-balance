from abc import ABC, abstractmethod
from typing import List, Dict
from pathlib import Path

class BaseLoadBalancer(ABC):
    """Abstract base class for load balancing methods."""
    
    def __init__(self, load_balancer):
        self.load_balancer = load_balancer
        self.root_dir: Path = load_balancer.root_dir
        self.metrics: List[List[Dict]] = load_balancer.metrics
        self.component_names: List[str] = load_balancer.component_names
        self.nsamples: int = load_balancer.nsamples
        self.ci: int = load_balancer.ci
        self.ni: int = load_balancer.ni

    def history_match(self, cm: int, min_step: int, check_current: bool = False) -> bool:
        """Check if a member's configuration matches any previous configuration."""
        check_it = self.ci if check_current else self.ni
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

    @abstractmethod
    def run(self, *args, **kwargs) -> bool:
        """Run the load balancing algorithm."""
        pass