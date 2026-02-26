# Technical Report: Auto Load-Balance Workflow

## Executive Summary

The **Auto Load-Balance Workflow** is a sophisticated Python framework designed to optimize processor allocation across multiple components in coupled Earth System Models (ESMs). Developed at the Barcelona Supercomputing Center (BSC), this tool automatically balances computational resources to maximize simulation throughput while minimizing energy consumption and coupling costs.

### Key Objectives
- **Maximize SYPD** (Simulated Years Per Day): Optimize simulation speed across all model components
- **Minimize CHSY** (Core Hours per Simulated Year): Reduce energy consumption
- **Minimize Coupling Cost**: Balance communication overhead between components
- **Time-to-Solution/Energy-to-Solution**: Flexible optimization based on user requirements

---

## 1. System Architecture

### 1.1 High-Level Overview

The system follows a modular architecture with clear separation of concerns:

```
┌─────────────────────────────────────────────────────────────┐
│                   Auto Load-Balance Workflow                │
├─────────────────────────────────────────────────────────────┤
│  CLI Layer       │  Core Engine       │  Output Layer      │
│  (Entry Point)   │  (Orchestration)   │  (Visualization)   │
├──────────────────┼────────────────────┼────────────────────┤
│  run_load_balancer_autosubmit.py        │  plotters/        │
│                  │  main.py           │  - base.py         │
│                  │  LoadBalancer      │  - function_fit.py │
│                  │  class             │  - min_max.py      │
└──────────────────┴────────────────────┴────────────────────┘
         │                   │                    │
         ▼                   ▼                    ▼
┌──────────────────┬────────────────────┬────────────────────┐
│  Configuration   │  Load Balancing    │  Metrics &         │
│  Management      │  Algorithms        │  Performance       │
├──────────────────┼────────────────────┼────────────────────┤
│  config/         │  balancers/        │  metrics/          │
│  - config_manager.py                    │  - metrics_manager.py
│  - models.py     │  - base.py         │                    │
│                  │  - function_fit.py │                    │
│                  │  - min_max.py      │                    │
│                  │  - sypd_flattener.py                    │
│                  │  - cpl_cost_balancer.py                 │
│                  │  - regressor.py    │                    │
└──────────────────┴────────────────────┴────────────────────┘
         │                   │                    │
         ▼                   ▼                    ▼
┌─────────────────────────────────────────────────────────────┐
│                     External Integrations                   │
├─────────────────────────────────────────────────────────────┤
│  Workflow Manager    │  Performance Analysis   │  HPC        │
│  - Autosubmit 3/4    │  - LUCIA Alternative    │  - MN4/5    │
│                      │  - OASIS Coupler        │  - MeluXina │
│                      │                         │  - HPC2020  │
└─────────────────────────────────────────────────────────────┘
```

### 1.2 Directory Structure

```
auto_lb_workflow/
├── assets/                    # Documentation images and resources
├── deps/                      # Git submodules for dependencies
│   ├── lucia-alternative/     # Performance metrics extraction tool
│   └── prediction-script/     # Legacy prediction utilities
├── scripts/                   # Utility and wrapper scripts
│   ├── create_lb_jobs_mn5.py  # Job structure generator for MN5
│   ├── create_scalability_jobs_mn5.py
│   ├── load_balance_launch*.sh # Shell wrappers for different AS versions
│   └── post_lucia*.sh         # Post-processing scripts
├── src/                       # Core Python source code
│   ├── balancers/             # Load balancing algorithms
│   ├── cli/                   # Command-line interface
│   ├── config/                # Configuration management
│   ├── core/                  # Core utilities and exceptions
│   ├── jobs/                  # Job management
│   ├── metrics/               # Metrics loading and processing
│   ├── plotters/              # Visualization components
│   └── main.py                # Main orchestration class
├── test/                      # Test scripts and sample data
├── config.yml                 # User configuration file
└── README.md                  # User documentation
```

---

## 2. Core Components

### 2.1 Main Orchestrator (`src/main.py`)

The `LoadBalancer` class serves as the central orchestrator, coordinating all load balancing operations:

**Key Responsibilities:**
- Initialize metrics management and component tracking
- Route to appropriate load balancing algorithms
- Compute fitness metrics across iterations
- Manage convergence criteria
- Coordinate plotting and result persistence

**Algorithm Routing:**
```python
def run(self, sdate: str, expid: str, config: Config, 
        toy_model: ToyModelConfig, method: str) -> bool:
    lb_methods = {
        "min_max": self._run_min_max,
        "function_fit": self._run_function_fit,
        "sypd_flattener": self._run_sypd_flattener,
        "cpl_cost_balancer": self._run_cpl_cost_balancer,
        "regressor": self._run_regressor,
    }
    # ... execution logic
```

### 2.2 Configuration Management (`src/config/`)

**Pydantic-Based Configuration System:**

The framework uses Pydantic models for robust configuration validation:

```python
class Config(BaseModel):
    lb_method: str                    # Algorithm selection
    tts: float                        # Time-to-solution weight
    default_step: int                 # Initial processor step
    step_fraction: float              # Step reduction fraction
    min_step: int                     # Minimum processor step
    sypd_variance_threshold: float    # Convergence threshold
    min_nproc: int                    # Minimum processors per component
    max_nproc: int                    # Maximum processors per component

class ToyModelConfig(BaseModel):
    status: bool                      # Enable toy model testing
```

**YAML Configuration Example:**
```yaml
global:
  modules: ESMValTool pydantic NCO

toy_model:
  status: false

components:
  - COMP1: OpenIFS
  - COMP2: oceanx

scalability:
  COMP1:
    - 224
    - 448
    - 672
    - 896
    - 1120
  COMP2:
    - 224
    - 448
    - 672
    - 896
    - 1120

auto_lb:
  num_samples: 5
  max_lb_iterations: 10
  lb_method: function_fit
  min_nproc: 112
  max_nproc: 2240
  show_plots: true
  tts: 0.75
  min_step: 28
  default_step: 112
  step_fraction: 0.05
  sypd_variance_threshold: 0.01
```

### 2.3 Metrics Management (`src/metrics/metrics_manager.py`)

The `MetricsManager` class handles the complex task of loading and aggregating performance metrics from coupled simulations.

**Metrics Structure:**
```python
self.metrics = [[{
    "components": {
        k: {"sypd": 0, "cpl_cost": 0, "chsy": 0, "nproc": 0}
        for k in self.component_names
    },
    "coupled": {
        "sypd": 0, "cpl_cost": 0, "chsy": 0, 
        "nproc": 0, "fitness": 0
    },
    "max_cpl_component": "",
    "min_cpl_component": ""
} for _ in range(self.nsamples)] for _ in range(self.ni + 1)]
```

**Data Sources:**
- **LUCIA Lite**: Extracts SYPD, CHSY, and coupling costs from OASIS coupling logs
- **Configuration Files**: Processor allocations per component per iteration
- **Variance Results**: Historical convergence data

**Aggregation Logic:**
- Averages metrics across chunks for multi-chunk simulations
- Tracks min/max coupling cost components for load balancing decisions
- Maintains historical data across iterations

---

## 3. Load Balancing Algorithms

The framework implements multiple load balancing strategies, each with distinct mathematical foundations and use cases.

### 3.1 Base Architecture (`src/balancers/base.py`)

All balancers inherit from `BaseLoadBalancer`, providing common functionality:

**History Matching:**
Prevents redundant configurations by checking if a processor allocation has been tested before:

```python
def history_match(self, cm: int, min_step: int, check_current: bool = False) -> bool:
    """Check if a member's configuration matches any previous configuration."""
    # Checks both current and previous iterations
    # Returns True if configuration already tested
```

### 3.2 Min-Max Algorithm (`src/balancers/min_max.py`)

**Strategy:** Simple heuristic-based load balancing

**Algorithm:**
1. Identify component with maximum coupling cost (slowest)
2. Identify component with minimum coupling cost (fastest)
3. Remove processors from fastest component
4. Add processors to slowest component
5. Reduce step size if configuration already tested
6. Continue until minimum step reached or new configuration found

**Mathematical Formulation:**
```
For each member m:
    max_cpl = argmax_i(cpl_cost_i)
    min_cpl = argmin_i(cpl_cost_i)
    
    while not new_config and step >= min_step:
        nproc_max_cpl -= step
        nproc_min_cpl += step
        step = step / 2
        check if configuration already tested
```

**Use Cases:**
- Simple two-component models
- Quick initial balancing
- When scalability data is limited

### 3.3 Function Fit Algorithm (`src/balancers/function_fit.py`)

**Strategy:** Mathematical modeling of component scalability curves

**Fitting Functions:**

1. **Amdahl's Law + Contention** (for SYPD):
   ```
   SYPD(n) = ymax / ((1 - p) + (p / n) + c * (n - 1))
   ```
   - `ymax`: Maximum achievable SYPD
   - `p`: Parallel fraction
   - `c`: Contention coefficient
   - `n`: Number of processors

2. **Exponential** (for CHSY):
   ```
   CHSY(n) = a * exp(b * n)
   ```
   - Models increasing energy cost with more processors

3. **Alternative Models**:
   - Logarithmic: `a * log(b * x + 1)`
   - Quadratic: `a * x^2 + b * x + c`
   - Linear: `a * x + b`
   - Power Law: `a * n^b`

**Algorithm Steps:**
1. **Outlier Detection**: Uses IQR (Interquartile Range) method with tolerance scaling
2. **Curve Fitting**: Fits scalability curves to historical data using scipy.optimize.curve_fit
3. **Grid Search**: Searches processor allocation space within min/max bounds
4. **Top-K Selection**: Selects best K configurations based on fitness
5. **Diversity Sampling**: Ensures diverse processor allocations across ensemble members

**Advanced Features:**
- **Noise Injection**: Adds controlled randomness to prevent local optima
- **Smoothing**: Reduces noise in fitted curves
- **Standardization**: Uses sklearn StandardScaler for numerical stability

### 3.4 SYPD Flattener (`src/balancers/sypd_flattener.py`)

**Strategy:** Equalize SYPD across all components

**Objective:** Make all components run at the same speed to minimize synchronization overhead.

**Algorithm:**
1. Calculate target SYPD (average or specified)
2. For each component, determine processor count needed to achieve target
3. Adjust allocations using step_fraction for gradual convergence

### 3.5 CPL Cost Balancer (`src/balancers/cpl_cost_balancer.py`)

**Strategy:** Directly minimize coupling cost

**Objective:** Reduce the communication overhead between coupled components.

**Algorithm:**
1. Identify components with highest coupling costs
2. Reallocate processors to minimize communication imbalance
3. Use step_fraction for controlled adjustments

### 3.6 Regressor (`src/balancers/regressor.py`)

**Strategy:** Machine learning-based prediction

**Approach:**
- Uses historical simulation data to train regression models
- Predicts performance metrics for untested configurations
- Enables exploration of configuration space without running simulations

**Features:**
- Supports multiple regression algorithms
- Handles multi-dimensional feature space (nproc per component)
- Validates predictions against actual simulation results

---

## 4. Performance Metrics

### 4.1 Key Metrics Explained

**SYPD (Simulated Years Per Day)**
- **Definition**: Number of simulated years the model can complete in one real day
- **Measurement**: Wall-clock time per simulation step aggregated over chunks
- **Optimization Goal**: Maximize while maintaining uniformity across components
- **Formula**: `SYPD = (simulation_time_per_day / wall_clock_time_per_day)`

**CHSY (Core Hours per Simulated Year)**
- **Definition**: Total core-hours consumed to simulate one year
- **Measurement**: Product of processors used and wall-clock time
- **Optimization Goal**: Minimize for energy efficiency
- **Formula**: `CHSY = (nproc * wall_clock_hours) / simulated_years`

**Coupling Cost (cpl_cost)**
- **Definition**: Overhead due to communication between coupled components
- **Measurement**: Time spent in OASIS coupling relative to computation
- **Optimization Goal**: Minimize by balancing component speeds
- **Interpretation**: High values indicate load imbalance causing components to wait

**Fitness Function**
- **Purpose**: Multi-objective optimization combining SYPD and CHSY
- **Formula**: `fitness = tts * sypd_normalized + ets * (1 - chsy_normalized)`
- **Parameters**:
  - `tts`: Time-to-solution weight (user preference)
  - `ets`: Energy-to-solution weight (`1 - tts`)

### 4.2 Data Collection Pipeline

```
┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
│   Simulation    │───▶│  LUCIA Lite     │───▶│   CSV Tables    │
│    Runs         │    │  Log Parser     │    │   (table.csv)   │
└─────────────────┘    └─────────────────┘    └─────────────────┘
                                                        │
                                                        ▼
┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
│  YAML Results   │◀───│ MetricsManager  │◀───│   Aggregation   │
│  (Results)      │    │  (Load/Process) │    │  (Per Chunk)    │
└─────────────────┘    └─────────────────┘    └─────────────────┘
```

---

## 5. Integration with Workflow Managers

### 5.1 Autosubmit Integration

The framework supports both Autosubmit 3 and 4, automatically detecting the version from configuration files.

**Version Detection:**
```python
def get_autosubmit_version(expid: str) -> int:
    # Try version 3 format (autosubmit_EXPID.conf)
    # Try version 4 format (version.yml)
    # Return major version number (3 or 4)
```

**Job Structure Generation** (`scripts/create_lb_jobs_mn5.py`):

1. **Parse Configuration**: Reads scalability parameters from config.yml
2. **Create Job Templates**: Generates SIM and POST jobs for each iteration/member
3. **Set Dependencies**: Establishes workflow dependencies between iterations
4. **Configure Templates**: Injects processor count placeholders for dynamic substitution

**Job Execution Flow:**
```
Iteration 0:
  ├── SIM_0_0 ──▶ POST_0_0
  ├── SIM_0_1 ──▶ POST_0_1
  ├── SIM_0_2 ──▶ POST_0_2
  └── ... (nsamples members)
        │
        ▼
   LoadBalance job
        │
        ▼
Iteration 1:
  ├── SIM_1_0 ──▶ POST_1_0
  ├── SIM_1_1 ──▶ POST_1_1
  └── ...
        │
        ▼
   LoadBalance job
        │
        ▼
     ... (max_lb_iterations iterations)
```

### 5.2 Shell Wrapper Scripts

**load_balance_launch_as4.sh:**
```bash
# 1. Load required modules from config.yml
# 2. Extract NSAMPLES and CI (current iteration)
# 3. Launch Python CLI with all Autosubmit variables
# 4. Capture output to log file
```

### 5.3 Job Management (`src/jobs/job_manager.py`)

**Dynamic Job Configuration:**
- Updates processor counts in Autosubmit job files
- Supports both `.conf` (AS3) and `.yml` (AS4) formats
- Uses placeholder substitution: `{COMPONENT}_{iteration}_{member}` → actual value

**Job Control:**
- `create_new_jobs()`: Generates next iteration jobs with new processor allocations
- `set_jobs_as_suspended()`: Prevents unnecessary simulations when convergence reached
- `set_job_as_completed()`: Marks known configurations to avoid re-running

---

## 6. Visualization and Reporting

### 6.1 Plotting System (`src/plotters/`)

**BasePlotter (`base.py`):**
- Common plotting utilities and styling
- Consistent color schemes and figure formats

**FunctionFitPlotter (`function_fit.py`):**
- Displays fitted scalability curves for each component
- Shows SYPD vs. processor count with confidence intervals
- Marks selected configurations for next iteration

**MinMaxPlotter (`min_max.py`):**
- Visualizes processor reallocations between iterations
- Shows coupling cost evolution

### 6.2 Output Files

All results stored in `auto_lb_workflow/out/`:

**Configuration Files:**
- `nproc_config_{N}.yml`: Processor allocation for iteration N
- `current_iteration.yml`: Tracks current iteration index

**Metrics Files:**
- `{sypd,chsy,cpl_cost}_results_{N}.yml`: Per-member metrics for iteration N
- `fitness_results_{N}.yml`: Computed fitness values
- `variance_results_{N}.yml`: SYPD variance across components

**Log Files:**
- `lb_log_{N}.out`: Load balancer execution logs
- `logs/load_balance/lucia_logs_{it}_{mem}_{chunk}/`: LUCIA output per simulation

**Data Export:**
- `simulation_data.csv`: Aggregated simulation data for ML/regression

---

## 7. Dependencies

### 7.1 External Dependencies

**Core Scientific Libraries:**
- **NumPy**: Numerical computations and array operations
- **Pandas**: Data manipulation and CSV parsing
- **SciPy**: Curve fitting (scipy.optimize.curve_fit)
- **Scikit-learn**: StandardScaler for data normalization
- **Matplotlib**: Visualization and plotting

**Configuration and Data:**
- **PyYAML**: YAML configuration parsing
- **Pydantic**: Configuration validation with type checking
- **ruamel.yaml**: Advanced YAML handling (job creation scripts)

**Workflow Integration:**
- **Autosubmit 3/4**: Workflow manager for HPC experiments
- **LUCIA Alternative**: Performance metrics extraction from OASIS

### 7.2 Git Submodules

**deps/lucia-alternative:**
- Tool for extracting SYPD, CHSY, and coupling costs from coupled simulations
- Integrates with OASIS coupler
- Provides `lucia_lite.py` for log parsing

**deps/prediction-script:**
- Legacy brute-force search utilities
- Component and simulation class definitions
- Historical prediction algorithms

---

## 8. Configuration Reference

### 8.1 Global Settings

```yaml
global:
  modules: ESMValTool pydantic NCO  # Space-separated module list
```

### 8.2 Toy Model Configuration

```yaml
toy_model:
  status: false                      # Enable/disable toy model
  job_id: 26543688                   # Reference job ID
```

### 8.3 Component Definition

```yaml
components:
  - COMP1: OpenIFS                  # Map component label to model name
  - COMP2: oceanx
  - COMP3: rnfmap                   # Optional additional components
```

### 8.4 Scalability Study

```yaml
scalability:
  COMP1:
    - 224                           # List of processor counts to test
    - 448                           # Initial scalability study
    - 672                           # Used by create_scalability_jobs_mn5.py
    - 896
    - 1120
  COMP2:
    - 224
    - 448
    - 672
    - 896
    - 1120
```

### 8.5 Load Balancing Parameters

```yaml
auto_lb:
  num_samples: 5                     # Number of ensemble members
  max_lb_iterations: 10              # Maximum load balancing iterations
  lb_method: function_fit            # Algorithm: function_fit, min_max, etc.
  min_nproc: 112                     # Minimum processors per component
  max_nproc: 2240                    # Maximum processors per component
  show_plots: true                   # Display plots during execution
  tts: 0.75                          # Time-to-solution weight (0-1)
  min_step: 28                       # Minimum processor step size
  default_step: 112                  # Initial step size (min_max method)
  step_fraction: 0.05                # Step reduction fraction
  sypd_variance_threshold: 0.01      # Convergence threshold (1% of mean)
```

---

## 9. Usage Workflow

### 9.1 Setup Phase

1. **Copy Experiment:**
   ```bash
   autosubmit expid --copy SOURCE_EXPID --HPC marenostrum5 --description "Test Auto-LB"
   ```

2. **Clone Repository:**
   ```bash
   cd /esarchive/autosubmit/$EXPID
   git clone --recurse-submodules https://earth.bsc.es/gitlab/ces/hpc-for-es-team/auto_lb_workflow.git
   ```

3. **Configure Settings:**
   - Edit `auto_lb_workflow/config.yml`
   - Set components and scalability ranges
   - Choose load balancing method
   - Adjust TTS/ETS weights

4. **Create Jobs:**
   ```bash
   chmod +x auto_lb_workflow/scripts/create_lb_jobs_mn5.py
   ./auto_lb_workflow/scripts/create_lb_jobs_mn5.py
   ```

### 9.2 Execution Phase

1. **Initialize Experiment:**
   ```bash
   autosubmit create $EXPID
   ```

2. **Run Experiment:**
   ```bash
   nohup autosubmit run $EXPID &
   tail -f nohup.out
   ```

3. **Monitor Progress:**
   - Autosubmit GUI: https://earth.bsc.es/autosubmitapp/
   - Check `auto_lb_workflow/out/lb_log_*.out`
   - Review generated plots

### 9.3 Analysis Phase

1. **Review Results:**
   - Check `fitness_results_*.yml` for best configurations
   - Examine generated plots in experiment root
   - Analyze convergence via `variance_results_*.yml`

2. **Select Configuration:**
   - Identify iteration with highest fitness
   - Extract processor allocation from `nproc_config_*.yml`
   - Apply to production runs

---

## 10. Algorithm Selection Guide

### 10.1 Decision Matrix

| Scenario | Recommended Algorithm | Rationale |
|----------|----------------------|-----------|
| Initial exploration | Function Fit | Comprehensive search with curve fitting |
| Quick optimization (2 components) | Min-Max | Simple, fast, effective for pairs |
| Energy-focused optimization | Function Fit + high ETS | Explicit CHSY modeling |
| Speed-focused optimization | Function Fit + high TTS | Explicit SYPD optimization |
| Synchronization issues | SYPD Flattener | Equalizes component speeds |
| High communication overhead | CPL Cost Balancer | Targets coupling cost directly |
| Historical data available | Regressor | Leverages past simulations |

### 10.2 Parameter Tuning

**TTS (Time-to-Solution Weight):**
- `0.9 - 1.0`: Aggressive speed optimization (may increase energy)
- `0.5 - 0.7`: Balanced approach (recommended)
- `0.0 - 0.3`: Energy conservation priority (slower simulations)

**Step Parameters:**
- `default_step`: Start large (e.g., 10% of typical processor count)
- `min_step`: Set to node allocation granularity (e.g., 28 for MN5)
- `step_fraction`: 0.05 (5%) provides good convergence speed

**Convergence:**
- `sypd_variance_threshold`: 0.01 (1%) for tight convergence
- `max_lb_iterations`: 10-15 typically sufficient

---

## 11. Testing and Validation

### 11.1 Toy Model

The repository includes a toy model for testing without running expensive simulations:

**Features:**
- Simulates arbitrary number of components
- Configurable noise and irregular timestep frequency
- Amdahl's Law simulation for parallel fraction effects

**Configuration:**
```yaml
toy_model:
  status: true
  job_id: 26543688
```

**Parameters** (in `proj/toy-model/sources/ece3-toy-model/COMP*_toy_model.yaml`):
- `noise`: Random variability in SYPD (0.0-1.0)
- `irregular_ts_freq`: Synchronization simulation frequency
- `parallel_fraction`: Amdahl's Law parameter (0.0-1.0)

### 11.2 Test Scripts

Located in `test/` directory:
- `fit.py`: Curve fitting validation
- `hpc_config_variations.py`: HPC configuration testing

---

## 12. Technical Implementation Details

### 12.1 Iterative Refinement

The framework uses an iterative approach:

```
Iteration i:
  1. Run simulations with current processor allocation
  2. Extract metrics via LUCIA
  3. Load metrics into data structure
  4. Run load balancing algorithm
  5. Compute fitness for all configurations
  6. Check convergence (variance < threshold)
  7. If not converged:
     - Generate new processor allocations
     - Update job configuration
     - Proceed to iteration i+1
  8. If converged:
     - Suspend remaining jobs
     - Save final results
```

### 12.2 History Matching

Prevents redundant work by tracking all tested configurations:

```python
def history_match(self, cm: int, min_step: int, check_current: bool = False) -> bool:
    # Check current iteration (members < cm)
    # Check all previous iterations
    # Return True if |nproc_new - nproc_old| < min_step for all components
```

### 12.3 Fitness Normalization

Enables fair comparison across different scales:

```python
# Normalize SYPD to [0, 1]
sypd_f = (curr_sypd - min_sypd) / (max_sypd - min_sypd)

# Normalize CHSY to [0, 1] (inverted, lower is better)
chsy_f = 1 - (curr_chsy - min_chsy) / (max_chsy - min_chsy)

# Weighted combination
fitness = tts * sypd_f + ets * chsy_f
```

### 12.4 Outlier Detection

The Function Fit algorithm includes sophisticated outlier handling:

```python
def detect_outliers(self, comp_df, comp_name):
    # Calculate IQR for residuals
    # Apply tolerance scaling
    # Flag points as outliers if outside bounds
    # Return cleaned dataframe
```

---

## 13. Known Limitations and Considerations

### 13.1 Current Limitations

1. **Fixed Component Mapping:** Components must be defined upfront in config.yml
2. **Manual Convergence:** Requires user to check results and determine optimal stopping point
3. **Single HPC Focus:** Scripts specifically tuned for MareNostrum 5 (though portable)
4. **Memory Constraints:** Large ensemble runs may require significant memory for metrics storage

### 13.2 Best Practices

1. **Initial Scalability Study:** Always run scalability study before load balancing
2. **Reasonable Bounds:** Set min_nproc/max_nproc based on HPC node configuration
3. **Chunk Size:** Use 2+ chunks for reliable metric aggregation
4. **Monitoring:** Check convergence plots regularly to detect issues early
5. **Backup Configurations:** Save successful configurations before further optimization

---

## 14. Future Enhancements

### 14.1 Potential Improvements

1. **Auto-Convergence:** Automatic stopping when improvement falls below threshold
2. **Multi-Objective Pareto:** Track Pareto frontier for SYPD vs CHSY trade-offs
3. **Online Learning:** Update regression models incrementally as data arrives
4. **Dynamic Component Addition:** Support adding/removing components during optimization
5. **Multi-Platform:** Unified scripts for different HPC systems
6. **GPU Support:** Extend to GPU-accelerated components
7. **Uncertainty Quantification:** Confidence intervals for predictions

### 14.2 Research Directions

1. **Deep Learning:** Neural network surrogates for expensive simulations
2. **Bayesian Optimization**: Efficient exploration of high-dimensional spaces
3. **Multi-Fidelity**: Combine cheap low-res and expensive high-res simulations
4. **Transfer Learning**: Apply knowledge from similar models/configurations

---

## 15. Conclusion

The Auto Load-Balance Workflow represents a sophisticated solution for optimizing coupled Earth System Model simulations. By combining multiple load balancing algorithms, robust metrics collection via LUCIA, and seamless Autosubmit integration, it provides a comprehensive framework for HPC performance optimization.

The modular architecture allows easy extension with new algorithms, while the Pydantic-based configuration system ensures type safety and validation. The framework's ability to balance multiple competing objectives (speed, energy, coupling cost) makes it a valuable tool for climate research requiring efficient use of supercomputing resources.

### Key Strengths:
- **Multiple Optimization Strategies**: Five different algorithms for various scenarios
- **Robust Metrics Pipeline**: Automated collection and aggregation of performance data
- **Workflow Integration**: Native support for Autosubmit 3 and 4
- **Extensibility**: Clean architecture for adding new balancers and plotters
- **Validation**: Built-in toy model for testing

### Target Users:
- Climate modelers running coupled simulations
- HPC support teams optimizing Earth System Models
- Researchers studying computational performance of ESMs
- System administrators managing multi-component workloads

---

## Appendix A: File Reference

### Core Source Files

| File | Purpose | Lines |
|------|---------|-------|
| `src/main.py` | Main orchestrator class | 163 |
| `src/cli/run_load_balancer_autosubmit.py` | CLI entry point | 199 |
| `src/config/config_manager.py` | Configuration loading | 25 |
| `src/config/models.py` | Pydantic models | 14 |
| `src/metrics/metrics_manager.py` | Metrics loading/saving | 160 |
| `src/jobs/job_manager.py` | Job control | 67 |
| `src/balancers/base.py` | Base balancer class | 49 |
| `src/balancers/function_fit.py` | Curve fitting algorithm | 377 |
| `src/balancers/min_max.py` | Min-max heuristic | 62 |
| `src/balancers/sypd_flattener.py` | SYPD equalization | ~270 |
| `src/balancers/cpl_cost_balancer.py` | Coupling cost optimization | ~270 |
| `src/balancers/regressor.py` | ML-based prediction | ~280 |
| `src/plotters/base.py` | Base plotter | ~80 |
| `src/plotters/function_fit.py` | Function fit plots | ~180 |
| `src/plotters/min_max.py` | Min-max plots | ~100 |

### Script Files

| File | Purpose | Lines |
|------|---------|-------|
| `scripts/create_lb_jobs_mn5.py` | Job structure generator | ~650 |
| `scripts/create_scalability_jobs_mn5.py` | Scalability study generator | ~350 |
| `scripts/load_balance_launch*.sh` | Shell wrappers | ~40 each |
| `scripts/post_lucia*.sh` | Post-processing | ~250 each |

---

## Appendix B: Mathematical Formulations

### B.1 Amdahl's Law with Contention

The primary function for modeling SYPD scalability:

$$SYPD(n) = \frac{y_{max}}{(1 - p) + \frac{p}{n} + c(n - 1)}$$

Where:
- $n$: Number of processors
- $y_{max}$: Maximum achievable SYPD
- $p$: Parallel fraction of the code (0 < p ≤ 1)
- $c$: Contention coefficient (communication overhead per processor)

### B.2 Exponential Energy Model

Modeling energy cost increase:

$$CHSY(n) = a \cdot e^{b \cdot n}$$

Where:
- $a$: Baseline energy cost
- $b$: Growth rate (typically small, e.g., 0.0001)

### B.3 Fitness Function

Multi-objective optimization:

$$fitness = \alpha \cdot \frac{SYPD - SYPD_{min}}{SYPD_{max} - SYPD_{min}} + (1 - \alpha) \cdot \left(1 - \frac{CHSY - CHSY_{min}}{CHSY_{max} - CHSY_{min}}\right)$$

Where:
- $\alpha$: Time-to-solution weight (tts parameter)
- $(1 - \alpha)$: Energy-to-solution weight

### B.4 Convergence Criterion

Variance-based convergence check:

$$converged = \frac{\sigma^2_{SYPD}}{\mu_{SYPD}} < \epsilon$$

Where:
- $\sigma^2_{SYPD}$: Variance of SYPD across components
- $\mu_{SYPD}$: Mean SYPD across components
- $\epsilon$: Threshold (e.g., 0.01 for 1%)

---

## Appendix C: Glossary

| Term | Definition |
|------|------------|
| **AS** | Autosubmit (workflow manager) |
| **BSC** | Barcelona Supercomputing Center |
| **CHSY** | Core Hours per Simulated Year (energy metric) |
| **CI** | Current Iteration |
| **ECEarth** | EC-Earth (Earth System Model) |
| **ESM** | Earth System Model |
| **ETS** | Energy-to-Solution |
| **HPC** | High-Performance Computing |
| **IFS** | Integrated Forecast System (atmosphere model) |
| **LB** | Load Balancing |
| **LUCIA** | Load Unbalance analysis for Coupled components in climate models (Performance tool) |
| **MN5** | MareNostrum 5 (supercomputer at BSC) |
| **NEMO** | Nucleus for European Modelling of the Ocean |
| **NI** | Next Iteration (ci + 1) |
| **NPROC** | Number of processors (MPI ranks) |
| **OASIS** | Ocean Atmosphere Sea Ice Soil (coupler) |
| **POST** | Post-processing job |
| **SIM** | Simulation job |
| **SYPD** | Simulated Years Per Day (performance metric) |
| **TTS** | Time-to-Solution |
| **XIOS** | XML Input/Output Server |

---

*Report generated: February 2026*
*Version: Based on repository analysis*
*Author: Technical Analysis System*
