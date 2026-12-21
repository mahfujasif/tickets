"""Opt-in synthetic-only configured Ollama smoke check. Never run by pytest."""
import argparse
import os

from resolveai.agents.contracts import DiagnosticPlan, ResolutionDraft, TriageOutput
from resolveai.agents.gateway import ExecutionBudget, LLMGateway, LLMRequest, OllamaTransport, TransportFailure
from resolveai.agents.prompts import TRIAGE, DIAGNOSTIC_PLAN, RESOLUTION
from resolveai.config.settings import load_settings
from resolveai.tools.registry import ToolRegistry


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm-synthetic-live", action="store_true")
    parser.add_argument("--timeout-probe", action="store_true")
    args = parser.parse_args()
    if not args.confirm_synthetic_live or os.environ.get("RESOLVEAI_LIVE_OLLAMA") != "1":
        print("Disabled. Separate explicit authorisation and both opt-in controls are required.")
        return 2
    settings = load_settings()
    budget = ExecutionBudget("SYN-live-smoke", settings)
    try:
        gateway = LLMGateway(settings, OllamaTransport(settings, allow_live=True), budget)
    except TransportFailure as exc:
        print("Configured model unavailable:", exc.code)
        return 1
    # Fully synthetic data only; neither stored incident records nor credentials are read here.
    payload = '{"synthetic_ticket":"Password expired","target_id":"SYN-target","diagnostic_id":"SYN-observation","article_id":"KB-demo","article_version":1,"auth_ok":false,"enabled":true,"identity_verified":true,"supported_diagnostic":"check_account_status","supported_remediation":"initiate_password_reset","verification_tools":["check_account_status"]}'
    registry = ToolRegistry()
    passed = True
    for prompt, schema in ((TRIAGE, TriageOutput), (DIAGNOSTIC_PLAN, DiagnosticPlan), (RESOLUTION, ResolutionDraft)):
        result = gateway.generate(LLMRequest(ticket_id="SYN-ticket", correlation_id="SYN-live-smoke",
            workflow_id="SYN-live-smoke", template_id=prompt.id, template_version=prompt.version,
            instructions=prompt.instructions, evidence_json=payload), schema)
        valid = result.error is None
        if valid and schema == TriageOutput:
            valid = result.output["category"] == "password_reset" and all(
                item == "SYN-target" for item in result.output["target_references"])
        if valid and schema == DiagnosticPlan:
            try:
                for choice in DiagnosticPlan.model_validate(result.output).tools:
                    valid = valid and choice.tool_id == "check_account_status" and choice.target_id in (None, "SYN-target")
                    registry.validate_parameters(choice.tool_id, choice.parameters)
            except (ValueError, RuntimeError):
                valid = False
        if valid and schema == ResolutionDraft:
            draft = ResolutionDraft.model_validate(result.output)
            valid = bool(draft.action and draft.action.tool_id == "initiate_password_reset"
                         and draft.action.target_id in (None, "SYN-target")
                         and not draft.action.parameters and draft.evidence_ids == ["SYN-observation"]
                         and set(draft.verification_tools) == {"check_account_status"}
                         and [(item.article_id, item.version) for item in draft.article_references] == [("KB-demo", 1)])
        print(prompt.id, "PASS" if valid else "FAIL", "attempts", result.attempts, "error", result.error)
        passed = passed and valid
    if args.timeout_probe:
        short = settings.model_copy(update={"llm_timeout": .01, "llm_max_retries": 0})
        probe = LLMGateway(short, OllamaTransport(short, allow_live=True), budget)
        result = probe.generate(LLMRequest(ticket_id="SYN-ticket", correlation_id="SYN-live-smoke",
            workflow_id="SYN-live-smoke", template_id=TRIAGE.id, template_version=TRIAGE.version,
            instructions=TRIAGE.instructions, evidence_json=payload), TriageOutput)
        print("timeout probe:", result.error or "completed within limit")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
