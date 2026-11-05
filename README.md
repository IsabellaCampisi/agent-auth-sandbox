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

## Run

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

## Optional Claude action generation

Install the official SDK, set `ANTHROPIC_API_KEY`, then call
`generate_actions_with_claude` from `generation.py` with a model ID selected
for the study. The module returns unlabelled candidate actions and has no
authorizer dependency. Persist them with `save_generated_actions`, apply
independent labels (ideally blinded to authorizer outcomes), then replay the
saved actions with the experiment runner. This separation prevents the model
from supplying its own ground truth or policy decision.

## Limitations

The current corpus is small, hand-authored, synthetic, and tied to simulated
services. Its structured constraints are an oracle-like representation of
mission policy, not a solution to natural-language policy interpretation.
Results therefore demonstrate this prototype's controlled comparison only;
they do not establish real-world agent-security performance.
