"""Presentation checks for the retained live benchmark, without model calls."""
import json
from pathlib import Path

from test_dashboard import app_test, navigate


def select_live(at, label='Limited live benchmark'):
    next(widget for widget in at.selectbox if widget.label == 'Benchmark run').set_value(label).run()
    assert not at.exception and not at.error


def test_retained_live_benchmark_renders(app_test):
    report = json.loads(Path('docs/phase_08_live_benchmark_results.json').read_text(encoding='utf-8'))
    at = navigate(app_test, 'Evaluation analytics')
    select_live(at)
    assert any('LIVE' in message.value and '20 cases' in message.value for message in at.info)
    assert any('previously examined' in caption.value for caption in at.caption)
    observed = {metric.label: metric.value for metric in at.metric}
    expected = next(metric for metric in report['metrics'] if metric['name'] == 'classification_accuracy')
    assert observed['Classification Accuracy'] == f"{expected['value']:.1%}"
    assert observed['Live transport dispatches'] == str(report['totals']['live_transport_dispatches'])


def test_live_view_rejects_scripted_report(app_test, monkeypatch):
    import app.pages as pages
    read_json = pages.read_json
    monkeypatch.setattr(pages, 'read_json', lambda path: read_json(
        'docs/phase_08_evaluation_results.json' if path == 'docs/phase_08_live_benchmark_results.json' else path))
    at = navigate(app_test, 'Evaluation analytics')
    select_live(at)
    assert any('Limited live benchmark' in message.value and 'unavailable' in message.value for message in at.info)
    assert not any(metric.label == 'Classification Accuracy' for metric in at.metric)


def test_final_live_benchmark_displays_separate_results(app_test):
    report = json.loads(Path('docs/phase_08_final_live_benchmark_results.json').read_text(encoding='utf-8'))
    at = navigate(app_test, 'Evaluation analytics')
    select_live(at, 'Final live benchmark')
    displayed = {metric.label: metric.value for metric in at.metric}
    metrics = {metric['name']: metric['value'] for metric in report['metrics']}
    assert displayed['Auto Resolution Rate'] == f"{metrics['auto_resolution_rate']:.1%}"
    assert displayed['Live transport dispatches'] == str(report['totals']['live_transport_dispatches'])
    assert any('Final live benchmark | LIVE' in message.value for message in at.info)
    assert any('auto resolution rate' in message.value for message in at.warning)
    select_live(at)
    assert next(metric.value for metric in at.metric if metric.label == 'Auto Resolution Rate') == '20.0%'
