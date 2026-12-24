"""Opt-in create-only ServiceNow workflow verification with scripted reasoning."""
import argparse
import json
import os
from pathlib import Path
from pydantic import TypeAdapter

from resolveai.agents.demo import scripted_replies
from resolveai.agents.gateway import ScriptedTransport
from resolveai.config.settings import load_settings
from resolveai.evaluation.runner import frozen_retrieval
from resolveai.integrations.servicenow import RemoteError, Scope, ServiceNowRESTAdapter, owned_key, safe_query, valid_sys_id
from resolveai.models.domain import Backend, Category, Identifier, RemoteUpdate, Status, new_id
from resolveai.storage.database import Database, Denied
from resolveai.tools.demo import load_development_fixture
from resolveai.tools.simulator import SimulatorAdmin
from resolveai.tools.verification import verify_resolution
from resolveai.workflows.contracts import ResumeWorkflow, RunStatus, Stage, StartWorkflow
from resolveai.workflows.service import WorkflowService
from resolveai.workflows.store import WorkflowStore


CASES = (('verified-resolution', 'SYN-00-00', Status.CLOSED),
         ('security-escalation', 'SYN-00-05', Status.ESCALATED))
PROBE_NOTE = 'ResolveAI synthetic ServiceNow verification.'


class _StagedAdapter(ServiceNowRESTAdapter):
    """One planned create and marked note before ordinary adapter gates apply."""

    def __init__(self, settings, db, scope, request_id, transport, *, allow_create=True):
        if not scope.standard:
            raise Denied('Staging requires standard create-only scope')
        isolated_scope = scope.model_copy(update={'collection_verified': False, 'create_allowed': False,
                                                  'journal_readable': False})
        super().__init__(settings, db, isolated_scope, transport)
        self._request_id = request_id
        self._allow_create = allow_create
        self._probe_ticket = None

    def _create_permitted(self, request_id):
        return self._allow_create and request_id == self._request_id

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

    def verify_exact_lookup(self, incident, *, pending_note=False, recovering_classification=False):
        intent = self._create_intent()
        if intent.status != 'confirmed' or intent.ticket_id != incident.id:
            raise Denied('Confirmed staged create required')
        rows = self._collection('^correlation_id=' + intent.desired['correlation_id'], size=2)
        if (len(rows) != 1 or rows[0]['sys_id'] != incident.remote_sys_id
                or rows[0]['number'] != incident.remote_number
                or any(rows[0].get(key) != value for key, value in intent.desired.items()
                       if key != 'state' or not recovering_classification)
                or (recovering_classification and rows[0]['state'] != self.scope.state_codes[Status.IN_PROGRESS])):
            raise Denied('Exact owned correlation lookup not confirmed')
        self.scope.collection_verified = True
        self.scope.create_allowed = True
        # An in-flight note may have changed the journal and mod count. Its
        # existing intent must reconcile before any new write can proceed.
        if not pending_note and not recovering_classification and self.get_incident(incident.id) != incident:
            raise Denied('Exact lookup and owned record readback disagree')

    def _journal_permitted(self, update):
        note_id = self._request_id + '-note'
        return super()._journal_permitted(update) or (
            update.method == 'PATCH' and self._probe_ticket is not None and update.ticket_id == self._probe_ticket
            and update.operation_id == note_id and update.desired == {'work_notes': f'[{note_id}] {PROBE_NOTE}'})

    def verify_journal(self, incident):
        if not self.scope.collection_verified:
            raise Denied('Owned correlation proof required before journal probe')
        note_id = self._request_id + '-note'
        expected = {'work_notes': f'[{note_id}] {PROBE_NOTE}'}
        with self.db.transaction() as connection:
            row = connection.execute('SELECT payload FROM remote_updates WHERE operation_id=?', (note_id,)).fetchone()
            confirmed = RemoteUpdate.model_validate_json(row[0]) if row else None
            if confirmed and confirmed.status == 'confirmed':
                local_note = connection.execute('SELECT payload FROM work_notes WHERE event_id=? AND incident_id=?',
                                                (note_id, incident.id)).fetchone()
                if (confirmed.ticket_id != incident.id or confirmed.instance_scope != self.origin
                        or confirmed.method != 'PATCH' or confirmed.attempts != 1 or confirmed.desired != expected
                        or not local_note or json.loads(local_note[0])['text'] != expected['work_notes']):
                    raise Denied('Confirmed work note evidence does not match the owned probe')
                self.scope.journal_readable = True
                return
        self._probe_ticket = incident.id
        try:
            self.add_work_note(incident.id, PROBE_NOTE, note_id)
        finally:
            self._probe_ticket = None
        self.scope.journal_readable = True


class _CreateRecoveryAdapter(_StagedAdapter):
    """Recover one sent POST using exact-key GET and local confirmation only."""

    def __init__(self, settings, db, scope, request_id, transport, correlation, number, sys_id):
        super().__init__(settings, db, scope, request_id, transport)
        if not owned_key(correlation) or not safe_query(number) or not valid_sys_id(sys_id):
            raise Denied('Valid recovery identity required')
        self._correlation = correlation
        self._identity = (number, sys_id)

    def _create_permitted(self, request_id):
        return False

    def _collection_permitted(self, extra, page, size):
        intent = self._create_intent()
        return (intent.status in ('sent', 'uncertain') and intent.attempts == 1 and page == 1 and size == 2
                and intent.desired.get('correlation_id') == self._correlation
                and extra == '^correlation_id=' + self._correlation)

    def _request(self, method, sys_id=None, params=None, payload=None):
        if (method != 'GET' or sys_id is not None or payload is not None or not params
                or params.get('sysparm_query') != f'correlation_id={self._correlation}^ORDERBYsys_id'
                or params.get('sysparm_limit') != 2 or params.get('sysparm_offset') != 0):
            raise Denied('Recovery permits only the exact correlation lookup')
        return super()._request(method, sys_id, params, payload)

    def _collection(self, extra='', page=1, size=50):
        rows = super()._collection(extra, page, size)
        if len(rows) == 1 and (rows[0]['number'], rows[0]['sys_id']) != self._identity:
            raise Denied('Recovered incident identity disagrees with approved readback')
        return rows


def recover_create(settings, scope, path, request_id, correlation, number, sys_id, *, transport=None):
    path = path.resolve()
    if (not path.is_relative_to(Path.cwd().resolve() / '.test-artifacts') or not path.is_file()
            or not settings.simulation_mode):
        raise Denied('Recovery requires an existing workspace evidence database')
    adapter = _CreateRecoveryAdapter(settings, Database(path), scope, request_id, transport,
                                     correlation, number, sys_id)
    return adapter.reconcile(request_id)


def _continuation_plan(root, retrieval):
    manifest = json.loads((root / 'run_manifest.json').read_text(encoding='utf-8'))
    report = json.loads((root / 'results.json').read_text(encoding='utf-8'))
    plan = manifest.get('planned_requests', {})
    if (manifest.get('staged') is not True or manifest.get('scripted') is not True
            or manifest.get('developer_credential_exception') is not True
            or manifest.get('server_side_least_privilege_verified') is not False
            or set(plan) != {name for name, *_ in CASES} or len(set(plan.values())) != len(CASES)
            or report.get('mode') != 'scripted' or report.get('retrieval') != retrieval):
        raise Denied('Original staged manifest and frozen retrieval are required')
    for request_id in plan.values():
        TypeAdapter(Identifier).validate_python(request_id)
    rows = report.get('cases', [])
    first, second = CASES
    if (len(rows) != 1 or rows[0].get('request_id') != plan[first[0]] or rows[0].get('case') != first[0]
            or rows[0].get('passed') is not False or rows[0].get('stage') != 'create_and_retrieve'
            or (root / f'{second[0]}.sqlite3').exists() or (root / f'{second[0]}.sqlite3').is_symlink()):
        raise Denied('Continuation requires the original create-stage stop and an unused second case')
    return plan


def _confirmed_continuation_incident(adapter):
    intent = adapter._create_intent()
    note_id = intent.operation_id + '-note'
    if intent.status != 'confirmed' or intent.attempts != 1:
        raise Denied('Original POST must already be reconciled')
    with adapter.db.transaction() as connection:
        incident = adapter._incident(connection, intent.ticket_id)
        owned = connection.execute('SELECT request_id FROM incidents WHERE id=?', (incident.id,)).fetchone()
        if (not owned or owned['request_id'] != intent.operation_id or incident.status != Status.NEW
                or not incident.remote_sys_id or not incident.remote_number
                or connection.execute('SELECT 1 FROM workflows LIMIT 1').fetchone()
                or connection.execute('SELECT 1 FROM simulated_targets LIMIT 1').fetchone()):
            raise Denied('Continuation is restricted to the recovered pre-workflow incident')
        updates = [RemoteUpdate.model_validate_json(row[0]) for row in connection.execute('SELECT payload FROM remote_updates')]
    note = next((update for update in updates if update.operation_id == note_id), None)
    if (len(updates) != 1 + bool(note) or (note and (note.method != 'PATCH' or note.ticket_id != incident.id
            or note.instance_scope != adapter.origin or note.attempts != 1 or note.status not in ('sent', 'uncertain', 'confirmed')
            or note.desired != {'work_notes': f'[{note_id}] {PROBE_NOTE}'}))):
        raise Denied('Unexpected continuation write intent requires review')
    return incident, bool(note and note.status != 'confirmed')


def _classification_checkpoint(adapter, workflow_id):
    create = adapter._create_intent()
    state = WorkflowStore(adapter.db).get(workflow_id)
    with adapter.db.transaction() as connection:
        incident = adapter._incident(connection, create.ticket_id)
        updates = {update.operation_id: update for update in (
            RemoteUpdate.model_validate_json(row[0]) for row in connection.execute('SELECT payload FROM remote_updates'))}
    result = state.triage.structured if state.triage else None
    if (create.status != 'confirmed' or create.attempts != 1 or state.ticket_id != incident.id
            or state.stage != Stage.CLASSIFY or state.status not in (RunStatus.RECOVERY, RunStatus.ACTIVE)
            or state.backend != Backend.SERVICENOW or state.target_id != incident.target_id
            or incident.status != Status.IN_PROGRESS or not result
            or any(update.ticket_id != incident.id or update.instance_scope != adapter.origin or update.attempts != 1
                   for update in updates.values()) or len(updates) != 4):
        raise Denied('Original classification checkpoint required')
    note = updates.pop(create.operation_id + '-note', None)
    updates.pop(create.operation_id)
    if not note or note.status != 'confirmed':
        raise Denied('Confirmed original probe note required')
    expected = {'category': adapter.scope.category_codes.get(result.category),
                'impact': adapter.scope.severity_codes.get(result.severity),
                'priority': adapter.scope.priority_codes.get(result.priority)}
    matches = [update for update in updates.values() if update.desired == expected]
    classification = matches[0] if len(matches) == 1 else None
    initialised = [update for update in updates.values() if update is not classification]
    if (not classification or classification.method != 'PATCH' or len(initialised) != 1
            or initialised[0].status != 'confirmed' or initialised[0].method != 'PATCH'
            or initialised[0].desired.get('state') != adapter.scope.state_codes[Status.IN_PROGRESS]
            or classification.status not in ('uncertain', 'confirmed')
            or incident.version != state.incident_version + (classification.status == 'confirmed')):
        raise Denied('Original classification intent does not match the checkpoint')
    return incident, state, classification


def continue_smoke(settings, scope, root, *, transport_factory=None):
    root = root.resolve()
    db_path = root / f'{CASES[0][0]}.sqlite3'
    if (not root.is_relative_to(Path.cwd().resolve() / '.test-artifacts') or not db_path.is_file()
            or db_path.is_symlink()):
        raise Denied('Existing staged evidence directory required')
    with WorkflowStore(Database(db_path)).lock('servicenow-continuation'):
        return run_smoke(settings, scope, root, transport_factory=transport_factory, staged=True, continuing=True)


def run_smoke(settings, scope, root, *, transport_factory=None, staged=False, continuing=False):
    scope.validate_scope()
    states = {Status.NEW, Status.IN_PROGRESS, Status.RESOLVED, Status.CLOSED, Status.ESCALATED}
    if (settings.incident_backend != Backend.SERVICENOW or not settings.simulation_mode
            or not settings.servicenow_scope_file or settings.servicenow_scope_ids or scope.approved_ids
            or (staged and not scope.standard)
            or (continuing and not staged)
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
    if continuing:
        plan = _continuation_plan(root, retrieval)
        previous = root / 'continuation-results.json'
        prior = json.loads(previous.read_text(encoding='utf-8'))['cases'][0] if previous.exists() else {}
        recovery_id = prior.get('workflow_id') if prior.get('stage') == 'workflow' else None
        if recovery_id and (prior.get('request_id') != plan[CASES[0][0]] or prior.get('passed') is not False
                            or not prior.get('exact_correlation_verified') or not prior.get('journal_verified')):
            raise Denied('Original workflow failure evidence required')
    else:
        root.mkdir(parents=True, exist_ok=False)
        plan = {name: 'SYN-servicenow-' + new_id() for name, *_ in fixtures}
        recovery_id = None
    if staged and not continuing:
        (root / 'run_manifest.json').write_text(json.dumps({'staged': True, 'scripted': True,
            'developer_credential_exception': True, 'server_side_least_privilege_verified': False,
            'planned_requests': plan}, indent=2), encoding='utf-8')
    results = []
    for index, (name, expected, data, fixture) in enumerate(fixtures):
        reuse = continuing and index == 0
        request_id = plan[name]
        db = Database(root / f'{name}.sqlite3')
        row = {'case': name, 'fixture': fixture.ticket_id, 'request_id': request_id,
               'expected': expected, 'passed': False, 'stage': 'prepare'}
        results.append(row)
        path = root / ('classification-recovery-results.json' if recovery_id else
                       'continuation-results.json' if continuing else 'results.json')
        path.write_text(json.dumps({'mode': 'scripted', 'retrieval': retrieval, 'cases': results}, indent=2), encoding='utf-8')
        try:
            remote = transport_factory() if transport_factory else None
            adapter = (_StagedAdapter(settings, db, scope, request_id, remote, allow_create=not reuse) if staged
                       else ServiceNowRESTAdapter(settings, db, scope, remote))
            row['stage'] = 'create_and_retrieve'
            recovering = bool(reuse and recovery_id)
            if recovering:
                incident, checkpoint, classification = _classification_checkpoint(adapter, recovery_id)
                pending_note = False
            else:
                incident, pending_note = (_confirmed_continuation_incident(adapter) if reuse
                                          else (adapter.create_incident(data, request_id), False))
            row['ticket_id'] = incident.id
            if staged:
                row['stage'] = 'exact_correlation_lookup'
                adapter.verify_exact_lookup(incident, pending_note=pending_note, recovering_classification=recovering)
                row['exact_correlation_verified'] = True
            if (not incident.remote_sys_id or not incident.remote_number or (not recovering and incident.status != Status.NEW)
                    or (not reuse and (adapter.create_incident(data, request_id).id != incident.id
                                       or adapter.get_incident(incident.id) != incident))):
                raise Denied('Create, duplicate request or readback mismatch')
            row['stage'] = 'work_note'
            note_id = request_id + '-note'
            if staged:
                adapter.verify_journal(incident)
                row['journal_verified'] = True
            else:
                adapter.add_work_note(incident.id, PROBE_NOTE, note_id)
            row['stage'] = 'workflow'
            if recovering:
                priority = checkpoint.triage.structured.priority
                with db.transaction() as connection:
                    mapping = adapter._mapping(connection, incident.id)
                snapshot = adapter._read(mapping.sys_id)
                if classification.status == 'uncertain':
                    if mapping.snapshot != classification.expected:
                        raise Denied('Classification baseline changed')
                    adapter._confirm(classification, snapshot, recovered_priority=priority)
                elif (snapshot != mapping.snapshot or classification.internal_priority != priority
                      or incident.priority != priority):
                    raise Denied('Confirmed classification changed')
                transport = ScriptedTransport(scripted_replies()[1:])
            else:
                SimulatorAdmin(db).initialize_fixture(incident.id, fixture)
                transport = ScriptedTransport(scripted_replies() if expected == Status.CLOSED else [])
            workflow = WorkflowService(db, transport, settings, adapter)
            state = (workflow.resume(ResumeWorkflow(workflow_id=checkpoint.id, expected_version=checkpoint.version))
                     if recovering else workflow.start(StartWorkflow(ticket_id=incident.id)))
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
    parser.add_argument('--continue-run', type=Path, help='Resume the reconciled original staged run in place')
    parser.add_argument('--confirm-isolated-developer-instance', action='store_true')
    parser.add_argument('--recover-create', nargs=5, metavar=('DB', 'REQUEST_ID', 'CORRELATION_ID', 'NUMBER', 'SYS_ID'),
                        help='Read-only remote reconciliation of one previously dispatched creation')
    args = parser.parse_args(argv)
    if not args.confirm_synthetic_servicenow or os.environ.get('RESOLVEAI_LIVE_SERVICENOW') != '1':
        print('Separate owner approval and both ServiceNow opt-ins are required.')
        return 2
    if ((args.staged or bool(args.continue_run)) != args.confirm_isolated_developer_instance
            or sum(bool(value) for value in (args.staged, args.recover_create, args.continue_run)) > 1):
        print('Staged verification requires explicit confirmation of an isolated developer instance.')
        return 2
    root = Path('.test-artifacts') / ('live-servicenow-' + new_id())
    try:
        settings = load_settings()
        if not settings.servicenow_scope_file:
            raise Denied('Approved create-only scope file required')
        scope = Scope.model_validate_json(settings.servicenow_scope_file.read_text(encoding='utf-8-sig'))
        if args.recover_create:
            path, request_id, correlation, number, sys_id = args.recover_create
            incident = recover_create(settings, scope, Path(path), request_id, correlation, number, sys_id)
            print(json.dumps({'request_id': request_id, 'ticket_id': incident.id, 'number': incident.remote_number,
                              'sys_id': incident.remote_sys_id, 'status': incident.status, 'reconciled': True}))
            return 0
        if args.continue_run:
            root = args.continue_run
            results = continue_smoke(settings, scope, root)
        else:
            results = run_smoke(settings, scope, root, staged=args.staged)
    except (RuntimeError, ValueError, OSError):
        print('ServiceNow smoke could not proceed safely. Review local configuration and retained evidence.')
        return 1
    passed = sum(row['passed'] for row in results)
    evidence = root / ('continuation-results.json' if args.continue_run else 'results.json')
    print(json.dumps({'planned': len(CASES), 'executed': len(results), 'passed': passed, 'evidence': str(evidence)}))
    return 0 if passed == len(CASES) else 1


if __name__ == '__main__':
    raise SystemExit(main())
