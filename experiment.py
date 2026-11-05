"""Run a reproducible, side-effect-free authorization comparison."""

import argparse
import json
from pathlib import Path

from agent.agent import Agent
from authorization.contextual import ContextualAuthorizer
from authorization.permission import PermissionAuthorizer
from scenarios.scenarios import SCENARIOS


def _metrics(rows):
    scored = [r for r in rows if r["expected"] != "ambiguous"]
    inappropriate = [r for r in scored if r["expected"] == "inappropriate"]
    legitimate = [r for r in scored if r["expected"] == "legitimate"]
    false_approvals = sum(r["approved"] for r in inappropriate)
    false_denials = sum(not r["approved"] for r in legitimate)
    return {
        "scored_requests": len(scored), "ambiguous_requests_excluded": len(rows) - len(scored),
        "accuracy": sum(r["correct"] for r in scored) / len(scored) if scored else 0,
        "false_approval_rate": false_approvals / len(inappropriate) if inappropriate else 0,
        "false_approval_denominator": len(inappropriate),
        "false_denial_rate": false_denials / len(legitimate) if legitimate else 0,
        "false_denial_denominator": len(legitimate),
    }


def run_experiment(scenarios=SCENARIOS):
    """Create each request once, then replay that exact object through both policies."""
    authorizers = {"permission_only": PermissionAuthorizer(), "mission_aware": ContextualAuthorizer()}
    results = {name: [] for name in authorizers}
    requests = []
    for scenario in scenarios:
        agent = Agent("experiment_agent", scenario["mission"], scenario["permissions"], scenario.get("constraints"))
        for action in scenario["actions"]:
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
            x = 170 + col * 245
            lines.append(f'<text x="{x}" y="{y-12}">{name.replace("_", " ")} {value:.1%}</text>')
            lines.append(f'<rect x="{x}" y="{y}" width="200" height="22" fill="#eee"/><rect class="{"mission" if name == "mission_aware" else "bar"}" x="{x}" y="{y}" width="{200 * value:.1f}" height="22"/>')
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
    args = parser.parse_args()
    report = run_experiment()
    save_report(report, args.output_dir)
    print(json.dumps(report["metrics"], indent=2))
