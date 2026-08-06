from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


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


class OifsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    omp_num_threads: int = Field(gt=0)


class Configuration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    oifs: OifsConfig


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
    model_config = ConfigDict(extra="forbid")

    members: int = Field(gt=0)
    min_nodes: int = Field(gt=0)
    max_nodes: int = Field(gt=0)

    @model_validator(mode="after")
    def validate_range(self) -> "ScalabilityConfig":
        if self.min_nodes > self.max_nodes:
            raise ValueError("scalability.min_nodes must not exceed scalability.max_nodes")
        if self.members > self.max_nodes - self.min_nodes + 1:
            raise ValueError("scalability.members requires distinct node counts within the configured range")
        return self


class BalancingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    members: int = Field(gt=0)
    iterations: int = Field(gt=0)
    method: str = Field(min_length=1)
    tts: float = Field(ge=0, le=1)
    ets: float | Literal["auto"] = "auto"
    optimizer_samples: int = Field(gt=0)
    optimizer_random_seed: int
    extrapolation_margin: float = Field(default=.25, ge=0, le=.5)
    rank_exploration: Literal["observed", "physical"] = "physical"
    fast_component_sypd_ratio: float = Field(default=1.1, ge=1)
    local_refinement_steps: int = Field(default=5, gt=0)
    # Component balance remains a diagnostic; TTS/ETS is the default selector.
    balance_weight: float = Field(default=.0, ge=0, le=1)
    balance_target_sypd_ratio: float = Field(default=.9, gt=0, le=1)

    @model_validator(mode="after")
    def derive_ets(self) -> "BalancingConfig":
        derived = 1 - self.tts
        if self.ets == "auto":
            self.ets = derived
        elif abs(self.ets - derived) > 1e-12:
            raise ValueError("balancing.ets must equal 1 - balancing.tts or be auto")
        return self


class EnvironmentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    modules: str = Field(min_length=1)


class DevelopmentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    toy_model: bool = False


class SlurmExecutionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account: str = Field(min_length=1)
    qos: str = Field(min_length=1)
    wallclock: str = Field(min_length=1)


class ScriptEngineConfig(BaseModel):
    """Remote execution contract for the direct ScriptEngine adapter."""
    model_config = ConfigDict(extra="forbid")

    remote_host: str = Field(min_length=1)
    remote_user: str | None = None
    project_root: str = Field(min_length=1)
    platform_file: str = Field(min_length=1)
    conda_prefix: str = Field(min_length=1)
    experiment_config: str = Field(min_length=1)
    runtime_dir: str = Field(default="scripts/runtime", min_length=1)
    output_root: str = Field(default=".out", min_length=1)
    remote_work_root: str = Field(default=".out/autolb", min_length=1)
    run_root: str = Field(default=".out/19900101/fc00/runtime", min_length=1)
    start_date: str = Field(default="19900101", pattern=r"^\d{8}$")
    member: str = Field(default="fc00", min_length=1)
    expected_chunks: int = Field(default=1, gt=0)
    max_parallel_simulations: int = Field(default=1, gt=0)
    poll_interval_seconds: float = Field(default=30.0, gt=0)
    submission_timeout_seconds: float = Field(default=300.0, gt=0)
    run_timeout_seconds: float = Field(default=86400.0, gt=0)
    executables: dict[str, str] = Field(min_length=1)
    lucia_script: str = Field(default="deps/lucia-lite/lucia_lite_v2.py", min_length=1)
    lucia_average: list[int] = Field(default_factory=lambda: [30, 30, 128], min_length=3, max_length=3)
    slurm: SlurmExecutionConfig

    @model_validator(mode="after")
    def validate_runtime_contract(self) -> "ScriptEngineConfig":
        required = {"oifs", "nemo", "xios", "rnfm"}
        missing = required - set(self.executables)
        if missing:
            raise ValueError(f"scriptengine.executables missing: {sorted(missing)}")
        if any(value < 0 for value in self.lucia_average):
            raise ValueError("scriptengine.lucia_average values must be non-negative")
        return self


class WorkflowConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    components: ComponentsConfig
    configuration: Configuration | None = None
    platform: PlatformConfig
    packing_rules: PackingRules | None = None
    scalability: ScalabilityConfig
    balancing: BalancingConfig
    fixed_processes: dict[str, int] = Field(default_factory=dict)
    env: EnvironmentConfig
    scriptengine: ScriptEngineConfig | None = None
    dev: DevelopmentConfig = Field(default_factory=DevelopmentConfig)

    @model_validator(mode="after")
    def validate_packing_components(self) -> "WorkflowConfig":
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

    @property
    def ets(self) -> float:
        return float(self.balancing.ets)

# Compatibility aliases for callers that only import these historical names.
# Autosubmit integration must use WorkflowConfig through ConfigManager.
Config = WorkflowConfig
ToyModelConfig = DevelopmentConfig
