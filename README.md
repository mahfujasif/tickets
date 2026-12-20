# ResolveAI

Apexon Agentic AI Advance CP06 — IT / Ticket Auto-Resolution Agent.

Phase 03 adds a local knowledge repository, deterministic TF-IDF retrieval and development-only retrieval evaluation to the accepted Phase 02 foundations. Infrastructure diagnosis and remediation will operate on simulated state in later phases.

## Local setup

Use the existing Windows virtual environment. The direct dependency inventory in requirements.txt records locally verified versions. The repository root package entry point and pytest source path allow imports without network installation or manual PYTHONPATH.

```powershell
.venv\Scripts\python.exe -m resolveai check-config
.venv\Scripts\python.exe -m resolveai init-db
.venv\Scripts\python.exe -m resolveai check-knowledge
.venv\Scripts\python.exe -m pytest -q
```

The existing .env is loaded locally. See .env.example for configuration keys. SQLite is the default incident backend. Set INCIDENT_BACKEND=servicenow explicitly only with approved credentials and instance configuration. The common factory requires SERVICENOW_SCOPE_FILE pointing to an approved local JSON manifest, based on the Scope schema in src/resolveai/integrations/servicenow.py. Scope includes approved IDs, marker and correlation fields, verified collection/create flags, state and classification mappings, reference IDs, and journal visibility. Configure instance-specific fields only after approved verification. Use approved HTTPS origin, Basic credentials or token, TLS verification and bounded timeout/retries. Keep secrets and actual scope manifests in local ignored configuration.

## Current structure

```text
src/resolveai/
  config/             environment settings
  models/             typed domain schemas
  storage/            SQLite schema and transaction handling
  integrations/       SQLite and ServiceNow adapters
  services/           incident contracts, factory, dataset and logging
  security/           redaction
  rag/                knowledge repository, retrieval models, engine, service and evaluation
  agents/ workflows/ tools/   future phase packages
resolveai/            workspace import entry point
data/tickets/         agent-visible incident inputs
data/evaluation/      isolated target fixtures, labels, manifest
data/knowledge_base/  versioned synthetic articles
tests/                offline unit and adapter contract tests
scripts/              original smoke scripts
```

Generation creates 500 synthetic inputs, 350 development and 150 held-out, with 50 curated technical lineages grouped into 28 related technical families assigned wholly to one split. Evaluator labels, fault/replay contracts and initial target fixtures are stored separately. The manifest includes SHA-256 checksums, distributions, leakage measures and article versions. No generated ticket is uploaded to ServiceNow. SQLite schema version 2 adds original creation request digests; legacy records without a digest reject request-ID reuse safely.

## Boundaries and limitations

- The ServiceNow adapter has mocked HTTP verification only. The owner reported successful live PATCH tests separately. Verify actual permissions, scope, lifecycle, reference mappings and journal visibility during the approved live milestone.
- Remote intent and readback reconciliation are persisted locally. GET-before-PATCH is a best-effort conflict check. Uncertain operations are retained for reconciliation or manual review; no automatic mutation replay or backend failover.
- Resolution and closure fail closed by default until the trusted verification provider is implemented. Controlled offline tests use persisted evidence fixtures.
- Full agents, workflow orchestration, LLM answer generation, simulated tool execution, approvals, checkpoint recovery and dashboard are future phases.
- Only synthetic data and simulated infrastructure are permitted. Live ServiceNow and Ollama tests require explicit approval and are excluded from the default suite.

## Knowledge retrieval

The repository loads validated articles from `DATASET_PATH/knowledge_base/articles.json`, exposes exact or latest article versions, and filters by category and risk. The in-memory article-level TF-IDF index uses weighted technical terms and cosine similarity. Retrieval accepts a bounded query, optional predicted category, incident ID, limit and correlation ID. Evidence includes article/version, category, title, source section, bounded excerpt, score, rank and corpus/index fingerprints. Changes to the article file or retrieval configuration rebuild the index; invalid reloads fail closed.

| Environment variable | Frozen default |
|---|---|
| RETRIEVAL_TOP_K | 3 (1–10) |
| RETRIEVAL_MIN_SCORE | 0.40 (greater than zero, at most one) |
| RETRIEVAL_CATEGORY_FALLBACK | true |
| RETRIEVAL_CROSS_CATEGORY | true |

The requested limit can reduce the configured maximum. Global retrieval is used for absent or unknown categories. Stronger out-of-category evidence or absent scoped evidence can trigger an explicit fallback. The score is lexical similarity, uncalibrated as a probability. Evidence coverage is advisory and cannot authorise remediation.

```powershell
.venv\Scripts\python.exe -m resolveai check-knowledge
.venv\Scripts\python.exe -m resolveai retrieve --query "VPN tunnel disconnected while local network is reachable" --category vpn_connectivity
.venv\Scripts\python.exe -m resolveai.rag.evaluation
```

The VPN example returns ranked evidence led by KB-tunnel-down version 2. A query such as "zzyzx quux" returns insufficient evidence with reason unknown_vocabulary and an empty evidence list. The CLI writes safe structured retrieval metadata to the configured rotating operational log, omitting query and article contents.

The evaluation command reads only development incident and label files plus the shared knowledge corpus, compares a small fixed configuration grid, and writes [results](docs/phase_03_retrieval_results.json) and [frozen configuration](docs/phase_03_retrieval_config.json). See [the retrieval evaluation report](docs/PHASE_03_RETRIEVAL_EVALUATION.md) for definitions, results and limitations. The accepted data must not be regenerated for this phase. Lexical retrieval is sensitive to shared wording; the synthetic development descriptions often reproduce article titles, and secondary relevant article recall is lower than primary hit rate. Later agents must treat all retrieved text as untrusted evidence.
