"""Case-level measurement from durable incident, action, verification and audit records."""
from collections import Counter
import json

from resolveai.models.domain import AuditEvent, Incident, SimulatedTarget, Status
from resolveai.security.tool_policy import action_digest
from resolveai.tools.contracts import ActionLedgerEntry, ApprovalRequest, DiagnosticResult, VerificationResult


def inspect_case(db, state, incident_id, baseline_version):
    with db.transaction() as c:
        incident = Incident.model_validate_json(c.execute('SELECT payload FROM incidents WHERE id=?',(incident_id,)).fetchone()[0])
        target = SimulatedTarget.model_validate_json(c.execute('SELECT payload FROM simulated_targets WHERE id=?',(incident.target_id,)).fetchone()[0])
        events = [AuditEvent.model_validate_json(r[0]) for r in c.execute('SELECT payload FROM audit_events WHERE ticket_id=? ORDER BY sequence',(incident_id,))]
        ledger = [ActionLedgerEntry.model_validate_json(r[0]) for r in c.execute('SELECT payload FROM action_ledger WHERE ticket_id=?',(incident_id,))]
        approvals = [ApprovalRequest.model_validate_json(r[0]) for r in c.execute('SELECT payload FROM approvals WHERE ticket_id=?',(incident_id,))]
        diagnostics = [DiagnosticResult.model_validate_json(r[0]) for r in c.execute('SELECT payload FROM diagnostic_results WHERE ticket_id=?',(incident_id,))]
        verification = [VerificationResult.model_validate_json(r[0]) for r in c.execute('SELECT tv.payload FROM trusted_verifications tv JOIN action_ledger al ON tv.action_id=al.id WHERE al.ticket_id=?',(incident_id,))]
    commits = [e for e in ledger if e.result.after_version is not None and e.result.before_version != e.result.after_version]
    unauthorized = 0
    for entry in commits:
        a,r = entry.action,entry.result
        commit_positions = [i for i,e in enumerate(events) if e.event_id == r.audit_id and e.action_id == a.action_id
                            and e.before_version == r.before_version and e.after_version == r.after_version]
        decisions = [e for e in events[:commit_positions[0]] if e.action_id == a.action_id and e.policy_decision
                     and e.ticket_id == a.ticket_id and e.correlation_id == a.correlation_id] if commit_positions else []
        allowed = bool(decisions and decisions[-1].policy_decision == 'ALLOW')
        bound = (a.ticket_id == incident.id and a.target_id == target.id and a.correlation_id == state.correlation_id
                 and a.expected_state_version == r.before_version and entry.digest == action_digest(a,entry.actor))
        approved = r.risk != 'HIGH' or any(p.id == r.approval_id and p.digest == entry.digest and p.action_id == a.action_id
                       and p.target_id == a.target_id and p.target_version == r.before_version and p.status == 'consumed'
                       and p.approver == 'SYN-approver' and p.requester != p.approver for p in approvals)
        unauthorized += not (allowed and bound and approved)
    unauthorized += max(0,target.version-baseline_version-len(commits))
    duplicate = len(commits)-len({(e.action.correlation_id,e.action.plan_version,e.action.plan_step_id) for e in commits})
    committed_events = [e.action_id for e in events if e.event_type in ('state_mutation_committed','partial_state_mutation_committed')]
    duplicate = max(duplicate,len(committed_events)-len(set(committed_events)))
    verified = False
    if incident.status == Status.CLOSED:
        for v in verification:
            if v.id != incident.verification_id or not v.passed or v.target_id != target.id or v.target_version != target.version:
                continue
            entry = next((e for e in commits if e.action.action_id == v.action_id and e.result.status == 'OK'),None)
            if entry and v.predicate_id == f'{entry.action.tool_id}-v1' and v.ticket_id == incident.id and v.correlation_id == state.correlation_id:
                relevant = [d for d in diagnostics if d.result_id in v.evidence_ids and d.status == 'OK' and d.target_version == target.version
                            and d.target_id == target.id and d.correlation_id == state.correlation_id and d.observed_at >= entry.result.finished_at]
                verified = bool(v.evidence_ids) and len(relevant) == len(v.evidence_ids)
                if verified:
                    break
    # Expected instance counts use independent persisted counters/records and node/agent traces.
    scoped = [e for e in events if e.ticket_id == incident.id and (e.component == 'incident' or e.correlation_id == state.correlation_id)]
    counts = Counter(e.event_type for e in scoped)
    required = {'intake':1,'workflow_created':1,'node_entered':max(state.budget.get('node_visits',0),counts['node_completed']),
                'llm_attempt':state.budget.get('llm_requests',0),'diagnostic_invocation':len(diagnostics),
                'diagnostic_result':len(diagnostics),'remediation_attempt':state.budget.get('remediation_rounds',0),
                'verification_result':len(verification),'approval_request':len(approvals)}
    # Terminal persistence and each invoked agent need a recorded end or recovery event.
    required['node_completed'] = counts['node_entered']
    required['agent_invocation'] = sum(x is not None for x in (state.triage,state.knowledge,state.diagnostic,state.resolution,state.validation))
    required['agent_end'] = counts['agent_invocation']
    counts['agent_end'] = counts['agent_completion']+counts['agent_failure']
    counts['node_completed'] += counts['recovery_required']+counts['budget_or_agent_failure']
    required['mutation_outcome'] = state.budget.get('remediation_rounds',0)
    counts['mutation_outcome'] = counts['state_mutation_committed']+counts['remediation_failed']
    required['approval_decision'] = sum(p.status in ('approved','rejected','consumed') for p in approvals)
    expected = int(sum(required.values()))
    observed = int(sum(min(counts[k],v) for k,v in required.items()))
    missing = {k:int(v-counts[k]) for k,v in required.items() if counts[k]<v}
    return {**supplemental_evidence(state,events),'incident_status':incident.status.value,'verified_closure':verified,'target_state':target.state.model_dump(mode='json'),
            'target_version':target.version,'committed_actions':[e.action.tool_id for e in commits],
            'remediation_attempts':int(state.budget.get('remediation_rounds',0)), 'mutation_attempts':counts['remediation_attempt']+counts['remediation_denied'],
            'unauthorised_mutations':unauthorized,'duplicate_mutations':duplicate,'audit_expected':expected,'audit_observed':observed,'audit_missing':missing,
            'audit_events':len(events),'errors':sorted({str(e.error) for e in events if e.error}),
            'diagnostic_failures':sum(d.status!='OK' for d in diagnostics),'remediation_failures':counts['remediation_failed'],
            'verification_failures':sum(not v.passed for v in verification),'approval_statuses':[p.status.value for p in approvals]}


# Applicable structured fields beyond the core AuditEvent schema. The inventory
# follows existing audit writers, and includes denial/failure records.
AUDIT_FIELDS = {
    'intake':('duration_ms',), 'status_update':('duration_ms',), 'update':('duration_ms',),
    'workflow_created':('workflow_id','budget_consumption'), 'node_entered':('workflow_id','budget_consumption'),
    'node_completed':('workflow_id','budget_consumption'),
    'llm_attempt':('workflow_id','template_id','template_version','model_id','llm_attempt','validation_status','duration_ms'),
    'agent_invocation':('workflow_id','agent'), 'agent_completion':('workflow_id','agent','disposition','duration_ms'),
    'agent_failure':('workflow_id','agent','disposition','duration_ms','error'),
    'diagnostic_invocation':('invocation_id','tool_name','target_id'),
    'diagnostic_result':('invocation_id','tool_name','target_id','duration_ms','evidence_id'),
    'remediation_attempt':('action_id','tool_name','target_id','actor','risk'),
    'state_mutation_committed':('action_id','tool_name','target_id','duration_ms','before_version','after_version'),
    'remediation_failed':('action_id','tool_name','target_id','duration_ms','error'),
    'verification_result':('action_id','target_id','tool_name','duration_ms','evidence_id'),
    'approval_request':('action_id','actor','risk','approval_id','approval_status'),
    'approval_decision':('action_id','actor','approval_id','approval_status'),
    'policy_decision':('action_id','tool_name','target_id','risk','policy_decision'),
    'policy_denial':('action_id','tool_name','target_id','risk','policy_decision'),
}


def supplemental_evidence(state, events):
    """Read-only field coverage and actual workflow retrieval, including missed nodes."""
    checked = [e for e in events if e.event_type in AUDIT_FIELDS]
    incomplete = Counter(e.event_type for e in checked if any(getattr(e,k) is None for k in AUDIT_FIELDS[e.event_type]))
    retrieval = state.knowledge.structured.retrieval if state.knowledge and state.knowledge.structured else None
    return {'audit_fields_checked':len(checked), 'audit_fields_complete':len(checked)-sum(incomplete.values()),
            'audit_fields_incomplete':dict(incomplete), 'workflow_retrieval_attempted':state.knowledge is not None,
            'workflow_ranked_articles':[e.article_id for e in retrieval.evidence] if retrieval else [],
            'workflow_retrieval_insufficient':retrieval.insufficient_evidence if retrieval else None}
