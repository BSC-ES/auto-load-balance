#!/shared/earth/easybuild/rocky/8.4/x86_64/software/ESMValTool/2.11.0/bin/python

#
# TODO: Description
#
import yaml, sys, os, configparser
from ruamel.yaml import YAML

class ArgsError(Exception):
    pass

class SizeError(Exception):
    pass

def get_parameters():
    """
    abc
    """
    with open(f"auto_lb_workflow/config.yml", encoding="utf8") as file:
        config_df = yaml.safe_load(file)

    # global
    global_df = config_df["global"]
    expid = str(global_df["expid"])
    platform = str(global_df["platform"])
    transfer = str(global_df["transfer"])
    root = f"/esarchive/autosubmit/{expid}"

    # toy model
    toy_model_df = config_df["toy_model"]
    toy_model_status = bool(toy_model_df["status"])
    toy_model_job_id = str(toy_model_df["job_id"])

    # components_df = config_df["components"]
    # components = list(components_df) # Components

    # scalability
    scalability_df = config_df["scalability"]
    scalability_components = list(scalability_df.keys()) # Components
    scalability_nprocs = list(scalability_df.values()) # Configurations of processes to test

    # components = scalability_components
    nprocs = scalability_nprocs

    # auto_lb
    auto_lb_df = config_df["auto_lb"]
    # related_expid = str(auto_lb_df["related_expid"])
    num_samples = int(auto_lb_df["num_samples"])
    max_lb_iterations = int(auto_lb_df["max_lb_iterations"])

    # Check correctness of config.yml
    ln = [len(_) for _ in nprocs]
    if ln.count(ln[0]) == len(ln):
        nconf = ln[0]
    else:
        raise SizeError("Components do not have the same number of configutations to test. Check 'config.yml' -> scalability.") # Number of configurations of processes to test

    # return expid, toy_model_status, platform, transfer, root, scalability_df, components, nprocs, related_expid, num_samples, max_lb_iterations
    return expid, toy_model_status, platform, transfer, root, scalability_df, scalability_components, nprocs, num_samples, max_lb_iterations

def set_members_expdef_v3(expid, root, num_samples):
    """
    Set the members for the experiment definition.
    In AS3, there must be as many members as branches (parallel samples) defined in the config.yml.
    """
    expdef_file = f"{root}/conf/expdef_{expid}.conf"
    with open(expdef_file, 'r') as f:
        lines = f.readlines()

    members = ' '.join([f'fc{str(i).zfill(2)}' for i in range(num_samples)])
    new_lines = []

    for line in lines:
        if line.strip().startswith('MEMBERS'):
            new_lines.append(f'MEMBERS = {members}\n')
        else:
            new_lines.append(line)

    with open(expdef_file, 'w') as f:
        f.writelines(new_lines)

def set_members_expdef_v4(expid, root):
    """
    Set the members for the experiment definition.
    In AS4, there must be as many members as max LB iterations defined in the config.yml.
    """
    yaml_formatting = YAML() # Use ruamel.yaml for better YAML handling
    yaml_formatting.preserve_quotes = True
    yaml_formatting.indent(mapping=2, sequence=4, offset=2)

    expdef_file = f"{root}/conf/expdef_{expid}.yml"
    with open(expdef_file, 'r') as f:
        expdef_data = yaml_formatting.load(f)

    expdef_data['EXPERIMENT']['MEMBERS'] = 'fc00'

    with open(expdef_file, 'w') as f:
        yaml_formatting.dump(expdef_data, f)

def create_jobs_v3(expid, max_lb_iterations, num_samples, toy_model_status, platform, transfer, root, components, nprocs):
    """
    Create a template for the jobs.
    Write jobs configuration to file and create backup of existing config.
    """

    jobs = configparser.ConfigParser()
    jobs.optionxform = str # https://stackoverflow.com/questions/19359556/configparser-reads-capital-keys-and-make-them-lower-case

    # Populate LOCAL_SETUP
    local_setup_template = [
        "templates/localsetup.tmpl.sh", # ece3
        "templates/local_setup.sh", # toy model
    ]
    jobs["LOCAL_SETUP"] = {
        "FILE": local_setup_template[1 if toy_model_status == True else 0],
        "PLATFORM": "LOCAL",
        "CHECK": "true",
        "NOTIFY_ON": "FAILED"
        }
    
    # Populate SYNCHRONIZE
    synchronize_template = [
        "templates/synchronize.tmpl.sh", # ece3
        "templates/synchronize.sh", # toy model
    ]
    jobs["SYNCHRONIZE"] = {
        "FILE": synchronize_template[1 if toy_model_status == True else 0],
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
    remote_setup_template = [ # If using toy model, interactive version of the template is set
        'sources/runtime/autosubmit/compilation.sh', # ece3
        'templates/remote_setup_interactive.sh' # toy model
    ]
    jobs["REMOTE_SETUP"] = {
        "FILE": remote_setup_template[1 if toy_model_status == True else 0],
        "PLATFORM": platform_mask[1 if toy_model_status == True else 0],
        "DEPENDENCIES": "SYNCHRONIZE",
        "WALLCLOCK": "2:00",
        "PROCESSORS": remote_nprocs[1 if toy_model_status == True else 0],
        "CHECK": "true",
        "NOTIFY_ON": "FAILED",
        "QUEUE": "gp_debug"
        }

    # Populate INI
    ini_template = [ # If using toy model, interactive version of the template is set
        'templates/ini.tmpl.sh', # ece3
        'templates/ini_interactive.sh', # toy model
    ]
    jobs["INI"] = {
        "FILE": ini_template[1 if toy_model_status == True else 0],
        "PLATFORM": platform_mask[1 if toy_model_status == True else 0],
        "DEPENDENCIES": "REMOTE_SETUP",
        "RUNNING": "member",
        "WALLCLOCK": "00:30",
        "CHECK": "true",
        "NOTIFY_ON": "FAILED",
        "QUEUE": "gp_debug"
        }

    # Populate SIM
    with open(f"{out_path}/nproc_config_0.yml", 'r') as f:
        nproc_config_0 = yaml.safe_load(f)

    for lb_iter in range(max_lb_iterations):
        for branch_iter in range(num_samples):
            
            # Set the number of procs for the first iteration and a placeholder for the rest
            dependencies = [
                    f"INI SIM_0_{branch_iter}-1",
                    f"INI SIM_{lb_iter}_{branch_iter}-1 LOAD_BALANCE_{lb_iter-1}"
                ]

            nprocs_n = [
                f"{sum(_[branch_iter] for _ in nprocs) + 15}",
                f"total_nproc_{lb_iter}_{branch_iter}",
                len(components) # only for toy_model
                ]

            custom_directives = [
                str([f"{k}_NPROC={nproc_config_0[k][branch_iter]}" for k in components]).replace('[','').replace(']','').replace(' ','').replace("'",''),
                str([f"{k}_NPROC={k}_{lb_iter}_{branch_iter}" for k in components]).replace('[','').replace(']','').replace(' ','').replace("'",'')
                ]
            
            sim_file = [ # If using toy model, interactive version of the template is set
            'sources/runtime/autosubmit/ece-esm.sh', # ece3
            'templates/sim_interactive.sh', # toy model
            ]

            excluded_members = list(range(num_samples))
            excluded_members.pop(branch_iter)
            
            jobs[f"SIM_{lb_iter}_{branch_iter}"] = {
                "FILE": sim_file[1 if toy_model_status == True else 0],
                "PLATFORM": platform_mask[1 if toy_model_status == True else 0],
                "DEPENDENCIES": dependencies[0 if lb_iter == 0 else 1],
                "RUNNING": "chunk",
                "WALLCLOCK": "02:00",
                "PROCESSORS": nprocs_n[2 if toy_model_status == True else 0 if lb_iter == 0 else 1],
                "CHECK": "on_submission",
                "CUSTOM_DIRECTIVES": f"""[ "#SBATCH --export=ALL,{custom_directives[0 if lb_iter == 0 else 1]}" ]""",
                "EXCLUDED_MEMBERS": f"{excluded_members}".replace('[','').replace(']','').replace(' ','')
                }

    # Populate POST_LUCIA
    for lb_iter in range(max_lb_iterations):
        for branch_iter in range(num_samples):
            excluded_members = list(range(num_samples))
            excluded_members.pop(branch_iter)
            jobs[f"POST_LUCIA_{lb_iter}_{branch_iter}"] = {
                "FILE": f"{root}/auto_lb_workflow/scripts/post_lucia.sh",
                "DEPENDENCIES": f"SIM_{lb_iter}_{branch_iter}",
                "RUNNING": "member",
                "WALLCLOCK": "00:15",
                "CHECK": "true",
                "EXCLUDED_MEMBERS": f"{excluded_members}".replace('[','').replace(']','').replace(' ',''),
                "PLATFORM": "LOCAL"
                }

    # Populate LOAD_BALANCE
    for lb_iter in range(max_lb_iterations):
        jobs[f"LOAD_BALANCE_{lb_iter}"] = {
            "FILE": f"{root}/auto_lb_workflow/scripts/load_balance_launch.sh",
            "DEPENDENCIES": f"""{[k for k in jobs if f"POST_LUCIA_{lb_iter}_" in k]}""".replace('[','').replace(']','').replace("'",'').replace(",",''),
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

def create_jobs_v4(expid, max_lb_iterations, num_samples, toy_model_status, platform, transfer, root, components, nprocs):
    """
    Create a template for the jobs.
    Write jobs configuration to a YAML file and create backup of existing config.
    """
    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.indent(mapping=2, sequence=4, offset=2)
    
    # Initialize jobs dictionary
    jobs = {}
    jobs["JOBS"] = {}
    
    # Populate SYNCHRONIZE
    synchronize_template = [
        "templates/synchronize.tmpl.sh platforms/%DEFAULT.HPCARCH%/environment.sh unit_tests/utils.sh platforms/common_functions.sh platforms/%DEFAULT.HPCARCH%/functions.sh",  # ece4
        "templates/synchronize.sh",       # toy model
    ]
    jobs["JOBS"]["SYNCHRONIZE"] = {
        "FILE": synchronize_template[1 if toy_model_status else 0],
        "PLATFORM": transfer,
        "DEPENDENCIES": "LOCAL_SETUP",
        "CHECK": True,
        "NOTIFY_ON": "FAILED",
        "WALLCLOCK": "0:30"
    }

    # Populate REMOTE_SETUP
    remote_nprocs = [112, 1]
    platform_mask = [platform, 'LOCAL']
    remote_setup_template = [
        'templates/remote_setup.tmpl.sh configs/ece4_files/compilation_default.yml',  # ece4
        'templates/remote_setup_interactive.sh'       # toy model
    ]
    jobs["JOBS"]["REMOTE_SETUP"] = {
        "FILE": remote_setup_template[1 if toy_model_status else 0],
        "PLATFORM": platform_mask[1 if toy_model_status else 0],
        "DEPENDENCIES": "SYNCHRONIZE",
        "WALLCLOCK": "8:00",
        "PROCESSORS": remote_nprocs[1 if toy_model_status else 0],
        "CHECK": True,
        "NOTIFY_ON": "FAILED",
        # "QUEUE": "gp_debug",
        "QUEUE": "gp_bsces"
    }

    # Populate SIM
    with open(f"{out_path}/nproc_config_0.yml", 'r') as f:
        nproc_config_0 = yaml.load(f)

    for lb_iter in range(max_lb_iterations):
        for branch_iter in range(num_samples):
        
            # Set the number of procs for the first iteration and a placeholder for the rest
            dependencies = [
                f"REMOTE_SETUP SIM_0_{branch_iter}-1", # lb_iter = 0
                f"SIM_{lb_iter}_{branch_iter}-1 LOAD_BALANCE_{lb_iter-1}" # lb_iter > 0
                ]
            nprocs_n = [
                sum(_[branch_iter] for _ in nprocs) + 15, # lb_iter = 0
                f"total_nproc_{lb_iter}_{branch_iter}", # lb_iter > 0
                len(components) # only for toy_model
                ]
            platform_mask = [
                platform,
                'LOCAL'
                ]
            sim_file = [
                'templates/sim.tmpl.sh platforms/%DEFAULT.HPCARCH%/exp_configs.yml configs/ece4_files/base_config.yml configs/ece4_files/nml_config.yml',  # ece4
                'templates/sim_interactive.sh',           # toy model
                ]

            jobs["JOBS"][f"SIM_{lb_iter}_{branch_iter}"] = {
                "PROCESSORS": nprocs_n[2 if toy_model_status else 0 if lb_iter == 0 else 1],
                "DEPENDENCIES": dependencies[0 if lb_iter == 0 else 1],
                "FILE": sim_file[1 if toy_model_status else 0],
                "PLATFORM": platform_mask[1 if toy_model_status else 0],
                "RUNNING": "chunk",
                "WALLCLOCK": "02:00",
                "CHECK": "on_submission",
                "QUEUE": "gp_bsces"
                }
            
            # Populate component processes
            if lb_iter == 0:
                for k in components:
                    jobs["JOBS"][f"SIM_{lb_iter}_{branch_iter}"][f"{k}_NPROC"] = nproc_config_0[k][branch_iter]
            elif lb_iter > 0:
                for k in components:
                    jobs["JOBS"][f"SIM_{lb_iter}_{branch_iter}"][f"{k}_NPROC"] = f"{k}_{lb_iter}_{branch_iter}"
            


    # Populate POST_LUCIA
    for lb_iter in range(max_lb_iterations):
        for branch_iter in range(num_samples):
            jobs["JOBS"][f"POST_LUCIA_{lb_iter}_{branch_iter}"] = {
                "DEPENDENCIES": f"SIM_{lb_iter}_{branch_iter}",
                "FILE": f"{root}/auto_lb_workflow/scripts/post_lucia.sh",
                "RUNNING": "member",
                "WALLCLOCK": "00:15",
                "CHECK": True,
                "PLATFORM": "LOCAL"
            }

    # Populate LOAD_BALANCE
    for lb_iter in range(max_lb_iterations):
        jobs["JOBS"][f"LOAD_BALANCE_{lb_iter}"] = {
            "FILE": f"{root}/auto_lb_workflow/scripts/load_balance_launch.sh",
            # "DEPENDENCIES": f"""{[k for k in jobs if f"POST_LUCIA_{lb_iter}_" in k]}""".replace('[','').replace(']','').replace("'",'').replace(",",''),
            "DEPENDENCIES": f"""{[f"POST_LUCIA_{lb_iter}_{branch_iter}" for branch_iter in range(num_samples)]}""".replace('[','').replace(']','').replace("'",'').replace(",",''),
            "RUNNING": "once",
            "SYNCHRONIZE": "member",
            "PLATFORM": "LOCAL"
        }
        
    # Make a backup of the previous conf/jobs*.yml
    # try:
    #     os.rename(f"conf/jobs_{expid}.yml", f"conf/jobs_{expid}.yml.bak")
    #     print(f"Backup created for jobs_{expid}.yml.bak")
    # except:
    #     pass

    # Write the jobs to conf/jobs*.yml
    with open(f"conf/jobs_{expid}.yml", 'w') as file:
        yaml.dump(jobs, file)

    sys.exit()


def create_templates(out_path, nproc_config_0):
    """
    Create a template for the unified results.
    """
    # Populate with initial values from config.yml scalability
    with open(f"{out_path}/nproc_config_0.yml", 'w') as f:
        yaml.dump(nproc_config_0, f, default_flow_style=False)

    with open(f"{out_path}/current_iteration.yml", 'w') as f:
        yaml.dump({'ci': 0}, f, default_flow_style=False)

    # # nproc_config_0 comes from prediction script output
    # with open(f"{root}/../{related_expid}/auto_lb_workflow/out/prediction-script/nproc_config_0.yml", 'r') as f:
    #     nproc_config_0 = yaml.safe_load(f)

    # with open(f"{out_path}/nproc_config_0.yml", 'w') as f:
    #     yaml.dump(nproc_config_0, f, default_flow_style=False)

def get_autosubmit_version(expid):
    """
    Get the autosubmit version.
    """

    version_3 = None
    version_4 = None

    # Try with version 3
    try:
        autosubmit_configuration = configparser.ConfigParser()
        autosubmit_configuration.optionxform = str.lower # Make option names case-insensitive by converting them to lowercase
        autosubmit_configuration.read(f"conf/autosubmit_{expid}.conf")
        version_3 = autosubmit_configuration['config']['AUTOSUBMIT_VERSION']
        print(f"Autosubmit version 3 found: {version_3}")
    except:
        version_3 = False

    # Try with version 4
    try:
        with open("conf/version.yml", "r") as f:
            version_yaml = yaml.safe_load(f)
        version_4 = version_yaml.get("CONFIG", {}).get("AUTOSUBMIT_VERSION", None)
    except:
        version_4 = False

    if version_3 is None or version_4 is None:
        raise SystemExit('Autosubmit version not found. Please check the configuration files.')
    
    version_str = version_3 if version_3 is not False else version_4
    print(f"Using autosubmit version: {version_str}")
    version_tuple = tuple(x for x in version_str.split('.'))

    return version_tuple


def create_namcouple(n):
    if n < 2:
        raise ValueError("Number of components must be at least 2")

    content = """# type: ignore
# =================================================================================================
# General OASIS configuration
# =================================================================================================
$NFIELDS
    {}
$END
# -------------------------------------------------------------------------------------------------
#86400 604800 27000
# 2 days in seconds
$RUNTIME
   27000
$END
# -------------------------------------------------------------------------------------------------
$NLOGPRT
   30 0 1
$END
# -------------------------------------------------------------------------------------------------
$STRINGS
""".format(n)

    for i in range(1, n + 1):
        from_comp = i
        to_comp = i + 1 if i < n else 1
        content += """# =================================================================================================
# Fields send from COMP{} to COMP{}
# =================================================================================================
  COMP{}_out COMP{}_in 1 2700 2 restart.nc EXPORTED
  ORIG DEST LAG=0
  P  0  P  0
  LOCTRANS SCRIPR
   AVERAGE
   GAUSWGT LR SCALAR LATITUDE 1 9 2.0

""".format(from_comp, to_comp, from_comp, to_comp)

    content += """# -------------------------------------------------------------------------------------------------
$END
# =================================================================================================
"""

    with open("proj/toy-model/sources/ece3-toy-model/namcouple", "w") as f:
        f.write(content)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        raise ArgsError("Wrong arguments given to the script.")

    # expid, toy_model_status, platform, transfer, root, scalability_df, components, nprocs, related_expid, num_samples, max_lb_iterations = get_parameters()
    expid, toy_model_status, platform, transfer, root, scalability_df, components, nprocs, num_samples, max_lb_iterations = get_parameters()

    # Create data folder if it does not exist
    out_path = f"{root}/auto_lb_workflow/out/"
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    autosubmit_version = get_autosubmit_version(expid)
    print(f"Creating jobs for autosubmit version: {autosubmit_version}")

    autosubmit_version_major = int(autosubmit_version[0])

    match autosubmit_version_major:
        case 3:
            create_templates(out_path, scalability_df)
            set_members_expdef_v3(expid, root, num_samples)
            create_jobs_v3(expid, max_lb_iterations, num_samples, toy_model_status, platform, transfer, root, components, nprocs)
            if toy_model_status:
                create_namcouple(n = len(components))
            print(f"Jobs for ASv{autosubmit_version} created successfully. Check conf/jobs_{expid}.conf and proj/toy-model/sources/ece3-toy-model/namcouple.")

        case 4:
            create_templates(out_path, scalability_df)
            set_members_expdef_v4(expid, root)
            create_jobs_v4(expid, max_lb_iterations, num_samples, toy_model_status, platform, transfer, root, components, nprocs)
            if toy_model_status:
                create_namcouple(n = len(components))
            print(f"Jobs for ASv{autosubmit_version} created successfully. Check conf/jobs_{expid}.conf and proj/toy-model/sources/ece3-toy-model/namcouple.")
            pass
