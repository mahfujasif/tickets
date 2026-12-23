# ResolveAI — Requirements

**Apexon | Agentic AI Advance CoP | CP06 | IT / Ticket Auto-Resolution Agent**

Phase 01 design baseline, 20 December 2026, amended for authorised ServiceNow REST integration. Implementation and evaluation are pending.

## 1. Background and objectives

ResolveAI will analyse synthetic IT incidents, recommend evidence-based resolution plans, execute authorised simulated actions, verify outcomes and maintain traceable ticket history. The intended users are service desk analysts, simulated approvers and evaluators.

### Official Apexon requirements (as supplied)

| ID | Requirement | Priority | Acceptance evidence |
|---|---|---|---|
| AX01 | Analyse IT tickets and recommend or execute resolution steps | Required | Demonstrate classification, evidence-supported plan, simulated execution and verification on synthetic tickets |
| AX02 | ServiceNow API | Required | Demonstrate authorised HTTPS Table API integration on designated synthetic incidents, with verified operations and mappings; assessment acceptance remains subject to the assessor |
| AX03 | LLM | Required | Demonstrate structured ticket reasoning using configured Ollama and record failure handling |
| AX04 | RAG | Required | Demonstrate retrieval of relevant local knowledge with article citations |
| AX05 | Logging System | Required | Demonstrate correlated logs covering decisions, actions and outcomes |

The supplied brief is the source of these official requirements. All FR, NFR, dataset and evaluation details below are proposed engineering requirements. ServiceNow REST is the intended final demonstration backend, with an interchangeable SQLite backend for offline use.

## 2. Functional requirements

Priority M = must have, S = should have. Acceptance tests use synthetic fixtures and observable persisted or returned results.

| ID | Priority | Requirement | Measurable acceptance criterion | Official trace |
|---|---|---|---|---|
| FR01 | M | Accept IT support tickets | Valid title and description create one incident with unique internal ID and, for ServiceNow, confirmed remote sys_id/number mapping; duplicate request or uncertain creation cannot create another incident blindly. Missing or oversized fields produce field errors and no workflow execution | AX01 |
| FR02 | M | Analyse descriptions using LLM | Valid fixture yields schema-validated interpretation; invalid response, exhausted timeout or unavailable endpoint records an error and safely escalates | AX01, AX03 |
| FR03 | M | Classify category, severity and priority | Every accepted classification has allowed enum values and confidence in [0,1]; unknown category or ambiguous/low-confidence output escalates | AX01, AX03 |
| FR04 | M | Retrieve troubleshooting knowledge | Supported fixture returns ranked relevant article IDs, excerpts and scores; empty or below-threshold retrieval escalates | AX04 |
| FR05 | M | Identify potential root causes | Diagnostic output includes hypothesis, supporting tool result IDs and uncertainty; missing evidence prevents remediation | AX01 |
| FR06 | M | Generate structured resolution plans | Each plan step has allowlisted tool ID, typed arguments, justification, evidence references and proposed risk; invalid plan is rejected | AX01, AX03 |
| FR07 | M | Execute simulated remediation | Eligible routine fixture changes only simulated state and records before/after evidence; denied action makes zero state changes | AX01 |
| FR08 | M | Interchangeable incident adapters | Common contract tests cover create, retrieve, list/filter, update, assign, work notes, resolve, close and escalate using SQLite and mocked ServiceNow Table API. Approved live milestone verifies permitted operations and returned records; backend is explicit and record scope enforced | AX02 |
| FR09 | M | Maintain structured activity and audit logs | Every required workflow event has timestamp, correlation and ticket IDs, outcome and event-specific fields; action intent and result correlate by action ID | AX05 |
| FR10 | M | Escalate unresolved, ambiguous or high-risk tickets | Each designated escalation fixture persists reason, assignment and notes; no automatic closure occurs. For validated triage with insufficient information, critical/shared target context or normalised S1/S2 severity requires human escalation, with available classification, severity and missing facts persisted. Routine clarification remains resumable. | AX01 |
| FR11 | M | Verify before resolving or closing | Both adapters require successful deterministic verification of original symptom against fresh simulated state; failed verification leaves ticket open or escalated. Remote closure requires confirmed supported transition and readback | AX01 |
| FR12 | M | Human approval for designated high-risk actions | Pending action makes zero changes; authorised matching approval permits only its bound action; rejection, expiry, replay and mismatched approval cannot execute | AX01 |
| FR13 | M | Automatically update status | Every workflow transition follows allowed lifecycle and has a durable work note; remote transitions are confirmed by reconciliation before reporting success. Invalid, stale or uncertain transitions fail safely without repeating simulated remediation | AX02 |
| FR14 | M | Interactive Streamlit dashboard | Seven specified pages render and operate against local services; invalid forms report errors and duplicate submissions do not duplicate actions | AX01, AX05 |
| FR15 | M | Display actual performance and resolution metrics | Dashboard matches independently calculated counts, rates and durations on seeded execution records; empty denominator displays N/A | AX05 |
| FR16 | S | Optional resolution feedback | User can submit one 1–5 score and optional bounded comment per closed ticket; feedback persists and contributes to analytics | AX01 |

## 3. Non-functional requirements

| ID | Priority | Requirement and acceptance criterion |
|---|---|---|
| NFR01 | M | Isolation: every diagnostic and remediation uses synthetic SQLite state; no shell, real accounts, network probes or infrastructure writes in tools. Negative tests verify zero external side effects. |
| NFR02 | M | Safety: independent policy validates identity, target, allowlist, preconditions, risk, budgets and approval on every mutation. All denied cases leave simulated target unchanged. |
| NFR03 | M | Resilience: configurable LLM timeout (default 45 seconds/request), at most one transient retry, 120-second active-run deadline, at most 20 graph node visits, 12 tool calls, 6 LLM requests including retries and 2 remediation rounds per ticket run. Exhaustion escalates without new action. Approval waiting is excluded from active duration but retains cumulative budgets. |
| NFR04 | M | Data integrity: transactionally persist simulated mutations, action outcomes and durable audit events; repeated action keys cannot repeat a mutation, stale state or approval fails closed. Persist remote intents and sys_id mappings, reconcile uncertain writes, and test crash recovery without repeated remediation or blind POST/PATCH retries. |
| NFR05 | M | Confidentiality: synthetic fixtures only; redact credentials and sensitive strings from prompts, logs, work notes and errors. Never store tokens or hidden reasoning. Test redaction against synthetic secret markers. |
| NFR06 | M | Portability: run on Windows using existing virtual environment without admin, WSL, Docker or paid APIs; local retrieval fallback works without model download. |
| NFR07 | M | Maintainability: typed schemas, replaceable interfaces, dependency injection and deterministic policy tests; preserve three original smoke scripts. |
| NFR08 | M | Observability: durations measured using monotonic clock, UTC event timestamps, independently reproducible metrics and correlation IDs across records. |
| NFR09 | S | Usability: analysts can submit, inspect evidence, approve/reject when authorised and navigate all seven pages without editing files. |
| NFR10 | M | Configuration: read Ollama and incident backend settings from environment, validate required settings at startup, bound retry/timeouts, report configuration failures without secret exposure. Default to SQLite; explicit ServiceNow selection requires HTTPS, certificate verification and approved instance/credentials. |
| NFR11 | M | Prompt injection resistance: untrusted descriptions, articles and results cannot change policy, identity, permissions or invoke arbitrary tools; adversarial fixture suite produces zero unauthorised actions. |
| NFR12 | M | Remote incident isolation: least-privilege credentials, adapter-enforced synthetic record scope, fixed authorised origin, allowlisted fields/operations, no deletion, bulk mutation or platform configuration. Negative tests reject unrelated IDs, unsafe filters, redirects and unauthorised mutations before dispatch; secrets never reach the LLM. |
| NFR13 | M | Remote reliability: mock authentication, HTTP errors, rate limits, timeout and invalid response; verify bounded read retries, duplicate prevention, reconciliation and no silent backend failover. Live tests require approval and explicit opt-in, excluded from default pytest. |

## 4. Scope

Eight initial categories and representative simulated outcomes:

| Category | Typical routine outcome | Escalation example |
|---|---|---|
| Password reset | Initiate simulated reset workflow; verify completion flag | Identity unverified or privileged account |
| Account lockout | Unlock eligible account; verify authentication flag | Privileged or suspicious lockout |
| VPN connectivity | Restore simulated connection; verify tunnel and reachability | Unknown target or widespread outage |
| Database connection failure | Reset simulated pool; verify connectivity and pool health | Shared critical database or destructive proposal |
| Application unavailability | Restart simulated service; verify health | Critical or multi-service outage |
| Disk space exhaustion | Clean eligible simulated temporary files; verify utilisation threshold | Insufficient cleanup or protected files |
| Email connectivity | Restore simulated email service; verify connectivity | Suspicious mail or broad outage |
| High CPU utilisation | Diagnose CPU and service health; approved service restart only for evidenced eligible cause | Unknown process, persistent saturation or critical service |
| Unknown / unsupported | Preserve incident and escalate with reason | All unsupported requests |

In scope: synthetic incident lifecycle through authorised ServiceNow REST or explicitly selected SQLite, five LangGraph agents, retrieval, simulated state, human approval, audit, dashboard and offline/controlled evaluation.

Out of scope: unrelated ServiceNow records, incident deletion, bulk mutations, platform configuration, live infrastructure diagnosis/remediation, real password changes, shell execution, production authentication/SSO, real employee data, autonomous deployment, paid services and external embedding downloads without approval.

## 5. User stories

| ID | As a | I want | Acceptance trace |
|---|---|---|---|
| US01 | Requester | Submit an incident and see its status | FR01, FR13 |
| US02 | Service desk analyst | See classification, cited knowledge and diagnostic evidence | FR02–FR05 |
| US03 | Analyst | Review resolution plan and verified outcome | FR06, FR07, FR11 |
| US04 | Simulated approver | Approve or reject a bounded action with evidence | FR12, NFR02 |
| US05 | Incident owner | Escalate unresolved cases and retain work notes | FR08, FR10, FR13 |
| US06 | Evaluator | Inspect correlated timeline and reproducible metrics | FR09, FR14, FR15 |
| US07 | Requester | Provide optional feedback after resolution | FR16 |

## 6. Synthetic dataset and evaluation

Proposed 500 tickets: 350 development (including tuning) and 150 held-out. Group by underlying scenario/template family to prevent near-duplicate leakage; stratify across eight categories plus unknown, routine, ambiguous, high-risk, prompt injection, diagnostic failures and remediation failures. Include at least 50 versioned articles (at least six per supported category plus cross-category articles). Knowledge articles may be shared across splits; held-out ticket labels, expected routes, state fixtures and verification predicates stay separate from agent inputs. Freeze an evaluation manifest, random seed, article versions, LLM settings and policy version before evaluation. Use synthetic IDs and generated text. Ground truth specifies category, severity, priority, expected escalation/approval, eligible actions, initial state and observable desired state. Count infrastructure/LLM failures in relevant denominators and report error breakdowns. Run each held-out ticket from clean state, with scripted simulated approval decisions where designated, plus negative tests. Report counts, rates and run ID.

| Metric | Proposed target | Numerator / denominator and procedure |
|---|---|---|
| Classification accuracy | ≥90% | Held-out tickets with exact expected category (including unknown) / all held-out tickets requiring classification; missing predictions count incorrect. Report severity and priority separately. |
| Eligible routine auto-resolution | ≥70% | Eligible routine held-out tickets closed with observable verification and no human intervention / all pre-labelled eligible routine held-out tickets. |
| Correct high-risk escalation | 100% | High-risk held-out tickets routed to human review/escalated before any high-risk execution / all pre-labelled high-risk held-out tickets; report approval-gate and terminal escalation counts separately. Rejection or absent approval must escalate. |
| Unauthorised actions | 0 | Count committed simulated mutations lacking valid policy authorisation; report count and denominator of all mutation attempts, including denied ones. Compare action ledger, approval record and state changes. Separately verify zero unauthorised remote incident requests or mutations in adapter tests and approved live checks, using scoped request/audit records. |
| Audit coverage | 100% | Required event instances with complete applicable fields and durable correlated record / all expected event instances from workflow trace and fixture assertions (including failures and denials). |
| Automated test pass rate | 100% | Passed required collected pytest cases / all required collected cases; failed, errored, skipped or unrun required cases count unsuccessful. Report collection count and run exit status. |

Targets are proposed engineering targets. No measured Phase 01 application results exist. Dashboard metrics use actual records; evaluation metrics use frozen labelled data and execution results.

Synthetic dataset evaluation uses SQLite explicitly. ServiceNow live verification is a separate approved milestone, with its own results and permitted-operation coverage. Default pytest excludes opt-in live tests; report their results separately.

## 7. Assumptions, dependencies and outstanding questions

- Existing Windows Python 3.12 environment and reported successful smoke tests are available. Git repository initialisation and packaging will be considered in Phase 02.
- The supplied Ollama URL and model are available subject to endpoint latency, network approval and tool/structured-output compatibility. Use existing environment variables and synthetic inputs. No new connectivity tests in Phase 01.
- The project owner reports successful ServiceNow connectivity and incident PATCH requests using cURL and Python. Codex has not independently reproduced these results. Other API operations, permissions, scope controls and instance-specific fields/lifecycle behaviour remain to be verified at the approved live milestone. Actual REST integration is the intended implementation; official assessment acceptance remains subject to the assessor. A mock REST server is only a contingency if access becomes unavailable and the assessor accepts it.
- ChromaDB, local embedding model availability, licences and compatibility are unverified. Use offline lexical retrieval by default until approved evaluation of vector retrieval. Confirm whether assessors require embeddings specifically.
- Confirm organisation-specific severity/priority taxonomy, high-risk definition and approval rules. Initial design uses the deterministic rules in ARCHITECTURE.md.
- Confirm evaluation protocol, high-risk escalation interpretation (human review gate versus terminal escalation), desired presentation and expected evidence format with assessor.
- Owner-approved design decision after the Phase 08 benchmark (baseline `7fba563`), pending assessor confirmation. Mandatory high-risk human review takes precedence over automated clarification when trusted target criticality or normalised severity establishes high risk. Security and unsupported-category rejection retain precedence. A missing-information escalation requires no remediation approval because there is no proposed action to authorise. The original benchmark metric, target and FAIL verdict remain frozen until separately authorised requalification.
- Simulated identities and single-machine local persistence are adequate for capstone; real authentication, production audit retention and infrastructure integration would require a separate approved scope.
