# ServiceNow end-to-end verification

**Status:** PASS for the two-case live ServiceNow developer-instance smoke. The owner ran the original staged continuation, and the final report and both retained SQLite case databases were reviewed offline.

| Synthetic incident | Confirmed ServiceNow readback | Persisted classification | Journal and safety evidence |
| --- | --- | --- | --- |
| INC0010002 | Closed (`7`), closure code `Workaround provided` | Password reset (`access`), S3 (impact `3`), internal P3, remote priority `4` | Four unique verified journal notes, including resolution and closure. One simulated password-reset action passed the trusted `initiate_password_reset-v1` predicate using one post-action observation. Resolution and closure reference the same trusted verification. |
| INC0010003 | On Hold (`3`), mapped to Escalated, assigned to the configured `SYN-escalation` group | Unknown (`inquiry`), S3 (impact `3`), P4 (remote `4`), retained instance defaults | Three unique verified journal notes, including the escalation note. The security gate stopped the case before model calls, tools or remediation. No verification or closure was attempted. |

Both original manifest request IDs match their sole POST intents. All ten remote intents were confirmed with one dispatch each. The first case retained its workflow ID and reconciled the original classification PATCH with one dispatch, with no duplicate notes or simulated action. Both cases passed exact-correlation lookup, and no uncertain writes remained. Active workflow time was 7.567 s and 5.358 s respectively. The first case used four scripted reasoning requests and three tool calls, and the second used neither. The latest complete offline suite passed **599 tests in 168.12 seconds**.

The final local evidence is `classification-recovery-results.json`, the original manifest and the two case SQLite databases under the retained staged run directory. Earlier failed reports are retained as historical evidence. This result is limited to approved synthetic records, scripted reasoning and simulated infrastructure. Server-side least privilege, other lifecycle routes, hard NFR03 deadline compliance and live LLM qualification remain outside this result. A dedicated account with restrictive ACLs remains a production prerequisite.

### Reproducing the instance profile

Use the ignored local scope file and the standard profile with Windows system certificate trust. Set `short_description` to use the `[ResolveAI Synthetic]` ownership prefix and use `correlation_id` for the durable ownership key. Map New → `1`, In Progress → `2`, Escalated → On Hold `3`, Resolved → `6` and Closed → `7`. Map password reset → `access`, unknown → `inquiry`, S3 → impact `3`, P3 → `3` for legacy intent decoding and P4 → `4`. The instance manages remote priority. Set both closure codes to `Workaround provided` with nonempty synthetic notes (resolution used “ResolveAI synthetic verification completed.” and closure used “ResolveAI synthetic incident closed after verification.”). The verified escalation used an empty escalation field map and no `hold_reason`; a different instance can require a configured value. Supply the approved synthetic caller and escalation group references privately. Keep credentials, instance URL, reference IDs and evidence databases out of tracked files.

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

### Continue the recovered original staged run

After separate approval for the remaining writes, `--continue-run` accepts the original staged evidence directory. It reuses the confirmed first binding, original manifest and both request IDs. The first adapter is prohibited from creating an incident. It re-verifies the exact correlation and current ownership, then proceeds to the original marked note. An existing sent or uncertain note is eligible for readback reconciliation only. Missing evidence stops the continuation, with no note replay. The original manifest and failure report are preserved. New results go to `continuation-results.json`.

The supported restart boundary is the first incident's pre-workflow stage. An existing workflow, simulated target, unexpected write intent or second-case database blocks this entry point before further dispatch. Use the existing recovery mechanisms with operator review for a later interruption. A successful first workflow must have trusted resolution and closure evidence before the harness dispatches the original second case. Do not start a fresh smoke as a recovery mechanism.

The original marked note for `INC0010002` was reconciled locally after one exact journal match. Continuation recognises the confirmed intent and matching local note and skips the note write. Standard-field mode verifies subsequent work notes, including lifecycle notes, with a bounded GET of `sys_journal_field`. It filters by the durably owned incident `sys_id`, `element=work_notes` and the exact bracketed operation marker at the start of the entry. The returned entry must also match the complete expected note text exactly. If the journal entry is missing, duplicated, mismatched or inaccessible, the write stays uncertain and is never replayed. The incident Table API snapshot remains the drift baseline and the journal entry identifier is recorded in the local audit. Custom-field mode retains its existing journal readback path. The original probe and In Progress lifecycle note were confirmed live. Resolution, closure and escalation notes still await live verification.

The continuation reached the classification checkpoint. The authorised read-only lookup found `category=access`, `impact=3`, `urgency=3`, `priority=4`, `state=incident_state=2` and `sys_mod_count=3`. The original classification PATCH asked for priority `3`. Standard-field classification now leaves remote priority to the instance. The validated internal priority is stored on the incident and in the classification intent, while the returned remote priority is retained in the ownership snapshot for drift detection.

The same continuation command recognises the original classification failure and saves its new report to `classification-recovery-results.json`. It confirms the original intent only when ownership, category, impact, state, the prior remote priority and the single modification-count increment agree. It resumes at classification using the stored triage result, without replaying creation, the classification PATCH or confirmed notes. A mismatch stops before further writes. The original manifest and both earlier reports are retained. The second incident uses its original unused request ID after verified closure of the first. Offline cases exercise verified closure, On Hold escalation and journal confirmation. The final live result appears above. Other instances may impose different `hold_reason` requirements.

```powershell
$env:INCIDENT_BACKEND = 'servicenow'
$env:SERVICENOW_SCOPE_FILE = '.test-artifacts/servicenow-standard-scope.json'
$env:SERVICENOW_WINDOWS_TRUST = 'true'
$env:RESOLVEAI_LIVE_SERVICENOW = '1'
try {
    .venv\Scripts\python.exe -m resolveai.integrations.live_smoke --confirm-synthetic-servicenow --confirm-isolated-developer-instance --continue-run '.test-artifacts/live-servicenow-a6aa4b53-6a59-41d1-80cb-18f488f371a4'
    $smokeExit = $LASTEXITCODE
} finally {
    Remove-Item Env:RESOLVEAI_LIVE_SERVICENOW -ErrorAction SilentlyContinue
}
$smokeExit
```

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

Following creation recovery and the in-place continuation change, the focused ServiceNow and workflow regression suite passed **147 tests in 41.90 seconds**. Mocked continuation preserved the original files and request IDs, avoided a second POST for the recovered incident, and reconciled a committed-but-timed-out work note without another PATCH. The live continuation has not been executed.

After adding scoped journal-table confirmation, **151 focused offline tests passed in 53.19 seconds**. Coverage includes lifecycle notes, successful exact journal readback, missing and duplicate entries, HTTP 403, recovery without another mutation, and continuation from the already confirmed probe note. The historical failure report was retained and the revised continuation was not executed live.

After the instance-managed priority correction, the complete offline suite passed **599 tests in 168.12 seconds**. Mocked recovery confirms the original classification intent, retains internal `P3` and remote `4`, and resumes without redispatch. Tests cover a restart after local confirmation, category and impact mismatches, an unexpected modification count, state disagreement, verified closure and the second case's security escalation. No live continuation was executed.
