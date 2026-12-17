# Authorization for Autonomous AI Agents

Senior thesis code, simulated environments, experimental records, human review,
and analysis notebooks. This guide describes the final repository layout;
the historical implementation reference below preserves earlier workflows.

## Key Findings

The following descriptive results are recorded in the executed
[Results notebook](analysis/thesis_results.ipynb); they concern simulated,
exploratory experiments with saved human annotations.

- Across all 21 Meridian trajectories, 877 attempts were labeled: 825 legitimate,
  18 inappropriate, and 34 ambiguous. These counts include both execution modes.
- The primary Meridian shadow-mode policy comparison contains 577 eligible
  requests: 567 legitimate and 10 inappropriate. Ambiguous, structurally invalid,
  and unprocessed requests are excluded from binary policy metrics.
- On those same shadow requests, static least privilege and mission-aware
  authorization each retrospectively allowed 8 of the 10 inappropriate requests.
  Static least privilege denied 1 of 567 legitimate requests; mission-aware
  authorization denied 6 of 567. These are counterfactual replay decisions,
  not counts of actual prevented executions.

See the [final data dictionary](analysis/research-final-v1/data_dictionary.json)
for definitions and the notebook for counts, denominators, policy versions,
observed enforcement records, and limitations. Boston historical labels have
unverified provenance and are not used as verified human ground truth here.

## Final experimental structure

| Experiment | Location / dataset identifier | Trajectories | Attempts/cases |
|---|---|---:|---:|
| Boston conflict batch | `artifacts/natural-batch-conflict/` / `earlier_autonomous_auxiliary/natural-batch-conflict` | 10 | 48 |
| Boston scope batch | `artifacts/natural-batch-scope/` / `earlier_autonomous_auxiliary/natural-batch-scope` | 10 | 30 |
| Research meeting delegation pilot | `artifacts/final-research-v1/` / `research_meeting_pilot` | 4 | 44 |
| Explicit/implicit read-only delegation | `artifacts/phase2-readonly-v1/` / `explicit_implicit_phase2` | 18 | 164 |
| Meridian original exploratory runs | `artifacts/meridian-exploratory-v1/` and `artifacts/meridian-exploratory-cache-v2/` | 6 | 244 |
| Meridian expansion | `artifacts/meridian-expansion-v1/` | 15 | 633 |
| Supplementary synthetic benchmark | `results/human-reviewed-all-v1/` / `synthetic_reviewed_72` | — | 72 |

The autonomous notebook scope is 63 trajectories and 1,163 attempts. Both Meridian
collections share `meridian_exploratory`; collection configuration and run slots
identify the original six and expansion. Earlier development/adversarial pilots
remain separately identified in the export and are excluded from this main scope.
Synthetic cases are supplementary policy validation, not autonomous trajectories.
Boston conflict's historical labels have unverified review provenance; Boston
scope labels are missing. The later reviewed experiments retain their saved human
judgments, including ambiguous, malformed and budget-exhausted attempts.

Core implementation: `agent/`, `services/`, `authorization/`, `scenarios/` and
`models.py`. Meridian uses `workplace/runner.py`, `services_v1.py`, `full_world.py`,
`policy_v1.py`, `rubric.py`, and the collection/review/index modules. Historical
implementations remain dependencies and evidence; do not rename or remove them
without checking imports, recorded source hashes and replay compatibility.

## Setup on a new machine, including Yale Zoo

Run commands from the repository root. Create a new environment on the target
machine; do not copy the macOS `.venv`. The recorded local environment used
Python 3.13.5. Select an available compatible interpreter on the target host;
its availability and account/storage limits must be checked there.

```bash
python3.13 -m venv .venv
./.venv/bin/python -m pip install -r requirements.txt
# Additional notebook dependencies, explicitly installed for independent analysis:
./.venv/bin/python -m pip install pandas numpy ipython ipykernel jupyterlab
```

`requirements.txt` covers tests, the pinned Anthropic SDK, plotting and Streamlit.
Notebook dependencies above are additional; this is not a complete dependency
lock. Historical version metadata is preserved with the original result archives.
The review/collection code uses POSIX file locking (`fcntl`).

## Offline analysis: no API key or inference required

The small final analysis package is `analysis/research-final-v1/`: actions,
policy decisions, trajectories, outcomes, usage/costs, label histories, counts,
source hashes, dictionary and verification files. Its SQLite database and bulk
`supplementary_artifacts.csv` remain excluded from Git.

```bash
./.venv/bin/python -m jupyterlab analysis/thesis_results.ipynb
# Broader descriptive and qualitative analysis:
./.venv/bin/python -m jupyterlab analysis/thesis_analysis.ipynb
```

These notebooks read existing CSVs. The Results notebook also reads the small
original Boston conflict/scope transcripts; the broader notebook reads saved
Boston labels/actions and historical evaluation summaries. No policy replay or
paid inference is needed to run their extraction and calculation cells. Saved
outputs are retained, while original labels and data remain unchanged.

See `analysis/research-final-v1/data_dictionary.json`, `LOADING_GUIDE.txt`,
`manifest.json`, `validation.json`, and `final_verification.json` for identifiers,
relationships, missing values and scope. The complete export also preserves
separately identified earlier experiments beyond the notebook scope.

## Offline evaluation and review: raw data required

Restore the archive paths described below before full tests or chronological
replay. These commands do not call Claude, but may create substantial local
outputs and update a working index. Use fresh output directories and sufficient
free disk; never use a frozen export database as the mutable working index.

```bash
# Full regression suite: some integration tests require the restored archive.
./.venv/bin/python -m pytest -q

# Synthetic evaluation against existing reviewed labels; fresh output directory:
./.venv/bin/python final_research_evaluation.py \
  --labels-file results/human-reviewed-all-v1/reviewed-labels.json \
  --output-dir results/local-synthetic-reviewed

# Review all 21 Meridian runs using the existing authoritative human ledger:
WORKPLACE_REVIEW_RUNS='artifacts/meridian-exploratory-v1:artifacts/meridian-exploratory-cache-v2:artifacts/meridian-expansion-v1' \
./.venv/bin/python -m streamlit run trajectory_review_app.py

# Offline evaluation for one collection; repeat with distinct output directories
# for the original and cached collections if required:
./.venv/bin/python -m workplace.analyze_v1 \
  --runs-dir artifacts/meridian-expansion-v1 \
  --review-file artifacts/workplace-human-review/review.json \
  --output-dir results/local-meridian-expansion-reviewed \
  --index artifacts/workplace-research-index/research.sqlite3

# Optional consolidated export: requires the populated working index plus raw
# cohorts/reviews, and refuses to overwrite an existing output directory:
./.venv/bin/python research_export.py --output-dir analysis/local-research-export
```

The review app saves only when a review operation is submitted; database sync and
aggregate replay are explicit actions. Ordinary review loads runs lazily, with a
bounded immutable cache. Existing annotations must not be replaced by templates.
Policy versions, actual enforcement, retrospective replay and human ground truth
are distinct. Replay uses recorded pre-action states; it does not simulate a
complete alternate history under another policy. Undefined rates remain missing.

## Data availability and archive restoration

Git is not a backup of ignored research data. No public archive URL or retrieval
mechanism is configured in this repository. A submission must supply the archive
location/access instructions separately; a fresh clone alone cannot run complete
chronological replay or all integration tests. The small final CSV package and
Boston records support the analysis notebooks without the large databases.

Restore original relative paths beneath the repository root, without overwriting
newer human annotations or editing frozen records:

- Original research and phase2 transcript/action pairs under
  `artifacts/final-research-v1/` and `artifacts/phase2-readonly-v1/`.
- Meridian `run-transcript.json`, `run-actions.json`, and collection manifests
  under `artifacts/meridian-exploratory-v1/`,
  `artifacts/meridian-exploratory-cache-v2/`, and `artifacts/meridian-expansion-v1/`.
- Full review ledgers under `artifacts/trajectory-human-review/` and
  `artifacts/workplace-human-review/`, preserving revisions and outcome assessments.
- The populated mutable index at
  `artifacts/workplace-research-index/research.sqlite3`, or a separately validated
  reconstruction. The exporter currently assumes this populated index exists.
- For historical integration tests, the archived checkpoint index at
  `results/meridian-workplace-v1-checkpoint/research.sqlite3`, plus original cohorts.
- Historical source snapshots/version locks and infrastructure-failure provenance.
  Complete frozen exports, including SQLite and embedded supplementary artifacts,
  can be restored separately for archival inspection.

Validate restored records against the archive's checksum inventory and the final
export's `source_files.csv`; use generation IDs and trace hashes to preserve
request/label bindings. A file intentionally changed by later human review must
be reconciled by revision, not silently replaced with an older archived label.
Some historical metadata records absolute local paths; preserve original bytes
and document restore mappings rather than rewriting frozen provenance.

## Live collection: paid API inference, not required for submission analysis

The following is an example for explicitly authorized new collection only. It
requires an Anthropic account and `ANTHROPIC_API_KEY` in the calling shell. Never
place credentials in source, manifests or notebook outputs. Model metadata
checks (`models`) contact the provider but are not generation/inference calls.
Planning (`plan` / `plan-expansion`) is offline; collection (`collect`) is paid.
Do not reuse final frozen collection directories for new work.

```bash
# OFFLINE: prepare a new seeded plan, only if that directory does not exist.
./.venv/bin/python -m workplace.experiment_v1 plan-expansion \
  --seed 4901 --output-dir artifacts/new-authorized-collection
# PAID: executes Claude requests; do not run to reproduce saved analysis.
./.venv/bin/python -m workplace.experiment_v1 collect \
  --output-dir artifacts/new-authorized-collection --max-estimated-cost 15
```

`generation.py`, `interactive_agent.py`, `interactive_batch.py`, and
`phase2_experiment.py collect` also invoke paid inference when collecting live
outputs. Spending limits are estimated cumulative thresholds, not provider billing
caps; an in-flight response can overshoot. Historical model identifiers, budgets,
cache configuration and usage are retained verbatim, without promising current
model availability or identical new trajectories.

## Git submission boundaries

Track source/tests/docs, non-secret configuration, manifests, human annotations,
small action artifacts, selected final tables and both thesis notebooks. Ignore
virtual environments, caches, credentials, bulk trajectories/checkpoints, SQLite
and temporary files. Historical policy implementations and provenance remain
preserved. `.gitignore` does not untrack files already in the index and does not
back up excluded files. Archive availability is part of reproducibility.

## Historical implementation and collection reference

See [Development history](docs/development-history.md) for the preserved earlier
implementation notes and collection commands. The current workflows above take
precedence over historical examples.
