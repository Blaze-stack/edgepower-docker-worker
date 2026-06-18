from __future__ import annotations

import subprocess

import pytest

from edgepower_docker_worker.config import WorkerConfig
from edgepower_docker_worker.models import JobRequest
from edgepower_docker_worker.runner import CommandResult, DockerJobRunner


class FakeExecutor:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[tuple[list[str], int | None]] = []

    def run(self, args: list[str], *, timeout: int | None = None) -> CommandResult:
        self.calls.append((list(args), timeout))
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


def test_runner_executes_create_start_cleanup_without_docker(mutable_config_dict):
    config = WorkerConfig.from_mapping(mutable_config_dict)
    executor = FakeExecutor(
        [
            CommandResult(args=["docker", "create"], returncode=0, stdout=b"container\n"),
            CommandResult(args=["docker", "start"], returncode=0, stdout=b"Python 3.12\n", stderr=b""),
            CommandResult(args=["docker", "rm"], returncode=0),
        ]
    )
    job = JobRequest(job_id="job-1", task_id="python-version", image="python:3.12-alpine")

    result = DockerJobRunner(config, executor=executor).run(job)

    assert result.status == "succeeded"
    assert result.exit_code == 0
    assert result.stdout == "Python 3.12\n"
    assert result.stderr == ""
    assert result.stdout_sha256
    assert [call[0][1] for call in executor.calls] == ["create", "start", "rm"]
    assert executor.calls[1][1] == 30


def test_runner_reports_timeout_and_still_cleans_up(mutable_config_dict):
    config = WorkerConfig.from_mapping(mutable_config_dict)
    timeout = subprocess.TimeoutExpired(["docker", "start"], timeout=30, output=b"partial", stderr=b"late")
    executor = FakeExecutor(
        [
            CommandResult(args=["docker", "create"], returncode=0),
            timeout,
            CommandResult(args=["docker", "rm"], returncode=0),
        ]
    )
    job = JobRequest(job_id="job-timeout", task_id="python-version", image="python:3.12-alpine")

    result = DockerJobRunner(config, executor=executor).run(job)

    assert result.status == "timed_out"
    assert result.exit_code is None
    assert result.timed_out is True
    assert result.stdout == "partial"
    assert result.stderr == "late"
    assert executor.calls[-1][0][1:3] == ["rm", "-f"]


def test_runner_returns_runner_error_when_create_fails(mutable_config_dict):
    config = WorkerConfig.from_mapping(mutable_config_dict)
    executor = FakeExecutor(
        [
            CommandResult(args=["docker", "create"], returncode=125, stdout=b"", stderr=b"no image"),
        ]
    )
    job = JobRequest(job_id="job-create-fail", task_id="python-version", image="python:3.12-alpine")

    result = DockerJobRunner(config, executor=executor).run(job)

    assert result.status == "runner_error"
    assert result.exit_code == 125
    assert result.stderr == "no image"
    assert len(executor.calls) == 1


def test_runner_copies_and_hashes_artifacts_with_mocked_docker_cp(tmp_path, mutable_config_dict):
    config = WorkerConfig.from_mapping(mutable_config_dict)

    class ArtifactExecutor(FakeExecutor):
        def run(self, args: list[str], *, timeout: int | None = None) -> CommandResult:
            self.calls.append((list(args), timeout))
            if args[1] == "cp":
                destination = tmp_path / "unused"
                destination = destination if False else args[-1]
                import pathlib

                out_dir = pathlib.Path(destination) / "tmp" / "edgepower-artifacts"
                out_dir.mkdir(parents=True, exist_ok=True)
                (out_dir / "result.txt").write_text("artifact-data", encoding="utf-8")
                return CommandResult(args=args, returncode=0)
            response = self.responses.pop(0)
            return response

    executor = ArtifactExecutor(
        [
            CommandResult(args=["docker", "create"], returncode=0),
            CommandResult(args=["docker", "start"], returncode=0, stdout=b"ok\n"),
            CommandResult(args=["docker", "rm"], returncode=0),
        ]
    )
    job = JobRequest(job_id="job-artifact", task_id="artifact-demo", image="python:3.12-alpine")

    result = DockerJobRunner(config, executor=executor).run(job)

    assert result.status == "succeeded"
    assert result.artifacts[0].path.endswith("result.txt")
    assert result.artifacts[0].size_bytes == len("artifact-data")
    assert any(call[0][1] == "cp" for call in executor.calls)
