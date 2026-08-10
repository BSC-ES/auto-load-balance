from pathlib import Path

from src.cli.final_report_autosubmit import prediction_quality_entry, prediction_quality_footnote
from src.config.config_manager import ConfigManager

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ConfigManager.load_config(ROOT / "config" / "ecearth4-as4.yml")


def test_prediction_quality_note_explains_error_and_selection_status():
    note = prediction_quality_footnote([
        {
            "iteration": 1,
            "metrics": {"coupled": {"sypd": {"mean_absolute_percentage_error": 8.36}}},
            "selection": {"sypd_winner_match": True, "sypd_winner_status": "match"},
        },
    ])

    assert note == (
        "MAPE = mean absolute percentage error (lower is better); "
        "winner match means predicted and measured best SYPD agree; "
        "final selection uses measured results. I1: coupled SYPD 8.4% error (match)"
    )


def test_prediction_quality_entry_does_not_call_missing_winner_a_match():
    entry = prediction_quality_entry(
        {"iteration": 1, "candidates": []},
        {"summary": {"complete": True, "metrics": {}, "ranking": {}}},
        CONFIG,
    )

    assert entry["selection"]["sypd_winner_match"] is False
    assert entry["selection"]["sypd_winner_status"] == "unavailable"
    assert entry["selection"]["predicted_sypd_winner"] is None
    assert entry["selection"]["measured_sypd_winner"] is None
