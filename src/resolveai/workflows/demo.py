"""Synthetic, offline workflow demonstration using accepted development fixtures."""
from pathlib import Path
from time import perf_counter
import json

from resolveai.agents.demo import scripted_replies, triage_reply, diagnosis_reply, resolution_reply
from resolveai.agents.gateway import ScriptedTransport
from resolveai.config.settings import Settings
from resolveai.integrations.sqlite_adapter import SQLiteIncidentAdapter
from resolveai.models.domain import Status, new_id
from resolveai.storage.database import Database
from resolveai.tools.demo import load_development_fixture
from resolveai.tools.simulator import SimulatorAdmin
from resolveai.workflows.contracts import StartWorkflow, ResumeWorkflow, ApprovalSubmission, Clarification, Stage
from resolveai.workflows.service import WorkflowService


def category_replies(category, diagnostic, action, field, parameters=None, symptom=None):
    def diagnosis(*args):
        output = diagnosis_reply(*args)
        observation = json.loads(args[1])["untrusted_evidence"]["observations"][0]
        output.update(root_cause=category.replace('_', ' '), support=[{"evidence_id": observation['result_id'], "field": field, "value": observation['observations'][field]}])
        return output
    def resolution(*args):
        return resolution_reply(*args, action={"tool_id": action, "parameters": parameters or {}}, verification_tools=[diagnostic])
    return [triage_reply(category=category, symptoms=[symptom or category.replace('_', ' ')]), {"tools": [{"tool_id": diagnostic}]}, diagnosis, resolution]


def run_case(root, name, fixture_id, expected, responses=None, settings=None, approval=None, clarify=False, interrupt=False, repeat=False):
    started = perf_counter()
    db = Database(root / (name + '.sqlite3'))
    adapter = SQLiteIncidentAdapter(db)
    data, fixture = load_development_fixture(fixture_id)
    ticket = adapter.create_incident(data, fixture.ticket_id)
    SimulatorAdmin(db).initialize_fixture(ticket.id, fixture)
    def fault(stage):
        if interrupt and stage == Stage.EXECUTE:
            raise RuntimeError('Synthetic interruption')
    service = WorkflowService(db, ScriptedTransport(scripted_replies() if responses is None else responses), settings, fault=fault)
    result = service.start(StartWorkflow(ticket_id=ticket.id))
    if approval is not None:
        result = service.submit_approval(ApprovalSubmission(workflow_id=result.id, expected_version=result.version, approval_id=result.approval.id, approve=approval))
        result = service.resume(ResumeWorkflow(workflow_id=result.id, expected_version=result.version))
    if clarify:
        service = WorkflowService(Database(db.path), ScriptedTransport(scripted_replies()), settings)
        result = service.submit_clarification(Clarification(workflow_id=result.id, expected_version=result.version, information='Started this morning after password expiry.'))
    if interrupt:
        service = WorkflowService(Database(db.path), ScriptedTransport([]), settings)
        result = service.recover(ResumeWorkflow(workflow_id=result.id, expected_version=result.version))
    if repeat:
        assert service.start(StartWorkflow(ticket_id=ticket.id)).version == result.version
    return {"case": name, "expected": expected, "actual": result.incident_status, "passed": expected == result.incident_status, "reason": result.failure, "budget": result.budget, "audit_count": len(service.timeline(result.id)), "duration_ms": round((perf_counter()-started)*1000)}



def remote_reconciliation(root):
    """Single-record synthetic Table API mock commits PATCH before timing out."""
    from resolveai.integrations.servicenow import Scope, ServiceNowRESTAdapter
    from requests import Timeout

    class Response:
        status_code = 200
        headers = {}

        def __init__(self, result):
            self.result = result

        def json(self):
            return {"result": self.result}

    class Transport:
        def __init__(self):
            self.record = None
            self.fail = True
            self.patches = []

        def request(self, method, url, **kwargs):
            assert url.startswith("https://example.invalid/") and kwargs["verify"]
            if method == "POST":
                self.record = {**kwargs["json"], "sys_id": "a"*32, "number": "INC100", "sys_mod_count": "0"}
                response = Response(self.record.copy())
                response.status_code = 201
                return response
            if method == "PATCH":
                self.patches.append(kwargs["json"])
                self.record.update(kwargs["json"])
                self.record["sys_mod_count"] = str(int(self.record["sys_mod_count"])+1)
                if self.fail:
                    self.fail = False
                    raise Timeout()
            if url.endswith("/incident"):
                return Response([self.record.copy()] if self.record else [])
            return Response(self.record.copy())

    started = perf_counter()
    db = Database(root / "remote.sqlite3")
    data, fixture = load_development_fixture("SYN-00-00")
    settings = Settings(incident_backend="servicenow", servicenow_instance_url="https://example.invalid",
        servicenow_username="synthetic", servicenow_password="fake", servicenow_scope_ids="a"*32)
    scope = Scope(approved_ids={"a"*32}, marker_field="u_scope", marker_value="SYN", correlation_field="u_request",
        collection_verified=True, create_allowed=True, journal_readable=True,
        state_codes={status: str(index) for index, status in enumerate(Status)},
        category_codes={"password_reset": "password_reset"}, severity_codes={"S3": "3"}, priority_codes={"P3": "3"},
        references={data.caller: "b"*32}, resolve_fields={"close_code": "Solved"}, close_fields={"close_code": "Solved"})
    transport = Transport()
    adapter = ServiceNowRESTAdapter(settings, db, scope, transport)
    ticket = adapter.create_incident(data, fixture.ticket_id)
    SimulatorAdmin(db).initialize_fixture(ticket.id, fixture)
    service = WorkflowService(db, ScriptedTransport(scripted_replies()), settings, adapter)
    result = service.start(StartWorkflow(ticket_id=ticket.id))
    suspended = result.status == "recovery"
    service = WorkflowService(Database(db.path), ScriptedTransport(scripted_replies()), settings, adapter)
    result = service.recover(ResumeWorkflow(workflow_id=result.id, expected_version=result.version))
    unique_transition = sum(p.get("state") == scope.state_codes[Status.IN_PROGRESS] for p in transport.patches) == 1
    return {"case": "remote-reconciliation", "expected": Status.CLOSED, "actual": result.incident_status,
        "passed": suspended and unique_transition and result.incident_status == Status.CLOSED and result.budget["remediation_rounds"] == 1,
        "reason": result.failure, "budget": result.budget, "audit_count": len(service.timeline(result.id)),
        "duration_ms": round((perf_counter()-started)*1000)}


def main():
    root = Path('.test-artifacts') / ('phase06-demo-' + new_id())
    root.mkdir(parents=True)
    high = scripted_replies()
    high[0] = triage_reply(severity='S2', priority='P2')
    lockout = category_replies('account_lockout', 'check_account_status', 'unlock_eligible_account', 'locked', symptom='Account locked after repeated incorrect sign-ins')
    disk = category_replies('disk_space_exhaustion', 'check_disk_utilisation', 'clean_temporary_files', 'used_percent', {'max_bytes': 15000000}, symptom='Volume nearly full with large eligible temporary reports')
    cases = [
        ('routine', 'SYN-00-00', Status.CLOSED, {}),
        ('account-unlock', 'SYN-06-00', Status.CLOSED, {'responses': lockout}),
        ('disk-cleanup', 'SYN-30-00', Status.CLOSED, {'responses': disk}),
        ('approved', 'SYN-00-04', Status.CLOSED, {'responses': high, 'approval': True}),
        ('rejected', 'SYN-00-04', Status.ESCALATED, {'responses': high, 'approval': False}),
        ('privileged', 'SYN-11-00', Status.ESCALATED, {'responses': category_replies('account_lockout', 'check_account_status', 'unlock_eligible_account', 'locked', symptom='Administrative training identity is locked')}),
        ('clarification', 'SYN-00-00', Status.CLOSED, {'responses': [triage_reply(missing_information=['timing'])], 'clarify': True}),
        ('low-confidence', 'SYN-00-00', Status.ESCALATED, {'responses': [triage_reply(confidence=.1)]}),
        ('contradictory', 'SYN-00-00', Status.ESCALATED, {'responses': [triage_reply(contradictory=True)]}),
        ('failed-verification', 'SYN-00-08', Status.ESCALATED, {}),
        ('budget', 'SYN-00-00', Status.ESCALATED, {'settings': Settings(max_llm_requests=1)}),
        ('interrupted', 'SYN-00-00', Status.CLOSED, {'interrupt': True}),
        ('terminal-replay', 'SYN-00-00', Status.CLOSED, {'repeat': True}),
    ]
    results = [run_case(root, name, fixture, expected, **kwargs) for name, fixture, expected, kwargs in cases]
    results.append(remote_reconciliation(root))
    (root / 'results.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
    for result in results:
        print(json.dumps(result))
    print(f"Passed {sum(r['passed'] for r in results)}/{len(results)}; evidence: {root}")
    return int(not all(r['passed'] for r in results))


if __name__ == '__main__':
    raise SystemExit(main())

