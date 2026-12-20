# ResolveAI

Apexon Agentic AI Advance CP06 — IT / Ticket Auto-Resolution Agent.

Phase 02 provides configuration, domain schemas, SQLite storage, interchangeable incident adapter foundations, synthetic data generation and offline contract tests. Infrastructure diagnosis and remediation will operate on simulated state in later phases.

## Local setup

Use the existing Windows virtual environment. The direct dependency inventory in requirements.txt records locally verified versions. The repository root package entry point and pytest source path allow imports without network installation or manual PYTHONPATH.

```powershell
.venv\Scripts\python.exe -m resolveai check-config
.venv\Scripts\python.exe -m resolveai init-db
.venv\Scripts\python.exe -m resolveai generate-data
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
  agents/ workflows/ tools/ rag/  future phase packages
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
- Full agents, workflow orchestration, RAG retrieval, simulated tool execution, approvals, checkpoint recovery and dashboard are future phases.
- Only synthetic data and simulated infrastructure are permitted. Live ServiceNow and Ollama tests require explicit approval and are excluded from the default suite.
