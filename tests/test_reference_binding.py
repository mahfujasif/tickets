import json
from datetime import timedelta

import pytest

from resolveai.agents.capabilities import diagnostic_reader, EvidenceReferenceDenied
from resolveai.agents.demo import build_case, diagnosis_reply, resolution_reply, scripted_replies, triage_reply
from resolveai.agents.diagnostic_output import SyntheticDiagnostics
from resolveai.agents.gateway import Failure, ScriptedTransport
from resolveai.agents.live_smoke import run_checks
from resolveai.config.settings import Settings
from resolveai.models.domain import utc_now
from test_agents import prepared


def selected_diagnosis(*args):
    result = diagnosis_reply(*args)
    del result["evidence_ids"]
    del result["support"][0]["value"]
    return result


def selected_resolution(*args):
    result = resolution_reply(*args)
    del result["article_references"][0]["version"]
    del result["verification_tools"]
    return result


def test_selected_metadata_bound_in_production(tmp_path):
    replies = scripted_replies(selected_resolution)
    replies[2] = selected_diagnosis
    db, _, _, context, budget, transport, agents, _, knowledge = prepared(tmp_path, replies)
    diagnosis = agents[2].run(context, knowledge.structured)
    assert diagnosis.status == "OK"
    item = diagnosis.structured.observations[0]
    assert diagnosis.structured.diagnosis.evidence_ids == [item.result_id]
    assert diagnosis.structured.diagnosis.support[0].value is False
    resolution = agents[3].run(context, knowledge.structured, diagnosis)
    assert resolution.status == "OK"
    assert resolution.structured.draft.article_references[0].version == knowledge.structured.articles[0].version
    assert resolution.structured.draft.verification_tools == ["check_account_status"]
    assert resolution.structured.proposal.evidence_ids == [item.result_id]
    assert len(transport.calls) == budget.snapshot()["llm_requests"] == 4
    diagnosis_schema = transport.calls[2][2]
    assert diagnosis_schema["properties"]["evidence_ids"]["items"]["enum"] == [item.result_id]
    assert "value" not in diagnosis_schema["$defs"]["ObservationCitation"]["required"]
    assert "auth_ok" in diagnosis_schema["$defs"]["ObservationCitation"]["properties"]["field"]["enum"]
    resolution_schema = transport.calls[3][2]
    assert "version" not in resolution_schema["$defs"]["Citation"]["required"]
    assert "verification_tools" not in resolution_schema["required"]
    with db.transaction() as connection:
        assert connection.execute("SELECT COUNT(*) FROM action_ledger").fetchone()[0] == 0


def test_smoke_selected_metadata_and_success_report():
    replies = scripted_replies(selected_resolution)
    replies[2] = selected_diagnosis
    transport = ScriptedTransport(replies)
    records = []
    diagnostic = SyntheticDiagnostics(lambda raw: records.append(json.loads(raw)))
    assert run_checks(Settings(), lambda *args, **kw: transport, diagnostic=diagnostic) == 0
    assert len(transport.calls) == 4
    assert all(item["retry_decision"] == "success" for item in records if item.get("diagnostic") == "semantic")


@pytest.mark.parametrize("selection,error", [
    ("valid", None), ("unknown", Failure.INVALID_OUTPUT),
    ("conflicting_field", Failure.INVALID_OUTPUT), ("unsupported", Failure.INSUFFICIENT_INFORMATION),
])
def test_observation_id_selection_is_bound_without_accepting_fabricated_support(tmp_path, selection, error):
    def reply(instructions, evidence, schema, timeout):
        data = json.loads(evidence)["untrusted_evidence"]
        catalogue = data["citation_catalogue"]
        spec = schema["$defs"]["ObservationCitation"]
        assert spec["required"] == ["observation_id"]
        assert set(spec["properties"]["observation_id"]["enum"]) == set(catalogue)
        key = next(key for key, row in catalogue.items()
                   if row["field"] == ("identity_verified" if selection == "unsupported" else "auth_ok"))
        support = {"observation_id": key if selection != "unknown" else "fabricated:auth_ok"}
        if selection == "conflicting_field":
            support["field"] = "identity_verified"
        result = selected_diagnosis(instructions, evidence, schema, timeout)
        return {**result, "support": [support]}

    replies = scripted_replies()
    replies[2] = reply
    _, _, _, context, _, _, agents, _, knowledge = prepared(tmp_path, replies)
    result = agents[2].run(context, knowledge.structured)
    assert result.error == error
    if error is None:
        diagnosis = result.structured.diagnosis
        observation = result.structured.observations[0]
        assert diagnosis.evidence_ids == [observation.result_id]
        assert diagnosis.support[0].model_dump() == {
            "evidence_id": observation.result_id, "field": "auth_ok", "value": False}


@pytest.mark.parametrize("change,field,reason", [
    ({"evidence_ids": ["foreign-private-reference"]}, "evidence_ids", "unknown"),
    ({"article_references": [{"article_id": "KB-demo", "version": 999}]}, "article_references.version", "inconsistent"),
    ({"article_references": [{"article_id": "KB-demo", "version": "1"}]}, "article_references.version", "invalid_type"),
    ({"article_references": [{"article_id": "foreign-private-reference", "version": 1}]}, "article_references.article_id", "unknown"),
    ({"verification_tools": ["check_disk_utilisation"]}, "verification_tools", "unknown"),
])
def test_resolution_reference_failures_are_specific_and_nonretryable(change, field, reason):
    replies = scripted_replies(lambda *args: resolution_reply(*args, **change))
    transport = ScriptedTransport(replies)
    records = []
    diagnostic = SyntheticDiagnostics(lambda raw: records.append(json.loads(raw)))
    assert run_checks(Settings(), lambda *args, **kw: transport, diagnostic=diagnostic) == 1
    assert len(transport.calls) == 4
    failed = [item for item in records if item.get("failed_rules") == ["resolution_references"]][0]
    assert failed["details"][0]["field"] == field and failed["details"][0]["reason"] == reason
    assert failed["details"][0]["in_catalogue"] is False and not failed["retry_eligible"]
    assert "foreign-private-reference" not in json.dumps(records)


@pytest.mark.parametrize("mode,field,reason", [("unknown_id", "support.evidence_id", "unknown"), ("unknown_field", "support.field", "unknown"),
                                             ("wrong_type", "support.value", "invalid_type")])
def test_diagnosis_unknown_selection_rejected(mode, field, reason):
    def bad(*args):
        result = selected_diagnosis(*args)
        item = result["support"][0]
        if mode == "unknown_id":
            item["evidence_id"] = "foreign-private-reference"
        elif mode == "unknown_field":
            item["field"] = "foreign-private-reference"
        else:
            item["value"] = 0
        return result
    replies = scripted_replies()
    replies[2] = bad
    records = []
    transport = ScriptedTransport(replies)
    assert run_checks(Settings(), lambda *args, **kw: transport, diagnostic=SyntheticDiagnostics(lambda raw: records.append(json.loads(raw)))) == 1
    assert len(transport.calls) == 4
    failed = next(item for item in records if item.get("details") and item["details"][0]["field"] == field)
    assert failed["details"][0]["reason"] == reason and not failed["retry_eligible"]
    assert "foreign-private-reference" not in json.dumps(records)


@pytest.mark.parametrize("reason", ["absent", "duplicated", "inconsistent"])
def test_correctable_reference_format_uses_shared_retry(reason):
    def bad(*args):
        result = diagnosis_reply(*args)
        identifier = result["evidence_ids"][0]
        if reason == "absent":
            result["evidence_ids"] = []
        elif reason == "duplicated":
            result["evidence_ids"] = [identifier, identifier]
        else:
            # The single-observation smoke cannot have two distinct valid IDs;
            # exercise missing required verification metadata in the resolution instead.
            raise AssertionError("wrong probe")
        return result
    replies = scripted_replies()
    if reason == "inconsistent":
        replies.insert(3, lambda *args: resolution_reply(*args, verification_tools=[]))
    else:
        replies.insert(2, bad)
    records = []
    transport = ScriptedTransport(replies)
    assert run_checks(Settings(), lambda *args, **kw: transport, diagnostic=SyntheticDiagnostics(lambda raw: records.append(json.loads(raw)))) == 0
    assert len(transport.calls) == 5
    assert any(item.get("retry_eligible") and item.get("details") for item in records)


@pytest.mark.parametrize("changes,expected", [({"confidence": .5}, Failure.LOW_CONFIDENCE),
    ({"missing_information": ["actual impact"]}, Failure.INSUFFICIENT_INFORMATION)])
def test_legitimate_triage_uncertainty_is_not_retried(tmp_path, changes, expected):
    _, _, _, context, _, transport, agents = build_case(tmp_path, responses=[triage_reply(**changes), triage_reply()])
    assert agents[0].run(context).error == expected
    assert len(transport.calls) == 1


def test_redundant_supplied_target_clarification_corrected(tmp_path):
    _, _, _, context, _, transport, agents = build_case(tmp_path, responses=[triage_reply(missing_information=["target_id"]), triage_reply()])
    assert agents[0].run(context).status == "OK"
    assert len(transport.calls) == 2
    assert "genuinely missing facts" in transport.calls[1][0]


def test_persisted_evidence_cross_workflow_and_staleness(tmp_path):
    db, _, _, context, _, transport, agents, _, knowledge = prepared(tmp_path)
    diagnostic = agents[2].run(context, knowledge.structured)
    item = diagnostic.structured.observations[0]
    with pytest.raises(EvidenceReferenceDenied) as exc:
        diagnostic_reader(db)(context.model_copy(update={"correlation_id": "foreign-run"}), [item.result_id])
    assert exc.value.details[0]["reason"] == "inconsistent_scope"
    assert agents[3].run(context.model_copy(update={"workflow_id": "foreign-workflow"}), knowledge.structured, diagnostic).error == Failure.INVALID_INPUT
    assert len(transport.calls) == 3
    expired = item.model_copy(update={"observed_at": utc_now()-timedelta(minutes=6)})
    with db.transaction() as connection:
        connection.execute("UPDATE diagnostic_results SET payload=? WHERE id=?", (expired.model_dump_json(), item.result_id))
    with pytest.raises(EvidenceReferenceDenied) as exc:
        diagnostic_reader(db)(context, [item.result_id])
    assert exc.value.details[0]["reason"] == "stale"
