"""Typed job and result models."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .exceptions import ConfigError


@dataclass(frozen=True)
class ResourceLimits:
    cpus: float
    memory: str
    pids_limit: int
    timeout_seconds: int
    output_limit_bytes: int
    artifact_limit_bytes: int

    @classmethod
    def from_mapping(cls, data: dict[str, Any], *, context: str = "limits") -> "ResourceLimits":
        required = {
            "cpus",
            "memory",
            "pids_limit",
            "timeout_seconds",
            "output_limit_bytes",
            "artifact_limit_bytes",
        }
        missing = sorted(required - set(data))
        if missing:
            raise ConfigError(f"{context} missing required keys: {', '.join(missing)}")
        return cls(
            cpus=float(data["cpus"]),
            memory=str(data["memory"]),
            pids_limit=int(data["pids_limit"]),
            timeout_seconds=int(data["timeout_seconds"]),
            output_limit_bytes=int(data["output_limit_bytes"]),
            artifact_limit_bytes=int(data["artifact_limit_bytes"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class JobRequest:
    job_id: str
    task_id: str
    image: str
    parameters: dict[str, Any] = field(default_factory=dict)
    requested_limits: ResourceLimits | None = None

    @classmethod
    def from_mapping(cls, data: dict[str, Any]) -> "JobRequest":
        for key in ("job_id", "task_id", "image"):
            if not isinstance(data.get(key), str) or not data[key].strip():
                raise ConfigError(f"job.{key} must be a non-empty string")
        parameters = data.get("parameters", {})
        if not isinstance(parameters, dict):
            raise ConfigError("job.parameters must be an object")
        requested = data.get("requested_limits")
        return cls(
            job_id=data["job_id"].strip(),
            task_id=data["task_id"].strip(),
            image=data["image"].strip(),
            parameters=parameters,
            requested_limits=ResourceLimits.from_mapping(requested, context="job.requested_limits")
            if requested is not None
            else None,
        )


@dataclass(frozen=True)
class ArtifactHash:
    path: str
    sha256: str
    size_bytes: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class JobResult:
    worker_id: str
    job_id: str
    task_id: str
    image: str
    status: str
    exit_code: int | None
    timed_out: bool
    started_at: str
    finished_at: str
    duration_seconds: float
    stdout: str
    stderr: str
    stdout_sha256: str
    stderr_sha256: str
    artifacts: list[ArtifactHash]
    limits: ResourceLimits
    runner_version: str

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["artifacts"] = [artifact.to_dict() for artifact in self.artifacts]
        data["limits"] = self.limits.to_dict()
        return data

    def to_public_dict(self, *, include_output: bool = False) -> dict[str, Any]:
        payload = self.to_dict()
        if not include_output:
            payload.pop("stdout", None)
            payload.pop("stderr", None)
        return payload
