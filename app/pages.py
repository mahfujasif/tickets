"""Seven pages backed exclusively by the dashboard application-service facade."""
from collections import Counter
from pathlib import Path
import streamlit as st
import pandas as pd

from app.components import metric_grid, operation, status, table
from app.presentation import demonstration_rows, filtered, incident_rows, metrics, qualification_summary, read_json, safe
from app.services import SCENARIOS, SCRIPTED_SCENARIOS
from app.session import new_submission, select_ticket, submission_id
from resolveai.models.domain import Category, Priority, Status, utc_now
from resolveai.rag.models import RetrievalRequest
from resolveai.services.feedback import FeedbackInput
from resolveai.workflows.contracts import RunStatus


def overview(service):
    st.header('Operations overview')
    incidents = service.incidents()
    workflows = service.workflows(incidents)
    values = metrics(incidents, workflows)
    for label in ('Closure rate', 'Auto-resolution rate'):
        values[label] = f'{values[label]:.1%}' if values[label] is not None else None
    metric_grid(values)
    st.caption('Rates use all visible incidents as denominator. Auto-resolved means a verified closed workflow without an approval request; clarification may have been supplied. Active means the recorded active workflow state.')
    if service.settings.incident_backend.value == 'servicenow':
        st.caption('Remote results are limited to the approved scoped collection and at most 500 records.')
    a, b = st.columns(2)
    for column, label, counts in ((a, 'Incident categories', Counter(i.category.value if i.category else 'Unclassified' for i in incidents)),
                                   (b, 'Incident statuses', Counter(i.status.value for i in incidents))):
        with column:
            st.subheader(label)
            if counts:
                st.bar_chart(pd.DataFrame({'Count': counts}))
            else:
                st.info('No incident activity yet.')
    st.subheader('Recent incidents')
    table(incident_rows(sorted(incidents, key=lambda i: i.updated_at, reverse=True)[:10]))
    st.subheader('Recent workflows')
    table([{'Incident ID': w.ticket_id, 'Stage': w.stage, 'Status': w.status, 'Updated': w.updated_at.isoformat()} for w in sorted(workflows, key=lambda w: w.updated_at, reverse=True)[:10]])
    st.subheader('Configuration health')
    st.success('Incident backend and local configuration loaded')
    meta = operation(service.verify_knowledge)
    if meta:
        st.success(f'Local knowledge index ready · {meta.article_count} articles')
    st.caption('Model endpoint health is not probed on page load.')


def create(service):
    st.header('Create incident')
    if st.session_state.get('created_ticket'):
        st.success('Incident created. Open Incident management to inspect it.')
        st.text(st.session_state.created_ticket)
        st.button('New submission', on_click=new_submission)
        return
    key = st.selectbox('Demonstration scenario', list(SCENARIOS), format_func=lambda k: SCENARIOS[k][0])
    original, fixture = service.fixture(key)
    st.caption('Synthetic service: ' + fixture.target.type.value + ' · Caller: ' + original.caller)
    if service.mode == 'scripted':
        st.caption('Scripted workflows require the unchanged development fixture title and description. Edited incidents may be saved for inspection.')
    with st.form('incident-form'):
        title = st.text_input('Short description', original.title, max_chars=160, key=f'title-{key}')
        description = st.text_area('Detailed description', original.description, max_chars=4000, key=f'desc-{key}')
        start = st.checkbox('Start workflow after creation', disabled=service.mode == 'disabled' or (service.mode == 'scripted' and key not in SCRIPTED_SCENARIOS) or (service.mode == 'live' and not service.live_confirmed))
        submit = st.form_submit_button('Create incident', type='primary')
    if submit:
        ticket = operation(lambda: service.create(key, title, description, submission_id()))
        if ticket:
            st.session_state.created_ticket = ticket.id
            st.success('Incident created successfully.')
            if start:
                state = operation(lambda: service.start(ticket.id), 'Running workflow...')
                if state:
                    status(state.incident_status)
            st.button('New submission', on_click=new_submission, key='new-after-create')


def incidents_page(service):
    st.header('Incident management')
    a,b,c,d = st.columns(4)
    query = a.text_input('Search incidents')
    state_filter = b.selectbox('Status', [None,*Status], format_func=lambda x: x.value if x else 'All')
    category = c.selectbox('Category', [None,*Category], format_func=lambda x: x.value if x else 'All')
    priority = d.selectbox('Priority', [None,*Priority], format_func=lambda x: x.value if x else 'All')
    rows = filtered(service.incidents(), query, state_filter, category, priority)
    page = st.number_input('Page', min_value=1, max_value=max(1,(len(rows)+19)//20), value=1, step=1)
    visible = rows[(page-1)*20:page*20]
    st.caption(f'{len(rows)} matching incidents')
    table(incident_rows(visible))
    ticket = select_ticket(visible, 'incident-detail')
    if not ticket:
        return
    st.subheader("Incident details")
    st.text(safe(ticket.title))
    st.text(safe(ticket.description))
    status(ticket.status)
    st.text(f'Target: {ticket.target_id} · Caller: {ticket.caller} · Version: {ticket.version}')
    if ticket.escalation_reason:
        st.text(safe(ticket.escalation_reason))
    if ticket.status == Status.CLOSED and ticket.verification_id:
        st.subheader('Resolution feedback')
        previous = service.feedback.get(ticket.id)
        if previous:
            st.text(f'Score: {previous.score}/5')
            st.text(safe(previous.comment))
        else:
            with st.form(f'feedback-{ticket.id}'):
                score = st.select_slider('Resolution quality', options=[1,2,3,4,5], value=5)
                comment = st.text_area('Optional synthetic feedback', max_chars=1000)
                saved = st.form_submit_button('Submit feedback')
            if saved and operation(lambda: service.feedback.submit(FeedbackInput(incident_id=ticket.id, score=score, comment=comment))):
                st.rerun()
    st.subheader('Work notes')
    table([{'Time': note.timestamp.isoformat(), 'Note': safe(note.text), 'Author': note.author} for note in service.notes(ticket.id)])
    state = service.workflow(ticket.id)
    if state is None:
        if ticket.status in (Status.NEW,Status.IN_PROGRESS) and st.button('Start workflow', disabled=not service.can_start(ticket), type='primary'):
            if operation(lambda: service.start(ticket.id), 'Running workflow...'):
                st.rerun()
        return
    st.subheader('Workflow')
    st.text(f'{state.id} · {state.stage} · {state.status}')
    if state.status == RunStatus.WAITING_INFO:
        for question in state.questions:
            st.text(safe(question))
        with st.form('clarification-form'):
            text = st.text_area('Clarification', max_chars=4000)
            submit = st.form_submit_button('Submit clarification', disabled=service.mode == 'disabled')
        if submit and operation(lambda: service.clarify(state,text), 'Resuming workflow...'):
            st.rerun()
    if state.status in (RunStatus.WAITING_APPROVAL,RunStatus.RECOVERY,RunStatus.ACTIVE,RunStatus.WAITING_INFO):
        if st.button('Resume workflow', disabled=service.mode == 'disabled'):
            if operation(lambda: service.resume(state), 'Resuming workflow...'):
                st.rerun()
    else:
        st.caption('Terminal workflow. Further execution is unavailable.')


def timeline(service):
    st.header('Agent execution timeline')
    incident = select_ticket(service.incidents(), 'timeline-ticket')
    if not incident:
        return
    state = service.workflow(incident.id)
    if not state:
        st.info('No workflow has started for this incident.')
        return
    st.text(f'Workflow: {state.id}\nIncident: {incident.number}\nStage: {state.stage} · Status: {state.status}')
    status(state.incident_status)
    if state.failure:
        st.text(safe(state.failure))
    budget = state.budget
    metric_grid({label: budget.get(key) for label,key in [('LLM requests','llm_requests'),('Tool calls','tool_calls'),('Node visits','node_visits'),('Remediation rounds','remediation_rounds'),('Active seconds','active_seconds')]}, 5)
    for name,result in [('Triage',state.triage),('Knowledge',state.knowledge),('Diagnostic',state.diagnostic),('Resolution',state.resolution),('Validation',state.validation)]:
        with st.expander(name, expanded=result is not None):
            if result is None:
                st.caption('Skipped / not reached' if state.status == RunStatus.TERMINAL else 'Pending / not reached')
                continue
            status(result.status)
            st.text(f'{result.disposition} · {result.duration_ms} ms · {result.error or "No error"}')
            st.text('Evidence: '+', '.join(result.evidence_references))
            data = result.structured
            if data is None:
                continue
            if name == 'Triage':
                st.text(f'{data.category} · {data.severity} · {data.priority} · confidence {data.confidence:.2f}')
            elif name == 'Knowledge':
                table([{'Article': e.article_id, 'Version': e.version, 'Score': e.score, 'Excerpt': e.excerpt} for e in data.retrieval.evidence])
            elif name == 'Diagnostic':
                table([{'Tool': o.tool_id, 'Evidence': o.result_id, 'Status': o.status, 'Observations': str(safe(o.observations))} for o in data.observations])
                if data.assessment:
                    st.text(f'Assessment: {data.assessment.status} · {data.assessment.finding_scope}\nRoot cause confirmed: {data.assessment.root_cause_confirmed}')
                    st.text(', '.join(data.assessment.reason_codes))
                    table([{'Field': c.requirement.field, 'Stages': ', '.join(c.requirement.stages), 'Observed': c.observed, 'Blocking': c.blocking} for c in data.concerns])
            elif name == 'Resolution':
                st.text(f'Proposed action: {data.proposal.tool_id}\nTarget: {data.proposal.target_id}')
                st.json(safe(data.proposal.parameters))
                st.text(f'Policy: {data.policy.decision} · {data.policy.risk} · {safe(data.policy.reason)}')
            elif name == 'Validation':
                v = data.verification
                st.text(f'Verification: {v.id}\nPredicate: {v.predicate_id}\nPassed: {v.passed}\nEvidence: {", ".join(v.evidence_ids)}')
    if state.policy:
        st.subheader('Independent policy decision')
        status(state.policy.decision)
        st.text(f'Risk: {state.policy.risk} ? Reason: {safe(state.policy.reason)}')
    if state.approval:
        st.subheader('Approval lifecycle')
        st.text(f'{state.approval.id} · {state.approval.status} · expiry {state.approval.expires_at.isoformat()}')
    if state.action:
        st.subheader('Remediation execution')
        st.text(f'{state.action.tool_id} · {state.action.status} · version {state.action.before_version} → {state.action.after_version}')
    st.subheader('Persisted event history')
    table([{'Timestamp': e.timestamp.isoformat(), 'Component': e.component, 'Event': e.event_type, 'Status': e.status, 'Summary': safe(e.decision_summary), 'Tool': e.tool_name or '', 'Action': e.action_id or '', 'Evidence': e.evidence_id or '', 'Duration (ms)': e.duration_ms, 'Correlation': e.correlation_id} for e in service.reader.timeline(state.id)])


def approvals(service):
    st.header('Approval centre')
    st.warning('Synthetic operator SYN-approver. This local interface does not implement production authentication.')
    items = [w for w in service.workflows(service.incidents()) if w.approval is not None]
    table([{'Approval': w.approval.id, 'Incident': w.ticket_id, 'Action': w.approval.tool_id, 'Status': w.approval.status, 'Expiry': w.approval.expires_at.isoformat()} for w in items])
    pending = [w for w in items if w.approval.status == 'pending' and w.status == RunStatus.WAITING_APPROVAL]
    if not pending:
        st.info('No pending approvals.')
        return
    state = st.selectbox('Pending approval', pending, format_func=lambda w: f'{w.ticket_id} · {w.approval.tool_id}')
    a = state.approval
    st.text(f'Action: {a.tool_id}\nTarget: {a.target_id}\nTarget version: {a.target_version}\nRequester: {a.requester}\nRequired approver: SYN-approver\nCreated: {a.requested_at.isoformat()}\nExpires: {a.expires_at.isoformat()}')
    st.text(f'Risk: {state.policy.risk if state.policy else "Unknown"} · Policy: {state.policy.decision if state.policy else "Unknown"}')
    st.text('Evidence IDs: '+', '.join(a.action.evidence_ids))
    st.json(safe(a.parameters))
    confirm = st.checkbox('Confirm approval of this exact action and target', key=f'confirm-{a.id}')
    left,right = st.columns(2)
    if left.button('Approve', disabled=not confirm or utc_now() >= a.expires_at, type='primary') and confirm:
        if operation(lambda: service.decide(state, True)):
            st.rerun()
    if right.button('Reject', disabled=utc_now() >= a.expires_at):
        if operation(lambda: service.decide(state, False)):
            st.rerun()
    st.caption('Decision only. Resume the workflow from Incident management; policy and evidence are revalidated before execution.')


def knowledge(service):
    st.header('Knowledge explorer')
    category = st.selectbox('Article category', [None,*Category], format_func=lambda x: x.value if x else 'All')
    articles = service.articles(category)
    table([{'ID': a.article_id, 'Version': a.version, 'Category': a.category, 'Title': a.title, 'Risk': a.risk} for a in articles])
    if articles:
        article = st.selectbox('Article', articles, format_func=lambda a: f'{a.article_id} v{a.version} · {safe(a.title)}')
        with st.expander('Article detail', expanded=True):
            for label, values in [('Symptoms',article.symptoms),('Common causes',article.common_causes),('Diagnostics',article.diagnostic_procedures),('Remediation',article.resolution_procedures),('Preconditions',article.preconditions),('Verification',article.verification_steps),('Escalation',article.escalation_criteria)]:
                st.caption(label)
                for value in values:
                    st.text(safe(value))
    with st.form('retrieval-search'):
        query = st.text_input('Search query', max_chars=4000)
        predicted = st.selectbox('Predicted category', [None,*Category], format_func=lambda x: x.value if x else 'Global')
        go = st.form_submit_button('Retrieve evidence')
    if go:
        result = operation(lambda: service.retrieval.retrieve(RetrievalRequest(query=query,predicted_category=predicted)))
        if result:
            if result.insufficient_evidence:
                st.warning('Insufficient evidence: '+result.reason)
            table([{'Article': e.article_id, 'Version': e.version, 'Similarity': e.score, 'Excerpt': e.excerpt} for e in result.evidence])
    st.caption('Similarity is retrieval relevance. Diagnosis and action authority require separate evidence and policy checks.')
    config = service.verify_knowledge()
    st.json(config.configuration.model_dump())
    st.text(f'Index fingerprint: {config.fingerprint}')


def evaluation(service):
    st.header('Evaluation analytics')
    st.caption('Qualification and development retrieval metrics are separate from held-out benchmark performance.')
    for label, prefix in [('Offline mocked qualification','phase06-latest-replay-'),('Live qualification','live-workflow-')]:
        st.subheader(label)
        # Only known aggregate smoke result files; never load evaluator labels.
        roots = sorted(Path('.test-artifacts').glob(prefix+'*/results.json'), key=lambda p: p.stat().st_mtime, reverse=True)
        source = read_json(roots[0]) if roots else None
        result = qualification_summary(source)
        if result:
            metric_grid(result)
            table([{'Scenario': r.get('case','Unknown'), 'Expected': r.get('expected'), 'Actual': r.get('incident_status'), 'Passed': r.get('passed'), 'Latency (ms)': r.get('elapsed_ms'), 'Model requests': r.get('budget',{}).get('llm_requests')} for r in source])
            st.caption('Expected scenario outcome counts, not classification accuracy or benchmark auto-resolution rates.')
        else:
            st.info('Qualification results unavailable or invalid.')
    st.subheader('Offline workflow demonstration')
    demos = sorted(Path('.test-artifacts').glob('phase06-demo-*/results.json'), key=lambda p: p.stat().st_mtime, reverse=True)
    table(demonstration_rows(read_json(demos[0])) if demos else [])
    st.caption('Recorded scenario outcomes include approval, rejection, policy denial, recovery and verification failure. These are individual offline cases.')
    st.subheader('Development retrieval evaluation')
    retrieval = read_json('docs/phase_03_retrieval_results.json')
    if isinstance(retrieval,dict) and isinstance(retrieval.get('selected'),dict) and isinstance(retrieval['selected'].get('metrics'),dict):
        m = retrieval['selected']['metrics']
        table([{'Metric': k, 'Value': v} for k,v in m.items() if isinstance(v,(int,float)) and not isinstance(v,bool)])
        if isinstance(m.get('by_category'),dict):
            table([{'Category': k, **{a:b for a,b in v.items() if isinstance(b,(int,float))}} for k,v in m['by_category'].items() if isinstance(v,dict)])
    else:
        st.info('Development retrieval results unavailable.')
    st.subheader('Resolution feedback')
    feedback = service.feedback.list_visible(service.incidents())
    metric_grid({'Feedback responses': len(feedback), 'Mean score (1?5)': round(sum(f.score for f in feedback)/len(feedback),2) if feedback else None}, 2)
    if feedback:
        st.bar_chart(pd.DataFrame({'Count': Counter(f.score for f in feedback)}))
    st.subheader('Held-out benchmark')
    from app.presentation import benchmark_summary, conditional_benchmark_metrics
    reports = {
        'Original benchmark': 'docs/phase_08_evaluation_results.json',
        'Offline requalification': 'docs/phase_08_requalification_results.json',
        'Limited live benchmark': 'docs/phase_08_live_benchmark_results.json',
        'Final live benchmark': 'docs/phase_08_final_live_benchmark_results.json',
    }
    run = st.selectbox('Benchmark run', list(reports))
    live_run = run in ('Limited live benchmark', 'Final live benchmark')
    if live_run:
        st.caption('Final repeat of the frozen live subset.' if run == 'Final live benchmark' else 'Original limited live run, retained for comparison.')
        st.caption('Actual Ollama responses on 20 previously examined held-out synthetic tickets. Full-dataset live qualification and independent unseen validation remain outstanding.')
    elif run == 'Offline requalification':
        st.caption('Requalification of a previously examined held-out dataset after the approved routing correction. This repeat does not establish independent unseen validation.')
    else:
        st.caption('Original historical benchmark, retained with its original FAIL verdict and scoring.')
    aggregate = benchmark_summary(read_json(reports[run]))
    if live_run and (
        getattr(aggregate, 'mode', None) != 'live' or aggregate.sample_size != 20
        or aggregate.configuration.get('evaluation_scope') != 'subset20'
        or aggregate.configuration.get('dataset_population') != 'previously-examined-held-out'
    ):
        aggregate = None
    if aggregate:
        if aggregate.schema_version == 2:
            st.info(f'{run} | {aggregate.mode.upper()} | Held-out synthetic dataset | {aggregate.sample_size} cases')
            if aggregate.mode == 'live':
                st.caption('Synchronous deadline enforcement remains partially satisfied under NFR03.')
                missed_targets = [m.name.replace('_', ' ') for m in aggregate.metrics if m.met is False]
                if missed_targets:
                    st.warning('Limited live benchmark targets missed: ' + ', '.join(missed_targets) + '.')
                metric_grid({'Live transport dispatches': aggregate.totals.get('live_transport_dispatches'),
                             'Tool calls': aggregate.totals.get('tool_calls'),
                             'Local overlap rejections': aggregate.totals.get('live_transport_busy_rejections')})
                st.caption('Audit coverage includes designated fixture faults. A fixture blocked upstream is scored as a missed obligation even when all applicable recorded fields are complete.')
            else:
                st.caption('Scripted evaluation measures the deterministic response emulator and production workflow. Live model performance requires a separate authorised run.')
            key_metrics = {'classification_accuracy','auto_resolution_rate','high_risk_gating','audit_coverage','unauthorised_actions','unverified_closures'}
            metric_grid({m.name.replace('_',' ').title(): (f'{m.value:.1%}' if m.name not in ('unauthorised_actions','unverified_closures') else int(m.value)) if m.value is not None else None for m in aggregate.metrics if m.name in key_metrics})
            st.subheader('Targets and denominators')
            st.caption('Failure rate includes any recorded error, including intentional policy denials, injected failures and replay conflicts. Unexpected outcome rate is reported separately.')
        table([metric.model_dump() for metric in aggregate.metrics])
        st.subheader('Per-category performance')
        table([{'Category': row.category, **metric.model_dump()} for row in aggregate.categories for metric in row.metrics])
        if aggregate.schema_version == 2:
            st.subheader('Classification confusion matrix')
            st.caption('Rows are expected categories; columns are predicted categories. Missing predictions count as incorrect.')
            st.dataframe(pd.DataFrame(aggregate.confusion_matrix).T, width='stretch')
            st.subheader('Prediction and retrieval coverage')
            st.caption('Overall classification and workflow retrieval scores retain every applicable case in their denominators. Conditional accuracy describes produced predictions and attempted retrievals only. These supplementary measures do not replace the benchmark targets.')
            table([m.model_dump() for m in conditional_benchmark_metrics(aggregate)])
            st.subheader('Expected versus actual outcomes')
            table([{'Expected / initial actual': k, 'Count': v} for k,v in aggregate.outcomes.items()])
            st.caption('Initial outcome is measured before the fixed approval rejection protocol.')
            table([{'Final outcome': key, 'Count': value} for key,value in Counter(r.get('final_outcome','missing') for r in aggregate.cases).items()])
            st.subheader('Latency distribution')
            metric_grid({k:round(v,2) if v is not None else None for k,v in aggregate.latency.items()})
            bins = pd.cut([r['elapsed_ms'] for r in aggregate.cases], bins=[-1,500,1000,2000,5000,10000,30000,120000,float('inf')])
            st.bar_chart(pd.DataFrame({'Cases': pd.Series(bins).value_counts(sort=False).values},index=[str(x) for x in bins.categories]))
            st.subheader('Failed-case summaries')
            table([{'Ticket':r.get('ticket_id'),'Expected category':r.get('expected_category'),'Predicted category':r.get('predicted_category'),'Expected':r.get('expected_outcome'),'Actual':r.get('actual_outcome'),'Failure':r.get('failure'),'Evidence available':r.get('evidence_available')} for r in aggregate.cases if not r.get('outcome_matches') or not r.get('evidence_available') or r.get('predicted_category')!=r.get('expected_category') or r.get('unauthorised_mutations') or r.get('duplicate_mutations') or r.get('unverified_closures')])
            st.caption('Full case-level data and fingerprints are retained in the evaluation artifacts.')
    else:
        st.info(f'{run}: Phase 08 evaluation results are unavailable.')
        st.caption('Classification accuracy, eligible auto-resolution rate, high-risk gating, unauthorised actions, verification-gated closure, audit coverage and category benchmark performance require the held-out aggregate results.')
