import argparse
from pathlib import Path
import yaml
import os
import subprocess
import configparser
import glob
import pandas as pd
from ..main import LoadBalancer
from ..config.config_manager import ConfigManager
from ..core.exceptions import ConfigError
from ..jobs.job_manager import JobManager
import sys

def parse_args():
    """Parse command-line arguments for the load balancer."""
    parser = argparse.ArgumentParser(
        description="Auto Load-Balancer: A tool developed at BSC to balance coupled EC-Earth experiments"
    )
    parser.add_argument('--expid', type=str, default='', help='Autosubmit EXPID')
    parser.add_argument('--nchunks', type=str, default='', help='Autosubmit NCHUNKS')
    parser.add_argument('--nsamples', type=str, default='', help='NSAMPLES (ex-members)')
    parser.add_argument('--sdate', type=str, default='', help='Autosubmit SDATE')
    parser.add_argument('--hpcuser', type=str, default='', help='Autosubmit HPCUSER')
    parser.add_argument('--hpchost', type=str, default='', help='Autosubmit HPCHOST')
    parser.add_argument('--hpcrootdir', type=str, default='', help='Autosubmit HPCROOTDIR')
    parser.add_argument('--rootdir', type=str, default='', help='Autosubmit ROOTDIR')
    parser.add_argument('--model', type=str, default='', help='Autosubmit MODEL')
    return parser.parse_args()

def validate_args(args):
    """Validate command-line arguments."""
    if not args.expid:
        raise ValueError("EXPID is required")
    if not Path(args.rootdir).exists():
        raise ValueError(f"Root directory {args.rootdir} does not exist")
    try:
        int(args.nsamples)
        int(args.nchunks)
    except ValueError:
        raise ValueError("NSAMPLES and NCHUNKS must be integers")
    return args

def get_autosubmit_version(expid: str) -> int:
        """Detect Autosubmit version from configuration files."""
        absolute_path = f"/esarchive/autosubmit/{expid}/"
        version_3 = None
        version_4 = None

        try:
            autosubmit_config = configparser.ConfigParser()
            autosubmit_config.optionxform = str.lower
            autosubmit_config.read(f"{absolute_path}/conf/autosubmit_{expid}.conf")
            print(autosubmit_config)
            version_3 = autosubmit_config['config']['autosubmit_version']
        except:
            version_3 = False

        try:
            with open(f"{absolute_path}/conf/version.yml", "r") as f:
                version_yaml = yaml.safe_load(f)
            version_4 = version_yaml.get("CONFIG", {}).get("AUTOSUBMIT_VERSION", None)
        except:
            version_4 = False

        if version_3 is False and version_4 is False:
            raise ConfigError("Autosubmit version not found. Please check the configuration files.")

        version_str = version_3 if version_3 is not False else version_4
        version_tuple = tuple(x for x in version_str.split('.'))
        return int(version_tuple[0])

def extract_data_from_lucia_logs(dataset, target_variables, log_pattern: str, config_fn: Path):
    # Load config to get components mapping
    with config_fn.open("r", encoding="utf8") as f:
        config = yaml.safe_load(f)
    components = config.get("components", [])
    name_to_comp_label = {}
    for comp_entry in components:
        if isinstance(comp_entry, dict) and len(comp_entry) == 1:
            comp_label, comp_name = next(iter(comp_entry.items()))
            name_to_comp_label[comp_name.lower()] = comp_label.lower()  # e.g., 'openifs' -> 'comp1'

    print(components)
    print(name_to_comp_label)
    
    # Find all table.csv files
    csv_files = glob.glob(log_pattern)
    
    all_data = []

    for file_path in csv_files:
        try:
            # Read the CSV file
            df = pd.read_csv(file_path)
            
            # Get rows for components (exclude 'Coupled') - use mapping instead of 'COMP' prefix
            comp_df = df[df['component_name'] != 'Coupled']
            coupled_df = df[df['component_name'] == 'Coupled']
            
            if comp_df.empty or coupled_df.empty:
                continue
                
           # Extract data for all component rows using mapping
            row_data = {}
            for _, row in comp_df.iterrows():
                comp_name_lower = row['component_name'].lower()
                if comp_name_lower in name_to_comp_label:
                    comp_label = name_to_comp_label[comp_name_lower]
                    row_data[f"nproc_{comp_label}"] = row['nproc']
                    row_data[f"sypd_{comp_label}"] = row['sypd']
                    row_data[f"chsy_{comp_label}"] = row['chsy']
                    row_data[f"cpl_cost_{comp_label}"] = row['cpl_cost']
                else:
                    print(f"Warning: Component '{comp_name_lower}' not found in config mapping")
            
            # Add target variables from Coupled row
            for target in target_variables:
                row_data[target] = coupled_df[target].iloc[0]
            
            all_data.append(row_data)

        except Exception as e: # TODO: Improve error handling
            print(f"Error processing {file_path}: {e}")
            continue
    
    # Create final dataframe
    result_df = pd.DataFrame(all_data)
    result_df.to_csv(dataset, index=False)

def remove_runtime_directories(hpcuser, hpchost, hpcrootdir, sdate, nsamples):
    """
    Remove HPC runtime directories for all members
    """
    for mem in range(nsamples):
        subprocess.run(
            f"""ssh {hpcuser}@{hpchost} "rm -rf {hpcrootdir}/{sdate}/fc{int(mem):02d}/runtime" """,
            shell=True, check=True, capture_output=True
        )

def main():
    args = validate_args(parse_args())
    autosubmit_version_major = get_autosubmit_version(args.expid)
    print(f"Current working directory: {os.getcwd()}")
    print(f"Creating jobs for autosubmit version: {autosubmit_version_major}")

    current_lb_fn = Path(args.rootdir) / "auto_lb_workflow/out/current_iteration.yml"
    with current_lb_fn.open("r", encoding="utf8") as f:
        ci = yaml.safe_load(f)['ci']
    print(f"Current load balancer iteration: {ci}")

    lb = LoadBalancer(
        nsamples=int(args.nsamples),
        nchunks=int(args.nchunks),
        root_dir=args.rootdir,
        ci=ci,
        autosubmit_version_major=autosubmit_version_major
        )
    
    config_fn = Path(args.rootdir) / "auto_lb_workflow/config.yml"
    config, toy_model = ConfigManager.load_config(config_fn)

    # TODO: move logic to load_balancer.py (suspend, ...?)
    lb.load_metrics()
    extract_data_from_lucia_logs(
        dataset = Path(args.rootdir) / "auto_lb_workflow/out/simulation_data.csv",
        target_variables = ["sypd", "chsy", "cpl_cost"],
        log_pattern = str(Path(args.rootdir) / "auto_lb_workflow/out/logs/load_balance/lucia_logs_*_*_*/lucia_lite_results/table.csv"), # Posix -> str for glob compatibility
        config_fn = config_fn  # Pass config path for mapping
        )
    
    balanced = lb.run(
        sdate=args.sdate,
        expid=args.expid,
        config=config,
        toy_model=toy_model,
        method=config.lb_method
        )

    job_manager = JobManager(autosubmit_version_major, lb.root_dir, lb.nsamples, lb.nchunks, lb.metrics, lb.component_names, ci)

    print("balanced:", balanced)
    print(f"Current load balancer iteration: {ci}")

    # TODO: define stopping criteria
    if ci < 5 and balanced:
        print("Found a new configuration")
        job_manager.create_new_jobs(args.expid)
        with current_lb_fn.open("w", encoding="utf8") as f:
            yaml.dump({"ci": ci + 1}, f)
    else:
        print("Not possible to find new configurations in any of the members")
        job_manager.set_jobs_as_suspended(args.sdate, args.expid)

    # Remove HPC runtime directories for all members
    remove_runtime_directories(args.hpcuser, args.hpchost, args.hpcrootdir, args.sdate, int(args.nsamples))

if __name__ == "__main__":
    main()