# ServiceNow end-to-end verification

**Status:** Prepared for explicit owner approval. The demonstration has only been exercised against mocked HTTP.

The harness uses the existing ServiceNow REST adapter and production workflow. Reasoning uses the existing scripted development replies. Infrastructure diagnosis, password reset and verification operate on simulated state in a fresh SQLite database per case. The harness does not call Ollama, register or list existing incidents, delete records, or change instance configuration.

## Approval and preflight

- Approve the HTTPS instance, the least-privilege credential, and exactly two newly created synthetic incidents with the dedicated scope marker. Authorise their correlation-key lookup, GET, POST, PATCH, work notes, synthetic escalation assignment and lifecycle changes. Confirm server-side restrictions prevent reads and writes outside the authorised synthetic scope. Credentials remain in approved local configuration.
- Put the approved `Scope` JSON in `.test-artifacts/servicenow-approved-scope.json`. Use empty `approved_ids` and `SERVICENOW_SCOPE_IDS`. Configure approved `u_` marker and correlation fields and a dedicated synthetic marker value. Confirm `collection_verified`, `create_allowed` and `journal_readable` with the owner. The adapter checks the marker and exact per-case correlation key on collection lookups. It reads individual records through mappings created by this run.
- Supply instance-specific unique codes for `NEW`, `IN_PROGRESS`, `RESOLVED`, `CLOSED` and `ESCALATED`, plus `password_reset`, `S3` impact and `P3` priority. Map the callers from development fixtures `SYN-00-00` and `SYN-00-05` to approved synthetic user records. Map `SYN-escalation` to the approved group. Configure valid `resolve_fields` and `close_fields` and any approved escalation fields. Confirm that instance defaults, business rules and priority calculation round-trip through the same mappings. Confirm the journal readback exposes exactly one occurrence of each event marker and the incident Table API exposes the required returned fields. The harness does not infer or supply production codes.

## Execute after explicit approval

### Standard-field developer instance option

The separate `standard_create_only` mode uses standard `correlation_id` and the fixed `[ResolveAI Synthetic] ` short-description prefix. It disables registration and broad listing. Copy [the standard scope template](servicenow-standard-scope.example.json) to a **new ignored local** file such as `.test-artifacts/servicenow-standard-scope.json`. Keep `approved_ids` and `SERVICENOW_SCOPE_IDS` empty. The template intentionally has blank reference IDs and disabled confirmation flags.

- Provision or designate the active synthetic caller `SYN-person-00` and group `SYN-escalation`. Fill only their approved `sys_id` values in the local template. Confirm server-side access restrictions and approval for exactly the new synthetic incidents before enabling collection, creation and journal readback. An exact correlation query and prefix constrain the adapter. Server-side instance permissions remain a separate requirement.
- The template uses discovered mappings `NEW=1`, `IN_PROGRESS=2`, `ESCALATED=3` (On Hold), `RESOLVED=6`, `CLOSED=7`, category `access`, impact `3` and priority `3`. Confirm that the instance permits those writes and preserves the expected values on readback. Any nonempty category, impact or priority populated by an instance default must also have an approved mapping. Unmapped defaults fail closed. Confirm the chosen closure code and notes and any required `hold_reason` for the escalation path. Approval and clarification waits have no status mapping in this mode.
- The adapter generates and persists a namespaced random correlation key before dispatch. A matching record before an initial POST is a collision. Pending unsent intents require review. A dispatched uncertain create can only be reconciled by exactly one matching marked record and confirmed desired fields on the original instance. Later mutations require the confirmed POST's correlation, `sys_id`, number and original instance binding, plus an unchanged readback snapshot. Retain the original SQLite evidence for recovery. An externally controlled credential can still change a record between precondition read and PATCH because this adapter has no verified atomic conditional PATCH contract.
- On Hold represents internal escalation only with matching approved assignment and exact escalation work-note evidence. External On Hold or missing readback fails closed. Resolved and Closed retain the existing trusted verification gate. Neither the SQLite-only backend nor the custom-field ServiceNow mode changes its lifecycle rules.
- On Windows set `SERVICENOW_WINDOWS_TRUST=true` for this smoke if the approved trust roots are in the Windows trust stores. The origin-scoped Requests adapter uses a standard-library TLS context with certificate and hostname verification. Default trust remains available by leaving the setting `false`. Requests stays direct with redirects and environment proxies disabled. The new Requests trust path has been tested offline and still needs approved live verification on the configured instance.

After approval use the command below with `SERVICENOW_SCOPE_FILE` set to the completed standard-mode file and, if needed, `$env:SERVICENOW_WINDOWS_TRUST = 'true'`. Leave the existing custom-mode scope file untouched.

### Live command

**Staged developer verification.** The owner accepts a development-only exception for broad credential permissions, contingent on confirming that the configured instance is isolated and authorised for synthetic testing. This exception does not verify server-side least privilege or qualify the credential for production. Use the standard-field scope with its two approved synthetic references and empty existing incident IDs. Leave the saved `collection_verified`, `create_allowed` and `journal_readable` flags as recorded. The staged path does not edit the scope file.

The staged run stores exactly two planned request IDs in `run_manifest.json` before dispatch. Each case uses its own SQLite database. A run-bound adapter allows an exact lookup for its planned create intent, verifies positive lookup against confirmed ownership, and then permits one marked note on that owned ticket. Exact journal readback must succeed before workflow execution. Results record the observed proofs separately from the unverified server-side ACLs. Any failure stops the run before proceeding further. Preserve the artifacts and request IDs for recovery. A fresh run creates a new plan and requires renewed approval if it could exceed the two-incident allowance.

After confirming the instance isolation, from the workspace root in PowerShell:

```powershell
$env:INCIDENT_BACKEND = 'servicenow'
$env:SERVICENOW_SCOPE_FILE = '.test-artifacts/servicenow-standard-scope.json'
$env:SERVICENOW_WINDOWS_TRUST = 'true'
$env:RESOLVEAI_LIVE_SERVICENOW = '1'
try {
    .venv\Scripts\python.exe -m resolveai.integrations.live_smoke --confirm-synthetic-servicenow --staged --confirm-isolated-developer-instance
    $smokeExit = $LASTEXITCODE
} finally {
    Remove-Item Env:RESOLVEAI_LIVE_SERVICENOW -ErrorAction SilentlyContinue
}
$smokeExit
```

For production, replace the admin credential with a dedicated integration account. Configure restrictive ServiceNow table, row and field ACLs for only the necessary scoped create, exact-key lookup, readback, notes and lifecycle updates. Verify that unrelated incidents and configuration remain inaccessible, together with negative permission tests. The owner exception is limited to the isolated capstone developer instance.

### Ordinary smoke command

From the workspace root in Windows PowerShell, with the approved local ServiceNow credentials and instance URL already configured. Ensure `SERVICENOW_SCOPE_IDS` is also empty in `.env`, since Windows PowerShell can remove an environment variable when assigned an empty string.

```powershell
$env:INCIDENT_BACKEND = 'servicenow'
$env:SERVICENOW_SCOPE_IDS = ''
$env:SERVICENOW_SCOPE_FILE = '.test-artifacts/servicenow-approved-scope.json'
$env:RESOLVEAI_LIVE_SERVICENOW = '1'
try {
    .venv\Scripts\python.exe -m resolveai.integrations.live_smoke --confirm-synthetic-servicenow
    $smokeExit = $LASTEXITCODE
} finally {
    Remove-Item Env:RESOLVEAI_LIVE_SERVICENOW -ErrorAction SilentlyContinue
}
$smokeExit
```

Exit `0` requires both cases to pass. Exit `1` indicates a blocked or unsuccessful run. Exit `2` indicates missing opt-in. Results and per-case SQLite evidence are retained under `.test-artifacts/live-servicenow-<uuid>/`. The local evidence records request and incident identifiers, confirmed transitions, work-note confirmation, workflow status and budgets. The CLI does not print credentials or endpoint addresses. Verify the result before any further dispatch. On an uncertain mutation or incomplete workflow, preserve the same SQLite database and request key. Inspect the local intents and use the existing controlled reconciliation flow under separate authorisation. A fresh smoke run would allocate new request IDs and could create additional records.

## Expected evidence

| Case | Expected ServiceNow and workflow evidence |
|---|---|
| Verified resolution | One scoped incident is created and retrieved. The duplicate create returns the same incident. The explicit work note is confirmed. Readback proves `NEW → IN_PROGRESS → RESOLVED → CLOSED`. One simulated password reset is followed by trusted verification bound to that action and incident. |
| Safe escalation | A separate scoped incident and note are confirmed. Readback proves `NEW → IN_PROGRESS → ESCALATED` with the approved group. The synthetic injection is rejected before scripted model dispatch, diagnostic tools or remediation. |

The harness stops after the first unsuccessful case. A failed readback, duplicate journal marker, permission block, unmapped state, or uncertain outstanding mutation affects qualification. The smoke demonstrates the selected integration paths and does not establish approval-path or live model qualification. Mandatory NFR03 remains partially satisfied under the owner-approved synchronous deadline deferral. The historical live LLM benchmark and development smoke retain their failed verdicts. Further LLM optimisation remains a future improvement.

## Offline verification

The smoke, adapter and workflow regression suites passed **123 tests in 40.89 seconds** using mocked HTTP. A final smoke-only run passed **4 tests in 1.83 seconds**, covering both end-to-end paths, an uncertain work-note timeout without replay, refusal to use an existing incident scope and both opt-in controls. Live instance permissions, business rules, mappings and journal visibility await authorised verification.

After adding standard-field mode and Windows trust, the combined standard, smoke, adapter and workflow suites passed **138 tests in 32.66 seconds**. They cover both mocked lifecycle paths, exact-correlation recovery after an ambiguous POST, collision refusal, marker and identity drift, revocation, missing ownership evidence, duplicate notes, missing escalation note, absence of trusted resolution evidence, and Requests TLS option and origin guards.

The full offline suite passed **579 tests in 129.94 seconds**, with zero failures, skips or errors. A separate no-request check confirmed that the mounted Requests connection pool uses the Windows SSL context with certificate and hostname verification enabled. TLS negotiation against the configured ServiceNow endpoint was outside this offline verification.

After adding staged developer verification, the focused mocked suite passed **143 tests in 49.39 seconds**. New cases verify both staged workflows, refusal to proceed when lookup or journal proof is missing, the normal smoke gates, and the isolation opt-in. Successful mocked evidence does not verify ServiceNow ACLs or the developer instance's write behaviour.

The full offline regression suite passed **584 tests in 205.98 seconds**. No failures, skips or errors were reported. No live requests were made in this verification cycle.
