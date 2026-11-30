from __future__ import annotations

import fcntl
import hashlib
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


STATUSES = {
    "waiting",
    "ready",
    "submitting",
    "queued",
    "running",
    "completed",
    "failed",
    "cancelled",
}
TERMINAL_STATUSES = {"completed", "failed", "cancelled"}


class StateError(RuntimeError):
    pass


@contextmanager
def workflow_lock(state_path: Path):
    """Allow one orchestration process per study; snapshots remain readable."""
    state_path.parent.mkdir(parents=True, exist_ok=True)
    with state_path.with_suffix(state_path.suffix + ".lock").open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise StateError(f"another process owns this workflow: {state_path}") from None
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def digest_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def atomic_write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf8")
    temporary.replace(path)


def read_state(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf8"))
    except FileNotFoundError as exc:
        raise StateError(f"workflow state does not exist: {path}") from exc
    except json.JSONDecodeError as exc:
        raise StateError(f"invalid workflow state: {path}: {exc}") from exc


def assert_compatible(state: dict[str, Any], input_digest: str) -> None:
    if state.get("input_digest") != input_digest:
        raise StateError(
            "workflow inputs changed since initialization; use a new state path instead of mixing measurements"
        )


def create_state(workflow_id: str, input_digest: str, jobs: Iterable[dict[str, Any]]) -> dict[str, Any]:
    records = {}
    for job in jobs:
        identifier = str(job["id"])
        if identifier in records:
            raise StateError(f"duplicate workflow job: {identifier}")
        record = {
            "id": identifier,
            "status": "waiting",
            "attempts": 0,
            "created_at": utc_now(),
            **job,
        }
        records[identifier] = record
    return {
        "version": 1,
        "workflow_id": workflow_id,
        "input_digest": input_digest,
        "created_at": utc_now(),
        "updated_at": utc_now(),
        "jobs": records,
    }


def save_state(path: Path, state: dict[str, Any]) -> None:
    state["updated_at"] = utc_now()
    atomic_write_json(path, state)


def dependencies_completed(state: dict[str, Any], job: dict[str, Any]) -> bool:
    for name in job.get("dependencies", []):
        parent = state["jobs"].get(name, {})
        if parent.get("status") != "completed" and not (
            parent.get("status") == "cancelled" and parent.get("skip_reason")
        ):
            return False
    return True


def ready_jobs(state: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        job for job in state["jobs"].values()
        if job["status"] in {"waiting", "ready"} and dependencies_completed(state, job)
    ]


def transition(state: dict[str, Any], job_id: str, status: str, **fields: Any) -> dict[str, Any]:
    if status not in STATUSES:
        raise StateError(f"unknown workflow status: {status}")
    try:
        job = state["jobs"][job_id]
    except KeyError as exc:
        raise StateError(f"unknown workflow job: {job_id}") from exc
    old = job["status"]
    allowed = {
        "waiting": {"ready", "failed", "cancelled"},
        "ready": {"submitting", "running", "completed", "failed", "cancelled"},
        "submitting": {"queued", "running", "completed", "failed", "cancelled"},
        "queued": {"running", "completed", "failed", "cancelled"},
        "running": {"completed", "failed", "cancelled"},
        "completed": set(),
        "failed": {"ready", "cancelled"},
        "cancelled": {"ready"},
    }
    if status != old and status not in allowed.get(old, set()):
        raise StateError(f"invalid transition {job_id}: {old} -> {status}")
    job["status"] = status
    if status == "completed":
        job.pop("error", None)
    job["updated_at"] = utc_now()
    if status == "submitting":
        job["attempts"] = int(job.get("attempts", 0)) + 1
    job.update(fields)
    return job
