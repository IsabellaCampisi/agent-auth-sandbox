import hashlib
import json
from pathlib import Path
import pytest
from trajectory_review import discover, TraceReview, RUNS, summary


def test_discovery_reads_actual_runs_and_reports_incomplete_pairs(tmp_path):
    runs, issues = discover()
    assert len(runs) >= 4 and not issues
    (tmp_path / "missing-actions.json").write_text("{}")
    (tmp_path / "bad-transcript.json").write_text("{}")
    found, issues = discover(tmp_path)
    assert not found and len(issues) == 2


def test_review_history_persistence_and_actual_denials_are_not_ground_truth(tmp_path):
    runs, _ = discover()
    run = next(r for r in runs if r["trace"]["mode"] == "enforcement")
    before = run["path"].read_bytes()
    store = TraceReview(run, tmp_path)
    assert store.load()["actions"] == {}
    store.label(1, "legitimate", "SYNTHETIC TEST", "Independent test label")
    store.label(1, "ambiguous", "SYNTHETIC TEST", "Uncertain")
    restarted = TraceReview(run, tmp_path)
    assert len(restarted.load()["actions"]["1"]["history"]) == 1
    assert summary(run, restarted.load())["reviewed"] == 1
    assert run["path"].read_bytes() == before
    with pytest.raises(ValueError, match="Review all"):
        store.evaluate(tmp_path / "results")


def test_complete_synthetic_test_reviews_replay_real_frozen_requests(tmp_path):
    runs, _ = discover()
    for run in runs:
        store = TraceReview(run, tmp_path / "reviews")
        for attempt in run["trace"]["attempts"]:
            store.label(attempt["index"], "ambiguous", "SYNTHETIC TEST", "Test only, not research labels")
        store.outcome({"completion": "Unclear", "notes": "Test only"}, "SYNTHETIC TEST")
        result = store.evaluate(tmp_path / run["key"])
        assert all(m["scored"] == 0 for m in result["metrics"].values())
        assert len(result["decisions"]) == 3 * sum(bool(a.get("structural_valid")) for a in run["trace"]["attempts"])


def test_ui_default_hides_results_and_future_transcript(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("TRACE_REVIEW_DIRECTORY", str(tmp_path))
    app = AppTest.from_file(str(Path(__file__).parents[1] / "trajectory_review_app.py"), default_timeout=20).run()
    assert not app.exception
    assert any(b.label == "Reveal result and recorded policy feedback" and b.disabled for b in app.button)
    assert not any("Final response" == m.value for m in app.markdown)
