"""Docker argv construction for allowlisted jobs."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from .config import NetworkPolicy, TaskPolicy, WorkerConfig
from .models import JobRequest, ResourceLimits

_SAFE_FRAGMENT_RE = re.compile(r"[^a-zA-Z0-9_.-]+")


@dataclass(frozen=True)
class DockerInvocation:
    container_name: str
    create_args: list[str]
    start_attach_args: list[str]
    cleanup_args: list[str]


class DockerCommandBuilder:
    """Build Docker command arguments without shell interpolation."""

    def __init__(self, docker_binary: str = "docker") -> None:
        self.docker_binary = docker_binary

    def build_invocation(
        self,
        *,
        config: WorkerConfig,
        job: JobRequest,
        task: TaskPolicy,
        limits: ResourceLimits,
        network_policy: NetworkPolicy,
    ) -> DockerInvocation:
        container_name = self.container_name(job)
        create_args = self.build_create_args(
            config=config,
            job=job,
            task=task,
            limits=limits,
            network_policy=network_policy,
            container_name=container_name,
        )
        return DockerInvocation(
            container_name=container_name,
            create_args=create_args,
            start_attach_args=[self.docker_binary, "start", "--attach", container_name],
            cleanup_args=[self.docker_binary, "rm", "-f", container_name],
        )

    def build_create_args(
        self,
        *,
        config: WorkerConfig,
        job: JobRequest,
        task: TaskPolicy,
        limits: ResourceLimits,
        network_policy: NetworkPolicy,
        container_name: str,
    ) -> list[str]:
        parameter_json = json.dumps(job.parameters, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        args = [
            self.docker_binary,
            "create",
            "--name",
            container_name,
            "--network",
            network_policy.mode,
            "--cpus",
            _format_cpus(limits.cpus),
            "--memory",
            limits.memory,
            "--pids-limit",
            str(limits.pids_limit),
            "--read-only",
            "--tmpfs",
            "/tmp:rw,nosuid,nodev,size=64m",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--user",
            "65532:65532",
            "--workdir",
            "/workspace",
            "--label",
            "edgepower.worker=true",
            "--label",
            f"edgepower.worker_id={config.worker_id}",
            "--label",
            f"edgepower.job_id={job.job_id}",
            "--label",
            f"edgepower.task_id={job.task_id}",
            "--env",
            f"EDGEPOWER_WORKER_ID={config.worker_id}",
            "--env",
            f"EDGEPOWER_JOB_ID={job.job_id}",
            "--env",
            f"EDGEPOWER_TASK_ID={job.task_id}",
            "--env",
            f"EDGEPOWER_JOB_PARAMETERS={parameter_json}",
        ]
        for key in sorted(task.fixed_env):
            args.extend(["--env", f"{key}={task.fixed_env[key]}"])
        args.append(job.image)
        args.extend(task.command)
        return args

    def build_copy_args(self, container_name: str, container_path: str, destination_dir: str) -> list[str]:
        return [self.docker_binary, "cp", f"{container_name}:{container_path}", destination_dir]

    def container_name(self, job: JobRequest) -> str:
        fragment = _SAFE_FRAGMENT_RE.sub("-", job.job_id).strip(".-")[:48] or "job"
        digest = hashlib.sha256(f"{job.job_id}:{job.task_id}:{job.image}".encode("utf-8")).hexdigest()[:12]
        return f"edgepower-{fragment}-{digest}"


def _format_cpus(value: float) -> str:
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return text or "1"
