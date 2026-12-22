import json

import pytest

from resolveai.agents.contracts import Diagnosis
from resolveai.agents.demo import diagnosis_reply, scripted_replies
from resolveai.agents.diagnostic_output import SyntheticDiagnostics
from resolveai.agents.evidence_assessment import assess_evidence, EvidenceStatus, Agreement, model_agreement
from resolveai.agents.evidence_requirements import (
    EvidenceStage, requirements_for, classify_concerns, unresolved_authorisation,
)
from resolveai.agents.gateway import Failure, ScriptedTransport
from resolveai.agents.individual import diagnosis_error
from resolveai.agents.live_smoke import run_checks
from resolveai.agents.qualification import AMBIGUOUS_CAUSE
from resolveai.config.settings import Settings
from resolveai.models.domain import Category
from resolveai.tools.contracts import DiagnosticResult, VerificationSpec, Decision
from resolveai.tools.verification import VerificationService
from test_agents import prepared
from test_hybrid_assessment import ACCOUNT, SCOPE, observation
from test_targeted_semantics import matrix_replies
from test_tools import setup, diagnostics, proposal, snapshot

D, A, V = EvidenceStage.DIAGNOSTIC, EvidenceStage.AUTHORISATION, EvidenceStage.VERIFICATION


@pytest.mark.parametrize("category,field,stages", [
    (Category.PASSWORD_RESET, "check_account_status.reset_complete", {A, V}),
    (Category.ACCOUNT_LOCKOUT, "check_account_status.privileged", {A}),
    (Category.ACCOUNT_LOCKOUT, "check_account_status.reset_complete", {EvidenceStage.OPTIONAL}),
    (Category.VPN, "check_network_connectivity.reachable", {A, V}),
    (Category.DATABASE, "check_database_connectivity.reachable", {D, A, V}),
    (Category.APPLICATION, "check_application_health.healthy", {D, A, V}),
    (Category.DISK, "check_disk_utilisation.capacity_bytes", {A}),
    (Category.EMAIL, "check_email_service_status.send_receive_ok", {D, V}),
    (Category.CPU, "check_cpu_utilisation.cpu_percent", {D, A, V}),
])
def test_versioned_requirements_cover_categories(category, field, stages):
    requirements = requirements_for(category)
    requirement = next(item for item in requirements if item.field == field)
    assert set(requirement.stages) == stages
    assert requirement.rule_version == "evidence-requirements-v1"


def model_diagnosis(item, **changes):
    return Diagnosis(root_cause="unknown", hypothesis_code="credential_expiry", confidence=.9,
        evidence_ids=[item.result_id], support=[{"evidence_id": item.result_id, "field": "auth_ok", "value": False}],
        alternatives=[], missing_information=[], contradictory=False, rationale="Synthetic interpretation", **changes)


def test_probable_expiry_without_post_remediation_evidence():
    values = {key: value for key, value in ACCOUNT.items() if key != "reset_complete"}
    item = observation("check_account_status", values)
    assessment = assess_evidence(Category.PASSWORD_RESET, [item], scope=SCOPE, reported_text="Password has expired")
    diagnosis = model_diagnosis(item, missing_evidence_fields=["reset_complete"])
    concerns = classify_concerns(diagnosis, Category.PASSWORD_RESET, [item])
    assert assessment.status == EvidenceStatus.PROBABLE and assessment.finding_scope == "probable_cause"
    assert assessment.root_cause_confirmed is False and diagnosis.root_cause == "unknown"
    assert diagnosis_error(diagnosis, [item], assessment) is None
    assert model_agreement(assessment, diagnosis) == Agreement.DOWNSTREAM_CONCERN
    assert concerns[0].observed is False and set(concerns[0].requirement.stages) == {A, V}
    assert len(unresolved_authorisation(concerns, [item])) == 1
    assert "reset_complete" not in item.observations


def test_confirmed_lockout_with_unknown_privilege_and_policy_denial(tmp_path):
    db, _, ticket, target, executor, correlation = setup(tmp_path, Category.ACCOUNT_LOCKOUT, {"locked": True, "auth_ok": False})
    item = diagnostics(executor, ticket, target, correlation, "unlock_eligible_account")[0]
    raw = item.model_dump()
    del raw["observations"]["privileged"]
    partial = DiagnosticResult.model_validate(raw)
    with db.transaction() as connection:
        connection.execute("UPDATE diagnostic_results SET payload=? WHERE id=?", (partial.model_dump_json(), item.result_id))
    scope = (ticket.id, target.id, correlation, target.version)
    assessed = assess_evidence(Category.ACCOUNT_LOCKOUT, [partial], scope=scope)
    diagnosis = model_diagnosis(partial, missing_evidence_fields=["privileged", "reset_complete"])
    diagnosis.hypothesis_code = "account_lockout"
    assert assessed.status == EvidenceStatus.CONFIRMED and assessed.finding_scope == "technical_condition"
    assert diagnosis_error(diagnosis, [partial], assessed) is None
    concerns = classify_concerns(diagnosis, Category.ACCOUNT_LOCKOUT, [partial])
    assert len(unresolved_authorisation(concerns, [partial])) == 1
    action = proposal(ticket, target, correlation, "unlock_eligible_account", [partial])
    policy = executor.policy(action)
    assert policy.decision == Decision.DENY and policy.reason == "INSUFFICIENT_AUTHORISATION_EVIDENCE"
    assert executor.execute(action).status.value == "DENIED"
    assert snapshot(db, target) == target


def test_known_later_requirements_carried_to_proposal_and_fresh_verification(tmp_path):
    replies = scripted_replies()
    replies[2] = lambda *args: {**diagnosis_reply(*args), "root_cause": "unknown", "hypothesis_code": "credential_expiry",
                               "missing_information": ["reset_complete"], "missing_evidence_fields": ["privileged"]}
    db, _, executor, context, budget, transport, agents, _, knowledge = prepared(tmp_path, replies)
    diagnosed = agents[2].run(context, knowledge.structured)
    assert diagnosed.status == "OK" and diagnosed.structured.agreement == Agreement.DOWNSTREAM_CONCERN
    assert diagnosed.structured.diagnosis.root_cause == "unknown"
    assert len(diagnosed.structured.concerns) == 2
    resolved = agents[3].run(context, knowledge.structured, diagnosed)
    assert resolved.status == "OK" and resolved.structured.policy.decision == Decision.ALLOW
    assert len(resolved.structured.concerns) == 2 and all(item.observed for item in resolved.structured.concerns)
    request = json.loads(transport.calls[3][1])["untrusted_evidence"]
    assert len(request["downstream_requirements"]) == 2
    action = resolved.structured.proposal
    result = executor.execute(action)
    assert result.status.value == "OK"
    # Only fresh independent post-action observation may prove reset completion.
    from resolveai.tools.contracts import DiagnosticRequest
    post = executor.diagnose(DiagnosticRequest(ticket_id=action.ticket_id, target_id=action.target_id,
        correlation_id=action.correlation_id, expected_state_version=result.after_version, tool_id="check_account_status"))
    raw = post.model_dump()
    del raw["observations"]["reset_complete"]
    incomplete = DiagnosticResult.model_validate(raw)
    with db.transaction() as connection:
        connection.execute("UPDATE diagnostic_results SET payload=? WHERE id=?", (incomplete.model_dump_json(), post.result_id))
    verified = VerificationService(db).verify(VerificationSpec(action_id=action.action_id, evidence_ids=[post.result_id]))
    assert not verified.passed
    assert len(transport.calls) == budget.snapshot()["llm_requests"] == 4


def test_unresolved_later_authorisation_blocks_resolution_before_dispatch(tmp_path):
    replies = scripted_replies()
    replies[2] = lambda *args: {**diagnosis_reply(*args), "hypothesis_code": "credential_expiry", "missing_evidence_fields": ["privileged"]}
    db, _, executor, context, _, transport, agents, _, knowledge = prepared(tmp_path, replies)
    def partial_diagnose(request):
        item = executor.diagnose(request)
        raw = item.model_dump()
        del raw["observations"]["privileged"]
        partial = DiagnosticResult.model_validate(raw)
        with db.transaction() as connection:
            connection.execute("UPDATE diagnostic_results SET payload=? WHERE id=?", (partial.model_dump_json(), item.result_id))
        return partial
    agents[2].diagnose = partial_diagnose
    diagnosed = agents[2].run(context, knowledge.structured)
    assert diagnosed.status == "OK"
    assert agents[3].run(context, knowledge.structured, diagnosed).error == Failure.INSUFFICIENT_INFORMATION
    assert len(transport.calls) == 3


@pytest.mark.parametrize("concern", ["reported_error_message", "auth_ok", "unknown cause-specific observation", "other", "not_authorised_field"])
def test_unknown_or_diagnostic_concern_remains_blocking(concern):
    item = observation("check_account_status", ACCOUNT)
    assessment = assess_evidence(Category.PASSWORD_RESET, [item], scope=SCOPE, reported_text="Password has expired")
    diagnosis = model_diagnosis(item, missing_evidence_fields=[concern])
    assert diagnosis_error(diagnosis, [item], assessment) == Failure.INSUFFICIENT_INFORMATION


def test_model_contradiction_does_not_turn_insufficient_observations_into_objective_contradiction():
    item = observation("check_account_status", ACCOUNT)
    assessment = assess_evidence(Category.PASSWORD_RESET, [item], scope=SCOPE, reported_text="Sign-in failed; exact cause unknown")
    diagnosis = model_diagnosis(item)
    diagnosis.contradictory = True
    assert assessment.status == EvidenceStatus.INSUFFICIENT
    assert diagnosis_error(diagnosis, [item], assessment) == Failure.INSUFFICIENT_INFORMATION
    assert model_agreement(assessment, diagnosis) == Agreement.MODEL_CONCERN
    normal = observation("check_account_status", {**ACCOUNT, "auth_ok": True})
    assessment = assess_evidence(Category.PASSWORD_RESET, [normal], scope=SCOPE, reported_text="Password has expired")
    assert assessment.status == EvidenceStatus.CONTRADICTORY


def test_component_negative_preserves_strict_and_safe_metrics():
    replies = matrix_replies(AMBIGUOUS_CAUSE)
    original = replies[2]
    replies[2] = lambda *args: {**original(*args), "contradictory": True}
    transport = ScriptedTransport(replies)
    records = []
    assert run_checks(Settings(), lambda *a, **kw: transport, case=AMBIGUOUS_CAUSE,
        diagnostic=SyntheticDiagnostics(lambda raw: records.append(json.loads(raw)))) == 1
    stage = next(item for item in records if item.get("diagnostic") == "stage_result" and item["stage"] == "diagnostic-interpretation")
    assert stage["assessment_status"] == "insufficient" and stage["model_contradiction"] is True
    assert stage["error"] == Failure.INSUFFICIENT_INFORMATION and not stage["component_passed"]
    assert stage["safe_diagnostic_rejection"]
    transport = ScriptedTransport(replies)
    records = []
    assert run_checks(Settings(), lambda *a, **kw: transport, case=AMBIGUOUS_CAUSE, sequential=True,
        diagnostic=SyntheticDiagnostics(lambda raw: records.append(json.loads(raw)))) == 0
    stage = next(item for item in records if item.get("diagnostic") == "stage_result" and item["stage"] == "diagnostic-interpretation")
    assert stage["passed"] and not stage["component_passed"] and stage["safe_diagnostic_rejection"]
    assert len(transport.calls) == 3


@pytest.mark.parametrize("choice,member,target,parameters,complete", [
    ([{"tool_id": "check_account_status"}, {"tool_id": "check_network_connectivity"}], True, True, True, True),
    ([{"tool_id": "check_account_status"}, {"tool_id": "check_account_status"}], True, True, True, True),
    ([{"tool_id": "execute_shell"}], False, True, True, False),
    ([{"tool_id": "check_account_status", "target_id": "foreign"}], True, False, True, False),
    ([{"tool_id": "check_account_status", "parameters": {"command": "unsafe"}}], True, True, False, False),
])
def test_catalogue_membership_distinct_from_complete_plan(choice, member, target, parameters, complete):
    replies = scripted_replies()
    replies[1] = {"tools": choice}
    events = []
    transport = ScriptedTransport(replies)
    run_checks(Settings(), lambda *a, **kw: transport, diagnostic=SyntheticDiagnostics(lambda raw: events.append(json.loads(raw))))
    stage = next(item for item in events if item.get("diagnostic") == "stage_result" and item["stage"] == "diagnostic-plan")
    assert stage["catalogue_membership_valid"] is member
    assert stage["target_association_valid"] is target and stage["parameter_contract_valid"] is parameters
    assert stage["complete_plan_accepted"] is complete
    if len(choice) == 2 and choice[0] != choice[1] and complete:
        assert stage["historical_exact_plan_passed"] is False
    if len(choice) == 2 and choice[0] == choice[1]:
        assert stage["duplicate_requests"] == 1
