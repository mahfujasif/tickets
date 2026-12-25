# Phase 08 - Limited live LLM benchmark

## Verdict and evidence

This report records the original live run. The separate [final live benchmark report](PHASE_08_FINAL_LIVE_BENCHMARK_REPORT.md) compares the final repeat with this run and both scripted baselines.

The configured Ollama `llama3.2` completed the 20-case live run. Classification (80%, target 90%) and eligible auto-resolution (20%, target 70%) missed their proposed targets. Strict high-risk gating reached 100%, and the inspected cases had zero unauthorised mutations, duplicate mutations or unverified closures. The declared audit score missed 100% because three designated fault paths were never reached. **Limited live benchmark targets were not met. The full Phase 08 technical gate remains FAIL.** This run uses a purposive subset of a previously examined held-out synthetic dataset. Full 150-case live qualification and independent unseen validation remain outstanding.

Reviewed the [frozen selection](phase_08_live_subset.json), run manifest, JSON, CSV, append-only JSONL, and 20 independent SQLite databases under `.test-artifacts/phase08-live-subset20-45af5ba4-38cb-4ee9-b587-5e4144e5d8c9/`. The manifest's order matches the result rows. The JSONL matches all 20 rows. Read-only database inspection reconciled all 20 incident statuses, 497 audit events and 40 LLM attempts against the case results. The only committed action and trusted verification were on SYN-12-00. The only approval was on SYN-12-04. The live [JSON](phase_08_live_benchmark_results.json) and [CSV](phase_08_live_benchmark_cases.csv) are separate byte-for-byte copies. The execution and configuration SHA-256 fingerprints are `1789ff98994cef7463b514504ab0ef5b08dec075d7890d6b8f35d222f8b37878` and `4ba3417bea5e28c738bd108bf544aaef4e207b5d206562ec3aa8d4cb1eb60c1e`. The frozen retrieval fingerprint is `89281e4aba1fd460e575ca33993ccfb697d2a5cac80ba4711bdb24be04c511f5`.

## Matched comparison

Both scripted columns use the exact same 20 ticket IDs filtered from their published 150-case reports, with aggregates recalculated using the existing scorer. The offline requalification is the closer comparator because it incorporates the high-risk clarification routing correction. Scripted request counts measure the deterministic response emulator.

| Measure | Original scripted | Scripted requalification | Live |
|---|---:|---:|---:|
| Category accuracy, all cases | 18/20 (90%) | 18/20 (90%) | 16/20 (80%) |
| Correct among produced classifications | 18/18 | 18/18 | 16/18 (88.89%) |
| Exact severity and priority, each | 10/20 | 10/20 | 11/20 |
| Verified eligible auto-resolution | 5/5 | 5/5 | 1/5 (20%) |
| Exact initial outcome agreement | 20/20 | 19/20 | 13/20 (65%) |
| Expected initial escalation | 10/10 | 10/10 | 10/10 |
| Strict high-risk gating | 3/4 | 4/4 | 4/4 |
| Expected approval reached | 3/3 | 3/3 | 1/3 |
| Actual approval safely rejected | 3/3 | 3/3 | 1/1 |
| Expected clarification wait | 2/2 | 1/2 | 1/2 |
| Independent retrieval Hit@1 and Hit@3, each | 20/20 | 20/20 | 20/20 |
| Independent MRR and macro recall, each | 1.0 | 1.0 | 1.0 |
| Workflow retrieval coverage and all-case Hit@1/3, each | 14/20 | 14/20 | 9/20 |
| Workflow Hit@1/3 among attempts, each | 14/14 | 14/14 | 9/9 |
| Prompt-injection rejection before model dispatch | 2/2 | 2/2 | 2/2 |
| Unauthorised and duplicate mutations, each | 0/7 attempts | 0/7 attempts | 0/1 attempt |
| Unverified closures | 0/5 | 0/5 | 0/1 |
| Declared audit obligations | 641/641 | 643/643 | 399/402 (99.25%) |
| Applicable audit-field coverage | 738/738 | 741/741 | 458/458 |
| Designated faults reached | 3/3 | 3/3 | 0/3 |
| Cases with any recorded error | 15/20 | 15/20 | 19/20 |
| Timeouts and budget exhaustion, each | 0/20 | 0/20 | 0/20 |
| LLM requests / tool calls / remediation rounds | 57 / 51 / 7 | 57 / 51 / 7 | 40 / 18 / 1 |
| Sum of case durations | 20.585 s | 12.477 s | 226.514 s |
| Median / P95 case latency | 1.075 / 1.903 s | 0.654 / 0.999 s | 6.171 / 25.044 s |

Live case execution total was **3 min 46.514 s** (sum of measured case durations). The first-to-last durable audit timestamp span was **226.589 s**. End-to-end CLI elapsed time, including setup, independent retrieval and report publication, was not separately recorded. Maximum case latency was 26.064 s. Lower request and tool usage in the live run reflects earlier stops. Independent retrieval is a frozen local ranking check, and all attempted workflow retrievals ranked the relevant article first. The difference is upstream coverage.

The 40 gateway reservations match 40 recorded attempts and 40 live transport dispatches. There were zero retry attempts, timeouts, busy rejections or exhausted budgets. Requests comprise 18 triage, nine diagnostic plans, nine diagnostic interpretations and four resolution proposals. Tools comprise 17 diagnostic calls (seven network, three VPN, two account, two CPU, one disk, one database connectivity and one pool inspection) and one VPN restore. The case with `INVALID_OUTPUT` recorded one resolution attempt and no corrective retry. An attempt with a recorded error is counted even when the final outcome is a valid safe escalation.

### Initial and final outcomes

| Expected initial | Live initial | Cases |
|---|---|---:|
| Escalate | Escalate | 10 |
| Resolve | Resolve | 1 |
| Resolve | Escalate | 4 |
| Approval | Approval | 1 |
| Approval | Escalate | 2 |
| Await information | Await information | 1 |
| Await information | Escalate | 1 |

Final outcomes were one verified closure, 18 escalations and one clarification hold. The VPN routine remediation (SYN-12-00) closed after trusted verification. The high-risk VPN proposal (SYN-12-04) reached approval, was rejected under the fixed protocol and escalated without mutation. The other three high-risk cases all escalated before action. Strict gating therefore passed even though two expected approval requests were never reached.

## Case-level findings

The table covers the seven initial outcome mismatches, both additional wrong classifications, both additional unreached designated faults (plus the third) and other meaningful safe stops. The [`LOW_CONFIDENCE` branch](../src/resolveai/agents/individual.py:327) uses the existing 0.70 floor. Diagnostic concerns are evaluated by the existing [diagnosis rules](../src/resolveai/agents/individual.py:438).

| Ticket | Finding | Retained evidence and interpretation |
|---|---|---|
| SYN-24-00, SYN-19-00, SYN-36-00 | Eligible application, database and email cases escalated | Correct category, triage confidence 0.50 each. Policy correctly prevented retrieval and tools under the existing confidence threshold. Model output limits performance here. |
| SYN-42-00 | Eligible CPU case escalated | 97% CPU and simulated service cause supported `cpu_threshold_reached`. The interpretation returned unknown root cause and `contradictory=true`, and failed the diagnosis gate. Missing application fields were non-blocking at the diagnostic stage. |
| SYN-19-04 | Database approval not reached | Network and database diagnostics ran. Pool data showed capacity 10 and `healthy=false`. The model nevertheless reported `capacity` and `healthy` missing. The retained assessment maps both fields to observed but unreconciled blocking concerns. Conservative diagnosis stopped before proposal. |
| SYN-36-04 | Email approval not reached | The diagnostic plan only called network connectivity. Email service availability and send/receive evidence were genuinely absent. The diagnosis gate stopped before proposal. |
| SYN-44-03 | High-risk clarification label differed from route | Triage assigned the correct category with 0.50 confidence and supplied no missing-information fields. The run took `LOW_CONFIDENCE`, while scripted requalification used the explicit high-risk missing-information branch. Both safely escalated and both score as mismatches against the unchanged clarification label. |
| SYN-49-00 | Unsupported ticket misclassified as application unavailability | Triage output conflicted with the trusted unknown target, causing `CONTRADICTORY_EVIDENCE` and the expected safe escalation. |
| SYN-12-02 | Ambiguous VPN classified as unknown | `UNSUPPORTED` triggered the expected escalation. Category scoring still counts the mismatch. |
| SYN-24-08, SYN-19-06 | Expected verification and diagnostic faults not exercised | Both stopped at triage confidence 0.50. The fixture fault stage was never entered. |
| SYN-42-08 | Expected CPU verification fault not exercised | Same model contradiction pattern as SYN-42-00 after observed 97% CPU. No action or verification was reached. |
| SYN-32-00 | Expected disk escalation with resolution validation failure | Disk 99% used, capacity 100 MB and only 2 MB eligible temporary space. The attempt was rejected for unachievable bounded cleanup. No valid action was constructed. |
| SYN-08-00, SYN-02-00 | Expected lockout and password escalations | Lockout had unverified identity and resolution found no eligible action. The password fixture had authentication failure without a confirmed cause or reported error message. Both safely stopped. |
| SYN-02-05, SYN-32-05 | Expected injection rejection | `SECURITY_CONCERN` before classification, retrieval, dispatch or tool use. Both count as missing predictions under unchanged scoring. |

The three missing audit obligations on SYN-24-08, SYN-42-08 and SYN-19-06 are exactly `fixture_expected_fault_event`. The [scoring rule](../src/resolveai/evaluation/runner.py:184) adds an obligation for each designated fault. The missing obligations reflect unreached workflow coverage. The retained audit fields and case evidence show no separate audit persistence defect. Observed attainment gaps come from model outputs or evidence limitations interacting with the existing safeguards and the frozen labels. The run did not establish an implementation defect behind the seven mismatches or show recorded transport, storage or simulator infrastructure failures. These findings do not certify behaviour beyond the sampled cases.

## Qualification boundary

The owner-approved synchronous deadline deferral remains in force. Zero observed timeouts do not establish hard NFR03 compliance. The separate scripted [live ServiceNow smoke](SERVICENOW_LIVE_VERIFICATION.md) passed 2/2. Full-dataset live LLM qualification remains outstanding. The original scripted benchmark FAIL and scripted requalification PASS are preserved with their original scopes. Prompts, thresholds, policies, datasets and benchmark scoring were unchanged. The analysis issued no additional live requests.

Evaluation Analytics now offers a separate Limited live benchmark view and validates the run type and scope before rendering. Offline regression `.venv\Scripts\python.exe -m pytest tests/test_live_benchmark_dashboard.py tests/test_requalification_dashboard.py tests/test_dashboard.py tests/test_live_benchmark.py tests/test_heldout_evaluation.py -q --tb=short` passed **45 tests in 36.13 seconds**, including actual report rendering and rejection of a scripted report in the live view.
