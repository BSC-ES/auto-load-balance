"""Propose fixed-resource transfers from measured component timings, without fits."""
from collections import defaultdict
from math import isfinite, lcm
from pathlib import Path
from statistics import fmean

import yaml

from .function_fit import measured_objective, sample_key
from ..packing import PackingError, build_packing


def select_candidates(config, rows):
    """Probe proportional transfers between the fastest and slowest components."""
    names = config.components.balanced
    if len(names) < 2:
        raise ValueError('measured_transfer requires at least two balanced components')
    grouped = defaultdict(list)
    for row in rows:
        grouped[sample_key(row)[:3], row['component_name']].append(row)
    samples = defaultdict(dict)
    for (identity, name), chunks in grouped.items():
        samples[identity][name] = dict(chunks[0], chunk='1')
        for metric in ('sypd', 'chsy', 'exec_time'):
            if all(row.get(metric) not in (None, '') for row in chunks):
                samples[identity][name][metric] = fmean(float(row[metric]) for row in chunks)
    coupled = [sample['coupled'] for sample in samples.values()]
    objective = measured_objective(config, coupled, [row for sample in samples.values() for row in sample.values()])
    anchors = sorted(samples.values(), key=lambda sample: -objective[sample_key(sample['coupled'])])
    seen = {tuple(int(sample[name]['nproc']) for name in names) for sample in anchors}
    selected = []
    for sample in anchors:
        times = {name: float(sample[name].get('exec_time') or 0) for name in names}
        if any(not isfinite(value) or value <= 0 for value in times.values()):
            continue
        donor, *_, receiver = sorted(names, key=times.__getitem__)
        rank = {name: int(sample[name]['nproc']) for name in names}
        threads = {name: config.threads_for(name) for name in names}
        fast, slow = times[donor], times[receiver]
        give, take = (rank[name] * threads[name] for name in (donor, receiver))
        if slow <= fast:
            continue
        # First-order proportional split of the pair's measured work.
        transfer = give * take * (slow - fast) / (slow * take + fast * give)
        quantum = 2 * lcm(threads[donor], threads[receiver])
        source = sample['coupled']
        nodes = int(yaml.safe_load(Path(source['packing']).read_text())['nodes'])
        for factor in (1, .5, 1.5):
            cores = max(1, round(transfer * factor / quantum)) * quantum
            trial = {**rank, donor: rank[donor] - cores // threads[donor],
                     receiver: rank[receiver] + cores // threads[receiver]}
            key = tuple(trial[name] for name in names)
            if min(key) < 1 or key in seen:
                continue
            try:
                build_packing(config, nodes, trial)
            except PackingError:
                continue
            seen.add(key)
            selected.append({**trial, 'nodes': nodes, 'strategy': 'balance_transfer', 'balance_step': cores,
                             'refinement_source': {name: source[name] for name in ('phase', 'iteration', 'member')},
                             'predicted_score': None, 'predicted_balance_ratio': None, 'balance_target_met': None})
            if len(selected) == config.balancing.members:
                return selected
    raise ValueError('measured_transfer found too few novel feasible layouts; '
                     'check useful timings and packing, or start a study with fewer balancing members')
