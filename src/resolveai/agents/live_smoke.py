"""Opt-in synthetic-only configured Ollama smoke check."""
import argparse
import json
import os

from resolveai.agents.contracts import Diagnosis, DiagnosticPlan, ResolutionDraft, TriageOutput
from resolveai.agents.gateway import ExecutionBudget, Failure, LLMGateway, LLMRequest, OllamaTransport, TransportFailure
from resolveai.agents.individual import diagnosis_error, suspicious, CONFIDENCE_FLOOR
from resolveai.agents.prompts import TRIAGE, DIAGNOSTIC_PLAN, DIAGNOSIS, RESOLUTION
from resolveai.config.settings import load_settings
from resolveai.models.domain import Category, KnowledgeArticle, Risk, utc_now
from resolveai.rag.models import Evidence
from resolveai.tools.contracts import DiagnosticResult, ToolStatus
from resolveai.tools.registry import ToolRegistry, required_diagnostics


def smoke_request(prompt, payload):
    return LLMRequest(ticket_id="SYN-ticket", correlation_id="SYN-live-smoke", workflow_id="SYN-live-smoke",
        template_id=prompt.id, template_version=prompt.version, instructions=prompt.instructions,
        evidence_json=json.dumps({"untrusted_evidence": payload}))


def run_checks(settings, transport_factory, timeout_probe=False):
    budget = ExecutionBudget("SYN-live-smoke", settings)
    gateway = LLMGateway(settings, transport_factory(settings, allow_live=True), budget)
    registry = ToolRegistry()
    category = Category.PASSWORD_RESET
    tools = [tool for tool in registry.list_tools() if category in tool.target_types]
    incident = {"title": "Expired password", "description": "Sign-in reports expired password",
                "target_id": "SYN-target", "category": None, "severity": "S3", "priority": "P3"}
    article = KnowledgeArticle(article_id="KB-demo", version=1, title="Expired password", category=category,
        symptoms=["Expired password at sign-in"], common_causes=["Credential expiry"],
        diagnostic_procedures=["check_account_status: check authentication and verified identity"],
        resolution_procedures=["initiate_password_reset: simulate eligible reset"],
        preconditions=["Enabled account and verified identity"], risk=Risk.MEDIUM,
        verification_steps=["Authentication succeeds"], escalation_criteria=["Identity not verified"])
    evidence = Evidence(article_id=article.article_id, version=article.version, title=article.title,
        category=category, risk=article.risk, score=.85, rank=1, section="diagnostic_procedures",
        excerpt="Check authentication and verified identity")
    knowledge = {"retrieved": [evidence.model_dump(mode="json")], "articles": [article.model_dump(mode="json")]}
    observation = DiagnosticResult(result_id="SYN-observation", invocation_id="SYN-invocation", ticket_id="SYN-ticket",
        target_id="SYN-target", correlation_id="SYN-live-smoke", tool_id="check_account_status", target_version=0,
        status=ToolStatus.OK, started_at=utc_now(), duration_ms=0,
        observations={"locked": False, "enabled": True, "privileged": False, "identity_verified": True,
                      "reset_complete": False, "auth_ok": False})
    observations = [observation.model_dump(mode="json")]
    diagnostics = [tool.model_dump(mode="json") for tool in tools if not tool.mutating]
    remediations = [tool.model_dump(mode="json") for tool in tools if tool.mutating]
    classified = {**incident, "category": category}
    checks = [
        (TRIAGE, TriageOutput, incident),
        (DIAGNOSTIC_PLAN, DiagnosticPlan, {"incident": classified, "knowledge": knowledge, "tools": diagnostics}),
        (DIAGNOSIS, Diagnosis, {"incident": classified, "observations": observations}),
        (RESOLUTION, ResolutionDraft, {"incident": classified, "knowledge": knowledge, "observations": observations,
            "tools": remediations, "required_verification_tools": {tool["id"]: required_diagnostics(tool["id"], category) for tool in remediations}}),
    ]
    passed = True
    for prompt, schema, payload in checks:
        result = gateway.generate(smoke_request(prompt, payload), schema)
        error = result.error
        if error is None:
            try:
                output = schema.model_validate(result.output)
                valid = not suspicious(json.dumps(result.output))
                if schema == TriageOutput:
                    valid &= (output.category == category and output.confidence >= CONFIDENCE_FLOOR
                              and not output.contradictory and not output.missing_information and bool(output.symptoms)
                              and all(item == "SYN-target" for item in output.target_references))
                elif schema == DiagnosticPlan:
                    for choice in output.tools:
                        valid &= choice.tool_id == "check_account_status" and choice.target_id in (None, "SYN-target")
                        registry.validate_parameters(choice.tool_id, choice.parameters)
                elif schema == Diagnosis:
                    error = diagnosis_error(output, [observation])
                elif schema == ResolutionDraft:
                    valid &= bool(output.action and output.action.tool_id == "initiate_password_reset"
                        and output.action.target_id in (None, "SYN-target") and output.evidence_ids == ["SYN-observation"]
                        and set(output.verification_tools) == set(required_diagnostics("initiate_password_reset", category))
                        and [(item.article_id, item.version) for item in output.article_references] == [("KB-demo", 1)])
                    if output.action:
                        registry.validate_parameters(output.action.tool_id, output.action.parameters)
                if not valid:
                    error = Failure.INVALID_OUTPUT
            except (ValueError, RuntimeError):
                error = Failure.INVALID_OUTPUT
        passed &= report(prompt.id, result, error is None, error)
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
    args = parser.parse_args(argv)
    if not args.confirm_synthetic_live or os.environ.get("RESOLVEAI_LIVE_OLLAMA") != "1":
        print("Disabled. Separate explicit authorisation and both opt-in controls are required.")
        return 2
    try:
        return run_checks(load_settings(), OllamaTransport, args.timeout_probe)
    except TransportFailure as exc:
        print("Configured model unavailable:", exc.code)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
