# Phase 06 workflow verification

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

## Final acceptance checklist and verdict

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
