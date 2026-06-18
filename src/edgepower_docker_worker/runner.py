"""Docker runner abstraction."""

from __future__ import annotations

import subprocess
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from . import __version__
from .config import WorkerConfig
from .docker_command import DockerCommandBuilder
from .exceptions import DockerExecutionError, EdgePowerWorkerError, PolicyError
from .models import ArtifactHash, JobRequest, JobResult, ResourceLimits
from .signing import bounded_decode, hash_artifact_tree, sha256_bytes


@dataclass(frozen=True)
class CommandResult:
    args: list[str]
    returncode: int
    stdout: bytes = b""
    stderr: bytes = b""


class CommandExecutor(Protocol):
    def run(self, args: list[str], *, timeout: int | None = None) -> CommandResult:
        """Run an argv list and return process output."""


class SubprocessCommandExecutor:
    def run(self, args: list[str], *, timeout: int | None = None) -> CommandResult:
        completed = subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            timeout=timeout,
            check=False,
        )
        return CommandResult(
            args=list(args),
            returncode=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
        )


class DockerJobRunner:
    def __init__(
        self,
        config: WorkerConfig,
        *,
        executor: CommandExecutor | None = None,
        builder: DockerCommandBuilder | None = None,
    ) -> None:
        self.config = config
        self.executor = executor or SubprocessCommandExecutor()
        self.builder = builder or DockerCommandBuilder(config.docker_binary)

    def run(self, job: JobRequest) -> JobResult:
        started_at = _utc_now()
        start_monotonic = time.monotonic()
        limits = self.config.effective_limits(job)
        task = self.config.get_task_policy(job.image, job.task_id)
        invocation = self.builder.build_invocation(
            config=self.config,
            job=job,
            task=task,
            limits=limits,
            network_policy=self.config.network_policy,
        )
        stdout = b""
        stderr = b""
        exit_code: int | None = None
        status = "runner_error"
        timed_out = False
        artifacts: list[ArtifactHash] = []
        cleanup_needed = False

        try:
            created = self.executor.run(invocation.create_args, timeout=30)
            if created.returncode != 0:
                stderr = created.stderr
                return self._result(
                    job=job,
                    status="runner_error",
                    exit_code=created.returncode,
                    timed_out=False,
                    started_at=started_at,
                    start_monotonic=start_monotonic,
                    stdout=created.stdout,
                    stderr=stderr,
                    artifacts=[],
                    limits=limits,
                )
            cleanup_needed = True
            try:
                completed = self.executor.run(invocation.start_attach_args, timeout=limits.timeout_seconds)
                stdout = completed.stdout
                stderr = completed.stderr
                exit_code = completed.returncode
                status = "succeeded" if completed.returncode == 0 else "failed"
            except subprocess.TimeoutExpired as exc:
                timed_out = True
                status = "timed_out"
                stdout = exc.output or b""
                stderr = exc.stderr or b""
                exit_code = None
            if task.artifact_paths and not timed_out:
                artifacts = self._copy_and_hash_artifacts(invocation.container_name, task.artifact_paths, limits)
        except PolicyError:
            raise
        except EdgePowerWorkerError:
            raise
        except Exception as exc:  # pragma: no cover - defensive boundary
            raise DockerExecutionError(str(exc)) from exc
        finally:
            if cleanup_needed:
                self.executor.run(invocation.cleanup_args, timeout=30)

        return self._result(
            job=job,
            status=status,
            exit_code=exit_code,
            timed_out=timed_out,
            started_at=started_at,
            start_monotonic=start_monotonic,
            stdout=stdout,
            stderr=stderr,
            artifacts=artifacts,
            limits=limits,
        )

    def _copy_and_hash_artifacts(
        self,
        container_name: str,
        artifact_paths: tuple[str, ...],
        limits: ResourceLimits,
    ) -> list[ArtifactHash]:
        with tempfile.TemporaryDirectory(prefix="edgepower-artifacts-") as temp_name:
            temp_root = Path(temp_name)
            for index, container_path in enumerate(artifact_paths):
                destination = temp_root / f"artifact-{index}"
                destination.mkdir(parents=True, exist_ok=True)
                copied = self.executor.run(
                    self.builder.build_copy_args(container_name, container_path, str(destination)),
                    timeout=30,
                )
                if copied.returncode != 0:
                    raise DockerExecutionError(
                        f"docker cp failed for {container_path}: {copied.stderr.decode('utf-8', errors='replace')}"
                    )
            return hash_artifact_tree(temp_root, max_total_bytes=limits.artifact_limit_bytes)

    def _result(
        self,
        *,
        job: JobRequest,
        status: str,
        exit_code: int | None,
        timed_out: bool,
        started_at: str,
        start_monotonic: float,
        stdout: bytes,
        stderr: bytes,
        artifacts: list[ArtifactHash],
        limits: ResourceLimits,
    ) -> JobResult:
        finished_at = _utc_now()
        return JobResult(
            worker_id=self.config.worker_id,
            job_id=job.job_id,
            task_id=job.task_id,
            image=job.image,
            status=status,
            exit_code=exit_code,
            timed_out=timed_out,
            started_at=started_at,
            finished_at=finished_at,
            duration_seconds=round(time.monotonic() - start_monotonic, 6),
            stdout=bounded_decode(stdout, limits.output_limit_bytes),
            stderr=bounded_decode(stderr, limits.output_limit_bytes),
            stdout_sha256=sha256_bytes(stdout),
            stderr_sha256=sha256_bytes(stderr),
            artifacts=artifacts,
            limits=limits,
            runner_version=__version__,
        )


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()
