# ResolveAI user guide

**Apexon CP06 · CoP Advance · Windows PowerShell**

Use synthetic incidents only. ResolveAI can create and update scoped incident records in an approved ServiceNow developer instance. All diagnostics and remediation use simulated state. For a reproducible offline demonstration, select SQLite and scripted reasoning.

## Prepare the workspace

Open PowerShell in the workspace root. Use the existing virtual environment. The commands below require no administrator privileges, WSL, Docker or new packages.

```powershell
Test-Path .venv\Scripts\python.exe
.venv\Scripts\python.exe --version
.venv\Scripts\python.exe scripts\check_environment.py
.venv\Scripts\python.exe -m resolveai check-knowledge
```

The first command should print `True`. Keep the approved local `.env` if present. Use [the environment template](../.env.example) to identify supported keys. The launcher resolves configuration from the local file and process environment. Explicit PowerShell environment settings take precedence. Keep secrets, approved instance values and completed scope manifests in ignored local files or approved secret storage. Keep the dataset and frozen retrieval settings as provided.

## Launch the offline dashboard

```powershell
$env:INCIDENT_BACKEND = 'sqlite'
$env:SIMULATION_MODE = 'true'
$env:RESOLVEAI_UI_MODE = 'scripted'
$env:RESOLVEAI_UI_DB = '.test-artifacts/dashboard-demo.sqlite3'
$env:STREAMLIT_BROWSER_GATHER_USAGE_STATS = 'false'
.venv\Scripts\python.exe -m streamlit run app/dashboard.py --server.address 127.0.0.1 --server.port 8501 --server.headless true
```

Visit `http://127.0.0.1:8501` in your browser. The sidebar shows the backend, model mode and active simulation. The SQLite database persists between launches. Use a new workspace-relative filename for an empty demonstration, and retain the previous file when it contains evidence you need. Stop the server with **Ctrl+C**.

| Reasoning mode | Use |
| --- | --- |
| `scripted` | Offline demonstration using six supported fixture workflows. Keep the fixture text unchanged to start them. Other supported intake scenarios can be saved for review. |
| `disabled` | Intake and review with model execution disabled. |
| `live` | Actual responses from configured Ollama. Requires separate approval, an environment opt-in, sidebar confirmation and an explicit workflow action. |

## Use the seven pages

| Page | What to do |
| --- | --- |
| **Operations overview** | Review current incident counts, workflow activity and outcomes. A new database has an empty state. Closure and auto-resolution rates use visible incidents as the denominator. The auto-resolved count requires verified closure without an approval request. |
| **Create incident** | Choose a **Demonstration scenario**, review the short and detailed descriptions, optionally select **Start workflow after creation**, then choose **Create incident**. The scenario provides the synthetic target. Choose **New submission** before intentionally creating another ticket. |
| **Incident management** | Search or filter by status, category and priority, then choose a ticket. Review its workflow and work notes. Use **Start workflow** for an eligible incident, **Submit clarification** for a requested synthetic fact, or **Resume workflow** after a decision or recovery. On verified closed tickets, optionally submit a 1–5 resolution quality score. |
| **Agent timeline** | Select the incident and inspect stages, decisions, retrieval citations, tool outcomes, budgets, approval and verification. Refresh to read persisted evidence. |
| **Approval centre** | Select a pending request and inspect the exact action, target, risk, evidence and expiry. Confirm the binding before choosing **Approve**, or choose **Reject**. Return to **Incident management** to resume. A decision alone makes no simulated change. |
| **Knowledge explorer** | Filter and open an article by category or ID. Enter a synthetic query, optionally choose a predicted category and select **Retrieve evidence**. Scores reflect retrieval relevance. |
| **Evaluation analytics** | Use **Benchmark run** to select **Original benchmark**, **Offline requalification**, **Limited live benchmark** or **Final live benchmark**. Review targets, denominators, confusion matrix, conditional retrieval accuracy, outcomes and latency. The scripted reports measure an emulator, and the live reports cover the same previously examined 20-case subset. |

For a short demonstration, submit **Routine password expiry**, run it and inspect its verified closure. Submit **Approval-required password reset**, review the pending action, approve or reject as the synthetic approver, then resume from Incident management. Use **Contradictory account lockout** to show escalation. The scripted clarification fixture demonstrates a waiting workflow and a validated follow-up. Application-level identities `SYN-analyst` and `SYN-approver` represent synthetic roles in a local demonstration.

## Enable the live model after approval

Set `OLLAMA_BASE_URL` and `OLLAMA_MODEL=llama3.2` in approved local configuration. Keep SQLite for isolated reasoning verification. In the launch shell, set:

```powershell
$env:INCIDENT_BACKEND = 'sqlite'
$env:RESOLVEAI_UI_MODE = 'live'
$env:RESOLVEAI_LIVE_OLLAMA = '1'
```

Run the same Streamlit launch command, then select **Confirm synthetic live Ollama execution** in the sidebar and explicitly start an approved workflow. Use a dedicated evidence database. The frozen benchmark protocol is documented separately and is not started from the dashboard. Live results can vary, and the final benchmark missed its classification, resolution and audit targets. [Benchmark plan](PHASE_08_LIVE_BENCHMARK_PLAN.md) · [Final live benchmark](PHASE_08_FINAL_LIVE_BENCHMARK_REPORT.md)

## Configure ServiceNow safely after approval

Use the [ServiceNow verification guide](SERVICENOW_LIVE_VERIFICATION.md) for the approved incident scope, mappings, commands and readback procedure. Start with scripted reasoning so the only remote integration in use is ServiceNow.

1. Confirm the approved developer instance, operation scope and synthetic caller and group references. Configure `SERVICENOW_INSTANCE_URL` privately as the approved HTTPS origin. Configure either both `SERVICENOW_USERNAME` and `SERVICENOW_PASSWORD`, or `SERVICENOW_TOKEN`. Keep credentials and the completed scope file out of Git.
2. Set `SERVICENOW_SCOPE_FILE` to the ignored local JSON. For the verified standard-field staged path, use the [standard scope template](servicenow-standard-scope.example.json), preserve empty `approved_ids` and `SERVICENOW_SCOPE_IDS`, and privately supply approved references. Use the fixed synthetic title prefix, exact correlation ownership and verified lifecycle mappings. Leave confirmation flags as recorded for staged verification. Treat priority as instance-managed for standard-field records.
3. Keep TLS and hostname checks enabled. Use `SERVICENOW_WINDOWS_TRUST=true` where the approved certificate chain uses Windows system roots. Stop on trust or scope errors and consult the verification guide.
4. For staged standard-field verification, use the dedicated approved smoke procedure. That mode deliberately blocks broad listing, so the create-only smoke and the dashboard's remote browsing have different scopes. For separately authorised dashboard access with a supported scope, set `INCIDENT_BACKEND=servicenow` and `RESOLVEAI_UI_REMOTE=1` and choose **Connect approved synthetic scope**. Launch and connect only within the approved scope. The live model requires its separate opt-in.
5. Preserve the original database, request IDs and run manifest for uncertain writes. Use the documented reconciliation procedure before any continuation. Starting a fresh run creates a new request plan and needs separate authorisation.

The developer-instance smoke passed verified closure and safe escalation. Production-grade authentication, least-privilege ACLs and broader lifecycle coverage need separate verification.

## Troubleshooting and evidence

- **Missing package or virtual environment:** Stop after the local environment check and confirm the approved workspace environment.
- **Knowledge validation failure:** Verify the original local dataset and frozen index settings. Avoid changing the retrieval threshold to get past a failed check.
- **Workflow cannot start:** Check the sidebar mode and fixture eligibility. Scripted execution requires unchanged supported fixture text. A terminal workflow cannot start again.
- **Pending or failed workflow:** Review Agent timeline and Work notes, then use the applicable clarification, approval or recovery procedure. Workflow calls are synchronous, so a request can hold the Streamlit spinner until it returns.
- **Unavailable benchmark panel:** Check the published artifacts under `docs/`. Review the original evidence files without starting a benchmark run.
- **After live work:** Stop Streamlit and remove opt-in variables from the launch shell before using a new offline session.

```powershell
Remove-Item Env:RESOLVEAI_LIVE_OLLAMA, Env:RESOLVEAI_UI_REMOTE -ErrorAction SilentlyContinue
```

NFR03 deadline compliance remains partial. The owner deferred strict synchronous enforcement for the capstone demonstration, and some synchronous operations can finish after the remaining budget. [Final project report](FINAL_PROJECT_REPORT.md)
