#!/shared/earth/easybuild/rocky/8.4/x86_64/software/ESMValTool/2.11.0/bin/python

#
# TODO: Description
#
import yaml, sys, os, glob, collections
from configparser import ConfigParser
from ruamel.yaml import YAML

class ArgsError(Exception):
    pass


class SizeError(Exception):
    pass


class CaseInsensitiveDict(collections.abc.MutableMapping):
    """
    Ordered case insensitive mutable mapping class.
    Used in ConfigParser to make section names case-insensitive.
    Source: https://stackoverflow.com/questions/49755480/case-insensitive-sections-in-configparser
    """
    def __init__(self, *args, **kwargs):
        self._d = collections.OrderedDict(*args, **kwargs)
        self._convert_keys()
    
    def _convert_keys(self):
        for k in list(self._d.keys()):
            v = self._d.pop(k)
            self._d.__setitem__(k, v)
    
    def __len__(self):
        return len(self._d)
    
    def __iter__(self):
        return iter(self._d)
    
    def __setitem__(self, k, v):
        self._d[k.lower()] = v
    
    def __getitem__(self, k):
        return self._d[k.lower()]
    
    def __delitem__(self, k):
        del self._d[k.lower()]


class Parameters:
    """
    Get parameters from config.yml and Autosubmit version in use.
    """
    def __init__(self):
        self.toy_model_status = bool()
        self.scalability_df = dict()
        self.components = list()
        self.nprocs = list()
        self.num_samples = int()
        self.max_lb_iterations = int()
        self.autosubmit_version = tuple()
        self.autosubmit_version_major = int()

        self.__get_parameters()
        self.__get_autosubmit_version()

    def __get_parameters(self):
        """
        Get parameters from config.yml.
        """
        with open(f"auto_lb_workflow/config.yml", encoding="utf8") as file:
            config_df = yaml.safe_load(file)

        # toy model
        toy_model_df = config_df["toy_model"]
        self.toy_model_status = bool(toy_model_df["status"])

        # scalability
        self.scalability_df = config_df["scalability"]
        self.components = list(self.scalability_df.keys()) # Components
        self.nprocs = list(self.scalability_df.values()) # Configurations of processes to test

        # auto_lb
        auto_lb_df = config_df["auto_lb"]
        # related_expid = str(auto_lb_df["related_expid"])
        self.num_samples = int(auto_lb_df["num_samples"])
        self.max_lb_iterations = int(auto_lb_df["max_lb_iterations"])

        # Check correctness of config.yml
        ln = [len(_) for _ in self.nprocs]
        if ln.count(ln[0]) == len(ln):
            nconf = ln[0]
        else:
            raise SizeError("Components do not have the same number of configutations to test. Check 'config.yml' -> scalability.") # Number of configurations of processes to test

    def __get_autosubmit_version(self):
        """
        Get the Autosubmit version.
        """
        version_3 = None
        version_4 = None

        # Try with version 3
        try:
            autosubmit_file = glob.glob("conf/autosubmit_*.conf")[0]
            autosubmit_configuration = ConfigParser(dict_type=CaseInsensitiveDict)
            # autosubmit_configuration.optionxform = str.lower # Make option names case-insensitive by converting them to lowercase
            autosubmit_configuration.read(autosubmit_file)
            version_3 = autosubmit_configuration.get('config', 'autosubmit_version')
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
        
        self.autosubmit_version = tuple(x for x in version_str.split('.'))
        self.autosubmit_version_major = int(self.autosubmit_version[0])


class Common:
    """
    Common methods for Autosubmit3 and Autosubmit4 classes.
    """
    def __init__(self):
        pass

    def create_templates(self, out_path, nproc_config_0):
        """
        Create a template for the unified results.
        """
        # Populate with initial values from config.yml scalability
        with open(f"{out_path}/nproc_config_0.yml", 'w') as f:
            yaml.dump(nproc_config_0, f, default_flow_style=False)

        with open(f"{out_path}/current_iteration.yml", 'w') as f:
            yaml.dump({'ci': 0}, f, default_flow_style=False)

    def create_namcouple(self, n):
        if n < 2:
            raise ValueError("Number of components must be at least 2")

        content = """
# type: ignore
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
            content += """
# =================================================================================================
# Fields send from COMP{} to COMP{}
# =================================================================================================
COMP{}_out COMP{}_in 1 2700 2 restart.nc EXPORTED
ORIG DEST LAG=0
P  0  P  0
LOCTRANS SCRIPR
AVERAGE
GAUSWGT LR SCALAR LATITUDE 1 9 2.0

        """.format(from_comp, to_comp, from_comp, to_comp)

        content += """
# -------------------------------------------------------------------------------------------------
$END
# =================================================================================================
        """

        with open("proj/toy-model/sources/ece3-toy-model/namcouple", "w") as f:
            f.write(content)


class Autosubmit3(Common):
    """
    Autosubmit version 3 methods.
    """
    def __init__(self, parameters: Parameters):
        self.parameters = parameters
        self.expid = str()
        self.root = str()
        self.platform = str() # TODO
        self.transfer = str() # TODO

    def get_expid(self):
        """
        Get the Autosubmit experiment ID from conf/expdef_*.conf.
        """
        expdef_file = glob.glob("conf/expdef_*.conf")[0]
        expdef_configuration = ConfigParser(dict_type=CaseInsensitiveDict)
        # expdef_configuration.optionxform = str.lower # Make option names case-insensitive by converting them to lowercase
        expdef_configuration.read(expdef_file)
        self.expid = expdef_configuration.get('DEFAULT', 'expid')
        self.root = f"/esarchive/autosubmit/{self.expid}"

    # def get_jobs(self):
    #     """
    #     Get specific data from current job configuration in conf/jobs*.conf. If exists, it will be forwarded to the new jobs file.
    #     """
    #     jobs_file = f"conf/jobs_{self.expid}.conf"
    #     jobs_configuration = ConfigParser()
    #     jobs_configuration.read(jobs_file)
    #     self.transfer = jobs_configuration.get('synchronize', 'platform')
    #     self.platform = jobs_configuration.get('synchronize', 'platform')

    def get_platforms(self):
        """
        Get platforms information.
        'platform' from conf/expdef_*.conf
        'transfer' from conf/jobs_*.conf
        """
        expdef_file = f"conf/expdef_{self.expid}.conf"
        expdef_configuration = ConfigParser(dict_type=CaseInsensitiveDict)
        # expdef_configuration.optionxform = str.lower # Make option names case-insensitive by converting them to lowercase
        expdef_configuration.read(expdef_file)
        self.platform = expdef_configuration.get('DEFAULT', 'hpcarch')

        jobs_file = f"conf/jobs_{self.expid}.conf"
        jobs_configuration = ConfigParser(dict_type=CaseInsensitiveDict)
        # jobs_configuration.optionxform = str.lower # Make option names case-insensitive by converting them to lowercase
        jobs_configuration.read(jobs_file)
        self.transfer = jobs_configuration.get('synchronize', 'platform')

    def set_members_expdef(self):
        """
        Set the members for the experiment definition.
        In AS3, there must be as many members as branches (parallel samples) defined in the config.yml.
        """
        expdef_file = f"{self.root}/conf/expdef_{self.expid}.conf"
        with open(expdef_file, 'r') as f:
            lines = f.readlines()

        members = ' '.join([f'fc{str(i).zfill(2)}' for i in range(self.parameters.num_samples)])
        new_lines = []

        for line in lines:
            if line.strip().startswith('MEMBERS'):
                new_lines.append(f'MEMBERS = {members}\n')
            else:
                new_lines.append(line)

        with open(expdef_file, 'w') as f:
            f.writelines(new_lines)

    def create_jobs(self):
        """
        Create a template for the jobs.
        Write jobs configuration to file and create backup of existing config.
        """

        jobs = ConfigParser()
        jobs.optionxform = str # https://stackoverflow.com/questions/19359556/configparser-reads-capital-keys-and-make-them-lower-case

        # Populate LOCAL_SETUP
        local_setup_template = [
            "templates/localsetup.tmpl.sh", # ece3
            "templates/local_setup.sh", # toy model
        ]
        jobs["LOCAL_SETUP"] = {
            "FILE": local_setup_template[1 if self.parameters.toy_model_status == True else 0],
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
            "FILE": synchronize_template[1 if self.parameters.toy_model_status == True else 0],
            "PLATFORM": self.transfer,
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
            self.platform,
            'LOCAL'
        ]
        remote_setup_template = [ # If using toy model, interactive version of the template is set
            'sources/runtime/autosubmit/compilation.sh', # ece3
            'templates/remote_setup_interactive.sh' # toy model
        ]
        jobs["REMOTE_SETUP"] = {
            "FILE": remote_setup_template[1 if self.parameters.toy_model_status == True else 0],
            "PLATFORM": platform_mask[1 if self.parameters.toy_model_status == True else 0],
            "DEPENDENCIES": "SYNCHRONIZE",
            "WALLCLOCK": "2:00",
            "PROCESSORS": remote_nprocs[1 if self.parameters.toy_model_status == True else 0],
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
            "FILE": ini_template[1 if self.parameters.toy_model_status == True else 0],
            "PLATFORM": platform_mask[1 if self.parameters.toy_model_status == True else 0],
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

        for lb_iter in range(self.parameters.max_lb_iterations):
            for branch_iter in range(self.parameters.num_samples):
                
                # Set the number of procs for the first iteration and a placeholder for the rest
                dependencies = [
                        f"INI SIM_0_{branch_iter}-1",
                        f"INI SIM_{lb_iter}_{branch_iter}-1 LOAD_BALANCE_{lb_iter-1}"
                    ]

                nprocs_n = [
                    f"{sum(_[branch_iter] for _ in self.parameters.nprocs) + 10}",
                    f"total_nproc_{lb_iter}_{branch_iter}",
                    len(self.parameters.components) # only for toy_model
                    ]

                custom_directives = [
                    str([f"{k}_NPROC={nproc_config_0[k][branch_iter]}" for k in self.parameters.components]).replace('[','').replace(']','').replace(' ','').replace("'",''),
                    str([f"{k}_NPROC={k}_{lb_iter}_{branch_iter}" for k in self.parameters.components]).replace('[','').replace(']','').replace(' ','').replace("'",'')
                    ]
                
                sim_file = [ # If using toy model, interactive version of the template is set
                'sources/runtime/autosubmit/ece-esm.sh', # ece3
                'templates/sim_interactive.sh', # toy model
                ]

                excluded_members = list(range(self.parameters.num_samples))
                excluded_members.pop(branch_iter)
                
                jobs[f"SIM_{lb_iter}_{branch_iter}"] = {
                    "FILE": sim_file[1 if self.parameters.toy_model_status == True else 0],
                    "PLATFORM": platform_mask[1 if self.parameters.toy_model_status == True else 0],
                    "DEPENDENCIES": dependencies[0 if lb_iter == 0 else 1],
                    "RUNNING": "chunk",
                    "WALLCLOCK": "02:00",
                    "PROCESSORS": nprocs_n[2 if self.parameters.toy_model_status == True else 0 if lb_iter == 0 else 1],
                    "CHECK": "on_submission",
                    "CUSTOM_DIRECTIVES": f"""[ "#SBATCH --export=ALL,{custom_directives[0 if lb_iter == 0 else 1]}" ]""",
                    "EXCLUDED_MEMBERS": f"{excluded_members}".replace('[','').replace(']','').replace(' ','')
                    }

        # Populate POST_LUCIA
        for lb_iter in range(self.parameters.max_lb_iterations):
            for branch_iter in range(self.parameters.num_samples):
                excluded_members = list(range(self.parameters.num_samples))
                excluded_members.pop(branch_iter)
                jobs[f"POST_LUCIA_{lb_iter}_{branch_iter}"] = {
                    "FILE": f"{self.root}/auto_lb_workflow/scripts/post_lucia.sh",
                    "DEPENDENCIES": f"SIM_{lb_iter}_{branch_iter}",
                    "RUNNING": "member",
                    "WALLCLOCK": "00:15",
                    "CHECK": "true",
                    "EXCLUDED_MEMBERS": f"{excluded_members}".replace('[','').replace(']','').replace(' ',''),
                    "PLATFORM": "LOCAL"
                    }

        # Populate LOAD_BALANCE
        for lb_iter in range(self.parameters.max_lb_iterations):
            jobs[f"LOAD_BALANCE_{lb_iter}"] = {
                "FILE": f"{self.root}/auto_lb_workflow/scripts/load_balance_launch.sh",
                "DEPENDENCIES": f"""{[k for k in jobs if f"POST_LUCIA_{lb_iter}_" in k]}""".replace('[','').replace(']','').replace("'",'').replace(",",''),
                "RUNNING": "once",
                "SYNCHRONIZE": "member", 
                "PLATFORM": "LOCAL"
                }
            
        # Make a backup of the previous conf/jobs*.conf
        try:
            os.rename(f"conf/jobs_{self.expid}.conf", f"conf/jobs_{self.expid}.conf.bak")
            print(f"Backup created for jobs_{self.expid}.conf.bak")
        except:
            pass

        # Write the jobs to conf/jobs*.conf
        with open(f"conf/jobs_{self.expid}.conf", 'w') as file:
            jobs.write(file)


class Autosubmit4(Common):
    """
    Autosubmit version 4 methods.
    """
    def __init__(self, parameters: Parameters):
        self.parameters = parameters
        self.expid = str()
        self.root = str()
        self.platform = str() # TODO
        self.transfer = str() # TODO
    
    def get_expid(self):
        """
        Get the Autosubmit experiment ID from conf/expdef_*.yml.
        """
        expdef_file = glob.glob("conf/expdef_*.yml")[0]
        with open(expdef_file) as stream:
            expdef_configuration = yaml.safe_load(stream)
        
        self.expid = expdef_configuration.get('DEFAULT').get('EXPID')
        self.root = f"/esarchive/autosubmit/{self.expid}"

    def get_platforms(self):
        """
        Get platforms information.
        'platform' from conf/expdef_*.yml
        'transfer' from conf/jobs_*.yml
        """
        expdef_file = glob.glob("conf/expdef_*.yml")[0]
        with open(expdef_file) as stream:
            expdef_configuration = yaml.safe_load(stream)
        
        self.platform = expdef_configuration.get('DEFAULT').get('HPCARCH')

        jobs_file = f"conf/jobs_{self.expid}.yml"
        with open(jobs_file) as stream:
            jobs_configuration = yaml.safe_load(stream)
        self.transfer = jobs_configuration.get('JOBS').get('SYNCHRONIZE').get('PLATFORM')

    def set_members_expdef(self):
        """
        Set the members for the experiment definition.
        In AS4, there must be as many members as max LB iterations defined in the config.yml.
        """
        yaml_formatting = YAML() # Use ruamel.yaml for better YAML handling
        yaml_formatting.preserve_quotes = True
        yaml_formatting.indent(mapping=2, sequence=4, offset=2)

        expdef_file = f"{self.root}/conf/expdef_{self.expid}.yml"
        with open(expdef_file, 'r') as f:
            expdef_data = yaml_formatting.load(f)

        expdef_data['EXPERIMENT']['MEMBERS'] = 'fc00'

        with open(expdef_file, 'w') as f:
            yaml_formatting.dump(expdef_data, f)

    def create_jobs(self):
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
            # "templates/synchronize.tmpl.sh platforms/%DEFAULT.HPCARCH%/environment.sh unit_tests/utils.sh platforms/common_functions.sh platforms/%DEFAULT.HPCARCH%/functions.sh",  # ece4 (old)
            "templates/synchronize.tmpl.sh platforms/%DEFAULT.HPCARCH%/environment.sh unit_tests/utils.sh platforms/common_functions.sh platforms/%DEFAULT.HPCARCH%/functions.sh platforms/%DEFAULT.HPCARCH%/exp_configs.yml configs/ece4_files/base_config.yml configs/ece4_files/nml_config.yml",  # ece4 (with auto-lb support)
            "templates/synchronize.sh",       # toy model
        ]
        jobs["JOBS"]["SYNCHRONIZE"] = {
            "FILE": synchronize_template[1 if self.parameters.toy_model_status else 0],
            "WALLCLOCK": "0:30",
            "PLATFORM": self.transfer,
            "RUNNING": "once",
            "PROCESSORS": 1,
        }

        # Populate CONFIG_SETUP, only if toy_model is False
        if not self.parameters.toy_model_status:
            jobs["JOBS"]["CONFIG_SETUP"] = {
                "FILE": "templates/config_setup.tmpl.sh",
                "DEPENDENCIES": "SYNCHRONIZE",
                "RUNNING": "member",
                "WALLCLOCK": "00:30",
                "PLATFORM": self.transfer,
                "PROCESSORS": 1,
            }

        # Populate REMOTE_SETUP
        remote_nprocs = [112, 1]
        platform_mask = [self.platform, 'LOCAL']
        remote_setup_template = [
            'templates/remote_setup.tmpl.sh configs/ece4_files/compilation_default.yml',  # ece4
            'templates/remote_setup_interactive.sh'       # toy model
        ]
        jobs["JOBS"]["REMOTE_SETUP"] = {
            "FILE": remote_setup_template[1 if self.parameters.toy_model_status else 0],
            "DEPENDENCIES": "SYNCHRONIZE",
            "WALLCLOCK": "2:00",
            "RUNNING": "once",
            "PROCESSORS": remote_nprocs[1 if self.parameters.toy_model_status else 0],
        }

        # Populate SIM
        with open(f"{out_path}/nproc_config_0.yml", 'r') as f:
            nproc_config_0 = yaml.load(f)

        for lb_iter in range(self.parameters.max_lb_iterations):
            for branch_iter in range(self.parameters.num_samples):
            
                # Set the number of procs for the first iteration and a placeholder for the rest
                dependencies = [
                    f"CONFIG_SETUP REMOTE_SETUP SIM_0_{branch_iter}-1", # lb_iter = 0
                    f"SIM_{lb_iter}_{branch_iter}-1 LOAD_BALANCE_{lb_iter-1}" # lb_iter > 0
                    ]
                nprocs_n = [
                    sum(_[branch_iter] for _ in self.parameters.nprocs) + 10, # lb_iter = 0
                    f"total_nproc_{lb_iter}_{branch_iter}", # lb_iter > 0
                    len(self.parameters.components) # only for toy_model
                    ]
                platform_mask = [
                    self.platform,
                    'LOCAL'
                    ]
                sim_file = [
                    # 'templates/sim.tmpl.sh platforms/%DEFAULT.HPCARCH%/exp_configs.yml configs/ece4_files/base_config.yml configs/ece4_files/nml_config.yml',  # ece4
                    'templates/sim.tmpl.sh',  # ece4
                    'templates/sim_interactive.sh',           # toy model
                    ]

                jobs["JOBS"][f"SIM_{lb_iter}_{branch_iter}"] = {
                    "PROCESSORS": nprocs_n[2 if self.parameters.toy_model_status else 0 if lb_iter == 0 else 1],
                    "DEPENDENCIES": dependencies[0 if lb_iter == 0 else 1],
                    "FILE": sim_file[1 if self.parameters.toy_model_status else 0],
                    "PLATFORM": platform_mask[1 if self.parameters.toy_model_status else 0],
                    "RUNNING": "chunk",
                    "WALLCLOCK": "02:00",
                    "CHECK": "on_submission",
                    "QUEUE": "gp_bsces"
                    }
                
                # Populate component processes
                if lb_iter == 0:
                    for k in self.parameters.components:
                        jobs["JOBS"][f"SIM_{lb_iter}_{branch_iter}"][f"{k}_NPROC"] = nproc_config_0[k][branch_iter]
                elif lb_iter > 0:
                    for k in self.parameters.components:
                        jobs["JOBS"][f"SIM_{lb_iter}_{branch_iter}"][f"{k}_NPROC"] = f"{k}_{lb_iter}_{branch_iter}"

                # Populate XIOS processes, only if not using toy model
                if not self.parameters.toy_model_status:
                    jobs["JOBS"][f"SIM_{lb_iter}_{branch_iter}"][f"XIOS_NPROC"] = 1 # TODO: make it configurable

        # Populate POST_LUCIA
        for lb_iter in range(self.parameters.max_lb_iterations):
            for branch_iter in range(self.parameters.num_samples):
                jobs["JOBS"][f"POST_LUCIA_{lb_iter}_{branch_iter}"] = {
                    "DEPENDENCIES": f"SIM_{lb_iter}_{branch_iter}",
                    "FILE": f"{self.root}/auto_lb_workflow/scripts/post_lucia.sh",
                    "RUNNING": "member",
                    "WALLCLOCK": "00:15",
                    "CHECK": True,
                    "PLATFORM": "LOCAL"
                }

        # Populate LOAD_BALANCE
        for lb_iter in range(self.parameters.max_lb_iterations):
            jobs["JOBS"][f"LOAD_BALANCE_{lb_iter}"] = {
                "FILE": f"{self.root}/auto_lb_workflow/scripts/load_balance_launch.sh",
                # "DEPENDENCIES": f"""{[k for k in jobs if f"POST_LUCIA_{lb_iter}_" in k]}""".replace('[','').replace(']','').replace("'",'').replace(",",''),
                "DEPENDENCIES": f"""{[f"POST_LUCIA_{lb_iter}_{branch_iter}" for branch_iter in range(self.parameters.num_samples)]}""".replace('[','').replace(']','').replace("'",'').replace(",",''),
                "RUNNING": "once",
                "SYNCHRONIZE": "member",
                "PLATFORM": "LOCAL"
            }
            
        # Write the jobs to conf/jobs*.yml
        with open(f"conf/jobs_{self.expid}.yml", 'w') as file:
            yaml.dump(jobs, file)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        raise ArgsError("Wrong arguments given to the script.")

    # Load config.yml and Autosubmit version in use
    parameters = Parameters()
    
    match parameters.autosubmit_version_major:
        case 3: autosubmit = Autosubmit3(parameters)
        case 4: autosubmit = Autosubmit4(parameters)

    autosubmit.get_expid()
    autosubmit.get_platforms()

    # Create data folder if it does not exist
    out_path = f"{autosubmit.root}/auto_lb_workflow/out/"
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    # Create initial files in out/ (current iteration and nprocs_config_0)
    autosubmit.create_templates(
        out_path = out_path,
        nproc_config_0 = autosubmit.parameters.scalability_df
        )
    
    # Set proper number of members in conf/expdef_*
    autosubmit.set_members_expdef()
    
    # Populate conf/jobs_*
    autosubmit.create_jobs()
    
    # If using toy model, create namcouple file (closed chain style)
    if parameters.toy_model_status:
        autosubmit.create_namcouple(n = len(autosubmit.parameters.components))
    
    print(f"Jobs for Autosubmit {parameters.autosubmit_version_major} created successfully. Check conf/jobs* and namcouple.")
