"""Shared performance diagnostics; plotting dependencies are loaded on demand."""
from __future__ import annotations
from pathlib import Path
from functools import partial
import numpy as np
import yaml
from ..config.cases import CaseName
from ..metrics.edp import edp_value
from ..packing import build_packing
from .report_layout import WINNER_COLOR, write_dashboard
from ..balancers.function_fit import (
    amdahl, sample_key, measured_objective,
    predict_performance, predicted_component_chsy, component_cost, SampleKey,
)

def write_diagnostics(workflow: Path, rows: list[dict[str, str]], candidates: list[dict[str, int]], models, random_space, excluded, iteration: int, config, selected: SampleKey | None = None, output_index: int | None = None, show_candidates: bool = True, output_stem: str | None = None, footnote: str | None = None, case: CaseName = "ece4-as4", output_dir: Path | None = None, candidate_dir: Path | None = None) -> None:
    """Write fit curves, complete random-search Pareto space, and measured workflow scores."""
    output_dir = output_dir or workflow / "out"
    candidate_dir = candidate_dir or workflow / "out"
    output_dir.mkdir(parents=True, exist_ok=True)
    import matplotlib.pyplot as plt

    components = config.components.balanced
    phase_styles = {
        "scalability": ("#24478f", "o", "Measured scalability"),
        "balancing": ("#438085", "D", "Measured balancing"),
    }
    winner_rows = {row["component_name"]: row for row in rows if selected is not None and sample_key(row) == selected and row["component_name"] in components}
    def draw_component(component, fig, grid):
        axes = [fig.add_subplot(grid[index]) for index in range(2)]
        data = [row for row in rows if row["component_name"] == component]
        clean = [row for row in data if sample_key(row) not in excluded]
        outliers = [row for row in data if sample_key(row) in excluded]
        clean_by_phase = {phase: [row for row in clean if row["phase"] == phase] for phase in phase_styles}
        candidate_limit = max((candidate.get(component, 0) for candidate in candidates), default=0)
        observed = [float(row["nproc"]) for row in data] or [1.0]
        curve_x = np.linspace(max(1, min(observed) * .7), max(max(observed) * 1.45, candidate_limit * 1.05), 250)
        parameters = models.get(component) if models else None
        for axis, fitted, title, ylabel in (
            (axes[0], amdahl(curve_x, *parameters[0]) if parameters else None, "throughput", "SYPD"),
            (axes[1], predicted_component_chsy(config, models, component, curve_x) if parameters else None, "core-hours", "CHSY"),
        ):
            for phase, (color, marker, label) in phase_styles.items():
                measured = clean_by_phase[phase]
                if measured:
                    axis.scatter([float(row["nproc"]) for row in measured],
                                 [float(row[ylabel.lower()]) for row in measured],
                                 color=color, marker=marker, label=label)
            if outliers: axis.scatter([float(row["nproc"]) for row in outliers], [float(row["sypd"] if ylabel == "SYPD" else row["chsy"]) for row in outliers], color="#c1121f", marker="x", s=85, linewidths=2.5, label="excluded outlier")
            if fitted is not None:
                axis.plot(curve_x, fitted, color=phase_styles["scalability"][0], label="Scalability fit")
            if show_candidates and parameters:
                for index, candidate in enumerate(candidates):
                    value = amdahl(candidate[component], *models[component][0]) if ylabel == "SYPD" else predicted_component_chsy(config, models, component, candidate[component])
                    axis.scatter(candidate[component], value, marker="x", s=60, color="#1f4e79", linewidths=1.8, label="candidate" if index == 0 else None)
            if component in winner_rows:
                winner = winner_rows[component]
                axis.scatter(float(winner["nproc"]), float(winner["sypd"] if ylabel == "SYPD" else winner["chsy"]), marker="*", s=190, color=WINNER_COLOR, edgecolors="none", zorder=5, label="final winner")
            axis.set(title=f"{component.upper()} {title}", xlabel="MPI ranks", ylabel=ylabel)
            if axis.get_legend_handles_labels()[1]:
                axis.legend(frameon=True, facecolor="#f3f4f6", edgecolor="#d1d5db", framealpha=.9)
            axis.grid(alpha=.2)
            axis.spines[["top", "right"]].set_visible(False)
    def draw_search(batch, first_member, fig, grid):
        pareto_axis, allocation_axis = [fig.add_subplot(grid[index]) for index in range(2)]
        predicted = []
        for candidate in batch if models else []:
            coupled_prediction = predict_performance(config, models, candidate)["coupled"]
            predicted.append((coupled_prediction["sypd"], coupled_prediction["chsy"]))
        cloud_x, cloud_y = [item[1] for item in random_space], [item[2] for item in random_space]
        pareto_axis.scatter(cloud_x, cloud_y, s=7, alpha=.12, color="#6c757d", label="random search")
        frontier, best_chsy = [], float("inf")
        for _, sypd, chsy in sorted(random_space, key=lambda item: item[1], reverse=True):
            if chsy < best_chsy:
                frontier.append((sypd, chsy)); best_chsy = chsy
        pareto_axis.plot(*zip(*frontier), color="#343a40", lw=2, label="Pareto frontier")
        for index, point in enumerate(predicted):
            pareto_axis.scatter(*point, marker="X", s=70, color="#1f4e79", label="validation candidate" if index == 0 else None)
            pareto_axis.annotate(f"C{first_member + index}", point, xytext=(4, -10), textcoords="offset points", va="top")
        pareto_axis.set(title="Random-search Pareto space", xlabel="predicted coupled SYPD ↑", ylabel="predicted CHSY ↓")
        if models:
            pareto_axis.legend(frameon=True, facecolor="#f3f4f6", edgecolor="#d1d5db", framealpha=.9)
        else:
            label = "Measured transfer" if any(item.get("strategy") == "balance_transfer" for item in batch) else "MIN MAX"
            pareto_axis.set_title(f"{label}: no performance predictions")
            pareto_axis.text(.5, .5, "Coupling-cost transfers require measurements", ha="center", transform=pareto_axis.transAxes)
        pareto_axis.grid(alpha=.2)
        labels = [f"B{iteration}.{first_member + i + 1}" for i in range(len(batch))]
        bottom = np.zeros(len(batch))
        colors = ("#2878b5", "#e6ab02", "#7570b3", "#66a61e")
        for index, component in enumerate(components):
            cores = np.array([candidate[component] * component_cost(config, component, case) for candidate in batch])
            allocation_axis.bar(labels, cores, bottom=bottom, label=f"{component.upper()} cores", color=colors[index % len(colors)])
            bottom += cores
        allocation_axis.set(title="Candidate allocations", ylabel="cores"); allocation_axis.legend(frameon=True, facecolor="#f3f4f6", edgecolor="#d1d5db", framealpha=.9); allocation_axis.grid(alpha=.2)
        allocation_axis.tick_params(axis="x", labelrotation=45 if len(labels) > 5 else 0)
        for axis in (pareto_axis, allocation_axis):
            axis.spines[["top", "right"]].set_visible(False)
    panels = [partial(draw_component, component) for component in components]
    if show_candidates:
        panels.extend(partial(draw_search, candidates[start:start + 6], start)
                      for start in range(0, max(1, len(candidates)), 6))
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
    observed_iterations = {int(row["iteration"]) for row in metrics if row["phase"] == "balancing"}
    balancing_iterations = sorted(observed_iterations | (set(range(1, config.balancing.iterations + 1)) if show_candidates else set()))
    scaling_iterations = sorted({int(row["iteration"]) for row in metrics if row["phase"] == "scalability"}) or [1]
    phase_rows = [("Scalability", "scalability", index) for index in scaling_iterations] + [
        ("Seeded balancing" if index == 0 else f"Balancing {index}", "balancing", index)
        for index in balancing_iterations
    ]
    stages = []
    for label, phase, phase_iteration in phase_rows:
        measured = {int(row["member"]): (key, row) for key, row in coupled.items()
                    if row["phase"] == phase and int(row["iteration"]) == phase_iteration}
        members = set(measured)
        if phase == "balancing" and show_candidates:
            members.update(range(1, max(config.balancing.members, len(candidates)) + 1))
        cards = []
        for member in sorted(members):
            title = f"SIM_BALANCING_{phase_iteration}_{member}" if phase == "balancing" else f"SIM_SCALABILITY_{member}"
            card = {"key": (phase, str(phase_iteration), str(member)), "title": title}
            if member in measured:
                key, row = measured[member]
                metadata = candidate_metadata.get((str(phase_iteration), str(member)), {}) if phase == "balancing" else {"strategy": "scalability"}
                if row.get("source_workflow"):
                    metadata = {"strategy": "seeded historical measurement"}
                ranks = " · ".join(f"{component.upper()} {int(component_rows[(key, component)]['nproc'])}" for component in components)
                nodes = yaml.safe_load(Path(row["packing"]).read_text(encoding="utf8"))["nodes"]
                score = measured_scores[key]
                strategy = metadata.get("strategy", "scalability")
                source = metadata.get("refinement_source") if strategy in {"local_refinement", "balance_transfer"} else None
                provenance = strategy.replace("_", " ")
                if source:
                    origin = f"S{source['member']}" if source.get("phase") == "scalability" else f"B{source['iteration']}.{source['member']}"
                    provenance = f"Refined from {origin}"
                winner = selected is not None and key[:3] == selected[:3]
                flag = "\nExcluded fit outlier" if key in excluded and not winner else ""
                edp = edp_value(row)
                edp_text = f"EDP {edp:.2e}" if edp is not None else "EDP N/A"
                card.update(
                    geometry=f"{ranks}\ntotal {int(row['nproc'])} MPI\n{nodes} nodes · {nodes * config.platform.cores_per_node} cores",
                    state="Measured",
                    metrics=f"SYPD {float(row['sypd']):.2f} · CHSY {float(row['chsy']):.1f}\nCPL {float(row['cpl_cost']):.2f} · {edp_text}",
                    footer=f"{provenance}\nscore {score:.3f}{flag}", color=plt.cm.RdYlGn(score),
                    winner=winner,
                    edge="#12355b" if winner else "#c1121f" if key in excluded else "none",
                    linewidth=3.5 if winner or key in excluded else 2)
            elif phase_iteration == iteration and member <= len(candidates):
                candidate = candidates[member - 1]
                ranks = {name: candidate[name] for name in components}
                if case == "ece3-as3":
                    total_ranks = sum(ranks.values()) + sum(config.fixed_processes.values())
                else:
                    packing = build_packing(config, candidate["nodes"], ranks)
                    total_ranks = sum(packing.ranks.values())
                prediction = predict_performance(config, models, ranks)["coupled"] if models else {}
                ranks_text = " · ".join(f"{component.upper()} {candidate[component]}" for component in components)
                card.update(
                    geometry=f"{ranks_text}\ntotal {total_ranks} MPI\n{candidate['nodes']} nodes · {candidate['nodes'] * config.platform.cores_per_node} cores",
                    state="Predicted" if models else "Proposed; unmeasured",
                    metrics=f"SYPD {prediction['sypd']:.2f} · CHSY {prediction['chsy']:.1f}" if models else "SYPD N/A · CHSY N/A",
                    footer=candidate.get("strategy", "global_search").replace("_", " "), color="#d9e7f5")
            else:
                ranks_text = " · ".join(f"{component.upper()} -" for component in components)
                card.update(
                    geometry=f"{ranks_text}\ntotal - MPI\n- nodes · - cores",
                    state="Awaiting prediction" if models else "Awaiting proposal",
                    metrics="SYPD - · CHSY -", footer=f"awaiting LOAD_BALANCE_{phase_iteration}",
                    color="#f3f4f6", edge="#d1d5db")
            cards.append(card)
        stages.append((label, cards))
    output_index = iteration if output_index is None else output_index
    output_stem = output_stem or f"diagnostics_{output_index}"
    write_dashboard(
        output_dir, output_stem,
        "AutoLB Performance and Resource Dashboard"
        + (" — TOY MODEL (SYNTHETIC RESULTS)" if any(row.get("measurement_source") == "synthetic" for row in rows) else "")
        + f"\nSelection policy: TTS {config.balancing.tts:.0%} · ETS {config.ets:.0%} · EDP reporting only",
        panels, stages, footnote)
