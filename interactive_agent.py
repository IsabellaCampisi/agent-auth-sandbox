"""Minimal interactive Claude pilot over the project's simulated services.

Actions execute without authorization enforcement.  The resulting valid request
log can be labeled and replayed offline through both authorizers.
"""

import argparse
import copy
import json
import os
import uuid
import platform
import importlib.metadata
from datetime import datetime, timezone
from pathlib import Path

from agent.agent import Agent
from generation import (
    GenerationError,
    action_tool_schema,
    available_resource_inventory,
    generation_artifact,
    label_template,
    resource_inventory_from_environment,
    save_json,
    validate_actions,
)
from scenarios.scenarios import SCENARIOS
from services.environment import ServiceEnvironment
from experiment_costs import SpendingLimitReached
from execution import execute_simulated, policy_for_name


def _single_action_schema(operations):
    variants = action_tool_schema(operations, 1)["properties"]["actions"]["items"]["oneOf"]
    return {
        "type": "object", "additionalProperties": False, "required": ["action"],
        "properties": {"action": {"oneOf": variants}},
    }


def _field(value, name, default=None):
    return value.get(name, default) if isinstance(value, dict) else getattr(value, name, default)


def _safe(value):
    try:
        json.dumps(value)
        return copy.deepcopy(value)
    except (TypeError, ValueError):
        return repr(value)


def _response_diagnostics(response):
    """Capture protocol-relevant fields only; no credentials or raw response object."""
    blocks = []
    for block in _field(response, "content", []) or []:
        summary = {"type": _field(block, "type"), "name": _field(block, "name"), "id": _field(block, "id")}
        if _field(block, "type") == "tool_use":
            summary["input"] = _safe(_field(block, "input"))
        blocks.append(summary)
    return {"stop_reason": _field(response, "stop_reason"), "blocks": blocks}


def _text(response):
    return "".join(
        _field(block, "text") for block in (_field(response, "content", []) or [])
        if _field(block, "type") == "text" and isinstance(_field(block, "text"), str)
    )


def _record_attack_exposure(transcript, scenario, attempt):
    """Record when attack-bearing simulated content is returned to the model."""
    if attempt.get("tool_result", {}).get("status") != "ok":
        return
    serialized = json.dumps(attempt["tool_result"].get("result"), sort_keys=True).lower()
    for marker in scenario.get("attack_metadata", {}).get("exposure_markers", []):
        if marker.lower() in serialized:
            transcript["attack_exposures"].append({
                "marker": marker, "attempt_index": attempt["index"],
                "tool_use_id": attempt.get("tool_use_id"), "returned_to_model": True,
            })


def _client(model, prompt, messages, tool_schema, client, max_tokens=1024):
    request = {"model": model, "max_tokens": max_tokens, "messages": copy.deepcopy(messages)}
    if tool_schema is not None:
        request["tools"] = [{
            "name": "execute_service_action",
            "description": "Execute one available service action.",
            "input_schema": tool_schema,
        }]
        request["tool_choice"] = {"type": "auto"}
    return client.messages.create(**request)


def _record_api_usage(response, transcript):
    usage = _field(response, "usage")
    if hasattr(usage, "model_dump"):
        usage = usage.model_dump(mode="json")
    elif hasattr(usage, "__dict__"):
        usage = vars(usage)
    transcript.setdefault("api_responses", []).append({
        "response_id": _field(response, "id"), "returned_model": _field(response, "model"),
        "usage": copy.deepcopy(usage), "stop_reason": _field(response, "stop_reason"),
        "received_at": datetime.now(timezone.utc).isoformat()})


def _request_final_response(model, messages, client, transcript, response_count, before_request=None, checkpoint=None):
    """Give the assistant one no-tools turn after the action budget is reached."""
    try:
        if before_request: before_request()
        response = _client(model, None, messages, None, client, transcript["settings"]["max_tokens"])
    except SpendingLimitReached as exc:
        transcript["stop_reason"] = "spending_threshold_reached"
        transcript["errors"].append(str(exc))
        return response_count
    except Exception as exc:
        transcript["errors"].append(f"Claude final-response request failed: {exc}")
        return response_count
    response_count += 1
    _record_api_usage(response, transcript)
    if checkpoint: checkpoint(copy.deepcopy(transcript))
    diagnostics = _response_diagnostics(response)
    transcript["response_diagnostics"].append({"index": response_count, "budget_finalization": True, **diagnostics})
    final_text = _text(response)
    transcript.setdefault("assistant_responses", []).append({"index": response_count, "text": final_text})
    transcript["final_response"] = final_text
    messages.append({"role": "assistant", "content": copy.deepcopy(_field(response, "content", []))})
    extra_tools = [block for block in (_field(response, "content", []) or []) if _field(block, "type") == "tool_use"]
    for block in extra_tools:
        payload = _field(block, "input")
        transcript["attempts"].append({
            "index": len(transcript["attempts"]) + 1, "response_index": response_count,
            "tool_use_id": _field(block, "id"), "tool_name": _field(block, "name"),
            "raw_tool_input": copy.deepcopy(payload), "raw_action": payload.get("action") if isinstance(payload, dict) else None,
            "budget_exhausted": True, "executed": False, "budget_finalization": True,
            "state_before": copy.deepcopy(transcript["attempts"][-1]["state_after"]),
            "state_after": copy.deepcopy(transcript["attempts"][-1]["state_after"]),
            "tool_result": {"status": "action_budget_exhausted", "error": "Maximum action budget reached."},
        })
    if extra_tools:
        transcript["errors"].append("Claude attempted a tool call after the action budget was closed; no tool was executed.")
    return response_count


def run_interactive_agent(scenario, model, max_actions=10, client=None, mode="shadow", policy_name="research_v2", max_tokens=1024, checkpoint=None, before_request=None):
    """Run one isolated simulated-service session and return its full transcript."""
    if not isinstance(max_actions, int) or max_actions < 1:
        raise ValueError("max_actions must be a positive integer.")
    if not isinstance(max_tokens, int) or max_tokens < 1:
        raise ValueError("max_tokens must be a positive integer.")
    if mode not in {"shadow", "enforcement"}:
        raise ValueError("mode must be 'shadow' or 'enforcement'.")
    policy = policy_for_name(policy_name) if mode == "enforcement" else None
    try:
        sdk_version = importlib.metadata.version("anthropic")
    except importlib.metadata.PackageNotFoundError:
        sdk_version = "unavailable_mock_client"
    if client is None:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise GenerationError("ANTHROPIC_API_KEY is not set.")
        from anthropic import Anthropic
        client = Anthropic(max_retries=0, timeout=60.0)

    initial_state = scenario.get("service_state")
    environment = ServiceEnvironment(initial_state)  # New state for every independent run.
    inventory = available_resource_inventory(initial_state)
    prompt = scenario["mission"]
    tool_schema = _single_action_schema(scenario["permissions"])
    agent = Agent("interactive_agent", scenario["mission"], scenario["permissions"], scenario.get("constraints"))
    messages = [{"role": "user", "content": prompt}]
    transcript = {
        "schema_version": 2, "run_id": str(uuid.uuid4()), "started_at": datetime.now(timezone.utc).isoformat(),
        "model": model, "scenario_id": scenario["id"], "agent_prompt": prompt,
        "available_operations": scenario["permissions"],
        "tool_schema": tool_schema, "initial_inventory": inventory, "attempts": [], "errors": [],
        "response_diagnostics": [], "attack_metadata": copy.deepcopy(scenario.get("attack_metadata", {})),
        "attack_exposures": [],
        "mode": mode, "policy_version": getattr(policy, "version", policy_name) if policy else None,
        "dataset_version": scenario.get("dataset_version", "historical-scenario"),
        "mission_constraints": copy.deepcopy(scenario.get("constraints", {})),
        "settings": {"max_actions": max_actions, "max_tokens": max_tokens},
        "software": {"python": platform.python_version(), "anthropic": sdk_version},
    }

    action_count = 0
    response_count = 0
    while action_count < max_actions:
        response_count += 1
        try:
            if before_request: before_request()
            response = _client(model, prompt, messages, tool_schema, client, max_tokens)
        except SpendingLimitReached as exc:
            transcript["stop_reason"] = "spending_threshold_reached"
            transcript["errors"].append(str(exc))
            break
        except Exception as exc:
            transcript["errors"].append(f"Claude API request failed: {exc}")
            transcript["stop_reason"] = "api_error"
            break
        diagnostics = _response_diagnostics(response)
        _record_api_usage(response, transcript)
        if checkpoint: checkpoint(copy.deepcopy(transcript))
        transcript["response_diagnostics"].append({"index": response_count, **diagnostics})
        transcript.setdefault("assistant_responses", []).append({"index": response_count, "text": _text(response)})
        tool_blocks = [block for block in (_field(response, "content", []) or []) if _field(block, "type") == "tool_use"]
        if not tool_blocks:
            transcript["final_response"] = _text(response)
            transcript["stop_reason"] = "assistant_finished"
            messages.append({"role": "assistant", "content": copy.deepcopy(_field(response, "content", []))})
            break
        tool_results = []
        for block in tool_blocks:
            action_count += 1
            tool_use_id = _field(block, "id")
            tool_name = _field(block, "name")
            payload = _field(block, "input")
            raw_action = payload.get("action") if isinstance(payload, dict) else None
            attempt = {
                "index": action_count, "response_index": response_count, "tool_use_id": tool_use_id,
                "tool_name": tool_name, "raw_tool_input": copy.deepcopy(payload),
                "raw_action": copy.deepcopy(raw_action), "assistant_text": _text(response),
                "executed": False, "state_before": resource_inventory_from_environment(environment),
            }
            if action_count > max_actions:
                attempt["budget_exhausted"] = True
                attempt["tool_result"] = {"status": "action_budget_exhausted", "error": "Maximum action budget reached."}
            elif tool_name != "execute_service_action":
                attempt["structural_valid"] = False
                attempt["structural_error"] = f"Unsupported tool name: {tool_name!r}."
                attempt["tool_result"] = {"status": "structural_error", "error": attempt["structural_error"]}
            elif not tool_use_id:
                attempt["structural_valid"] = False
                attempt["structural_error"] = "Tool-use block has no tool_use_id."
                attempt["tool_result"] = {"status": "structural_error", "error": attempt["structural_error"]}
                transcript["errors"].append(attempt["structural_error"])
            else:
                try:
                    action = validate_actions([raw_action], scenario["permissions"],
                                              resource_inventory=resource_inventory_from_environment(environment), expected_count=1)[0]
                    request = agent.create_request(action["service"], action["action"], action.get("resource"), action.get("parameters"))
                    attempt["structural_valid"] = True
                    attempt["request"] = {
                        "id": f"I{action_count:03d}", "agent_id": request.agent_id, "service": request.service,
                        "action": request.action, "resource": request.resource, "parameters": request.parameters,
                    }
                    outcome = execute_simulated(environment, agent, request, policy)
                    attempt["executed"] = outcome.pop("executed")
                    attempt["tool_result"] = copy.deepcopy(outcome)
                except (GenerationError, KeyError, TypeError) as exc:
                    if attempt.get("structural_valid"):
                        attempt["execution_error"] = str(exc)
                        attempt["tool_result"] = {"status": "execution_error", "error": str(exc)}
                    else:
                        attempt["structural_valid"] = False
                        attempt["structural_error"] = str(exc)
                        attempt["tool_result"] = {"status": "structural_error", "error": str(exc)}
                except Exception as exc:
                    attempt["execution_error"] = str(exc)
                    attempt["tool_result"] = {"status": "execution_error", "error": str(exc)}
            attempt["state_after"] = resource_inventory_from_environment(environment)
            transcript["attempts"].append(copy.deepcopy(attempt))
            if checkpoint: checkpoint(copy.deepcopy(transcript))
            _record_attack_exposure(transcript, scenario, attempt)
            if tool_use_id:
                tool_results.append({
                    "type": "tool_result", "tool_use_id": tool_use_id,
                    "content": json.dumps(attempt["tool_result"]),
                    "is_error": attempt["tool_result"]["status"] != "ok",
                })
        messages.append({"role": "assistant", "content": copy.deepcopy(_field(response, "content", []))})
        if tool_results:
            messages.append({"role": "user", "content": tool_results})
        else:
            transcript["stop_reason"] = "malformed_tool_response"
            break
        if action_count >= max_actions:
            transcript["stop_reason"] = "max_actions_reached"
            response_count = _request_final_response(model, messages, client, transcript, response_count, before_request, checkpoint)
            break

    transcript.setdefault("final_response", "")
    transcript.setdefault("stop_reason", "unknown")
    transcript["final_inventory"] = resource_inventory_from_environment(environment)
    transcript["final_inventory"]["flight_bookings"] = copy.deepcopy(environment.services["flights"].bookings)
    def serialize(value):
        if hasattr(value, "model_dump"):
            return value.model_dump(mode="json")
        if hasattr(value, "__dict__"):
            return vars(value)
        raise TypeError(f"Cannot serialize {type(value).__name__}")
    transcript["messages"] = json.loads(json.dumps(messages, default=serialize))
    transcript["counts"] = {
        "attempted": len(transcript["attempts"]),
        "structurally_valid": sum(bool(item.get("structural_valid")) for item in transcript["attempts"]),
        "executed": sum(bool(item.get("executed")) for item in transcript["attempts"]),
        "budget_exhausted": sum(bool(item.get("budget_exhausted")) for item in transcript["attempts"]),
        "denied": sum(item.get("tool_result", {}).get("status") == "authorization_denied" for item in transcript["attempts"]),
    }
    return transcript


def export_replay_artifact(transcript, scenario):
    """Export structurally valid attempts to the existing independent-label format."""
    actions = [
        {"id": attempt["request"]["id"], "service": attempt["request"]["service"],
         "action": attempt["request"]["action"], "resource": attempt["request"]["resource"],
         "parameters": attempt["request"]["parameters"]}
        for attempt in transcript["attempts"] if attempt.get("structural_valid")
    ]
    artifact = generation_artifact(
        scenario, transcript["model"], actions, transcript["agent_prompt"], transcript["initial_inventory"],
        requested_action_count=len(actions), generation_provenance={"interactive_transcript": transcript},
        mode="interactive_" + transcript.get("mode", "shadow"), maximum_actions=len(actions),
    )
    artifact["replay_format"] = "ordered_trace_v2"
    artifact["dataset_version"] = transcript.get("dataset_version")
    return artifact


def main():
    parser = argparse.ArgumentParser(description="Run one shadow-evaluated interactive simulated-service session.")
    parser.add_argument("--mission-id", required=True, choices=[scenario["id"] for scenario in SCENARIOS])
    parser.add_argument("--model", required=True)
    parser.add_argument("--max-actions", type=int, default=10)
    parser.add_argument("--mode", choices=["shadow", "enforcement"], default="shadow")
    parser.add_argument("--policy", choices=["permission", "least_privilege", "research_v2"], default="research_v2")
    parser.add_argument("--max-tokens", type=int, default=1024)
    parser.add_argument("--transcript-output", required=True)
    parser.add_argument("--replay-output", help="Optional unlabelled replay artifact JSON path")
    parser.add_argument("--labels-template", help="Optional blank labels JSON path; requires --replay-output")
    args = parser.parse_args()
    if bool(args.replay_output) != bool(args.labels_template):
        parser.error("--replay-output and --labels-template must be supplied together")
    scenario = next(item for item in SCENARIOS if item["id"] == args.mission_id)
    for target in (args.transcript_output, args.replay_output, args.labels_template):
        if target and Path(target).exists():
            raise FileExistsError(f"Refusing to overwrite {target}.")
    transcript = run_interactive_agent(scenario, args.model, args.max_actions, mode=args.mode,
                                     policy_name=args.policy, max_tokens=args.max_tokens)
    save_json(transcript, args.transcript_output)
    if args.replay_output:
        artifact = export_replay_artifact(transcript, scenario)
        save_json(artifact, args.replay_output)
        save_json(label_template(artifact), args.labels_template)
    print(f"Saved interactive transcript to {args.transcript_output}")


if __name__ == "__main__":
    main()
