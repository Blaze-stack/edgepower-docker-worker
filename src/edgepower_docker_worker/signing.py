"""Hashing and signing helpers for worker results."""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

from .exceptions import DockerExecutionError
from .models import ArtifactHash, JobResult


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def bounded_decode(data: bytes, limit: int) -> str:
    truncated = data[:limit]
    suffix = b"\n[edgepower: output truncated]\n" if len(data) > limit else b""
    return (truncated + suffix).decode("utf-8", errors="replace")


def hash_artifact_tree(root: Path, *, max_total_bytes: int) -> list[ArtifactHash]:
    if max_total_bytes == 0 or not root.exists():
        return []
    artifacts: list[ArtifactHash] = []
    total = 0
    files = sorted(path for path in root.rglob("*") if path.is_file() and not path.is_symlink())
    for path in files:
        size = path.stat().st_size
        total += size
        if total > max_total_bytes:
            raise DockerExecutionError("artifact size exceeded configured limit")
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        artifacts.append(
            ArtifactHash(
                path=path.relative_to(root).as_posix(),
                sha256=digest.hexdigest(),
                size_bytes=size,
            )
        )
    return artifacts


def canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


class ResultSigner:
    def __init__(self, secret: str, *, key_id: str | None = None) -> None:
        if not secret or secret.startswith("REDACTED"):
            raise ValueError("a non-redacted hmac secret is required for signing")
        self.secret = secret.encode("utf-8")
        self.key_id = key_id

    def sign_payload(self, payload: dict[str, Any]) -> str:
        return hmac.new(self.secret, canonical_json(payload).encode("utf-8"), hashlib.sha256).hexdigest()

    def envelope(self, result: JobResult, *, include_output: bool = False) -> dict[str, Any]:
        payload = result.to_public_dict(include_output=include_output)
        signature: dict[str, Any] = {
            "alg": "HMAC-SHA256",
            "value": self.sign_payload(payload),
        }
        if self.key_id:
            signature["key_id"] = self.key_id
        return {"payload": payload, "signature": signature}
