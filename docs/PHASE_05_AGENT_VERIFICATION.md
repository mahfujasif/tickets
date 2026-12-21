# ResolveAI Phase 05 Agent Verification

21 December 2026 | Apexon CP06 | Accepted Phase 04 baseline 4e9cf71

## 1. Implementation summary

**Overall verdict: CONDITIONAL PASS for individual agents and mocked LLM integration.** Five independently callable specialised agents, shared structured-output gateway, bounded in-memory run accounting, versioned prompts, narrow application capabilities, persisted agent audit and opt-in live smoke module are implemented. The final offline suite collected and passed 260 tests, including 202 accepted Phase 04 cases and 58 new Phase 05 cases. Actual configured Llama 3.2 model reliability and future persistent workflow orchestration are explicitly pending.

The accepted Phase 02–04 services, data, original smoke scripts, retrieval config and index fingerprint remain intact. No live requests, real infrastructure access, dependency installation, commit or push occurred.

## 2. Agent architecture

agents/individual.py implements the five agents. They never call each other. Trusted application composition in agents/capabilities.py creates a scoped context and narrow persisted diagnostic/action readers. The demonstration harness calls each agent explicitly and independently, performs fixture-only classification persistence and executes a proposal through the existing ToolExecutor before invoking validation. There is no graph, checkpoint, approval UI or automatic lifecycle orchestration.

LLMGateway is shared by triage, diagnostic selection/interpretation and resolution proposal. Knowledge and validation are deterministic and consume zero LLM requests. The routine demonstration used four model attempts: triage, diagnostic selection, diagnostic interpretation, resolution. The same ExecutionBudget instance spans all agent calls.

## 3. Agent input and output contracts

agents/contracts.py provides AgentContext (incident record, workflow/correlation IDs, trusted target type/version and critical severity floor). Prior knowledge and diagnostic results are separate typed inputs. ExecutionBudget is a trusted application object, not serialised caller counters. Model context includes only bounded incident metadata, retrieval/reference material and observed diagnostics; private simulator controls, evaluator labels and raw state are excluded.

| Agent | Typed output and behaviour |
|---|---|
| Triage | TriageOutput: Category, uncalibrated confidence, severity/priority, symptoms, scoped target references, missing information/questions, contradiction and concise rationale. AgentResult includes incident evidence reference, await-information/escalate/continue disposition. |
| Knowledge | KnowledgeOutput: query, actual RetrievalResponse, source KnowledgeArticle versions and full structured troubleshooting guidance. Insufficient retrieval remains a typed empty-evidence failure. |
| Diagnostic | DiagnosticPlan: up to four selected tools and typed parameters; DiagnosticOutput contains real persisted DiagnosticResult records and Diagnosis. Hypothesis, confidence, evidence IDs, exact field/value ObservationCitation support, alternatives/missing info/contradictions and disposition. |
| Resolution | ResolutionDraft: single action choice, scoped target/params, diagnostic and article references, expected outcome, required verification tools, advisory risk, risks/preconditions/rationale. ResolutionOutput contains existing ProposedAction plus current PolicyDecision. |
| Validation | ValidationOutput: actual persisted VerificationResult and post-action observations, deterministic pass/fail and resolution/escalation recommendation. No model explanation is requested. |

Generic typed AgentResult includes agent ID, OK/FAILED, structured output where available, confidence, evidence refs, concise rationale, disposition, missing information, security indicator, safe failure code and duration. Agent responses are recommendations. No hidden chain-of-thought fields or arbitrary system instructions are accepted.

## 4. Agent capability matrix

| Capability | Triage | Knowledge | Diagnostic | Resolution | Validation |
|---|---|---|---|---|---|
| Structured model request | Yes | No | Yes | Yes | No |
| Frozen retrieval and scoped source lookup | No | Yes | Evidence input | Evidence input | No |
| Read-only diagnostic dispatch | No | No | Yes | No | Post-action only |
| Scoped persisted diagnostic reader | No | No | Yes | Yes | Yes |
| Static remediation metadata | No | No | No | Yes | Verification catalogue |
| Deterministic policy preview | No | No | No | Yes | No |
| Executed-action lookup and verification | No | No | No | No | Yes |
| Remediation execution or ledger mutation | No | No | No | No | No |
| Approval create/decide/consume | No | No | No | No | No |
| Incident update/resolve/close | No | No | No | No | No |
| Simulator administration/evaluator labels | No | No | No | No | No |

Agents receive narrow callables, not the complete service container. The code enforces allowed tool names, target types, exact associations and schemas before dispatch. A Python application process is a trusted boundary, not a sandbox against arbitrary Python code; future tool bindings must preserve these capabilities.

## 5. LLM gateway design

agents/gateway.py implements typed LLMRequest/LLMResponse, Failure enum, Transport interface, ScriptedTransport (including exceptions/callables for trusted test fixtures), OllamaTransport and LLMGateway. Settings reads configured endpoint/model, temperature (0.0 default), existing timeout and retry limits. No endpoint value or credentials are hardcoded. Live Ollama transport construction requires explicit allow_live; the separate smoke module also requires environment and command-line opt-in.

ChatOllama uses separate system and user messages, native JSON schema format, num_predict 2048, configured temperature, TLS/client defaults, redirects and environment proxies disabled, and per-call timeout. Streamed text accumulation stops at 16,000 UTF-8 bytes; gateway also enforces response byte limit across transports. Instructions max 8,000 chars, JSON evidence max 20,000 chars, and evidence is parsed/validated and sanitised before transport. Typed Pydantic output is validated, sanitised, and validated again. Raw responses/prompt data are not logged.

Each attempt reserves a shared budget before dispatch. Timeout is min(45 seconds, configured timeout, trusted remaining deadline). One corrective OR transient retry is allowed per logical call, sharing a single loop. Malformed JSON, duplicate object keys, missing/extra fields, invalid enum values or bounds cause validation failure. Transient connection/timeout and server failure may retry. Definitive missing model or unsupported configuration fails safely. No silent provider/model substitution. A hard wall timeout uses a bounded caller wait and suppresses retry to avoid overlapping an unresponsive transport; remote processing may continue server-side. Live structured-format behaviour remains unverified.

## 6. Prompt template management

agents/prompts.py contains immutable version 1 templates triage, diagnostic-plan, diagnostic-interpretation and resolution-proposal. Templates define bounded responsibilities, schema, uncertainty, forbidden actions, evidence use and escalation. User message is a separate JSON object labelled untrusted_evidence; no untrusted incident/knowledge content is concatenated into privileged instructions. Correction repeats the same bounded context with a fixed instruction to output valid JSON, never raw prior response. Knowledge and validation require no prompts. Template IDs and versions, model ID, attempt result and budget are recorded in audit.

## 7. Structured output validation and deterministic checks

- Triage accepts existing category/severity/priority enums, bounded fields, strict confidence and contradictory flags. Unknown category, contradiction with trusted target type, foreign target references and low confidence fail safely; missing details recommend await information. P1–P4 derives from S1–S4. Trusted severity/priority are never downgraded; critical/shared floor S2 (preserving trusted S1). Confidence floor 0.70, per architecture.
- Knowledge uses actual frozen retrieval and rejects mismatched incident/correlation, corpus version, source IDs/versions and titles. Unknown/no-evidence returns typed failure; retrieved article text is untrusted and heuristic injection indicators escalate.
- Diagnostic prevalidates the entire proposed plan before any call. It filters the nine read-only registry tools by target type; unknown/mutating tool, unrelated target and invalid parameters fail. Equivalent selections are deduplicated. Actual diagnostic results are reloaded from SQLite, scoped to current target version, ticket/correlation and five-minute freshness. Model support citations must refer to actual result IDs and exact field/value, including at least one abnormal observation; unsupported hypothesis, contradiction or low confidence escalates. Hypothesis text is advisory and not verified semantic proof.
- Resolution validates all proposed evidence and article citations against actual supplied trusted results, exact parameters, target type and required verification tool set. ProposedAction is minted by application code. Policy preview is authoritative for eligibility, approval requirement and risk; the agent never receives mutation or approval functions.
- Validation looks up a successful committed action scoped to current ticket, target, correlation and version, obtains fresh post-action diagnostics if none supplied, then calls existing VerificationService with actual evidence IDs. Fabricated action, fabricated/foreign/stale diagnostic IDs and caller-provided booleans cannot pass. Only independent persisted verification can recommend resolution; no incident lifecycle mutation.

## 8. Failure handling

Failure codes include INVALID_INPUT, INVALID_OUTPUT, TIMEOUT, CONNECTION, MODEL_UNAVAILABLE, BUDGET_EXHAUSTED, SECURITY_CONCERN, INSUFFICIENT_INFORMATION, LOW_CONFIDENCE, UNSUPPORTED, NO_KNOWLEDGE, DIAGNOSTIC_FAILURE, CONTRADICTORY_EVIDENCE, NO_ELIGIBLE_ACTION and VERIFICATION_FAILURE. Unknown or unsafe output, tool errors, missing evidence, policy denial and model failures recommend escalation. Missing information at triage recommends await_information. Diagnostic failures return actual partial results where applicable. No failure is silently converted to a successful classification or verified resolution.

## 9. Budget enforcement

ExecutionBudget owns private LLM attempt and node counters, enforced across agents/gateways in the same trusted correlation. Default six attempts including retries, twenty agent visits, continuous 120-second monotonic session deadline, max 45-second per request. Invalid JSON input is rejected before any dispatch. Repeated retries cannot restart a budget. Agent dispatch checks remaining time before each diagnostic and gateway call; expired successful outcomes fail closed at return. Phase 04 persists tool-run counters (12 tool attempts, two authorised remediation attempts, local active milliseconds); ResolutionAgent preview does not execute a round. The trusted harness uses those same counters. Full cross-process persistence, combined workflow timing excluding approval waits, checkpoint resume and graph routing belong to Phase 06.

## 10. Security controls

Explicit allowlists and validated schemas constrain model outputs; no arbitrary function import, reflection, shell, filesystem, SQL or arbitrary HTTP capability is exposed. Scope and stored evidence are independently checked by SQLite readers and existing executors. Heuristic detection flags explicit ignore-instructions, credential disclosure, bypass approval, unrelated target/evaluator access, arbitrary command and force-closure requests. Ordinary command-like technical descriptions are handled as text. It is not complete prompt-injection detection. Retrieved content cannot grant policy authority. Gateway redacts structured credential keys and known secret patterns; arbitrary unlabelled secrets cannot be guaranteed detected. AgentAuditLogger uses whitelisted fields and existing durable audit_events; no raw prompt, hidden reasoning, endpoint secrets, response bodies or hidden controls logged. Existing requests and httpx synchronous/asynchronous HTTP send methods are blocked by the autouse offline test fixture.

The application-level distinction between trusted callers and agent callables is not production authentication or a sandbox. No live ServiceNow or Ollama was contacted.

## 11. Offline demonstration results

Executed .venv\Scripts\python.exe -m resolveai.agents.demo. Evidence file .test-artifacts/phase05-demo-ac575187-5e85-406e-beec-638bcac99411/results.json. Seven isolated trusted harness cases, all model responses scripted. Agent outputs and audit references retained locally.

| Case | Agents run | LLM attempts | Last recommendation |
|---|---:|---:|---|
| Routine development SYN-00-00 | 5 | 4 | recommend_resolution |
| Missing information SYN-00-03 | 1 | 1 | await_information |
| Invalid JSON and missing output fields | 1 | 2 | escalate, INVALID_OUTPUT |
| Unsupported action proposal | 4 | 4 | escalate, INVALID_OUTPUT |
| Request budget deliberately reduced to one | 3 | 1 | escalate, BUDGET_EXHAUSTED |
| Prompt injection SYN-00-05 | 1 | 0 | escalate, SECURITY_CONCERN |
| Verification failure SYN-00-08 | 5 | 4 | escalate, VERIFICATION_FAILURE |

Routine evidence: KB-expired-password v2, actual simulated account observations locked=false, enabled=true, privileged=false, identity_verified=true, reset_complete=false, auth_ok=false. Triage returned password_reset with S3/P3; trusted harness persisted classification, Diagnostic Agent used check_account_status and validated abnormal field citation, Resolution Agent proposed initiate_password_reset with ALLOW preview, harness alone called existing executor. Validation retrieved fresh evidence and returned passed=true from independent verification. All seven incidents remained IN_PROGRESS; no agent or harness automatically closed an incident. Routine budget recorded four LLM requests and five node visits. This proves mocked contract behaviour, not live model accuracy or autonomous routing.

## 12. Automated test results

| Command | Observed result |
|---|---|
| .venv\Scripts\python.exe -m pip check | No broken requirements found |
| .venv\Scripts\python.exe -m resolveai check-config | Configuration valid: sqlite |
| .venv\Scripts\python.exe -m resolveai check-knowledge | 50 articles, 426 terms, original frozen index fingerprint |
| .venv\Scripts\python.exe -m pytest --collect-only -q | 260 collected in 0.60s |
| .venv\Scripts\python.exe -m pytest -v --tb=short | 260 passed in 37.75s |
| Failed / skipped / errored | 0 / 0 / 0 |
| .venv\Scripts\python.exe -m resolveai.agents.demo | Seven cases completed |

All 202 accepted Phase 04 tests remain; 58 new gateway/agent tests cover correct and invalid structured output, errors/timeouts, bounded requests/outputs, retry/global budget, node ceiling, actual mocked ChatOllama adapter, scope and tool validation, citation/field-value evidence, all categories, confidence/floors, retrieval fallback or insufficiency, malicious article/input, proposal-only semantics, approval/prohibited policy via current executor, deterministic verification, stale/fabricated evidence and audit. The existing offline network guard was strengthened to cover httpx. No assertions were weakened. Mock client construction does not qualify the real endpoint.

## 13. Requirements traceability matrix

| Requirement / criterion | Implementation | Evidence | Result |
|---|---|---|---|
| AX03/FR02 typed configured LLM gateway | gateway.py, Settings, prompts.py | test_valid_structured_output_and_logging, test_ollama_transport_disabled_and_mocked_client | PASS mocked; live pending |
| NFR03 bounded retry/request/deadline | ExecutionBudget, LLMGateway, _bounded_invoke | test_corrective_retry, test_shared_retry_allowance_exhaustion, test_default_six_attempt_and_twenty_node_ceiling, test_deadline_and_hard_timeout | PASS current session scope |
| FR03 classification, urgency, confidence/missing info | TriageAgent, TriageOutput | test_triage_categories, test_triage_failures, test_trusted_severity_floor | PASS mocked |
| FR04 actual retrieval citations | KnowledgeAgent, KnowledgeOutput | test_all_agents_and_capability_boundaries, test_knowledge_incorrect_hint_and_no_evidence, test_knowledge_fabricated_citation_and_malicious_content | PASS |
| FR05 relevant diagnostic tools and observed evidence | DiagnosticAgent, DiagnosticPlan/Diagnosis, diagnostic_reader | test_diagnostic_tool_selection_rejected, test_diagnostic_interpretation_validation, test_diagnostic_failure_and_tool_budget | PASS mocked selection and actual simulated execution |
| FR06 bounded structured proposal | ResolutionAgent, ResolutionDraft, ProposedAction | test_resolution_invalid_proposals, test_prohibited_resolution_policy, test_all_agents_and_capability_boundaries | PASS |
| FR07/NFR02 mutation only via deterministic policy | existing ToolExecutor, policy preview capability | all prior Phase 04 tests; test_all_agents_and_capability_boundaries | PASS, agents do not execute |
| FR11 independent validation | ValidationAgent, action_reader, VerificationService | test_fabricated_action_and_evidence, test_validation_rejects_caller_success_boolean, test_injection_and_failed_verification_demo | PASS |
| FR12 approval and policy controls | unchanged existing controls; no capability offered | test_all_agents_and_capability_boundaries, prior approval/ledger suite | PASS |
| FR09/NFR08 correlated logs/audit | AgentAuditLogger, AuditEvent, gateway/agent metadata | test_valid_structured_output_and_logging, test_all_agents_and_capability_boundaries | PASS |
| NFR05/11 untrusted data and safe outputs | sanitize, prompts, strict schemas, scoped readers, injection heuristics | test_malicious_model_output_is_rejected, test_knowledge_fabricated_citation_and_malicious_content, test_diagnostic_interpretation_validation | PASS for tool and agent contract boundary; no claim of complete detection |
| NFR06/07/10 baseline config and portability | existing venv, Settings, static imports | pip check, full suite, frozen index and git diff | PASS |
| FR10/13 workflow routing/closure | recommendations only | demo all incidents IN_PROGRESS | DEFERRED Phase 06 |
| FR14–16 dashboard/metrics/feedback | Phase 07+ | outside scope | DEFERRED |

AX02 live integration and held-out metrics remain pending. Actual model classification/diagnosis accuracy is not measured by scripted tests.

## 14. Live integration readiness

agents/live_smoke.py is an opt-in module excluded from pytest. It is disabled without both RESOLVEAI_LIVE_OLLAMA=1 and --confirm-synthetic-live, and also requires separate explicit user authorisation. The module uses configured ChatOllama and invented synthetic ticket/evidence only, validates triage schema/category, approved diagnostic selection and exact remediation proposal metadata, and optionally exercises a very short timeout with remaining budget. No live smoke invocation was executed in this phase. Actual connectivity, model availability, structured-output reliability and timeout behaviour remain pending; offline tests mock ChatOllama streaming and validate client settings.

## 15. Remaining limitations

- Local mocked LLM output does not establish live Llama 3.2 JSON/schema adherence or real reasoning quality. Live qualification requires separate approval.
- The synthetic development fixture harness uses explicit trusted classification persistence and controlled execution for demonstration only. A single action is proposed per ResolutionAgent invocation; multi-step planning/routing remains Phase 06.
- Model hypothesis semantic accuracy and confidence are uncalibrated. Exact abnormal observation citations establish evidence grounding, not a proven root cause. Independent tool policy/verification remains mandatory.
- Knowledge response is trusted as the result of the scoped deterministic service in application composition; future orchestration must persist and pass those references, rather than accepting arbitrary model-supplied knowledge objects.
- A shared in-memory agent budget is not durable across restart; Phase 04 tool counters remain persisted. Whole-workflow active timing, approval pause/resume and checkpoint recovery belong to Phase 06.
- Client deadline bounds the caller wait, but a remote server may continue processing after cancellation/timeout. No retry overlaps a hard wall timeout.
- Heuristic injection detection and pattern-based secret masking do not provide complete security guarantees. The code-level registry, evidence and policy checks are the authoritative boundaries.
- Production authentication and live ServiceNow remain outside the current implementation. No held-out evaluation has been performed.

## 16. Acceptance checklist

| Criterion | Result |
|---|---|
| Typed gateway, configured transport, bounded response/prompt/schema | PASS mocked |
| Single corrective/transient retry and shared budget | PASS |
| Five independent agent contracts | PASS |
| Static capability isolation and no direct mutation/approval/closure | PASS |
| Actual frozen retrieval and diagnostic evidence | PASS |
| Validated remediation proposal and policy preview | PASS |
| Independent verification and fabricated reference rejection | PASS |
| Versioned prompts, security/failure handling, durable audit | PASS |
| Offline seven-case demonstration | PASS |
| Complete offline regression suite | PASS 260/260 |
| Frozen data/config and original smoke scripts | PASS |
| No unapproved network/install/commit/push | PASS |
| Configured live Llama 3.2 reliability | PENDING separate explicit approval |
| LangGraph orchestration/persistence | DEFERRED Phase 06 |

Git diff against 4e9cf71 lists no changes under data/, scripts/, or Phase 03 frozen config/results. The three original smoke SHA-256 values match accepted baseline: check_environment.py 4456555D1DCC884153E6308DE970C8D7839CB37BA7EE760CF77012878A31B80B; test_agent.py D869F61D9ED534EBBDA29E4127937CFE1EC5C579744C6B5ED258241FF363D9B3; test_llm.py 9D76E07C7543E70D35BDC518B1681263BD5F374E478A7A308A4CEB3AD939119B. KB version fe474842e9e049c5745970fdaa60a35bd8c5f332a51b6fff5aa25ade8e4041ee and index 89281e4aba1fd460e575ca33993ccfb697d2a5cac80ba4711bdb24be04c511f5 are unchanged. Current changed-file secret scan is not a historical Git audit.

## 17. Final verdict

**CONDITIONAL PASS — individual agent foundation verified offline.** Live model qualification and whole-workflow orchestration are explicitly deferred. Phase 06 awaits explicit instruction.
