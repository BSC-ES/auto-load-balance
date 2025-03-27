#!/shared/earth/easybuild/rocky/8.4/x86_64/software/ESMValTool/2.11.0/bin/python

#
# TODO: Description
#

import yaml, sys, os, configparser

class ArgsError(Exception):
    pass
    
class SizeError(Exception):
    pass

def get_parameters():
    """
    abc
    """
    with open(f"auto_lb_workflow/config.yml", encoding="utf8") as file:
        config_dt = yaml.safe_load(file)

    # global
    global_dt = config_dt["global"]
    expid = str(global_dt["expid"])
    platform = str(global_dt["platform"])
    transfer = str(global_dt["transfer"])
    root = f"/esarchive/autosubmit/{expid}"

    toy_model_dt = config_dt["toy-model"]
    toy_model_status = bool(toy_model_dt["status"])
    toy_model_nprocs = int(toy_model_dt["nprocs"])
    toy_model_job_id = str(toy_model_dt["job_id"])

    # autoscalability
    scalability_dt = config_dt["autoscalability"]
    components = list(scalability_dt.keys()) # Components
    nprocs = list(scalability_dt.values()) # Configurations of processes to test
    num_members = len(list(scalability_dt.values())[0])

    # auto_lb
    auto_lb_dt = None
    max_lb_iterations = None

    # Check correctness of config.yml
    ln = [len(_) for _ in nprocs]
    if ln.count(ln[0]) == len(ln):
        nconf = ln[0]
    else:
        raise SizeError("Components do not have the same number of configutations to test. Check 'config.yml' -> autoscalability.") # Number of configurations of processes to test

    return expid, toy_model_status, toy_model_nprocs, platform, transfer, root, scalability_dt, components, nprocs, num_members, max_lb_iterations

def create_jobs(expid, max_lb_iterations, num_members, toy_model_status, toy_model_nprocs, platform, transfer, root, scalability_dt, components, nprocs):
    """
    Create a template for the jobs.
    Write jobs configuration to file and create backup of existing config.
    """

    jobs = configparser.ConfigParser()
    jobs.optionxform = str # https://stackoverflow.com/questions/19359556/configparser-reads-capital-keys-and-make-them-lower-case

    # Populate LOCAL_SETUP
    jobs["LOCAL_SETUP"] = {
        "FILE": "templates/local_setup.sh",
        "PLATFORM": "LOCAL",
        "CHECK": "true",
        "NOTIFY_ON": "FAILED"
        }

    # Populate SYNCHRONIZE
    jobs["SYNCHRONIZE"] = {
        "FILE": "templates/synchronize.sh",
        "PLATFORM": transfer,
        "DEPENDENCIES": "LOCAL_SETUP",
        "CHECK": "true",
        "NOTIFY_ON": "FAILED",
        "WALLCLOCK": "0:30"
        }

    # Populate REMOTE_SETUP
    remote_nprocs = [
        "48",
        "1"
    ]
    platform_mask = [ # If using toy model, platform is forced as LOCAL even if it is defined as a remote HPC
        platform,
        'LOCAL'
    ]
    remote_setup_file = [ # If using toy model, interactive version of the template is set
        'templates/remote_setup.sh',
        'templates/remote_setup_interactive.sh'
    ]
    jobs["REMOTE_SETUP"] = {
        "FILE": remote_setup_file[1 if toy_model_status == True else 0],
        "PLATFORM": platform_mask[1 if toy_model_status == True else 0],
        "DEPENDENCIES": "SYNCHRONIZE",
        "WALLCLOCK": "2:00",
        "PROCESSORS": remote_nprocs[1 if toy_model_status == True else 0],
        "CHECK": "true",
        "NOTIFY_ON": "FAILED"
        }

    # Populate INI
    ini_file = [ # If using toy model, interactive version of the template is set
        'templates/ini.sh',
        'templates/ini_interactive.sh',
    ]
    jobs["INI"] = {
        "FILE": ini_file[1 if toy_model_status == True else 0],
        "PLATFORM": platform_mask[1 if toy_model_status == True else 0],
        "DEPENDENCIES": "REMOTE_SETUP",
        "RUNNING": "member",
        "WALLCLOCK": "00:30",
        "CHECK": "true",
        "NOTIFY_ON": "FAILED"
        }

    # Populate SIM
    proj = configparser.ConfigParser()
    proj.read(f"conf/proj_{expid}.conf")
    # nprocs_xio = int(proj.get("common","XIO_NUMPROC")) # get XIOS processes defined in conf/proj*.conf
    # nprocs_rnf = 1 # run-off processes

    for n in range(num_members):
        excluded_members = list(range(num_members))
        excluded_members.pop(n)
        custom_directives = str([f"{k}_NPROC={scalability_dt[k][n]}" for k in components]).replace('[','').replace(']','').replace(' ','').replace("'",'')

        nprocs_n = [
                f"{sum(_[n] for _ in nprocs)}",
                toy_model_nprocs # only for toy-model,
                ]
        
        sim_file = [ # If using toy model, interactive version of the template is set
            'templates/sim.sh',
            'templates/sim_interactive.sh',
            ]
        jobs[f"SIM_{n}"] = {
            "FILE": sim_file[1 if toy_model_status == True else 0],
            "PLATFORM": platform_mask[1 if toy_model_status == True else 0],
            "DEPENDENCIES": f"INI SIM_{n}-1",
            "RUNNING": "chunk",
            "WALLCLOCK": "02:00",
            "PROCESSORS": nprocs_n[1 if toy_model_status == True else 0],
            "CHECK": "on_submission",
            "CUSTOM_DIRECTIVES": f"""[ "#SBATCH --export={custom_directives}" ]""",
            "EXCLUDED_MEMBERS": f"{excluded_members}".replace('[','').replace(']','').replace(' ','')
            }

    # Populate POST_LUCIA
    for n in range(num_members):
        nprocs_n = sum(_[n] for _ in nprocs)
        excluded_members = list(range(num_members))
        excluded_members.pop(n)
        jobs[f"POST_LUCIA_{n}"] = {
            "FILE": f"{root}/auto_lb_workflow/AS_jobs/mn5/post_lucia.sh",
            "DEPENDENCIES": f"SIM_{n}",
            "RUNNING": "member",
            "WALLCLOCK": "00:15",
            "CHECK": "true",
            "EXCLUDED_MEMBERS": f"{excluded_members}".replace('[','').replace(']','').replace(' ',''),
            "PLATFORM": "LOCAL"
            }

    # Populate SCALABILTY
    jobs["SCALABILTY"] = {
        "FILE": f"{root}/auto_lb_workflow/AS_jobs/mn5/scalability.sh",
        "DEPENDENCIES": f"""{[k for k in jobs if "POST_LUCIA_" in k]}""".replace('[','').replace(']','').replace("'",'').replace(",",''),
        "RUNNING": "once",
        "SYNCHRONIZE": "member",
        "PLATFORM": "LOCAL"
        }
    
    # Populate PREDICTION_SCRIPT
    jobs["PREDICTION_SCRIPT"] = {
        "FILE": f"{root}/auto_lb_workflow/AS_jobs/mn5/prediction_script.sh",
        "DEPENDENCIES": "SCALABILTY",
        "RUNNING": "once",
        "SYNCHRONIZE": "member",
        "PLATFORM": "LOCAL"
        }

    # Make a backup of the previous conf/jobs*.conf
    try:
        os.rename(f"conf/jobs_{expid}.conf", f"conf/jobs_{expid}.conf.bak")
        print(f"Backup created for jobs_{expid}.conf.bak")
    except:
        pass

    # Write the jobs to conf/jobs*.conf
    with open(f"conf/jobs_{expid}.conf", 'w') as file:
        jobs.write(file)

def set_members_expdef(expid, root, num_members):
    """
    Set the members for the experiment definition.
    """
    expdef_file = f"{root}/conf/expdef_{expid}.conf"
    with open(expdef_file, 'r') as f:
        lines = f.readlines()

    members = ' '.join([f'fc{str(i).zfill(2)}' for i in range(num_members)])
    new_lines = []

    for line in lines:
        if line.strip().startswith('MEMBERS'):
            new_lines.append(f'MEMBERS = {members}\n')
        else:
            new_lines.append(line)

    with open(expdef_file, 'w') as f:
        f.writelines(new_lines)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        raise ArgsError("Wrong arguments given to the script.")

    expid, toy_model_status, toy_model_nprocs, platform, transfer, root, scalability_dt, components, nprocs, num_members, max_lb_iterations = get_parameters()

    # Create data folder if it does not exist
    data_path = f"{root}/auto_lb_workflow/data/"
    os.makedirs(os.path.dirname(data_path), exist_ok=True)

    set_members_expdef(expid, root, num_members)
    create_jobs(expid, max_lb_iterations, num_members, toy_model_status, toy_model_nprocs, platform, transfer, root, scalability_dt, components, nprocs)
    
    print(f"Jobs created successfully. Check conf/jobs_{expid}.conf")
