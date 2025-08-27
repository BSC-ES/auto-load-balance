from ..balancers.base import BaseLoadBalancer

class BasePlotter(BaseLoadBalancer):
    """Common plots for load balancing."""
    def __init__(self, load_balancer):
        super().__init__(load_balancer)
        self.ff = 'svg' # file format: SVG for better rendering
        self.fastest_config = getattr(load_balancer, 'fastest_config', None)  # Safely get fastest_config, default to None

    def run(self, *args, **kwargs) -> bool:
        """Dummy implementation of abstract run method, as BasePlotter is for plotting only."""
        return True  # Or implement specific logic if needed

    def create_lb_plot(self) -> None:
        """
        Creates a plot of all tested configurations highlighting the best among them
        :pre The metrics data structure must be setup and the fitness computed
        :post Generates a plot called graph.png in the self.root_dir
        """
        try:
            import matplotlib.pyplot as plt
            import matplotlib.colors as mcolors
        except ModuleNotFoundError:
            print("matplotlib not installed, unable to create plot")
            return
        
        fig, axs = plt.subplots(self.ni, self.nsamples, figsize=(4*self.nsamples, 4*self.ni))
        plt.subplots_adjust(hspace=0.2, wspace=0.2)
        
        def get_gradient(fitness, min_fitness_global, max_fitness_global):
            normalized = (fitness - min_fitness_global) / (max_fitness_global - min_fitness_global)
            return plt.cm.Greens(normalized)
        
        fitnesses_global = [self.metrics[it][m]['coupled']['fitness'] for m in range(self.nsamples) for it in range(self.ni)]
        
        for it in range(self.ni):
            for mem in range(self.nsamples):
                ax = axs[it][mem] if self.ni > 1 else axs[mem]
                header = f"iter {it}, test {mem}"
                components = ""
                for comp in self.component_names:
                    nproc = self.metrics[it][mem]["components"][comp]["nproc"]
                    components += f"{comp}: {nproc}\n"
                total_nproc = f"Total nproc={self.metrics[it][mem]['coupled']['nproc']}"
                metrics = (
                    f"SYPD={self.metrics[it][mem]['coupled']['sypd']:.2f}\n"
                    f"CHSY={self.metrics[it][mem]['coupled']['chsy']:.2f}\n"
                    f"Cpl_cost={self.metrics[it][mem]['coupled']['cpl_cost']:.2f}"
                )
                variance = f"SYPD variance={self.metrics[it][mem]['coupled']['variance']:.4f}"
                fitness = f"fitness={self.metrics[it][mem]['coupled']['fitness']:.4f}"
                fitness_val = self.metrics[it][mem]['coupled']['fitness']
                bg_color = get_gradient(fitness_val, min(fitnesses_global), max(fitnesses_global))
                ax.set_facecolor(bg_color)
                color = 'white' if fitness_val > 0.7 else 'black'
                ax.text(0.5, 0.9, header, ha='center', va='center', color=color)
                ax.text(0.5, 0.65, components, ha='center', va='center', color=color)
                ax.text(0.5, 0.50, total_nproc, ha='center', va='center', color=color)
                ax.text(0.5, 0.35, metrics, ha='center', va='center', color=color)
                ax.text(0.5, 0.15, variance, ha='center', va='center', color=color)
                ax.text(0.5, 0.1, fitness, ha='center', va='center', color=color)
                
                if (it, mem) == self.fastest_config:
                    ax.spines['top'].set_color('orangered')
                    ax.spines['bottom'].set_color('orangered')
                    ax.spines['left'].set_color('orangered')
                    ax.spines['right'].set_color('orangered')
                    ax.spines['top'].set_linewidth(6)
                    ax.spines['bottom'].set_linewidth(6)
                    ax.spines['left'].set_linewidth(6)
                    ax.spines['right'].set_linewidth(6)
                
                ax.set_xticks([])
                ax.set_yticks([])
        
        plt.savefig(f"{self.root_dir}/auto_lb_workflow/out/graph_lb_{self.ci}.{self.ff}", format=self.ff)
        plt.close()

    def create_metrics_plot(self) -> None:
        """
        Creates separate subplots with metrics as rows and members as columns showing metric evolution with PCHIP interpolation,
        with processor counts displayed in the last row.
        Only after second iteraton.
        :pre The metrics data structure must be setup and the fitness computed 
        :post Generates a plot called graph_metrics_{ci}.png with smoothed subplots for each metric and member
        """
        try:
            import matplotlib.pyplot as plt
            from matplotlib.colors import LinearSegmentedColormap
            import numpy as np
            from scipy.interpolate import PchipInterpolator
        except ModuleNotFoundError:
            print("matplotlib not installed, unable to create plot")
            return
            
        # Increased figure width to accommodate axes decorations
        fig, axs = plt.subplots(6, self.nsamples, figsize=(1.0*self.ci*self.nsamples, 12))
        if self.nsamples == 1:
            axs = axs.reshape(-1, 1)
        
        colors = LinearSegmentedColormap.from_list('custom', ['#ff0000', '#c69c6c', '#008000'])
        iterations = np.array(list(range(self.ni)))
        x_smooth = np.linspace(min(iterations), max(iterations), 200)
        
        metric_names = ['SYPD', 'CHSY', 'CPL_COST', 'Fitness', 'Variance']
        metric_keys = ['sypd', 'chsy', 'cpl_cost', 'fitness', 'variance']
        better_higher = [True, False, False, True, False]
        y_labels = ['SYPD', 'CHSY', 'CPL_COST (%)', 'Fitness', 'Variance']
        
        for mem in range(self.nsamples):
            axs[0][mem].set_title(f'Member {mem}')
        
        for metric_idx, (name, key, higher, ylabel) in enumerate(zip(metric_names, metric_keys, better_higher, y_labels)):
            global_values = [self.metrics[it][mem]['coupled'][key] 
                   for mem in range(self.nsamples)
                   for it in range(self.ni)]
            global_min = min(global_values)
            global_max = max(global_values)
            
            for mem in range(self.nsamples):
                values = np.array([self.metrics[it][mem]['coupled'][key] for it in range(self.ni)])
                pchip = PchipInterpolator(iterations, values)
                smooth_values = pchip(x_smooth)
                norm_values = (smooth_values - global_min) / (max(global_values) - min(global_values) if max(global_values) != min(global_values) else 1)
                
                if not higher:
                    norm_values = 1 - norm_values
                
                for i in range(len(x_smooth)-1):
                    avg_color = colors(0.5 * (norm_values[i] + norm_values[i+1]))
                    axs[metric_idx][mem].plot(x_smooth[i:i+2], smooth_values[i:i+2], '-', c=avg_color, linewidth=2)
                    
                axs[metric_idx][mem].scatter(iterations, values, c='black', zorder=5)
                
                if mem == 0:
                    axs[metric_idx][mem].set_ylabel(f'{ylabel}\n({"higher" if higher else "lower"} is better)')
                
                axs[metric_idx][mem].grid(True)
        
        components = list(self.metrics[0][0]["components"].keys())
        width = 0.8 / len(components)
        
        for mem in range(self.nsamples):
            for i, comp in enumerate(components):
                proc_counts = [self.metrics[it][mem]["components"][comp]["nproc"] for it in range(self.ni)]
                x = np.array(range(self.ni)) + (i - len(components)/2 + 0.5) * width
                axs[5][mem].bar(x, proc_counts, width, label=comp)
            
            if mem == 0:
                axs[5][mem].legend()
                axs[5][mem].set_ylabel('Processor Count')
            axs[5][mem].set_xlabel('Iteration')
            axs[5][mem].grid(True)
        
        plt.tight_layout()
        plt.savefig(f"{self.root_dir}/auto_lb_workflow/out/graph_metrics_{self.ci}.{self.ff}", format=self.ff)
        plt.close()
