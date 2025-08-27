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

import os
import glob
import sys


# Class to hold the configuration of the script
class LuciaConfig:
    def __init__(self, args):
        self.lucia_version = None
        self.number_of_components = 0
        # Paths
        self.data_path = os.path.normpath(args.data_path)
        self.results_path = os.path.abspath(os.path.normpath(os.path.join(self.data_path, "lucia_lite_results")))
        self.plots_path = os.path.abspath(os.path.normpath(os.path.join(self.data_path, "lucia_lite_plots")))
        # Arguments
        self.method = args.method
        self.ignore_init_ts = args.ignore_init_ts
        self.ignore_end_ts = args.ignore_end_ts
        self.num_ts_print = args.num_ts_print
        self.components_to_ignore = args.components_to_ignore


    # Check if the data_path is correct by checking lucia.??.000000 or timeline_*.nc files Return an error if no data
    # is found. If data is found, return the version of lucia used and the number of components
    def check_data_path_get_lucia_version(self):
        # Check if data_path exists. If not, rise an error, show current path and exit
        if not os.path.exists(self.data_path):
            sys.exit("\nERROR: data_path does not exist. Check the path and try again.")

        # Check if data_path contains lucia.??.000000 or timeline_*.nc files
        lucia_files = glob.glob(os.path.join(self.data_path, "lucia.??.000000"))
        timeline_files = glob.glob(os.path.join(self.data_path, "timeline_*.nc"))

        # If fewer than 2 components are found, rise an error and exit
        if len(lucia_files) < 2 and len(timeline_files) < 2:
            sys.exit("\nERROR: data_path does not contain lucia.??.000000 or timeline_*.nc files. "
                     "Check the path and try again.")

        # If enough lucia.??.000000 files are found, return lucia_version = 1
        if len(lucia_files) >= 2:
            self.lucia_version = 1
            self.number_of_components = len(lucia_files)

        # TODO: Default is lucia_v2
        # If only enough timeline_* netCDF files found, return lucia_version = 2
        elif len(timeline_files) >= 2:
            self.lucia_version = 2
            self.number_of_components = len(timeline_files)



    # Create directories where outputs will be stored. Skip if they already exist
    def create_output_directories(self):
        os.makedirs(self.results_path, exist_ok=True)
        os.makedirs(self.plots_path, exist_ok=True)

    # Print the arguments used
    def print_args(self):
        # Print the current path
        print("The current path is: %s" % os.getcwd())

        # Print the version of lucia used
        print("Lucia version: %s" % self.lucia_version)

        # Print the number of components
        print("Number of components: %d" % self.number_of_components)

        # Specify if what method you want to use (string): "average" (default) or "minmax"
        print("Method used: %s" % self.method)

        # Specify the number of coupling steps that will be considered as init and end, therefore, ignored for the study
        # Natural number
        print(
            "Removing first %i and last %i coupling steps of the execution" % (self.ignore_init_ts, self.ignore_end_ts))

        # Number of coupling steps to print for NEMO and IFS (hint: use between 32 and 128)
        # Natural number
        print("%d timesteps will be analysed" % self.num_ts_print)

        # Print the components that will not be taken into account for the analysis
        print("Ignoring components: ", self.components_to_ignore)
