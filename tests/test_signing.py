from __future__ import annotations

from edgepower_docker_worker.signing import ResultSigner, canonical_json


def test_result_signature_is_deterministic(sample_result):
    signer = ResultSigner("secret", key_id="key-1")

    first = signer.envelope(sample_result)
    second = signer.envelope(sample_result)

    assert first == second
    assert first["signature"]["alg"] == "HMAC-SHA256"
    assert first["signature"]["key_id"] == "key-1"
    assert len(first["signature"]["value"]) == 64


def test_public_payload_omits_output_by_default(sample_result):
    payload = sample_result.to_public_dict()

    assert "stdout" not in payload
    assert "stderr" not in payload
    assert payload["stdout_sha256"] == "stdout-hash"


def test_canonical_json_is_stable():
    assert canonical_json({"b": 2, "a": 1}) == '{"a":1,"b":2}'
