import json
import pytest

from resolveai.agents import live_smoke
from resolveai.agents.demo import scripted_replies, triage_reply
from resolveai.agents.gateway import Failure, ScriptedTransport, TransportFailure
from resolveai.config.settings import Settings


@pytest.mark.parametrize("flag,env", [(False, "1"), (True, "0"), (False, "0")])
def test_disabled_without_both_controls(monkeypatch, flag, env):
    monkeypatch.setenv("RESOLVEAI_LIVE_OLLAMA", env)
    monkeypatch.setattr(live_smoke, "load_settings", lambda: pytest.fail("must not load settings"))
    assert live_smoke.main(["--confirm-synthetic-live"] if flag else []) == 2


@pytest.mark.parametrize("probe,expected", [(None, 0), (Failure.TIMEOUT, 0), (Failure.CONNECTION, 1), ("fast", 1)])
def test_smoke_exit_status(monkeypatch, capsys, probe, expected):
    replies = scripted_replies()
    if probe is not None:
        replies.append(triage_reply() if probe == "fast" else TransportFailure(probe))
    transport = ScriptedTransport(replies)
    monkeypatch.setenv("RESOLVEAI_LIVE_OLLAMA", "1")
    monkeypatch.setattr(live_smoke, "load_settings", Settings)
    monkeypatch.setattr(live_smoke, "OllamaTransport", lambda *a, **kw: transport)
    args = ["--confirm-synthetic-live"] + (["--timeout-probe"] if probe is not None else [])
    assert live_smoke.main(args) == expected
    assert len(transport.calls) == (5 if probe is not None else 4)
    assert "observations" in json.loads(transport.calls[2][1])["untrusted_evidence"]
    output = capsys.readouterr().out
    assert "diagnostic-interpretation PASS" in output and "invalid-input-safe-failure PASS" in output
    assert "duration_ms" in output


def test_smoke_bad_exact_citation(capsys):
    replies = scripted_replies()
    original = replies[2]
    def bad(*args):
        result = original(*args)
        result["support"][0]["value"] = True
        return result
    replies[2] = bad
    transport = ScriptedTransport(replies)
    assert live_smoke.run_checks(Settings(), lambda *a, **kw: transport) == 1
    assert "diagnostic-interpretation FAIL" in capsys.readouterr().out
