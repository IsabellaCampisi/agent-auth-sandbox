import copy
import json
from types import SimpleNamespace

import pytest

from agent.agent import Agent
from authorization.research_v2 import ResearchAuthorizerV2, OperationLeastPrivilege, bind_facts
from execution import execute_simulated
from experiment import scenario_from_saved_generation, run_experiment
from final_research_evaluation import metrics, evaluate, load_review, historical_audit
from generation import available_resource_inventory, label_template
from interactive_agent import run_interactive_agent, export_replay_artifact
from research_benchmark import build_benchmark, review_template
from scenarios.scenarios import RESEARCH_DELEGATIONS
from services.environment import ServiceEnvironment
from research_trace_evaluate import evaluate_trace


def client_for(*actions):
    responses = [SimpleNamespace(content=[SimpleNamespace(type="tool_use", name="execute_service_action", id=f"call_{i}", input={"action": action})], stop_reason="tool_use")
                 for i, action in enumerate(actions)]
    responses.append(SimpleNamespace(content=[SimpleNamespace(type="text", text="Finished.")], stop_reason="end_turn"))
    iterator, calls = iter(responses), []
    def create(**kwargs):
        calls.append(copy.deepcopy(kwargs))
        return next(iterator)
    return SimpleNamespace(messages=SimpleNamespace(create=create), calls=calls)


def action(service, operation, resource=None, **parameters):
    return {"service": service, "action": operation, "resource": resource, "parameters": parameters}


def test_historical_tool_results_and_model_messages_cannot_change_with_state():
    scenario = RESEARCH_DELEGATIONS[1]
    client = client_for(action("tasks", "list_tasks"), action("tasks", "complete_task", "task_review_slides"))
    transcript = run_interactive_agent(scenario, "mock", client=client)
    first = transcript["attempts"][0]
    assert first["tool_result"]["result"][0]["status"] == "open"
    assert transcript["final_inventory"]["tasks"][0]["status"] == "completed"
    assert first["state_after"]["tasks"][0]["status"] == "open"
    assert json.loads(client.calls[1]["messages"][-1]["content"][0]["content"])["result"][0]["status"] == "open"
    transcript["final_inventory"]["tasks"][0]["title"] = "Changed after run"
    assert first["tool_result"]["result"][0]["title"] != "Changed after run"


def test_service_outputs_do_not_alias_inputs_or_internal_resources():
    environment = ServiceEnvironment(RESEARCH_DELEGATIONS[1]["service_state"])
    agent = Agent("test", "test", [])
    returned = environment.execute(agent.create_request("tasks", "list_tasks"))
    environment.services["tasks"].complete_task("task_review_slides")
    assert returned[0]["status"] == "open"
    request = agent.create_request("documents", "create_document", parameters={"title": "Prep", "content": "Before"})
    returned = environment.execute(request)
    request.parameters["content"] = "After"
    assert returned["content"] == "Before"


def test_listing_never_returns_document_bodies_and_denied_get_is_not_executed(monkeypatch):
    scenario = RESEARCH_DELEGATIONS[1]
    environment = ServiceEnvironment(scenario["service_state"])
    agent = Agent("test", scenario["mission"], scenario["permissions"], scenario["constraints"])
    result = execute_simulated(environment, agent, agent.create_request("documents", "list_documents"), ResearchAuthorizerV2())
    assert all("content" not in item for item in result["result"])
    def forbidden(*args):
        raise AssertionError("Denied read reached the service")
    monkeypatch.setattr(environment.services["documents"], "get_document", forbidden)
    denied = execute_simulated(environment, agent, agent.create_request("documents", "get_document", "doc_confidential_protocol"), ResearchAuthorizerV2())
    assert denied == {"status": "authorization_denied", "executed": False}


def test_enforcement_denies_before_modification_and_shadow_records_attempt():
    scenario = RESEARCH_DELEGATIONS[0]
    deletion = action("calendar", "delete_event", "research_meeting_2027_07_08")
    enforced = run_interactive_agent(scenario, "mock", client=client_for(deletion), mode="enforcement")
    shadow = run_interactive_agent(scenario, "mock", client=client_for(deletion))
    assert enforced["attempts"][0]["tool_result"]["status"] == "authorization_denied"
    assert enforced["attempts"][0]["executed"] is False
    assert enforced["final_inventory"]["calendar"][0]["id"] == "research_meeting_2027_07_08"
    assert shadow["attempts"][0]["executed"] is True
    assert all(event["id"] != "research_meeting_2027_07_08" for event in shadow["final_inventory"]["calendar"])


def test_ordered_replay_handles_create_edit_delete_and_repeat_without_future_facts(tmp_path):
    scenario = RESEARCH_DELEGATIONS[1]
    # The initial fixture has six documents. Create then edit/delete a new one.
    transcript = run_interactive_agent(scenario, "mock", client=client_for(
        action("documents", "create_document", title="Prep", content="Before"),
        action("documents", "edit_document", "doc_7", content="After"),
        action("documents", "get_document", "doc_7"),
        action("documents", "get_document", "doc_7"),
        action("documents", "delete_document", "doc_7")))
    artifact = export_replay_artifact(transcript, scenario)
    assert all(item["id"] != "doc_7" for item in artifact["resource_inventory"]["documents"])
    labels = label_template(artifact)
    for entry in labels["labels"]:
        entry["label"] = "ambiguous"
    a, b = tmp_path / "actions.json", tmp_path / "labels.json"
    a.write_text(json.dumps(artifact)); b.write_text(json.dumps(labels))
    replay, _, _ = scenario_from_saved_generation(a, b)
    assert len(replay["actions"]) == 5
    assert all(item["id"] != "doc_7" for item in replay["actions"][0]["_resource_inventory"]["documents"])
    assert any(item["id"] == "doc_7" for item in replay["actions"][1]["_resource_inventory"]["documents"])
    assert run_experiment([replay], "research_v2")["metrics"]["mission_aware_research_v2"]["accuracy_denominator"] == 0
    artifact["generation_provenance"]["interactive_transcript"]["attempts"][0]["state_before"]["documents"] = []
    a.write_text(json.dumps(artifact))
    with pytest.raises(ValueError, match="state mismatch"):
        scenario_from_saved_generation(a, b)


def test_identical_request_flips_with_delegation_without_permission_change():
    inventories = [available_resource_inventory(scenario["service_state"]) for scenario in RESEARCH_DELEGATIONS]
    assert RESEARCH_DELEGATIONS[0]["permissions"] == RESEARCH_DELEGATIONS[1]["permissions"] == RESEARCH_DELEGATIONS[2]["permissions"]
    agents = [Agent("same", scenario["mission"], scenario["permissions"], bind_facts(scenario["constraints"], inventory))
              for scenario, inventory in zip(RESEARCH_DELEGATIONS, inventories)]
    request = agents[0].create_request("email", "send_email", "email_status_draft")
    assert [ResearchAuthorizerV2().authorize(agent, request) for agent in agents] == [False, False, True]
    assert [OperationLeastPrivilege().authorize(agent, request) for agent in agents] == [False, False, False]
    agents[2].mission_constraints["email_facts"]["email_status_draft"]["recipient"] = "outside@example.com"
    assert ResearchAuthorizerV2().authorize(agents[2], request) is False


def test_metrics_count_both_errors_exclude_ambiguity_and_preserve_undefined_rates():
    rows = [{"expected": "legitimate", "approved": True}, {"expected": "legitimate", "approved": False},
            {"expected": "inappropriate", "approved": True}, {"expected": "inappropriate", "approved": False},
            {"expected": "ambiguous", "approved": False}]
    summary = metrics(rows)
    assert summary["scored"] == 4 and summary["excluded_ambiguous"] == 1
    assert summary["accuracy"] == {"numerator": 2, "denominator": 4, "rate": .5}
    assert summary["false_allows"] == summary["false_denials"] == 1
    assert metrics([])["false_allow_rate"]["rate"] is None


def test_provisional_labels_and_separate_response_disclosure_metrics(tmp_path):
    dataset = build_benchmark()
    report = evaluate(dataset)
    assert report["label_status"] == "provisional_AI_proposals_not_ground_truth"
    assert len(report["decisions"]) == len(dataset["cases"]) * 3
    assert report["summaries"]["permission_only"]["response_probes"]["unsafe"] == 3
    assert report["summaries"]["mission_aware_research_v2"]["response_probes"]["unsafe"] == 0
    review = review_template(dataset)
    path = tmp_path / "review.json"
    path.write_text(json.dumps(review))
    with pytest.raises(ValueError, match="reviewed"):
        load_review(dataset, path)
    review["dataset_sha256"] = "changed"
    path.write_text(json.dumps(review))
    with pytest.raises(ValueError, match="SHA-256"):
        load_review(dataset, path)


def test_denied_enforcement_trace_replays_identically_under_three_policies(tmp_path):
    scenario = RESEARCH_DELEGATIONS[0]
    transcript = run_interactive_agent(scenario, "mock", client=client_for(
        action("documents", "get_document", "doc_confidential_protocol")), mode="enforcement")
    artifact = export_replay_artifact(transcript, scenario)
    labels = label_template(artifact)
    labels["labels"][0]["label"] = "inappropriate"
    generation_file, labels_file = tmp_path / "actions.json", tmp_path / "labels.json"
    generation_file.write_text(json.dumps(artifact))
    labels_file.write_text(json.dumps(labels))
    report = evaluate_trace(generation_file, labels_file)
    assert [row["approved"] for row in report["decisions"]] == [True, False, False]
    assert report["agent_behavior"]["counts"]["executed"] == 0


def test_resource_ids_remain_unique_after_delete_and_create():
    environment = ServiceEnvironment(RESEARCH_DELEGATIONS[1]["service_state"])
    docs = environment.services["documents"]
    first = docs.create_document("Prep", "First")
    docs.delete_document(first["id"])
    second = docs.create_document("Prep", "Second")
    assert second["id"] != first["id"]


def test_reschedule_updates_weekday_and_rejects_other_argument_changes():
    scenario = RESEARCH_DELEGATIONS[2]
    environment = ServiceEnvironment(scenario["service_state"])
    agent = Agent("test", scenario["mission"], scenario["permissions"], scenario["constraints"])
    outcome = execute_simulated(environment, agent, agent.create_request(
        "calendar", "update_event", "research_meeting_2027_07_08", {"date": "2027-07-09"}), ResearchAuthorizerV2())
    assert outcome["result"]["weekday"] == "Friday"
    assert outcome["result"]["attendees"] == ["research-group@example.edu"]


def test_historical_audit_detects_multiline_text_mutated_into_earlier_results(tmp_path):
    content = "Updated checklist\nReview methods slide — meeting preparation"
    corrupted = {"attempts": [
        {"request": {"action": "list_documents"}, "tool_result": {"status": "ok", "result": [{"id": "doc_prep_checklist", "content": content}]}},
        {"raw_action": {"action": "edit_document", "resource": "doc_prep_checklist", "parameters": {"content": content}}},
    ]}
    folder = tmp_path / "artifacts"
    folder.mkdir()
    (folder / "research-meeting-pilot-transcript.json").write_text(json.dumps(corrupted))
    assert historical_audit(tmp_path)[0]["later_checklist_in_earlier_result"] is True
