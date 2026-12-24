# ServiceNow end-to-end verification

**Status:** Prepared for explicit owner approval. The demonstration has only been exercised against mocked HTTP.

The harness uses the existing ServiceNow REST adapter and production workflow. Reasoning uses the existing scripted development replies. Infrastructure diagnosis, password reset and verification operate on simulated state in a fresh SQLite database per case. The harness does not call Ollama, register or list existing incidents, delete records, or change instance configuration.

## Approval and preflight

- Approve the HTTPS instance, the least-privilege credential, and exactly two newly created synthetic incidents with the dedicated scope marker. Authorise their correlation-key lookup, GET, POST, PATCH, work notes, synthetic escalation assignment and lifecycle changes. Confirm server-side restrictions prevent reads and writes outside the authorised synthetic scope. Credentials remain in approved local configuration.
- Put the approved `Scope` JSON in `.test-artifacts/servicenow-approved-scope.json`. Use empty `approved_ids` and `SERVICENOW_SCOPE_IDS`. Configure approved `u_` marker and correlation fields and a dedicated synthetic marker value. Confirm `collection_verified`, `create_allowed` and `journal_readable` with the owner. The adapter checks the marker and exact per-case correlation key on collection lookups. It reads individual records through mappings created by this run.
- Supply instance-specific unique codes for `NEW`, `IN_PROGRESS`, `RESOLVED`, `CLOSED` and `ESCALATED`, plus `password_reset`, `S3` impact and `P3` priority. Map the callers from development fixtures `SYN-00-00` and `SYN-00-05` to approved synthetic user records. Map `SYN-escalation` to the approved group. Configure valid `resolve_fields` and `close_fields` and any approved escalation fields. Confirm that instance defaults, business rules and priority calculation round-trip through the same mappings. Confirm the journal readback exposes exactly one occurrence of each event marker and the incident Table API exposes the required returned fields. The harness does not infer or supply production codes.

## Execute after explicit approval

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
