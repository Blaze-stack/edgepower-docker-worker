"""Configuration loading and policy validation."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .exceptions import ConfigError, PolicyError
from .models import JobRequest, ResourceLimits

_IMAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,255}$")
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_ENV_RE = re.compile(r"^[A-Z_][A-Z0-9_]{0,127}$")
_MEMORY_RE = re.compile(r"^(?P<amount>[1-9][0-9]*)(?P<unit>[bBkKmMgG]?)$")
_BLOCKED_SHELLS = {"sh", "/bin/sh", "bash", "/bin/bash", "cmd", "cmd.exe", "powershell", "pwsh"}
_SHELL_FLAGS = {"-c", "/c", "-command", "-encodedcommand"}


@dataclass(frozen=True)
class TaskPolicy:
    task_id: str
    command: tuple[str, ...]
    artifact_paths: tuple[str, ...] = ()
    fixed_env: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ImagePolicy:
    image: str
    tasks: dict[str, TaskPolicy]
    max_limits: ResourceLimits


@dataclass(frozen=True)
class NetworkPolicy:
    mode: str = "none"
    allowed_modes: tuple[str, ...] = ("none",)
    submit_results: bool = True


@dataclass(frozen=True)
class CoordinatorConfig:
    submit_url: str | None = None
    bearer_token: str | None = None
    hmac_secret: str | None = None
    key_id: str | None = None
    timeout_seconds: int = 10
    include_output: bool = False


@dataclass(frozen=True)
class WorkerConfig:
    worker_id: str
    docker_binary: str
    default_limits: ResourceLimits
    network_policy: NetworkPolicy
    allowlisted_images: dict[str, ImagePolicy]
    coordinator: CoordinatorConfig = field(default_factory=CoordinatorConfig)

    @classmethod
    def from_json_file(cls, path: str | Path) -> "WorkerConfig":
        with Path(path).open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return cls.from_mapping(data)

    @classmethod
    def from_mapping(cls, data: dict[str, Any]) -> "WorkerConfig":
        if not isinstance(data, dict):
            raise ConfigError("config must be a JSON object")
        worker_id = _required_string(data, "worker_id")
        _validate_identifier(worker_id, "worker_id")
        docker_binary = _required_string(data, "docker_binary")
        if any(sep in docker_binary for sep in (";", "&", "|", "\n", "\x00")):
            raise ConfigError("docker_binary must be an executable name/path, not a shell expression")
        default_limits = ResourceLimits.from_mapping(_required_object(data, "default_limits"), context="default_limits")
        _validate_limits(default_limits, "default_limits")
        network_policy = _parse_network_policy(data.get("network_policy", {}))
        images = _parse_allowlisted_images(data.get("allowlisted_images"), default_limits)
        coordinator = _parse_coordinator(data.get("coordinator", {}))
        return cls(
            worker_id=worker_id,
            docker_binary=docker_binary,
            default_limits=default_limits,
            network_policy=network_policy,
            allowlisted_images=images,
            coordinator=coordinator,
        )

    def get_task_policy(self, image: str, task_id: str) -> TaskPolicy:
        image_policy = self.allowlisted_images.get(image)
        if image_policy is None:
            raise PolicyError(f"image is not allowlisted: {image}")
        task = image_policy.tasks.get(task_id)
        if task is None:
            raise PolicyError(f"task {task_id!r} is not allowlisted for image {image!r}")
        return task

    def effective_limits(self, job: JobRequest) -> ResourceLimits:
        image_policy = self.allowlisted_images.get(job.image)
        if image_policy is None:
            raise PolicyError(f"image is not allowlisted: {job.image}")
        limits = job.requested_limits or self.default_limits
        _validate_limits(limits, "job.requested_limits")
        _ensure_within(limits, image_policy.max_limits, f"job {job.job_id}")
        return limits


def _parse_allowlisted_images(raw: Any, default_limits: ResourceLimits) -> dict[str, ImagePolicy]:
    if not isinstance(raw, dict) or not raw:
        raise ConfigError("allowlisted_images must be a non-empty object")
    parsed: dict[str, ImagePolicy] = {}
    for image, image_data in raw.items():
        if not isinstance(image, str) or not _IMAGE_RE.match(image):
            raise ConfigError(f"invalid Docker image reference in allowlist: {image!r}")
        if not isinstance(image_data, dict):
            raise ConfigError(f"allowlisted_images.{image} must be an object")
        max_limits = ResourceLimits.from_mapping(
            image_data.get("max_limits", default_limits.to_dict()),
            context=f"allowlisted_images.{image}.max_limits",
        )
        _validate_limits(max_limits, f"allowlisted_images.{image}.max_limits")
        tasks = _parse_tasks(image_data.get("tasks"), image)
        parsed[image] = ImagePolicy(image=image, tasks=tasks, max_limits=max_limits)
    return parsed


def _parse_tasks(raw: Any, image: str) -> dict[str, TaskPolicy]:
    if not isinstance(raw, dict) or not raw:
        raise ConfigError(f"allowlisted_images.{image}.tasks must be a non-empty object")
    tasks: dict[str, TaskPolicy] = {}
    for task_id, task_data in raw.items():
        _validate_identifier(task_id, f"task id for {image}")
        if not isinstance(task_data, dict):
            raise ConfigError(f"task {task_id!r} for {image!r} must be an object")
        command = task_data.get("command")
        if not isinstance(command, list) or not command:
            raise ConfigError(f"task {task_id!r} command must be a non-empty list")
        command_tuple = tuple(_validate_command_part(part, task_id) for part in command)
        _reject_shell_command(command_tuple, task_id)
        artifacts = tuple(_validate_artifact_path(path, task_id) for path in task_data.get("artifact_paths", []))
        env = _parse_fixed_env(task_data.get("fixed_env", {}), task_id)
        tasks[task_id] = TaskPolicy(
            task_id=task_id,
            command=command_tuple,
            artifact_paths=artifacts,
            fixed_env=env,
        )
    return tasks


def _parse_network_policy(raw: Any) -> NetworkPolicy:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError("network_policy must be an object")
    mode = str(raw.get("mode", "none"))
    allowed_modes_raw = raw.get("allowed_modes", ["none"])
    if not isinstance(allowed_modes_raw, list) or not allowed_modes_raw:
        raise ConfigError("network_policy.allowed_modes must be a non-empty list")
    allowed_modes = tuple(str(mode_item) for mode_item in allowed_modes_raw)
    valid_modes = {"none", "bridge"}
    if any(item not in valid_modes for item in allowed_modes):
        raise ConfigError("network_policy.allowed_modes may only contain 'none' or 'bridge'")
    if mode not in allowed_modes:
        raise ConfigError("network_policy.mode must be present in allowed_modes")
    if mode == "host":
        raise ConfigError("host networking is not allowed")
    return NetworkPolicy(
        mode=mode,
        allowed_modes=allowed_modes,
        submit_results=bool(raw.get("submit_results", True)),
    )


def _parse_coordinator(raw: Any) -> CoordinatorConfig:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError("coordinator must be an object")
    timeout = int(raw.get("timeout_seconds", 10))
    if timeout < 1 or timeout > 120:
        raise ConfigError("coordinator.timeout_seconds must be between 1 and 120")
    submit_url = raw.get("submit_url")
    if submit_url is not None:
        submit_url = str(submit_url)
        if not submit_url.startswith(("https://", "http://localhost", "http://127.0.0.1")):
            raise ConfigError("coordinator.submit_url must be HTTPS except for localhost development")
    return CoordinatorConfig(
        submit_url=submit_url,
        bearer_token=_optional_string(raw, "bearer_token"),
        hmac_secret=_optional_string(raw, "hmac_secret"),
        key_id=_optional_string(raw, "key_id"),
        timeout_seconds=timeout,
        include_output=bool(raw.get("include_output", False)),
    )


def _parse_fixed_env(raw: Any, task_id: str) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise ConfigError(f"task {task_id!r} fixed_env must be an object")
    env: dict[str, str] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not _ENV_RE.match(key):
            raise ConfigError(f"task {task_id!r} has invalid fixed_env key {key!r}")
        if not isinstance(value, str) or "\x00" in value:
            raise ConfigError(f"task {task_id!r} fixed_env value for {key!r} must be a string")
        env[key] = value
    return env


def _required_string(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{key} must be a non-empty string")
    return value.strip()


def _optional_string(data: dict[str, Any], key: str) -> str | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ConfigError(f"{key} must be a string")
    return value


def _required_object(data: dict[str, Any], key: str) -> dict[str, Any]:
    value = data.get(key)
    if not isinstance(value, dict):
        raise ConfigError(f"{key} must be an object")
    return value


def _validate_identifier(value: str, context: str) -> None:
    if not _ID_RE.match(value):
        raise ConfigError(f"{context} must match {_ID_RE.pattern}")


def _validate_command_part(part: Any, task_id: str) -> str:
    if not isinstance(part, str) or not part:
        raise ConfigError(f"task {task_id!r} command entries must be non-empty strings")
    if "\x00" in part or "\n" in part or "\r" in part:
        raise ConfigError(f"task {task_id!r} command entries may not contain control characters")
    return part


def _reject_shell_command(command: tuple[str, ...], task_id: str) -> None:
    executable = command[0].lower()
    if executable in _BLOCKED_SHELLS and any(part.lower() in _SHELL_FLAGS for part in command[1:]):
        raise ConfigError(f"task {task_id!r} may not use an inline shell command")


def _validate_artifact_path(path: Any, task_id: str) -> str:
    if not isinstance(path, str) or not path.startswith("/"):
        raise ConfigError(f"task {task_id!r} artifact paths must be absolute container paths")
    if path == "/" or "\x00" in path or ".." in Path(path).parts:
        raise ConfigError(f"task {task_id!r} artifact path is unsafe: {path!r}")
    if not (path == "/outputs" or path.startswith("/outputs/") or path.startswith("/tmp/edgepower-artifacts")):
        raise ConfigError("artifact paths must stay under /outputs or /tmp/edgepower-artifacts")
    return path


def _validate_limits(limits: ResourceLimits, context: str) -> None:
    if limits.cpus <= 0 or limits.cpus > 64:
        raise ConfigError(f"{context}.cpus must be > 0 and <= 64")
    if _memory_to_bytes(limits.memory) < 16 * 1024 * 1024:
        raise ConfigError(f"{context}.memory must be at least 16m")
    if limits.pids_limit < 1 or limits.pids_limit > 4096:
        raise ConfigError(f"{context}.pids_limit must be between 1 and 4096")
    if limits.timeout_seconds < 1 or limits.timeout_seconds > 86400:
        raise ConfigError(f"{context}.timeout_seconds must be between 1 and 86400")
    if limits.output_limit_bytes < 1024 or limits.output_limit_bytes > 100 * 1024 * 1024:
        raise ConfigError(f"{context}.output_limit_bytes must be between 1 KiB and 100 MiB")
    if limits.artifact_limit_bytes < 0 or limits.artifact_limit_bytes > 1024 * 1024 * 1024:
        raise ConfigError(f"{context}.artifact_limit_bytes must be between 0 and 1 GiB")


def _ensure_within(limits: ResourceLimits, maximum: ResourceLimits, context: str) -> None:
    if limits.cpus > maximum.cpus:
        raise PolicyError(f"{context} requested cpus above image maximum")
    if _memory_to_bytes(limits.memory) > _memory_to_bytes(maximum.memory):
        raise PolicyError(f"{context} requested memory above image maximum")
    if limits.pids_limit > maximum.pids_limit:
        raise PolicyError(f"{context} requested pids_limit above image maximum")
    if limits.timeout_seconds > maximum.timeout_seconds:
        raise PolicyError(f"{context} requested timeout above image maximum")
    if limits.output_limit_bytes > maximum.output_limit_bytes:
        raise PolicyError(f"{context} requested output limit above image maximum")
    if limits.artifact_limit_bytes > maximum.artifact_limit_bytes:
        raise PolicyError(f"{context} requested artifact limit above image maximum")


def _memory_to_bytes(value: str) -> int:
    match = _MEMORY_RE.match(value)
    if not match:
        raise ConfigError(f"invalid Docker memory value: {value!r}")
    amount = int(match.group("amount"))
    unit = match.group("unit").lower()
    multiplier = {"": 1, "b": 1, "k": 1024, "m": 1024**2, "g": 1024**3}[unit]
    return amount * multiplier
