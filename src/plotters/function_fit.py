# src/plotters/function_fit.py
from .base import BasePlotter
from ..balancers.function_fit import FunctionFitLoadBalancer

class FunctionFitPlotter(BasePlotter):
    def __init__(self, load_balancer: FunctionFitLoadBalancer):
        super().__init__(load_balancer)
        self.balancer = load_balancer  # Store FunctionFitLoadBalancer instance
        self.top_5_configs = load_balancer.top_configs[:5]  # Get top 5 configurations

    def run(self, *args, **kwargs) -> bool:
        self.create_lb_plot()
        self.plot_fitting_curves()  # Uncomment if needed
        self.plot_pareto_front()
        return True

    def plot_fitting_curves(self):
        """
        Plotting function with extended margins and outlier limits.
        """
        try:
            import matplotlib.pyplot as plt
            import matplotlib.colors as mcolors
            import numpy as np
        except ModuleNotFoundError:
            print("matplotlib not installed, unable to create plot")
            return
        
        plot_path = str(self.root_dir / f"auto_lb_workflow/out/function_fit_{self.ci}.{self.ff}")
        plt.figure(figsize=(5 * len(self.balancer.component_names), 8))
        
        top_config_colors = ['purple', 'orange', 'cyan', 'magenta', 'lime']
        
        for i, (_, comp_name) in enumerate(zip(self.balancer.comp_dfs_cleaned, self.balancer.component_names)):
            # Use original raw data to get all points including outliers
            orig_comp_df = self.balancer.comp_dfs_cleaned[i]
            nproc = orig_comp_df['nproc'].values
            sypd = orig_comp_df['sypd'].values
            chsy = orig_comp_df['chsy'].values
            
            outliers, sypd_lower, chsy_upper = self.balancer.detect_outliers(orig_comp_df, comp_name)

            popt_sypd = self.balancer.fit_params[comp_name]['sypd']
            popt_chsy = self.balancer.fit_params[comp_name]['chsy']

            nproc_min, nproc_max = min(nproc), max(nproc)
            margin = (nproc_max - nproc_min) * 0.5
            nproc_range = np.linspace(max(100, nproc_min - margin), nproc_max + margin, 100)

            sypd_fit = self.balancer.amdahls_law(nproc_range, *popt_sypd)
            chsy_fit = self.balancer.exponential(nproc_range, *popt_chsy)

            # Compute outlier thresholds for the plotting range
            sypd_expected_range = self.balancer.amdahls_law(nproc_range, *popt_sypd)
            chsy_expected_range = self.balancer.exponential(nproc_range, *popt_chsy)
            sypd_residuals = orig_comp_df['sypd'].values - self.balancer.amdahls_law(orig_comp_df['nproc'].values, *popt_sypd)
            chsy_residuals = orig_comp_df['chsy'].values - self.balancer.exponential(orig_comp_df['nproc'].values, *popt_chsy)
            sypd_q1, sypd_q3 = np.percentile(sypd_residuals, [25, 75])
            chsy_q1, chsy_q3 = np.percentile(chsy_residuals, [25, 75])
            sypd_iqr = sypd_q3 - sypd_q1
            chsy_iqr = chsy_q3 - chsy_q1
            tolerance_range = 1.0 + 0.001 * nproc_range
            sypd_lower_range = sypd_expected_range + (sypd_q1 - tolerance_range * sypd_iqr)
            chsy_upper_range = chsy_expected_range + (chsy_q3 + tolerance_range * chsy_iqr)
            
            # Plot SYPD (top row)
            plt.subplot(2, len(self.balancer.component_names), i + 1)
            plt.scatter(nproc[~outliers], sypd[~outliers], color='black', label='Data (Clean)')
            if np.any(outliers):
                plt.scatter(nproc[outliers], sypd[outliers], color='indianred', label='Outliers')
            plt.plot(nproc_range, sypd_fit, '#333333', label="Amdahl's Law Fit")
            plt.plot(nproc_range, sypd_lower_range, 'indianred', linestyle='dashed', label='Outlier Limit (SYPD)')
            
            # Plot top configs with colored X's but single legend entry for comp1
            for config_idx, (score, nprocs, _, _) in enumerate(self.top_5_configs):
                nproc_config = nprocs[i]
                sypd_config = self.balancer.interpolate_metrics(comp_name, nproc_config)['sypd']
                if i == 0:
                    label = 'Top Configs' if config_idx == 0 else None
                    if config_idx == 0:
                        plt.scatter([], [], color='purple', marker='x', label=label)
                    plt.scatter([nproc_config], [sypd_config], color=top_config_colors[config_idx], marker='x')
                else:
                    plt.scatter([nproc_config], [sypd_config], color=top_config_colors[config_idx], marker='x')
            
            plt.xlabel('nproc')
            plt.ylabel('SYPD')
            plt.title(f'{comp_name} SYPD')
            plt.legend()
            plt.grid()
            
            # Plot CHSY (bottom row)
            plt.subplot(2, len(self.balancer.component_names), i + 1 + len(self.balancer.component_names))
            plt.scatter(nproc[~outliers], chsy[~outliers], color='black', label='Data (Clean)')
            if np.any(outliers):
                plt.scatter(nproc[outliers], chsy[outliers], color='indianred', label='Outliers')
            plt.plot(nproc_range, chsy_fit, '#333333', label='Exponential Fit')
            plt.plot(nproc_range, chsy_upper_range, 'indianred', linestyle='dashed', label='Outlier Limit (CHSY)')
            
            # Plot top configs with colored X's but single legend entry for comp1
            for config_idx, (score, nprocs, _, _) in enumerate(self.top_5_configs):
                nproc_config = nprocs[i]
                chsy_config = self.balancer.interpolate_metrics(comp_name, nproc_config)['chsy']
                if i == 0:
                    label = 'Top Configs' if config_idx == 0 else None
                    if config_idx == 0:
                        plt.scatter([], [], color='purple', marker='x', label=label)
                    plt.scatter([nproc_config], [chsy_config], color=top_config_colors[config_idx], marker='x')
                else:
                    plt.scatter([nproc_config], [chsy_config], color=top_config_colors[config_idx], marker='x')
            
            plt.xlabel('nproc')
            plt.ylabel('CHSY')
            plt.title(f'{comp_name} CHSY')
            plt.legend()
            plt.grid()
        
        plt.tight_layout()
        plt.savefig(plot_path, format=self.ff)
        plt.close()
    
    def plot_pareto_front(self):
        try:
            import matplotlib.pyplot as plt
            import matplotlib.colors as mcolors
        except ModuleNotFoundError:
            print("matplotlib not installed, unable to create plot")
            return
        
        plot_path = str(self.root_dir / f"auto_lb_workflow/out/pareto_front_{self.ci}.{self.ff}")

        if not self.balancer.top_configs:
            print("No top_configs available, skipping Pareto front plot")
            return
        
        pareto_configs = []
        sypd_values = [config[2] for config in self.balancer.top_configs]
        chsy_values = [config[3] for config in self.balancer.top_configs]
        
        for i, (score, config, sypd, chsy) in enumerate(self.balancer.top_configs):
            dominated = False
            for j, (_, _, sypd2, chsy2) in enumerate(self.balancer.top_configs):
                if i != j and sypd2 >= sypd and chsy2 <= chsy:
                    dominated = True
                    break
            if not dominated:
                pareto_configs.append((score, config, sypd, chsy))
        
        plt.figure(figsize=(8, 6))
        plt.scatter(sypd_values, chsy_values, c='gray', alpha=0.5, label='All Configs')
        pareto_sypd = [config[2] for config in pareto_configs]
        pareto_chsy = [config[3] for config in pareto_configs]
        plt.scatter(pareto_sypd, pareto_chsy, c='blue', label='Pareto Front')
        
        for config_idx, (score, nprocs, sypd, chsy) in enumerate(self.balancer.top_configs[:5]):
            plt.scatter([sypd], [chsy], color='purple', marker='x', s=75, label='Top Configs' if config_idx == 0 else None)
        
        plt.xlabel('Global SYPD (to maximize)')
        plt.ylabel('Global CHSY (to minimize)')
        plt.title(f"Random Search (N={len(self.balancer.top_configs)}): Pareto Front")
        plt.legend()
        plt.grid()
        plt.savefig(plot_path, format=self.ff)
        plt.close()