import json

import pytest

from resolveai.agents.contracts import Diagnosis
from resolveai.agents.demo import diagnosis_reply, scripted_replies
from resolveai.agents.diagnostic_output import SyntheticDiagnostics
from resolveai.agents.evidence_assessment import EvidenceStatus, Agreement, assess_evidence, model_agreement
from resolveai.agents.evidence_requirements import classify_concerns
from resolveai.agents.gateway import Failure, ScriptedTransport
from resolveai.agents.individual import abnormal_field, diagnosis_error
from resolveai.agents.live_smoke import run_checks
from resolveai.agents.qualification import LOCKOUT, AMBIGUOUS_CAUSE, DISK
from resolveai.config.settings import Settings
from resolveai.models.domain import Category
from test_agents import prepared
from test_hybrid_assessment import ACCOUNT, SCOPE, observation
from test_targeted_semantics import matrix_replies


def live_pattern(item, *, field="locked", **changes):
    data = {"root_cause": "credential_expiry", "hypothesis_code": "credential_expiry", "confidence": .9,
        "evidence_ids": [item.result_id], "support": [{"evidence_id": item.result_id, "field": field, "value": item.observations[field]}],
        "alternatives": [], "missing_information": [], "missing_evidence_fields": [
            "check_network_connectivity.latency_ms", "check_network_connectivity.reachable"],
        "contradictory": False, "rationale": "Synthetic reported-pattern diagnosis"}
    return Diagnosis(**{**data, **changes})


@pytest.mark.parametrize("field", ["locked", "enabled"])
def test_reported_pattern_normal_required_citation_with_probable_technical_finding(field):
    item = observation("check_account_status", ACCOUNT)
    assessment = assess_evidence(Category.PASSWORD_RESET, [item], scope=SCOPE, reported_text="Password has expired")
    diagnosis = live_pattern(item, field=field)
    assert assessment.status == EvidenceStatus.PROBABLE and assessment.root_cause_confirmed is False
    assert model_agreement(assessment, diagnosis) == Agreement.DOWNSTREAM_CONCERN
    assert not any(concern.blocking for concern in classify_concerns(diagnosis, assessment.category, [item]))
    assert not abnormal_field(field, item.observations[field], item.observations)
    assert diagnosis_error(diagnosis, [item], assessment) is None


@pytest.mark.parametrize("field", ["privileged", "identity_verified", "reset_complete"])
def test_irrelevant_normal_citation_does_not_establish_support(field):
    item = observation("check_account_status", ACCOUNT)
    assessment = assess_evidence(Category.PASSWORD_RESET, [item], scope=SCOPE, reported_text="Password has expired")
    assert diagnosis_error(live_pattern(item, field=field), [item], assessment) == Failure.INSUFFICIENT_INFORMATION


@pytest.mark.parametrize("changes,expected", [
    ({"contradictory": True}, Failure.CONTRADICTORY_EVIDENCE),
    ({"hypothesis_code": "account_lockout"}, Failure.CONTRADICTORY_EVIDENCE),
    ({"missing_information": ["unmapped concern"]}, Failure.INSUFFICIENT_INFORMATION),
    ({"confidence": .5}, Failure.LOW_CONFIDENCE),
    ({"hypothesis_code": None}, Failure.INSUFFICIENT_INFORMATION),
])
def test_corroborative_support_preserves_independent_safeguards(changes, expected):
    item = observation("check_account_status", ACCOUNT)
    assessment = assess_evidence(Category.PASSWORD_RESET, [item], scope=SCOPE, reported_text="Password has expired")
    assert diagnosis_error(live_pattern(item, **changes), [item], assessment) == expected


def test_normal_context_does_not_override_objective_contradiction_or_insufficiency():
    normal = observation("check_account_status", {**ACCOUNT, "auth_ok": True})
    contradictory = assess_evidence(Category.PASSWORD_RESET, [normal], scope=SCOPE, reported_text="Password has expired")
    assert diagnosis_error(live_pattern(normal), [normal], contradictory) == Failure.CONTRADICTORY_EVIDENCE
    item = observation("check_account_status", ACCOUNT)
    insufficient = assess_evidence(Category.PASSWORD_RESET, [item], scope=SCOPE, reported_text="Sign-in failed.")
    assert diagnosis_error(live_pattern(item), [item], insufficient) == Failure.INSUFFICIENT_INFORMATION
    supported = assess_evidence(Category.PASSWORD_RESET, [item], scope=SCOPE, reported_text="Password has expired")
    wrong = live_pattern(item)
    wrong.support[0].value = True
    assert diagnosis_error(wrong, [item], supported) == Failure.INVALID_OUTPUT


def reported_diagnosis(*args):
    data = diagnosis_reply(*args)
    data.update(root_cause="credential_expiry", hypothesis_code="credential_expiry", missing_evidence_fields=[
        "check_network_connectivity.latency_ms", "check_network_connectivity.reachable"])
    data["support"][0].update(field="locked", value=False)
    return data


def test_production_and_component_share_corroborative_support(tmp_path):
    replies = scripted_replies()
    replies[2] = reported_diagnosis
    db, _, _, context, budget, transport, agents, _, knowledge = prepared(tmp_path, replies)
    diagnosed = agents[2].run(context, knowledge.structured)
    assert diagnosed.status == "OK"
    assert diagnosed.structured.assessment.status == EvidenceStatus.PROBABLE
    assert diagnosed.structured.assessment.root_cause_confirmed is False
    assert diagnosed.structured.diagnosis.support[0].field == "locked"
    assert agents[3].run(context, knowledge.structured, diagnosed).status == "OK"
    assert len(transport.calls) == budget.snapshot()["llm_requests"] == 4
    with db.transaction() as connection:
        assert connection.execute("SELECT COUNT(*) FROM action_ledger").fetchone()[0] == 0

    events = []
    smoke_transport = ScriptedTransport(replies)
    assert run_checks(Settings(), lambda *a, **kw: smoke_transport, diagnostic=SyntheticDiagnostics(lambda raw: events.append(json.loads(raw)))) == 0
    event = next(item for item in events if item.get("diagnostic") == "evidence_assessment")
    assert event["support"]["abnormal_citation_count"] == 0
    assert event["support"]["corroborative_expiry_support"] is True
    assert event["support"]["cited_fields"] == ["check_account_status.locked"]


@pytest.mark.parametrize("case", [LOCKOUT, AMBIGUOUS_CAUSE])
@pytest.mark.parametrize("sequential", [False, True])
def test_relevant_additional_network_diagnostic_passes_both_modes(case, sequential):
    replies = matrix_replies(case)
    replies[1] = {"tools": [{"tool_id": "check_account_status"}, {"tool_id": "check_network_connectivity"}]}
    events = []
    transport = ScriptedTransport(replies)
    assert run_checks(Settings(), lambda *a, **kw: transport, case=case, sequential=sequential,
        diagnostic=SyntheticDiagnostics(lambda raw: events.append(json.loads(raw)))) == 0
    plan = next(item for item in events if item.get("stage") == "diagnostic-plan" and item.get("diagnostic") == "stage_result")
    assert plan["complete_plan_accepted"] and plan["plan_contract_valid"] and plan["catalogue_membership_valid"]
    assert plan["historical_exact_plan_passed"] is False
    # Component interpretation stays isolated; sequential interpretation uses both selected fixture observations.
    payload = json.loads(transport.calls[2][1])["untrusted_evidence"]
    assert len(payload["observations"]) == (2 if sequential else 1)


@pytest.mark.parametrize("case,tools", [
    (LOCKOUT, [{"tool_id": "check_network_connectivity"}]),
    (LOCKOUT, [{"tool_id": "check_account_status"}, {"tool_id": "execute_shell"}]),
    (LOCKOUT, [{"tool_id": "check_account_status"}, {"tool_id": "check_network_connectivity", "target_id": "foreign"}]),
    (DISK, [{"tool_id": "check_disk_utilisation"}, {"tool_id": "check_network_connectivity"}]),
])
def test_missing_prohibited_cross_target_or_irrelevant_plan_remains_rejected(case, tools):
    replies = matrix_replies(case)
    replies[1] = {"tools": tools}
    transport = ScriptedTransport(replies)
    events = []
    assert run_checks(Settings(), lambda *a, **kw: transport, case=case, sequential=True,
        diagnostic=SyntheticDiagnostics(lambda raw: events.append(json.loads(raw)))) == 1
    assert len(transport.calls) == 2
    plan = next(item for item in events if item.get("stage") == "diagnostic-plan" and item.get("diagnostic") == "stage_result")
    assert plan["complete_plan_accepted"] is False
