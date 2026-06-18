from __future__ import annotations

import json

from edgepower_docker_worker.config import WorkerConfig
from edgepower_docker_worker.docker_command import DockerCommandBuilder
from edgepower_docker_worker.models import JobRequest


def test_docker_create_command_contains_strict_controls(mutable_config_dict):
    config = WorkerConfig.from_mapping(mutable_config_dict)
    job = JobRequest(job_id="job-1", task_id="python-version", image="python:3.12-alpine")
    task = config.get_task_policy(job.image, job.task_id)
    limits = config.effective_limits(job)

    invocation = DockerCommandBuilder().build_invocation(
        config=config,
        job=job,
        task=task,
        limits=limits,
        network_policy=config.network_policy,
    )

    args = invocation.create_args
    assert args[:2] == ["docker", "create"]
    assert _flag_value(args, "--network") == "none"
    assert _flag_value(args, "--cpus") == "1"
    assert _flag_value(args, "--memory") == "256m"
    assert _flag_value(args, "--pids-limit") == "64"
    assert "--read-only" in args
    assert _flag_value(args, "--cap-drop") == "ALL"
    assert _flag_value(args, "--security-opt") == "no-new-privileges"
    assert _flag_value(args, "--user") == "65532:65532"
    assert "--privileged" not in args
    assert "--mount" not in args
    assert "-v" not in args
    assert "--volume" not in args
    assert "host" not in args
    assert args[-3:] == ["python:3.12-alpine", "python", "--version"]


def test_docker_command_injects_parameters_as_json_env(mutable_config_dict):
    config = WorkerConfig.from_mapping(mutable_config_dict)
    job = JobRequest(
        job_id="job-params",
        task_id="python-version",
        image="python:3.12-alpine",
        parameters={"b": 2, "a": "one"},
    )
    task = config.get_task_policy(job.image, job.task_id)

    args = DockerCommandBuilder().build_invocation(
        config=config,
        job=job,
        task=task,
        limits=config.effective_limits(job),
        network_policy=config.network_policy,
    ).create_args

    parameter_env = next(value for value in args if value.startswith("EDGEPOWER_JOB_PARAMETERS="))
    assert parameter_env == f"EDGEPOWER_JOB_PARAMETERS={json.dumps({'a': 'one', 'b': 2}, sort_keys=True, separators=(',', ':'))}"


def test_container_name_is_stable_and_sanitized(mutable_config_dict):
    config = WorkerConfig.from_mapping(mutable_config_dict)
    job = JobRequest(job_id="job:with spaces", task_id="python-version", image="python:3.12-alpine")
    task = config.get_task_policy(job.image, job.task_id)

    first = DockerCommandBuilder().build_invocation(
        config=config,
        job=job,
        task=task,
        limits=config.effective_limits(job),
        network_policy=config.network_policy,
    ).container_name
    second = DockerCommandBuilder().container_name(job)

    assert first == second
    assert first.startswith("edgepower-job-with-spaces-")
    assert " " not in first


def _flag_value(args: list[str], flag: str) -> str:
    return args[args.index(flag) + 1]
