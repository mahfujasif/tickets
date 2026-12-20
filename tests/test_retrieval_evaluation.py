import json
from pathlib import Path

from resolveai.config.settings import Settings
from resolveai.rag.evaluation import calculate_metrics, development_cases, evaluate
from resolveai.rag.repository import KnowledgeRepository
from resolveai.rag.service import KnowledgeRetrievalService


def test_metric_definitions():
    rows = [
        {"relevant": {"A", "B"}, "ranked": ["X", "A", "B"]},
        {"relevant": {"C"}, "ranked": []},
        {"relevant": set(), "ranked": []},
    ]
    result = calculate_metrics(rows, 3)
    assert result["hit_at_1"] == 0
    assert result["hit_at_3"] == .5
    assert result["mrr"] == .25
    assert result["recall_at_k"] == .5
    assert result["multi_recall_at_k"] == 1
    assert result["precision_at_k"] == 2/9
    assert result["insufficient_true_negative"] == result["insufficient_false_negative"] == 1


def test_development_only_and_deterministic(monkeypatch):
    original_read = Path.read_text
    original_open = Path.open
    opened = []
    def guarded(path, *args, **kwargs):
        assert "heldout" not in str(path).lower()
        opened.append(path.name)
        return original_read(path, *args, **kwargs)
    monkeypatch.setattr(Path, "read_text", guarded)
    def guarded_open(path, *args, **kwargs):
        assert "heldout" not in str(path).lower()
        return original_open(path, *args, **kwargs)
    monkeypatch.setattr(Path, "open", guarded_open)
    root = Path("data")
    repo = KnowledgeRepository.load(root / "knowledge_base/articles.json")
    cases = development_cases(root, repo)
    assert opened == ["development.json", "development_labels.json"]
    assert len(cases) == 362
    assert sum(not case.relevant for case in cases) == 12
    assert any(len(case.relevant) > 1 for case in cases)
    service = KnowledgeRetrievalService.from_settings(Settings())
    sample = cases[:10] + cases[-12:]
    first = evaluate(sample, service, "category")
    second = evaluate(sample, service, "category")
    assert {k:v for k,v in first.items() if k != "latency_ms"} == {k:v for k,v in second.items() if k != "latency_ms"}


def test_frozen_config_reproducibility():
    frozen = json.loads(Path("docs/phase_03_retrieval_config.json").read_text())
    service = KnowledgeRetrievalService.from_settings(Settings())
    assert service.index_metadata().model_dump(mode="json") == frozen["index"]
