from resolveai.agents.demo import scripted_replies
from resolveai.agents.gateway import ScriptedTransport
from resolveai.tools.demo import load_development_fixture
from resolveai.storage.database import Database
from resolveai.integrations.sqlite_adapter import SQLiteIncidentAdapter
from resolveai.tools.simulator import SimulatorAdmin
from resolveai.workflows.service import WorkflowService
from resolveai.workflows.contracts import StartWorkflow
from resolveai.models.domain import Status


def test_routine_workflow(tmp_path):
    db = Database(tmp_path / 'workflow.sqlite3')
    adapter = SQLiteIncidentAdapter(db)
    ticket_input, fixture = load_development_fixture('SYN-00-00')
    ticket = adapter.create_incident(ticket_input, fixture.ticket_id)
    SimulatorAdmin(db).initialize_fixture(ticket.id, fixture)
    service = WorkflowService(db, ScriptedTransport(scripted_replies()))
    state = service.start(StartWorkflow(ticket_id=ticket.id))
    assert state.incident_status == Status.CLOSED, state.model_dump()
import pytest
from resolveai.agents.demo import triage_reply
from resolveai.config.settings import Settings
from resolveai.workflows.contracts import ResumeWorkflow, ApprovalSubmission, Clarification, Stage, RunStatus
from resolveai.storage.database import Conflict, Denied


def setup_workflow(tmp_path, fixture_id='SYN-00-00', replies=None, settings=None, fault=None):
    db = Database(tmp_path / 'workflow.sqlite3')
    adapter = SQLiteIncidentAdapter(db)
    ticket_input, fixture = load_development_fixture(fixture_id)
    ticket = adapter.create_incident(ticket_input, fixture.ticket_id)
    SimulatorAdmin(db).initialize_fixture(ticket.id, fixture)
    service = WorkflowService(db, ScriptedTransport(scripted_replies() if replies is None else replies), settings, fault=fault)
    return db, ticket, service


def resume_request(state):
    return ResumeWorkflow(workflow_id=state.id, expected_version=state.version)


def test_recover_committed_action(tmp_path):
    def crash(stage):
        if stage == Stage.EXECUTE:
            raise RuntimeError('synthetic interruption')
    db, ticket, service = setup_workflow(tmp_path, fault=crash)
    state = service.start(StartWorkflow(ticket_id=ticket.id))
    assert state.status == RunStatus.RECOVERY
    before = state.budget.copy()
    restarted = WorkflowService(Database(db.path), ScriptedTransport([]))
    state = restarted.recover(resume_request(state))
    assert state.incident_status == Status.CLOSED, state.failure
    assert state.budget['llm_requests'] == before['llm_requests'] == 4
    assert state.budget['remediation_rounds'] == 1
    assert state.budget['node_visits'] > before['node_visits']
    with db.transaction() as c:
        assert c.execute('SELECT COUNT(*) FROM action_ledger').fetchone()[0] == 1
    assert restarted.resume(resume_request(state)).version == state.version
    assert restarted.start(StartWorkflow(ticket_id=ticket.id)).id == state.id


@pytest.mark.parametrize('approve', [True, False])
def test_approval_restart(tmp_path, approve):
    replies = scripted_replies()
    replies[0] = triage_reply(severity='S2', priority='P2')
    db, ticket, service = setup_workflow(tmp_path, 'SYN-00-04', replies)
    state = service.start(StartWorkflow(ticket_id=ticket.id))
    assert state.status == RunStatus.WAITING_APPROVAL, (state.failure, state.incident_status)
    before = state.budget.copy()
    restarted = WorkflowService(Database(db.path), ScriptedTransport([]))
    state = restarted.submit_approval(ApprovalSubmission(workflow_id=state.id, expected_version=state.version, approval_id=state.approval.id, approve=approve))
    state = restarted.resume(resume_request(state))
    assert state.incident_status == (Status.CLOSED if approve else Status.ESCALATED), state.failure
    assert state.budget['llm_requests'] == before['llm_requests']
    assert state.budget['remediation_rounds'] == int(approve)


def test_clarification_restart(tmp_path):
    replies = [triage_reply(missing_information=['timing'], clarification_questions=['When did it start?'])]
    db, ticket, service = setup_workflow(tmp_path, replies=replies)
    state = service.start(StartWorkflow(ticket_id=ticket.id))
    assert state.status == RunStatus.WAITING_INFO, (state.failure, state.incident_status)
    restarted = WorkflowService(Database(db.path), ScriptedTransport(scripted_replies()))
    state = restarted.submit_clarification(Clarification(workflow_id=state.id, expected_version=state.version, information='Started this morning after password expiry.'))
    assert state.incident_status == Status.CLOSED, state.failure
    assert state.budget['llm_requests'] == 5


@pytest.mark.parametrize('fixture,replies,settings,reason', [
    ('SYN-00-00', [triage_reply(confidence=.1)], None, 'LOW_CONFIDENCE'),
    ('SYN-00-00', scripted_replies(), Settings(max_llm_requests=1), 'BUDGET_EXHAUSTED'),
    ('SYN-00-08', scripted_replies(), None, 'VERIFICATION_FAILURE'),
])
def test_safe_escalation(tmp_path, fixture, replies, settings, reason):
    _, ticket, service = setup_workflow(tmp_path, fixture, replies, settings)
    state = service.start(StartWorkflow(ticket_id=ticket.id))
    assert state.incident_status == Status.ESCALATED, state.failure
    assert state.failure == reason
    assert state.budget['remediation_rounds'] == (1 if fixture == 'SYN-00-08' else 0)

def test_remote_uncertain_transition(tmp_path):
    import requests
    from test_adapters import MockTransport
    from resolveai.integrations.servicenow import Scope, ServiceNowRESTAdapter
    db = Database(tmp_path / 'remote.sqlite3')
    settings = Settings(incident_backend='servicenow', servicenow_instance_url='https://example.invalid', servicenow_username='synthetic', servicenow_password='fake', servicenow_scope_ids='a'*32)
    scope = Scope(approved_ids={'a'*32}, marker_field='u_scope', marker_value='SYN', correlation_field='u_request', collection_verified=True, create_allowed=True, journal_readable=True, category_codes={'password_reset':'password_reset'}, severity_codes={'S3':'3'}, priority_codes={'P3':'3'}, resolve_fields={'close_code':'Solved'}, close_fields={'close_code':'Solved'}, state_codes={status: str(index) for index, status in enumerate(Status)}, references={load_development_fixture('SYN-00-00')[0].caller: 'b'*32, 'SYN-escalation': 'c'*32, 'SYN-analyst': 'd'*32})
    remote = MockTransport()
    adapter = ServiceNowRESTAdapter(settings, db, scope, remote)
    ticket_input, fixture = load_development_fixture('SYN-00-00')
    ticket = adapter.create_incident(ticket_input, fixture.ticket_id)
    SimulatorAdmin(db).initialize_fixture(ticket.id, fixture)
    remote.failure = requests.Timeout()
    service = WorkflowService(db, ScriptedTransport(scripted_replies()), settings, adapter)
    state = service.start(StartWorkflow(ticket_id=ticket.id))
    assert state.status == RunStatus.RECOVERY
    remote.failure = None
    state = service.recover(resume_request(state))
    assert state.incident_status == Status.CLOSED, (state.failure, state.stage)
    assert state.budget['remediation_rounds'] == 1
    patches = [call for call in remote.calls if call[0] == 'PATCH']
    assert sum(call[2]['json'].get('state') == scope.state_codes[Status.IN_PROGRESS] for call in patches) == 1


def test_concurrent_and_stale_resume(tmp_path):
    db, ticket, service = setup_workflow(tmp_path, replies=[triage_reply(missing_information=['timing'])])
    state = service.start(StartWorkflow(ticket_id=ticket.id))
    with service.store.lock(state.id):
        with pytest.raises(Conflict):
            service.resume(resume_request(state))
    with pytest.raises(Conflict):
        service.resume(ResumeWorkflow(workflow_id=state.id, expected_version=state.version-1))


def test_verification_budget_reserved(tmp_path):
    _, ticket, service = setup_workflow(tmp_path, settings=Settings(max_tool_calls=2))
    state = service.start(StartWorkflow(ticket_id=ticket.id))
    assert state.incident_status == Status.ESCALATED
    assert state.budget['remediation_rounds'] == 0


def test_clarification_expiry(tmp_path):
    from datetime import timedelta
    from resolveai.models.domain import utc_now
    _, ticket, service = setup_workflow(tmp_path, replies=[triage_reply(missing_information=['timing'])])
    state = service.start(StartWorkflow(ticket_id=ticket.id))
    state.waiting_until = utc_now()-timedelta(seconds=1)
    service.store.save(state, 'synthetic_expiry')
    result = service.resume(resume_request(state))
    assert result.incident_status == Status.ESCALATED
    assert result.failure == 'CLARIFICATION_EXPIRED'



def test_deadline_persists_across_restart(tmp_path):
    db, ticket, service = setup_workflow(tmp_path, replies=[triage_reply(missing_information=['timing'])])
    state = service.start(StartWorkflow(ticket_id=ticket.id))
    with service.store.mutate_budget(state.id) as budget:
        budget['active_seconds'] = budget['deadline']
    restarted = WorkflowService(Database(db.path), ScriptedTransport([]))
    state = restarted.submit_clarification(Clarification(workflow_id=state.id, expected_version=state.version, information='Synthetic clarification'))
    assert state.incident_status == Status.ESCALATED
    assert state.failure == 'BUDGET_EXHAUSTED'
    assert state.budget['llm_requests'] == 1
    assert state.budget['remediation_rounds'] == 0


@pytest.mark.parametrize('stage', [Stage.RESOLVE, Stage.CLOSE])
def test_recover_committed_lifecycle(tmp_path, stage):
    def crash(current):
        if current == stage:
            raise RuntimeError('synthetic interruption')
    db, ticket, service = setup_workflow(tmp_path, fault=crash)
    state = service.start(StartWorkflow(ticket_id=ticket.id))
    assert state.status == RunStatus.RECOVERY
    old = service.adapter.get_incident(ticket.id)
    restarted = WorkflowService(Database(db.path), ScriptedTransport([]))
    state = restarted.recover(resume_request(state))
    assert state.incident_status == Status.CLOSED
    assert state.incident_version == old.version + (stage == Stage.RESOLVE)
    assert state.budget['remediation_rounds'] == 1


def test_unknown_category(tmp_path):
    _, ticket, service = setup_workflow(tmp_path, replies=[triage_reply(category='unknown')])
    state = service.start(StartWorkflow(ticket_id=ticket.id))
    assert state.incident_status == Status.ESCALATED
    assert state.failure == 'UNSUPPORTED'
    assert state.budget['tool_calls'] == 0

@pytest.mark.parametrize('fixture,category,symptom', [
    ('SYN-06-00', 'account_lockout', 'Account locked after repeated incorrect sign-ins'),
    ('SYN-13-00', 'vpn_connectivity', 'VPN cannot establish and local reachability check fails'),
    ('SYN-18-00', 'database_connection_failure', 'Every connection slot is occupied and new database sessions fail'),
    ('SYN-26-00', 'application_unavailability', 'Application unavailable with database connections failing'),
    ('SYN-30-00', 'disk_space_exhaustion', 'Volume nearly full with large eligible temporary reports'),
    ('SYN-37-00', 'email_connectivity', 'Mail service responds but message send and receive tests fail'),
    ('SYN-45-00', 'high_cpu_utilisation', 'CPU high while database pool is exhausted'),
])
def test_category_routing_rejects_invalid_plan(tmp_path, fixture, category, symptom):
    _, ticket, service = setup_workflow(tmp_path, fixture, [triage_reply(category=category, symptoms=[symptom]), {'tools': [{'tool_id': 'execute_shell'}]}, {'tools': [{'tool_id': 'execute_shell'}]}])
    state = service.start(StartWorkflow(ticket_id=ticket.id))
    assert state.incident_status == Status.ESCALATED
    assert state.triage.structured.category == category
    assert state.knowledge.status == 'OK'
    assert state.diagnostic.status == 'FAILED'
    assert state.budget['remediation_rounds'] == 0


def test_approval_expiry_and_self_approval(tmp_path):
    from datetime import timedelta
    from resolveai.models.domain import utc_now
    replies = scripted_replies()
    replies[0] = triage_reply(severity='S2', priority='P2')
    db, ticket, service = setup_workflow(tmp_path, 'SYN-00-04', replies)
    state = service.start(StartWorkflow(ticket_id=ticket.id))
    with pytest.raises(Denied):
        service.submit_approval(ApprovalSubmission(workflow_id=state.id, expected_version=state.version, approval_id=state.approval.id, approve=True, actor='SYN-analyst'))
    approval = state.approval
    approval.expires_at = utc_now()-timedelta(seconds=1)
    with db.transaction() as c:
        c.execute('UPDATE approvals SET payload=? WHERE id=?', (approval.model_dump_json(), approval.id))
    result = service.resume(resume_request(state))
    assert result.incident_status == Status.ESCALATED
    assert result.failure == 'APPROVAL_EXPIRED'
    assert result.budget['remediation_rounds'] == 0


def test_interrupted_clarification_patch(tmp_path):
    def crash(stage):
        if stage == Stage.APPLY_INFO:
            raise RuntimeError('Synthetic interruption')
    db, ticket, service = setup_workflow(tmp_path, replies=[triage_reply(missing_information=['timing'])], fault=crash)
    state = service.start(StartWorkflow(ticket_id=ticket.id))
    state = service.submit_clarification(Clarification(workflow_id=state.id, expected_version=state.version, information='Started this morning after password expiry.'))
    assert state.status == RunStatus.RECOVERY
    restarted = WorkflowService(Database(db.path), ScriptedTransport(scripted_replies()))
    state = restarted.recover(resume_request(state))
    assert state.incident_status == Status.CLOSED
    assert restarted.adapter.get_incident(ticket.id).description.count('Clarification:') == 1
    assert state.budget['llm_requests'] == 5

def test_process_exit_after_mutation(tmp_path):
    import subprocess
    import sys
    code = """
import os, sys
from pathlib import Path
from resolveai.agents.demo import scripted_replies
from resolveai.agents.gateway import ScriptedTransport
from resolveai.storage.database import Database
from resolveai.workflows.service import WorkflowService
from resolveai.workflows.contracts import Stage, StartWorkflow

def crash(stage):
    if stage == Stage.EXECUTE:
        os._exit(77)

service = WorkflowService(Database(Path(sys.argv[1])), ScriptedTransport(scripted_replies()), fault=crash)
service.start(StartWorkflow(ticket_id=sys.argv[2]))
"""
    db, ticket, service = setup_workflow(tmp_path)
    child = subprocess.run([sys.executable, '-c', code, str(db.path), ticket.id], timeout=30, capture_output=True)
    assert child.returncode == 77, child.stderr.decode(errors='replace')
    state = service.store.by_ticket(ticket.id)
    assert state.inflight and state.stage == Stage.EXECUTE
    assert state.budget['remediation_rounds'] == 1
    restarted = WorkflowService(Database(db.path), ScriptedTransport([]))
    result = restarted.recover(resume_request(state))
    assert result.incident_status == Status.CLOSED
    assert result.budget['llm_requests'] == 4
    assert result.budget['remediation_rounds'] == 1
    with db.transaction() as c:
        assert c.execute('SELECT COUNT(*) FROM action_ledger').fetchone()[0] == 1

def test_restart_cannot_increase_original_tool_limit(tmp_path):
    replies = [triage_reply(missing_information=['timing'])]
    db, ticket, service = setup_workflow(tmp_path, replies=replies, settings=Settings(max_tool_calls=2))
    state = service.start(StartWorkflow(ticket_id=ticket.id))
    restarted = WorkflowService(Database(db.path), ScriptedTransport(scripted_replies()))
    state = restarted.submit_clarification(Clarification(workflow_id=state.id, expected_version=state.version, information='Started this morning after password expiry.'))
    assert state.incident_status == Status.ESCALATED
    assert state.failure == 'BUDGET_EXHAUSTED'
    assert state.budget['remediation_rounds'] == 0


def test_changed_target_after_approval_escalates(tmp_path):
    replies = scripted_replies()
    replies[0] = triage_reply(severity='S2', priority='P2')
    db, ticket, service = setup_workflow(tmp_path, 'SYN-00-04', replies)
    state = service.start(StartWorkflow(ticket_id=ticket.id))
    state = service.submit_approval(ApprovalSubmission(workflow_id=state.id, expected_version=state.version, approval_id=state.approval.id, approve=True))
    _, fixture = load_development_fixture('SYN-00-04')
    SimulatorAdmin(db).reset_fixture(ticket.id, fixture)
    result = service.resume(resume_request(state))
    assert result.incident_status == Status.ESCALATED
    assert result.failure == 'CONTRADICTORY_EVIDENCE'
    assert result.budget['remediation_rounds'] == 0
