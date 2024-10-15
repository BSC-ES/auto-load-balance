#!/shared/earth/easybuild/rocky/8.4/x86_64/software/ESMValTool/2.11.0/bin/python

#
# TODO: Description
#

import yaml
import sys

def get_procs_export():
    custom_directives =  "\"#SBATCH "
    total_nproc = 0
    for j, component in enumerate(config_df["components"]):
        # Set export depending on the model
        if model == "ece3":
            if component == "oceanx":
                custom_directives += "--export=MY_NEM_NPROC="
            elif component == "ATMIFS":
                custom_directives += "--export=MY_IFS_NPROC="
        elif model == "toy-model":
            custom_directives += f"--export=MY_COMP{j}_NPROC="

        # Set the number of procs for the first iteration and a placeholder for the rest
        if it == 0:
            custom_directives += f"{nproc_config[component][mem]}"
            total_nproc += nproc_config[component][mem]
        else:
            custom_directives += f"{component}_nprocs_{it}_{mem}"
            total_nproc = f"total_nproc_{it}_{mem}"

        if it < len(config_df["components"]) - 1:
            custom_directives += ","

    custom_directives += "\""
    return custom_directives, total_nproc

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 create_lb_jobs.py lb_config_file.yml")
        sys.exit(1)

    config_fn = sys.argv[1]
    with open(config_fn, encoding="utf8") as config_f:
        config_df = yaml.safe_load(config_f)

    try:
        platform = config_df["platform"]
        expid = config_df["expid"]
        nproc_config_fn = config_df["base_nproc_config"]
        components = config_df["components"]
        model = config_df["model"]
        num_lb_iterations = config_df["iterations"]
    except KeyError:
        print("Missing entry in the config file")
        sys.exit(1)

    platforms_config = {"mn5": {"queue": "gp_debug"}}
    if not platform in platforms_config.keys():
        print(f"{platform} is not a valid platform id")
        print(f"Available platorms: {list(platforms_config.keys())}")
        sys.exit(1)

    with open(nproc_config_fn, "r", encoding="utf8") as nproc_config_f:
        nproc_config = yaml.safe_load(nproc_config_f)

    root_dir = f"/esarchive/autosubmit/{expid}"
    target_jobs_fn=f"{root_dir}/conf/jobs_{expid}.conf"
    nmem = len(nproc_config[list(nproc_config.keys())[0]])

    jobs_str = ""
    with open(target_jobs_fn, "r", encoding="utf8") as target_jobs_f:
        for line in target_jobs_f:
            if "SIM" in line:
                break
            jobs_str += line

    num_lb_iterations = 15
    for it in range(num_lb_iterations):
        lb_dependencies=""
        for mem in range(nmem):
            excluded_members=""
            for i in range(nmem):
                if mem != i:
                    excluded_members += f"{i},"
            excluded_members = excluded_members[:-1]
            sim_dependencies = f"INI SIM_{it}_{mem}-1"
            if it > 0:
                sim_dependencies += f" LOAD_BALANCE_{it - 1}"

            procs_export, total_nprocs = get_procs_export()

            sim_job = f"""[SIM_{it}_{mem}]
FILE = sources/runtime/autosubmit/ece-esm.sh
DEPENDENCIES = {sim_dependencies}
RUNNING = chunk
WALLCLOCK = 2:00
PROCESSORS = {total_nprocs}
CHECK = on_submission
CUSTOM_DIRECTIVES = [ {procs_export} ]
EXCLUDED_MEMBERS = {excluded_members}"""

            # Create the POST job
            post_job=f"""[POST_LUCIA_{it}_{mem}]
FILE = {root_dir}/auto_lb_workflow/AS_jobs/mn5-porting/post_lucia.sh
DEPENDENCIES = SIM_{it}_{mem}
RUNNING = member
PLATFORM = LOCAL
WALLCLOCK = 00:15
CHECK = true
EXCLUDED_MEMBERS = {excluded_members}"""
            lb_dependencies += f" POST_LUCIA_{it}_{mem}"

            jobs_str += f"\n\n{sim_job}\n\n{post_job}"

        lb_job=f"""[LOAD_BALANCE_{it}]
FILE = {root_dir}/auto_lb_workflow/AS_jobs/mn5/load_balance.py
DEPENDENCIES = {lb_dependencies}
RUNNING = once
SYNCHRONIZE = member
PROCESSORS = 1
TYPE = python
EXECUTABLE = /shared/earth/easybuild/rocky/8.4/x86_64/software/ESMValTool/2.11.0/bin/python
PLATFORM = LOCAL"""

        jobs_str += f"\n\n{lb_job}"

    with open(target_jobs_fn, "w", encoding="utf8") as target_jobs_f:
        target_jobs_f.write(jobs_str)
