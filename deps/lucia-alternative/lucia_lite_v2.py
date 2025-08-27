# This file is part of Auto LB Workflow.
#
# Auto LB Workflow is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# Auto LB Workflow is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with Auto LB Workflow. If not, see <http://www.gnu.org/licenses/>.


#import matplotlib as mpl
import argparse
import os
import time
import sys
from config_class import LuciaConfig
from simulation_class import Simulation
# mpl.use('Agg')


def main():
    # Get arguments
    args = parse_args()

    # Create config object
    config = LuciaConfig(args)
    # Check that data_path is correct and set lucia_version and number_of_components
    config.check_data_path_get_lucia_version()
    # Create directories where outputs will be stored. Skip if they already exist
    config.create_output_directories()
    # Print the arguments and some logs
    config.print_args()

    # Create Simulation object
    simulation = Simulation(config, args)

    # Read the data from the components and standardize it. Do not use components that are in the list
    # components_to_ignore
    simulation.read_all_components()

    # Get the first and last coupling steps ids, the number of coupling steps executed by each component and the
    # coupling steps ids that will be studied in detail (plotting)
    simulation.get_ts_info()

    # Call component method get_performance_metrics
    # Care! This is done after removing the first and last coupling steps. Results may differ
    simulation.get_performance_metrics()

    # Call the main computation method
    simulation.main_computation()  # TODO: minmax

    # Find dependencies between components TODO
    simulation.get_component_dependencies()  # cpl_model_names, field_frames, final_field_results, all_component_dependencies, total_dependencies

    # Write to CSV
    simulation.write_results()

    # Plot the results
    simulation.show_plots(args.generate_plots)


def parse_args():
    parser = argparse.ArgumentParser(
        description = "Lucia-lite: A tool developed at BSC to analyze the performance of coupled EC-Earth experiments"
        )
    parser.add_argument(
        '--data_path',
        type=str,
        default=os.getcwd(),
        help='full path to the directory where the data is stored'
        )
    parser.add_argument(
        'method',
        type=str,
        help='method used (average or minmax)'
        )
    parser.add_argument(
        'ignore_init_ts',
        type=int,
        help='number of coupling steps to ignore at the beginning of the simulation'
        )
    parser.add_argument(
        'ignore_end_ts',
        type=int,
        help='number of coupling steps to ignore at the end of the simulation'
        )
    parser.add_argument(
        'num_ts_print',
        type=int,
        help='number of coupling steps to print individually (normally between 32 and 128'
        )
    # Components that will not be taken into account for the analysis ( should look like: ["AMIPFORC", "RNFMAP"] )
    # Maping of the binary names in EC-Earth (runoff mapper -> RNFMAP, AMIP forcing -> AMIPFORC,
    # XIOS -> xios.x, NEMO -> oceanx, IFS -> ATMIFS, LPJG -> lpjg, TM5 -> ctm5mp)
    parser.add_argument(
        '--components_to_ignore',
        nargs='*',
        default=[],
        help='List of components to ignore for the analysis (e.g., "AMIPFORC" "RNFMAP" "ctm5mp" "lpjg" "oceanx" "xios.x" "ATMIFS")'
        )
    parser.add_argument(
        '--toy_model',
        type=str,
        default='false',
        help='Use Toy Model particularities or not'
        )
    
    parser.add_argument(
        '--generate_plots',
        type=str,
        default='false',
        help='Generate plots'
        )

    # Parse the arguments
    args = parser.parse_args()

    # Validate that the arguments are correct
    if args.method not in ["average", "minmax"]:
        sys.exit("\nERROR: method should be 'average' or 'minmax'.")
    if args.ignore_init_ts < 0 or args.ignore_end_ts < 0:
        sys.exit("\nERROR: ignore_init_ts and ignore_end_ts should be positive integers.")
    if args.num_ts_print < 0:
        sys.exit("\nERROR: num_ts_print should be a positive integer.")
    # Check that the components_to_ignore is a list of strings
    if not isinstance(args.components_to_ignore, list):
        sys.exit("\nERROR: components_to_ignore should be a list of strings.")
    return args


# Run
start = time.time()
main()
end = time.time()
print("Total time spent in LUCIA (s) : ", end - start)
