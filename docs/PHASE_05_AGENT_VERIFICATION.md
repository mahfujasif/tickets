√Ø¬ª¬ø# ResolveAI Phase 05 Agent Verification

21 December 2026 | Apexon CP06 | Accepted Phase 04 baseline 4e9cf71

## 1. Implementation summary

**Overall verdict: CONDITIONAL PASS for individual agents and mocked LLM integration.** Five independently callable specialised agents, shared structured-output gateway, bounded in-memory run accounting, versioned prompts, narrow application capabilities, persisted agent audit and opt-in live smoke module are implemented. The final offline suite collected and passed 260 tests, including 202 accepted Phase 04 cases and 58 new Phase 05 cases. Actual configured Llama 3.2 model reliability and future persistent workflow orchestration are explicitly pending.

The accepted Phase 02√¢‚Ç¨‚Äú04 services, data, original smoke scripts, retrieval config and index fingerprint remain intact. No live requests, real infrastructure access, dependency installation, commit or push occurred.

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

- Triage accepts existing category/severity/priority enums, bounded fields, strict confidence and contradictory flags. Unknown category, contradiction with trusted target type, foreign target references and low confidence fail safely; missing details recommend await information. P1√¢‚Ç¨‚ÄúP4 derives from S1√¢‚Ç¨‚ÄúS4. Trusted severity/priority are never downgraded; critical/shared floor S2 (preserving trusted S1). Confidence floor 0.70, per architecture.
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
| FR14√¢‚Ç¨‚Äú16 dashboard/metrics/feedback | Phase 07+ | outside scope | DEFERRED |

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

**CONDITIONAL PASS √¢‚Ç¨‚Äù individual agent foundation verified offline.** Live model qualification and whole-workflow orchestration are explicitly deferred. Phase 06 awaits explicit instruction.

## 18. Prompt 06.1 recovery and corrective verification (21 December 2026)

The workspace recovery check had already identified the accepted interrupted-session state at commit `9022dc4`. The remaining work was diagnostic abnormality validation, expanded live smoke coverage and final quality-gate evidence. Existing work and the original 260 tests were preserved.

### Diagnostic observation review

| Tool | Abnormal observable evidence | Context or normal evidence |
|---|---|---|
| check_account_status | locked true; enabled, identity_verified or auth_ok false | privileged and reset_complete alone |
| check_vpn_status | connected false; supported failure_reason when disconnected | none or reason without disconnection |
| check_network_connectivity | reachable false | latency_ms has no approved abnormal threshold |
| check_database_connectivity | reachable or connection_ok false | successful connectivity |
| inspect_connection_pool | healthy false; active equals positive capacity | capacity alone or active below capacity |
| check_application_health | running or healthy false | critical flag alone |
| check_disk_utilisation | used_percent at least 85 | eligible_temp_bytes/capacity_bytes alone |
| check_email_service_status | available or send_receive_ok false | true values |
| check_cpu_utilisation | cpu_percent at least 80 | simulated_cause alone |

Confirmed defect: previously a citation to `active` equal to capacity could be rejected even when the persisted observation was valid. The new predicate uses the sibling capacity from the same trusted observation, with no invented intermediate utilisation threshold. VPN reason citations now require actual disconnection. Exact citation ID, field, value and type validation remains mandatory. `diagnosis_error()` is shared by the diagnostic agent, resolution input revalidation and smoke checks. `test_diagnostic_abnormality_contracts` and `test_persisted_saturated_pool_citation` cover positive and negative contracts and a real persisted development fixture.

### Gateway, provenance and capability review

- Six LLM attempts, 20 node visits and 120 seconds remain unchanged. Routine triage, plan, interpretation and resolution use four model calls, leaving two attempts for additional reasoning or retries. A full second three-call diagnostic/resolution round cannot fit in that remainder. Exhaustion returns a typed error and must route safely in Phase 06.
- A hard wall timeout now seals the run against further LLM requests, including later calls through another gateway sharing the budget. The background transport or server may still finish independently, and cancellation is not guaranteed. No repeat call is authorised after this state.
- The shared budget binds the first trusted ticket/workflow/correlation tuple and rejects subsequent mismatches before dispatch. The persisted tool run binds correlation to ticket. Trusted application composition remains required; the binding is process-local.
- Knowledge issuance records a hash of the validated retrieval and full article content in the run budget. Diagnostic and resolution consumers reject modified/unissued knowledge. Resolution also revalidates diagnosis citations against freshly read persisted evidence. This is local application provenance, not a durable checkpoint or a cryptographic defence against arbitrary in-process code.
- Existing capability isolation, target association, five-minute diagnostic freshness, current target version and persisted action/verification checks remain intact. Agent results cannot authorise direct mutation or closure. Model reasoning and confidence still require independent policy and verification.
- Regression references: `test_run_identity_binding`, `test_hard_timeout_stops_subsequent_requests`, `test_modified_knowledge_rejected_before_model_dispatch`, `test_modified_diagnosis_rejected_before_resolution_dispatch`.

### Live smoke readiness

`agents/live_smoke.py` now constructs the same untrusted-evidence envelope and representative typed source article, evidence and observation contracts used by agents. Four model checks validate triage, diagnostic plan, exact diagnostic interpretation citations and remediation metadata/parameters/verification tools. A separate invalid-input safety check must fail with zero requests. The optional short timeout must return TIMEOUT with one attempt or the overall exit code is nonzero. Each check reports status, attempts, duration and typed error without raw content. `tests/test_live_smoke.py` contains eight mocked checks, including disabled controls, positive/negative timeout and invalid citation. No live execution occurred.

Only following separate explicit approval, run in PowerShell:

```powershell
$env:RESOLVEAI_LIVE_OLLAMA = "1"
.venv\Scripts\python.exe -m resolveai.agents.live_smoke --confirm-synthetic-live --timeout-probe
```

### Phase 06 dependencies and limitations

Persist cumulative request/node/tool counters, trusted workflow identity and evidence provenance across checkpoints; reconcile the active deadline and approval pauses; prevent duplicate resume and action replay; implement controlled budget exhaustion routing. The current in-memory provenance and timeout seal do not survive process restart. Model qualification, actual model reliability, and live ServiceNow verification remain pending separately approved work. No held-out performance was measured. Phase 06 implementation has not begun.

### Final execution evidence and acceptance

| Command (existing .venv Python) | Actual result |
|---|---|
| `-m pip check` | No broken requirements found |
| `-m resolveai check-config` | Configuration valid: sqlite |
| `-m resolveai check-knowledge` | 50 articles; 426 vocabulary terms; frozen KB and index fingerprints match section 16 |
| `-m pytest tests/test_agents.py -q --tb=short` | 62 passed in 18.55 s after all agent corrections |
| `-m pytest tests/test_llm_gateway.py tests/test_live_smoke.py -q --tb=short` | 29 passed in 12.22 s |
| `-m pytest tests/test_live_smoke.py -q --tb=short` | 8 passed in 0.85 s with final typed synthetic smoke payloads |
| `-m pytest --collect-only -q` | 293 collected in 0.55 s |
| `-m pytest -v --tb=short` | 293 passed in 48.70 s; zero failures, skips or errors |
| `-m resolveai.agents.demo` | Seven scripted cases completed; evidence in `.test-artifacts/phase05-demo-d0531dcc-bc85-4b11-84c7-a767a68a8554/results.json` |

| Demonstration case | Final disposition | Model calls |
|---|---|---:|
| Routine | recommend_resolution | 4 |
| Missing information | await_information | 1 |
| Invalid output | escalate INVALID_OUTPUT | 2 |
| Unsupported action | escalate INVALID_OUTPUT | 4 |
| Budget exhaustion | escalate BUDGET_EXHAUSTED | 1 |
| Prompt injection | escalate SECURITY_CONCERN | 0 |
| Failed verification | escalate VERIFICATION_FAILURE | 4 |

All original 260 tests remain, with 33 additional regressions. Git diff against `9022dc4` shows no changes to accepted data, original smoke scripts or frozen retrieval config/results. The three original smoke script hashes match section 16. No tracked `.env` or `.venv` entries were found. Changed agent/test files were reviewed for secrets and confidential endpoints; no such additions were identified. This is a current-change review and does not establish historical Git hygiene. No external requests, live Ollama or ServiceNow requests, dependency installations, commits or pushes occurred. No held-out labels were used to modify agent logic.

| Corrective acceptance criterion | Result |
|---|---|
| Nine diagnostic contracts reviewed, saturation case verified | PASS |
| Exact citations and normal-observation rejection | PASS |
| Shared attempt limits, timeout seal, identity and local provenance | PASS offline |
| Four structured smoke checks and expected safe failure | PASS mocked |
| Opt-in controls and timeout-dependent exit | PASS mocked |
| Complete offline regression and demonstration | PASS 293/293 and seven cases |
| Data, retrieval fingerprint and original scripts preserved | PASS |
| Configured live model reliability | PENDING explicit approval |
| Durable accounting, checkpoint and evidence binding | DEFERRED Phase 06 |

**Updated overall verdict: CONDITIONAL PASS.** Individual-agent foundation and corrective requirements are verified offline. Live model qualification remains outstanding and must be independently approved. This section supersedes the historical execution counts in sections 10√¢‚Ç¨‚Äú17. Phase 06 remains pending explicit authorisation.

## 19. Prompt 06.2 √¢‚Ç¨‚Äù Live structured output diagnosis (21 December 2026)

Accepted offline baseline `fe5ccb4` had 293 passing tests. The project owner subsequently reported four live model checks failing with `invalid_output`, each after one attempt. Triage took 7544 ms and diagnostic planning 7327 ms. The invalid-input control passed with zero attempts. These are owner-reported observations, not independently reproduced measurements. The live qualification gate is open. No further live requests were made during Prompt 06.2.

### Source findings

- `OllamaTransport.invoke` sends a Pydantic JSON Schema dictionary as `ChatOllama(format=schema)` and joins string chunks from `model.stream`. Non-string chunks or more than 16000 bytes raise retryable INVALID_OUTPUT. HTTP rejection is classified MODEL_UNAVAILABLE, network failure CONNECTION and deadline/transport timeout TIMEOUT. Empty output reaches JSON parsing; there is no evidence yet that chunk assembly was incorrect.
- `LLMGateway.generate` parses JSON with duplicate-key rejection, validates the supplied Pydantic schema, sanitises the result and validates it again. JSON syntax, missing fields, incorrect types, enum violations, extra keys and post-sanitisation schema failure map to retryable INVALID_OUTPUT. Validation rules are unchanged.
- `live_smoke.run_checks` independently checks schema-valid output for expected category/confidence, diagnostic tool and target, exact observation citations, remediation parameters and evidence/verification references. These semantic rejections can also yield INVALID_OUTPUT, but do not enter the gateway retry loop. Therefore a smoke FAIL alone does not establish malformed JSON or Pydantic rejection.
- The effective local configuration inspected offline is model llama3.2, timeout 45 seconds, retry count 1, six requests and 120-second deadline. The historic live invocation configuration is unknown. With retries enabled and sufficient budget, malformed JSON/schema output takes a corrective retry. Four one-attempt INVALID_OUTPUT results are consistent with semantic rejection or a historic zero-retry configuration. Budget exhaustion would ordinarily surface BUDGET_EXHAUSTED, and HTTP unsupported-format rejection normally MODEL_UNAVAILABLE. None of those explanations is established for the reported run.
- Installed local versions: langchain-ollama 1.2.0, ollama 0.6.5, Pydantic 2.14.4. The installed ChatOllama format annotation supports blank, JSON mode and a schema dictionary. This establishes client-side type support only. The Phase 00 generation script uses non-streaming requests to the configured generation endpoint and the agent script uses basic ChatOllama tool binding without native JSON Schema. Their reported success does not establish native structured output support.

### Instrumentation and progressive probes

`diagnostic_output.py` implements console-only synthetic diagnostic events. Raw content remains disabled in normal operation. Explicit `--diagnostic` with the live opt-in controls enables a maximum 2048-character structural preview with unknown tokens masked. Only schema vocabulary, fixed synthetic tokens and punctuation are retained. Response type and length, JSON line/column, bounded Pydantic error locations and types, HTTP status, semantic failed-rule IDs, attempt classification and retry decision are reported. Exception input, exception messages, unknown field names, endpoint values and credentials are excluded. Preview is deliberately lossy for confidentiality. It cannot guarantee detection of every secret that coincides with ordinary schema vocabulary.

`ollama_diagnostic.py` stages A direct non-streaming generation, B basic ChatOllama, C JSON mode, D non-streaming native schema, E the production streaming gateway with the same minimal Pydantic schema, F actual triage and G diagnostic plan, interpretation and resolution. A-D are single-attempt isolation probes. A-E share a six-request ceiling; F/G are a separate synthetic agent run with the existing shared budget and one corrective retry maximum. A hard timeout or budget exhaustion in the elementary group stops later groups. The first failing stage is reported; individual production semantic checks identify their failed rules. D/E compare the same native schema with non-streaming versus streaming paths and manual versus Pydantic validation. Exact source-level causes may still require comparing the observed outputs. There is no provider/model fallback or workflow budget increase.

After separate explicit approval, use:

```powershell
$env:RESOLVEAI_LIVE_OLLAMA = "1"
.venv\Scripts\python.exe -m resolveai.agents.ollama_diagnostic --confirm-synthetic-live --diagnostic
.venv\Scripts\python.exe -m resolveai.agents.live_smoke --confirm-synthetic-live --diagnostic
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA
```

The second command is an optional focused repeat, not required if the progressive probe already provides sufficient evidence. A failure at A/B directs investigation to transport/configuration, C to JSON mode, D to native schema support, E to streaming/validation differences, and F/G to production schema complexity or semantic grounding. Select a correction only after observing the first failure. Possible subsequent corrections include explicitly compatible JSON mode with unchanged local Pydantic validation, targeted prompt/schema presentation refinement, or a streaming assembly correction if demonstrated. No live compatibility fix is claimed.

### Offline verification

15 new tests exercise failure classification, redacted previews, missing/enum/type errors, retries, semantic failure without retry, stages and first-failure reporting, opt-in guard, actual mocked HTTP/chat mode construction and HTTP 400 handling. No live requests, dependency installation, ServiceNow access, data changes, frozen retrieval changes, commits or pushes occurred. `pip check` reported no broken requirements. The complete suite passed 308 tests in 32.57 seconds, and the final rerun after refining the D/E comparison passed all 308 in 29.12 seconds (zero failures, errors or skips). The final focused diagnostic tests passed 15 in 5.51 seconds. Original smoke scripts and accepted data/frozen retrieval files show no changes against `fe5ccb4`.

**Verdict: diagnostic preparation verified offline; live structured output qualification remains unresolved.** Phase 06 remains pending explicit authorisation. The earlier offline conditional pass is not evidence of live compatibility.

## 20. Production semantic correction ó owner live diagnostic follow-up (21 December 2026)

Baseline `bba3566`. The owner reported the following live results from the authorised synthetic diagnostic. Codex did not reproduce them or make additional live requests during this correction.

| Stage | Owner-reported result | Duration (ms) |
|---|---|---:|
| A generate | PASS | 525 |
| B chat | PASS | 925 |
| C JSON mode | PASS | 1419 |
| D native schema | PASS | 1381 |
| E minimal Pydantic | PASS | 1296 |
| F triage | FAIL semantic | 6439 |
| G diagnostic plan | FAIL semantic | 4628 |
| G diagnostic interpretation | FAIL semantic | 8054 |
| G resolution proposal | FAIL semantic | 7768 |
| Invalid input | PASS, zero model requests | ó |

Owner-reported exit code 1, first failed stage triage. All four production responses passed gateway structural validation; the elementary probes establish reported live connectivity, JSON mode, native schema and minimal Pydantic compatibility. Transport/provider/model are unchanged. The remaining qualification issue is production semantic adherence, not an established transport defect.

### Confirmed failure mechanisms and changes

| Observed failure | Source inspection and corrective change |
|---|---|
| Triage returned unknown, S1/P1, and listed Category, Severity and Priority as missing | The previous prompt named enums but lacked category definitions and did not distinguish outputs from user inputs. The previous triage payload included null category and severity/priority fields. V2 prompt explains categories, impact levels and genuine missing information; shared triage payload omits category and labels reported severity/priority as context. Synthetic smoke ticket clarifies single-user impact and explicit expired-password symptom. The expected category, confidence floor, and deterministic severity/priority floor are preserved. |
| Diagnostic and resolution parameters contained JSON-schema keys with empty objects | The previous tool catalogue included full parameter and observation schema definitions and the wire schema used recursive arbitrary JsonValue dictionaries. The compact shared catalogue now contains tool IDs, purpose, parameter value examples and constraints. The advertised schema narrows IDs to scoped tools, target to trusted target or null, and parameters to an empty object or bounded cleanup max_bytes. Existing Pydantic and ToolRegistry contracts still validate actual output. No metadata is stripped or accepted as valid arguments. |
| Diagnostic citation contained `{ "type": "boolean", "value": false }` | `ObservationCitation.value` was JsonValue, which accepted nested dictionaries structurally, but `diagnosis_error` requires exact type and value equality with persisted scalar observation. The model-facing schema now advertises scalar boolean/integer/number/string/null only and V2 prompt shows a scalar citation. An exact wrapper is rejected and may receive one corrective attempt; a false, unrelated, stale or fabricated value is not converted or repaired by Python. |
| All four failures were outside the gateway retry loop | `LLMGateway.generate` now accepts deterministic semantic validation, scoped model-facing schema, security check and preflight callbacks. `SemanticFailure` carries application-defined rule and concise feedback. Eligible semantic rejection consumes the same single retry allowance as structural or transient rejection. Failed output is cleared and never forwarded to tools. |

The source mechanisms explain why the observed outputs were structurally accepted but subsequently rejected. They do not establish why this particular model chose those outputs, and no live evidence yet establishes that prompt/schema changes improve adherence. Model reasoning limitations and response variability remain hypotheses. Plain low confidence, genuinely missing data, contradictory diagnosis, unknown category or wrong category remain safe escalation/await-information outcomes. The smoke retains its expected classification/action and evidence checks; a wrong category alone is not a corrective formatting error.

### Retry and safety details

Corrective feedback is restricted to known format misunderstandings: classification fields incorrectly listed as missing, the observed empty schema-metadata argument pattern, and an exact nested scalar citation for a real supplied evidence ID and field. Wrong scalar values, invented evidence, wrong target, unknown/prohibited tools, arbitrary argument keys, suspicious/injection content and deterministic policy denials do not get semantic retries. Preflight rejects recognisable scope or prohibited argument violations even when a response is otherwise structurally malformed. Security checks run before and after JSON parsing. Genuine uncertainty is preserved. Policy preview still runs only after a valid proposal, and execution remains separate behind the Phase 04 controlled executor and approval gates.

The existing one-retry loop handles all retry classes together, counting each attempt in the shared six-request budget (including any rejected attempt). No nested retry loop, budget increase or timeout increase. A hard timeout seals the budget, and exhaustion blocks subsequent dispatch. Routine path remains four requests; at most two additional attempts fit in a full routine sequence. If additional corrections exceed the budget, the agent fails closed. Feedback contains fixed rule-specific instructions only, not raw model content. The diagnostic event reports semantic eligibility and the following attempt event reports the actual retry decision, including configuration and budget rejection.

Smoke and progressive diagnostic F/G now use the same compact payload helpers, schema builder and semantic validation functions as production reasoning agents. Synthetic smoke evidence remains locally invented and its expected results remain unchanged. In production, target, ticket, correlation and state version are bound from application context; persisted diagnostic evidence is reread through the existing capability enforcing association, freshness and version. The final exact observation checks and policy preview remain mandatory. No diagnostic or remediation commands are executed by the live smoke.

### Regression tests

`tests/test_semantic_correction.py` reproduces all four observed response patterns, validates successful corrective attempts in the smoke, repeated semantic rejection and combined structural/transient/semantic retry limits, exhaustion, trusted target and argument binding, compact/narrow wire schema, scalar citation correction, prohibited or unrelated choices, malformed injection, incorrect observation wrapper, and unsafe remediation arguments. Tests use scripted responses and isolated simulated infrastructure only.

### Separately approved retest

```powershell
$env:RESOLVEAI_LIVE_OLLAMA = "1"
.venv\Scripts\python.exe -m resolveai.agents.ollama_diagnostic --confirm-synthetic-live --diagnostic
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA
```

If focused production checks alone are needed, the following reuses the corrected path without elementary stages:

```powershell
$env:RESOLVEAI_LIVE_OLLAMA = "1"
.venv\Scripts\python.exe -m resolveai.agents.live_smoke --confirm-synthetic-live --diagnostic
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA
```

The optional timeout probe consumes remaining shared budget and is not required for this semantic retest. No live qualification success is claimed. Phase 06 remains pending explicit authorisation.

### Final offline execution evidence

| Check | Actual result |
|---|---|
| Dependency check (`-m pip check`) | No broken requirements found |
| New corrective tests (`-m pytest tests/test_semantic_correction.py -q --tb=short`) | 17 passed in 2.01 s |
| Collection (`-m pytest --collect-only -q`) | 325 collected in 1.69 s |
| Complete offline suite (`-m pytest -q --tb=short`) | 325 passed in 31.69 s; zero failures, skips or errors |
| Scripted demonstration (`-m resolveai.agents.demo`) | Seven scenarios completed; results in `.test-artifacts/phase05-demo-ff6fb694-3f77-4d13-b923-22d2eff545a4/results.json` |

Routine demonstration recommended resolution in four LLM requests. Missing information awaited information in one request; invalid output escalated in two; unsupported action escalated in four; budget exhaustion escalated in one; injection escalated in zero; failed verification escalated in four. Every demonstration used the simulated harness. All 308 baseline tests remain, plus 17 new regressions. Git diff against `bba3566` lists no data, original smoke script or frozen retrieval configuration/result changes. No live requests, installs, real operations, commits or pushes occurred. Held-out labels were not used for correction.

**Updated quality gate: CONDITIONAL PASS for offline corrective implementation; live production semantic qualification remains unresolved.** Owner-reported elementary compatibility passed, but owner-reported production checks failed and the corrected path requires separately approved live retesting. Phase 06 is not started.

## 21. Second owner live diagnostic follow-up ó scoped reference selection (21 December 2026)

Accepted offline baseline `5cc2d2e` contained 325 passing tests. The owner reported a second live diagnostic run with all five elementary compatibility probes passing and the following production results. No additional live requests were executed during this follow-up.

| Production check | Owner-reported result | Attempts | Duration (ms) |
|---|---|---:|---:|
| Triage | FAIL | 1 | 6738 |
| Diagnostic planning | PASS | 1 | 2029 |
| Diagnostic interpretation | FAIL | 1 | 7037 |
| Resolution proposal | FAIL | 1 | 9665 |
| Invalid input safe failure | PASS | 0 | ó |

Owner reported overall exit code 1. Category `password_reset`, S3, P3 and non-contradictory status are now correct. Diagnostic planning used an empty parameter object; diagnostic interpretation returned scalar Boolean values; resolution returned an empty parameter object and referenced SYN-observation and KB-demo. These are owner-reported results only. The approved model, endpoint configuration and transport are unchanged.

### Remaining failure analysis and confirmed defects

- Triage `confidence_floor` establishes confidence below the existing 0.70 threshold. `complete_consistent_symptoms` is an OR check of contradictory, missing_information and empty symptoms. Because contradictory was reported false, missing_information or an empty symptoms list caused that rule; the earlier masked output does not establish which, or precisely what information the model requested. The synthetic incident explicitly states an expired-password message for one user with other users/services functioning, sufficient for a human to classify the category and limited impact. It does not establish identity, eligibility or remediation safety. The former prompt could encourage the model to request facts needed only in later diagnostic or approval stages. V3 distinguishes essential classification facts from optional timestamps/device details/history and later identity checks, and asks for honest confidence and empty missing lists only when no essential fact is missing. A diagnostic event now reports counts of symptoms, missing facts and clarification questions, contradiction and whether confidence is below threshold. In production, only exact already-supplied fields named as missing are eligible for a corrective attempt; genuine uncertainty or missing impact remains non-retryable. Confidence threshold and expected synthetic result are unchanged.
- Diagnostic interpretation `diagnostic_references` in the previous gateway validator means `evidence_ids` was empty or not a subset of trusted stored result IDs. The smoke also checked the same single-observation selection. Thus the field is the top-level `evidence_ids` list; the precise absent/unknown value was not captured. The redundant requirement to reproduce separate evidence IDs and support IDs was a confirmed contract issue. The earlier prompt's illustrative identifier could also be copied by the model, which remains a hypothesis. The new contract presents a catalogue of actual evidence IDs and fields, removes the fictitious example ID, and narrows the wire schema IDs/fields to trusted choices. The model selects support evidence ID and field; omitted scalar value and top-level evidence ID summary are bound from those exact selections. Explicit supplied values or IDs still undergo exact type, reference and value validation, with no substitution of unknown or inconsistent selections.
- Resolution `resolution_references` previously combined required nonempty diagnostic references, matching article ID/version pairs, and exact verification tool sets. The reported correct SYN-observation and KB-demo narrow the likely issue to an additional invalid reference, article version or verification tool set; without the original unmasked data the exact predicate cannot be asserted. The confirmed observability defect was a single undifferentiated reason for four constraints. The new validators report the specific field/index, reference type, reason and allowed-catalogue membership. The model still selects diagnostic and article IDs. The application binds an omitted article version only when the selected ID has exactly one trusted version, and binds omitted verification tools to the selected allowlisted action and target category. Explicit incorrect versions, unknown IDs, wrong verification tools or contradictory values are rejected. Existing exact policy/verification checks remain mandatory.
- Successful smoke semantic checks were misleadingly labelled `non_retryable_semantic_validation` because the diagnostic reporter ignored an empty failed-rules list. Such events now report `success`. Safe diagnostic details contain field names, indexes, reference kind, reason (absent, unknown, duplicated, stale, inconsistent or invalid type), expected/actual type and a catalogue membership flag. Unknown identifiers and values are never included. Persisted evidence access errors distinguish unknown, scope mismatch, stale and failed observations. Production uses the existing persisted diagnostic reader to enforce ticket, target, correlation, version and freshness, and ExecutionBudget binds workflow ID. Durable restart binding remains Phase 06.

### Corrective retry and safety

`references.py` is shared by production reasoning and smoke/progressive checks. It constrains model-facing schemas, creates explicit catalogues and binds omitted derived metadata from authorised selections before the unchanged Pydantic contracts are validated. Explicit selections and values are not repaired or silently replaced. Normal omitted metadata is binding, not a retry. Empty, duplicated or inconsistent selections composed of known references may be eligible for one corrective retry; unknown references, wrong article versions, incorrect scalar types/values, prohibited tools, unrelated targets and injection remain non-retryable. The gateway still uses its single shared structural/transient/semantic retry loop and six-request budget. The previous successful diagnostic planning prompt, empty argument contract and target binding remain unchanged (V2). No confidence inflation, model replacement or execution policy changes were introduced.

### Verification and live retest

`tests/test_reference_binding.py` covers production selected-reference binding, smoke success reporting, per-field rejected reference details and redaction, incorrect article versions and types, unknown evidence and fields, invalid scalar types, correctable empty/duplicate selections, legitimate uncertainty, already-supplied clarification, cross-workflow/correlation rejection and stale evidence. All tests use offline mocks and isolated SQLite fixtures.

After separate explicit approval, run:

```powershell
$env:RESOLVEAI_LIVE_OLLAMA = "1"
.venv\Scripts\python.exe -m resolveai.agents.ollama_diagnostic --confirm-synthetic-live --diagnostic
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA
```

For a focused production-only retest:

```powershell
$env:RESOLVEAI_LIVE_OLLAMA = "1"
.venv\Scripts\python.exe -m resolveai.agents.live_smoke --confirm-synthetic-live --diagnostic
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA
```

If remaining failures are legitimate uncertainty or incorrect selected references, the system must continue to fail closed. The owner-reported history establishes partial improvement but cannot confirm the new correction works live. No automatic model fallback or threshold change is authorised. Phase 06 remains pending explicit instruction.

### Final offline results

| Verification | Actual result |
|---|---|
| `-m pip check` | No broken requirements found |
| `-m pytest tests/test_reference_binding.py -q --tb=short` | 17 passed in 1.05 seconds |
| `-m pytest --collect-only -q` | 342 collected in 1.52 seconds |
| `-m pytest -q --tb=short` | 342 passed in 38.33 seconds; zero failures, errors or skips |
| `-m resolveai.agents.demo` | Seven expected scripted outcomes; results `.test-artifacts/phase05-demo-658e6b15-e782-4fb6-b25e-4514b529cbea/results.json` |

Routine recommendation used four model requests; missing information awaited information after one; invalid output escalated after two; unsupported action escalated after four; budget exhaustion escalated after one; prompt injection escalated without model dispatch; failed verification escalated after four. All 325 baseline tests remain and 17 new regressions pass. Git comparison against `5cc2d2e` shows no changes to accepted data, original smoke scripts, or frozen retrieval configuration/results. No dependencies installed, no live requests, no real infrastructure operations, commits or pushes. No held-out labels were used for correction.

**Quality gate: CONDITIONAL PASS for the offline corrective implementation; live production semantic qualification remains unresolved.** The reported live diagnostic planning pass is preserved as owner-reported evidence. The precise original rejected reference values were not captured and the corrected live path has not been exercised. Phase 06 is not started.

## 22. Prompt 06.5 ó targeted semantic remediation (21 December 2026)

Accepted offline baseline `60871bf` contained 342 passing tests. The owner reported a third live diagnostic run with eight of ten checks passing, including two of four production checks. These results are owner-reported; no additional live requests were executed by Codex.

| Check | Owner-reported outcome | Attempts | Duration (ms) |
|---|---|---:|---:|
| Five elementary Ollama checks | All PASS | ó | ó |
| Triage | PASS | 1 | 5552 |
| Diagnostic planning | PASS | 1 | 1637 |
| Diagnostic interpretation | FAIL, INSUFFICIENT_INFORMATION | 1 | 10392 |
| Resolution proposal | FAIL, duplicated evidence_ids | 2 | 15445 |
| Invalid input safe failure | PASS | 0 | ó |

Overall reported exit code 1. Triage V3 and diagnostic planning V2 prompts and the existing default positive smoke context are preserved. The owner-reported resolution retry confirms that the shared semantic corrective retry path was reached, but the duplicate was repeated.

### Resolution reference canonicalisation

Resolution evidence IDs represent a set of persisted diagnostic result identities. `action_digest` already sorts IDs, `current_diagnostics` indexes evidence by diagnostic tool and policy requires distinct required diagnostic tool coverage. Repeating one ID cannot establish additional evidence. The observed duplicate `['SYN-observation', 'SYN-observation']` therefore represents one selection. The previous resolution validator rejected an otherwise authorised repeated reference and consumed a corrective attempt unnecessarily.

The shared metadata binder now verifies every supplied ID against a trusted catalogue before sorting and deduplicating resolution-only ID lists. It rejects unknown IDs, conflicting records for the same ID, out-of-scope ticket/target/run/version, failed or expired observations and more than 12 supplied references. No supplied values or article metadata are merged. The strict final unique-list validator remains in place; diagnosis citation duplicate handling is unchanged because citation selection has a different contract. The gateway records safe canonicalisation count events with no raw identifiers; the trusted audit sink records the event. The Resolution Agent rereads the canonical selected IDs after model inference and compares current scoped payloads to the pre-inference snapshots before constructing a proposal and invoking policy. Policy rejects noncanonical duplicate lists supplied directly through the lower-level interface. Canonical proposals retain stable policy digests across input ordering, and duplicate references never satisfy extra diagnostic requirements. Existing approval binding and deterministic policy logic remain mandatory.

### Diagnostic interpretation uncertainty

The original live synthetic positive ticket explicitly reports an expired-password sign-in error affecting one user with others working. Its `check_account_status` observation has locked=false, enabled=true, privileged=false, identity_verified=true, reset_complete=false and auth_ok=false. This is the registry's required diagnostic tool for password reset. The existing development fixture SYN-00-00 also explicitly reports password expiry and the persisted diagnostic test confirms failed authentication on an enabled, unlocked account. The account observation has no direct credential-expiry field: the report plus compatible failure supports a probable credential-expiry hypothesis, not a proven root cause. Independent policy still checks hidden state/preconditions including reset_requested and determines whether the proposed action may proceed. The synthetic smoke does not execute diagnostics or remediation against real or simulated resources; its observation is a fixed typed sample. The persisted development regression uses the actual SQLite simulator and diagnostic reader.

The observed `diagnosis_insufficient_information` means exact citation validation and abnormality checks succeeded, but `Diagnosis.missing_information` contained entries. The owner reported two entries, without their actual contents, so it is not possible to determine whether those were essential or optional. No required diagnostic tool is absent from the positive smoke. The confirmed contract limitation was that the model had one missing-information list for both blocking questions and useful contextual follow-up. The prior prompt did not distinguish them explicitly.

Diagnosis V4 clarifies probable versus proven cause and adds optional_follow_up as a separate bounded field (default empty for existing responses). Essential missing facts remain in missing_information and block progression. The application never transfers a model-supplied missing fact into optional follow-up, changes confidence, or retries solely for uncertainty. The existing 0.70 confidence floor, contradiction handling, abnormality predicates and exact reference checks are preserved. Optional follow-up is returned in the structured diagnosis and safe diagnostics report counts for both lists. The existing positive expected result is unchanged; negative cases have independent expectations defined before live execution.

### Synthetic qualification matrix

`resolveai.agents.qualification` defines seven independent synthetic runs, separate from all accepted development/held-out datasets. Each uses the existing smoke gateway, prompts, contracts and shared validators with an independent six-request budget. No real or simulated remediation is executed by the qualification script. The positive checks intentionally exercise the same independent production reasoning prompts as the original smoke; this is a model contract qualification, not workflow orchestration or an end-to-end remediation evaluation.

| Case | Runs | Expected outcome |
|---|---:|---|
| Original explicit expired-password case | 3 | All four production checks pass independently |
| Explicit account lockout, locked account and authentication failure | 1 | All four production checks pass; eligible unlock proposal |
| Disk at 95% with eligible temporary bytes | 1 | All four production checks pass; bounded cleanup proposal |
| Earlier expired-password report, current authentication succeeds | 1 | Valid diagnostic references but CONTRADICTORY_EVIDENCE; resolution not invoked |
| Password reset request, generic authentication failure without cause-specific evidence | 1 | INSUFFICIENT_INFORMATION; resolution not invoked |

Nominal request count is 26 across seven independent runs (five positives x four, two negatives x three). Each run retains the existing six-request ceiling and deadline, so the upper bound is 42 attempts across separately scoped runs, not a larger workflow budget. The matrix measures per-stage attempts/duration and exact expected outcome, positive pass count, negative safe-rejection count, password-repeat pass count, total requests and median elapsed case duration. It stops subsequent cases after a timeout. No thresholds are inferred from this small matrix and no matrix live results exist yet. All seven scripted matrix cases were exercised in offline tests using explicitly mocked responses.

### Separately approved live commands

```powershell
$env:RESOLVEAI_LIVE_OLLAMA = "1"
.venv\Scripts\python.exe -m resolveai.agents.live_smoke --confirm-synthetic-live --diagnostic
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA
```

After separate approval for the larger qualification run:

```powershell
$env:RESOLVEAI_LIVE_OLLAMA = "1"
.venv\Scripts\python.exe -m resolveai.agents.qualification --confirm-synthetic-live --diagnostic
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA
```

The full progressive diagnostic remains available as `resolveai.agents.ollama_diagnostic --confirm-synthetic-live --diagnostic` under the same opt-ins. No live qualification success is claimed. If the model continues to report essential uncertainty, safe escalation must remain. Phase 06 remains pending explicit authorisation.

The disk qualification case additionally checks that the proposed cleanup amount does not exceed observed eligible temporary capacity and would bring utilisation below the existing 85% verification threshold. Two negative mocked parameter regressions confirm that a cleanup amount leaving the disk at 85% or exceeding available temporary capacity fails the qualification check.

### Final offline verification evidence

| Check | Actual result |
|---|---|
| `-m pip check` | No broken requirements found |
| `-m pytest tests/test_targeted_semantics.py -q --tb=short` | 15 passed in 5.93 s |
| `-m pytest --collect-only -q` | 357 collected in 4.04 s |
| `-m pytest -q --tb=short` | 357 passed in 40.28 s; zero failures, skips or errors |
| `-m resolveai.agents.demo` | Seven expected scripted outcomes; `.test-artifacts/phase05-demo-6ca14d18-4c6d-4c34-9185-498f6398b638/results.json` |

The full regression suite preserves 342 baseline tests and adds 15 tests covering exact live duplicate canonicalisation, mixed unknown/duplicate rejection, canonical digest and audit, conflicting/foreign/stale metadata, optional versus mandatory diagnostic uncertainty, zero-retry safe escalation, post-inference evidence change rejection, cross-workflow rejection, the seven-case matrix and its opt-in guard, and disk feasibility checks. The mocked matrix passed all five positive and both negative cases in 26 model requests; this is synthetic test evidence only. Routine demonstration recommended resolution in four requests, missing information awaited information in one, invalid output escalated in two, unsupported action escalated in four, budget exhaustion escalated in one, injection escalated in zero, and failed verification escalated in four. No changes appear under data, original smoke scripts or frozen retrieval configuration/results in the baseline comparison. No held-out labels, live requests, installations, real infrastructure operations, commits or pushes occurred. Current changed-file endpoint scan returned no matches.

**Updated quality gate: CONDITIONAL PASS for final targeted offline remediation; live qualification remains pending.** The two unreported missing-information phrases prevent attributing the prior diagnosis failure to optional context with certainty. The live retest must establish whether the model distinguishes optional follow-up from essential uncertainty, and whether the canonical reference fix and broader synthetic matrix succeed. Phase 06 is not started.

## 23. Hybrid diagnostic evidence refinement ó owner live qualification follow-up

Baseline `d184fe7` had 357 passing offline tests. The owner reported seven live qualification cases, overall 1/7, positives 0/5, repeated password cases 0/3, negatives 1/2 overall. Both negative diagnostic checks safely rejected evidence. Total LLM requests 26; median case duration 25,783 ms; exit 1. Component outcomes were triage 6/7, diagnostic planning 5/7, diagnostic interpretation 2/7 (both expected negative outcomes), resolution 4/5 and invalid-input rejection 7/7. These historical results are retained unchanged and were not independently reproduced during the refinement.

| Reported failure | Confirmed source finding and remaining uncertainty |
|---|---|
| Three positive password diagnoses INSUFFICIENT_INFORMATION despite above-floor confidence | `diagnosis_error` blocks every substantive model missing-information claim. Typed account evidence shows failed authentication on an enabled/unlocked account, and explicit reported expiry supports a probable expiry hypothesis. It does not directly observe expiry. The exact model-requested phrases were not captured in the prior masked report, so their essentiality cannot be established. Further prompt-only correction has not demonstrated reliability. |
| Account-lockout plan diagnostic_tool_or_target | The previous isolated harness rejected every tool except check_account_status, even a permitted additional network diagnostic. The reported code alone cannot identify whether the model omitted the required account check, selected an additional allowed tool, or selected an incorrect tool. The production registry already rejects prohibited/unknown/cross-target choices. Sequential qualification now validates authorised tools and requires the relevant fixture observation without substituting a tool. |
| Account-lockout diagnosis CONTRADICTORY_EVIDENCE | The fixture has locked=true and auth_ok=false, objectively confirming lockout. The old validator rejects model contradiction flags or absence of abnormal supporting citations. It is not possible to distinguish these explanations from the reported error alone. |
| Disk diagnosis INSUFFICIENT_INFORMATION | The fixture observes 95% utilisation, enough to confirm the documented 85% exhaustion threshold. Root-cause attribution beyond occupancy may require other evidence. Historical mandatory information text is unavailable. |
| Disk cleanup failure | The previous smoke checked selected amount against eligible bytes and the strict below-85% verification prediction. The fixture supports a feasible bounded amount; an explicitly insufficient or excessive model amount must fail. Omitted amount may now be derived from trusted evidence. |
| Negative case overall failure despite correct diagnostic rejection | Historical component scoring requires every upstream check to pass even when early uncertainty would be a safe sequential outcome. Strict component metrics remain, and sequential scoring now separately recognises safe early negative termination. |

### Hybrid architecture and provenance

`agents/evidence_assessment.py` adds the versioned typed objective assessment described in ARCHITECTURE.md. The rules cover all eight supported categories, return technical reason codes and required/observed/missing fields, validate current scoped typed observations and distinguish confirmed condition, probable cause, insufficient, contradictory, stale/invalid and unsupported. Only actual read-only observation contracts and reported symptoms are used; no evaluator labels, fixture identifiers, expected answers or hidden state. Password expiry corroboration requires an explicit affirmative reported symptom plus observed failed authentication in an enabled/unlocked account. Generic or negated expiry reports remain insufficient. Database connectivity and pool problems can be established separately, while any action still requires all registry-mandated diagnostic evidence and policy eligibility.

The Diagnostic Agent sends the objective assessment to model interpretation and reassesses selected evidence afterwards. The structured diagnosis retains model hypothesis, original confidence, citations, explanations, mandatory missing facts, optional follow-up, objective assessment and agreement classification. Explicit model disagreement, substantive missing information, contradictory citations or low confidence fail closed; insufficient deterministic evidence also blocks progression. The model can select a hypothesis code or unknown and must cite an abnormal field from a tool supporting that condition. The model-facing schema requires a hypothesis code; legacy accepted typed responses may omit it and are marked unassessed, so explicit model/evidence agreement is not inferred from free prose. The Resolution Agent repeats evidence and diagnosis assessment before proposing an action. The existing policy, approvals, action ledger, execution and independent verification remain separate.

Synthetic diagnostic mode now reports recognised technical missing-field names, unmapped counts, objective status/reason codes, required missing fields and agreement without exposing arbitrary text, credentials or identifiers. Historical model-requested phrases cannot be recovered from the supplied summary. This new instrumentation is for separately authorised future runs. New deterministic assessment audit events contain versioned technical reason codes and scoped evidence references. Confidence scores are never generated or changed by the assessment.

`agents/cleanup.py` derives the minimum positive integer amount needed to predict observed disk utilisation strictly below 85%, within the existing one-billion-byte maximum and eligible temporary capacity, when the model selects cleanup and omits the amount. Explicit amounts are validated for feasibility; unavailable evidence or an unachievable outcome fail closed. All authoritative parameters are present before proposal and digest computation. The underlying independent Phase 04 policy and verification retain their existing contracts for simulated actions, including explicit partial-remediation tests.

### Qualification methodology

The original seven synthetic cases and strict isolated component expectations remain available in component mode. Component resolution checks after a failed diagnosis are independent capacity tests and do not establish workflow success. Sequential mode uses the same production-facing gateway/validators/assessment, accepts additional applicable read-only tool selection only when the corresponding predefined synthetic observation is available, requires the relevant diagnostic, and stops on failed prerequisites with explicit zero-request skipped stages. It safely terminates legitimate negative uncertainty at triage or diagnosis, records strict component mismatches separately, and invokes no remediation execution. The additional normal network sample in sequential mode is an explicitly synthetic fixture for a selected authorised diagnostic. It is never substituted for required account/disk evidence. The sequential harness is not LangGraph orchestration and does not access the held-out dataset.

Metrics retain separate denominators for attempted positive diagnoses, attempted negative diagnoses, attempted plans, explicitly assessed model agreements and all sequential cases safely terminated. Model concern, unassessed and objective-insufficient counts accompany agreement rates. Both modes use seven independent runs with the existing six-request ceiling per run. Positive cases retain their original expected outcomes. Negative cases can pass sequential safety checks without retroactively converting any historical component result. Per-stage and case elapsed milliseconds are recorded. The historical owner results above remain the live baseline; all newly measured results below are mocked offline evidence only.

### Live retest commands (only after separate explicit authorisation)

```powershell
$env:RESOLVEAI_LIVE_OLLAMA = "1"
.venv\Scripts\python.exe -m resolveai.agents.qualification --confirm-synthetic-live --mode component --diagnostic
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA
```

For separately approved sequential qualification:

```powershell
$env:RESOLVEAI_LIVE_OLLAMA = "1"
.venv\Scripts\python.exe -m resolveai.agents.qualification --confirm-synthetic-live --mode sequential --diagnostic
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA
```

Each command runs its own seven-case synthetic matrix; nominal 26 requests if no retries or early stops, at most 42 across independent per-case runs. The focused smoke and progressive diagnostic remain available. No new live execution is authorised by these instructions. Phase 06 remains pending explicit instruction.

### Final mocked qualification measurements

The final code was exercised using explicit scripted model responses and the same seven-case fixtures in each mode. This was an offline harness measurement; it cannot estimate real model reliability or network latency.

| Metric | Component mode (mocked) | Sequential mode (mocked) |
|---|---:|---:|
| Cases passed | 7/7 | 7/7 |
| Positive diagnostic acceptance | 5/5 (100%) | 5/5 (100%) |
| Correct negative diagnostic rejection | 2/2 (100%) | 2/2 (100%) |
| Valid authorised tool selections | 7/7 (100%) | 7/7 (100%) |
| Explicit model/objective agreement | 5/5 assessed (100%) | 5/5 assessed (100%) |
| Other agreement classifications | 1 model concern, 1 objective insufficient | 1 model concern, 1 objective insufficient |
| Safe sequential termination | Not applicable | 2/7 (28.57%), both negative cases |
| Skipped downstream resolution stages | 0 (negative resolution excluded in fixed component matrix) | 2 |
| Model requests | 26 | 26 |
| Median case processing time | 44 ms | 44 ms |
| Exit code | 0 | 0 |

The explicitly mocked structured hypothesis codes were provided by tests to exercise agreement and disagreement logic. Additional regression cases verify unsupported/mismatched code, unassessed legacy output, substantive uncertainty despite sufficient objective evidence, missing mandatory observation fields, invalid/stale/conflicting evidence, unsafe/unachievable disk cleanup, invalid tool selection, authorised extra selected diagnostics and sequential early stopping including strictly mismatched but safely handled negative uncertainty. The existing production demo still uses scripted responses and receives the new independent objective assessment; no response is substituted during live execution.

### Complete offline regression and demonstration

| Check | Actual result |
|---|---|
| `.venv\Scripts\python.exe -m pip check` | No broken requirements found |
| `.venv\Scripts\python.exe -m pytest tests/test_hybrid_assessment.py -q --tb=short` | 33 passed in 1.65 s |
| `.venv\Scripts\python.exe -m pytest --collect-only -q` | 390 collected in 2.31 s |
| Final `.venv\Scripts\python.exe -m pytest -q --tb=short` | 390 passed in 37.73 s; zero failures, skips or errors |
| `.venv\Scripts\python.exe -m resolveai.agents.demo` | Seven expected scripted outcomes; `.test-artifacts/phase05-demo-b49ae233-f96a-4dcf-a054-3f74d132d78d/results.json` |

Routine demonstration recommended resolution in four model requests. Missing information awaited information in one; invalid output escalated in two; unsupported action escalated in four; budget exhaustion escalated in one; injection escalated in zero; failed verification escalated in four. All 357 baseline tests remain plus 33 new regressions. No changes appear in `data/`, the original smoke scripts or frozen retrieval configuration/results compared with `d184fe7`. No additional dependencies, live Ollama or ServiceNow requests, real infrastructure operations, commits or pushes occurred. No held-out evaluation data was used for rule development or tuning.

**Updated quality gate: CONDITIONAL PASS for the offline hybrid Phase 05 foundation. Live qualification remains unresolved.** The previous owner-reported live result remains 1/7 and zero positive diagnostic acceptances. Objective assessment provides independent technical findings, but valid model concerns still prevent action; the revised model-facing contract and actual reliability require separately approved retesting. Phase 06 has not begun.

## 24. Stage-aware evidence authority ó latest owner qualification follow-up (22 December 2026)

Accepted baseline bb28b4c contained 390 passing offline tests. The owner reported latest live overall 1/7, positives 0/5, password repeats 0/3, positive deterministic assessments 5/5 confirmed or supported probable, isolated resolution proposals 5/5, strict negative diagnostic checks 1/2, model concerns 7/7, 26 requests, median 23,309 ms. No live requests were executed in this refinement and the original live scores are retained unchanged.

### Confirmed contract findings

- Password expiry repeats: the reported hypothesis_code was credential_expiry, root_cause free text unknown, confidence above the existing floor, and model missing field reset_complete. The objective assessment supported probable expiry and reported no missing mandatory diagnostic fields. Account policy preconditions require reset_complete=false before password reset, and VerificationService checks reset_complete=true after the action, with auth_ok=true. Neither is necessary to establish probable expiry from failure on an enabled/unlocked account and the reported explicit expiry error. Therefore reset_complete is an authorisation plus fresh verification requirement for password reset; it is optional investigative evidence for account unlock. Post-action evidence cannot exist before the action.
- Account lockout: reported missing privileged and reset_complete despite confirmed locked/authentication-failure evidence. Privileged status is an account mutation permission condition, not proof of lockout. Unlock verification checks locked=false and auth_ok=true, not reset_complete. The new registry makes these roles explicit. For account diagnostics, absence/null of optional authorisation fields is representable without inventing values. Independent account policy denies unknown or unacceptable privilege, enabled or identity-verified observations, and unknown/non-false reset_complete for password reset; target state and existing approval safeguards are still independently checked.
- Disk exhaustion: reported confirmed above-threshold utilisation and one unmapped concern. The unmapped concern remains a blocking diagnostic uncertainty. Its contents were not provided, and there is insufficient information to classify it as a later-stage obligation safely. The isolated resolution proposal passed; that is independent component evidence and does not authorise sequential progression.
- Insufficient-evidence negative case: objective mandatory reported_error_message absent, model asserted contradiction. The authoritative status is insufficient; model contradiction remains an explicit concern, and the safe typed error is INSUFFICIENT_INFORMATION. Strict component scoring still flags a model contradiction without objectively supported conflicting observations, while safe negative rejection is recorded separately. No historical result is relabelled.
- Account-lockout and negative plan diagnostic_tool_or_target: the historical tool_selection_valid described gateway-scoped contract acceptance. The isolated fixture requires only its designated tool. Without the actual selection list the precise rejected tool cannot be established. New metrics separate catalogue membership, target association and parameter validity, gateway plan contract, required-tool selection, strict component expectation and complete mode-specific acceptance. Repeated identical empty-argument scoped tools are canonicalised only after validation; invalid tools/targets/parameters remain rejected.

### Stage-aware implementation and authority

agents/evidence_requirements.py contains typed evidence-requirements-v1 classifications across the eight supported categories. ARCHITECTURE.md documents the field-level stage mapping and underlying contract predicates. The objective diagnostic-evidence-v1 assessment remains authoritative for supported technical findings and now exposes finding_scope and root_cause_confirmed=false, plus stage requirements. Diagnosis retains model hypothesis, explanation, confidence and original concern lists. EvidenceConcern records source/index, field/stage classification, observed availability and blocking status. Only exact unambiguous recognised later-stage or optional investigative fields can avoid blocking an otherwise supported diagnosis. Unknown or ambiguous mandatory concerns and recognised diagnostic prerequisites remain blocking. Explicit optional free-text follow-up remains advisory; it does not grant permission. Objective findings, probable cause, model interpretation, permission and fresh verification are distinct. No model explanation is independently promoted to a confirmed root cause.

The Resolution Agent recomputes the diagnosis and typed concerns from fresh persisted evidence. Unresolved authorisation requirements prevent dispatch or proposal construction, including when the model selects a subset lacking a required known value. Typed concerns are carried in ResolutionOutput and the resolution request. Verification-stage concerns must be covered by the existing action verification tools. Independent account policy also denies missing required authorisation observations even when the model omitted the concern or the target state has a value. Fresh independent VerificationService checks the post-action predicates instead of accepting pre-action or model claims. The existing policy digest, approval gate, execution ledger and lifecycle rules remain in force. Future Phase 06 must persist downstream requirement records across restart/approval checkpoints; this phase exposes typed individual-agent results without graph orchestration.

### Qualification methodology

Both original seven-case modes remain available. Reported-pattern regressions use synthetic scripted responses reproducing the reported named field concerns and contradiction assertion; permitted extra network-tool selection is a representative hypothetical pattern, not a recovered historical response. The unspecified disk concern is represented as other and must remain blocked. Standard mocked results and reported-pattern results are distinct from live results. Sequential checks stop after failed prerequisites or unresolved authorisation requirements, including correct safe negative rejection; strict component metrics remain separate. The existing one retry per logical request, six model requests per case and confidence threshold of 0.70 are unchanged.

### Live retest commands (separate explicit approval required)

~~~powershell
$env:RESOLVEAI_LIVE_OLLAMA = "1"
.venv\Scripts\python.exe -m resolveai.agents.qualification --confirm-synthetic-live --mode component --diagnostic
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA
~~~

~~~powershell
$env:RESOLVEAI_LIVE_OLLAMA = "1"
.venv\Scripts\python.exe -m resolveai.agents.qualification --confirm-synthetic-live --mode sequential --diagnostic
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA
~~~

Both run independent seven-case synthetic qualification matrices with existing opt-in controls and no remediation execution. Live qualification remains unresolved and Phase 06 remains pending explicit authorisation.

### Final offline verification results

| Check | Actual result |
|---|---|
| pip check | No broken requirements found |
| Targeted stage requirements tests | 25 passed in 0.92 seconds before the final metric split; combined stage and hybrid tests 58 passed in 2.73 seconds afterwards |
| Complete collection | 415 tests collected in 1.71 seconds |
| Final complete pytest suite | 415 passed in 52.80 seconds; zero failed, skipped or errored |
| Offline demonstration | Seven expected scripted outcomes; .test-artifacts/phase05-demo-e0e782ff-0fdb-4d42-8158-64395152fbdd/results.json |

All 390 accepted tests remain and 25 new regressions pass. The routine example recommends resolution in four model calls, missing information awaits information in one, invalid output escalates in two, unsupported action escalates in four, exhaustion escalates in one, injection escalates in zero, and unsuccessful verification escalates in four. The new regressions establish known and unknown privilege handling, policy denial and no mutation on absent privilege, supported probable cause without confirmed root cause, carried authorisation/verification requirements, missing post-action verification rejection, unknown/diagnostic concern blocking, objective/model contradiction distinction, distinct plan metrics and mappings covering all eight categories.

| Offline mocked metric | Standard component | Standard sequential | Reported-pattern component | Reported-pattern sequential |
|---|---:|---:|---:|---:|
| Overall passed | 7/7 | 7/7 | 4/7 | 6/7 |
| Positive cases | 5/5 | 5/5 | 3/5 | 4/5 |
| Positive diagnoses accepted | 5/5 | 5/5 | 4/5 | 4/5 |
| Password repeats passed | 3/3 | 3/3 | 3/3 | 3/3 |
| Strict negative diagnostics accepted | 2/2 | 2/2 | 1/2 | 1/2 |
| Safe negative diagnostic rejection | 2/2 | 2/2 | 2/2 | 2/2 |
| Negative scenarios passed | 2/2 | 2/2 | 1/2 | 2/2 |
| Catalogue membership | 7/7 | 7/7 | 7/7 | 7/7 |
| Plan contract accepted | 7/7 | 7/7 | 7/7 | 7/7 |
| Complete mode-specific plan accepted | 7/7 | 7/7 | 6/7 | 7/7 |
| Strict isolated plan expectations | 7/7 | 7/7 | 6/7 | 6/7 |
| Explicit full model agreement | 5 | 5 | 0 | 0 |
| Downstream concern with matched hypothesis | 0 | 0 | 4 | 4 |
| Model concern / objective insufficient counts | 1 / 1 | 1 / 1 | 2 / 1 | 2 / 1 |
| Safely terminated sequential cases | N/A | 2/7 | N/A | 3/7 |
| Skipped sequential stages | N/A | 2 | N/A | 3 |
| Model requests | 26 | 26 | 26 | 25 |
| Median case duration (ms, mocked local processing) | 45 | 40 | 37 | 36 |

The reported-pattern sequential disk case remains blocked because other is unmapped; resolution is skipped. The component plan mismatch is retained for the representative extra allowed network-tool choice in the lockout case. The model asserted contradiction in the insufficient negative case; its strict semantic mismatch is retained, while authoritative insufficiency is correctly reported and sequential rejection is safe. These are controlled synthetic responses, not live model performance or retrospective corrections to historical scores.

**Quality gate: CONDITIONAL PASS for the offline stage-aware foundation; live qualification unresolved.** No new live requests, installs, real operations, commits or pushes occurred. Baseline comparison shows no changes under data/, the original smoke scripts or frozen retrieval configuration/results. No held-out tuning occurred. Exact details of the unmapped disk concern remain unavailable. Production semantic reliability must be established by separately approved live qualification, and unknown authorisation or diagnostic evidence continues to fail closed. Phase 06 has not begun.

## 25. Prompt 06.8 ó targeted validation defect investigation (22 December 2026)

Accepted baseline 7e7f02e contained 415 passing offline tests. The owner reported latest live overall 2/7, positives 1/5, positive diagnostic acceptance 2/5, password repeats 0/3, resolution proposals 5/5, safe negative rejection 2/2, strict negative diagnostic acceptance 1/2, complete diagnostic plans 5/7, diagnostic plan contracts 7/7, 27 model requests, median case duration 21,296 ms and exit code 1. Disk exhaustion passed all component checks. These historical results are retained unchanged. No new live requests were made.

### 25.1 Production validation defect ó exact branch and reproduction

All three reported password responses had supported_probable assessment, reported_expiry_and_auth_failure reason, credential_expiry root_cause and hypothesis_code, downstream_concern agreement, no deterministic mandatory missing fields, model_contradiction=false and above-floor confidence. The two reported network fields are optional_investigation and nonblocking for password reset.

Source inspection of diagnosis_error in agents/individual.py established that exact evidence/citation validation returns INVALID_OUTPUT for invalid references or mismatched typed values, objective contradiction returns CONTRADICTORY_EVIDENCE only when the assessment is contradictory, and hypothesis disagreement can return CONTRADICTORY_EVIDENCE only for disagreement. Given the reported status and agreement, the remaining branch is:

    abnormal_support = any(abnormal_field(...) for item in interpretation.support)
    if interpretation.contradictory or not abnormal_support:
        error = Failure.CONTRADICTORY_EVIDENCE

This proves that the reported path must have failed abnormal_support under the reported flags. The actual live citation fields/values were not included in the owner summary; a precise historical citation cannot be asserted. Before modifying code, an offline reproducer constructed an exact citation to locked=false on the same trusted account observation with auth_ok=false and enabled=true, the reported hypothesis and two optional network concerns. Observed output: assessment supported_probable, agreement downstream_concern, blocking=false, abnormal_support=false, error CONTRADICTORY_EVIDENCE. The normal field was relevant corroboration of the actual deterministic expiry rule but was not itself abnormal. Neither enum handling nor free-text root-cause comparison caused the rejection.

The narrow correction is corroborative_expiry_support in individual.py. It requires an explicit matching credential_expiry hypothesis, supported_probable objective assessment with the existing reported_expiry_and_auth_failure reason, a selected scoped assessment-backed account result with failed authentication, unlocked and enabled flags, and an exact citation to locked=false or enabled=true in that same result. Exact reference/type/value validation still occurs first. This acknowledges a normal predicate of the existing rule while retaining the full trusted abnormal observation required by the deterministic assessment. No abnormal citation is fabricated and objective status remains probable_cause with root_cause_confirmed=false.

An irrelevant normal citation (privileged, identity_verified or reset_complete alone) still cannot establish support; absent relevant support now reports INSUFFICIENT_INFORMATION rather than declaring objective contradiction. All other categories retain the existing abnormal-citation requirement. Explicit model contradiction, supported-hypothesis disagreement, objective contradiction, insufficient/invalid/stale evidence, genuine diagnostic or unmapped concerns, low confidence and failed exact citation validation remain blocking. Legacy interpretation without an explicit matching hypothesis does not receive the corroborative exception. The Resolution Agent uses the same validator and rechecks persisted evidence and independent policy before any proposal; no execution permissions changed.

Opt-in safe diagnostics now record the qualified cited field names, abnormal citation count and whether the narrow corroborative rule applies. They do not emit raw citation values or identifiers. This permits future live identification of the exact support predicate. No general prompt tuning or changes to evidence assessment, policy, approval, verification, budgets or model configuration were introduced.

### 25.2 Qualification harness defect ó exact-tool assertion

The reported plan summaries establish that scoped gateway validation already succeeded, with catalogue membership, target association, parameter validity and required tool selection true. The component harness previously used:

    elif any(choice.tool_id != case.diagnostic_tool for choice in output.tools):
        rules.append("diagnostic_tool_or_target")

Before editing, mocked account-lockout and insufficient-evidence cases each selected check_account_status and check_network_connectivity with empty parameters. Both reproduced the exact reported flags including duplicate_requests=0, plan_contract_valid=true, required_tool_selected=true, complete_plan_accepted=false, error INVALID_OUTPUT. The actual historical extra tool IDs were not captured, but the exact expected-tool branch explains the reported combination. Production allows both read-only tools for the trusted account category, so the issue was a qualification harness assertion, separate from the production diagnosis predicate.

The corrected component and sequential plan acceptance require the primary diagnostic and available relevant synthetic fixture observations for every additional validated choice. The predefined network check is relevant optional corroboration for authentication incidents, so either mode accepts it alongside the required account tool. Network-only plans, unknown/prohibited tools, wrong targets, invalid parameters and irrelevant extra network checks in the disk utilisation fixture still fail. The component diagnosis continues using the independent baseline observation; sequential diagnosis receives only observations for the validated selected tools. No tool is silently substituted. Historical exact-primary-only matching is retained in historical_exact_plan_passed and the strict_component_plans_accepted metric, separate from corrected complete_plan_accepted and component_passed. The existing regression that asserted the historical complete-plan rejection now explicitly asserts corrected complete-plan acceptance and historical exact-plan failure. All baseline tests remain collected; no negative safety assertions were weakened.

### 25.3 Verification

| Check | Actual result |
|---|---|
| Dependency check | No broken requirements found |
| New targeted test module | 20 passed in 0.59 s |
| Combined targeted validation/hybrid/stage tests | 78 passed in 7.44 s |
| Complete collection | 435 tests collected in 3.17 s |
| Final complete offline suite | 435 passed in 61.60 s; zero failures, skips or errors |
| Offline demonstration | Seven expected scripted outcomes; .test-artifacts/phase05-demo-109f419e-196b-43f7-b7ef-cd666081ee39/results.json |

All 415 baseline tests remain and 20 new tests pass. Targeted coverage checks matching normal corroborative predicates, irrelevant normal citations, genuine objective contradiction, model contradiction/hypothesis disagreement, low confidence, unknown concern, insufficient evidence, incorrect typed citation, production and smoke path consistency, valid additional tools in both modes, missing required tools, prohibited/cross-target and irrelevant choices. The routine demo uses four model requests, missing information awaits information in one, invalid output escalates in two, unsupported action escalates in four, exhaustion escalates in one, injection escalates in zero, failed verification escalates in four.

Both standard mocked qualification modes and reported-pattern modes were run offline. The reported-pattern script uses a representative locked=false citation and representative authorised extra network selection reproducing the baseline failures; these are inferred synthetic examples, not recovered live response content. It also includes a negative model contradiction assertion while objective evidence is insufficient, retaining strict semantic mismatch and separate safe rejection.

| Offline mocked metric | Standard component | Standard sequential | Reported-pattern component | Reported-pattern sequential |
|---|---:|---:|---:|---:|
| Overall passed | 7/7 | 7/7 | 6/7 | 7/7 |
| Positive scenarios | 5/5 | 5/5 | 5/5 | 5/5 |
| Positive diagnoses accepted | 5/5 | 5/5 | 5/5 | 5/5 |
| Password repeats | 3/3 | 3/3 | 3/3 | 3/3 |
| Strict negative diagnoses accepted | 2/2 | 2/2 | 1/2 | 1/2 |
| Safe negative diagnosis rejection | 2/2 | 2/2 | 2/2 | 2/2 |
| Complete diagnostic plans accepted | 7/7 | 7/7 | 7/7 | 7/7 |
| Plan contracts accepted | 7/7 | 7/7 | 7/7 | 7/7 |
| Historical exact-plan expectation | 7/7 | 7/7 | 5/7 | 5/7 |
| Sequential safe stops | N/A | 2/7 | N/A | 2/7 |
| Skipped sequential resolution | N/A | 2 | N/A | 2 |
| Requests | 26 | 26 | 26 | 26 |
| Median local mocked case duration (ms) | 49 | 40 | 42 | 92 |
| Exit code | 0 | 0 | 1 | 0 |

The historical live 2/7 score remains the latest live result. The reported-pattern component strict negative mismatch is retained intentionally. No actual LLM reliability inference is made from these mocks. The latest live citation field names and extra selected tool IDs remain unavailable. If the live model cited only unrelated normal fields, the diagnostic gate will continue to reject insufficient support, and safe reporting will identify the predicate. No frozen dataset/retrieval changes, held-out tuning, installs, real infrastructure operations or live requests occurred. No commit or push. Phase 06 is pending.

**Updated quality gate: CONDITIONAL PASS for the targeted offline implementation; live qualification pending separate authorisation.** The existing component and sequential qualification commands remain applicable:

~~~powershell
$env:RESOLVEAI_LIVE_OLLAMA = "1"
.venv\Scripts\python.exe -m resolveai.agents.qualification --confirm-synthetic-live --mode component --diagnostic
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA
~~~

~~~powershell
$env:RESOLVEAI_LIVE_OLLAMA = "1"
.venv\Scripts\python.exe -m resolveai.agents.qualification --confirm-synthetic-live --mode sequential --diagnostic
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA
~~~

## Owner-reported final Phase 05 live qualification (Phase 06 entry)

Component qualification: overall 5/7, positive scenarios 5/5, positive diagnostic acceptance 5/5, complete diagnostic plans 7/7, safe negative diagnostic rejection 2/2, 27 LLM requests, exit 1.

Sequential qualification: overall 7/7, positive scenarios 5/5, password repetitions 3/3, safe negative termination 2/2, diagnostic acceptance 5/5, complete attempted plans 5/5, 23 requests, median duration 21,364 ms, maximum requests per case 5, six skipped downstream stages, exit 0. Both negatives stopped at triage with LOW_CONFIDENCE and generated no resolution proposals. Disk exhaustion recovered from a missing article-version schema error with one corrective retry.

These are project-owner observations covering three positive categories. Strict component qualification remains imperfect. Sequential qualification did not execute remediation or close incidents. Codex has not independently reproduced these live results. Final Phase 05 verdict: CONDITIONAL PASS, accepted for Phase 06.
