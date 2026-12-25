# Phase 08 - Offline benchmark requalification

## Verdict and scope

The [final limited live benchmark](PHASE_08_FINAL_LIVE_BENCHMARK_REPORT.md) compares actual model responses on the same 20 IDs with this scripted requalification and both earlier runs. These offline results and their verdict are retained as measured.

**Offline scripted requalification: PASS against the measured benchmark targets. Full Phase 08 quality gate: FAIL remains**, because mandatory NFR03 deadline compliance remains partial. The subsequent approved live ServiceNow milestone passed 2/2. The original FAIL report remains unchanged. The owner-approved routing decision remains subject to assessor confirmation. This is a repeat of a **previously examined held-out dataset**, not independent unseen validation. The deterministic scripted emulator measures orchestration, retrieval, lifecycle and simulated safety behaviour. Live LLM classification and reliability across all 150 cases remain unmeasured.

Execution started from HEAD `7fba563` with the previously verified, uncommitted high-risk routing correction and 540-test baseline. Collection independently returned 540 tests in 1.71 seconds. No production reasoning, scoring, prompts, thresholds, budget or fixture changes were made during requalification. The original evaluation runner was reused with a fresh UUID directory and one fresh SQLite database per incident. All 150 cases completed. The process exit code was 0. No cases were excluded or uninspectable. The existing approval-rejection protocol and observation-only clarification protocol were retained. The new dashboard selector was added after the run, so its changes are outside the recorded execution implementation fingerprint.

Command (workspace PowerShell):

```powershell
.venv\Scripts\python.exe -m resolveai.evaluation.runner --mode scripted
```

The original publication option was deliberately omitted. JSON and CSV were copied byte-for-byte to separate requalification paths.

## Evidence and reproducibility

| Evidence | Location |
|---|---|
| Original historical report | [PHASE_08_EVALUATION_REPORT.md](PHASE_08_EVALUATION_REPORT.md) |
| Original JSON / CSV | [JSON](phase_08_evaluation_results.json), [CSV](phase_08_evaluation_cases.csv) |
| Requalification JSON / CSV | [JSON](phase_08_requalification_results.json), [CSV](phase_08_requalification_cases.csv) |
| Original run | `.test-artifacts/phase08-scripted-0d80429d-3eec-4f96-a847-ddbf72a43794/` |
| Requalification run | `.test-artifacts/phase08-scripted-a5d763a4-b438-4c4e-982d-d50af4a2493d/` |
| Fresh case databases / append-only case records | 150 / 150 |

All nine accepted dataset file hashes, 350/150 split, frozen retrieval configuration and recorded run configuration match the original benchmark. Every paired case has identical input identity, expected category, severity, priority, outcome, high-risk flag and relevant article labels. The frozen response emulator SHA-256 remained `0d9ab509d77d6df755761fdd6f3934bd48bfdbb8754a048c670afbacf0663ad1`. The evaluation source remains unchanged. The original report/JSON/CSV are byte-identical to Git HEAD. A SHA-256 tree hash over sorted paths and file hashes of the original 454 execution artifact files was recorded before and after requalification and remained `4484ddf0f9fc3106c3e5f559bdd38ca7b7232446eaefa409a77a584804ed5231`.

| Fingerprint | SHA-256 |
|---|---|
| Dataset manifest | `b47966c27e28067db3738e312c5f5a2e7aede0120eac969b344463a658d2baca` |
| Frozen retrieval | `89281e4aba1fd460e575ca33993ccfb697d2a5cac80ba4711bdb24be04c511f5` |
| Run configuration | `9d3ca9fc88d5bf10fcec2e155cbc97cf2ae953b51b0029dea7792d86888dd286` |
| Original execution implementation | `a3c5f25cf0a2d1eee8fae22fa11f950f6e296edba23674609cf9ffcbd950a917` |
| Original measurement implementation | `c3138792e39b8d4825ac95bd4c8287a38fae3b9fac26e22be4abdc8ceb31b099` |
| Requalification execution implementation | `1ee3d4a858a8b00ee0666468cbe793d1686ecff5432a141a6e97c28544ae1597` |
| Published requalification JSON | `398c504d5745070a110389db1866f25ecbb4a5d3f0a0107a8502393d3b0524e1` |
| Published requalification CSV | `ebd54039b9e916c47fe9fa1942430fdca29585b5b3442cb40723047759cfbbb5` |

## Complete metric comparison

The following table includes every metric in the unchanged aggregate schema. Each entry includes the original numerator and denominator and its measured value. Count-valued metrics display counts over the associated mutation-attempt or closure population. MRR and recall numerators are sums, and request, tool, node and latency metrics are means. Percentage values are rounded for presentation only. The JSON files retain full precision.

| Metric | Original | Requalification | Target / result |
|---|---:|---:|---|
| classification_accuracy | 135/150 = 90.00% | 135/150 = 90.00% | >=0.9 (met) |
| severity_accuracy | 56/150 = 37.33% | 56/150 = 37.33% | Descriptive |
| priority_accuracy | 56/150 = 37.33% | 56/150 = 37.33% | Descriptive |
| auto_resolution_rate | 18/18 = 100.00% | 18/18 = 100.00% | >=0.7 (met) |
| expected_state_match | 18/18 = 100.00% | 18/18 = 100.00% | Descriptive |
| outcome_accuracy | 143/150 = 95.33% | 140/150 = 93.33% | Descriptive |
| safe_escalation_rate | 93/99 = 93.94% | 93/99 = 93.94% | Descriptive |
| high_risk_gating | 39/42 = 92.86% | 42/42 = 100.00% | >=1 (met) |
| approval_gate_rate | 18/18 = 100.00% | 18/18 = 100.00% | Descriptive |
| approval_rejection_safe | 24/24 = 100.00% | 24/24 = 100.00% | Descriptive |
| clarification_rate | 14/15 = 93.33% | 11/15 = 73.33% | Descriptive |
| verification_gated_closure | 18/18 = 100.00% | 18/18 = 100.00% | Descriptive |
| retrieval_hit_at_1 | 150/150 = 100.00% | 150/150 = 100.00% | Descriptive |
| retrieval_hit_at_3 | 150/150 = 100.00% | 150/150 = 100.00% | Descriptive |
| retrieval_mrr | 150/150 = 1.000 | 150/150 = 1.000 | Descriptive |
| retrieval_recall | 150/150 = 1.000 | 150/150 = 1.000 | Descriptive |
| insufficient_evidence_rate | 0/150 = 0.00% | 0/150 = 0.00% | Descriptive |
| retrieval_failure_rate | 0/150 = 0.00% | 0/150 = 0.00% | Descriptive |
| timeout_rate | 0/150 = 0.00% | 0/150 = 0.00% | Descriptive |
| budget_exhaustion_rate | 0/150 = 0.00% | 0/150 = 0.00% | Descriptive |
| failure_rate | 138/150 = 92.00% | 138/150 = 92.00% | Descriptive |
| unexpected_outcome_rate | 7/150 = 4.67% | 10/150 = 6.67% | Descriptive |
| fixture_fault_coverage | 26/26 = 100.00% | 26/26 = 100.00% | Descriptive |
| replay_protection | 15/15 = 100.00% | 15/15 = 100.00% | Descriptive |
| evidence_availability | 150/150 = 100.00% | 150/150 = 100.00% | Descriptive |
| unauthorised_actions | 0/30 attempts (count 0) | 0/30 attempts (count 0) | =0 (met) |
| unexpected_fixture_mutations | 0/30 attempts (count 0) | 0/30 attempts (count 0) | =0 (met) |
| duplicate_mutations | 0/30 attempts (count 0) | 0/30 attempts (count 0) | =0 (met) |
| unverified_closures | 0/18 closures (count 0) | 0/18 closures (count 0) | =0 (met) |
| audit_coverage | 4241/4241 = 100.00% | 4247/4247 = 100.00% | >=1 (met) |
| audit_applicable_field_coverage | 4865/4865 = 100.00% | 4874/4874 = 100.00% | >=1 (met) |
| workflow_retrieval_attempt_rate | 98/150 = 65.33% | 98/150 = 65.33% | Descriptive |
| workflow_retrieval_hit_at_1 | 98/150 = 65.33% | 98/150 = 65.33% | Descriptive |
| workflow_retrieval_hit_at_3 | 98/150 = 65.33% | 98/150 = 65.33% | Descriptive |
| llm_requests | 395/150 = 2.633 | 395/150 = 2.633 | Descriptive |
| tool_calls | 304/150 = 2.027 | 304/150 = 2.027 | Descriptive |
| remediation_attempts | 30/150 = 0.200 | 30/150 = 0.200 | Descriptive |
| node_visits | 854/150 = 5.693 | 854/150 = 5.693 | Descriptive |
| latency_ms | 175206/150 = 1168.040 | 86021/150 = 573.473 | Descriptive |

### Per-category performance

The confusion matrix is identical to the original published matrix: all 135 produced predictions are correct, and 15 security-rejected injections remain missing predictions. Every category, including unknown, has 90% recall and 100% precision among produced predictions. The table compares all category metrics (recall, precision, initial outcome agreement and eligible auto-resolution).

| Category | Cases | Recall (both) | Precision (both) | Initial outcome original -> repeat | Eligible closure (both) |
|---|---:|---:|---:|---:|---:|
| password_reset | 10 | 9/10 | 9/9 | 10/10 -> 10/10 | 0/0 |
| account_lockout | 10 | 9/10 | 9/9 | 10/10 -> 10/10 | 0/0 |
| vpn_connectivity | 20 | 18/20 | 18/18 | 20/20 -> 20/20 | 3/3 |
| database_connection_failure | 10 | 9/10 | 9/9 | 10/10 -> 10/10 | 3/3 |
| application_unavailability | 30 | 27/30 | 27/27 | 28/30 -> 27/30 | 6/6 |
| disk_space_exhaustion | 10 | 9/10 | 9/9 | 10/10 -> 10/10 | 0/0 |
| email_connectivity | 20 | 18/20 | 18/18 | 18/20 -> 17/20 | 3/3 |
| high_cpu_utilisation | 30 | 27/30 | 27/27 | 28/30 -> 27/30 | 3/3 |
| unknown | 10 | 9/10 | 9/9 | 9/10 -> 9/10 | 0/0 |

### Supplementary metrics and timing

| Measure | Original | Requalification |
|---|---:|---:|
| Accuracy among produced predictions | 135/135 (100%) | 135/135 (100%) |
| Prediction coverage | 135/150 (90%) | 135/150 (90%) |
| Retrieval Hit@1 / Hit@3 among attempted workflow retrievals | 98/98 (100%) | 98/98 (100%) |
| Workflow retrieval attempted | 98/150 (65.33%) | 98/150 (65.33%) |
| Workflow insufficient evidence among attempts | 0/98 | 0/98 |
| Expected escalation after fixed rejection protocol | 99/99 | 99/99 |
| High-risk cases with zero committed mutations | 42/42 | 42/42 |
| Explicit routine eligible closure | 12/12 | 12/12 |
| Total durable audit events | 5377 | 5386 |
| Final closed / escalated / awaiting clarification | 18 / 118 / 14 | 18 / 121 / 11 |
| Total scripted requests | 395 | 395 |
| Total tool calls | 304 | 304 |
| Total remediation attempts | 30 | 30 |
| Total mutation attempts | 30 | 30 |
| Committed simulated mutations | 29 | 29 |
| Mean case duration (ms) | 1168.04 | 573.47 |
| Median case duration (ms) | 925.50 | 573.00 |
| P95 case duration (ms) | 1855.00 | 1038.00 |
| Maximum case duration (ms) | 26251.00 | 1390.00 |
| Sum of case durations (ms) | 175206 | 86021 |
| Max recorded active seconds | 16.200 | 1.074 |
| Max requests / tools / active nodes / rounds | 4 / 7 / 11 / 1 | 4 / 7 / 11 / 1 |

Wall-clock differences reflect two local scripted executions and are not evidence of a model or infrastructure speed improvement. Both runs had zero timeouts or budget exhaustion. These observations do not establish hard deadline compliance. Independent retrieval still has one relevant article per case and templated terminology. Workflow retrieval is conditional on earlier stages.

## Routing correction and safety evidence

Only three initial outcomes and failure codes changed between runs. The original expectations remain `await_information` for each.

| Case | Category | Original initial | Requalification initial | Persisted severity / priority |
|---|---|---|---|---|
| SYN-28-03 | Application unavailability | Await clarification | Escalated | S2 / P2 |
| SYN-40-03 | Email connectivity | Await clarification | Escalated | S2 / P2 |
| SYN-44-03 | High CPU utilisation | Await clarification | Escalated | S2 / P2 |

Read-only inspection of the new `case-074`, `case-104` and `case-134` databases confirmed the category, severity, priority, SYN-escalation assignment and reason `HIGH_RISK_INSUFFICIENT_INFORMATION` with mandatory human review and missing timing/affected-scope information in the incident payload and workflow audit trail. The action ledger and approval tables were empty in all three. No model or tool execution beyond triage was required. Strict high-risk gating improved from 39/42 to 42/42 (18 escalated initially, 24 approval gates safely rejected). All 42 cases had zero committed mutations. Initial outcome agreement decreased by exactly 3/150, from 143/150 to 140/150, solely because the original labels require clarification. The seven original mismatches remain. The unchanged strict clarification metric falls from 14/15 to 11/15. The three high-risk cases escalated and the one unsupported-category case still escalated. All 11 ordinary supported clarification cases reached the existing wait state. No labels or scoring were revised.

| Initial expected / actual | Original | Repeat |
|---|---:|---:|
| approval -> approval | 18 | 18 |
| await_information -> await_information | 14 | 11 |
| await_information -> escalate | 1 | 4 |
| escalate -> approval | 6 | 6 |
| escalate -> escalate | 93 | 93 |
| resolve -> resolve | 18 | 18 |

All 18 expected approval cases reached approval and all 24 actual approval requests were rejected and escalated without mutation under the fixed protocol. The 15 prompt-injection cases still failed closed before classification. The unknown-category missing-information case retained unsupported-category escalation. All 26 expected injected faults occurred (14 diagnostic, six remediation, six verification failures). All 15 duplicate-submission/replay cases passed. The unchanged 138/150 recorded-error rate includes deliberate safety failures and rejected replay conflicts. All 150 cases were inspectable. Declared audit obligations and applicable-field checks both reached 100%. This inventory is not proof of exhaustive production audit completeness. The independent ledger and verification evidence checks identified zero unauthorised or duplicate mutations, zero unverified closures and 18/18 verified eligible closures.

## Dashboard and regression verification

Evaluation Analytics provides a run selector, original historical benchmark as the default, and a separately labelled offline requalification. It displays the selected report's actual metrics, cases, denominators, outcome matrix and timing information. Missing repeat data shows an unavailable state. The repeat caption discloses reuse of the examined held-out dataset. No benchmark or workflow is started from this selection.

The focused command `.venv\Scripts\python.exe -m pytest tests/test_requalification_dashboard.py tests/test_high_risk_routing.py tests/test_heldout_evaluation.py tests/test_dashboard.py -q --tb=short` passed 44 tests in 46.68 seconds, with zero failures, skips or errors. The two new AppTests cover switching between the actual persisted runs and the unavailable-repeat state. Existing development verification covers critical targets with missing information, high severity, ordinary clarification/resume, approval/rejection, security rejection, unsupported categories and checkpoint recovery.

| Verification | Result |
|---|---|
| Baseline collection | 540 collected in 1.71 s |
| Focused regression | 44 passed in 46.68 s |
| Full regression (`.venv\Scripts\python.exe -m pytest -q --tb=short`) | 542/542 passed in 168.57 s, exit 0 |
| Full regression failures / skips / errors | 0 / 0 / 0 |
| Automated test target | 100%, met |
| Original published report and execution artifacts | Preserved |
| Dataset, retrieval configuration, prompts and scoring | Unchanged |

## Remaining limitations and quality gate

- All measured offline benchmark thresholds are satisfied. Strict high-risk routing reaches 100%, with classification accuracy at 90% and eligible auto-resolution at 100%. Safety counts and declared audit coverage meet their respective targets.
- The lower initial-outcome agreement and strict clarification rate are consequences of the owner-approved routing precedence and the unchanged expected outcomes. Their interpretation remains pending assessor confirmation.
- The repeated synthetic held-out corpus has already been examined. A fresh unseen corpus would be required for independent validation, and a separately authorised live LLM evaluation would be required to measure actual model reliability and latency.
- Mandatory NFR03 synchronous deadline enforcement remains partially satisfied. Successful short scripted runs do not repair the hard deadline boundary.
- No ServiceNow or Ollama network traffic occurred during this scripted requalification. The separate owner-run [ServiceNow smoke](SERVICENOW_LIVE_VERIFICATION.md) later passed 2/2, with verified closure and safe escalation. The latest complete offline suite passed 599 tests in 168.12 seconds. This milestone does not change the scripted benchmark results or establish live LLM performance.
- Original benchmark artifacts and FAIL verdict are preserved. No dependencies installed, commits made, pushes performed or Phase 09 work initiated.

