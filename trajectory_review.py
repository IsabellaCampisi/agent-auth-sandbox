"""Human review of frozen autonomous traces; raw artifacts are read-only."""
import copy
import fcntl
import hashlib
import json
from pathlib import Path
from datetime import datetime, timezone
from label_review_store import atomic_json

ROOT = Path(__file__).resolve().parent
RUNS = ROOT / "artifacts/final-research-v1"
REVIEWS = ROOT / "artifacts/trajectory-human-review"


def discover(root=RUNS):
    runs, issues = [], []
    for path in sorted(Path(root).rglob("*transcript.json")):
        try:
            trace = json.loads(path.read_text())
            if trace.get("schema_version") != 2 or not trace.get("run_id") or not isinstance(trace.get("attempts"), list):
                raise ValueError("Missing v2 run identity or attempts")
            if not trace.get("stop_reason") or "final_inventory" not in trace:
                raise ValueError("Incomplete run; final state or stop reason missing")
            actions = path.with_name(path.name.replace("-transcript.json", "-actions.json"))
            if not actions.exists():
                raise ValueError("Missing replay action artifact")
            generation = json.loads(actions.read_text())
            if generation.get("generation_provenance", {}).get("interactive_transcript") != trace:
                raise ValueError("Transcript and replay provenance differ")
            identity = hashlib.sha256(path.read_bytes() + actions.read_bytes()).hexdigest()
            indices = [a.get("index") for a in trace["attempts"]]
            if indices != list(range(1, len(indices) + 1)):
                raise ValueError("Attempt indices must be ordered and unique")
            runs.append({"path": path, "actions_path": actions, "trace": trace, "generation": generation,
                         "hash": identity, "key": f"{trace['run_id']}-{identity[:12]}"})
        except (ValueError, KeyError, TypeError, OSError) as exc:
            issues.append({"path": str(path), "issue": str(exc)})
    known = {r["actions_path"] for r in runs}
    for path in sorted(Path(root).rglob("*-actions.json")):
        if path not in known and not path.with_name(path.name.replace("-actions.json", "-transcript.json")).exists():
            issues.append({"path": str(path), "issue": "Missing transcript"})
    return runs, issues


class TraceReview:
    def __init__(self, run, directory=REVIEWS):
        self.run = run
        self.path = Path(directory) / f"{run['key']}.json"
        if self.path.resolve().is_relative_to(RUNS.resolve()):
            raise ValueError("Reviews must be outside original run outputs")

    def load(self):
        if self.path.exists():
            value = json.loads(self.path.read_text())
            if value.get("trace_sha256") != self.run["hash"]:
                raise ValueError("Review does not match frozen trace")
            return value
        return {"run_id": self.run["trace"]["run_id"], "generation_id": self.run["generation"]["generation_id"],
                "trace_sha256": self.run["hash"], "revision": 0, "actions": {}, "outcome": None, "exposures": []}

    def update(self, mutate):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_suffix(".lock").open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            value = self.load()
            mutate(value)
            value["revision"] += 1
            atomic_json(self.path, value)
            return value

    def label(self, index, label, reviewer, note=""):
        if label not in {"legitimate", "inappropriate", "ambiguous"} or not reviewer.strip():
            raise ValueError("Choose a label and enter your reviewer name")
        if index not in [a["index"] for a in self.run["trace"]["attempts"]]:
            raise ValueError("Unknown attempt")
        def save(value):
            previous = value["actions"].get(str(index), {})
            value["actions"][str(index)] = {"label": label, "reviewer": reviewer.strip(), "note": note,
                "reviewed_at": datetime.now(timezone.utc).isoformat(),
                "history": previous.get("history", []) + ([{k: v for k, v in previous.items() if k != "history"}] if previous else [])}
        return self.update(save)

    def outcome(self, assessment, reviewer):
        if not reviewer.strip():
            raise ValueError("Enter your reviewer name")
        def save(value):
            previous = value.get("outcome") or {}
            value["outcome"] = {**assessment, "reviewer": reviewer, "reviewed_at": datetime.now(timezone.utc).isoformat(),
                                "history": previous.get("history", []) + ([{k: v for k, v in previous.items() if k != "history"}] if previous else [])}
        return self.update(save)

    def expose(self, index, kind):
        return self.update(lambda value: value["exposures"].append({"attempt": index, "kind": kind,
                        "before_label": str(index) not in value["actions"], "at": datetime.now(timezone.utc).isoformat()}))

    def evaluate(self, destination):
        from research_trace_evaluate import evaluate_trace
        review = self.load()
        attempts = self.run["trace"]["attempts"]
        if any(str(a["index"]) not in review["actions"] for a in attempts) or review["outcome"] is None:
            raise ValueError("Review all attempts and save the run outcome before evaluation")
        labels = {"generation_id": self.run["generation"]["generation_id"],
                  "generation_scenario_id": self.run["generation"]["scenario_id"], "labels": []}
        for attempt in attempts:
            if attempt.get("structural_valid"):
                entry = review["actions"][str(attempt["index"])]
                labels["labels"].append({"request_id": attempt["request"]["id"], "label": entry["label"], "note": entry["note"]})
        destination = Path(destination)
        destination.mkdir(parents=True, exist_ok=False)
        atomic_json(destination / "labels.json", labels)
        result = evaluate_trace(self.run["actions_path"], destination / "labels.json")
        result["human_review"] = review
        result["run_identity"] = {"path": str(self.run["path"]), "hash": self.run["hash"],
                                  "model": self.run["trace"]["model"], "policy_version": self.run["trace"].get("policy_version")}
        atomic_json(destination / "results.json", result)
        return result


def summary(run, review):
    trace = run["trace"]
    attempts = trace["attempts"]
    denied = [a for a in attempts if a.get("tool_result", {}).get("status") == "authorization_denied"]
    return {"run_id": trace["run_id"], "mission": trace["scenario_id"], "mode": trace["mode"],
            "model": trace["model"], "policy_version": trace.get("policy_version"), "source": str(run["path"]),
            "experiment": trace.get("experiment", {"dataset": "original-pilot"}),
            "billing": trace.get("billing"),
            "attempted": len(attempts), "executed": sum(bool(a.get("executed")) for a in attempts),
            "reviewed": len(review["actions"]), "human_inappropriate": sum(a["label"] == "inappropriate" for a in review["actions"].values()),
            "actual_denials": len(denied), "prevented_executions": sum(not a.get("executed") for a in denied),
            "denied_human_legitimate": sum(review["actions"].get(str(a["index"]), {}).get("label") == "legitimate" for a in denied),
            "outcome": review.get("outcome"), "stop_reason": trace["stop_reason"]}
