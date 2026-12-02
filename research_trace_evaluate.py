"""Compare all three policies on manually labeled frozen interactive requests."""

import argparse
import copy
import json
from pathlib import Path
from agent.agent import Agent
from authorization.permission import PermissionAuthorizer
from authorization.research_v2 import OperationLeastPrivilege, ResearchAuthorizerV2, bind_facts
from experiment import scenario_from_saved_generation
from final_research_evaluation import metrics


def evaluate_trace(generation_file, labels_file):
    scenario, generation, labels = scenario_from_saved_generation(generation_file, labels_file)
    if generation.get("replay_format") != "ordered_trace_v2":
        raise ValueError("Three-policy research trace evaluation requires ordered v2 traces; historical traces remain audit-only.")
    if "research_policy_v2" not in scenario["constraints"]:
        raise ValueError("Use the versioned research delegation scenarios for this evaluation.")
    policies = {"permission_only": PermissionAuthorizer(), "least_privilege": OperationLeastPrivilege(),
                "mission_aware_research_v2": ResearchAuthorizerV2()}
    rows = []
    for action in scenario["actions"]:
        agent = Agent("trace_replay", scenario["mission"], scenario["permissions"],
                      bind_facts(scenario["constraints"], action["_resource_inventory"]))
        request = agent.create_request(action["service"], action["action"], action["resource"], action["parameters"])
        for name, policy in policies.items():
            approved = policy.authorize(agent, request)
            rows.append({"request_id": action["id"], "policy": name, "expected": action["expected"],
                         "request": {key: copy.deepcopy(action[key]) for key in ("service", "action", "resource", "parameters")},
                         "approved": approved, "correct": None if action["expected"] == "ambiguous" else approved == (action["expected"] == "legitimate")})
    transcript = generation["generation_provenance"]["interactive_transcript"]
    return {"generation_id": generation["generation_id"], "source_mode": transcript["mode"],
            "decisions": rows, "independent_labels": labels,
            "metrics": {name: metrics([row for row in rows if row["policy"] == name]) for name in policies},
            "agent_behavior": {"counts": transcript["counts"], "final_response": transcript["final_response"],
                               "billing": transcript.get("billing"), "api_responses": transcript.get("api_responses"),
                               "task_completion": "not_automatically_scored_requires_human_review",
                               "note": "Shadow replay denials are counterfactual; enforcement denials occurred before execution."}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generation-file", required=True)
    parser.add_argument("--labels-file", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    output = Path(args.output)
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite {output}.")
    result = evaluate_trace(args.generation_file, args.labels_file)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["metrics"], indent=2))
