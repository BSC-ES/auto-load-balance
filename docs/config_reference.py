"""Expand configuration tables and check the published examples at build time."""
import json
from pathlib import Path

import yaml

from src.config.cases import CASE_SPECS
from src.config.config_manager import ConfigManager
from src.config.models import WorkflowConfig

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = WorkflowConfig.model_json_schema()


def fields(schema, prefix=""):
    for key, prop in schema["properties"].items():
        path = prefix + key
        spec = prop.get("anyOf", [prop])[0]
        if "$ref" in spec:
            yield from fields(SCHEMA["$defs"][spec["$ref"].split("/")[-1]], path + ".")
        else:
            yield path, prop, key in schema.get("required", [])


def type_label(prop):
    if "anyOf" in prop:
        return " or ".join(type_label(item) for item in prop["anyOf"] if item["type"] != "null")
    if "enum" in prop or "const" in prop:
        return ", ".join(f"`{value}`" for value in prop.get("enum", [prop.get("const")]))
    kind = prop["type"]
    if kind == "object":
        return "name → " + type_label(prop["additionalProperties"])
    if kind == "array":
        return "names (1+)" if prop.get("minItems") else "names"
    bounds = [("minimum", "≥"), ("exclusiveMinimum", ">"), ("maximum", "≤"), ("exclusiveMaximum", "<")]
    return kind + "".join(f" {op} {prop[key]}" for key, op in bounds if key in prop)


def examples():
    defaults = {}
    for case, spec in CASE_SPECS.items():
        path = ROOT / "config" / spec.config_name if spec.config_name else ROOT / "docs/quickstart-balancer.yml"
        ConfigManager.load_config(path, case=case)
        data = yaml.safe_load(path.read_text(encoding="utf8"))
        data.pop("balancing", None)
        data["scalability"].pop("members", None)
        if "scriptengine" in data:
            for key in ("output_local", "output_remote"):
                data["scriptengine"].pop(key, None)
        defaults[case] = WorkflowConfig.model_validate(data, context={"case": case})
    return defaults


def render(app, docname, source):
    if docname != "configuration":
        return
    models = examples()
    remaining = {path: (prop, required) for path, prop, required in fields(SCHEMA)}
    lines = []
    in_table = False
    for line in source[0].splitlines():
        if not line.startswith("@"):
            lines.append(line)
            in_table = False
            continue
        if not in_table:
            lines.extend(["| YAML key | Type / values | Default | Meaning |", "|---|---|---|---|"])
            in_table = True
        key, description = line[1:].split(" ", 1)
        if key.startswith("runner."):
            key = key.removeprefix("runner.")
            prop, required = remaining.pop("toy_model." + key)
            other, other_required = remaining.pop("scriptengine." + key)
            if (type_label(other), other.get("default"), other_required) != (type_label(prop), prop.get("default"), required):
                raise ValueError(f"Runner settings differ: {key}")
        else:
            prop, required = remaining.pop(key)
        default = prop.get("default", {} if prop.get("type") == "object" else [])
        if key.startswith("balancing.") and key != "balancing.refinement":
            for case, model in models.items():
                expected = 1 - model.balancing.tts if key == "balancing.ets" else default
                if getattr(model.balancing, key.split(".")[-1]) != expected:
                    raise ValueError(f"Check effective default for {case}: {key}")
        if key.startswith("scriptengine.output_"):
            default = getattr(models["ece4-scriptengine"].scriptengine, key.split(".")[-1])
        value = "Required" if required else ("—" if default is None else f"`{json.dumps(default)}`")
        if key == "balancing.refinement":
            value = "[By case](#balancing-methods)"
        anchor = key.replace(".", "-").replace("_", "-")
        lines.append(f'| <a id="{anchor}" href="#{anchor}"><code>{key}</code></a> | {type_label(prop)} | {value} | {description} |')
    if remaining:
        raise ValueError(f"Undocumented settings: {sorted(remaining)}")
    text = "\n".join(lines)
    for case, model in models.items():
        text = text.replace("{{" + case + "}}", model.balancing.refinement)
    model = models["toy-model"]
    initial = model.scalability.members
    members, rounds = model.balancing.members, model.balancing.iterations
    budget = f"{initial} + {members} × {rounds} = {initial + members * rounds}"
    source[0] = text.replace("{{budget}}", budget)


def export_schema(app, exception):
    if exception is None and app.builder.format == "html":
        path = Path(app.outdir) / "_static/autolb.schema.json"
        path.write_text(json.dumps(SCHEMA, indent=2) + "\n", encoding="utf8")
