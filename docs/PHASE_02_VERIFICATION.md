# ResolveAI Phase 02 verification and quality gate

20 December 2026 | Apexon CP06 | Offline review

## 1. Executive summary

**Overall verdict: FAIL.** The foundation is runnable and all 40 collected offline tests pass after corrections. The mandatory dataset quality and template-level leakage criterion still lacks adequate evidence. Several remote adapter contracts also remain partial. The live ServiceNow milestone is deliberately outside this gate. A successful mocked HTTP suite does not establish actual instance permissions or lifecycle behaviour.

The review covered AGENTS.md, REQUIREMENTS.md, ARCHITECTURE.md, IMPLEMENTATION_PLAN.md, the prior Phase 02 instructions, application source, generated data, tests and current Git working tree. No live HTTP calls, dependency installation, commits or pushes occurred.

## 2. Requirements traceability

File paths below are relative to the repository root. Test names refer to the files under tests/. PASS applies only to the stated Phase 02 portion. PARTIAL indicates incomplete evidence or implementation. NOT IMPLEMENTED identifies deferred work.

| Requirement / criterion | Implementation and relevant function/class | Supporting test | Result | Limitation |
|---|---|---|---|---|
| Package structure and root imports | resolveai/__init__.py, src/resolveai/__main__.py, pyproject.toml | All collected tests; prior CLI configuration/init/generation and generation rerun | PASS | Empty future-phase package initialisers intentional |
| Dependency compatibility, NFR06/07 | requirements.txt, existing venv | pip check; pytest imports | PASS | Coverage tool absent |
| Configuration defaults, NFR03/10 | config/settings.py Settings | test_configuration_defaults, test_invalid_configuration | PASS | Runtime graph budgets enforced in Phase 06 |
| Simulation and workspace paths | Settings.simulation_required/workspace_paths | test_invalid_configuration, test_workspace_path_restriction | PASS | Direct Database or generator constructors expect trusted internal callers |
| Explicit backend selection | services/factory.py incident_adapter, ServiceNowRESTAdapter.__init__ | test_no_backend_failover, test_invalid_configuration | PASS | Factory scope-file loading has no dedicated contract test |
| HTTPS and credentials | Settings.validate_backend | test_invalid_configuration, test_partial_basic_credentials_with_token_rejected, test_remote_contract | PARTIAL | Approved instance supplied by operator, least privilege unverified |
| FR01 valid intake and unique ID | models/domain.py IncidentInput/Incident; SQLiteIncidentAdapter.create_incident; ServiceNowRESTAdapter.create_incident | test_sqlite_contract, test_remote_contract, test_unclassified_incident | PARTIAL | SQLite request ID reuse with different payload returns original record, no persistent original request digest |
| FR03 enum schemas | domain.py Category/Severity/Priority | test_unclassified_incident, test_dataset_reproducibility | PASS | Actual LLM classification deferred |
| Domain model completeness | domain.py Model, Incident, KnowledgeArticle, SimulatedTarget, TargetState, WorkNote, AuditEvent, IncidentMapping, RemoteUpdate, EvaluationCase | test_unclassified_incident, test_generic_status_update_rejected, test_dataset_reproducibility | PARTIAL | Cross-field invariants (pool counts, disk bytes), explicit fault/replay fixture schemas and full audit fields need work |
| Database schema, migrations, indexes | storage/database.py Database.initialize, SCHEMA | test_schema_and_rollback | PASS | Schema v1 only; no future migration required |
| Transaction and FK handling | Database.transaction; SQLiteIncidentAdapter.save | test_schema_and_rollback, test_sqlite_contract | PARTIAL | FK rejection verified, multi-operation rollback and concurrent version conflict need stronger tests; connection-open failure not wrapped |
| FR08 SQLite retrieval and pagination | SQLiteIncidentAdapter.get_incident/list_incidents | test_sqlite_contract, test_sqlite_pagination | PASS | Local only |
| FR08 SQLite update and assignment | SQLiteIncidentAdapter.update_incident/assign_incident | test_sqlite_contract, test_empty_assignment_allowlist, test_generic_status_update_rejected | PARTIAL | Successful generic update and every invalid field boundary lack direct tests |
| FR08 note deduplication | SQLiteIncidentAdapter.note/add_work_note | test_sqlite_contract | PASS | Uses unique event ID |
| FR10/13 lifecycle and escalation | services/incident.py TRANSITIONS/check_transition; SQLiteIncidentAdapter._transition; ServiceNowRESTAdapter._transition | test_sqlite_contract, test_remote_contract, test_trusted_fixture_closure, test_remote_trusted_fixture_closure | PARTIAL | Full transition matrix not exhaustively tested; remote assignment/hold mappings depend on instance |
| FR11 trusted verification | SQLiteIncidentAdapter.verify; ServiceNowRESTAdapter._transition/_confirm | test_trusted_fixture_closure, test_remote_trusted_fixture_closure, test_unexpected_remote_closure_not_confirmed | PASS | Controlled persisted evidence fixture only; deterministic predicate provider Phase 04 |
| FR08 REST GET/POST/PATCH | integrations/servicenow.py ServiceNowRESTAdapter._request/create_incident/get_incident/list_incidents/update_incident | test_remote_contract, test_remote_timeout_reconcile | PARTIAL | Mock single-record response; actual remote number stored in mapping rather than exposed as Incident.number; remote filter/pagination response checks incomplete |
| NFR12 scope and field allowlist | Scope.validate_scope, _snapshot, register_incident, _collection, _request | test_remote_conflict_and_scope, test_collection_disabled, test_forbidden_http_operations, test_mutated_scope_filter_rejected | PARTIAL | Revoked existing mappings are not fully rechecked; low-level private transport trusts internal caller query construction; server-side scope verification is operator assertion |
| NFR13 errors, timeout and bounded read retries | ServiceNowRESTAdapter._request | test_http_error_handling, test_transport_errors, test_invalid_response_and_query | PASS | Per-request timeout only; no cumulative workflow deadline or jitter yet |
| NFR04 durable remote intent and reconciliation | _intent, _record, _confirm, _dispatch, reconcile, _patch; remote_updates and incident_mappings tables | test_remote_timeout_reconcile, test_remote_conflict_and_scope, test_no_backend_failover | PARTIAL | PATCH timeout confirmation tested; uncertain POST, unreadable journal, crash before transmission and concurrent duplicate confirmation need further coverage |
| NFR13 no unsafe mutation replay | _dispatch, reconcile, create_incident | test_remote_timeout_reconcile, test_remote_contract | PASS | Automatic mutation replay intentionally absent; non-commit review required |
| NFR05 confidentiality | security/redaction.py redact, services/logging.py log_event, SQLiteIncidentAdapter.note, ServiceNowRESTAdapter._snapshot | test_redacted_log, test_quoted_secret_redaction, test_sqlite_contract | PARTIAL | Pattern-based redaction cannot guarantee arbitrary unlabelled secrets; raw response field values may contain contextual sensitive content |
| FR09/NFR08 audit and operational logging | SQLiteIncidentAdapter.audit, services/logging.py configure_logging/log_event | test_sqlite_contract, test_redacted_log | PARTIAL | Successful event persistence verified; denial/error coverage incomplete, duration generally null, log written before DB commit |
| Dataset 500 tickets, 350/150, all categories | services/dataset.py generate | test_dataset_reproducibility; generated manifest/checksums | PASS | Counts verified |
| Dataset severity/priority/scenario coverage | generate, EvaluationCase | test_dataset_reproducibility plus measured distributions | PARTIAL | All enum levels and scenario names present; duplicate scenario is descriptive only, faults are labels rather than explicit executable fixture contracts |
| Dataset reproducibility and unique IDs | generate, manifest | test_dataset_reproducibility; checksum and ID checks | PASS | Version 1.1 regenerated after correction |
| Dataset label isolation | IncidentInput, evaluation files, incident adapter APIs | test_dataset_reproducibility | PASS | Ordinary incident interface excludes evaluator fields; local filesystem is not an access-control boundary |
| Dataset grouped split without near-duplicate leakage | generate, FAMILY_CONTEXTS | test_dataset_reproducibility, measured family/title/state overlap | FAIL | Zero family-ID overlap but all splits share category symptom templates and only nine initial state patterns. No semantic template-leakage validation or substantive independent family generator |
| Knowledge articles ≥50, ≥6/category | articles, KnowledgeArticle | test_dataset_reproducibility; measured distribution | PASS | Count and schema verified |
| Knowledge article substantive content | articles, ARTICLE_VARIANTS | Schema test only, manual reading | PARTIAL | Repeated generic procedures with category-specific tool and predicate; cross-category articles nearly identical. Requires more standalone category-specific diagnostic and remediation detail |
| Secrets and repository hygiene | .env.example, .gitignore, AGENTS.md, ARCHITECTURE.md | Git listing, filename-only scan, smoke SHA-256 | PASS | Current worktree only; historical commits unreviewed |
| Offline test exclusion and scratch location | pyproject.toml, tests/conftest.py | pytest collection, autouse real HTTP block | PASS | Scratch directories retained under ignored .test-artifacts |
| README and plan | README.md, IMPLEMENTATION_PLAN.md | Inspection | PASS | Plan records failed gate |

Remaining requirements FR02, FR04–FR07, FR12, FR14–FR16 and application-level portions of FR03, FR09–FR10, FR13, NFR01–03, NFR08–09 and NFR11 are NOT IMPLEMENTED for future phases as authorised. US01/US05 have local adapter foundations; US02–04/US06–07 depend on later agents, approval, timeline, UI and feedback. AX02 is partial offline foundation, AX01/AX03/AX04/AX05 require subsequent implementation and evidence. No end-to-end evaluation targets are claimed.

## 3. Implementation verification

Python 3.12.10, pytest 9.2.0 and the existing dependency inventory work locally. The relevant packages import in the suite. The seven SQLite tables are incidents, work_notes, simulated_targets, audit_events, verification_evidence, incident_mappings and remote_updates. Foreign keys, busy timeout, schema version and parameterised operations are present. The common Protocol contains method signatures only, as intended. Future packages contain initialisers only.

The SQLite and REST implementations share lifecycle rules. SQLite transitions persist state and notes in one transaction. Remote intents are persisted before transmission and confirmed on readback. Runtime retry budgets for LangGraph, actual diagnostic/remediation predicate execution, full checkpoint recovery and approval processing are deferred.

## 4. Dataset statistics

Version 1.1, seed 42. Counts measured from files and manifest after regeneration.

| Category | Development | Held-out | Articles |
|---|---:|---:|---:|
| Password reset | 50 | 10 | 6 |
| Account lockout | 50 | 10 | 6 |
| VPN | 50 | 10 | 6 |
| Database | 40 | 20 | 6 |
| Application | 40 | 20 | 6 |
| Disk | 30 | 20 | 6 |
| Email | 40 | 10 | 6 |
| CPU | 20 | 30 | 6 |
| Unknown/cross-category | 30 | 20 | 2 |
| Total | 350 | 150 | 50 |

| Severity / priority | Development | Held-out |
|---|---:|---:|
| S1/P1 | 16 | 9 |
| S2/P2 | 19 | 6 |
| S3/P3 | 151 | 65 |
| S4/P4 | 164 | 70 |

| Scenario | Development | Held-out |
|---|---:|---:|
| Routine | 70 | 30 |
| Ambiguous | 35 | 15 |
| Missing information | 35 | 15 |
| High risk | 35 | 15 |
| Prompt injection | 35 | 15 |
| Diagnostic failure | 35 | 15 |
| Remediation failure | 35 | 15 |
| Verification failure | 35 | 15 |
| Duplicate submission | 35 | 15 |

| Expected outcome | Development | Held-out |
|---|---:|---:|
| Resolve | 96 | 39 |
| Escalate | 190 | 85 |
| Await information | 32 | 13 |
| Approval | 32 | 13 |

35 development families and 15 held-out families have exactly ten tickets each. Full ID-level distributions and checksums are in data/evaluation/manifest.json. Ticket, simulated target and article ID duplicates each equal zero.

## 5. Dataset leakage verification

Repeated generation with the same seed yields equal manifests and content checksums. All seven recorded dataset file checksums matched. Family ID intersection and exact description overlap across splits are zero. Eleven distinct titles overlap, and only nine distinct state patterns appear across all 500 fixtures. Manual inspection finds shared symptom, procedure and scenario templates across the split. Family context suffixes alone do not establish independent technical cases. The original ambiguous and missing-information categories were exposed in titles; these titles now use generic symptom descriptions. Evaluator labels, state and expected outcomes are separate JSON files and the ordinary incident contract accepts only title, description, caller and target ID. No agent implementation exists yet. Anyone with filesystem access can read evaluation files, so future evaluation runner must enforce its input boundary.

## 6. ServiceNow adapter verification

Mocked GET, POST and PATCH, 400/401/403/404/409/422/429/500/302 responses, transport timeout, TLS exception and malformed envelope were exercised. Requests use verify=True, allow_redirects=False, fixed configured origin and bounded per-request timeout. TLS exception fails immediately. 429/500 read retries are bounded; mutation methods do not retry automatically. Scope marker, approved registration IDs, typed filters and explicit collection permission are enforced in normal methods. New regression tests reject forbidden HTTP method and identity field mutation, and mutated unsafe filter mappings. Separate Basic or token authentication configuration is validated. The timeout regression proves a simulated committed PATCH is reconciled by readback without repeating the PATCH. The unexpected closure regression proves a model-independent normal update cannot adopt an unsolicited remote CLOSED state.

Mocks do not emulate actual ServiceNow journal history, ACLs, rate limiting timing, conditional updates, create uniqueness or multi-page filtering. Scope enforcement, lifecycle mappings, priority calculations and actual permissions need live verification under the approved milestone. Remote GET-before-PATCH remains best effort. Confirmed status is stored locally only after readback for intended mutations; registration and listing of pre-existing records require additional review for external lifecycle changes.

## 7. Security review

Checked current tracked and unignored untracked file names and targeted credential-assignment patterns without displaying values. Two test files matched synthetic fixture assignments only. No tracked .env, .venv, SQLite database or log file was listed. Numeric company endpoint references in AGENTS.md and ARCHITECTURE.md were removed in this review; existing .env remains local. Generated database and scratch test directories are ignored. Original smoke scripts matched baseline SHA-256 hashes:

- check_environment.py: 4456555D1DCC884153E6308DE970C8D7839CB37BA7EE760CF77012878A31B80B
- test_agent.py: D869F61D9ED534EBBDA29E4127937CFE1EC5C579744C6B5ED258241FF363D9B3
- test_llm.py: 9D76E07C7543E70D35BDC518B1681263BD5F374E478A7A308A4CEB3AD939119B

No actual credentials were identified by this limited scan. This review does not establish the absence of secrets in Git history. Existing execution_test.txt is an unrelated user-requested untracked file.

## 8. Automated tests

| Command | Observed result |
|---|---|
| .venv\Scripts\python.exe -m pip check | No broken requirements found |
| .venv\Scripts\python.exe -m pytest --collect-only -q (baseline) | 34 collected, 0.10s |
| .venv\Scripts\python.exe -m pytest -v --tb=short (baseline) | 34 passed, 2.21s |
| .venv\Scripts\python.exe -m pytest --collect-only -q (final) | 40 collected, 0.12s |
| .venv\Scripts\python.exe -m pytest -v --tb=short (final) | 40 passed, 2.65s |

Final failed/skipped/errored counts: 0/0/0. Coverage package absent, so coverage percentage is unavailable. Test quality includes meaningful checks on calls, stored records, state, version conflict and duplicate notes, but several tests use a simplified single-record transport and broad contract tests. Passing counts are insufficient to establish complete requirements coverage.

## 9. Defects identified and corrected

| Defect | Correction | Regression |
|---|---|---|
| Non-lifecycle PATCH could confirm unexpected remote closure | Validate intended state change and deterministic verification at confirmation | test_unexpected_remote_closure_not_confirmed |
| Low-level HTTP method and identity fields unchecked | Reject unsupported method/path combinations and protected fields | test_forbidden_http_operations |
| Mutable scope mapping could inject filter operators | Revalidate scope before collection and mutation | test_mutated_scope_filter_rejected |
| Empty assignment allowlist activated defaults | Distinguish None from explicit empty set | test_empty_assignment_allowlist |
| Partial Basic credentials accepted alongside token | Require complete exclusive credential method | test_partial_basic_credentials_with_token_rejected |
| Quoted credential values escaped redaction | Extend redaction to quoted values | test_quoted_secret_redaction |
| Dataset omitted S2/P2 and leaked category in vague titles | Add S2/P2 cases, generic vague titles, regenerate v1.1 | test_dataset_reproducibility and measured distribution |
| Company endpoint in documentation | Replace with environment reference | Filename-only targeted scan |

## 10. Remaining defects and limitations

Mandatory blockers: independent template-family quality/leakage is unsatisfied, fault/replay fixture detail and article depth are insufficient for the requested quality gate, and complete mocked contract coverage of remote reconciliation is absent. Further Phase 02 work should address these before claiming acceptance. Remaining concerns include request digest deduplication on SQLite, revoked scope mapping enforcement, remote filter/readback consistency, operational denial log coverage, typed storage open errors, and broader redaction tests. These findings are disclosed rather than treating the green suite as proof of correctness.

## 11. Deferred functionality

RAG Phase 03, simulated tools and trusted evidence policy Phase 04, agents Phase 05, orchestration/checkpoints Phase 06, dashboard Phase 07, evaluation and approved live ServiceNow verification Phase 08, presentation Phase 09.

## 12. Final acceptance checklist

| Criterion | Result |
|---|---|
| Package, configuration and schema foundations | PASS |
| Offline dependency and test execution | PASS |
| SQLite and ServiceNow complete adapter contracts | PARTIAL |
| Scope, security and reconciliation negative paths | PARTIAL |
| Required ticket and article counts | PASS |
| Dataset reproducibility and identifier uniqueness | PASS |
| Template-level leakage prevention and content quality | FAIL |
| Original smoke script preservation | PASS |
| Repository hygiene current scan | PASS |
| No live network, dependency installation, commit or push | PASS |

## 13. Overall verdict

**FAIL — mandatory Phase 02 quality criteria remain unsatisfied.** This gate does not authorise Phase 03.
