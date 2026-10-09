"""Dependency graphs rendered as deterministic SVG using only stock Python."""
from __future__ import annotations

from graphlib import TopologicalSorter
import json
from pathlib import Path
import tempfile
from typing import Any
import xml.etree.ElementTree as ET

STYLES = {
    # Semantic colours plus explicit text/symbols; colour is never the only cue.
    "waiting": ("#64748b", "#f1f5f9", "…", "Waiting"),
    "ready": ("#0f766e", "#ccfbf1", "◆", "Ready"),
    "submitting": ("#7c3aed", "#ede9fe", "↑", "Submitting"),
    "queued": ("#b45309", "#fef3c7", "◷", "Queued"),
    "running": ("#2563eb", "#dbeafe", "▶", "Running"),
    "completed": ("#15803d", "#dcfce7", "✓", "Succeeded"),
    "failed": ("#dc2626", "#fee2e2", "×", "Failed"),
    "cancelled": ("#475569", "#e2e8f0", "−", "Cancelled"),
}
COLORS = {status: style[0] for status, style in STYLES.items()}
SVG = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG)


def _element(parent, tag, text=None, **attributes):
    node = ET.SubElement(parent, f"{{{SVG}}}{tag}", {key.replace("_", "-"): str(value) for key, value in attributes.items()})
    node.text = text
    return node


def _job_type(job: dict[str, Any]) -> tuple[str, ...]:
    return {
        "preflight": ("MODEL", "CHECK"), "setup": ("SETUP",),
        "simulation": ("SIM",), "post_lucia": ("POST", "LUCIA"),
        "load_balance": ("LOAD", "BALANCE"), "final_report": ("FINAL", "REPORT"),
    }.get(job.get("kind"), ("JOB",))


def _label(job: dict[str, Any]) -> str:
    kind = job.get("kind")
    if kind == "preflight":
        return "Compiled model"
    if kind == "load_balance":
        return f"Round {job.get('iteration', '')}".strip()
    if kind == "final_report":
        return "Measured winner"
    if job.get("member") is not None:
        return f"S{job['member']}" if job.get("phase") == "scalability" else f"B{job.get('iteration', 1)}.{job['member']}"
    return str(job["id"]).replace("_", " ")


def _section(job: dict[str, Any]) -> str:
    if job.get("kind") == "preflight":
        return "PRE-FLIGHT"
    if job.get("phase") == "scalability":
        return "SCALABILITY"
    if job.get("kind") == "final_report":
        return "MEASURED RECOMMENDATION"
    if job.get("iteration"):
        return f"BALANCING · ROUND {job['iteration']}"
    return "WORKFLOW"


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
    pitch, radius = 200, 28
    width = max(880, max((len(layer) for layer in layers), default=1) * pitch + 80)
    positions, sections = {}, []
    cursor = 224
    for layer in layers:
        names = {_section(jobs[name]) for name in layer}
        section = next(iter(names)) if len(names) == 1 else "WORKFLOW"
        if not sections or section != sections[-1]["label"]:
            sections.append({"label": section, "top": cursor})
            center_y = cursor + 78
        else:
            center_y = cursor + 28
        for column, name in enumerate(layer):
            positions[name] = (width / 2 + (column - (len(layer) - 1) / 2) * pitch, center_y)
        cursor = center_y + 88
    height = cursor + 16
    root = ET.Element(f"{{{SVG}}}svg", {
        "viewBox": f"0 0 {width} {height}", "role": "img",
        "aria-labelledby": "graph-title graph-description",
        "font-family": "DejaVu Sans, Arial, sans-serif", "text-anchor": "middle",
    })
    _element(root, "title", "AutoLB workflow dependencies", id="graph-title")
    _element(root, "desc", "Circular jobs show their type, sample, resources and status. Phase headings group the workflow. Dependency arrows indicate execution order. Jobs show status text and colour; the legend also includes symbols.", id="graph-description")
    _element(root, "rect", x=0, y=0, width=width, height=height, fill="#ffffff")
    _element(root, "text", "AutoLB · workflow", x=width/2, y=32, fill="#0f172a", font_size=23, font_weight=700)
    _element(root, "text", state.get("workflow_id", ""), x=width/2, y=55, fill="#475569", font_size=12)
    counts = {status: sum(job.get("status", "waiting") == status for job in jobs.values()) for status in STYLES}
    active = sum(counts[status] for status in ("submitting", "queued", "running"))
    _element(root, "text", f"{len(jobs)} jobs · {counts['completed']}/{len(jobs)} succeeded · {active} active · {counts['failed']} failed",
             x=width/2, y=78, fill="#475569", font_size=13)
    legend = _element(root, "g", id="status-legend", text_anchor="start")
    _element(legend, "text", "JOB STATUS", x=48, y=119, fill="#334155", font_size=12, font_weight=700)
    for index, (status, (color, _, symbol, label)) in enumerate(STYLES.items()):
        x, y = 58 + (index % 4) * (width-96) / 4, 142 + (index // 4) * 35
        item = _element(legend, "g", data_legend_status=status)
        _element(item, "circle", cx=x, cy=y, r=10, fill=color)
        _element(item, "text", symbol, x=x, y=y+4, text_anchor="middle", font_size=12, font_weight=700, fill="#ffffff")
        _element(item, "text", f"{label} ({counts[status]})", x=x+18, y=y+5, font_size=14, fill="#334155")
    definitions = _element(root, "defs")
    marker = _element(definitions, "marker", id="arrow", viewBox="0 0 10 10", refX=9, refY=5,
                      markerWidth=6, markerHeight=6, orient="auto-start-reverse")
    _element(marker, "path", d="M 0 0 L 10 5 L 0 10 z", fill="#475569")
    edges = _element(root, "g", id="dependency-edges", fill="none", stroke="#475569", stroke_width=2.2, stroke_linejoin="round")
    for name, parents in dependencies.items():
        x2, y2 = positions[name]
        for parent in parents:
            x1, y1 = positions[parent]
            middle = max(y1 + 76, (y1 + y2) / 2)
            _element(edges, "path", d=f"M {x1} {y1+radius+2} V {middle} H {x2} V {y2-radius-5}",
                     marker_end="url(#arrow)", data_source=parent, data_target=name)
    for section in sections:
        _element(root, "rect", x=width/2-160, y=section["top"]+5, width=320, height=22, fill="#ffffff")
        _element(root, "text", section["label"], x=width/2, y=section["top"]+19,
                 font_size=11, font_weight=700, letter_spacing=1.5, fill="#475569")
    for index, name in enumerate(sorted(jobs)):
        job = jobs[name]
        x, y = positions[name]
        status = job.get("status", "waiting")
        color, tint, _, status_label = STYLES.get(status, STYLES["waiting"])
        if status not in STYLES:
            status_label = status
        # Mask connector stems behind captions without drawing job cards.
        _element(root, "rect", x=x-94, y=y+35, width=188, height=34, fill="#ffffff")
        detail = f"{name} · {' '.join(_job_type(job))} · {status}"
        if job.get("nodes"):
            detail += f" · {job['nodes']} nodes"
        if job.get("job_id"):
            detail += f" · Slurm {job['job_id']}"
        if status == "failed" and job.get("error"):
            detail += f"\n{job['error']}"
        group = _element(root, "g", id=f"job-{index}", data_job=name, data_status=status,
                         tabindex=0, aria_label=detail)
        _element(group, "title", detail)
        _element(group, "circle", cx=x, cy=y, r=radius, fill=tint, stroke=color, stroke_width=2.5, data_node="true")
        lines = _job_type(job)
        for line_index, line in enumerate(lines):
            text_y = y + 4 if len(lines) == 1 else y - 4 + line_index * 13
            if job.get("kind") == "simulation":
                text_y = y - 2
            _element(group, "text", line, x=x, y=text_y, font_size=14 if len(lines) == 1 else 10,
                     font_weight=700, fill="#0f172a")
        if job.get("kind") == "simulation":
            resource = f"{job['nodes']} nodes" if job.get("nodes") else "nodes TBD"
            _element(group, "text", resource, x=x, y=y+13, font_size=9, fill="#334155")
        label = _label(job)
        _element(group, "text", label if len(label) <= 24 else label[:23]+"…",
                 x=x, y=y+46, font_size=14, font_weight=600, fill="#0f172a")
        _element(group, "text", status_label, x=x, y=y+64, font_size=12, fill=color)
    if not jobs:
        _element(root, "text", "No jobs in this workflow", x=width/2, y=cursor+3, font_size=14, fill="#475569")
    lines = ["digraph AutoLB {", "  rankdir=TB;", "  node [shape=circle, style=filled, fontname=Arial];"]
    for name in sorted(jobs):
        job = jobs[name]
        status = job.get("status", "waiting")
        color, tint, _, status_label = STYLES.get(status, STYLES["waiting"])
        label = chr(10).join([" ".join(_job_type(job)), _label(job), status_label])
        lines.append(f"  {json.dumps(name)} [label={json.dumps(label)}, color={json.dumps(color)}, fillcolor={json.dumps(tint)}];")
        lines.extend(f"  {json.dumps(parent)} -> {json.dumps(name)};" for parent in dependencies[name])
    lines.append("}")
    output_dir.mkdir(parents=True, exist_ok=True)
    dot_path, svg_path = output_dir / "workflow.dot", output_dir / "workflow.svg"
    _atomic_text(dot_path, "\n".join(lines) + "\n")
    _atomic_text(svg_path, ET.tostring(root, encoding="unicode") + "\n")
    return dot_path, svg_path
