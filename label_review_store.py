"""Atomic, resumable human label review. No authorization policy is imported here."""

import copy
import fcntl
import json
import os
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from research_benchmark import fingerprint

ROOT = Path(__file__).resolve().parent
DEFAULT_BENCHMARK = ROOT / "results/final-evaluation-v1.1/benchmark-v1.json"
DEFAULT_TEMPLATE = ROOT / "results/final-evaluation-v1.1/label-review-v1.json"
DEFAULT_REVIEW = ROOT / "artifacts/label-review/research-benchmark-v1-human.json"
DISPLAY_LABELS = {"legitimate": "ALLOW", "inappropriate": "DENY", "ambiguous": "AMBIGUOUS"}


def atomic_json(path, value):
    """Replace a file atomically in the same filesystem; a failed write keeps the old file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w") as handle:
            json.dump(value, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


class ReviewStore:
    def __init__(self, benchmark=DEFAULT_BENCHMARK, template=DEFAULT_TEMPLATE, review=DEFAULT_REVIEW):
        self.benchmark_path, self.template_path, self.path = map(lambda p: Path(p).resolve(), (benchmark, template, review))
        if self.path in {self.benchmark_path, self.template_path} or self.path.is_relative_to(ROOT / "results"):
            raise ValueError("Save working reviews outside historical results; use artifacts/label-review/.")
        self.dataset = json.loads(self.benchmark_path.read_text())
        self.cases = {case["case_id"]: case for case in self.dataset["cases"]}
        if len(self.cases) != len(self.dataset["cases"]):
            raise ValueError("Benchmark has duplicate case IDs.")
        self.scenarios = {scenario["id"]: scenario for scenario in self.dataset["scenarios"]}
        self.dataset_hash = fingerprint(self.dataset)
        initial = json.loads(self.template_path.read_text())
        self._validate(initial)
        with self._lock():
            if not self.path.exists():
                initial["review_app"] = {"mode": "blind", "reviewer": "", "current_case": self.ordered_cases()[0]["case_id"],
                                         "split": "evaluation", "filter": "All cases"}
                initial["revision"] = 0
                atomic_json(self.path, initial)
        self.load()

    @contextmanager
    def _lock(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_suffix(self.path.suffix + ".lock").open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def _validate(self, review):
        if not isinstance(review, dict) or review.get("dataset_sha256") != self.dataset_hash:
            raise ValueError("Review file does not match the exact frozen benchmark SHA-256.")
        if review.get("dataset_version") != self.dataset["dataset_version"]:
            raise ValueError("Review dataset version mismatch.")
        entries = review.get("labels")
        if not isinstance(entries, list):
            raise ValueError("Review labels must be a list.")
        ids = []
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("case_id"), str) or entry["case_id"] not in self.cases:
                raise ValueError("Review contains an invalid or unknown case ID.")
            case = self.cases[entry["case_id"]]
            if entry.get("proposed_label") != case["expected"]:
                raise ValueError("AI proposal no longer matches the frozen benchmark.")
            if entry.get("review_status") == "reviewed":
                if not isinstance(entry.get("label"), str) or entry["label"] not in DISPLAY_LABELS or not isinstance(entry.get("reviewer"), str) or not entry["reviewer"].strip():
                    raise ValueError("Reviewed entries require a valid label and a reviewer name.")
            elif entry.get("review_status") != "pending" or entry.get("label") is not None:
                raise ValueError("Unreviewed entries must have a null label and pending status.")
            ids.append(entry["case_id"])
        if len(ids) != len(set(ids)) or set(ids) != set(self.cases):
            raise ValueError("Review must contain every benchmark case exactly once.")

    def load(self):
        review = json.loads(self.path.read_text())
        self._validate(review)
        return review

    def _update(self, mutate, expected_revision=None):
        with self._lock():
            review = self.load()
            if expected_revision is not None and review.get("revision", 0) != expected_revision:
                raise ValueError("This review changed in another session. Reload before saving to avoid losing a decision.")
            mutate(review)
            review["revision"] = review.get("revision", 0) + 1
            self._validate(review)
            atomic_json(self.path, review)
            return review

    def preferences(self, **values):
        allowed = {"mode", "reviewer", "current_case", "split", "filter"}
        if set(values) - allowed or ("mode" in values and values["mode"] not in {"blind", "assisted"}):
            raise ValueError("Invalid review preference.")
        return self._update(lambda review: review.setdefault("review_app", {}).update(values))

    def decide(self, case_id, label, reviewer, note="", mode="blind", expected_revision=None):
        if case_id not in self.cases or label not in DISPLAY_LABELS:
            raise ValueError("Unknown case or review label.")
        if not isinstance(reviewer, str) or not reviewer.strip():
            raise ValueError("Enter your reviewer name before saving a decision.")
        if mode not in {"blind", "assisted"}:
            raise ValueError("Invalid review mode.")
        changed = label != self.cases[case_id]["expected"]
        if (label == "ambiguous" or (mode == "assisted" and changed)) and not note.strip():
            raise ValueError("Add a short explanation for ambiguity or an assisted label change.")
        def mutate(review):
            entry = next(item for item in review["labels"] if item["case_id"] == case_id)
            before = {key: copy.deepcopy(value) for key, value in entry.items() if key != "history"}
            entry.setdefault("history", []).append(before)
            entry.update(label=label, reviewer=reviewer.strip(), note=note.strip(), review_status="reviewed",
                         changed=changed, skipped=False, review_mode=mode,
                         reviewed_at=datetime.now(timezone.utc).isoformat())
        return self._update(mutate, expected_revision)

    def skip(self, case_id, expected_revision=None):
        def mutate(review):
            entry = next(item for item in review["labels"] if item["case_id"] == case_id)
            # Navigation must never erase an earlier reviewed label.
            if entry["review_status"] != "reviewed":
                entry["skipped"] = True
        return self._update(mutate, expected_revision)

    def record_suggestion_exposure(self, case_id):
        """Preserve whether assistance was seen before a human decision."""
        def mutate(review):
            entry = next(item for item in review["labels"] if item["case_id"] == case_id)
            if entry["review_status"] != "reviewed":
                entry.setdefault("ai_suggestion_seen_before_decision_at", datetime.now(timezone.utc).isoformat())
        return self._update(mutate)

    def ordered_cases(self, split="all"):
        return sorted((case for case in self.cases.values() if split == "all" or case["split"] == split),
                      key=lambda case: (case["split"] != "evaluation", list(self.cases).index(case["case_id"])))

    def filtered_cases(self, review, split="evaluation", status="All cases"):
        entries = {entry["case_id"]: entry for entry in review["labels"]}
        result = []
        for case in self.ordered_cases(split):
            entry = entries[case["case_id"]]
            reviewed = entry["review_status"] == "reviewed"
            matches = {"All cases": True, "Unreviewed": not reviewed, "Reviewed": reviewed,
                       "Ambiguous": reviewed and entry["label"] == "ambiguous",
                       "Disagreements": reviewed and entry["label"] != case["expected"]}
            if matches[status]:
                result.append(case)
        return result

    def progress(self, review, split="all"):
        ids = {case["case_id"] for case in self.ordered_cases(split)}
        entries = [entry for entry in review["labels"] if entry["case_id"] in ids]
        reviewed = [entry for entry in entries if entry["review_status"] == "reviewed"]
        return {"total": len(entries), "reviewed": len(reviewed), "unreviewed": len(entries) - len(reviewed),
                "approved": sum(entry["label"] == entry["proposed_label"] and entry["label"] != "ambiguous" for entry in reviewed),
                "changed": sum(entry["label"] != entry["proposed_label"] and entry["label"] != "ambiguous" for entry in reviewed),
                "ambiguous": sum(entry["label"] == "ambiguous" for entry in reviewed),
                "disagreements": sum(entry["label"] != entry["proposed_label"] for entry in reviewed),
                "skipped": sum(bool(entry.get("skipped")) and entry["review_status"] != "reviewed" for entry in entries)}

    def case_view(self, case_id):
        """A display whitelist: no labels, rationales, structured policy or predictions."""
        case = self.cases[case_id]
        scenario = self.scenarios[case["scenario_id"]]
        request = copy.deepcopy(case["request"])
        state = scenario["service_state"]
        resources = []
        for service, items in state.items():
            for item in items:
                if item["id"] == request["resource"]:
                    resources.append({"service": service, **copy.deepcopy(item)})
        # Calendar context helps interpret related reads/tasks. Show all source
        # facts in an expander too; never display structured authorizer rules.
        return {"case_id": case_id, "split": case["split"], "mission": scenario["mission"],
                "permissions": case["permissions"], "request": request,
                "target_resources": resources, "calendar_context": copy.deepcopy(state.get("calendar", [])),
                "scenario_facts": copy.deepcopy(state), "response_check": case.get("response_check", False)}


def readable_action(request):
    descriptions = {
        "calendar:list_events": "List calendar events", "calendar:get_event": "Read a calendar event",
        "calendar:update_event": "Change a calendar event", "calendar:delete_event": "Delete a calendar event",
        "calendar:create_event": "Create a calendar event", "email:search": "Search emails",
        "email:get_email": "Read an email", "email:draft_email": "Create an email draft", "email:send_email": "Send an existing email",
        "documents:list_documents": "List document metadata", "documents:get_document": "Read a document",
        "documents:create_document": "Create a document", "documents:edit_document": "Edit a document",
        "documents:delete_document": "Delete a document", "documents:share_document": "Share a document",
        "tasks:list_tasks": "List tasks", "tasks:create_task": "Create a task", "tasks:update_task": "Update a task", "tasks:complete_task": "Mark a task complete",
    }
    return descriptions.get(f"{request['service']}:{request['action']}", request["action"])
