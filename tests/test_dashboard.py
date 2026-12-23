import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.services import DashboardService
from app.presentation import metrics, filtered, qualification_summary
from resolveai.config.settings import Settings
from resolveai.models.domain import Status, new_id
from resolveai.storage.database import Conflict, Denied
from resolveai.workflows.contracts import RunStatus


@pytest.fixture
def service(tmp_path):
    return DashboardService(Settings(database_path=tmp_path/'ui.sqlite3'), 'scripted')


def create(service, key='routine', request_id=None):
    original, _ = service.fixture(key)
    return service.create(key, original.title, original.description, request_id or new_id())


def test_create_idempotency_and_workflow(service):
    request = new_id()
    ticket = create(service, request_id=request)
    assert create(service, request_id=request).id == ticket.id
    state = service.start(ticket.id)
    assert state.incident_status == Status.CLOSED, state.failure
    assert service.start(ticket.id).id == state.id
    assert len(service.incidents()) == 1
    assert metrics(service.incidents(), service.workflows(service.incidents()))['Auto-resolved'] == 1
    assert len(filtered(service.incidents(), 'expired', Status.CLOSED, None, None)) == 1
    with service.db.transaction() as c:
        assert c.execute('SELECT COUNT(*) FROM action_ledger').fetchone()[0] == 1


@pytest.mark.parametrize('approve', [True,False])
def test_approval_and_rejection(service, approve):
    state = service.start(create(service,'approval').id)
    assert state.status == RunStatus.WAITING_APPROVAL
    decided = service.decide(state,approve)
    with pytest.raises(Conflict):
        service.decide(state,approve)
    outcome = service.resume(decided)
    assert outcome.incident_status == (Status.CLOSED if approve else Status.ESCALATED), outcome.failure
    assert outcome.budget['remediation_rounds'] == int(approve)


def test_clarification_and_negative(service):
    state = service.start(create(service,'clarification').id)
    assert state.status == RunStatus.WAITING_INFO
    state = service.clarify(state,'Started this morning after password expiry.')
    assert state.incident_status == Status.CLOSED, state.failure
    assert state.budget['llm_requests'] == 5
    negative = service.start(create(service,'escalation').id)
    assert negative.incident_status == Status.ESCALATED
    assert negative.budget['remediation_rounds'] == 0


def test_custom_text_script_denied_and_redacted(service):
    ticket = service.create('routine','password=secret-test','Custom incident',new_id())
    assert 'secret-test' not in ticket.title
    with pytest.raises(Denied):
        service.start(ticket.id)
    assert service.workflow(ticket.id) is None


def test_empty_metrics_and_invalid_evaluation():
    assert metrics([],[])['Closure rate'] is None
    assert qualification_summary([{'passed':True}]) is None


@pytest.fixture
def app_test(tmp_path, monkeypatch):
    # Streamlit 1.68 creates a private temp directory at import. Use the existing
    # workspace fixture to avoid Windows private ACL cleanup failures.
    monkeypatch.setenv('RESOLVEAI_UI_DB', str(tmp_path/'app.sqlite3'))
    monkeypatch.setenv('INCIDENT_BACKEND','sqlite')
    monkeypatch.setenv('RESOLVEAI_UI_MODE','scripted')
    monkeypatch.setenv('STREAMLIT_BROWSER_GATHER_USAGE_STATS','false')
    with patch('tempfile.TemporaryDirectory', return_value=SimpleNamespace(name=str(tmp_path.resolve()))):
        from streamlit.testing.v1 import AppTest
    return AppTest.from_file(str(Path('app/dashboard.py').resolve()), default_timeout=30).run()


def navigate(at, page):
    at.radio[0].set_value(page).run()
    assert not at.exception
    assert not at.error, [e.value for e in at.error]
    return at


def button(at, label):
    return next(b for b in at.button if b.label == label)


def test_dashboard_all_pages_empty(app_test):
    at = app_test
    assert not at.exception and not at.error
    assert at.metric[0].value == '0'
    for page in ['Create incident','Incident management','Agent timeline','Approval centre','Knowledge explorer','Evaluation analytics','Operations overview']:
        navigate(at,page)


def test_dashboard_create_start_timeline_rerun(app_test):
    at = navigate(app_test,'Create incident')
    button(at,'Create incident').click().run()
    assert not at.error and not at.exception
    navigate(at,'Incident management')
    button(at,'Start workflow').click().run()
    assert not at.exception and not at.error
    navigate(at,'Agent timeline')
    assert any('CLOSED' in e.value for e in at.success)
    at.run()
    assert not at.exception
    navigate(at,'Operations overview')
    assert {m.label:m.value for m in at.metric}['Closed'] == '1'
    assert {m.label:m.value for m in at.metric}['Total incidents'] == '1'



def ui_create(at, scenario, start=True):
    navigate(at,'Create incident')
    if any(b.label == 'New submission' for b in at.button):
        button(at,'New submission').click().run()
    next(s for s in at.selectbox if s.label == 'Demonstration scenario').set_value(scenario).run()
    if start:
        next(c for c in at.checkbox if c.label == 'Start workflow after creation').check()
    button(at,'Create incident').click().run()
    assert not at.exception and not at.error


@pytest.mark.parametrize('approve',[True,False])
def test_ui_approval_decision_and_resume(app_test, approve):
    at = app_test
    ui_create(at,'approval')
    navigate(at,'Approval centre')
    assert button(at,'Approve').disabled
    if approve:
        at.checkbox[0].check().run()
        assert not button(at,'Approve').disabled
        button(at,'Approve').click().run()
    else:
        button(at,'Reject').click().run()
    assert not at.exception and not at.error
    assert any('No pending approvals' in e.value for e in at.info)
    navigate(at,'Incident management')
    button(at,'Resume workflow').click().run()
    assert not at.exception and not at.error
    navigate(at,'Operations overview')
    measured = {m.label:m.value for m in at.metric}
    assert measured['Closed'] == str(int(approve))
    assert measured['Escalated'] == str(int(not approve))
    assert measured['Auto-resolved'] == '0'


def test_ui_clarification_and_filters(app_test):
    at = app_test
    ui_create(at,'clarification')
    navigate(at,'Incident management')
    next(t for t in at.text_area if t.label == 'Clarification').set_value('Started this morning after password expiry.')
    button(at,'Submit clarification').click().run()
    assert not at.exception and not at.error
    next(s for s in at.selectbox if s.label == 'Status').set_value(Status.ESCALATED).run()
    assert any('No incidents available' in x.value for x in at.info)
    next(s for s in at.selectbox if s.label == 'Status').set_value(Status.CLOSED).run()
    assert any(x.value == 'CLOSED' for x in at.success)
    ui_create(at,'escalation')
    navigate(at,'Operations overview')
    measured = {m.label:m.value for m in at.metric}
    assert measured['Total incidents'] == '2' and measured['Closed'] == '1' and measured['Escalated'] == '1'


def test_ui_knowledge_search_and_empty_state(app_test):
    at = navigate(app_test,'Knowledge explorer')
    next(t for t in at.text_input if t.label == 'Search query').set_value('Sign-in says the password has expired')
    button(at,'Retrieve evidence').click().run()
    assert not at.exception and not at.error
    assert any('KB-expired-password' in frame.value.to_string() for frame in at.dataframe)
    next(t for t in at.text_input if t.label == 'Search query').set_value('zzzzzzzzzyyyyy')
    button(at,'Retrieve evidence').click().run()
    assert any('Insufficient evidence' in e.value for e in at.warning)


def test_ui_invalid_input_and_backend_error(app_test, monkeypatch):
    at = navigate(app_test,'Create incident')
    at.text_input[0].set_value('')
    button(at,'Create incident').click().run()
    assert any('Invalid input' in e.value for e in at.error)
    monkeypatch.setenv('RESOLVEAI_UI_MODE','invalid-secret-configuration')
    at.run()
    assert not at.exception
    assert 'invalid-secret-configuration' not in str([e.value for e in at.error])


def test_live_and_remote_require_explicit_controls(tmp_path, monkeypatch):
    from app.services import configuration
    monkeypatch.setenv('RESOLVEAI_UI_MODE','live')
    monkeypatch.delenv('RESOLVEAI_LIVE_OLLAMA',raising=False)
    with pytest.raises(Denied):
        configuration()
    remote = Settings(incident_backend='servicenow', servicenow_instance_url='https://example.invalid', servicenow_username='synthetic', servicenow_password='fake', servicenow_scope_ids='a'*32, database_path=tmp_path/'remote.sqlite3')
    with pytest.raises(Denied):
        DashboardService(remote,'scripted')
    assert not remote.database_path.exists()
    local = Settings(database_path=tmp_path/'live.sqlite3',ollama_base_url='http://example.invalid:11434')
    monkeypatch.setenv('RESOLVEAI_LIVE_OLLAMA','1')
    service = DashboardService(local,'live')
    ticket = create(service)
    with pytest.raises(Denied):
        service.start(ticket.id)
    assert service.workflow(ticket.id) is None


def test_evaluation_aggregate_validation():
    from app.presentation import benchmark_summary
    data = {'schema_version':1,'dataset':'held-out','metrics':[{'name':'classification_accuracy','value':.9,'numerator':9,'denominator':10}]}
    assert benchmark_summary(data).metrics[0].value == .9
    data['metrics'][0]['value'] = 1
    assert benchmark_summary(data) is None


def test_ui_evaluation_aggregate_render(app_test, monkeypatch):
    import app.pages as pages
    original = pages.read_json
    def reader(path):
        if str(path).endswith('phase_08_evaluation_results.json'):
            return {'schema_version':1,'dataset':'held-out','metrics':[{'name':'classification_accuracy','value':.9,'numerator':9,'denominator':10}]}
        return original(path)
    monkeypatch.setattr(pages,'read_json',reader)
    at = navigate(app_test,'Evaluation analytics')
    assert any('classification_accuracy' in frame.value.to_string() for frame in at.dataframe)


def test_offline_dashboard_demonstration(app_test):
    at = app_test
    assert {m.label:m.value for m in at.metric}['Total incidents'] == '0'
    ui_create(at,'routine',start=False)
    navigate(at,'Incident management')
    button(at,'Start workflow').click().run()
    navigate(at,'Agent timeline')
    assert any(e.value == 'CLOSED' for e in at.success)
    ui_create(at,'approval')
    navigate(at,'Approval centre')
    at.checkbox[0].check().run()
    button(at,'Approve').click().run()
    navigate(at,'Incident management')
    # Select the waiting incident by persisted ID, not by positional assumptions.
    from app.services import configuration, DashboardService
    settings, mode = configuration()
    service = DashboardService(settings,mode)
    waiting = next(i for i in service.incidents() if i.status == Status.AWAITING_APPROVAL)
    next(s for s in at.selectbox if s.label == 'Incident').set_value(waiting.id).run()
    button(at,'Resume workflow').click().run()
    ui_create(at,'escalation')
    navigate(at,'Knowledge explorer')
    next(t for t in at.text_input if t.label == 'Search query').set_value('password has expired')
    button(at,'Retrieve evidence').click().run()
    assert not at.exception and not at.error
    navigate(at,'Evaluation analytics')
    navigate(at,'Operations overview')
    measured = {m.label:m.value for m in at.metric}
    assert measured['Total incidents'] == '3' and measured['Closed'] == '2' and measured['Escalated'] == '1'
    at.run()
    with service.db.transaction() as c:
        assert c.execute('SELECT COUNT(*) FROM action_ledger').fetchone()[0] == 2
        assert c.execute('SELECT COUNT(*) FROM trusted_verifications').fetchone()[0] == 2


def test_frozen_retrieval_configuration_enforced(tmp_path):
    with pytest.raises(Denied):
        DashboardService(Settings(database_path=tmp_path/'wrong-index.sqlite3', retrieval_min_score=.3), 'scripted')


def test_partial_qualification_failure_does_not_fabricate_metrics():
    result = qualification_summary([{'case':'failed','passed':False,'outcome':'unexpected_failure'}])
    assert result['Cases'] == 1 and result['Expected outcomes passed'] == 0
    assert result['Median latency (ms)'] is None and result['LLM requests'] is None


def test_all_synthetic_categories_available_for_intake(service):
    from app.services import SCENARIOS
    from resolveai.models.domain import Category
    assert {service.fixture(key)[1].target.type for key in SCENARIOS} == set(Category)
    ticket = create(service,'vpn')
    assert not service.can_start(ticket)
    with pytest.raises(Denied):
        service.start(ticket.id)


def test_feedback_service_and_rerun(service):
    from resolveai.services.feedback import FeedbackInput
    ticket = create(service)
    request = FeedbackInput(incident_id=ticket.id,score=5,comment='token=synthetic-secret')
    with pytest.raises(Denied):
        service.feedback.submit(request)
    service.start(ticket.id)
    stored = service.feedback.submit(request)
    assert 'synthetic-secret' not in stored.comment
    assert service.feedback.submit(request) == stored
    with pytest.raises(Conflict):
        service.feedback.submit(FeedbackInput(incident_id=ticket.id,score=4))
    assert service.feedback.list_visible(service.incidents()) == [stored]


def test_ui_feedback(app_test):
    at = app_test
    ui_create(at,'routine')
    navigate(at,'Incident management')
    next(t for t in at.text_area if t.label == 'Optional synthetic feedback').set_value('Good resolution')
    button(at,'Submit feedback').click().run()
    assert not at.exception and not at.error
    assert any('Score: 5/5' in t.value for t in at.text)
    navigate(at,'Evaluation analytics')
    assert {m.label:m.value for m in at.metric}['Feedback responses'] == '1'
