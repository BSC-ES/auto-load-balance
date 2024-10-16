#!/shared/earth/easybuild/rocky/8.4/x86_64/software/ESMValTool/2.11.0/bin/python

#
# TODO: Description
#

import yaml, os, configparser

class ArgsError(Exception):
    pass
    
class SizeError(Exception):
    pass

def main():
    with open(f"auto_lb_workflow/config.yml", encoding="utf8") as file:
        config_dt = yaml.safe_load(file)

    expid = config_dt["global"]["expid"]
    root = f"/esarchive/autosubmit/{expid}"
    scalability_dt = config_dt["autoscalability"]
    components = list(scalability_dt.keys()) # Components
    nprocs = list(scalability_dt.values()) # Configurations of processes to test

    # Check correctness of scalability_nproc_configs.yml
    ln = [len(_) for _ in nprocs] # len
    if ln.count(ln[0]) == len(ln):
        nconf = ln[0]
    else:
        raise SizeError("Components do not have the same number of configutations to test. Check 'config.yml' -> autoscalability.") # Number of configurations of processes to test

    jobs = configparser.ConfigParser()
    jobs.optionxform = str # https://stackoverflow.com/questions/19359556/configparser-reads-capital-keys-and-make-them-lower-case

    # Populate LOCAL_SETUP
    jobs["LOCAL_SETUP"] = {
        "FILE": "templates/localsetup.tmpl.sh",
        "PLATFORM": "LOCAL",
        "CHECK": "true",
        "NOTIFY_ON": "FAILED"
        }

    # Populate SYNCHRONIZE
    jobs["SYNCHRONIZE"] = {
        "FILE": "templates/synchronize.tmpl.sh",
        "PLATFORM": "mn5_transfer_node",
        "DEPENDENCIES": "LOCAL_SETUP",
        "CHECK": "true",
        "NOTIFY_ON": "FAILED",
        "WALLCLOCK": "0:30"
        }

    # Populate REMOTE_SETUP
    jobs["REMOTE_SETUP"] = {
        "FILE": "sources/runtime/autosubmit/compilation.sh",
        "DEPENDENCIES": "SYNCHRONIZE",
        "WALLCLOCK": "2:00",
        "PROCESSORS": "24",
        "CHECK": "true",
        "NOTIFY_ON": "FAILED"
        }

    # Populate INI
    jobs["INI"] = {
        "FILE": "templates/ini.tmpl.sh",
        "DEPENDENCIES": "REMOTE_SETUP",
        "RUNNING": "member",
        "WALLCLOCK": "00:30",
        "CHECK": "true",
        "NOTIFY_ON": "FAILED"
        }

    # Populate SIM
    proj = configparser.ConfigParser()
    proj.read(f"conf/proj_{expid}.conf")
    nprocs_xio = int(proj.get("common","XIO_NUMPROC")) # get XIOS processes defined in conf/proj*.conf
    nprocs_rnf = 1 # run-off processes

    for n in range(nconf):
        nprocs_n = sum(_[n] for _ in nprocs)
        excluded_members = list(range(nconf))
        excluded_members.pop(n)
        custom_directives = str([f"{k}_NPROC={scalability_dt[k][n]}" for k in components]).replace('[','').replace(']','').replace(' ','').replace("'",'')
        jobs[f"SIM_{n}"] = {
            "FILE": "sources/runtime/autosubmit/ece-esm.sh",
            "DEPENDENCIES": f"INI SIM_{n}-1",
            "RUNNING": "chunk",
            "WALLCLOCK": "02:00",
            "PROCESSORS": f"{int(nprocs_n + nprocs_xio + nprocs_rnf)}",
            "CHECK": "on_submission",
            "CUSTOM_DIRECTIVES": f"""[ "#SBATCH --export={custom_directives}" ]""",
            "EXCLUDED_MEMBERS": f"{excluded_members}".replace('[','').replace(']','').replace(' ','')
            }

    # Populate POST_LUCIA
    for n in range(nconf):
        nprocs_n = sum(_[n] for _ in nprocs)
        excluded_members = list(range(nconf))
        excluded_members.pop(n)
        jobs[f"POST_LUCIA_{n}"] = {
            "FILE": f"{root}/auto_lb_workflow/AS_jobs/mn5/post_lucia.tmpl.sh", # TODO: unify post_lucia templates with LB, use local version (hub) and adapt this script accordingly
            "DEPENDENCIES": f"SIM_{n}",
            "RUNNING": "member",
            "WALLCLOCK": "00:15",
            "CHECK": "true",
            "EXCLUDED_MEMBERS": f"{excluded_members}".replace('[','').replace(']','').replace(' ','')
            }

    # Populate SCALABILTY
    jobs["SCALABILTY"] = {
        "FILE": f"{root}/auto_lb_workflow/AS_jobs/mn5/scalability.tmpl.sh",
        "DEPENDENCIES": f"""{[k for k in jobs if "POST_LUCIA_" in k]}""".replace('[','').replace(']','').replace("'",'').replace(",",''),
        "RUNNING": "once",
        "SYNCHRONIZE": "member",
        "PLATFORM": "LOCAL"
        }

    # TODO: programmatically change parameters in conf/
    # # Make changes to conf/expdef*.conf
    # expdef = configparser.ConfigParser()
    # expdef.optionxform = str
    # expdef.read(f"conf/expdef_{expid}.conf")
    # expdef["experiment"]["MEMBERS"] = "fcXX"

    # # Write expdef to conf/expdef*.conf
    # with open(f"conf/expdef_{expid}.conf", 'w') as file:
    #     expdef.write(file)

    # Make a backup of the previous conf/jobs*.conf
    try:
        os.rename(f"conf/jobs_{expid}.conf", f"conf/jobs_{expid}.conf.bak")
        print(f"Backup created for jobs_{expid}.conf.bak")
    except:
        pass

    # Write the jobs to conf/jobs*.conf
    with open(f"conf/jobs_{expid}.conf", 'w') as file:
        jobs.write(file)
    print(f"Jobs created successfully. Check conf/jobs_{expid}.conf")
    

if __name__ == "__main__":
    main()