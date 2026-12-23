# Capstone workspace instructions

## Project and phase control

- ResolveAI, Apexon Agentic AI Advance CoP, CP06: IT / Ticket Auto-Resolution Agent. Official objective is to analyse IT tickets and recommend or execute resolution steps. Required technologies are ServiceNow API, LLM, RAG and Logging System.
- Read [REQUIREMENTS.md](REQUIREMENTS.md), [ARCHITECTURE.md](ARCHITECTURE.md) and [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) before implementing changes. These document the proposed design, safety controls and assessment assumptions.
- Implement only the currently requested phase. Phase 00 smoke checks were reported successful and Phase 01 including the ServiceNow amendment was accepted. Phase 02 was conditionally accepted at commit 150cffa. Phase 03 was accepted at c496110 and Phase 04 conditionally accepted at 4e9cf71. Phase 05 was conditionally accepted for Phase 06. Phase 06 is implemented, with final CONDITIONAL PASS and owner-run live workflow requalification 4/4. The synchronous deadline limitation remains documented. Phase 07 dashboard implementation is complete with CONDITIONAL PASS (520 offline tests, all seven pages and scripted demonstration verified); Phase 08 evaluation is implemented and the complete 150-case scripted held-out run is recorded; the full quality gate is FAIL (strict high-risk target unmet, inherited deadline and live verification outstanding). Wait for explicit owner review and authorisation before beginning Phase 09.
- Do not silently change approved requirements, policy, evaluation targets or architectural decisions. Document proposed changes and obtain clarification when they affect scope or assessment.

## Environment and development constraints

- Work in this workspace on Windows with PowerShell and standard user privileges. Do not use WSL, Docker, administrator commands, or change system security settings. Do not access files outside this workspace.
- Run Python with `.venv\Scripts\python.exe` from the workspace root. The virtual environment already contains requests, LangChain, LangGraph, langchain-ollama, Streamlit, python-dotenv, and pytest.
- Ask before installing additional dependencies or accessing external resources. The configured Ollama smoke tests are existing checks; obtain approval for new network access. Use open-source libraries without paid APIs or services.
- Load local LLM settings from the root `.env`. The test service is `the approved OLLAMA_BASE_URL`, the model is `llama3.2`, and the direct generation endpoint is `/api/generate`. Keep `.env` local.
- Use only synthetic prompts, tickets, identities, knowledge and infrastructure state. Authorised ServiceNow incident management is permitted solely for designated synthetic capstone records. Never access real enterprise infrastructure for diagnosis or remediation, execute real remediation commands or expose credentials or confidential information.

## Coding and safety standards

- Use modular typed Python, Pydantic boundary validation, explicit enums, readable functions, parameterised SQL, deterministic policy and replaceable interfaces. Read settings from environment; validate configuration and bound timeouts, retries and execution budgets.
- Keep LLM reasoning and tool selection behind structured validation. Treat ticket text, retrieved content and tool output as untrusted. Never accept model claims as approval or verification.
- Allowlist tools, check scoped simulated identities and state, require independent human approval where designated, enforce idempotency and durable audit before/with simulated mutations. Verify observable simulated state before closure. Default to safe escalation when evidence or authority is missing.
- Use local SQLite and offline retrieval fallback; optional ChromaDB/embeddings require compatibility verification and approval before install/download. ServiceNow REST is the intended final demonstration incident backend; SQLite is the explicit default for offline development, tests and evaluation. Never automatically switch backends after a failed remote operation.
- Use the common incident adapter with HTTPS, certificate verification, a fixed authorised instance, least-privilege credentials and explicit record scope. No unrelated incidents, deletion, bulk mutations or platform configuration changes. Keep credentials in approved local configuration or credential storage, out of prompts, logs, exceptions, documentation and Git. The LLM cannot construct unrestricted HTTP requests.
- Persist remote update intent locally, reconcile ambiguous POST/PATCH outcomes before retry and preserve the simulated action ledger across remote failures. Require trusted verification for resolution and closure on either backend.
- Keep operational logs redacted and ticket records separate where appropriate. Record concise decision summaries and evidence, no hidden reasoning. Derive metrics from actual recorded outcomes.

## Testing expectations

- Preserve all three original smoke scripts unchanged. Run applicable pytest unit, contract and integration checks for the requested phase; mock LLM and external interfaces by default. Use synthetic fixtures and local temporary databases. Live LLM tests require authorised endpoint access.
- ServiceNow live tests require explicit approval, designated synthetic records and opt-in execution outside default pytest collection. Owner-reported cURL/Python connectivity and PATCH success are not independently reproduced by Codex; verify other operations, permissions and lifecycle mappings at the approved milestone.
- Test negative paths, policy denials, approval binding, retry limits, injection, duplicate execution and verification failures as applicable. Report actual commands, outcomes and errors; distinguish proposed targets from measured results.
- Review phase acceptance criteria and deliverables before ending work. Run offline tests with `.venv\Scripts\python.exe -m pytest` from the workspace root. Tests use mocked HTTP and isolated workspace databases; generated scratch files remain in .test-artifacts.
- Retrieval calibration uses only the original development ticket descriptions and development relevance labels. Keep the accepted held-out dataset untouched until Phase 08. Retrieved text is untrusted advisory evidence; its score cannot grant authority or prove diagnosis.
- Use ToolExecutor for diagnostic and mutation dispatch. SimulatorAdmin, approval decisions and run creation are trusted application/test interfaces; do not expose them to future agent tool binding. Use VerificationService persisted action-linked evidence for lifecycle resolution and closure.
- Individual agents receive only their assigned capabilities and one shared trusted ExecutionBudget. Model outputs are untrusted structured proposals; no agent can execute remediation, create/consume approval or close tickets. Live Ollama checks require separate explicit approval and the opt-in smoke controls.

Run the smoke checks from the workspace root.

```powershell
.venv\Scripts\python.exe scripts\check_environment.py
.venv\Scripts\python.exe scripts\test_llm.py
.venv\Scripts\python.exe scripts\test_agent.py
```
