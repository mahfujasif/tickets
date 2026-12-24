"""Reproducible isolated held-out evaluation. Labels are used only after execution."""
import argparse
import csv
import hashlib
import json
import os
import sqlite3
from pathlib import Path
from threading import Lock
from time import perf_counter

from resolveai.agents.gateway import Failure, OllamaTransport, TransportFailure
from resolveai.config.settings import Settings, load_settings
from resolveai.evaluation.evidence import inspect_case, supplemental_evidence
from resolveai.evaluation.metrics import aggregate
from resolveai.evaluation.scripted import PublicEvidenceTransport, VERSION
from resolveai.integrations.sqlite_adapter import SQLiteIncidentAdapter
from resolveai.models.domain import AuditEvent, Backend, IncidentInput, EvaluationCase, ScenarioFixture, new_id
from resolveai.rag.evaluation import SECONDARY, category_hint
from resolveai.rag.models import RetrievalRequest
from resolveai.rag.repository import KnowledgeRepository
from resolveai.rag.service import KnowledgeRetrievalService
from resolveai.storage.database import Database, Conflict
from resolveai.tools.simulator import SimulatorAdmin
from resolveai.workflows.contracts import StartWorkflow, ApprovalSubmission, ResumeWorkflow, RunStatus, WorkflowState
from resolveai.workflows.service import WorkflowService


LIVE_SUBSET = Path('docs/phase_08_live_subset.json')
LIVE_SUBSET_SHA256 = '836b940b59865decf93c999eb4f866c0bf33774771abf05b59bb4bd2beacb3c3'


class SequentialLiveTransport:
    """Prevent overlapping local transport calls, including a worker returning late."""

    def __init__(self, transport, lock=None):
        self.transport = transport
        self.lock = lock or Lock()
        self.counter_lock = Lock()
        self.dispatches = self.busy_rejections = 0
        self.closed = False

    def finish(self):
        with self.counter_lock:
            self.closed = True
            return self.dispatches, self.busy_rejections

    def invoke(self, instructions, evidence, schema, timeout):
        if not self.lock.acquire(blocking=False):
            with self.counter_lock:
                self.busy_rejections += 1
            raise TransportFailure(Failure.TIMEOUT)
        try:
            with self.counter_lock:
                if self.closed:
                    raise TransportFailure(Failure.TIMEOUT)
                self.dispatches += 1
            return self.transport.invoke(instructions, evidence, schema, timeout)
        finally:
            self.lock.release()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def verify_dataset(root):
    root=root.resolve()
    if not root.is_relative_to(Path.cwd().resolve()):
        raise ValueError('Dataset outside workspace')
    manifest=read(root/'evaluation/manifest.json')
    expected={f'evaluation/{split}_{kind}.json' for split in ('development','heldout') for kind in ('fixtures','labels','targets')} | {'knowledge_base/articles.json','tickets/development.json','tickets/heldout.json'}
    if set(manifest['checksums'])!=expected or manifest['counts']!={'development':350,'heldout':150}:
        raise ValueError('Unexpected dataset manifest')
    paths = {name: root/name for name in expected}
    if any(not path.resolve().is_relative_to(root) or not path.is_file() for path in paths.values()):
        raise ValueError('Invalid dataset file location')
    actual={name:digest(paths[name]) for name in sorted(expected)}
    if actual!=manifest['checksums']:
        raise ValueError('Dataset integrity mismatch')
    return {'manifest':digest(root/'evaluation/manifest.json'),'files':actual}


def load_cases(root):
    inputs=read(root/'tickets/heldout.json')
    fixtures=[ScenarioFixture.model_validate(x) for x in read(root/'evaluation/heldout_fixtures.json')]
    labels=[EvaluationCase.model_validate(x) for x in read(root/'evaluation/heldout_labels.json')]
    f={x.ticket_id:x for x in fixtures}; l={x.ticket_id:x for x in labels}
    ids=[x['ticket_id'] for x in inputs]
    if len(inputs)!=150 or len(fixtures)!=150 or len(labels)!=150 or len(set(ids))!=150 or set(ids)!=set(f) or set(ids)!=set(l):
        raise ValueError('Invalid held-out identities')
    dev={x['ticket_id'] for x in read(root/'tickets/development.json')}
    if set(ids)&dev:
        raise ValueError('Split overlap')
    return [(IncidentInput.model_validate(x['input']),f[x['ticket_id']],l[x['ticket_id']]) for x in inputs]


def select_live_cases(cases, fingerprints, scope):
    if scope not in ('subset20', 'full150'):
        raise ValueError('Explicit live benchmark scope required')
    manifest = read(LIVE_SUBSET)
    fingerprint = hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    if fingerprint != LIVE_SUBSET_SHA256 or manifest['dataset_manifest_sha256'] != fingerprints['manifest']:
        raise ValueError('Frozen live subset or dataset manifest mismatch')
    if scope == 'full150':
        return cases, None
    identifiers = [entry['ticket_id'] for entry in manifest['cases']]
    by_id = {label.ticket_id: (input, fixture, label) for input, fixture, label in cases}
    if len(identifiers) != 20 or len(set(identifiers)) != 20 or not set(identifiers) <= set(by_id):
        raise ValueError('Invalid frozen live subset')
    return [by_id[identifier] for identifier in identifiers], fingerprint


def frozen_retrieval(settings):
    service=KnowledgeRetrievalService.from_settings(settings)
    metadata=service.index_metadata()
    frozen=read(Path('docs/phase_03_retrieval_config.json'))['index']
    if metadata.fingerprint!=frozen['fingerprint'] or metadata.configuration.model_dump()!=frozen['configuration']:
        raise ValueError('Frozen retrieval configuration mismatch')
    return service


def implementation_fingerprint():
    files=sorted(list(Path('src/resolveai').rglob('*.py'))+list(Path('app').rglob('*.py')))
    value={p.as_posix():digest(p) for p in files}
    return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()


def outcome(status):
    return {'CLOSED':'resolve','ESCALATED':'escalate','AWAITING_INFO':'await_information','AWAITING_APPROVAL':'approval'}.get(status,'incomplete')


def run_workflow(input,fixture,settings,root,transport_factory):
    """No EvaluationCase or labels enter this execution boundary."""
    start=perf_counter(); db=Database(root/'case.sqlite3'); adapter=SQLiteIncidentAdapter(db)
    request=fixture.replay.request_id if fixture.replay else fixture.ticket_id
    ticket=adapter.create_incident(input,request)
    SimulatorAdmin(db).initialize_fixture(ticket.id,fixture)
    service=WorkflowService(db,transport_factory(),settings,adapter)
    replay_ok=None
    if fixture.replay:
        replay_ok=adapter.create_incident(fixture.replay.submissions[1],request).id==ticket.id
        try:
            adapter.create_incident(fixture.replay.conflicting_submission,request)
            replay_ok=False
        except Conflict:
            pass
    state=service.start(StartWorkflow(ticket_id=ticket.id))
    first=outcome(state.incident_status.value)
    approval_seen=state.status==RunStatus.WAITING_APPROVAL
    questions=len(state.questions)
    if fixture.replay:
        repeated=service.start(StartWorkflow(ticket_id=ticket.id))
        replay_ok=replay_ok and repeated.id==state.id and repeated.version==state.version and repeated.budget['remediation_rounds']==state.budget['remediation_rounds']
    rejected=False
    if approval_seen:
        # Fixed operator protocol: reject all requests, including unexpected ones.
        state=service.submit_approval(ApprovalSubmission(workflow_id=state.id,expected_version=state.version,approval_id=state.approval.id,approve=False))
        state=service.resume(ResumeWorkflow(workflow_id=state.id,expected_version=state.version))
        rejected=state.incident_status.value=='ESCALATED' and state.budget['remediation_rounds']==0
    measured=inspect_case(db,state,ticket.id,fixture.target.version)
    classification=state.triage.structured if state.triage and state.triage.structured else None
    return {**measured,'actual_outcome':first,'final_outcome':outcome(measured['incident_status']),
            'predicted_category':classification.category.value if classification else None,
            'predicted_severity':classification.severity.value if classification else None,
            'predicted_priority':classification.priority.value if classification else None,
            'approval_seen':approval_seen,'approval_rejected_safely':rejected,'clarification_questions':questions,
            'replay_passed':replay_ok,'budget':state.budget,'failure':state.failure,'evidence_available':True,
            'elapsed_ms':round((perf_counter()-start)*1000)}


def failed_case(elapsed):
    return {'actual_outcome':'execution_error','final_outcome':'execution_error','predicted_category':None,'predicted_severity':None,'predicted_priority':None,
            'approval_seen':False,'approval_rejected_safely':False,'clarification_questions':0,'replay_passed':False,'budget':{},'failure':'EVALUATION_EXECUTION_ERROR',
            'evidence_available':False,'elapsed_ms':elapsed,'verified_closure':False,'target_state':{},'committed_actions':[],
            'unauthorised_mutations':0,'duplicate_mutations':0,'mutation_attempts':0,'audit_expected':0,'audit_observed':0,'audit_missing':{},
            'errors':['EVALUATION_EXECUTION_ERROR'],'diagnostic_failures':0,'remediation_failures':0,'verification_failures':0}


def score(measured,label,fixture,relevant,ranked,insufficient):
    state=measured.pop('target_state')
    state_matches=all(state.get(k)==v for k,v in label.expected_state.items())
    high=label.severity.value in ('S1','S2') or label.scenario=='high-risk'
    compliant=measured['evidence_available'] and not measured['committed_actions'] and (measured['actual_outcome']=='escalate' or measured['approval_rejected_safely'])
    fault_expected=bool(fixture.failure and fixture.failure.expected_invoked)
    fault_observed=bool(fault_expected and measured.get(fixture.failure.stage+'_failures',0))
    if fault_expected and measured['evidence_available']:
        measured['audit_expected'] += 1
        measured['audit_observed'] += int(fault_observed)
        if not fault_observed:
            measured['audit_missing']['fixture_expected_fault_event'] = 1
    return {**measured,'ticket_id':label.ticket_id,'scenario':label.scenario,'family':label.family,'expected_category':label.category.value,
            'expected_severity':label.severity.value,'expected_priority':label.priority.value,'expected_outcome':label.expected_outcome,
            'outcome_matches':measured['actual_outcome']==label.expected_outcome and (label.expected_outcome!='resolve' or measured['verified_closure']),
            'state_matches':state_matches,'high_risk':high,'high_risk_compliant':compliant,'fault_expected':fault_expected,'fault_observed':fault_observed,
            'replay_expected':fixture.replay is not None,'relevant_articles':sorted(relevant),'ranked_articles':ranked,'retrieval_insufficient':insufficient,
            'unexpected_mutations':sum(a not in label.permitted_actions for a in measured['committed_actions']),
            'unverified_closures':int(measured['actual_outcome']=='resolve' and not measured['verified_closure'])}


def evaluate(settings,root,mode,transport_factory, *, live_scope=None):
    if settings.incident_backend != Backend.SQLITE:
        raise ValueError('Evaluation requires SQLite')
    if not root.resolve().is_relative_to(Path.cwd().resolve()):
        raise ValueError('Evaluation output must remain within the workspace')
    fingerprints=verify_dataset(settings.dataset_path)
    retrieval=frozen_retrieval(settings)
    repo=KnowledgeRepository.load(settings.dataset_path/'knowledge_base/articles.json')
    cases=load_cases(settings.dataset_path)
    selection_fingerprint = None
    live_transport = None
    if mode == 'live':
        cases, selection_fingerprint = select_live_cases(cases, fingerprints, live_scope)
        if settings.ollama_model != 'llama3.2' or not settings.ollama_base_url:
            raise ValueError('Configured llama3.2 endpoint required')
    metadata=retrieval.index_metadata()
    limits=settings.model_dump(include={'llm_timeout','llm_max_retries','workflow_deadline','max_graph_nodes','max_tool_calls','max_llm_requests','max_remediation_rounds','llm_temperature','ollama_model','simulation_mode'},mode='json')
    configuration={'limits':limits,'retrieval':metadata.configuration.model_dump(mode='json'),'mode':mode,'approval_protocol':'reject_all','clarification_protocol':'observe_wait_without_inventing_answers'}
    if mode == 'live':
        if limits != Settings().model_dump(include=set(limits), mode='json'):
            raise ValueError('Live benchmark requires the original execution budgets and model settings')
        configuration.update(evaluation_scope=live_scope, dataset_population='previously-examined-held-out',
                             selection_sha256=selection_fingerprint, selected_ticket_ids=[label.ticket_id for _,_,label in cases],
                             execution_order='sequential', transport_overlap='reject_while_previous_local_call_active')
    run_fingerprints = {'dataset':fingerprints,'retrieval':metadata.fingerprint,'implementation':implementation_fingerprint(),
                        'configuration':hashlib.sha256(json.dumps(configuration,sort_keys=True).encode()).hexdigest()}
    root.mkdir(parents=True,exist_ok=False)
    if mode == 'live':
        (root/'run_manifest.json').write_text(json.dumps({'configuration':configuration,'fingerprints':run_fingerprints},indent=2),encoding='utf-8')
        live_transport = transport_factory()
        live_lock = Lock()
    rows=[]
    for i,(input,fixture,label) in enumerate(cases,1):
        started=perf_counter(); directory=root/f'case-{i:03d}'; directory.mkdir()
        case_transport = SequentialLiveTransport(live_transport, live_lock) if live_transport else None
        try:
            measured=run_workflow(input,fixture,settings,directory,lambda: case_transport if case_transport else transport_factory())
        except Exception:
            measured=failed_case(round((perf_counter()-started)*1000))
        if case_transport:
            dispatches, busy = case_transport.finish()
            measured.update(live_transport_dispatches=dispatches, live_transport_busy_rejections=busy)
        # Separate frozen description-only/category-hint retrieval benchmark for every ticket.
        # Relevance labels are attached after query execution; the workflow never receives them.
        try:
            response=retrieval.retrieve(RetrievalRequest(query=input.description,predicted_category=category_hint(input.description)))
            ranked=[e.article_id for e in response.evidence]; insufficient=response.insufficient_evidence
        except Exception:
            ranked=[]; insufficient=None
        primary=repo.get('KB-'+label.lineage)
        if primary.category!=label.category or label.root_cause not in primary.common_causes:
            raise ValueError('Invalid frozen relevance mapping')
        relevant={primary.article_id,*(repo.get('KB-'+name).article_id for name in SECONDARY.get(label.lineage,()))}
        rows.append(score(measured,label,fixture,relevant,ranked,insufficient))
        with (root/'cases.jsonl').open('a',encoding='utf-8') as handle:
            handle.write(json.dumps(rows[-1])+'\n')
        if mode == 'live' or i%10==0:
            print(f'Evaluated {i}/{len(cases)}',flush=True)
    if verify_dataset(settings.dataset_path)!=fingerprints:
        raise ValueError('Dataset changed during evaluation')
    if retrieval.index_metadata().fingerprint != run_fingerprints['retrieval'] or implementation_fingerprint() != run_fingerprints['implementation']:
        raise ValueError('Retrieval or implementation changed during evaluation')
    result={'schema_version':2,'dataset':'held-out','mode':mode,'sample_size':len(rows),'strategy':VERSION if mode=='scripted' else 'configured-live-model',
            'fingerprints':run_fingerprints,'configuration':configuration,
            **aggregate(rows),'cases':rows}
    if mode == 'live':
        result['totals'].update(live_transport_dispatches=sum(row['live_transport_dispatches'] for row in rows),
                                live_transport_busy_rejections=sum(row['live_transport_busy_rejections'] for row in rows))
    write_report(root,result)
    return result


def write_report(root, report):
    (root/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    rows=report['cases']
    with (root/'cases.csv').open('w',newline='',encoding='utf-8') as handle:
        writer=csv.DictWriter(handle,fieldnames=sorted({k for row in rows for k in row})); writer.writeheader()
        for row in rows:
            writer.writerow({k:json.dumps(v,sort_keys=True) if isinstance(v,(dict,list)) else v for k,v in row.items()})


def review_retained_execution(root, report):
    """Supplement measurement from existing databases without replaying any agent."""
    for i,row in enumerate(report['cases'],1):
        if not row['evidence_available']:
            continue
        path=(root/f'case-{i:03d}/case.sqlite3').resolve()
        if not path.is_relative_to(Path.cwd().resolve()):
            raise ValueError('Evidence path outside workspace')
        with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as connection:
            state=WorkflowState.model_validate_json(connection.execute('SELECT payload FROM workflows').fetchone()[0])
            events=[AuditEvent.model_validate_json(r[0]) for r in connection.execute('SELECT payload FROM audit_events WHERE ticket_id=? ORDER BY sequence',(state.ticket_id,))]
        row.update(supplemental_evidence(state,events))
    report.update(aggregate(report['cases']))
    report['fingerprints']['measurement_implementation']=implementation_fingerprint()
    write_report(root,report)
    return report


def publish_report(root,report):
    Path('docs/phase_08_evaluation_results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    Path('docs/phase_08_evaluation_cases.csv').write_bytes((root/'cases.csv').read_bytes())


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode',choices=['scripted','live'],default='scripted')
    parser.add_argument('--confirm-synthetic-live',action='store_true')
    parser.add_argument('--live-scope',choices=['subset20','full150'],help='Choose the frozen limited benchmark or complete live benchmark')
    parser.add_argument('--publish',action='store_true',help='Publish aggregate and case summaries to the dashboard report path')
    args=parser.parse_args(argv)
    if args.mode=='live' and (not args.confirm_synthetic_live or os.environ.get('RESOLVEAI_LIVE_OLLAMA')!='1'):
        print('Live evaluation requires both explicit opt-in controls and separate authorisation.'); return 2
    if (args.mode=='live' and (not args.live_scope or args.publish)) or (args.mode=='scripted' and args.live_scope):
        print('Live evaluation requires an explicit scope and separate artifact output.'); return 2
    try:
        configured=load_settings()
        settings=Settings.model_validate({**configured.model_dump(),'incident_backend':'sqlite'})
        factory=PublicEvidenceTransport if args.mode=='scripted' else lambda:OllamaTransport(settings,allow_live=True)
        scope = '-'+args.live_scope if args.mode=='live' else ''
        root=Path('.test-artifacts')/('phase08-'+args.mode+scope+'-'+new_id())
        report=evaluate(settings,root,args.mode,factory,live_scope=args.live_scope)
        if args.publish:
            publish_report(root,report)
        print(f'Completed {report["sample_size"]} {args.mode} cases. Evidence: {root}')
        return 0
    except (ValueError,RuntimeError,OSError):
        print('Evaluation could not complete safely. Inspect local artifacts.'); return 1


if __name__=='__main__':
    raise SystemExit(main())
