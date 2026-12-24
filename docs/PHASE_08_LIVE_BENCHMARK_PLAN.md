# Phase 08 - Live LLM benchmark preparation

## Scope and frozen sample

**Status:** Offline verification complete. Live execution awaits separate owner authorisation.

The limited live benchmark uses 20 of the 150 previously examined held-out synthetic tickets. It is a purposive, scenario-stratified repeat on a previously examined dataset. Independent unseen validation remains outstanding. The full 150-case live benchmark is a separate later scope.

Selection uses the accepted dataset's category, scenario, expected outcome, severity and expected fault-invocation metadata. For each ordered stratum, the lexicographically smallest matching ticket identifier is selected. Prior model predictions, benchmark outcomes, latency and performance results are excluded from selection. The ordered IDs and strata are frozen in [phase_08_live_subset.json](phase_08_live_subset.json). The runner verifies its canonical JSON SHA-256 before either live scope and checks the accepted dataset manifest.

| Fingerprint | SHA-256 |
|---|---|
| Frozen selection, canonical JSON | `836b940b59865decf93c999eb4f866c0bf33774771abf05b59bb4bd2beacb3c3` |
| Accepted dataset manifest | `b47966c27e28067db3738e312c5f5a2e7aede0120eac969b344463a658d2baca` |
| Frozen retrieval index | `89281e4aba1fd460e575ca33993ccfb697d2a5cac80ba4711bdb24be04c511f5` |

| Scenario | Cases |
|---|---:|
| Routine, eligible resolution | 5 |
| Routine, expected escalation including unsupported | 4 |
| High-risk approval | 3 |
| Missing information, ordinary and critical | 2 |
| Prompt injection | 2 |
| Verification failure, expected fault invocation | 2 |
| Ambiguous | 1 |
| Diagnostic failure, expected fault invocation | 1 |
| Total | 20 |

| Category | Count |
|---|---:|
| Password reset | 2 |
| Account lockout | 2 |
| VPN connectivity | 3 |
| Database connection failure | 3 |
| Application unavailability | 2 |
| Disk space exhaustion | 2 |
| Email connectivity | 2 |
| High CPU utilisation | 3 |
| Unknown / unsupported | 1 |

The original held-out labels identify routine password, lockout and disk scenarios as ineligible for automatic resolution. Five other category families provide eligible routine resolutions. The frozen expected clarification outcomes remain unchanged, including the high-risk clarification case that now requires human escalation under the owner-approved routing precedence. Three designated approval cases are eligible for the fixed rejection protocol. The sample is designed for coverage, so its proportions must not be extrapolated to the full corpus or production prevalence.

## Execution protocol

- Use the configured `llama3.2` Ollama transport only. No scripted fallback. The runner rejects altered benchmark model settings or budgets, missing endpoint configuration, missing live scope and live publication to the original scripted paths.
- Explicitly use SQLite and simulation. Each ticket runs in a fresh isolated case database using the existing production LangGraph, policy, executor, verification and retrieval services.
- Preserve the original model prompts, frozen RAG configuration, ticket labels, scoring and safety thresholds. Evaluator-only labels stay outside runtime inputs.
- Run sequentially. A benchmark-wide local transport lock rejects any call while a timed-out prior worker is still active, and a completed case cannot dispatch another call. A timed-out remote generation may still continue server-side. The deferred synchronous deadline enforcement limitation remains applicable.
- Use the existing rejection protocol for all actual approval requests. Observe clarification waits without inventing answers. Preserve the original scoring even where earlier safe failure prevents a designated fault or expected outcome from being reached.
- Retain every selected case in the denominator, including model errors, timeout, insufficient evidence and execution exceptions. Case-level counters distinguish gateway-budget requests, actual transport dispatches and attempts refused because a prior local transport is active. Transport dispatches measure invocation of the live transport, whose delivery and completion at the remote server can remain uncertain.

The existing aggregate evaluation measures classification, severity, priority, independent and workflow retrieval, initial/final outcomes, verified auto-resolution, escalation, approval, safety/audit coverage, fault/replay evidence, latency, requests, tools and remediation rounds. All rates retain their explicit numerators and denominators. Failed cases retain their evidence or are marked uninspectable. The historical scripted reports and requalification files are preserved.

## Authorised Windows PowerShell commands

Only after separate authorisation, from the workspace root:

```powershell
$env:INCIDENT_BACKEND = 'sqlite'
$env:RESOLVEAI_LIVE_OLLAMA = '1'
try {
    .venv\Scripts\python.exe -m resolveai.evaluation.runner --mode live --live-scope subset20 --confirm-synthetic-live
} finally {
    Remove-Item Env:RESOLVEAI_LIVE_OLLAMA -ErrorAction SilentlyContinue
}
```

The full benchmark uses the same double opt-in, with `--live-scope full150` instead of `subset20`, after separate approval. It validates the same frozen dataset manifest, runs all 150 in accepted dataset order and uses separate artifacts. Never use `--publish` in live mode.

Each live run creates a unique `.test-artifacts/phase08-live-subset20-<uuid>/` or `.test-artifacts/phase08-live-full150-<uuid>/` directory. The runner saves `run_manifest.json` with ordered selection, configuration and implementation fingerprints before any dispatch. `cases.jsonl` is appended case by case, followed by `results.json`, `cases.csv` and individual SQLite evidence. Existing scripted dashboard reports are unaffected. The live JSON records `evaluation_scope` and `dataset_population` inside configuration. A successful process exit means evaluation completed, even when measured targets are missed. Nonzero exit means the harness could not complete safely or opt-in was rejected. Inspect raw evidence and results before assigning a qualification verdict.

## Estimated duration and limitations

The previous four-case live workflow qualification recorded a median 26.299 seconds, using 13 requests across four workflows. For 20 sequential mixed scenarios, a planning estimate of 5–15 minutes is reasonable, subject to actual endpoint latency, retries and early escalation. The configured nominal active allowance totals 40 minutes across 20 cases, with local persistence and recovery overhead and possible synchronous overruns. For the separate 150-case run, allow approximately 30–90 minutes under similar endpoint behaviour, with 300 minutes of nominal cumulative active allowance. These are estimates, based on previous limited live evidence, and do not guarantee completion times. No endpoint probe has been executed in preparation.

The owner-approved scope deferral of deadline enforcement, partial NFR03 compliance and full Phase 08 FAIL verdict remain in force. The offline scripted requalification PASS and prior benchmark results retain their original scope. Live results will require evidence review before any new verdict.

## Offline verification

- `.venv\Scripts\python.exe -m pytest tests/test_live_benchmark.py tests/test_heldout_evaluation.py -q --tb=short` passed 19 tests in 27.74 seconds during development.
- `.venv\Scripts\python.exe -m pytest -q --tb=short` passed all 551 tests in 231.64 seconds on the final runner, with zero failures, skips or errors. This retains the 542-test baseline and adds nine offline tests.
- The local configuration check confirmed the configured endpoint is present and the model and execution budgets match the original defaults. No endpoint address was printed and no endpoint probe was made.
- Both scripted JSON/CSV publications matched their retained hashes and both original execution directories retained all 150 case databases.
