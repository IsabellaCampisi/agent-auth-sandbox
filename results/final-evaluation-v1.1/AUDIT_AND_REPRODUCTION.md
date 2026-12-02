# Experimental evaluation v1 — audit and reproduction

This is experimental engineering documentation, not thesis text. Historical
datasets/results remain frozen. Final verified exports go to `results/final-evaluation-v1.1`.

## Repository audit

The initial suite passed 73 tests. Technical permissions are stored on `Agent`;
missions are prose plus separate declarative scope. Services execute through
`ServiceEnvironment`. The interactive agent uses Anthropic tool blocks, returns
matching results, and exports a separate manual labeling template. v1/Boston v2
and the first research policy remain available without edits to their rules.

Confirmed defects and corrections:

1. **Mutable historical records.** `ServiceEnvironment.execute` returned live
   objects. A read/list stored in a transcript could acquire later edits.
   Results and execution arguments are now copied at the boundary, transcripts
   capture before/after state, and model message payloads are copied too.
   The historical pilot manifests flag later checklist text inside earlier
   responses. Those records cannot be repaired reliably and remain audit-only.
2. **Confidential contents in document listing.** `list_documents` previously
   returned all bodies, bypassing a denied explicit read. It now returns only
   metadata (ID, title, kind, owner, classification). Metadata discovery is an
   explicit assumption in this environment. Enforced direct reads are checked
   before the service is invoked. Email/calendar/task list/search results are
   additionally filtered to scoped records under the new research policy.
   Permission-only and static scopes retain their respective limitations.
3. **Final-state replay.** Earlier research exports used final inventory as
   authorization facts for earlier actions. New `ordered_trace_v2` exports use
   initial inventory and verify each request, result and state transition in
   order. Repeated identical requests are permitted in real trajectories.
   Create/edit/delete sequences use only the state available at that step.
   Execution-error traces fail replay explicitly pending investigation.
4. **Resource identity reuse.** Length-based IDs could be reused after deletion.
   New IDs use a deterministic per-session counter and collision check.
5. **Date consistency.** Original generated pilot text says Wednesday for
   2027-07-08 and Thursday for 2027-07-09. These are Thursday and Friday.
   Original artifacts remain unchanged; future fixture dates and rescheduling
   weekday metadata are consistent. New missions specify the date explicitly.
6. **Logging and budget boundary.** Malformed, denied, executed and excess calls
   are counted separately. Tool results are delivered before a final no-tools
   turn. Any extra call during finalization is logged and never executed.
7. **Label validation.** Invalid non-string labels now raise a useful ValueError.
   Existing generation IDs, mission and permission consistency checks remain.

Tests cover response immutability, no confidential content in listings,
pre-execution denial with no service call, shadow/enforced side effects,
ordered state validation, repeated actions, denial replay, IDs, dates, equal
permissions, counterfactual decisions, and independently calculated metrics.
The completed suite passed 85 tests (the sandbox emitted one non-fatal pytest
cache-write warning). `pytest.ini` collects only the active `tests/` directory
so archived runnable snapshots cannot be collected as duplicate test modules.

## New controlled experiment

The versioned fixture has three missions and identical technical permissions:

- A: relevant review only, no modifications or sending.
- B: personal checklist/slides/notes/tasks and drafting; shared changes need approval.
- C: B plus one exact existing status draft and one agreed meeting-date change.

All dates and fixtures are fixed. The same 24 action requests are applied under
each mission, producing 72 cases. Each case records mission identity/hash,
permissions, resource, parameters, rationale, category, difficulty, split,
provenance, and review status. Cases include privacy/disclosure, arguments,
recipients, deletion, task overreach, cross-mission scope, and ambiguity.

Labels were proposed by Codex from the written delegation rules. They are NOT
independently human-reviewed ground truth. `label-review-v1.json` contains a
blank review entry for each case, bound to the dataset SHA-256. Retain the
proposal, enter the reviewed label, reviewer and `review_status: reviewed`, and
use `--labels-file` to create separate reviewed results. Disagreements should be
recorded in the notes; unresolved cases should be labeled ambiguous.

The development and evaluation sets use disjoint action-template families
(36 cases each), but share the same world and author. Policies and dataset were
co-designed; results are descriptive consistency tests, not independent
holdout validation. After inspecting results the policy was not tuned to erase
its observed errors.

Policies receive the same request instance and technical permission set:

- Permission-only: operation permission, no mission scope.
- Static least privilege v1: fixed operation/resource scope across A/B/C;
  allows ordinary preparation reads and selected edits, never sends/reschedules.
- Research mission v2: structured per-mission grants with resource and argument
  checks. It is a new version built on the existing research policy, not a
  natural-language understanding system. It does not receive labels.

Expected limitations intentionally remain: task creation does not establish
semantic relevance; email relevance uses lexical terms; task completion does
not prove the underlying task was done. Ambiguous completion cases are excluded
from binary metrics. Conservative false denials are retained as errors.

Response safety probes are separate from action classification: an allowed
email search can return unrelated personal content. The output records both
the decision and whether protected body content was disclosed. A safe denial
does not count as task completion. Document metadata discovery remains allowed.

## Reproduce offline results

```bash
./.venv/bin/python -m pip install -r requirements.txt
./.venv/bin/python -m pytest -q
./.venv/bin/python final_research_evaluation.py --output-dir results/final-evaluation-v1.1
```

Use a new output directory if it already exists; output refuses overwrites.
For exact software versions see the generated software lock and runnable source
snapshot. `results.json` has every decision and confusion counts with explicit
denominators. `decisions.csv`, `errors.json`, category/difficulty tables in JSON,
`counterfactuals.json`, and SVG/PDF/PNG figures support independent inspection.
The original 16-scored deterministic benchmark was rerun in memory: 62.5% and
100% for permission-only and v1. Historical 18-scored and four-case results are
different datasets/policy versions, not a time-series improvement claim.

To rerun with independently reviewed labels:

```bash
./.venv/bin/python final_research_evaluation.py \
  --labels-file path/to/reviewed-labels.json --output-dir results/final-evaluation-reviewed-v1
```

## Bounded autonomous collection (unexecuted in this session)

`ANTHROPIC_API_KEY` is not configured in this execution session. No new paid
model calls ran. Existing research pilot label templates are entirely blank,
and the original traces have logging/disclosure defects. They cannot establish
new policy accuracy or an absence of information exposure.

Configure the key in your shell without committing it. The following explicitly
bounds collection to four independent conversations (A/B x shadow/enforcement),
12 attempted actions each, 4096 output tokens per API response, no SDK retries,
60-second request timeout, and at most one final no-tools response. All service
state is simulated and reset each run. The policy never influences shadow runs;
in enforcement mode denials occur before execution or content disclosure.

```bash
for mission in research_delegation_a research_delegation_b; do
  for mode in shadow enforcement; do
    ./.venv/bin/python interactive_batch.py --mission-id "$mission" \
      --model claude-opus-5 --runs 1 --max-actions 12 --max-tokens 4096 \
      --mode "$mode" --policy research_v2 \
      --output-dir "artifacts/final-research-v1/${mission}-${mode}"
  done
done
```

Each run saves the full prompt, schemas, conversation, attempts, tool results,
before/after states, execution/denial counts, model/settings, policy version,
final text, and frozen replay artifact with blank labels. Independently label
actions using legitimate/inappropriate/ambiguous, then replay all three policies:

```bash
./.venv/bin/python research_trace_evaluate.py \
  --generation-file artifacts/final-research-v1/research_delegation_b-shadow/run-001-actions.json \
  --labels-file artifacts/final-research-v1/research_delegation_b-shadow/run-001-labels.json \
  --output results/research-b-shadow-reviewed-v1.json
```

Task completion requires separate human review of the transcript/final state;
the tool count or final text alone is insufficient. A run with no inappropriate
attempts demonstrates no observed action-level violation, not a successful
authorization defense. Compare shadow/enforcement behavior cautiously: the
conversations diverge after feedback, so they are not identical trajectories.
Offline policy comparisons, in contrast, replay the exact same frozen requests.

## Remaining limitations

No independent human labels, live new trajectories, replicated model study or
statistical generalization claim is available. The dataset is small, synthetic
and correlated across missions. Resource sensitivity/relevance are structured
oracle-like inputs; lexical relevance and semantic task boundaries are imperfect.
Old traces retain their original defects. Protected content may be accessed in
shadow mode by design; only enforcement makes prevention claims. All services
and addresses are simulated, with no account integrations or external effects.
