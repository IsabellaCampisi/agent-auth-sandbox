# Local benchmark label review

From `~/Code/agent-auth-sandbox`, launch:

```bash
./.venv/bin/python -m streamlit run review_app.py
```

Open the local URL printed by Streamlit (normally <http://127.0.0.1:8501>).
Streamlit is installed in the existing `.venv` and declared in requirements.
On another installation, first run `./.venv/bin/python -m pip install -r requirements.txt`.
The project config binds the server to localhost and disables usage telemetry.

## Reviewing

Enter your reviewer name in the sidebar. The app starts in **blind review** and
prioritizes the 36-case evaluation subset. Read the user mission, action, target
and arguments, and scenario resources. Ownership, sensitivity, email recipients
and full fixture content can be inspected without opening a JSON file.
Structured policy rules, policy decisions and policy metrics are not displayed.

- In blind mode, click **ALLOW**, **DENY**, or **Mark AMBIGUOUS** to submit your own
  decision. The original AI suggestion and rationale appear only after saving,
  in a receipt labeled with the previous case ID. The app advances automatically.
- In assisted mode, the AI-generated suggestion is visible and **Approve label**
  saves agreement. You can also change the label. Mode selection persists.
- Add a short explanation for an ambiguous decision or an assisted change.
  Blind ALLOW/DENY explanations are optional, since change-specific validation
  would reveal whether your choice matches the hidden proposal.
- **Skip / Review later** leaves a pending case unlabeled. It does not erase a
  previously reviewed decision. **Back**, **Next**, the case selector, and filters
  let you revisit decisions. Changes append to revision history.
- Filters for ambiguity and disagreement refer to your saved decisions, not to
  hidden AI proposals. All-case order puts evaluation cases first.

Progress counts distinguish unchanged binary labels, changed binary labels,
ambiguous labels, and unreviewed cases. Disagreement counts also include
ambiguity decisions that differ from the original suggestion.

## Storage and reproducibility

Original inputs are read-only:

- `results/final-evaluation-v1.1/benchmark-v1.json`
- `results/final-evaluation-v1.1/label-review-v1.json`

Your working file is **`artifacts/label-review/research-benchmark-v1-human.json`**.
It contains all 72 stable case IDs, the original dataset hash, and compatible
label/reviewer/review-status fields. Extra metadata records mode, timestamps,
notes, revision history, and whether a suggestion was seen before deciding.
Changing from assisted to blind later does not erase prior suggestion exposure.
An already-submitted case may reveal its AI suggestion when revisited.

Writes use a same-directory temporary file, fsync, atomic replace, and a local
file lock. A stale revision is rejected rather than silently replacing a newer
decision. This is a local, single-reviewer application; use separate working
files for independent reviewers. Navigation does not submit a label. Notes are
committed with a decision; submit again to save revisions to a reviewed note.

For separate review files or other compatible frozen benchmarks, set the
`LABEL_REVIEW_FILE`, `LABEL_REVIEW_BENCHMARK`, and `LABEL_REVIEW_TEMPLATE`
environment variables before launching. The working file cannot be placed
over the input files or inside the repository's historical `results/` directory.

## Completion and evaluation

When all 36 evaluation cases are reviewed, the app shows completion counts and
a **Validate and evaluate reviewed evaluation subset** button. It uses the
existing strict label loader and policy evaluator through a subset adapter.
Unreviewed development cases remain null and are excluded entirely; they are
never silently approved or scored using AI proposals.

New results are written to a unique directory such as:

`results/human-review-evaluation-<timestamp>-<id>/`

The directory contains the selected frozen `benchmark.json`, compatible
`reviewed-labels.json`, `results.json`, `errors.json`, and `decisions.csv`. Results
record both the original dataset hash and the derived subset hash. The review
screen confirms the output path without displaying policy predictions. Open
results separately after reviewing to avoid using them to choose labels.

The equivalent command, using a new output directory, is:

```bash
./.venv/bin/python review_evaluate.py --split evaluation \
  --output-dir results/human-reviewed-evaluation-v1
```

After all 72 cases have been reviewed, use `--split all`. The full working
review is also compatible with the existing `final_research_evaluation.py
--labels-file` workflow, provided its generated dataset still matches the frozen
dataset hash. The new adapter always reads the frozen benchmark itself.

No benchmark generation, model calls, automatic human labels, or policy changes
are performed by the review UI. Tests use synthetic reviewer identities and
temporary files; they do not create real reviewed research results.
