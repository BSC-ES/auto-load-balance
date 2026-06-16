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
import pandas as pd
import numpy as np
import sys
import math
import xarray as xr


def read_csv(full_name):
    return pd.read_csv(full_name,
                       names=["balance", "tsid", "field_id", "order", "action", "time"],
                       delim_whitespace=True,
                       dtype={'tsid': str, 'field_id': str, 'order': str, 'action': str, 'time': float}).iloc[:, 1:]


class Component:

    def __init__(self, component_number, config, args):
        self.config = config
        self.args = args
        self.component_number = component_number
        self.id = "%02d" % component_number
        self.name = None
        self.data = None
        self.fields = None
        self.component_dependencies = None
        self.nproc = None
        self.number_ts = None
        self.ts_ids = None
        self.number_cpl_ts = None
        self.ts_ids_to_study = None
        self.base_times = None

        # Performance metrics
        self.sypd = None
        self.chsy = None
        self.execution_time = None
        self.execution_cost = None
        self.coupled_execution_cost = None
        self.simulation_length = None
        self.final_field_results = None
        self.timestep_results = None
        self.sending_time = None
        self.interpo_time = None
        self.waiting_time = None
        self.total_sending_cost = None
        self.total_interpo_cost = None
        self.total_waiting_cost = None
        self.total_time_in_cpl = None
        self.percentual_cpl_cost = None
        self.percentual_time_in_cpl = None
        self.percentual_execution_time = None
        # Old Lucia metrics
        self.jitter = None
        self.calculation_time = None
        self.communication_time = None

    def prepare_dataframe(self, df):
        # Separate header from data
        is_head = df['time'].isna()
        head = df[is_head].copy()  # Full copy to avoid warning when changing column datatype
        data = df[~is_head].copy()

        # Get fields
        fields = head[pd.notnull(head.order)].copy()
        fields.rename(index=str, columns={"tsid": "kind", "order": "fields", "time": "destination_component"},
                      inplace=True)
        del fields["action"]
        fields.field_id = fields.field_id.astype(int)

        # Change datatype of columns
        data[["tsid", "field_id"]] = data[["tsid", "field_id"]].astype(int)

        # Use the first in the header as base-time
        if data.shape[0] > 0:
            base_time = float(head.iloc[0,1])
            data.time = data.time - base_time

        return fields, data

    def read_data(self):
        # Create the mapping between lucia_version and the function to read the data
        data_readers = {
            1: self.read_from_ascii,
            2: self.read_from_netcdf,
        }
        if self.config.lucia_version not in data_readers:
            sys.exit("\nERROR: lucia_version=%d not valid. Should be 1 or 2. Data_reader could not be set!"
                     % self.config.lucia_version)

        # Call the data reader
        data_readers[self.config.lucia_version]()

    def read_from_ascii(self):
        # First read from the master file only
        master_file_name = "lucia." + self.id + ".000000"
        file_name = glob.glob1(self.config.data_path, master_file_name)[0]
        full_name = os.path.join(self.config.data_path, file_name)
        df_master = read_csv(full_name)
        self.name = df_master.iloc[1, 1]
        self.nproc = int(df_master.iloc[2, 1])
        self.fields, data_master = self.prepare_dataframe(df_master)
        self.ts_ids = np.sort(data_master.tsid.unique())
        self.number_ts = len(self.ts_ids)

        # Read the data form all OASIS log files
        print("\nReading %s: " % self.name, end='')
        list_of_data = []
        file_names = "lucia." + self.id + ".*"
        input_files = glob.glob1(self.config.data_path, file_names)
        input_files.sort()
        num_files_cpl = 0
        num_files_to_read = len(input_files)
        perc = 10
        # Loop over all files
        for count, file_name in enumerate(input_files):
            if count == math.ceil(num_files_to_read * perc / 100):
                print(int(math.ceil(perc)), "%..", sep='', end='', flush=True)
                perc += 10
            full_name = os.path.join(self.config.data_path, file_name)
            process_id = int(file_name.split('.')[2])
            df = read_csv(full_name)
            _, data_df = self.prepare_dataframe(df)
            # In case only the master process communicates with Oasis
            if not data_df.empty:
                # Merge before and after events into the same row
                data_df = data_df.pivot_table(index=['tsid', 'field_id', 'action'], columns='order',
                                              values='time').reset_index()

                # Rename columns to use the timer_strt and timer_stop naming
                data_df.rename(columns={'Before': 'timer_strt', 'After': 'timer_stop'}, inplace=True)

                # Sort by timer_strt and reset the index
                data_df = data_df.sort_values(by='timer_strt').reset_index(drop=True)

                # Substitute the action column with the kind column
                data_df['action'].replace({'MPI_put': 'PUT', 'MPI_get': 'GET', 'interpo': 'MAP'}, inplace=True)

                # Add the process_id column
                data_df['process_id'] = process_id

                # Increment the counter for the number of files read
                num_files_cpl += 1

            # Append the data from the current file to the list of data for merging
            list_of_data.append(data_df)
        print("100%")

        # Concat the data from all MPI slave processes
        self.data = pd.concat(list_of_data, axis=0, ignore_index=True)

        # Format the fields dataframe
        # Rename kind column values SN to PUT, RC to GET
        self.fields.kind.replace({'SN': 'PUT', 'RC': 'GET'}, inplace=True)

    def read_from_netcdf(self):
        # Get the names of the components used by exploring the number of files that start with "timeline_" in the
        # data_path
        component_names = [os.path.basename(x).split('timeline_')[1].split('.nc')[0] for x in
                           glob.glob(os.path.join(self.config.data_path, "timeline_*.nc"))]

        # Initialize variables with default values
        component_found = False  # Flag to track if a matching component is found

        # Find the name of the component based on component_number variable value by reading the netCDF file
        for name in component_names:
            file = os.path.join(self.config.data_path, "timeline_" + name + ".nc")
            d = xr.open_dataset(file, decode_times=False)
            if self.component_number == d.component_id:
                component_found = True
                self.name = name
                self.data = d.to_dataframe()
                if self.args.toy_model == 'true':
                    self.nproc = d.dims['toy_nprocs']
                    self.data['process_id'] = self.data.index.get_level_values('toy_nprocs')
                else:
                    self.nproc = d.dims['ny']
                    self.data['process_id'] = self.data.index.get_level_values('ny')
                self.data.reset_index(inplace=True)
                if 'tsid' in self.data.columns:
                    # Drop NaN values before getting unique sorted timestamps
                    clean_tsids = self.data.tsid[pd.notna(self.data.tsid)].unique()
                    self.ts_ids = np.sort(clean_tsids)
                    self.number_ts = len(self.ts_ids)
                else:
                    print("WARNING: Could not read the number of coupling steps for component %s. " % self.name)
                    self.number_ts = 0
                    self.ts_ids = []
                # Get fields information
                flag_values = [int(value) for value in d.kind.attrs['flag_values'].split(', ')]
                flag_meanings = d.kind.attrs['flag_meanings'].split(' ')
                # Create a mapping dictionary
                kind_mapping = dict(zip(flag_values, flag_meanings))

                # Replace 'kind' values with the corresponding flag_meanings
                self.data['kind'] = self.data['kind'].replace(kind_mapping)

                # Change column component to destination_component
                self.data.rename(columns={'component': 'destination_component', 'field': 'field_id', 'kind': 'action'},
                                 inplace=True)

        if not component_found:
            # Handle the case where no matching component is found
            raise ValueError("Component with id {} not found.".format(self.component_number))

        # Create the fields dataframe (only based on the master file)

        master_data = self.data[self.data["process_id"] == 0]
        self.fields = master_data[['action', 'field_id', 'destination_component']].drop_duplicates()
        self.fields = self.fields[self.fields.action.isin(['PUT', 'GET', 'MAP'])]
        self.fields['fields'] = np.nan

        # Print some info
        print("Component %s has id %s, %d fields, %d coupling steps, and %d processes" %
              (self.name, self.id, len(self.fields), self.number_ts, self.nproc))

    # Ignore irregular ts from the initialization and finalization of the execution
    def delete_init_end_ts(self, first_ts_id, last_ts_id):
        self.data = self.data[self.data.tsid.between(first_ts_id, last_ts_id)]
        self.ts_ids = self.data.tsid.unique()
        self.number_ts = len(self.ts_ids)

    def update_timers_after_deleting_init_end_ts(self, first_simulation_timestamp):
        # Use every process_id start time as its own base time
        self.base_times = first_simulation_timestamp
        # Align base times with the first simulation timestamp after removing the init and end ts
        self.data['timer_strt'] = self.data['timer_strt'] - first_simulation_timestamp #self.data['process_id'].map(self.base_times)
        self.data['timer_stop'] = self.data['timer_stop'] - first_simulation_timestamp #self.data['process_id'].map(self.base_times)

    def get_info_coupling_steps(self, ts_ids_to_study, acc_time_waiting, acc_time_interpo, acc_time_sending):
        # Get info by coupling step
        start_ts = self.data[self.data.tsid <= ts_ids_to_study[-1]].groupby(['tsid']).timer_strt.min()
        num_ts_found = len(start_ts)
        if len(start_ts) < 2:
            sys.exit("\nERROR: Component %s does not have enough information to provide the detailed analysis per "
                     "coupling step.\nTry increasing the 'num_ts_print' or adding this component to the list "
                     "'components_to_ignore'" % self.name)
        ts_total_time = start_ts.iloc[1:num_ts_found].values - start_ts.iloc[0:num_ts_found - 1]
        ts_lengths = ts_total_time - (acc_time_waiting.loc[ts_total_time.index] +
                                      acc_time_interpo.loc[ts_total_time.index] +
                                      acc_time_sending.loc[ts_total_time.index])
        self.timestep_results = pd.concat([ts_lengths, acc_time_waiting.loc[ts_total_time.index],
                                           acc_time_interpo.loc[ts_total_time.index],
                                           acc_time_sending.loc[ts_total_time.index]], axis=1)
        self.timestep_results.columns = ["Component", "Waiting", "Interpolation", "Sending"]
        common_idx = pd.DataFrame(0, index=ts_total_time.index, columns=self.timestep_results.columns)
        self.timestep_results = common_idx.add(self.timestep_results, fill_value=0)

    def compute_metrics(self, coupled_execution_time, coupled_execution_cost, simulation_length):
        self.waiting_time = self.final_field_results.Waiting.sum()
        self.interpo_time = self.final_field_results.Interpo.sum()
        self.sending_time = self.final_field_results.Sending.sum()
        self.total_waiting_cost = self.waiting_time / 3600 * self.nproc
        self.total_interpo_cost = self.interpo_time / 3600 * self.nproc
        self.total_sending_cost = self.sending_time / 3600 * self.nproc

        self.total_time_in_cpl = self.waiting_time + self.interpo_time + self.sending_time
        self.percentual_time_in_cpl = (self.total_time_in_cpl / coupled_execution_time) * 100

        self.percentual_cpl_cost = (self.total_time_in_cpl / 3600) * self.nproc / coupled_execution_cost * 100

        self.execution_time = coupled_execution_time - self.total_time_in_cpl

        self.percentual_execution_time = (self.execution_time / coupled_execution_time) * 100

        # Cost
        self.execution_cost = (self.execution_time / 3600) * self.nproc
        self.coupled_execution_cost = (coupled_execution_time / 3600) * self.nproc

        # CPMIP metrics
        self.sypd = simulation_length / 365 / self.execution_time
        self.chsy = self.nproc * 24 / self.sypd

        # Old Lucia metrics
        self.calculation_time = self.execution_time + self.interpo_time
        self.communication_time = self.waiting_time + self.sending_time
