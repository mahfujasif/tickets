# ResolveAI — System architecture

Phase 01 design baseline | Apexon CP06 | 20 December 2026

## 1. System boundaries and components

Local Python application running on Windows. Streamlit calls application services, which own incident lifecycle, workflow invocation, approval and telemetry. Five specialised LangGraph nodes use LangChain/ChatOllama for reasoning. Deterministic services own routing, validation, policy, persistence and simulated effects. SQLite is the authoritative local store for simulation and workflow records; knowledge retrieval is replaceable. Incident management uses explicitly selected SQLite or authorised ServiceNow REST for synthetic capstone records. Diagnostics and remediation remain entirely simulated.

```mermaid
flowchart LR
    U[Requester / Analyst / Approver] --> UI[Streamlit]
    UI --> S[Application services]
    S --> G[LangGraph workflow]
    G --> T[Triage]
    G --> K[Knowledge]
    G --> D[Diagnostic]
    G --> R[Resolution]
    G --> V[Validation]
    T & K & D & R & V --> L[Structured LLM gateway]
    L --> O[Configured Ollama]
    K --> KB[Local retrieval index]
    D & V --> DR[Read-only simulation tools]
    R --> P[Deterministic policy and approval]
    P --> M[Allowlisted mutation tools]
    S --> A[Incident adapter]
    G --> A
    A --> B{Explicit backend}
    B -->|sqlite| SA[SQLite incident adapter]
    B -->|servicenow| RA[Scoped REST adapter]
    SA --> DB[(SQLite)]
    RA --> SN[Authorised ServiceNow HTTPS Table API]
    RA --> DB
    DR & M & P --> DB
    G & S --> E[Audit and metrics]
    E --> DB
    E --> LOG[Redacted operational logs]
```

| Component | Responsibility | Requirement trace |
|---|---|---|
| Incident service / adapter | Validation, CRUD, lifecycle, notes, assignment, optimistic concurrency | FR01, FR08, FR10, FR13 |
| LLM gateway | Environment configuration, schema validation, retries, deadlines, safe errors | FR02, NFR03, NFR10 |
| Five agents / graph | Classification, retrieval, diagnosis, plans, verification and conditional routing | FR02–FR07, FR10–FR12 |
| Retrieval | Local versioned knowledge, ranking and evidence attribution | FR04 |
| Policy / tool executor | Identity, approval, allowlist, budgets, simulated state changes | FR07, FR12, NFR01–NFR04 |
| Storage / audit / metrics | Transactions, checkpoint, events, measurements | FR09, FR13, FR15 |
| Streamlit / feedback service | Seven interactive pages, feedback and approval UI | FR14–FR16 |

### LLM gateway

Use `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `OLLAMA_GENERATE_ENDPOINT` from existing .env (supplied URL the approved OLLAMA_BASE_URL, llama3.2, /api/generate). ChatOllama uses its chat transport against the same base URL; the existing direct generation script uses the generation endpoint. No hardcoded configuration in modules. Proposed optional env settings for timeout, maximum transient retries and workflow budget. Validate URL/model and numerical bounds on startup. Use Pydantic schemas with strict types, enums, length/range constraints and forbidden extra keys, then validate references against persisted evidence and allowlists. Prefer native structured output if compatible; otherwise parse bounded JSON and validate. One corrective attempt for malformed output or one retry for transient failure, sharing the same request budget. Do not retry deterministic rejection or HTTP client configuration errors. Backoff bounded by remaining deadline. Capture timing and sanitised error class. No hidden reasoning or raw prompt dumps. Unavailable endpoint or exhausted output validation escalates.

## 2. Specialised agents

Every output is validated by application code before state update. Agents suggest actions; only typed dispatchers execute them. Confidence is uncalibrated and cannot prove correctness or grant authority. Proposed confidence floor 0.70, tuned on development data; missing corroboration escalates regardless of score. Read-only operations also require target scope and budget checks.

| Agent | Input schema | Output schema | Tools / responsibility | Failure behaviour |
|---|---|---|---|---|
| Triage | TicketInput, category taxonomy | Classification(category, severity, priority, confidence, missing_fields, summary) | LLM interprets title/description; deterministic checks severity/priority matrix | Missing info -> awaiting information; unknown or low confidence -> escalation; invalid output -> bounded correction then escalate |
| Knowledge | Classification, ticket summary | RetrievalResult(query, ranked Evidence[], coverage_sufficient, reason) | Generate bounded query with LLM when helpful; local search, metadata filter and ranking in Python | Empty, irrelevant or insufficient coverage -> escalate; optional vector failure -> local fallback |
| Diagnostic | Ticket target, Classification, Evidence[], prior results | Diagnosis(results: DiagnosticResult[], root_cause, confidence, evidence_ids, additional_requests[]) | LLM selects allowed read-only diagnostics and interprets observations; dispatcher executes | Tool failure -> one further scoped diagnostic if budget and useful; otherwise escalate. Low confidence or missing evidence -> escalate |
| Resolution | Diagnosis, Evidence[], target, prior actions, policy context | ResolutionPlan(steps: PlanStep[], proposed_risk, evidence_ids), ActionResult[] | LLM proposes steps/risk; deterministic policy evaluates each step, dispatcher executes authorised simulation only | Unknown tool, invalid args, denial -> escalate; designated high risk -> approval wait; execution failure -> verify state and bounded retry or escalate |
| Validation | Original symptom, target, Diagnosis, executed actions, VerificationSpec | ValidationResult(passed, observations, expected, evidence_ids, recommendation) | Fresh scoped read-only checks; deterministic predicates produce pass/fail; optional LLM summary | Missing/stale evidence, failure or unmet predicate -> bounded retry if permitted, otherwise escalate; no closure |

Severity and priority are proposed enums S1 critical, S2 high, S3 medium, S4 low and P1–P4 respectively (S1 -> P1, etc.). Deterministic severity floor for critical/shared targets and multi-service outage, never downgrade based solely on model. High severity, privileged targets, suspicious scenarios and high-risk proposals require human review. Agent outputs may carry evidence references and concise summaries only.

Owner-approved routing precedence (after Phase 08 baseline `7fba563`, pending assessor confirmation): security rejection, unsupported categories and contradictory classification retain their existing escalation paths. For a validated triage result requesting missing information, trusted critical/shared target context or normalised S1/S2 severity routes through classification persistence to human escalation. The incident reason, work note and workflow audit record identify missing facts and mandatory human review. No remediation approval is created without a valid action proposal. Other missing-information cases retain the ordinary clarification and resume path. The classification patch uses the existing optimistic concurrency and checkpoint recovery mechanisms; exhausted budgets still fail closed. This decision changes prospective routing only; historical benchmark results and scoring are preserved.

## 3. LangGraph orchestration

Use typed state and explicit conditional edges. Diagram nodes for input validation, policy, approval, persistence and limits are deterministic Python functions. Resolution plan and execute are two stages of the same specialised agent. Each node entering checks cumulative budget, active deadline and state version. Persist checkpoint before yielding for approval or information. Resume by correlation ID and expected checkpoint version; approval is loaded from trusted storage. Use local durable checkpoint implementation selected in Phase 06, with transactional state/version reconciliation against incident and action ledger. Streamlit reruns must not start duplicate workflows.

```mermaid
flowchart TD
    Start([Receive incident]) --> Input[Validate input]
    Input -->|Invalid| Invalid[Reject input]
    Input -->|Missing information| Info[Await information]
    Info -->|Updated and resumed| Input
    Input -->|Valid| Intake[Confirm incident via selected adapter]
    Intake -->|Confirmed| T[Triage]
    Intake -->|Failed or uncertain| Pending
    T -->|Missing information, ordinary risk| Info
    T -->|Missing information, high risk| HC[Persist validated classification and missing facts]
    HC --> Esc
    T -->|Unknown or low confidence| Esc[Escalate]
    T -->|Supported| K[Knowledge retrieval]
    K -->|Insufficient| Esc
    K -->|Sufficient| D[Diagnostic]
    D -->|Useful additional check within budget| D
    D -->|Uncertain or failed| Esc
    D -->|Evidence supported| R[Resolution plan]
    R --> P{Safety policy}
    P -->|Denied| Esc
    P -->|Approval required| A[Persist approval request and interrupt]
    A -->|Rejected or expired| Esc
    A -->|Approved and resumed| P
    P -->|Authorised| X[Execute next simulated action]
    X -->|Success and more steps| P
    X -->|Last step or failure| V[Validate fresh state]
    V -->|Observable pass and no unresolved safety failure| Close[Resolve and close]
    V -->|Retryable and budget remains| D
    V -->|Failed or exhausted| Esc
    T & K & D & R & P & X & V -->|Fatal error or limit exceeded| Esc
    Close & Esc --> End[Persist local intent and audit]
    End --> Sync{Selected adapter confirms update?}
    Sync -->|Confirmed| Stop
    Sync -->|Uncertain or failed| Pending[Persist pending remote update]
    Pending --> Reconcile[Reconcile within budget or human review]
    Reconcile -->|Confirmed| Stop
    Reconcile -->|Unresolved| Stop
    Invalid --> Stop([End])
```

Missing information on a created incident parks it with requested fields and no action when the ordinary clarification route applies; high-risk incidents with validated insufficient-information triage follow mandatory human escalation as defined above. Resumption of ordinary clarification revalidates and preserves budgets. Invalid inputs before creation return form errors. Information/approval waits expire after proposed 24 hours (evaluated on resume or periodic local review), escalating safely. Unknown categories, insufficient retrieval, low confidence, non-retryable tools, LLM timeout after bounded retry, unavailable endpoint and exhausted limits route to escalation. A failed mutation stops subsequent steps and triggers fresh checks to determine actual state. Failed validation can re-diagnose only if policy permits and a new evidence-supported plan is possible; otherwise escalate. Maximum 2 remediation rounds, 12 tool attempts (including reads and denied attempts), 6 LLM requests including retries, 20 graph node visits plus reserved deterministic terminal persistence, 120 seconds active cumulative time. Configure LangGraph recursion guard as secondary limit. Stop initiating calls when budget exhausted; bound individual calls by remaining time. A timed-out remote inference may continue server-side but cannot cause simulated effects. Approval wait excludes elapsed wait from active budget; resume never resets counts. Closure requires validated fresh observations and no unresolved safety failure.

### Approval and execution sequence

```mermaid
sequenceDiagram
    actor Analyst
    participant UI as Streamlit
    participant G as Graph
    participant P as Policy
    participant DB as SQLite
    participant IA as Selected incident adapter
    participant SN as Authorised ServiceNow
    actor Approver
    Analyst->>UI: Submit synthetic incident
    UI->>G: Start with correlation ID
    G->>G: Triage, retrieve, diagnose, plan
    G->>P: Evaluate typed action
    P->>DB: Persist pending request and bound action digest
    P-->>G: Approval required
    G->>DB: Persist checkpoint and waiting status
    Approver->>UI: Approve or reject as simulated identity
    UI->>DB: Validate role and record decision
    UI->>G: Resume checkpoint
    G->>P: Re-evaluate against current state and decision
    alt Authorised
        P->>DB: Atomic simulated mutation, ledger, audit
        DB-->>G: Action result
        G->>DB: Read fresh simulated evidence
        alt Verified
            G->>DB: Persist verified outcome and update intent
        else Unresolved
            G->>DB: Bounded retry or escalation intent
        end
    else Denied, rejected or expired
        G->>DB: Persist escalation intent and reason
    end
    opt Incident update required
        G->>IA: Apply or reconcile durable update with evidence
        alt ServiceNow selected
            IA->>SN: Scoped GET then authorised PATCH
            alt Confirmed response and readback
                SN-->>IA: Verified incident
                IA->>DB: Confirm update and mapping
            else Failure or uncertain outcome
                IA->>DB: Pending reconciliation, no repeated remediation
            end
        else SQLite selected
            IA->>DB: Transactional incident update
        end
    end
    G-->>UI: Persisted outcome and timeline
```

## 4. Data models and shared state

Pydantic models at external boundaries, enums for classifications/status, TypedDict or equivalent typed LangGraph state with explicit append-only reducers for events. Store immutable evidence references and append-only results; mutable ticket fields use versioned updates. All agents may read the scoped state required by their inputs. A = all agents read, T/K/D/R/V = specific agents read, W = deterministic workflow/services. Writers below are owners of proposed values; workflow validates and persists. Policy, approvals, counters, identity, status and verified outcome are owned by deterministic components.

| State field | Type | Read | Update owner |
|---|---|---|---|
| ticket_id, title, description, target_id | str | A | W (validated incident input; immutable per run) |
| category | Category enum incl unknown | A | T |
| severity, priority | S1–S4 / P1–P4 enums | A | T + W severity floor |
| classification_confidence | float [0,1] | A | T |
| missing_fields | list[str] | T, W | T/W |
| retrieved_articles | list[Evidence] | K,D,R,V,W | K |
| diagnostic_results | list[DiagnosticResult] | D,R,V,W | D via dispatcher |
| root_cause, diagnostic_confidence | str or null, float [0,1] | D,R,V,W | D |
| resolution_plan | ResolutionPlan or null | R,V,W | R |
| risk_classification | Risk enum | R,V,W | W policy |
| approval_status, approval_id | enum, UUID or null | R,V,W | W approval service |
| executed_actions | list[ActionResult] | D,R,V,W | W executor |
| validation_results | list[ValidationResult] | R,V,W | V via deterministic verifier |
| retry_count, node_count, tool_count, llm_count | int >=0 | A | W |
| ticket_status | Status enum | A | W incident service |
| escalation_reason | enum + bounded text or null | A | W |
| error_information | list[SafeError] | A | W and validated agent errors |
| created_at, started_at, updated_at, finished_at | UTC datetime or null | A | W |
| active_duration_ms, deadline | nonnegative int, datetime | A | W |
| correlation_id, checkpoint_version, state_version | UUID, int, int | A | W |
| actor_context, policy_version, action_digest | trusted references | W | W |
| incident_backend, remote_sys_id, remote_number | enum, str or null | W | W adapter (immutable backend per run) |
| remote_sync_status, pending_update_id | enum, UUID or null | W | W reconciliation service |

Entity schemas (IDs are UUID or scoped synthetic strings; all persisted timestamps UTC):

- Incident: ID, incident number, title, description, synthetic caller, target ID, category, severity, priority, status, assignment group, assignee, version, created/updated/resolved/closed timestamps. Unique incident number.
- KnowledgeArticle: article ID, version, title, category, symptoms, common causes, diagnostic procedures, resolution procedures, preconditions, risk, verification steps, escalation criteria. Evidence: article ID/version, chunk ID, bounded excerpt, retrieval method, relevance score, rank.
- SimulatedTarget: target ID, type, owner, criticality, privilege flag, version, typed state (account flags, VPN tunnel, network reachable, database reachable, pool health, service health, disk percent/temp bytes, email availability, CPU percent). Fixture fault flags are controlled by test setup.
- DiagnosticResult: result ID, tool, target ID/version, timestamp, status, typed observations, safe error. Diagnosis: probable cause, confidence, evidence IDs.
- PlanStep: step ID, tool enum, typed arguments, evidence IDs, proposed risk, expected verification predicate. ResolutionPlan: plan ID/version, steps (max 3), justification, evidence IDs.
- Approval: approval ID, run/ticket/target IDs, plan version, action digest, target version, policy version, requested_by, approver ID/role, status, request/decision/expiry timestamps, reason, consumed action ID. Status pending/approved/rejected/expired/consumed.
- ActionResult: action ID, idempotency key, tool, target, status, before/after versions and safe observations, risk, approval ID, policy decision, timing, error. Ledger has unique action key and committed mutation state.
- VerificationSpec: approved category predicate ID, target, expected state, original symptom, minimum observation version. ValidationResult: evidence IDs, observed values, predicate ID, timestamp, passed boolean, recommendation, safe error.
- AuditEvent: event ID, correlation ID, ticket ID, agent/node, event type, decision summary, evidence refs, action ID, tool/status, risk, approval status, duration, safe error, UTC timestamp, monotonic sequence. WorkNote: incident ID, author, UTC timestamp, note kind and redacted text. Feedback: incident ID unique, score 1–5, comment, timestamp. WorkflowRun: correlation ID, incident ID, status, checkpoint, counters, active duration, timestamps, policy/config versions.

## 5. Interchangeable incident management adapters

Define an IncidentRepository/ServiceNowAdapter protocol with typed methods, returning incident or typed result and errors. Implement SQLiteIncidentAdapter for offline development, tests, synthetic evaluation and explicitly selected offline demonstrations. Implement ServiceNowRESTAdapter using existing requests library and HTTPS Table API as the intended primary demonstration backend. Owner-reported connectivity and PATCH success using cURL and Python have not been independently reproduced by Codex. Other operations and permissions require approved verification. Backend is fixed per incident/run; failed remote writes never trigger automatic SQLite fallback. Official assessment acceptance remains subject to assessor evaluation.

| Operation | Contract |
|---|---|
| create_incident(input, request_id) | Validate, deduplicate request, allocate number, NEW |
| get_incident(id) | Return record or NotFound |
| list_incidents(filters, page) | Stable pagination and status/category filters |
| update_incident(id, patch, expected_version) | Allowlisted mutable fields, local optimistic lock or remote snapshot conflict check |
| assign_incident(id, group, assignee, expected_version) | Validate synthetic identities and group |
| add_work_note(id, note, event_id) | Append redacted note, deduplicate event |
| resolve_incident(id, verification_id, expected_version) | Require valid fresh successful verification |
| close_incident(id, verification_id, expected_version) | Require RESOLVED and matching verified state |
| escalate_incident(id, reason, group, expected_version) | Assign simulated human queue, append note and persist reason |

Proposed field mapping (conceptual, instance-specific codes require confirmation): internal ID -> local mapping to remote sys_id, remote incident number -> number (display only), title -> short_description, description -> description, caller -> caller_id, category -> category/subcategory, severity -> impact, priority -> priority, urgency -> urgency derived by agreed matrix, status -> state/incident_state, group -> assignment_group, assignee -> assigned_to, notes -> work_notes, resolution summary -> close_notes, resolution code -> close_code, timestamps -> opened_at/sys_updated_on/resolved_at/closed_at. External identity mapping remains adapter concern. Validate reference IDs, mandatory fields, writable fields, priority calculation from impact/urgency, P1–P4 codes, possible additional priority values, and lifecycle business rules against approved instance. Never assume numeric state values or writable priority; verify readback against configured mappings and escalate discrepancies.

| Local status | Proposed ServiceNow semantic state | Allowed next |
|---|---|---|
| NEW | New | IN_PROGRESS, ESCALATED |
| IN_PROGRESS | In Progress | AWAITING_INFO, AWAITING_APPROVAL, RESOLVED, ESCALATED |
| AWAITING_INFO | On Hold / Awaiting Caller | IN_PROGRESS, ESCALATED |
| AWAITING_APPROVAL | On Hold / Awaiting Approval | IN_PROGRESS, ESCALATED |
| RESOLVED | Resolved | CLOSED, ESCALATED |
| CLOSED | Closed | terminal |
| ESCALATED | In Progress / assigned human group | terminal for automatic run |

Persist escalation as local status plus reason/assignment; external mapping uses explicit custom field or notes as agreed.

### Table API contract (proposed, verify against authorised instance)

All requests use JSON, fixed authorised HTTPS origin and incident table only. Use Accept: application/json and Content-Type: application/json for writes. Validate response status, JSON envelope, result type, required fields and returned identity before accepting success.

| Method and endpoint | Request | Expected response / use |
|---|---|---|
| GET /api/now/table/incident | Adapter-built sysparm_query, sysparm_fields, sysparm_limit, sysparm_offset | 200, result array; scoped list/filter and exact creation-key lookup |
| POST /api/now/table/incident | Allowlisted synthetic incident fields and approved unique correlation marker | Expected 201, result object with sys_id and number; persist mapping after scope/readback validation |
| GET /api/now/table/incident/{sys_id} | Validated registered remote ID, limited fields | 200, result object; retrieve and reconcile current snapshot |
| PATCH /api/now/table/incident/{sys_id} | Allowlisted fields for one logical operation, scoped registered ID | Expected 200, result object; update, assign, work notes, resolve, close or escalate; verify readback |

Use bounded pages with stable ordering and a configured maximum (proposed 50 records/page, 10 pages/requested listing). Construct filters exclusively from typed allowed fields/values, enforce scope on every query, reject raw encoded queries and query operators in values. Validate every returned record against scope and fail closed on unexpected data. Do not follow arbitrary pagination links. Resolve requires fresh trusted verification ID, mapped closure fields as required, then confirmed RESOLVED before a separately authorised close PATCH. Escalation assigns approved synthetic group and records reason. Work notes use a unique event marker; journal visibility/append semantics must be verified before automated replay. If required fields or permission are unavailable, return typed unsupported/denied result.

### Scope and secure configuration

Explicit scope manifest of designated synthetic sys_ids plus an approved instance-specific capstone marker and unique creation correlation field. Register existing IDs only from owner-approved list; no arbitrary user/LLM sys_id access. Require server-side record-level scope restrictions with least-privilege credentials for collection queries; use mandatory scope predicates and verify returned marker/ID. If reliable server-side filtering or marker support is unavailable, restrict to designated IDs and disable unsafe list/create operations until verified. Create only explicitly permitted synthetic records, with marker and stable request key; register returned ID after validation. Recheck scope before writes. No DELETE, bulk update, configuration endpoints, unrelated records or unrestricted HTTP tools. The adapter owns all HTTP construction; credentials and raw responses stay outside prompts.

| Environment variable | Proposed contract |
|---|---|
| INCIDENT_BACKEND | sqlite (default) or servicenow, explicit selection |
| SERVICENOW_INSTANCE_URL | Approved HTTPS origin only, no embedded credentials, query or arbitrary path |
| SERVICENOW_USERNAME | Approved least-privilege account, local secret configuration |
| SERVICENOW_PASSWORD | Local secret configuration, never committed |
| SERVICENOW_REQUEST_TIMEOUT | Positive bounded seconds, proposed 15s; bounded by remaining workflow deadline |
| SERVICENOW_MAX_RETRIES | Nonnegative bounded read retry count, proposed 1 |

Use requests session with certificate verification enabled, redirects disabled and fixed validated origin; Basic authentication only if approved, otherwise token/OAuth settings from approved local credential storage. Never place secrets in source code, documentation, Git, prompts, exceptions or logs; redact headers, URLs containing secrets and response bodies. Validate configuration at startup, with no network request required. Fail closed on TLS errors or origin mismatch.

### HTTP failure and reconciliation rules

- 400/422 invalid request or lifecycle, 401 authentication, 403 permission, 404 missing or inaccessible record, 409 conflict: typed safe error and review, no blind retry. Treat unexpected HTTP status, malformed JSON or mismatched IDs as invalid response.
- 429 rate limit: honour bounded Retry-After for reads, exponential backoff with jitter within deadline. Retry transient GET transport errors and 5xx only up to configured budget. Stop on timeout/deadline exhaustion. For POST/PATCH, any transport timeout, 5xx, ambiguous 429 or malformed success response can mean committed write; record uncertainty and reconcile before any retry.
- Duplicate prevention: persist unique local request ID, intended synthetic marker and operation digest before POST; use approved remote unique correlation field/constraint if available. On uncertain create query exact scoped key and validate results. One match maps existing record; multiple matches or unverifiable absence require human review. Retry creation only when non-commit is established and duplicate protection is verified; otherwise leave pending. No assumption of remote idempotency headers.
- Before PATCH, compare current scoped snapshot to expected fields and remote modification indicator (e.g. sys_updated_on or sys_mod_count if available). SQLite expected_version provides local concurrency protection only. GET-before-PATCH is best effort and cannot guarantee atomic remote compare-and-swap; verify any instance-supported conditional update before relying on it. Restrict automated writes to designated controlled records, detect conflicts on readback, and review concurrent changes rather than overwrite.
- Reconcile PATCH via scoped GET and relevant field comparison, including unique work-note marker where readable. If desired effect is confirmed, mark complete. If non-commit is conclusively established and preconditions still hold, permit bounded retry; if ambiguous, conflicting or unreadable, retain pending/manual review. Never replay append-only notes merely because a request timed out. Unknown outcomes are not counted as successful closure.

### Local authority and remote update sequence

SQLite remains authoritative for simulated_targets, approvals, actions, audit_events, workflow_runs/checkpoints, evaluation_runs/results, feedback and offline incidents/work_notes. Add incident_mappings (internal ID, backend, instance scope ID, unique sys_id, remote number, last confirmed snapshot/version hint) and remote_updates (unique operation ID, ticket ID, correlation ID, desired fields/digest, expected remote snapshot, verification reference, attempt counter, status pending/sent/uncertain/confirmed/failed/conflict, safe error, timestamps). Store redacted data only. Enable foreign keys, unique constraints, transactions, busy timeout and local version checks. Use parameterised SQL. One active workflow per ticket; concurrent requests return conflict or current run.

Commit simulated state mutation, action ledger and audit together; durable intent precedes attempt. Commit local incident transition intent, checkpoint and audit before remote transmission. For SQLite backend final transition and notes/audit are atomic locally. For ServiceNow there is no distributed transaction: remote state is authoritative for remote incident fields, local state owns workflow and evidence. Dispatch pending updates in order, record confirmed remote snapshot and mapping in a separate local transaction after readback. Surface pending/failed/conflict state in dashboard, keep confirmed incident status separate from intended status, and do not count remote closure until confirmed. On crash, reconcile sent/uncertain records before further writes, revalidate local verification evidence and approval as applicable; do not rerun simulated remediation because remote update failed. If storage fails, cease new mutations and recover from durable checkpoint. Unresolved reconciliation stops automatic execution and retains local escalation reason for human review.

```mermaid
sequenceDiagram
    participant W as Workflow service
    participant DB as SQLite
    participant A as REST adapter
    participant SN as ServiceNow
    W->>DB: Commit verified simulation outcome and update intent
    W->>A: Dispatch pending operation ID
    A->>SN: Scoped GET and precondition checks
    A->>SN: POST or PATCH once
    alt Confirmed write
        SN-->>A: Result
        A->>SN: Scoped readback
        A->>DB: Confirm mapping and status
    else Timeout or uncertain result
        A->>DB: Persist uncertainty
        A->>SN: Scoped reconciliation GET
        alt Effect confirmed
            A->>DB: Confirm operation
        else Non-commit proven
            A->>DB: Eligible bounded retry after checks
        else Ambiguous or conflict
            A->>DB: Pending human review
        end
    end
```

## 6. RAG and knowledge architecture

Load versioned synthetic JSON/Markdown articles with required fields from requirements, validate schema and unique IDs, normalise whitespace/case, preserve headings and article metadata. Chunk long articles by procedure section with bounded overlap; short articles stay whole. Store article/chunk IDs, category, version and risk metadata. If approved and verified, generate local open-source embeddings, normalise vectors, build persistent ChromaDB or lightweight vector index, filter by category, retrieve top candidates by cosine similarity and rerank using symptom term overlap and metadata. Record method/version and scores. Proposed top 5 evidence chunks capped by prompt budget, deduplicate article IDs where appropriate. Calibrate coverage thresholds on development set per retrieval method; require category-consistent evidence and minimum relevance before diagnosis. Empty or weak coverage escalates.

Default dependency-free fallback: use Python standard-library tokenisation and TF-IDF cosine similarity over local documents (or SQLite FTS5 if available). Build vocabulary and document frequencies from approved article versions, filter category, score query and chunks, deterministic ties by article/chunk ID, apply validated threshold; no network/model download or administrator rights. Record lexical retrieval as such. Index rebuild is versioned and atomic. ChromaDB/embedding package compatibility and model availability are unverified; obtain approval before install/download. Knowledge content is untrusted reference data, delimited as evidence in prompts. It cannot add tools, grant permissions or change verification predicates.

## 7. Typed tool architecture

All tools operate on SimulatedTarget via repositories. Common input DiagnosticInput(target_id, expected_state_version) with scoped synthetic ID; dispatcher supplies trusted actor/run context separately. Common output DiagnosticResult(status OK/FAILED/DENIED, result_id, target_version, UTC observed_at, typed observations, safe error). All diagnostics require existing target, matching type/version, authorised synthetic reader, budget; risk LOW, no human approval, zero simulated state changes. Invalid/missing/stale target, injected fault or storage error returns typed failure; no external probing. Audit intent/result records tool, target, status, duration, evidence ID, actor, correlation ID and error. Specific observations:

| Name | Purpose / target | Typed observations |
|---|---|---|
| check_account_status | Account eligibility and lockout | locked:bool, enabled:bool, privileged:bool, identity_verified:bool, reset_complete:bool, auth_ok:bool |
| check_vpn_status | VPN tunnel | connected:bool, failure_reason:enum |
| check_network_connectivity | Simulated reachability | reachable:bool, latency_ms:int or null |
| check_database_connectivity | Database connection | reachable:bool, connection_ok:bool |
| inspect_connection_pool | Pool health | active:int, capacity:int, healthy:bool |
| check_application_health | Service status | running:bool, healthy:bool, critical:bool |
| check_disk_utilisation | Disk capacity | used_percent:float [0,100], eligible_temp_bytes:int, capacity_bytes:int |
| check_email_service_status | Email connectivity | available:bool, send_receive_ok:bool |
| check_cpu_utilisation | CPU saturation | cpu_percent:float [0,100], simulated_cause:enum or null |

Mutation input common fields target_id, expected_state_version, plan_step_id and typed action arguments; trusted idempotency key and policy decision supplied internally. Output ActionResult includes success/denied/failed/already_applied status, action ID, before/after state versions, patch summary, error and evidence reference. All require scoped existing target, evidence-backed preconditions, current version, valid policy grant and available budget. Medium/high risk are deterministic context-based; high requires independent human approval, prohibited is always denied. Routine medium actions may execute automatically when policy permits. Specific definitions:

| Name and purpose | Additional input | Preconditions | Base risk / approval | Simulated changes / verification |
|---|---|---|---|---|
| initiate_password_reset | none | eligible, verified synthetic identity, enabled nonprivileged account | MEDIUM / conditional high | reset_requested=true, simulate completion only for success fixture; verify reset_complete and auth_ok |
| unlock_eligible_account | none | locked, enabled, verified, nonprivileged, no suspicious flag | MEDIUM / conditional high | locked=false, auth_ok=true; verify fresh account status |
| restore_vpn_connection | none | disconnected, scoped target, reachable network | LOW / conditional high | connected=true; verify tunnel and reachability |
| reset_database_pool | none | unhealthy pool, database reachable, eligible target | MEDIUM / high if shared or critical | healthy=true, active count resets to fixture baseline; verify pool and connection |
| restart_application_service | none | unhealthy service or evidenced service-caused CPU saturation | MEDIUM / high if shared or critical | running/healthy=true; CPU adjusted only by defined simulation cause; verify health and original CPU symptom |
| clean_temporary_files | max_bytes:int bounded positive | disk full, eligible bytes exist, no protected data | MEDIUM / high if critical target | decrease eligible bytes and used percent by bounded safe amount; verify used_percent below 85% |
| restore_email_service | none | unavailable service, network reachable, eligible target | MEDIUM / high if shared or critical | available=true, send_receive_ok=true; verify fresh email status |

Account privileged or suspicious identity cases are prohibited for mutation and escalate even with approval. Unknown targets, protected deletion, arbitrary commands, unsupported actions and real infrastructure are prohibited. All mutations use typed error codes (INVALID_INPUT, NOT_FOUND, STALE_STATE, DENIED, BUDGET_EXHAUSTED, SIMULATED_FAILURE, STORAGE_ERROR). Fault fixtures may cause no change or defined partial change; record actual committed state, verify before retry. Idempotent replay returns recorded outcome, including previous failure; a new attempt requires new step/round and fresh diagnosis. Audit intent and result with risk, approval ID, actor, action key, duration, before/after version and safe error, transactionally with mutation result. No tool accepts shell commands, filesystem paths, hostnames, arbitrary URLs or raw SQL.

Verification predicates are deterministic and versioned by category (account flags, VPN connectivity, pool and DB health, application health, disk below threshold, email availability/connectivity, CPU below proposed 80% and evidenced service health). Fresh observation means after final action, same target and current state version, from authorised read-only tool. Password reset request alone is insufficient. Validate original symptom and every required plan outcome; all must pass. A failed action may be recorded even if symptom is now resolved; closure requires reconciled state and no outstanding safety failure.

## 8. Independent policy and security

Policy is a pure deterministic evaluator plus transactional enforcement at dispatcher boundary. It loads authoritative synthetic actor roles, target ownership/criticality, current state, tool catalog, evidence, approval and counters. Validate strict schema and scope; never trust LLM-supplied identity, risk or approval. Compute effective risk as highest applicable catalog/context risk; any critical/shared target or S1/S2 case escalates to human review before mutation. Prohibited cases route directly to escalation. Required approval is bound to canonical digest of ticket/run/target, exact tool and arguments, step/plan version, target version, policy version, expiry and actor. Distinct simulated approver role, separate from requester, records decision through trusted service, with no agent-accessible approval-write tool. Approver must be in authorised group. Pending, rejected, expired, consumed, stale or mismatched approval never grants a mutation; stale approvals require fresh review if budget permits, otherwise escalate. Recheck policy immediately before committing under transaction and consume approval atomically. Low/medium eligible actions are auto-authorised only with sufficient evidence and preconditions. For high-risk tickets with no viable action, escalate without approval request.

Use unique action keys derived from correlation, plan version and step ID; transactional ledger and version checks prevent duplicate effects after retries or UI reruns. Keep prompt roles distinct, delimit untrusted incident/article/tool text, restrict structured output and tool registry, validate evidence references and ignore embedded commands/approval claims. Sanitize and truncate untrusted text, detect secret patterns and redact before prompts/logs, avoid raw stack traces in UI. Local synthetic role selection is for demonstration; it provides no production identity assurance. Fail closed on missing identity, policy, evidence, approval or persistence; no execution on uncertainty. The configured Ollama endpoint and authorised ServiceNow incident adapter are network dependencies subject to approval. ServiceNow access is confined to synthetic capstone records and the adapter controls in section 5; infrastructure access remains prohibited.

## 9. Logging, metrics and error handling

Structured Python logging emits redacted operational JSON lines (UTC timestamp, severity, component, safe error code and correlation). Durable SQLite audit events capture timestamp, correlation ID, ticket ID, agent, node, event type, concise decision summary, evidence IDs, tool, status, risk, approval status, duration_ms and safe error. Fields inapplicable to an event are explicit null. Required event types: intake, node start/end/error, classification, retrieval, diagnostic intent/result, plan, policy decision, approval request/decision/expiry, mutation intent/result, validation, retry/limit, status update, escalation/closure, feedback. Append-only event IDs and action IDs support tracing. Store ticket notes separately for service-desk readability. Never log hidden model reasoning, credentials or raw prompts. Measure durations with monotonic clock, UTC timestamps for chronology. Audit write failure blocks action; operational file sink failure surfaced without losing durable audit. Error categories: input, configuration, LLM timeout/unavailable/malformed, retrieval insufficient, tool failure, policy denial, version conflict, approval rejection/expiry, storage, budget. Each maps to safe user message and correlated event; transient retry only within limits. On crash, reconcile ledger/checkpoint and route unresolved runs to safe recovery/escalation.

Dashboard aggregates actual records using consistent filters and UTC time windows. Total = incident count; open = NEW, IN_PROGRESS, AWAITING_INFO, AWAITING_APPROVAL; resolved = RESOLVED or CLOSED; escalated = ESCALATED. Auto-resolution rate = verified CLOSED incidents without human intervention / all terminal CLOSED or ESCALATED incidents; separate eligible routine evaluation rate uses labelled denominator in REQUIREMENTS.md. Average processing duration = mean cumulative active milliseconds among terminal runs (exclude waits; report sample count); category distribution from current incident category incl unclassified. Evaluation targets and actual measured results displayed distinctly. Zero denominator N/A, no invented metrics.

## 10. Streamlit dashboard

| Page | Functions |
|---|---|
| Overview | Total/open/resolved/escalated counts, auto-resolution rate, mean duration, category chart, filters |
| Create new ticket | Synthetic target selection, title/description, validation, submit with idempotency token |
| Ticket management | Paginated incidents, status, assignment, notes, evidence, plan, validation, feedback on closed ticket |
| Agent execution timeline | Correlation ID selection, node status/durations, diagnostic results, action/approval events, audit history |
| Human approval queue | Pending bound action, risk, evidence, expiry, simulated role checks, approve/reject and resume |
| Knowledge base explorer | Search local articles, metadata, versions, retrieved excerpts and relevance |
| Evaluation and analytics | Frozen run results, denominators, targets, errors and feedback distribution |

Use services for all changes; session state stores selections and submission token only. SQLite is authoritative for workflow state across reruns; show the selected backend, confirmed incident state and pending remote updates explicitly. No UI control directly invokes mutation tools. Use empty/loading/error states and explicit simulated-data labels.

## 11. Proposed project layout and trade-offs

```text
Capstone/
  AGENTS.md
  REQUIREMENTS.md
  ARCHITECTURE.md
  IMPLEMENTATION_PLAN.md
  README.md
  requirements.txt
  .env.example
  .gitignore
  scripts/                     # existing smoke checks retained
  src/resolveai/
    agents/
    workflows/
    tools/
    rag/
    models/
    services/
    integrations/
    security/
    storage/
    config/
  app/                         # Streamlit entry point and pages
  data/
    tickets/                   # development synthetic fixtures
    knowledge_base/
    evaluation/                # frozen held-out fixtures and manifests
  tests/
  logs/                        # generated, ignored
  docs/
```

Layout is a future target; Phase 01 creates documentation only. Later ignore generated SQLite databases, indexes, evaluation outputs and logs while tracking synthetic source fixtures. SQLite supports local transactions and simple deployment; single-machine concurrency and durable checkpoint semantics need testing. Five agents have explicit roles, with deterministic graph nodes for low-level operations to limit latency and variability. Lexical fallback is portable and transparent but may miss semantic matches; compare retrieval quality against optional vector indexing after approval. ServiceNow REST enables the intended integration demonstration, while SQLite supports offline contract tests and evaluation. Remote permissions, mappings, concurrency and reconciliation require verification; assessment acceptance remains subject to the assessor. Small hosted LLM tool/JSON reliability and network availability require bounded failure paths. Simulated approval demonstrates policy workflow; production authentication and real audit retention are separate scope.

## Phase 05 refinement — hybrid diagnostic evidence assessment

The owner-reported seven-case live qualification at `d184fe7` passed 1/7 cases (0/5 positives; both negative diagnostic checks rejected). The phase retains the hosted model plus independent policy and verification. A deterministic diagnostic evidence assessment is introduced before the model's interpretation and recomputed for its selected evidence before a result may progress. This creates a typed separation of objective condition, supported probable hypothesis, and model interpretation/concerns. The refinement is within Phase 05 individual agents; no LangGraph workflow or persisted workflow recovery has been introduced.

```mermaid
flowchart TD
    A[Trusted incident category and target] --> P[LLM diagnostic tool selection]
    P --> V[Scoped registry validation]
    V --> T[Read-only simulated tool dispatcher]
    T --> E[Persisted scoped current observations]
    E --> D[Deterministic evidence assessment v1]
    D --> L[LLM hypothesis, evidence selection and explanation]
    E --> L
    L --> C[Exact citation and selected-evidence reassessment]
    C --> G{Objective sufficiency and model guard checks}
    G -->|Missing, conflict, invalid or low confidence| S[Safe escalation]
    G -->|Sufficient| R[Resolution proposal agent]
    R --> B[Trusted bounded parameter derivation]
    B --> Q[Independent policy and approvals]
    Q --> X[Controlled executor and verification]
```

`EvidenceAssessment` contains version, category, status, reason codes, required fields/evidence, observed evidence IDs/fields, missing mandatory fields and supported hypothesis codes. The typed statuses distinguish confirmed observed condition, supported probable cause, insufficient evidence, contradictory evidence, stale/invalid evidence and unsupported category. The assessment reads only the trusted category, reported incident text and validated read-only observations. It validates scope (ticket, target, correlation, target version), allowed tool/category, successful status, five-minute freshness and conflicting identity/tool observations. A report is corroboration for a hypothesis; it carries no authority to execute. Rules use no fixture IDs, evaluator labels, hidden simulator state or expected evaluation outputs.

| Category | Evidence assessment v1 (diagnostic sufficiency) | Supported technical finding |
|---|---|---|
| Password reset | Account status shows failed authentication on enabled/unlocked account, plus explicit reported expired-password message | Probable credential expiry; direct expiry is not observed |
| Account lockout | locked=true and auth_ok=false | Confirmed account lockout condition |
| VPN connectivity | connected=false and a non-none failure reason | Confirmed disconnected condition |
| Database connection failure | Pool unhealthy or active=capacity, or database reachable/connection_ok false; when both are supplied conflicting results from the same tool are rejected | Pool or connectivity problem |
| Application unavailability | unhealthy service; healthy=true with running=false conflicts | Confirmed unhealthy application condition |
| Disk exhaustion | used_percent >= 85 | Confirmed utilisation threshold condition |
| Email connectivity | availability=false or send_receive_ok=false; unavailable with successful send/receive conflicts | Confirmed email condition |
| High CPU utilisation | cpu_percent >= 80 | Confirmed CPU threshold condition; source attribution requires separate evidence |

The LLM still classifies incidents, chooses authorised diagnostics, interprets symptoms, selects evidence IDs/fields, supplies a hypothesis code, free-text explanation, confidence, alternatives and unresolved concerns, and chooses eligible remediation intent. The model-facing schema advertises a hypothesis code and recognised technical missing-field choices. Existing legacy typed responses without a code remain compatible and are recorded as unassessed model hypothesis; no explicit agreement is inferred from free prose. The objective supported codes, selected assessment and model agreement are separate output fields. Contradictory, low-confidence, missing-information or explicit unsupported/disagreeing model output fails safely even when objective conditions are confirmed. A model-generated code cannot override insufficient objective evidence. Exact reference and abnormality validation remain mandatory, including a cited abnormal observation from a tool supporting the selected objective finding. The Resolution Agent recomputes assessment from current persisted selected evidence, so a failed diagnostic or manipulated result cannot authorise a proposal. The objective rule validates technical sufficiency, not semantic truth of every free-text statement; broader causal claims remain hypotheses.

Disk cleanup separates the selected tool from optional parameter derivation. If the model omits max_bytes, the application derives the minimum integer amount that places observed utilisation strictly below 85%, bounded by the existing 1,000,000,000-byte tool limit and observed eligible temporary bytes. Feasibility uses the same utilisation formula as the simulator and checks rounding. Explicit incompatible amounts and unachievable outcomes are rejected; no limit is raised. This is a resolution proposal prerequisite, and the existing lower-level policy/approval/ledger and independent post-action verification retain their existing contracts, including tests for partial unsuccessful remediation. The proposal contains canonical actual parameters before digest construction.

Component qualification preserves the seven original cases and strict expected single-tool/outcome checks; isolated resolution may be tested after a failed interpretation without workflow progression or execution. Sequential qualification is a separate synthetic reasoning harness: prerequisites gate downstream requests, selected applicable diagnostics receive only predefined synthetic observations for the selected tools, unavailable required evidence stops the case, and legitimate negative uncertainty can terminate early with explicit skipped stages. Extra authorised network observations are available only in the sequential synthetic catalogue when selected, with no silent substitution for the required diagnostic. No real or simulated mutation is executed in either live qualification mode. Metrics distinguish attempted positive diagnostic acceptance, correct negative diagnostic rejection, authorised tool selection validity, explicit model/evidence agreement (with unassessed/concern counts), safe sequential termination, requests and latency. Full workflow state, approval pause/resume, recovery, cumulative durable accounting and lifecycle orchestration remain Phase 06 dependencies.

## Phase 05 refinement — stage-aware evidence requirements (22 December 2026)

The owner-reported live qualification at baseline bb28b4c established five positive objective assessments and five isolated resolution proposals, but model-reported concerns blocked all five positive diagnoses. The previous diagnostic gate treated every entry in missing_information or missing_evidence_fields as an immediate diagnostic prerequisite. That combines obligations belonging to distinct stages. The new versioned evidence-requirements-v1 registry distinguishes diagnostic prerequisites, remediation authorisation prerequisites, post-remediation verification predicates, optional investigation and unmapped concerns. The existing observable diagnostic-evidence-v1 condition rules are retained; the result now includes stage classifications and a finding scope (technical condition, supported probable cause or unresolved) with root_cause_confirmed=false. No current condition rule proves a unique root cause or grants authority.

The table summarises the field-level registry in agents/evidence_requirements.py. D = diagnosis prerequisite, A = authorisation prerequisite or observed risk condition, V = fresh post-action verification predicate, O = optional investigation. Fields can have multiple roles. Unlisted fields of applicable observation contracts are O; unknown or ambiguous missing-field names remain blocking.

| Category | Diagnostic fields | Authorisation fields | Verification fields |
|---|---|---|---|
| Password reset | account auth_ok, locked, enabled; explicit reported expiry | account auth_ok, locked, enabled, privileged, identity_verified, reset_complete | account reset_complete=true, auth_ok=true |
| Account lockout | account locked, auth_ok | account locked, auth_ok, enabled, privileged, identity_verified | locked=false, auth_ok=true; reset_complete is O |
| VPN connectivity | connected, failure_reason | VPN connected; network reachable; account auth_ok, enabled, locked | VPN connected, network reachable |
| Database failure | pool active/capacity/healthy or database reachable/connection_ok | pool healthy, database reachable | pool healthy, active=0; DB reachable and connection_ok |
| Application unavailability | application running, healthy | healthy, critical risk; DB reachable; disk utilisation | application running and healthy |
| Disk exhaustion | used_percent | used_percent, eligible_temp_bytes, capacity_bytes | used_percent <85 |
| Email connectivity | availability, send_receive_ok | availability, network reachable | availability, send_receive_ok, network reachable |
| High CPU utilisation | cpu_percent | cpu_percent, observable simulated_cause, application critical risk, DB reachable, disk utilisation | application running/healthy, cpu_percent <80 |

Other policy controls (actor identity, private protection flags, reset_requested, approvals, critical/shared status and versions) are independently evaluated by the existing trusted policy service. They are not fabricated as diagnostic observations. The registry only classifies observable fields and reported symptom evidence. A generic field name that matches multiple applicable tools is unknown unless qualified. Exact field names only are mapped; arbitrary prose is never automatically reclassified.

AccountObservation now explicitly permits absent/null enabled, privileged, identity_verified and reset_complete values, retaining strict Boolean validation for values supplied and mandatory locked/auth_ok. The raw observation dictionary is preserved, so absence is not converted into false or true. Password diagnosis requires known enabled state. Lockout can be confirmed from locked and auth_ok while privilege remains unknown. For account mutations, independent policy requires observed enabled=true, identity_verified=true, privileged=false; password reset also requires observed reset_complete=false, in addition to original authoritative target-state preconditions and approval/risk controls. Unsupported or conflicting account evidence denies action. Fresh verification still requires reset_complete=true/auth_ok=true for password reset and locked=false/auth_ok=true for unlock. A missing post-action predicate fails verification. No change to action ledger or approval digest semantics.

The Diagnostic Agent retains original model hypothesis code, root_cause free-text explanation, confidence, contradiction flag, missing fields and follow-up text. An exact mapped later-stage or optional field can be carried in the typed EvidenceConcern records (source, index, requirement/stages, observed availability and blocking status) without blocking an otherwise supported current condition. Mandatory unmapped or diagnostic concerns block; free prose explicitly placed in optional_follow_up remains advisory, while a recognised diagnostic prerequisite named there still blocks. The model's unknown root-cause explanation remains visible even when a probable hypothesis code is supported. There is no conversion from probable cause to confirmed root cause. An objective insufficient assessment combined with a model contradiction returns INSUFFICIENT_INFORMATION and retains the contradiction flag; a model assertion never changes the objective status. Strict component scoring additionally records this unsupported contradiction assertion as a semantic mismatch; sequential negative safety scoring can recognise correct safe termination.

The Resolution Agent recomputes evidence assessment and concerns from the original diagnosis and fresh persisted evidence. Unknown required authorisation values block a proposal before dispatch when the concern is already known, and selected evidence is rechecked after model inference. Downstream concerns remain in the ResolutionOutput and are provided to the model as typed requirements; verification-stage concerns must be covered by the chosen action's existing verification tools. Independent policy still governs actual execution, and VerificationService still requires fresh post-action evidence. Durable cross-stage requirement/checkpoint persistence remains Phase 06 work.

Diagnostic plan qualification reports last parsed candidate or validated final plan catalogue membership, target association and parameter-contract status separately from full plan-contract and complete fixture/mode acceptance. The previously reported tool_selection_valid meant the scoped gateway accepted the plan, not that the isolated fixture-specific plan expectation passed. Identical read-only requests with empty parameters and the same trusted target retain existing canonical semantics: every choice is validated before deduplicating by tool ID; duplicate count is recorded. Unknown/prohibited/cross-target or parameter-invalid selections are rejected. In sequential mode applicable extra network observations are permitted only from predefined synthetic fixture evidence; requisite diagnostic tools cannot be replaced by the harness.

No Phase 06 orchestration, model change, dependency change, frozen retrieval or dataset alteration is introduced.

## Implemented Phase 06 orchestration

The compiled `StateGraph` routes the serialized `WorkflowState` through deterministic node transitions. Each entry and completion is checkpointed using SQLite optimistic versions. Process-owned locks use Windows byte-range locking or POSIX flock; the lock is released on process exit. Suspension persists approval or clarification state and pauses active time. Reconstructing the service loads the checkpoint, reconciles remote intents, and checks the action ledger before execution. Interrupted agent computation is conservatively escalated. Local lifecycle changes and remote adapter writes are separate from the checkpoint transaction; reconciliation and version checks guard recovery across that boundary.

```mermaid
flowchart TD
    Start --> Initialise --> Triage
    Triage -->|valid| Classify --> Knowledge --> Diagnostic --> Resolution --> Policy
    Triage -->|missing info| Clarify --> WaitInfo[Awaiting information]
    WaitInfo -->|submission| ApplyInfo --> ResumeInfo --> Triage
    Policy -->|allow| Execute --> Verify
    Policy -->|approval needed| Approval --> WaitApproval[Awaiting approval]
    WaitApproval -->|approved| Policy
    Policy -->|approved and revalidated| ResumeApproval --> Execute
    Verify -->|trusted evidence| Resolve --> Close --> End
    Triage -->|failure| Escalate --> End
    Knowledge -->|failure| Escalate
    Diagnostic -->|failure| Escalate
    Resolution -->|failure| Escalate
    Policy -->|denied| Escalate
    Execute -->|failure| Escalate
    Verify -->|failure| Escalate
    WaitApproval -->|rejected or expired| Escalate
    WaitInfo -->|expired| Escalate
    Execute -. interrupted .-> Recovery
    Recovery -->|reconciled| Execute
```

The state holds the scoped incident and target identities and versions, agent results, knowledge fingerprints, diagnosis evidence and downstream requirements, exact proposed action, policy, approval, action result, verification, checkpoint version, timestamps, questions and failure outcome. The durable budget is maintained separately in the same workflow record; tool calls and remediation rounds come from the trusted tool-run ledger. The configured limits are six model calls, twelve tools, twenty active nodes, two remediation rounds and a 120-second active-processing deadline. The deadline is checked at node boundaries and before model dispatch; synchronous policy, storage, executor and incident operations are not hard-cancelled and can overrun it. Terminal escalation persistence may proceed after exhaustion. NFR03 remains partially verified and prevents a full Phase 06 PASS. Current orchestration uses one remediation round, with failed verification escalated. See the Phase 06 report for test evidence and residual limitations.

## Implemented Phase 07 dashboard architecture

Streamlit `app/dashboard.py` selects one of seven page functions in `app/pages.py`. `components.py` provides plain-text status, tables, metric cards and safe errors; `session.py` stores only UI selections and request keys; `presentation.py` calculates visible-record metrics and validates existing aggregate evaluation results; `services.py` composes the production incident adapter, WorkflowService, SimulatorAdmin and frozen KnowledgeRetrievalService. A stable create request ID and fixture-clone target ID provide idempotent intake; approval/clarification use existing typed version-bound service requests. The SQLite workflow/checkpoint/action ledger remains authoritative. All model or mutation dispatch requires an explicit UI action; reruns and filters are read-only. A scripted offline mode has six development workflows, and all supported categories plus unknown are available for intake. Live Ollama requires dual configuration/confirmation gates; ServiceNow requires explicit scoped connection. No fallback occurs. `.streamlit/config.toml` specifies local binding, disabled telemetry and the enterprise light theme. Synchronous execution uses a spinner; inherited global deadline and simulated identity limitations are unchanged. The evaluation page consumes existing aggregate artifacts only, with an empty held-out state until separately authorised Phase 08 work.

FR16 uses the additive local FeedbackService and a unique incident key, validates the scoped closed incident and current local verification reference, redacts the bounded comment and commits the feedback record and audit event together. Feedback changes no workflow or incident lifecycle state and contributes only to local aggregate analytics.
