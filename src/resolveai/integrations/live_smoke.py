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
from resolveai.models.domain import Backend, Category, Status, new_id
from resolveai.storage.database import Database, Denied
from resolveai.tools.demo import load_development_fixture
from resolveai.tools.simulator import SimulatorAdmin
from resolveai.tools.verification import verify_resolution
from resolveai.workflows.contracts import RunStatus, StartWorkflow
from resolveai.workflows.service import WorkflowService


CASES = (('verified-resolution', 'SYN-00-00', Status.CLOSED),
         ('security-escalation', 'SYN-00-05', Status.ESCALATED))


def run_smoke(settings, scope, root, *, transport_factory=None):
    scope.validate_scope()
    states = {Status.NEW, Status.IN_PROGRESS, Status.RESOLVED, Status.CLOSED, Status.ESCALATED}
    if (settings.incident_backend != Backend.SERVICENOW or not settings.simulation_mode
            or not settings.servicenow_scope_file or settings.servicenow_scope_ids or scope.approved_ids
            or not (scope.collection_verified and scope.create_allowed and scope.journal_readable)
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
    results = []
    for name, expected, data, fixture in fixtures:
        request_id = 'SYN-servicenow-' + new_id()
        db = Database(root / f'{name}.sqlite3')
        row = {'case': name, 'fixture': fixture.ticket_id, 'request_id': request_id,
               'expected': expected, 'passed': False, 'stage': 'prepare'}
        results.append(row)
        path = root / 'results.json'
        path.write_text(json.dumps({'mode': 'scripted', 'retrieval': retrieval, 'cases': results}, indent=2), encoding='utf-8')
        try:
            adapter = ServiceNowRESTAdapter(settings, db, scope, transport_factory() if transport_factory else None)
            row['stage'] = 'create_and_retrieve'
            incident = adapter.create_incident(data, request_id)
            row['ticket_id'] = incident.id
            if (not incident.remote_sys_id or not incident.remote_number or incident.status != Status.NEW
                    or adapter.create_incident(data, request_id).id != incident.id
                    or adapter.get_incident(incident.id) != incident):
                raise Denied('Create, duplicate request or readback mismatch')
            row['stage'] = 'work_note'
            note_id = request_id + '-note'
            adapter.add_work_note(incident.id, 'ResolveAI synthetic ServiceNow verification.', note_id)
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
    args = parser.parse_args(argv)
    if not args.confirm_synthetic_servicenow or os.environ.get('RESOLVEAI_LIVE_SERVICENOW') != '1':
        print('Separate owner approval and both ServiceNow opt-ins are required.')
        return 2
    root = Path('.test-artifacts') / ('live-servicenow-' + new_id())
    try:
        settings = load_settings()
        if not settings.servicenow_scope_file:
            raise Denied('Approved create-only scope file required')
        scope = Scope.model_validate_json(settings.servicenow_scope_file.read_text(encoding='utf-8-sig'))
        results = run_smoke(settings, scope, root)
    except (RuntimeError, ValueError, OSError):
        print('ServiceNow smoke could not proceed safely. Review local configuration and retained evidence.')
        return 1
    passed = sum(row['passed'] for row in results)
    print(json.dumps({'planned': len(CASES), 'executed': len(results), 'passed': passed, 'evidence': str(root / 'results.json')}))
    return 0 if passed == len(CASES) else 1


if __name__ == '__main__':
    raise SystemExit(main())
