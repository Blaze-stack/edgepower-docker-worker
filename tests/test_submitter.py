from __future__ import annotations

import json

import pytest

from edgepower_docker_worker.config import CoordinatorConfig
from edgepower_docker_worker.exceptions import SubmissionError
from edgepower_docker_worker.submitter import ResultSubmitter


class FakeResponse:
    status = 202

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self) -> bytes:
        return b'{"accepted":true}'


def test_submitter_posts_signed_payload_with_mock(sample_result):
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["timeout"] = timeout
        captured["headers"] = dict(request.header_items())
        captured["body"] = request.data
        return FakeResponse()

    coordinator = CoordinatorConfig(
        submit_url="https://coordinator.example.invalid/results",
        bearer_token="worker-token",
        hmac_secret="worker-secret",
        key_id="worker-key",
        timeout_seconds=7,
        include_output=False,
    )

    response = ResultSubmitter(coordinator, urlopen=fake_urlopen).submit(sample_result)

    body = json.loads(captured["body"].decode("utf-8"))
    assert response.status_code == 202
    assert captured["url"] == "https://coordinator.example.invalid/results"
    assert captured["timeout"] == 7
    assert captured["headers"]["Authorization"] == "Bearer worker-token"
    assert "signature" in body
    assert body["signature"]["key_id"] == "worker-key"
    assert "stdout" not in body["payload"]


def test_submitter_omits_redacted_token_and_secret(sample_result):
    captured = {}

    def fake_urlopen(request, timeout):
        captured["headers"] = dict(request.header_items())
        captured["body"] = request.data
        return FakeResponse()

    coordinator = CoordinatorConfig(
        submit_url="https://coordinator.example.invalid/results",
        bearer_token="REDACTED_TOKEN",
        hmac_secret="REDACTED_SECRET",
    )

    ResultSubmitter(coordinator, urlopen=fake_urlopen).submit(sample_result)

    body = json.loads(captured["body"].decode("utf-8"))
    assert "Authorization" not in captured["headers"]
    assert "signature" not in body


def test_submitter_requires_url(sample_result):
    with pytest.raises(SubmissionError, match="submit_url"):
        ResultSubmitter(CoordinatorConfig()).submit(sample_result)
