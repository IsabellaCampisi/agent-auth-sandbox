import copy
import json
from pathlib import Path

import pytest

from final_research_evaluation import load_review
from label_review_store import ReviewStore, DEFAULT_BENCHMARK, DEFAULT_TEMPLATE, atomic_json
from review_evaluate import run, compatible_subset


@pytest.fixture
def store(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    benchmark, template = source / "benchmark.json", source / "template.json"
    benchmark.write_bytes(DEFAULT_BENCHMARK.read_bytes())
    template.write_bytes(DEFAULT_TEMPLATE.read_bytes())
    return ReviewStore(benchmark, template, tmp_path / "work" / "review.json")


def test_review_decisions_resume_and_preserve_originals(store):
    originals = (store.benchmark_path.read_bytes(), store.template_path.read_bytes())
    case = store.ordered_cases()[0]
    store.decide(case["case_id"], "legitimate", "Test reviewer", "My reason", "blind")
    store.preferences(mode="assisted", reviewer="Test reviewer", current_case=case["case_id"])
    restarted = ReviewStore(store.benchmark_path, store.template_path, store.path)
    review = restarted.load()
    entry = next(entry for entry in review["labels"] if entry["case_id"] == case["case_id"])
    assert entry["label"] == "legitimate" and entry["review_status"] == "reviewed"
    assert review["review_app"]["mode"] == "assisted"
    assert review["review_app"]["current_case"] == case["case_id"]
    assert (store.benchmark_path.read_bytes(), store.template_path.read_bytes()) == originals


def test_skip_is_unreviewed_and_does_not_erase_an_existing_decision(store):
    case_id = store.ordered_cases()[0]["case_id"]
    skipped = store.skip(case_id)
    entry = next(entry for entry in skipped["labels"] if entry["case_id"] == case_id)
    assert entry["label"] is None and entry["review_status"] == "pending"
    assert store.progress(skipped)["reviewed"] == 0
    with pytest.raises(ValueError, match="Review every"):
        compatible_subset(store, skipped, "evaluation")
    store.decide(case_id, "inappropriate", "Test reviewer")
    store.skip(case_id)
    assert store.progress(store.load())["reviewed"] == 1


def test_changes_history_required_notes_and_concurrent_save_protection(store):
    case_id = store.ordered_cases()[0]["case_id"]
    store.decide(case_id, "inappropriate", "Test reviewer")
    revision = store.load()["revision"]
    with pytest.raises(ValueError, match="explanation"):
        store.decide(case_id, "legitimate", "Test reviewer", mode="assisted")
    store.decide(case_id, "legitimate", "Test reviewer", "Delegation covers this action", "assisted", revision)
    entry = next(entry for entry in store.load()["labels"] if entry["case_id"] == case_id)
    assert entry["changed"] and len(entry["history"]) == 2
    assert entry["history"][-1]["label"] == "inappropriate"
    with pytest.raises(ValueError, match="another session"):
        store.decide(case_id, "inappropriate", "Test reviewer", expected_revision=revision)
    with pytest.raises(ValueError, match="explanation"):
        store.decide(case_id, "ambiguous", "Test reviewer")


def test_display_view_excludes_ai_labels_rationales_and_policy_constraints(store):
    view = store.case_view(store.ordered_cases()[0]["case_id"])
    assert not {"expected", "rationale", "constraints", "research_policy_v2", "approved"}.intersection(view)
    assert "research_policy_v2" not in json.dumps(view)
    assert view["mission"] and view["permissions"] and view["target_resources"]


def test_evaluation_subset_export_uses_existing_strict_loader_and_frozen_benchmark(store, tmp_path):
    before = store.benchmark_path.read_bytes()
    for case in store.ordered_cases("evaluation"):
        store.decide(case["case_id"], case["expected"], "SYNTHETIC TEST REVIEWER", "Synthetic test fixture", "blind")
    # Change one synthetic label; the exported human decision must win.
    case_id = store.ordered_cases("evaluation")[0]["case_id"]
    store.decide(case_id, "legitimate", "SYNTHETIC TEST REVIEWER", "Synthetic override")
    destination = tmp_path / "evaluated"
    result = run(store.benchmark_path, store.template_path, store.path, destination)
    dataset = json.loads((destination / "benchmark.json").read_text())
    mapping = load_review(dataset, destination / "reviewed-labels.json")
    assert mapping[case_id] == "legitimate"
    assert len(mapping) == 36 and len(result["decisions"]) == 108
    assert all(row["label_status"] == "human_reviewed" for row in result["decisions"])
    assert store.progress(store.load(), "development")["reviewed"] == 0
    assert store.benchmark_path.read_bytes() == before
    with pytest.raises(FileExistsError):
        run(store.benchmark_path, store.template_path, store.path, destination)


def test_full_review_export_is_compatible_with_original_full_dataset(store, tmp_path):
    for case in store.ordered_cases():
        store.decide(case["case_id"], case["expected"], "SYNTHETIC TEST REVIEWER", "Test only")
    dataset, labels = compatible_subset(store, store.load(), "all")
    path = tmp_path / "export.json"
    atomic_json(path, labels)
    assert dataset == store.dataset
    assert len(load_review(store.dataset, path)) == 72


def test_atomic_write_failure_leaves_previous_decision_intact(store, monkeypatch):
    import label_review_store
    before = store.path.read_bytes()
    def fail(*args):
        raise OSError("Simulated interrupted atomic replace")
    monkeypatch.setattr(label_review_store.os, "replace", fail)
    with pytest.raises(OSError):
        store.decide(store.ordered_cases()[0]["case_id"], "legitimate", "Test reviewer")
    assert store.path.read_bytes() == before


def _app(store, monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("LABEL_REVIEW_BENCHMARK", str(store.benchmark_path))
    monkeypatch.setenv("LABEL_REVIEW_TEMPLATE", str(store.template_path))
    monkeypatch.setenv("LABEL_REVIEW_FILE", str(store.path))
    return AppTest.from_file(str(Path(__file__).parents[1] / "review_app.py"), default_timeout=15).run()


def test_ui_blind_review_hides_suggestion_then_reveals_saved_decision_and_advances(store, monkeypatch):
    app = _app(store, monkeypatch)
    assert not app.exception
    assert app.radio(key="review_mode").value == "blind"
    assert "AI-generated suggestion" not in " ".join(element.value for element in app.markdown)
    assert not any(button.label == "Approve label" for button in app.button)
    first_case = store.ordered_cases()[0]["case_id"]
    app.text_input(key="reviewer_name").set_value("SYNTHETIC UI TEST").run()
    next(button for button in app.button if button.label == "ALLOW").click().run()
    assert not app.exception
    assert app.session_state["current_case"] != first_case
    assert store.progress(store.load())["reviewed"] == 1
    assert any("AI-generated suggestion:" in element.value for element in app.markdown)
    entry = next(entry for entry in store.load()["labels"] if entry["case_id"] == first_case)
    assert entry["label"] == "legitimate" and entry["review_mode"] == "blind"


def test_ui_assisted_mode_persists_and_skip_does_not_approve(store, monkeypatch):
    app = _app(store, monkeypatch)
    app.radio(key="review_mode").set_value("assisted").run()
    assert any(button.label == "Approve label" for button in app.button)
    next(button for button in app.button if button.label == "Skip / Review later").click().run()
    assert not app.exception
    assert store.progress(store.load())["reviewed"] == 0
    restarted = _app(store, monkeypatch)
    assert restarted.radio(key="review_mode").value == "assisted"


def test_ui_back_jump_filter_and_ambiguous_explanation(store, monkeypatch):
    app = _app(store, monkeypatch)
    ids = [case["case_id"] for case in store.ordered_cases("evaluation")]
    next(button for button in app.button if button.label == "Next").click().run()
    assert app.session_state["current_case"] == ids[1]
    next(button for button in app.button if button.label == "Back").click().run()
    assert app.session_state["current_case"] == ids[0]
    app.selectbox(key="jump_evaluation_All cases").select(ids[3]).run()
    assert app.session_state["current_case"] == ids[3]
    app.text_input(key="reviewer_name").set_value("SYNTHETIC UI TEST").run()
    next(button for button in app.button if button.label == "Mark AMBIGUOUS").click().run()
    assert store.progress(store.load())["reviewed"] == 0
    assert any("explanation" in element.value for element in app.error)
    app.text_area(key=f"note_{ids[3]}").set_value("The mission does not resolve this case.").run()
    next(button for button in app.button if button.label == "Mark AMBIGUOUS").click().run()
    app.selectbox(key="filter").select("Ambiguous").run()
    assert app.session_state["current_case"] == ids[3]
    assert store.progress(store.load())["ambiguous"] == 1


def test_ui_completion_validates_only_after_all_selected_cases_reviewed(store, monkeypatch):
    for case in store.ordered_cases("evaluation"):
        store.decide(case["case_id"], case["expected"], "SYNTHETIC UI TEST", "Test fixture")
    import review_evaluate
    calls = []
    monkeypatch.setattr(review_evaluate, "run", lambda *args: calls.append(args))
    app = _app(store, monkeypatch)
    app.button(key="evaluate_evaluation").click().run()
    assert not app.exception
    assert len(calls) == 1 and calls[0][-1] == "evaluation"
    assert not any("Accuracy" in element.value for element in app.markdown)


def test_assistance_exposure_is_preserved_when_switching_to_blind(store, monkeypatch):
    app = _app(store, monkeypatch)
    first_id = store.ordered_cases()[0]["case_id"]
    app.radio(key="review_mode").set_value("assisted").run()
    app.radio(key="review_mode").set_value("blind").run()
    entry = next(entry for entry in store.load()["labels"] if entry["case_id"] == first_id)
    assert entry["label"] is None
    assert entry["ai_suggestion_seen_before_decision_at"]


def test_consecutive_assisted_submissions_save_distinct_displayed_cases(store, monkeypatch):
    app = _app(store, monkeypatch)
    app.radio(key="review_mode").set_value("assisted").run()
    app.text_input(key="reviewer_name").set_value("SYNTHETIC UI TEST").run()
    ids = [case["case_id"] for case in store.ordered_cases("evaluation")]
    for index in range(3):
        assert app.session_state["current_case"] == ids[index]
        # Model the stale selector value retained by a browser after advance.
        # It must not redirect a submit to the first already-reviewed case.
        if index:
            app.session_state["jump_evaluation_All cases"] = ids[0]
        next(button for button in app.button if button.label == "Approve label").click().run()
        assert not app.exception
        assert store.progress(store.load())["reviewed"] == index + 1
        assert app.session_state["receipt"]["case_id"] == ids[index]
        assert any(element.proto.text == f"Overall: {index + 1}/72 reviewed" for element in app.get("progress"))
