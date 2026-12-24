"""Opt-in create-only ServiceNow workflow verification with scripted reasoning."""
import argparse
import json
import os
from pathlib import Path

from resolveai.agents.demo import scripted_replies
from resolveai.agents.gateway import ScriptedTransport
from resolveai.config.settings import load_settings
from resolveai.evaluation.runner import frozen_retrieval
from resolveai.integrations.servicenow import RemoteError, Scope, ServiceNowRESTAdapter
from resolveai.models.domain import Backend, Category, RemoteUpdate, Status, new_id
from resolveai.storage.database import Database, Denied
from resolveai.tools.demo import load_development_fixture
from resolveai.tools.simulator import SimulatorAdmin
from resolveai.tools.verification import verify_resolution
from resolveai.workflows.contracts import RunStatus, StartWorkflow
from resolveai.workflows.service import WorkflowService


CASES = (('verified-resolution', 'SYN-00-00', Status.CLOSED),
         ('security-escalation', 'SYN-00-05', Status.ESCALATED))
PROBE_NOTE = 'ResolveAI synthetic ServiceNow verification.'


class _StagedAdapter(ServiceNowRESTAdapter):
    """One planned create and marked note before ordinary adapter gates apply."""

    def __init__(self, settings, db, scope, request_id, transport):
        if not scope.standard:
            raise Denied('Staging requires standard create-only scope')
        isolated_scope = scope.model_copy(update={'collection_verified': False, 'create_allowed': False,
                                                  'journal_readable': False})
        super().__init__(settings, db, isolated_scope, transport)
        self._request_id = request_id
        self._probe_ticket = None

    def _create_permitted(self, request_id):
        return request_id == self._request_id

    def _create_intent(self):
        with self.db.transaction() as connection:
            row = connection.execute('SELECT payload FROM remote_updates WHERE operation_id=?',
                                     (self._request_id,)).fetchone()
        if not row:
            raise Denied('Staged create intent required')
        intent = RemoteUpdate.model_validate_json(row['payload'])
        if intent.method != 'POST' or intent.instance_scope != self.origin:
            raise Denied('Staged create intent scope mismatch')
        return intent

    def _collection_permitted(self, extra, page, size):
        intent = self._create_intent()
        return (intent.status in ('pending', 'confirmed') and page == 1 and size == 2
                and extra == '^correlation_id=' + intent.desired['correlation_id'])

    def verify_exact_lookup(self, incident):
        intent = self._create_intent()
        if intent.status != 'confirmed' or intent.ticket_id != incident.id:
            raise Denied('Confirmed staged create required')
        rows = self._collection('^correlation_id=' + intent.desired['correlation_id'], size=2)
        if (len(rows) != 1 or rows[0]['sys_id'] != incident.remote_sys_id
                or rows[0]['number'] != incident.remote_number
                or any(rows[0].get(key) != value for key, value in intent.desired.items())):
            raise Denied('Exact owned correlation lookup not confirmed')
        self.scope.collection_verified = True
        self.scope.create_allowed = True
        if self.get_incident(incident.id) != incident:
            raise Denied('Exact lookup and owned record readback disagree')

    def _journal_permitted(self, update):
        note_id = self._request_id + '-note'
        return super()._journal_permitted(update) or (
            update.method == 'PATCH' and self._probe_ticket is not None and update.ticket_id == self._probe_ticket
            and update.operation_id == note_id and update.desired == {'work_notes': f'[{note_id}] {PROBE_NOTE}'})

    def verify_journal(self, incident):
        if not self.scope.collection_verified:
            raise Denied('Owned correlation proof required before journal probe')
        self._probe_ticket = incident.id
        try:
            self.add_work_note(incident.id, PROBE_NOTE, self._request_id + '-note')
        finally:
            self._probe_ticket = None
        self.scope.journal_readable = True


def run_smoke(settings, scope, root, *, transport_factory=None, staged=False):
    scope.validate_scope()
    states = {Status.NEW, Status.IN_PROGRESS, Status.RESOLVED, Status.CLOSED, Status.ESCALATED}
    if (settings.incident_backend != Backend.SERVICENOW or not settings.simulation_mode
            or not settings.servicenow_scope_file or settings.servicenow_scope_ids or scope.approved_ids
            or (staged and not scope.standard)
            or (not staged and not (scope.collection_verified and scope.create_allowed and scope.journal_readable))
            or not states <= scope.state_codes.keys() or Category.PASSWORD_RESET not in scope.category_codes
            or 'S3' not in scope.severity_codes or 'P3' not in scope.priority_codes
            or not scope.resolve_fields or not scope.close_fields or 'SYN-escalation' not in scope.references):
        raise Denied('Create-only synthetic scope and lifecycle mappings required')
    fixtures = [(name, expected, *load_development_fixture(identifier, settings.dataset_path))
                for name, identifier, expected in CASES]
    if any(data.caller not in scope.references for _, _, data, _ in fixtures):
        raise Denied('Synthetic callers require approved mappings')
    if not root.resolve().is_relative_to(Path.cwd().resolve()):
        raise Denied('Smoke evidence must stay inside the workspace')
    retrieval = frozen_retrieval(settings).index_metadata().fingerprint
    root.mkdir(parents=True, exist_ok=False)
    plan = {name: 'SYN-servicenow-' + new_id() for name, *_ in fixtures}
    if staged:
        (root / 'run_manifest.json').write_text(json.dumps({'staged': True, 'scripted': True,
            'developer_credential_exception': True, 'server_side_least_privilege_verified': False,
            'planned_requests': plan}, indent=2), encoding='utf-8')
    results = []
    for name, expected, data, fixture in fixtures:
        request_id = plan[name]
        db = Database(root / f'{name}.sqlite3')
        row = {'case': name, 'fixture': fixture.ticket_id, 'request_id': request_id,
               'expected': expected, 'passed': False, 'stage': 'prepare'}
        results.append(row)
        path = root / 'results.json'
        path.write_text(json.dumps({'mode': 'scripted', 'retrieval': retrieval, 'cases': results}, indent=2), encoding='utf-8')
        try:
            remote = transport_factory() if transport_factory else None
            adapter = (_StagedAdapter(settings, db, scope, request_id, remote) if staged
                       else ServiceNowRESTAdapter(settings, db, scope, remote))
            row['stage'] = 'create_and_retrieve'
            incident = adapter.create_incident(data, request_id)
            row['ticket_id'] = incident.id
            if staged:
                row['stage'] = 'exact_correlation_lookup'
                adapter.verify_exact_lookup(incident)
                row['exact_correlation_verified'] = True
            if (not incident.remote_sys_id or not incident.remote_number or incident.status != Status.NEW
                    or adapter.create_incident(data, request_id).id != incident.id
                    or adapter.get_incident(incident.id) != incident):
                raise Denied('Create, duplicate request or readback mismatch')
            row['stage'] = 'work_note'
            note_id = request_id + '-note'
            if staged:
                adapter.verify_journal(incident)
                row['journal_verified'] = True
            else:
                adapter.add_work_note(incident.id, PROBE_NOTE, note_id)
            row['stage'] = 'workflow'
            SimulatorAdmin(db).initialize_fixture(incident.id, fixture)
            transport = ScriptedTransport(scripted_replies() if expected == Status.CLOSED else [])
            workflow = WorkflowService(db, transport, settings, adapter)
            state = workflow.start(StartWorkflow(ticket_id=incident.id))
            row.update(workflow_id=state.id, status=state.incident_status, failure=state.failure, budget=state.budget)
            if state.status != RunStatus.TERMINAL:
                raise Denied('Workflow requires review before further calls')
            row['stage'] = 'final_readback'
            confirmed = adapter.get_incident(incident.id)
            with db.transaction() as connection:
                updates = [json.loads(item[0]) for item in connection.execute(
                    'SELECT payload FROM remote_updates WHERE ticket_id=? ORDER BY rowid', (incident.id,))]
                lifecycle = [item['desired']['state'] for item in updates if 'state' in item['desired']]
                if (confirmed.status != expected or any(item['status'] != 'confirmed' for item in updates)
                        or not any(item['operation_id'] == note_id for item in updates)):
                    raise Denied('Expected confirmed lifecycle and note evidence unavailable')
                if expected == Status.CLOSED:
                    verify_resolution(connection, confirmed, confirmed.verification_id)
                    required = (Status.NEW, Status.IN_PROGRESS, Status.RESOLVED, Status.CLOSED)
                    if state.budget['remediation_rounds'] != 1 or not state.action or state.action.tool_id != 'initiate_password_reset':
                        raise Denied('Expected verified simulated action unavailable')
                else:
                    required = (Status.NEW, Status.IN_PROGRESS, Status.ESCALATED)
                    if state.failure != 'SECURITY_CONCERN' or transport.calls or state.budget['tool_calls']:
                        raise Denied('Expected security rejection unavailable')
                if lifecycle != [scope.state_codes[status] for status in required]:
                    raise Denied('Remote lifecycle sequence mismatch')
            row.update(stage='complete', passed=True, work_note_confirmed=True,
                       confirmed_lifecycle=[status.value for status in required], verified=expected == Status.CLOSED)
        except (RuntimeError, ValueError, OSError) as exc:
            row['error'] = exc.code if isinstance(exc, RemoteError) else type(exc).__name__
            if isinstance(exc, RemoteError):
                row['remote_outcome_uncertain'] = exc.uncertain
        finally:
            path.write_text(json.dumps({'mode': 'scripted', 'retrieval': retrieval, 'cases': results}, indent=2), encoding='utf-8')
        if not row['passed']:
            break
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--confirm-synthetic-servicenow', action='store_true')
    parser.add_argument('--staged', action='store_true')
    parser.add_argument('--confirm-isolated-developer-instance', action='store_true')
    args = parser.parse_args(argv)
    if not args.confirm_synthetic_servicenow or os.environ.get('RESOLVEAI_LIVE_SERVICENOW') != '1':
        print('Separate owner approval and both ServiceNow opt-ins are required.')
        return 2
    if args.staged != args.confirm_isolated_developer_instance:
        print('Staged verification requires explicit confirmation of an isolated developer instance.')
        return 2
    root = Path('.test-artifacts') / ('live-servicenow-' + new_id())
    try:
        settings = load_settings()
        if not settings.servicenow_scope_file:
            raise Denied('Approved create-only scope file required')
        scope = Scope.model_validate_json(settings.servicenow_scope_file.read_text(encoding='utf-8-sig'))
        results = run_smoke(settings, scope, root, staged=args.staged)
    except (RuntimeError, ValueError, OSError):
        print('ServiceNow smoke could not proceed safely. Review local configuration and retained evidence.')
        return 1
    passed = sum(row['passed'] for row in results)
    print(json.dumps({'planned': len(CASES), 'executed': len(results), 'passed': passed, 'evidence': str(root / 'results.json')}))
    return 0 if passed == len(CASES) else 1


if __name__ == '__main__':
    raise SystemExit(main())
