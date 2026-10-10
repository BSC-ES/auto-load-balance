"""Shared performance diagnostics; plotting dependencies are loaded on demand."""
from __future__ import annotations
from pathlib import Path
import numpy as np
import yaml
from ..config.cases import CaseName
from ..metrics.edp import edp_value
from ..packing import build_packing
from ..balancers.function_fit import (
    amdahl, exponential, sample_key, measured_objective,
    predicted_component_sypd, component_cost, SampleKey,
)

def write_diagnostics(workflow: Path, rows: list[dict[str, str]], candidates: list[dict[str, int]], models, random_space, excluded, iteration: int, config, selected: SampleKey | None = None, output_index: int | None = None, show_candidates: bool = True, output_stem: str | None = None, footnote: str | None = None, case: CaseName = "ece4-as4", output_dir: Path | None = None, candidate_dir: Path | None = None) -> None:
    """Write fit curves, complete random-search Pareto space, and measured workflow scores."""
    output_dir = output_dir or workflow / "out"
    candidate_dir = candidate_dir or workflow / "out"
    output_dir.mkdir(parents=True, exist_ok=True)
    import matplotlib.pyplot as plt
    from matplotlib.gridspec import GridSpec
    from matplotlib.patches import FancyBboxPatch

    components = config.components.balanced
    winner_rows = {row["component_name"]: row for row in rows if selected is not None and sample_key(row) == selected and row["component_name"] in components}
    selected_coupled = next((row for row in rows if selected is not None and sample_key(row) == selected and row["component_name"] == "coupled"), None)
    observed_iterations = [int(row["iteration"]) for row in rows if row["phase"] == "balancing"]
    last_iteration = config.balancing.iterations if show_candidates else max([iteration, *observed_iterations], default=1)
    balancing_iterations = list(range(1, last_iteration + 1))
    if selected_coupled is not None and selected_coupled["phase"] == "balancing":
        selected_iteration = int(selected_coupled["iteration"])
        if selected_iteration not in balancing_iterations:
            balancing_iterations = [selected_iteration, *balancing_iterations]
    workflow_rows = 1 + len(balancing_iterations)
    fig = plt.figure(figsize=(15, 9.5 + workflow_rows * 1.85), constrained_layout=True)
    fig.suptitle(
        f"AutoLB Performance and Resource Dashboard\nSelection policy: TTS {config.balancing.tts:.0%} · ETS {config.ets:.0%} · EDP reporting only",
        fontsize=18,
        fontweight="bold",
    )
    fig.set_constrained_layout_pads(w_pad=.08, h_pad=.14, hspace=.10, wspace=.08)
    columns = 3 if show_candidates else 2
    grid = GridSpec(2 + workflow_rows, columns, figure=fig, height_ratios=[1, 1] + [.85] * workflow_rows)
    fit_axes = [[fig.add_subplot(grid[row, column]) for column in range(2)] for row in range(2)]
    pareto_axis = fig.add_subplot(grid[0, 2]) if show_candidates else None
    allocation_axis = fig.add_subplot(grid[1, 2]) if show_candidates else None
    workflow_axis = fig.add_subplot(grid[2:, :])
    predicted = []
    for column, component in enumerate(components):
        data = [row for row in rows if row["component_name"] == component]
        clean = [row for row in data if sample_key(row) not in excluded]
        outliers = [row for row in data if sample_key(row) in excluded]
        x = np.array([float(row["nproc"]) for row in clean])
        sypd, chsy = np.array([float(row["sypd"]) for row in clean]), np.array([float(row["chsy"]) for row in clean])
        candidate_limit = max((candidate[component] for candidate in candidates), default=0)
        curve_x = np.linspace(max(1, x.min() * .7), max(x.max() * 1.45, candidate_limit * 1.05), 250)
        for axis, values, fitted, title, ylabel, color in ((fit_axes[0][column], sypd, amdahl(curve_x, *models[component][0]) if models else None, "throughput", "SYPD", "#343a40"), (fit_axes[1][column], chsy, exponential(curve_x, *models[component][1]) if models else None, "core-hours", "CHSY", "#343a40")):
            axis.scatter(x, values, color="#111111", label="measured")
            if outliers: axis.scatter([float(row["nproc"]) for row in outliers], [float(row["sypd"] if ylabel == "SYPD" else row["chsy"]) for row in outliers], color="#c1121f", marker="x", s=85, linewidths=2.5, label="excluded outlier")
            if fitted is not None:
                axis.plot(curve_x, fitted, color=color, label="fit")
            if show_candidates and models:
                for index, candidate in enumerate(candidates):
                    value = amdahl(candidate[component], *models[component][0]) if ylabel == "SYPD" else exponential(candidate[component], *models[component][1])
                    axis.scatter(candidate[component], value, marker="x", s=60, color="#1f4e79", linewidths=1.8, label="candidate" if index == 0 else None)
            if component in winner_rows:
                winner = winner_rows[component]
                axis.scatter(float(winner["nproc"]), float(winner["sypd"] if ylabel == "SYPD" else winner["chsy"]), marker="*", s=190, color="#60a5fa", edgecolors="#1e3a8a", linewidths=1.4, zorder=5, label="final winner")
            axis.set(title=f"{component.upper()} {title}", xlabel="MPI ranks", ylabel=ylabel)
            axis.legend(frameon=True, facecolor="#f3f4f6", edgecolor="#d1d5db", framealpha=.9)
            axis.grid(alpha=.2)
    if show_candidates:
        for candidate in candidates if models else []:
            predicted.append((min(amdahl(candidate[name], *models[name][0]) for name in components), sum(exponential(candidate[name], *models[name][1]) for name in components)))
        cloud_x, cloud_y = [item[1] for item in random_space], [item[2] for item in random_space]
        pareto_axis.scatter(cloud_x, cloud_y, s=7, alpha=.12, color="#6c757d", label="random search")
        frontier, best_chsy = [], float("inf")
        for _, sypd, chsy in sorted(random_space, key=lambda item: item[1], reverse=True):
            if chsy < best_chsy:
                frontier.append((sypd, chsy)); best_chsy = chsy
        pareto_axis.plot(*zip(*frontier), color="#343a40", lw=2, label="Pareto frontier")
        for index, point in enumerate(predicted):
            pareto_axis.scatter(*point, marker="X", s=70, color="#1f4e79", label="validation candidate" if index == 0 else None)
            pareto_axis.annotate(f"C{index}", point, xytext=(4, -10), textcoords="offset points", va="top")
        pareto_axis.set(title="Random-search Pareto space", xlabel="predicted bottleneck SYPD ↑", ylabel="predicted CHSY ↓")
        if models:
            pareto_axis.legend(frameon=True, facecolor="#f3f4f6", edgecolor="#d1d5db", framealpha=.9)
        else:
            pareto_axis.set_title("MIN MAX: no performance predictions")
            pareto_axis.text(.5, .5, "Coupling-cost transfers require measurements", ha="center", transform=pareto_axis.transAxes)
        pareto_axis.grid(alpha=.2)
        labels = [f"B{iteration}.{i + 1}" for i in range(len(candidates))]
        bottom = np.zeros(len(candidates))
        colors = ("#2878b5", "#e6ab02", "#7570b3", "#66a61e")
        for index, component in enumerate(components):
            cores = np.array([candidate[component] * component_cost(config, component, case) for candidate in candidates])
            allocation_axis.bar(labels, cores, bottom=bottom, label=f"{component.upper()} cores", color=colors[index % len(colors)])
            bottom += cores
        allocation_axis.set(title="Candidate allocations", ylabel="cores"); allocation_axis.legend(frameon=True, facecolor="#f3f4f6", edgecolor="#d1d5db", framealpha=.9); allocation_axis.grid(alpha=.2)
    candidate_metadata = {}
    for candidate_path in candidate_dir.glob("candidates_*.yml"):
        data = yaml.safe_load(candidate_path.read_text(encoding="utf8")) or {}
        for candidate in data.get("candidates", []):
            if candidate.get("strategy") in {"local_refinement", "balance_transfer"} and not candidate.get("refinement_source"):
                earlier = [row for row in rows if row["component_name"] == "coupled" and row["phase"] == "balancing" and int(row["iteration"]) < int(data.get("iteration"))]
                if earlier:
                    scores = measured_objective(config, earlier, rows)
                    source = max(scores, key=scores.get)
                    candidate = {**candidate, "refinement_source": {"iteration": source[1], "member": source[2]}}
            candidate_metadata[(str(data.get("iteration")), str(candidate.get("member")))] = candidate
    coupled = {sample_key(row): row for row in rows if row["component_name"] == "coupled"}
    metrics = list(coupled.values())
    component_rows = {(sample_key(row), row["component_name"]): row for row in rows}
    measured_scores = measured_objective(config, metrics, rows)
    phase_rows = [("Scalability", "scalability", 1)] + [
        ("Seeded balancing" if index == 0 else f"Balancing {index}", "balancing", index)
        for index in balancing_iterations
    ]
    width = max([len(candidates), *[sum(row["phase"] == phase and int(row["iteration"]) == phase_iteration for row in coupled.values()) for _, phase, phase_iteration in phase_rows]])
    workflow_axis.set(xlim=(-.32, width + .42), ylim=(-.55, workflow_rows)); workflow_axis.axis("off")
    workflow_axis.set_title("Simulations workflow and measured performance", fontsize=12, fontweight="bold", pad=16)
    positions = {}
    lineage = []
    def job_box(x, y, title, geometry, state, metric_line, footer, color, edge="none", linewidth=2):
        box = FancyBboxPatch((x + .06, y + .06), .88, .84, boxstyle="round,pad=.03", facecolor=color, edgecolor=edge, linewidth=linewidth)
        workflow_axis.add_patch(box)
        workflow_axis.text(x + .5, y + .74, title, ha="center", va="center", fontsize=7.3, fontweight="bold")
        workflow_axis.text(x + .5, y + .54, geometry, ha="center", va="center", fontsize=6.4)
        workflow_axis.text(x + .5, y + .31, state, ha="center", va="center", fontsize=6.0, color="#000000", fontweight="bold")
        workflow_axis.text(x + .5, y + .23, metric_line, ha="center", va="center", fontsize=6.3)
        strategy, separator, score = footer.partition(" · score ")
        workflow_axis.text(x + .5, y + .15, strategy, ha="center", va="center", fontsize=6.2)
        workflow_axis.text(x + .5, y + .08, f"score {score}" if separator else footer, ha="center", va="center", fontsize=6.2, fontweight=("bold" if edge != "none" else "normal"))
    def measured_box(x, y, key, row, title, metadata):
        ranks = " · ".join(f"{component.upper()} {int(component_rows[(key, component)]['nproc'])}" for component in components)
        nodes = yaml.safe_load(Path(row["packing"]).read_text(encoding="utf8"))["nodes"]
        score = measured_scores[key]
        strategy = metadata.get("strategy", "scalability")
        source = metadata.get("refinement_source") if strategy in {"local_refinement", "balance_transfer"} else None
        provenance = "resource-conserving balance transfer" if strategy == "balance_transfer" else "local rank-transfer refinement" if strategy == "local_refinement" else strategy.replace("_", " ")
        if source: provenance += f" of {source['iteration']}_{source['member']}"
        flag = " · excluded fit outlier" if key in excluded else ""
        winner = key == selected
        label = " · WINNER" if winner else flag
        edp = edp_value(row)
        edp_text = f"EDP {edp:.2e}" if edp is not None else "EDP N/A"
        job_box(x, y, title, f"{ranks}\ntotal {int(row['nproc'])} MPI\n{nodes} nodes · {nodes * config.platform.cores_per_node} cores", "Measured", f"SYPD {float(row['sypd']):.2f} · CHSY {float(row['chsy']):.1f}\nCPL {float(row['cpl_cost']):.2f} · {edp_text}", f"{provenance} · score {score:.3f}{label}", plt.cm.RdYlGn(score), "#12355b" if winner else "#c1121f" if key in excluded else "none", 3.5 if winner or key in excluded else 2)
        return source
    for row_index, (label, phase, phase_iteration) in enumerate(phase_rows):
        y = workflow_rows - 1 - row_index
        measured = {int(row["member"]): (key, row) for key, row in coupled.items() if row["phase"] == phase and int(row["iteration"]) == phase_iteration}
        row_width = max(len(measured), len(candidates) if phase == "balancing" and show_candidates else 0)
        offset = (width - row_width) / 2
        for member in range(1, row_width + 1):
            x = offset + member - 1
            box_key = (phase, str(phase_iteration), str(member))
            positions[box_key] = (x, y)
            if member in measured:
                key, row = measured[member]
                metadata = candidate_metadata.get((str(phase_iteration), str(member)), {}) if phase == "balancing" else {"strategy": "scalability"}
                if row.get("source_workflow"):
                    metadata = {"strategy": "seeded historical measurement"}
                source = measured_box(x, y, key, row, f"SIM_{phase.upper()}_{phase_iteration}_{member}" if phase == "balancing" else f"SIM_SCALABILITY_{member}", metadata)
                if source and source != {"iteration": phase_iteration, "member": member}:
                    lineage.append((box_key, ("balancing", str(source["iteration"]), str(source["member"]))))
            elif phase == "balancing" and phase_iteration == iteration and member <= len(candidates):
                candidate = candidates[member - 1]
                ranks = {name: candidate[name] for name in config.components.balanced}
                if case == "ece3-as3":
                    total_ranks = sum(ranks.values()) + sum(config.fixed_processes.values())
                else:
                    packing = build_packing(config, candidate["nodes"], ranks)
                    total_ranks = sum(packing.ranks.values())
                predicted_rates = predicted_component_sypd(config, models, ranks) if models else {}
                predicted_sypd = min(predicted_rates.values()) if models else None
                predicted_chsy = sum(exponential(ranks[name], *models[name][1]) for name in ranks) if models else None
                strategy = candidate.get("strategy", "global_search").replace("_", " ")
                candidate_ranks_text = " · ".join(f"{component.upper()} {candidate[component]}" for component in components)
                job_box(x, y, f"SIM_BALANCING_{iteration}_{member}", f"{candidate_ranks_text}\ntotal {total_ranks} MPI\n{candidate['nodes']} nodes · {candidate['nodes'] * config.platform.cores_per_node} cores", "Predicted" if models else "Proposed; unmeasured", f"SYPD {predicted_sypd:.2f} · CHSY {predicted_chsy:.1f}" if models else "SYPD N/A · CHSY N/A", strategy, "#d9e7f5")
            elif phase == "balancing" and show_candidates:
                empty_ranks = " · ".join(f"{component.upper()} -" for component in components)
                job_box(x, y, f"SIM_BALANCING_{phase_iteration}_{member}", f"{empty_ranks}\ntotal - MPI\n- nodes · - cores", "Awaiting prediction" if models else "Awaiting proposal", "SYPD - · CHSY -", f"awaiting LOAD_BALANCE_{phase_iteration}", "#f3f4f6", "#d1d5db")
        workflow_axis.text(-.20, y + .45, label, rotation=90, va="center", fontsize=10, weight="bold")
    for target, source in lineage:
        if source in positions:
            tx, ty = positions[target]; sx, sy = positions[source]
            workflow_axis.annotate("", xy=(tx + .5, ty + .90), xytext=(sx + .5, sy + .04), arrowprops={"arrowstyle": "-|>", "connectionstyle": "arc3,rad=.18", "color": "#1d4ed8", "lw": 2.1, "linestyle": "--"}, zorder=8)
            workflow_axis.text((sx + tx) / 2 + .03, (sy + ty) / 2 + .47, "rank-transfer refinement", ha="center", va="center", fontsize=6.5, color="#1d4ed8", fontweight="bold", bbox={"boxstyle": "round,pad=.15", "facecolor": "white", "edgecolor": "none", "alpha": .9}, zorder=9)
    arrow_x = width + .16
    workflow_axis.annotate("", xy=(arrow_x, .12), xytext=(arrow_x, workflow_rows - .12), arrowprops={"arrowstyle": "->", "color": "#6c757d", "lw": 1.2, "alpha": .7})
    workflow_axis.text(arrow_x + .07, workflow_rows / 2, "Workflow direction", rotation=90, va="center", ha="left", fontsize=8, color="#6c757d")
    for axis in [*fit_axes[0], *fit_axes[1], *([pareto_axis, allocation_axis] if show_candidates else [])]: axis.spines[["top", "right"]].set_visible(False)
    if footnote:
        workflow_axis.text(width / 2, -.25, "Prediction quality (guidance only)", ha="center", va="center", fontsize=12, fontweight="bold", color="#1f2937")
        workflow_axis.text(width / 2, -.43, footnote, ha="center", va="center", fontsize=9, color="#4b5563")
    output_index = iteration if output_index is None else output_index
    output_stem = output_stem or f"diagnostics_{output_index}"
    fig.savefig(output_dir / f"{output_stem}.png", dpi=180)
    fig.savefig(output_dir / f"{output_stem}.svg")
    plt.close(fig)
