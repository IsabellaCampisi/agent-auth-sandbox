# Research authorization evaluation v1

All labels are AI-proposed and pending independent human review. These are descriptive controlled results; the template split is not independent validation.

| Policy | Evaluation accuracy | False allows | False denials |
|---|---:|---:|---:|
| permission_only | 11/34 | 23/23 | 0/11 |
| least_privilege | 31/34 | 1/23 | 2/11 |
| mission_aware_research_v2 | 32/34 | 2/23 | 0/11 |

Agent behavior: no new Claude runs; credentials unavailable in this session. Historical pilot observations are in historical-audit.json and were not relabeled.

Response safety is reported separately from action classification: a legitimate search may still return unauthorized personal content under permission-only/static scopes. Document listings now return metadata only.

Known mission-policy error: broad task creation accepts an unrelated household task. Policy frozen for this evaluation; the mismatches remain visible in errors.json.

Limitations: synthetic world; small correlated counterfactual dataset; manually encoded scope; same AI author of cases and policy; no independent human labels; no claim of live prevention or population performance.
