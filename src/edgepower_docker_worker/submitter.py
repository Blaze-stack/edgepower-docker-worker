"""HTTP result submission."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

from .config import CoordinatorConfig
from .exceptions import SubmissionError
from .models import JobResult
from .signing import ResultSigner


UrlOpen = Callable[[urllib.request.Request, int], Any]


@dataclass(frozen=True)
class SubmissionResponse:
    status_code: int
    body: str


class ResultSubmitter:
    def __init__(self, coordinator: CoordinatorConfig, *, urlopen: UrlOpen | None = None) -> None:
        self.coordinator = coordinator
        self.urlopen = urlopen or urllib.request.urlopen

    def build_envelope(self, result: JobResult) -> dict[str, Any]:
        if self.coordinator.hmac_secret and not self.coordinator.hmac_secret.startswith("REDACTED"):
            signer = ResultSigner(self.coordinator.hmac_secret, key_id=self.coordinator.key_id)
            return signer.envelope(result, include_output=self.coordinator.include_output)
        return {"payload": result.to_public_dict(include_output=self.coordinator.include_output)}

    def submit(self, result: JobResult) -> SubmissionResponse:
        if not self.coordinator.submit_url:
            raise SubmissionError("coordinator.submit_url is not configured")
        body = json.dumps(self.build_envelope(result), sort_keys=True, separators=(",", ":")).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "edgepower-docker-worker/0.1",
        }
        token = self.coordinator.bearer_token
        if token and not token.startswith("REDACTED"):
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(
            self.coordinator.submit_url,
            data=body,
            headers=headers,
            method="POST",
        )
        try:
            with self.urlopen(request, self.coordinator.timeout_seconds) as response:
                response_body = response.read().decode("utf-8", errors="replace")
                status = getattr(response, "status", 200)
        except urllib.error.URLError as exc:
            raise SubmissionError(str(exc)) from exc
        if status < 200 or status >= 300:
            raise SubmissionError(f"submission failed with HTTP {status}: {response_body}")
        return SubmissionResponse(status_code=status, body=response_body)
