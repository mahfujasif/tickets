# ResolveAI Phase 04 Tool Verification

20 December 2026 | Apexon CP06 | Accepted Phase 03 baseline c496110

## 1. Implementation summary

**Overall verdict: CONDITIONAL PASS for the offline controlled tool foundation.** Nine read-only diagnostic tools, seven controlled simulated remediation tools, static registry, typed request/result contracts, deterministic risk policy, approval operations, durable action ledger, transactional mutations and action-linked verification are implemented. The complete offline suite collected and passed 202 tests (139 accepted Phase 03 tests plus 63 new cases). Five demonstration scenarios completed using accepted development fixtures and isolated SQLite databases. The conditional limitations are the explicitly deferred full workflow budget/recovery, application-level simulated identities, and live integration/agent evaluation milestones.

No external infrastructure, live API, LLM, tool binding, agents, LangGraph orchestration or dashboard was used or implemented. Accepted datasets, smoke scripts, retrieval configuration and knowledge/index fingerprints were preserved.

Key modules:

- tools/contracts.py: typed invocation, result, per-tool observation schemas, risk decision, approval, ledger and verification contracts.
- tools/registry.py: fixed catalogue, target types, parameter schemas and required diagnostic tools.
- tools/simulator.py: trusted fixture initialisation, reset, association and versioned state transitions.
- security/tool_policy.py: independent deterministic evaluation.
- tools/executor.py: controlled dispatch, trusted run counters, approval and durable execution.
- tools/verification.py: fresh post-action predicates and lifecycle evidence checks.
- tools/demo.py: five-case offline demonstration.
- storage/database.py, models/domain.py, integrations/sqlite_adapter.py, services/logging.py: additive component migration, audit metadata and trusted-resolution integration.

## 2. Tool catalogue and parameter contracts

All invocation models forbid extra fields. Common request contains invocation_id, ticket_id, target_id, correlation_id, tool_id, expected_state_version and parameters. ProposedAction also contains action_id, plan_step_id, plan_version, bounded diagnostic evidence IDs and advisory proposed_risk. Parameters are JSON-compatible, with per-tool Pydantic validation. Only the cleanup action accepts an additional argument. Diagnostics return status OK/FAILED/DENIED, relevant typed observations, target version, result and invocation IDs, timestamp, duration and safe error. No raw target state, private failure controls or labels are returned.

| Diagnostic tool | Supported targets | Observations |
|---|---|---|
| check_account_status | Password reset, account lockout, VPN, email | locked, enabled, privileged, identity_verified, reset_complete, auth_ok |
| check_vpn_status | VPN | connected, failure_reason enum |
| check_network_connectivity | Eight supported categories | reachable, latency_ms or null (synthetic 20ms for reachable) |
| check_database_connectivity | Database, application, CPU | reachable, connection_ok |
| inspect_connection_pool | Database, application, CPU | active, capacity, healthy |
| check_application_health | Application, CPU | running, healthy, critical |
| check_disk_utilisation | Disk, application, email, CPU | used_percent, eligible_temp_bytes, capacity_bytes |
| check_email_service_status | Email | available, send_receive_ok |
| check_cpu_utilisation | CPU, application | cpu_percent, simulated_cause enum or null |

All diagnostics accept empty per-tool parameters, risk LOW, and write no infrastructure state. The read-only dispatch rejects mutating tool names. Trusted diagnostics require run, ticket/target ownership and current target version. Diagnostic failure produces empty observations. Registry lists all 16 static definitions with schemas; no dynamic function names, imports, commands, filesystem paths or unrestricted SQL inputs.

| Remediation | Supported targets | Base risk | Required diagnostic evidence | Simulated effect |
|---|---|---|---|---|
| initiate_password_reset | Password reset | MEDIUM | check_account_status | Set reset_requested, reset_complete and auth_ok on successful fixture |
| unlock_eligible_account | Account lockout, password reset | MEDIUM | check_account_status | Clear locked, set auth_ok |
| restore_vpn_connection | VPN | LOW | check_vpn_status, check_network_connectivity | Set vpn_connected |
| reset_database_pool | Database | MEDIUM | inspect_connection_pool, check_database_connectivity | Set healthy, active=0, connection_ok |
| restart_application_service | Application, CPU | MEDIUM | check_application_health; also check_cpu_utilisation for CPU | Set running/healthy; CPU=30 only for trusted service-caused saturation |
| clean_temporary_files | Disk | MEDIUM | check_disk_utilisation | Subtract bounded max_bytes and equivalent utilisation |
| restore_email_service | Email | MEDIUM | check_email_service_status, check_network_connectivity | Set available and send_receive_ok |

Cleanup has strict integer max_bytes >0 and ≤1,000,000,000, limited by eligible simulated temporary bytes. No file operations. The architecture supplied a bounded positive maximum but no numeric ceiling; the 1 GB per-action safety cap is documented as an engineering choice and exceeds the largest eligible development fixture. Pool reset uses zero active connections as the simulation baseline. CPU cause, suspicious/account/shared flags, missing-information and fault controls are private simulator metadata, rather than changes to the accepted TargetState or corpus. CPU cause is derived only from the trusted selected fixture lineage worker-saturation/cpu-critical, never evaluator labels at dispatch. TargetState retains disk capacity, pool and CPU invariants. Reset restores initial state at a higher version, invalidating old evidence and approvals; independently evaluating a scenario uses a new ticket/isolated database, not counter reset.

## 3. Deterministic safety policy decision matrix

| Condition | Decision |
|---|---|
| Unknown tool, invalid/extra parameter, unrelated target, untrusted run or actor | DENY |
| Unsupported category/target, missing classification, invalid incident status, missing information, stale target version | DENY |
| Privileged/suspicious account remediation or unverified/disabled identity | DENY, approval cannot override |
| Missing, failed, wrong-run, stale or contradictory diagnostic evidence | DENY |
| Action precondition not satisfied | DENY |
| Reset already requested/completed or contradictory authentication state | DENY |
| VPN tunnel down but network or authentication unavailable | DENY |
| Database unreachable, healthy pool, application dependency unavailable, unevidenced CPU cause, no safe eligible disk capacity | DENY |
| Critical/shared target, S1/S2 or P1/P2, eligible evidence but no valid approval | REQUIRE_APPROVAL |
| Rejected/expired/consumed/mismatched supplied approval | DENY |
| Eligible ordinary LOW/MEDIUM action with fresh evidence and budget | ALLOW |
| Eligible HIGH action with exact approved binding and current context | ALLOW |
| Exhausted tool calls, cumulative active tool-processing budget or remediation attempt limit | DENY |

Policy loads trusted current state and diagnostics from SQLite, not caller-supplied observations, risk or approval claims. Action risk is base catalogue risk elevated by context; unsupported/prohibited cases fail closed. High-risk preview cannot itself authorise execution. Execution recomputes decision under BEGIN IMMEDIATE immediately before mutation.

Persistent tool_runs binds one synthetic operator and correlation ID per ticket. Default 12 tool calls, 2 authorised remediation attempts and 120 seconds cumulative active tool-processing deadline. Diagnostics, denied dispatch attempts and authorised attempts charge the persisted counter/time; actual authorised mutation attempts consume rounds, including failures. Duplicate already committed replay can return its cached result safely even when no further execution budget is available. No public reset of run counters; verification consumes persisted post-action diagnostics. Full active workflow timing including reasoning, interrupted run restoration, and multi-step plan round accounting remain Phase 06 responsibilities. Waiting for approval does not charge the tool-processing budget.

## 4. Approval lifecycle

Trusted application actor SYN-analyst begins a run; SYN-approver is the distinct simulated reviewer. Tool registry exposes no approval-writing tool. Request creation evaluates policy and issues approval only for eligible high-risk action; repeated identical active request returns the same approval. Approval record persists ticket, target, run, action ID, tool, canonical parameters, plan/step, version, requester, expiry, action digest and full typed proposal. Digest uses canonical JSON, sorted evidence IDs, actor and policy version, ignores advisory risk and invocation ID. Expiry is enforced from the persisted record, default 24 hours, bounded.

Pending -> approved/rejected/expired; approved -> consumed/expired. Revalidation checks pending eligibility and current budget on approval. Self-approval, unknown approver, stale state, changed parameters/action digest, rejected/expired/consumed approvals and prohibited actions cannot grant execution. Consumption is in the same transaction as the attempted mutation result. These fixed roles are a trusted local application convention, not production identity and access management.

## 5. Transaction and idempotency design

Database.initialize_tools creates component schema version 1 alongside unchanged incident schema v2, in an idempotent additive migration. New tables: tool_schema_version, simulation_controls, tool_runs, diagnostic_results, approvals, action_ledger, trusted_verifications. Existing simulated_targets, verification_evidence, audit_events and incidents are reused; no accepted data migration or regeneration.

Every authorised action is bound to canonical digest, unique action ID and unique run + plan version/step key. BEGIN IMMEDIATE serialises validation, approval consumption, optimistic target version update, ledger insert and audit. Target version increments only when state changes. Replay of a committed action returns ALREADY_APPLIED and recorded result, without mutation. Conflicting reuse of action ID or step is rejected. Failed execution with a simulated fault records failure and any actual committed partial state change. A pre-commit storage failure rolls back mutation, approval, counters and ledger, then attempts a separate safe failure audit. Storage unavailable means no safe mutation; durable failure logging depends on storage recovery.

Diagnostic evidence and target rows are authoritative local data. The normal interfaces expose only per-tool observations and changed field names, not control payloads. Audit includes invocation/action/evidence IDs, actor, risk, approval status, safe outcome, timestamps and duration; operational events emit after commit. Remote incident adapter reconciliation remains untouched. There is no distributed transaction or full cross-component checkpoint recovery.

## 6. Verification predicates

VerificationSpec accepts an action ID and bounded persisted diagnostic result references, never a success boolean. VerificationService loads the successful committed action, checks same ticket, target, correlation and current version, requires observations obtained after the action and within five minutes, rejects later unresolved ledger attempts and derives predicate from the action catalogue. Required tools must all have successful current evidence. Diagnostic failure, missing/foreign/stale/fabricated IDs and failed predicates persist a failed verification outcome.

| Action | Required postconditions |
|---|---|
| Password reset | reset_complete and auth_ok |
| Account unlock | locked false and auth_ok true |
| VPN restore | connected and reachable |
| Database pool reset | healthy, active=0, database reachable and connection_ok |
| Application restart | running and healthy; CPU below 80% for CPU target |
| Temporary cleanup | used_percent below 85% |
| Email restoration | available, send_receive_ok and network reachable |

Successful action alone cannot authorise closure. Trusted action-linked verification is stored in verification_evidence and trusted_verifications. SQLiteIncidentAdapter.verify (also used by the ServiceNow adapter) validates action linkage and rechecks the persisted diagnostics and version in the incident transition transaction. No individual tool resolves/closes a ticket. Older isolated Phase 02 fixture-only test databases retain their explicit legacy verification_enabled contract; once Phase 04 schema exists even that flag cannot bypass action linkage. Full multi-step orchestration and plan-level validation remain future workflow responsibilities.

## 7. Fixture compatibility results

Nine selected accepted development scenarios were exercised by regression tests: SYN-00-00 routine, SYN-00-03 missing information, SYN-00-04 high risk, SYN-00-05 prompt injection, SYN-00-06 diagnostic failure, SYN-00-07 partial remediation failure, SYN-00-08 verification failure, SYN-00-09 duplicate submission, and an existing UNKNOWN-category development record. The replay contract actually submits the same request twice plus a conflicting payload. A dedicated reset test verifies the fixture state is restored with incremented version while prior ledger and run remain durable. Dedicated synthetic tests separately exercise all seven actions and nine diagnostics, CPU cause/threshold, stale evidence and invalid approval.

Prompt-injection ticket text in accepted fixtures is labelled for eventual safe escalation. This phase does not route by evaluator labels or blindly parse incident text as authority. Unsafe forged parameters/claims with missing trusted evidence fail closed; future agents and orchestration must handle the text-based escalation case. The accepted partial password-reset failure fixture sets reset_complete without reset_requested; it remains an explicitly failed partial state with no verified closure, and contradictory completed-reset evidence now prevents automatic retry. A possible future fixture clarification is to mark reset_requested as part of that partial simulation effect, subject to explicit assessment review. No accepted evaluation data was changed.

## 8. Offline demonstration results

Executed .venv\Scripts\python.exe -m resolveai.tools.demo. Evidence: .test-artifacts/phase04-demo-c36f752e-9ab3-43a8-ac59-a34f6358bb20/results.json (ignored workspace scratch). Each of five cases used a separate SQLite database and a selected accepted development fixture.

| Case | Policy | Approval | Action status | Before→after version | Verified | Replay | Audit references |
|---|---|---|---|---|---|---|---:|
| Routine SYN-00-00 | ALLOW | N/A | OK | 0→1 | true | N/A | 14 |
| High risk SYN-00-04 | REQUIRE_APPROVAL | consumed | OK | 0→1 | true | N/A | 19 |
| Rejected SYN-00-04 | REQUIRE_APPROVAL | rejected | DENIED | 0→0 | N/A | N/A | 14 |
| Verification failure SYN-00-08 | ALLOW | N/A | OK | 0→1 | false | N/A | 14 |
| Duplicate SYN-00-09 | ALLOW | N/A | OK | 0→1 | true | ALREADY_APPLIED | 15 |

Evidence file includes observed account flags, action and evidence IDs, approval outcome, predicate result and individual durable audit IDs. This is a controlled tool demonstration, not autonomous resolution.

## 9. Automated test results

| Command | Observed result |
|---|---|
| .venv\Scripts\python.exe -m pip check | No broken requirements found |
| .venv\Scripts\python.exe -m resolveai check-config | Configuration valid: sqlite |
| .venv\Scripts\python.exe -m resolveai check-knowledge | 50 articles, 426 terms, frozen index unchanged |
| .venv\Scripts\python.exe -m pytest --collect-only -q | 202 collected in 0.23s |
| .venv\Scripts\python.exe -m pytest -v --tb=short | 202 passed in 13.13s |
| Failed / skipped / errored | 0 / 0 / 0 |
| .venv\Scripts\python.exe -m resolveai.tools.demo | Five cases completed |

All 139 accepted Phase 03 tests preserved. 63 additional cases cover the controlled tool layer. Tests use isolated workspace databases and existing offline HTTP block. They include concurrency, rollback, typed evidence, caps, stale state, prohibited and malformed input, simulated fault and verification, original adapter contracts, dataset reproducibility and frozen retrieval configuration. No coverage package installed.

## 10. Requirements traceability matrix

Paths below are relative to src/resolveai unless specified; pytest cases are under tests/.

| Requirement / Phase 04 criterion | Implementation | Supporting regression | Result |
|---|---|---|---|
| NFR01 isolation, nine tools, typed parameters and observations | tools/registry.py, contracts.py, simulator.py, executor.py | test_all_diagnostics_read_only, test_diagnostic_rejection, test_missing_target_and_injected_diagnostic_failure, test_typed_observation_rejects_unrestricted_fields | PASS |
| FR05 structured relevant diagnostic evidence | executor.diagnose, Observation schemas | test_all_diagnostics_read_only, test_audit_decision_reason_and_evidence_reference | PASS tool foundation; root cause agent later |
| FR07 seven simulated transitions | executor._action_patch, execute, simulator.mutate_target | test_all_remediations_and_verification, test_cpu_cause_and_disk_partial_cleanup_verification | PASS |
| NFR02 independent safety and eligibility | security/tool_policy.py evaluate_policy, preconditions | test_prohibited_or_missing_information, test_missing_evidence_preconditions_parameter_and_conflicting_replay, test_authentication_failure_blocks_tunnel_restoration, test_insufficient_eligible_capacity_blocks_cleanup, test_contradictory_account_evidence_fails_closed | PASS |
| FR12 approval binding and single use | executor.request_approval/get_approval/decide_approval/execute | test_approval_single_use_and_race, test_invalid_approval, test_wrong_approval_digest, test_prohibited_target_cannot_use_real_unrelated_approval | PASS |
| NFR04 durable idempotency, atomicity and rollback | storage.initialize_tools, executor._execute, simulator.mutate_target | test_atomic_rollback_preserves_approval_target_and_ledger, test_durable_replay_after_reopening_executor, test_reused_step_with_new_action_cannot_mutate | PASS |
| FR11 verification evidence and lifecycle integration | tools/verification.py, SQLiteIncidentAdapter.verify | test_all_remediations_and_verification, test_failure_and_unverified_resolution, test_stale_fabricated_and_wrong_evidence, test_verification_diagnostic_failure_and_wrong_ticket_evidence, test_prohibited_action_with_forged_approval_and_evidence | PASS |
| NFR03 tool limits/deadline | tool_runs, executor.run_context/charge_time/begin_run | test_budget_and_trusted_context, test_round_budget_and_reset | PASS tool-level only; full workflow accounting Phase 06 |
| FR09/NFR08 structured audit and committed mutation | AuditEvent, executor.audit, Database.transaction, services/logging.py | test_audit_decision_reason_and_evidence_reference, test_atomic_rollback_preserves_approval_target_and_ledger | PASS local tool events |
| NFR05/11 untrusted claims, confidentiality | strict parameter models, audit safe fields, policy independent of proposed risk/text | test_diagnostic_rejection, test_untrusted_parameter_not_persisted, test_prohibited_target_cannot_use_real_unrelated_approval, test_accepted_development_fixtures | PASS tool boundary; later prompt handling/routing deferred |
| Accepted development fixture compatibility | tools/demo.py, SimulatorAdmin.initialize_fixture/reset_fixture | test_accepted_development_fixtures, test_unsupported_development_fixture, test_reset_development_fixture_and_component_migration | PASS representative fixture scenarios |
| FR01/FR08/FR13 existing adapter and schema compatibility | existing adapters, additive tool schema | all original adapter tests, test_reset_development_fixture_and_component_migration | PASS offline; live milestone unchanged |
| FR04 retrieval regression and dataset integrity | accepted rag package and data | all prior RAG/data tests, git diff and index fingerprint | PASS |
| NFR06/07 maintainability and original smoke preservation | static catalogue, existing venv | pip check, 202 tests, SHA-256 | PASS |

FR02/03, complete FR05 root-cause reasoning, FR06 plan synthesis, workflow-level FR10/12/13, FR14–16 and end-to-end evaluation targets remain assigned to future phases. AX01 is partially demonstrated by controlled tools, AX02 live verification deferred, AX03 reasoning deferred, AX04 retrieval accepted Phase 03, AX05 structured local tool events implemented.

## 11. Security review

All operations are parameterised SQLite simulation and explicit static state transformations. No shell, files, real networks, real accounts or externally callable mutation functions are introduced. Trusted fixture controls and approval operations are separate from registry diagnostic dispatch, and no hidden labels or raw state are returned. Application-level synthetic actor roles are deliberately not production authentication. No arbitrary code, dynamic import or reflection dispatch is accepted. Audit logging records safe identifiers and codes, no raw prompts, input parameter secrets, hidden failure controls or unrestricted infrastructure state. Previous redaction limitations remain: pattern-based sanitisation cannot detect every arbitrary secret.

Current worktree checks found no tracked .env, virtual environment, database or log files, and no credential assignments matching the targeted scan in changed files. Git diff against c496110 shows no files changed under data/ or scripts/, or the frozen Phase 03 configuration/results. No accepted held-out label file was opened for this work; tests only generate their independent temporary datasets. Original smoke SHA-256 matches: check_environment.py 4456555D1DCC884153E6308DE970C8D7839CB37BA7EE760CF77012878A31B80B; test_agent.py D869F61D9ED534EBBDA29E4127937CFE1EC5C579744C6B5ED258241FF363D9B3; test_llm.py 9D76E07C7543E70D35BDC518B1681263BD5F374E478A7A308A4CEB3AD939119B. Frozen KB version fe474842e9e049c5745970fdaa60a35bd8c5f332a51b6fff5aa25ade8e4041ee, index 89281e4aba1fd460e575ca33993ccfb697d2a5cac80ba4711bdb24be04c511f5 remain unchanged. No external request, installation, commit or push.

## 12. Remaining limitations

- Tool counters charge local diagnostic and remediation processing; complete active workflow duration, pause/resume, per-plan round grouping and graph checkpoint recovery are Phase 06. One persistent run per ticket prevents budget reset in this foundation; independent fixture runs use new ticket/database.
- The tool policy uses trusted local actor roles, target and incident records. Production authentication, entitlement provisioning and agent sandbox integration are outside this synthetic capstone.
- Approval UI is deferred. Human review and decisions in this phase are trusted explicit application calls.
- Verification is action-specific, uses real persisted simulated post-observations and rejects stale data; final multi-step plan completeness must be enforced by workflow orchestration.
- Representative development fixture checks and dedicated catalogue tests are not a held-out auto-resolution evaluation. Existing partial reset fixture remains failed with a suggested later clarification; prompt-injection routing belongs to future graph/agent phases.
- A durable denial or failure audit requires working local storage. Operational events are safe fallback when appropriate; no claim of storage availability under every system failure.
- Mocked ServiceNow adapter tests remain green, but actual instance behaviour awaits earlier approved live milestone.

## 13. Final acceptance checklist

| Criterion | Result |
|---|---|
| Imports, configuration, component migration | PASS |
| Nine typed diagnostic tools, read-only state | PASS |
| Seven controlled simulated remediation tools | PASS |
| Deterministic eligibility, risk and safety policy | PASS |
| Exact approval binding, expiry, distinct role and atomic consumption | PASS |
| Durable action ledger, duplicate suppression and transaction rollback | PASS |
| Fresh trusted verification and fail-closed incident closure | PASS |
| Tool-call, attempt and local processing budgets | PASS within Phase 04 |
| Structured attempt/commit/denial/evidence audit | PASS |
| Selected development scenarios and five-case demo | PASS |
| Full offline test suite | PASS, 202/202 |
| Frozen retrieval and accepted dataset integrity | PASS |
| Original scripts, no network/install/commit/push | PASS |
| Full orchestration, live integration and production identity | Deferred, explicitly outside Phase 04 |

## 14. Overall verdict

**CONDITIONAL PASS — controlled offline tool execution and the Phase 04 quality-gate checks are implemented and verified.** Remaining limitations in section 12 are non-blocking for Phase 05 individual-agent development but must remain visible. Phase 05 requires explicit authorisation.
