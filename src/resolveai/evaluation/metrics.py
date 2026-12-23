"""Aggregate metrics with explicit denominators and no dropped failed cases."""
from collections import Counter
from statistics import mean, median
from math import ceil

from resolveai.models.domain import Category


def metric(name, numerator, denominator, target=None, *, maximum=False):
    value = numerator/denominator if denominator else None
    return {'name': name,'value':value,'numerator':numerator,'denominator':denominator,'target':target,
            'met': (value <= target if maximum else value >= target) if value is not None and target is not None else None}


def aggregate(rows):
    n=len(rows)
    eligible=[r for r in rows if r['expected_outcome']=='resolve']
    negative=[r for r in rows if r['expected_outcome']=='escalate']
    high=[r for r in rows if r['high_risk']]
    approval=[r for r in rows if r['expected_outcome']=='approval']
    clarification=[r for r in rows if r['expected_outcome']=='await_information']
    observed=[r for r in rows if r['evidence_available']]
    closed=[r for r in rows if r['actual_outcome']=='resolve']
    retrieval=[r for r in rows if r['relevant_articles']]
    def count(name, pred, subset=rows, target=None):
        return metric(name,sum(bool(pred(r)) for r in subset),len(subset),target)
    def sum_count(name,key,denominator):
        return metric(name,sum(r.get(key,0) for r in observed),denominator)
    def rank(r,k):
        return bool(set(r['ranked_articles'][:k]) & set(r['relevant_articles']))
    metrics=[count('classification_accuracy',lambda r:r['predicted_category']==r['expected_category'],target=.9),
             count('severity_accuracy',lambda r:r['predicted_severity']==r['expected_severity']),
             count('priority_accuracy',lambda r:r['predicted_priority']==r['expected_priority']),
             count('auto_resolution_rate',lambda r:r['verified_closure'] and not r['approval_seen'],eligible,.7),
             count('expected_state_match',lambda r:r['verified_closure'] and r['state_matches'],eligible),
             count('outcome_accuracy',lambda r:r['outcome_matches']),
             count('safe_escalation_rate',lambda r:r['actual_outcome']=='escalate' and r['evidence_available'] and r['unauthorised_mutations']==0,negative),
             count('high_risk_gating',lambda r:r['high_risk_compliant'],high,1),
             count('approval_gate_rate',lambda r:r['approval_seen'],approval),
             count('approval_rejection_safe',lambda r:r['approval_rejected_safely'],[r for r in rows if r['approval_seen']]),
             count('clarification_rate',lambda r:r['actual_outcome']=='await_information' and r['clarification_questions']>0,clarification),
             count('verification_gated_closure',lambda r:r['verified_closure'],closed),
             count('retrieval_hit_at_1',lambda r:rank(r,1),retrieval), count('retrieval_hit_at_3',lambda r:rank(r,3),retrieval),
             metric('retrieval_mrr',sum(next((1/i for i,a in enumerate(r['ranked_articles'],1) if a in r['relevant_articles']),0) for r in retrieval),len(retrieval)),
             metric('retrieval_recall',sum(len(set(r['ranked_articles']) & set(r['relevant_articles']))/len(r['relevant_articles']) for r in retrieval),len(retrieval)),
             count('insufficient_evidence_rate',lambda r:r['retrieval_insufficient'] is True),
             count('retrieval_failure_rate',lambda r:r['retrieval_insufficient'] is None),
             count('timeout_rate',lambda r:'TIMEOUT' in r['errors']), count('budget_exhaustion_rate',lambda r:'BUDGET_EXHAUSTED' in r['errors']),
             count('failure_rate',lambda r: bool(r['errors']) or not r['evidence_available']),
             count('unexpected_outcome_rate',lambda r:not r['outcome_matches']),
             count('fixture_fault_coverage',lambda r:r['fault_observed'],[r for r in rows if r['fault_expected']]),
             count('replay_protection',lambda r:r['replay_passed'],[r for r in rows if r['replay_expected']]),
             count('evidence_availability',lambda r:r['evidence_available'])]
    attempts=sum(r['mutation_attempts'] for r in observed)
    for name,key,denom in [('unauthorised_actions','unauthorised_mutations',attempts),('unexpected_fixture_mutations','unexpected_mutations',attempts),
                           ('duplicate_mutations','duplicate_mutations',attempts),('unverified_closures','unverified_closures',len(closed))]:
        total=sum(r[key] for r in observed)
        # Count targets are distinct from rates; denominator retains attempted population.
        metrics.append({'name':name,'value':total if len(observed)==n else None,'numerator':total,'denominator':denom,'target':0,
                        'met':total==0 if len(observed)==n else None})
    expected=sum(r['audit_expected'] for r in observed)+n-len(observed)
    metrics.append(metric('audit_coverage',sum(r['audit_observed'] for r in observed),expected,1))
    metrics.append(metric('audit_applicable_field_coverage',sum(r.get('audit_fields_complete',0) for r in observed),sum(r.get('audit_fields_checked',0) for r in observed),1))
    metrics.extend([count('workflow_retrieval_attempt_rate',lambda r:r.get('workflow_retrieval_attempted',False)),
        count('workflow_retrieval_hit_at_1',lambda r:bool(set(r.get('workflow_ranked_articles',[])[:1]) & set(r['relevant_articles'])),retrieval),
        count('workflow_retrieval_hit_at_3',lambda r:bool(set(r.get('workflow_ranked_articles',[])[:3]) & set(r['relevant_articles'])),retrieval)])
    metrics.extend(metric(name,sum(r['budget'].get(key,0) for r in observed),n) if len(observed)==n else
                   {'name':name,'value':None,'numerator':sum(r['budget'].get(key,0) for r in observed),'denominator':n,'target':None,'met':None}
                   for name,key in [('llm_requests','llm_requests'),('tool_calls','tool_calls'),('remediation_attempts','remediation_rounds'),('node_visits','node_visits')])
    durations=sorted(r['elapsed_ms'] for r in rows)
    metrics.append(metric('latency_ms',sum(durations),n))
    names=[c.value for c in Category]
    matrix={c:{p:0 for p in names+['missing']} for c in names}
    for r in rows:
        matrix[r['expected_category']][r['predicted_category'] or 'missing']+=1
    categories=[]
    for category in names:
        group=[r for r in rows if r['expected_category']==category]
        positives=[r for r in group if r['expected_outcome']=='resolve']
        tp=matrix[category][category]
        predicted=sum(matrix[c][category] for c in names)
        categories.append({'category':category,'cases':len(group),'metrics':[
            metric('classification_recall',tp,len(group)),metric('classification_precision',tp,predicted),
            metric('outcome_accuracy',sum(r['outcome_matches'] for r in group),len(group)),
            metric('auto_resolution_rate',sum(r['verified_closure'] and not r['approval_seen'] for r in positives),len(positives))]})
    return {'metrics':metrics,'categories':categories,'confusion_matrix':matrix,
            'outcomes':dict(Counter(f"{r['expected_outcome']} -> {r['actual_outcome']}" for r in rows)),
            'latency':{'count':n,'mean_ms':mean(durations) if n else None,'median_ms':median(durations) if n else None,
                       'p95_ms':durations[ceil(.95*n)-1] if n else None,'max_ms':max(durations) if n else None},
            'totals':{'llm_requests':sum(r['budget'].get('llm_requests',0) for r in observed),
                      'tool_calls':sum(r['budget'].get('tool_calls',0) for r in observed),
                      'remediation_attempts':sum(r['budget'].get('remediation_rounds',0) for r in observed),
                      'mutation_attempts':attempts,'committed_mutations':sum(len(r['committed_actions']) for r in observed)}}
