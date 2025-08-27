from typing import List, Dict

class JobManager:
    def __init__(self, autosubmit_version_major: int, root_dir: str, nsamples: int, nchunks: int, metrics: List[List[Dict]], component_names: List[str], ci: int):
        self.autosubmit_version_major = autosubmit_version_major
        self.root_dir = root_dir
        self.nsamples = nsamples
        self.nchunks = nchunks
        self.metrics = metrics
        self.component_names = component_names
        self.ci = ci
        self.ni = ci + 1

    def create_new_jobs(self, expid) -> None:
        """
        Modifies the AS jobs configuration to add the new processors configuration
        :param expid: AS experiment id
        :pre The lb algorithm has to had been run
        :post Generates a plot called graph.png in the experiment's root dir
        """
        match self.autosubmit_version_major:
            case 3: file_extension = "conf"
            case 4: file_extension = "yml"
        jobs_fn = f"{self.root_dir}/conf/jobs_{expid}.{file_extension}"
        with open(jobs_fn, "r", encoding="utf8") as jobs_f:
            jobs_content = jobs_f.read()
        
        for mem in range(self.nsamples):
            total_nproc = sum(self.metrics[self.ni][mem]["components"][k]["nproc"] for k in self.component_names) + 15 # TODO: offset
            jobs_content = jobs_content.replace(f"total_nproc_{self.ni}_{mem}", f"{total_nproc}")
            for component in self.component_names:
                component_next_nproc = self.metrics[self.ni][mem]["components"][component]["nproc"]
                jobs_content = jobs_content.replace(f"{component}_{self.ni}_{mem}", f"{component_next_nproc}")
        
        with open(jobs_fn, "w", encoding="utf8") as jobs_f:
            jobs_f.write(jobs_content)
    
    def set_job_as_completed(self, sdate: str, expid: str, mem: str) -> None: # TODO: v3/v4
        """
        Set previously computed configurations as a completed branch in future iterations to avoid wasting resources.
        :param sdate: start date of the current experiment
        :param expid: AS experiment id
        :param mem: AS member
        :post ROOT_DIR/pkl/updated_list_EXPID.txt is created, and contains the jobs to mark as completed
        """
        job_list_fn = f"{self.root_dir}/pkl/updated_list_{expid}.txt"
        with open(job_list_fn, "w", encoding="utf8") as status_f:
            for chunk in range(1, self.nchunks + 1):
                complete_cmd = f"{expid}_{sdate}_fc{mem:02}_{chunk}_SIM_{self.ni}_{mem} COMPLETED\n"
                status_f.write(complete_cmd)
                print(f"set_job_as_completed: {sdate}, {expid}, {mem}, {chunk}")

    def set_jobs_as_suspended(self, sdate: str, expid: str) -> None:
        """
        Suspends the AS jobs of the next iteration
        :param sdate: start date of the current experiment
        :param expid: AS experiment id
        :post ROOT_DIR/pkl/updated_list_EXPID.txt is created, and contains the jobs to suspend
        """
        job_list_fn = f"{self.root_dir}/pkl/updated_list_{expid}.txt"
        with open(job_list_fn, "w", encoding="utf8") as status_f:
            for mem in range(self.nsamples):
                if self.autosubmit_version_major == 3:
                    suspend_cmd = f"{expid}_{sdate}_fc{mem:02}_1_SIM_{self.ni}_{mem} SUSPENDED\n"
                elif self.autosubmit_version_major == 4:
                    suspend_cmd = f"{expid}_{sdate}_fc00_1_SIM_{self.ni}_{mem} SUSPENDED\n"
                status_f.write(suspend_cmd)