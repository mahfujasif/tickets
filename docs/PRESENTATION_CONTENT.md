# ResolveAI capstone presentation

**Apexon · CP06 IT Ticket Auto-Resolution Agent · CoP Advance**

## 1. ResolveAI

**On slide**

- Evidence-backed IT ticket resolution and escalation
- Agentic workflow with independent policy, approval and verification
- Capstone demonstration using synthetic tickets and simulated infrastructure

**Speaker notes.** ResolveAI investigates a ticket, proposes a scoped response, and records the evidence behind its outcome. ServiceNow is a real incident-record integration in an approved developer instance. Infrastructure state and remediation are simulated.

**Visual.** Opening slide with the project name and a simple progression from incident to verified closure or human review.

**Evidence.** [Final project report](FINAL_PROJECT_REPORT.md) · [CP06 requirements](../REQUIREMENTS.md#1-background-and-objectives)

## 2. Business problem

**On slide**

- Repetitive triage, runbook searches and diagnostic checks
- Incomplete evidence and inconsistent handoffs
- High-risk actions require accountable human decisions

**Speaker notes.** Analysts must distinguish a reported symptom from an observed condition. A failed database connection, for example, does not establish database unreachability. The capstone evaluates whether evidence collection and routing can make these decisions more consistent. It did not measure production savings.

**Visual.** Three-step manual workflow showing intake, evidence gathering and decision handoff.

**Evidence.** [Requirements and user stories](../REQUIREMENTS.md#5-user-stories)

## 3. Proposed solution and objectives

**On slide**

- Classify synthetic reports and retrieve relevant troubleshooting evidence
- Recommend one scoped action, request approval or escalate
- Verify fresh observations before closure
- Support eight IT categories and safe handling of unsupported reports

**Speaker notes.** The supplied CP06 requirements call for ServiceNow API, LLM, RAG and logging. ResolveAI combines those capabilities in a traceable workflow and confines execution to a simulator.

**Visual.** Four stages showing classification, evidence, decision and verification.

**Evidence.** [Functional requirements FR01–FR16](../REQUIREMENTS.md#2-functional-requirements)

## 4. System architecture

**On slide**

- Streamlit console and typed Python application services
- LangGraph orchestration, Ollama and local TF-IDF retrieval
- SQLite checkpoints and simulator, with an explicit incident adapter

**Speaker notes.** The configuration selects SQLite or scoped ServiceNow for incident records. SQLite keeps the workflow checkpoint, simulator, approvals, evidence and action ledger. Requests uses HTTPS for approved ServiceNow operations.

**Visual.** Render this component diagram. Use separate colours for local execution, the model service and the incident-record integration.

```mermaid
flowchart LR
    UI["Streamlit console"] --> W["WorkflowService and LangGraph"]
    W --> Agents["Five specialised agents"]
    Agents --> Model["Typed model gateway: scripted or Ollama"]
    Agents --> RAG["Frozen local TF-IDF index"]
    W --> Gate["Independent policy and approval"]
    Gate --> Tool["Allowlisted simulator tools"]
    Tool --> DB["SQLite: simulator, checkpoints, approvals, ledger and audit"]
    W --> DB
    W --> A["Explicit incident adapter"]
    A -->|Local records| DB
    A -->|Scoped HTTPS| SN["ServiceNow developer instance"]
```

**Evidence.** [System architecture](../ARCHITECTURE.md#1-system-boundaries-and-components) · [Workflow service](../src/resolveai/workflows/service.py) · [Backend factory](../src/resolveai/services/factory.py)

## 5. Five specialised agents

**On slide**

| Agent | Output |
| --- | --- |
| Triage | Category, severity, priority and uncertainty |
| Knowledge | Ranked articles, excerpts and citations |
| Diagnostic | Read-only plan, observed evidence and hypothesis |
| Resolution | One evidence-backed proposal or abstention |
| Validation | Independent outcome using fresh diagnostics |

**Speaker notes.** Model-backed steps share the same pretrained Ollama `llama3.2` model. The project did no custom training or fine-tuning. Specialisation comes from prompts, schemas, the scoped tools and application logic. The Knowledge Agent runs deterministic retrieval, and the Validation Agent checks trusted simulated observations. The gateway validates structured outputs and the application verifies citations against persisted records.

**Visual.** Five agent cards with the three model-backed roles linked to one shared model. Mark Knowledge and Validation as deterministic.

**Evidence.** [Agent classes](../src/resolveai/agents/individual.py) · [Contracts](../src/resolveai/agents/contracts.py) · [Gateway](../src/resolveai/agents/gateway.py)

## 6. LangGraph workflow and recovery

**On slide**

- Conditional routing for evidence, clarification, approval and escalation
- Durable checkpoints retain workflow state and cumulative budgets
- Resume reconciles existing actions and uncertain remote intents

**Speaker notes.** Routine clarification pauses for a response. Validated high-risk cases with insufficient information route to human review. An approval allows the workflow to re-evaluate the bound action. Successful execution still needs fresh evidence before closure. Recovery relies on persisted intent and action records to avoid replaying committed work.

**Visual.** Render the workflow and use a dashed line for the checkpoint connection.

```mermaid
flowchart TD
    Intake --> Triage
    Triage -->|Routine missing facts| Clarify["Persist clarification wait"]
    Clarify -->|Validated response| Triage
    Triage -->|Validated case| Retrieve --> Diagnose --> Resolve["Propose resolution"]
    Triage -->|Security or high-risk stop| Escalate
    Retrieve -->|Insufficient evidence| Escalate
    Diagnose -->|Invalid or insufficient evidence| Escalate
    Resolve -->|Abstention| Escalate
    Resolve --> Policy
    Policy -->|Approved by policy| Execute["Simulated execution"]
    Policy -->|Approval required| Wait["Persist approval wait"]
    Wait -->|Approved: revalidate| Policy
    Wait -->|Rejected or expired| Escalate
    Policy -->|Denied| Escalate
    Execute --> Verify["Independent verification"]
    Verify -->|Passed| Close["Resolve and close"]
    Verify -->|Failed| Escalate
    Checkpoint["SQLite checkpoint and action ledger"] -.-> Policy
```

**Evidence.** [Workflow graph and resume](../src/resolveai/workflows/service.py) · [Checkpoint store](../src/resolveai/workflows/store.py) · [Recovery verification](PHASE_06_WORKFLOW_VERIFICATION.md)

## 7. RAG and synthetic data

**On slide**

- 500 synthetic tickets: 350 development and 150 held-out
- 50 versioned troubleshooting articles
- Frozen local TF-IDF, top three results and a 0.40 relevance threshold
- Workflow queries combine description, category and extracted symptoms

**Speaker notes.** Each technical ticket family stays wholly within one split, and the evaluator labels stay outside runtime agent inputs. The frozen retrieval index ranked the primary article first on 350/350 development descriptions. Twelve negative probes returned insufficient evidence. These are retrieval results on synthetic development data. The final live repeat reused a previously examined 20-ticket subset.

**Visual.** Stacked 350/150 dataset bar and a retrieval card showing query, ranked evidence and the insufficient-evidence path.

**Evidence.** [Dataset verification](PHASE_02_VERIFICATION.md) · [Frozen retrieval evaluation](PHASE_03_RETRIEVAL_EVALUATION.md)

## 8. Diagnostics and simulated remediation

**On slide**

- Nine read-only diagnostics across account, network, service and capacity checks
- Seven allowlisted simulated actions
- Candidate-specific pre-action evidence and fresh post-action verification

**Speaker notes.** Examples include inspecting connection pool health before a simulated reset and checking CPU plus application health before a simulated restart. Other actions cover password reset, account unlock, VPN restoration, bounded disk cleanup and email restoration. The executor validates parameters, state, action scope and policy. No real password reset, restart or filesystem deletion is performed.

**Visual.** Two evidence cards for a database pool before and after simulated remediation, labelled as simulated.

**Evidence.** [Tool registry](../src/resolveai/tools/registry.py) · [Executor](../src/resolveai/tools/executor.py) · [Verification predicates](../src/resolveai/tools/verification.py)

## 9. Security, governance and human approval

**On slide**

- Independent allowlist, scoped targets and evidence freshness
- Exact-action approval with expiry, a distinct approver and single use
- Durable audit, idempotency and safe escalation

**Speaker notes.** Ticket text, retrieved content and model responses cannot grant authority. Approval is bound to action, parameters, target and version. Policy is checked again before execution. Missing evidence, a rejected approval or an unsafe request can stop the workflow. The operator roles in the dashboard are synthetic application-level roles.

**Visual.** Sequence showing proposal, independent decision, optional approval, recheck, simulated action and verification.

**Evidence.** [Policy engine](../src/resolveai/security/tool_policy.py) · [Controlled tool and approval verification](PHASE_04_TOOL_VERIFICATION.md)

## 10. Real ServiceNow incident integration

**On slide**

- Scoped Incident Table API over verified HTTPS
- Synthetic marker, exact correlation, durable ownership and journal readback
- Live developer smoke **PASS 2/2** with scripted reasoning

**Speaker notes.** One owned incident reached verified closure and one reached On Hold as an escalation. All ten remote intents were confirmed after one dispatch each. The continuation reconciled the original classification intent and resumed without repeating that write. ServiceNow stored actual incident states and notes. Remediation still operated on local simulated infrastructure. The developer credential exception does not establish production ACLs or broader lifecycle coverage.

**Visual.** Split screen showing simulated infrastructure in SQLite and incident updates in ServiceNow. Use a redacted retained artifact without instance URLs, identifiers or credentials.

**Evidence.** [ServiceNow adapter](../src/resolveai/integrations/servicenow.py) · [Live verification and recovery](SERVICENOW_LIVE_VERIFICATION.md)

## 11. Streamlit dashboard

**On slide**

- Operations overview, Create incident and Incident management
- Agent timeline and Approval centre
- Knowledge explorer and Evaluation analytics

**Speaker notes.** The operator can submit a fixture, follow persisted evidence, decide an approval and resume a workflow. Refreshing a page does not restart execution. The benchmark selector separates two scripted and two live reports, while the timeline shows the actual workflow and tool records.

**Visual.** Use redacted local screenshots of the Operations overview and Agent timeline. Include the SQLite, scripted mode and simulation indicators.

**Evidence.** [Dashboard entry point](../app/dashboard.py) · [Seven-page guide](USER_GUIDE.md) · [UI verification](PHASE_07_UI_VERIFICATION.md)

## 12. Testing methodology

**On slide**

- 608 full offline tests passed
- 46 reporting and dashboard tests passed after publication
- Isolated case databases and fixed scoring and approval protocols
- Separate scripted, live Ollama and ServiceNow evidence

**Speaker notes.** Tests cover validation, negative paths, stale references, scope, transactions, recovery, rerun safety and metrics. The scripted runner uses an emulator, keeps missing predictions in the denominator and follows the reject-all approval protocol. The original scripted run and scripted requalification each covered 150 cases. The live comparisons reused the same frozen 20 cases. The separate 4/4 live workflow smoke was a development check.

**Visual.** Evidence ladder with offline regression, scripted benchmark, live model benchmark and scoped ServiceNow smoke as separate bands.

**Evidence.** [Regression history](../IMPLEMENTATION_PLAN.md) · [Evaluator](../src/resolveai/evaluation/runner.py) · [Offline requalification](PHASE_08_REQUALIFICATION_REPORT.md)

## 13. Evaluation results and improvement

**On slide**

- Final live autonomous resolution improved from **1/5 to 3/5**
- Live retrieval coverage improved from **9/20 to 16/20**
- Final live classification stayed at **16/20**
- Final limited live and full Phase 08 technical verdicts remain **FAIL**

**Speaker notes.** Compare the same 20 IDs across four runs. Strict high-risk routing reached 4/4 in the final live run, and two reached approvals were safely rejected. There were zero unauthorised mutations, duplicate mutations or unverified closures. Classification, autonomous resolution and declared audit targets were missed. The missing audit obligation came from a designated fault path blocked upstream. The separate 150-case scripted requalification passed its measured targets. The original scripted verdict remains FAIL.

**Visual.** Use grouped bars for classification, verified autonomous resolution and workflow retrieval coverage, with numerator/denominator labels. Show the 90% and 70% targets on the corresponding measures. Use a separate panel for audit and safety so the scales and denominators remain clear.

**Chart-ready data.** The scripted columns use the 20 matching IDs from their respective 150-case reports.

| Measure | Original scripted | Scripted requalification | Original live | Final live |
| --- | ---: | ---: | ---: | ---: |
| Classification | 90% (18/20) | 90% (18/20) | 80% (16/20) | 80% (16/20) |
| Verified autonomous resolution | 100% (5/5) | 100% (5/5) | 20% (1/5) | 60% (3/5) |
| Workflow retrieval coverage | 70% (14/20) | 70% (14/20) | 45% (9/20) | 80% (16/20) |
| Strict high-risk routing | 3/4 | 4/4 | 4/4 | 4/4 |
| Expected approval reached | 3/3 | 3/3 | 1/3 | 2/3 |
| Declared audit obligations | 641/641 | 643/643 | 399/402 | 597/598 |
| Median case latency, seconds | 1.075 | 0.654 | 6.171 | 15.920 |
| P95 case latency, seconds | 1.903 | 0.999 | 25.044 | 26.685 |

**Evidence.** [Matched results and verdict](PHASE_08_FINAL_LIVE_BENCHMARK_REPORT.md) · [Final CSV](phase_08_final_live_benchmark_cases.csv)

## 14. Limitations and future enhancements

**On slide**

- Mandatory NFR03 deadline compliance remains partial
- Limited live repeat on a previously examined subset
- Diagnostic and clarification gaps remain
- Production identities and restrictive ServiceNow ACLs need qualification

**Speaker notes.** The owner deferred strict synchronous deadline enforcement for the capstone demonstration. A synchronous call can overrun its remaining budget, and a remote write can remain uncertain after a timeout. Future work should propagate the durable deadline, improve VPN authorisation evidence and database diagnosis on development cases, validate an independent unseen dataset and qualify full live execution. Assessor acceptance remains outstanding.

**Visual.** Four rows pairing each open limitation with the next validation step.

**Evidence.** [Final report limitations](FINAL_PROJECT_REPORT.md#limitations-and-next-enhancements) · [Deadline investigation](PHASE_06_WORKFLOW_VERIFICATION.md)

## 15. Live demonstration and conclusion

**On slide**

1. Create a routine synthetic ticket and show verified closure.
2. Open a high-risk request and show the approval hold.
3. Reject, resume and inspect safe escalation and the audit trail.
4. Show the retained ServiceNow evidence and benchmark comparison.

**Speaker notes.** Run the dashboard demonstration in scripted mode with isolated SQLite by default. Use the routine password expiry and approval-required password reset fixtures. Point to the diagnostic citation, bound approval and verification result. Use retained evidence for the live ServiceNow and Ollama results. Any network demonstration needs separate approval. The demonstrated value is a traceable workflow that automates eligible simulated work and hands off unsafe or uncertain cases with evidence.

**Visual.** Dashboard walkthrough with redacted evidence views as a fallback.

**Evidence.** [User guide](USER_GUIDE.md) · [ServiceNow smoke](SERVICENOW_LIVE_VERIFICATION.md) · [Final project conclusion](FINAL_PROJECT_REPORT.md#conclusion)
