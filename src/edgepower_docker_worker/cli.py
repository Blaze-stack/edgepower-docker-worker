"""Command-line interface for the EdgePower Docker worker."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .config import WorkerConfig
from .docker_command import DockerCommandBuilder
from .exceptions import EdgePowerWorkerError
from .models import JobRequest
from .runner import DockerJobRunner
from .submitter import ResultSubmitter


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "validate-config":
            config = WorkerConfig.from_json_file(args.config)
            print(json.dumps({"ok": True, "worker_id": config.worker_id, "images": sorted(config.allowlisted_images)}))
            return 0
        if args.command == "build-docker-command":
            config = WorkerConfig.from_json_file(args.config)
            job = _load_job(args.job)
            task = config.get_task_policy(job.image, job.task_id)
            limits = config.effective_limits(job)
            invocation = DockerCommandBuilder(config.docker_binary).build_invocation(
                config=config,
                job=job,
                task=task,
                limits=limits,
                network_policy=config.network_policy,
            )
            print(
                json.dumps(
                    {
                        "container_name": invocation.container_name,
                        "create_args": invocation.create_args,
                        "start_attach_args": invocation.start_attach_args,
                        "cleanup_args": invocation.cleanup_args,
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0
        if args.command == "run":
            config = WorkerConfig.from_json_file(args.config)
            job = _load_job(args.job)
            result = DockerJobRunner(config).run(job)
            output: dict[str, Any] = result.to_dict()
            if args.submit:
                response = ResultSubmitter(config.coordinator).submit(result)
                output["submission"] = {
                    "status_code": response.status_code,
                    "body": response.body,
                }
            print(json.dumps(output, indent=2, sort_keys=True))
            return 0
    except EdgePowerWorkerError as exc:
        print(f"edgepower-worker: {exc}", file=sys.stderr)
        return 2
    parser.print_help(sys.stderr)
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="edgepower-worker")
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate = subparsers.add_parser("validate-config", help="validate a worker config")
    validate.add_argument("--config", required=True, type=Path)

    build = subparsers.add_parser("build-docker-command", help="render Docker argv for a job without running it")
    build.add_argument("--config", required=True, type=Path)
    build.add_argument("--job", required=True, type=Path)

    run = subparsers.add_parser("run", help="run an allowlisted Docker job")
    run.add_argument("--config", required=True, type=Path)
    run.add_argument("--job", required=True, type=Path)
    run.add_argument("--submit", action="store_true", help="submit signed public-safe results after the run")
    return parser


def _load_job(path: Path) -> JobRequest:
    with path.open("r", encoding="utf-8") as handle:
        return JobRequest.from_mapping(json.load(handle))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
