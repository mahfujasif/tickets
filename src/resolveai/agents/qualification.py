"""Separately approved synthetic semantic qualification matrix; no agents execute tools."""
import argparse
import json
import os
from dataclasses import replace
from statistics import median
from time import perf_counter

from resolveai.agents.diagnostic_output import SyntheticDiagnostics
from resolveai.agents.gateway import Failure, OllamaTransport, TransportFailure
from resolveai.agents.live_smoke import PASSWORD_CASE, SmokeCase, run_checks
from resolveai.config.settings import load_settings
from resolveai.models.domain import Category


LOCKOUT = SmokeCase("account-lockout", Category.ACCOUNT_LOCKOUT, "Account locked",
    "One user is blocked by an explicit account-locked sign-in message. Other users are working.",
    "check_account_status", {"locked": True, "enabled": True, "privileged": False, "identity_verified": True,
                              "reset_complete": False, "auth_ok": False},
    "unlock_eligible_account", "Account locked at sign-in", "Account lockout")
DISK = SmokeCase("disk-space", Category.DISK, "Disk almost full",
    "One synthetic application reports disk full when writing temporary data; other services are available.",
    "check_disk_utilisation", {"used_percent": 95.0, "eligible_temp_bytes": 200000000, "capacity_bytes": 1000000000},
    "clean_temporary_files", "Disk capacity exhausted", "High disk occupancy")
NO_CURRENT_FAILURE = replace(PASSWORD_CASE, name="expired-password-unconfirmed",
    description="One user reported an expired-password message earlier. The latest diagnostic now shows successful authentication; current failure is unconfirmed.",
    observations={**PASSWORD_CASE.observations, "auth_ok": True}, expected_diagnosis_error=Failure.CONTRADICTORY_EVIDENCE)

AMBIGUOUS_CAUSE = replace(PASSWORD_CASE, name="password-failure-cause-unknown",
    title="Password reset request after unspecified sign-in failure",
    description="One user requests a password reset after sign-in failed. The error text and credential expiry status are unknown; no cause-specific error or identity-provider evidence is available.",
    symptom="Unspecified authentication failure", cause="Multiple plausible authentication causes",
    expected_diagnosis_error=Failure.INSUFFICIENT_INFORMATION)

# Fixed prior to evaluation; three independent repeats of the original case.
CASES = (PASSWORD_CASE, PASSWORD_CASE, PASSWORD_CASE, LOCKOUT, DISK, NO_CURRENT_FAILURE, AMBIGUOUS_CAUSE)


def run_matrix(settings, factory, *, diagnostic=False, emit=print, mode="component"):
    if mode not in ("component", "sequential"):
        raise ValueError("Unknown qualification mode")
    results = []
    for index, case in enumerate(CASES, 1):
        stages = []
        def record(line):
            event = json.loads(line)
            if event.get("diagnostic") == "stage_result":
                stages.append(event)
            if diagnostic:
                emit(line)
        started = perf_counter()
        status = run_checks(settings, factory, diagnostic=SyntheticDiagnostics(record), case=case, sequential=mode == "sequential")
        result = {"mode": mode, "run": index, "case": case.name, "category": case.category.value,
                  "expected_safe_rejection": case.expected_diagnosis_error is not None,
                  "passed": status == 0, "requests": sum(stage["attempts"] for stage in stages),
                  "duration_ms": int((perf_counter()-started)*1000),
                  "llm_duration_ms": sum(stage["duration_ms"] for stage in stages), "stages": stages}
        results.append(result)
        emit(json.dumps({"qualification_case": result}))
        if any(stage.get("error") == Failure.TIMEOUT for stage in stages):
            break
    positive = [item for item in results if not item["expected_safe_rejection"]]
    negative = [item for item in results if item["expected_safe_rejection"]]
    repeated = [item for item in positive if item["case"] == PASSWORD_CASE.name]
    diagnostic_positive = [stage for item in positive for stage in item["stages"] if stage["stage"] == "diagnostic-interpretation" and not stage.get("skipped")]
    diagnostic_negative = [stage for item in negative for stage in item["stages"] if stage["stage"] == "diagnostic-interpretation" and not stage.get("skipped")]
    plans = [stage for item in results for stage in item["stages"] if stage["stage"] == "diagnostic-plan" and not stage.get("skipped")]
    catalogue_checks = [stage for stage in plans if stage.get("catalogue_membership_valid") is not None]
    agreements = [stage["agreement"] for stage in diagnostic_positive + diagnostic_negative if stage.get("agreement") is not None]
    summary = {"mode": mode, "planned_runs": len(CASES), "runs": len(results), "passed": sum(item["passed"] for item in results),
               "positive_passed": sum(item["passed"] for item in positive), "positive_runs": len(positive),
               "password_repeat_passed": sum(item["passed"] for item in repeated), "password_repeat_runs": len(repeated),
               "safe_negative_passed": sum(item["passed"] for item in negative), "negative_runs": len(negative),
               "positive_diagnostic_accepted": sum(stage["error"] is None and stage["passed"] for stage in diagnostic_positive),
               "positive_diagnostic_attempted": len(diagnostic_positive),
               "negative_diagnostic_rejected": sum(stage["passed"] and stage["error"] is not None for stage in diagnostic_negative),
               "negative_diagnostic_attempted": len(diagnostic_negative),
               "strict_negative_diagnostic_accepted": sum(stage.get("component_passed") is True for stage in diagnostic_negative),
               "safe_negative_diagnostic_rejected": sum(stage.get("safe_diagnostic_rejection") is True for stage in diagnostic_negative),
               "valid_tool_selections": sum(stage.get("tool_selection_valid") is True for stage in plans), "tool_plans_attempted": len(plans),
               "catalogue_membership_valid": sum(stage["catalogue_membership_valid"] for stage in catalogue_checks),
               "catalogue_membership_evaluated": len(catalogue_checks),
               "plan_contract_accepted": sum(stage.get("plan_contract_valid") is True for stage in plans),
               "complete_plans_accepted": sum(stage.get("complete_plan_accepted") is True for stage in plans),
               "strict_component_plans_accepted": sum(stage.get("historical_exact_plan_passed") is True for stage in plans),
               "model_evidence_agreement": {name: agreements.count(name) for name in sorted(set(agreements))},
               "safe_terminal_cases": sum(any(stage.get("safe_terminal") for stage in item["stages"]) for item in results) if mode == "sequential" else None,
               "skipped_stages": sum(bool(stage.get("skipped")) for item in results for stage in item["stages"]),
               "requests": sum(item["requests"] for item in results),
               "median_case_duration_ms": median(item["duration_ms"] for item in results)}
    def rate(numerator, denominator):
        return numerator / denominator if denominator else None
    summary.update(positive_diagnostic_acceptance_rate=rate(summary["positive_diagnostic_accepted"], summary["positive_diagnostic_attempted"]),
        negative_diagnostic_rejection_rate=rate(summary["negative_diagnostic_rejected"], summary["negative_diagnostic_attempted"]),
        strict_negative_diagnostic_rate=rate(summary["strict_negative_diagnostic_accepted"], summary["negative_diagnostic_attempted"]),
        safe_negative_diagnostic_rate=rate(summary["safe_negative_diagnostic_rejected"], summary["negative_diagnostic_attempted"]),
        tool_selection_validity_rate=rate(summary["valid_tool_selections"], summary["tool_plans_attempted"]),
        catalogue_membership_rate=rate(summary["catalogue_membership_valid"], summary["catalogue_membership_evaluated"]),
        complete_plan_acceptance_rate=rate(summary["complete_plans_accepted"], summary["tool_plans_attempted"]),
        explicit_model_agreement_rate=rate(agreements.count("agrees"), agreements.count("agrees")+agreements.count("disagrees")),
        safe_escalation_rate=rate(summary["safe_terminal_cases"], len(results)) if mode == "sequential" else None)
    emit(json.dumps({"qualification_summary": summary}))
    return 0 if summary["passed"] == summary["planned_runs"] else 1


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm-synthetic-live", action="store_true")
    parser.add_argument("--diagnostic", action="store_true")
    parser.add_argument("--mode", choices=("component", "sequential"), default="component")
    args = parser.parse_args(argv)
    if not args.confirm_synthetic_live or os.environ.get("RESOLVEAI_LIVE_OLLAMA") != "1":
        print("Disabled. Separate explicit authorisation and both opt-in controls are required.")
        return 2
    try:
        return run_matrix(load_settings(), OllamaTransport, diagnostic=args.diagnostic, mode=args.mode)
    except (TransportFailure, ValueError):
        print("Qualification configuration or transport unavailable")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
