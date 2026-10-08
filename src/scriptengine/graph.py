"""Dependency graphs rendered as deterministic SVG using only stock Python."""
from __future__ import annotations

from graphlib import TopologicalSorter
import json
from pathlib import Path
import tempfile
from typing import Any
import xml.etree.ElementTree as ET

COLORS = {
    "waiting": "#94a3b8", "ready": "#60a5fa", "submitting": "#f59e0b",
    "queued": "#f59e0b", "running": "#2563eb", "completed": "#16a34a",
    "failed": "#dc2626", "cancelled": "#64748b",
}
SVG = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG)


def _element(parent, tag, text=None, **attributes):
    node = ET.SubElement(parent, f"{{{SVG}}}{tag}", {key.replace("_", "-"): str(value) for key, value in attributes.items()})
    node.text = text
    return node


def _label(job: dict[str, Any]) -> str:
    kind = job.get("kind")
    if kind == "preflight":
        return "Check model"
    if kind == "load_balance":
        return f"Propose round {job.get('iteration', '')}".strip()
    if kind == "final_report":
        return "Recommend"
    if job.get("member") is not None:
        sample = f"S{job['member']}" if job.get("phase") == "scalability" else f"B{job.get('iteration', 1)}.{job['member']}"
        return f"Measure {sample}" if kind == "post_lucia" else sample
    return str(job["id"]).replace("_", " ")


def _atomic_text(path: Path, content: str) -> None:
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(content)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def render_graph(state: dict[str, Any], output_dir: Path) -> tuple[Path, Path]:
    jobs = state.get("jobs", {})
    dependencies = {key: tuple(sorted(jobs[key].get("dependencies", ()))) for key in sorted(jobs)}
    unknown = {name for values in dependencies.values() for name in values} - set(jobs)
    if unknown:
        raise ValueError(f"unknown graph dependencies: {sorted(unknown)}")
    sorter = TopologicalSorter(dependencies)
    sorter.prepare()
    layers = []
    while sorter.is_active():
        layer = sorted(sorter.get_ready(), key=lambda name: (jobs[name].get("iteration", 0), jobs[name].get("member", 0), name))
        layers.append(layer)
        sorter.done(*layer)
    card_w, card_h, gap, step = 160, 70, 24, 112
    width = max(680, max((len(layer) for layer in layers), default=1) * (card_w + gap) + 56)
    height = 120 + max(1, len(layers)) * step
    root = ET.Element(f"{{{SVG}}}svg", {"viewBox": f"0 0 {width} {height}", "role": "img", "aria-labelledby": "graph-title graph-description"})
    _element(root, "title", "AutoLB workflow dependencies", id="graph-title")
    _element(root, "desc", "Dependency arrows connect model checks, simulations, measurement, proposals and the measured recommendation. Status is shown as text and colour.", id="graph-description")
    _element(root, "rect", x=0, y=0, width=width, height=height, fill="#ffffff")
    _element(root, "text", "AutoLB · workflow", x=28, y=31, fill="#0f172a", font_family="sans-serif", font_size=19, font_weight=600)
    _element(root, "text", state.get("workflow_id", ""), x=28, y=49, fill="#64748b", font_family="sans-serif", font_size=11)
    definitions = _element(root, "defs")
    marker = _element(definitions, "marker", id="arrow", viewBox="0 0 10 10", refX=9, refY=5, markerWidth=5, markerHeight=5, orient="auto-start-reverse")
    _element(marker, "path", d="M 0 0 L 10 5 L 0 10 z", fill="#94a3b8")
    positions = {}
    for level, layer in enumerate(layers):
        start = (width - (len(layer) * (card_w + gap) - gap)) / 2
        for column, name in enumerate(layer):
            positions[name] = (start + column * (card_w + gap), 72 + level * step)
    edges = _element(root, "g", fill="none", stroke="#cbd5e1", stroke_width=1.4, stroke_linejoin="round")
    for name, parents in dependencies.items():
        x2, y2 = positions[name]
        for parent in parents:
            x1, y1 = positions[parent]
            x1, y1, x2c = x1 + card_w / 2, y1 + card_h, x2 + card_w / 2
            middle = (y1 + y2) / 2
            _element(edges, "path", d=f"M {x1} {y1} V {middle} H {x2c} V {y2}", marker_end="url(#arrow)", data_source=parent, data_target=name)
    for index, name in enumerate(sorted(jobs)):
        job = jobs[name]
        x, y = positions[name]
        status = job.get("status", "waiting")
        color = COLORS.get(status, COLORS["waiting"])
        group = _element(root, "g", id=f"job-{index}", data_job=name, data_status=status)
        detail = f"{name} · {status}"
        if job.get("job_id"):
            detail += f" · Slurm {job['job_id']}"
        if status == "failed" and job.get("error"):
            detail += f"\n{job['error']}"
        _element(group, "title", detail)
        _element(group, "rect", x=x, y=y, width=card_w, height=card_h, rx=8, fill="#f8fafc", stroke="#e2e8f0")
        _element(group, "rect", x=x+1, y=y+9, width=3, height=card_h-18, rx=1, fill=color)
        label = _label(job)
        _element(group, "text", label, x=x+13, y=y+25, font_family="sans-serif", font_size=12, font_weight=600, fill="#0f172a")
        subtitle = f"{job['nodes']} nodes · {status}" if job.get("nodes") else status
        _element(group, "text", subtitle, x=x+13, y=y+47, font_family="sans-serif", font_size=11, fill=color)
    for index, (label, color) in enumerate((("Pending", "#94a3b8"), ("Queued", "#f59e0b"), ("Running", "#2563eb"), ("Done", "#16a34a"), ("Failed", "#dc2626"))):
        x = 28 + index * 112
        _element(root, "circle", cx=x, cy=height-25, r=3, fill=color)
        _element(root, "text", label, x=x+9, y=height-21, font_family="sans-serif", font_size=11, fill="#64748b")
    lines = ["digraph AutoLB {", "  rankdir=TB;"]
    for name in sorted(jobs):
        job = jobs[name]
        lines.append(f"  {json.dumps(name)} [label={json.dumps(_label(job) + chr(10) + job.get('status', 'waiting'))}];")
        lines.extend(f"  {json.dumps(parent)} -> {json.dumps(name)};" for parent in dependencies[name])
    lines.append("}")
    output_dir.mkdir(parents=True, exist_ok=True)
    dot_path, svg_path = output_dir / "workflow.dot", output_dir / "workflow.svg"
    _atomic_text(dot_path, "\n".join(lines) + "\n")
    _atomic_text(svg_path, ET.tostring(root, encoding="unicode") + "\n")
    return dot_path, svg_path
