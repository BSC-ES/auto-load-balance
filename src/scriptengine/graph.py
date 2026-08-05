from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any


COLORS = {
    "waiting": "#e5e7eb",
    "ready": "#bfdbfe",
    "submitting": "#fde68a",
    "queued": "#fde68a",
    "running": "#fbbf24",
    "completed": "#bbf7d0",
    "failed": "#fecaca",
    "cancelled": "#d1d5db",
}


def _label(job: dict[str, Any]) -> str:
    status = job.get("status", "waiting")
    return f"{job['id']}\\n{status}"


def render_graph(state: dict[str, Any], output_dir: Path) -> tuple[Path, Path | None]:
    output_dir.mkdir(parents=True, exist_ok=True)
    dot_path = output_dir / "workflow.dot"
    svg_path = output_dir / "workflow.svg"
    lines = ["digraph AutoLB {", "  rankdir=TB;", "  node [shape=box, style=filled, fontname=Helvetica];"]
    for job in state.get("jobs", {}).values():
        identifier = str(job["id"]).replace('"', '\\"')
        label = _label(job).replace('"', '\\"')
        color = COLORS.get(job.get("status", "waiting"), COLORS["waiting"])
        lines.append(f'  "{identifier}" [label="{label}", fillcolor="{color}"];')
    for job in state.get("jobs", {}).values():
        for dependency in job.get("dependencies", []):
            lines.append(f'  "{dependency}" -> "{job["id"]}";')
    lines.append("}")
    dot_path.write_text("\n".join(lines) + "\n", encoding="utf8")
    try:
        result = subprocess.run(
            ["dot", "-Tsvg", str(dot_path), "-o", str(svg_path)],
            text=True,
            capture_output=True,
            check=False,
        )
    except FileNotFoundError:
        return dot_path, None
    if result.returncode:
        return dot_path, None
    return dot_path, svg_path
