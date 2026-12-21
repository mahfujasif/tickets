import json
from datetime import timedelta

import pytest

from resolveai.agents.evidence_assessment import (assess_evidence, EvidenceStatus, Hypothesis, Agreement, model_agreement)
from resolveai.agents.cleanup import cleanup_amount, cleanup_fits
from resolveai.agents.demo import diagnosis_reply, resolution_reply, scripted_replies, triage_reply
from resolveai.agents.gateway import Failure, ScriptedTransport
from resolveai.agents.live_smoke import run_checks
from resolveai.agents.qualification import CASES, DISK, run_matrix
from resolveai.agents.diagnostic_output import SyntheticDiagnostics
from resolveai.config.settings import Settings
from resolveai.models.domain import Category, utc_now
from resolveai.tools.contracts import DiagnosticResult, ToolStatus
from test_agents import prepared
from test_targeted_semantics import matrix_replies


SCOPE = ("SYN-ticket", "SYN-target", "SYN-run", 0)
ACCOUNT = {"locked": False, "enabled": True, "privileged": False, "identity_verified": True,
           "reset_complete": False, "auth_ok": False}
CASES_ALL = [
    (Category.PASSWORD_RESET, "check_account_status", ACCOUNT, "Password has expired.", Hypothesis.CREDENTIAL_EXPIRY, EvidenceStatus.PROBABLE),
    (Category.ACCOUNT_LOCKOUT, "check_account_status", {**ACCOUNT, "locked": True}, "", Hypothesis.ACCOUNT_LOCKOUT, EvidenceStatus.CONFIRMED),
    (Category.VPN, "check_vpn_status", {"connected": False, "failure_reason": "tunnel_down"}, "", Hypothesis.VPN_DISCONNECTED, EvidenceStatus.CONFIRMED),
    (Category.DATABASE, "inspect_connection_pool", {"active": 10, "capacity": 10, "healthy": False}, "", Hypothesis.POOL_SATURATION, EvidenceStatus.CONFIRMED),
    (Category.APPLICATION, "check_application_health", {"running": False, "healthy": False, "critical": False}, "", Hypothesis.APPLICATION_UNAVAILABLE, EvidenceStatus.CONFIRMED),
    (Category.DISK, "check_disk_utilisation", {"used_percent": 95.0, "eligible_temp_bytes": 200000000, "capacity_bytes": 1000000000}, "", Hypothesis.DISK_EXHAUSTION, EvidenceStatus.CONFIRMED),
    (Category.EMAIL, "check_email_service_status", {"available": False, "send_receive_ok": False}, "", Hypothesis.EMAIL_UNAVAILABLE, EvidenceStatus.CONFIRMED),
    (Category.CPU, "check_cpu_utilisation", {"cpu_percent": 80.0, "simulated_cause": None}, "", Hypothesis.CPU_SATURATION, EvidenceStatus.CONFIRMED),
]


def observation(tool, values, **changes):
    return DiagnosticResult(ticket_id=SCOPE[0], target_id=SCOPE[1], correlation_id=SCOPE[2],
        target_version=SCOPE[3], tool_id=tool, invocation_id="SYN-invocation", status=ToolStatus.OK,
        started_at=utc_now(), duration_ms=0, observations=values, **changes)


@pytest.mark.parametrize("category,tool,values,reported,hypothesis,status", CASES_ALL)
def test_all_eight_category_rules(category, tool, values, reported, hypothesis, status):
    item = observation(tool, values)
    result = assess_evidence(category, [item], scope=SCOPE, reported_text=reported)
    assert result.status == status and result.supported_hypotheses == [hypothesis]
    assert result.observed_evidence_ids == [item.result_id]
    assert result.rule_version == "diagnostic-evidence-v1" and not result.missing_mandatory_fields
    empty = assess_evidence(category, [], scope=SCOPE, reported_text=reported)
    assert empty.status == EvidenceStatus.INSUFFICIENT and empty.missing_mandatory_fields


@pytest.mark.parametrize("reported", ["Sign-in failed.", "No expired password message.", "Password expiry status unknown."])
def test_generic_auth_failure_does_not_prove_expiry(reported):
    result = assess_evidence(Category.PASSWORD_RESET, [observation("check_account_status", ACCOUNT)], scope=SCOPE, reported_text=reported)
    assert result.status == EvidenceStatus.INSUFFICIENT
    assert result.missing_mandatory_fields == ["reported_error_message"]


@pytest.mark.parametrize("change", [{"observed_at": utc_now()-timedelta(minutes=6)}, {"correlation_id": "foreign"}, {"target_version": 1},
    {"observations": {**ACCOUNT, "auth_ok": "false"}}])
def test_invalid_or_stale_evidence(change):
    item = observation("check_account_status", ACCOUNT).model_copy(update=change)
    assert assess_evidence(Category.PASSWORD_RESET, [item], scope=SCOPE, reported_text="Password has expired").status == EvidenceStatus.INVALID


def test_contradictory_and_unsupported():
    item = observation("check_account_status", {**ACCOUNT, "auth_ok": True})
    assert assess_evidence(Category.PASSWORD_RESET, [item], scope=SCOPE, reported_text="Password has expired").status == EvidenceStatus.CONTRADICTORY
    assert assess_evidence(Category.UNKNOWN, [], scope=SCOPE).status == EvidenceStatus.UNSUPPORTED
    first = observation("check_account_status", ACCOUNT)
    assert assess_evidence(Category.PASSWORD_RESET, [first, item], scope=SCOPE, reported_text="Password has expired").status == EvidenceStatus.CONTRADICTORY


@pytest.mark.parametrize("changes,error,agreement", [
    ({"hypothesis_code": "credential_expiry"}, None, Agreement.AGREES),
    ({"hypothesis_code": "account_lockout"}, Failure.CONTRADICTORY_EVIDENCE, Agreement.DISAGREES),
    ({"hypothesis_code": "unknown"}, Failure.UNSUPPORTED, Agreement.DISAGREES),
    ({"hypothesis_code": "credential_expiry", "missing_information": ["cause-specific observation needed"]}, Failure.INSUFFICIENT_INFORMATION, Agreement.MODEL_CONCERN),
    ({"hypothesis_code": "credential_expiry", "missing_evidence_fields": ["reported_error_message"]}, Failure.INSUFFICIENT_INFORMATION, Agreement.MODEL_CONCERN),
    ({"hypothesis_code": "credential_expiry", "confidence": .5}, Failure.LOW_CONFIDENCE, Agreement.AGREES),
])
def test_hybrid_preserves_model_concern_and_disagreement(tmp_path, changes, error, agreement):
    replies = scripted_replies()
    replies[2] = lambda *args: {**diagnosis_reply(*args), **changes}
    _, _, _, context, _, transport, agents, _, knowledge = prepared(tmp_path, replies)
    result = agents[2].run(context, knowledge.structured)
    assert result.error == error and result.structured.agreement == agreement
    assert result.structured.assessment.status == EvidenceStatus.PROBABLE
    assert result.structured.diagnosis.confidence == changes.get("confidence", .9)
    if error:
        assert agents[3].run(context, knowledge.structured, result).error == Failure.NO_ELIGIBLE_ACTION
        assert len(transport.calls) == 3


def test_unachievable_and_bounded_cleanup():
    item = observation("check_disk_utilisation", CASES_ALL[5][2])
    amount = cleanup_amount([item], [item.result_id])
    assert amount == 100000001 and cleanup_fits([item], [item.result_id], amount)
    assert not cleanup_fits([item], [item.result_id], 100000000)
    assert not cleanup_fits([item], [item.result_id], 200000001)
    capped = observation("check_disk_utilisation", {"used_percent": 99.0, "eligible_temp_bytes": 9000000000, "capacity_bytes": 10000000000})
    assert cleanup_amount([capped], [capped.result_id]) is None


def test_omitted_amount_bound_in_smoke():
    replies = matrix_replies(DISK)
    replies[-1] = lambda *args: resolution_reply(*args, action={"tool_id": "clean_temporary_files", "parameters": {}}, verification_tools=["check_disk_utilisation"])
    transport = ScriptedTransport(replies)
    assert run_checks(Settings(), lambda *a, **kw: transport, case=DISK) == 0


def test_sequential_stops_after_failed_diagnosis():
    replies = scripted_replies()
    replies[2] = lambda *args: {**diagnosis_reply(*args), "missing_information": ["essential context"]}
    transport = ScriptedTransport(replies)
    events = []
    assert run_checks(Settings(), lambda *a, **kw: transport, sequential=True,
        diagnostic=SyntheticDiagnostics(lambda raw: events.append(json.loads(raw)))) == 1
    assert len(transport.calls) == 3
    assert any(event.get("stage") == "resolution-proposal" and event.get("skipped") for event in events)


def test_sequential_qualifies_legitimate_negative_early_uncertainty():
    negative = CASES[-1]
    transport = ScriptedTransport([triage_reply(confidence=.3, missing_information=["error message"])])
    events = []
    assert run_checks(Settings(), lambda *a, **kw: transport, sequential=True, case=negative,
        diagnostic=SyntheticDiagnostics(lambda raw: events.append(json.loads(raw)))) == 0
    assert len(transport.calls) == 1
    assert sum(bool(event.get("skipped")) for event in events) == 3
    assert next(event for event in events if event.get("stage") == "triage" and event.get("diagnostic") == "stage_result")["component_passed"] is False


def test_sequential_selects_additional_authorised_tool_without_replacement():
    replies = scripted_replies()
    replies[1] = {"tools": [{"tool_id": "check_account_status"}, {"tool_id": "check_network_connectivity"}]}
    transport = ScriptedTransport(replies)
    assert run_checks(Settings(), lambda *a, **kw: transport, sequential=True) == 0
    payload = json.loads(transport.calls[2][1])["untrusted_evidence"]
    assert {item["tool_id"] for item in payload["observations"]} == {"check_account_status", "check_network_connectivity"}


def test_sequential_wrong_tool_does_not_fabricate_required_evidence():
    replies = scripted_replies()
    replies[1] = {"tools": [{"tool_id": "check_network_connectivity"}]}
    transport = ScriptedTransport(replies)
    assert run_checks(Settings(), lambda *a, **kw: transport, sequential=True) == 1
    assert len(transport.calls) == 2


@pytest.mark.parametrize("mode", ["component", "sequential"])
def test_new_matrix_metrics_and_exact_agreement(mode):
    transports = []
    for case in CASES:
        replies = matrix_replies(case)
        original = replies[2]
        code = {Category.PASSWORD_RESET: Hypothesis.CREDENTIAL_EXPIRY, Category.ACCOUNT_LOCKOUT: Hypothesis.ACCOUNT_LOCKOUT,
                Category.DISK: Hypothesis.DISK_EXHAUSTION}[case.category]
        replies[2] = lambda *args, origin=original, code=code: {**origin(*args), "hypothesis_code": code}
        transports.append(ScriptedTransport(replies))
    queue = iter(transports)
    results = []
    assert run_matrix(Settings(), lambda *a, **kw: next(queue), mode=mode, emit=lambda raw: results.append(json.loads(raw))) == 0
    summary = results[-1]["qualification_summary"]
    assert summary["positive_diagnostic_accepted"] == 5
    assert summary["negative_diagnostic_rejected"] == 2
    assert summary["valid_tool_selections"] == 7
    assert summary["model_evidence_agreement"]["agrees"] == 5
    assert summary["requests"] == 26
    assert summary["mode"] == mode
    if mode == "sequential":
        assert summary["safe_terminal_cases"] == 2 and summary["skipped_stages"] == 2


def test_missing_mandatory_observation_field_is_identified():
    item = observation("check_account_status", ACCOUNT).model_copy(update={"observations": {k: v for k, v in ACCOUNT.items() if k != "auth_ok"}})
    result = assess_evidence(Category.PASSWORD_RESET, [item], scope=SCOPE, reported_text="Password has expired")
    assert result.status == EvidenceStatus.INVALID
    assert "check_account_status.auth_ok" in result.missing_mandatory_fields


def test_unachievable_cleanup_is_rejected_in_proposal_binding():
    from dataclasses import replace
    from test_targeted_semantics import matrix_replies
    impossible = replace(DISK, observations={"used_percent": 99.0, "eligible_temp_bytes": 9000000000, "capacity_bytes": 10000000000})
    replies = matrix_replies(impossible)
    replies[-1] = lambda *args: resolution_reply(*args, action={"tool_id": "clean_temporary_files", "parameters": {}}, verification_tools=["check_disk_utilisation"])
    transport = ScriptedTransport(replies)
    assert run_checks(Settings(), lambda *a, **kw: transport, case=impossible) == 1
    assert len(transport.calls) == 4


def test_sequential_negative_accepts_safe_low_confidence_but_records_component_mismatch():
    negative = CASES[-1]
    replies = matrix_replies(negative)
    original = replies[2]
    replies[2] = lambda *args: {**original(*args), "missing_information": [], "confidence": .3}
    transport = ScriptedTransport(replies)
    events = []
    assert run_checks(Settings(), lambda *a, **kw: transport, sequential=True, case=negative,
        diagnostic=SyntheticDiagnostics(lambda raw: events.append(json.loads(raw)))) == 0
    stage = next(event for event in events if event.get("diagnostic") == "stage_result" and event.get("stage") == "diagnostic-interpretation")
    assert stage["passed"] and not stage["component_passed"] and stage["error"] == Failure.LOW_CONFIDENCE
    assert len(transport.calls) == 3
