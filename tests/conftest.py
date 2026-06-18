from __future__ import annotations

from copy import deepcopy

import pytest

from edgepower_docker_worker.models import ArtifactHash, JobResult, ResourceLimits


def _config_dict() -> dict:
    return {
        "worker_id": "worker-test-01",
        "docker_binary": "docker",
        "default_limits": {
            "cpus": 1.0,
            "memory": "256m",
            "pids_limit": 64,
            "timeout_seconds": 30,
            "output_limit_bytes": 262144,
            "artifact_limit_bytes": 1048576,
        },
        "network_policy": {
            "mode": "none",
            "allowed_modes": ["none"],
            "submit_results": True,
        },
        "allowlisted_images": {
            "python:3.12-alpine": {
                "max_limits": {
                    "cpus": 2.0,
                    "memory": "512m",
                    "pids_limit": 128,
                    "timeout_seconds": 120,
                    "output_limit_bytes": 1048576,
                    "artifact_limit_bytes": 10485760,
                },
                "tasks": {
                    "python-version": {
                        "command": ["python", "--version"],
                        "artifact_paths": [],
                        "fixed_env": {"SAFE_MODE": "1"},
                    },
                    "artifact-demo": {
                        "command": ["python", "-c", "print('ok')"],
                        "artifact_paths": ["/tmp/edgepower-artifacts"],
                    },
                },
            }
        },
        "coordinator": {
            "submit_url": "https://coordinator.example.invalid/results",
            "bearer_token": "test-token",
            "hmac_secret": "test-secret",
            "key_id": "test-key",
            "timeout_seconds": 5,
            "include_output": False,
        },
    }


@pytest.fixture
def config_dict() -> dict:
    return _config_dict()


@pytest.fixture
def mutable_config_dict() -> dict:
    return deepcopy(_config_dict())


def _sample_limits() -> ResourceLimits:
    return ResourceLimits(
        cpus=1.0,
        memory="256m",
        pids_limit=64,
        timeout_seconds=30,
        output_limit_bytes=262144,
        artifact_limit_bytes=1048576,
    )


@pytest.fixture
def sample_limits() -> ResourceLimits:
    return _sample_limits()


@pytest.fixture
def sample_result() -> JobResult:
    return JobResult(
        worker_id="worker-test-01",
        job_id="job-1",
        task_id="python-version",
        image="python:3.12-alpine",
        status="succeeded",
        exit_code=0,
        timed_out=False,
        started_at="2026-06-18T00:00:00+00:00",
        finished_at="2026-06-18T00:00:01+00:00",
        duration_seconds=1.0,
        stdout="Python 3.12\n",
        stderr="",
        stdout_sha256="stdout-hash",
        stderr_sha256="stderr-hash",
        artifacts=[ArtifactHash(path="artifact.txt", sha256="artifact-hash", size_bytes=12)],
        limits=_sample_limits(),
        runner_version="0.1.0",
    )
