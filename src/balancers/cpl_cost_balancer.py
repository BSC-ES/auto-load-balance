class CplCostBalancerLoadBalancer:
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