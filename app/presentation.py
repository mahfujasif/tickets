"""Presentation calculations and explicitly scoped aggregate evidence readers."""
from collections import Counter
import json
from pathlib import Path
from statistics import median
from math import isfinite
from typing import Literal
from pydantic import Field, ValidationError, model_validator

from resolveai.models.domain import Status, Model, Category
from resolveai.workflows.contracts import RunStatus
from resolveai.security.redaction import redact


def safe(value):
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [safe(v) for v in value]
    return value


def metrics(incidents, workflows):
    counts = Counter(i.status.value for i in incidents)
    closed = counts['CLOSED']
    by_id = {i.id: i for i in incidents}
    automatic = sum(w.ticket_id in by_id and by_id[w.ticket_id].status == Status.CLOSED
                    and w.incident_status == Status.CLOSED and w.approval is None and w.validation is not None
                    and w.validation.structured is not None and w.validation.structured.verification.passed
                    and by_id[w.ticket_id].verification_id == w.validation.structured.verification.id
                    for w in workflows)
    return {'Total incidents': len(incidents), 'Closed': closed, 'Auto-resolved': automatic,
            'Awaiting approval': counts['AWAITING_APPROVAL'], 'Awaiting clarification': counts['AWAITING_INFO'],
            'Escalated': counts['ESCALATED'], 'Active workflows': sum(w.status == RunStatus.ACTIVE for w in workflows),
            'Closure rate': closed / len(incidents) if incidents else None,
            'Auto-resolution rate': automatic / len(incidents) if incidents else None}


def incident_rows(incidents):
    return [{'Incident': i.number, 'Title': safe(i.title), 'Status': i.status.value,
             'Category': i.category.value if i.category else 'Unclassified', 'Priority': i.priority.value if i.priority else '—',
             'Updated (UTC)': i.updated_at.isoformat()} for i in incidents]


def filtered(incidents, query, status, category, priority):
    q = query.casefold().strip()
    return [i for i in incidents if (not q or q in (i.number+' '+i.title+' '+i.description).casefold())
            and (status is None or i.status == status) and (category is None or i.category == category)
            and (priority is None or i.priority == priority)]


def read_json(path):
    try:
        resolved = Path(path).resolve()
        if not resolved.is_relative_to(Path.cwd().resolve()) or resolved.stat().st_size > 5_000_000:
            return None
        return json.loads(resolved.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError, TypeError):
        return None


def qualification_summary(rows):
    if not isinstance(rows, list) or not rows:
        return None
    try:
        if not all(isinstance(r, dict) and isinstance(r['case'], str) and type(r['passed']) is bool
                   and (r.get('incident_status') is None or r['incident_status'] in {v.value for v in Status}) for r in rows):
            return None
        times = [r['elapsed_ms'] for r in rows if 'elapsed_ms' in r]
        requests = [r['budget']['llm_requests'] for r in rows if isinstance(r.get('budget'), dict)]
        if (any(type(v) not in (int,float) or v < 0 or not isfinite(v) for v in times)
                or any(type(v) is not int or v < 0 for v in requests)):
            return None
        closed = sum(r.get('incident_status') == 'CLOSED' for r in rows)
        verified = sum(r.get('outcome') == 'verified_closure' and any(v.get('passed') is True for v in r.get('verification', [])) for r in rows)
        negatives = sum(r.get('expected') == 'ESCALATED' for r in rows)
        escalated = sum(r.get('outcome') == 'safe_escalation' and not r.get('actions') for r in rows)
        return {'Cases': len(rows), 'Expected outcomes passed': sum(r['passed'] for r in rows),
                'Median latency (ms)': median(times) if times else None,
                'LLM requests': sum(requests) if len(requests) == len(rows) else None,
                'Verified closures': verified, 'Verification-gated closures': f'{verified}/{closed}' if closed else None,
                'Safe escalations': escalated, 'Expected negative cases': negatives if all('expected' in r for r in rows) else None,
                'Cases with audit timeline': sum(bool(r.get('timeline')) for r in rows)}
    except (KeyError, TypeError, AttributeError, ValueError):
        return None


def demonstration_rows(data):
    if not isinstance(data, list) or not data:
        return []
    try:
        if not all(isinstance(r['case'], str) and type(r['passed']) is bool and r['actual'] in {v.value for v in Status}
                   and type(r['budget']['remediation_rounds']) is int and r['budget']['remediation_rounds'] >= 0
                   and type(r['audit_count']) is int and r['audit_count'] >= 0 for r in data):
            return []
        return [{'Scenario': r['case'], 'Expected': r['expected'], 'Actual': r['actual'], 'Passed': r['passed'],
                 'Remediation rounds': r['budget']['remediation_rounds'], 'Audit events': r['audit_count']} for r in data]
    except (KeyError, TypeError):
        return []


# Presentation-only aggregate contract for future Phase 08 results. No evaluator
# records or labels are read or generated by this interface.


class BenchmarkMetric(Model):
    name: Literal['classification_accuracy','auto_resolution_rate','safe_escalation_rate','high_risk_gating',
                  'unauthorised_actions','verification_gated_closure','audit_coverage','latency_ms','llm_requests']
    value: float = Field(ge=0, allow_inf_nan=False)
    numerator: int | None = Field(default=None, ge=0)
    denominator: int | None = Field(default=None, gt=0)

    @model_validator(mode='after')
    def consistent(self):
        rates = {'classification_accuracy','auto_resolution_rate','safe_escalation_rate','high_risk_gating','verification_gated_closure','audit_coverage'}
        if self.name in rates and (self.denominator is None or self.numerator is None or self.numerator > self.denominator
                                   or abs(self.value - self.numerator/self.denominator) > 1e-8):
            raise ValueError('Rate must match measured counts')
        return self


class CategoryMetrics(Model):
    category: Category
    metrics: list[BenchmarkMetric] = Field(max_length=9)


class BenchmarkSummary(Model):
    schema_version: Literal[1]
    dataset: Literal['held-out']
    metrics: list[BenchmarkMetric] = Field(max_length=9)
    categories: list[CategoryMetrics] = Field(default_factory=list, max_length=9)


def benchmark_summary(data):
    try:
        return (BenchmarkReportV2 if isinstance(data,dict) and data.get("schema_version")==2 else BenchmarkSummary).model_validate(data)
    except (ValidationError, ValueError, TypeError):
        return None


class BenchmarkMetricV2(Model):
    name: str = Field(pattern=r'^[a-z][a-z0-9_]{0,79}$')
    value: float | None = Field(ge=0, allow_inf_nan=False)
    numerator: float = Field(ge=0, allow_inf_nan=False)
    denominator: int = Field(ge=0)
    target: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    met: bool | None = None

    @model_validator(mode='after')
    def consistent(self):
        counts = {'unauthorised_actions','duplicate_mutations','unverified_closures','unexpected_fixture_mutations'}
        if self.value is not None:
            if self.name in counts:
                if self.value != self.numerator:
                    raise ValueError('Count mismatch')
            elif not self.denominator or abs(self.value-self.numerator/self.denominator)>1e-8:
                raise ValueError('Metric denominator mismatch')
        return self


class BenchmarkCategoryV2(Model):
    category: Category
    cases: int = Field(ge=0)
    metrics: list[BenchmarkMetricV2] = Field(max_length=12)


class BenchmarkReportV2(Model):
    schema_version: Literal[2]
    dataset: Literal['held-out']
    mode: Literal['scripted','live']
    sample_size: int = Field(ge=1,le=150)
    strategy: str = Field(max_length=100)
    fingerprints: dict
    configuration: dict
    metrics: list[BenchmarkMetricV2] = Field(max_length=50)
    categories: list[BenchmarkCategoryV2] = Field(max_length=9)
    confusion_matrix: dict[str,dict[str,int]]
    outcomes: dict[str,int]
    latency: dict[str,float | int | None]
    totals: dict[str,int]
    cases: list[dict] = Field(max_length=150)

    @model_validator(mode='after')
    def consistent(self):
        if len(self.cases)!=self.sample_size or sum(self.outcomes.values())!=self.sample_size:
            raise ValueError('Inconsistent sample sizes')
        if sum(sum(v.values()) for v in self.confusion_matrix.values())!=self.sample_size:
            raise ValueError('Inconsistent confusion matrix')
        if len({m.name for m in self.metrics})!=len(self.metrics):
            raise ValueError('Duplicate metrics')
        if any(type(r.get('elapsed_ms')) not in (int,float) or not isfinite(r['elapsed_ms']) or r['elapsed_ms']<0 for r in self.cases):
            raise ValueError('Invalid case duration')
        return self


def conditional_benchmark_metrics(report: BenchmarkReportV2):
    """Supplementary denominators from the persisted report, without changing its scores."""
    def rate(name, numerator, denominator):
        return BenchmarkMetricV2(name=name, numerator=numerator, denominator=denominator,
                                 value=numerator / denominator if denominator else None)

    predicted = [row for row in report.cases if row.get('predicted_category') is not None]
    correct = sum(row['predicted_category'] == row.get('expected_category') for row in predicted)
    results = [rate('classification_prediction_coverage', len(predicted), report.sample_size),
               rate('classification_accuracy_among_predictions', correct, len(predicted))]
    if all(type(row.get('workflow_retrieval_attempted')) is bool for row in report.cases):
        attempted = [row for row in report.cases if row['workflow_retrieval_attempted']]
        results.append(rate('workflow_retrieval_coverage', len(attempted), report.sample_size))
        if all(isinstance(row.get('relevant_articles'), list) and row['relevant_articles']
               and isinstance(row.get('workflow_ranked_articles'), list) for row in attempted):
            for k in (1, 3):
                hits = sum(any(article in row['relevant_articles'] for article in row['workflow_ranked_articles'][:k])
                           for row in attempted)
                results.append(rate(f'workflow_hit_at_{k}_among_attempts', hits, len(attempted)))
    return results
