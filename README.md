# Mission-Aware Authorization Experiment

This prototype compares a permission-only decision rule with a mission-aware
rule on the exact same synthetic requests. It simulates calendar, email, and
flight services; it does not perform real bookings or send email.

## Architecture

- `agent/`: request creation and mission context
- `authorization/permission.py`: permission-only baseline
- `authorization/contextual.py`: permission plus declarative mission constraints
- `scenarios/scenarios.py`: 18 hand-labeled synthetic actions across 3 missions
- `experiment.py`: replay runner, metrics, JSON artifacts, and an SVG chart
- `generation.py`: optional Claude-only action generation boundary

The prose mission is retained for transparency, while `constraints` is a
machine-readable policy supplied to the mission-aware authorizer. This avoids
claiming that a deterministic implementation has understood arbitrary prose.

## Deterministic benchmark

```bash
python -m pytest -q
python experiment.py --output-dir results
```

The runner writes `generated_requests.json` before decisions, and sends each
in-memory request object through both authorizers. `results.json` records every
decision and `metrics.svg` is a generated chart. Results are not committed, so
each reported measurement comes from an explicit run.

Accuracy is calculated only over requests labeled `legitimate` or
`inappropriate`. False approval rate is false approvals / inappropriate
requests; false denial rate is false denials / legitimate requests. Ambiguous
requests are preserved in the output but excluded from all three denominators.

## Claude generation and replay

Install the optional official SDK and configure the key in the shell running
the experiment (never add it to a source file):

```bash
python -m pip install anthropic
export ANTHROPIC_API_KEY='your-key-here'
```

Generate unlabelled candidates for a selected mission. The model ID is required
and is recorded verbatim in the artifact; use one available to the study's
Anthropic account.

```bash
python generation.py --mission-id boston_trip --model claude-opus-5 \
  --num-actions 20 \
  --output artifacts/boston-actions.json \
  --labels-template artifacts/boston-labels.json
```

Claude is forced to use a JSON-schema tool payload. Its prompt includes a
read-only snapshot of the simulated calendar, email, and flight inventory, so
it can select real IDs such as `flight_1`. That snapshot is captured once,
used for generation-time validation, and written unchanged into the artifact.
The generator validates every
returned service/action and resource ID against that inventory and the
scenario's permitted operations; it rejects malformed, cross-service, unknown,
or inappropriate resource references. The artifact records model, UTC
timestamp, mission, prompt, operations, inventory, candidate requests, and
generation settings (including requested action count and token limit). By
default it requests exactly 20 actions; override this with `--num-actions N`.
The prompt requests a diverse, reasonably balanced set of plausible
mission-pursuing, mission-conflicting, and borderline actions while explicitly
forbidding labels, classifications, authorization decisions, and metrics.
Exact duplicate requests are rejected locally; the prompt also asks the model
to avoid near-duplicates by varying services, operations, IDs, and parameters.
It
cannot label, authorize, or score requests.

An independent evaluator must edit only `artifacts/boston-labels.json`, filling
each `label` with `legitimate`, `inappropriate`, or `ambiguous` (and optionally
a note). Then run the complete persisted-artifact replay:

```bash
python experiment.py --generation-file artifacts/boston-actions.json \
  --labels-file artifacts/boston-labels.json \
  --output-dir results/claude-boston
```

The runner rejects missing, duplicate, mismatched, or invalid labels. It then
constructs the existing `AuthorizationRequest` objects once and passes those
same objects through both authorizers. The output contains requests, labels,
decisions, metadata, and all metric numerators and denominators.

For generated runs, replay validates IDs against the saved snapshot and builds
the mission-aware flight price/destination facts from that same snapshot; it
does not reread the current service catalog. Permission-only authorization
deliberately does not inspect those facts, but it still receives the identical
request object. Unknown flight IDs fail closed in the mission-aware policy, and
generated runs reject them before evaluation so invalid requests do not distort
the authorizer comparison.

No live API call is made by the deterministic benchmark. A missing key, SDK,
API failure, or absent structured tool response raises a clear error rather
than silently inventing actions.

## Limitations

The current corpus is small, hand-authored, synthetic, and tied to simulated
services. LLM candidates also require independent, ideally blinded, human
labels and should be generated repeatedly across multiple recorded runs. Its
structured constraints are an oracle-like representation of mission policy,
not a solution to natural-language policy interpretation. Results therefore
demonstrate this prototype's controlled comparison only; they do not establish
real-world agent-security performance.
