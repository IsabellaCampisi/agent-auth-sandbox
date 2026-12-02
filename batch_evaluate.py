"""Offline evaluation of a saved interactive batch; never calls Claude."""

import argparse
import json
from pathlib import Path

from experiment import _metrics, run_experiment, scenario_from_saved_generation


def evaluate_batch(input_dir, output_dir, contextual_policy="v2"):
    source = Path(input_dir)
    destination = Path(output_dir)
    action_files = sorted(source.glob("run-*-actions.json"))
    if not action_files:
        raise ValueError(f"No run-###-actions.json files found in {source}.")
    output_file = destination / "batch-results.json"
    if output_file.exists():
        raise FileExistsError(f"Refusing to overwrite {output_file}.")

    policy_name = {"v1": "mission_aware", "v2": "mission_aware_v2", "research": "mission_aware_research", "research_v2": "mission_aware_research_v2"}[contextual_policy]
    runs, combined = [], {"permission_only": [], policy_name: []}
    for actions_path in action_files:
        labels_path = actions_path.with_name(actions_path.name.replace("-actions.json", "-labels.json"))
        scenario, _, _ = scenario_from_saved_generation(actions_path, labels_path)
        report = run_experiment([scenario], contextual_policy=contextual_policy)
        for name, rows in report["results"].items():
            combined[name].extend(rows)
        runs.append({"actions_file": actions_path.name, "labels_file": labels_path.name,
                     "metrics": report["metrics"], "action_count": len(report["requests"])})

    aggregate = {name: _metrics(rows) for name, rows in combined.items()}
    result = {"schema_version": 1, "input_dir": str(source), "contextual_policy": contextual_policy,
              "runs": runs, "aggregate_metrics": aggregate}
    destination.mkdir(parents=True, exist_ok=True)
    output_file.write_text(json.dumps(result, indent=2) + "\n")
    return result


def main():
    parser = argparse.ArgumentParser(description="Evaluate saved interactive batch artifacts offline.")
    parser.add_argument("--input-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--contextual-policy", choices=["v1", "v2", "research", "research_v2"], default="v2")
    args = parser.parse_args()
    result = evaluate_batch(args.input_dir, args.output_dir, args.contextual_policy)
    print(json.dumps(result["aggregate_metrics"], indent=2))


if __name__ == "__main__":
    main()
