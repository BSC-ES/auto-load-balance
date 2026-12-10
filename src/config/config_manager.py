import hashlib
import json
import subprocess
import tempfile
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import yaml
from pydantic import ValidationError

from .defaults import CASE_DEFAULTS
from .models import WorkflowConfig
from ..core.exceptions import ConfigError
from .._version import __version__


class ConfigManager:
    """Resolve explicit inputs and optional overrides through one typed schema."""

    @staticmethod
    def load_config(config_path: str | Path, case: str | None = None) -> WorkflowConfig:
        config_path = Path(config_path)
        if not config_path.is_file():
            raise ConfigError(f"Configuration file not found: {config_path}")
        try:
            source = config_path.read_text(encoding="utf8")
            data = yaml.safe_load(source)
            if not isinstance(data, dict):
                raise ConfigError("Configuration root must be a mapping")
            config = WorkflowConfig.model_validate(data, context={"case": case})
            if case in {"ece4-as4", "ece4-scriptengine", "toy-model", "balancer"} and config.packing_rules is None:
                raise ConfigError(f"{case} requires packing_rules")
            if case == "ece3-as3":
                if config.packing_rules is not None or not config.fixed_processes:
                    raise ConfigError("ece3-as3 requires fixed_processes and must not define packing_rules")
            if case == "ece4-scriptengine" and config.scriptengine is None:
                raise ConfigError("ece4-scriptengine requires the scriptengine section")
            if case == "toy-model":
                import re

                toy = config.toy_model
                names = config.components.balanced
                if (toy is None or config.scriptengine is not None or len(names) != 2
                        or set(toy.curves) != set(names) or config.fixed_processes
                        or any(not re.fullmatch(r"[a-z][a-z0-9_]*", name)
                               or name in {"coupled", "idle", "nodes", "oifs", "nemo", "openifs", "oceanx", "atmifs", "rnfmap"}
                               for name in names)):
                    raise ConfigError("toy-model requires two generic components with matching curves and no auxiliary processes")
            config._source_text = source
            config._source_path = str(config_path.resolve())
            config._case = case
            return config
        except (OSError, UnicodeError, ValidationError, yaml.YAMLError) as exc:
            raise ConfigError(f"Invalid configuration {config_path}: {exc}") from exc

    @staticmethod
    def summary(config: WorkflowConfig, case: str | None = None) -> dict:
        result = {
            "case": case or config._case,
            "nodes": {"min": config.scalability.min_nodes, "max": config.scalability.max_nodes},
            "tts": config.balancing.tts,
            "ets": config.ets,
        }
        if result["case"] == "balancer":
            result["proposals"] = config.balancing.members
        else:
            result.update({
                "scalability_simulations": config.scalability.members,
                "balancing_simulations": config.balancing.members * config.balancing.iterations,
                "total_simulations": config.scalability.members + config.balancing.members * config.balancing.iterations,
            })
        return result

    @staticmethod
    def write_snapshot(config: WorkflowConfig, output: Path, name: str = "config.resolved.yml") -> Path:
        """Save resolved values and their origin, without rewriting the input."""
        values = config.model_dump(mode="json")
        raw = yaml.safe_load(config._source_text) if config._source_text is not None else {}
        origins = {}
        pending = [(values, raw, "")]
        while pending:
            resolved, supplied, prefix = pending.pop()
            for key, value in resolved.items():
                path = prefix + key
                present = isinstance(supplied, dict) and key in supplied
                explicit = supplied.get(key) if present else None
                if isinstance(value, dict) and value:
                    pending.append((value, explicit, path + "."))
                elif path == "balancing.ets" and explicit in (None, "auto"):
                    origins[path] = "derived from balancing.tts"
                elif present:
                    origins[path] = "user"
                elif path == "scalability.members":
                    origins[path] = "default capped by explicit node range"
                elif path in CASE_DEFAULTS.get(config._case, {}):
                    origins[path] = "mode default"
                else:
                    origins[path] = "default"
        code = Path(__file__).resolve().parents[2]
        revision, dirty = None, None
        try:
            result = subprocess.run(["git", "-C", str(code), "rev-parse", "HEAD"], text=True, capture_output=True, timeout=10) if (code / ".git").exists() and __package__.startswith("src.") else None
            if result is not None and result.returncode == 0:
                revision = result.stdout.strip()
                status = subprocess.run(["git", "-C", str(code), "status", "--porcelain"], text=True, capture_output=True, timeout=10)
                dirty = bool(status.stdout.strip()) if status.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            pass
        software = {"auto-lb-workflow": __version__, "lucia-lite": None}
        for distribution in software:
            try:
                software[distribution] = version(distribution)
            except PackageNotFoundError:
                pass
        provenance = {
            "version": 1, "case": config._case, "source": config._source_path,
            "source_sha256": hashlib.sha256(config._source_text.encode()).hexdigest() if config._source_text is not None else None,
            "resolved_sha256": hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest(),
            "code_revision": revision, "code_dirty": dirty, "software_versions": software,
            "origins": dict(sorted(origins.items())),
            "effective_component_nthreads": {name: config.threads_for(name) for name in config.components.all},
            "study": ConfigManager.summary(config),
        }
        output = Path(output)
        destinations = [(output / name, values), (output / "config.provenance.yml", provenance)]
        if any(str(path.resolve()) == config._source_path for path, _ in destinations):
            raise ConfigError("configuration snapshot must not replace its input")
        output.mkdir(parents=True, exist_ok=True)
        for path, payload in destinations:
            with tempfile.NamedTemporaryFile(mode="w", dir=output, encoding="utf8", delete=False) as stream:
                temporary = Path(stream.name)
                yaml.safe_dump(payload, stream, sort_keys=False)
            try:
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
        return output / name
