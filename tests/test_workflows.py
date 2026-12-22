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
