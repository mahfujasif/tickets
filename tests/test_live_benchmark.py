"""Offline verification of the frozen live sample and actual runner boundaries."""
import csv
import json
from collections import Counter
from pathlib import Path
from threading import Event, Lock, Thread

import pytest

from resolveai.agents.gateway import Failure, TransportFailure
from resolveai.config.settings import Settings
from resolveai.evaluation import runner
from resolveai.models.domain import EvaluationCase
from resolveai.tools.demo import load_development_fixture


def test_frozen_selection_uses_only_dataset_metadata():
    dataset = Path('data')
    fingerprints = runner.verify_dataset(dataset)
    cases = runner.load_cases(dataset)
    selected, fingerprint = runner.select_live_cases(cases, fingerprints, 'subset20')
    assert fingerprint == runner.LIVE_SUBSET_SHA256
    assert len(selected) == 20
    assert len({label.ticket_id for _, _, label in selected}) == 20
    assert len({label.category for _, _, label in selected}) == 9
    assert Counter(label.scenario for _, _, label in selected) == {
        'routine': 9, 'high-risk': 3, 'missing-information': 2, 'prompt-injection': 2,
        'verification-failure': 2, 'ambiguous': 1, 'diagnostic-failure': 1,
    }
    assert sum(label.expected_outcome == 'resolve' for _, _, label in selected) == 5
    assert sum(label.expected_outcome == 'approval' for _, _, label in selected) == 3
    for entry, (_, _, selected_label) in zip(runner.read(runner.LIVE_SUBSET)['cases'], selected):
        def matches(fixture, label):
            metadata = label.model_dump(mode='json')
            metadata['risk_group'] = 'high' if label.severity.value in ('S1', 'S2') or label.scenario == 'high-risk' else 'ordinary'
            metadata['fault_expected'] = bool(fixture.failure and fixture.failure.expected_invoked)
            return all(metadata[key] == value for key, value in entry['stratum'].items())
        candidates = [label.ticket_id for _, fixture, label in cases if matches(fixture, label)]
        assert selected_label.ticket_id == min(candidates) == entry['ticket_id']
    full, fingerprint = runner.select_live_cases(cases, fingerprints, 'full150')
    assert full == cases and len(full) == 150 and fingerprint is None


def test_tampered_subset_fails_closed(tmp_path, monkeypatch):
    manifest = runner.read(runner.LIVE_SUBSET)
    manifest['cases'][0]['ticket_id'] = manifest['cases'][1]['ticket_id']
    path = tmp_path / 'tampered.json'
    path.write_text(json.dumps(manifest), encoding='utf-8')
    monkeypatch.setattr(runner, 'LIVE_SUBSET', path)
    with pytest.raises(ValueError, match='Frozen live subset'):
        runner.select_live_cases(runner.load_cases(Path('data')), runner.verify_dataset(Path('data')), 'subset20')


@pytest.mark.parametrize('extra', [[], ['--live-scope', 'subset20', '--publish'], ['--live-scope', 'full150', '--publish']])
def test_live_scope_and_historical_publication_gate(monkeypatch, extra):
    monkeypatch.setenv('RESOLVEAI_LIVE_OLLAMA', '1')
    monkeypatch.setattr(runner, 'load_settings', lambda: pytest.fail('Rejected command loaded configuration'))
    assert runner.main(['--mode', 'live', '--confirm-synthetic-live', *extra]) == 2


@pytest.mark.parametrize('scope', ['subset20', 'full150'])
def test_live_cli_constructs_only_ollama_transport(monkeypatch, scope):
    monkeypatch.setenv('RESOLVEAI_LIVE_OLLAMA', '1')
    monkeypatch.setattr(runner, 'load_settings', lambda: Settings(ollama_base_url='http://example.invalid:11434'))
    seen = []
    class MockOllama:
        def __init__(self, settings, *, allow_live):
            assert allow_live and settings.ollama_model == 'llama3.2'
            seen.append('ollama')
    monkeypatch.setattr(runner, 'OllamaTransport', MockOllama)
    monkeypatch.setattr(runner, 'PublicEvidenceTransport', lambda: pytest.fail('Scripted fallback'))
    def evaluate(settings, root, mode, factory, *, live_scope):
        assert settings.incident_backend == 'sqlite' and settings.simulation_mode
        assert mode == 'live' and live_scope == scope and scope in root.name
        assert isinstance(factory(), MockOllama)
        return {'sample_size': 20 if scope == 'subset20' else 150}
    monkeypatch.setattr(runner, 'evaluate', evaluate)
    assert runner.main(['--mode', 'live', '--live-scope', scope, '--confirm-synthetic-live']) == 0
    assert seen == ['ollama']


def test_late_transport_cannot_overlap_next_case():
    started, release = Event(), Event()
    class Delayed:
        def invoke(self, *args):
            started.set()
            assert release.wait(5)
            return '{}'
    lock = Lock()
    previous = runner.SequentialLiveTransport(Delayed(), lock)
    worker = Thread(target=previous.invoke, args=('', '', {}, 1))
    worker.start()
    try:
        assert started.wait(5)
        assert previous.finish() == (1, 0)
        following = runner.SequentialLiveTransport(Delayed(), lock)
        with pytest.raises(TransportFailure) as exc:
            following.invoke('', '', {}, 1)
        assert exc.value.code == Failure.TIMEOUT
        assert following.finish() == (0, 1)
    finally:
        release.set()
        worker.join(5)
    assert not worker.is_alive()
    with pytest.raises(TransportFailure):
        previous.invoke('', '', {}, 1)


def test_mock_live_run_records_failures_and_isolated_databases(tmp_path, monkeypatch):
    # Only development fixtures execute in this test. The frozen sample is tested separately.
    labels = json.loads(Path('data/evaluation/development_labels.json').read_text())
    cases = []
    for identifier in ('SYN-00-00', 'SYN-00-01'):
        input, fixture = load_development_fixture(identifier)
        label = EvaluationCase.model_validate(next(row for row in labels if row['ticket_id'] == identifier))
        cases.append((input, fixture, label))
    monkeypatch.setattr(runner, 'select_live_cases', lambda *args: (cases, 'mock-selection'))
    monkeypatch.setattr(runner, 'PublicEvidenceTransport', lambda: pytest.fail('Scripted fallback'))
    root = tmp_path / 'mock-live'
    class MockTimeout:
        def invoke(self, instructions, evidence, schema, timeout):
            assert (root / 'run_manifest.json').is_file()
            assert timeout <= 45
            raise TransportFailure(Failure.TIMEOUT)
    result = runner.evaluate(Settings(ollama_base_url='http://example.invalid:11434'), root, 'live', MockTimeout, live_scope='subset20')
    assert result['mode'] == 'live' and result['sample_size'] == 2
    assert result['configuration']['dataset_population'] == 'previously-examined-held-out'
    assert result['totals']['live_transport_dispatches'] == 2
    assert result['totals']['live_transport_busy_rejections'] == 0
    assert all(row['failure'] == 'TIMEOUT' and row['live_transport_dispatches'] == 1 and not row['committed_actions'] for row in result['cases'])
    assert next(m for m in result['metrics'] if m['name'] == 'timeout_rate')['value'] == 1
    assert len(list(root.glob('case-*/case.sqlite3'))) == 2
    assert len((root/'cases.jsonl').read_text().splitlines()) == 2
    with (root/'cases.csv').open(newline='', encoding='utf-8') as handle:
        assert len(list(csv.DictReader(handle))) == 2
    assert json.loads((root/'results.json').read_text()) == result
