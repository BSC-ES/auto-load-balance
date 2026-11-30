from pathlib import Path

import yaml

from src.balancers import pipeline
from src.config.config_manager import ConfigManager


ROOT = Path(__file__).resolve().parents[1]


def test_scriptengine_defaults_to_measured_transfer_with_fit_opt_out(tmp_path):
    path = ROOT / 'config/ecearth4-scriptengine.yml'
    assert ConfigManager.load_config(path, case='ece4-scriptengine').balancing.refinement == 'measured_transfer'
    assert ConfigManager.load_config(path, case='balancer').balancing.refinement == 'fit'
    data = yaml.safe_load(path.read_text())
    override = tmp_path / 'override.yml'
    for options in ({'refinement': 'fit'}, {'method': 'min_max'}):
        data['balancing'].update(options)
        override.write_text(yaml.safe_dump(data))
        assert ConfigManager.load_config(override, case='ece4-scriptengine').balancing.refinement == 'fit'


def test_first_round_fits_then_transfers_with_three_components(monkeypatch, tmp_path):
    config = ConfigManager.load_config(ROOT / 'config/ecearth4-scriptengine.yml', case='ece4-scriptengine')
    config.balancing.members = 3
    config.components.balanced = ['oifs', 'nemo', 'third']
    anchor = tmp_path / 'packing.yml'
    anchor.write_text(yaml.safe_dump({'nodes': 8}))
    rows = [dict(phase='balancing', iteration='1', member='1', chunk='1', packing=str(anchor),
                 component_name=name, nproc=str(ranks), exec_time=str(useful), sypd='10', chsy='1000')
            for name, ranks, useful in [('oifs', 100, 25), ('nemo', 200, 8), ('third', 100, 16), ('coupled', 400, 30)]]
    fitted = object()
    calls = []

    def fit(*args):
        calls.append(args)
        return fitted

    monkeypatch.setattr(pipeline, 'analyze_measurements', fit)
    assert pipeline.analyze_scriptengine_round(config, rows, 1) is fitted
    result = pipeline.analyze_scriptengine_round(config, rows, 2)
    assert len(calls) == 1
    assert not result.models
    assert len(result.candidates) == 3
    assert len({candidate['oifs'] for candidate in result.candidates}) == 3
    for candidate in result.candidates:
        assert candidate['nodes'] == 8 and candidate['third'] == 100
        assert candidate['oifs'] > 100 and candidate['nemo'] < 200
        assert 4 * candidate['oifs'] + candidate['nemo'] == 600
        assert candidate['predicted_score'] is None
