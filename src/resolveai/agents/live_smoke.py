"""Opt-in synthetic-only configured Ollama smoke check."""
import argparse
import json
import os
from dataclasses import dataclass

from resolveai.agents.contracts import Diagnosis, DiagnosticPlan, ResolutionDraft, TriageOutput
from resolveai.agents.gateway import ExecutionBudget, Failure, LLMGateway, LLMRequest, OllamaTransport, TransportFailure
from resolveai.agents.individual import (diagnosis_error, suspicious, CONFIDENCE_FLOOR, compact_tools,
    model_schema, triage_payload, validate_triage_output, validate_choices, validate_diagnosis_output, validate_resolution_output, response_preflight)
from resolveai.agents.prompts import TRIAGE, DIAGNOSTIC_PLAN, DIAGNOSIS, RESOLUTION
from resolveai.agents.references import observation_catalogue, article_catalogue, bind_reference_metadata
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


def run_checks(settings, transport_factory, timeout_probe=False, *, diagnostic=None, case=PASSWORD_CASE):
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
    diagnostics = [tool for tool in tools if not tool.mutating]
    remediations = [tool for tool in tools if tool.mutating]
    classified = {**incident, "category": category}
    checks = [
        (TRIAGE, TriageOutput, triage_payload(incident), (), lambda output: validate_triage_output(output, "SYN-target", incident)),
        (DIAGNOSTIC_PLAN, DiagnosticPlan, {"incident": classified, "knowledge": knowledge, "tools": compact_tools(diagnostics)}, diagnostics,
            lambda output: validate_choices(output.tools, diagnostics, "SYN-target")),
        (DIAGNOSIS, Diagnosis, {"incident": classified, "observations": observations, "evidence_catalogue": observation_catalogue([observation])}, (),
            lambda output: validate_diagnosis_output(output, [observation])),
        (RESOLUTION, ResolutionDraft, {"incident": classified, "knowledge": knowledge, "observations": observations,
            "evidence_catalogue": observation_catalogue([observation]), "article_catalogue": article_catalogue({("KB-demo", 1)}),
            "tools": compact_tools(remediations), "required_verification_tools": {tool.id: required_diagnostics(tool.id, category) for tool in remediations}}, remediations,
            lambda output: validate_resolution_output(output, remediations, "SYN-target", category, [observation], {("KB-demo", 1)})),
    ]
    if case.expected_diagnosis_error is not None:
        checks = checks[:3]
    passed = True
    if diagnostic:
        diagnostic.event("configuration", retries=settings.llm_max_retries, request_budget=settings.max_llm_requests, timeout=settings.llm_timeout)
    for prompt, schema, payload, allowed_tools, semantic in checks:
        trusted = [observation] if schema in (Diagnosis, ResolutionDraft) else []
        cited = {("KB-demo", 1)} if schema == ResolutionDraft else set()
        result = gateway.generate(smoke_request(prompt, payload), schema, semantic=semantic,
            wire_schema=model_schema(schema, allowed_tools, "SYN-target", observations=trusted, cited=cited, category=category), security_check=suspicious,
            preflight=lambda data: response_preflight(data, schema, allowed_tools, "SYN-target"),
            bind_metadata=lambda data: bind_reference_metadata(data, schema, trusted, cited, allowed_tools, category,
                scope=("SYN-ticket", "SYN-target", "SYN-live-smoke", 0)))
        error = result.error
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
                elif schema == DiagnosticPlan:
                    for choice in output.tools:
                        if choice.tool_id != case.diagnostic_tool or choice.target_id not in (None, "SYN-target"):
                            rules.append("diagnostic_tool_or_target")
                        registry.validate_parameters(choice.tool_id, choice.parameters)
                elif schema == Diagnosis:
                    error = diagnosis_error(output, [observation])
                    if error:
                        rules.append("diagnosis_" + error.value.lower())
                        if not output.evidence_ids or set(output.evidence_ids) != {observation.result_id}:
                            rules.append("diagnostic_references")
                        if any(c.evidence_id != observation.result_id or c.field not in observation.observations
                               or type(c.value) is not type(observation.observations[c.field])
                               or c.value != observation.observations[c.field] for c in output.support):
                            rules.append("exact_observation_citation")
                elif schema == ResolutionDraft:
                    if not output.action or output.action.tool_id != case.remediation_tool or output.action.target_id not in (None, "SYN-target"):
                        rules.append("remediation_tool_or_target")
                    if output.evidence_ids != ["SYN-observation"]:
                        rules.append("diagnostic_references")
                    if set(output.verification_tools) != set(required_diagnostics(case.remediation_tool, category)):
                        rules.append("verification_tools")
                    if [(item.article_id, item.version) for item in output.article_references] != [("KB-demo", 1)]:
                        rules.append("article_references")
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
                diagnostic.semantic(prompt.id, rules)
        expected_rejection = (schema == Diagnosis and case.expected_diagnosis_error is not None
                              and result.error is None and error == case.expected_diagnosis_error
                              and rules == ["diagnosis_" + error.value.lower()])
        valid = expected_rejection if schema == Diagnosis and case.expected_diagnosis_error is not None else error is None
        if diagnostic:
            diagnostic.event("stage_result", stage=prompt.id, passed=valid, attempts=result.attempts,
                             duration_ms=result.duration_ms, error=error)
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
