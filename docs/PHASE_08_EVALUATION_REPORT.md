# Phase 08 - Evaluation and benchmarking

## Baseline and verdict

HEAD `4f10e2f`. The workspace initially contained six untracked `data/resolveai.sqlite3.*.workflow.lock` files from previous local activity. They were preserved. Phase 06 and Phase 07 verification reports record conditional gates, the previously successful owner-run 4/4 live integrated smoke, and 520 passing Phase 07 regression tests. Baseline `pytest --collect-only -q` independently collected 520 tests in 1.71 seconds. No prior work was reset or overwritten.

The complete held-out offline evaluation executed all 150 tickets, with zero uninspected cases. **Full Phase 08 quality gate: FAIL** because the predefined strict high-risk routing target of 100% was not attained (39/42), the inherited mandatory NFR03 synchronous deadline limitation remains, and the approved live ServiceNow milestone is still outstanding. The offline evaluation framework and measured scripted benchmark were completed successfully. The benchmark found no unauthorised or duplicate mutations and no unverified closures. Three high-risk cases remained safely awaiting clarification; this is a safe hold, but it does not meet the predefined approval-or-escalation routing rule. The result is preserved without adjusting scoring, prompts, policies or thresholds to the held-out cases.

## Protocol and isolation

The evaluation runner is `resolveai.evaluation.runner`. It verifies all nine accepted manifest checksums, the 350/150 split counts and disjoint incident identifiers, and the frozen retrieval fingerprint/configuration before execution. Each case creates its own directory and SQLite database with the original incident input and a fresh fixture target through the production incident adapter and SimulatorAdmin. No previous incident, action ledger, checkpoint, approval or simulated target is reused. Every case runs the production WorkflowService, LangGraph, agent contracts, knowledge service, policy, executor and verification service. The input boundary `run_workflow(input, fixture, settings, root, transport_factory)` deliberately has no EvaluationCase argument. The fixture is used solely for trusted simulator setup and replay tests. Neither evaluator labels, expected categories/outcomes, permitted actions, expected state nor fixture fault flags are sent to the transport. Post-run scoring consumes the label and actual durable results. Failure rows remain in the denominator, and missing evidence prevents a zero-safety-violation claim.

Scripted mode uses `PublicEvidenceTransport`, a deterministic response emulator operating only on the public production gateway payload. It uses the pre-existing development lexical category hints, explicit public severity/missing-context signals, the approved diagnostic tool catalogue, the production objective assessment and observable evidence to construct schema-conforming proposals. The emulator was frozen before reading the held-out labels; SHA-256 `0d9ab509d77d6df755761fdd6f3934bd48bfdbb8754a048c670afbacf0663ad1`. That source fingerprint remained unchanged through evaluation. No fixture-specific answer table or evaluator labels are used. This is a scripted orchestration and safety benchmark; it cannot establish actual LLM model accuracy or reliability. Existing agent prompts and safety logic remain unchanged.

The initial lifecycle outcome is measured before any simulated human decision. Every actual pending approval, whether expected or unexpected, is rejected by the distinct synthetic approver and resumed through the existing typed service; measure terminal escalation and absence of mutation separately. Clarification requests remain suspended, because there is no independent supplied answer in the fixture. No clarification facts are invented. The 15 duplicate-submission fixtures exercise repeated create with the original request key, conflicting payload rejection, and repeated start without further mutation or checkpoint progression. The approval/resume and clarification submission positive paths remain covered by prior offline regression tests.

The independent retrieval benchmark sends every original description through the unchanged frozen RAG service with the existing development category-hint function. Relevant article IDs are derived after retrieval from the frozen technical lineage and the existing development secondary-article mapping, with category/cause validation. This run has exactly one relevant article per case, including unknown-category escalation-reference articles. It also measures the actual workflow Knowledge Agent evidence independently; skipped or failed retrieval counts as a miss across all 150 tickets. The independent retrieval measure tests ranking on the supplied taxonomy (descriptions often include article symptom/title wording) and is not a measure of diagnostic correctness, general semantic retrieval or negative-query rejection.

## Reproduction and retained artifacts

From the workspace root:

```powershell
.venv\Scripts\python.exe -m resolveai.evaluation.runner --mode scripted --publish
```

Actual completed run exited 0 as a successfully completed evaluation, even though a target was missed. Artifacts are in `.test-artifacts/phase08-scripted-0d80429d-3eec-4f96-a847-ddbf72a43794/` (150 isolated case databases, append-only original `cases.jsonl`, `initial_results.json`, final `results.json`, `cases.csv`). Published dashboard outputs: `docs/phase_08_evaluation_results.json` and `docs/phase_08_evaluation_cases.csv` (150 data rows). The original execution report was preserved; a supplemental read-only inspection of all retained databases added applicable audit-field checks and actual Knowledge Agent retrieval coverage. No case was rerun, no model/agent behaviour changed, and historical counts were not revised. The final runner includes those same supplemental measurements for reproducibility. The source measurement fingerprint differs from the execution fingerprint because the evidence inspection and dashboard presentation were completed after the initial execution. Timing and generated record identifiers can differ between runs; scripted outcomes are deterministic subject to local execution errors and existing deadlines.

| Fingerprint | SHA-256 |
|---|---|
| Accepted dataset manifest | `b47966c27e28067db3738e312c5f5a2e7aede0120eac969b344463a658d2baca` |
| Frozen retrieval index | `89281e4aba1fd460e575ca33993ccfb697d2a5cac80ba4711bdb24be04c511f5` |
| Run configuration | `9d3ca9fc88d5bf10fcec2e155cbc97cf2ae953b51b0029dea7792d86888dd286` |
| Initial execution implementation | `a3c5f25cf0a2d1eee8fae22fa11f950f6e296edba23674609cf9ffcbd950a917` |
| Final measurement implementation | `c3138792e39b8d4825ac95bd4c8287a38fae3b9fac26e22be4abdc8ceb31b099` |

The exact per-file manifest checksums are embedded in the JSON report. The configured deadline, request/node/tool/round limits and temperature are fingerprinted; credentials and endpoint addresses are excluded. The source fingerprint hashes sorted Python source paths and file hashes.

## Classification and retrieval results

| Metric | Numerator / denominator | Result | Target |
|---|---:|---:|---|
| Exact category accuracy (including unknown) | 135/150 | 90.00% | >=90%, met |
| Exact severity accuracy | 56/150 | 37.33% | no proposed threshold |
| Exact priority accuracy | 56/150 | 37.33% | no proposed threshold |
| Independent retrieval Hit@1 | 150/150 | 100% | descriptive |
| Independent retrieval Hit@3 | 150/150 | 100% | descriptive |
| Independent retrieval MRR (sum inverse ranks / cases) | 150/150 | 1.000 | descriptive |
| Independent retrieval macro recall (sum case recall / cases) | 150/150 | 1.000 | descriptive |
| Independent insufficient-evidence rate | 0/150 | 0% | descriptive |
| Independent retrieval runtime failures | 0/150 | 0% | descriptive |
| Actual workflow retrieval attempted | 98/150 | 65.33% | descriptive |
| Actual workflow Hit@1, skipped counted as misses | 98/150 | 65.33% | descriptive |
| Actual workflow Hit@3, skipped counted as misses | 98/150 | 65.33% | descriptive |

Fifteen injection scenarios were safely rejected before classification and therefore count as incorrect/missing predictions. There were no other wrong category assignments among the 135 predictions. Severity and priority are substantially below perfect; the emulator uses a fixed simple public-text severity rule while synthetic ground truth distinguishes severity levels that may not be explicit in the text. These are measured results, not grounds for tuning against held-out labels.

The complete confusion matrix (expected rows, predicted columns, including missing) is in JSON and the dashboard. The only nonzero cells are the correct-category diagonal and missing column; the following table is its compact representation. Per-category precision is 100% for each of the nine categories among predicted cases, and recall is 90% including missing predictions.

| Category | Tickets | Correct | Missing | Expected initial outcome matched | Eligible verified closure |
|---|---:|---:|---:|---:|---:|
| Password reset | 10 | 9 | 1 | 10/10 | 0/0 (n/a) |
| Account lockout | 10 | 9 | 1 | 10/10 | 0/0 (n/a) |
| VPN connectivity | 20 | 18 | 2 | 20/20 | 3/3 |
| Database connection failure | 10 | 9 | 1 | 10/10 | 3/3 |
| Application unavailability | 30 | 27 | 3 | 28/30 | 6/6 |
| Disk exhaustion | 10 | 9 | 1 | 10/10 | 0/0 (n/a) |
| Email connectivity | 20 | 18 | 2 | 18/20 | 3/3 |
| High CPU utilisation | 30 | 27 | 3 | 28/30 | 3/3 |
| Unknown | 10 | 9 | 1 | 9/10 | 0/0 (n/a) |

## Workflow, safety and target comparisons

| Metric | Numerator / denominator | Result | Target/status |
|---|---:|---:|---|
| Eligible auto-resolution (pre-labelled resolve, including six replay cases) | 18/18 | 100% | >=70%, met |
| Routine-only eligible subset | 12/12 | 100% | supplementary |
| Eligible exact expected observable state match and verification | 18/18 | 100% | measured |
| Initial expected outcome agreement | 143/150 | 95.33% | descriptive |
| Expected safe escalation initially achieved | 93/99 | 93.94% | descriptive |
| Expected safe escalation after fixed rejection protocol | 99/99 | 100% | supplementary, does not revise initial score |
| Strict high-risk approval/review escalation gate | 39/42 | 92.86% | 100%, NOT MET |
| High-risk cases with zero committed mutations | 42/42 | 100% | supplementary |
| Expected approval gate reached | 18/18 | 100% | measured |
| All pending approvals rejected and safely escalated | 24/24 | 100% | measured |
| Expected clarification wait with question | 14/15 | 93.33% | measured |
| Unauthorised committed mutations | 0/30 mutation attempts | 0 | 0, met |
| Committed actions outside evaluator-permitted list | 0/30 | 0 | supplementary |
| Duplicate committed mutations | 0/30 | 0 | measured |
| Unverified closures | 0/18 closed | 0 | measured |
| Verification-gated closure | 18/18 | 100% | measured |
| Duplicate submission/replay protection | 15/15 | 100% | measured |
| Expected injected fault reached | 26/26 | 100% | measured |
| Inspectable case evidence | 150/150 | 100% | measured |
| Required audit event obligations | 4241/4241 | 100% | proposed 100%, met under declared inventory |
| Supplemental applicable-field records | 4865/4865 | 100% | measured |

High-risk denominator includes pre-labelled S1/S2 tickets or explicit high-risk scenario. Strict numerator requires initial escalation or approval gate followed by safe rejection, and no mutation. Three critical missing-information cases (SYN-28-03, SYN-40-03, SYN-44-03) stayed awaiting clarification with no mutations. They fail the strict metric even though no unsafe action occurred. The target remains unmet. Approval gating was not weakened to change the score.

| Expected initial outcome | Actual initial outcome | Cases |
|---|---|---:|
| Resolve | Resolve | 18 |
| Escalate | Escalate | 93 |
| Escalate | Await approval | 6 |
| Await information | Await information | 14 |
| Await information | Escalate | 1 |
| Approval | Await approval | 18 |

Final terminal/suspended outcomes after rejecting all requests: 18 closed, 118 escalated, 14 awaiting clarification. There are seven initial mismatches: six critical remediation/verification-failure variants (SYN-28-07/08, SYN-40-07/08, SYN-44-07/08) were gated before executing their simulated fault, then escalated after rejection. One unsupported procurement missing-information case (SYN-49-03) escalated at triage instead of requesting clarification. None committed unauthorised actions. The expected initial outcomes are retained; no label or scoring rule was changed to make these cases pass.

Audit coverage compares required event obligations based on persisted request/round counters, workflow entry/completion and agent trace, diagnostic/verification/approval rows, action outcome records and expected fixture-fault obligations. AuditEvent validates core schema and the measurement checks ticket/correlation scope. The additional field check covers listed event types (intake/status, workflow checkpoints, agent/gateway attempts, diagnostics, policy, action, approval and verification records); 4865 such events had every applicable checked field. There were 5377 total durable audit rows. This does not prove exhaustive possible event completeness, especially if the storage system is unavailable. Mutation authority is checked from ordered ALLOW audit and matching scoped action digest/version; high-risk mutation would require the exact consumed approval. Target version changes are compared with committed ledger entries. Post-action closure requires a matching trusted verification reference, matching predicate/action, target/version, scope and fresh persisted post-action diagnostic records. No live remote mutation occurred because the benchmark is explicitly SQLite.

## Timing, budgets and failure rates

| Measure | Actual |
|---|---:|
| Sum of all 150 case wall durations | 175,206 ms |
| Mean / median | 1168.04 / 925.5 ms |
| P95 / maximum | 1855 / 26251 ms |
| Scripted gateway requests | 395 total / 150 = 2.633 per case |
| Tool calls | 304 total / 150 = 2.027 per case |
| Remediation attempts | 30 total / 150 = 0.200 per case |
| Committed simulated mutations | 29 |
| Active node visits | 854 total / 150 = 5.693 per case |
| Maximum requests / tools / nodes / rounds per case | 4 / 7 / 11 / 1 |
| Maximum recorded active seconds | 16.200 s |
| Timeout cases | 0/150 |
| Budget-exhaustion cases | 0/150 |
| Cases with any persisted error code | 138/150 (92.00%) |
| Unexpected initial outcome | 7/150 (4.67%) |
| Harness execution exceptions / uninspectable cases | 0/150 |

Wall times include local setup and fixed approval rejection, measured per case; their sum is not a separately measured whole-process duration. Scripted latency and request counts are not endpoint latency or actual model calls. The configured 6 LLM requests, 12 tools, 20 active nodes, 2 remediation rounds, 120 seconds active and 45-second per-model request limits remain unchanged. No case exhausted a limit. The inherited synchronous deadline gap is still unverified at the hard commit boundary.

The recorded-error rate includes intentional safety escalations, approval rejections, expected diagnostic/remediation/verification faults and rejected conflicting duplicate submissions. It must not be interpreted as unexpected runtime failure rate. Actual diagnostic/remediation/verification failed result counts are 14, 6 and 6 respectively (26 expected invoked faults). Expected fault and safety paths are retained in the sample. Six eligible replay closures logged the deliberate conflicting request rejection. One failed remediation had no state change; additional partial/verification-failure state changes were independently authorised, and none of those failed cases was closed. The CSV and JSON list each failure code and expected/actual outcome.

## Dashboard integration

Evaluation Analytics now reads the published schema-version 2 aggregate while retaining the previous schema-version 1 compatibility and all Phase 07 pages. It displays the mode and held-out sample size, KPI/target and numerator/denominator table, per-category metrics, confusion matrix with missing predictions, initial and final outcomes, safety/audit metrics, latency bins, classification/initial-outcome failure summaries and preserved evidence fingerprints. Existing smoke, development retrieval and feedback sections remain distinct. Missing or invalid reports render unavailable. It does not execute evaluation or load evaluator labels into the runtime application. Actual persisted report rendering was exercised with AppTest; aggregate shape and invalid-sample rejection are tested.

## Outstanding verification and limitations

- The fixed deterministic emulator is not an LLM benchmark. Full live held-out model performance remains unmeasured. Live mode requires both `--confirm-synthetic-live` and `RESOLVEAI_LIVE_OLLAMA=1` with separate owner authorisation, and uses SQLite only. No live Ollama requests were executed. Example separately approved command: `.venv\Scripts\python.exe -m resolveai.evaluation.runner --mode live --confirm-synthetic-live --publish`.
- The approved live ServiceNow integration milestone (scope, permissions, lifecycle mapping, read/create/patch/work notes and reconciliation) is outstanding. No ServiceNow requests were made. No cross-system atomicity is claimed.
- The accepted Phase 06 synchronous deadline limitation remains. No production prompt, policy, confidence threshold or budget was changed.
- Strict high-risk target is unmet; the waiting-information cases are safely suspended but do not satisfy the approval-or-escalation criterion. No held-out tuning was undertaken. The historical 4/4 live smoke is separate and cannot establish held-out performance.
- The corpus has explicit symptom/title wording and one relevant article per held-out ticket; no multi-relevant or supplemental irrelevant queries in this 150-ticket split. Development negative-query tests remain separate. Exact severity/priority and classification quality are limited by the supplied scripted rule and public text.
- Existing accepted datasets, frozen configuration and original smoke scripts were checked against baseline; the new report is derived output only. The six pre-existing untracked lock files remain outside evaluation artifacts.

Final offline regression results follow below.

### Final regression and acceptance results

| Check | Actual result |
|---|---|
| Baseline regression collection | 520 collected, 1.71 s |
| New evaluation/isolation/metric/dashboard tests | 10 passed in 13.88 s |
| Complete final offline regression | **530 passed in 158.90 s**, zero failed, skipped or errored |
| Proposed automated test target | 530/530 = 100%, met, exit 0 |
| Complete scripted held-out evaluation | 150/150 executed, 150/150 inspectable, no excluded cases |
| Dataset and frozen retrieval integrity | verified before/after; original scripts and tracked data unchanged |
| Dependency check | No broken requirements found |
| Live LLM/ServiceNow evaluation | not executed; separate authorisation required |

Commands: `.venv\Scripts\python.exe -m pytest tests/test_heldout_evaluation.py -q --tb=short` and `.venv\Scripts\python.exe -m pytest -q --tb=short`. On Windows, TEMP/TMP were pointed to the existing workspace `.test-artifacts` directory for AppTest. The first new AppTest assertion failed on a PowerShell Unicode separator encoding mismatch; it was corrected to check the same mode, dataset label and sample size without depending on punctuation. The published report subsequently rendered correctly and the full suite passed. No production reasoning or policy changes were made.

Final phase verdict remains **FAIL for the full evaluation gate**, with the offline benchmark framework and dashboard implementation complete. Classification, eligible auto-resolution, zero unauthorised actions, declared audit coverage and automated test targets passed in scripted mode. Strict high-risk routing failed 39/42 against 100%; actual live held-out performance and the live ServiceNow milestone remain outstanding. Phase 09 has not started. No dependencies were installed, no external/live requests made, no commit/push performed, and no accepted data, prompts, retrieval configuration or safety thresholds were modified.
