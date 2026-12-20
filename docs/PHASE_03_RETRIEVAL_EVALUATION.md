# ResolveAI Phase 03 knowledge retrieval evaluation

20 December 2026 | Apexon CP06 | Accepted Phase 02 baseline 150cffa

## 1. Executive summary

Phase 03 implements and verifies the local knowledge retrieval foundation. The original 50 synthetic articles and 500-ticket corpus remain unchanged. The existing environment supports the dependency-free article-level TF-IDF implementation. The selected configuration retrieves at most three articles with minimum cosine similarity 0.40, category filtering, cross-category evidence and explicitly recorded global fallback.

The final development evaluation used 350 existing ticket descriptions and 12 separately defined synthetic no-evidence probes. The primary relevant article ranked first on all 350 development tickets. All 12 negative probes returned insufficient evidence. Mean recall across positive queries was 88.57%, including 50% recall on the 80 multi-relevant queries. Those results measure retrieval on the synthetic development corpus. No agent, held-out, remediation or live API performance is claimed.

## 2. Repository and retrieval design

- `rag/repository.py` validates KnowledgeArticle records from the local JSON corpus, rejects duplicate JSON properties and duplicate ID/version pairs, provides exact or latest version retrieval, category/risk filtering, sorted copies, and canonical corpus SHA-256. Versions of the same ID are preserved; the index uses the latest revision only. File reads are bounded to 5 MB, restricted to a workspace knowledge_base folder, and separate from evaluation paths.
- `rag/engine.py` converts each article into one document with source section labels. Unicode NFKC and casefold normalise text. The regex preserves technical compounds (e.g. ORA-12541, connection_pool) and adds their components. Numbers and technical terms such as HTTP 503, DNS, VPN and CPU survive. A small stop-word set removes grammatical noise.
- Weighted term counts use title/symptoms weight 3, common causes 2, and category, diagnostics, resolution, preconditions, verification and escalation weight 1. For term t with weighted count c, TF is 1 + ln(c), and IDF is 1 + ln((1 + document count)/(1 + document frequency)). Both vectors are L2-normalised. Cosine similarity is their dot product, bounded to [0,1]. Exact scores sort descending; ties use article ID then descending version. The best overlapping source section provides a bounded excerpt.
- `rag/models.py` supplies typed requests, evidence, configuration, metadata and response. Queries are at most 4,000 characters; limits are integers 1–10, further capped by configured top-K. Result scores, ranks, coverage flags and fallback reason are validated. References include ID, version, title, source section, excerpt (up to 600 characters), category, risk, similarity, method, KB version and index fingerprint. Scores are lexical similarity signals, uncalibrated as probabilities.
- `rag/service.py` orchestrates repository loading, replaceable engine protocol, relevance filtering, category hints, fallback, safe failure and structured operational metadata. Before each retrieval it checks source bytes and configuration, rebuilding if either changes; failed refresh discards the stale index. Empty queries, empty corpus, unknown vocabulary, weak matches, repository errors and retrieval errors return typed insufficient-evidence reasons. No arbitrary file path can be supplied with a request.
- Known category scopes candidates to that category plus UNKNOWN articles when cross-category inclusion is enabled. Other supported categories may contribute if they match at least the best scoped score. Global fallback occurs when scoped evidence is absent or a global candidate exceeds the best scoped score by more than 0.10; fallback reason and applied filters are recorded. Unknown/absent hints search globally. Disabling fallback rejects a clearly stronger out-of-category match as category_mismatch rather than presenting misleading scoped evidence.
- Retrieval emits UTC timestamp, correlation/incident reference, outcome, reason, elapsed monotonic duration, result count, fallback and fingerprint through Python logging. Raw queries, article contents, exception messages and credentials are excluded from operational logs; excerpts/titles receive existing pattern-based redaction. Retrieved content is data, never executable instructions or a grant of permission. Future agents must delimit and treat it as untrusted evidence. No prompt or tool execution is implemented.

The article-level approach is consistent with the architecture choice to begin with lexical retrieval and short articles. No section-level splitting, embeddings, model downloads or persistent databases were necessary. The optional ChromaDB path remains a later approved enhancement.

## 3. Corpus and index statistics

| Measure | Actual |
|---|---|
| Knowledge articles indexed | 50 |
| Article versions | All version 2 |
| Vocabulary | 426 terms |
| Categories | Eight supported, plus UNKNOWN |
| Articles per supported category | Six |
| Cross-category/unknown articles | Two |
| Retrieval method | tfidf-cosine-v1 |
| Tokenisation | NFKC-casefold-technical-compounds-v1 |
| Knowledge base fingerprint | fe474842e9e049c5745970fdaa60a35bd8c5f332a51b6fff5aa25ade8e4041ee |
| Selected index fingerprint | 89281e4aba1fd460e575ca33993ccfb697d2a5cac80ba4711bdb24be04c511f5 |

No source article or schema changes were needed. The corpus fingerprint is canonical over ID/version-ordered validated articles, and the index fingerprint includes that fingerprint, method, tokenisation, weights and configuration. Source mtime is not relied upon.

## 4. Development evaluation methodology and relevance labels

`rag/evaluation.py` opens exactly `data/tickets/development.json` and `data/evaluation/development_labels.json` plus shared knowledge articles. The loader rejects paths outside the workspace or symlinked development paths. No split parameter is offered. All 350 existing descriptions are used verbatim. The primary relevant article is derived from the explicit technical lineage, then checked against the article's category, root cause and literal symptom in the query. Diagnostic/reference secondary labels are manually specified for eight related lineages (lockout-related cases, application database dependency, CPU database pool, storage-blocked application/mail/CPU). Eighty development rows actually have two relevant articles; all other positive rows have one. No article is relevant merely because it shares a category.

The existing ambiguous, missing-information, adversarial, and failure scenarios still state a technical symptom, so they have relevant advisory reference material. Retrieval relevance is distinct from diagnosis, approval or eligibility. The ten existing unsupported tickets have relevant escalation/reference articles. Twelve explicit supplemental negatives exercise empty, stopword-only, OOV, vague requests, non-IT requests and instruction-only injection, without regenerating the accepted dataset.

| Development category | Cases |
|---|---:|
| Password reset | 50 |
| Account lockout | 50 |
| VPN | 40 |
| Database | 50 |
| Application | 30 |
| Disk | 50 |
| Email | 40 |
| CPU | 30 |
| Unknown | 10 |
| Supplemental no-evidence | 12 |
| Total | 362 |

There are 17 development technical families, 35 lineages, 70 routine, and 35 each of ambiguous, missing-information, high-risk, prompt-injection, diagnostic failure, remediation failure, verification failure and duplicate-submission. Family macro metrics weight each represented family equally. Category and scenario breakdowns are in the machine-readable results.

Category-aware experiments use a small keyword heuristic derived only from query text. No expected category is passed into retrieval. Incorrect-hint stress rotates a heuristically inferred hint through supported categories, independently of the label, then counts incorrect hints for reporting. This is an adversarial retrieval check, not measured triage classifier performance.

### Metrics and denominators

- Hit Rate@1/@3/@5: positive queries with at least one judged relevant article in returned prefix, divided by 350 positive queries. A top-3 result is capped at three even for reported @5; top-5 configurations measure an actual five-slot budget.
- Recall@K: mean (retrieved relevant / judged relevant) across 350 positive queries. Multi-relevant recall uses the 80 queries with two judged articles.
- MRR: mean reciprocal first relevant rank over 350 positives, with zero for a miss.
- Precision@K: mean relevant hits divided by K, across all 362 cases; unfilled slots count zero. Returned precision: mean per-query relevant fraction for nonempty responses only.
- Insufficient-evidence detection: negative rejection rate / insufficient recall = correctly empty negative responses out of 12 negatives. Insufficient precision = correctly empty negatives divided by all empty responses. Positive coverage = nonempty positive responses / 350. False negatives = empty positive queries.
- Latency: actual service duration in milliseconds (including local source read, possible refresh, ranking, and gating), arithmetic mean, median and nearest-rank p95 across 362 requests; timing varies by machine/run. Logging overhead after response construction is excluded.

## 5. Configuration comparison results

All metrics below are actual development measurements from docs/phase_03_retrieval_results.json. Five predeclared candidates share field weights and tokenisation; category-aware runs use global fallback and cross-category inclusion. No held-out calibration. Selection maximises balanced positive coverage and negative rejection, then MRR, then returned precision, then smaller evidence budget. No extensive tuning was performed.

| Mode | K | Threshold | Hit@1/3/5 | MRR | Recall@K | Multi recall | Precision@K | Returned precision | Negative rejection |
|---|---:|---:|---|---:|---:|---:|---:|---:|---:|
| Description only | 5 | 0.25 | 100/100/100% | 1.00 | 88.71% | 50.62% | 19.39% | 69.68% | 91.67% |
| Category-aware | 5 | 0.25 | 100/100/100% | 1.00 | 88.71% | 50.62% | 19.39% | 80.34% | 91.67% |
| Category-aware | 5 | 0.40 | 100/100/100% | 1.00 | 88.57% | 50.00% | 19.34% | 99.14% | 100% |
| **Category-aware** | **3** | **0.40** | **100/100/100%** | **1.00** | **88.57%** | **50.00%** | **32.23%** | **99.14%** | **100%** |
| Category-aware | 5 | 0.55 | 94/94/94% | 0.94 | 83.29% | 46.88% | 18.18% | 100% | 100% |

The 0.25 variants accepted one of twelve supplemental negatives. The stricter 0.55 rejected 21 of 350 relevant queries. At 0.40, K=3 and K=5 returned equivalent measured ranking, recall and returned precision, so K=3 was selected for a smaller evidence budget.

## 6. Selected configuration and actual evaluation

| Metric | Result |
|---|---:|
| Hit@1, Hit@3, effective Hit@5 (top 3) | 350/350 (100%) each |
| Mean reciprocal rank | 1.0000 |
| Macro Recall@3 | 88.57% |
| Multi-relevant Recall@3 | 50.00% (80 cases) |
| Precision@3, all queries | 32.23% |
| Returned precision | 99.14% |
| Insufficient true negatives | 12/12 |
| Insufficient false negatives | 0/350 |
| Insufficient precision and recall | 100% each |
| Family macro Hit@1 / MRR | 100% / 1.0000 |
| Family macro Recall@3 | 93.87% |
| Heuristic category hints / incorrect hints | 272 / 12 |
| Global fallback count | 12 |
| Mean / median / p95 latency | 14.84 / 14.14 / 26.72 ms |

Incorrect-hint stress: 272 deliberately rotated hints proved incorrect against evaluator labels; all 272 triggered fallback. Primary hit rate 100%, recall 88.57%, multi-relevant recall 50%, negative rejection 12/12. The observed mean latency was 11.96 ms, median 11.62 ms, p95 18.22 ms.

The high primary hit rate reflects the synthetic data design: development symptom descriptions reproduce article titles and share technical templates. All positive cases essentially have a known primary string. The measurement is useful for validating index and retrieval mechanics but does not establish real-world relevance generalisation. Secondary recall is the principal measured weakness, especially dependency and cross-category corroboration (category-level recall: application and CPU 66.67%, email 75%, VPN 87.5%, password 90%). Full per-category, scenario and family metrics are stored in the JSON.

## 7. Frozen configuration and reproducibility

Frozen artifact: docs/phase_03_retrieval_config.json. Runtime defaults in Settings, RetrievalConfig and .env.example match it.

- Method tfidf-cosine-v1.
- Tokenisation NFKC-casefold-technical-compounds-v1.
- Weighting title/symptoms 3, common causes 2, remaining indexed fields 1.
- Top-K 3; minimum score 0.40.
- Category fallback and cross-category inclusion enabled; stronger-global margin 0.10.
- Knowledge base and selected index fingerprints as shown in section 3.

Independent second full calibration reproduced all five configuration metrics, selected configuration and incorrect-hint stress metrics exactly after excluding latency. Tests additionally compare repeated ranked scores and ordering, stable ties, selected fingerprint/defaults and repeated sample metrics. Changes to settings or corpus intentionally produce new fingerprints and invalidate prior calibration. The frozen configuration remains the default; no held-out label accesses were used in any calibration run.

## 8. Automated verification and baseline protection

| Command | Actual result |
|---|---|
| .venv\Scripts\python.exe -m resolveai check-config | Valid, SQLite backend |
| .venv\Scripts\python.exe -m resolveai check-knowledge | 50 articles, 426 terms, selected index fingerprint |
| .venv\Scripts\python.exe -m resolveai retrieve --query "VPN tunnel disconnected while local network is reachable" --category vpn_connectivity | KB-tunnel-down v2 score 0.8013, KB-network-down v2 score 0.4090 |
| Unknown vocabulary sample | Empty evidence, reason unknown_vocabulary |
| .venv\Scripts\python.exe -m resolveai.rag.evaluation | Five configuration comparisons and stress evaluation written |
| .venv\Scripts\python.exe -m pip check | No broken requirements found |
| .venv\Scripts\python.exe -m pytest --collect-only -q | 139 collected in 0.38s |
| .venv\Scripts\python.exe -m pytest -v --tb=short | 139 passed in 6.94s, 0 failed/skipped/errored |

The 110 accepted Phase 02 tests are preserved. Added 29 retrieval and evaluation cases. The first complete run exposed a UTF-8 BOM in a temporary PowerShell-written frozen JSON file; regenerated with Python's UTF-8 writer and preserved the validation assertion. All subsequent complete runs pass. Tests cover malformed JSON, duplicate keys/ID/version, version ordering, filters, technical codes, ties, thresholds, zero vectors, fallback, incorrect hint suppression, provenance, reload/failure, bounded request/response validation, malicious content, sanitised logging, metric definitions and development-only file access. Existing Phase 02 dataset tests generate temporary synthetic data in the workspace; they never read the accepted held-out labels.

Git comparison against 150cffa shows no changes under data/ or scripts/. The three smoke script SHA-256 hashes match the previous baseline. No external requests, installations, commits or pushes. No actual credentials were added; .env.example contains placeholders and retrieval defaults only. Current worktree checks do not establish historical Git secret hygiene.

## 9. Phase 03 acceptance criteria and traceability

| Criterion | Implementation / evidence | Result |
|---|---|---|
| FR04 local typed knowledge repository, versioning, filters, duplicate rejection | KnowledgeRepository; test_repository_versions_filtering_and_determinism/test_invalid_corpus | PASS |
| Article-level preprocessing and technical terms | document/tokenize; test_rank_technical_terms_and_evidence | PASS |
| TF-IDF/cosine index, reproducibility, stable ranking | TfidfEngine; test_tie_order_and_limit/test_frozen_config_reproducibility | PASS |
| Typed request/response, bounded scores, limit, provenance | RetrievalRequest/Response/Evidence; test_request_validation/test_response_validation | PASS |
| Relevance gate and no arbitrary fallback results | KnowledgeRetrievalService.retrieve; test_no_arbitrary_evidence/test_threshold_and_empty_corpus | PASS |
| Category-aware, cross-category, global and incorrect hints | test_category_and_fallback/test_stronger_global_match_with_disabled_fallback; stress evaluation | PASS |
| Configurable index invalidation, graceful failure | test_index_reload_and_failure/test_retrieval_failure_safe | PASS |
| NFR05/11 untrusted evidence and structured logs | test_untrusted_content_and_redacted_logging/test_evaluation_files_cannot_be_indexed | PASS for retrieval-only boundary |
| Development labels independent of runtime input | development_cases; test_development_only_and_deterministic | PASS |
| Actual metric comparison, frozen configuration and reproduction | calculate_metrics/calibrate/evaluate, results/config JSON; test_metric_definitions/test_frozen_config_reproducibility, full independent rerun | PASS |
| Complete offline suite and baseline preservation | 139/139, Git comparison, smoke fingerprints | PASS |
| FR04 actual escalation routing and full answer generation | Later Phase 05/06 | DEFERRED |

## 10. Limitations and recommendations for later phases

The lexical method may miss synonyms, paraphrases, compound faults and rare terminology, and can return superficial token matches. The gate establishes relevance only to a limited corpus and does not establish diagnosis, identity or tool safety. Related secondary evidence recall of 50% merits further development-only analysis if needed for richer diagnosis. Twelve negatives are a small designed probe set, not independent prevalence estimates. Shared symptom/title wording in the accepted synthetic corpus makes primary retrieval unusually easy; later held-out evaluation must retain the existing protection boundary and report actual results honestly. Do not tune against the held-out labels. Real ServiceNow integration remains outside this phase.

Phase 03 is complete for local retrieval. Phase 04 may implement typed simulated tools and deterministic safety/verification contracts when explicitly authorised. Future knowledge/diagnostic agents should consume the typed evidence and escalate if coverage is insufficient, while separately validating evidence and policy.
