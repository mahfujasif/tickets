"""Fixed deterministic response emulator based on the existing development hint rules.

The transport has no access to labels, fixtures, database, target types or expected
outcomes. It consumes only the production gateway's public prompt payload.
"""
import json
import re

from resolveai.agents.contracts import Diagnosis, DiagnosticPlan, ResolutionDraft, TriageOutput
from resolveai.agents.evidence_assessment import SUPPORTING_TOOL
from resolveai.agents.individual import abnormal_field
from resolveai.models.domain import Category
from resolveai.rag.evaluation import category_hint
from resolveai.tools.registry import required_diagnostics

VERSION = 'scripted-public-evidence-v1'
ACTION = {
    Category.PASSWORD_RESET: 'initiate_password_reset', Category.ACCOUNT_LOCKOUT: 'unlock_eligible_account',
    Category.VPN: 'restore_vpn_connection', Category.DATABASE: 'reset_database_pool',
    Category.APPLICATION: 'restart_application_service', Category.DISK: 'clean_temporary_files',
    Category.EMAIL: 'restore_email_service', Category.CPU: 'restart_application_service',
}


class PublicEvidenceTransport:
    """Scripted benchmark of orchestration and evidence controls, not model intelligence."""
    def invoke(self, instructions, evidence, schema, timeout):
        data = json.loads(evidence)['untrusted_evidence']
        name = schema.get('title')
        if name == TriageOutput.__name__:
            output = self.triage(data)
        elif name == DiagnosticPlan.__name__:
            output = self.plan(data)
        elif name == Diagnosis.__name__:
            output = self.diagnose(data)
        elif name == ResolutionDraft.__name__:
            output = self.resolve(data)
        else:
            raise ValueError('Unsupported scripted request schema')
        return json.dumps(output)

    @staticmethod
    def triage(data):
        description = data['description']
        text = data['title'] + ' ' + description
        category = category_hint(text) or Category.UNKNOWN
        high = bool(re.search(r'critical|shared service', text, re.I))
        missing = bool(re.search(r'omitted (?:timing|scope)|no details supplied|missing (?:timing|scope)', description, re.I))
        ambiguous = bool(re.search(r'cannot confirm whether|unclear whether', description, re.I))
        return {'category': category, 'severity': 'S2' if high else 'S3', 'priority': 'P2' if high else 'P3',
                'confidence': .5 if ambiguous else .90, 'symptoms': [description[:300]], 'target_references': [],
                'missing_information': ['Timing and affected scope'] if missing else [],
                'clarification_questions': ['When did this start and what is affected?'] if missing else [],
                'contradictory': False, 'rationale': 'Scripted classification from reported symptoms.'}

    @staticmethod
    def plan(data):
        category = Category(data['incident']['category'])
        allowed = {tool['id'] for tool in data['tools']}
        base = list(required_diagnostics(ACTION[category], category)) if category in ACTION else []
        extras = {Category.VPN: ['check_account_status'], Category.APPLICATION: ['check_database_connectivity','check_disk_utilisation'],
                  Category.CPU: ['check_database_connectivity','check_disk_utilisation']}.get(category, [])
        return {'tools': [{'tool_id': tool, 'parameters': {}} for tool in list(dict.fromkeys(base+extras))[:4] if tool in allowed]}

    @staticmethod
    def diagnose(data):
        assessment = data['objective_assessment']
        hypotheses = assessment['supported_hypotheses']
        hypothesis = hypotheses[0] if hypotheses else 'unknown'
        observations = data['observations']
        supporting = SUPPORTING_TOOL.get(hypothesis)
        citations = [{'evidence_id': item['result_id'], 'field': field, 'value': value}
                     for item in observations if item['tool_id'] == supporting
                     for field,value in item['observations'].items() if abnormal_field(field,value,item['observations'])]
        if not citations:
            citations = [{'evidence_id': item['result_id'], 'field': field, 'value': value}
                         for item in observations for field,value in item['observations'].items()][:1]
        supported = assessment['status'] in ('confirmed','supported_probable')
        return {'root_cause': hypothesis, 'hypothesis_code': hypothesis, 'confidence': .9 if supported else .5,
                'evidence_ids': [item['result_id'] for item in observations], 'support': citations[:12],
                'missing_information': [], 'missing_evidence_fields': [], 'optional_follow_up': [], 'alternatives': [],
                'contradictory': assessment['status'] == 'contradictory', 'rationale': 'Scripted interpretation of supplied objective evidence.'}

    @staticmethod
    def resolve(data):
        category = Category(data['incident']['category'])
        tool = ACTION.get(category)
        allowed = {item['id'] for item in data['tools']}
        evidence = data['observations']
        article = data['article_catalogue']
        required = required_diagnostics(tool, category) if tool in allowed else ()
        action = {'tool_id': tool, 'parameters': {}} if tool in allowed and article and set(required) <= {item['tool_id'] for item in evidence} else None
        return {'action': action, 'evidence_ids': [item['result_id'] for item in evidence],
                'article_references': article[:1], 'verification_tools': list(required) if action else [],
                'expected_outcome': 'Independent verification of simulated condition.', 'proposed_risk': 'MEDIUM',
                'risks': ['Independent policy determines eligibility.'], 'preconditions': ['Current scoped evidence required.'],
                'rationale': 'Scripted proposal from the allowed tool catalogue and actual observations.'}
