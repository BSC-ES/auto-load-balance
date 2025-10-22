import random
import pandas as pd
import numpy as np
from scipy.optimize import curve_fit
import matplotlib.pyplot as plt
from sklearn.preprocessing import StandardScaler
from .base import BaseLoadBalancer

import sys

class FittingFunctions:
    @staticmethod
    def amdahls_law(n, ymax, p, c):
        """
        Amdahl's Law + contention. Best for SYPD.
        """
        return ymax / ((1 - p) + (p / n) + c * (n - 1))
        # TODO: move p0 here

    # def amdahls_law(n, ymax, p):
    #     """
    #     Amdahl's Law. Best for SYPD.
    #     """
    #     return ymax / ((1 - p) + (p / n))

    @staticmethod
    def exponential(n, a, b):
        """
        Exponential. Best for CHSY.
        """
        return a * np.exp(b * n)

    @staticmethod
    def log_fit(x, a, b, c):
        """
        Logarithmic.
        """
        return a * np.log(b * x + 1)

    @staticmethod
    def quadratic_fit(x, a, b, c):
        """
        Quadratic.
        """
        return a * x**2 + b * x + c

    @staticmethod
    def linear_fit(x, a, b):
        """
        Linear.
        """
        return a * x + b

    @staticmethod
    def power_law(n, a, b):
        """
        Power law.
        """
        return a * (n ** b)


class FunctionFitLoadBalancer(FittingFunctions, BaseLoadBalancer):
    def __init__(self, load_balancer):
        super().__init__(load_balancer)
        self.comp_dfs_cleaned = []
        self.top_configs = []
        self.num_components = 0
        self.fit_params = {}

    def detect_outliers(self, comp_df, comp_name):
        """
        Outlier detection using IQR with tolerance scaling on raw data.
        """
        nproc = comp_df['nproc'].values
        sypd = comp_df['sypd'].values
        chsy = comp_df['chsy'].values
        
        # Predict expected values using fits
        sypd_expected = self.amdahls_law(nproc, *self.fit_params[comp_name]['sypd'])
        chsy_expected = self.exponential(nproc, *self.fit_params[comp_name]['chsy'])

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
    
    def aggregate_component_data(self, comp_df):
        return comp_df.groupby('nproc').mean().reset_index()
    
    def interpolate_metrics(self, comp_name, target_nproc):
        sypd = self.amdahls_law(target_nproc, *self.fit_params[comp_name]['sypd'])
        chsy = self.exponential(target_nproc, *self.fit_params[comp_name]['chsy'])

        return {'sypd': float(sypd), 'chsy': float(chsy)}

    def objective_function(self, nprocs, scalers, tts, ets, min_nproc, max_nproc):
            """
            Compute the objective function value for a given configuration of nprocs.
            Set weights for SYPD and CHSY, and apply scaling.
            SYPD to be maximized (+), CHSY to be minimized (-).
            """
            w = [+tts, -ets] # Weights for [sypd, chsy]
            if min(nprocs) < min_nproc:
                return -np.inf

            if max(nprocs) > max_nproc:
                return -np.inf

            metrics = [self.interpolate_metrics(self.component_names[i], nproc) for i, nproc in enumerate(nprocs)]
            
            sypd_obj = min(m['sypd'] for m in metrics)
            chsy_obj = sum(m['chsy'] for m in metrics)
            
            sypd_scaled = scalers['sypd'].transform([[sypd_obj]])[0, 0]
            chsy_scaled = scalers['chsy'].transform([[chsy_obj]])[0, 0]

            return w[0]*sypd_scaled + w[1]*chsy_scaled

    # def random_search(self, scalers, tts, ets, min_nproc=112, max_nproc=3360, n_samples=1000):
    #     total_nproc = max_nproc
    #     configs = []

    #     np.random.seed(42)
    #     for _ in range(n_samples):
    #         nprocs = []
    #         remaining_nproc = total_nproc
    #         for i in range(self.num_components - 1):
    #             nproc = np.random.randint(min_nproc, remaining_nproc - (self.num_components - i - 1) * min_nproc + 1)
    #             nprocs.append(nproc)
    #             remaining_nproc -= nproc
    #         nprocs.append(remaining_nproc)
    #         if min(nprocs) >= min_nproc:
    #             score = self.objective_function(nprocs, scalers, tts, ets)
    #             sypd = min(self.interpolate_metrics(self.component_names[i], nproc)['sypd']
    #                     for i, nproc in enumerate(nprocs))
    #             chsy = sum(self.interpolate_metrics(self.component_names[i], nproc)['chsy']
    #                     for i, nproc in enumerate(nprocs))
    #             configs.append((score, nprocs, sypd, chsy))

    #     configs.sort(reverse=True)
    #     return configs
    
    def random_search(self, scalers, tts, ets, min_nproc=112, max_nproc=3360, n_samples=1000):
        configs = []

        # np.random.seed(42)
        for _ in range(n_samples):
            nprocs = []
            remaining_nproc = max_nproc
            for i in range(self.num_components - 1):
                # Allow allocation from min_nproc up to remaining_nproc
                max_alloc = min(remaining_nproc - (self.num_components - i - 1) * min_nproc, remaining_nproc)
                nproc = np.random.randint(min_nproc, max_alloc + 1) if max_alloc >= min_nproc else min_nproc
                nprocs.append(nproc)
                remaining_nproc -= nproc
            # Last component gets up to remaining_nproc, but at least min_nproc
            nprocs.append(max(min_nproc, np.random.randint(min_nproc, remaining_nproc + 1)))
            
            # Verify constraints
            if min(nprocs) >= min_nproc and sum(nprocs) <= max_nproc:
                score = self.objective_function(nprocs, scalers, tts, ets, min_nproc, max_nproc)
                sypd = min(self.interpolate_metrics(self.component_names[i], nproc)['sypd']
                        for i, nproc in enumerate(nprocs))
                chsy = sum(self.interpolate_metrics(self.component_names[i], nproc)['chsy']
                        for i, nproc in enumerate(nprocs))
                configs.append((score, nprocs, sypd, chsy))

        configs.sort(reverse=True)
        return configs
    
    def generate_variations(self, nprocs, min_step = 28, num_variations = 5):
        """
        Generates five variations of a processor load distribution, maintaining the total sum.

        The first variation is the original load distribution. The next four variations modify
        at least half of the components by at least min_step processes, using randomized adjustments
        to stay close to min_step. Variations ensure fairness by avoiding significant
        decompensation, work in the integer domain, and prevent duplicates. The function
        is adaptable to any input vector size >= 2.
        
        Args:
            nprocs (list): List of integers representing processor loads.
            min_step (int): Minimum change in load for variations.
            num_variations (int): Number of variations to generate (members in Autosubmit).

        Returns:
            list: List of five load distribution variations, each preserving the total sum.
        """
        variations = [nprocs[:]]
        seen = {tuple(nprocs)}
        n = len(nprocs)
        original_sum = sum(nprocs)
        
        if n < 2:
            return variations
        
        while len(variations) < num_variations:
            var = nprocs[:]
            num_to_modify = max(2, (n + 1) // 2)  # At least half of components
            indices = list(range(n))
            random.shuffle(indices)
            selected = indices[:num_to_modify]
            
            # Split into two groups: one to decrease, one to increase
            num_decrease = num_to_modify // 2
            num_increase = num_to_modify - num_decrease
            if num_decrease != num_increase:
                continue  # Ensure equal number of increases and decreases to preserve sum
            
            decrease_indices = selected[:num_decrease]
            increase_indices = selected[num_decrease:]
            
            # Choose delta
            # delta = random.randint(min_step, min_step + max(1, min_step // 5))
            # delta = random.randint(min_step, 2*min_step) # More freedom
            delta = random.randint(min_step, min_step + min_step // n)
            
            # Check if we can decrease without going negative
            can_decrease = all(var[j] >= delta for j in decrease_indices)
            if not can_decrease:
                continue
            
            # Apply changes: decrease some, increase others
            for j in decrease_indices:
                var[j] -= delta
            for j in increase_indices:
                var[j] += delta
                
            # Verify sum and uniqueness
            if sum(var) == original_sum and tuple(var) not in seen:
                seen.add(tuple(var))
                variations.append(var[:])
                
        return variations

    def run(self, tts, ets, min_nprocs, max_nproc, min_step, dataset = "auto_lb_workflow/out/simulation_data.csv"):
        """
        Use non-linear least squares to fit a function, f, to per-component data and interpolate.
        """
        dataset_absolute = f"{self.root_dir}/{dataset}"
        print(f"dataset_absolute {dataset_absolute}")

        # Create individual tables for each component
        df = pd.read_csv(dataset_absolute)

        # Identify component columns dynamically
        comp_columns = [col for col in df.columns if col.startswith('nproc_comp')]
        self.num_components = len(comp_columns)
        self.comp_dfs_cleaned = []
        # comp_names = [f'comp{i+1}' for i in range(self.num_components)]

        for i in range(self.num_components):
            comp_df = df[[f'nproc_comp{i+1}', f'sypd_comp{i+1}', f'chsy_comp{i+1}', f'cpl_cost_comp{i+1}']].rename(
                columns={
                    f'nproc_comp{i+1}': 'nproc',
                    f'sypd_comp{i+1}': 'sypd',
                    f'chsy_comp{i+1}': 'chsy',
                    f'cpl_cost_comp{i+1}': 'cpl_cost'
                })
            self.comp_dfs_cleaned.append(comp_df)

        # Initial fit on raw data to detect outliers
        for comp_df, comp_name in zip(self.comp_dfs_cleaned, self.component_names):
            nproc = comp_df['nproc'].values
            sypd = comp_df['sypd'].values
            chsy = comp_df['chsy'].values

            popt_sypd, _ = curve_fit(self.amdahls_law, nproc, sypd, p0=[1e-2, 1, 1e-6])
            popt_chsy, _ = curve_fit(self.exponential, nproc, chsy, p0=[1e-2, 1e-4])
            print("POPT sypd", popt_sypd)
            print("POPT chsy", popt_chsy)
            self.fit_params[comp_name] = {
                'sypd': popt_sypd,
                'chsy': popt_chsy,
            }

        # Remove outliers from raw data and aggregate
        for comp_df, comp_name in zip(self.comp_dfs_cleaned, self.component_names):
            # Detect outliers on raw data
            outliers, _, _ = self.detect_outliers(comp_df, comp_name)
            # Remove outliers
            comp_df_cleaned = comp_df[~outliers].copy()
            # Aggregate after outlier removal
            comp_df_agg = self.aggregate_component_data(comp_df_cleaned)
            self.comp_dfs_cleaned.append(comp_df_agg)

        # Refit on cleaned, aggregated data
        for comp_df, comp_name in zip(self.comp_dfs_cleaned, self.component_names):
            nproc = comp_df['nproc'].values
            sypd = comp_df['sypd'].values
            chsy = comp_df['chsy'].values

            popt_sypd, _ = curve_fit(self.amdahls_law, nproc, sypd, p0=[1e-2, 1, 1e-6])
            popt_chsy, _ = curve_fit(self.exponential, nproc, chsy, p0=[1e-2, 1e-4])

            self.fit_params[comp_name] = {
                'sypd': popt_sypd,
                'chsy': popt_chsy,
            }

        # Standardize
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

        # Optimize: Multi-objective optimization with random search
        self.top_configs = self.random_search(scalers, tts, ets, min_nprocs, max_nproc, n_samples=5000)
        
        # Report results
        sypd_mean, sypd_std = df['sypd'].mean(), df['sypd'].std()
        chsy_mean, chsy_std = df['chsy'].mean(), df['chsy'].std()

        print(f"\nTop 5 Optimal Configurations:")
        for i, (score, nprocs, sypd, chsy) in enumerate(self.top_configs[:self.nsamples], 1):
            metrics = [self.interpolate_metrics(self.component_names[j], nproc) for j, nproc in enumerate(nprocs)]
            global_sypd = min(m['sypd'] for m in metrics)
            global_chsy = sum(m['chsy'] for m in metrics)
            
            unnormalized_objective = (global_sypd - sypd_mean) - (global_chsy - chsy_mean)
            
            print(f"\nConfiguration {i} (nproc={nprocs}):")
            for j, comp_name in enumerate(self.component_names):
                print(f"  Component {j+1}: sypd={metrics[j]['sypd']:.3f}, chsy={metrics[j]['chsy']:.3f}")
            print(f"  Global: nprocs={sum(nprocs)}, sypd={global_sypd:.3f}, chsy={global_chsy:.3f}, Score=f*_std={score:.5f}, f*={unnormalized_objective:.3f}")

        # Store optimal in metrics
        for mem in range(self.nsamples):
            score, nprocs, sypd, chsy = self.top_configs[mem]
            for i, (nproc, component) in enumerate(zip(nprocs, self.component_names)):
                self.metrics[self.ni][mem]["components"][component]["nproc"] = int(nproc)
        # print(f"self.metrics[self.ni]: {self.metrics[self.ni]}")

        #  - OR -

        # Create nprocs variations from pivot optimal to better explore the space    
        # _, top_config_nprocs, _, _ = self.top_configs[0] # Best candidate
        # nprocs_variations = self.generate_variations(top_config_nprocs, min_step)
        # print(f"\nGenerated variations from top configuration:")
        # print(nprocs_variations)

        # Store next test set (variations) in metrics
        # for mem in range(self.nsamples):
        #     nprocs = nprocs_variations[mem]
        #     for i, (nproc, component) in enumerate(zip(nprocs, self.component_names)):
        #         self.metrics[self.ni][mem]["components"][component]["nproc"] = int(nproc)
                # print(f"self.metrics[self.ni]: {self.metrics[self.ni]}")
        
        found_new_config = True
        return found_new_config # TODO: fit no ho necessita, minmax sí. Unificar lògica
