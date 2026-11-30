"""Read-only application resources, independent of a study workspace."""
from importlib import resources
from importlib.util import find_spec
from pathlib import Path
import shlex
import sys

PACKAGE = __package__.split(".")[0]


def resource_path(folder: str, name: str) -> Path:
    """Wheels are unpacked installations; source checkouts retain their layout."""
    bundled = Path(str(resources.files(PACKAGE).joinpath("assets", folder, name)))
    source = Path(__file__).resolve().parent.parent / folder / name
    path = bundled if bundled.is_file() else source
    if not path.is_file():
        raise FileNotFoundError(f"AutoLB resource not found: {folder}/{name}")
    return path


def lucia_command(script: Path | None = None, workspace: Path | None = None) -> list[str]:
    if script is not None:
        script = script if script.is_absolute() else (workspace or Path.cwd()) / script
        if not script.is_file():
            raise FileNotFoundError(f"Lucia script does not exist: {script}")
        return [sys.executable, str(script.resolve())]
    if find_spec("lucia_lite") is not None:
        return [sys.executable, "-m", "lucia_lite"]
    source = Path(__file__).resolve().parent.parent / "deps/lucia-lite/lucia_lite_v2.py"
    if source.is_file() and PACKAGE == "src":
        return [sys.executable, str(source)]
    raise FileNotFoundError("Install lucia-lite or provide --lucia-script")


def runtime_scripts(workspace: Path, output: Path, case: str) -> Path:
    """Materialize local job wrappers with explicit workspace and package paths."""
    directory = output / "runtime-scripts"
    directory.mkdir(parents=True, exist_ok=True)
    names = ["load_environment.sh", "post_lucia_as3.sh", "post_lucia_as4.sh",
             "load_balance_launch_as3.sh", "load_balance_launch_as4.sh",
             "final_report_as3.sh", "final_report_as4.sh"]
    for name in names:
        body = resource_path("scripts", name).read_text(encoding="utf8")
        if name.startswith(("load_balance_launch_", "final_report_")):
            shared = resource_path("scripts", "autosubmit_job.sh").read_text(encoding="utf8")
            body = body.replace('source "${ROOTDIR}/auto_lb_workflow/scripts/autosubmit_job.sh"', shared.rstrip())
        body = body.replace('AUTOLBWORKFLOWDIR="${ROOTDIR}/auto_lb_workflow"',
                            "AUTOLBWORKFLOWDIR=" + shlex.quote(str(workspace)))
        body = body.replace("${AUTOLBWORKFLOWDIR}/out", "${AUTOLB_OUTPUT_DIR}")
        body = body.replace("\n", "\nAUTOLB_OUTPUT_DIR=" + shlex.quote(str(output)) + "\n", 1)
        body = body.replace('source "${AUTOLBWORKFLOWDIR}/scripts/load_environment.sh"', "source " + shlex.quote(str(directory / "load_environment.sh")))
        body = body.replace("src.", PACKAGE + ".")
        legacy_lucia = 'python "${AUTOLBWORKFLOWDIR}/deps/lucia-lite/lucia_lite_v2.py"'
        body = body.replace(legacy_lucia, shlex.join(lucia_command()))
        if name.startswith(("load_balance_launch_", "final_report_")):
            body = body.replace('--rootdir "${ROOTDIR}"', '--rootdir "${ROOTDIR}" --workspace ' + shlex.quote(str(workspace)) + " --output-dir " + shlex.quote(str(output)))
        if PACKAGE == "src":
            source = str(Path(__file__).resolve().parent.parent)
            body = body.replace("\n", "\nexport PYTHONPATH=" + shlex.quote(source) + ':${PYTHONPATH:-}\n', 1)
        else:
            for variable in ("AUTOLBWORKFLOWDIR", "_AUTOLB_ROOT"):
                body = body.replace('PYTHONPATH="${' + variable + '}:${PYTHONPATH:-}" ', "")
        body = body.replace("python ", shlex.quote(sys.executable) + " ")
        destination = directory / name
        destination.write_text(body, encoding="utf8")
    return directory
