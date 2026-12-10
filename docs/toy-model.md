# Toy Model

[autolb-toy-model](https://github.com/BSC-ES/autolb-toy-model) is a standalone reference integration for AutoLB. It uses
two virtual components, configurable CSV scaling curves and synthetic NetCDF
timelines. AutoLB runs Lucia Lite in standard timeline mode and marks the
measurements and final report as synthetic. These results do not benchmark
physical performance or energy.

## Run locally

[Install AutoLB with Lucia Lite](user-guide.md#install-autolb), then clone
and install the Toy Model in the active environment:

```bash
git clone https://github.com/BSC-ES/autolb-toy-model.git
python -m pip install ./autolb-toy-model
autolb init ./toy-study --case toy-model
```

Set `toy_model.project_root` to the absolute path of the Toy Model checkout
and `toy_model.python` to the absolute path of the Python executable in that
environment. Then run:

```bash
autolb run --workspace ./toy-study --case toy-model
```

Find the CSV and report under `toy-study/out/state/`. To inspect the graph
without submitting jobs, append `--initialize` to the run command.

## Run with Slurm

Stage the same Toy Model checkout and Python dependencies on the execution
host. Use remote paths for `project_root` and `python`. Add the following to
the `toy_model` section:

```yaml
  remote_host: ssh-alias
  slurm:
    account: my-account
    qos: my-qos
    partition: my-partition
    wallclock_min: "5"
```

Use a new study directory. AutoLB submits each simulation via SSH as a
**one-node, one-task, one-CPU job**, irrespective of the virtual node count.
The host must be accessible via noninteractive SSH and support Slurm
accounting. Set `toy_model.output_remote` if the checkout is not writable.

## Configure components

The keys of `toy_model.curves` must match the two names in
`components.balanced`. Curve paths can be absolute or relative to
`project_root`; each CSV has `nproc,SYPD` columns in ascending rank order.
AutoLB writes a `distribution.json` per simulation with virtual node count,
rank totals, per-node groups and threads. The model validates and preserves
this report alongside the traces and synthetic provenance.
