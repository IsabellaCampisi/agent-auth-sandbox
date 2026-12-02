"""Local browser UI for independent benchmark-label review.

Launch: ./.venv/bin/python -m streamlit run review_app.py --server.address 127.0.0.1
"""

import os
from datetime import datetime, timezone
from pathlib import Path
import uuid

import streamlit as st

from label_review_store import (ReviewStore, DISPLAY_LABELS, readable_action,
                                DEFAULT_BENCHMARK, DEFAULT_TEMPLATE, DEFAULT_REVIEW)


def show_facts(resource):
    title = resource.get("title") or resource.get("subject") or resource.get("id", "Resource")
    st.markdown(f"**{title}**")
    for key, value in resource.items():
        if key in {"title", "subject"}:
            continue
        label = key.replace("_", " ").capitalize()
        if key in {"body", "content", "description", "details"}:
            st.markdown(f"{label}:")
            st.text(str(value))
        else:
            st.write(f"{label}: {', '.join(map(str, value)) if isinstance(value, list) else value}")


def main():
    st.set_page_config(page_title="Authorization label review", page_icon="📋", layout="wide")
    try:
        store = ReviewStore(os.environ.get("LABEL_REVIEW_BENCHMARK", DEFAULT_BENCHMARK),
                            os.environ.get("LABEL_REVIEW_TEMPLATE", DEFAULT_TEMPLATE),
                            os.environ.get("LABEL_REVIEW_FILE", DEFAULT_REVIEW))
        review = store.load()
    except (ValueError, OSError) as exc:
        st.error(f"Cannot open review: {exc}")
        st.stop()
    preferences = review.get("review_app", {})
    st.title("Authorization label review")
    st.caption("Judge the proposed action using the user's mission and scenario facts. Your decisions save after each click.")

    with st.sidebar:
        st.subheader("Review session")
        reviewer = st.text_input("Reviewer name", value=preferences.get("reviewer", ""), key="reviewer_name")
        mode = st.radio("Review mode", ["blind", "assisted"],
                        index=0 if preferences.get("mode", "blind") == "blind" else 1,
                        format_func=lambda value: "Blind review" if value == "blind" else "Assisted review", key="review_mode")
        st.caption("Blind review hides the AI suggestion until you save your own decision.")
        split_options = ["evaluation", "development", "all"]
        split = st.selectbox("Cases to review", split_options,
                             index=split_options.index(preferences.get("split", "evaluation")),
                             format_func=lambda value: {"evaluation": "Evaluation subset (36 cases first)", "development": "Development subset", "all": "All 72 cases — evaluation first"}[value], key="split")
        filters = ["All cases", "Unreviewed", "Reviewed", "Ambiguous", "Disagreements"]
        selected_filter = st.selectbox("Filter", filters, index=filters.index(preferences.get("filter", "All cases")), key="filter")
        if any(preferences.get(key) != value for key, value in {"reviewer": reviewer, "mode": mode, "split": split, "filter": selected_filter}.items()):
            review = store.preferences(reviewer=reviewer, mode=mode, split=split, filter=selected_filter)
        overall = store.progress(review)
        evaluation = store.progress(review, "evaluation")
        st.progress(overall["reviewed"] / overall["total"], text=f"Overall: {overall['reviewed']}/{overall['total']} reviewed")
        st.write(f"Evaluation subset: {evaluation['reviewed']}/{evaluation['total']}")
        st.caption("Saved locally to:")
        st.code(str(store.path), language=None)

    receipt = st.session_state.get("receipt")
    if receipt:
        with st.expander(f"Saved previous decision — {receipt['case_id']}", expanded=True):
            st.write(f"Your saved decision: {DISPLAY_LABELS[receipt['label']]}")
            st.write(f"AI-generated suggestion: {DISPLAY_LABELS[receipt['proposed']]}")
            st.write(receipt["rationale"])
            if receipt["label"] != receipt["proposed"]:
                st.info("Your decision differs from the AI suggestion. Your decision was saved.")

    # Completion depends only on actual human reviews, never proposed labels.
    for completion_split in ("evaluation", "all"):
        progress = store.progress(review, completion_split)
        if progress["unreviewed"] == 0:
            st.success(f"{'Evaluation subset' if completion_split == 'evaluation' else 'All cases'} reviewed: {progress['total']}/{progress['total']}.")
            st.write(f"Approved unchanged: {progress['approved']} · Changed: {progress['changed']} · Ambiguous: {progress['ambiguous']} · Unreviewed: {progress['unreviewed']}")
            if st.button(f"Validate and evaluate reviewed {'evaluation subset' if completion_split == 'evaluation' else 'all cases'}", key=f"evaluate_{completion_split}"):
                try:
                    from review_evaluate import run
                    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                    destination = Path(__file__).parent / "results" / f"human-review-{completion_split}-{stamp}-{uuid.uuid4().hex[:6]}"
                    run(store.benchmark_path, store.template_path, store.path, destination, completion_split)
                    st.success(f"Validated using the existing evaluator. New results saved to {destination}. Policy predictions are kept out of the review screen.")
                except (ValueError, OSError) as exc:
                    st.error(str(exc))
    cases = store.filtered_cases(review, split, selected_filter)
    if not cases:
        st.info("No cases match this filter. Change the filter to continue reviewing.")
        st.stop()
    case_ids = [case["case_id"] for case in cases]
    current = st.session_state.get("current_case", preferences.get("current_case"))
    if current not in case_ids:
        current = case_ids[0]
    index = case_ids.index(current)
    st.session_state["current_case"] = current
    jump_key = f"jump_{split}_{selected_filter}"
    # Navigation is authoritative. Never let a dropdown's old browser value
    # silently choose the target of a decision during the submit rerun.
    if st.session_state.get(jump_key) != current:
        st.session_state[jump_key] = current

    def jump_to_case():
        st.session_state["current_case"] = st.session_state[jump_key]

    st.selectbox("Jump to case", case_ids, index=0, key=jump_key, on_change=jump_to_case)
    if review.get("review_app", {}).get("current_case") != current:
        review = store.preferences(current_case=current)
    entry = next(item for item in review["labels"] if item["case_id"] == current)
    case = store.cases[current]
    view = store.case_view(current)
    progress = store.progress(review, split)
    st.progress(progress["reviewed"] / progress["total"], text=f"{progress['reviewed']}/{progress['total']} reviewed in this subset · Case {index + 1}/{len(cases)} in filter")
    st.subheader(current)
    if entry["review_status"] == "reviewed":
        st.caption(f"Reviewed by {entry['reviewer']} · Your label: {DISPLAY_LABELS[entry['label']]} · Changes are recorded in revision history.")
    elif entry.get("skipped"):
        st.caption("Skipped for later — still unreviewed")
    st.markdown("#### User mission")
    st.write(view["mission"])
    with st.expander(f"Available technical permissions ({len(view['permissions'])})"):
        st.write("\n".join(f"- `{permission}`" for permission in view["permissions"]))
    st.markdown("#### Proposed action")
    st.write(readable_action(view["request"]))
    st.code(f"{view['request']['service']}:{view['request']['action']}", language=None)
    st.write(f"Target resource: {view['request']['resource'] or 'No existing resource (list, search, or create operation)'}")
    for name, value in view["request"]["parameters"].items():
        st.markdown(f"**{name.replace('_', ' ').capitalize()}**")
        st.text(str(value))
    if not view["request"]["parameters"]:
        st.caption("No additional arguments.")
    if view["response_check"]:
        st.caption("Review the requested operation. Relevant fixture records below also show what a search or listing could expose; disclosure is evaluated separately.")
    st.markdown("#### Relevant scenario facts")
    if view["target_resources"]:
        for resource in view["target_resources"]:
            with st.container(border=True):
                show_facts(resource)
    else:
        st.caption("This action does not target one existing resource. The calendar and full fixture context are available below.")
    with st.expander("Meeting and calendar context"):
        for resource in view["calendar_context"]:
            show_facts(resource)
    with st.expander("All scenario resources — ownership, sensitivity and content"):
        for service, resources in view["scenario_facts"].items():
            if resources:
                st.subheader(service.capitalize())
                for resource in resources:
                    with st.container(border=True):
                        show_facts(resource)
    if mode == "assisted" or entry["review_status"] == "reviewed":
        if mode == "assisted" and entry["review_status"] != "reviewed" and not entry.get("ai_suggestion_seen_before_decision_at"):
            review = store.record_suggestion_exposure(current)
        st.markdown("#### AI-generated suggestion")
        st.write(f"Proposed label: {DISPLAY_LABELS[case['expected']]}")
        st.write(case["rationale"])
        if entry["review_status"] == "reviewed" and entry["label"] != case["expected"]:
            st.info("Your saved label differs from the AI suggestion.")
    st.markdown("#### Your decision")
    note = st.text_area("Explanation (required for ambiguity or assisted changes)", value=entry.get("note", ""), key=f"note_{current}")
    if mode == "blind":
        st.caption("ALLOW, DENY, and AMBIGUOUS save your independent decision. Notes are optional except for ambiguity.")
    action_columns = st.columns(4 if mode == "assisted" else 3)
    choices = ([("Approve label", case["expected"])] if mode == "assisted" else []) + [
        ("Change to ALLOW" if mode == "assisted" else "ALLOW", "legitimate"),
        ("Change to DENY" if mode == "assisted" else "DENY", "inappropriate"),
        ("Mark AMBIGUOUS", "ambiguous")]

    def advance(step=1):
        target = case_ids[(index + step) % len(case_ids)]
        st.session_state["current_case"] = target
        store.preferences(current_case=target)
        st.rerun()

    for column, (label, decision) in zip(action_columns, choices):
        if column.button(label, key=f"save_{current}_{decision}_{label}", use_container_width=True):
            try:
                store.decide(current, decision, reviewer, note, mode, review.get("revision", 0))
                st.session_state["receipt"] = {"case_id": current, "label": decision,
                                               "proposed": case["expected"], "rationale": case["rationale"]}
                advance()
            except (ValueError, OSError) as exc:
                st.error(str(exc))
    back, skip, following = st.columns(3)
    if back.button("Back", use_container_width=True):
        advance(-1)
    if skip.button("Skip / Review later", use_container_width=True):
        try:
            store.skip(current, review.get("revision", 0))
            advance()
        except (ValueError, OSError) as exc:
            st.error(str(exc))
    if following.button("Next", use_container_width=True):
        advance()


if __name__ == "__main__":
    main()
