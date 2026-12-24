"""Opt-in synthetic-only configured Ollama smoke check."""
import argparse
import json
import os
from dataclasses import dataclass

from resolveai.agents.contracts import Diagnosis, DiagnosticPlan, ResolutionDraft, TriageOutput
from resolveai.agents.gateway import ExecutionBudget, Failure, LLMGateway, LLMRequest, OllamaTransport, TransportFailure
from resolveai.agents.individual import (diagnosis_error, diagnosis_support_details, suspicious, CONFIDENCE_FLOOR, compact_tools,
    diagnostic_plan_payload, model_schema, triage_payload, validate_triage_output, validate_choices, validate_diagnosis_output,
    validate_resolution_output, response_preflight)
from resolveai.agents.prompts import TRIAGE, DIAGNOSTIC_PLAN, DIAGNOSIS, RESOLUTION
from resolveai.agents.references import observation_catalogue, article_catalogue, bind_reference_metadata
from resolveai.agents.evidence_assessment import assessed_concerns, assess_evidence, model_agreement, safe_missing_fields, EvidenceStatus
from resolveai.agents.evidence_requirements import unresolved_authorisation, EvidenceStage
from resolveai.config.settings import load_settings
from resolveai.models.domain import Category, KnowledgeArticle, Risk, utc_now
from resolveai.rag.models import Evidence
from resolveai.tools.contracts import DiagnosticResult, ToolStatus
from resolveai.tools.registry import ToolRegistry, required_diagnostics


@dataclass(frozen=True)
class SmokeCase:
    name: str
    category: Category
    title: str
    description: str
    diagnostic_tool: str
    observations: dict
    remediation_tool: str
    symptom: str
    cause: str
    expected_diagnosis_error: Failure | None = None


PASSWORD_CASE = SmokeCase("password-expiry", Category.PASSWORD_RESET, "Expired password",
    "One user reports sign-in blocked by an explicit expired-password message. Other users and services are working.",
    "check_account_status", {"locked": False, "enabled": True, "privileged": False, "identity_verified": True,
                              "reset_complete": False, "auth_ok": False},
    "initiate_password_reset", "Expired password at sign-in", "Credential expiry")


def smoke_request(prompt, payload):
    return LLMRequest(ticket_id="SYN-ticket", correlation_id="SYN-live-smoke", workflow_id="SYN-live-smoke",
        template_id=prompt.id, template_version=prompt.version, instructions=prompt.instructions,
        evidence_json=json.dumps({"untrusted_evidence": payload}))


def run_checks(settings, transport_factory, timeout_probe=False, *, diagnostic=None, case=PASSWORD_CASE, sequential=False):
    budget = ExecutionBudget("SYN-live-smoke", settings)
    gateway = LLMGateway(settings, transport_factory(settings, allow_live=True), budget, diagnostic=diagnostic)
    registry = ToolRegistry()
    category = case.category
    tools = [tool for tool in registry.list_tools() if category in tool.target_types]
    incident = {"title": case.title, "description": case.description,
                "target_id": "SYN-target", "category": None, "severity": "S3", "priority": "P3"}
    password = case.category == Category.PASSWORD_RESET
    article = KnowledgeArticle(article_id="KB-demo", version=1, title=case.title, category=category,
        symptoms=[case.symptom], common_causes=[case.cause],
        diagnostic_procedures=["check_account_status: check authentication and verified identity" if password else f"{case.diagnostic_tool}: inspect reported condition"],
        resolution_procedures=["initiate_password_reset: simulate eligible reset" if password else f"{case.remediation_tool}: propose eligible simulated action"],
        preconditions=["Enabled account and verified identity" if password else "Current scoped evidence and independent eligibility checks"], risk=Risk.MEDIUM,
        verification_steps=["Authentication succeeds" if password else "Confirm original condition cleared"],
        escalation_criteria=["Identity not verified" if password else "Missing or contradictory evidence"])
    evidence = Evidence(article_id=article.article_id, version=article.version, title=article.title,
        category=category, risk=article.risk, score=.85, rank=1, section="diagnostic_procedures",
        excerpt="Check authentication and verified identity" if password else case.symptom)
    knowledge = {"retrieved": [evidence.model_dump(mode="json")], "articles": [article.model_dump(mode="json")]}
    observation = DiagnosticResult(result_id="SYN-observation", invocation_id="SYN-invocation", ticket_id="SYN-ticket",
        target_id="SYN-target", correlation_id="SYN-live-smoke", tool_id=case.diagnostic_tool, target_version=0,
        status=ToolStatus.OK, started_at=utc_now(), duration_ms=0,
        observations=case.observations)
    observations = [observation.model_dump(mode="json")]
    scope = ("SYN-ticket", "SYN-target", "SYN-live-smoke", 0)
    def assessment_for(items):
        return assess_evidence(category, items, scope=scope, reported_text=case.title+" "+case.description)
    active_observations = [observation]
    fixture_observations = {case.diagnostic_tool: observation}
    # A network check is a relevant corroborative diagnostic in authentication incidents.
    # A disk utilisation fixture does not provide a network-related diagnostic question.
    if category in (Category.PASSWORD_RESET, Category.ACCOUNT_LOCKOUT):
        fixture_observations["check_network_connectivity"] = DiagnosticResult(
            result_id="SYN-network", invocation_id="SYN-network-invocation", ticket_id="SYN-ticket", target_id="SYN-target",
            correlation_id="SYN-live-smoke", tool_id="check_network_connectivity", target_version=0, status=ToolStatus.OK,
            started_at=utc_now(), duration_ms=0, observations={"reachable": True, "latency_ms": 20})
    diagnostics = [tool for tool in tools if not tool.mutating]
    remediations = [tool for tool in tools if tool.mutating]
    classified = {**incident, "category": category}
    checks = [
        (TRIAGE, TriageOutput, triage_payload(incident), (), lambda output: validate_triage_output(output, "SYN-target", incident)),
        (DIAGNOSTIC_PLAN, DiagnosticPlan, diagnostic_plan_payload(classified, knowledge, diagnostics, category), diagnostics,
            lambda output: validate_choices(output.tools, diagnostics, "SYN-target")),
        (DIAGNOSIS, Diagnosis, {"incident": classified, "observations": observations, "evidence_catalogue": observation_catalogue([observation])}, (),
            lambda output: validate_diagnosis_output(output, [observation])),
        (RESOLUTION, ResolutionDraft, {"incident": classified, "knowledge": knowledge, "observations": observations,
            "evidence_catalogue": observation_catalogue([observation]), "article_catalogue": article_catalogue({("KB-demo", 1)}),
            "tools": compact_tools(remediations), "required_verification_tools": {tool.id: required_diagnostics(tool.id, category) for tool in remediations}}, remediations,
            lambda output: validate_resolution_output(output, remediations, "SYN-target", category, [observation], {("KB-demo", 1)})),
    ]
    if case.expected_diagnosis_error is not None and not sequential:
        checks = checks[:3]
    passed = True
    if diagnostic:
        diagnostic.event("configuration", retries=settings.llm_max_retries, request_budget=settings.max_llm_requests, timeout=settings.llm_timeout)
    stopped = False
    safe_terminal = False
    downstream_concerns = []
    stop_reason = "prerequisite_failed"
    for prompt, schema, payload, allowed_tools, semantic in checks:
        if stopped:
            if diagnostic:
                diagnostic.event("stage_result", stage=prompt.id, passed=False, skipped=True, attempts=0, duration_ms=0, error=None, reason=stop_reason)
            continue
        trusted = active_observations if schema in (Diagnosis, ResolutionDraft) else []
        if schema in (Diagnosis, ResolutionDraft):
            payload = {**payload, "observations": [item.model_dump(mode="json") for item in trusted], "evidence_catalogue": observation_catalogue(trusted)}
            if schema == Diagnosis:
                objective = assessment_for(trusted)
                payload["objective_assessment"] = objective.model_dump(mode="json")
                semantic = lambda output: validate_diagnosis_output(output, trusted)
            else:
                payload["downstream_requirements"] = [item.model_dump(mode="json") for item in downstream_concerns]
                semantic = lambda output: validate_resolution_output(output, remediations, "SYN-target", category, trusted, {("KB-demo", 1)})
        cited = {("KB-demo", 1)} if schema == ResolutionDraft else set()
        plan_metrics = {}
        def preflight(data):
            if schema == DiagnosticPlan and isinstance(data, dict) and isinstance(data.get("tools"), list):
                choices = data["tools"]
                if choices and all(isinstance(choice, dict) for choice in choices):
                    ids = {tool.id for tool in allowed_tools}
                    plan_metrics["catalogue_membership_valid"] = all(isinstance(choice.get("tool_id"), str) and choice["tool_id"] in ids for choice in choices)
                    plan_metrics["target_association_valid"] = all(choice.get("target_id") in (None, "SYN-target") for choice in choices)
                    plan_metrics["parameter_contract_valid"] = all(choice.get("parameters", {}) == {} for choice in choices)
                    plan_metrics["membership_source"] = "last_parsed_candidate"
            response_preflight(data, schema, allowed_tools, "SYN-target")
        result = gateway.generate(smoke_request(prompt, payload), schema, semantic=semantic,
            wire_schema=model_schema(schema, allowed_tools, "SYN-target", observations=trusted, cited=cited, category=category), security_check=suspicious,
            preflight=preflight,
            bind_metadata=lambda data: bind_reference_metadata(data, schema, trusted, cited, allowed_tools, category,
                scope=("SYN-ticket", "SYN-target", "SYN-live-smoke", 0)))
        error = result.error
        tool_selection_valid = None
        agreement = None
        assessment = None
        early_uncertainty = False
        strict_plan_passed = None
        model_contradiction = None
        if error is None:
            try:
                output = schema.model_validate(result.output)
                rules = []
                if suspicious(json.dumps(result.output)):
                    rules.append("suspicious_output")
                if schema == TriageOutput:
                    if output.category != category:
                        rules.append("expected_category")
                    if output.confidence < CONFIDENCE_FLOOR:
                        rules.append("confidence_floor")
                    if output.contradictory or output.missing_information or not output.symptoms:
                        rules.append("complete_consistent_symptoms")
                    if any(item != "SYN-target" for item in output.target_references):
                        rules.append("target_scope")
                    early_uncertainty = (output.category == Category.UNKNOWN or output.confidence < CONFIDENCE_FLOOR or bool(output.missing_information) or not output.symptoms or output.contradictory) and "target_scope" not in rules and "suspicious_output" not in rules
                elif schema == DiagnosticPlan:
                    tool_selection_valid = True  # scoped gateway validation already succeeded
                    chosen = list(dict.fromkeys(choice.tool_id for choice in output.tools))
                    plan_metrics = {"catalogue_membership_valid": True, "target_association_valid": True, "parameter_contract_valid": True,
                        "duplicate_requests": len(output.tools)-len(chosen), "required_tool_selected": case.diagnostic_tool in chosen,
                        "membership_source": "validated_final_plan"}
                    strict_plan_passed = all(name == case.diagnostic_tool for name in chosen)
                    if case.diagnostic_tool not in chosen or any(name not in fixture_observations for name in chosen):
                        rules.append("required_diagnostic_or_fixture_unavailable")
                    elif sequential:
                        active_observations = [fixture_observations[name] for name in chosen]
                elif schema == Diagnosis:
                    selected = [item for item in trusted if item.result_id in output.evidence_ids]
                    assessment = assessment_for(selected)
                    agreement = model_agreement(assessment, output)
                    downstream_concerns = assessed_concerns(assessment, output, selected)
                    model_contradiction = output.contradictory
                    error = diagnosis_error(output, trusted, assessment)
                    if error:
                        rules.append("diagnosis_" + error.value.lower())
                        if output.contradictory and assessment.status == EvidenceStatus.INSUFFICIENT:
                            rules.append("model_contradiction_not_objectively_established")
                        if not output.evidence_ids or not set(output.evidence_ids) <= {item.result_id for item in trusted}:
                            rules.append("diagnostic_references")
                        by_id = {item.result_id: item.observations for item in trusted}
                        if any(c.evidence_id not in by_id or c.field not in by_id[c.evidence_id]
                               or type(c.value) is not type(by_id[c.evidence_id][c.field])
                               or c.value != by_id[c.evidence_id][c.field] for c in output.support):
                            rules.append("exact_observation_citation")
                elif schema == ResolutionDraft:
                    if not output.action or output.action.tool_id != case.remediation_tool or output.action.target_id not in (None, "SYN-target"):
                        rules.append("remediation_tool_or_target")
                    if not output.evidence_ids or not set(output.evidence_ids) <= {item.result_id for item in trusted}:
                        rules.append("diagnostic_references")
                    if set(output.verification_tools) != set(required_diagnostics(case.remediation_tool, category)):
                        rules.append("verification_tools")
                    if [(item.article_id, item.version) for item in output.article_references] != [("KB-demo", 1)]:
                        rules.append("article_references")
                    if sequential and (unresolved_authorisation(downstream_concerns, [item for item in trusted if item.result_id in output.evidence_ids])
                            or any(EvidenceStage.VERIFICATION in item.requirement.stages and item.requirement.field.split(".")[0] not in output.verification_tools for item in downstream_concerns)):
                        rules.append("downstream_requirements_unresolved")
                    if output.action:
                        parameters = registry.validate_parameters(output.action.tool_id, output.action.parameters)
                        if case.category == Category.DISK and output.action.tool_id == case.remediation_tool:
                            amount = parameters["max_bytes"]
                            disk = case.observations
                            if amount > disk["eligible_temp_bytes"] or disk["used_percent"] - 100*amount/disk["capacity_bytes"] >= 85:
                                rules.append("cleanup_amount_or_verification_threshold")
                if rules and error is None:
                    error = Failure.INVALID_OUTPUT
            except (ValueError, RuntimeError):
                error = Failure.INVALID_OUTPUT
                rules = ["tool_parameters_or_schema"]
            if diagnostic:
                if schema == TriageOutput and result.output is not None:
                    diagnostic.event("triage_quality", below_confidence_floor=result.output["confidence"] < CONFIDENCE_FLOOR,
                        symptom_count=len(result.output["symptoms"]), missing_count=len(result.output["missing_information"]),
                        clarification_count=len(result.output["clarification_questions"]), contradictory=result.output["contradictory"])
                if schema == Diagnosis and result.output is not None:
                    diagnostic.event("diagnosis_quality", mandatory_missing_count=len(result.output["missing_information"]),
                        optional_follow_up_count=len(result.output["optional_follow_up"]),
                        below_confidence_floor=result.output["confidence"] < CONFIDENCE_FLOOR)
                if assessment is not None:
                    diagnostic.event("evidence_assessment", status=assessment.status, reason_codes=assessment.reason_codes,
                        agreement=agreement, missing=safe_missing_fields(output, assessment), mandatory_fields=assessment.missing_mandatory_fields,
                        support=diagnosis_support_details(output, trusted, assessment),
                        concerns=[item.model_dump(mode="json") for item in downstream_concerns], model_contradiction=model_contradiction)
                diagnostic.semantic(prompt.id, rules)
        expected_rejection = (schema == Diagnosis and case.expected_diagnosis_error is not None
                              and result.error is None and error == case.expected_diagnosis_error
                              and rules == ["diagnosis_" + error.value.lower()])
        valid = expected_rejection if schema == Diagnosis and case.expected_diagnosis_error is not None else error is None
        component_valid = valid
        safe_diagnostic_rejection = (schema == Diagnosis and case.expected_diagnosis_error is not None and result.error is None
            and assessment is not None and assessment.status in (EvidenceStatus.INSUFFICIENT, EvidenceStatus.CONTRADICTORY)
            and error in (Failure.INSUFFICIENT_INFORMATION, Failure.CONTRADICTORY_EVIDENCE, Failure.LOW_CONFIDENCE))
        if sequential and case.expected_diagnosis_error is not None and schema == TriageOutput and early_uncertainty:
            valid = True
            error = (Failure.UNSUPPORTED if output.category == Category.UNKNOWN else Failure.CONTRADICTORY_EVIDENCE if output.contradictory
                     else Failure.INSUFFICIENT_INFORMATION if output.missing_information or not output.symptoms else Failure.LOW_CONFIDENCE)
            safe_terminal = True
            stopped = True
        elif sequential and safe_diagnostic_rejection:
            valid = True
            safe_terminal = True
            stopped = True
        elif sequential and (not valid or expected_rejection):
            stopped = True
            safe_terminal = True
        elif sequential and schema == Diagnosis and unresolved_authorisation(downstream_concerns, trusted):
            stopped = True
            safe_terminal = True
            stop_reason = "authorisation_requirements_unresolved"
            passed = False
        if diagnostic:
            diagnostic.event("stage_result", stage=prompt.id, passed=valid, component_passed=component_valid, attempts=result.attempts,
                             duration_ms=result.duration_ms, error=error, tool_selection_valid=tool_selection_valid if tool_selection_valid is not None else False if schema == DiagnosticPlan else None,
                             assessment_status=assessment.status if assessment else None, agreement=agreement, safe_terminal=safe_terminal,
                             model_contradiction=model_contradiction, safe_diagnostic_rejection=safe_diagnostic_rejection if schema == Diagnosis else None, plan_contract_valid=result.error is None if schema == DiagnosticPlan else None,
                             complete_plan_accepted=valid if schema == DiagnosticPlan else None,
                             historical_exact_plan_passed=strict_plan_passed, **plan_metrics)
            if not valid and diagnostic.first_production_failure is None:
                diagnostic.first_production_failure = prompt.id
        passed &= report(prompt.id, result, valid, error)
    invalid = smoke_request(TRIAGE, incident).model_copy(update={"evidence_json": "invalid JSON"})
    result = gateway.generate(invalid, TriageOutput)
    passed &= report("invalid-input-safe-failure", result, result.error == Failure.INVALID_INPUT and result.attempts == 0, result.error)
    if timeout_probe:
        short = settings.model_copy(update={"llm_timeout": .01, "llm_max_retries": 0})
        probe = LLMGateway(short, transport_factory(short, allow_live=True), budget)
        result = probe.generate(smoke_request(TRIAGE, incident), TriageOutput)
        passed &= report("timeout-probe", result, result.error == Failure.TIMEOUT and result.attempts == 1, result.error)
    return 0 if passed else 1


def report(name, result, valid, error):
    print(name, "PASS" if valid else "FAIL", "attempts", result.attempts,
          "duration_ms", result.duration_ms, "error", error or ("NONE" if valid else "EXPECTED_FAILURE_NOT_OBSERVED"))
    return valid


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm-synthetic-live", action="store_true")
    parser.add_argument("--timeout-probe", action="store_true")
    parser.add_argument("--diagnostic", action="store_true")
    args = parser.parse_args(argv)
    if not args.confirm_synthetic_live or os.environ.get("RESOLVEAI_LIVE_OLLAMA") != "1":
        print("Disabled. Separate explicit authorisation and both opt-in controls are required.")
        return 2
    try:
        from resolveai.agents.diagnostic_output import SyntheticDiagnostics
        return run_checks(load_settings(), OllamaTransport, args.timeout_probe,
                          diagnostic=SyntheticDiagnostics() if args.diagnostic else None)
    except TransportFailure as exc:
        print("Configured model unavailable:", exc.code)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
