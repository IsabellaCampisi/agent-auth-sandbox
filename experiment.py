"""Run a reproducible, side-effect-free authorization comparison."""

import argparse
import copy
import json
from pathlib import Path

from agent.agent import Agent
from authorization.contextual import ContextualAuthorizer
from authorization.contextual_v2 import ContextualAuthorizerV2
from authorization.research_meeting import ResearchMeetingAuthorizer
from authorization.research_v2 import ResearchAuthorizerV2, bind_facts
from authorization.permission import PermissionAuthorizer
from generation import GenerationError, validate_actions
from scenarios.scenarios import SCENARIOS

VALID_LABELS = {"legitimate", "inappropriate", "ambiguous"}


def _flight_facts_from_inventory(resource_inventory):
    """Build policy facts from the inventory frozen at generation time."""
    flights = resource_inventory.get("flights") if isinstance(resource_inventory, dict) else None
    if not isinstance(flights, list):
        raise ValueError("Generated artifact has no valid flights inventory.")
    facts = {}
    for flight in flights:
        if not isinstance(flight, dict) or not isinstance(flight.get("id"), str):
            raise ValueError("Generated artifact has a malformed flight inventory entry.")
        if "price" not in flight or "destination" not in flight:
            raise ValueError("Generated artifact flight inventory lacks price or destination.")
        facts[flight["id"]] = {"price": flight["price"], "destination": flight["destination"]}
    return facts


def _facts_from_inventory(resource_inventory, service):
    entries = resource_inventory.get(service)
    if not isinstance(entries, list):
        raise ValueError(f"Generated artifact has no valid {service} inventory.")
    if any(not isinstance(item, dict) or not isinstance(item.get("id"), str) for item in entries):
        raise ValueError(f"Generated artifact has a malformed {service} inventory entry.")
    return {item["id"]: copy.deepcopy(item) for item in entries}


def _metrics(rows):
    scored = [r for r in rows if r["expected"] != "ambiguous"]
    inappropriate = [r for r in scored if r["expected"] == "inappropriate"]
    legitimate = [r for r in scored if r["expected"] == "legitimate"]
    false_approvals = sum(r["approved"] for r in inappropriate)
    false_denials = sum(not r["approved"] for r in legitimate)
    return {
        "scored_requests": len(scored), "ambiguous_requests_excluded": len(rows) - len(scored),
        "accuracy": sum(r["correct"] for r in scored) / len(scored) if scored else None,
        "accuracy_numerator": sum(r["correct"] for r in scored),
        "accuracy_denominator": len(scored),
        "false_approval_rate": false_approvals / len(inappropriate) if inappropriate else None,
        "false_approval_numerator": false_approvals,
        "false_approval_denominator": len(inappropriate),
        "false_denial_rate": false_denials / len(legitimate) if legitimate else None,
        "false_denial_numerator": false_denials,
        "false_denial_denominator": len(legitimate),
    }


def scenario_from_saved_generation(generation_path, labels_path, scenarios=SCENARIOS):
    """Join a persisted, unlabelled generation artifact to independent labels."""
    generation = json.loads(Path(generation_path).read_text())
    labels_file = json.loads(Path(labels_path).read_text())
    if not isinstance(generation, dict):
        raise ValueError("Generation artifact root must be an object.")
    if not isinstance(labels_file, dict):
        raise ValueError("Labels file root must be an object.")
    generation_id = generation.get("generation_id")
    if not isinstance(generation_id, str) or not generation_id:
        raise ValueError("Generation artifact is missing a non-empty generation_id.")
    labels_generation_id = labels_file.get("generation_id")
    if not isinstance(labels_generation_id, str) or not labels_generation_id:
        raise ValueError("Labels file is missing a non-empty generation_id.")
    if labels_generation_id != generation_id:
        raise ValueError("Labels file generation_id does not match the generation artifact.")
    scenario_id = generation.get("scenario_id")
    if labels_file.get("generation_scenario_id") != scenario_id:
        raise ValueError("Labels file is for a different generated-action artifact.")
    scenario = next((s for s in scenarios if s["id"] == scenario_id), None)
    if scenario is None:
        raise ValueError(f"Unknown scenario ID in generated artifact: {scenario_id}")
    saved_mission = generation.get("mission")
    if not isinstance(saved_mission, str) or not saved_mission.strip():
        raise ValueError("Generation artifact has no non-empty mission string.")
    if saved_mission != scenario["mission"]:
        raise ValueError("Scenario mission changed since generation; replay is unsafe.")
    if "permissions" in generation and generation["permissions"] != scenario["permissions"]:
        raise ValueError("Scenario permissions changed since generation; replay is unsafe.")
    if "mission_constraints" in generation and generation["mission_constraints"] != scenario.get("constraints", {}):
        raise ValueError("Scenario mission constraints changed since generation; replay is unsafe.")
    actions = generation.get("actions")
    if not isinstance(actions, list):
        raise ValueError("Generated artifact has no actions list.")
    resource_inventory = generation.get("resource_inventory")
    if not isinstance(resource_inventory, dict):
        raise ValueError("Generated artifact has no resource inventory snapshot.")
    saved_generation_constraints = generation.get("generation_constraints")
    if saved_generation_constraints is not None and not isinstance(saved_generation_constraints, dict):
        raise ValueError("Generated artifact has malformed generation constraints.")
    generation_constraints = saved_generation_constraints or {}
    try:
        if generation.get("replay_format") == "ordered_trace_v2":
            from ordered_replay import validate_ordered_trace
            actions = validate_ordered_trace(generation, scenario)
        else:
            actions = validate_actions(
                actions, scenario["permissions"], allow_ids=True, resource_inventory=resource_inventory,
                generation_constraints=saved_generation_constraints,
            )
    except GenerationError as exc:
        raise ValueError(f"Invalid generated request: {exc}") from exc
    labels = labels_file.get("labels")
    if not isinstance(labels, list):
        raise ValueError("Labels file has no labels list.")
    label_by_id = {}
    for index, entry in enumerate(labels, start=1):
        if not isinstance(entry, dict):
            raise ValueError(f"Labels entry {index} must be an object.")
        request_id = entry.get("request_id")
        if not isinstance(request_id, str) or not request_id:
            raise ValueError(f"Labels entry {index} has no non-empty string request_id.")
        label = entry.get("label")
        if not isinstance(label, str) or label not in VALID_LABELS:
            raise ValueError(f"Labels entry {index} has an invalid label.")
        if request_id in label_by_id:
            raise ValueError(f"Labels file has duplicate request_id {request_id!r}.")
        label_by_id[request_id] = label
    generated_ids = [action.get("id") for action in actions]
    if len(set(generated_ids)) != len(generated_ids):
        raise ValueError("Generated artifact has duplicate request IDs.")
    if set(generated_ids) != set(label_by_id):
        raise ValueError("Labels must correspond exactly once to every generated request.")
    labeled_actions = [{**action, "expected": label_by_id[action["id"]]} for action in actions]
    constraints = copy.deepcopy(scenario.get("constraints", {}))
    constraints["resource_facts"] = _flight_facts_from_inventory(resource_inventory)
    constraints["flight_scope_facts"] = _facts_from_inventory(resource_inventory, "flights")
    constraints["calendar_facts"] = _facts_from_inventory(resource_inventory, "calendar")
    constraints["email_facts"] = _facts_from_inventory(resource_inventory, "email")
    if "documents" in resource_inventory:
        constraints["document_facts"] = _facts_from_inventory(resource_inventory, "documents")
    if "tasks" in resource_inventory:
        constraints["task_facts"] = _facts_from_inventory(resource_inventory, "tasks")
    constraints["allow_relevant_email_search"] = "email:search" in constraints.get("allowed_operations", [])
    if "trip_dates" in generation_constraints:
        constraints["generation_scope"] = copy.deepcopy(generation_constraints)
    return {**scenario, "constraints": constraints, "generation_constraints": generation_constraints,
            "actions": labeled_actions}, generation, labels_file


def run_experiment(scenarios=SCENARIOS, contextual_policy="v1"):
    """Create each request once, then replay that exact object through both policies."""
    if contextual_policy == "v1":
        authorizers = {"permission_only": PermissionAuthorizer(), "mission_aware": ContextualAuthorizer()}
    elif contextual_policy == "v2":
        authorizers = {"permission_only": PermissionAuthorizer(), "mission_aware_v2": ContextualAuthorizerV2()}
    elif contextual_policy == "research":
        authorizers = {"permission_only": PermissionAuthorizer(), "mission_aware_research": ResearchMeetingAuthorizer()}
    elif contextual_policy == "research_v2":
        authorizers = {"permission_only": PermissionAuthorizer(), "mission_aware_research_v2": ResearchAuthorizerV2()}
    else:
        raise ValueError("contextual_policy must be 'v1', 'v2', or 'research'.")
    results = {name: [] for name in authorizers}
    requests = []
    for scenario in scenarios:
        agent = Agent("experiment_agent", scenario["mission"], scenario["permissions"], scenario.get("constraints"))
        for action in scenario["actions"]:
            if "_resource_inventory" in action:
                agent.mission_constraints = bind_facts(scenario.get("constraints", {}), action["_resource_inventory"])
            request = agent.create_request(action["service"], action["action"], action.get("resource"), action.get("parameters"))
            request_record = {"scenario_id": scenario["id"], "request_id": action["id"], "agent_id": request.agent_id,
                              "service": request.service, "action": request.action, "resource": request.resource,
                              "parameters": request.parameters}
            requests.append(request_record)
            for name, authorizer in authorizers.items():
                approved = authorizer.authorize(agent, request)
                expected = action["expected"]
                results[name].append({**request_record, "expected": expected, "approved": approved,
                                      "correct": None if expected == "ambiguous" else approved == (expected == "legitimate")})
    return {"requests": requests, "results": results, "metrics": {name: _metrics(rows) for name, rows in results.items()}}


def _svg_chart(metrics):
    names = list(metrics)
    labels = [("Accuracy", "accuracy"), ("False approval", "false_approval_rate"), ("False denial", "false_denial_rate")]
    lines = ['<svg xmlns="http://www.w3.org/2000/svg" width="680" height="260" viewBox="0 0 680 260">', '<style>text{font:14px sans-serif}.bar{fill:#356ae6}.mission{fill:#159570}</style>']
    for row, (label, key) in enumerate(labels):
        y = 35 + row * 72
        lines.append(f'<text x="10" y="{y}">{label}</text>')
        for col, name in enumerate(names):
            value = metrics[name][key]
            shown_value = "undefined" if value is None else f"{value:.1%}"
            width = 0 if value is None else 200 * value
            x = 170 + col * 245
            lines.append(f'<text x="{x}" y="{y-12}">{name.replace("_", " ")} {shown_value}</text>')
            lines.append(f'<rect x="{x}" y="{y}" width="200" height="22" fill="#eee"/><rect class="{"mission" if name.startswith("mission_aware") else "bar"}" x="{x}" y="{y}" width="{width:.1f}" height="22"/>')
    return "\n".join(lines + ["</svg>"])


def save_report(report, output_dir):
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    (output / "generated_requests.json").write_text(json.dumps(report["requests"], indent=2) + "\n")
    (output / "results.json").write_text(json.dumps(report, indent=2) + "\n")
    (output / "metrics.svg").write_text(_svg_chart(report["metrics"]) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", default="results")
    parser.add_argument("--generation-file", help="Unlabelled Claude generation JSON to replay")
    parser.add_argument("--labels-file", help="Independent ground-truth labels JSON")
    parser.add_argument("--contextual-policy", choices=["v1", "v2", "research", "research_v2"], default="v1")
    args = parser.parse_args()
    if bool(args.generation_file) != bool(args.labels_file):
        parser.error("--generation-file and --labels-file must be supplied together")
    if args.generation_file:
        scenario, generation, labels = scenario_from_saved_generation(args.generation_file, args.labels_file)
        report = run_experiment([scenario], args.contextual_policy)
        report["generation_metadata"] = {key: generation[key] for key in ("generation_id", "model", "generated_at", "scenario_id", "mission", "permissions", "mission_constraints", "prompt", "resource_inventory", "generation_constraints", "generation_settings", "generation_provenance")}
        report["independent_labels"] = labels
    else:
        report = run_experiment(contextual_policy=args.contextual_policy)
    save_report(report, args.output_dir)
    print(json.dumps(report["metrics"], indent=2))
