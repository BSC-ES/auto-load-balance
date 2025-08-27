class SypdFlattenerLoadBalancer:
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