from __future__ import annotations

import re
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence


@dataclass(frozen=True)
class RemoteResult:
    command: str
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0


class RemoteError(RuntimeError):
    def __init__(self, result: RemoteResult):
        message = result.stderr.strip() or result.stdout.strip() or "remote command failed"
        super().__init__(f"{message} [exit {result.returncode}]")
        self.result = result


Runner = Callable[..., subprocess.CompletedProcess[str]]


class RemoteExecutor:
    """Small SSH/SCP adapter with injectable subprocess execution for tests."""

    def __init__(
        self,
        host: str,
        user: str | None = None,
        runner: Runner | None = None,
        known_hosts_file: str | Path | None = None,
    ):
        self.host = host
        self.user = user or ""
        self.runner = runner or subprocess.run
        self.known_hosts_file = str(known_hosts_file) if known_hosts_file else None

    def _ssh_options(self) -> list[str]:
        options = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
        if self.known_hosts_file:
            options.extend([
                "-o", f"UserKnownHostsFile={self.known_hosts_file}",
                "-o", "StrictHostKeyChecking=yes",
            ])
        return options

    @property
    def target(self) -> str:
        return f"{self.user}@{self.host}" if self.user else self.host

    def run(self, command: str, timeout: float | None = None, check: bool = True, input: str | None = None) -> RemoteResult:
        completed = self.runner(
            ["ssh", *self._ssh_options(), self.target, "bash", "-lc", shlex.quote(command)],
            input=input,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        result = RemoteResult(command, completed.returncode, completed.stdout or "", completed.stderr or "")
        if check and not result.ok:
            raise RemoteError(result)
        return result

    def upload(self, local: Path, remote: str, timeout: float | None = None) -> RemoteResult:
        parent = shlex.quote(str(Path(remote).parent).replace("\\", "/"))
        self.run(f"mkdir -p {parent}", timeout=timeout)
        destination = f"{self.target}:{remote}"
        completed = self.runner(
            ["scp", *self._ssh_options(), str(local), destination],
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        result = RemoteResult(f"scp {local} {destination}", completed.returncode, completed.stdout or "", completed.stderr or "")
        if not result.ok:
            raise RemoteError(result)
        return result

    def download(self, remote: str, local: Path, timeout: float | None = None) -> RemoteResult:
        local.parent.mkdir(parents=True, exist_ok=True)
        source = f"{self.target}:{remote}"
        completed = self.runner(
            ["scp", *self._ssh_options(), "-r", source, str(local)],
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        result = RemoteResult(f"scp -r {source} {local}", completed.returncode, completed.stdout or "", completed.stderr or "")
        if not result.ok:
            raise RemoteError(result)
        return result


SUBMISSION_PATTERNS = (
    re.compile(r"Submitted batch job\s+(\d+)"),
    re.compile(r"JOB_ID=(\d+)"),
    re.compile(r"JOBID is\s+(\d+)"),
)


def parse_submission_id(output: str) -> str | None:
    matches = [match for pattern in SUBMISSION_PATTERNS for match in pattern.findall(output)]
    return matches[-1] if matches else None


def parse_squeue_state(output: str) -> str | None:
    value = output.strip().splitlines()
    return value[0].strip().upper() if value and value[0].strip() else None


def parse_sacct(output: str) -> list[tuple[str, str]]:
    """Parse `sacct -P -n` rows containing State and ExitCode."""
    rows: list[tuple[str, str]] = []
    for line in output.splitlines():
        fields = [field.strip() for field in line.split("|")]
        if len(fields) >= 2 and fields[0]:
            rows.append((fields[0].upper(), fields[1]))
    return rows


def terminal_slurm_state(rows: Sequence[tuple[str, str]]) -> tuple[str, str] | None:
    if not rows:
        return None
    priority = ("CANCELLED", "TIMEOUT", "OUT_OF_MEMORY", "NODE_FAIL", "BOOT_FAIL", "DEADLINE", "PREEMPTED", "REVOKED", "SPECIAL_EXIT", "FAILED", "COMPLETED")
    for wanted in priority:
        for state, exit_code in rows:
            if state.startswith(wanted):
                return state, exit_code
    return None
