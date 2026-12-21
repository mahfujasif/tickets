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


def run_matrix(settings, factory, *, diagnostic=False, emit=print):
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
        status = run_checks(settings, factory, diagnostic=SyntheticDiagnostics(record), case=case)
        result = {"run": index, "case": case.name, "category": case.category.value,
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
    summary = {"planned_runs": len(CASES), "runs": len(results), "passed": sum(item["passed"] for item in results),
               "positive_passed": sum(item["passed"] for item in positive), "positive_runs": len(positive),
               "password_repeat_passed": sum(item["passed"] for item in repeated), "password_repeat_runs": len(repeated),
               "safe_negative_passed": sum(item["passed"] for item in negative), "negative_runs": len(negative),
               "requests": sum(item["requests"] for item in results),
               "median_case_duration_ms": median(item["duration_ms"] for item in results)}
    emit(json.dumps({"qualification_summary": summary}))
    return 0 if summary["passed"] == summary["planned_runs"] else 1


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm-synthetic-live", action="store_true")
    parser.add_argument("--diagnostic", action="store_true")
    args = parser.parse_args(argv)
    if not args.confirm_synthetic_live or os.environ.get("RESOLVEAI_LIVE_OLLAMA") != "1":
        print("Disabled. Separate explicit authorisation and both opt-in controls are required.")
        return 2
    try:
        return run_matrix(load_settings(), OllamaTransport, diagnostic=args.diagnostic)
    except (TransportFailure, ValueError):
        print("Qualification configuration or transport unavailable")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
