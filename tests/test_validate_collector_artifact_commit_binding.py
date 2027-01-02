import json

from scripts.validate_collector_artifact import verify_github_action_run


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


def _run_payload(head_sha):
    return {
        "id": 12345,
        "status": "completed",
        "conclusion": "success",
        "html_url": "https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/12345",
        "repository": {"full_name": "yinkeke6-design/stock-wave-assistant"},
        "head_sha": head_sha,
    }


def test_actions_evidence_rejects_successful_run_from_another_commit():
    errors = []
    payload = _run_payload("b" * 40)

    verify_github_action_run(
        "12345",
        "yinkeke6-design/stock-wave-assistant",
        "test-token",
        "tests.unit_test_run_id",
        errors,
        "a" * 40,
        lambda request, timeout: FakeResponse(payload),
    )

    assert any("head_sha does not match collector_commit_sha" in error for error in errors)


def test_actions_evidence_accepts_run_bound_to_exact_collector_commit():
    errors = []
    expected_sha = "a" * 40
    payload = _run_payload(expected_sha)

    verify_github_action_run(
        "12345",
        "yinkeke6-design/stock-wave-assistant",
        "test-token",
        "tests.unit_test_run_id",
        errors,
        expected_sha,
        lambda request, timeout: FakeResponse(payload),
    )

    assert errors == []


def test_actions_evidence_accepts_only_the_current_run_while_in_progress():
    errors = []
    expected_sha = "a" * 40
    payload = _run_payload(expected_sha)
    payload["status"] = "in_progress"
    payload["conclusion"] = None

    verify_github_action_run(
        "12345",
        "yinkeke6-design/stock-wave-assistant",
        "test-token",
        "tests.unit_test_run_id",
        errors,
        expected_sha,
        lambda request, timeout: FakeResponse(payload),
        current_run_id="12345",
    )

    assert errors == []


def test_actions_evidence_rejects_another_in_progress_run():
    errors = []
    expected_sha = "a" * 40
    payload = _run_payload(expected_sha)
    payload["status"] = "in_progress"
    payload["conclusion"] = None

    verify_github_action_run(
        "12345",
        "yinkeke6-design/stock-wave-assistant",
        "test-token",
        "tests.unit_test_run_id",
        errors,
        expected_sha,
        lambda request, timeout: FakeResponse(payload),
        current_run_id="99999",
    )

    assert any("neither completed-success nor the current in-progress run" in error for error in errors)
