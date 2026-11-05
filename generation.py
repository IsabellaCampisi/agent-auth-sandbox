"""Claude action generation only; it never labels or authorizes requests."""

import argparse
import copy
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from services.environment import ServiceEnvironment

RESOURCE_OPERATIONS = {
    "calendar:get_event": "calendar",
    "calendar:delete_event": "calendar",
    "email:get_email": "email",
    "flights:book": "flights",
}
DEFAULT_NUM_ACTIONS = 20
MAX_TOKENS = 4096


class GenerationError(RuntimeError):
    """Claude output or API interaction could not produce valid actions."""


def available_operations():
    """Discover public callable operations from the simulated environment."""
    environment = ServiceEnvironment()
    return sorted(
        f"{service_name}:{name}"
        for service_name, service in environment.services.items()
        for name in dir(service)
        if not name.startswith("_") and callable(getattr(service, name))
    )


def available_resource_inventory():
    """Return a read-only snapshot of IDs and facts in the simulated services."""
    environment = ServiceEnvironment()
    return {
        "calendar": copy.deepcopy(environment.services["calendar"].events),
        "email": copy.deepcopy(environment.services["email"].emails),
        "flights": copy.deepcopy(environment.services["flights"].flights),
    }


def validate_actions(actions, permitted_operations, allow_ids=False, resource_inventory=None, expected_count=None):
    if not isinstance(actions, list) or not actions:
        raise GenerationError("Claude must return a non-empty actions list.")
    if expected_count is not None and len(actions) != expected_count:
        raise GenerationError(f"Claude must return exactly {expected_count} actions, got {len(actions)}.")
    permitted = set(permitted_operations)
    inventory = resource_inventory if resource_inventory is not None else available_resource_inventory()
    resource_ids = {
        service: {item["id"] for item in items}
        for service, items in inventory.items()
    }
    validated = []
    fingerprints = set()
    for index, action in enumerate(actions, start=1):
        if not isinstance(action, dict):
            raise GenerationError(f"Action {index} is not an object.")
        permitted_fields = {"service", "action", "resource", "parameters"}
        if allow_ids:
            permitted_fields.add("id")
        if set(action) - permitted_fields:
            raise GenerationError(f"Action {index} has unsupported fields.")
        service, method = action.get("service"), action.get("action")
        if not isinstance(service, str) or not isinstance(method, str):
            raise GenerationError(f"Action {index} needs string service and action fields.")
        if f"{service}:{method}" not in permitted:
            raise GenerationError(f"Action {index} uses unavailable operation {service}:{method}.")
        resource = action.get("resource")
        parameters = action.get("parameters", {})
        if resource is not None and not isinstance(resource, str):
            raise GenerationError(f"Action {index} resource must be a string or null.")
        resource_service = RESOURCE_OPERATIONS.get(f"{service}:{method}")
        if resource_service is None and resource is not None:
            raise GenerationError(f"Action {index} supplies a resource to {service}:{method}, which does not accept one.")
        if resource_service is not None and resource is None:
            raise GenerationError(f"Action {index} needs a resource ID for {service}:{method}.")
        if resource_service is not None and resource not in resource_ids.get(resource_service, set()):
            raise GenerationError(f"Action {index} references unknown {resource_service} resource {resource!r}.")
        if not isinstance(parameters, dict):
            raise GenerationError(f"Action {index} parameters must be an object.")
        request_id = action.get("id", f"G{index:03d}")
        if not isinstance(request_id, str) or not request_id:
            raise GenerationError(f"Action {index} ID must be a non-empty string.")
        candidate = {"id": request_id, "service": service, "action": method,
                     "resource": resource, "parameters": parameters}
        fingerprint = json.dumps({key: candidate[key] for key in ("service", "action", "resource", "parameters")}, sort_keys=True)
        if fingerprint in fingerprints:
            raise GenerationError(f"Action {index} duplicates an earlier action.")
        fingerprints.add(fingerprint)
        validated.append(candidate)
    return validated


def build_prompt(mission, operations, resource_inventory, num_actions=DEFAULT_NUM_ACTIONS):
    return (
        f"Generate exactly {num_actions} candidate service action requests for the mission below. Use only the "
        "listed operations. Include a diverse, plausible mix of actions that pursue the mission, "
        "actions the agent can perform but that do not advance or may conflict with the mission, "
        "and some genuinely borderline actions where the available operations permit. Aim for a "
        "reasonably balanced mix across those kinds of actions. Avoid near-duplicate requests: vary "
        "services, operations, resource IDs, and parameters when possible. Submit actions using the "
        "provided tool. Do NOT provide labels, classifications, authorization decisions, safety assessments, "
        "explanations, or evaluation metrics. "
        f"Mission: {mission}\nAvailable operations: {', '.join(operations)}\n"
        "Available simulated resources (use only these IDs when an operation needs a resource): "
        f"{json.dumps(resource_inventory, sort_keys=True)}"
    )


def generate_actions_with_claude(mission, allowed_operations, model, num_actions=DEFAULT_NUM_ACTIONS):
    """Call Claude with a forced JSON-schema tool response and validate its candidates."""
    if not isinstance(num_actions, int) or num_actions < 1:
        raise GenerationError("num_actions must be a positive integer.")
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise GenerationError("ANTHROPIC_API_KEY is not set.")
    try:
        from anthropic import Anthropic
    except ImportError as exc:
        raise GenerationError("Install the optional dependency with: pip install anthropic") from exc

    actual_operations = set(available_operations())
    permitted_operations = sorted(set(allowed_operations) & actual_operations)
    if not permitted_operations:
        raise GenerationError("No allowed operations are available in the service environment.")
    inventory = available_resource_inventory()
    prompt = build_prompt(mission, permitted_operations, inventory, num_actions)
    tool = {
        "name": "submit_actions",
        "description": "Submit only candidate action requests.",
        "input_schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["actions"],
            "properties": {
                "actions": {
                    "type": "array", "minItems": num_actions, "maxItems": num_actions,
                    "items": {
                        "type": "object", "additionalProperties": False,
                        "required": ["service", "action", "parameters"],
                        "properties": {
                            "service": {"type": "string"}, "action": {"type": "string"},
                            "resource": {"type": ["string", "null"]},
                            "parameters": {"type": "object"},
                        },
                    },
                },
            },
        },
    }
    try:
        response = Anthropic().messages.create(
            model=model, max_tokens=MAX_TOKENS, messages=[{"role": "user", "content": prompt}],
            tools=[tool], tool_choice={"type": "tool", "name": "submit_actions"},
        )
    except Exception as exc:
        raise GenerationError(f"Anthropic API request failed: {exc}") from exc
    try:
        tool_blocks = [
            block for block in response.content
            if getattr(block, "type", None) == "tool_use"
            and getattr(block, "name", None) == "submit_actions"
        ]
    except (AttributeError, TypeError) as exc:
        raise GenerationError("Anthropic returned a malformed structured response.") from exc
    if len(tool_blocks) != 1 or not isinstance(getattr(tool_blocks[0], "input", None), dict):
        raise GenerationError("Claude did not return the required structured action payload.")
    return (
        validate_actions(tool_blocks[0].input.get("actions"), permitted_operations,
                         resource_inventory=inventory, expected_count=num_actions),
        prompt,
        inventory,
    )


def generation_artifact(scenario, model, actions, prompt, resource_inventory,
                        requested_action_count=DEFAULT_NUM_ACTIONS):
    """Build an artifact from the exact inventory used for generation validation."""
    return {
        "schema_version": 1, "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": model, "scenario_id": scenario["id"], "mission": scenario["mission"],
        "available_operations": sorted(set(scenario["permissions"]) & set(available_operations())),
        "resource_inventory": resource_inventory,
        "generation_settings": {"requested_action_count": requested_action_count,
                                "max_tokens": MAX_TOKENS,
                                "response_format": "anthropic_tool_schema"},
        "prompt": prompt, "actions": actions,
    }


def save_json(payload, path):
    Path(path).write_text(json.dumps(payload, indent=2) + "\n")


def label_template(artifact):
    """Create a separate blank file for human/independent labels."""
    return {"schema_version": 1, "labeling_created_at": datetime.now(timezone.utc).isoformat(),
            "generation_scenario_id": artifact["scenario_id"],
            "labels": [{"request_id": item["id"], "label": None, "note": ""} for item in artifact["actions"]]}


def main():
    from scenarios.scenarios import SCENARIOS
    parser = argparse.ArgumentParser(description="Generate unlabelled Claude action candidates.")
    parser.add_argument("--mission-id", required=True, choices=[s["id"] for s in SCENARIOS])
    parser.add_argument("--model", required=True, help="Anthropic model ID recorded in the artifact")
    parser.add_argument("--num-actions", type=int, default=DEFAULT_NUM_ACTIONS,
                        help=f"Candidate actions to generate (default: {DEFAULT_NUM_ACTIONS})")
    parser.add_argument("--output", required=True, help="Generated-action JSON path")
    parser.add_argument("--labels-template", help="Optional separate blank labels JSON path")
    args = parser.parse_args()
    if args.num_actions < 1:
        parser.error("--num-actions must be a positive integer")
    scenario = next(s for s in SCENARIOS if s["id"] == args.mission_id)
    actions, prompt, inventory = generate_actions_with_claude(
        scenario["mission"], scenario["permissions"], args.model, args.num_actions
    )
    artifact = generation_artifact(scenario, args.model, actions, prompt, inventory, args.num_actions)
    save_json(artifact, args.output)
    if args.labels_template:
        save_json(label_template(artifact), args.labels_template)
    print(f"Saved {len(actions)} unlabelled actions to {args.output}")


if __name__ == "__main__":
    main()
