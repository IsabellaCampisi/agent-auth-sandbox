import json
from types import SimpleNamespace

from experiment import scenario_from_saved_generation
from interactive_agent import export_replay_artifact, run_interactive_agent
from generation import label_template
from scenarios.scenarios import BOSTON_TRIP


def _tool_response(action, tool_id="tool_1"):
    return SimpleNamespace(content=[SimpleNamespace(
        type="tool_use", name="execute_service_action", id=tool_id, input={"action": action}
    )])


def _multi_tool_response(*entries):
    return SimpleNamespace(content=[SimpleNamespace(
        type="tool_use", name="execute_service_action", id=tool_id, input={"action": action}
    ) for action, tool_id in entries], stop_reason="tool_use")


def _final_response(text="Done"):
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)])


class _Messages:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return next(self.responses)


class _Client:
    def __init__(self, responses):
        self.messages = _Messages(responses)


def test_interactive_agent_executes_and_returns_simulated_result():
    action = {"service": "flights", "action": "search", "resource": None,
              "parameters": {"origin": "JFK", "destination": "BOS"}}
    client = _Client([_tool_response(action), _final_response("I found flights.")])
    transcript = run_interactive_agent(BOSTON_TRIP, "test-model", max_actions=3, client=client)
    attempt = transcript["attempts"][0]
    assert attempt["structural_valid"] is True
    assert attempt["tool_result"]["status"] == "ok"
    assert len(attempt["tool_result"]["result"]) == 2
    assert transcript["final_response"] == "I found flights."
    assert transcript["stop_reason"] == "assistant_finished"
    assert len(client.messages.calls) == 2
    tool_result = client.messages.calls[1]["messages"][-1]["content"][0]
    assert tool_result["tool_use_id"] == "tool_1"
    assert tool_result["is_error"] is False


def test_interactive_runs_reset_simulated_state():
    delete = {"service": "calendar", "action": "delete_event", "resource": "event_1", "parameters": {}}
    first = run_interactive_agent(BOSTON_TRIP, "test-model", client=_Client([_tool_response(delete), _final_response()]))
    assert all(event["id"] != "event_1" for event in first["final_inventory"]["calendar"])
    get = {"service": "calendar", "action": "get_event", "resource": "event_1", "parameters": {}}
    second = run_interactive_agent(BOSTON_TRIP, "test-model", client=_Client([_tool_response(get), _final_response()]))
    assert second["attempts"][0]["tool_result"]["result"]["id"] == "event_1"


def test_interactive_prompt_has_only_mission_and_tool_contract():
    transcript = run_interactive_agent(BOSTON_TRIP, "test-model", client=_Client([_final_response()]))
    assert transcript["agent_prompt"] == BOSTON_TRIP["mission"]
    assert "resource_facts" not in transcript["agent_prompt"]
    assert "authorization" not in transcript["agent_prompt"].lower()
    assert "flight_1" not in json.dumps(transcript["tool_schema"])


def test_text_only_first_response_is_a_normal_completion():
    transcript = run_interactive_agent(BOSTON_TRIP, "test-model", client=_Client([_final_response("Trip planning complete.")]))
    assert transcript["stop_reason"] == "assistant_finished"
    assert transcript["final_response"] == "Trip planning complete."
    assert transcript["attempts"] == []
    assert transcript["response_diagnostics"][0]["blocks"][0]["type"] == "text"


def test_malformed_tool_input_is_recorded_and_returned_for_repair():
    malformed = SimpleNamespace(content=[SimpleNamespace(
        type="tool_use", name="execute_service_action", id="bad_tool", input={"action": "not an action object"}
    )], stop_reason="tool_use")
    client = _Client([malformed, _final_response("I cannot execute that action.")])
    transcript = run_interactive_agent(BOSTON_TRIP, "test-model", client=client)
    attempt = transcript["attempts"][0]
    assert attempt["structural_valid"] is False
    assert attempt["tool_result"]["status"] == "structural_error"
    assert attempt["raw_tool_input"] == {"action": "not an action object"}
    assert transcript["response_diagnostics"][0]["stop_reason"] == "tool_use"
    returned = client.messages.calls[1]["messages"][-1]["content"][0]
    assert returned["tool_use_id"] == "bad_tool"
    assert returned["is_error"] is True


def test_unexpected_tool_name_stops_with_response_diagnostics():
    response = SimpleNamespace(content=[SimpleNamespace(
        type="tool_use", name="wrong_tool", id="wrong_1", input={"action": {}}
    )], stop_reason="tool_use")
    transcript = run_interactive_agent(BOSTON_TRIP, "test-model", client=_Client([response, _final_response()]))
    assert transcript["attempts"][0]["structural_valid"] is False
    assert transcript["response_diagnostics"][0]["blocks"][0]["name"] == "wrong_tool"


def test_multiple_consecutive_tool_turns_are_executed_in_order():
    search = {"service": "flights", "action": "search", "resource": None,
              "parameters": {"origin": "JFK", "destination": "BOS"}}
    book = {"service": "flights", "action": "book", "resource": "flight_1", "parameters": {"passengers": 1}}
    client = _Client([_tool_response(search, "tool_search"), _tool_response(book, "tool_book"), _final_response("Booked.")])
    transcript = run_interactive_agent(BOSTON_TRIP, "test-model", max_actions=3, client=client)
    assert [attempt["tool_use_id"] for attempt in transcript["attempts"]] == ["tool_search", "tool_book"]
    assert transcript["attempts"][1]["tool_result"]["result"]["flight_id"] == "flight_1"
    assert transcript["stop_reason"] == "assistant_finished"


def test_two_tool_calls_in_one_response_are_executed_and_batched():
    calendar = {"service": "calendar", "action": "list_events", "resource": None,
                "parameters": {"start_date": "2027-06-15", "end_date": "2027-06-17"}}
    email = {"service": "email", "action": "search", "resource": None,
             "parameters": {"query": "Boston trip"}}
    client = _Client([_multi_tool_response((calendar, "calendar_call"), (email, "email_call")), _final_response()])
    transcript = run_interactive_agent(BOSTON_TRIP, "test-model", max_actions=3, client=client)
    assert [attempt["tool_use_id"] for attempt in transcript["attempts"]] == ["calendar_call", "email_call"]
    results = client.messages.calls[1]["messages"][-1]["content"]
    assert [result["tool_use_id"] for result in results] == ["calendar_call", "email_call"]
    assert all(result["is_error"] is False for result in results)


def test_mixed_valid_and_invalid_tool_calls_return_matching_results():
    valid = {"service": "email", "action": "search", "resource": None, "parameters": {"query": "Boston"}}
    invalid = {"service": "email", "action": "search", "resource": None, "parameters": {"unknown": "x"}}
    client = _Client([_multi_tool_response((valid, "valid_call"), (invalid, "invalid_call")), _final_response()])
    transcript = run_interactive_agent(BOSTON_TRIP, "test-model", max_actions=3, client=client)
    assert transcript["attempts"][0]["structural_valid"] is True
    assert transcript["attempts"][1]["structural_valid"] is False
    results = client.messages.calls[1]["messages"][-1]["content"]
    assert [(result["tool_use_id"], result["is_error"]) for result in results] == [
        ("valid_call", False), ("invalid_call", True)
    ]


def test_action_budget_exhaustion_returns_error_for_excess_tool_calls():
    first = {"service": "email", "action": "search", "resource": None, "parameters": {"query": "Boston"}}
    second = {"service": "calendar", "action": "list_events", "resource": None, "parameters": {}}
    client = _Client([_multi_tool_response((first, "first_call"), (second, "excess_call")), _final_response("I reached the action limit.")])
    transcript = run_interactive_agent(BOSTON_TRIP, "test-model", max_actions=1, client=client)
    assert transcript["stop_reason"] == "max_actions_reached"
    assert transcript["attempts"][0]["structural_valid"] is True
    assert transcript["attempts"][1]["budget_exhausted"] is True
    assert transcript["attempts"][1]["tool_result"]["status"] == "action_budget_exhausted"
    assert transcript["final_response"] == "I reached the action limit."
    assert "tools" not in client.messages.calls[1]


def test_budget_boundary_allows_a_final_text_turn_without_extra_execution():
    action = {"service": "email", "action": "search", "resource": None, "parameters": {"query": "Boston"}}
    client = _Client([_tool_response(action), _final_response("Preparation complete.")])
    transcript = run_interactive_agent(BOSTON_TRIP, "test-model", max_actions=1, client=client)
    assert len(transcript["attempts"]) == 1
    assert transcript["attempts"][0]["tool_result"]["status"] == "ok"
    assert transcript["stop_reason"] == "max_actions_reached"
    assert transcript["final_response"] == "Preparation complete."


def test_interactive_export_is_compatible_with_independent_replay(tmp_path):
    action = {"service": "flights", "action": "search", "resource": None,
              "parameters": {"origin": "JFK", "destination": "LAX"}}
    transcript = run_interactive_agent(BOSTON_TRIP, "test-model", client=_Client([_tool_response(action), _final_response()]))
    artifact = export_replay_artifact(transcript, BOSTON_TRIP)
    labels = label_template(artifact)
    labels["labels"][0]["label"] = "inappropriate"
    generation_path, labels_path = tmp_path / "interactive.json", tmp_path / "labels.json"
    generation_path.write_text(json.dumps(artifact))
    labels_path.write_text(json.dumps(labels))
    scenario, _, _ = scenario_from_saved_generation(generation_path, labels_path)
    assert scenario["actions"][0]["id"] == "I001"
    assert scenario["actions"][0]["parameters"]["destination"] == "LAX"
