from src.metrics.prediction_validation import validate_predictions


def test_prediction_validation_retains_component_and_coupled_metrics():
    candidates = [{
        "iteration": 1,
        "member": 1,
        "nodes": 4,
        "ranks": {"oifs": 10, "nemo": 20},
        "packing": "packing.yml",
        "predictions": {
            "oifs": {"sypd": 10.0, "chsy": 100.0, "cpl_cost": None},
            "nemo": {"sypd": 20.0, "chsy": 200.0, "cpl_cost": None},
            "coupled": {"sypd": 9.0, "chsy": 300.0, "cpl_cost": 4.0},
        },
    }]
    rows = [
        {"phase": "balancing", "iteration": "1", "member": "1", "component_name": "oifs", "sypd": "12", "chsy": "110", "cpl_cost": "1"},
        {"phase": "balancing", "iteration": "1", "member": "1", "component_name": "nemo", "sypd": "18", "chsy": "190", "cpl_cost": "2"},
        {"phase": "balancing", "iteration": "1", "member": "1", "component_name": "coupled", "sypd": "8", "chsy": "330", "cpl_cost": "5"},
    ]

    result = validate_predictions(candidates, rows)
    coupled = result["candidates"][0]["components"]["coupled"]["metrics"]
    assert coupled["sypd"]["absolute_error"] == -1.0
    assert coupled["chsy"]["relative_error_percent"] == 10.0
    assert coupled["cpl_cost"]["absolute_error"] == 1.0
    assert result["candidates"][0]["components"]["oifs"]["metrics"]["cpl_cost"]["predicted"] is None
    assert result["candidates"][0]["nodes"] == 4
    assert result["summary"]["complete"]
