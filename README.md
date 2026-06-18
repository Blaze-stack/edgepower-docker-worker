# edgepower-docker-worker

`edgepower-docker-worker` is a deployable Python worker/adapter for EdgePower-style compute jobs. It accepts a small job request, checks it against a local allowlist, runs the approved Docker image with strict container controls, records stdout/stderr/exit status/artifact hashes, and can submit a signed public-safe result envelope to a coordinator or Chainlog-style endpoint.

The worker is intentionally narrow: it does not execute host shell strings, does not run privileged containers, does not mount host roots, and denies images/tasks unless they are explicitly configured.

## Architecture

```text
job.json
  |
  v
CLI / runner
  |
  v
config policy validator ---- denies unknown image/task/limits/network
  |
  v
Docker command builder ----- emits argv lists only, never shell=True
  |
  v
Docker runtime ------------- create, start --attach, docker cp artifacts, rm -f
  |
  v
result builder ------------- stdout/stderr hashes, artifact hashes, exit code
  |
  v
optional submitter --------- HMAC-signed public-safe JSON over HTTPS
```

## Install

Python 3.10+ and Docker are required for real job execution. The tests do not require Docker.

```powershell
cd "C:\Users\Bigbo\OneDrive\Documents\github revamp\edgepower-docker-worker"
python -m pip install -e .[test]
edgepower-worker validate-config --config config.example.json
```

## Configuration

Start from [`config.example.json`](config.example.json). The key sections are:

- `allowlisted_images`: the only Docker images that can run.
- `tasks`: fixed task commands per image. Job input selects a task; it does not provide an arbitrary command.
- `default_limits` and per-image `max_limits`: CPU, memory, PID, timeout, output, and artifact caps.
- `network_policy`: defaults to Docker `none`. `host` is rejected.
- `coordinator`: optional HTTPS submission settings. Tokens in the example are redacted placeholders.

Production notes:

- Prefer pinned image digests such as `registry.example.com/task@sha256:...`.
- Keep `network_policy.mode` as `none` unless the task truly needs egress.
- Use a unique `hmac_secret` per worker or worker pool.
- Store secrets outside version control and inject them into the config at deploy time.

## Job Example

```json
{
  "job_id": "demo-001",
  "task_id": "python-version",
  "image": "python:3.12-alpine",
  "parameters": {
    "requester": "local-demo"
  },
  "requested_limits": {
    "cpus": 1.0,
    "memory": "256m",
    "pids_limit": 64,
    "timeout_seconds": 30,
    "output_limit_bytes": 262144,
    "artifact_limit_bytes": 1048576
  }
}
```

The same payload is checked in as [`job.example.json`](job.example.json). Run it:

```powershell
edgepower-worker run --config config.example.json --job job.json
```

Dry-run the Docker command without executing Docker:

```powershell
edgepower-worker build-docker-command --config config.example.json --job job.json
```

Submit after a run:

```powershell
edgepower-worker run --config config.production.json --job job.json --submit
```

## Docker Security Model

The generated `docker create` command includes:

- `--network none` by default.
- `--cpus`, `--memory`, `--pids-limit`.
- `--read-only` root filesystem.
- `--tmpfs /tmp:rw,nosuid,nodev,size=64m`.
- `--cap-drop ALL`.
- `--security-opt no-new-privileges`.
- `--user 65532:65532`.
- EdgePower labels for auditability.

The builder never emits `--privileged`, `--mount`, `-v`, `--volume`, or host networking. Artifacts are collected with `docker cp` from configured container paths such as `/outputs`; no host directory is mounted into the container.

This repository does not include cryptocurrency mining workloads, malware behaviors, persistence installers, or host command execution helpers. Any future task image must still be explicitly allowlisted by the operator before it can run.

## Result Payloads

Each result records:

- Worker/job/task/image identity.
- Status, exit code, timeout flag, duration.
- Bounded stdout/stderr text plus SHA-256 hashes.
- Artifact path, size, and SHA-256 hash for copied artifacts.
- The effective resource limits used for the run.

For coordinator/Chainlog submission, the submitter sends a public-safe payload by default. Raw stdout/stderr are omitted unless `coordinator.include_output` is set to `true`. If `hmac_secret` is configured, the payload is wrapped with an `HMAC-SHA256` signature over canonical JSON.

## How It Fits EdgePower

In an EdgePower deployment, a coordinator assigns jobs to workers based on available capacity and local policy. This adapter is the machine-local execution boundary:

1. The coordinator sends a job request that names an allowlisted image and task.
2. The worker validates policy and rejects anything unknown or over limit.
3. Docker runs the fixed task with constrained resources and network policy.
4. The worker submits signed, public-safe evidence to the coordinator or Chainlog.

That keeps scheduling and marketplace logic outside the worker while giving each machine a verifiable, deny-by-default execution path.

## Development

```powershell
python -m pip install -e .[test]
python -m pytest
edgepower-worker validate-config --config config.example.json
```

Tests mock Docker and HTTP submission, so they are safe to run on machines without Docker.
