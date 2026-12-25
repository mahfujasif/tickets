# ResolveAI

Apexon Agentic AI Advance CP06 — IT / Ticket Auto-Resolution Agent.

Phase 08 implements held-out evaluation and benchmarking using the seven-page Phase 07 Streamlit operations dashboard on the accepted Phase 06 persistent LangGraph workflow. The owner-run Phase 06 live requalification passed 4/4. Phase 07 quality gate: **CONDITIONAL PASS** (520 offline tests). The original Phase 08 scripted benchmark finished 150/150 and missed its strict high-risk routing target. Scripted requalification met the measured targets, and the scoped live ServiceNow smoke passed 2/2. The full Phase 08 quality gate remains **FAIL** under mandatory NFR03. Phase 09 awaits explicit authorisation.

## Documentation index

- [Final project report](docs/FINAL_PROJECT_REPORT.md) — architecture, evidence, traceability and qualification limits.
- [Windows user guide](docs/USER_GUIDE.md) — setup, the seven dashboard pages and approved execution modes.
- [Requirements](REQUIREMENTS.md), [architecture](ARCHITECTURE.md) and [implementation plan](IMPLEMENTATION_PLAN.md).
- [Final live benchmark](docs/PHASE_08_FINAL_LIVE_BENCHMARK_REPORT.md), [offline requalification](docs/PHASE_08_REQUALIFICATION_REPORT.md) and [ServiceNow verification](docs/SERVICENOW_LIVE_VERIFICATION.md).

## Local setup

Use the existing Windows virtual environment. The direct dependency inventory in requirements.txt records locally verified versions. The repository root package entry point and pytest source path allow imports without network installation or manual PYTHONPATH.

```powershell
.venv\Scripts\python.exe -m resolveai check-config
.venv\Scripts\python.exe -m resolveai init-db
.venv\Scripts\python.exe -m resolveai check-knowledge
.venv\Scripts\python.exe -m pytest -q
```

The existing .env is loaded locally. See .env.example for configuration keys. SQLite is the default incident backend. Set INCIDENT_BACKEND=servicenow explicitly only with approved credentials and instance configuration. The common factory requires SERVICENOW_SCOPE_FILE pointing to an approved local JSON manifest, based on the Scope schema in src/resolveai/integrations/servicenow.py. Scope includes approved IDs, marker and correlation fields, verified collection/create flags, state and classification mappings, reference IDs, and journal visibility. Configure instance-specific fields only after approved verification. Use approved HTTPS origin, Basic credentials or token, TLS verification and bounded timeout/retries. Keep secrets and actual scope manifests in local ignored configuration.

## Current structure

```text
src/resolveai/
  config/             environment settings
  models/             typed domain schemas
  storage/            SQLite schema and transaction handling
  integrations/       SQLite and ServiceNow adapters
  services/           incident contracts, factory, dataset and logging
  security/           redaction and deterministic tool policy
  rag/                knowledge repository, retrieval models, engine, service and evaluation
  tools/              contracts, registry, simulator, executor, verification, offline demo
  agents/             gateway, contracts, prompts, capabilities, five agents, audit and demonstrations
  workflows/          future graph orchestration
resolveai/            workspace import entry point
data/tickets/         agent-visible incident inputs
data/evaluation/      isolated target fixtures, labels, manifest
data/knowledge_base/  versioned synthetic articles
tests/                offline unit and adapter contract tests
scripts/              original smoke scripts
```

Generation creates 500 synthetic inputs, 350 development and 150 held-out, with 50 curated technical lineages grouped into 28 related technical families assigned wholly to one split. Evaluator labels, fault/replay contracts and initial target fixtures are stored separately. The manifest includes SHA-256 checksums, distributions, leakage measures and article versions. No generated ticket is uploaded to ServiceNow. SQLite schema version 2 adds original creation request digests; legacy records without a digest reject request-ID reuse safely.

## Boundaries and limitations

- The ServiceNow adapter passed the owner-run two-case live synthetic smoke with scripted reasoning. Verified closure and security escalation used the approved developer instance. See [ServiceNow live verification](docs/SERVICENOW_LIVE_VERIFICATION.md).
- Remote intent and readback reconciliation are persisted locally. GET-before-PATCH is a best-effort conflict check. Uncertain operations are retained for reconciliation or manual review; no automatic mutation replay or backend failover.
- Resolution and closure require trusted action-linked verification once the Phase 04 tool schema is initialised. Earlier offline fixture databases retain the explicit fixture-only compatibility seam.
- Individual agents and mocked structured model reasoning are available. Multi-agent workflow orchestration, approval UI, checkpoint recovery and dashboard are future phases.
- Only synthetic data and simulated infrastructure are permitted. Live ServiceNow and Ollama tests require explicit approval and are excluded from the default suite.

## Knowledge retrieval

The repository loads validated articles from `DATASET_PATH/knowledge_base/articles.json`, exposes exact or latest article versions, and filters by category and risk. The in-memory article-level TF-IDF index uses weighted technical terms and cosine similarity. Retrieval accepts a bounded query, optional predicted category, incident ID, limit and correlation ID. Evidence includes article/version, category, title, source section, bounded excerpt, score, rank and corpus/index fingerprints. Changes to the article file or retrieval configuration rebuild the index; invalid reloads fail closed.

| Environment variable | Frozen default |
|---|---|
| RETRIEVAL_TOP_K | 3 (1–10) |
| RETRIEVAL_MIN_SCORE | 0.40 (greater than zero, at most one) |
| RETRIEVAL_CATEGORY_FALLBACK | true |
| RETRIEVAL_CROSS_CATEGORY | true |

The requested limit can reduce the configured maximum. Global retrieval is used for absent or unknown categories. Stronger out-of-category evidence or absent scoped evidence can trigger an explicit fallback. The score is lexical similarity, uncalibrated as a probability. Evidence coverage is advisory and cannot authorise remediation.

```powershell
.venv\Scripts\python.exe -m resolveai check-knowledge
.venv\Scripts\python.exe -m resolveai retrieve --query "VPN tunnel disconnected while local network is reachable" --category vpn_connectivity
.venv\Scripts\python.exe -m resolveai.rag.evaluation
```

The VPN example returns ranked evidence led by KB-tunnel-down version 2. A query such as "zzyzx quux" returns insufficient evidence with reason unknown_vocabulary and an empty evidence list. The CLI writes safe structured retrieval metadata to the configured rotating operational log, omitting query and article contents.

The evaluation command reads only development incident and label files plus the shared knowledge corpus, compares a small fixed configuration grid, and writes [results](docs/phase_03_retrieval_results.json) and [frozen configuration](docs/phase_03_retrieval_config.json). See [the retrieval evaluation report](docs/PHASE_03_RETRIEVAL_EVALUATION.md) for definitions, results and limitations. The accepted data must not be regenerated for this phase. Lexical retrieval is sensitive to shared wording; the synthetic development descriptions often reproduce article titles, and secondary relevant article recall is lower than primary hit rate. Later agents must treat all retrieved text as untrusted evidence.

## Controlled tool execution

The Phase 04 catalogue contains nine read-only diagnostic tools and seven controlled simulated remediation tools. All use the existing SQLite target state. ToolRegistry provides static descriptions, supported target categories, risk and parameter/observation schemas. ToolExecutor dispatches diagnostics and executes typed proposals only after current deterministic policy authorisation. SimulatorAdmin is a trusted setup/reset interface, separate from agent-facing tools.

| Diagnostic | Observable evidence |
|---|---|
| check_account_status | Eligibility, lockout, identity and authentication |
| check_vpn_status | Tunnel state and failure reason |
| check_network_connectivity | Reachability and synthetic latency |
| check_database_connectivity | Database availability and connection |
| inspect_connection_pool | Active connections, capacity and health |
| check_application_health | Running, healthy and critical flags |
| check_disk_utilisation | Percentage, eligible bytes and capacity |
| check_email_service_status | Availability and send/receive |
| check_cpu_utilisation | CPU percentage and service-cause signal |

| Remediation | Simulated effect |
|---|---|
| initiate_password_reset | Request and successfully complete eligible reset |
| unlock_eligible_account | Unlock eligible verified account |
| restore_vpn_connection | Restore the eligible tunnel |
| reset_database_pool | Reset pool active count to zero and restore health/connectivity |
| restart_application_service | Restore service health; reduce CPU only for trusted service-caused saturation |
| clean_temporary_files | Bounded positive max_bytes, no greater than 1 GB or eligible simulated temporary bytes |
| restore_email_service | Restore service and send/receive |

All requests include ticket, target, run, tool and expected target version. Mutations additionally include action/step identifiers, plan version and trusted diagnostic result references. Policy computes ALLOW, REQUIRE_APPROVAL or DENY independently of proposed risk. It checks category, ownership, incident status, severity, eligibility, evidence and persisted budgets. Critical/shared or S1/S2/P1/P2 cases require independent approval. Privileged or suspicious account mutations are prohibited.

The approval service binds the action digest, parameters, target version, requester, run and expiry. A distinct simulated approver decides; expiry, rejection and consumption prevent reuse. SQLite commits an authorised target mutation, action ledger result, approval consumption and durable audit together. Duplicate actions return the previous outcome and do not repeat the mutation. The application role strings are trusted local simulation inputs and provide no production authentication.

VerificationService consumes fresh, persisted diagnostics from after a successful action and validates the target version and deterministic predicates. Disk must be below 85 percent and CPU below 80 percent where applicable. Failed or stale evidence blocks incident resolution. Individual remediation tools never close a ticket.

The tool component has its own additive schema version 1, preserving incident schema version 2. Persistent runs enforce at most 12 tool attempts and two authorised remediation attempts by default, and charge cumulative tool processing against 120 seconds. Full active workflow accounting across reasoning, approval interrupts and recovery belongs to Phase 06. No caller-supplied counter resets a run.

### Offline demonstration and tests

```powershell
.venv\Scripts\python.exe -m resolveai.tools.demo
.venv\Scripts\python.exe -m pytest -q
```

The demo reads selected development fixtures and creates independent SQLite databases beneath .test-artifacts. It prints diagnostic evidence, policy, approval, action, verification and audit references for five cases. See [the Phase 04 verification report](docs/PHASE_04_TOOL_VERIFICATION.md) for actual results, controls and limitations. The demonstration uses no LLM, remote API or real infrastructure and does not implement autonomous orchestration.

## Individual agents and LLM gateway

| Agent | Capability |
|---|---|
| Triage | Structured classification, urgency and missing-information recommendation; no tools or incident writes |
| Knowledge | Deterministic frozen retrieval and source article citations; no LLM or tools |
| Diagnostic | Model-selected bounded read-only diagnostics, persisted observation citations and probable cause |
| Resolution | Typed proposal, exact evidence/citation checks and deterministic policy preview; cannot execute or approve |
| Validation | Scoped executed-action lookup, fresh read-only diagnostics and independent verification; cannot close |

Versioned prompts reside in agents/prompts.py. System instructions are separate from sanitised JSON user evidence. The gateway validates bounded structured output using Pydantic and a single shared retry allowance. No raw response or prompt is logged. The transport is replaceable; offline tests and the demo use ScriptedTransport. The optional Ollama transport uses installed ChatOllama, JSON schema format and streamed output with a 16 KB cap. Configuration uses existing OLLAMA_BASE_URL, OLLAMA_MODEL, LLM_TIMEOUT, LLM_MAX_RETRIES and LLM_TEMPERATURE (default 0). Endpoint credentials and settings stay local.

Each trusted run shares ExecutionBudget. Limits are six model attempts (including retries), twenty agent visits and a continuous 120-second session deadline, with each request capped by remaining time and 45 seconds. Phase 04 persistent counters enforce twelve tool calls and two authorised remediation attempts. Full active-time pause/resume, combined graph accounting and checkpoint persistence remain Phase 06. Model confidence is uncalibrated, with 0.70 floor; trusted severity/priority floors and policy always prevail.

```powershell
.venv\Scripts\python.exe -m resolveai.agents.demo
.venv\Scripts\python.exe -m pytest -q
```

The demonstration independently invokes five agents with scripted model responses. Its trusted harness explicitly applies demo classification and executes an eligible proposal using ToolExecutor, then requests validation. Results are stored under ignored .test-artifacts. No autonomous workflow or incident closure is demonstrated.

### Live model qualification (pending separate approval)

Only after explicit approval for configured Ollama access, use the synthetic-only smoke module with both opt-in controls:

```powershell
$env:RESOLVEAI_LIVE_OLLAMA = "1"
.venv\Scripts\python.exe -m resolveai.agents.live_smoke --confirm-synthetic-live
```

An optional `--timeout-probe` runs a short timeout check within the shared request budget and must pass for a successful exit. The live invocation is excluded from pytest; mocked smoke tests cover its opt-in controls and results. It checks structured triage, diagnostic planning, exact diagnostic interpretation citations and remediation proposal contracts using synthetic evidence, plus a zero-dispatch invalid-input safety check. Each check reports attempts, duration and typed failures. The live module has not been executed. The run budget binds ticket, workflow and correlation identity, records issued knowledge fingerprints, and stops further model requests after a hard timeout. Durable accounting and evidence provenance remain Phase 06 dependencies. Mocked transport results are not live Llama 3.2 reliability evidence. Future agents must continue to treat retrieved/model content as untrusted; local application role controls are not production authentication.

See [Phase 05 verification](docs/PHASE_05_AGENT_VERIFICATION.md) for actual offline evidence and limitations.

### Live structured-output diagnosis (Prompt 06.2)

The owner-reported live smoke run failed all four model-dependent checks. Offline validation remains intact, and the cause is pending live diagnostic evidence. After separate explicit approval, use the progressive synthetic probe:

```powershell
$env:RESOLVEAI_LIVE_OLLAMA = "1"
.venv\Scripts\python.exe -m resolveai.agents.ollama_diagnostic --confirm-synthetic-live --diagnostic
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA
```

`--diagnostic` may also be used with `resolveai.agents.live_smoke` and the two live opt-in controls. It enables bounded, masked response previews and safe validation/retry details. Ordinary runs do not display raw model responses. The probe compares generation, chat, JSON mode, native schema, minimal Pydantic output and production schemas. See the [Phase 05 verification](docs/PHASE_05_AGENT_VERIFICATION.md) for the reported failure, diagnostic method and offline evidence.

### Production semantic correction

The owner-reported progressive live run passed stages A-E but failed each production semantic check. V2 prompts describe category/impact outputs, compact tool value examples and exact scalar observation citations. The model-facing schema is narrowed to scoped tool IDs, trusted target references, bounded cleanup parameters and scalar evidence values; full authoritative validation is retained. A single shared corrective retry can repair known format misunderstandings, within the existing six-request run limit. Prohibited choices, incorrect evidence and injection fail closed. Retest using the progressive command above only after separate explicit approval. Live production qualification is still pending.

### Scoped evidence selection and reference diagnostics

The second owner-reported live diagnostic passed basic compatibility and diagnostic planning. Triage confidence and reference selection in diagnosis/resolution remain open. V3 triage distinguishes essential classification information from optional later context. The new shared reference catalogue constrains model selections to trusted observation IDs/fields and retrieved article IDs. Omitted derived observation values, unique article versions and required verification tool IDs are bound from trusted selections; supplied incorrect values and unknown references are rejected. Synthetic diagnostic mode reports exact failed fields, indexes, reason/type and catalogue membership without printing unknown identifiers. Legitimate uncertainty still fails closed. The approved live retest commands above exercise the corrected production request path.

### Final targeted semantic remediation and qualification matrix

Prompt 06.5 canonicalises identical authorised resolution evidence IDs before final proposal validation and policy digest construction. All IDs are checked first, conflicting/stale/foreign observations fail closed, and selected persisted evidence is reread after inference. Diagnostic V4 distinguishes mandatory missing facts from optional later context; genuine missing evidence, low confidence and contradictions still block progression. Triage and diagnostic planning retain their previously successful prompts.

The new seven-run synthetic qualification matrix covers three independent repeats of the existing password case, an account lockout, disk exhaustion and two safe diagnostic rejection cases. It reports stage attempts, latency, positive and negative outcomes and password-repeat reliability. It uses no held-out data and executes no remediation. Live execution requires separate approval and both opt-in controls:

```powershell
$env:RESOLVEAI_LIVE_OLLAMA = "1"
.venv\Scripts\python.exe -m resolveai.agents.qualification --confirm-synthetic-live --diagnostic
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA
```

The nominal matrix has 26 model requests across seven independent runs, each bounded by the unchanged six-request limit. Live qualification remains pending; use the focused live smoke command for an initial targeted retest.

### Hybrid diagnostic assessment and qualification modes

The Diagnostic Agent now evaluates typed, current scoped evidence using versioned rules across all eight supported categories, alongside the model's hypothesis, selected citations, explanation, confidence and concerns. Objective findings and model agreement are distinct. Genuine uncertainty, disagreement, invalid evidence and low confidence still prevent progression. Omitted disk cleanup amounts can be derived from selected trusted observations under the existing maximum and strict below-85% verification threshold; unachievable or unsafe proposals fail closed.

The seven-case qualification fixture is retained in default component mode. The sequential mode stops after failed prerequisites and records skipped stages, with no resolution proposal after unresolved diagnosis. Both modes report separate acceptance, rejection, tool validity, agreement, request and latency measures. See the Phase 05 verification report for the owner-reported live baseline, rule details and offline results.

Only following separate explicit approval:

```powershell
$env:RESOLVEAI_LIVE_OLLAMA = "1"
.venv\Scripts\python.exe -m resolveai.agents.qualification --confirm-synthetic-live --mode component --diagnostic
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA
```

Use `--mode sequential` for a separately authorised sequential qualification run. Both modes use synthetic fixtures and invoke no remediation execution. Live qualification remains pending.

### Stage-aware evidence requirements

The latest owner-reported live result at bb28b4c was 1/7 overall despite five positive objective assessments. Diagnostic V6 and the evidence-requirements-v1 registry separate technical diagnosis from authorisation and fresh verification requirements. Known later-stage concerns remain explicit in individual-agent results and do not automatically invalidate a technical finding. Unknown mandatory concerns stay blocking. Unknown privilege evidence prohibits account remediation; password reset still requires a known incomplete reset beforehand and fresh successful reset/authentication afterward.

Component and sequential qualification now distinguish catalogue membership, scoped/parameter-valid plan contracts, complete mode-specific plan acceptance, strict negative correctness and safe negative rejection. The exact live commands above remain applicable. See ARCHITECTURE.md and the Phase 05 verification report for mapping and offline evidence.

### Prompt 06.8 targeted validation fixes

The latest owner-reported live qualification at 7e7f02e passed 2/7 overall. The production diagnosis validator previously labelled a normal, relevant expiry corroboration citation as contradictory even when the selected trusted account result independently supported probable expiry. The narrow correction allows exact locked=false or enabled=true citations only with the explicit supported credential-expiry hypothesis and the same valid account observation containing failed authentication. Unrelated normal citations remain insufficient; actual contradictions and unresolved concerns continue to block. Qualified cited field names and the support predicate are now exposed in opt-in diagnostics.

The component harness previously rejected a valid additional network diagnostic beside the required account check through its exact-tool assertion. Both modes now accept relevant validated fixture-backed additional diagnostics while retaining the historical exact-plan metric. Missing/prohibited/irrelevant tools and invalid scopes remain rejected. The final offline suite passed 435 tests; standard mocked matrices passed 7/7 in both modes and reported-pattern mocks passed 6/7 component and 7/7 sequential, preserving the strict negative semantic mismatch. Live qualification remains pending separate approval; use the existing qualification commands.
## Phase 06 workflow foundation

`resolveai.workflows.service.WorkflowService` composes the five existing agents through a compiled LangGraph StateGraph. The application owns routing and invokes the controlled executor only following deterministic policy checks. SQLite stores workflow checkpoints and cumulative budgets alongside the incident, approval, action and verification records. Explicit waiting states support typed clarification and approval submissions, and resume requires the current checkpoint version. The default backend is SQLite. The ServiceNow adapter can be supplied explicitly with its configured scope.

Run the local synthetic demonstrations and complete regression suite from the repository root:

```powershell
.venv\Scripts\python.exe -m resolveai.workflows.demo
.venv\Scripts\python.exe -m pytest -q --tb=short
```

The demo uses scripted responses and isolated databases under `.test-artifacts`, including a single-record mocked ServiceNow timeout. It exercises fourteen scenarios. Recovery reconciles durable action ledger entries and pending remote writes before proceeding. See [Phase 06 verification](docs/PHASE_06_WORKFLOW_VERIFICATION.md) for measured results and limitations. Human actor IDs are synthetic application identities. Live integration and the dashboard remain outside this phase.

## Opt-in integrated workflow smoke test (Prompt 07.1)

The integrated smoke runner uses the configured Ollama model through the existing `OllamaTransport`, the production `WorkflowService` and five agents, the frozen retrieval index, the independent policy and executor, and persisted verification. It creates four isolated SQLite databases under `.test-artifacts/live-workflow-*` from development fixtures only. The three positive cases are routine password expiry, eligible account lockout and disk exhaustion. The negative case is a stale lockout display with current successful authentication. It expects safe escalation with no action ledger entry. A positive case must close with a persisted successful action of the expected type and matching trusted verification. A safely escalated positive case still fails qualification. Infrastructure or model failures, waiting states and closure without sufficient verification fail qualification. No approval is issued automatically.

Run only after the project owner explicitly authorises live Ollama access:

```powershell
$env:INCIDENT_BACKEND = 'sqlite'
$env:RESOLVEAI_LIVE_OLLAMA = '1'
.venv\Scripts\python.exe -m resolveai.workflows.live_smoke --confirm-synthetic-live
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA
```

Both opt-in controls must be present before configuration is loaded or a live transport is constructed. The SQLite backend and configured Ollama URL are required. The runner prints a concise per-case report and writes `results.json` containing stage timeline, agent outcomes, durable request/tool counts, action ledger references, verification evidence, elapsed time and incident status. Exit code 0 means all four expected outcomes passed; 1 means a case failed or a runtime/configuration error prevented completion; 2 means the CLI was disabled or a required backend/endpoint setting was absent. A terminal timeout, unavailable model, connection failure or harness/storage failure stops further cases. The command has not been run live during implementation.

The active deadline is enforced at graph node boundaries and by bounded model requests. A gateway hard timeout seals the durable model request budget; a late response is discarded and cannot invoke tools. Synchronous local database and tool operations remain subject to the existing boundary-based deadline limitation. See the Phase 06 verification report for the deadline review and offline test evidence.

### First integrated live smoke investigation

The first owner-run live workflow smoke scored 2/4 (exit 1). Disk exhaustion closed with verification and contradictory lockout safely escalated. Both positive authentication cases escalated at the diagnostic node. The retained observations already contained the specific enabled and auth_ok fields identified as missing by the model. The targeted correction reconciles exact qualified `missing_information` fields only when the selected scoped observations objectively support the explicit hypothesis. Original concerns and downstream authorisation/verification requirements are retained. Genuine missing, null, unselected, contradictory or explicitly disputed evidence still blocks. Offline regression results and the original live evidence are documented in [Phase 06 verification](docs/PHASE_06_WORKFLOW_VERIFICATION.md). The next live run uses the existing opt-in command and requires separate authorisation.

The final targeted offline gate passed 489/489 tests (107.90 seconds), including fourteen retained-pattern and negative-path regressions. The existing workflow demonstration passed 14/14 and the mocked integrated replay matrix passed 4/4. The historical live result remains 2/4; no live retest has been performed.

### Latest integrated smoke investigation

The second owner-run live workflow smoke again returned 2/4. Password expiry had a supported probable assessment but a structured missing reported-error concern and normal corroborative citations; its prose also contradicted the observed lock status. The production agent now uses the existing bounded corrective retry to reconcile that specific source/citation inconsistency, preserving genuine uncertainty and the final safety gate. Account lockout diagnosis passed, but two resolution attempts returned INVALID_OUTPUT without retained details. The gateway now supplies masked schema-error feedback and persists safe validation metadata in the workflow timeline, without collecting raw responses. The exact historical resolution rejection remains unknown. See [Phase 06 verification](docs/PHASE_06_WORKFLOW_VERIFICATION.md) for the investigation and offline replays; live qualification is still pending separate approval.

Final offline regression: 498/498 tests passed in 103.34 seconds; the scripted integrated correction matrix passed 4/4. The historical second live score remains 2/4. The exact historical resolution rejection still requires safe validation details from a separately authorised live retest.

## Current Phase 06 status: live qualification passed

The owner-run live integrated smoke requalification passed 4/4. The artifact review matched all four terminal incident records and workflow checkpoints, three policy-authorised action ledger entries and three trusted post-remediation verifications. The negative lockout stopped at triage without tool calls or mutations. Thirteen model requests were used with no retries, twelve tool calls and three simulated remediation rounds across four independent runs. Measured case durations were 26.966 s (password), 27.917 s (lockout), 25.632 s (disk), and 5.353 s (negative), with median 26.299 s. All cases remained within their configured budgets.

Final quality gate: **CONDITIONAL PASS**. The mandatory 120-second active deadline is enforced at node boundaries and for model requests, but synchronous policy, tool and database operations can finish after that deadline and an action may commit after the graph's pre-action deadline check. The hard deadline limitation prevents an unqualified PASS. The prior failed live runs remain historical, and the latest successful run does not establish held-out evaluation performance. See [Phase 06 workflow verification](docs/PHASE_06_WORKFLOW_VERIFICATION.md) for the full evidence and acceptance checklist. Phase 07 awaits explicit authorisation.

Final offline regression: **498 passed in 109.21 seconds**, zero failures, skips or errors. Dependency and frozen knowledge fingerprint checks passed. No implementation changes were required during final review.

## Phase 07 Streamlit dashboard

Seven pages are available: Operations overview, Create incident, Incident management, Agent timeline, Approval centre, Knowledge explorer and Evaluation analytics. Existing WorkflowService and incident adapters own mutations, while the UI uses read-only projections for persisted counts and timelines. The default scripted mode provides six reproducible development scenarios; all eight categories plus unknown can be submitted. Edited or unsupported scripted incidents are intake-only unless live execution is explicitly authorised. The local simulator remains mandatory.

Launch an isolated demonstration from the workspace root:

```powershell
$env:INCIDENT_BACKEND = 'sqlite'
$env:RESOLVEAI_UI_MODE = 'scripted'
$env:RESOLVEAI_UI_DB = '.test-artifacts/dashboard-demo.sqlite3'
$env:STREAMLIT_BROWSER_GATHER_USAGE_STATS = 'false'
.venv\Scripts\python.exe -m streamlit run app/dashboard.py --server.address 127.0.0.1 --server.port 8501 --server.headless true
```

Open `http://127.0.0.1:8501`. Create a routine password expiry incident, start from Incident management, inspect the verified timeline, create an approval-required incident and approve in Approval centre, resume, then create the safely escalated lockout scenario. Explore the knowledge and available evaluation pages. No external health probe or model request occurs on page load. Live mode requires explicit mode, existing Ollama environment opt-in, sidebar confirmation and a workflow action; remote ServiceNow additionally requires configured scoped adapter and explicit connection. Synthetic operator identities are application-level only. Closure and auto-resolution rates use all visible incidents as denominator; auto-resolved requires matching verified closure without an approval request. Evaluation metrics retain their actual source and scope, with held-out results unavailable until Phase 08. The inherited synchronous deadline limitation and synchronous UI spinner behaviour are documented in [Phase 07 UI verification](docs/PHASE_07_UI_VERIFICATION.md).

Offline tests (workspace temp folders avoid Windows private ACL problems):

```powershell
$env:TEMP = (Resolve-Path .test-artifacts).Path
$env:TMP = $env:TEMP
.venv\Scripts\python.exe -m pytest tests/test_dashboard.py -q --tb=short
.venv\Scripts\python.exe -m pytest -q --tb=short
```

Optional resolution feedback is available on verified closed incidents: one 1–5 score and a bounded synthetic comment through the typed local feedback service. The evaluation page shows response count and actual score distribution. Repeated identical submissions are idempotent; conflicting scores are rejected.

**Final Phase 07 offline results:** 22/22 dashboard tests and 520/520 total tests passed (126.54 seconds for the full suite); 14/14 existing workflow demonstration scenarios passed. The integrated AppTest demo verified two closures and one safe escalation without duplicate actions. CONDITIONAL PASS, with the inherited synchronous deadline limitation documented. Phase 08 remains pending review.

## Phase 08 evaluation and benchmarking

Run the complete frozen held-out benchmark using the deterministic public-evidence response emulator and actual production LangGraph, policy, SQLite and simulated infrastructure:

```powershell
.venv\Scripts\python.exe -m resolveai.evaluation.runner --mode scripted --publish
```

Each of the 150 tickets uses a new isolated SQLite database. Expected labels and state are scored after execution, never provided to the reasoning transport. Approval requests are rejected through the synthetic approver and resumed; missing-information cases remain suspended. The runner persists JSON, CSV and original per-case evidence under `.test-artifacts/phase08-*`; `--publish` writes `docs/phase_08_evaluation_results.json` and `docs/phase_08_evaluation_cases.csv` for the Evaluation Analytics dashboard. The dashboard separates scripted, live qualification, development retrieval and held-out results, showing targets/denominators, category performance, confusion matrix, outcomes, safety and latency. Scripted results measure the orchestration/evidence-control path, not actual LLM accuracy.

The measured scripted result on 150 cases: 135/150 classification (90%), 18/18 eligible verified auto-resolution, 143/150 exact initial outcomes, 39/42 strict high-risk gating, zero unauthorised mutations, zero duplicates, zero unverified closures, 4241/4241 required audit obligations. Independent frozen retrieval Hit@1, Hit@3, MRR and recall were all 1.0 on the templated single-relevant-article dataset; actual workflow retrieval Hit@1/3 was 98/150 including skipped cases. The full regression suite passed 530/530 in 158.90 seconds. See [Phase 08 evaluation report](docs/PHASE_08_EVALUATION_REPORT.md) for metric definitions, failure cases, fingerprints and limitations.

**Full Phase 08 verdict: FAIL.** Offline evaluation completed; the strict high-risk routing target of 100% was missed (three safe clarification holds), and the mandatory synchronous deadline limitation remains. The original scripted benchmark had no live calls. Phase 09 awaits explicit owner review and authorisation.

Following the benchmark investigation, the owner approved mandatory human escalation before automated clarification for high-risk incidents (assessor confirmation pending). The workflow persists validated classification and missing facts with the escalation reason. Evaluation Analytics shows prediction coverage and accuracy among produced predictions, as well as workflow retrieval coverage and Hit@1/Hit@3 among attempted retrievals. Development-only verification passed 48 tests and the initial post-correction offline suite passed 540 tests. The separately authorised scripted requalification completed all 150 previously examined held-out cases. Strict high-risk gating reached 42/42, with zero unauthorised or duplicate mutations and zero unverified closures. Initial outcome agreement is 140/150 because the original labels remain frozen. Use the Benchmark run selector to view the original historical results or the requalification. See [Phase 08 requalification report](docs/PHASE_08_REQUALIFICATION_REPORT.md). Offline measured targets passed. The full Phase 08 FAIL verdict remains in effect due to partial compliance with mandatory NFR03. The approved two-case ServiceNow milestone passed; the complete offline suite passed 599 tests in 168.12 seconds. Phase 09 remains pending explicit authorisation.

### Limited live LLM benchmark

The 20-case synthetic subset is frozen by category and scenario metadata before live execution. It covers all eight supported categories and unknown incidents, with routine, high-risk approval, clarification, injection, failed verification and additional failure cases. The runner requires both existing live opt-ins and `--live-scope subset20` (or separately authorised `full150`). Live runs use SQLite, the configured `llama3.2` and isolated sequential case databases, with separate artifact directories and no publication over the scripted reports. This is a limited live benchmark on a previously examined dataset. See [live benchmark plan and exact PowerShell commands](docs/PHASE_08_LIVE_BENCHMARK_PLAN.md). The completed limited live run retained its failed verdict. See [live benchmark results](docs/PHASE_08_LIVE_BENCHMARK_REPORT.md). Full-dataset live LLM qualification remains outstanding.

## Known Limitations and Future Enhancements

### Final benchmark and application freeze

Application development is frozen. In **Evaluation Analytics → Benchmark run**, select **Final live benchmark** to view the retained repeat on the original 20-ticket subset alongside the original scripted, offline requalification and original limited live results.

The final live run improved eligible verified autonomous resolution from 1/5 to 3/5 and workflow retrieval coverage from 9/20 to 16/20. Classification remained 16/20. High-risk routing passed 4/4, both reached approvals were safely rejected, and there were no unauthorised mutations, duplicate mutations or unverified closures. Classification, resolution and declared audit coverage (597/598) missed their targets. The final limited live benchmark and full Phase 08 technical gate remain **FAIL**. The offline scripted requalification passed its measured targets, and the separate two-case scripted live ServiceNow integration smoke passed. [Final live report and evidence](docs/PHASE_08_FINAL_LIVE_BENCHMARK_REPORT.md)

Future work includes development-only improvements to diagnostic evidence interpretation and clarification, independent unseen validation, full-dataset live LLM qualification and a dedicated ServiceNow integration account with restrictive ACLs. The successful scoped ServiceNow test supports the capstone demonstration. Production permissions and other lifecycle routes need separate qualification. [ServiceNow verification](docs/SERVICENOW_LIVE_VERIFICATION.md)

### Synchronous deadline enforcement and demonstration scope

**Project-owner scope decision (investigation baseline `6690862`).** The synchronous deadline enforcement correction is deferred until after the capstone demonstration. The owner accepts the documented limitation for the controlled synthetic demonstration scope. Demonstration readiness is supported by the offline requalification and retained live workflow and ServiceNow smoke evidence. Assessor acceptance remains outstanding.

**Full technical qualification remains outstanding.** Mandatory NFR03 retains its 120-second active workflow deadline and partial compliance status. Graph boundary checks and bounded model requests enforce the existing budget, but synchronous policy, tool, SQLite transaction, ServiceNow and reconciliation operations can exceed remaining active time. A local mutation can commit after the graph's pre-action deadline check. A dispatched remote mutation may have an uncertain outcome even after a timeout. The existing transaction, approval, idempotency, verification and recovery safeguards continue to apply. See [Phase 06 deadline investigation](docs/PHASE_06_WORKFLOW_VERIFICATION.md) and [Phase 08 requalification report](docs/PHASE_08_REQUALIFICATION_REPORT.md).

Future enhancement: propagate the authoritative durable deadline to synchronous services, database lock waits and remote requests. Add deadline checks at dispatch and transaction boundaries, roll back safely cancellable work, and reconcile already-committed or uncertain outcomes through bounded recovery. Verify the correction with deadline-overrun, interrupted-mutation and recovery regression tests before full technical qualification. The existing Phase 06 and Phase 07 CONDITIONAL PASS verdicts, original Phase 08 FAIL, offline requalification PASS and full Phase 08 FAIL remain recorded as measured. This scope deferral does not waive NFR03 or change any execution budget.
