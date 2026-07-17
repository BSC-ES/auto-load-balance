from pathlib import Path
import shutil

import yaml

from scripts.generate_autosubmit_workflow import generate

ROOT = Path(__file__).resolve().parents[2]


def test_generator_writes_static_graph_and_scalability_packings(tmp_path):
    output, manifest = generate(ROOT, ROOT / "auto_lb_workflow" / "config.yml", tmp_path)
    jobs = yaml.safe_load(output.read_text())["JOBS"]
    assert jobs["SIM_SCALABILITY_0"]["PROCESSORS"] == 4 * 112
    assert jobs["SIM_SCALABILITY_4"]["PROCESSORS"] == 20 * 112
    assert jobs["SIM_BALANCING_0_0"]["PROCESSORS"] == 20 * 112
    assert jobs["SIM_BALANCING_0_0"]["DEPENDENCIES"] == "LOAD_BALANCE_0"
    assert jobs["FINAL_REPORT"]["DEPENDENCIES"] == "POST_LUCIA_BALANCING_1_0 POST_LUCIA_BALANCING_1_1 POST_LUCIA_BALANCING_1_2"
    assert len(manifest["instances"]) == 11
    for instance in manifest["instances"][:5]:
        packing = yaml.safe_load(Path(instance["packing"]).read_text())
        assert packing["allocated_cores"] == packing["nodes"] * 112


def test_scalability_templates_embed_groups_and_threads(tmp_path):
    generate(ROOT, ROOT / "auto_lb_workflow" / "config.yml", tmp_path)
    template = (tmp_path / "templates" / "sim_scalability_0.tmpl.sh").read_text()
    assert "%AUTOLB_GROUPS%" not in template
    assert "%AUTOLB_OIFS_THREADS%" not in template
    assert "base64 --decode" in template


def test_generator_preserves_unmanaged_job_attributes(tmp_path):
    experiment = tmp_path / "experiment"
    conf = experiment / "conf"
    conf.mkdir(parents=True)
    shutil.copy(ROOT / "conf" / "expdef_abdi.yml", conf / "expdef_abdi.yml")
    source = yaml.safe_load((ROOT / "conf" / "jobs_abdi.yml").read_text())
    source["JOBS"]["SIM_SCALABILITY_0"]["ABC"] = "def"
    (conf / "jobs_abdi.yml").write_text(yaml.safe_dump(source, sort_keys=False))

    output, _ = generate(experiment, ROOT / "auto_lb_workflow" / "config.yml", tmp_path / "output")
    jobs = yaml.safe_load(output.read_text())["JOBS"]
    assert jobs["SIM_SCALABILITY_0"]["ABC"] == "def"
    assert jobs["SIM_SCALABILITY_0"]["PROCESSORS"] == 4 * 112
