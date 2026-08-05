# Configuration

`config/ecearth4-scriptengine.yml` contains the shared balancing settings and the remote ScriptEngine contract.

The `scriptengine` section defines:

- remote host and compiled EC-Earth project root;
- platform file and conda environment;
- authoritative scientific experiment config;
- `.out` work and independent simulation run roots;
- executable paths, Slurm settings, polling, timeouts, and Lucia averaging.

Do not change the compiled EC-Earth checkout from AutoLB. Generated ScriptEngine runtime copies and run directories are placed under the configured `.out` tree.
