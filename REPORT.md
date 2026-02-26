# Technical Report: Auto Load-Balance Workflow

## Executive Summary

The **Auto Load-Balance Workflow** is a Python framework designed to optimize processor allocation across multiple components in coupled Earth System Models (ESMs). Developed at the Barcelona Supercomputing Center (BSC), this tool automatically balances computational resources to maximize simulation throughput while minimizing energy consumption and coupling costs.

### Key Objectives
- **Maximize SYPD** (Simulated Years Per Day): Optimize simulation speed across all model components
- **Minimize CHSY** (Core Hours per Simulated Year): Reduce energy consumption
- **Minimize Coupling Cost**: Balance communication overhead between components
- **Time-to-Solution/Energy-to-Solution**: Flexible optimization based on user requirements

### Environmental & Scientific Impact

Modern Earth System Models are "coupled"—separate physics models (atmosphere, ocean, sea ice) run simultaneously and exchange data. When components fall out of sync, thousands of processors sit idle waiting for others to catch up, wasting electricity and delaying climate research.

This workflow mitigates this by:
- **Reducing Carbon Footprint**: Minimizing CHSY translates to massive energy savings for institutions conducting environmental research
- **Accelerating Climate Policy Tools**: Maximizing SYPD allows simulation of centuries of climate data in a fraction of the time
- **Democratizing HPC**: Automating a process that previously required deep computer science expertise

---

## 1. System Architecture

### 1.1 High-Level Overview

```
┌─────────────────────────────────────────────────────────────┐
│                   Auto Load-Balance Workflow                │
├─────────────────────────────────────────────────────────────┤
│  CLI Layer       │  Core Engine       │  Output Layer      │
│  (Entry Point)   │  (Orchestration)   │  (Visualization)   │
├──────────────────┼────────────────────┼────────────────────┤
│  run_load_balancer_autosubmit.py        │  plotters/        │
│                  │  main.py           │                    │
│                  │  LoadBalancer      │                    │
└──────────────────┴────────────────────┴────────────────────┘
         │                   │                    │
         ▼                   ▼                    ▼
┌──────────────────┬────────────────────┬────────────────────┐
│  Configuration   │  Load Balancing    │  Metrics &         │
│  Management      │  Algorithms        │  Performance       │
├──────────────────┼────────────────────┼────────────────────┤
│  config/         │  balancers/        │  metrics/          │
└──────────────────┴────────────────────┴────────────────────┘
         │                   │                    │
         ▼                   ▼                    ▼
┌─────────────────────────────────────────────────────────────┐
│                     External Integrations                   │
├─────────────────────────────────────────────────────────────┤
│  Autosubmit 3/4  │  LUCIA Alternative  │  HPC (MN4/5, etc.)│
└─────────────────────────────────────────────────────────────┘
```

### 1.2 Directory Structure

```
auto_lb_workflow/
├── src/               # Core Python source code
│   ├── balancers/     # Load balancing algorithms
│   ├── cli/           # Command-line interface
│   ├── config/        # Configuration management
│   ├── core/          # Core utilities and exceptions
│   ├── jobs/          # Job management
│   ├── metrics/       # Metrics loading and processing
│   ├── plotters/      # Visualization components
│   └── main.py        # Main orchestration class
├── scripts/           # Utility and wrapper scripts
├── deps/              # Git submodules (lucia-alternative, prediction-script)
├── test/              # Test scripts and sample data
└── config.yml         # User configuration file
```

---

## 2. Core Components

### 2.1 Main Orchestrator (`src/main.py`)

The `LoadBalancer` class coordinates all load balancing operations:
- Initialize metrics management and component tracking
- Route to appropriate load balancing algorithms
- Compute fitness metrics across iterations
- Manage convergence criteria
- Coordinate plotting and result persistence

### 2.2 Configuration Management (`src/config/`)

The framework uses Pydantic models for robust configuration validation with type checking. Key parameters include algorithm selection, TTS weight, processor step sizes, and convergence thresholds.

### 2.3 Metrics Management (`src/metrics/metrics_manager.py`)

The `MetricsManager` handles loading and aggregating performance metrics from coupled simulations:
- **Data Sources**: LUCIA Lite (extracts SYPD, CHSY, coupling costs from OASIS logs), configuration files, variance results
- **Aggregation**: Averages metrics across chunks, tracks min/max coupling cost components, maintains historical data across iterations

---

## 3. Load Balancing Algorithms

The framework implements multiple strategies, each with distinct mathematical foundations:

### 3.1 Function Fit Algorithm (`src/balancers/function_fit.py`)

**Strategy:** Mathematical modeling of component scalability curves using Amdahl's Law with contention.

**Key Features:**
- Curve fitting using scipy.optimize.curve_fit
- Outlier detection via IQR method
- Grid search with top-K selection and diversity sampling
- Noise injection to prevent local optima

### 3.2 Min-Max Algorithm (`src/balancers/min_max.py`)

**Strategy:** Simple heuristic-based load balancing:
1. Identify slowest component (max coupling cost)
2. Identify fastest component (min coupling cost)
3. Reallocate processors from fastest to slowest
4. Reduce step size if configuration already tested

**Use Cases:** Simple two-component models, quick initial balancing

### 3.3 SYPD Flattener (`src/balancers/sypd_flattener.py`)

**Strategy:** Equalize SYPD across all components to minimize synchronization overhead.

### 3.4 CPL Cost Balancer (`src/balancers/cpl_cost_balancer.py`)

**Strategy:** Directly minimize coupling cost by identifying components with highest communication overhead and reallocating processors accordingly.

### 3.5 Regressor (`src/balancers/regressor.py`)

**Strategy:** Machine learning-based prediction using historical simulation data to predict performance for untested configurations.

---

## 4. Performance Metrics

### 4.1 Key Metrics

| Metric | Definition | Optimization Goal |
|--------|------------|-------------------|
| **SYPD** | Simulated Years Per Day | Maximize |
| **CHSY** | Core Hours per Simulated Year | Minimize |
| **Coupling Cost** | Communication overhead between components | Minimize |
| **Fitness** | Multi-objective score combining SYPD and CHSY | Maximize |

**Fitness Function:** `fitness = tts * sypd_normalized + ets * (1 - chsy_normalized)`

### 4.2 Data Collection Pipeline

```
Simulation Runs → LUCIA Lite Log Parser → CSV Tables → MetricsManager → YAML Results
```

---

## 5. Integration with Workflow Managers

### 5.1 Autosubmit Integration

Supports both Autosubmit 3 and 4 with automatic version detection.

**Job Execution Flow:**
```
Iteration 0: SIM_0_* → POST_0_* → LoadBalance → Iteration 1: ... → Convergence
```

### 5.2 Job Management (`src/jobs/job_manager.py`)

- Updates processor counts in Autosubmit job files
- Supports both `.conf` (AS3) and `.yml` (AS4) formats
- Dynamic job suspension when convergence reached

---

## 6. Visualization and Reporting

### 6.1 Plotting System

- **FunctionFitPlotter**: Scalability curves with confidence intervals
- **MinMaxPlotter**: Processor reallocations and coupling cost evolution

### 6.2 Output Files

Stored in `auto_lb_workflow/out/`:
- Configuration: `nproc_config_{N}.yml`, `current_iteration.yml`
- Metrics: `*_results_{N}.yml` (sypd, chsy, cpl_cost, fitness, variance)
- Logs: `lb_log_{N}.out`, LUCIA logs per simulation

---

## 7. Dependencies

**Core:** NumPy, Pandas, SciPy, Scikit-learn, Matplotlib
**Configuration:** PyYAML, Pydantic, ruamel.yaml
**Integration:** Autosubmit 3/4, LUCIA Alternative (git submodule)

---

## 8. Usage Workflow

### Setup
1. Copy experiment via Autosubmit
2. Clone repository with submodules
3. Configure settings in `config.yml`
4. Run job creation script

### Execution
1. `autosubmit create $EXPID`
2. `autosubmit run $EXPID`
3. Monitor via GUI or log files

### Analysis
Review `fitness_results_*.yml` and generated plots to select optimal configuration.

---

## 9. Algorithm Selection Guide

| Scenario | Recommended Algorithm | Rationale |
|----------|----------------------|-----------|
| Initial exploration | Function Fit | Comprehensive search with curve fitting |
| Quick optimization (2 components) | Min-Max | Simple, fast, effective |
| Energy-focused | Function Fit + high ETS | Explicit CHSY modeling |
| Speed-focused | Function Fit + high TTS | Explicit SYPD optimization |
| Synchronization issues | SYPD Flattener | Equalizes component speeds |
| High communication overhead | CPL Cost Balancer | Targets coupling cost directly |
| Historical data available | Regressor | Leverages past simulations |

### Parameter Tuning

- **TTS Weight**: 0.5-0.7 for balanced approach; 0.9+ for speed; <0.3 for energy conservation
- **Step Parameters**: `default_step` ~10% of typical processor count; `min_step` = node granularity
- **Convergence**: `sypd_variance_threshold` 0.01 (1%); `max_lb_iterations` 10-15

---

## 10. Testing and Validation

### Toy Model

Built-in testing framework that simulates arbitrary components with:
- Configurable noise and irregular timestep frequency
- Amdahl's Law simulation for parallel fraction effects

---

## 11. Technical Implementation Details

### Iterative Refinement

```
Run simulations → Extract metrics → Load data → Run algorithm → 
Compute fitness → Check convergence → Generate new allocations
```

### History Matching

Prevents redundant work by tracking all tested configurations—rejects new allocations if within `min_step` of previous configurations.

---

## 12. Known Limitations

1. Fixed component mapping (must be defined upfront)
2. Manual convergence assessment required
3. Scripts tuned for MareNostrum 5 (though portable)
4. Memory constraints for large ensemble runs

---

## 13. Future Enhancements

- Auto-convergence with improvement thresholds
- Multi-objective Pareto frontier tracking
- Online learning for incremental model updates
- Multi-platform unified scripts
- GPU support and uncertainty quantification

---

## 14. Conclusion

The Auto Load-Balance Workflow provides a comprehensive framework for HPC performance optimization of coupled Earth System Models. Its modular architecture, multiple optimization strategies, and seamless Autosubmit integration make it valuable for climate research requiring efficient use of supercomputing resources.

### Key Strengths
- Five different optimization algorithms for various scenarios
- Automated metrics collection and aggregation
- Native Autosubmit 3 and 4 support
- Clean architecture for extensibility
- Built-in toy model for testing

### Target Users
- Climate modelers running coupled simulations
- HPC support teams optimizing Earth System Models
- Researchers studying ESM computational performance

---

## Appendix A: File Reference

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
| `scripts/create_lb_jobs_mn5.py` | Job structure generator | ~650 |
| `scripts/create_scalability_jobs_mn5.py` | Scalability study generator | ~350 |

---

## Appendix B: Mathematical Formulations

### B.1 Amdahl's Law with Contention

$$SYPD(n) = \frac{y_{max}}{(1 - p) + \frac{p}{n} + c(n - 1)}$$

Where: $n$ = processors, $y_{max}$ = max achievable SYPD, $p$ = parallel fraction, $c$ = contention coefficient

### B.2 Exponential Energy Model

$$CHSY(n) = a \cdot e^{b \cdot n}$$

### B.3 Fitness Function

$$fitness = \alpha \cdot \frac{SYPD - SYPD_{min}}{SYPD_{max} - SYPD_{min}} + (1 - \alpha) \cdot \left(1 - \frac{CHSY - CHSY_{min}}{CHSY_{max} - CHSY_{min}}\right)$$

### B.4 Convergence Criterion

$$converged = \frac{\sigma^2_{SYPD}}{\mu_{SYPD}} < \epsilon$$

---

## Appendix C: Glossary

| Term | Definition |
|------|------------|
| **AS** | Autosubmit (workflow manager) |
| **BSC** | Barcelona Supercomputing Center |
| **CHSY** | Core Hours per Simulated Year (energy metric) |
| **ESM** | Earth System Model |
| **ETS** | Energy-to-Solution |
| **HPC** | High-Performance Computing |
| **LUCIA** | Load Unbalance analysis for Coupled components in climate models |
| **MN5** | MareNostrum 5 (supercomputer at BSC) |
| **NPROC** | Number of processors (MPI ranks) |
| **OASIS** | Ocean Atmosphere Sea Ice Soil (coupler) |
| **SYPD** | Simulated Years Per Day (performance metric) |
| **TTS** | Time-to-Solution |

---

*Report generated: February 2026*
