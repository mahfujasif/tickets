"""Trusted UI composition; production services own all mutations and workflows."""
import os
from pathlib import Path

from resolveai.agents.demo import scripted_replies, triage_reply
from resolveai.agents.gateway import ScriptedTransport, OllamaTransport
from resolveai.config.settings import load_settings
from resolveai.integrations.sqlite_adapter import SQLiteIncidentAdapter
from resolveai.models.domain import Backend, Incident, IncidentFilter, IncidentInput, WorkNote, Status
from resolveai.rag.repository import KnowledgeRepository
from resolveai.rag.service import KnowledgeRetrievalService
from resolveai.services.factory import incident_adapter
from resolveai.services.feedback import FeedbackService
from resolveai.storage.database import Database, Denied
from resolveai.tools.demo import load_development_fixture
from resolveai.tools.simulator import SimulatorAdmin
from resolveai.workflows.contracts import StartWorkflow, ResumeWorkflow, ApprovalSubmission, Clarification
from resolveai.workflows.service import WorkflowService
from app.presentation import read_json

SCENARIOS = {
    'routine': ('Routine password expiry', 'SYN-00-00'),
    'approval': ('Approval-required password reset', 'SYN-00-04'),
    'clarification': ('Clarification-required password reset (scripted)', 'SYN-00-00'),
    'escalation': ('Contradictory account lockout', 'SYN-09-00'),
    'lockout': ('Eligible account lockout', 'SYN-06-00'),
    'disk': ('Disk-space exhaustion', 'SYN-30-00'),
    'vpn': ('VPN connectivity (live or intake only)', 'SYN-13-00'),
    'database': ('Database connection failure (live or intake only)', 'SYN-18-00'),
    'application': ('Application unavailability (live or intake only)', 'SYN-26-00'),
    'email': ('Email connectivity (live or intake only)', 'SYN-37-00'),
    'cpu': ('High CPU utilisation (live or intake only)', 'SYN-45-00'),
    'unknown': ('Unsupported hardware incident (live or intake only)', 'SYN-48-00'),
}
SCRIPTED_SCENARIOS = frozenset({'routine', 'approval', 'clarification', 'escalation', 'lockout', 'disk'})


def configuration():
    settings = load_settings()
    if path := os.environ.get('RESOLVEAI_UI_DB'):
        settings.database_path = Path(path)
    mode = os.environ.get('RESOLVEAI_UI_MODE', 'scripted')
    if mode not in ('scripted', 'disabled', 'live'):
        raise ValueError('Invalid dashboard execution mode')
    if mode == 'live' and (os.environ.get('RESOLVEAI_LIVE_OLLAMA') != '1' or not settings.ollama_base_url):
        raise Denied('Live model requires explicit opt-in and configuration')
    return settings, mode


class DashboardService:
    def __init__(self, settings, mode, *, remote_connected=False, live_confirmed=False):
        self.settings, self.mode = settings, mode
        self.live_confirmed = live_confirmed
        self.db = Database(settings.database_path)
        if settings.incident_backend == Backend.SERVICENOW:
            if not remote_connected or os.environ.get('RESOLVEAI_UI_REMOTE') != '1':
                raise Denied('Remote backend requires explicit connection')
            self.adapter = incident_adapter(settings)
        else:
            self.adapter = SQLiteIncidentAdapter(self.db)
        self.reader = WorkflowService(self.db, ScriptedTransport([]), settings, self.adapter)
        self.feedback = FeedbackService(self.db, self.adapter)
        self.retrieval = KnowledgeRetrievalService.from_settings(settings)
        frozen = read_json('docs/phase_03_retrieval_config.json')
        if not isinstance(frozen, dict) or not isinstance(frozen.get('index'), dict):
            raise Denied('Frozen retrieval configuration unavailable')
        if self.retrieval.config.model_dump() != frozen['index'].get('configuration'):
            raise Denied('Dashboard requires the frozen retrieval configuration')
        self.frozen_fingerprint = frozen['index'].get('fingerprint')

    def verify_knowledge(self):
        metadata = self.retrieval.index_metadata()
        if metadata.fingerprint != self.frozen_fingerprint:
            raise Denied('Frozen knowledge index mismatch')
        return metadata

    def fixture(self, key):
        return load_development_fixture(SCENARIOS[key][1], self.settings.dataset_path)

    def incidents(self):
        if self.settings.incident_backend == Backend.SQLITE:
            # Read-only presentation projection covering the entire local database.
            with self.db.transaction() as c:
                return [Incident.model_validate_json(row[0]) for row in c.execute(
                    'SELECT payload FROM incidents WHERE backend=? ORDER BY number', (Backend.SQLITE,))]
        rows = []
        for page in range(1, 11):
            batch = self.adapter.list_incidents(IncidentFilter(page=page, page_size=50))
            rows.extend(batch)
            if len(batch) < 50:
                break
        return rows

    def workflow(self, ticket_id):
        self.adapter.get_incident(ticket_id)
        return self.reader.store.by_ticket(ticket_id)

    def workflows(self, incidents):
        # The incident list establishes the visible backend/scope; do not list unrelated workflows.
        return [state for incident in incidents if (state := self.reader.store.by_ticket(incident.id)) is not None]

    def notes(self, ticket_id):
        self.adapter.get_incident(ticket_id)
        with self.db.transaction() as c:
            return [WorkNote.model_validate_json(row[0]) for row in c.execute(
                'SELECT payload FROM work_notes WHERE incident_id=? ORDER BY rowid', (ticket_id,))]

    def create(self, key, title, description, request_id):
        original, fixture = self.fixture(key)
        target_id = f'UI-{key}-{request_id}'
        target = fixture.target.model_copy(update={'id': target_id})
        data = IncidentInput(title=title, description=description, caller=original.caller, target_id=target_id)
        with self.reader.store.lock(request_id):
            ticket = self.adapter.create_incident(data, request_id)
            with self.db.transaction() as c:
                exists = c.execute('SELECT 1 FROM simulated_targets WHERE id=?', (target_id,)).fetchone()
            if not exists:
                SimulatorAdmin(self.db).initialize_fixture(ticket.id, fixture.model_copy(update={'target': target}))
        return ticket

    def can_start(self, incident):
        if self.mode == 'live':
            return self.live_confirmed and os.environ.get('RESOLVEAI_LIVE_OLLAMA') == '1'
        if self.mode != 'scripted':
            return False
        key = next((key for key in SCRIPTED_SCENARIOS if incident.target_id.startswith(f'UI-{key}-')), None)
        if key is None:
            return False
        original, _ = self.fixture(key)
        return incident.title == original.title and incident.description == original.description

    def _transport(self, incident, *, clarifying=False):
        if self.mode == 'disabled':
            raise Denied('Workflow execution is disabled')
        if self.mode == 'live':
            if os.environ.get('RESOLVEAI_LIVE_OLLAMA') != '1' or not self.live_confirmed:
                raise Denied('Live model not authorised')
            return OllamaTransport(self.settings, allow_live=True)
        key = next((key for key in SCENARIOS if incident.target_id.startswith(f'UI-{key}-')), None)
        if key not in SCRIPTED_SCENARIOS:
            raise Denied('Scripted execution requires a dashboard development fixture')
        original, _ = self.fixture(key)
        if incident.title != original.title or incident.description != original.description:
            raise Denied('Scripted execution requires unchanged fixture text')
        if key == 'clarification' and not clarifying:
            replies = [triage_reply(missing_information=['timing'], clarification_questions=['When did it start?'])]
        elif key == 'escalation':
            replies = [triage_reply(category='account_lockout', confidence=.5, symptoms=['Portal shows locked'])]
        elif key in ('lockout', 'disk'):
            from resolveai.workflows.demo import category_replies
            replies = (category_replies('account_lockout', 'check_account_status', 'unlock_eligible_account', 'locked', symptom=original.description)
                       if key == 'lockout' else category_replies('disk_space_exhaustion', 'check_disk_utilisation', 'clean_temporary_files', 'used_percent', {'max_bytes': 15000000}, symptom=original.description))
        else:
            replies = scripted_replies()
            if key == 'approval':
                replies[0] = triage_reply(severity='S2', priority='P2')
        return ScriptedTransport(replies)

    def _runner(self, ticket_id, *, clarifying=False, resume=False):
        incident = self.adapter.get_incident(ticket_id)
        self.verify_knowledge()
        # Approval-only resume needs no new reasoning in the existing graph. Scripted
        # recovery with altered text fails closed if it requires a new model response.
        transport = ScriptedTransport([]) if resume and self.mode == 'scripted' else self._transport(incident, clarifying=clarifying)
        return WorkflowService(self.db, transport, self.settings, self.adapter)

    def start(self, ticket_id):
        return self._runner(ticket_id).start(StartWorkflow(ticket_id=ticket_id))

    def resume(self, state):
        return self._runner(state.ticket_id, resume=True).resume(ResumeWorkflow(workflow_id=state.id, expected_version=state.version))

    def clarify(self, state, text):
        return self._runner(state.ticket_id, clarifying=True).submit_clarification(Clarification(workflow_id=state.id, expected_version=state.version, information=text))

    def decide(self, state, approve):
        self.adapter.get_incident(state.ticket_id)
        return self.reader.submit_approval(ApprovalSubmission(workflow_id=state.id, expected_version=state.version, approval_id=state.approval.id, approve=approve))

    def articles(self, category=None):
        self.verify_knowledge()
        return KnowledgeRepository.load(self.settings.dataset_path / 'knowledge_base/articles.json').list_articles(category)
