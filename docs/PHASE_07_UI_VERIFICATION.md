# Phase 07 UI verification

## Executive summary and baseline

Phase 07 implements seven Streamlit pages using the production ResolveAI workflow, five restricted agents, local RAG and incident/approval/verification services. Initial HEAD was `69f1b6c`. Five existing documentation-only modifications (AGENTS, architecture, implementation plan, README and Phase 06 report) recorded the final Phase 06 gate. These were retained. The Phase 06 report already recorded 498 offline tests, 4/4 mocked replay, 4/4 owner-run live qualification, three verified closures and one safe escalation. Read-only inspection of `.test-artifacts/live-workflow-856c2eaf-a8e9-4345-9429-46e1dbe8bc78/results.json` confirmed the four cases and 13 requests, with three simulated remediation rounds. No live re-execution was required. The prior phase remains CONDITIONAL PASS because of the synchronous deadline limitation.

## Architecture and page inventory

```text
app/
  dashboard.py       Streamlit entry point, navigation, explicit connection/mode controls
  pages.py           seven page-rendering functions
  components.py      shared safe tables, metrics, status, error and spinner widgets
  services.py        production service composition and trusted fixture setup
  presentation.py    read-only projections, metric definitions, aggregate validation
  session.py         presentation selections and stable submission keys
.streamlit/config.toml  accessible navy/blue/light theme; localhost; telemetry disabled
```

| Page | Functionality | Verification |
|---|---|---|
| Operations overview | persisted counts/rates, category/status bar charts, recent incidents/workflows, local knowledge and backend health | AppTest empty and populated metrics |
| Create incident | validated title/description, development service/target selector, synthetic caller, create and optional start, idempotent submission | AppTest intake; service replay and conflict guards |
| Incident management | search/status/category/priority filters, 20-row pagination, detail, local persisted notes, workflow start/resume/clarification, optional closed-ticket feedback | AppTest workflow start, filters, clarification and terminal rerun |
| Agent timeline | actual checkpoint, five agent results, typed evidence, policy, approval/action/verification, budget and correlated audit rows | AppTest verified timeline and refresh; full service tests |
| Approval centre | pending requests, exact action/target/version/parameters/evidence, risk, expiry, simulated approver, confirm approval or reject | AppTest both decisions, backend version check and resume |
| Knowledge explorer | article ID/version/filter/detail, query/category, score/excerpt, frozen configuration/fingerprint | AppTest relevant and insufficient retrieval; frozen config rejection |
| Evaluation analytics | actual saved offline/live qualification, offline workflow demo, development retrieval, feedback distribution, optional future typed aggregate and empty state | AppTest navigation, aggregate validation/render and partial failure metrics |

Page layout uses a consistent light neutral background, navy text, blue primary controls, green successful statuses, amber pending/safe escalation warnings and red failed/denied statuses. Streamlit widgets and plain-text/dataframe rendering provide responsive columns without unsafe HTML or external visual assets. No screenshots were generated: the installed AppTest exercises the application script and widgets and does not render a browser screenshot. The manual local launch below provides visual inspection.

## Production integration and session safety

`DashboardService` composes the existing `WorkflowService`, SQLite incident adapter (or explicitly connected ServiceNow factory), `SimulatorAdmin`, and `KnowledgeRetrievalService`. The existing adapter creates each incident using its stable request key and payload digest. A trusted fixture clone has a distinct synthetic target ID derived from that request key; no private simulator fault fields or evaluator labels are presented. The request lock covers incident creation and target initialisation so a partially completed setup can be retried safely. No separate agent, remediation, policy, verification, approval, incident storage or graph implementation was introduced. The previously specified optional FR16 feedback had no existing service, so a small typed `resolveai.services.feedback.FeedbackService` adds its own additive local table and writes a correlated audit event in the same transaction. The existing scoped adapter verifies the closed incident and the current local version and verification reference are rechecked. A single 1?5 score and redacted bounded comment are accepted per verified closed incident; identical replay is idempotent and conflicting replay is denied. Feedback never changes lifecycle or invokes agents. The local incident inventory and work-note views are read-only projections of the existing SQLite schema; remote inventory uses scoped adapter list calls, never local fallback. Workflow status is read from the existing durable store.

Session state holds selections, connection/confirmation flags and the current submission key; workflow, approval and incident state remain persisted. Successful creation consumes the current form and requires explicit New submission to start another. Repeated request keys are idempotent and mismatched payloads are rejected by the adapter. Buttons alone initiate workflow, clarification and approval operations; refreshing, filtering and navigating only rebuild read views. Approval decisions include the persisted checkpoint version and exact approval ID and go through the existing authorised synthetic approver service. Approval confirmation is explicit and approval does not automatically resume. The backend revalidates digest, evidence, expiry, target version, policy and budget before any mutation. Terminal states offer no start/resume controls. The global graph lock and ledger provide duplicate execution prevention. A new browser session has a new submission key; independently submitted identical descriptions can legitimately represent separate incidents.

Errors at UI boundaries are mapped to generic safe messages. Untrusted ticket/knowledge content and structured summaries use plain text or safe table/JSON fields and existing credential redaction. No raw prompts, endpoint configuration, raw model responses, hidden reasoning, evaluator-only labels or simulator fault controls are displayed. Pattern redaction has the pre-existing limitation that arbitrary unknown secrets cannot be guaranteed detectable. The selected knowledge configuration must match the frozen Phase 03 configuration; retrieval and workflow execution verify its fingerprint before use.

## Metric definitions and evaluation sources

Operations metrics use actual visible backend records. Local inventory includes every SQLite incident; an approved remote inventory uses up to ten scoped pages of fifty records, and metrics explicitly refer to that visible collection. Total, closed, awaiting approval, awaiting clarification, escalated and category/status distributions count recorded lifecycle/category values. Active workflows count `RunStatus.ACTIVE`; waiting and recovery are distinct statuses. Closure rate = CLOSED / total visible incidents. Auto-resolved = CLOSED with matching persisted successful verification, terminal workflow outcome and no approval request; clarification may have been supplied, since the remediation itself is automated. Auto-resolution rate = this count / total visible incidents. Empty denominator is displayed unavailable. Neither dashboard rate is the held-out eligible-case evaluation metric. Recent lists sort actual updated timestamps.

Evaluation analytics reads only aggregate or smoke records within the workspace: latest `phase06-latest-replay-*/results.json`, latest `live-workflow-*/results.json`, latest `phase06-demo-*/results.json`, and `docs/phase_03_retrieval_results.json` selected configuration. Qualification case counts, expected outcome successes, verified closure among recorded closed cases, safe negative escalations, latency median over measured cases, request sum when every count is known, and cases with audit timelines are derived from saved results. Partial failures remain visible; missing timing/counts display unavailable. Scenario rows preserve actual recorded outcomes. Offline workflow demonstration rows expose approved/rejected/privileged cases, recovery and verification failure with observed remediation and audit counts. They are scenario-level evidence, not an estimated benchmark safety rate. Development retrieval metrics and category results are separate. No classification accuracy or held-out resolution metric is inferred from smoke pass rates.

An optional presentation-only aggregate contract accepts `docs/phase_08_evaluation_results.json` when future approved evaluation supplies it: schema_version 1, dataset `held-out`, metrics list and optional categories list (category and metrics). Metric names are classification_accuracy, auto_resolution_rate, safe_escalation_rate, high_risk_gating, unauthorised_actions, verification_gated_closure, audit_coverage, latency_ms and llm_requests. Each entry contains name/value and, for rates, numerator/denominator; rate values must match counts. This contract is solely for rendering future aggregate results; no report was created and no held-out dataset or labels were accessed. Missing or malformed results render explicitly unavailable. Feedback analytics shows actual response count, mean score over submitted responses and score distribution, without implying that nonrespondents gave a score.

## Execution modes and safe launch

Default mode is `scripted`, with fixed development scenario response sequences from existing demonstration helpers running through the actual production graph. The routine, approval-required, clarification-required, safely escalated, lockout and disk scenarios are supported. The selector covers all eight categories plus unknown for intake; other scenarios or edited descriptions cannot dispatch scripted workflows, because a canned response would not represent their content. Mode `disabled` permits inspection and creation without model execution. Mode `live` requires explicit `RESOLVEAI_UI_MODE=live`, existing `RESOLVEAI_LIVE_OLLAMA=1`, configured endpoint, and the sidebar confirmation of synthetic live execution, plus a user action. No endpoint probe or model request occurs merely by opening a page. ServiceNow requires explicit configured backend/scope, `RESOLVEAI_UI_REMOTE=1` and the connection button. No remote adapter is constructed or queried by the disconnected dashboard. Any failure is shown without backend fallback. No live mode or remote request was executed in Phase 07. Production authentication is not implemented; SYN-analyst and SYN-approver are distinct trusted application-level simulation roles, not verified production user identities.

From the workspace root in PowerShell, launch an isolated local demonstration database:

```powershell
$env:INCIDENT_BACKEND = 'sqlite'
$env:RESOLVEAI_UI_MODE = 'scripted'
$env:RESOLVEAI_UI_DB = '.test-artifacts/dashboard-demo.sqlite3'
$env:STREAMLIT_BROWSER_GATHER_USAGE_STATS = 'false'
.venv\Scripts\python.exe -m streamlit run app/dashboard.py --server.address 127.0.0.1 --server.port 8501 --server.headless true
```

Open `http://127.0.0.1:8501` in a local browser. To repeat an empty demonstration, choose a new unused workspace database filename. The UI is synchronous and displays a spinner during service actions. No artificial delays, background processing or automatic live work are used. The inherited Phase 06 deadline gap remains: an already-running synchronous policy/tool/storage operation can cross the 120-second active deadline. The graph checks the next active node; an absolute no-commit-after-deadline guarantee remains a Phase 06 limitation. No policy, prompt or budget code was changed. Scripted recovery that requires unanticipated reasoning fails safely with exhausted scripted responses; approval-only resumption and the supported clarification scenario are verified.

## Reproducible offline demonstration

1. Open Operations overview on a fresh demonstration DB and observe zero counts.
2. On Create incident select Routine password expiry, leave fixture content unchanged and create without starting.
3. On Incident management select the new incident and Start workflow. Open Agent timeline and inspect actual triage, retrieval, diagnostics, proposal, policy ALLOW, successful action and matching verification before closure.
4. On Create incident choose New submission, select Approval-required password reset and start. Open Approval centre, review the pending exact action, tick confirmation and approve as SYN-approver. Return to Incident management, select the waiting incident, and resume. Observe verified closure.
5. Create the Contradictory account lockout scenario and start. Inspect the LOW_CONFIDENCE escalation and zero remediation.
6. In Knowledge explorer search `password has expired` and inspect article IDs, versions, similarity and excerpts. Evaluation analytics shows available offline/live and development retrieval results, with a held-out empty state.
7. Return to Operations overview: three incidents, two closed, one escalated and one auto-resolved (the approval-required case is excluded from auto-resolved). Refresh and confirm the counts do not change.

The complete sequence is executed by `test_offline_dashboard_demonstration` using actual AppTest button/form navigation, the real application service, isolated SQLite storage and scripted responses. The test verified three incidents, two closures, one escalation, exactly two action ledger rows and exactly two trusted verifications after refresh. Separate tests cover rejected approvals, clarification and stale approval replay. The production offline workflow demo also passed 14/14, exit 0, with evidence in `.test-artifacts/phase06-demo-e9339182-e8a0-454f-ad7a-493995b8893b/results.json`.

## Test execution and observed corrections

Use the existing installed Streamlit 1.68.0 and its AppTest API. The workspace temp setup is required for the Windows sandbox's private temporary-directory ACL issue. AppTest creates a temporary directory at import; the test fixture supplies a normal isolated workspace directory, without changing Streamlit or the OS. The initial import probe encountered WinError 5 during cleanup of its default temporary directory. The original relative AppTest path resolved against `tests/`, so the fixture now passes an absolute workspace path. Two UI tests first treated a correctly escalated status as an unexpected red error; safe escalation is now shown as a warning, consistent with the UI design. No backend assertions or prior tests were weakened.

```powershell
$env:TEMP = (Resolve-Path .test-artifacts).Path
$env:TMP = $env:TEMP
.venv\Scripts\python.exe -m pytest tests/test_dashboard.py -q --tb=short
.venv\Scripts\python.exe -m pytest -q --tb=short
.venv\Scripts\python.exe -m resolveai.workflows.demo
```

All ordinary tests inherit the existing autouse requests/httpx network blockade. UI tests use isolated workspace databases. No dependencies or external telemetry were added. Actual final test counts are recorded in the final gate below.

## Requirements traceability and acceptance

| Criterion | Evidence | Result |
|---|---|---|
| FR14 seven functional pages | AppTest all-seven navigation; per-page service tests and integrated sequence | PASS offline |
| FR15 actual metrics and evaluation separation | persisted overview projection, test metrics, aggregate readers and empty-state tests | PASS |
| FR01, FR13 incident management | validated intake, idempotent keys, existing adapter, filtering, lifecycle views | PASS |
| FR02-FR07, FR10-FR11 production graph, retrieval, safe action and verification | actual WorkflowService, scripted verified closures, safe negative and 14-case workflow demo | PASS offline |
| FR09 audit history and actual events | timeline reads persisted correlated events; no fabricated activity | PASS |
| FR12 approval and clarification | confirmed approval/rejection, stale version test, clarification and resume | PASS offline |
| NFR01-NFR02, NFR04, NFR11 safety and duplicate prevention | existing policy/executor unchanged; demo ledger and verification assertions; previous tests | PASS for tested paths |
| NFR05 confidentiality and NFR10 configuration | generic error, secret redaction, mode opt-in, remote disconnected, frozen configuration tests | PASS for tested paths |
| NFR03 execution budgets | previous tests remain; UI does not change limits; inherited synchronous deadline gap | PARTIAL, Phase 06 limitation |
| NFR06-NFR07 installed environment and modularity | Windows AppTest, no added deps, production interfaces reused | PASS |
| NFR08-NFR09 audit/usable dashboard | measured persisted counts, all pages and demo sequence; manual rendered browser inspection pending | PASS offline |
| FR08, NFR12-NFR13 common adapter and scoped remote | existing factory reused; explicit disconnected default and mocked/previous adapter contracts | PASS offline; live milestone deferred |
| FR16 optional feedback | Typed single-use feedback service, closed-state guard, redaction, persisted aggregate and AppTest form | PASS offline |
| Accepted datasets/index/smoke scripts unchanged | baseline Git comparison and frozen check | PASS |
| No live requests or Phase 08/09 | network-blocked tests, no held-out access, aggregate presentation only | PASS |

Remaining limits: native Linux/browser screenshot qualification not executed; live Ollama/ServiceNow UI modes require separately approved verification; no production auth; remote collection is capped at 500 scoped rows and only local persisted work notes are shown; synchronous workflow UI blocks during action; imported/custom incidents have no scripted response sequence unless a supported dashboard fixture; future held-out aggregate contract must be matched by Phase 08 report generation. These limits are explicit, with the inherited mandatory global deadline issue still preventing an unconditional system-level PASS.

## Final test results and quality gate

| Check | Actual outcome |
|---|---|
| Phase 06 baseline | 498 existing tests, all retained |
| Final Phase 07 targeted tests | 22 passed in 30.64 seconds (10 AppTest cases, 12 service/presentation cases) |
| Full offline pytest suite | 520 passed in 126.54 seconds (0 failed, 0 skipped, 0 errors) |
| Complete AppTest demonstration | Three incidents, two verified closures, one safe escalation, exactly two ledger rows and two trusted verification rows after rerun |
| Existing offline workflow demonstration | 14/14, exit 0 |
| Dependency check | No broken requirements found |
| Frozen knowledge index | 50 articles, 426 vocabulary, fingerprint `89281e4aba1fd460e575ca33993ccfb697d2a5cac80ba4711bdb24be04c511f5` unchanged |
| Git data/smoke/frozen config comparison | No changes relative to 95a4ea6 |

Final acceptance checklist: all seven pages function in AppTest; all prior and new tests pass; production services reused; actual checkpoint/audit evidence and persisted metrics displayed; no duplicate side effects or unauthorised/unchecked closures observed in tested flows; approval binding and separate role preserved; offline network isolation verified; clear scripted/live modes; accepted data and index unchanged. The full UI demonstration passed with no model or ServiceNow network requests. Verified browser-level pixel appearance, live UI integration, native Linux runtime and production authentication remain outside the observed offline evidence. The known synchronous deadline gap remains an inherited partial mandatory NFR03 obligation, so the overall gate cannot be an unconditional PASS.

**Final Phase 07 verdict: CONDITIONAL PASS.** All requested offline dashboard capabilities and the optional feedback feature passed verification. The verdict carries forward the documented Phase 06 deadline limitation; it does not certify live UI or ServiceNow behaviour or waive any requirement. HEAD remains 69f1b6c, with the five pre-existing documentation modifications retained and Phase 07 changes stored locally. No installations, external/live requests, data regeneration, commits or pushes were performed. Phase 08 awaits explicit review and authorisation.
