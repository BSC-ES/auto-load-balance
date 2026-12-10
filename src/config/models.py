from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, ValidationInfo, model_validator

from .defaults import BALANCING_ITERATIONS, BALANCING_MEMBERS, ENV_MODULES, SCALABILITY_MEMBERS, case_default


class ComponentsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    balanced: list[str] = Field(min_length=1)
    unbalanced: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_partition(self) -> "ComponentsConfig":
        duplicate = set(self.balanced).intersection(self.unbalanced)
        if duplicate:
            raise ValueError(f"components cannot be both balanced and unbalanced: {sorted(duplicate)}")
        names = self.balanced + self.unbalanced
        if len(names) != len(set(names)):
            raise ValueError("component names must be unique")
        return self

    @property
    def all(self) -> list[str]:
        return self.balanced + self.unbalanced



class PlatformConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cores_per_node: int = Field(gt=0)


class PackingRules(BaseModel):
    model_config = ConfigDict(extra="forbid")

    layout: Literal["heterogeneous", "homogeneous"]
    per_node: dict[str, int] = Field(default_factory=dict)
    once: dict[str, int] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_counts(self) -> "PackingRules":
        for scope, values in (("per_node", self.per_node), ("once", self.once)):
            for component, count in values.items():
                if count < 0:
                    raise ValueError(f"packing_rules.{scope}.{component} must be non-negative")
        if "idle" in self.once:
            raise ValueError("reserved idle cores must be declared in packing_rules.per_node")
        return self


class ScalabilityConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_default=True)

    members: int = Field(default=SCALABILITY_MEMBERS, gt=0)
    min_nodes: int = Field(gt=0)
    max_nodes: int = Field(gt=0)

    @model_validator(mode="after")
    def validate_range(self, info: ValidationInfo) -> "ScalabilityConfig":
        if self.min_nodes > self.max_nodes:
            raise ValueError("scalability.min_nodes must not exceed scalability.max_nodes")
        if "members" not in self.model_fields_set:
            case = (info.context or {}).get("case")
            self.members = min(SCALABILITY_MEMBERS, self.max_nodes - self.min_nodes + 1)
            if case in {"ece3-as3", "ece4-as4", "ece4-scriptengine", "toy-model"} and self.members < 3:
                raise ValueError("default scalability study needs at least three node counts; widen min_nodes/max_nodes or explicitly override members")
        if self.members > self.max_nodes - self.min_nodes + 1:
            raise ValueError("scalability.members requires distinct node counts within the configured range")
        return self


class BalancingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_default=True)

    members: int = Field(default=BALANCING_MEMBERS, gt=0)
    iterations: int = Field(default=BALANCING_ITERATIONS, gt=0)
    method: Literal["function_fit", "min_max"] = "function_fit"
    prediction_model: Literal["coupling_aware", "ideal_bottleneck"] = "coupling_aware"
    refinement: Literal["fit", "measured_transfer"] = "fit"
    tts: float = Field(default=.5, ge=0, le=1)
    ets: float | Literal["auto"] = "auto"
    optimizer_samples: int = Field(default=15000, gt=0)
    optimizer_random_seed: int = 42
    minimum_candidate_rank_distance: float = Field(default=.05, ge=0, le=1)
    # Component balance remains a diagnostic; TTS/ETS is the default selector.
    balance_weight: float = Field(default=.0, ge=0, le=1)
    balance_target_sypd_ratio: float = Field(default=.9, gt=0, le=1)

    @model_validator(mode="after")
    def derive_ets(self) -> "BalancingConfig":
        if self.refinement == "measured_transfer" and self.method != "function_fit":
            raise ValueError("measured_transfer requires function_fit for the first round")
        derived = 1 - self.tts
        if self.ets == "auto":
            self.ets = derived
        elif abs(self.ets - derived) > 1e-12:
            raise ValueError("balancing.ets must equal 1 - balancing.tts or be auto")
        return self


class EnvironmentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    modules: str = ENV_MODULES


class SlurmExecutionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account: str = Field(min_length=1)
    qos: str = Field(min_length=1)
    partition: str | None = None
    wallclock_min: str = Field(pattern=r"^\d+$")
    export: str | None = None
    exclusive: bool = False


class ScriptEngineConfig(BaseModel):
    """Stable user-facing contract for the direct ScriptEngine adapter."""
    model_config = ConfigDict(extra="forbid")

    remote_host: str | None = Field(default=None, min_length=1)
    remote_user: str | None = None
    ssh_known_hosts_file: str | None = None
    conda_prefix: str = Field(min_length=1)
    project_root: str = Field(min_length=1)
    platform_file: str = Field(min_length=1)
    experiment_config: str = Field(min_length=1)
    output_local: str = Field(default="out", min_length=1)
    output_remote: str = Field(default=".out/autolb", min_length=1)
    runtime_dir: str = Field(default="scripts/runtime", min_length=1)
    slurm: SlurmExecutionConfig | None = None

    @model_validator(mode="after")
    def validate_execution(self):
        from pathlib import Path

        if self.remote_host:
            if self.slurm is None:
                raise ValueError("remote ScriptEngine requires slurm settings")
        elif self.slurm or self.remote_user or self.ssh_known_hosts_file:
            raise ValueError("local ScriptEngine does not use SSH or Slurm settings; set remote_host for remote execution")
        elif not all(Path(path).is_absolute() for path in (self.project_root, self.conda_prefix)):
            raise ValueError("local ScriptEngine requires absolute project_root and conda_prefix")
        return self


class ToyModelConfig(BaseModel):
    """Executable and curve inputs for the standalone synthetic model."""
    model_config = ConfigDict(extra="forbid")

    project_root: str
    python: str
    curves: dict[str, str]
    output_local: str = "out"
    output_remote: str = ".out/autolb"
    remote_host: str | None = None
    remote_user: str | None = None
    ssh_known_hosts_file: str | None = None
    slurm: SlurmExecutionConfig | None = None

    @model_validator(mode="after")
    def validate_execution(self):
        from pathlib import Path

        if not all(Path(path).is_absolute() for path in (self.project_root, self.python)):
            raise ValueError("toy_model requires absolute project_root and python")
        if bool(self.remote_host) != bool(self.slurm):
            raise ValueError("toy_model remote_host and slurm must be set together")
        if not self.remote_host and (self.remote_user or self.ssh_known_hosts_file):
            raise ValueError("local toy_model does not use SSH settings")
        return self


class WorkflowConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    components: ComponentsConfig
    platform: PlatformConfig
    packing_rules: PackingRules | None = None
    scalability: ScalabilityConfig
    balancing: BalancingConfig = Field(default_factory=BalancingConfig)
    component_nthreads: dict[str, int] = Field(default_factory=dict)
    fixed_processes: dict[str, int] = Field(default_factory=dict)
    env: EnvironmentConfig = Field(default_factory=EnvironmentConfig)
    scriptengine: ScriptEngineConfig | None = None
    toy_model: ToyModelConfig | None = None
    _source_text: str | None = PrivateAttr(default=None)
    _source_path: str | None = PrivateAttr(default=None)
    _case: str | None = PrivateAttr(default=None)

    @model_validator(mode="before")
    @classmethod
    def apply_case_defaults(cls, data, info: ValidationInfo):
        if not isinstance(data, dict):
            return data
        case = (info.context or {}).get("case")
        data = dict(data)
        if data.get("dev") in ({}, {"toy_model": False}, {"toy_model": True}):
            data.pop("dev")
        balancing = data.get("balancing", {})
        if isinstance(balancing, dict):
            balancing = dict(balancing)
            balancing.pop("local_refinement_steps", None)
            if case in {"ece4-scriptengine", "toy-model"} and balancing.get("method", "function_fit") == "function_fit":
                balancing.setdefault("refinement", "measured_transfer")
            data["balancing"] = balancing
        contract = data.get("scriptengine")
        if isinstance(contract, dict):
            data["scriptengine"] = {
                "output_local": case_default(case, "scriptengine.output_local", ScriptEngineConfig.model_fields["output_local"].default),
                "output_remote": case_default(case, "scriptengine.output_remote", ScriptEngineConfig.model_fields["output_remote"].default),
                **contract,
            }
        return data

    @model_validator(mode="after")
    def validate_packing_components(self) -> "WorkflowConfig":
        if self.balancing.method == "min_max" and len(self.components.balanced) != 2:
            raise ValueError("min_max requires exactly two balanced components")
        if any(not name.strip() for name in self.component_nthreads):
            raise ValueError("component_nthreads names must be non-empty")
        if any(value <= 0 for value in self.component_nthreads.values()):
            raise ValueError("component_nthreads values must be positive")
        unknown_threads = set(self.component_nthreads) - set(self.components.all)
        if unknown_threads:
            raise ValueError(
                f"component_nthreads reference undeclared components: {sorted(unknown_threads)}"
            )
        if any(value < 0 for value in self.fixed_processes.values()):
            raise ValueError("fixed_processes must be non-negative")
        fixed_names = set(self.fixed_processes)
        unknown_fixed = fixed_names - set(self.components.all)
        if unknown_fixed:
            raise ValueError(f"fixed_processes reference undeclared components: {sorted(unknown_fixed)}")
        balanced_fixed = fixed_names & set(self.components.balanced)
        if balanced_fixed:
            raise ValueError(f"balanced components cannot be fixed processes: {sorted(balanced_fixed)}")
        if self.packing_rules is None:
            return self
        allowed = set(self.components.all) | {"idle", "oasis"}
        declared = set(self.packing_rules.per_node) | set(self.packing_rules.once)
        unknown = declared - allowed
        if unknown:
            raise ValueError(f"packing rules reference undeclared components: {sorted(unknown)}")
        mutable = set(self.components.balanced)
        fixed = declared & mutable
        if fixed:
            raise ValueError(f"balanced components cannot have fixed packing rules: {sorted(fixed)}")
        return self

    def threads_for(self, component: str) -> int:
        """Return the configured OpenMP threads for an AutoLB component."""
        return self.component_nthreads.get(component, 1)

    @property
    def ets(self) -> float:
        return float(self.balancing.ets)
