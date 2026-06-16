# LUCIA alternative

Gitlab project: https://earth.bsc.es/gitlab/es/lucia-alternative

- **EC-Earth_integration**: Mandatory changes to OASIS src code. Changes to the old
  Lucia tool (CERFACS) so that it is compatible with the modifications done to 
  OASIS. lucia_lite_bsc.py is the script that runs the analysis in the POST job.
- **Final_lucia_lite_documentation.pdf**: Report with detailed information on how to 
  use the tool and interpret the results

Tool to get performance metrics from coupled experiments using OASIS

Requeriments:
- Tested with Python 3.6 - 3.8, Pandas 1.0.3 and Matplotlib 3.1.3 packages 
  (module load gcc/5.4.0 python/3.7.4 is enough in MN4)


**If using Autosubmit:**
1. Set the LUCIA variable to -3 in proj.conf.
2. The tool will be executed in the POST job.
3. You can find the results in the runtime/log/${leg} directory. Note that 
CLEAN job will compress the results into a tgz file and move it out of the
runtime folder.

It is possible to modify the parameters inside the POST.cmd / lucia_lite_bsc.py
files. Default ones will be used otherwise.

**If running without Autosubmit:**

1. Skip this if using EC-Earth 3.3.3.1 or later. Overwrite the Oasis src files (oasis3-mct/lib/psmile/src) with the files 
   found [here](https://earth.bsc.es/gitlab/es/lucia-alternative/-/tree/master/EC-Earth_integration/changes_to_oasis).
   
   1.1 If you pan to also use the old Lucia tool, overwrite the Lucia source files (oasis3-mct/util/lucia) with the files
   found [here](https://earth.bsc.es/gitlab/es/lucia-alternative/-/tree/master/EC-Earth_integration/changes_to_old_lucia)  
2. Once the simulation has finished, copy the lucia_lite.py script where the lucia.??.?????? log files 
   are located (normally, in the runtime directory)
3. Run the script. Arguments
   - Method: "average" or "minmax"
   - ignore_init_ts: number of the coupling steps that will be considered as 
     initialization. Thus, they are ignored.
   - ingore_end_ts: Same but for the finalization.
   - num_ts_print: number of timesteps that will be printed in detail

Example:
> python lucia_lite.py average 50 50 64

It is also possible to modify the components that will be taken into account. To do so, open the script and add or remove
them from the components_to_ignore variable. 

Results will be stored in **lucia_lite_results** and **lucia_lite_plots** subdirectories.

Find more information and some output examples in the [documentation](https://earth.bsc.es/gitlab/es/lucia-alternative/-/blob/master/Final_lucia_lite_documentation.pdf).