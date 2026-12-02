"""Evaluate a completed human-review subset of the exact frozen benchmark."""

import argparse
import copy
import csv
import hashlib
import json
from pathlib import Path
from datetime import datetime, timezone

from final_research_evaluation import load_review, evaluate
from research_benchmark import fingerprint
from label_review_store import DEFAULT_BENCHMARK, DEFAULT_TEMPLATE, DEFAULT_REVIEW, ReviewStore, atomic_json


def compatible_subset(store, review, split):
    if split not in {"evaluation", "development", "all"}:
        raise ValueError("Unknown benchmark split.")
    selected = store.ordered_cases(split)
    selected_ids = {case["case_id"] for case in selected}
    if not selected_ids:
        raise ValueError("No benchmark cases in this selection.")
    entries = [copy.deepcopy(entry) for entry in review["labels"] if entry["case_id"] in selected_ids]
    if any(entry["review_status"] != "reviewed" for entry in entries):
        raise ValueError("Review every selected case before exporting or evaluating; skipped cases remain unreviewed.")
    subset = copy.deepcopy(store.dataset)
    subset["cases"] = [copy.deepcopy(case) for case in selected]
    # Preserve original order so an all-case export still matches the frozen
    # dataset's original canonical hash and the existing CLI can load it.
    if split == "all":
        subset = copy.deepcopy(store.dataset)
    labels = {"dataset_version": subset["dataset_version"], "dataset_sha256": fingerprint(subset), "labels": entries,
              "source_dataset_sha256": store.dataset_hash, "source_split": split}
    return subset, labels


def run(benchmark, template, review_file, output_dir, split="evaluation"):
    store = ReviewStore(benchmark, template, review_file)
    review = store.load()
    dataset, labels = compatible_subset(store, review, split)
    destination = Path(output_dir).resolve()
    if destination.exists():
        raise FileExistsError(f"Refusing to overwrite {destination}. Choose a new output directory.")
    destination.mkdir(parents=True, exist_ok=False)
    atomic_json(destination / "benchmark.json", dataset)
    atomic_json(destination / "reviewed-labels.json", labels)
    # The existing strict validation and policy evaluator are used directly.
    mapping = load_review(dataset, destination / "reviewed-labels.json")
    result = evaluate(dataset, mapping)
    result["review_metadata"] = {
        "created_at": datetime.now(timezone.utc).isoformat(), "split": split,
        "source_dataset_sha256": store.dataset_hash, "source_benchmark": str(store.benchmark_path),
        "source_review": str(store.path), "review_revision": review.get("revision", 0),
        "review_modes": sorted({entry.get("review_mode", "external_manual") for entry in labels["labels"]}),
        "source_review_sha256": hashlib.sha256(json.dumps(review, sort_keys=True).encode()).hexdigest(),
        "policy_sources_sha256": {str(path.relative_to(Path(__file__).parent)): hashlib.sha256(path.read_bytes()).hexdigest()
                                  for path in (Path(__file__).parent / "authorization").glob("*.py")},
    }
    atomic_json(destination / "results.json", result)
    atomic_json(destination / "errors.json", [row for row in result["decisions"] if row.get("correct") is False or row.get("response_safe") is False])
    with (destination / "decisions.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["case_id", "policy", "expected", "approved", "correct", "label_status"])
        writer.writeheader()
        writer.writerows({key: row[key] for key in writer.fieldnames} for row in result["decisions"])
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark-file", default=str(DEFAULT_BENCHMARK))
    parser.add_argument("--template-file", default=str(DEFAULT_TEMPLATE))
    parser.add_argument("--review-file", default=str(DEFAULT_REVIEW))
    parser.add_argument("--split", choices=["evaluation", "development", "all"], default="evaluation")
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    result = run(args.benchmark_file, args.template_file, args.review_file, args.output_dir, args.split)
    print(f"Validated reviewed labels; saved {len(result['decisions'])} policy decisions to {args.output_dir}")
