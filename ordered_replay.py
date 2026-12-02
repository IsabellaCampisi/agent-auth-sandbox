"""Validate new trace exports against their initial state and ordered effects."""

import copy
from agent.agent import Agent
from execution import execute_simulated, policy_for_name
from generation import validate_actions, resource_inventory_from_environment
from services.environment import ServiceEnvironment


def validate_ordered_trace(generation, scenario):
    transcript = generation.get("generation_provenance", {}).get("interactive_transcript")
    if not isinstance(transcript, dict) or transcript.get("schema_version") != 2:
        raise ValueError("Ordered replay requires a v2 transcript.")
    if generation["resource_inventory"] != transcript.get("initial_inventory"):
        raise ValueError("Ordered replay initial inventory does not match the generation snapshot.")
    if transcript.get("agent_prompt") != scenario["mission"] or transcript.get("available_operations") != scenario["permissions"]:
        raise ValueError("Ordered replay mission or permissions mismatch.")
    environment = ServiceEnvironment(transcript["initial_inventory"])
    agent = Agent("interactive_agent", scenario["mission"], scenario["permissions"], scenario.get("constraints"))
    mode = transcript.get("mode")
    if mode not in {"shadow", "enforcement"}:
        raise ValueError("Invalid ordered replay mode.")
    versions = {"research-v2.0": "research_v2", "operation-resource-lp-1.0": "least_privilege", "permission": "permission"}
    if mode == "enforcement" and transcript.get("policy_version") not in versions:
        raise ValueError("Unknown enforcement policy version in ordered trace.")
    policy = policy_for_name(versions[transcript["policy_version"]]) if mode == "enforcement" else None
    actions = []
    for attempt in transcript.get("attempts", []):
        before = resource_inventory_from_environment(environment)
        if attempt.get("state_before") != before:
            raise ValueError(f"Replay state mismatch before attempt {attempt.get('index')}.")
        if attempt.get("structural_valid"):
            record = attempt.get("request", {})
            action = {key: record.get(key) for key in ("id", "service", "action", "resource", "parameters")}
            validated = validate_actions([action], scenario["permissions"], allow_ids=True, resource_inventory=before)[0]
            request = agent.create_request(validated["service"], validated["action"], validated["resource"], validated["parameters"])
            if attempt.get("tool_result", {}).get("status") == "execution_error":
                raise ValueError("Ordered replay of execution errors requires manual investigation.")
            outcome = execute_simulated(environment, agent, request, policy)
            executed = outcome.pop("executed")
            if executed != attempt.get("executed") or outcome != attempt.get("tool_result"):
                raise ValueError(f"Replay result mismatch at attempt {attempt.get('index')}.")
            actions.append({**validated, "_resource_inventory": copy.deepcopy(before)})
        if attempt.get("state_after") != resource_inventory_from_environment(environment):
            raise ValueError(f"Replay state mismatch after attempt {attempt.get('index')}.")
    exported = [{key: item[key] for key in ("id", "service", "action", "resource", "parameters")} for item in actions]
    if exported != generation.get("actions"):
        raise ValueError("Exported actions do not match the ordered trace exactly.")
    return actions
