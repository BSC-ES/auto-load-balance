from .base import BaseLoadBalancer

class MinMaxLoadBalancer(BaseLoadBalancer):
    def __init__(self, load_balancer):
        super().__init__(load_balancer)
    
    def run(self, default_step, min_step) -> bool:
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