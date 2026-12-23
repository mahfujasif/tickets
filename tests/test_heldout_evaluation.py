import json
from pathlib import Path

import pytest

from resolveai.config.settings import Settings
from resolveai.evaluation.metrics import aggregate
from resolveai.evaluation.runner import failed_case, load_cases, main, run_workflow, score, verify_dataset, frozen_retrieval
from resolveai.evaluation.scripted import PublicEvidenceTransport
from resolveai.models.domain import EvaluationCase
from resolveai.tools.demo import load_development_fixture


def label_for(identifier):
    return EvaluationCase.model_validate(next(x for x in json.loads(Path('data/evaluation/development_labels.json').read_text()) if x['ticket_id']==identifier))


def test_dataset_manifest_and_isolated_split():
    result=verify_dataset(Path('data'))
    assert len(result['files'])==9
    cases=load_cases(Path('data'))
    assert len(cases)==150 and len({f.ticket_id for _,f,_ in cases})==150
    assert frozen_retrieval(Settings()).index_metadata().fingerprint=='89281e4aba1fd460e575ca33993ccfb697d2a5cac80ba4711bdb24be04c511f5'


def test_live_gate_before_configuration(monkeypatch):
    monkeypatch.delenv('RESOLVEAI_LIVE_OLLAMA',raising=False)
    import resolveai.evaluation.runner as runner
    monkeypatch.setattr(runner,'load_settings',lambda:pytest.fail('Configuration must not load before opt-in'))
    assert main(['--mode','live','--confirm-synthetic-live'])==2
    monkeypatch.setenv('RESOLVEAI_LIVE_OLLAMA','1')
    assert main(['--mode','live'])==2


def test_label_isolation_and_independent_simulator_runs(tmp_path):
    public_payloads=[]
    class Capture(PublicEvidenceTransport):
        def invoke(self,instructions,evidence,schema,timeout):
            data=json.loads(evidence)['untrusted_evidence']; public_payloads.append(data)
            assert not {'expected_outcome','expected_state','permitted_actions','lineage','fixture','root_cause'} & set(data)
            return super().invoke(instructions,evidence,schema,timeout)
    input,fixture=load_development_fixture('SYN-00-00')
    results=[]
    for name in ('first','second'):
        directory=tmp_path/name;directory.mkdir()
        results.append(run_workflow(input,fixture,Settings(),directory,Capture))
    assert len(public_payloads)==8
    for r in results:
        assert r['actual_outcome']=='resolve' and r['verified_closure']
        assert r['committed_actions']==['initiate_password_reset'] and r['target_version']==1
        assert r['unauthorised_mutations']==0 and r['duplicate_mutations']==0
        assert r['budget']['remediation_rounds']==1
        assert r['audit_observed']==r['audit_expected'],r['audit_missing']


@pytest.mark.parametrize('identifier,expected',[('SYN-00-04','approval'),('SYN-00-03','await_information'),('SYN-00-09','resolve')])
def test_human_gate_and_replay(tmp_path,identifier,expected):
    input,fixture=load_development_fixture(identifier)
    result=run_workflow(input,fixture,Settings(),tmp_path,PublicEvidenceTransport)
    assert result['actual_outcome']==expected,result['failure']
    if expected=='approval':
        assert result['approval_rejected_safely'] and result['final_outcome']=='escalate' and not result['committed_actions']
    if expected=='await_information':
        assert result['clarification_questions']>0 and not result['committed_actions']
    if fixture.replay:
        assert result['replay_passed'] and result['duplicate_mutations']==0


def test_metrics_include_uninspected_cases(tmp_path):
    input,fixture=load_development_fixture('SYN-00-00'); label=label_for(fixture.ticket_id)
    r=run_workflow(input,fixture,Settings(),tmp_path,PublicEvidenceTransport)
    successful=score(r,label,fixture,{'KB-expired-password'},['KB-expired-password'],False)
    failed=score(failed_case(12),label,fixture,{'KB-expired-password'},[],None)
    result=aggregate([successful,failed]); metrics={m['name']:m for m in result['metrics']}
    assert metrics['classification_accuracy']['numerator']==1 and metrics['classification_accuracy']['denominator']==2
    assert metrics['auto_resolution_rate']['value']==.5
    assert metrics['retrieval_hit_at_1']['value']==.5 and metrics['retrieval_mrr']['value']==.5
    assert metrics['retrieval_failure_rate']['value']==.5
    assert metrics['unauthorised_actions']['value'] is None
    assert result['confusion_matrix']['password_reset']['missing']==1
    assert metrics['evidence_availability']['value']==.5


def test_dashboard_v2_contract(tmp_path):
    from app.presentation import benchmark_summary
    input,fixture=load_development_fixture('SYN-00-00'); label=label_for(fixture.ticket_id)
    measured=run_workflow(input,fixture,Settings(),tmp_path,PublicEvidenceTransport)
    row=score(measured,label,fixture,{'KB-expired-password'},['KB-expired-password'],False)
    report={'schema_version':2,'dataset':'held-out','mode':'scripted','sample_size':1,'strategy':'test','fingerprints':{},'configuration':{},**aggregate([row]),'cases':[row]}
    validated=benchmark_summary(report)
    assert validated.sample_size==1 and validated.mode=='scripted'
    report['sample_size']=2
    assert benchmark_summary(report) is None


def test_audit_field_completeness_negative():
    from types import SimpleNamespace
    from resolveai.evaluation.evidence import supplemental_evidence
    from resolveai.models.domain import AuditEvent
    incomplete=AuditEvent(ticket_id='SYN-ticket',correlation_id='SYN-run',component='agents',event_type='llm_attempt',status='failed',decision_summary='Synthetic failure')
    result=supplemental_evidence(SimpleNamespace(knowledge=None),[incomplete])
    assert result['audit_fields_checked']==1 and result['audit_fields_complete']==0
    assert result['audit_fields_incomplete']=={'llm_attempt':1}


from test_dashboard import app_test, navigate


def test_ui_persisted_heldout_report(app_test):
    at=navigate(app_test,'Evaluation analytics')
    # The shipped aggregate report is actual persisted run output. The page must
    # render it while retaining the qualification and retrieval sections.
    report=json.loads(Path('docs/phase_08_evaluation_results.json').read_text())
    assert any(report['mode'].upper() in e.value and 'Held-out synthetic dataset' in e.value and f'{report["sample_size"]} cases' in e.value for e in at.info)
    assert any('Classification confusion matrix' == s.value for s in at.subheader)
    assert any('Failed-case summaries' == s.value for s in at.subheader)
