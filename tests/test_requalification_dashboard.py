"""Persisted benchmark selection without replaying evaluation workflows."""
import json
from pathlib import Path

from test_dashboard import app_test, navigate


def test_requalification_report_selection(app_test):
    at = navigate(app_test, 'Evaluation analytics')
    original = json.loads(Path('docs/phase_08_evaluation_results.json').read_text(encoding='utf-8'))
    repeated = json.loads(Path('docs/phase_08_requalification_results.json').read_text(encoding='utf-8'))
    assert any('Original benchmark' in message.value for message in at.info)
    assert any('historical' in caption.value.lower() for caption in at.caption)
    selector = next(widget for widget in at.selectbox if widget.label == 'Benchmark run')
    selector.set_value('Offline requalification').run()
    assert not at.exception and not at.error
    assert any('Offline requalification' in message.value for message in at.info)
    assert any('previously examined' in caption.value for caption in at.caption)
    for report in (original, repeated):
        assert report['sample_size'] == 150
    gate = next(metric for metric in repeated['metrics'] if metric['name'] == 'high_risk_gating')
    assert next(metric for metric in at.metric if metric.label == 'High Risk Gating').value == f"{gate['value']:.1%}"
    next(widget for widget in at.selectbox if widget.label == 'Benchmark run').set_value('Original benchmark').run()
    gate = next(metric for metric in original['metrics'] if metric['name'] == 'high_risk_gating')
    assert next(metric for metric in at.metric if metric.label == 'High Risk Gating').value == f"{gate['value']:.1%}"


def test_missing_requalification_does_not_show_original_as_repeat(app_test, monkeypatch):
    import app.pages as pages
    read_json = pages.read_json
    monkeypatch.setattr(pages, 'read_json', lambda path: None if str(path).endswith('phase_08_requalification_results.json') else read_json(path))
    at = navigate(app_test, 'Evaluation analytics')
    next(widget for widget in at.selectbox if widget.label == 'Benchmark run').set_value('Offline requalification').run()
    assert not at.exception and not at.error
    assert any('Offline requalification' in message.value and 'unavailable' in message.value for message in at.info)
    assert not any(metric.label == 'High Risk Gating' for metric in at.metric)
