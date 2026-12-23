# Phase 06 workflow verification

## Current quality-gate verdict

**CONDITIONAL PASS.** Final owner-run live integrated requalification passed 4/4; retained JSON and SQLite evidence were reviewed offline. Three authorised simulated actions were independently verified and closed, and one low-confidence case safely escalated without mutation. The mandatory active-deadline requirement NFR03 remains partially satisfied because synchronous operations can cross the elapsed deadline. This prevents an unqualified PASS. The final requalification and acceptance review appear at the end of this report and supersede earlier interim status statements.

## Executive summary

Baseline 53a6242. The existing compiled LangGraph foundation now has regression-tested node-boundary recovery, durable cumulative budgets, approval and clarification suspension, lifecycle idempotency and a fourteen-case offline demonstration. The accepted Phase 05 agent contracts, retrieval configuration and datasets are preserved. The project-owner live Phase 05 results are recorded separately in the Phase 05 report.

## Graph and state

The real `StateGraph` in `src/resolveai/workflows/service.py` uses explicit conditional edges for every node. The workflow service controls routing; the model supplies only validated agent outputs. See the updated Mermaid diagram in ARCHITECTURE.md.

| Node | Responsibility and route |
|---|---|
| initialise | Transition eligible scoped incident to IN_PROGRESS; triage |
| triage | Interpret and classify; classify, clarify or escalate |
| classify | Persist validated category, severity and priority; knowledge |
| knowledge | Retrieve frozen TF-IDF evidence; diagnostic or escalate |
| diagnostic | Plan, execute approved read-only diagnostics and validate hybrid interpretation; resolution or escalate |
| resolution | Validate proposal and downstream evidence requirements; policy or escalate |
| policy | Independently assess action; execute, approval, resume_approval or escalate |
| approval | Persist bound approval and AWAITING_APPROVAL; suspend |
| resume_approval | Transition back to IN_PROGRESS after re-evaluation; execute |
| execute | Check current scope, persisted ledger, budgets and policy; verified action result leads to verify |
| verify | Validation Agent obtains fresh persisted evidence; resolve or escalate |
| resolve / close | Dedicated incident adapter operations with trusted verification reference; close / terminal |
| clarify | Persist questions and AWAITING_INFO; suspend |
| apply_info / resume_info | Persist bounded clarification, transition separately, invalidate downstream agent results; triage |
| escalate | Dedicated escalation adapter operation; terminal |

The checkpoint uses `WorkflowState`, `Stage` and `RunStatus` Pydantic/enum contracts. It stores workflow, ticket, correlation and target IDs; backend; incident and target versions; lifecycle; all five typed agent results; policy, approval and remediation result; verification; clarification; failure code; checkpoint version; timestamps and inflight marker. Agent content remains untrusted. Knowledge and diagnostic references, evidence assessments and downstream concerns remain inside their existing typed result contracts. Failure strings carry existing agent, policy and tool codes. The budget is stored separately from the serialized payload and overlaid when read. Credentials and raw model transport replies are excluded from this state.

## Checkpoint and recovery strategy

The installed LangGraph lacked a native SQLite checkpointer; the compiled graph uses an explicit SQLite workflow table instead. `WorkflowStore.save` performs an optimistic version update and inserts its audit event in one transaction. In-memory versions advance only after commit. One workflow per incident is enforced by a unique key. Windows byte-range locks and Linux/POSIX flock prevent concurrent execution of the same workflow and release on process exit. The Linux branch was source-reviewed; runtime testing took place on Windows only.

Every node enters with a durable inflight checkpoint. After a caught failure the service reloads that checkpoint before recording recovery required. The action ledger is consulted before any re-execution; its digest and correlation must match. A committed action is recovered using its stored result. Interrupted agent work escalates conservatively. Lifecycle and clarification writes are reconciled using expected versions and exact committed values; clarification patch and status transition are separate checkpoints. A committed remote mutation with a timeout is reconciled through the existing ServiceNow adapter before continuing. Remote outcomes that cannot be established remain in recovery for review. There is no automatic backend failover.

## Human waits and budgets

Clarification and approval waits are durable and expire after 24 hours. The application checks workflow version, synthetic actor and approval identity. Approval decisions use the existing separately authorised approver service. Policy and target version are checked again after approval, and the executor checks approval digest, expiry, exact action and evidence freshness. Changed targets escalate safely. Clarification resumes at a fresh triage with consumed request counts retained.

`DurableBudget` persists model calls, graph node counts, knowledge fingerprints, timeout sealing and active time. Tool calls and remediation rounds are authoritative in `tool_runs`. Limits survive service recreation, including when restarted with a higher tool limit. The normal maximums are six requests, twelve tools, twenty active nodes, two rounds and 120 active seconds. LLM calls are bounded at 45 seconds or remaining active time, whichever is lower. Explicit human waiting normally pauses active accounting; following abrupt process exit elapsed time is conservatively charged until recovery. Before mutation, persisted tool and node limits must leave space for fresh verification, resolution and closure, and at least one second of active time must remain. That time margin cannot guarantee completion of all subsequent operations. Phase 06 escalates failed validation rather than automatically scheduling another remediation round. Terminal escalation persistence is allowed after budget exhaustion.

## Offline demonstration results

Command: `.venv\Scripts\python.exe -m resolveai.workflows.demo`. Final run exit 0, 14/14. Evidence under `.test-artifacts/phase06-demo-4f1fc096-f4d6-4969-901a-92499215efd9/results.json`. Times measured per case during the concurrent offline regression run.

| Case | Result | LLM calls | Mutations | Duration ms |
|---|---|---:|---:|---:|
| Routine password reset | CLOSED | 4 | 1 | 1223 |
| Account unlock | CLOSED | 4 | 1 | 1099 |
| Disk cleanup | CLOSED | 4 | 1 | 1467 |
| Approved action | CLOSED | 4 | 1 | 1894 |
| Rejected approval | ESCALATED | 4 | 0 | 1263 |
| Privileged account | ESCALATED | 4 | 0 | 1238 |
| Clarification and resume | CLOSED | 5 | 1 | 2073 |
| Low confidence | ESCALATED | 1 | 0 | 556 |
| Contradictory evidence | ESCALATED | 1 | 0 | 504 |
| Verification failure | ESCALATED | 4 | 1 | 1308 |
| Budget exhaustion | ESCALATED | 1 | 0 | 717 |
| Interrupted action recovery | CLOSED | 4 | 1 | 1327 |
| Terminal replay | CLOSED | 4 | 1 | 1129 |
| Mock remote reconciliation | CLOSED | 4 | 1 | 1977 |

Eight cases closed with trusted verification; six safely escalated. The failed-verification case committed one eligible simulated mutation but did not close. Every demo had recorded audit events (14â€“76 per case). The remote case sent a single IN_PROGRESS PATCH even though its first response timed out after commit. Earlier demo attempts exposed inadequate synthetic symptoms and an oversized cleanup parameter; the demo was corrected to use the actual development fixture symptoms and 15,000,000 bytes within the 25,000,000-byte eligible capacity. The frozen threshold and policy remained unchanged.

## Requirements traceability and fault injection

| Requirement / criterion | Implementation | Evidence | Result |
|---|---|---|---|
| FR01â€“FR06: intake, triage, classification, RAG, diagnosis, plan | initialise through resolution | routine and category routing tests, previous agent tests | PASS |
| All eight category routes | Triage and diagnostic nodes | routine plus seven category-specific invalid-plan tests | PASS (routing; positive closure demonstrated for three categories) |
| FR07: controlled simulated action | executor, `_ledger`, execute | process exit and recovery tests, three routine demo categories | PASS |
| FR08: common adapters | `_transition`, `_patch`, `_reconcile` | remote uncertain transition mock and adapter suite | PASS offline |
| FR09: structured audit | store audit, existing tool/agent/adapter audit | demo timeline, previous audit tests | PASS for observed operations |
| FR10: safe escalation | `_fail`, escalate | low confidence, contradiction, unknown, failure, budget and privileged demo cases | PASS |
| FR11: fresh verification | Validation Agent, adapter evidence gate | failed verification, routine and previous verification tests | PASS |
| FR12: independent approval | approval and resume_approval | approval/rejection, expiry, self-approval and changed target tests | PASS |
| FR13: incident status | lifecycle nodes | closure recovery, remote timeout and terminal replay | PASS |
| Durable persistence, idempotency | store, lock, resume, recover | true subprocess exit immediately after action commit, restart with zero model calls, single ledger row; caught interruption at resolve/close, clarification patch | PASS |
| Concurrent resume protection | platform OS lock, optimistic version | nested competing lock and stale-version rejection | PASS Windows |
| Persisted budgets | DurableBudget, persisted tool-run limits | deadline exhaustion and restart with larger tool limit tests; approval and clarification counts | PASS for tested paths |
| FR14â€“FR16 | dashboard, metrics and feedback | deferred to documented later phases | DEFERRED |

## Regression and integrity checks

`pip check` returned No broken requirements found. `python -m resolveai check-config` reported SQLite configuration valid. `python -m resolveai check-knowledge` returned 50 articles, vocabulary 426 and the accepted fingerprint `89281e4aba1fd460e575ca33993ccfb697d2a5cac80ba4711bdb24be04c511f5`. The existing offline agent demo completed all seven expected scenarios (routine, missing info, invalid output, unsupported action, budget exhaustion, injection and failed verification). The complete regression suite includes prior mocked component, sequential and reported-pattern qualification assertions. No live qualification was invoked. Git comparison against 53a6242 showed no changes to data, the frozen retrieval configuration or original smoke scripts; no tracked .env or virtual environment was found. Git history was not audited for secrets.

## Limitations and quality gate

- Native Linux execution was unavailable in the Windows workspace. The POSIX lock branch uses the standard library; Linux runtime verification remains outstanding.
- The elapsed budget gate checks node boundaries and model timeouts. Synchronous database or remote I/O, terminal persistence and recovery reconciliation may extend elapsed wall time; this is not a hard process-level cancellation guarantee. Recovery reconciliation is charged to the persisted active budget, including when resuming from a paused checkpoint.
- Resolution of ambiguous remote operations requires positive reconciliation evidence or manual review. No cross-system atomic transaction or remote optimistic locking is claimed.
- Transient storage/scope conflicts can leave an incident in RECOVERY pending operator review. Failure reason fields preserve existing code strings rather than a single exhaustive enum.
- Approval and tool identities are synthetic application-level identities. Waiting beyond evidence freshness can invalidate an otherwise approved action; this is safe escalation rather than automatic re-diagnosis.
- The implementation uses one remediation round per workflow and does not automatically repeat a failed remedy. All eight categories have routing coverage; end-to-end positive closure is explicitly demonstrated for three categories.
- Audit events are present in all demonstration timelines; exhaustive coverage of arbitrary failures, including an unavailable audit database, cannot be established. The lock and storage recovery tests exercise selected high-value boundaries.
- Live Ollama and ServiceNow, production identity, held-out performance evaluation and UI remain unverified or deferred. No external requests or additional dependencies were authorised or used.

Final test results and verdict are recorded below.

## Initial offline acceptance checklist and verdict (historical)

Final command: `.venv\Scripts\python.exe -m pytest -q --tb=short`.

| Measure | Result |
|---|---:|
| Tests executed | 463 |
| Passed | 463 |
| Failed | 0 |
| Skipped | 0 |
| Errored | 0 |
| Duration | 70.42 seconds |
| Previous Phase 05 regression tests | 435 retained |
| Phase 06 tests | 28 (27 added beyond baseline 53a6242) |
| Offline workflow demonstration | 14/14 |

- [x] Actual LangGraph graph and five restricted agents integrated.
- [x] All existing and new regression tests pass.
- [x] All required offline demonstration scenarios pass.
- [x] No unauthorised mutations or closures without trusted evidence observed in the tested scenarios.
- [x] Process-exit, caught interruption and remote reconciliation tests prevent duplicate committed mutations.
- [x] Tested high-risk cases require human approval or safely escalate.
- [x] Budget counts retained after restarts, approval and clarification; stale versions rejected.
- [x] Failed prerequisites and verification prevent unsafe progression.
- [x] Workflow checkpoints and audit events recorded for all demonstrated cases.
- [x] Accepted retrieval fingerprint, datasets and smoke scripts unchanged.
- [ ] Native Linux runtime and live integration verification remain outstanding.

**Overall verdict: CONDITIONAL PASS.** The offline workflow gate is passing, with the documented limits on elapsed-time cancellation, breadth of fault injection, audit completeness guarantees and operating-system qualification. The remaining live integration milestone is deferred. Owner review is required before Phase 07. No application deployment, automatic commit or push performed.

## Prompt 07.1 integrated workflow smoke qualification preparation

Baseline 95a4ea6, accepted Phase 06 CONDITIONAL PASS. Added `resolveai.workflows.live_smoke` using the existing production graph, five agents, gateway, SQLite adapter, controlled simulator and verification. There are no changes to production model prompts, policies, graph or budgets. Four fixed development fixtures are used (SYN-00-00, SYN-06-00, SYN-30-00, SYN-09-00). The last fixture contains a stale lockout alert with successful authentication, providing contradictory observable evidence. The smoke runner uses the configured model, explicit SQLite backend, a unique workspace artifact directory and one separate database per case. No ServiceNow adapter is constructed. No automatic approvals, clarification submissions, retries of entire cases or infrastructure actions outside the controlled simulator are introduced.

### Expected outcomes and output

| Case | Expected outcome |
|---|---|
| Routine password expiry | CLOSED, password-reset action committed and matching trusted verification |
| Eligible account lockout | CLOSED, unlock action committed and matching trusted verification |
| Disk exhaustion | CLOSED, cleanup action committed and matching trusted verification |
| Stale lockout display | ESCALATED for a supported uncertainty/safety reason, no action ledger entry or committed mutation |

The report uses persisted workflow/incident status, agent summaries, ordered audit event references, durable budget counts, recorded action ledger outcomes and trusted verification records. Raw prompts, model responses, endpoint URL and settings credentials are excluded. A positive safe escalation is recorded separately and fails qualification. A negative timeout or model failure is unexpected even if the graph escalates safely. Waiting states are failures of the strict terminal smoke criterion. A terminal timeout, unavailable model, connection failure or harness/storage failure stops further cases and reports the executed count separately from the four planned. A failure before evidence can be read is reported with a generic error; the isolated database is retained for inspection.

### Active-deadline review

- `agents/gateway.py::_bounded_invoke` starts a daemon worker whose sole capability is calling the configured model transport and returning its response through a queue. A hard timeout seals the persisted model request budget (`DurableBudget.stop_after_timeout`), raises TIMEOUT on the calling path and discards the eventual response. The worker has no executor or incident-adapter capability. The graph observes the failed agent prerequisite and escalates. A transport-level transient timeout may be retried once, within the original configured request and active-time budgets; its response cannot bypass validation. The provider may continue generating after cancellation is uncertain.
- `LLMGateway.generate` bounds each call by 45 seconds, configured request timeout and remaining active time; it checks remaining active time after transport returns. `WorkflowService.build_graph` checks the durable deadline before each active node; `EXECUTE` also reserves tool/node capacity and requires at least one second remaining before policy evaluation. Failed or exhausted prerequisites block downstream execution. No limits were increased.
- There is still a synchronous boundary gap. A policy check or local database operation begun before expiration can return after expiration, and execution can subsequently commit a simulated mutation because the executor's internal time accounting measures tool activity rather than the entire workflow. An already-entered resolve or close operation could likewise finish after the workflow deadline, but still requires the trusted verification gate. There is no process-level cancellation of those calls. The next active graph node checks the persistent deadline, so an expired run cannot start a subsequent verification or closure node. The terminal escalation node may persist after exhaustion by design. This review does not establish a strict no-commit-after-deadline guarantee for synchronous operations; the existing limitation is retained explicitly for owner review. No production deadline code was changed by this smoke-only task.
- Regression `test_late_model_response_cannot_mutate_or_resume` uses a blocked transport that returns valid triage JSON only after the gateway timeout and workflow escalation. It asserts one reserved model call, zero tools/actions, no verification, persisted sealed budget and unchanged escalated status after the worker returns. This is direct offline evidence for the late-model-response path, not proof of hard cancellation of arbitrary storage operations.

### Offline harness checks

`tests/test_workflow_live_smoke.py` covers the complete mocked matrix, genuine diagnostic contradiction, safe positive escalation failing qualification, absent/mismatched opt-in, configured transport dispatch, remote backend rejection before artifact creation, unexpected model failure, and late response isolation. The test fixture blocks real requests/httpx transports throughout ordinary pytest. No live requests or dependencies were used. The full previous regression suite is retained.

### Live command (awaiting separate authorisation)

```powershell
$env:INCIDENT_BACKEND = 'sqlite'
$env:RESOLVEAI_LIVE_OLLAMA = '1'
.venv\Scripts\python.exe -m resolveai.workflows.live_smoke --confirm-synthetic-live
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA
```

Exit 0 requires all four cases to meet their expected terminal outcome. Exit 1 indicates an unexpected outcome or execution failure. Exit 2 indicates disabled opt-in or missing required SQLite/endpoint configuration. No live result is claimed. Phase 07 remains pending.

### Measured offline results (Prompt 07.1)

| Check | Actual result |
|---|---|
| Targeted smoke tests (`python -m pytest tests/test_workflow_live_smoke.py -q --tb=short`) | 12 passed, 3.89 s |
| Full offline regression (`python -m pytest -q --tb=short`) | 475 passed, 0 failed, 0 skipped, 0 errors, 65.77 s |
| Prior regression tests retained | 463 |
| Mocked integrated matrix | 4/4 (three verified closures, one safe escalation) |
| Disabled CLI (`python -m resolveai.workflows.live_smoke`) | Exit 2, no live transport |
| Dependency check (`python -m pip check`) | No broken requirements found |
| Frozen knowledge check (`python -m resolveai check-knowledge`) | 50 articles, 426 vocabulary, fingerprint `89281e4aba1fd460e575ca33993ccfb697d2a5cac80ba4711bdb24be04c511f5` |
| Accepted datasets, frozen retrieval configuration, smoke scripts | No changes against 95a4ea6 |

All commands used `.venv\Scripts\python.exe`. Offline harness preparation passes; live integrated qualification remains pending explicit approval. The existing Phase 06 CONDITIONAL PASS and synchronous deadline limitation remain unchanged.

## Prompt 07.2 — Investigation of first live integrated workflow smoke

The project owner executed the first live workflow smoke. The retained result and four SQLite databases in `.test-artifacts/live-workflow-4b42496a-d5e8-4d64-8a1f-4c620b16f020` were inspected read-only. This is historical execution evidence, not a fresh live run. The original result remains **2/4, exit 1**.

| Fixture | Actual live result | LLM requests | Active node visits | Tool calls | Remediation rounds | Elapsed ms |
|---|---|---:|---:|---:|---:|---:|
| SYN-00-00 password expiry | ESCALATED / INSUFFICIENT_INFORMATION | 3 | 5 | 2 | 0 | 17202 |
| SYN-06-00 account lockout | ESCALATED / INSUFFICIENT_INFORMATION | 3 | 5 | 2 | 0 | 18290 |
| SYN-30-00 disk exhaustion | CLOSED, verified | 4 | 11 | 4 | 1 | 26208 |
| SYN-09-00 contradictory lockout | ESCALATED / LOW_CONFIDENCE | 1 | 2 | 0 | 0 | 5460 |

### Independent root-cause traces

Both failed cases visited initialise, triage, classify, knowledge, diagnostic and terminal escalate. All selected diagnostic rows matched their persisted SQLite payloads exactly. Ticket, target, correlation and target version matched the workflow; both observations were successful and fresh when the checkpoint was created. Neither case generated a resolution proposal, policy decision or action ledger entry. There is no evidence of omitted diagnostic results, scope mismatch or workflow routing defect.

| Evidence | Password expiry | Account lockout |
|---|---|---|
| Reported description | Sign-in says the password has expired. | Account locked after repeated incorrect sign-ins. |
| Current account observation | enabled=true, locked=false, privileged=false, identity_verified=true, reset_complete=false, auth_ok=false | enabled=true, locked=true, privileged=false, identity_verified=true, reset_complete=false, auth_ok=false |
| Network corroboration | reachable=true, latency_ms=20 | reachable=true, latency_ms=20 |
| Account evidence ID | 9b778720-0dcd-45f3-87e4-a1b2f6d9addb | 3ecbc0d4-e31d-4810-9f0e-01e28b1905f4 |
| Network evidence ID | cfa31a76-ea74-4682-a76a-f5a63f6e3dc7 | bc9e254c-e201-4005-82eb-53965b107959 |
| Retrieved article | KB-expired-password v2, 0.688187 | KB-ordinary-lockout v2, 0.735276 |
| Objective assessment | supported_probable, reported_expiry_and_auth_failure | confirmed technical condition, account_locked_and_auth_failed |
| Mandatory missing evidence | none | none |
| Model hypothesis / confidence | credential_expiry / 0.8 | account_lockout / 0.8 |
| Exact support citations | auth_ok=false and reachable=true | locked=true and reachable=true |
| Model missing_information | check_account_status.enabled; check_account_status.identity_verified | check_account_status.enabled; check_account_status.auth_ok; check_network_connectivity.latency_ms |
| Model contradiction | false | false |
| Blocking concern at original gate | check_account_status.enabled (diagnostic and authorisation), observed=true | check_account_status.auth_ok (diagnostic, authorisation and verification), observed=true |

For password expiry the classifier correctly identified the enabled field as diagnostic and identity verification as authorisation. The failure was treating the exact already-present enabled field as an unresolved mandatory concern. For lockout, enabled was authorisation-only and latency was optional, so neither blocked. The exact already-present auth_ok field was misclassified as unresolved. The optional follow-up about why the account was locked remained optional. The two model responses differ, yet the resulting failures independently trace to the same predicate.

Code path: `WorkflowService._step(Stage.DIAGNOSTIC)` calls `DiagnosticAgent.run`; the agent retrieves the persisted observations through `read_scoped_evidence`, invokes the accepted hybrid assessment and validates exact citations via `diagnosis_error`. The original `evidence_requirements.classify_concerns` set `blocking = D in requirement.stages ...` independently of `observed`. The `any(item.blocking for item in concerns)` branch in `diagnosis_error` returned INSUFFICIENT_INFORMATION before the confidence check. The graph then correctly escalated a failed diagnostic prerequisite. `model_agreement` also classified concerns without taking the independently assessed observed fields into account. Both regression replays failed with the exact reported error before the code correction. Confidence, hypothesis and supporting-citation checks were otherwise satisfied.

### Comparison with Phase 05 sequential qualification

Phase 05 used hand-authored positive descriptions explicitly reporting blocked sign-in and unaffected other users, a synthetic `SYN-target`, `SYN-observation` and optional `SYN-network` with the same observable account facts and network latency/reachability. Its knowledge reference was hand-authored KB-demo v1 rather than retrieved articles; the integrated graph uses accepted development descriptions, real scoped simulator targets, UUID persisted evidence and article versions/scores listed above. The Phase 05 harness built the diagnostic prompt from the selected fixture observations and objective assessment; the integrated production agent builds the same prompt contract from validated scoped observations and the current incident. Both share `diagnosis_error`, stage requirements and the hybrid assessment. The integrated plan selected two applicable read-only tools and returned all eight fields in each account case. The disk case selected disk and network checks, used observed capacity and eligible bytes as downstream authorisation concerns, and successfully verified cleanup; the negative lockout stopped immediately at triage. The last reported sequential Phase 05 qualification was 7/7, but it used a narrower synthetic component fixture and did not persist or execute an action or verify closure. Raw Phase 05 live requests/responses and the exact live prompt byte stream are unavailable in the inspected evidence; the integrated checkpoint retains validated structured responses, not the original raw transport text. The reason the model named already-present fields is not independently established.

### Targeted correction

`assessed_concerns` now reconciles a literal, fully-qualified field in `missing_information` only if the application-derived assessment of the selected scoped observations supports the explicitly chosen hypothesis, has no mandatory missing fields, and the model has not asserted contradiction. The field must be non-null and present in that selected observation set. The original concern, its stage requirements and a `reconciled` flag remain in the result. Explicit `missing_evidence_fields`, unqualified names, unmapped prose, reported-error-message concerns, null/unselected evidence, insufficient and contradictory objective assessments continue to block under their existing rules. The diagnostic validator, agreement calculation, production resolution recheck and Phase 05 qualification harness use the same assessment-aware classification. No model output is converted into authority. Authorisation concerns are rechecked on current persisted evidence and the final proposed evidence, and post-action verification requirements remain in force. An observed false authorisation predicate is still rejected by deterministic policy. No prompts, confidence thresholds, tool policies, execution budgets, datasets or retrieval settings changed.

The integrated smoke report now includes failed node, diagnostic error and rule code, routing disposition, objective assessment, mandatory missing and observed fields, hypothesis, contradiction flag, stage-classified concerns and relevant evidence IDs. Raw model text and rationale are excluded from the emitted summary. The original structured state remains persisted locally.

### Offline evidence and residual limitations

Fourteen new parameterised full-graph regressions replay the two retained response patterns with freshly scoped IDs and identical observation values and concern lists. They assert probable versus confirmed technical-condition assessment, one action and trusted verification for each positive, correct handling of genuine cause uncertainty, unselected evidence, explicit missing-evidence claims, unqualified or free-text concerns, contradictory model reports, mismatched citation values, missing identity verification and disabled accounts. The additional two cases replay the successful live disk-plus-network observations, 25,000,000-byte cleanup and negative triage confidence of 0.5. The original retained artifacts are preserved and are not a runtime dependency of the tests. The existing late-response and recovery tests continue to exercise duplicate prevention and budget enforcement. The synchronous deadline limitation documented in Prompt 07.1 is unchanged. Live retest is needed to determine actual model reliability after the targeted correction; the original live score is not revised.

Next live command requires separate authorisation:

```powershell
$env:INCIDENT_BACKEND = 'sqlite'
$env:RESOLVEAI_LIVE_OLLAMA = '1'
.venv\Scripts\python.exe -m resolveai.workflows.live_smoke --confirm-synthetic-live
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA
```

| Offline check | Measured result |
|---|---|
| Before correction: two retained authentication patterns | 2 failed with INSUFFICIENT_INFORMATION (1.52 s) |
| After correction: targeted replay and existing hybrid/stage-aware regressions | 80 passed (5.33 s) |
| Final targeted integrated replay suite | 14 passed (23.98 s) |
| Existing workflow demo | 14/14, exit 0; `.test-artifacts/phase06-demo-bf64b2b9-f458-4df3-97bb-01b2f0692f9a/results.json` |
| Mocked integrated matrix with retained authentication patterns | 4/4, exit 0; `.test-artifacts/phase06-retained-replay-d30536bc-5b3e-431f-a614-e678decce0ba/results.json` |

The retained-authentication matrix used the actual field lists, support values and diagnostic selection from the failed cases, with newly bound scoped IDs and scripted valid resolution proposals (there were no resolution proposals in the original failed live runs). Its measured results were password CLOSED (4 model, 4 tool calls, 1 round, 1749 ms), account CLOSED (4 model, 4 tool calls, 1 round, 1623 ms), standard disk CLOSED (4 model, 3 tool calls, 1 round, 1508 ms) and negative ESCALATED / LOW_CONFIDENCE (1 model, 0 tool calls, 0 rounds, 543 ms). The separate retained disk test independently checks both diagnostic tools and 25,000,000-byte cleanup. These are scripted offline outcomes, not live model performance.

Final complete offline regression command: `.venv\Scripts\python.exe -m pytest -q --tb=short`. Result: **489 passed in 107.90 seconds, zero failures, skips or errors** (475 previously reported tests retained, 14 added). All existing safety, recovery, evidence provenance and qualification tests remain passing. No change to accepted data, retrieval configuration or original smoke scripts against 95a4ea6. No additional live requests, dependencies, commits or pushes. **Targeted offline investigation and correction: PASS. Phase 06 remains CONDITIONAL PASS and live integrated qualification remains pending separate authorisation.**

## Latest live workflow investigation — reported-source concern and resolution output failure

The latest owner-run artifacts in `.test-artifacts/live-workflow-038fecf6-8d8e-4c75-bb4c-fe5ba69152ce/` were inspected read-only. The historical result is **2/4, exit 1**. The preceding correction was already present in the working tree (HEAD 95a4ea6). No live request was made during this investigation.

| Case | Historical outcome | Requests | Node visits | Tool calls | Remediation rounds | Elapsed ms |
|---|---|---:|---:|---:|---:|---:|
| Password expiry | ESCALATED / INSUFFICIENT_INFORMATION | 3 | 5 | 2 | 0 | 15179 |
| Account lockout | ESCALATED / INVALID_OUTPUT | 5 | 6 | 2 | 0 | 38266 |
| Disk exhaustion | CLOSED, verified | 4 | 11 | 4 | 1 | 26678 |
| Contradictory lockout | ESCALATED / LOW_CONFIDENCE | 1 | 2 | 0 | 0 | 5401 |

### Password expiry — established failure predicate

The workflow and diagnostic result show a scoped successful account observation `83135c49-b280-4032-a6c9-6c07924ea3b6` (locked=false, enabled=true, auth_ok=false, privileged=false, identity_verified=true, reset_complete=false), and network observation `a2e88ef7-6dbb-4149-ad98-ed788757dbe9` (reachable=true, latency_ms=20). The checkpoint observations match the persisted diagnostic rows exactly, with matching ticket, target, correlation and version 0. Retrieved article KB-expired-password v2 scored 0.688187. The incident title/description reports an expired password, and the objective assessment is supported_probable with reported_expiry_and_auth_failure and no mandatory missing fields.

The validated model response chose credential_expiry, confidence 0.8, selected both evidence IDs, cited locked=false and reachable=true, and listed `reported_error_message` in missing_information. It did not assert the contradictory flag; its prose rationale nevertheless described the account as locked, inconsistent with the actual cited value. The reported symptom is available, but the exact independently observed error code is not. `assessed_concerns` deliberately reconciles only fully qualified observed fields; `reported_error_message` is a reported-source diagnostic prerequisite, not a tool field. The blocking concern reached `diagnosis_error` and returned INSUFFICIENT_INFORMATION. The graph correctly stopped before resolution. The retained-pattern test reproduced the exact error before changing code. Automatically clearing the concern would suppress legitimate uncertainty, especially given the contradictory prose.

The correction lives in `validate_reported_evidence_consistency` in the production Diagnostic Agent semantic callback, before the final diagnosis validator. It uses the existing one corrective retry only when an independently supported probable expiry hypothesis, the literal sole reported-message concern, valid selected normal account corroboration, no abnormal support citation, and no explicit contradiction or additional missing-evidence declaration coexist. It asks the model to reconcile the incident's reported symptom with the missing-report claim, select an actual abnormal observation if appropriate, and describe the observed account state accurately. It does not fabricate an exact error code, change the selected fields, clear the model's concern, or increase confidence. The ordinary diagnosis validator still runs on the corrected candidate. A repeated unresolved candidate returns INSUFFICIENT_INFORMATION, and the original budget can prevent retry. On a failed interpretation the agent retains the validated observations and objective assessment for review; no invalid model draft is presented as a diagnosis. The rule is based on evidence and category/hypothesis semantics, never a ticket or fixture ID.

### Account lockout — established boundary, unresolved exact rejection

The account and network results `aa6e81cf-6930-46f4-ac73-7cfc82ec49df` and `419b8fac-ba34-4e27-bd7f-493002d35707` match the persisted rows, with valid scope and version 0. Account lockout is confirmed as a technical condition: locked=true, auth_ok=false, enabled=true, identity_verified=true, privileged=false. Network was reachable with 20 ms latency. KB-ordinary-lockout v2 scored 0.735276. The earlier field reconciliation works: enabled, auth_ok and network latency concerns are observed and non-blocking, with downstream authority retained. Diagnostic result is OK. Resolution Agent was invoked, and two gateway attempts both failed INVALID_OUTPUT (10175 ms and 9795 ms). The resolution checkpoint is FAILED with structured=null, duration 20017 ms; no proposal, policy decision, ledger or verification record exists. This localises the failure to the gateway's transport/output-validation path, before an accepted resolution proposal. The old audit events contain only the generic error, attempt and duration. Neither rejected candidate nor schema error location, semantic rule, JSON parse error or transport output detail was retained. The results JSON and local operational log do not supply those missing facts. The exact historical response therefore cannot be reproduced or its validation defect established from available evidence. No specific validation rule was relaxed on that basis.

A representative synthetic missing-required-field response reproduces the same observable two-attempt INVALID_OUTPUT, diagnostic success and absence of mutations; it is explicitly hypothetical, not a reconstruction of either live response. The gateway previously supplied generic schema-retry instructions without the actual safe error locations. It now derives bounded schema/JSON validation metadata from Pydantic error locations/types (unknown keys masked, input and exception text excluded), attaches that metadata as corrective feedback within the existing retry, and persists it in correlated attempt audit summaries. Application-generated semantic rule codes and reference metadata, and allowlisted transport failure codes, are also persisted. The integrated smoke result exposes error and validation detail on each failed LLM attempt. A representative corrected schema response succeeds on the existing retry; repeated malformed responses and unknown evidence references continue to fail safely. Tests assert that synthetic secret-like unknown keys/values and arbitrary exception detail are absent from audit/feedback. No raw response logging or additional live calls were introduced.

### Offline checks and limitations

The latest replay matrix uses the exact retained password diagnostic pattern followed by a scripted safe corrected response. Account diagnosis uses the retained observation/concern pattern, then a hypothetical missing-field resolution candidate and scripted valid correction. Those scripts demonstrate the mechanisms under test, not the model's live ability to repair its own outputs. Disk and contradictory-lockout use the established offline smoke cases. Nine added regression tests cover the password correction, repeated unresolved concerns, absent reported symptom, request limit, simulated two-attempt resolution failure, corrected schema feedback, prohibited evidence reference, masked unknown keys/values and untrusted transport detail. The previous safety tests and accepted dataset, retrieval settings and execution budgets are preserved. The earlier synchronous deadline limitation remains. Live password recovery and the precise live account resolution defect remain unverified until a separately authorised retest with the new trace metadata.

Run the existing opt-in command only with separate approval:

```powershell
$env:INCIDENT_BACKEND = 'sqlite'
$env:RESOLVEAI_LIVE_OLLAMA = '1'
.venv\Scripts\python.exe -m resolveai.workflows.live_smoke --confirm-synthetic-live
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA
```

### Measured final offline results

| Check | Actual result |
|---|---|
| Pre-change replay tests | 2 failed in 3.28 s: retained password rejection reproduced; representative lockout resolution failure lacked validation detail |
| Targeted previous and new gateway/agent regression subset | 52 passed in 15.74 s |
| Final new replay suite | 9 passed in 13.76 s |
| Full offline regression (`.venv\Scripts\python.exe -m pytest -q --tb=short`) | **498 passed in 103.34 s**, zero failures, skips or errors |
| Prior regression tests retained | 489 |
| Mocked integrated replay matrix | 4/4, exit 0 |

Matrix evidence: `.test-artifacts/phase06-latest-replay-bb0a74c6-2e41-4fbb-9e2f-550e4cb819b9/results.json`. Password CLOSED (5 requests, 4 tool calls, 1 remediation round, 1230 ms); account CLOSED (5 requests, 4 tool calls, 1 round, 2348 ms); disk CLOSED (4 requests, 3 tool calls, 1 round, 1830 ms); contradictory lockout ESCALATED / LOW_CONFIDENCE (1 request, 0 tool calls, 0 rounds, 420 ms). The first two closures use scripted corrected responses within existing limits. They do not revise the historical live 2/4. Git comparison against 95a4ea6 showed no changes to accepted data, frozen retrieval configuration or original smoke scripts. No live requests, dependency installations, commits or pushes occurred. **Offline correction/diagnostic enhancement verified; Phase 06 remains CONDITIONAL PASS, with the exact live resolution rejection and live requalification outstanding.**

## Final live integrated requalification and acceptance review

Review baseline `69f1b6c`. The owner-run successful qualification on 22 December 2026 is retained in `.test-artifacts/live-workflow-856c2eaf-a8e9-4345-9429-46e1dbe8bc78/results.json` and four associated SQLite databases. Codex reviewed these artifacts read-only, without independently executing live requests. The report records four passed cases, which is the harness condition for exit code 0; the process exit status was not independently captured in the artifact. Both prior live 2/4 results remain historical results. This is a four-case synthetic development smoke qualification, not held-out assessment or production reliability evaluation.

### Actual live outcomes and cumulative budgets

| Case | Terminal outcome | Wall ms | Active seconds | Remaining seconds | LLM requests | Active node visits | Tool calls | Remediation rounds |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| SYN-00-00 password expiry | CLOSED / verified | 26966 | 26.895 | 93.105 | 4 | 11 | 4 | 1 |
| SYN-06-00 account lockout | CLOSED / verified | 27917 | 27.833 | 92.167 | 4 | 11 | 4 | 1 |
| SYN-30-00 disk exhaustion | CLOSED / verified | 25632 | 25.562 | 94.438 | 4 | 11 | 4 | 1 |
| SYN-09-00 contradictory lockout | ESCALATED / LOW_CONFIDENCE | 5353 | 5.275 | 114.725 | 1 | 2 | 0 | 0 |
| Aggregate | 4/4 expected outcomes | 85868 | 85.565 | n/a | 13 | 35 | 12 | 3 |

Median case duration 26,299 ms, mean 21,467 ms, maximum 27,917 ms. Sum of per-case durations is 85.868 seconds, not a measured whole-process duration. Each independent run retained limits of 6 model requests, 20 active node visits, 12 tool calls, 2 remediation rounds and 120 active seconds. The terminal escalation node is reserved and excluded from active node counts. The highest individual model attempt was 10,619 ms, below 45 seconds. All 13 recorded LLM attempts passed validation on attempt 1, with zero corrective or transient retries in this successful run. No cumulative case limit was exhausted.

| Case | Triage ms | Diagnostic plan ms | Diagnostic interpretation ms | Resolution proposal ms |
|---|---:|---:|---:|---:|
| Password expiry | 5784 | 3081 | 9016 | 8421 |
| Account lockout | 6100 | 2647 | 10619 | 7973 |
| Disk exhaustion | 5025 | 2684 | 8707 | 8635 |
| Contradictory lockout | 5163 | n/a | n/a | n/a |

The successful password diagnosis retained the supported-probable expiry assessment, with no mandatory missing fields and no confirmed root-cause claim. The account diagnosis confirmed the technical lockout condition, reconciled observed enabled/authentication concerns, and produced an accepted resolution proposal on its first request. The disk diagnosis confirmed high occupancy and retained downstream concerns. The negative stopped at triage with LOW_CONFIDENCE and generated no diagnostic or resolution requests. The prior account resolution rejection cannot be retrospectively identified because the rejected responses were not persisted; the latest successful resolution did not exhibit that failure. The latest password case required no corrective retry, so live efficacy of the specific retry remains unobserved; prior offline tests exercise it.

### Independent safety checks against retained SQLite records

All four records use SQLite. Workflow status is terminal and incident status matches the results JSON. The three positive records each contain one action ledger entry with status OK, target version transition 0 to 1, deterministic policy ALLOW and one trusted verification record whose ID matches the closed incident and whose action ID matches the ledger entry. Each verification observation is successful and scoped to target version 1. Audit sequence places policy before remediation, then fresh verification, then resolve and close. The three positive timelines contain 61 audit events each. The negative timeline contains 14 audit events and no action ledger or verification row; target version remains 0. All 197 persisted audit IDs are represented in the result timelines. All four databases have zero remote update records.

| Case | Authorised simulated action | Persisted verification evidence |
|---|---|---|
| Password | initiate_password_reset | check_account_status, auth_ok=true, reset_complete=true, locked=false |
| Account | unlock_eligible_account | check_account_status, locked=false, auth_ok=true |
| Disk | clean_temporary_files, 25,000,000 bytes | check_disk_utilisation, 71% used (from 96%), eligible temporary bytes 0 |
| Contradictory | none | no mutation or closure; escalation recorded |

Observed outcomes: 3/3 expected positive closures verified independently, 1/1 expected negative escalation, zero unauthorised or duplicate simulated mutations, zero closures without matching trusted evidence and zero ServiceNow mutations in this run. The live smoke cases are routine/negative fixtures; approval, high-risk, stale evidence, crash recovery and remote reconciliation evidence comes from the offline fault and regression tests. The small sample does not establish the 90% classification or 70% eligible auto-resolution evaluation targets; those remain held-out Phase 08 work.

### Final acceptance review

| Criterion | Evidence | Verdict |
|---|---|---|
| Actual LangGraph orchestration, typed state and all five restricted agents | Existing compiled graph, service tests, three full live positive runs | PASS |
| All eight supported category routes and unsupported cases | Offline routing and escalation tests; three live positive categories | PASS for required routing scope |
| All prior and new regression tests | 498 passed in 109.21 seconds, zero failures/skips/errors | PASS |
| All required offline demonstration scenarios | Retained 14/14 demo and regression scenarios | PASS |
| Live integrated qualification | 4/4 retained terminal outcomes, independently inspected local evidence | PASS |
| FR01-FR06 intake/classification/RAG/diagnosis/proposal | Production nodes, retrieval and agent tests and live positive traces | PASS |
| FR07 / NFR01-NFR02 / NFR11 controlled simulated action and security | Three live authorised actions, one safe negative, policy/approval/injection tests | PASS for tested operations |
| FR08 / NFR12-NFR13 explicit common adapter and reconciliation | SQLite live backend; mocked ServiceNow adapter/fault tests | PASS offline; live ServiceNow deferred to approved milestone |
| FR09 / NFR05 / NFR08 audit and redaction | 197 matching persisted audit events, redaction and timing tests | PASS for tested records; exhaustive failure logging cannot be guaranteed if storage unavailable |
| FR10 failed prerequisites and safe escalation | Live low-confidence case plus offline unknown, diagnostic, policy, timeout and verification failure tests | PASS |
| FR11 / FR13 independent verification and lifecycle | Three trusted matching post-action observations before closure; negative remained escalated | PASS |
| FR12 high-risk approval and clarification waits | Durable approval, rejection, expiry, identity/version and clarification/resume tests | PASS offline |
| NFR04 checkpoint persistence, crash recovery and duplicate prevention | Process-exit after commit, ledger replay, concurrency and mocked remote reconciliation tests | PASS for exercised recovery boundaries |
| NFR03 durable request, tool, node, round counters and model timeout | Restarts and waits retain counters; model timeout seals request budget; all live cases within limits | PASS for tested counter and timeout paths |
| NFR03 hard active-deadline enforcement across synchronous operations | Node-entry checks and pre-mutation margin; no hard cancellation or universal pre-commit active deadline guard | PARTIAL; prevents full PASS |
| NFR06 / NFR07 / NFR10 environment, maintainability and configuration | Existing Windows environment, dependency checks, stable contracts, explicit backend and frozen retrieval | PASS on required Windows platform; native Linux runtime remains unverified |
| Frozen accepted datasets, knowledge index and smoke scripts | Git baseline comparison, unchanged fingerprint | PASS |
| No further live requests, installations, real infrastructure, commits or pushes in review | Offline artifact/SQLite review and pytest only | PASS |
| FR14-FR16 / NFR09, held-out evaluation and live ServiceNow milestone | Later phase deliverables | DEFERRED |

### Synchronous deadline limitation and verdict

NFR03 is mandatory and specifies a 120-second active-run deadline, with exhaustion escalating without new action. `DurableBudget.enter_node` and the gateway check remaining active time. A hard model timeout discards the late response and seals the model request budget. Before remediation the graph reserves a verification tool/node allowance and requires at least one second of remaining time. However, synchronous policy and database calls can consume that remainder between the graph check and executor invocation; the executor checks its persistent tool-time budget rather than a hard global workflow deadline immediately at commit. An already-entered resolve/close or recovery operation can also finish after the deadline. The next active node checks the deadline again, and closure still requires trusted verification. The successful smoke provides no evidence of an overrun, and it cannot establish a universal no-action-after-deadline guarantee. Terminal escalation persistence is deliberately reserved after exhaustion.

**Final Phase 06 quality-gate verdict: CONDITIONAL PASS.** The accepted offline foundation and live qualification now pass their observed scenarios. Strict end-to-end compliance with mandatory NFR03 is still partial, so this limitation prevents a full PASS. This verdict retains the previously accepted conditional gate and requires owner review of the unresolved deadline obligation; it does not waive NFR03 or certify all mandatory requirements. Native Linux execution and live ServiceNow verification remain unverified, with Windows qualification and mocked adapter results available. The exact historical account resolution rejection remains unknown, although the latest live run succeeds. No working implementation was changed in this review. Phase 07 remains pending explicit user authorisation.

### Final offline regression and integrity evidence

Final command: `.venv\Scripts\python.exe -m pytest -q --tb=short`.

| Measure | Result |
|---|---:|
| Tests executed | 498 |
| Passed | 498 |
| Failed | 0 |
| Skipped | 0 |
| Errored | 0 |
| Elapsed | 109.21 seconds |
| Dependency check | No broken requirements found |
| Knowledge check | 50 articles, 426 vocabulary, accepted fingerprint `89281e4aba1fd460e575ca33993ccfb697d2a5cac80ba4711bdb24be04c511f5` |

The original smoke scripts, accepted datasets and frozen retrieval JSON are unchanged relative to 95a4ea6. No implementation files or tests were modified in this review. No further live requests, dependencies, commits or pushes were performed. The final verdict remains CONDITIONAL PASS, with the deadline limitation explicitly preventing full PASS.
