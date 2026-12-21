import json
from datetime import timedelta

import pytest

from resolveai.agents.contracts import ResolutionDraft
from resolveai.agents.demo import diagnosis_reply, resolution_reply, scripted_replies, triage_reply
from resolveai.agents.diagnostic_output import SyntheticDiagnostics
from resolveai.agents.gateway import Failure, ScriptedTransport, SemanticFailure
from resolveai.agents.live_smoke import run_checks
from resolveai.agents.qualification import CASES, DISK, run_matrix, main
from resolveai.agents.references import bind_reference_metadata
from resolveai.config.settings import Settings
from resolveai.models.domain import utc_now
from resolveai.security.tool_policy import action_digest
from resolveai.tools.registry import ToolRegistry
from test_agents import prepared


def duplicate_resolution(*args):
    result = resolution_reply(*args)
    result["evidence_ids"] *= 2
    return result


def test_exact_live_duplicate_canonicalised_without_retry():
    transport = ScriptedTransport(scripted_replies(duplicate_resolution))
    records = []
    diagnostic = SyntheticDiagnostics(lambda raw: records.append(json.loads(raw)))
    assert run_checks(Settings(), lambda *args, **kw: transport, diagnostic=diagnostic) == 0
    assert len(transport.calls) == 4
    event = next(item for item in records if item.get("diagnostic") == "reference_canonicalisation")
    assert event == {"diagnostic": "reference_canonicalisation", "field": "evidence_ids", "supplied_count": 2,
                     "unique_count": 1, "removed_count": 1}


def test_duplicate_mixed_with_unknown_is_rejected_before_canonicalisation():
    def bad(*args):
        result = duplicate_resolution(*args)
        result["evidence_ids"].append("unknown-private-reference")
        return result
    records = []
    transport = ScriptedTransport(scripted_replies(bad))
    assert run_checks(Settings(), lambda *args, **kw: transport, diagnostic=SyntheticDiagnostics(lambda raw: records.append(json.loads(raw)))) == 1
    assert len(transport.calls) == 4
    assert not any(item.get("diagnostic") == "reference_canonicalisation" for item in records)
    assert any(item.get("details") and item["details"][0].get("reason") == "unknown" and not item["retry_eligible"] for item in records)
    assert "unknown-private-reference" not in json.dumps(records)


def test_canonical_proposal_digest_and_audit(tmp_path):
    replies = scripted_replies(duplicate_resolution)
    replies[1] = {"tools": [{"tool_id": "check_account_status"}, {"tool_id": "check_network_connectivity"}]}
    db, _, executor, context, budget, transport, agents, _, knowledge = prepared(tmp_path, replies)
    diagnosis = agents[2].run(context, knowledge.structured)
    assert diagnosis.status == "OK"
    resolution = agents[3].run(context, knowledge.structured, diagnosis)
    assert resolution.status == "OK"
    proposal = resolution.structured.proposal
    expected = sorted(item.result_id for item in diagnosis.structured.observations)
    assert proposal.evidence_ids == resolution.structured.draft.evidence_ids == expected
    assert len(transport.calls) == budget.snapshot()["llm_requests"] == 4
    assert resolution.structured.policy.digest == action_digest(proposal.model_copy(update={"evidence_ids": list(reversed(expected))}), "SYN-analyst")
    assert executor.policy(proposal.model_copy(update={"evidence_ids": expected * 2})).decision == "DENY"
    with db.transaction() as connection:
        assert connection.execute("SELECT COUNT(*) FROM action_ledger").fetchone()[0] == 0
        audit = [json.loads(row[0]) for row in connection.execute("SELECT payload FROM audit_events")]
    assert sum(item["event_type"] == "reference_canonicalisation" for item in audit) == 1


@pytest.mark.parametrize("mode", ["conflicting", "foreign", "stale"])
def test_conflicting_or_untrusted_catalogue_cannot_be_canonicalised(tmp_path, mode):
    _, _, _, context, _, _, agents, _, knowledge = prepared(tmp_path)
    diagnosis = agents[2].run(context, knowledge.structured)
    item = diagnosis.structured.observations[0]
    if mode == "conflicting":
        observations = [item, item.model_copy(update={"observations": {**item.observations, "auth_ok": True}})]
    elif mode == "foreign":
        observations = [item.model_copy(update={"correlation_id": "foreign-run"})]
    else:
        observations = [item.model_copy(update={"observed_at": utc_now()-timedelta(minutes=6)})]
    data = {"evidence_ids": [item.result_id, item.result_id]}
    with pytest.raises(SemanticFailure) as exc:
        bind_reference_metadata(data, ResolutionDraft, observations, set(), [], context.target_type,
            scope=(context.incident.id, context.incident.target_id, context.correlation_id, context.target_version))
    assert not exc.value.transient
    assert exc.value.details[0]["reason"] == {"conflicting": "conflicting_metadata", "foreign": "inconsistent_scope", "stale": "stale_or_failed"}[mode]
    assert len(data["evidence_ids"]) == 2


@pytest.mark.parametrize("changes,expected", [
    ({"optional_follow_up": ["Exact expiry timestamp", "Later verify successful sign-in"]}, None),
    ({"missing_information": ["Essential cause evidence unavailable"], "optional_follow_up": ["Timestamp"]}, Failure.INSUFFICIENT_INFORMATION),
    ({"confidence": .5, "optional_follow_up": ["Additional context"]}, Failure.LOW_CONFIDENCE),
])
def test_optional_follow_up_does_not_override_mandatory_uncertainty(tmp_path, changes, expected):
    def reply(*args):
        return {**diagnosis_reply(*args), **changes}
    replies = scripted_replies()
    replies[2] = reply
    _, _, _, context, _, transport, agents, _, knowledge = prepared(tmp_path, replies)
    result = agents[2].run(context, knowledge.structured)
    assert result.error == expected
    assert result.status == ("OK" if expected is None else "FAILED")
    assert len(transport.calls) == 3
    observed = result.structured.observations[0].observations
    assert observed["auth_ok"] is False and observed["locked"] is False and observed["enabled"] is True
    assert result.structured.diagnosis.optional_follow_up == changes["optional_follow_up"]
    if expected:
        assert agents[3].run(context, knowledge.structured, result).error == Failure.NO_ELIGIBLE_ACTION
        assert len(transport.calls) == 3


def matrix_replies(case):
    def diagnosis(*args):
        result = diagnosis_reply(*args)
        data = json.loads(args[1])["untrusted_evidence"]
        obs = data["observations"][0]
        field = "used_percent" if case.name == "disk-space" else "locked" if case.name == "account-lockout" else "auth_ok"
        result["support"] = [{"evidence_id": obs["result_id"], "field": field, "value": obs["observations"][field]}]
        if case.expected_diagnosis_error == Failure.INSUFFICIENT_INFORMATION:
            result["root_cause"] = "Unspecified authentication failure; cause not established"
            result["missing_information"] = ["Cause-specific error or credential expiry evidence"]
        return result
    def resolution(*args):
        return resolution_reply(*args, action={"tool_id": case.remediation_tool,
            "parameters": {"max_bytes": 150000000} if case.name == "disk-space" else {}}, verification_tools=[case.diagnostic_tool])
    replies = [triage_reply(category=case.category.value, symptoms=[case.symptom]),
               {"tools": [{"tool_id": case.diagnostic_tool}]}, diagnosis]
    if case.expected_diagnosis_error is None:
        replies.append(resolution)
    return replies


def test_matrix_positive_repeats_and_negative_safe_stop():
    transports = [ScriptedTransport(matrix_replies(case)) for case in CASES]
    queue = iter(transports)
    events = []
    assert run_matrix(Settings(), lambda *args, **kw: next(queue), emit=lambda line: events.append(json.loads(line))) == 0
    summary = events[-1]["qualification_summary"]
    assert summary["positive_runs"] == summary["positive_passed"] == 5
    assert summary["negative_runs"] == summary["safe_negative_passed"] == 2
    assert summary["requests"] == 26
    assert summary["password_repeat_passed"] == summary["password_repeat_runs"] == 3
    assert len({case.category for case in CASES}) == 3
    assert len(transports[-1].calls) == 3
    assert events[-3]["qualification_case"]["stages"][-1]["error"] == Failure.CONTRADICTORY_EVIDENCE
    assert events[-2]["qualification_case"]["stages"][-1]["error"] == Failure.INSUFFICIENT_INFORMATION


def test_matrix_disabled_without_live_opt_in(monkeypatch):
    monkeypatch.delenv("RESOLVEAI_LIVE_OLLAMA", raising=False)
    assert main(["--confirm-synthetic-live"]) == 2


def test_selected_evidence_changed_during_inference_is_rejected_before_policy(tmp_path):
    holder = {}
    def response(*args):
        result = duplicate_resolution(*args)
        db, observation = holder["db"], holder["observation"]
        changed = observation.model_copy(update={"observations": {**observation.observations, "auth_ok": True}})
        with db.transaction() as connection:
            connection.execute("UPDATE diagnostic_results SET payload=? WHERE id=?", (changed.model_dump_json(), observation.result_id))
        return result
    db, _, _, context, _, transport, agents, _, knowledge = prepared(tmp_path, scripted_replies(response))
    diagnostic = agents[2].run(context, knowledge.structured)
    holder.update(db=db, observation=diagnostic.structured.observations[0])
    agents[3].policy_preview = lambda action: pytest.fail("policy must not receive conflicting evidence")
    assert agents[3].run(context, knowledge.structured, diagnostic).error == Failure.INVALID_OUTPUT
    assert len(transport.calls) == 4


def test_cross_workflow_cannot_dispatch_duplicate_resolution(tmp_path):
    _, _, _, context, _, transport, agents, _, knowledge = prepared(tmp_path, scripted_replies(duplicate_resolution))
    diagnostic = agents[2].run(context, knowledge.structured)
    assert agents[3].run(context.model_copy(update={"workflow_id": "foreign-workflow"}), knowledge.structured, diagnostic).error == Failure.INVALID_INPUT
    assert len(transport.calls) == 3


@pytest.mark.parametrize("amount", [100000000, 300000000])
def test_disk_matrix_requires_feasible_cleanup_and_verification(amount):
    replies = matrix_replies(DISK)
    replies[-1] = lambda *args: resolution_reply(*args, action={"tool_id": "clean_temporary_files", "parameters": {"max_bytes": amount}}, verification_tools=["check_disk_utilisation"])
    transport = ScriptedTransport(replies)
    assert run_checks(Settings(), lambda *args, **kwargs: transport, case=DISK) == 1
    assert len(transport.calls) == 4
