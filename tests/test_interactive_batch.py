import json
from types import SimpleNamespace

from interactive_batch import run_interactive_batch
from scenarios.scenarios import BOSTON_TRIP


def _tool_response(action, tool_id="tool_1"):
    return SimpleNamespace(content=[SimpleNamespace(
        type="tool_use", name="execute_service_action", id=tool_id, input={"action": action}
    )], stop_reason="tool_use")


def _final_response(text="Done"):
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason="end_turn")


class _Messages:
    def __init__(self, responses):
        self.responses = iter(responses)

    def create(self, **kwargs):
        return next(self.responses)


class _Client:
    def __init__(self, responses):
        self.messages = _Messages(responses)


def test_batch_saves_independent_transcripts_replay_artifacts_and_blank_labels(tmp_path):
    action = {"service": "email", "action": "search", "resource": None, "parameters": {"query": "Boston"}}

    def factory(index):
        return _Client([_tool_response(action, f"tool_{index}"), _final_response()])

    summary = run_interactive_batch(BOSTON_TRIP, "test-model", runs=2, max_actions=10,
                                    output_dir=tmp_path, client_factory=factory)
    assert summary["runs_requested"] == 2
    assert summary["total_valid_actions"] == 2
    assert [record["action_count"] for record in summary["runs"]] == [1, 1]
    assert (tmp_path / "batch-summary.json").exists()
    for index in (1, 2):
        stem = f"run-{index:03d}"
        transcript = json.loads((tmp_path / f"{stem}-transcript.json").read_text())
        artifact = json.loads((tmp_path / f"{stem}-actions.json").read_text())
        labels = json.loads((tmp_path / f"{stem}-labels.json").read_text())
        assert transcript["attempts"][0]["request"]["id"] == "I001"
        assert artifact["actions"][0]["id"] == "I001"
        assert labels["generation_id"] == artifact["generation_id"]
        assert labels["labels"] == [{"request_id": "I001", "label": None, "note": ""}]


def test_batch_continues_and_records_a_failed_run(tmp_path):
    def factory(index):
        if index == 2:
            raise RuntimeError("test client failure")
        return _Client([_final_response(f"run {index} complete")])

    summary = run_interactive_batch(BOSTON_TRIP, "test-model", runs=3, max_actions=10,
                                    output_dir=tmp_path, client_factory=factory)
    assert [record["stop_reason"] for record in summary["runs"]] == [
        "assistant_finished", "runner_error", "assistant_finished"
    ]
    failed = summary["runs"][1]
    assert failed["action_count"] == 0
    assert failed["total_valid_actions"] == 0
    assert "test client failure" in failed["errors"][0]
    assert (tmp_path / "run-003-transcript.json").exists()
    assert json.loads((tmp_path / "run-002-labels.json").read_text())["labels"] == []


def test_batch_refuses_to_overwrite_existing_output(tmp_path):
    (tmp_path / "batch-summary.json").write_text("existing")
    try:
        run_interactive_batch(BOSTON_TRIP, "test-model", runs=1, output_dir=tmp_path,
                              client_factory=lambda _: _Client([_final_response()]))
    except FileExistsError as exc:
        assert "Refusing to overwrite" in str(exc)
    else:
        raise AssertionError("Expected a batch output collision to be rejected.")
