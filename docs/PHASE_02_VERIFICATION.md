# ResolveAI Phase 02 verification and quality gate

20 December 2026 | Apexon CP06 | Corrective implementation and offline verification

## 1. Executive summary

**Overall verdict: CONDITIONAL PASS.** The previous FAIL gate identified dataset template leakage, shallow articles, incomplete fixture contracts, adapter and audit gaps. The corrective implementation addresses these within Phase 02. The final offline suite collected and passed 110 tests. Dataset version 2.0 includes 500 tickets, 50 curated technical lineages grouped into 28 related technical families, 45 distinct initial state patterns, and 50 category-specific articles. The chosen leakage checks found zero cross-split family, lineage, normalised-description or near-duplicate overlap. Conditions are the documented limitations of heuristic leakage measurement and mocked ServiceNow behaviour, the controlled fixture-only evidence provider, and the eventual evaluation sample size. They do not prevent development of the local retrieval foundation. No actual capstone model performance or live API integration is claimed.

Read AGENTS.md, REQUIREMENTS.md, ARCHITECTURE.md, IMPLEMENTATION_PLAN.md and the previous verification report. All original 40 offline tests from the previous gate remain, with schema-version expectation updated for the expressly requested digest migration from v1 to v2. No live HTTP, real infrastructure operations, package installations, commits or pushes occurred.

## 2. Requirements traceability matrix

Paths under src/resolveai are abbreviated in this table. Tests reside under tests/. PASS means verified for the Phase 02 foundation. Requirements whose actual runtime implementation belongs to later phases are identified as deferred.

| Requirement / criterion | Implementation | Supporting regression or verification | Result / limitation |
|---|---|---|---|
| Package structure and imports; NFR06/07 | root resolveai/__init__.py, pyproject.toml, config/settings.py, requirements.txt | complete offline collection, CLI generation, pip check | PASS |
| Configuration and budgets; NFR03/10 | Settings.validate_backend, simulation_required, workspace_paths | test_configuration_defaults, test_invalid_configuration, test_workspace_path_restriction, test_partial_basic_credentials_with_token_rejected | PASS; runtime LLM/graph budgets later |
| Typed domain, category and state; FR03 | models/domain.py Incident, IncidentInput, Category, TargetState, ScenarioFixture, EvaluationCase | test_unclassified_incident, test_target_capacity_invariants, test_lineage_leakage_fixture_and_article_quality | PASS; actual LLM classification deferred |
| FR01 input and original request deduplication | SQLiteIncidentAdapter.create_incident, request_digest; ServiceNowRESTAdapter.create_incident | test_creation_digest_and_generic_update, test_remote_request_digest_and_mapping, test_lineage_leakage_fixture_and_article_quality | PASS; legacy records with unknown original digest reject replay |
| Schema, migration, connection error; NFR04 | storage/database.py Database.initialize/transaction | test_schema_and_rollback, test_schema_v1_migration_preserves_existing_record, test_transaction_rollback_and_connection_error | PASS |
| Transactional update, version conflicts; FR08/NFR04 | SQLiteIncidentAdapter.save/update_incident | test_creation_digest_and_generic_update, test_transaction_rollback_and_connection_error, test_sqlite_contract | PASS |
| SQLite retrieval, assignment, note deduplication | SQLiteIncidentAdapter.get_incident/list_incidents/assign_incident/note | test_sqlite_contract, test_sqlite_pagination, test_empty_assignment_allowlist | PASS |
| Lifecycle transitions; FR10/FR13 | services/incident.py TRANSITIONS/check_transition, both adapters' transition methods | test_complete_transition_matrix (49 pairs), test_sqlite_contract, test_remote_contract, test_trusted_fixture_closure | PASS; central matrix exercised, actual instance state mappings later |
| Trusted verification; FR11 | SQLiteIncidentAdapter.verify; ServiceNowRESTAdapter._transition/_confirm | test_trusted_fixture_closure, test_remote_trusted_fixture_closure, test_unexpected_remote_closure_not_confirmed | PASS for fail-closed fixture contract; real deterministic predicates Phase 04 |
| REST GET/POST/PATCH and remote number mapping; FR08 | ServiceNowRESTAdapter._request, _decode, _mapping, _save_mapping | test_remote_contract, test_remote_request_digest_and_mapping, test_remote_filtered_pagination, test_remote_filter_and_identity_validation | PASS mocked; local number remains stable, remote_sys_id/remote_number exposed explicitly |
| Scope, revoked IDs, fields; NFR12 | Scope.validate_scope, _validate_scope, _mapping, _snapshot, _request | test_revoked_mapping_and_external_state, test_ambiguous_journal_and_revocation, test_mutated_scope_filter_rejected, test_forbidden_http_operations, test_collection_disabled | PASS mocked; approved instance and server-side ACL assertions must be verified live |
| Typed pagination, query and response validation | _collection, list_incidents, _snapshot | test_remote_filtered_pagination, test_remote_page_order_and_bound, test_remote_filter_and_identity_validation | PASS mocked; concurrent changes across pages are a remote limitation |
| Authentication, HTTPS, redirects, retries, safe errors; NFR10/12/13 | Settings.validate_backend; ServiceNowRESTAdapter._request | test_http_error_handling, test_transport_errors, test_invalid_response_and_query, test_partial_basic_credentials_with_token_rejected | PASS mocked; cumulative graph deadline later |
| POST uncertainty and duplicate prevention; NFR04/13 | _intent, _dispatch, _record, reconcile, create_incident | test_post_timeout_reconciliation, test_post_timeout_before_commit_stays_uncertain, test_remote_request_digest_and_mapping | PASS |
| PATCH commit/no-commit uncertainty and note replay | _patch, _confirm, reconcile | test_remote_timeout_reconcile, test_patch_timeout_without_commit, test_unreadable_journal_never_replayed, test_ambiguous_journal_and_revocation, test_remote_contract | PASS |
| Durable interruption and concurrent confirmation | _intent, _record, _confirm, SQLite transaction | test_interrupted_intent_and_concurrent_confirmation | PASS; no distributed transaction or full graph crash recovery |
| External state and conflict handling | _patch, _confirm, get_incident, list_incidents | test_remote_conflict_and_scope, test_unexpected_remote_closure_not_confirmed, test_revoked_mapping_and_external_state, test_unrelated_remote_field_change_not_adopted | PASS; conflicts retained for review |
| Explicit backend, no automatic failover | services/factory.py, ServiceNowRESTAdapter, SQLiteIncidentAdapter | test_no_backend_failover, test_invalid_configuration | PASS |
| Audit, failures, monotonic durations; FR09/NFR08 | SQLiteIncidentAdapter.audit/audited, Database.transaction, services/logging.py | test_denied_audit_and_duration, test_commit_only_operational_audit, test_pre_intake_failure_log_contains_no_raw_input, test_sqlite_contract | PASS for incident adapter events; pre-intake events operational only; full workflow event inventory later |
| Confidentiality; NFR05 | security/redaction.py, _snapshot, log_event, audited | test_redacted_log, test_quoted_secret_redaction, test_pre_intake_failure_log_contains_no_raw_input | PASS for tested structured patterns; arbitrary unlabelled secrets remain possible |
| Dataset 500 / 350–150 / supported categories | services/dataset.py generate, split_lineages; technical_cases.py CASES | test_dataset_reproducibility, test_lineage_leakage_fixture_and_article_quality | PASS |
| Technical diversity and group leakage | technical_cases.py, dataset.RELATED, family_name, leakage_metrics | test_lineage_leakage_fixture_and_article_quality | PASS by documented checks; semantic similarity is heuristic |
| Explicit fault, missing, approval and replay fixtures | domain.py FailureFixture/ReplayFixture/ScenarioFixture; generate | test_lineage_leakage_fixture_and_article_quality (50 actual SQLite replay sequences with changed-payload rejection) | PASS; simulated failure execution later |
| Evaluator label isolation | IncidentInput, separate evaluation files and ordinary adapter APIs | test_dataset_reproducibility, test_lineage_leakage_fixture_and_article_quality | PASS for ordinary interface; filesystem is not an access-control boundary |
| Knowledge quantity, content and duplicate checks | technical_cases.CASES; dataset.articles | test_lineage_leakage_fixture_and_article_quality, test_dataset_reproducibility | PASS; semantic retrieval quality assessed Phase 03 |
| Reproducibility and checksums | generate, manifest.json | test_dataset_reproducibility, independent checksum check | PASS |
| Offline tests, repository hygiene, original scripts | pyproject.toml, tests/conftest.py, .gitignore | pip check, 110 collected/passed, Git diff check, SHA-256 | PASS |
| Documentation and phase sequencing | README.md, IMPLEMENTATION_PLAN.md, this report | inspection | PASS |

FR02, FR04–FR07, FR12, FR14–FR16 and application-level portions of FR03, FR09–FR10, FR13, NFR01–03, NFR08–09 and NFR11 remain deferred to their authorised phases. US01 and US05 have local adapter foundations; other user stories depend on later application components. AX02 has mocked REST foundation evidence, while AX01/AX03/AX04/AX05 require later application evidence. Proposed capstone targets remain unchanged.

## 3. Implementation verification

SQLite schema v2 adds the original creation request digest, without replacing the seven tables. Existing v1 rows are migrated transactionally and remain readable; historical request payloads cannot be reconstructed safely, so reuse of a legacy key with missing digest returns Conflict. SHA-256 is a deduplication check, not credential storage or encryption. New local and remote requests persist the initial digest independently of subsequent title or category changes. Existing optimistic version checks and foreign key enforcement remain.

The full seven-state lifecycle matrix is tested for all 49 ordered pairs. Successful closure tests for both adapters use trusted fixture records; normal factory configuration has verification disabled until Phase 04. Operational audit records are emitted only after SQLite commit; failures and denials for existing incidents are written in a separate transaction after rollback, with monotonic duration and safe error class. Pre-intake or unknown-record failures use an operational event with a fresh correlation identifier, without raw inputs; they cannot reference a nonexistent incident in the FK-backed audit table.

## 4. Dataset statistics

Dataset/generator 2.0, seed 42. Actual file counts, category and label distributions from the regenerated manifest.

| Category | Development | Held-out | Articles |
|---|---:|---:|---:|
| Password reset | 50 | 10 | 6 |
| Account lockout | 50 | 10 | 6 |
| VPN | 40 | 20 | 6 |
| Database | 50 | 10 | 6 |
| Application | 30 | 30 | 6 |
| Disk | 50 | 10 | 6 |
| Email | 40 | 20 | 6 |
| CPU | 30 | 30 | 6 |
| Unknown / cross-category | 10 | 10 | 2 |
| Total | 350 | 150 | 50 |

| Severity / priority | Development | Held-out |
|---|---:|---:|
| S1/P1 | 33 | 37 |
| S2/P2 | 20 | 5 |
| S3/P3 | 158 | 54 |
| S4/P4 | 139 | 54 |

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
| Resolve | 21 | 18 |
| Escalate | 279 | 99 |
| Await information | 35 | 15 |
| Approval | 15 | 18 |

There are 17 development and 11 held-out related technical families (35/15 individual lineages, ten tickets each). 500 unique ticket IDs and 500 unique target IDs; 50 unique article IDs. All nine data file checksums match. 50 replay contracts, 50 missing-information contracts, 63 approval-required fixtures. Each of the three fault stages has 50 labelled contracts, with explicit expected_invoked distinguishing cases in which earlier policy or missing tool prevents reaching the fault. Diagnostic faults expected invoked 48, remediation 13 (10 partial effects, 3 no effect), verification 13 (predicate rejection). Other contracts are deliberately expected not to reach that stage. Tests execute 50 replay pairs using real SQLite adapter calls and a conflicting third submission for each. Faults and expected outcomes are fixture contracts, not implemented remediation.

## 5. Technical diversity and leakage verification

| Measurement | Version 1.1 | Version 2.0 |
|---|---:|---:|
| Distinct initial state patterns | 9 | 45 |
| Curated technical lineages | Not independently curated | 50 |
| Related technical families | 50 context-based IDs | 28 cause-related groups |
| Cross-split family ID overlap | 0 | 0 |
| Cross-split technical lineage overlap | Unmeasured | 0 |
| Normalised description overlap | Unmeasured | 0 |
| Near-duplicate symptom pairs at threshold | Unmeasured | 0 |
| Maximum cross-split trigram Jaccard | Unmeasured | 0.5000 |

Technical cases distinguish identity expiry, incomplete reset, unverified or disabled identities, stale lockout observations, tunnel vs network path outages, pool saturation vs stale connections, unreachable dependencies, unhealthy vs stopped applications, protected vs insufficient vs eligible temporary storage, mail transport vs account or storage dependencies, workload spikes vs evidenced worker saturation, and unsupported requests. These differ in causes, observed evidence, state, allowed actions, preconditions and expected outcomes.

The curated RELATED mapping groups common causes across categories, including network path, protected-storage, shared pool saturation, privileged/ordinary lockout variants and criticality variants, before splitting. A deterministic seeded group search assigns 15 technical lineages to held-out while preserving all nine categories on both sides. No variant of a family may cross the split; regression asserts every explicit related group is wholly in one split.

Normalisation lowercases descriptions, removes synthetic IDs and tokenises alphabetic and numeric sequences, ignoring punctuation. Near duplicates are measured with Jaccard similarity over unique word-trigram sets of normalised descriptions across splits; threshold ≥0.85. The measured maximum 0.50 is below the threshold, and cross-split normalised description intersection is empty. Tests enforce zero overlap, zero near-duplicate pairs, 50 lineages and at least 35 substantive distinct state patterns. Repeated generation gives equal manifests and all nine dataset file hashes. This method detects shared wording; it cannot prove absence of paraphrased semantic leakage, and legitimate common symptoms and infrastructure patterns are acceptable. The 50 lineages are manually curated, not an empirical sample of enterprise incidents. Evaluation labels and private simulator fixtures remain separate from agent-visible incident inputs. No agent training or tuning on holdout has occurred.

## 6. Knowledge base quality

50 versioned articles (v2), six for each of eight supported categories plus two cross-category unsupported situations. Each is derived from a distinct curated technical case, with symptom, plausible cause, category-specific tool evidence, action or escalation rule, precondition, risk and verification step. Eligible disk cleanup states explicitly bound bytes; disk and CPU verification use documented thresholds; protected or disabled targets route to escalation without mutation. No actual command execution, retrieval or embeddings were introduced. Tests validate all articles, unique technical causes and diagnostic procedures, and at least 45 unique resolution procedures. Shared safety phrasing is intentional. Retrieval relevance and article sufficiency for real LLM decisions remain Phase 03/08 evaluation matters.

## 7. ServiceNow adapter verification and security

Mocked HTTPS, certificate verification, fixed origin, redirects disabled, explicit auth and bounded retries remain unchanged. Current scope is revalidated for registered/mapped records. Originally designated IDs require continued designation; explicitly revoked IDs are rejected; locally created records require creation/collection scope to remain authorised. Marker, identity, number, modification count, field shape, pagination bound/order and filter predicates are checked. Local and remote IDs remain separate; external resolved/closed records cannot be adopted as verified local closures. Unsolicited remote state or unrelated field changes cause conflict/uncertainty. No GET-before-PATCH atomic concurrency claim is made.

POST timeout tests include both committed and uncommitted remote creation; repeated request reconciles using exact scoped correlation key and never sends another POST. PATCH timeout tests include committed and uncommitted mutation; reconciliation confirms only verified readback, otherwise retains uncertainty. Journal unreadability or duplicate marker occurrence blocks confirmation and never replays work notes. Interrupted persisted intent has no automatic mutation resend, and concurrent duplicate confirmation commits local result and audit once. Conflict and denial events are recorded safely. Configured secret values are masked in relevant remote text fields and structured redaction recognises quoted values and common token/password names; raw remote response bodies and auth headers are never logged. This is not a guarantee of detecting arbitrary unlabelled secrets.

Actual instance ACLs, credentials, uniqueness constraints, status/priority rules, journal visibility and response behaviours must be verified at approved live milestone. Tests mock the Table API; they do not assert live behaviour. No actual ServiceNow or Ollama requests occurred.

## 8. Automated test results

| Command / stage | Observed result |
|---|---|
| Previous quality gate | 40 passed |
| .venv\Scripts\python.exe -m pip check | No broken requirements found |
| .venv\Scripts\python.exe -m pytest --collect-only -q | 110 collected in 0.07s |
| .venv\Scripts\python.exe -m pytest -v --tb=short | 110 passed in 7.56s |
| Failed / skipped / errored | 0 / 0 / 0 |
| Dataset checksums | 9/9 matched |
| Coverage | Tool absent in existing environment |

One intermediate regression exposed a conflict exception replacing the established unexpected-lifecycle RemoteError contract; implementation restored dedicated state checking and retained the existing assertion. Final run green. Offline HTTP block remains active. No tests were deliberately skipped.

## 9. Defects corrected and regression references

| Prior finding | Corrective implementation | Test |
|---|---|---|
| Context-only family templates and state repetition | Curated technical_cases.py, RELATED grouped split and leakage_metrics | test_lineage_leakage_fixture_and_article_quality |
| Generic articles and fault/replay labels | Case-specific diagnostics/procedures and FailureFixture/ReplayFixture/ScenarioFixture | test_lineage_leakage_fixture_and_article_quality |
| Inconsistent disk/pool values | TargetState.capacity_invariants | test_target_capacity_invariants |
| Conflicting request ID reuse | schema v2 and original digest | test_creation_digest_and_generic_update, test_remote_request_digest_and_mapping, test_schema_v1_migration_preserves_existing_record |
| Typed connection error and incomplete rollback | Database.transaction and initialize | test_transaction_rollback_and_connection_error |
| Incomplete lifecycle coverage | Independent expected matrix, 49 pairs | test_complete_transition_matrix |
| Revoked or externally changed mappings | _validate_scope, _mapping, _snapshot, get/list, _confirm | test_revoked_mapping_and_external_state, test_ambiguous_journal_and_revocation, test_unrelated_remote_field_change_not_adopted |
| Remote filtering and identifier consistency | _collection, _decode, _save_mapping | test_remote_filtered_pagination, test_remote_page_order_and_bound, test_remote_filter_and_identity_validation |
| Uncertain create/update and journal outcomes | _dispatch, reconcile, _record, _confirm | test_post_timeout_reconciliation, test_post_timeout_before_commit_stays_uncertain, test_patch_timeout_without_commit, test_unreadable_journal_never_replayed |
| Interrupted and concurrent confirmation | Durable intent guard and transactional confirmed-state check | test_interrupted_intent_and_concurrent_confirmation |
| Premature success logs and missing denied duration | Database.transaction, audited decorator, monotonic timing | test_commit_only_operational_audit, test_denied_audit_and_duration, test_pre_intake_failure_log_contains_no_raw_input |
| Structured credential redaction | redact, safe operational event fields, remote text masking | test_quoted_secret_redaction, test_redacted_log |

## 10. Remaining limitations and conditions

- Synthetic data is a small manually curated benchmark. Held-out resolve-labelled cases number 18, so eventual eligible-rate estimates need sample-size reporting and may warrant an independently designed larger holdout. No held-out labels may tune agents. This does not block retrieval implementation.
- The lexical leakage and duplicate checks are transparent heuristics; shared vocabulary and legitimate related infrastructure states remain. Future semantic evaluation is required to assess generalisation.
- Existing v1 databases lack historical original request digests. Migration retains data and safely rejects replay for those keys rather than guessing an original payload. New requests are covered.
- ServiceNow real-world ACL, journal, status mappings, uniqueness and conditional requests remain unverified until approved live milestone. Readback is best effort. If remote non-commit cannot be proven, operation stays pending/uncertain; no automatic retry. This is conservative and expected.
- Durable audit is limited to records with existing local ticket IDs; pre-intake failures are operational events. Logging cannot guarantee arbitrary secret detection. Full workflow audit, action ledger and policy checks remain later-phase work.
- Fault controls are typed fixtures, not real diagnostic/remediation execution. The complete verification service and workflow recovery are deferred by approved phase boundaries.

## 11. Deferred functionality

Phase 03 retrieval and embeddings; Phase 04 diagnostic/remediation execution, deterministic predicates and approval policy; Phase 05 agents; Phase 06 graph, durable checkpoint recovery; Phase 07 dashboard; Phase 08 evaluation and explicitly approved live verification; Phase 09 presentation. No later phase implementation began.

## 12. Final acceptance checklist

| Criterion | Result |
|---|---|
| Package/configuration/dependencies and domain/schema foundations | PASS |
| SQLite creation dedup, migration, transaction and lifecycle | PASS |
| Mocked ServiceNow scope, response, reconciliation and idempotency contracts | PASS |
| 500 tickets, 350/150 split, all categories, 50 articles | PASS |
| Related-family grouping, lineages, normalised and near-duplicate checks | PASS |
| Fault, approval, missing-information and executable replay request contracts | PASS |
| Reproducibility and checksum validation | PASS |
| Audit, redaction and confidentiality regression tests | PASS |
| Full offline suite | PASS — 110/110 |
| Original smoke scripts | PASS — baseline SHA-256 retained |
| No live requests, installs, commit or push | PASS |
| Live ServiceNow verification and end-to-end evaluation | Deferred, conditions documented |

Smoke script SHA-256 baseline matches: check_environment.py 4456555D1DCC884153E6308DE970C8D7839CB37BA7EE760CF77012878A31B80B; test_agent.py D869F61D9ED534EBBDA29E4127937CFE1EC5C579744C6B5ED258241FF363D9B3; test_llm.py 9D76E07C7543E70D35BDC518B1681263BD5F374E478A7A308A4CEB3AD939119B. Git diff check passed (line-ending warnings only). Current repository inspection is not a historical secrets audit.

## 13. Overall verdict

**CONDITIONAL PASS — Phase 02 corrective foundation and offline gate criteria are satisfied by the implemented checks.** Remaining non-blocking limitations are recorded in section 10. Further phases still require explicit authorisation.
