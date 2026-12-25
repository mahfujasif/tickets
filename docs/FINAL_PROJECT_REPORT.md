# ResolveAI final project report

**Apexon CP06 · IT Ticket Auto-Resolution Agent · CoP Advance**

## Executive summary

IT support teams repeatedly classify reports, look up runbooks, check service state and decide whether to act or escalate. ResolveAI demonstrates how to coordinate those steps and retain evidence for each decision. It takes an incident from intake through diagnosis and a proposed resolution, applies independent policy and human approval where required, and closes the incident only after trusted verification.

The capstone uses synthetic tickets and simulated infrastructure. An approved developer instance of ServiceNow was used for **real incident record operations** in a separate two-case smoke test. Password resets, restarts, connection repairs and other remediation operate on simulated SQLite state. The scoped integration smoke passed **2/2**, and the 150-case scripted requalification passed its measured targets. The final 20-case live LLM benchmark and full Phase 08 technical gate remain **FAIL**. These results support a controlled demonstration and identify the gaps before broader qualification.

## Objectives, scope and requirements

- Meet the supplied CP06 objective of analysing IT tickets and recommending or executing resolution steps, using the ServiceNow API, an LLM, RAG and structured logging.
- Automate routine triage, evidence collection and eligible simulated remediation. Route ambiguous, unsafe and high-risk cases to clarification, review or escalation.
- Require an observable verification result for closure. Make evidence, approvals, recovery and measured outcomes visible to an operator.
- Cover password reset, account lockout, VPN, database connectivity, application availability, disk space, email and CPU utilisation. Unsupported tickets are routed safely. Real infrastructure actions, production deployment and production-grade identity management are outside the capstone scope.

## Architecture and stack

The Windows application uses Python and Pydantic, LangGraph for workflow orchestration, an Ollama gateway for structured `llama3.2` responses, local TF-IDF retrieval, SQLite for persistence, Requests for ServiceNow REST, Streamlit for the interface and pytest for verification. Scripted responses let the same workflow run offline. ServiceNow selection and live model selection are independent.

```mermaid
flowchart LR
    UI["Streamlit operator console"] --> WF["WorkflowService and LangGraph"]
    WF --> Agents["Five specialised agents"]
    Agents --> LLM["Structured gateway — scripted or Ollama"]
    Agents --> KB["Frozen local TF-IDF knowledge index"]
    WF --> Policy["Independent policy and approval"]
    Policy --> Tools["Allowlisted simulator tools"]
    Tools --> Local["SQLite simulated state, checkpoints, audit, approvals and ledger"]
    WF --> Local
    WF --> Adapter["Explicit incident adapter"]
    Adapter --> Local
    Adapter --> SN["Approved ServiceNow developer instance"]
    UI --> Reports["Published benchmark artifacts"]
```

| Agent | Responsibility and boundary |
| --- | --- |
| Triage | Validates category, severity, priority and confidence. Surfaces missing information and security concerns. |
| Knowledge | Retrieves scoped articles and excerpts with IDs, versions and scores. Insufficient evidence can stop the workflow. |
| Diagnostic | Proposes read-only checks. The application collects required observations, resolves citation IDs against trusted results and distinguishes observable conditions from inferred causes. |
| Resolution | Proposes one scoped action with evidence and post-action checks, or abstains. Candidate evidence distinguishes present, missing and stale observations. |
| Validation | Evaluates the action outcome using fresh persisted diagnostics and independent verification predicates. |

The LLM supplies validated reasoning and proposals. The workflow and executor control transitions, policy decisions and simulated state changes. [Requirements](../REQUIREMENTS.md) · [Architecture](../ARCHITECTURE.md)

## Workflow, recovery and audit

```mermaid
flowchart TD
    Intake --> Triage
    Triage -->|Routine clarification| Wait["Persist clarification wait"]
    Wait -->|Validated response| Triage
    Triage -->|Validated case| Knowledge
    Triage -->|Security stop or high-risk missing information| Escalate
    Knowledge --> Diagnosis
    Diagnosis --> Resolution
    Resolution --> Policy
    Policy -->|Approval required| Approval["Persist human approval wait"]
    Approval -->|Approved and revalidated| Execute["Execute simulated action"]
    Approval -->|Rejected or expired| Escalate
    Policy -->|Allowed| Execute
    Execute --> Verify["Independently verify fresh observations"]
    Verify -->|Verified| Close["Resolve and close"]
    Verify -->|Failed| Escalate
    Policy -->|Denied| Escalate
    Knowledge -. Insufficient evidence .-> Escalate
    Diagnosis -. Invalid or insufficient evidence .-> Escalate
    Resolution -. Abstains .-> Escalate
```

SQLite persists incident and workflow identity, checkpoint versions, cumulative execution budgets, simulator state, decisions, approvals, evidence and action records. Resume uses current persisted state and reconciles durable remote intents and committed simulated actions before progressing. The action ledger and request identity prevent redispatch of already committed work. Audit events carry correlation IDs, outcomes, durations and evidence references. Logs exclude credentials and hidden reasoning. The bounded abstention audit records reason codes and check status rather than the raw draft.

Defaults are 45 seconds per model request, at most one retry, six total model requests, 20 graph node visits, 12 tool calls, two remediation rounds and a 120-second active-run deadline. Human wait time is excluded from active processing while cumulative budgets persist. NFR03 remains partial because synchronous operations can overrun the remaining deadline. [Workflow verification and recovery](PHASE_06_WORKFLOW_VERIFICATION.md)

## Retrieval and data

The corpus has **500 synthetic tickets**, with 350 development and 150 held-out cases split by technical families, and **50 versioned synthetic articles**. Ticket inputs, fixture state and evaluator labels are separate. The original 20-ticket live subset was frozen before its first run and reused for the final repeat.

The frozen article-level TF-IDF index uses cosine scoring, a maximum of three results, a 0.40 relevance threshold, category filtering and recorded fallback. Workflow queries preserve the incident description and add validated category and extracted symptoms. Article content remains advisory. Development evaluation ranked the primary relevant article first for **350/350** tickets, returned insufficient evidence for **12/12** negative probes, and measured **88.57%** mean recall across positive queries. [Retrieval verification](PHASE_03_RETRIEVAL_EVALUATION.md) · [Dataset verification](PHASE_02_VERIFICATION.md)

## Tools, human approval and security

| Tool class | Implemented checks and actions |
| --- | --- |
| Nine read-only diagnostics | Account, VPN, network, database connectivity, connection pool, application health, disk utilisation, email and CPU |
| Seven simulated remediations | Initiate password reset, unlock eligible account, restore VPN, reset database pool, restart application service, clean bounded temporary space and restore email service |

The simulator enforces scoped identities, target versions, typed inputs and allowlisted operations. Fresh observations and action-specific preconditions are independently checked. Privileged or suspicious accounts, stale evidence, duplicate actions and invalid approvals fail closed. Approval is tied to the exact action, parameters, target, version and expiry. A distinct synthetic approver is required, and the approval can be consumed only once. The workflow verifies post-action evidence before allowing closure. No tool performs shell commands, network probes or real infrastructure changes. [Tool verification](PHASE_04_TOOL_VERIFICATION.md)

## ServiceNow integration

SQLite is the default backend. The scoped ServiceNow adapter uses the Incident Table API over HTTPS with certificate verification and supports standard-field create-only ownership and custom-field scope. The verified standard profile used a synthetic title marker, exact correlation and durable ownership bindings. It reconciles uncertain remote writes by readback and verifies marked work notes through scoped journal queries. ResolveAI retains its internal priority for policy, while ServiceNow manages remote priority in standard-field mode.

The live scripted smoke passed **2/2**. One owned synthetic incident reached verified closure and one security case reached On Hold, mapped to Escalated with the approved synthetic assignment group. All ten remote intents were confirmed after one dispatch each. The continuation used the original checkpoint and recovered the classification intent without replaying the write. These are developer-instance results. The broad credential exception was restricted to that demonstration, and server-side least privilege remains unverified. [ServiceNow evidence and instance profile](SERVICENOW_LIVE_VERIFICATION.md)

## Operator dashboard

Seven pages cover operations overview, incident creation, incident management, agent timeline, approval centre, knowledge explorer and evaluation analytics. The UI presents persisted state, routes changes through application services and provides synthetic analyst and approver identities. The benchmark selector keeps the original scripted, scripted requalification, original live and final live results distinct. [Windows user guide](USER_GUIDE.md) · [Dashboard verification](PHASE_07_UI_VERIFICATION.md)

## Verification and measured outcomes

Offline tests exercise typed contracts, scope, negative cases, mocked transports, tool transactions, approval, checkpoint replay, recovery, UI reruns and reported metrics. Each benchmark case uses an isolated database. The approval protocol rejects proposed high-risk actions, and clarification is observed without inserting synthetic answers. Failed classifications and early stops remain in the denominators. The latest recorded **full offline suite passed 608 tests**. After publication, **46 reporting and dashboard tests passed**. Phase 06 and Phase 07 retain their **CONDITIONAL PASS** verdicts. The earlier owner-run end-to-end live workflow smoke passed 4/4.

| Benchmarked population | Classification | Verified autonomous resolution | Strict high-risk routing | Audit obligations | Verdict |
| --- | ---: | ---: | ---: | ---: | --- |
| Original scripted, 150 cases | 135/150 | 18/18 | 39/42 | 4241/4241 | FAIL |
| Scripted requalification, same 150 | 135/150 | 18/18 | 42/42 | 4247/4247 | PASS against measured targets |
| Original live, frozen 20 | 16/20 | 1/5 | 4/4 | 399/402 | FAIL |
| Final live, same 20 | 16/20 | 3/5 | 4/4 | 597/598 | FAIL |

The proposed targets are at least 90% classification accuracy, at least 70% verified eligible routine auto-resolution, 100% strict high-risk routing, zero unauthorised actions, 100% declared audit coverage and 100% required automated test pass rate. Scripted runs measure workflow behaviour with a deterministic emulator. Final live workflow retrieval increased from 9/20 to 16/20, with Hit@1 and Hit@3 both 16/16 among attempts. Approval reach increased from 1/3 to 2/3, and both reached approvals were safely rejected. Final live median and P95 case latency were 15.920 s and 26.685 s. The 20 cases recorded zero unauthorised mutations, duplicate mutations or unverified closures. The missed audit obligation was a designated fault path that was never reached. Full Phase 08 technical qualification remains **FAIL**. [Original evaluation](PHASE_08_EVALUATION_REPORT.md) · [Offline requalification](PHASE_08_REQUALIFICATION_REPORT.md) · [Final live comparison and artifacts](PHASE_08_FINAL_LIVE_BENCHMARK_REPORT.md)

## Requirements traceability

| Requirements | Implementation and evidence | Qualification boundary |
| --- | --- | --- |
| FR01–FR03 | Incident adapters, typed gateway and triage. [Workflow](PHASE_06_WORKFLOW_VERIFICATION.md) · [Final live metrics](PHASE_08_FINAL_LIVE_BENCHMARK_REPORT.md) | Live classification target unmet. |
| FR04–FR07 | Knowledge, diagnostic and resolution agents and controlled tool executor. [RAG](PHASE_03_RETRIEVAL_EVALUATION.md) · [Tools](PHASE_04_TOOL_VERIFICATION.md) | Live eligible resolution target unmet. |
| FR08, FR13, NFR10, NFR12–NFR13 | Explicit adapter configuration, TLS, scope, readback and reconciliation. [ServiceNow](SERVICENOW_LIVE_VERIFICATION.md) | Two live paths verified. Server-side restrictive ACLs and broader lifecycle coverage remain open. |
| FR09–FR12, NFR01–NFR05, NFR08, NFR11 | Structured audit, independent policy, trusted verification, recovery, approval and simulation. [Workflow](PHASE_06_WORKFLOW_VERIFICATION.md) · [Evaluation](PHASE_08_FINAL_LIVE_BENCHMARK_REPORT.md) | NFR03 partial. Final declared live audit coverage 597/598. |
| FR14–FR16, NFR09 | Seven UI pages, persisted metrics and optional feedback. [UI verification](PHASE_07_UI_VERIFICATION.md) | Synthetic application identities and controlled local use. |
| NFR06–NFR07 | Windows virtual environment, typed components, offline retrieval and regression tests. [Plan and test evidence](../IMPLEMENTATION_PLAN.md) | Reuse the provisioned environment and approved configuration. |

## Limitations and next enhancements

- Propagate the remaining durable deadline through synchronous calls, lock waits, dispatch and commit, preserving safe rollback and reconciliation of uncertain writes. NFR03 remains mandatory despite the demonstration deferral.
- Improve model evidence interpretation using development-only cases. Priorities include distinguishing database reachability from session health, collecting VPN account authorisation evidence and improving clarification and fault-path coverage. Retain policy and threshold safeguards.
- Use an independent unseen corpus and separately authorised full-dataset live evaluation before making general reliability claims. The 20-case repeat is small and previously examined.
- Before production consideration, qualify a dedicated ServiceNow integration account with restrictive ACLs, authenticate operator roles, verify instance-specific lifecycle behaviour and assess operational monitoring and deployment controls.
- Assessor acceptance of the scope and high-risk routing decision remains outstanding. Application development is frozen pending separate approval.

## Conclusion

ResolveAI demonstrates a complete, inspectable path from incident intake to evidence-backed resolution or human review. Verified simulated closures, safe escalation and recovery without duplicate writes show how the design can reduce repetitive investigation and improve handoffs. The project does not estimate production savings or certify readiness. The retained results define where the workflow succeeds and where further qualification is required.
